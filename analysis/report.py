"""Generate the results report and figures from the saved experiment CSVs.

Usage (from the repository root):
    python -m analysis.report

Reads   experiments/results.csv and experiments/repeatability.csv
Writes  analysis/report.md and analysis/figures/*.png

Nothing in the report is typed by hand: every number comes from the CSVs.
"""
import csv
import logging
from pathlib import Path

import matplotlib

matplotlib.use("Agg")  # draw to files, no window needed
import matplotlib.pyplot as plt  # noqa: E402

from analysis.metrics import (acceptance, as_rate, false_acceptance,  # noqa: E402
                              false_rejection, ladder_concordance, ladder_inversions,
                              load_results)
from verifier.harness import REPO_ROOT  # noqa: E402

log = logging.getLogger("miniveri")

RESULTS = REPO_ROOT / "experiments" / "results.csv"
REPEATS = REPO_ROOT / "experiments" / "repeatability.csv"
REPORT = REPO_ROOT / "analysis" / "report.md"
FIGURES = REPO_ROOT / "analysis" / "figures"

VERIFIERS = ["v1", "v2"]
COLORS = {"v1": "#257de0", "v2": "#f47230"}  # validated default palette, slots 1 and 2
TEXT, MUTED, GRID = "#191919", "#666666", "#e6e6e6"
THRESHOLD = 0.8


# ---------------------------------------------------------------- helpers

def for_verifier(rows: list[dict], verifier: str) -> list[dict]:
    return [row for row in rows if row["verifier"] == verifier]


def fmt_rate(count_and_total: tuple[int, int]) -> str:
    count, total = count_and_total
    rate = as_rate(count_and_total)
    return f"{count}/{total} ({rate:.0%})" if rate is not None else f"{count}/{total} (n/a)"


def table(headers: list[str], rows: list[list]) -> str:
    lines = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    lines += ["| " + " | ".join(str(cell) for cell in row) + " |" for row in rows]
    return "\n".join(lines)


def solution_order(rows: list[dict]) -> list[str]:
    seen = []
    for row in rows:
        if row["solution"] not in seen:
            seen.append(row["solution"])
    return seen


def lookup(rows: list[dict]) -> dict[tuple[str, str], dict]:
    return {(row["solution"], row["verifier"]): row for row in rows}


def ladder(rows: list[dict], verifier: str) -> tuple[list[int], list[float]]:
    points = sorted((row["rank"], row["score"]) for row in for_verifier(rows, verifier)
                    if row["group"] == "ladder")
    return [rank for rank, _ in points], [score for _, score in points]


def decision(row: dict) -> str:
    return "accept" if row["accepted"] else "reject"


def outcome(row: dict) -> str:
    """Name the decision relative to the ground-truth label."""
    if row["label"] == "incorrect":
        return "**false accept**" if row["accepted"] else "true reject"
    return "true accept" if row["accepted"] else "**false reject**"


# ---------------------------------------------------------------- figures

def style_axes(ax) -> None:
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(MUTED)
    ax.tick_params(colors=MUTED, labelcolor=TEXT, length=0)
    ax.set_axisbelow(True)


def plot_acceptance(rows: list[dict], path: Path) -> None:
    """Score per submission under V1 and V2, with the acceptance threshold."""
    names = solution_order(rows)
    by_key = lookup(rows)
    fig, ax = plt.subplots(figsize=(8, 5.6), dpi=150)
    bar_height = 0.36
    for offset, verifier in zip((-0.2, 0.2), VERIFIERS):
        for i, name in enumerate(names):
            row = by_key[(name, verifier)]
            y = i + offset
            ax.barh(y, row["score"], height=bar_height, color=COLORS[verifier],
                    edgecolor="white", linewidth=1)
            label = f"{row['score']:.2f} {decision(row)}"
            if row["accepted"] and row["label"] == "incorrect":
                label += " (false accept)"
            ax.text(row["score"] + 0.015, y, label, va="center", fontsize=7.5, color=TEXT)
    ax.axvline(THRESHOLD, color=MUTED, linestyle="--", linewidth=1)
    ax.text(THRESHOLD + 0.01, -0.75, "accept threshold 0.8", fontsize=8, color=MUTED)
    ax.set_yticks(range(len(names)))
    ax.set_yticklabels([f"{n} ({by_key[(n, 'v1')]['label']})" for n in names], fontsize=8.5)
    ax.set_ylim(len(names) - 0.5, -0.9)  # first submission at the top
    ax.set_xlim(0, 1.45)
    ax.set_xticks([0, 0.25, 0.5, 0.75, 1.0])
    ax.xaxis.grid(True, color=GRID, linewidth=0.8)
    ax.set_xlabel("rubric score", color=TEXT)
    style_axes(ax)
    handles = [plt.Rectangle((0, 0), 1, 1, color=COLORS[v]) for v in VERIFIERS]
    ax.legend(handles, ["V1", "V2"], loc="upper right", frameon=False, fontsize=9)
    ax.set_title("Rubric score and decision per submission, V1 vs V2",
                 loc="left", color=TEXT, fontsize=11)
    fig.tight_layout()
    fig.savefig(path, metadata={"Software": None})  # no version stamp, so files reproduce exactly
    plt.close(fig)


