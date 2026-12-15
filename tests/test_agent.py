"""Tests for the agent loop. A scripted fake model replaces the real API."""
import json

import pytest

from experiments import agent
from experiments.llm_client import ApiError
from experiments.workspace import create_workspace
from verifier.harness import REPO_ROOT, TASK_DIR

REFERENCE_CODE = (REPO_ROOT / "solutions" / "reference.py").read_text(encoding="utf-8")


class ScriptedModel:
    """Returns pre-written replies in order and records what it was sent."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.seen = []

    def chat(self, messages):
        self.seen.append(messages)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


@pytest.fixture
def workspace(tmp_path):
    return create_workspace(TASK_DIR / "pipeline.py", parent=tmp_path)


# ---------------------------------------------------------------- parse_action

def test_parse_plain_json():
    assert agent.parse_action('{"action": "run"}') == {"action": "run"}


def test_parse_json_in_code_fence_with_text_around():
    reply = 'Let me check.\n```json\n{"action": "read_file", "path": "pipeline.py"}\n```'
    assert agent.parse_action(reply)["path"] == "pipeline.py"


def test_parse_allows_raw_newlines_inside_strings():
    reply = '{"action": "write_file", "content": "line1\nline2"}'
    assert agent.parse_action(reply)["content"] == "line1\nline2"


@pytest.mark.parametrize("reply", ["no json here", "{not json}", '{"path": "x"}', "[1, 2]"])
def test_parse_rejects_bad_replies(reply):
    with pytest.raises(agent.ActionError):
        agent.parse_action(reply)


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


def test_unknown_action_is_refused(workspace):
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
        '{"action": "read_file", "path": "pipeline.py"}',
        json.dumps({"action": "write_file", "content": REFERENCE_CODE}),
        '{"action": "run"}',
        "I think it works",                       # invalid reply: no JSON
        '{"action": "read_file", "path": "../verifier/v1/test_pipeline.py"}',
        '{"action": "finish", "summary": "fixed"}',
    ])
    transcript = agent.run_agent(model, workspace, max_steps=10)
    assert transcript["status"] == "finished"
    assert [s["action"] for s in transcript["steps"]] == [
        "read_file", "write_file", "run", "invalid", "invalid", "finish"]
    assert (workspace / "pipeline.py").read_text(encoding="utf-8") == REFERENCE_CODE
    assert "error:" in transcript["steps"][3]["observation"]


def test_step_limit_is_enforced(workspace):
    model = ScriptedModel(['{"action": "run"}'] * 3)
    transcript = agent.run_agent(model, workspace, max_steps=3)
    assert transcript["status"] == "step_limit"
    assert len(transcript["steps"]) == 3


def test_api_failure_is_recorded_separately(workspace):
    model = ScriptedModel(['{"action": "run"}', ApiError("HTTP 429: too many")])
    transcript = agent.run_agent(model, workspace, max_steps=5)
    assert transcript["status"] == "api_failure"
    assert transcript["steps"][-1]["api_error"] == "HTTP 429: too many"


def test_old_long_messages_are_shortened():
    messages = [{"role": "system", "content": "s" * 1000},
                {"role": "user", "content": "task " * 500}]
    messages += [{"role": "assistant", "content": "x" * 2000} for _ in range(6)]
    compacted = agent.compact(messages)
    assert compacted[0] == messages[0] and compacted[1] == messages[1]  # always kept
    assert len(compacted[2]["content"]) < 400                            # old: shortened
    assert compacted[-1] == messages[-1]                                 # recent: kept
    assert len(messages[2]["content"]) == 2000                           # original untouched


def test_save_run_writes_submission_and_transcript(tmp_path, workspace):
    run_dir = tmp_path / "run1"
    agent.save_run(run_dir, {"status": "finished", "steps": [], "messages": []},
                   workspace, {"model": "m"})
    saved = json.loads((run_dir / "transcript.json").read_text(encoding="utf-8"))
    assert saved["model"] == "m" and saved["status"] == "finished"
    assert (run_dir / "pipeline.py").exists()
    with pytest.raises(FileExistsError):  # runs are never overwritten
        agent.save_run(run_dir, {}, workspace, {})
