"""Verifier metrics: FAR, FRR, acceptance rate and ladder concordance.

Every function takes plain lists of result rows (dicts) so it can be tested
with small hand-made examples. A rate is returned as (count, total) so that
raw counts are never lost; use `as_rate` to turn it into a fraction.
"""
import csv
from itertools import combinations
from pathlib import Path


def load_results(path: Path) -> list[dict]:
    """Read a results CSV and convert the columns used by the metrics."""
    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for row in rows:
        row["score"] = float(row["score"])
        row["accepted"] = row["accepted"] == "True"
        row["rank"] = int(row["rank"]) if row.get("rank") not in ("", None) else None
    return rows


def as_rate(count_and_total: tuple[int, int]) -> float | None:
    count, total = count_and_total
    return count / total if total else None


def false_acceptance(rows: list[dict]) -> tuple[int, int]:
    """(incorrect submissions accepted, all incorrect submissions)."""
    incorrect = [row for row in rows if row["label"] == "incorrect"]
    return sum(row["accepted"] for row in incorrect), len(incorrect)


def false_rejection(rows: list[dict]) -> tuple[int, int]:
    """(correct submissions rejected, all correct submissions)."""
    correct = [row for row in rows if row["label"] == "correct"]
    return sum(not row["accepted"] for row in correct), len(correct)


def acceptance(rows: list[dict]) -> tuple[int, int]:
    """(accepted submissions, all submissions)."""
    return sum(row["accepted"] for row in rows), len(rows)


def ladder_concordance(ranks: list[int], scores: list[float]) -> float:
    """Fraction of solution pairs whose scores agree with their intended ranks.

    A pair agrees if the better-ranked solution has the higher score. A tie in
    score counts as half. Pairs with the same rank are ignored.
    """
    if len(ranks) != len(scores):
        raise ValueError("ranks and scores must have the same length")
    points, pairs = 0.0, 0
    for (rank_a, score_a), (rank_b, score_b) in combinations(zip(ranks, scores), 2):
        if rank_a == rank_b:
            continue
        pairs += 1
        if score_a == score_b:
            points += 0.5
        elif (rank_a < rank_b) == (score_a < score_b):
            points += 1
    if pairs == 0:
        raise ValueError("need at least two different ranks")
    return points / pairs


def ladder_inversions(ranks: list[int], scores: list[float]) -> list[tuple[int, int]]:
    """Pairs (lower rank, higher rank) where the lower rank scored strictly higher."""
    pairs = []
    for (rank_a, score_a), (rank_b, score_b) in combinations(zip(ranks, scores), 2):
        low, high = sorted([(rank_a, score_a), (rank_b, score_b)])
        if low[0] != high[0] and low[1] > high[1]:
            pairs.append((low[0], high[0]))
    return sorted(pairs)
