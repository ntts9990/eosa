from __future__ import annotations

import math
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
            "cost_amount": None if i == 0 else 5,
            "run_elapsed_ms": None if i == 0 else 25,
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
        "additional_repeat_slots_excluded": 0,
        "runs": runs,
    }


def _whole_interval(_events: int, _runs: int, _confidence: float) -> dict[str, float]:
    return {"low": 0.0, "high": 1.0}


def _summarize(document: dict[str, Any]) -> dict[str, Any]:
    data = parse_cost_time_input(document)
    return cast(
        dict[str, Any],
        summarize_cost_time(data, "sha256:" + "a" * 64, _whole_interval),
    )


def _inventory_with(field: str, values: list[object]) -> dict[str, Any]:
    document = _inventory_with_a_run_that_never_started()
    row = document["runs"][1]
    document["runs"] = [
        row | {"run_id": f"run-{i}", "case_id": f"case-{i}", field: value}
        for i, value in enumerate(values)
    ]
    return document


def test_a_run_that_never_started_stays_missing_in_every_quantity() -> None:
    result = _summarize(_inventory_with_a_run_that_never_started())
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
    assert arm["cost_amount"] == {"recorded": 2, "median": 5, "max": 5}
    assert arm["run_elapsed_ms"] == {"recorded": 2, "median": 25, "max": 25}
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


@pytest.mark.parametrize(
    "amounts, recorded, median, maximum",
    [
        # The shortest decimal text of each number decides the median, so no binary tail stays.
        ([0.1, 0.2], 2, "0.15", "0.2"),
        ([0.0042], 1, "0.0042", "0.0042"),
        ([0.0042, None], 1, "0.0042", "0.0042"),
        ([1e-7, 3e-7], 2, "2e-07", "3e-07"),
        ([0, 0.0042], 2, "0.0021", "0.0042"),
        ([1, 0.5], 2, "0.75", "1"),
        ([4, 0.1, 0.2], 3, "0.2", "4"),
        ([1, 2], 2, "1.5", "2"),
        ([4, 4.0], 2, "4", "4"),
        ([10**12, 1e12], 2, "1000000000000", "1000000000000"),
        # The exact median has more digits than a double can hold and rounds to a whole number.
        ([10**12, 1e-7], 2, "500000000000", "1000000000000"),
        ([0, 0.0], 2, "0", "0"),
        ([-0.0], 1, "0", "0"),
        ([None], 0, "None", "None"),
    ],
)
def test_cost_amounts_are_summarized_in_decimal_arithmetic(
    amounts: list[object], recorded: int, median: str, maximum: str
) -> None:
    summary = _summarize(_inventory_with("cost_amount", amounts))["arms"]["candidate"]
    cost = summary["cost_amount"]
    # Compare the text: 4.0 and -0.0 are equal to 4 and 0 as numbers.
    assert (cost["recorded"], str(cost["median"]), str(cost["max"])) == (
        recorded, median, maximum,
    )


@pytest.mark.parametrize(
    "amount",
    [
        -1, -0.0042, -1e-7, math.inf, -math.inf, math.nan, True, False, "0.0042", "",
        10**12 + 1, 1e12 + 0.5, [0.0042],
    ],
)
def test_a_value_that_is_not_an_amount_is_refused(amount: object) -> None:
    with pytest.raises(CostTimeError, match="^INVALID_COST_TIME_QUANTITY$"):
        parse_cost_time_input(_inventory_with("cost_amount", [amount]))


@pytest.mark.parametrize("amount", [0, 0.0042])
def test_an_amount_needs_a_declared_currency(amount: float) -> None:
    document = _inventory_with("cost_amount", [amount])
    document["currency"] = None
    with pytest.raises(CostTimeError, match="^COST_UNIT_REQUIRED$"):
        parse_cost_time_input(document)


@pytest.mark.parametrize("field", ["tokens_total", "human_touches", "run_elapsed_ms"])
@pytest.mark.parametrize("value", [20.5, 30.0, -1, True, "30", 10**12 + 1])
def test_only_the_cost_may_have_decimals(field: str, value: object) -> None:
    with pytest.raises(CostTimeError, match="^INVALID_COST_TIME_QUANTITY$"):
        parse_cost_time_input(_inventory_with(field, [value]))


def test_a_run_cannot_reach_completion_after_it_ended() -> None:
    # The row reaches completion and acceptance at 20 ms.
    with pytest.raises(CostTimeError, match="^ENDPOINT_ORDER_INCONSISTENT$"):
        parse_cost_time_input(_inventory_with("run_elapsed_ms", [19]))
    document = _inventory_with("run_elapsed_ms", [20, None])
    for row in document["runs"]:
        row["acceptance"] = {"state": "reached", "elapsed_ms": 900}
    summary = _summarize(document)["arms"]["candidate"]["run_elapsed_ms"]
    assert summary == {"recorded": 1, "median": 20, "max": 20}


def test_run_time_never_replaces_an_endpoint_observation() -> None:
    times = [25, 400, None, 90, 70, 60]
    document = _inventory_with("run_elapsed_ms", list(times))
    document["runs"][3].update(completion=NOT_STARTED, acceptance=NOT_STARTED)
    failed = {"state": "failed_before_endpoint", "elapsed_ms": None}
    document["runs"][4].update(completion=failed, acceptance=failed)
    known = _summarize(document)
    for row in document["runs"]:
        row["run_elapsed_ms"] = None
    unknown = _summarize(document)
    arm = known["arms"]["candidate"]
    assert arm.pop("run_elapsed_ms") == {"recorded": 5, "median": 70, "max": 400}
    assert unknown["arms"]["candidate"].pop("run_elapsed_ms") == {
        "recorded": 0, "median": None, "max": None,
    }
    assert known == unknown
    assert arm["endpoints"]["completion"]["counts"]["missing"] == 1
    assert known["counts"]["unavailable_slots"] == 1


def test_excluded_repeat_slots_are_counted_and_change_nothing_else() -> None:
    document = _inventory_with_a_run_that_never_started()
    alone = _summarize(document)
    document["additional_repeat_slots_excluded"] = 4
    repeated = _summarize(document)
    assert alone["counts"].pop("additional_repeat_slots_excluded") == 0
    assert repeated["counts"].pop("additional_repeat_slots_excluded") == 4  # noqa: PLR2004
    assert alone == repeated


@pytest.mark.parametrize("value", [None, -1, 1.0, True, "1", 2**53])
def test_excluded_repeat_slots_need_a_whole_count(value: object) -> None:
    document = _inventory_with_a_run_that_never_started()
    document["additional_repeat_slots_excluded"] = value
    with pytest.raises(CostTimeError, match="^INVALID_COST_TIME_QUANTITY$"):
        parse_cost_time_input(document)


@pytest.mark.parametrize("location", ["input", "run"])
def test_new_members_are_required_and_the_old_cost_name_is_refused(location: str) -> None:
    names = (
        ("additional_repeat_slots_excluded",)
        if location == "input"
        else ("cost_amount", "run_elapsed_ms")
    )
    for name in names:
        document = _inventory_with_a_run_that_never_started()
        row = document if location == "input" else document["runs"][1]
        del row[name]
        with pytest.raises(CostTimeError, match="^INVALID_COST_TIME_INPUT$"):
            parse_cost_time_input(document)
    document = _inventory_with_a_run_that_never_started()
    document["runs"][1]["cost_minor"] = 5
    with pytest.raises(CostTimeError, match="^INVALID_COST_TIME_INPUT$"):
        parse_cost_time_input(document)
