"""SciPy adapter for a declared one-sided exact binomial upper limit."""

from __future__ import annotations

import math
import sys
from collections.abc import Generator
from contextlib import contextmanager, suppress
from functools import cache
from threading import Timer

NOTICE_AFTER_SECONDS = 2.0
LOAD_NOTICE = (
    "eosa: loading SciPy for this calculation. "
    "The first time after an installation, this can take a minute."
)


class RareViolationLimitError(ValueError):
    """The explicit count or confidence level is invalid."""


@contextmanager
def long_load_notice() -> Generator[None]:
    """Tell the person at a terminal what a long load waits for.

    A program that reads standard error gets nothing: the error contract allows only one
    JSON object there, and the MCP server reads any text there as a failure.
    """

    def notify() -> None:
        with suppress(OSError, ValueError):
            print(LOAD_NOTICE, file=stream, flush=True)

    stream = sys.stderr
    if stream is None or not stream.isatty():
        yield
        return
    timer = Timer(NOTICE_AFTER_SECONDS, notify)
    timer.daemon = True
    timer.start()
    try:
        yield
    finally:
        timer.cancel()
        timer.join()


@cache
def _load_binomtest():
    """Load SciPy at the first calculation, so that other commands do not wait for it."""
    with long_load_notice():
        from scipy.stats import binomtest
    return binomtest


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
    binomtest = _load_binomtest()
    return float(
        binomtest(events, trials, alternative="less")
        .proportion_ci(confidence_level=confidence, method="exact")
        .high
    )


def exact_interval(events: int, trials: int, confidence: float) -> dict[str, float]:
    """Return the two-sided Clopper-Pearson interval for a resolved binomial sample."""
    binomtest = _load_binomtest()
    interval = binomtest(events, trials).proportion_ci(confidence_level=confidence, method="exact")
    return {"low": float(interval.low), "high": float(interval.high)}
