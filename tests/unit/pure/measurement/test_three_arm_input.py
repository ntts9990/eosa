from __future__ import annotations

from copy import deepcopy
from itertools import product
from typing import Any, cast

import pytest

from eosa.instrument.evidence.common_paired import ENDPOINT_REASONS, MISSING_REASONS
from eosa.instrument.evidence.three_arm_input import (
    MAX_CASES,
    ThreeArmInputError,
    ThreeArmProjection,
    parse_three_arm_input,
)

DIGEST = "a" * 64
ATTACHMENT = "sha256:" + "b" * 64
CONDITION = "same-task-information-budget"
GRADED, UNGRADED = "goppi_verifier_recomputed", "not_evaluated"
TRANSCRIBED = "external_judgment_transcribed"
PROFILE, COPIED_PROFILE = "goppi_exact_match_v1", "operator_json_stdio_v1"
ORIGINS = (GRADED, UNGRADED, TRANSCRIBED)
TERMINALS = (
    "graded_observed",
    "not_started",
    "graded_missing",
    "missing",
    "endpoint_failure",
    "abandoned",
    "abandoned_retry_limit",
)
State = tuple[tuple[str, object], str, str]
OUTCOMES: tuple[tuple[str, object], ...] = (
    ("observed", 0),
    ("observed", 1),
    *(("missing", reason) for reason in sorted(MISSING_REASONS)),
    *(("endpoint_failure", reason) for reason in sorted(ENDPOINT_REASONS)),
)


def _slot(value: int | None, *, digest: str = DIGEST, sequence: int = 1) -> dict[str, object]:
    observed = value is not None
    origin = "goppi_verifier_recomputed" if observed else "not_evaluated"
    return {
        "condition_digest": digest,
        "observed_condition": "same-task-information-budget",
        "observed_action": "reserve" if value == 1 else "cancel" if value == 0 else None,
        "outcome": (
            {"status": "observed", "value": value}
            if observed
            else {"status": "missing", "reason": "not_started"}
        ),
        "outcome_origin": origin,
        "history": {
            "reserved": observed,
            "reservation_count": int(observed),
            "max_infra_retries": 1,
            "terminal_state": "graded_observed" if observed else "not_started",
            "outcome_origin": origin,
        },
        "attempts": (
            [
                {
                    "attempt_index": 0,
                    "reservation_sequence": sequence,
                    "retry_reason": None,
                    "attachment_sha256": ATTACHMENT,
                    "duration_ms": 25,
                    "duration_source": "operator_declared_unverified",
                    "cost_usd": 0,
                    "cost_source": "operator_declared_unverified",
                }
            ]
            if observed
            else []
        ),
    }


def input_document() -> dict[str, object]:
    return {
        "schema": "goppi_eosa.paired_binary_common_input.v2",
        "condition_digest": DIGEST,
        "cases": [
            {
                "case_id": "c01",
                "repeats": [
                    {
                        "repeat_id": 0,
                        "baseline": _slot(0, sequence=1),
                        "candidate": _slot(1, sequence=2),
                        "control": _slot(0, sequence=3),
                    },
                    {
                        "repeat_id": 1,
                        "baseline": _slot(0, sequence=4),
                        "candidate": _slot(1, sequence=5),
                        "control": _slot(0, sequence=6),
                    },
                ],
            }
        ],
    }


def _plan() -> list[tuple[str, int, str]]:
    return [
        ("c01", repeat, arm) for repeat in (0, 1) for arm in ("baseline", "candidate", "control")
    ]


def test_v2_primary_projection_retains_repeat_as_secondary_evidence() -> None:
    result = _parse(input_document())
    assert result.primary.cases[0].baseline.value == 0
    assert result.primary.cases[0].candidate.value == 1
    assert result.controls is not None and result.controls["c01"].value == 0
    assert result.repeat_agreement["candidate"] == {"agree": 1, "observed_pairs": 1}
    assert result.slot_issues == {}


