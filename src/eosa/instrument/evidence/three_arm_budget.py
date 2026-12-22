"""Check declared per-slot limits against reported cumulative attempt usage."""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Context, Decimal, Inexact, localcontext
from typing import cast

ARMS = ("baseline", "candidate", "control")
SCOPE = "per_case_repeat_arm_cumulative_attempts"
MAX_SAFE_INT = 2**53 - 1
MAX_SLOTS = 30_000
MAX_ATTEMPTS = 4
# A sum of accepted JSON numbers spans fewer than 400 decimal digits.
_EXACT = Context(prec=400, traps=[Inexact])


class BudgetError(ValueError):
    """An invalid budget declaration or reported attempt."""


@dataclass(frozen=True, slots=True)
class BudgetCap:
    scope: str
    duration_ms: int
    cost_usd: int | float


@dataclass(frozen=True, slots=True)
class BudgetAttempt:
    duration_ms: int | float | None
    duration_source: str
    cost_usd: int | float | None
    cost_source: str
    retry_reason: str | None


@dataclass(frozen=True, slots=True)
class BudgetSlot:
    case_id: str
    repeat_id: int
    arm: str
    attempts: tuple[BudgetAttempt, ...]


def _amount(value: object, code: str) -> Decimal:
    if type(value) not in (int, float):
        raise BudgetError(code)
    numeric = cast(int | float, value)
    try:
        finite = math.isfinite(numeric)
    except OverflowError as exc:
        raise BudgetError(code) from exc
    if not finite or numeric < 0 or numeric > MAX_SAFE_INT:
        raise BudgetError(code)
    return Decimal(str(numeric))


def _cost(value: object) -> Decimal:
    return _amount(value, "INVALID_COST_AMOUNT")


def _duration(value: object) -> Decimal:
    return _amount(value, "INVALID_DURATION_AMOUNT")


def usage_source(value: object) -> str:
    """Name the only source claim that agrees with a present or absent amount."""
    return "unavailable" if value is None else "operator_declared_unverified"


def _total(amounts: list[Decimal]) -> Decimal:
    """Add decimal amounts without rounding."""
    with localcontext(_EXACT):
        return sum(amounts, Decimal(0))


