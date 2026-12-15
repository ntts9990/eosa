"""One-sided SciPy limits against independent R exact-binomial values."""

from __future__ import annotations

import math

import pytest

from eosa.instrument.service.rare_violation import RareViolationLimitError, exact_upper_limit


@pytest.mark.parametrize(
    "events,trials,expected",
    [
        (0, 20, 0.13910834066826516),
        (4, 20, 0.40102811733197463),
        (20, 20, 1.0),
    ],
)
def test_exact_upper_matches_r_one_sided_reference(
    events: int, trials: int, expected: float
) -> None:
    actual = exact_upper_limit(events, trials, confidence=0.95)
    assert math.isclose(actual, expected, rel_tol=0, abs_tol=1e-10)


@pytest.mark.parametrize(
    "events,trials",
    [(0, 0), (-1, 20), (21, 20), (True, 20), (0, True)],
)
def test_invalid_counts_are_not_interpreted_as_zero(events: int, trials: int) -> None:
    with pytest.raises(RareViolationLimitError, match="INVALID_BINOMIAL_COUNT"):
        exact_upper_limit(events, trials, confidence=0.95)


@pytest.mark.parametrize("confidence", [0.0, 1.0, float("nan"), True])
def test_confidence_requires_an_explicit_finite_float(confidence: float) -> None:
    with pytest.raises(RareViolationLimitError, match="INVALID_CONFIDENCE"):
        exact_upper_limit(0, 20, confidence=confidence)
