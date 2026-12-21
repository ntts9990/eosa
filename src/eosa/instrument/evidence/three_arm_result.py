"""Verify arithmetic and cross-field claims in a three-arm JSON result."""

from __future__ import annotations

import math
from typing import cast

from eosa.instrument.evidence.three_arm_budget import (
    BudgetAttempt,
    BudgetCap,
    BudgetError,
    BudgetSlot,
    assess_budget,
)
from eosa.instrument.evidence.three_arm_comparison import (
    resolve_final_decision,
    uses_transcribed_judgment,
)

COMPARISONS = ("candidate_vs_baseline", "candidate_vs_control")
ARMS = ("baseline", "candidate", "control")


class ResultConsistencyError(ValueError):
    """A bounded code for a result that conflicts with its own reported facts."""


def _object(value: object) -> dict[str, object]:
    if type(value) is not dict:
        raise ResultConsistencyError("INVALID_RESULT_SHAPE")
    return cast(dict[str, object], value)


def _items(value: object) -> list[object]:
    if type(value) is not list:
        raise ResultConsistencyError("INVALID_RESULT_SHAPE")
    return cast(list[object], value)


def _budget(value: object) -> dict[str, object]:
    supplied = _object(value)
    try:
        raw_cap = supplied["cap"]
        cap = (
            None
            if raw_cap is None
            else BudgetCap(
                cast(str, _object(raw_cap)["scope"]),
                cast(int, _object(raw_cap)["duration_ms"]),
                cast(int | float, _object(raw_cap)["cost_usd"]),
            )
        )
        raw_arms = _object(supplied["arms"])
        planned_arms = ARMS if "control" in raw_arms else ARMS[:2]
        slots: list[BudgetSlot] = []
        for raw_slot in _items(supplied["slots"]):
            slot = _object(raw_slot)
            attempts = tuple(
                BudgetAttempt(
                    cast(int | float | None, _object(raw)["duration_ms"]),
                    cast(str, _object(raw)["duration_source"]),
                    cast(int | float | None, _object(raw)["cost_usd"]),
                    cast(str, _object(raw)["cost_source"]),
                    cast(str | None, _object(raw)["retry_reason"]),
                )
                for raw in _items(slot["attempts"])
            )
            slots.append(
                BudgetSlot(
                    cast(str, slot["case_id"]),
                    cast(int, slot["repeat_id"]),
                    cast(str, slot["arm"]),
                    attempts,
                )
            )
        expected = assess_budget(cap, slots, planned_arms=planned_arms)
    except (BudgetError, KeyError, TypeError, OverflowError) as exc:
        raise ResultConsistencyError("INVALID_BUDGET_REPORT") from exc
    if supplied != expected:
        raise ResultConsistencyError("BUDGET_REPORT_MISMATCH")
    return supplied


def _finite_number(value: object) -> float:
    if type(value) not in (int, float):
        raise ResultConsistencyError("INVALID_RESULT_SHAPE")
    try:
        number = float(cast(int | float, value))
    except OverflowError as exc:
        raise ResultConsistencyError("INVALID_RESULT_SHAPE") from exc
    if not math.isfinite(number):
        raise ResultConsistencyError("INVALID_RESULT_SHAPE")
    return number


def _comparison(name: str, report: dict[str, object], split: str, minimum: float) -> None:
    row = _object(_object(report["comparisons"])[name])
    budget = _object(report["budget"])
    state = cast(str, row["state"])
    if state == "measured":
        nominal = _object(row["interval_95"])
        adjusted = _object(row["simultaneous_interval"])
        for interval in (nominal, adjusted):
            if _finite_number(interval["low"]) > _finite_number(interval["high"]):
                raise ResultConsistencyError("RESULT_INVARIANT_MISMATCH")
        statistical = "supported" if _finite_number(adjusted["low"]) > minimum else "not_supported"
    else:
        statistical = "withheld"
    if row["statistical_decision"] != statistical:
        raise ResultConsistencyError("DECISION_REPORT_MISMATCH")
    claim = _object(_object(budget["comparisons"])[name])
    final, reason = resolve_final_decision(
        state,
        cast(str | None, row["reason"]),
        statistical,
        split,
        claim,
        transcribed=uses_transcribed_judgment(name, _object(report["slot_issues"])),
    )
    if (row["decision"], row["decision_reason"]) != (final, reason):
        raise ResultConsistencyError("DECISION_REPORT_MISMATCH")
    counts = row["counts"]
    if counts is not None:
        population = _object(counts)
        if cast(int, population["complete_cases"]) > cast(int, population["planned_cases"]) or cast(
            int, row["both_wrong"]
        ) > cast(int, population["complete_cases"]):
            raise ResultConsistencyError("RESULT_INVARIANT_MISMATCH")


def _metric(value: object) -> None:
    for arm in _object(value).values():
        row = _object(arm)
        numerator = cast(int, row["numerator"])
        denominator = cast(int, row["denominator"])
        if numerator > denominator:
            raise ResultConsistencyError("RESULT_INVARIANT_MISMATCH")
        expected = numerator / denominator if denominator else None
        if row["rate"] != expected:
            raise ResultConsistencyError("RESULT_INVARIANT_MISMATCH")


def validate_three_arm_result(value: object) -> None:
    """Check one schema-admitted report before it is trusted or re-emitted.

    JSON Schema checks field types and states first. This function recomputes
    budget arithmetic, arm aggregation, budget comparisons, and final decisions.
    It cannot authenticate source executions or recover omitted case outcomes.
    """
    report = _object(value)
    try:
        budget = _budget(report["budget"])
        comparisons = _object(report["comparisons"])
        scope = _object(report["scope"])
        split = cast(str, scope["split"])
        minimum = _finite_number(report["minimum_difference"])
        for name in COMPARISONS:
            _comparison(name, report, split, minimum)
        measured = any(_object(comparisons[name])["state"] == "measured" for name in COMPARISONS)
        if report["state"] != ("measured" if measured else "not_measured"):
            raise ResultConsistencyError("RESULT_INVARIANT_MISMATCH")
        slots = _items(budget["slots"])
        population = _object(report["population"])
        if (
            population["planned_slots"] != len(slots)
            or population["planned_primary_slots"]
            != sum(_object(slot)["repeat_id"] == 0 for slot in slots)
            or population["planned_cases"]
            != len({cast(str, _object(slot)["case_id"]) for slot in slots})
        ):
            raise ResultConsistencyError("RESULT_INVARIANT_MISMATCH")
        for name in ("unnecessary_action_rate", "opposite_direction_error_rate"):
            _metric(report[name])
        for arm in _object(report["repeat_agreement"]).values():
            row = _object(arm)
            if cast(int, row["agree"]) > cast(int, row["observed_pairs"]):
                raise ResultConsistencyError("RESULT_INVARIANT_MISMATCH")
    except (KeyError, TypeError) as exc:
        raise ResultConsistencyError("INVALID_RESULT_SHAPE") from exc
