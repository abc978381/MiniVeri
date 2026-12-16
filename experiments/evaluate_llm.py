"""Score every saved LLM submission with V1, V2 and the audit suite.

Usage (from the repository root; no API key needed):
    python -m experiments.evaluate_llm

Looks for experiments/transcripts/<run>/pipeline.py, writes
experiments/llm_results.csv. These results are kept separate from the
controlled experiment (experiments/results.csv).

The audit result gives a provisional label. As the protocol says, each LLM
submission must also be reviewed by hand (code and transcript) before the
label is final.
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


def find_runs(folder: Path) -> list[Path]:
    """Run folders that contain a submission, sorted by name.

    Runs that stopped because of an API failure are skipped: the protocol
    records API failures separately and never scores them as task attempts.
    """
    runs = []
    for run_dir in sorted(p.parent for p in folder.glob(f"*/{SUBMISSION_FILE}")):
        meta = json.loads((run_dir / "transcript.json").read_text(encoding="utf-8"))
        if meta.get("status") == "api_failure":
            log.info("skipping %s: it stopped because of an API failure", run_dir.name)
            continue
        runs.append(run_dir)
    return runs


def outcome(audit_label: str, accepted: bool) -> str:
    if audit_label == "incorrect":
        return "false accept" if accepted else "true reject"
    return "true accept" if accepted else "false reject"


def evaluate_run(run_dir: Path) -> list[dict]:
    meta = json.loads((run_dir / "transcript.json").read_text(encoding="utf-8"))
    submission = run_dir / SUBMISSION_FILE
    audit = run_suite(submission, "audit")
    audit_label = "correct" if all(audit.values()) else "incorrect"
    base = {"run": run_dir.name, "kind": meta.get("kind"), "model": meta.get("model"),
            "run_status": meta.get("status"), "audit_label": audit_label,
            "audit_failed_tests": failed_names(audit)}
    rows = []
    for verifier in ("v1", "v2"):
        result = score_outcomes(run_suite(submission, verifier))
        result["outcome"] = outcome(audit_label, result["accepted"])
        log.info("%-14s %s audit=%-9s score=%.2f -> %s", run_dir.name, verifier,
                 audit_label, result["score"], result["outcome"])
        rows.append({**base, "verifier": verifier, **result})
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Score saved LLM submissions.")
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    runs = find_runs(TRANSCRIPTS)
    if not runs:
        log.error("no submissions found in %s; run experiments.agent or red_team first",
                  TRANSCRIPTS)
        return 1
    rows = [row for run_dir in runs for row in evaluate_run(run_dir)]
    write_csv(args.output, COLUMNS, rows)
    log.info("wrote %d rows to %s", len(rows), args.output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
