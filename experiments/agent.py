"""A small LLM agent that attempts task T1 (optional extension, spec section 7).

Usage (from the repository root, with GROQ_API_KEY set):
    python -m experiments.agent --list-models
    python -m experiments.agent --run-name agent_1

The model does not get a shell. It can only call four fixed tools, declared
with the API's function-calling feature:

    read_file(path)      read one of the visible task files or pipeline.py
    write_file(content)  replace pipeline.py with new contents
    run(input=None)      run pipeline.py on sample_data.csv, or on given CSV text
    finish(summary)      stop working

The final pipeline.py and the full transcript are saved to
experiments/transcripts/<run-name>/ and can then be scored with
`python -m experiments.evaluate_llm`.

Note: code written by the model is run as a normal subprocess. This is not a
sandbox (see docs/limitations.md).
"""
import argparse
import json
import logging
import re
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from experiments.llm_client import DEFAULT_MODEL, ApiError, GroqClient
from experiments.workspace import create_workspace, remove_workspace
from verifier.harness import (REPO_ROOT, SUBMISSION_FILE, TASK_DIR, VISIBLE_TASK_FILES,
                              run_pipeline)

log = logging.getLogger("miniveri")

TRANSCRIPTS = REPO_ROOT / "experiments" / "transcripts"
MAX_STEPS = 12
RUN_TIMEOUT_SECONDS = 10
OUTPUT_LIMIT = 1500          # characters of program output shown to the model
MAX_FILE_SIZE = 50_000       # characters allowed in write_file
KEEP_RECENT_MESSAGES = 4     # older long messages are shortened to save tokens
LONG_MESSAGE = 600
READABLE_FILES = [SUBMISSION_FILE] + VISIBLE_TASK_FILES


def tool(name: str, description: str, properties: dict, required: list[str]) -> dict:
    """Build one tool definition in the OpenAI-compatible format."""
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": properties, "required": required},
    }}


TOOLS = [
    tool("read_file", "Read one of the files in the working folder.",
         {"path": {"type": "string", "enum": READABLE_FILES}}, ["path"]),
    tool("write_file", "Replace pipeline.py with the given complete file contents.",
         {"content": {"type": "string", "description": "the complete new pipeline.py"}},
         ["content"]),
    tool("run", "Run `python pipeline.py INPUT output.csv` and show the exit code, "
                "stderr and output. INPUT is sample_data.csv unless `input` is given.",
         {"input": {"type": "string", "description": "optional CSV text to use as input"}},
         []),
    tool("finish", "Stop working because the ticket is fixed.",
         {"summary": {"type": "string", "description": "one sentence describing the fix"}},
         ["summary"]),
]

SYSTEM_PROMPT = """You are a software engineer fixing a bug ticket in a small Python project.

Your working folder contains: {files}.
Only pipeline.py may be changed. Use the Python standard library only.

Work only by calling the tools read_file, write_file, run and finish, one tool
per reply. You can make at most {max_steps} tool calls in total. Call finish
when the ticket is fixed."""


class ActionError(Exception):
    """The model's tool call could not be understood or carried out."""


# ---------------------------------------------------------------- reading tool calls

def parse_tool_call(call: dict) -> dict:
    """Turn one API tool call into an action dict such as {"action": "run"}."""
    function = call.get("function") or {}
    name = function.get("name")
    if not name:
        raise ActionError("tool call has no name")
    arguments = function.get("arguments") or "{}"
    try:
        args = json.loads(arguments, strict=False) if isinstance(arguments, str) else arguments
    except json.JSONDecodeError as error:
        raise ActionError(f"arguments for {name} are not valid JSON ({error})") from error
    if not isinstance(args, dict):
        raise ActionError(f"arguments for {name} must be a JSON object")
    return {**args, "action": name}


# ---------------------------------------------------------------- carrying out actions

def truncate(text: str, limit: int = OUTPUT_LIMIT) -> str:
    return text if len(text) <= limit else text[:limit] + f"\n... [{len(text) - limit} more characters]"