def test_missing_or_condition_mismatched_control_preserves_ab() -> None:
    missing = input_document()
    del missing["cases"][0]["repeats"][0]["control"]  # type: ignore[index]
    result = _parse(missing)
    assert result.primary.cases[0].candidate.value == 1
    assert result.controls is not None and result.controls["c01"].value is None
    assert result.slot_issues == {"control:missing_planned_slot": 1}
    mismatch = input_document()
    mismatch["cases"][0]["repeats"][0]["control"]["condition_digest"] = "c" * 64  # type: ignore[index]
    result = _parse(mismatch)
    assert result.primary.cases[0].candidate.value == 1
    assert result.controls is not None and result.controls["c01"].value is None
    assert result.slot_issues == {"control:condition_mismatch": 1}


def test_duplicate_control_quarantines_only_control_and_out_of_plan_is_reported() -> None:
    duplicate = cast(dict[str, Any], input_document())
    duplicate["cases"].append(
        {
            "case_id": "c01",
            "repeats": [
                {
                    "repeat_id": 0,
                    "control": deepcopy(duplicate["cases"][0]["repeats"][0]["control"]),
                }
            ],
        }
    )  # type: ignore[union-attr,index]
    result = _parse(duplicate)
    assert result.primary.cases[0].candidate.value == 1
    assert result.controls is not None and result.controls["c01"].value is None
    assert result.slot_issues == {"control:duplicate_slot": 1}
    unplanned = input_document()
    result = parse_three_arm_input(
        unplanned,
        [item for item in _plan() if item[2] != "control"],
        expected_digest=DIGEST,
        verifier_profile=PROFILE,
        expected_condition=CONDITION,
    )
    assert result.controls is None
    assert result.slot_issues == {"control:unplanned_slot": 2}


def test_slot_history_source_and_limit_are_checked() -> None:
    bad = input_document()
    bad["cases"][0]["repeats"][0]["candidate"]["history"]["outcome_origin"] = "not_evaluated"  # type: ignore[index]
    with pytest.raises(ThreeArmInputError, match="OUTCOME_ORIGIN_MISMATCH"):
        _parse(bad)
    oversized = input_document()
    oversized["cases"] = [oversized["cases"][0]] * (MAX_CASES + 1)  # type: ignore[index]
    with pytest.raises(ThreeArmInputError, match="CASE_LIMIT_EXCEEDED"):
        _parse(oversized)


def test_not_started_history_cannot_supply_success() -> None:
    data = input_document()
    slot = data["cases"][0]["repeats"][0]["candidate"]  # type: ignore[index]
    slot["history"]["terminal_state"] = "not_started"
    slot["history"]["outcome_origin"] = "not_evaluated"
    slot["outcome_origin"] = "not_evaluated"
    with pytest.raises(ThreeArmInputError, match="OUTCOME_HISTORY_INCONSISTENT"):
        _parse(data)


def test_observed_and_missing_history_origin_combinations_are_checked() -> None:
    observed = input_document()
    slot = observed["cases"][0]["repeats"][0]["candidate"]  # type: ignore[index]
    slot["history"]["outcome_origin"] = "not_evaluated"
    slot["outcome_origin"] = "not_evaluated"
    with pytest.raises(ThreeArmInputError, match="OUTCOME_HISTORY_INCONSISTENT"):
        _parse(observed)

    missing = input_document()
    slot = missing["cases"][0]["repeats"][0]["candidate"]  # type: ignore[index]
    slot["outcome"] = {"status": "missing", "reason": "not_started"}
    slot["history"]["reserved"] = False
    slot["history"]["reservation_count"] = 0
    slot["history"]["terminal_state"] = "not_started"
    slot["attempts"] = []
    slot["history"]["outcome_origin"] = "goppi_verifier_recomputed"
    slot["outcome_origin"] = "goppi_verifier_recomputed"
    with pytest.raises(ThreeArmInputError, match="OUTCOME_HISTORY_INCONSISTENT"):
        _parse(missing)


