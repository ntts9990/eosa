"""Validate bounded three-arm source slots and project primary paired outcomes."""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from typing import cast

from eosa.instrument.evidence.common_paired import (
    ArmValue,
    Case,
    CommonInput,
    CommonPairedError,
    parse_common_arm,
)
from eosa.instrument.evidence.three_arm_budget import (
    MAX_ATTEMPTS,
    MAX_SAFE_INT,
    BudgetAttempt,
    BudgetSlot,
    usage_source,
)
from eosa.instrument.evidence.three_arm_comparison import TRANSCRIBED_JUDGMENT

INPUT_SCHEMA = "goppi_eosa.paired_binary_common_input.v2"
INVALID_RECORD_CODE = "INVALID_RECORD"
ARMS = ("baseline", "candidate", "control")
MAX_CASES = 10_000
MAX_REPEAT_ID = 1024
MAX_SLOTS = 30_000
MAX_INFRA_RETRIES = MAX_ATTEMPTS - 1
MAX_NAME_LENGTH = 128
_DIGEST = re.compile(r"[0-9a-f]{64}")
_ATTACHMENT = re.compile(r"sha256:[0-9a-f]{64}")
_MISSING = ArmValue("missing", None, "unknown")
_GRADED_ORIGIN = "goppi_verifier_recomputed"
_UNGRADED_ORIGIN = "not_evaluated"
_PROFILE_ORIGINS = {
    "operator_json_stdio_v1": TRANSCRIBED_JUDGMENT,
    "goppi_exact_match_v1": _GRADED_ORIGIN,
}
_ATTACHED_STATES = frozenset(
    {
        ("observed", "graded_observed", _GRADED_ORIGIN),
        ("observed", "graded_observed", TRANSCRIBED_JUDGMENT),
        ("missing", "graded_missing", _GRADED_ORIGIN),
        ("missing", "missing", _UNGRADED_ORIGIN),
        ("endpoint_failure", "endpoint_failure", _UNGRADED_ORIGIN),
    }
)
_EXCLUDED_STATES = frozenset(
    {
        ("graded_observed", _GRADED_ORIGIN),
        ("graded_observed", TRANSCRIBED_JUDGMENT),
        ("graded_missing", _UNGRADED_ORIGIN),
    }
)


class ThreeArmInputError(ValueError):
    """A bounded error code for malformed or inconsistent source records."""


@dataclass(frozen=True, slots=True)
class ThreeArmProjection:
    primary: CommonInput
    controls: dict[str, ArmValue] | None
    slot_issues: dict[str, int]
    repeat_agreement: dict[str, dict[str, int]]
    primary_actions: dict[str, dict[str, str | None]]
    budget_slots: tuple[BudgetSlot, ...]
    budget_state_claims: dict[tuple[str, int, str], str | None]
    budget_metadata_claims: dict[tuple[str, int, str], bool]


@dataclass(frozen=True, slots=True)
class _SlotRule:
    """What the declaration fixes for one slot."""

    condition: str | None
    excludes: bool
    graded_origin: str


@dataclass(frozen=True, slots=True)
class _Slot:
    digest: str
    outcome: ArmValue
    condition_issue: str | None
    transcribed: bool
    action: str | None
    attempts: tuple[BudgetAttempt, ...]
    budget_state: str | None
    has_counts: bool


def _record(
    value: object, required: set[str], optional: set[str] | None = None
) -> dict[str, object]:
    if type(value) is not dict:
        raise ThreeArmInputError(INVALID_RECORD_CODE)
    fields = cast(dict[str, object], value)
    if any(type(key) is not str for key in fields) or not required <= fields.keys() <= (
        required | (optional or set())
    ):
        raise ThreeArmInputError(INVALID_RECORD_CODE)
    return fields


def _integer(value: object, minimum: int, maximum: int, code: str) -> int:
    if type(value) is not int or not minimum <= value <= maximum:
        raise ThreeArmInputError(code)
    return value


def _name(value: object, code: str) -> str:
    if type(value) is not str or not value or len(value) > MAX_NAME_LENGTH:
        raise ThreeArmInputError(code)
    try:
        value.encode("utf-8")
    except UnicodeError as exc:
        raise ThreeArmInputError(code) from exc
    return value


def _digest(value: object) -> str:
    if type(value) is not str or _DIGEST.fullmatch(value) is None:
        raise ThreeArmInputError("INVALID_CONDITION_DIGEST")
    return value