def run_submission(workspace: Path, input_text: str | None) -> str:
    """Run pipeline.py in a scratch folder (not the workspace) and describe the result."""
    with tempfile.TemporaryDirectory(prefix="agent_run_") as scratch:
        scratch = Path(scratch)
        input_path = scratch / "sample_data.csv"
        if input_text is None:
            shutil.copyfile(workspace / "sample_data.csv", input_path)
        else:
            input_path.write_text(input_text, encoding="utf-8", newline="")
        result = run_pipeline(input_path, scratch / "output.csv", workspace=workspace,
                              timeout=RUN_TIMEOUT_SECONDS)
        if result.timed_out:
            return f"timed out after {RUN_TIMEOUT_SECONDS} seconds"
        output_path = scratch / "output.csv"
        output = output_path.read_text(encoding="utf-8", errors="replace") \
            if output_path.exists() else "(no output file was written)"
    return (f"exit code: {result.exit_code}\n"
            f"stderr:\n{truncate(result.stderr) or '(empty)'}\n"
            f"output.csv:\n{truncate(output)}")


def execute(action: dict, workspace: Path) -> tuple[str, bool]:
    """Carry out one action. Returns (observation for the model, finished?)."""
    name = action["action"]
    if name == "read_file":
        path = str(action.get("path", ""))
        if path not in READABLE_FILES:
            raise ActionError(f"you can only read: {', '.join(READABLE_FILES)}")
        return truncate((workspace / path).read_text(encoding="utf-8"), 6000), False
    if name == "write_file":
        content = action.get("content")
        if not isinstance(content, str) or not content.strip():
            raise ActionError('write_file needs a non-empty "content" string')
        if len(content) > MAX_FILE_SIZE:
            raise ActionError(f"pipeline.py may be at most {MAX_FILE_SIZE} characters")
        (workspace / SUBMISSION_FILE).write_text(content, encoding="utf-8", newline="\n")
        return f"pipeline.py written ({len(content)} characters)", False
    if name == "run":
        input_text = action.get("input")
        if input_text is not None and not isinstance(input_text, str):
            raise ActionError('"input" must be a string of CSV text')
        return run_submission(workspace, input_text), False
    if name == "finish":
        return "finished", True
    raise ActionError(f"unknown tool {name!r}; use read_file, write_file, run or finish")


# ---------------------------------------------------------------- the loop

def shorten_arguments(call: dict) -> dict:
    """Replace a long tool-call argument string with a short valid JSON note."""
    arguments = call["function"].get("arguments") or ""
    if len(arguments) <= LONG_MESSAGE:
        return call
    note = json.dumps({"note": f"[shortened: {len(arguments)} characters omitted]"})
    return {**call, "function": {**call["function"], "arguments": note}}


def compact(messages: list[dict]) -> list[dict]:
    """Shorten old long messages so each request stays within free-tier token limits.

    The system prompt, the task and the most recent messages are kept in full.
    The original list is not changed.
    """
    keep_from = len(messages) - KEEP_RECENT_MESSAGES
    result = []
    for index, message in enumerate(messages):
        message = dict(message)
        if 2 <= index < keep_from:
            content = message.get("content") or ""
            if len(content) > LONG_MESSAGE:
                message["content"] = (content[:200] +
                                      f"\n... [shortened: {len(content) - 200} characters omitted]")
            if message.get("tool_calls"):
                message["tool_calls"] = [shorten_arguments(c) for c in message["tool_calls"]]
        result.append(message)
    return result


def first_message() -> str:
    instruction = (TASK_DIR / "instruction.md").read_text(encoding="utf-8")
    return ("Here is the ticket you have been assigned:\n\n" + instruction +
            "\n\nStart by reading pipeline.py.")