def unattached_control(
    data: dict[str, Any], *, retries: int, reservations: int, second_sequence: int = 7
) -> dict[str, Any]:
    slot = data["cases"][0]["repeats"][0]["control"]
    slot["outcome"] = {"status": "missing", "reason": "unknown"}
    slot["outcome_origin"] = "not_evaluated"
    slot["observed_condition"] = None
    slot["observed_action"] = None
    slot["history"].update(
        reserved=True,
        reservation_count=reservations,
        max_infra_retries=retries,
        terminal_state="abandoned" if reservations <= retries else "abandoned_retry_limit",
        outcome_origin="not_evaluated",
    )
    first = slot["attempts"][0]
    first.update(
        attachment_sha256=None,
        duration_ms=None,
        duration_source="unavailable",
        cost_usd=None,
        cost_source="unavailable",
    )
    for index in range(1, reservations):
        later = deepcopy(first)
        later.update(
            attempt_index=index,
            reservation_sequence=second_sequence + index - 1,
            retry_reason="runner_crashed",
        )
        slot["attempts"].append(later)
    return slot


@pytest.mark.parametrize(
    ("retries", "reservations", "terminal"),
    [
        (0, 1, "abandoned_retry_limit"),
        (1, 1, "abandoned"),
        (1, 2, "abandoned_retry_limit"),
        (3, 3, "abandoned"),
        (3, 4, "abandoned_retry_limit"),
    ],
)
def test_reserved_unattached_control_uses_retry_boundary(
    retries: int, reservations: int, terminal: str
) -> None:
    data = cast(dict[str, Any], input_document())
    slot = unattached_control(data, retries=retries, reservations=reservations)
    result = _parse(data)
    assert slot["history"]["terminal_state"] == terminal
    assert result.primary.cases[0].candidate.value == 1
    assert result.controls is not None and result.controls["c01"].value is None
    assert result.slot_issues == {}


@pytest.mark.parametrize(
    ("retries", "reservations", "wrong_terminal"),
    [
        (0, 1, "abandoned"),
        (1, 1, "abandoned_retry_limit"),
        (1, 2, "abandoned"),
        (1, 1, "missing"),
        (1, 2, "missing"),
        (3, 3, "missing"),
        (3, 4, "missing"),
    ],
)
def test_unattached_terminal_must_match_retry_boundary(
    retries: int, reservations: int, wrong_terminal: str
) -> None:
    data = cast(dict[str, Any], input_document())
    slot = unattached_control(data, retries=retries, reservations=reservations)
    slot["history"]["terminal_state"] = wrong_terminal
    with pytest.raises(ThreeArmInputError, match="OUTCOME_HISTORY_INCONSISTENT"):
        _parse(data)


@pytest.mark.parametrize(
    "mutation", ["success", "attachment", "action", "action_omitted", "attempt_count"]
)
def test_unattached_reservation_rejects_conflicting_claims(mutation: str) -> None:
    data = cast(dict[str, Any], input_document())
    slot = unattached_control(data, retries=1, reservations=1)
    if mutation == "success":
        slot["outcome"] = {"status": "observed", "value": 1}
    elif mutation == "attachment":
        slot["attempts"][0]["attachment_sha256"] = ATTACHMENT
    elif mutation == "action":
        slot["observed_action"] = "reserve"
    elif mutation == "action_omitted":
        del slot["observed_action"]
    else:
        slot["history"]["reservation_count"] = 2
    with pytest.raises(ThreeArmInputError):
        _parse(data)


def _transcribed_document() -> dict[str, Any]:
    data = cast(dict[str, Any], input_document())
    for repeat in data["cases"][0]["repeats"]:
        for arm in ("baseline", "candidate", "control"):
            slot = repeat[arm]
            slot["outcome_origin"] = slot["history"]["outcome_origin"] = TRANSCRIBED
    return data


