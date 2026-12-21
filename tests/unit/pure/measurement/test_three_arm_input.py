from __future__ import annotations

from copy import deepcopy
from typing import Any, cast

import pytest

from eosa.instrument.evidence.three_arm_input import (
    MAX_CASES,
    ThreeArmInputError,
    parse_three_arm_input,
)

DIGEST = "a" * 64
ATTACHMENT = "sha256:" + "b" * 64
SECOND_RESERVATION = 2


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
    result = parse_three_arm_input(input_document(), _plan(), expected_digest=DIGEST)
    assert result.primary.cases[0].baseline.value == 0
    assert result.primary.cases[0].candidate.value == 1
    assert result.controls is not None and result.controls["c01"].value == 0
    assert result.repeat_agreement["candidate"] == {"agree": 1, "observed_pairs": 1}
    assert result.slot_issues == {}


def test_missing_or_condition_mismatched_control_preserves_ab() -> None:
    missing = input_document()
    del missing["cases"][0]["repeats"][0]["control"]  # type: ignore[index]
    result = parse_three_arm_input(missing, _plan(), expected_digest=DIGEST)
    assert result.primary.cases[0].candidate.value == 1
    assert result.controls is not None and result.controls["c01"].value is None
    assert result.slot_issues == {"control:missing_planned_slot": 1}
    mismatch = input_document()
    mismatch["cases"][0]["repeats"][0]["control"]["condition_digest"] = "c" * 64  # type: ignore[index]
    result = parse_three_arm_input(mismatch, _plan(), expected_digest=DIGEST)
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
    result = parse_three_arm_input(duplicate, _plan(), expected_digest=DIGEST)
    assert result.primary.cases[0].candidate.value == 1
    assert result.controls is not None and result.controls["c01"].value is None
    assert result.slot_issues == {"control:duplicate_slot": 1}
    unplanned = input_document()
    result = parse_three_arm_input(
        unplanned, [item for item in _plan() if item[2] != "control"], expected_digest=DIGEST
    )
    assert result.controls is None
    assert result.slot_issues == {"control:unplanned_slot": 2}


def test_slot_history_source_and_limit_are_checked() -> None:
    bad = input_document()
    bad["cases"][0]["repeats"][0]["candidate"]["history"]["outcome_origin"] = "not_evaluated"  # type: ignore[index]
    with pytest.raises(ThreeArmInputError, match="OUTCOME_ORIGIN_MISMATCH"):
        parse_three_arm_input(bad, _plan(), expected_digest=DIGEST)
    oversized = input_document()
    oversized["cases"] = [oversized["cases"][0]] * (MAX_CASES + 1)  # type: ignore[index]
    with pytest.raises(ThreeArmInputError, match="CASE_LIMIT_EXCEEDED"):
        parse_three_arm_input(oversized, _plan(), expected_digest=DIGEST)


def test_not_started_history_cannot_supply_success() -> None:
    data = input_document()
    slot = data["cases"][0]["repeats"][0]["candidate"]  # type: ignore[index]
    slot["history"]["terminal_state"] = "not_started"
    slot["history"]["outcome_origin"] = "not_evaluated"
    slot["outcome_origin"] = "not_evaluated"
    with pytest.raises(ThreeArmInputError, match="OUTCOME_HISTORY_INCONSISTENT"):
        parse_three_arm_input(data, _plan(), expected_digest=DIGEST)


def test_observed_and_missing_history_origin_combinations_are_checked() -> None:
    observed = input_document()
    slot = observed["cases"][0]["repeats"][0]["candidate"]  # type: ignore[index]
    slot["history"]["outcome_origin"] = "not_evaluated"
    slot["outcome_origin"] = "not_evaluated"
    with pytest.raises(ThreeArmInputError, match="OUTCOME_HISTORY_INCONSISTENT"):
        parse_three_arm_input(observed, _plan(), expected_digest=DIGEST)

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
        parse_three_arm_input(missing, _plan(), expected_digest=DIGEST)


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
    if reservations == SECOND_RESERVATION:
        second = deepcopy(first)
        second.update(
            attempt_index=1,
            reservation_sequence=second_sequence,
            retry_reason="runner_crashed",
        )
        slot["attempts"].append(second)
    return slot


@pytest.mark.parametrize(
    ("retries", "reservations", "terminal"),
    [(0, 1, "abandoned_retry_limit"), (1, 1, "abandoned"), (1, 2, "abandoned_retry_limit")],
)
def test_reserved_unattached_control_uses_retry_boundary(
    retries: int, reservations: int, terminal: str
) -> None:
    data = cast(dict[str, Any], input_document())
    slot = unattached_control(data, retries=retries, reservations=reservations)
    result = parse_three_arm_input(data, _plan(), expected_digest=DIGEST)
    assert slot["history"]["terminal_state"] == terminal
    assert result.primary.cases[0].candidate.value == 1
    assert result.controls is not None and result.controls["c01"].value is None
    assert result.slot_issues == {}


@pytest.mark.parametrize(
    ("retries", "reservations", "wrong_terminal"),
    [(0, 1, "abandoned"), (1, 1, "abandoned_retry_limit"), (1, 2, "abandoned")],
)
def test_unattached_terminal_must_match_retry_boundary(
    retries: int, reservations: int, wrong_terminal: str
) -> None:
    data = cast(dict[str, Any], input_document())
    slot = unattached_control(data, retries=retries, reservations=reservations)
    slot["history"]["terminal_state"] = wrong_terminal
    with pytest.raises(ThreeArmInputError, match="OUTCOME_HISTORY_INCONSISTENT"):
        parse_three_arm_input(data, _plan(), expected_digest=DIGEST)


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
        parse_three_arm_input(data, _plan(), expected_digest=DIGEST)
