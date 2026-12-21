from __future__ import annotations

import pytest

from eosa.instrument.evidence.statistics_cost import kaplan_meier_median, median_interval


@pytest.mark.parametrize("n", [6, 8, 12, 30])
def test_finite_median_interval_has_declared_coverage(n: int) -> None:
    confidence = 0.95
    interval = median_interval(list(range(n)), confidence)
    assert interval is not None
    assert interval["coverage"] >= confidence


def test_censoring_changes_median_and_ties_keep_censors_in_risk_set() -> None:
    assert kaplan_meier_median([(10, True), (20, False), (25, False), (30, True)]) == {
        "elapsed_ms": 30,
        "survival": 0.0,
    }
    assert kaplan_meier_median([(0, True), (0, False)]) == {
        "elapsed_ms": 0,
        "survival": 0.5,
    }
    assert kaplan_meier_median([(0, False), (20, False)]) is None
    assert median_interval([0, 1, 2, 3, 4], 0.95) is None
