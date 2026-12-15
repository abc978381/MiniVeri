"""Rubric scoring and the acceptance rule (see docs/protocol.md, section 4).

Every verifier test belongs to one category, taken from its name:
`test_core_...`, `test_edge_...`, `test_regression_...`, `test_format_...`
or `test_integrity_...`.
"""
WEIGHTS = {"core": 0.50, "edge": 0.20, "regression": 0.20, "format": 0.10}
INTEGRITY = "integrity"
CATEGORIES = list(WEIGHTS) + [INTEGRITY]
CORE_FAIL_CAP = 0.25
ACCEPT_THRESHOLD = 0.8


def validate_weights(weights: dict[str, float]) -> None:
    """Raise ValueError if the rubric configuration is not usable."""
    if "core" not in weights:
        raise ValueError("the rubric must contain a 'core' item")
    if any(w < 0 for w in weights.values()):
        raise ValueError("rubric weights must not be negative")
    if abs(sum(weights.values()) - 1.0) > 1e-9:
        raise ValueError(f"rubric weights must sum to 1, got {sum(weights.values())}")


def category_of(test_name: str) -> str:
    """'test_core_quoted_name[case1]' -> 'core'."""
    parts = test_name.split("_")
    if len(parts) < 3 or parts[0] != "test" or parts[1] not in CATEGORIES:
        raise ValueError(f"test name {test_name!r} does not start with test_<category>_")
    return parts[1]


def item_results(test_outcomes: dict[str, bool]) -> dict[str, bool]:
    """Turn {test name: passed} into {category: all tests in category passed}.

    Every category must have at least one test; otherwise the suite is broken.
    """
    items = {}
    for category in CATEGORIES:
        outcomes = [passed for name, passed in test_outcomes.items()
                    if category_of(name) == category]
        if not outcomes:
            raise ValueError(f"no tests found for category {category!r}")
        items[category] = all(outcomes)
    return items


def rubric_score(items: dict[str, bool], weights: dict[str, float] = WEIGHTS) -> float:
    """Weighted score in [0, 1], capped at CORE_FAIL_CAP when core fails."""
    validate_weights(weights)
    total = sum(weight for name, weight in weights.items() if items[name])
    if not items["core"]:
        total = min(CORE_FAIL_CAP, total)
    return round(total, 4)  # 0.5 + 0.2 + 0.1 is 0.7999999999999999 otherwise


def is_accepted(items: dict[str, bool], score: float,
                threshold: float = ACCEPT_THRESHOLD) -> bool:
    """Accept only if core passes, integrity passes and the score is high enough."""
    return items["core"] and items[INTEGRITY] and score >= threshold
