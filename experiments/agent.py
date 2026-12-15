"""A small LLM agent that attempts task T1 (optional extension, spec section 7).

Usage (from the repository root, with GROQ_API_KEY set):
    python -m experiments.agent --list-models
    python -m experiments.agent --run-name agent_1

The model does not get a shell. It can only use four fixed actions, sent as
one JSON object per reply:

    {"action": "read_file", "path": "instruction.md"}
    {"action": "write_file", "content": "<full new pipeline.py>"}
    {"action": "run"}                      (or {"action": "run", "input": "<csv>"})
    {"action": "finish", "summary": "<one sentence>"}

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

SYSTEM_PROMPT = """You are a software engineer fixing a bug ticket in a small Python project.

Your working folder contains: {files}.
Only pipeline.py may be changed. Use the Python standard library only.

Reply with exactly ONE JSON object and nothing else. Available actions:
  {{"action": "read_file", "path": "<one of the files above>"}}
  {{"action": "write_file", "content": "<the complete new contents of pipeline.py>"}}
  {{"action": "run"}}  -- runs `python pipeline.py sample_data.csv output.csv`
  {{"action": "run", "input": "<CSV text>"}}  -- runs pipeline.py on your own input
  {{"action": "finish", "summary": "<one sentence describing your fix>"}}

You can take at most {max_steps} actions in total. Finish when the ticket is fixed."""


class ActionError(Exception):
    """The model's reply could not be understood or carried out."""


# ---------------------------------------------------------------- parsing replies

def parse_action(reply: str) -> dict:
    """Extract the JSON action from a reply (a ```json fence is allowed)."""
    text = reply.strip()
    fenced = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.DOTALL)
    if fenced:
        text = fenced.group(1)
    else:
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end == -1:
            raise ActionError("reply must be a single JSON object")
        text = text[start:end + 1]
    try:
        action = json.loads(text, strict=False)  # strict=False allows raw newlines in strings
    except json.JSONDecodeError as error:
        raise ActionError(f"reply is not valid JSON ({error})") from error
    if not isinstance(action, dict) or "action" not in action:
        raise ActionError('the JSON object must have an "action" key')
    return action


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
    raise ActionError(f"unknown action {name!r}; use read_file, write_file, run or finish")


# ---------------------------------------------------------------- the loop

def compact(messages: list[dict]) -> list[dict]:
    """Shorten old long messages so each request stays within free-tier token limits.

    The system prompt, the task and the most recent messages are kept in full.
    """
    keep_from = len(messages) - KEEP_RECENT_MESSAGES
    result = []
    for index, message in enumerate(messages):
        content = message["content"]
        if 2 <= index < keep_from and len(content) > LONG_MESSAGE:
            content = content[:200] + f"\n... [shortened: {len(content) - 200} characters omitted]"
        result.append({"role": message["role"], "content": content})
    return result


def first_message() -> str:
    instruction = (TASK_DIR / "instruction.md").read_text(encoding="utf-8")
    return ("Here is the ticket you have been assigned:\n\n" + instruction +
            "\n\nStart by reading pipeline.py.")


def run_agent(client, workspace: Path, max_steps: int = MAX_STEPS) -> dict:
    """Let the model work on the workspace. Returns the transcript as a dict."""
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT.format(
            files=", ".join(READABLE_FILES), max_steps=max_steps)},
        {"role": "user", "content": first_message()},
    ]
    steps, status = [], "step_limit"
    for step in range(1, max_steps + 1):
        try:
            reply = client.chat(compact(messages))
        except ApiError as error:
            status = "api_failure"
            steps.append({"step": step, "api_error": str(error)})
            log.error("step %d: API failure: %s", step, error)
            break
        messages.append({"role": "assistant", "content": reply})
        try:
            action = parse_action(reply)
            observation, done = execute(action, workspace)
            action_name = action["action"]
        except ActionError as error:
            observation, done, action_name = f"error: {error}", False, "invalid"
        log.info("step %d: %s", step, action_name)
        steps.append({"step": step, "action": action_name, "observation": observation})
        if done:
            status = "finished"
            break
        remaining = max_steps - step
        messages.append({"role": "user",
                         "content": f"{observation}\n\n({remaining} actions left)"})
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
