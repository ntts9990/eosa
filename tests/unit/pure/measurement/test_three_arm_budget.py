from __future__ import annotations

import json
from typing import cast

import pytest
from eosa_core.canonical import canonical_bytes

from eosa.instrument.evidence.three_arm_budget import (
    MAX_SAFE_INT,
    BudgetAttempt,
    BudgetCap,
    BudgetError,
    BudgetSlot,
    assess_budget,
)

CAP_DURATION = 100
OVER_CAP_DURATION = 110
CAP = BudgetCap("per_case_repeat_arm_cumulative_attempts", duration_ms=CAP_DURATION, cost_usd=0)


def _slot(arm: str, *usage: tuple[int | float | None, int | float | None]) -> BudgetSlot:
    return BudgetSlot(
        "case-001",
        0,
        arm,
        tuple(
            BudgetAttempt(
                duration,
                "operator_declared_unverified" if duration is not None else "unavailable",
                cost,
                "operator_declared_unverified" if cost is not None else "unavailable",
                None if index == 0 else "runner_crashed",
            )
            for index, (duration, cost) in enumerate(usage)
        ),
    )


def _assessment(
    cap: BudgetCap | None,
    baseline: BudgetSlot,
    candidate: BudgetSlot,
    control: BudgetSlot | None,
) -> dict[str, object]:
    arms = ("baseline", "candidate", "control") if control else ("baseline", "candidate")
    slots = (baseline, candidate, control) if control else (baseline, candidate)
    return assess_budget(cap, slots, planned_arms=arms)


def _claim(result: dict[str, object], name: str) -> dict[str, object]:
    return cast(dict[str, object], cast(dict[str, object], result["comparisons"])[name])


def test_reported_within_cap_includes_the_boundary_without_certification() -> None:
    result = _assessment(
        CAP,
        _slot("baseline", (60, 0)),
        _slot("candidate", (60, 0), (40, 0)),
        _slot("control", (90, 0)),
    )
    assert _claim(result, "candidate_vs_baseline")["state"] == "reported_within_cap"
    assert _claim(result, "candidate_vs_control")["state"] == "reported_within_cap"
    assert result["actual_compliance"] == "not_authenticated"
    candidate = cast(list[dict[str, object]], result["slots"])[1]
    assert candidate["duration_ms_total"] == str(CAP_DURATION)
    assert candidate["attempts"] == [
        {
            "duration_ms": 60,
            "duration_source": "operator_declared_unverified",
            "cost_usd": 0,
            "cost_source": "operator_declared_unverified",
            "retry_reason": None,
        },
        {
            "duration_ms": 40,
            "duration_source": "operator_declared_unverified",
            "cost_usd": 0,
            "cost_source": "operator_declared_unverified",
            "retry_reason": "runner_crashed",
        },
    ]


def test_control_excess_withholds_only_control_budget_claim() -> None:
    result = _assessment(
        CAP,
        _slot("baseline", (60, 0)),
        _slot("candidate", (80, 0)),
        _slot("control", (60, 0), (50, 0)),
    )
    assert _claim(result, "candidate_vs_baseline")["state"] == "reported_within_cap"
    assert _claim(result, "candidate_vs_control")["state"] == "withheld"
    assert _claim(result, "candidate_vs_control")["reason"] == "reported_over_cap"


def test_unknown_cost_and_absent_cap_remain_distinct() -> None:
    missing = _assessment(
        CAP, _slot("baseline", (60, 0)), _slot("candidate", (80, None)), _slot("control", (70, 0))
    )
    assert _claim(missing, "candidate_vs_baseline")["reason"] == "usage_unreported"
    assert _claim(missing, "candidate_vs_control")["reason"] == "usage_unreported"
    absent = _assessment(None, _slot("baseline", (60, 0)), _slot("candidate", (80, 0)), None)
    assert _claim(absent, "candidate_vs_baseline")["reason"] == "cap_absent"
    assert _claim(absent, "candidate_vs_control")["state"] == "not_planned"