def _spelling(amount: Decimal) -> str:
    """Write one total without an exponent or a trailing fractional zero."""
    text = format(amount, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def _cap(cap: BudgetCap | None) -> Decimal | None:
    if cap is None:
        return None
    if (
        type(cap) is not BudgetCap
        or cap.scope != SCOPE
        or type(cap.duration_ms) is not int
        or not 0 <= cap.duration_ms <= MAX_SAFE_INT
    ):
        raise BudgetError("INVALID_BUDGET_CAP")
    return _cost(cap.cost_usd)


def _attempt(attempt: BudgetAttempt) -> None:
    if type(attempt) is not BudgetAttempt:
        raise BudgetError("INVALID_BUDGET_ATTEMPT")
    if attempt.duration_ms is not None:
        _duration(attempt.duration_ms)
    if attempt.duration_source != usage_source(attempt.duration_ms):
        raise BudgetError("INVALID_DURATION_SOURCE")
    if attempt.cost_usd is not None:
        _cost(attempt.cost_usd)
    if attempt.cost_source != usage_source(attempt.cost_usd):
        raise BudgetError("INVALID_COST_SOURCE")
    if attempt.retry_reason is not None and (
        type(attempt.retry_reason) is not str or not attempt.retry_reason
    ):
        raise BudgetError("INVALID_RETRY_REASON")


def _slot(slot: BudgetSlot, cap: BudgetCap | None, cost_cap: Decimal | None) -> dict[str, object]:
    if (
        type(slot) is not BudgetSlot
        or type(slot.case_id) is not str
        or not slot.case_id
        or type(slot.repeat_id) is not int
        or not 0 <= slot.repeat_id <= MAX_SAFE_INT
        or slot.arm not in ARMS
        or type(slot.attempts) is not tuple
        or len(slot.attempts) > MAX_ATTEMPTS
    ):
        raise BudgetError("INVALID_BUDGET_SLOT")
    for attempt in slot.attempts:
        _attempt(attempt)
    missing_duration = sum(attempt.duration_ms is None for attempt in slot.attempts)
    missing_cost = sum(attempt.cost_usd is None for attempt in slot.attempts)
    duration_known = _total(
        [
            _duration(attempt.duration_ms)
            for attempt in slot.attempts
            if attempt.duration_ms is not None
        ]
    )
    cost_known = _total(
        [_cost(attempt.cost_usd) for attempt in slot.attempts if attempt.cost_usd is not None]
    )
    if cap is None:
        state = "cap_absent"
    elif duration_known > cap.duration_ms or cost_known > cast(Decimal, cost_cap):
        state = "reported_over_cap"
    elif not slot.attempts or missing_duration or missing_cost:
        state = "usage_unreported"
    else:
        state = "reported_within_cap"
    duration, cost = _spelling(duration_known), _spelling(cost_known)
    return {
        "case_id": slot.case_id,
        "repeat_id": slot.repeat_id,
        "arm": slot.arm,
        "state": state,
        "duration_ms_total": duration if slot.attempts and not missing_duration else None,
        "cost_usd_total": cost if slot.attempts and not missing_cost else None,
        "known_duration_ms": duration if slot.attempts else None,
        "known_cost_usd": cost if slot.attempts else None,
        "missing_duration_attempts": missing_duration,
        "missing_cost_attempts": missing_cost,
        "attempts": [
            {
                "duration_ms": attempt.duration_ms,
                "duration_source": attempt.duration_source,
                "cost_usd": attempt.cost_usd,
                "cost_source": attempt.cost_source,
                "retry_reason": attempt.retry_reason,
            }
            for attempt in slot.attempts
        ],
    }


def _arm_state(rows: list[dict[str, object]]) -> dict[str, object]:
    counts = Counter(cast(str, row["state"]) for row in rows)
    state = next(
        (
            candidate
            for candidate in (
                "reported_over_cap",
                "usage_unreported",
                "cap_absent",
                "reported_within_cap",
            )
            if counts[candidate]
        ),
        "usage_unreported",
    )
    return {"state": state, "slots": len(rows), "states": dict(sorted(counts.items()))}


def _claim(arms: dict[str, dict[str, object]], left: str, right: str) -> dict[str, object]:
    if left not in arms or right not in arms:
        return {"state": "not_planned", "reason": "control_not_planned"}
    left_state, right_state = arms[left]["state"], arms[right]["state"]
    if left_state == right_state == "reported_within_cap":
        return {"state": "reported_within_cap", "reason": None}
    for reason in ("reported_over_cap", "usage_unreported", "cap_absent"):
        if reason in (left_state, right_state):
            return {"state": "withheld", "reason": reason}
    raise BudgetError("INVALID_BUDGET_STATE")


def assess_budget(
    cap: BudgetCap | None,
    slots: Sequence[BudgetSlot | None],
    *,
    planned_arms: tuple[str, ...],
) -> dict[str, object]:
    """Separate reported limit status from authenticated compliance."""
    cost_cap = _cap(cap)
    if type(slots) not in (tuple, list) or len(slots) > MAX_SLOTS:
        raise BudgetError("INVALID_BUDGET_POPULATION")
    if planned_arms not in (("baseline", "candidate"), ("baseline", "candidate", "control")):
        raise BudgetError("INVALID_BUDGET_ARMS")
    if any(slot is None for slot in slots):
        raise BudgetError("INVALID_BUDGET_SLOT")
    for slot in slots:
        if type(slot) is not BudgetSlot or slot.arm not in ARMS:
            raise BudgetError("INVALID_BUDGET_SLOT")
        try:
            slot.case_id.encode("utf-8")
        except UnicodeError as exc:
            raise BudgetError("INVALID_BUDGET_SLOT") from exc
    ordered = sorted(
        cast(Sequence[BudgetSlot], slots),
        key=lambda slot: (slot.case_id.encode("utf-8"), slot.repeat_id, ARMS.index(slot.arm)),
    )
    keys = [(slot.case_id, slot.repeat_id, slot.arm) for slot in ordered]
    if len(set(keys)) != len(keys) or any(slot.arm not in planned_arms for slot in ordered):
        raise BudgetError("INVALID_BUDGET_SLOT")
    results = [_slot(slot, cap, cost_cap) for slot in ordered]
    arms = {arm: _arm_state([row for row in results if row["arm"] == arm]) for arm in planned_arms}
    return {
        "cap": None
        if cap is None
        else {
            "scope": cap.scope,
            "duration_ms": cap.duration_ms,
            "cost_usd": cap.cost_usd,
        },
        "slots": results,
        "arms": arms,
        "comparisons": {
            "candidate_vs_baseline": _claim(arms, "baseline", "candidate"),
            "candidate_vs_control": _claim(arms, "control", "candidate"),
        },
        "actual_compliance": "not_authenticated",
    }
