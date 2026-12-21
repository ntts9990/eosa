from __future__ import annotations

from typing import Any, cast

import pytest

from eosa.instrument.evidence.statistics_cost import (
    CostTimeError,
    kaplan_meier_median,
    median_interval,
    parse_cost_time_input,
    summarize_cost_time,
)

NOT_STARTED = {"state": "missing", "elapsed_ms": None}


def _inventory_with_a_run_that_never_started() -> dict[str, Any]:
    reached = {"state": "reached", "elapsed_ms": 20}
    runs = [
        {
            "run_id": f"run-{i}",
            "case_id": f"case-{i}",
            "arm": "candidate",
            "cluster_id": None,
            "clock_scope": "start_to_endpoint",
            "measurement_grade": True,
            "completion": NOT_STARTED if i == 0 else reached,
            "acceptance": NOT_STARTED if i == 0 else reached,
            "human_touches": None if i == 0 else 1,
            "tokens_total": None if i == 0 else 100,
            "cost_minor": None if i == 0 else 5,
        }
        for i in range(3)
    ]
    return {
        "schema": "statistics_cost_time_input.v1",
        "dependence": "independent",
        "cluster_unit": None,
        "pairing": "unpaired",
        "clock_scope": "start_to_endpoint",
        "currency": "USD",
        "confidence": 0.95,
        "fixed_sample": True,
        "sign_flip_invariance": False,
        "runs": runs,
    }


def _whole_interval(_events: int, _runs: int, _confidence: float) -> dict[str, float]:
    return {"low": 0.0, "high": 1.0}


def test_a_run_that_never_started_stays_missing_in_every_quantity() -> None:
    data = parse_cost_time_input(_inventory_with_a_run_that_never_started())
    result = cast(
        dict[str, Any],
        summarize_cost_time(data, "sha256:" + "a" * 64, _whole_interval),
    )
    arm = result["arms"]["candidate"]
    assert (arm["planned_runs"], result["counts"]["unavailable_slots"]) == (3, 1)
    for endpoint in arm["endpoints"].values():
        assert endpoint["counts"] == {
            "reached": 2, "censored": 0, "failed_before_endpoint": 0, "missing": 1,
        }
        assert endpoint["possible_reach_fraction"] == {"low": 2 / 3, "high": 1.0}
        assert endpoint["clopper_pearson"] is None
        assert endpoint["kaplan_meier_median"] is None
        assert endpoint["reached_elapsed_ms"] == {"recorded": 2, "median": 20, "max": 20}
    assert arm["human_touches"] == {"recorded": 2, "median": 1, "max": 1}
    assert arm["tokens_total"] == {"recorded": 2, "median": 100, "max": 100}
    assert arm["cost_minor"] == {"recorded": 2, "median": 5, "max": 5}
    assert arm["human_touches_median_interval"] is None
    assert "collect_missing_observations" in result["next_actions"]


@pytest.mark.parametrize(
    "endpoint, reason",
    [
        ({"state": "missing", "elapsed_ms": 0}, "ENDPOINT_TIME_INCONSISTENT"),
        ({"state": "not_started", "elapsed_ms": None}, "INVALID_COST_TIME_INPUT"),
    ],
)
def test_a_run_that_never_started_has_no_measured_zero_or_state_of_its_own(
    endpoint: dict[str, object], reason: str
) -> None:
    document = _inventory_with_a_run_that_never_started()
    document["runs"][0].update(completion=endpoint, acceptance=endpoint)
    with pytest.raises(CostTimeError, match=f"^{reason}$"):
        parse_cost_time_input(document)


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
