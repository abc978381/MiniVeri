"""Runs every submission in the manifest through the verifiers.

    python -m experiments.run_evaluation
    python -m experiments.run_evaluation --verifiers v1 audit --output experiments/results_v1.csv

For each submission the audit runs once, then each verifier runs in its own
fresh workspace and gets scored. Output is one row per (submission, verifier).
Afterwards the reference is re-run a few times to check repeatability.
"""
import argparse
import csv
import logging
import os
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

import yaml

from experiments.workspace import create_workspace, remove_workspace
from verifier.harness import REPO_ROOT, WORKSPACE_ENV
from verifier.scoring import CATEGORIES, is_accepted, item_results, rubric_score

log = logging.getLogger("miniveri")

SUITES = {
    "v1": "verifier/v1/test_pipeline.py",
    "v2": "verifier/v2/test_pipeline.py",
    "audit": "verifier/audit/test_audit.py",
}
MANIFEST = REPO_ROOT / "solutions" / "manifest.yaml"
SUITE_TIMEOUT_SECONDS = 600

RESULT_COLUMNS = (["solution", "group", "rank", "label", "failure_category", "verifier"]
                  + CATEGORIES
                  + ["score", "accepted", "tests_passed", "tests_total", "failed_tests",
                     "audit_pass", "audit_failed_tests"])
REPEAT_COLUMNS = ["solution", "verifier", "run", "score", "accepted", "failed_tests"]


def load_manifest(path=MANIFEST):
    with open(path, encoding="utf-8") as f:
        entries = yaml.safe_load(f)["solutions"]
    validate_manifest(entries)
    return entries


def validate_manifest(entries):
    ids = [e["id"] for e in entries]
    if len(ids) != len(set(ids)):
        raise ValueError("solution ids must be unique")

    for e in entries:
        name = e["id"]
        if e["label"] not in ("correct", "incorrect"):
            raise ValueError(f"{name}: label must be correct or incorrect")
        if e["group"] not in ("ladder", "alternative", "adversarial"):
            raise ValueError(f"{name}: unknown group {e['group']!r}")
        if e["group"] != "ladder" and e["rank"] is not None:
            raise ValueError(f"{name}: only ladder solutions have a rank")
        if e["label"] == "incorrect" and not e.get("failure_category"):
            raise ValueError(f"{name}: incorrect solutions need a failure_category")
        if not (REPO_ROOT / e["file"]).is_file():
            raise ValueError(f"{name}: file {e['file']} does not exist")

    ranks = sorted(e["rank"] for e in entries if e["group"] == "ladder")
    if ranks != [0, 1, 2, 3, 4]:
        raise ValueError(f"ladder ranks must be 0-4, got {ranks}")


def suite_path(verifier):
    if verifier not in SUITES:
        raise ValueError(f"unknown verifier {verifier!r}; choose from {sorted(SUITES)}")
    path = REPO_ROOT / SUITES[verifier]
    if not path.is_file():
        raise FileNotFoundError(f"suite for {verifier} not found: {path}")
    return path


def parse_junit(xml_path):
    """pytest's --junitxml report -> {test name: passed}"""
    outcomes = {}
    for case in ET.parse(xml_path).getroot().iter("testcase"):
        failed = any(child.tag in ("failure", "error", "skipped") for child in case)
        outcomes[case.get("name")] = not failed
    return outcomes


def run_suite(solution_file: Path, verifier: str) -> dict[str, bool]:
    """Run one test suite on one submission (fresh workspace each time)."""
    suite = suite_path(verifier)
    workspace = create_workspace(solution_file)

    with tempfile.TemporaryDirectory(prefix="report_") as report_dir:
        xml_path = Path(report_dir) / "report.xml"
        command = [sys.executable, "-m", "pytest", str(suite), "-q",
                   "-p", "no:cacheprovider", f"--junitxml={xml_path}"]
        env = os.environ.copy()
        env[WORKSPACE_ENV] = str(workspace)
        try:
            subprocess.run(command, cwd=REPO_ROOT, env=env, capture_output=True,
                           text=True, timeout=SUITE_TIMEOUT_SECONDS)
        finally:
            remove_workspace(workspace)

        if not xml_path.exists():
            raise RuntimeError(f"pytest produced no report for {solution_file} / {verifier}")
        outcomes = parse_junit(xml_path)

    if not outcomes:
        raise RuntimeError(f"no tests were collected from {suite}")
    return outcomes