def _accepted(  # noqa: PLR0913
    state: State,
    attached: tuple[bool, ...],
    *,
    retries: int = 1,
    action: str | None = None,
    condition: str | None = None,
    exclude: bool = False,
    profile: str = PROFILE,
) -> bool:
    """Submit one control slot and return whether the parser admits it."""
    data = cast(dict[str, Any], input_document()) if profile == PROFILE else _transcribed_document()
    slot = data["cases"][0]["repeats"][0]["control"]
    (status, detail), terminal, origin = state
    slot["outcome"] = {"status": status, "value" if status == "observed" else "reason": detail}
    slot["outcome_origin"] = origin
    slot["observed_action"] = action
    slot["observed_condition"] = condition
    slot["history"] = {
        "reserved": bool(attached),
        "reservation_count": len(attached),
        "max_infra_retries": retries,
        "terminal_state": terminal,
        "outcome_origin": origin,
    }
    template = slot["attempts"][0]
    slot["attempts"] = [
        {
            **template,
            "attempt_index": index,
            "reservation_sequence": 7 + index,
            "retry_reason": "runner_crashed" if index else None,
            "attachment_sha256": ATTACHMENT if present else None,
        }
        for index, present in enumerate(attached)
    ]
    try:
        result = parse_three_arm_input(
            data,
            _plan(),
            expected_digest=DIGEST,
            verifier_profile=profile,
            expected_condition=CONDITION,
            exclude_mismatch=exclude,
        )
    except ThreeArmInputError:
        return False
    primary = result.primary.cases[0]
    assert (primary.baseline.value, primary.candidate.value) == (0, 1)
    return True


@pytest.mark.parametrize(
    ("retries", "reservations"),
    [(retries, count) for retries in range(4) for count in range(retries + 2)],
)
def test_unattached_reservation_count_permits_exactly_one_state(
    retries: int, reservations: int
) -> None:
    accepted = {
        state
        for state in product(OUTCOMES, TERMINALS, ORIGINS)
        if _accepted(state, (False,) * reservations, retries=retries)
    }
    if reservations == 0:
        expected = (("missing", "not_started"), "not_started", UNGRADED)
    elif reservations <= retries:
        expected = (("missing", "unknown"), "abandoned", UNGRADED)
    else:
        expected = (("missing", "unknown"), "abandoned_retry_limit", UNGRADED)
    assert accepted == {expected}


@pytest.mark.parametrize(
    ("profile", "graded"),
    [
        (PROFILE, GRADED),
        (COPIED_PROFILE, TRANSCRIBED),
    ],
)
@pytest.mark.parametrize("exclude", [False, True])
@pytest.mark.parametrize("condition", [CONDITION, "another-budget", None])
def test_attached_result_permits_only_declared_states(
    exclude: bool, condition: str | None, profile: str, graded: str
) -> None:
    accepted = {
        state
        for state in product(OUTCOMES, TERMINALS, ORIGINS)
        if _accepted(
            state,
            (True,),
            action="reserve",
            condition=condition,
            exclude=exclude,
            profile=profile,
        )
    }
    reported_missing = [("missing", reason) for reason in MISSING_REASONS - {"not_started"}]
    observed = {(("observed", value), "graded_observed", graded) for value in (0, 1)}
    excluded = {
        (("missing", "unknown"), "graded_observed", graded),
        (("missing", "unknown"), "graded_missing", UNGRADED),
    }
    assert accepted == {
        *(set() if exclude and condition is None else observed),
        *(excluded if exclude and condition != CONDITION else set()),
        (("missing", "verifier"), "graded_missing", UNGRADED),
        *((outcome, "graded_missing", GRADED) for outcome in reported_missing),
        *((outcome, "missing", UNGRADED) for outcome in reported_missing),
        *(
            (("endpoint_failure", reason), "endpoint_failure", UNGRADED)
            for reason in ENDPOINT_REASONS
        ),
    }


def _excluded_slot(data: dict[str, Any], arm: str, *, repeat: int = 0) -> dict[str, Any]:
    """Drop one graded result whose observed condition was not reported."""
    slot = data["cases"][0]["repeats"][repeat][arm]
    slot["outcome"] = {"status": "missing", "reason": "unknown"}
    slot["observed_condition"] = None
    return slot


def _parse(
    data: dict[str, Any],
    *,
    exclude: bool = False,
    profile: str = PROFILE,
    condition: str | None = CONDITION,
    retries: int | None = None,
) -> ThreeArmProjection:
    return parse_three_arm_input(
        data,
        _plan(),
        expected_digest=DIGEST,
        verifier_profile=profile,
        expected_condition=condition,
        expected_retries=retries,
        exclude_mismatch=exclude,
    )