def _amount(value: object, code: str) -> int | float | None:
    """Admit an unavailable value or a finite nonnegative JSON number."""
    if value is None:
        return None
    if type(value) not in (int, float):
        raise ThreeArmInputError(code)
    numeric = cast(int | float, value)
    try:
        finite = math.isfinite(numeric)
    except OverflowError as exc:
        raise ThreeArmInputError(code) from exc
    if not finite or not 0 <= numeric <= MAX_SAFE_INT:
        raise ThreeArmInputError(code)
    return numeric


def _attempts(  # noqa: C901
    value: object, reserved: int, retries: int
) -> tuple[BudgetAttempt, ...]:
    if type(value) is not list:
        raise ThreeArmInputError("INVALID_ATTEMPTS")
    attempts = cast(list[object], value)
    if len(attempts) > MAX_ATTEMPTS or len(attempts) != reserved or reserved > retries + 1:
        raise ThreeArmInputError("RESERVATION_ATTEMPT_MISMATCH")
    previous_sequence = 0
    parsed: list[BudgetAttempt] = []
    for index, item in enumerate(attempts):
        fields = _record(
            item,
            {
                "attempt_index",
                "reservation_sequence",
                "retry_reason",
                "attachment_sha256",
                "duration_ms",
                "duration_source",
                "cost_usd",
                "cost_source",
            },
        )
        if _integer(fields["attempt_index"], 0, MAX_ATTEMPTS, "INVALID_ATTEMPT_INDEX") != index:
            raise ThreeArmInputError("INVALID_ATTEMPT_INDEX")
        sequence = _integer(
            fields["reservation_sequence"], 1, MAX_SAFE_INT, "INVALID_RESERVATION_SEQUENCE"
        )
        if sequence <= previous_sequence:
            raise ThreeArmInputError("RESERVATION_SEQUENCE_REVERSED")
        previous_sequence = sequence
        retry_reason = fields["retry_reason"]
        if (index == 0 and retry_reason is not None) or (
            index > 0 and (type(retry_reason) is not str or not retry_reason)
        ):
            raise ThreeArmInputError("INVALID_RETRY_REASON")
        attachment = fields["attachment_sha256"]
        if attachment is not None and (
            type(attachment) is not str or _ATTACHMENT.fullmatch(attachment) is None
        ):
            raise ThreeArmInputError("INVALID_ATTACHMENT")
        duration = _amount(fields["duration_ms"], "INVALID_DURATION")
        duration_source = usage_source(duration)
        if fields["duration_source"] != duration_source:
            raise ThreeArmInputError("INVALID_DURATION_SOURCE")
        cost = _amount(fields["cost_usd"], "INVALID_COST")
        cost_source = usage_source(cost)
        if fields["cost_source"] != cost_source:
            raise ThreeArmInputError("INVALID_COST_SOURCE")
        parsed.append(
            BudgetAttempt(
                duration,
                duration_source,
                cost,
                cost_source,
                cast(str | None, retry_reason),
            )
        )
    return tuple(parsed)


def _budget_metadata(data: dict[str, object], attempts: tuple[BudgetAttempt, ...]) -> bool:
    if "actual_compliance" in data and data["actual_compliance"] != "not_authenticated":
        raise ThreeArmInputError("INVALID_ACTUAL_COMPLIANCE")
    has_counts = "unreported_attempts" in data
    if has_counts != ("actual_compliance" in data):
        raise ThreeArmInputError("BUDGET_METADATA_INCOMPLETE")
    if not has_counts:
        return False
    reported = _record(data["unreported_attempts"], {"duration_ms", "cost_usd"})
    duration_missing = _integer(
        reported["duration_ms"], 0, MAX_ATTEMPTS, "INVALID_UNREPORTED_ATTEMPTS"
    )
    cost_missing = _integer(reported["cost_usd"], 0, MAX_ATTEMPTS, "INVALID_UNREPORTED_ATTEMPTS")
    if (duration_missing, cost_missing) != (
        sum(attempt.duration_ms is None for attempt in attempts),
        sum(attempt.cost_usd is None for attempt in attempts),
    ):
        raise ThreeArmInputError("UNREPORTED_ATTEMPT_COUNT_MISMATCH")
    return True


