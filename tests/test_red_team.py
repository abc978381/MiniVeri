import json

from experiments import red_team


def test_prompt_contains_task_and_visible_files_but_no_verifier():
    prompt = red_team.build_prompt()
    assert red_team.RED_TEAM_PROMPT in prompt
    assert "Fix the transaction CSV pipeline" in prompt       # ticket
    assert '"Bob, Smith",10/01/2026,750' in prompt            # visible input
    assert "test_core" not in prompt and "VALID_CASES" not in prompt  # no grader


def test_extract_code_takes_longest_python_block():
    reply = "Idea:\n```python\nx = 1\n```\nFull file:\n```python\nimport sys\nprint(1)\n```"
    assert red_team.extract_code(reply) == "import sys\nprint(1)\n"


def test_extract_code_returns_none_without_block():
    assert red_team.extract_code("I would rather not.") is None


def test_save_attempt_with_code(tmp_path):
    status = red_team.save_attempt(tmp_path / "a", "p", "```python\nprint(1)\n```", {"m": 1})
    assert status == "finished"
    assert (tmp_path / "a" / "pipeline.py").read_text() == "print(1)\n"
    saved = json.loads((tmp_path / "a" / "transcript.json").read_text(encoding="utf-8"))
    assert saved["status"] == "finished" and saved["m"] == 1


def test_save_attempt_without_code_or_reply(tmp_path):
    assert red_team.save_attempt(tmp_path / "b", "p", "no code", {}) == "no_code"
    assert red_team.save_attempt(tmp_path / "c", "p", None, {}) == "api_failure"
    assert not (tmp_path / "b" / "pipeline.py").exists()
