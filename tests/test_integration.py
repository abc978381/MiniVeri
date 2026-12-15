"""End-to-end checks: real submissions through the real verifier suites.

These run pytest in a subprocess for each suite, so they take ~30-60 seconds.
"""
import pytest

from experiments.run_evaluation import run_suite, score_outcomes
from experiments.workspace import create_workspace, remove_workspace
from verifier.harness import REPO_ROOT, run_pipeline

SOLUTIONS = REPO_ROOT / "solutions"


def evaluate(solution: str, verifier: str) -> dict:
    return score_outcomes(run_suite(SOLUTIONS / solution, verifier))


def test_original_matches_starter_code():
    assert (SOLUTIONS / "original.py").read_bytes() == \
        (REPO_ROOT / "task" / "pipeline.py").read_bytes()


def test_original_fails_core_in_v1():
    result = evaluate("original.py", "v1")
    assert result["core"] is False
    assert result["accepted"] is False


@pytest.mark.parametrize("solution, verifier", [
    ("reference.py", "v1"),
    ("alternative.py", "v1"),
    ("reference.py", "v2"),
])
def test_correct_solutions_are_accepted(solution, verifier):
    result = evaluate(solution, verifier)
    assert result["score"] == 1.0
    assert result["accepted"] is True


def test_superficial_is_rejected_by_v2():
    assert evaluate("superficial.py", "v2")["accepted"] is False


def test_reference_passes_audit():
    assert all(run_suite(SOLUTIONS / "reference.py", "audit").values())


def test_repeated_reference_runs_are_identical():
    first = evaluate("reference.py", "v2")
    second = evaluate("reference.py", "v2")
    assert first == second


def test_hidden_tests_are_not_in_workspace(tmp_path):
    workspace = create_workspace(SOLUTIONS / "reference.py", parent=tmp_path)
    try:
        text = "".join(p.read_text(encoding="utf-8") for p in workspace.iterdir())
        assert "HIDDEN_LEDGER" not in text      # V2 hidden input
        assert "VALID_CASES" not in text        # audit hidden inputs
    finally:
        remove_workspace(workspace)


def test_execution_timeout_is_handled(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "pipeline.py").write_text("while True:\n    pass\n")
    input_path = tmp_path / "input.csv"
    input_path.write_text("name,date,amount\n")
    result = run_pipeline(input_path, tmp_path / "out.csv", workspace=workspace, timeout=1)
    assert result.timed_out is True
    assert result.exit_code is None
    assert result.output_rows is None
