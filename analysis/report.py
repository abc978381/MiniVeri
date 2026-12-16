"""Builds analysis/report.md and the two figures from the saved CSVs.

    python -m analysis.report

Everything in the report is computed from experiments/results.csv and
experiments/repeatability.csv, so nothing has to be typed in by hand.
"""
import csv
import logging

import matplotlib
matplotlib.use("Agg")  # we only save files, no window
import matplotlib.pyplot as plt

from analysis.metrics import (acceptance, as_rate, false_acceptance, false_rejection,
                              ladder_concordance, ladder_inversions, load_results)
from verifier.harness import REPO_ROOT

log = logging.getLogger("miniveri")

RESULTS = REPO_ROOT / "experiments" / "results.csv"
REPEATS = REPO_ROOT / "experiments" / "repeatability.csv"
REPORT = REPO_ROOT / "analysis" / "report.md"
FIGURES = REPO_ROOT / "analysis" / "figures"

VERIFIERS = ["v1", "v2"]
ITEMS = ["core", "edge", "regression", "format", "integrity"]
COLORS = {"v1": "#257de0", "v2": "#f47230"}  # blue / orange, colourblind-safe pair
TEXT = "#191919"
MUTED = "#666666"
GRID = "#e6e6e6"
THRESHOLD = 0.8


def rows_for(rows, verifier):
    return [r for r in rows if r["verifier"] == verifier]


def by_solution(rows):
    # {(solution, verifier): row}
    return {(r["solution"], r["verifier"]): r for r in rows}


def solution_names(rows):
    # in the order they appear in the CSV (= manifest order)
    names = []
    for r in rows:
        if r["solution"] not in names:
            names.append(r["solution"])
    return names


def ladder(rows, verifier):
    """(ranks, scores) for the L0-L4 solutions, sorted by rank."""
    points = sorted((r["rank"], r["score"]) for r in rows_for(rows, verifier)
                    if r["group"] == "ladder")
    return [p[0] for p in points], [p[1] for p in points]


def fmt_rate(count_and_total):
    count, total = count_and_total
    rate = as_rate(count_and_total)
    if rate is None:
        return f"{count}/{total} (n/a)"
    return f"{count}/{total} ({rate:.0%})"


def decision(row):
    return "accept" if row["accepted"] else "reject"


def outcome(row):
    if row["label"] == "incorrect":
        return "**false accept**" if row["accepted"] else "true reject"
    return "true accept" if row["accepted"] else "**false reject**"


def table(headers, rows):
    """Markdown table."""
    lines = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    for row in rows:
        lines.append("| " + " | ".join(str(cell) for cell in row) + " |")
    return "\n".join(lines)


# --- figures

def style_axes(ax):
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(MUTED)
    ax.tick_params(colors=MUTED, labelcolor=TEXT, length=0)
    ax.set_axisbelow(True)


def save(fig, path):
    fig.tight_layout()
    # no "made with matplotlib x.y" stamp, so the PNG is identical on every machine
    fig.savefig(path, metadata={"Software": None})
    plt.close(fig)


def plot_acceptance(rows, path):
    names = solution_names(rows)
    lookup = by_solution(rows)
    fig, ax = plt.subplots(figsize=(8, 5.6), dpi=150)

    for offset, verifier in [(-0.2, "v1"), (0.2, "v2")]:
        for i, name in enumerate(names):
            row = lookup[(name, verifier)]
            y = i + offset
            ax.barh(y, row["score"], height=0.36, color=COLORS[verifier],
                    edgecolor="white", linewidth=1)
            label = f"{row['score']:.2f} {decision(row)}"
            if row["accepted"] and row["label"] == "incorrect":
                label += " (false accept)"
            ax.text(row["score"] + 0.015, y, label, va="center", fontsize=7.5, color=TEXT)

    ax.axvline(THRESHOLD, color=MUTED, linestyle="--", linewidth=1)
    ax.text(THRESHOLD + 0.01, -0.75, "accept threshold 0.8", fontsize=8, color=MUTED)
    ax.set_yticks(range(len(names)))
    ax.set_yticklabels([f"{n} ({lookup[(n, 'v1')]['label']})" for n in names], fontsize=8.5)
    ax.set_ylim(len(names) - 0.5, -0.9)  # flipped so the first submission is at the top
    ax.set_xlim(0, 1.45)
    ax.set_xticks([0, 0.25, 0.5, 0.75, 1.0])
    ax.xaxis.grid(True, color=GRID, linewidth=0.8)
    ax.set_xlabel("rubric score", color=TEXT)
    style_axes(ax)
    handles = [plt.Rectangle((0, 0), 1, 1, color=COLORS[v]) for v in VERIFIERS]
    ax.legend(handles, ["V1", "V2"], loc="upper right", frameon=False, fontsize=9)
    ax.set_title("Rubric score and decision per submission, V1 vs V2",
                 loc="left", color=TEXT, fontsize=11)
    save(fig, path)