@pytest.mark.parametrize("arm", ["baseline", "candidate", "control"])
def test_attached_slot_without_a_condition_is_the_only_missing_slot(arm: str) -> None:
    data = cast(dict[str, Any], input_document())
    _excluded_slot(data, arm)
    result = _parse(data, exclude=True)
    primary = result.primary.cases[0]
    assert result.controls is not None
    values = {
        "baseline": primary.baseline.value,
        "candidate": primary.candidate.value,
        "control": result.controls["c01"].value,
    }
    assert values == {"baseline": 0, "candidate": 1, "control": 0, arm: None}
    assert result.slot_issues == {f"{arm}:condition_unreported": 1}


def test_exclusion_applies_only_to_the_primary_repeat() -> None:
    data = cast(dict[str, Any], input_document())
    _excluded_slot(data, "control", repeat=1)
    with pytest.raises(ThreeArmInputError, match="OUTCOME_HISTORY_INCONSISTENT"):
        _parse(data, exclude=True)

    data = cast(dict[str, Any], input_document())
    data["cases"][0]["repeats"][1]["control"]["observed_condition"] = None
    result = _parse(data, exclude=True)
    assert result.controls is not None and result.controls["c01"].value == 0
    assert result.slot_issues == {"control:condition_unreported": 1}
    assert result.repeat_agreement["control"] == {"agree": 0, "observed_pairs": 0}


@pytest.mark.parametrize("value", [0, 1])
@pytest.mark.parametrize("arm", ["baseline", "candidate", "control"])
def test_result_without_a_condition_is_rejected_when_mismatches_are_excluded(
    arm: str, value: int
) -> None:
    data = cast(dict[str, Any], input_document())
    slot = data["cases"][0]["repeats"][0][arm]
    slot["outcome"] = {"status": "observed", "value": value}
    slot["observed_condition"] = None
    with pytest.raises(ThreeArmInputError, match="OUTCOME_HISTORY_INCONSISTENT"):
        _parse(data, exclude=True)
    recorded = _parse(data, exclude=False)
    assert recorded.slot_issues == {f"{arm}:condition_unreported": 1}
    del slot["observed_condition"]
    with pytest.raises(ThreeArmInputError, match="OUTCOME_HISTORY_INCONSISTENT"):
        _parse(data, exclude=True)


def test_transcribed_judgments_are_counted_for_every_slot_in_the_file() -> None:
    data = _transcribed_document()
    result = _parse(data, exclude=True, profile=COPIED_PROFILE)
    assert result.controls is not None and result.controls["c01"].value == 0
    others = {f"baseline:{TRANSCRIBED}": 2, f"candidate:{TRANSCRIBED}": 2}
    assert result.slot_issues == {**others, f"control:{TRANSCRIBED}": 2}

    excluded = deepcopy(data)
    _excluded_slot(excluded, "control")
    assert _parse(excluded, exclude=True, profile=COPIED_PROFILE).slot_issues == {
        **others,
        "control:condition_unreported": 1,
        f"control:{TRANSCRIBED}": 2,
    }

    recorded = deepcopy(data)
    recorded["cases"][0]["repeats"][1]["control"]["observed_condition"] = "other"
    recorded["cases"][0]["repeats"][0]["control"]["condition_digest"] = "c" * 64
    assert _parse(recorded, profile=COPIED_PROFILE).slot_issues == {
        **others,
        "control:condition_mismatch": 2,
        f"control:{TRANSCRIBED}": 2,
    }

    duplicate = deepcopy(data)
    primary = duplicate["cases"][0]["repeats"][0]
    duplicate["cases"].append(
        {"case_id": "c01", "repeats": [{"repeat_id": 0, "control": deepcopy(primary["control"])}]}
    )
    assert _parse(duplicate, exclude=True, profile=COPIED_PROFILE).slot_issues == {
        **others,
        "control:duplicate_slot": 1,
        f"control:{TRANSCRIBED}": 3,
    }