def _unattached_consistent(data: dict[str, object], outcome: ArmValue) -> bool:
    """Admit only the state that the reservation count gives without a result file."""
    history = cast(dict[str, object], data["history"])
    count = cast(int, history["reservation_count"])
    if count == 0:
        reason, terminal = "not_started", "not_started"
    else:
        retries = cast(int, history["max_infra_retries"])
        reason, terminal = "unknown", "abandoned" if count <= retries else "abandoned_retry_limit"
        if "observed_action" not in data or data.get("observed_condition") is not None:
            return False
    return (
        (outcome.status, outcome.reason) == ("missing", reason)
        and (history["terminal_state"], data["outcome_origin"]) == (terminal, _UNGRADED_ORIGIN)
        and data.get("observed_action") is None
    )


def _attached_consistent(data: dict[str, object], outcome: ArmValue, rule: _SlotRule) -> bool:
    """Admit a graded result, a verifier without a verdict, or an excluded condition."""
    terminal = cast(dict[str, object], data["history"])["terminal_state"]
    origin = data["outcome_origin"]
    condition = data.get("observed_condition")
    if outcome.reason == "not_started" or (
        rule.excludes and condition is None and outcome.status == "observed"
    ):
        return False
    if (outcome.status, terminal, origin) in _ATTACHED_STATES:
        return True
    if (outcome.status, outcome.reason) == ("missing", "verifier"):
        return (terminal, origin) == ("graded_missing", _UNGRADED_ORIGIN)
    return (
        rule.excludes
        and condition != rule.condition
        and (outcome.status, outcome.reason) == ("missing", "unknown")
        and (terminal, origin) in _EXCLUDED_STATES
    )


def _check_history(data: dict[str, object], outcome: ArmValue, rule: _SlotRule) -> str | None:
    """Bind the claimed state to the result files and name a condition problem."""
    attached = [
        attempt["attachment_sha256"] is not None
        for attempt in cast(list[dict[str, object]], data["attempts"])
    ]
    consistent = (
        _attached_consistent(data, outcome, rule)
        if any(attached)
        else _unattached_consistent(data, outcome)
    )
    if any(attached[:-1]) or not consistent:
        raise ThreeArmInputError("OUTCOME_HISTORY_INCONSISTENT")
    graded = cast(dict[str, object], data["history"])["terminal_state"] == "graded_observed"
    if graded and data["outcome_origin"] != rule.graded_origin:
        raise ThreeArmInputError("VERIFIER_PROFILE_MISMATCH")
    condition = data.get("observed_condition")
    if rule.condition is None or condition == rule.condition:
        return None
    if condition is None:
        return "condition_unreported" if any(attached) else None
    return "condition_mismatch"


def _observed_condition(value: object, rule: _SlotRule) -> None:
    """Admit a condition name only when the declaration fixes a condition."""
    if value is None:
        return
    _name(value, "INVALID_OBSERVED_CONDITION")
    if rule.condition is None:
        raise ThreeArmInputError("INVALID_OBSERVED_CONDITION")


def _slot(value: object, rule: _SlotRule, expected_retries: int | None) -> _Slot:
    data = _record(
        value,
        {"condition_digest", "outcome", "outcome_origin", "history", "attempts"},
        {
            "observed_condition",
            "observed_action",
            "budget_state",
            "actual_compliance",
            "unreported_attempts",
        },
    )
    digest = _digest(data["condition_digest"])
    _observed_condition(data.get("observed_condition"), rule)
    action = data.get("observed_action")
    if action is not None:
        _name(action, "INVALID_OBSERVED_ACTION")
    budget_state = data.get("budget_state")
    if budget_state is not None and (
        type(budget_state) is not str
        or budget_state
        not in ("cap_absent", "usage_unreported", "reported_over_cap", "reported_within_cap")
    ):
        raise ThreeArmInputError("INVALID_BUDGET_STATE")
    try:
        outcome = parse_common_arm(data["outcome"])
    except CommonPairedError as exc:
        raise ThreeArmInputError(exc.code) from exc
    origin = _name(data["outcome_origin"], "INVALID_OUTCOME_ORIGIN")
    history = _record(
        data["history"],
        {
            "reserved",
            "reservation_count",
            "max_infra_retries",
            "terminal_state",
            "outcome_origin",
        },
    )
    if history["outcome_origin"] != origin:
        raise ThreeArmInputError("OUTCOME_ORIGIN_MISMATCH")
    reserved = history["reserved"]
    if type(reserved) is not bool:
        raise ThreeArmInputError("INVALID_RESERVATION")
    count = _integer(history["reservation_count"], 0, MAX_ATTEMPTS, "INVALID_RESERVATION")
    retries = _integer(history["max_infra_retries"], 0, MAX_INFRA_RETRIES, "INVALID_RETRY_LIMIT")
    if expected_retries is not None and retries != expected_retries:
        raise ThreeArmInputError("RETRY_POLICY_MISMATCH")
    _name(history["terminal_state"], "INVALID_TERMINAL_STATE")
    if reserved != (count > 0) or (outcome.status == "observed" and not reserved):
        raise ThreeArmInputError("RESERVATION_ATTEMPT_MISMATCH")
    if outcome.reason == "not_started" and (reserved or history["terminal_state"] != "not_started"):
        raise ThreeArmInputError("RESERVATION_ATTEMPT_MISMATCH")
    attempts = _attempts(data["attempts"], count, retries)
    condition_issue = _check_history(data, outcome, rule)
    has_counts = _budget_metadata(data, attempts)
    return _Slot(
        digest,
        outcome,
        condition_issue,
        origin == TRANSCRIBED_JUDGMENT,
        cast(str | None, action),
        attempts,
        cast(str | None, budget_state),
        has_counts,
    )