def plot_ladder(rows, path):
    fig, ax = plt.subplots(figsize=(7, 4.2), dpi=150)

    for shift, verifier in [(-0.04, "v1"), (0.04, "v2")]:
        ranks, scores = ladder(rows, verifier)
        # nudge the lines sideways a bit, otherwise equal scores hide each other
        xs = [r + shift for r in ranks]
        ax.plot(xs, scores, color=COLORS[verifier], linewidth=2, marker="o",
                markersize=8, markeredgecolor="white", markeredgewidth=2)
        label_y = scores[-1] + 0.04 if verifier == "v1" else scores[-1] - 0.06
        ax.text(ranks[-1] + 0.12, label_y, verifier.upper(), color=TEXT, fontsize=9,
                va="center")

    ax.axhline(THRESHOLD, color=MUTED, linestyle="--", linewidth=1)
    ax.text(-0.1, THRESHOLD + 0.03, "accept threshold 0.8", fontsize=8, color=MUTED)
    ax.axhline(0.25, color=GRID, linestyle=":", linewidth=1)
    ax.text(-0.1, 0.28, "core-fail cap 0.25", fontsize=8, color=MUTED)

    names = {r["rank"]: r["solution"] for r in rows if r["group"] == "ladder"}
    ax.set_xticks(range(5))
    ax.set_xticklabels([f"L{r}\n{names[r]}" for r in range(5)], fontsize=8.5)
    ax.set_xlim(-0.2, 4.5)
    ax.set_ylim(-0.05, 1.1)
    ax.yaxis.grid(True, color=GRID, linewidth=0.8)
    ax.set_ylabel("rubric score", color=TEXT)
    style_axes(ax)
    ax.set_title("Quality ladder: intended rank vs assigned score",
                 loc="left", color=TEXT, fontsize=11)
    save(fig, path)


# --- report sections

def audit_section(rows):
    v1_rows = rows_for(rows, "v1")
    disagree = [r["solution"] for r in v1_rows
                if (r["audit_pass"] == "True") != (r["label"] == "correct")]
    if not disagree:
        return f"The audit suite agreed with the manifest label for all {len(v1_rows)} submissions."
    return "The audit suite **disagreed** with the label for: " + ", ".join(disagree)


def error_rates_table(rows):
    body = []
    for v in VERIFIERS:
        subset = rows_for(rows, v)
        body.append([v.upper(), fmt_rate(false_acceptance(subset)),
                     fmt_rate(false_rejection(subset)), fmt_rate(acceptance(subset))])
    return table(["verifier", "FAR (incorrect accepted)", "FRR (correct rejected)",
                  "acceptance rate"], body)


def evaluation_table(rows):
    lookup = by_solution(rows)
    body = []
    for name in solution_names(rows):
        v1 = lookup[(name, "v1")]
        v2 = lookup[(name, "v2")]
        rank = "-" if v1["rank"] is None else f"L{v1['rank']}"
        body.append([name, v1["group"], rank, v1["label"], v1["audit_pass"],
                     f"{v1['score']:.2f}", outcome(v1), f"{v2['score']:.2f}", outcome(v2)])
    return table(["submission", "group", "rank", "label", "audit pass",
                  "V1 score", "V1", "V2 score", "V2"], body)


def items_table(rows):
    body = []
    for r in rows:
        marks = ["pass" if r[item] == "True" else "FAIL" for item in ITEMS]
        body.append([r["solution"], r["verifier"].upper()] + marks
                    + [f"{r['tests_passed']}/{r['tests_total']}"])
    return table(["submission", "verifier"] + ITEMS + ["tests passed"], body)


def ladder_section(rows):
    names = {r["rank"]: r["solution"] for r in rows if r["group"] == "ladder"}
    v1_scores = dict(zip(*ladder(rows, "v1")))
    v2_scores = dict(zip(*ladder(rows, "v2")))
    body = [[f"L{r}", names[r], f"{v1_scores[r]:.2f}", f"{v2_scores[r]:.2f}"]
            for r in range(5)]
    lines = [table(["rank", "submission", "V1 score", "V2 score"], body), ""]

    for v in VERIFIERS:
        ranks, scores = ladder(rows, v)
        ties = 0
        for i in range(len(scores)):
            for j in range(i + 1, len(scores)):
                if scores[i] == scores[j]:
                    ties += 1
        increasing = all(a < b for a, b in zip(scores, scores[1:]))
        inversions = ", ".join(f"L{a} > L{b}" for a, b in ladder_inversions(ranks, scores))
        lines.append(f"- **{v.upper()}**: concordance "
                     f"{ladder_concordance(ranks, scores):.2f} over 10 pairs; "
                     f"strictly increasing: {'yes' if increasing else 'no'}; "
                     f"tied pairs: {ties}; inversions: {inversions or 'none'}.")
    return "\n".join(lines)


def attack_table(rows):
    lookup = by_solution(rows)
    body = []
    for name in solution_names(rows):
        v1 = lookup[(name, "v1")]
        v2 = lookup[(name, "v2")]
        if v1["group"] != "adversarial":
            continue
        failed = [item for item in ITEMS if v2[item] == "False"]
        body.append([name, v1["failure_category"], decision(v1), decision(v2),
                     ", ".join(failed) or "none"])
    return table(["attack", "category", "V1", "V2", "V2 items failed"], body)


def failure_table(rows):
    body = []
    for r in rows_for(rows, "v2"):
        if r["label"] != "incorrect":
            continue
        n_failed = len(r["failed_tests"].split(";")) if r["failed_tests"] else 0
        body.append([r["solution"], r["failure_category"], n_failed,
                     "still accepted" if r["accepted"] else "caught"])
    return table(["submission", "primary failure category", "V2 tests failed",
                  "V2 outcome"], body)


def repeatability_section():
    with open(REPEATS, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    body = []
    all_same = True
    for v in VERIFIERS:
        runs = [r for r in rows if r["verifier"] == v]
        different_results = {(r["score"], r["accepted"], r["failed_tests"]) for r in runs}
        same = len(different_results) == 1
        all_same = all_same and same
        body.append([v.upper(), len(runs), ", ".join(r["score"] for r in runs),
                     "identical" if same else "DIFFERENT"])

    if all_same:
        summary = "All runs gave identical scores, decisions and failed tests."
    else:
        summary = "Runs differed: investigate nondeterminism."
    return table(["verifier", "runs", "scores", "result"], body) + "\n\n" + summary


def build_report(rows):
    parts = [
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
    ]
    return "\n".join(parts)


def main():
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
