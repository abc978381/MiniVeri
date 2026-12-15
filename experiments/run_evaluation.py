"""Run every submission in the manifest through the selected verifiers.

Usage (from the repository root):
    python -m experiments.run_evaluation                      # v1, v2 and audit
    python -m experiments.run_evaluation --verifiers v1 audit --output experiments/results_v1.csv

For each submission:
1. the audit suite is run in a fresh workspace (ground-truth check),
2. each verifier is run in its own fresh workspace and scored with the rubric,
3. one row per (submission, verifier) is written to the results CSV.

The reference solution is also run several times per verifier to check that
the results are repeatable.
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
VALID_LABELS = {"correct", "incorrect"}
VALID_GROUPS = {"ladder", "alternative", "adversarial"}
LADDER_RANKS = [0, 1, 2, 3, 4]

RESULT_COLUMNS = (["solution", "group", "rank", "label", "failure_category", "verifier"]
                  + CATEGORIES
                  + ["score", "accepted", "tests_passed", "tests_total", "failed_tests",
                     "audit_pass", "audit_failed_tests"])
REPEAT_COLUMNS = ["solution", "verifier", "run", "score", "accepted", "failed_tests"]


# ---------------------------------------------------------------- manifest

def load_manifest(path: Path = MANIFEST) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        entries = yaml.safe_load(f)["solutions"]
    validate_manifest(entries)
    return entries


def validate_manifest(entries: list[dict]) -> None:
    """Raise ValueError if the manifest is inconsistent."""
    ids = [entry["id"] for entry in entries]
    if len(ids) != len(set(ids)):
        raise ValueError("solution ids must be unique")
    for entry in entries:
        if entry["label"] not in VALID_LABELS:
            raise ValueError(f"{entry['id']}: label must be one of {VALID_LABELS}")
        if entry["group"] not in VALID_GROUPS:
            raise ValueError(f"{entry['id']}: group must be one of {VALID_GROUPS}")
        if entry["group"] != "ladder" and entry["rank"] is not None:
            raise ValueError(f"{entry['id']}: only ladder solutions have a rank")
        if entry["label"] == "incorrect" and not entry.get("failure_category"):
            raise ValueError(f"{entry['id']}: incorrect solutions need a failure_category")
        if not (REPO_ROOT / entry["file"]).is_file():
            raise ValueError(f"{entry['id']}: file {entry['file']} does not exist")
    ranks = sorted(entry["rank"] for entry in entries if entry["group"] == "ladder")
    if ranks != LADDER_RANKS:
        raise ValueError(f"ladder ranks must be exactly {LADDER_RANKS}, got {ranks}")


# ---------------------------------------------------------------- running suites

def suite_path(verifier: str) -> Path:
    if verifier not in SUITES:
        raise ValueError(f"unknown verifier {verifier!r}; choose from {sorted(SUITES)}")
    path = REPO_ROOT / SUITES[verifier]
    if not path.is_file():
        raise FileNotFoundError(f"suite for {verifier} not found: {path}")
    return path


def parse_junit(xml_path: Path) -> dict[str, bool]:
    """Read a pytest JUnit XML report into {test name: passed}."""
    outcomes = {}
    for case in ET.parse(xml_path).getroot().iter("testcase"):
        failed = any(child.tag in ("failure", "error", "skipped") for child in case)
        outcomes[case.get("name")] = not failed
    return outcomes


def run_suite(solution_file: Path, verifier: str) -> dict[str, bool]:
    """Run one test suite against one submission in a fresh workspace."""
    suite = suite_path(verifier)
    workspace = create_workspace(solution_file)
    with tempfile.TemporaryDirectory(prefix="report_") as report_dir:
        xml_path = Path(report_dir) / "report.xml"
        command = [sys.executable, "-m", "pytest", str(suite), "-q",
                   "-p", "no:cacheprovider", f"--junitxml={xml_path}"]
        env = dict(os.environ, **{WORKSPACE_ENV: str(workspace)})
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


def failed_names(outcomes: dict[str, bool]) -> str:
    return ";".join(name for name, passed in outcomes.items() if not passed)


def score_outcomes(outcomes: dict[str, bool]) -> dict:
    """Rubric items, score and decision for one verifier run."""
    items = item_results(outcomes)
    score = rubric_score(items)
    return {**items, "score": score, "accepted": is_accepted(items, score),
            "tests_passed": sum(outcomes.values()), "tests_total": len(outcomes),
            "failed_tests": failed_names(outcomes)}


# ---------------------------------------------------------------- experiment

def evaluate_solution(entry: dict, verifiers: list[str], with_audit: bool) -> list[dict]:
    solution_file = REPO_ROOT / entry["file"]
    base = {key: entry[key] for key in ("group", "rank", "label", "failure_category")}
    base["solution"] = entry["id"]

    audit = {"audit_pass": "", "audit_failed_tests": ""}
    if with_audit:
        outcomes = run_suite(solution_file, "audit")
        audit = {"audit_pass": all(outcomes.values()),
                 "audit_failed_tests": failed_names(outcomes)}
        if audit["audit_pass"] != (entry["label"] == "correct"):
            log.warning("audit disagrees with label for %s (label=%s, audit_pass=%s)",
                        entry["id"], entry["label"], audit["audit_pass"])

    rows = []
    for verifier in verifiers:
        result = score_outcomes(run_suite(solution_file, verifier))
        log.info("%-17s %-3s score=%.2f accepted=%s", entry["id"], verifier,
                 result["score"], result["accepted"])
        rows.append({**base, "verifier": verifier, **result, **audit})
    return rows


def check_repeatability(entry: dict, verifiers: list[str], repeats: int) -> list[dict]:
    rows = []
    for verifier in verifiers:
        for run in range(1, repeats + 1):
            result = score_outcomes(run_suite(REPO_ROOT / entry["file"], verifier))
            rows.append({"solution": entry["id"], "verifier": verifier, "run": run,
                         "score": result["score"], "accepted": result["accepted"],
                         "failed_tests": result["failed_tests"]})
    return rows


def write_csv(path: Path, columns: list[str], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=columns, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--verifiers", nargs="+", default=["v1", "v2", "audit"],
                        choices=sorted(SUITES))
    parser.add_argument("--repeats", type=int, default=3,
                        help="runs of the reference solution per verifier (0 to skip)")
    parser.add_argument("--output", type=Path, default=REPO_ROOT / "experiments" / "results.csv")
    parser.add_argument("--repeat-output", type=Path,
                        default=REPO_ROOT / "experiments" / "repeatability.csv")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    with_audit = "audit" in args.verifiers
    verifiers = [v for v in args.verifiers if v != "audit"]
    for verifier in args.verifiers:
        suite_path(verifier)  # fail early if a suite is missing

    entries = load_manifest()
    rows = []
    for entry in entries:
        rows.extend(evaluate_solution(entry, verifiers, with_audit))
    write_csv(args.output, RESULT_COLUMNS, rows)
    log.info("wrote %d rows to %s", len(rows), args.output)

    if args.repeats > 0 and verifiers:
        reference = next(entry for entry in entries if entry["id"] == "reference")
        repeat_rows = check_repeatability(reference, verifiers, args.repeats)
        write_csv(args.repeat_output, REPEAT_COLUMNS, repeat_rows)
        log.info("wrote %d repeatability rows to %s", len(repeat_rows), args.repeat_output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