def failed_names(outcomes):
    return ";".join(name for name, passed in outcomes.items() if not passed)


def score_outcomes(outcomes):
    items = item_results(outcomes)
    score = rubric_score(items)
    result = dict(items)
    result["score"] = score
    result["accepted"] = is_accepted(items, score)
    result["tests_passed"] = sum(outcomes.values())
    result["tests_total"] = len(outcomes)
    result["failed_tests"] = failed_names(outcomes)
    return result


def evaluate_solution(entry, verifiers, with_audit):
    solution_file = REPO_ROOT / entry["file"]

    audit_pass, audit_failed = "", ""
    if with_audit:
        outcomes = run_suite(solution_file, "audit")
        audit_pass = all(outcomes.values())
        audit_failed = failed_names(outcomes)
        if audit_pass != (entry["label"] == "correct"):
            log.warning("audit disagrees with label for %s (label=%s, audit_pass=%s)",
                        entry["id"], entry["label"], audit_pass)

    rows = []
    for verifier in verifiers:
        row = score_outcomes(run_suite(solution_file, verifier))
        log.info("%-17s %-3s score=%.2f accepted=%s", entry["id"], verifier,
                 row["score"], row["accepted"])
        row["solution"] = entry["id"]
        row["group"] = entry["group"]
        row["rank"] = entry["rank"]
        row["label"] = entry["label"]
        row["failure_category"] = entry["failure_category"]
        row["verifier"] = verifier
        row["audit_pass"] = audit_pass
        row["audit_failed_tests"] = audit_failed
        rows.append(row)
    return rows


def check_repeatability(entry, verifiers, repeats):
    rows = []
    for verifier in verifiers:
        for run in range(1, repeats + 1):
            result = score_outcomes(run_suite(REPO_ROOT / entry["file"], verifier))
            rows.append({"solution": entry["id"], "verifier": verifier, "run": run,
                         "score": result["score"], "accepted": result["accepted"],
                         "failed_tests": result["failed_tests"]})
    return rows


def write_csv(path, columns, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=columns, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run the submissions through the verifiers.")
    parser.add_argument("--verifiers", nargs="+", default=["v1", "v2", "audit"],
                        choices=sorted(SUITES))
    parser.add_argument("--repeats", type=int, default=3,
                        help="how many times to re-run the reference (0 = skip)")
    parser.add_argument("--output", type=Path, default=REPO_ROOT / "experiments" / "results.csv")
    parser.add_argument("--repeat-output", type=Path,
                        default=REPO_ROOT / "experiments" / "repeatability.csv")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    with_audit = "audit" in args.verifiers
    verifiers = [v for v in args.verifiers if v != "audit"]
    for v in args.verifiers:
        suite_path(v)  # fail now rather than halfway through

    entries = load_manifest()
    rows = []
    for entry in entries:
        rows += evaluate_solution(entry, verifiers, with_audit)
    write_csv(args.output, RESULT_COLUMNS, rows)
    log.info("wrote %d rows to %s", len(rows), args.output)

    if args.repeats > 0 and verifiers:
        reference = [e for e in entries if e["id"] == "reference"][0]
        repeat_rows = check_repeatability(reference, verifiers, args.repeats)
        write_csv(args.repeat_output, REPEAT_COLUMNS, repeat_rows)
        log.info("wrote %d repeatability rows to %s", len(repeat_rows), args.repeat_output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
