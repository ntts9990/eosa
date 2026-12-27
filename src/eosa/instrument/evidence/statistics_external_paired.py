"""Admit and project the external declared paired-run evidence semantics."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from itertools import product
from typing import Final, cast

from eosa_core.canonical import digest_bytes

from eosa.instrument.evidence.common_paired import (
    INPUT_SCHEMA,
    CommonInput,
    common_result_consistent,
    parse_common_input,
)

REPORT_SCHEMA = "eosa.statistics_paired_external_report.v1"
LEDGER_SCHEMA = "eosa.statistics_paired_external_ledger.v1"
SCOPE = "external_declared_paired_run"
ORIGINS = ("goppi_verifier_recomputed", "external_judgment_transcribed")
NOT_EVALUATED = "not_evaluated"
TRANSCRIPTION_SCOPES = ("none", "partial", "all")
VERIFIER_ORIGINS: Final = {
    "goppi_exact_match_v1": ORIGINS[0],
    "operator_json_stdio_v1": ORIGINS[1],
}
_EXACT_MATCH_DIGEST = digest_bytes(b"goppi:exact-match:v1")
GRADED_STATES = ("graded_observed", "graded_missing")
TERMINAL_STATES = ("not_started", "abandoned", "abandoned_retry_limit", *GRADED_STATES)
MAX_INFRA_RETRIES = 3
STAGE_SPLIT: Final = {"same_batch": "explore", "held_out": "confirm"}
EXECUTION_CLAIMS: Final = {
    "execution_observed_by_goppi": False,
    "declaration_precedes_attachment": True,
    "declaration_precedes_external_execution": "unverified",
    "reviewer_identity_authenticated": False,
    "source_local_authentication_checked": True,
    "independent_provenance_established": False,
    "human_review": "required",
    "merge_authorized": False,
    "revert_authorized": False,
}
TRACE_CLAIMS: Final = {
    "native_capture": False,
    "span_observed": False,
    "retained_trace_observed": False,
    "execution_observed_by_goppi": False,
}
LIMITATIONS = (
    "configured_verifier_identity_unverified",
    "reviewer_identity_unauthenticated",
    "independent_provenance_unestablished",
    "external_execution_unobserved",
    "reservation_history_does_not_observe_execution",
    "external_judgments_may_be_transcribed",
    "all_trajectory_units_unsupported",
    "independence_and_resampling_assertions_unverified",
    "preregistration_unverified",
    "statistical_result_advisory",
)
MAX_CASES = 40
MAX_ROWS = 80
MAX_REPEATS = 10
_ARMS = ("baseline", "candidate")
_SHA256 = re.compile(r"sha256:[0-9a-f]{64}\Z")

type Document = dict[str, object]


class ExternalPairedError(ValueError):
    """An external evidence failure with a code-owned reason."""


def _object(value: object, keys: str) -> Document:
    if not isinstance(value, dict):
        raise ExternalPairedError("EXTERNAL_PAIRED_SHAPE_INVALID")
    document = cast(Document, value)
    if document.keys() != set(keys.split()):
        raise ExternalPairedError("EXTERNAL_PAIRED_SHAPE_INVALID")
    return document


def _array(value: object, length: int) -> list[object]:
    if not isinstance(value, list) or len(cast(list[object], value)) != length:
        raise ExternalPairedError("EXTERNAL_PAIRED_COUNT_MISMATCH")
    return cast(list[object], value)


def _text(value: object) -> str:
    if not isinstance(value, str) or not value:
        raise ExternalPairedError("EXTERNAL_PAIRED_SHAPE_INVALID")
    return value


def digest(value: object) -> str:
    text = _text(value)
    if not _SHA256.fullmatch(text):
        raise ExternalPairedError("EXTERNAL_PAIRED_DIGEST_INVALID")
    return text


def same_document(actual: object, expected: object) -> bool:
    """Compare JSON values without numeric or boolean coercion."""
    if type(actual) is not type(expected):
        return False
    if isinstance(expected, dict):
        left, right = cast(Document, actual), cast(Document, expected)
        return left.keys() == right.keys() and all(
            same_document(left[key], right[key]) for key in right
        )
    if isinstance(expected, list):
        a, b = cast(list[object], actual), cast(list[object], expected)
        return len(a) == len(b) and all(same_document(x, y) for x, y in zip(a, b, strict=True))
    return actual == expected


def execution_verifier(execution: Document) -> tuple[str, str]:
    verifier = _object(execution.get("verifier"), "profile outcome_origin")
    profile, origin = _text(verifier["profile"]), _text(verifier["outcome_origin"])
    if VERIFIER_ORIGINS.get(profile) != origin:
        raise ExternalPairedError("EXTERNAL_PAIRED_OUTCOME_ORIGIN_INVALID")
    return profile, origin


@dataclass(frozen=True, slots=True)
class GradingAccounting:
    planned_slots: int
    transcribed_slots: int
    recomputed_slots: int
    not_evaluated_slots: int

    @property
    def claims(self) -> Document:
        return {**EXECUTION_CLAIMS, "external_judgment_transcribed": self.transcribed_slots > 0}

    @property
    def transcription_coverage(self) -> str:
        return (
            "none"
            if self.transcribed_slots == 0
            else "all"
            if self.transcribed_slots == self.planned_slots
            else "partial"
        )

    def origin_counts(self) -> Document:
        """The producer counts object derived from the bound slots."""
        return {
            "transcribed": self.transcribed_slots,
            "recomputed": self.recomputed_slots,
            "not_evaluated": self.not_evaluated_slots,
            "transcription_coverage": self.transcription_coverage,
        }

    def report(self) -> Document:
        return {
            "planned_slots": self.planned_slots,
            "transcribed_slots": self.transcribed_slots,
            "recomputed_slots": self.recomputed_slots,
            "not_evaluated_slots": self.not_evaluated_slots,
            "transcription_scope": self.transcription_coverage,
        }


def grading_accounting(slots: Sequence[Document]) -> GradingAccounting:
    """Account for actual grade origins across every planned slot."""
    counts = Counter(_text(slot.get("outcome_origin")) for slot in slots)
    recomputed, transcribed, ungraded = (counts[name] for name in (*ORIGINS, NOT_EVALUATED))
    if not slots or recomputed + transcribed + ungraded != len(slots):
        raise ExternalPairedError("EXTERNAL_PAIRED_OUTCOME_ORIGIN_INVALID")
    return GradingAccounting(len(slots), transcribed, recomputed, ungraded)


def retry_limit(execution: Document) -> int:
    limit = _object(execution.get("retry_policy"), "max_infra_retries")["max_infra_retries"]
    if type(limit) is not int or not 0 <= limit <= MAX_INFRA_RETRIES:
        raise ExternalPairedError("EXTERNAL_PAIRED_SLOT_HISTORY_INVALID")
    return limit


@dataclass(frozen=True, slots=True)
class ExternalProjection:
    data: CommonInput
    conditions: Mapping[str, object]
    slot_history: tuple[Document, ...]
    grading: GradingAccounting


@dataclass(frozen=True, slots=True)
class _Plan:
    import_id: str
    stage: str
    split: str
    case_ids: tuple[str, ...]
    repeats: int
    origin: str
    max_infra_retries: int
    verifier_digests: tuple[str, ...]
    mismatch_policy: str
    attached: tuple[tuple[object, ...], ...]
    findings: tuple[bool | None, ...]


def _finding(
    value: object, case_id: str, expected: str | None
) -> tuple[tuple[object, ...], bool | None]:
    """Return the attached arms and the mismatch, or None if an arm stays unchecked.

    One attached arm with another value is a mismatch, also without the other arm. This is
    the producer rule, and the producer writes only `true` or `false`.
    """
    finding = _object(value, "case_id mismatch expected attached observed")
    attached = _array(finding["attached"], 2)
    observed = _array(finding["observed"], 2)
    mismatch = expected is not None and any(
        present is True and item != expected
        for present, item in zip(attached, observed, strict=True)
    )
    if (
        finding["case_id"] != case_id
        or finding["expected"] != expected
        or finding["mismatch"] is not mismatch
        or any(type(item) is not bool for item in attached)
        or any(item is not None and type(item) is not str for item in observed)
        or any(
            not present and item is not None
            for present, item in zip(attached, observed, strict=True)
        )
    ):
        raise ExternalPairedError("EXTERNAL_PAIRED_CONDITION_MISMATCH")
    assessed = mismatch or (expected is not None and all(attached))
    return tuple(attached), mismatch if assessed else None


def _plan(execution: Document, stage: str, split: str) -> _Plan:
    execution = _object(
        execution,
        "schema format_scope status import_id declaration_digest stage split case_ids "
        "case_verifiers repeats runner arms conditions retry_policy condition_findings "
        "verifier claims counts",
    )
    _, origin = execution_verifier(execution)
    runner = _object(
        execution["runner"], "profile runner_name model_route human_in_loop identity_assurance"
    )
    if (
        execution["schema"] != "goppi.external_paired_exchange.execution.v1"
        or execution["format_scope"] != SCOPE
        or execution["status"] != "complete"
        or runner["profile"] != "external_declared_v1"
        or runner["identity_assurance"] != "declared"
    ):
        raise ExternalPairedError("EXTERNAL_PAIRED_PROFILE_REQUIRED")
    if STAGE_SPLIT.get(stage) != split or (execution["stage"], execution["split"]) != (
        stage,
        split,
    ):
        raise ExternalPairedError("EXTERNAL_PAIRED_SELECTION_MISMATCH")
    cases, repeats = execution["case_ids"], execution["repeats"]
    if (
        not isinstance(cases, list)
        or not 1 <= len(cast(list[object], cases)) <= MAX_CASES
        or type(repeats) is not int
        or not 1 <= repeats <= MAX_REPEATS
    ):
        raise ExternalPairedError("EXTERNAL_PAIRED_COUNT_MISMATCH")
    case_ids = tuple(_text(case) for case in cast(list[object], cases))
    if case_ids != tuple(sorted(set(case_ids), key=lambda case: case.encode("utf-8"))):
        raise ExternalPairedError("EXTERNAL_PAIRED_CASE_ORDER_INVALID")
    verifiers = [
        _object(item, "case_id verifier_digest")
        for item in _array(execution["case_verifiers"], len(case_ids))
    ]
    if tuple(item["case_id"] for item in verifiers) != case_ids:
        raise ExternalPairedError("EXTERNAL_PAIRED_CASE_ORDER_INVALID")
    verifier_digests = tuple(digest(item["verifier_digest"]) for item in verifiers)
    if origin == ORIGINS[0] and any(item != _EXACT_MATCH_DIGEST for item in verifier_digests):
        raise ExternalPairedError("EXTERNAL_PAIRED_OUTCOME_ORIGIN_INVALID")
    conditions = _object(execution["conditions"], "invariant_expected invariant_mismatch")
    expected = conditions["invariant_expected"]
    mismatch = _text(conditions["invariant_mismatch"])
    if (expected is not None and type(expected) is not str) or mismatch not in (
        "exclude",
        "record",
    ):
        raise ExternalPairedError("EXTERNAL_PAIRED_CONDITION_MISMATCH")
    findings = [
        _finding(item, case, expected)
        for case, item in zip(
            case_ids, _array(execution["condition_findings"], len(case_ids)), strict=True
        )
    ]
    return _Plan(
        _text(execution["import_id"]),
        stage,
        split,
        case_ids,
        repeats,
        origin,
        retry_limit(execution),
        verifier_digests,
        mismatch,
        tuple(attached for attached, _ in findings),
        tuple(mismatch for _, mismatch in findings),
    )


def _history(value: object, origin: str, limit: int) -> Document:
    history = _object(
        value, "reserved reservation_count max_infra_retries terminal_state outcome_origin"
    )
    reserved, count, supplied_limit = (
        history["reserved"],
        history["reservation_count"],
        history["max_infra_retries"],
    )
    if (
        type(count) is not int
        or not 0 <= count <= limit + 1
        or reserved is not (count > 0)
        or type(supplied_limit) is not int
        or supplied_limit != limit
    ):
        raise ExternalPairedError("EXTERNAL_PAIRED_SLOT_HISTORY_INVALID")
    if count == 0:
        states = ("not_started",)
    else:
        states = (
            "abandoned_retry_limit" if count == limit + 1 else "abandoned",
            "graded_missing",
            "graded_observed",
        )
    state = history["terminal_state"]
    if state not in states or history["outcome_origin"] != (
        origin if state == "graded_observed" else NOT_EVALUATED
    ):
        raise ExternalPairedError("EXTERNAL_PAIRED_SLOT_HISTORY_INVALID")
    return history


def _graded(history: Document) -> bool:
    """Tell if the slot had an attachment. A closed import has a grade for each one."""
    return history["terminal_state"] in GRADED_STATES


def _arm_result(value: object, state: object, *, excluded: bool) -> Document:
    document = cast(Document, value) if isinstance(value, dict) else {}
    if state == "graded_observed" and not excluded:
        result = _object(document, "status value_kind verifier_value scored_value")
        scored = result["scored_value"]
        if (
            result["status"] != "observed"
            or result["value_kind"] != "binary"
            or type(scored) is not bool
            or result["verifier_value"] is not scored
        ):
            raise ExternalPairedError("EXTERNAL_PAIRED_OUTCOME_INVALID")
        return {"status": "observed", "value": int(scored)}
    result = _object(document, "status reason verifier_value scored_value")
    if (
        result["status"] != "missing"
        or result["reason"]
        != ("verifier" if state == "graded_missing" and not excluded else "unknown")
        or result["verifier_value"] is not None
        or result["scored_value"] is not None
    ):
        raise ExternalPairedError("EXTERNAL_PAIRED_OUTCOME_INVALID")
    return {"status": "missing", "reason": result["reason"]}


def _slot(
    row: Document,
    unit: object,
    plan: _Plan,
    case_index: int,
    arm: str,
    repeat: int,
) -> tuple[Document, Document]:
    row = _object(
        row,
        "schema import_id slot_key attachment_set_digest grade_digest stage split case_id "
        "arm repeat_index repeat_proof primary_inference planned slot_history verifier result",
    )
    history = _history(row["slot_history"], plan.origin, plan.max_infra_retries)
    case_id = plan.case_ids[case_index]
    join = {
        "import_id": plan.import_id,
        "slot_key": f"{case_id}:{arm}:{repeat}",
        "attachment_set_digest": digest(row["attachment_set_digest"]),
        "grade_digest": digest(row["grade_digest"]),
    }
    expected = {
        "schema": "goppi.external_paired_exchange.row.v1",
        **join,
        "case_id": case_id,
        "arm": arm,
        "repeat_index": repeat,
        "primary_inference": repeat == 0,
        "stage": plan.stage,
        "split": plan.split,
        "planned": True,
        "verifier": {
            "verifier_id": case_id,
            "verifier_digest": plan.verifier_digests[case_index],
            "outcome_origin": history["outcome_origin"],
        },
    }
    if (
        type(row["repeat_index"]) is not int
        or not same_document({key: row[key] for key in expected}, expected)
        or row["repeat_proof"]
        != ("external_reserved" if history["reserved"] else "external_declared")
        or not same_document(unit, {**join, "availability": "unsupported"})
    ):
        raise ExternalPairedError("EXTERNAL_PAIRED_SLOT_JOIN_MISMATCH")
    # The producer writes attached marks only for repeat zero.
    if repeat == 0 and plan.attached[case_index][_ARMS.index(arm)] is not _graded(history):
        raise ExternalPairedError("EXTERNAL_PAIRED_ATTACHMENT_HISTORY_MISMATCH")
    excluded = (
        repeat == 0 and plan.mismatch_policy == "exclude" and plan.findings[case_index] is True
    )
    result = _arm_result(row["result"], history["terminal_state"], excluded=excluded)
    return result, {**history, "result_status": result["status"]}


def project_external_paired(
    execution: Document,
    rows: tuple[Document, ...],
    trajectory: Document,
    *,
    stage: str,
    split: str,
) -> ExternalProjection:
    """Check the ordered one-to-one external join and project repeat zero."""
    plan = _plan(execution, stage, split)
    slots = tuple(product(range(len(plan.case_ids)), _ARMS, range(plan.repeats)))
    count = len(slots)
    if count != len(rows) or count > MAX_ROWS:
        raise ExternalPairedError("EXTERNAL_PAIRED_COUNT_MISMATCH")
    trace = _object(
        trajectory,
        "schema format_scope profile import_id paired_manifest_digest "
        "paired_manifest_sha256 units availability_counts claims",
    )
    expected = {
        "schema": "goppi.external_trajectory_exchange.document.v1",
        "format_scope": SCOPE,
        "profile": "external_declared_none.v1",
        "import_id": plan.import_id,
        "availability_counts": {"unsupported": count, "total": count},
        "claims": TRACE_CLAIMS,
    }
    if not same_document({key: trace[key] for key in expected}, expected):
        raise ExternalPairedError("EXTERNAL_PAIRED_TRAJECTORY_UNSUPPORTED_REQUIRED")
    units = _array(trace["units"], count)
    cases: list[Document] = [{"case_id": name} for name in plan.case_ids]
    slot_history: list[Document] = []
    observed = 0
    for row, unit, (index, arm, repeat) in zip(rows, units, slots, strict=True):
        result, history = _slot(row, unit, plan, index, arm, repeat)
        slot_history.append(history)
        observed += result["status"] == "observed"
        if repeat == 0:
            cases[index][arm] = result
    counts = _object(execution["counts"], "planned_slots row_count observed missing origin_counts")
    population = {
        "planned_slots": count,
        "row_count": count,
        "observed": observed,
        "missing": count - observed,
    }
    if not same_document({key: counts[key] for key in population}, population):
        raise ExternalPairedError("EXTERNAL_PAIRED_COUNT_MISMATCH")
    grading = grading_accounting(slot_history)
    if not same_document(counts["origin_counts"], grading.origin_counts()):
        raise ExternalPairedError("EXTERNAL_PAIRED_ORIGIN_COUNTS_MISMATCH")
    if not same_document(execution["claims"], grading.claims):
        raise ExternalPairedError("EXTERNAL_PAIRED_EXECUTION_CLAIMS_MISMATCH")
    data = parse_common_input(
        {
            "schema": INPUT_SCHEMA,
            "stage": stage,
            "split": split,
            "primary_repeat_index": 0,
            "additional_repeat_slots_excluded": count - 2 * len(cases),
            "cases": cases,
        }
    )
    mismatches = plan.findings.count(True)
    return ExternalProjection(
        data,
        {
            "source_mismatch_policy": plan.mismatch_policy,
            "reported_mismatch_cases": mismatches,
            "excluded_mismatch_cases": mismatches if plan.mismatch_policy == "exclude" else 0,
            "unassessed_cases": plan.findings.count(None),
            "both_wrong_with_reported_mismatch": sum(
                mismatch is True and case.baseline.value == 0 and case.candidate.value == 0
                for mismatch, case in zip(plan.findings, data.cases, strict=True)
            ),
        },
        tuple(slot_history),
        grading,
    )


def _report_count(value: object) -> int:
    if type(value) is not int:
        raise ExternalPairedError("EXTERNAL_PAIRED_REPORT_COUNTS_MISMATCH")
    return value


def _withheld_slots_hold(
    primary: Sequence[Document], result: Document, excluded: int
) -> bool:
    """Tie the missing primary slots, their reasons and the exclusions to whole cases.

    An exclusion hides both slots of its case and gives them the reason `unknown`.
    """
    incomplete = forced = ungraded = 0
    # Slots without a usable grade, for each case that may be excluded but does not have to be.
    optional: list[int] = []
    for pair in zip(primary[::2], primary[1::2], strict=True):
        missing = [slot for slot in pair if slot["result_status"] == "missing"]
        states = [slot["terminal_state"] for slot in missing]
        incomplete += bool(missing)
        if "graded_observed" in states:
            if len(missing) != len(pair):
                return False
            forced += 1
            continue
        ungraded += states.count("graded_missing")
        if len(missing) == len(pair) and "graded_missing" in states:
            optional.append(states.count("graded_missing"))
    optional.sort()
    free = excluded - forced
    reasons = {
        item["reason"]: cast(int, item["count"])
        for item in cast(list[Document], result["unavailable_by_reason"])
    }
    return (
        incomplete == cast(Document, result["counts"])["missing_cases"]
        and reasons.keys() <= {"unknown", "verifier"}
        and 0 <= free <= len(optional)
        and ungraded - sum(optional[len(optional) - free :])
        <= reasons.get("verifier", 0)
        <= ungraded - sum(optional[:free])
    )


def _conditions_hold(primary: Sequence[Document], conditions: Document) -> bool:
    """Tie the mismatches and the unassessed cases to the slots that had an attachment.

    Only an attached arm can differ. A case is assessed if both arms match or one differs.
    """
    attached = [
        _graded(left) + _graded(right)
        for left, right in zip(primary[::2], primary[1::2], strict=True)
    ]
    mismatches, unassessed, both_wrong = (
        _report_count(conditions[name])
        for name in (
            "reported_mismatch_cases", "unassessed_cases", "both_wrong_with_reported_mismatch",
        )
    )
    if not mismatches and unassessed == len(attached):
        return True
    # Cases with one attached arm, and that arm differs.
    partial = len(attached) - attached.count(len(_ARMS)) - unassessed
    return (
        0 <= partial <= attached.count(1)
        and both_wrong <= mismatches - partial <= attached.count(len(_ARMS))
    )


def _check_report_history(
    report: Mapping[str, object],
    *,
    row_count: int,
    primary_slots: int,
    missing: int,
    excluded: int,
) -> None:
    source = cast(Document, report["source"])
    _, origin = execution_verifier(
        {
            "verifier": {
                "profile": source["verifier_profile"],
                "outcome_origin": source["declared_outcome_origin"],
            },
        }
    )
    limit = _report_count(source["max_infra_retries"])
    repeats = row_count // primary_slots
    primary_missing = 0
    slots = cast(list[Document], _array(report["slot_history"], row_count))
    for index, slot in enumerate(slots):
        history = _history(
            {key: value for key, value in slot.items() if key != "result_status"}, origin, limit
        )
        primary = index % repeats == 0
        slot_missing = slot["result_status"] == "missing"
        graded = history["terminal_state"] == "graded_observed"
        if (not slot_missing and not graded) or (not primary and slot_missing and graded):
            raise ExternalPairedError("EXTERNAL_PAIRED_SLOT_HISTORY_INVALID")
        primary_missing += primary and slot_missing
    result = cast(Document, report["result"])
    if primary_missing != missing or not _withheld_slots_hold(slots[::repeats], result, excluded):
        raise ExternalPairedError("EXTERNAL_PAIRED_SLOT_HISTORY_INVALID")
    if not _conditions_hold(slots[::repeats], cast(Document, report["conditions"])):
        raise ExternalPairedError("EXTERNAL_PAIRED_REPORT_CONDITIONS_MISMATCH")
    grading = grading_accounting(slots)
    if not same_document(report["grading"], grading.report()) or source[
        "external_judgment_transcribed"
    ] is not (grading.transcribed_slots > 0):
        raise ExternalPairedError("EXTERNAL_PAIRED_GRADING_COUNTS_MISMATCH")


def check_external_report(report: Mapping[str, object]) -> None:
    """Check cross-field constraints in a shape-validated report before recording it."""
    source = cast(Document, report["source"])
    result = cast(Document, report["result"])
    counts = cast(Document, result["counts"])
    conditions = cast(Document, report["conditions"])
    transitions = cast(Document, result["transitions"])
    if not common_result_consistent(result):
        raise ExternalPairedError("EXTERNAL_PAIRED_REPORT_RESULT_MISMATCH")
    planned = _report_count(counts["planned_cases"])
    slots = _report_count(counts["planned_slots"])
    repeats = _report_count(counts["additional_repeat_slots_excluded"])
    missing = _report_count(counts["missing_slots"])
    total = _report_count(source["row_count"])
    if (
        total != _report_count(source["unsupported_units"])
        or total != slots + repeats
        or total % slots != 0
        or total > slots * MAX_REPEATS
        or counts["endpoint_failure_slots"] != 0
    ):
        raise ExternalPairedError("EXTERNAL_PAIRED_REPORT_COUNTS_MISMATCH")
    stage = cast(str, result["stage"])
    if stage not in STAGE_SPLIT or STAGE_SPLIT[stage] != result["split"]:
        raise ExternalPairedError("EXTERNAL_PAIRED_SELECTION_MISMATCH")
    mismatches = _report_count(conditions["reported_mismatch_cases"])
    excluded = _report_count(conditions["excluded_mismatch_cases"])
    both_wrong = _report_count(conditions["both_wrong_with_reported_mismatch"])
    if (
        mismatches + _report_count(conditions["unassessed_cases"]) > planned
        or excluded != (mismatches if conditions["source_mismatch_policy"] == "exclude" else 0)
        or both_wrong > min(mismatches - excluded, _report_count(transitions["fail_fail"]))
    ):
        raise ExternalPairedError("EXTERNAL_PAIRED_REPORT_CONDITIONS_MISMATCH")
    _check_report_history(
        report,
        row_count=total,
        primary_slots=slots,
        missing=missing,
        excluded=excluded,
    )