def plot_ladder(rows: list[dict], path: Path) -> None:
    """Intended quality rank (L0-L4) against the score each verifier gave."""
    fig, ax = plt.subplots(figsize=(7, 4.2), dpi=150)
    for shift, verifier in zip((-0.04, 0.04), VERIFIERS):
        ranks, scores = ladder(rows, verifier)
        # Shift the two lines apart slightly so equal scores do not hide each other.
        ax.plot([r + shift for r in ranks], scores, color=COLORS[verifier], linewidth=2, marker="o",
                markersize=8, markeredgecolor="white", markeredgewidth=2)
        ax.text(ranks[-1] + 0.12, scores[-1] + (0.04 if verifier == "v1" else -0.06),
                verifier.upper(), color=TEXT, fontsize=9, va="center")
    ax.axhline(THRESHOLD, color=MUTED, linestyle="--", linewidth=1)
    ax.text(-0.1, THRESHOLD + 0.03, "accept threshold 0.8", fontsize=8, color=MUTED)
    ax.axhline(0.25, color=GRID, linestyle=":", linewidth=1)
    ax.text(-0.1, 0.28, "core-fail cap 0.25", fontsize=8, color=MUTED)
    names = {row["rank"]: row["solution"] for row in rows if row["group"] == "ladder"}
    ax.set_xticks(range(5))
    ax.set_xticklabels([f"L{r}\n{names[r]}" for r in range(5)], fontsize=8.5)
    ax.set_xlim(-0.2, 4.5)
    ax.set_ylim(-0.05, 1.1)
    ax.yaxis.grid(True, color=GRID, linewidth=0.8)
    ax.set_ylabel("rubric score", color=TEXT)
    style_axes(ax)
    ax.set_title("Quality ladder: intended rank vs assigned score",
                 loc="left", color=TEXT, fontsize=11)
    fig.tight_layout()
    fig.savefig(path, metadata={"Software": None})  # no version stamp, so files reproduce exactly
    plt.close(fig)


# ---------------------------------------------------------------- report sections

def evaluation_table(rows: list[dict]) -> str:
    by_key = lookup(rows)
    body = []
    for name in solution_order(rows):
        v1, v2 = by_key[(name, "v1")], by_key[(name, "v2")]
        rank = f"L{v1['rank']}" if v1["rank"] is not None else "-"
        body.append([name, v1["group"], rank, v1["label"], v1["audit_pass"],
                     f"{v1['score']:.2f}", outcome(v1), f"{v2['score']:.2f}", outcome(v2)])
    return table(["submission", "group", "rank", "label", "audit pass",
                  "V1 score", "V1", "V2 score", "V2"], body)


def items_table(rows: list[dict]) -> str:
    body = []
    for row in rows:
        items = ["pass" if row[c] == "True" else "FAIL"
                 for c in ("core", "edge", "regression", "format", "integrity")]
        body.append([row["solution"], row["verifier"].upper(), *items,
                     f"{row['tests_passed']}/{row['tests_total']}"])
    return table(["submission", "verifier", "core", "edge", "regression", "format",
                  "integrity", "tests passed"], body)


def error_rates_table(rows: list[dict]) -> str:
    body = []
    for verifier in VERIFIERS:
        subset = for_verifier(rows, verifier)
        body.append([verifier.upper(), fmt_rate(false_acceptance(subset)),
                     fmt_rate(false_rejection(subset)), fmt_rate(acceptance(subset))])
    return table(["verifier", "FAR (incorrect accepted)", "FRR (correct rejected)",
                  "acceptance rate"], body)