@pytest.mark.parametrize("arm", ["baseline", "candidate", "control"])
@pytest.mark.parametrize("repeat", [0, 1])
@pytest.mark.parametrize(
    ("profile", "wrong_origin"), [(PROFILE, TRANSCRIBED), (COPIED_PROFILE, GRADED)]
)
def test_one_graded_origin_outside_the_declared_profile_rejects_the_exchange(
    arm: str, repeat: int, profile: str, wrong_origin: str
) -> None:
    data = _transcribed_document() if profile == COPIED_PROFILE else input_document()
    document = cast(dict[str, Any], data)
    _parse(document, exclude=True, profile=profile)
    slot = document["cases"][0]["repeats"][repeat][arm]
    slot["outcome_origin"] = slot["history"]["outcome_origin"] = wrong_origin
    with pytest.raises(ThreeArmInputError, match="VERIFIER_PROFILE_MISMATCH"):
        _parse(document, exclude=True, profile=profile)
    if repeat == 0:
        _excluded_slot(document, arm)
        with pytest.raises(ThreeArmInputError, match="VERIFIER_PROFILE_MISMATCH"):
            _parse(document, exclude=True, profile=profile)


@pytest.mark.parametrize(
    "profile",
    ["", None, True, [], "x", "x" * 129, "other_profile_v1", f"{PROFILE}x", COPIED_PROFILE[:-1]],
)
def test_invalid_verifier_profile_is_rejected(profile: object) -> None:
    data = cast(dict[str, Any], input_document())
    with pytest.raises(ThreeArmInputError, match="INVALID_VERIFIER_PROFILE"):
        _parse(data, exclude=True, profile=cast(str, profile))


@pytest.mark.parametrize("duration", [0, 10.5, 1e-7, 2**53 - 1])
def test_reported_duration_accepts_a_finite_nonnegative_number(duration: int | float) -> None:
    data = cast(dict[str, Any], input_document())
    data["cases"][0]["repeats"][0]["control"]["attempts"][0]["duration_ms"] = duration
    result = _parse(data, exclude=False)
    slot = next(
        slot for slot in result.budget_slots if (slot.repeat_id, slot.arm) == (0, "control")
    )
    assert slot.attempts[0].duration_ms == duration


@pytest.mark.parametrize(
    "duration", [-0.5, float("nan"), float("inf"), 2.0**53, 10**1000, True, "10.5"]
)
def test_reported_duration_rejects_other_values(duration: object) -> None:
    data = cast(dict[str, Any], input_document())
    data["cases"][0]["repeats"][0]["control"]["attempts"][0]["duration_ms"] = duration
    with pytest.raises(ThreeArmInputError, match="INVALID_DURATION"):
        _parse(data, exclude=False)


@pytest.mark.parametrize(
    "state",
    [
        (("observed", 1), "graded_observed", GRADED),
        (("missing", "verifier"), "graded_missing", UNGRADED),
        (("missing", "unknown"), "missing", UNGRADED),
        (("missing", "unknown"), "abandoned_retry_limit", UNGRADED),
    ],
)
@pytest.mark.parametrize("attached", [(True, False), (True, True)])
def test_retry_after_an_attachment_is_rejected(state: State, attached: tuple[bool, ...]) -> None:
    assert not _accepted(state, attached, action="reserve", condition=CONDITION)
    assert not _accepted(state, attached)


def test_attached_final_retry_keeps_an_observed_result() -> None:
    state = (("observed", 1), "graded_observed", GRADED)
    assert _accepted(state, (False, True), action="reserve", condition=CONDITION)


def test_unattached_slot_rejects_an_observed_action() -> None:
    not_started: State = (("missing", "not_started"), "not_started", UNGRADED)
    abandoned: State = (("missing", "unknown"), "abandoned", UNGRADED)
    attached: tuple[bool, ...]
    for state, attached in ((not_started, ()), (abandoned, (False,))):
        assert _accepted(state, attached)
        assert not _accepted(state, attached, action="reserve")
    assert not _accepted(abandoned, (False,), condition=CONDITION)


