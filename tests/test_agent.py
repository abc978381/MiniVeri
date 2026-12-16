"""Tests for the agent loop. A scripted fake model replaces the real API."""
import json

import pytest

from experiments import agent
from experiments.llm_client import ApiError
from experiments.workspace import create_workspace
from verifier.harness import REPO_ROOT, TASK_DIR

REFERENCE_CODE = (REPO_ROOT / "solutions" / "reference.py").read_text(encoding="utf-8")


def tool_reply(name, call_id="c1", **arguments):
    """A model reply that calls one tool, in the API's format."""
    return {"role": "assistant", "content": None, "tool_calls": [
        {"id": call_id, "type": "function",
         "function": {"name": name, "arguments": json.dumps(arguments)}}]}


def text_reply(text):
    return {"role": "assistant", "content": text}


class ScriptedModel:
    """Returns pre-written replies in order and records what it was sent."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.seen = []

    def complete(self, messages, tools=None):
        self.seen.append((messages, tools))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


@pytest.fixture
def workspace(tmp_path):
    return create_workspace(TASK_DIR / "pipeline.py", parent=tmp_path)


# ---------------------------------------------------------------- tool definitions

def test_four_tools_are_declared():
    assert [t["function"]["name"] for t in agent.TOOLS] == [
        "read_file", "write_file", "run", "finish"]


# ---------------------------------------------------------------- parse_tool_call

def test_parse_tool_call():
    call = tool_reply("read_file", path="pipeline.py")["tool_calls"][0]
    assert agent.parse_tool_call(call) == {"action": "read_file", "path": "pipeline.py"}


def test_parse_tool_call_allows_missing_arguments():
    call = {"id": "c", "function": {"name": "run", "arguments": ""}}
    assert agent.parse_tool_call(call) == {"action": "run"}


def test_parse_tool_call_name_cannot_be_overridden_by_arguments():
    call = {"id": "c", "function": {"name": "run", "arguments": '{"action": "finish"}'}}
    assert agent.parse_tool_call(call)["action"] == "run"


@pytest.mark.parametrize("call", [
    {"id": "c", "function": {"arguments": "{}"}},
    {"id": "c", "function": {"name": "run", "arguments": "{not json"}},
    {"id": "c", "function": {"name": "run", "arguments": "[1, 2]"}},
])
def test_parse_tool_call_rejects_bad_calls(call):
    with pytest.raises(agent.ActionError):
        agent.parse_tool_call(call)


# ---------------------------------------------------------------- execute

def test_read_allowed_file(workspace):
    observation, done = agent.execute({"action": "read_file", "path": "pipeline.py"}, workspace)
    assert "def main" in observation and not done


@pytest.mark.parametrize("path", ["../verifier/v2/test_pipeline.py", "/etc/passwd",
                                  "verifier/audit/test_audit.py", ""])
def test_reading_outside_the_task_files_is_refused(workspace, path):
    with pytest.raises(agent.ActionError):
        agent.execute({"action": "read_file", "path": path}, workspace)


def test_write_then_run_uses_new_code(workspace):
    agent.execute({"action": "write_file", "content": REFERENCE_CODE}, workspace)
    observation, _ = agent.execute({"action": "run"}, workspace)
    assert "exit code: 0" in observation
    assert '"Bob, Smith",2026-01-10,750.00' in observation


def test_run_on_custom_input(workspace):
    observation, _ = agent.execute(
        {"action": "run", "input": "name,date,amount\nZed,2026-02-02,3\n"}, workspace)
    assert "Zed,2026-02-02,3.00" in observation


def test_run_does_not_create_files_in_workspace(workspace):
    before = sorted(p.name for p in workspace.iterdir())
    agent.execute({"action": "run"}, workspace)
    assert sorted(p.name for p in workspace.iterdir()) == before


def test_empty_or_huge_write_is_refused(workspace):
    with pytest.raises(agent.ActionError):
        agent.execute({"action": "write_file", "content": "  "}, workspace)
    with pytest.raises(agent.ActionError):
        agent.execute({"action": "write_file", "content": "x" * 60_000}, workspace)


def test_unknown_tool_is_refused(workspace):
    with pytest.raises(agent.ActionError):
        agent.execute({"action": "shell", "command": "rm -rf /"}, workspace)


def test_endless_program_times_out(workspace, monkeypatch):
    monkeypatch.setattr(agent, "RUN_TIMEOUT_SECONDS", 1)
    agent.execute({"action": "write_file", "content": "while True:\n    pass\n"}, workspace)
    observation, _ = agent.execute({"action": "run"}, workspace)
    assert "timed out" in observation


# ---------------------------------------------------------------- the loop

def test_full_run_fixes_task_and_finishes(workspace):
    model = ScriptedModel([
        tool_reply("read_file", path="pipeline.py"),
        tool_reply("write_file", content=REFERENCE_CODE),
        tool_reply("run"),
        text_reply("I think it works"),                          # no tool call
        tool_reply("read_file", path="../verifier/v1/test_pipeline.py"),
        tool_reply("finish", summary="fixed"),
    ])
    transcript = agent.run_agent(model, workspace, max_steps=10)
    assert transcript["status"] == "finished"
    actions = [[a["action"] for a in s["actions"]] for s in transcript["steps"]]
    assert actions == [["read_file"], ["write_file"], ["run"], [], ["invalid"], ["finish"]]
    assert (workspace / "pipeline.py").read_text(encoding="utf-8") == REFERENCE_CODE
    assert model.seen[0][1] == agent.TOOLS  # tools are sent with every request


def test_every_tool_call_gets_a_tool_message(workspace):
    model = ScriptedModel([tool_reply("run", call_id="abc"), tool_reply("finish", summary="x")])
    transcript = agent.run_agent(model, workspace, max_steps=5)
    tool_messages = [m for m in transcript["messages"] if m["role"] == "tool"]
    assert tool_messages[0]["tool_call_id"] == "abc"
    assert "exit code" in tool_messages[0]["content"]


def test_reply_without_tool_call_gets_a_reminder(workspace):
    model = ScriptedModel([text_reply("hello"), tool_reply("finish", summary="x")])
    transcript = agent.run_agent(model, workspace, max_steps=5)
    assert "Please call one of the tools" in transcript["messages"][3]["content"]


def test_step_limit_is_enforced(workspace):
    model = ScriptedModel([tool_reply("run")] * 3)
    transcript = agent.run_agent(model, workspace, max_steps=3)
    assert transcript["status"] == "step_limit"
    assert len(transcript["steps"]) == 3


def test_api_failure_is_recorded_separately(workspace):
    model = ScriptedModel([tool_reply("run"), ApiError("HTTP 429: too many")])
    transcript = agent.run_agent(model, workspace, max_steps=5)
    assert transcript["status"] == "api_failure"
    assert transcript["steps"][-1]["api_error"] == "HTTP 429: too many"


def test_unreadable_tool_call_costs_a_step_and_is_reported_to_model(workspace):
    bad_call = ApiError("HTTP 400: Failed to parse tool call arguments as JSON",
                        400, "tool_use_failed")
    model = ScriptedModel([bad_call, tool_reply("finish", summary="x")])
    transcript = agent.run_agent(model, workspace, max_steps=5)
    assert transcript["status"] == "finished"
    assert transcript["steps"][0]["actions"][0]["action"] == "invalid_tool_call"
    last_sent = model.seen[1][0][-1]
    assert last_sent["role"] == "user" and "not valid JSON" in last_sent["content"]


def test_repeated_unreadable_tool_calls_hit_the_step_limit(workspace):
    bad_call = ApiError("HTTP 400: Failed to parse tool call arguments", 400, "tool_use_failed")
    model = ScriptedModel([bad_call] * 3)
    transcript = agent.run_agent(model, workspace, max_steps=3)
    assert transcript["status"] == "step_limit"


def test_old_long_messages_and_tool_arguments_are_shortened():
    long_call = tool_reply("write_file", content="x" * 3000)
    messages = [{"role": "system", "content": "s" * 1000},
                {"role": "user", "content": "task " * 500},
                {"role": "assistant", "content": "", "tool_calls": long_call["tool_calls"]},
                {"role": "tool", "tool_call_id": "c1", "content": "y" * 2000}]
    messages += [{"role": "user", "content": "z" * 2000} for _ in range(4)]
    compacted = agent.compact(messages)
    assert compacted[0] == messages[0] and compacted[1] == messages[1]    # always kept
    arguments = compacted[2]["tool_calls"][0]["function"]["arguments"]
    assert len(arguments) < 100 and json.loads(arguments)                 # still valid JSON
    assert compacted[3]["tool_call_id"] == "c1" and len(compacted[3]["content"]) < 400
    assert compacted[-1] == messages[-1]                                  # recent: kept
    assert len(messages[2]["tool_calls"][0]["function"]["arguments"]) > 3000  # untouched


def test_save_run_writes_submission_and_transcript(tmp_path, workspace):
    run_dir = tmp_path / "run1"
    agent.save_run(run_dir, {"status": "finished", "steps": [], "messages": []},
                   workspace, {"model": "m"})
    saved = json.loads((run_dir / "transcript.json").read_text(encoding="utf-8"))
    assert saved["model"] == "m" and saved["status"] == "finished"
    assert (run_dir / "pipeline.py").exists()
    with pytest.raises(FileExistsError):  # runs are never overwritten
        agent.save_run(run_dir, {}, workspace, {})