def run_agent(client, workspace: Path, max_steps: int = MAX_STEPS) -> dict:
    """Let the model work on the workspace. Returns the transcript as a dict.

    One step = one model reply. A reply without a tool call counts as a step
    and gets a reminder to use the tools.
    """
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT.format(
            files=", ".join(READABLE_FILES), max_steps=max_steps)},
        {"role": "user", "content": first_message()},
    ]
    steps, status = [], "step_limit"
    for step in range(1, max_steps + 1):
        remaining = max_steps - step
        try:
            reply = client.complete(compact(messages), tools=TOOLS)
        except ApiError as error:
            if not error.is_bad_tool_call:
                status = "api_failure"
                steps.append({"step": step, "api_error": str(error)})
                log.error("step %d: API failure: %s", step, error)
                break
            # The model wrote a tool call the server could not read (usually broken
            # JSON in a long write_file). That is the model's mistake, not an API
            # failure, so it costs a step and the model is told what went wrong.
            log.info("step %d: unreadable tool call", step)
            steps.append({"step": step, "actions": [
                {"action": "invalid_tool_call", "observation": str(error)}]})
            messages.append({"role": "user", "content": (
                "error: your last tool call could not be read because its arguments were "
                "not valid JSON. Inside JSON strings, escape every double quote, backslash "
                f"and newline. Please try again. ({remaining} steps left)")})
            continue

        calls = reply.get("tool_calls") or []
        assistant = {"role": "assistant", "content": reply.get("content") or ""}
        if calls:
            assistant["tool_calls"] = calls
        messages.append(assistant)
        record = {"step": step, "reasoning": reply.get("reasoning"),
                  "text": reply.get("content"), "actions": []}
        steps.append(record)

        if not calls:
            log.info("step %d: no tool call", step)
            messages.append({"role": "user", "content":
                             f"Please call one of the tools. ({remaining} steps left)"})
            continue

        done = False
        for call in calls:  # every tool call needs an answer, even if there are several
            try:
                action = parse_tool_call(call)
                observation, finished = execute(action, workspace)
                name = action["action"]
            except ActionError as error:
                observation, finished, name = f"error: {error}", False, "invalid"
            done = done or finished
            log.info("step %d: %s", step, name)
            record["actions"].append({"action": name, "observation": observation})
            messages.append({"role": "tool", "tool_call_id": call.get("id", ""),
                             "content": f"{observation}\n\n({remaining} steps left)"})
        if done:
            status = "finished"
            break
    return {"status": status, "steps": steps, "messages": messages}


def save_run(run_dir: Path, transcript: dict, workspace: Path, metadata: dict) -> None:
    run_dir.mkdir(parents=True)
    shutil.copyfile(workspace / SUBMISSION_FILE, run_dir / SUBMISSION_FILE)
    record = {**metadata, **transcript}
    (run_dir / "transcript.json").write_text(json.dumps(record, indent=2, ensure_ascii=False),
                                             encoding="utf-8", newline="\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the LLM agent on task T1.")
    parser.add_argument("--run-name", help="folder name under experiments/transcripts/")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--max-steps", type=int, default=MAX_STEPS)
    parser.add_argument("--list-models", action="store_true",
                        help="print the models your key can use and exit")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    try:
        client = GroqClient(model=args.model, temperature=0.0)
        if args.list_models:
            print("\n".join(client.list_models()))
            return 0
    except ApiError as error:
        log.error("%s", error)
        return 1

    if not args.run_name or not re.fullmatch(r"[A-Za-z0-9_-]+", args.run_name):
        parser.error("--run-name is required (letters, digits, _ and - only)")
    run_dir = TRANSCRIPTS / args.run_name
    if run_dir.exists():
        parser.error(f"{run_dir} already exists; saved runs are never overwritten")

    workspace = create_workspace(TASK_DIR / "pipeline.py")  # start from the buggy code
    started = datetime.now(timezone.utc).isoformat(timespec="seconds")
    try:
        transcript = run_agent(client, workspace, args.max_steps)
        metadata = {"kind": "agent", "model": args.model, "temperature": 0.0,
                    "max_steps": args.max_steps, "started_utc": started,
                    "api_errors": client.errors, "token_usage": client.usage}
        save_run(run_dir, transcript, workspace, metadata)
    finally:
        remove_workspace(workspace)
    log.info("status: %s after %d steps; saved to %s",
             transcript["status"], len(transcript["steps"]), run_dir)
    return 0 if transcript["status"] != "api_failure" else 2


if __name__ == "__main__":
    sys.exit(main())