def parse_three_arm_input(  # noqa: C901, PLR0912, PLR0913, PLR0915
    document: object,
    planned_slots: Sequence[tuple[str, int, str]],
    *,
    expected_digest: str,
    verifier_profile: str,
    expected_condition: str | None,
    expected_retries: int | None = None,
    exclude_mismatch: bool = False,
    stage: str = "held_out",
    split: str = "confirm",
) -> ThreeArmProjection:
    """Quarantine bad arm bindings without removing a valid other contrast.

    `verifier_profile` fixes the outcome origin of every `graded_observed` slot.
    A slot with a condition problem supplies no outcome. Its reported usage still counts,
    because an attempt spends the same amount under any condition.
    `expected_condition` is None when the declaration fixes no condition. Every slot
    must then have no observed condition, and no slot counts as a condition problem.
    `exclude_mismatch` states that the source drops a primary result whose observed
    condition is absent or differs from `expected_condition`.
    """
    expected = _digest(expected_digest)
    if type(verifier_profile) is not str or verifier_profile not in _PROFILE_ORIGINS:
        raise ThreeArmInputError("INVALID_VERIFIER_PROFILE")
    if expected_condition is not None:
        _name(expected_condition, "INVALID_DECLARED_CONDITION")
    if (stage, split) not in (
        ("same_batch", "explore"),
        ("held_in", "explore"),
        ("held_out", "confirm"),
    ):
        raise ThreeArmInputError("INVALID_STAGE_SPLIT")
    if expected_retries is not None:
        _integer(expected_retries, 0, MAX_INFRA_RETRIES, "INVALID_RETRY_LIMIT")
    root = _record(document, {"schema", "condition_digest", "cases"})
    if root["schema"] != INPUT_SCHEMA or _digest(root["condition_digest"]) != expected:
        raise ThreeArmInputError("CONDITION_BINDING_MISMATCH")
    if type(planned_slots) not in (list, tuple) or len(planned_slots) > MAX_SLOTS:
        raise ThreeArmInputError("SLOT_LIMIT_EXCEEDED")
    plan: set[tuple[str, int, str]] = set()
    for case_id, repeat_id, arm in planned_slots:
        key = (
            _name(case_id, "INVALID_CASE_ID"),
            _integer(repeat_id, 0, MAX_REPEAT_ID, "INVALID_REPEAT_ID"),
            arm,
        )
        if arm not in ARMS or key in plan:
            raise ThreeArmInputError("INVALID_PLANNED_SLOT")
        plan.add(key)
    cases_raw = root["cases"]
    if type(cases_raw) is not list or not cases_raw:
        raise ThreeArmInputError("INVALID_CASES")
    source_cases = cast(list[object], cases_raw)
    if len(source_cases) > MAX_CASES:
        raise ThreeArmInputError("CASE_LIMIT_EXCEEDED")
    observed: dict[tuple[str, int, str], ArmValue] = {}
    actions: dict[tuple[str, int, str], str | None] = {}
    usage: dict[tuple[str, int, str], tuple[BudgetAttempt, ...]] = {}
    budget_states: dict[tuple[str, int, str], str | None] = {}
    budget_metadata: dict[tuple[str, int, str], bool] = {}
    issues: Counter[str] = Counter()
    submitted: set[tuple[str, int, str]] = set()
    sequences: set[int] = set()
    for item in source_cases:
        row = _record(item, {"case_id", "repeats"})
        case_id = _name(row["case_id"], "INVALID_CASE_ID")
        repeats = row["repeats"]
        if type(repeats) is not list or not (
            0 < len(cast(list[object], repeats)) <= MAX_REPEAT_ID + 1
        ):
            raise ThreeArmInputError("INVALID_REPEATS")
        for entry in cast(list[object], repeats):
            values = _record(entry, {"repeat_id"}, set(ARMS))
            repeat_id = _integer(values["repeat_id"], 0, MAX_REPEAT_ID, "INVALID_REPEAT_ID")
            rule = _SlotRule(
                expected_condition,
                exclude_mismatch and expected_condition is not None and repeat_id == 0,
                _PROFILE_ORIGINS[verifier_profile],
            )
            for arm in ARMS:
                if arm not in values:
                    continue
                key = (case_id, repeat_id, arm)
                slot = _slot(values[arm], rule, expected_retries)
                issue = "condition_mismatch" if slot.digest != expected else slot.condition_issue
                if slot.transcribed:
                    issues[f"{arm}:{TRANSCRIBED_JUDGMENT}"] += 1
                if key in submitted:
                    issues[f"{arm}:duplicate_slot"] += 1
                    observed[key] = _MISSING
                    actions.pop(key, None)
                    usage.pop(key, None)
                    budget_states.pop(key, None)
                    budget_metadata.pop(key, None)
                    continue
                submitted.add(key)
                for attempt in cast(
                    list[dict[str, object]], cast(dict[str, object], values[arm])["attempts"]
                ):
                    sequence = cast(int, attempt["reservation_sequence"])
                    if sequence in sequences:
                        raise ThreeArmInputError("DUPLICATE_RESERVATION_SEQUENCE")
                    sequences.add(sequence)
                if key not in plan:
                    issues[f"{arm}:unplanned_slot"] += 1
                    continue
                usage[key] = slot.attempts
                budget_states[key] = slot.budget_state
                budget_metadata[key] = slot.has_counts
                if issue is not None:
                    issues[f"{arm}:{issue}"] += 1
                    observed[key] = _MISSING
                else:
                    observed[key] = slot.outcome
                    actions[key] = slot.action if slot.outcome.value is not None else None
    for _case_id, _repeat_id, arm in plan - observed.keys():
        issues[f"{arm}:missing_planned_slot"] += 1
    planned_cases = sorted({case_id for case_id, _, _ in plan}, key=str.encode)
    if not planned_cases or len(planned_cases) > MAX_CASES:
        raise ThreeArmInputError("INVALID_PLANNED_CASES")
    planned_control = any(arm == "control" for _, _, arm in plan)
    primary_cases: list[Case] = []
    controls: dict[str, ArmValue] | None = {} if planned_control else None
    for case_id in planned_cases:
        baseline = observed.get((case_id, 0, "baseline"), _MISSING)
        candidate = observed.get((case_id, 0, "candidate"), _MISSING)
        primary_cases.append(Case(case_id, baseline, candidate))
        if controls is not None:
            controls[case_id] = observed.get((case_id, 0, "control"), _MISSING)
    agreement: dict[str, dict[str, int]] = {}
    for arm in ARMS:
        matched = total = 0
        for case_id, repeat_id, planned_arm in plan:
            if planned_arm != arm or repeat_id == 0:
                continue
            primary = observed.get((case_id, 0, arm), _MISSING)
            repeat = observed.get((case_id, repeat_id, arm), _MISSING)
            if primary.value is not None and repeat.value is not None:
                total += 1
                matched += primary.value == repeat.value
        agreement[arm] = {"agree": matched, "observed_pairs": total}
    return ThreeArmProjection(
        CommonInput(
            stage, split, sum(repeat_id > 0 for _, repeat_id, _ in plan), tuple(primary_cases)
        ),
        controls,
        dict(sorted(issues.items())),
        agreement,
        {
            case_id: {arm: actions.get((case_id, 0, arm)) for arm in ARMS}
            for case_id in planned_cases
        },
        tuple(
            BudgetSlot(case_id, repeat_id, arm, usage.get((case_id, repeat_id, arm), ()))
            for case_id, repeat_id, arm in plan
        ),
        budget_states,
        budget_metadata,
    )
