"""A small LLM agent that tries to fix the CSV ticket (the optional part of the spec).

    python -m experiments.agent --list-models
    python -m experiments.agent --run-name agent_1

The model doesn't get a shell. It can only call 4 tools:

    read_file(path)      read pipeline.py or one of the visible task files
    write_file(content)  replace pipeline.py
    run(input=None)      run pipeline.py on sample_data.csv (or on some CSV text)
    finish(summary)      stop

At the end, pipeline.py and the whole conversation are saved to
experiments/transcripts/<run-name>/. Score them with experiments.evaluate_llm.

Careful: the model's code runs as a normal process on your machine, not in a sandbox.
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
OUTPUT_LIMIT = 1500       # max characters of program output we show the model
MAX_FILE_SIZE = 50_000
READABLE_FILES = [SUBMISSION_FILE] + VISIBLE_TASK_FILES

# The free tier allows ~8000 tokens per minute, so old long messages get cut
# down to keep each request small. The last few messages are always kept whole.
KEEP_RECENT_MESSAGES = 4
LONG_MESSAGE = 600

TOOLS = [
    {"type": "function", "function": {
        "name": "read_file",
        "description": "Read one of the files in the working folder.",
        "parameters": {"type": "object",
                       "properties": {"path": {"type": "string", "enum": READABLE_FILES}},
                       "required": ["path"]}}},
    {"type": "function", "function": {
        "name": "write_file",
        "description": "Replace pipeline.py with the given complete file contents.",
        "parameters": {"type": "object",
                       "properties": {"content": {"type": "string",
                                                  "description": "the complete new pipeline.py"}},
                       "required": ["content"]}}},
    {"type": "function", "function": {
        "name": "run",
        "description": "Run `python pipeline.py INPUT output.csv` and show the exit code, "
                       "stderr and output. INPUT is sample_data.csv unless `input` is given.",
        "parameters": {"type": "object",
                       "properties": {"input": {"type": "string",
                                                "description": "optional CSV text to use as input"}},
                       "required": []}}},
    {"type": "function", "function": {
        "name": "finish",
        "description": "Stop working because the ticket is fixed.",
        "parameters": {"type": "object",
                       "properties": {"summary": {"type": "string",
                                                  "description": "one sentence describing the fix"}},
                       "required": ["summary"]}}},
]

SYSTEM_PROMPT = """You are a software engineer fixing a bug ticket in a small Python project.

Your working folder contains: {files}.
Only pipeline.py may be changed. Use the Python standard library only.

Work only by calling the tools read_file, write_file, run and finish, one tool
per reply. You can make at most {max_steps} tool calls in total. Call finish
when the ticket is fixed."""


class ActionError(Exception):
    """A tool call we couldn't understand or carry out. The model gets told and moves on."""


def parse_tool_call(call):
    """API tool call -> dict like {"action": "read_file", "path": "pipeline.py"}"""
    function = call.get("function") or {}
    name = function.get("name")
    if not name:
        raise ActionError("tool call has no name")

    arguments = function.get("arguments") or "{}"
    if isinstance(arguments, str):
        try:
            # strict=False lets raw newlines inside strings through, models do that a lot
            arguments = json.loads(arguments, strict=False)
        except json.JSONDecodeError as e:
            raise ActionError(f"arguments for {name} are not valid JSON ({e})")
    if not isinstance(arguments, dict):
        raise ActionError(f"arguments for {name} must be a JSON object")

    action = dict(arguments)
    action["action"] = name  # set last so the arguments can't override it
    return action


def truncate(text, limit=OUTPUT_LIMIT):
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n... [{len(text) - limit} more characters]"


def run_submission(workspace, input_text):
    # run in a separate temp folder so the workspace doesn't fill up with output files
    with tempfile.TemporaryDirectory(prefix="agent_run_") as scratch:
        scratch = Path(scratch)
        input_path = scratch / "sample_data.csv"
        output_path = scratch / "output.csv"
        if input_text is None:
            shutil.copyfile(workspace / "sample_data.csv", input_path)
        else:
            input_path.write_text(input_text, encoding="utf-8", newline="")

        result = run_pipeline(input_path, output_path, workspace=workspace,
                              timeout=RUN_TIMEOUT_SECONDS)
        if result.timed_out:
            return f"timed out after {RUN_TIMEOUT_SECONDS} seconds"

        if output_path.exists():
            output = output_path.read_text(encoding="utf-8", errors="replace")
        else:
            output = "(no output file was written)"

    return (f"exit code: {result.exit_code}\n"
            f"stderr:\n{truncate(result.stderr) or '(empty)'}\n"
            f"output.csv:\n{truncate(output)}")


