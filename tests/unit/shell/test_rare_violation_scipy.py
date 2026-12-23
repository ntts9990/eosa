"""One-sided SciPy limits against independent R exact-binomial values."""

from __future__ import annotations

import math
from collections.abc import Sequence
from itertools import combinations_with_replacement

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


def _miss_rate(probabilities: Sequence[float], confidence: float) -> float:
    """Give the exact chance that the endpoint is below the mean of unequal probabilities."""
    counts = [1.0]
    for probability in probabilities:
        without, with_event = [*counts, 0.0], [0.0, *counts]
        counts = [
            low * (1 - probability) + high * probability
            for low, high in zip(without, with_event, strict=True)
        ]
    n = len(probabilities)
    mean = math.fsum(probabilities) / n
    return math.fsum(
        chance
        for events, chance in enumerate(counts)
        if exact_upper_limit(events, n, confidence=confidence) < mean
    )


@pytest.mark.parametrize("confidence", [0.75, 0.95])
@pytest.mark.parametrize("n", [2, 4, 6])
def test_unequal_probabilities_raise_the_error_only_near_certainty(
    n: int, confidence: float
) -> None:
    error = 1 - confidence
    grid = (0.0, 0.05, 0.5, 0.9, 0.98, 1.0)
    for probabilities in combinations_with_replacement(grid, n):
        missed = _miss_rate(probabilities, confidence)
        assert missed < -math.log(1 - error)
        if missed > error + 1e-12:
            assert math.fsum(probabilities) / n > (1 - error) ** (1 / n)


def test_unequal_probabilities_stay_below_the_documented_error_limit() -> None:
    """85 certain units and one uncertain unit give nearly the worst case for 86 units."""
    missed = _miss_rate([1.0] * 85 + [0.948723], 0.95)
    assert missed == pytest.approx(0.051277, abs=1e-9)
    error, documented = 0.05, 0.0513
    assert error < missed < -math.log(1 - error) < documented
    assert _miss_rate([85.948723 / 86] * 86, 0.95) <= error