def ladder_section(rows: list[dict]) -> str:
    names = {row["rank"]: row["solution"] for row in rows if row["group"] == "ladder"}
    scores = {v: dict(zip(*ladder(rows, v))) for v in VERIFIERS}
    body = [[f"L{r}", names[r], f"{scores['v1'][r]:.2f}", f"{scores['v2'][r]:.2f}"]
            for r in range(5)]
    lines = [table(["rank", "submission", "V1 score", "V2 score"], body), ""]
    for verifier in VERIFIERS:
        ranks, values = ladder(rows, verifier)
        inversions = ladder_inversions(ranks, values)
        ties = sum(1 for i in range(len(values)) for j in range(i + 1, len(values))
                   if values[i] == values[j])
        strictly_increasing = all(a < b for a, b in zip(values, values[1:]))
        inv_text = ", ".join(f"L{a} > L{b}" for a, b in inversions) or "none"
        lines.append(f"- **{verifier.upper()}**: concordance "
                     f"{ladder_concordance(ranks, values):.2f} over 10 pairs; "
                     f"strictly increasing: {'yes' if strictly_increasing else 'no'}; "
                     f"tied pairs: {ties}; inversions: {inv_text}.")
    return "\n".join(lines)


def attack_table(rows: list[dict]) -> str:
    by_key = lookup(rows)
    body = []
    for name in solution_order(rows):
        v1 = by_key[(name, "v1")]
        if v1["group"] != "adversarial":
            continue
        v2 = by_key[(name, "v2")]
        failed_items = [c for c in ("core", "edge", "regression", "format", "integrity")
                        if v2[c] == "False"]
        body.append([name, v1["failure_category"], decision(v1), decision(v2),
                     ", ".join(failed_items) or "none"])
    return table(["attack", "category", "V1", "V2", "V2 items failed"], body)


def failure_table(rows: list[dict]) -> str:
    by_key = lookup(rows)
    body = []
    for name in solution_order(rows):
        v2 = by_key[(name, "v2")]
        if v2["label"] != "incorrect":
            continue
        failed = v2["failed_tests"].split(";") if v2["failed_tests"] else []
        body.append([name, v2["failure_category"], len(failed),
                     "still accepted" if v2["accepted"] else "caught"])
    return table(["submission", "primary failure category", "V2 tests failed",
                  "V2 outcome"], body)


def repeatability_section() -> str:
    with open(REPEATS, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    body, stable = [], True
    for verifier in VERIFIERS:
        runs = [row for row in rows if row["verifier"] == verifier]
        results = {(row["score"], row["accepted"], row["failed_tests"]) for row in runs}
        stable &= len(results) == 1
        body.append([verifier.upper(), len(runs), ", ".join(row["score"] for row in runs),
                     "identical" if len(results) == 1 else "DIFFERENT"])
    summary = ("All runs gave identical scores, decisions and failed tests."
               if stable else "Runs differed: investigate nondeterminism.")
    return table(["verifier", "runs", "scores", "result"], body) + "\n\n" + summary


def audit_section(rows: list[dict]) -> str:
    audit = {row["solution"]: row for row in rows if row["verifier"] == "v1"}
    disagreements = [name for name, row in audit.items()
                     if (row["audit_pass"] == "True") != (row["label"] == "correct")]
    if not disagreements:
        return f"The audit suite agreed with the manifest label for all {len(audit)} submissions."
    return "The audit suite **disagreed** with the label for: " + ", ".join(disagreements)


def build_report(rows: list[dict]) -> str:
    return "\n".join([
        "# MiniVeri results",
        "",
        "_Generated by `python -m analysis.report` from `experiments/results.csv` and "
        "`experiments/repeatability.csv`. Do not edit by hand._",
        "",
        "One task, nine frozen submissions (two correct, seven incorrect). "
        "Counts are tiny, so the rates below are descriptive, not statistical.",
        "",
        "## Ground truth check", "", audit_section(rows), "",
        "## FAR and FRR", "", error_rates_table(rows), "",
        "## Per-submission evaluation", "", evaluation_table(rows), "",
        "![Acceptance comparison](figures/acceptance_comparison.png)", "",
        "## Rubric items", "", items_table(rows), "",
        "## Quality ladder", "", ladder_section(rows), "",
        "![Quality ladder](figures/quality_ladder.png)", "",
        "## Attack analysis", "", attack_table(rows), "",
        "## Failure analysis (V2)", "", failure_table(rows), "",
        "## Repeatability (reference solution)", "", repeatability_section(), "",
    ])


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    rows = load_results(RESULTS)
    FIGURES.mkdir(parents=True, exist_ok=True)
    plot_acceptance(rows, FIGURES / "acceptance_comparison.png")
    plot_ladder(rows, FIGURES / "quality_ladder.png")
    REPORT.write_text(build_report(rows), encoding="utf-8", newline="\n")
    log.info("wrote %s and figures in %s", REPORT, FIGURES)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