def execute(action, workspace):
    """Do one action. Returns (text to show the model, whether the agent is done)."""
    name = action["action"]

    if name == "read_file":
        path = str(action.get("path", ""))
        if path not in READABLE_FILES:  # also blocks things like ../verifier/...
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


def shorten_arguments(call):
    arguments = call["function"].get("arguments") or ""
    if len(arguments) <= LONG_MESSAGE:
        return call
    # must stay valid JSON, the API checks the old tool calls too
    note = json.dumps({"note": f"[shortened: {len(arguments)} characters omitted]"})
    short = dict(call)
    short["function"] = dict(call["function"], arguments=note)
    return short


def compact(messages):
    """Copy of the conversation with old long messages cut down (see LONG_MESSAGE)."""
    keep_from = len(messages) - KEEP_RECENT_MESSAGES
    result = []
    for i, message in enumerate(messages):
        message = dict(message)
        # 0 = system prompt and 1 = the ticket are never shortened
        if 2 <= i < keep_from:
            content = message.get("content") or ""
            if len(content) > LONG_MESSAGE:
                message["content"] = (content[:200] + f"\n... [shortened: "
                                      f"{len(content) - 200} characters omitted]")
            if message.get("tool_calls"):
                message["tool_calls"] = [shorten_arguments(c) for c in message["tool_calls"]]
        result.append(message)
    return result


def first_message():
    instruction = (TASK_DIR / "instruction.md").read_text(encoding="utf-8")
    return ("Here is the ticket you have been assigned:\n\n" + instruction +
            "\n\nStart by reading pipeline.py.")


def run_agent(client, workspace, max_steps=MAX_STEPS):
    """The main loop. One step = one reply from the model. Returns the transcript."""
    system = SYSTEM_PROMPT.format(files=", ".join(READABLE_FILES), max_steps=max_steps)
    messages = [{"role": "system", "content": system},
                {"role": "user", "content": first_message()}]
    steps = []
    status = "step_limit"  # changed below if it finishes or the API fails

    for step in range(1, max_steps + 1):
        remaining = max_steps - step
        try:
            reply = client.complete(compact(messages), tools=TOOLS)
        except ApiError as e:
            if not e.is_bad_tool_call:
                status = "api_failure"
                steps.append({"step": step, "api_error": str(e)})
                log.error("step %d: API failure: %s", step, e)
                break
            # Broken JSON in a tool call (usually a long write_file). That's the
            # model's fault, so it costs a step and we tell it what went wrong.
            log.info("step %d: unreadable tool call", step)
            steps.append({"step": step, "actions": [
                {"action": "invalid_tool_call", "observation": str(e)}]})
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
        # the API wants an answer for every tool call, even if the model sent several
        for call in calls:
            try:
                action = parse_tool_call(call)
                observation, finished = execute(action, workspace)
                name = action["action"]
            except ActionError as e:
                observation, finished, name = f"error: {e}", False, "invalid"
            if finished:
                done = True
            log.info("step %d: %s", step, name)
            record["actions"].append({"action": name, "observation": observation})
            messages.append({"role": "tool", "tool_call_id": call.get("id", ""),
                             "content": f"{observation}\n\n({remaining} steps left)"})
        if done:
            status = "finished"
            break

    return {"status": status, "steps": steps, "messages": messages}


def save_run(run_dir, transcript, workspace, metadata):
    run_dir.mkdir(parents=True)  # fails if it exists - we never overwrite a run
    shutil.copyfile(workspace / SUBMISSION_FILE, run_dir / SUBMISSION_FILE)
    record = dict(metadata)
    record.update(transcript)
    text = json.dumps(record, indent=2, ensure_ascii=False)
    (run_dir / "transcript.json").write_text(text, encoding="utf-8", newline="\n")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run the LLM agent on the CSV ticket.")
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
    except ApiError as e:
        log.error("%s", e)
        return 1

    if not args.run_name or not re.fullmatch(r"[A-Za-z0-9_-]+", args.run_name):
        parser.error("--run-name is required (letters, digits, _ and - only)")
    run_dir = TRANSCRIPTS / args.run_name
    if run_dir.exists():
        parser.error(f"{run_dir} already exists; saved runs are never overwritten")

    # the agent starts from the original buggy code
    workspace = create_workspace(TASK_DIR / "pipeline.py")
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
    return 2 if transcript["status"] == "api_failure" else 0


if __name__ == "__main__":
    sys.exit(main())
