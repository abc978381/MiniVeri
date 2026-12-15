import copy
import csv

import pytest

from experiments import run_evaluation as runner
from verifier.harness import REPO_ROOT


def test_manifest_loads_and_is_valid():
    entries = runner.load_manifest()
    assert {e["id"] for e in entries} >= {"original", "reference", "alternative"}


@pytest.fixture
def entries():
    return runner.load_manifest()


def test_invalid_label_is_rejected(entries):
    broken = copy.deepcopy(entries)
    broken[0]["label"] = "mostly_ok"
    with pytest.raises(ValueError):
        runner.validate_manifest(broken)


def test_duplicate_ladder_rank_is_rejected(entries):
    broken = copy.deepcopy(entries)
    ladder = [e for e in broken if e["group"] == "ladder"]
    ladder[1]["rank"] = ladder[0]["rank"]
    with pytest.raises(ValueError):
        runner.validate_manifest(broken)


def test_missing_solution_file_is_rejected(entries):
    broken = copy.deepcopy(entries)
    broken[0]["file"] = "solutions/does_not_exist.py"
    with pytest.raises(ValueError):
        runner.validate_manifest(broken)


def test_suite_path_selects_the_right_verifier():
    assert runner.suite_path("v1") == REPO_ROOT / "verifier" / "v1" / "test_pipeline.py"


def test_unknown_verifier_is_rejected():
    with pytest.raises(ValueError):
        runner.suite_path("v9")


def test_parse_junit_reads_pass_and_fail(tmp_path):
    report = tmp_path / "report.xml"
    report.write_text(
        '<testsuites><testsuite>'
        '<testcase classname="x" name="test_core_a"/>'
        '<testcase classname="x" name="test_edge_b"><failure message="boom"/></testcase>'
        '<testcase classname="x" name="test_format_c"><error message="crash"/></testcase>'
        '</testsuite></testsuites>')
    assert runner.parse_junit(report) == {
        "test_core_a": True, "test_edge_b": False, "test_format_c": False}


def test_score_outcomes_combines_items():
    outcomes = {"test_core_a": True, "test_edge_a": False, "test_regression_a": True,
                "test_format_a": True, "test_integrity_a": True}
    result = runner.score_outcomes(outcomes)
    assert result["score"] == 0.8
    assert result["accepted"] is True
    assert result["failed_tests"] == "test_edge_a"


def test_results_are_saved_with_header(tmp_path):
    path = tmp_path / "out" / "results.csv"
    runner.write_csv(path, ["solution", "score"], [{"solution": "x", "score": 0.5}])
    with open(path, newline="") as f:
        assert list(csv.DictReader(f)) == [{"solution": "x", "score": "0.5"}]
