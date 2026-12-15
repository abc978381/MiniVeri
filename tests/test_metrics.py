import pytest

from analysis.metrics import (acceptance, as_rate, false_acceptance, false_rejection,
                              ladder_concordance, ladder_inversions, load_results)


def row(label, accepted):
    return {"label": label, "accepted": accepted}


EXAMPLE = [
    row("incorrect", True),   # false acceptance
    row("incorrect", False),
    row("incorrect", False),
    row("incorrect", True),   # false acceptance
    row("correct", True),
    row("correct", False),    # false rejection
]


def test_false_acceptance_counts():
    assert false_acceptance(EXAMPLE) == (2, 4)
    assert as_rate(false_acceptance(EXAMPLE)) == 0.5


def test_false_rejection_counts():
    assert false_rejection(EXAMPLE) == (1, 2)
    assert as_rate(false_rejection(EXAMPLE)) == 0.5


def test_acceptance_rate():
    assert acceptance(EXAMPLE) == (3, 6)


def test_rate_with_no_examples_is_none():
    assert false_rejection([row("incorrect", True)]) == (0, 0)
    assert as_rate((0, 0)) is None


def test_perfect_ordering_has_concordance_one():
    assert ladder_concordance([0, 1, 2, 3, 4], [0.0, 0.1, 0.25, 0.8, 1.0]) == 1.0


def test_reversed_ordering_has_concordance_zero():
    assert ladder_concordance([0, 1, 2], [1.0, 0.5, 0.0]) == 0.0


def test_ties_count_as_half():
    # 3 pairs, all tied -> 1.5 / 3
    assert ladder_concordance([0, 1, 2], [0.25, 0.25, 0.25]) == 0.5


def test_mixed_example():
    # pairs: (0,1) inverted = 0, (0,2) tie = 0.5, (1,2) correct = 1 -> 1.5 / 3
    assert ladder_concordance([0, 1, 2], [0.25, 0.1, 0.25]) == pytest.approx(0.5)
    assert ladder_inversions([0, 1, 2], [0.25, 0.1, 0.25]) == [(0, 1)]


def test_input_order_does_not_matter():
    assert ladder_concordance([2, 0, 1], [0.25, 0.25, 0.1]) == pytest.approx(0.5)


def test_mismatched_lengths_are_rejected():
    with pytest.raises(ValueError):
        ladder_concordance([0, 1], [0.5])


def test_load_results_converts_types(tmp_path):
    path = tmp_path / "results.csv"
    path.write_text("solution,label,rank,score,accepted\n"
                    "a,correct,4,1.0,True\nb,incorrect,,0.25,False\n")
    rows = load_results(path)
    assert rows[0]["rank"] == 4 and rows[0]["accepted"] is True
    assert rows[1]["rank"] is None and rows[1]["score"] == 0.25
