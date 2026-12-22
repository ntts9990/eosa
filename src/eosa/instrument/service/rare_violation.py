"""SciPy adapter for a declared one-sided exact binomial upper limit."""

from __future__ import annotations

import math

from scipy.stats import binomtest


class RareViolationLimitError(ValueError):
    """The explicit count or confidence level is invalid."""


def exact_upper_limit(events: int, trials: int, *, confidence: float) -> float:
    """Return the Clopper-Pearson upper endpoint for a one-sided interval.

    `events` is the declared violation count. The caller fixes the planned
    independent-opportunity denominator and handles missing opportunities.
    """
    if (
        type(events) is not int
        or type(trials) is not int
        or trials < 1
        or not 0 <= events <= trials
    ):
        raise RareViolationLimitError("INVALID_BINOMIAL_COUNT")
    if type(confidence) is not float or not math.isfinite(confidence) or not 0 < confidence < 1:
        raise RareViolationLimitError("INVALID_CONFIDENCE")
    return float(
        binomtest(events, trials, alternative="less")
        .proportion_ci(confidence_level=confidence, method="exact")
        .high
    )


def exact_interval(events: int, trials: int, confidence: float) -> dict[str, float]:
    """Return the two-sided Clopper-Pearson interval for a resolved binomial sample."""
    interval = binomtest(events, trials).proportion_ci(confidence_level=confidence, method="exact")
    return {"low": float(interval.low), "high": float(interval.high)}