def test_not_started_slot_keeps_the_existing_condition_claim() -> None:
    state = (("missing", "not_started"), "not_started", UNGRADED)
    assert _accepted(state, (), condition=CONDITION)


def test_attached_verifier_missing_remains_distinct_from_abandonment() -> None:
    data = cast(dict[str, Any], input_document())
    slot = data["cases"][0]["repeats"][0]["control"]
    slot["outcome"] = {"status": "missing", "reason": "verifier"}
    slot["outcome_origin"] = slot["history"]["outcome_origin"] = UNGRADED
    slot["history"]["terminal_state"] = "graded_missing"
    result = _parse(data)
    assert result.controls is not None
    assert (result.controls["c01"].value, result.controls["c01"].reason) == (None, "verifier")
    assert result.slot_issues == {}


@pytest.mark.parametrize(
    ("retries", "reservations", "code"),
    [
        (-1, 1, "INVALID_RETRY_LIMIT"),
        (3, 5, "INVALID_RESERVATION"),
        (4, 1, "INVALID_RETRY_LIMIT"),
        (4, 5, "INVALID_RESERVATION"),
        (16, 1, "INVALID_RETRY_LIMIT"),
        (16, 17, "INVALID_RESERVATION"),
    ],
)
def test_retry_bound_rejects_a_fifth_reservation_and_a_fourth_retry(
    retries: int, reservations: int, code: str
) -> None:
    data = cast(dict[str, Any], input_document())
    unattached_control(data, retries=retries, reservations=reservations)
    with pytest.raises(ThreeArmInputError, match=code):
        _parse(data)


def test_declared_retry_bound_is_checked_without_any_submitted_slot() -> None:
    data = cast(dict[str, Any], input_document())
    data["cases"] = [{"case_id": "c01", "repeats": [{"repeat_id": 0}]}]
    for retries in (0, 3):
        _parse(data, retries=retries)
    for retries in (-1, 4):
        with pytest.raises(ThreeArmInputError, match="INVALID_RETRY_LIMIT"):
            _parse(data, retries=retries)


def _without_condition() -> dict[str, Any]:
    data = cast(dict[str, Any], input_document())
    for repeat in data["cases"][0]["repeats"]:
        for arm in ("baseline", "candidate", "control"):
            repeat[arm]["observed_condition"] = None
    return data


@pytest.mark.parametrize("exclude", [False, True])
def test_undeclared_condition_leaves_every_result_in_place(exclude: bool) -> None:
    declared = _parse(cast(dict[str, Any], input_document()), exclude=exclude)
    assert _parse(_without_condition(), exclude=exclude, condition=None) == declared
    assert declared.slot_issues == {}

    omitted = _without_condition()
    del omitted["cases"][0]["repeats"][0]["control"]["observed_condition"]
    assert _parse(omitted, exclude=exclude, condition=None) == declared


@pytest.mark.parametrize("exclude", [False, True])
def test_undeclared_condition_excludes_no_slot(exclude: bool) -> None:
    data = _without_condition()
    _excluded_slot(data, "control")
    with pytest.raises(ThreeArmInputError, match="OUTCOME_HISTORY_INCONSISTENT"):
        _parse(data, exclude=exclude, condition=None)


@pytest.mark.parametrize("repeat", [0, 1])
@pytest.mark.parametrize("arm", ["baseline", "candidate", "control"])
def test_undeclared_condition_rejects_a_reported_condition(arm: str, repeat: int) -> None:
    data = _without_condition()
    data["cases"][0]["repeats"][repeat][arm]["observed_condition"] = CONDITION
    with pytest.raises(ThreeArmInputError, match="INVALID_OBSERVED_CONDITION"):
        _parse(data, condition=None)


@pytest.mark.parametrize("condition", ["", "x" * 129, 5, True])
def test_invalid_declared_condition_is_rejected(condition: object) -> None:
    with pytest.raises(ThreeArmInputError, match="INVALID_DECLARED_CONDITION"):
        _parse(_without_condition(), condition=cast(str, condition))
