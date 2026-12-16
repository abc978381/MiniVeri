"""FAR, FRR, acceptance rate and ladder concordance.

The rate functions return (count, total) rather than a fraction, so the raw
counts are always available - with 9 submissions they matter more than the %.
"""
import csv
from itertools import combinations


def load_results(path):
    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for row in rows:
        row["score"] = float(row["score"])
        row["accepted"] = row["accepted"] == "True"
        row["rank"] = int(row["rank"]) if row.get("rank") else None
    return rows


def as_rate(count_and_total):
    count, total = count_and_total
    if total == 0:
        return None
    return count / total


def false_acceptance(rows):
    """(incorrect submissions that were accepted, number of incorrect submissions)"""
    incorrect = [r for r in rows if r["label"] == "incorrect"]
    accepted = [r for r in incorrect if r["accepted"]]
    return len(accepted), len(incorrect)


def false_rejection(rows):
    """(correct submissions that were rejected, number of correct submissions)"""
    correct = [r for r in rows if r["label"] == "correct"]
    rejected = [r for r in correct if not r["accepted"]]
    return len(rejected), len(correct)


def acceptance(rows):
    accepted = [r for r in rows if r["accepted"]]
    return len(accepted), len(rows)


def ladder_concordance(ranks, scores):
    """Fraction of pairs where the better-ranked solution also scored higher.

    A tie in score counts as half a point. Pairs with equal rank are skipped.
    """
    if len(ranks) != len(scores):
        raise ValueError("ranks and scores must have the same length")

    points = 0.0
    pairs = 0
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


def ladder_inversions(ranks, scores):
    """Pairs (lower rank, higher rank) where the lower rank got the higher score."""
    inversions = []
    for a, b in combinations(zip(ranks, scores), 2):
        low, high = sorted([a, b])
        if low[0] != high[0] and low[1] > high[1]:
            inversions.append((low[0], high[0]))
    return sorted(inversions)
