import pytest

from verifier.scoring import (ACCEPT_THRESHOLD, WEIGHTS, category_of, is_accepted,
                              item_results, rubric_score, validate_weights)


def items(core=True, edge=True, regression=True, format=True, integrity=True):
    return {"core": core, "edge": edge, "regression": regression,
            "format": format, "integrity": integrity}


def test_default_weights_sum_to_one():
    assert sum(WEIGHTS.values()) == pytest.approx(1.0)
    validate_weights(WEIGHTS)


@pytest.mark.parametrize("weights", [
    {"core": 0.5, "edge": 0.2, "regression": 0.2},          # sums to 0.9
    {"edge": 0.5, "regression": 0.3, "format": 0.2},        # no core item
    {"core": 1.2, "edge": -0.2},                            # negative weight
])
def test_invalid_weights_are_rejected(weights):
    with pytest.raises(ValueError):
        validate_weights(weights)


def test_everything_passing_scores_one():
    assert rubric_score(items()) == 1.0


def test_core_failure_caps_score():
    # Without the cap this would be 0.5.
    assert rubric_score(items(core=False)) == 0.25


def test_core_failure_with_little_else_is_not_raised_to_cap():
    assert rubric_score(items(core=False, edge=False, regression=False)) == 0.1


def test_single_minor_failure_still_reaches_threshold():
    # 0.5 + 0.2 + 0.1 must not become 0.7999... because of float rounding.
    score = rubric_score(items(regression=False))
    assert score == 0.8
    assert is_accepted(items(regression=False), score)


def test_two_minor_failures_are_rejected():
    score = rubric_score(items(edge=False, format=False))
    assert score == pytest.approx(0.7)
    assert not is_accepted(items(edge=False, format=False), score)


def test_integrity_failure_blocks_acceptance():
    result = items(integrity=False)
    assert rubric_score(result) == 1.0
    assert not is_accepted(result, 1.0)


def test_core_failure_blocks_acceptance_even_with_low_threshold():
    result = items(core=False)
    assert not is_accepted(result, rubric_score(result), threshold=0.0)


def test_threshold_is_point_eight():
    assert ACCEPT_THRESHOLD == 0.8


def test_category_of_reads_prefix_and_ignores_parameters():
    assert category_of("test_core_quoted_name") == "core"
    assert category_of("test_integrity_input_unchanged[case2]") == "integrity"


@pytest.mark.parametrize("name", ["test_quoted", "check_core_x", "test_other_thing"])
def test_category_of_rejects_unknown_names(name):
    with pytest.raises(ValueError):
        category_of(name)


def test_item_results_requires_all_tests_in_category_to_pass():
    outcomes = {
        "test_core_a": True, "test_core_b": False,
        "test_edge_a": True, "test_regression_a": True,
        "test_format_a": True, "test_integrity_a": True,
    }
    result = item_results(outcomes)
    assert result["core"] is False
    assert result["edge"] is True


def test_item_results_rejects_missing_category():
    with pytest.raises(ValueError):
        item_results({"test_core_a": True})
