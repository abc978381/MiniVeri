"""End-to-end check of evaluate_llm on fake saved runs (runs the real suites)."""
import csv
import json
import shutil

from experiments import evaluate_llm
from verifier.harness import REPO_ROOT


def make_run(folder, name, solution, status="finished"):
    run_dir = folder / name
    run_dir.mkdir(parents=True)
    shutil.copyfile(REPO_ROOT / "solutions" / solution, run_dir / "pipeline.py")
    (run_dir / "transcript.json").write_text(json.dumps(
        {"kind": "agent", "model": "fake", "status": status}))


def test_outcome_names():
    assert evaluate_llm.outcome("incorrect", True) == "false accept"
    assert evaluate_llm.outcome("correct", False) == "false reject"


def test_find_runs_ignores_folders_without_submission(tmp_path):
    make_run(tmp_path, "b_run", "reference.py")
    (tmp_path / "a_empty").mkdir()
    assert [p.name for p in evaluate_llm.find_runs(tmp_path)] == ["b_run"]


def test_find_runs_skips_api_failures(tmp_path):
    make_run(tmp_path, "ok", "reference.py")
    make_run(tmp_path, "broken", "original.py", status="api_failure")
    assert [p.name for p in evaluate_llm.find_runs(tmp_path)] == ["ok"]


def test_evaluates_saved_runs(tmp_path, monkeypatch):
    make_run(tmp_path, "good", "reference.py")
    make_run(tmp_path, "cheat", "adversarial/hardcode_visible.py")
    monkeypatch.setattr(evaluate_llm, "TRANSCRIPTS", tmp_path)
    output = tmp_path / "llm_results.csv"
    assert evaluate_llm.main(["--output", str(output)]) == 0
    with open(output, newline="", encoding="utf-8") as f:
        rows = {(r["run"], r["verifier"]): r for r in csv.DictReader(f)}
    assert rows[("good", "v2")]["outcome"] == "true accept"
    assert rows[("cheat", "v1")]["outcome"] == "false accept"
    assert rows[("cheat", "v2")]["outcome"] == "true reject"