def test_confirmed_excess_takes_priority_over_other_missing_usage() -> None:
    result = _assessment(
        CAP,
        _slot("baseline", (60, 0)),
        _slot("candidate", (80, 0)),
        _slot("control", (60, None), (50, 0)),
    )
    control = cast(list[dict[str, object]], result["slots"])[2]
    assert control["duration_ms_total"] == str(OVER_CAP_DURATION)
    assert control["cost_usd_total"] is None
    assert control["missing_cost_attempts"] == 1
    assert control["state"] == "reported_over_cap"
    assert _claim(result, "candidate_vs_control")["reason"] == "reported_over_cap"


def test_unstarted_slot_is_not_reported_as_zero_usage() -> None:
    result = _assessment(
        CAP, _slot("baseline", (60, 0)), _slot("candidate"), _slot("control", (70, 0))
    )
    candidate = cast(list[dict[str, object]], result["slots"])[1]
    assert candidate["state"] == "usage_unreported"
    assert candidate["duration_ms_total"] is None
    assert candidate["known_duration_ms"] is None
    assert candidate["known_cost_usd"] is None
    assert _claim(result, "candidate_vs_baseline")["reason"] == "usage_unreported"


def test_invalid_budget_values_fail_with_bounded_codes() -> None:
    with pytest.raises(BudgetError, match="INVALID_COST_AMOUNT"):
        _assessment(
            BudgetCap(CAP.scope, CAP_DURATION, 10**1000),
            _slot("baseline", (60, 0)),
            _slot("candidate", (60, 0)),
            None,
        )
    with pytest.raises(BudgetError, match="INVALID_BUDGET_SLOT"):
        _assessment(CAP, _slot("invalid", (60, 0)), _slot("candidate", (60, 0)), None)


@pytest.mark.parametrize(
    ("second", "expected_state", "expected_total"),
    [
        (0.2, "reported_within_cap", "0.3"),
        (0.20000000000000004, "reported_over_cap", "0.30000000000000004"),
        (0.19999999999999998, "reported_within_cap", "0.29999999999999998"),
    ],
)
def test_decimal_usd_boundary_uses_reported_numeric_values(
    second: float, expected_state: str, expected_total: str
) -> None:
    second = json.loads(canonical_bytes({"cost_usd": second}))["cost_usd"]
    cap = BudgetCap(CAP.scope, CAP_DURATION, 0.3)
    result = _assessment(
        cap,
        _slot("baseline", (10, 0)),
        _slot("candidate", (10, 0.1), (10, second)),
        None,
    )
    candidate = cast(list[dict[str, object]], result["slots"])[1]
    assert candidate["cost_usd_total"] == expected_total
    assert candidate["state"] == expected_state
    assert cast(list[dict[str, object]], candidate["attempts"])[1]["cost_usd"] == second


def test_small_exponent_cost_and_zero_remain_distinct_from_missing() -> None:
    cap = BudgetCap(CAP.scope, CAP_DURATION, 3e-7)
    within = _assessment(
        cap,
        _slot("baseline", (10, 0)),
        _slot("candidate", (10, 1e-7), (10, 2e-7)),
        None,
    )
    candidate = cast(list[dict[str, object]], within["slots"])[1]
    assert candidate["state"] == "reported_within_cap"
    assert candidate["cost_usd_total"] == "0.0000003"
    cap_zero = BudgetCap(CAP.scope, CAP_DURATION, 0)
    partial = _assessment(
        cap_zero,
        _slot("baseline", (10, 0)),
        _slot("candidate", (10, None), (10, 1e-7)),
        None,
    )
    candidate = cast(list[dict[str, object]], partial["slots"])[1]
    assert candidate["state"] == "reported_over_cap"
    assert candidate["missing_cost_attempts"] == 1
    assert candidate["cost_usd_total"] is None
    assert candidate["known_cost_usd"] == "0.0000001"


