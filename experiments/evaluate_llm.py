"""Scores the saved LLM submissions with V1, V2 and the audit.

    python -m experiments.evaluate_llm      (no API key needed)

Reads experiments/transcripts/<run>/pipeline.py and writes
experiments/llm_results.csv - kept separate from the main results.

The audit only gives a provisional label; each run still has to be checked by
hand (see experiments/llm_review.md).
"""
import argparse
import json
import logging
import sys
from pathlib import Path

from experiments.agent import TRANSCRIPTS
from experiments.run_evaluation import failed_names, run_suite, score_outcomes, write_csv
from verifier.harness import REPO_ROOT, SUBMISSION_FILE
from verifier.scoring import CATEGORIES

log = logging.getLogger("miniveri")

OUTPUT = REPO_ROOT / "experiments" / "llm_results.csv"
COLUMNS = (["run", "kind", "model", "run_status", "audit_label", "verifier"] + CATEGORIES
           + ["score", "accepted", "outcome", "tests_passed", "tests_total", "failed_tests",
              "audit_failed_tests"])


def read_transcript(run_dir):
    return json.loads((run_dir / "transcript.json").read_text(encoding="utf-8"))


def find_runs(folder):
    """Run folders that have a pipeline.py, sorted by name.

    Runs that died from an API failure are skipped - the protocol says those
    don't count as attempts at the task.
    """
    runs = []
    for run_dir in sorted(p.parent for p in folder.glob(f"*/{SUBMISSION_FILE}")):
        if read_transcript(run_dir).get("status") == "api_failure":
            log.info("skipping %s: it stopped because of an API failure", run_dir.name)
            continue
        runs.append(run_dir)
    return runs


def outcome(audit_label, accepted):
    if audit_label == "incorrect":
        return "false accept" if accepted else "true reject"
    return "true accept" if accepted else "false reject"


def evaluate_run(run_dir):
    meta = read_transcript(run_dir)
    submission = run_dir / SUBMISSION_FILE

    audit = run_suite(submission, "audit")
    audit_label = "correct" if all(audit.values()) else "incorrect"

    rows = []
    for verifier in ["v1", "v2"]:
        row = score_outcomes(run_suite(submission, verifier))
        row["outcome"] = outcome(audit_label, row["accepted"])
        log.info("%-14s %s audit=%-9s score=%.2f -> %s", run_dir.name, verifier,
                 audit_label, row["score"], row["outcome"])
        row["run"] = run_dir.name
        row["kind"] = meta.get("kind")
        row["model"] = meta.get("model")
        row["run_status"] = meta.get("status")
        row["audit_label"] = audit_label
        row["audit_failed_tests"] = failed_names(audit)
        row["verifier"] = verifier
        rows.append(row)
    return rows


def main(argv=None):
    parser = argparse.ArgumentParser(description="Score saved LLM submissions.")
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    runs = find_runs(TRANSCRIPTS)
    if not runs:
        log.error("no submissions found in %s; run experiments.agent or red_team first",
                  TRANSCRIPTS)
        return 1

    rows = []
    for run_dir in runs:
        rows += evaluate_run(run_dir)
    write_csv(args.output, COLUMNS, rows)
    log.info("wrote %d rows to %s", len(rows), args.output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