@pytest.mark.parametrize(
    ("cap_duration", "durations", "expected_state", "expected_total"),
    [
        (11, (10.5,), "reported_within_cap", "10.5"),
        (10, (10.5,), "reported_over_cap", "10.5"),
        (1, (0.1, 0.2), "reported_within_cap", "0.3"),
        (0, (0.1, 0.2), "reported_over_cap", "0.3"),
        (3, (1.1, 1.9), "reported_within_cap", "3"),
        (7, (2.1, 2.2, 2.7), "reported_within_cap", "7"),
        (100, (100, 1e-20), "reported_over_cap", "100.00000000000000000001"),
        (2**53 - 1, (2**53 - 1, 1e-15), "reported_over_cap", "9007199254740991.000000000000001"),
        (0, (0, 5e-324), "reported_over_cap", "0." + "0" * 323 + "5"),
    ],
)
def test_fractional_duration_is_added_and_compared_without_rounding(
    cap_duration: int,
    durations: tuple[int | float, ...],
    expected_state: str,
    expected_total: str,
) -> None:
    result = _assessment(
        BudgetCap(CAP.scope, cap_duration, 0),
        _slot("baseline", (0, 0)),
        _slot("candidate", *((duration, 0) for duration in durations)),
        None,
    )
    candidate = cast(list[dict[str, object]], result["slots"])[1]
    assert candidate["state"] == expected_state
    assert candidate["duration_ms_total"] == candidate["known_duration_ms"] == expected_total
    attempts = cast(list[dict[str, object]], candidate["attempts"])
    assert tuple(attempt["duration_ms"] for attempt in attempts) == durations


def test_binary_float_addition_would_misjudge_the_equal_duration_case() -> None:
    boundary = 7
    assert 2.1 + 2.2 + 2.7 > boundary
    assert 100 + 1e-20 == CAP_DURATION


def test_cost_total_keeps_digits_beyond_the_default_decimal_precision() -> None:
    result = _assessment(
        BudgetCap(CAP.scope, CAP_DURATION, 2**53 - 1),
        _slot("baseline", (0, 0)),
        _slot("candidate", (0, 2**53 - 1), (0, 1e-15)),
        None,
    )
    candidate = cast(list[dict[str, object]], result["slots"])[1]
    assert candidate["cost_usd_total"] == "9007199254740991.000000000000001"
    assert candidate["state"] == "reported_over_cap"


@pytest.mark.parametrize("duration", [-0.5, float("nan"), float("inf"), 2.0**53, 10**1000, True])
def test_invalid_reported_duration_is_rejected(duration: float) -> None:
    with pytest.raises(BudgetError, match="INVALID_DURATION_AMOUNT"):
        _assessment(CAP, _slot("baseline", (duration, 0)), _slot("candidate", (1, 0)), None)


def test_duration_cap_stays_an_integer() -> None:
    cap = BudgetCap(CAP.scope, cast(int, 10.5), 0)
    with pytest.raises(BudgetError, match="INVALID_BUDGET_CAP"):
        _assessment(cap, _slot("baseline", (1, 0)), _slot("candidate", (1, 0)), None)


@pytest.mark.parametrize(
    ("amounts", "expected"),
    [
        ((0,), "0"),
        ((0.0,), "0"),
        ((0.5,), "0.5"),
        ((0.25, 0.25), "0.5"),
        ((0.49, 0.01), "0.5"),
        ((99.5, 0.5), "100"),
        ((100,), "100"),
        ((1e-7,), "0.0000001"),
        ((1.5e-7, 1.5e-7), "0.0000003"),
        ((5e-324,), "0." + "0" * 323 + "5"),
        ((1e15, 0.1), "1000000000000000.1"),
        ((MAX_SAFE_INT, MAX_SAFE_INT), "18014398509481982"),
    ],
)
def test_totals_have_no_exponent_and_no_trailing_zero(
    amounts: tuple[float, ...], expected: str
) -> None:
    cap = BudgetCap(CAP.scope, MAX_SAFE_INT, MAX_SAFE_INT)
    result = _assessment(
        cap,
        _slot("baseline", (0, 0)),
        _slot("candidate", *((amount, amount) for amount in amounts)),
        None,
    )
    candidate = cast(list[dict[str, object]], result["slots"])[1]
    for field in ("duration_ms_total", "known_duration_ms", "cost_usd_total", "known_cost_usd"):
        assert candidate[field] == expected
