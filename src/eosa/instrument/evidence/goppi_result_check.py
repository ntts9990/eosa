"""Compare the recorded result of a goppi exchange with a new calculation.

The caller has already bound each document to its bytes and to its schema. This module gives the
outcomes of the rows and the locked values to `answer_question`, and compares each value of
`paired/result.json` with the answer. The result of eosa never depends on the recorded result.

`docs/contract/GOPPI_PAIRED_RESULT_EXCHANGE_V1.md` says where each value is written.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Final, Literal, cast

from eosa.instrument.evidence.comparison_lock import (
    ABSENT,
    STAGES,
    ComparisonRefusal,
    LockedValues,
    PlannedStage,
    Stage,
)
from eosa.instrument.evidence.comparison_question import (
    Answer,
    SlotRecord,
    StageCounts,
    StageRecord,
    answer_question,
    conclusion,
)
from eosa.instrument.evidence.goppi_exchange_consistency import (
    ExchangeDocuments,
    ExchangeInconsistency,
    check_v4,
)
from eosa.instrument.evidence.outcome_classes import STOPPED_OUTCOMES, Arm, Question
from eosa.instrument.evidence.paired_decision import ExactUpper

type Json = dict[str, Any]
type Reference = Literal["matched", "different", "not_given"]

RESULT_SCHEMA: Final = "eosa.result_check.v1"
ARMS: Final[tuple[Arm, ...]] = ("baseline", "candidate")
# The limit counts planned cases even when a stage exported no rows.
MAX_PLANNED_CASES: Final = 10_000

# The names in the answer for a record whose files are the same but contradict each other.
SCHEMA_INVALID: Final = "record_schema_invalid"
NOT_CANONICAL: Final = "record_not_canonical"
DIGEST_MISMATCH: Final = "record_digest_mismatch"
PLAN_MISMATCH: Final = "record_plan_mismatch"
ORDER_MISMATCH: Final = "record_order_mismatch"
BINDING_MISMATCH: Final = "record_binding_mismatch"
INCONSISTENCY_REASONS: Final[Mapping[str, str]] = {
    "EXCHANGE_BUILD_RECORD_INVALID": SCHEMA_INVALID,
    "EXCHANGE_LABEL_INVALID": SCHEMA_INVALID,
    "EXCHANGE_SPAN_DUPLICATE": SCHEMA_INVALID,
    "EXCHANGE_SPAN_LIMIT": SCHEMA_INVALID,
    "EXCHANGE_TRAJECTORY_AVAILABILITY_INVALID": SCHEMA_INVALID,
    "EXCHANGE_COUNT_MISMATCH": PLAN_MISMATCH,
    "EXCHANGE_REPEAT_POLICY_INVALID": PLAN_MISMATCH,
    "EXCHANGE_ROW_COVERAGE_MISMATCH": PLAN_MISMATCH,
    "EXCHANGE_ROW_DUPLICATE": PLAN_MISMATCH,
    "EXCHANGE_STAGE_INVALID": PLAN_MISMATCH,
    "EXCHANGE_STAGE_ORDER_INVALID": PLAN_MISMATCH,
    "EXCHANGE_TRAJECTORY_COVERAGE_MISMATCH": PLAN_MISMATCH,
    "EXCHANGE_ROW_ORDER_INVALID": ORDER_MISMATCH,
    "EXCHANGE_PAIRED_LINK_MISMATCH": BINDING_MISMATCH,
    "EXCHANGE_ROW_BINDING_MISMATCH": BINDING_MISMATCH,
    "EXCHANGE_ROW_RESULT_INVALID": BINDING_MISMATCH,
    "EXCHANGE_SOURCE_DECLARATION_INVALID": BINDING_MISMATCH,
    "EXCHANGE_SOURCE_LINK_MISMATCH": BINDING_MISMATCH,
    "EXCHANGE_TRAJECTORY_BINDING_MISMATCH": BINDING_MISMATCH,
}


class TooManyPlannedCases(ValueError):
    """A stage plans more cases than a complete record can have."""


@dataclass(frozen=True, slots=True)
class Difference:
    """One field with two values. A value that is not there is null."""

    field: str
    recorded: object
    calculated: object


@dataclass(frozen=True, slots=True)
class CheckOutcome:
    """The differences that the check found. No reason means that it passed."""

    reasons: tuple[str, ...] = ()
    differences: tuple[Difference, ...] = ()
    # The recorded result, or null if it cannot be read.
    recorded: Json | None = None
    answer: Answer | None = None

    def __post_init__(self) -> None:
        if not self.reasons and (self.recorded is None or self.answer is None):
            raise ValueError("A_PASSED_CHECK_HAS_TWO_RESULTS")


@dataclass(frozen=True, slots=True)
class CheckedFiles:
    """The outer manifest, and the files that it names with their hashes."""

    manifest_sha256: str
    reference: Reference
    files: tuple[tuple[str, str], ...] = field(default=())


def _outcome(result: Json) -> str:
    if result["status"] == "observed":
        return "pass" if result["scored_value"] else "fail"
    return cast(str, result["reason"])


def _slots(rows: Sequence[Json]) -> dict[str, list[SlotRecord]]:
    """The slots of each stage. `evidence_digest` names the run of one arm in one repeat."""
    found: dict[str, list[SlotRecord]] = {}
    for row in rows:
        found.setdefault(row["stage"], []).append(
            SlotRecord(
                row["case_id"],
                row["arm"],
                _outcome(row["result"]),
                row["evidence_digest"],
                row["repeat_index"],
            )
        )
    return found


def _planned(stage: Json, slots: Sequence[SlotRecord]) -> PlannedStage:
    """The rows name the cases of an evaluated stage. Another stage has only their number."""
    if stage["execution_status"] == "evaluated":
        names = tuple(dict.fromkeys(slot.case for slot in slots))
    else:
        # A name with a line break cannot be the name of a case of another stage in a message.
        names = tuple(f"{stage['stage']}\n{i}" for i in range(stage["planned_case_count"]))
    return PlannedStage(tuple((name, None) for name in names), cast(Stage, stage["stage"]))


def calculate(execution: Json, rows: Sequence[Json], exact_upper: ExactUpper) -> Answer:
    """Answer the question again. Raise ComparisonRefusal if the contract refuses the record."""
    if any(stage["planned_case_count"] > MAX_PLANNED_CASES for stage in execution["stages"]):
        raise TooManyPlannedCases
    values: Json = execution["comparison"]
    slots = _slots(rows)
    stages = [stage for stage in execution["stages"] if stage["stage"] in STAGES]
    for stage in stages:
        if stage["execution_status"] == "evaluated" and stage["stage"] not in slots:
            raise ExchangeInconsistency("EXCHANGE_ROW_COVERAGE_MISMATCH", "/rows")
    locked = LockedValues(
        one_means=values.get("one_means", ABSENT),
        question=values.get("question", ABSENT),
        stages=tuple(_planned(stage, slots.get(stage["stage"], ())) for stage in stages),
        error_per_direction=values.get("error_per_direction", ABSENT),
        missing_outcomes=values.get("missing_outcomes", ABSENT),
        independence_declared=values["independence_declared"],
        grouped=values["has_groups"],
        control_arm=values["third_arm"],
        input_meanings=(),
        unknown_fields=(),
        exact_upper=exact_upper,
        improvement_threshold=values.get("improvement_threshold", ABSENT),
        margin=values.get("margin", ABSENT),
        minimum_pairs=values.get("minimum_pairs", ABSENT),
        screen_requires=tuple(values["screen_requires"]),
        maximum_case_drop_rate=values.get("maximum_case_drop_rate", ABSENT),
    )
    recorded = [_stage_record(stage, values["stages"][stage["stage"]], slots) for stage in stages]
    return answer_question(
        locked, recorded, mixed_order_kept=values["mixed_order_kept"], source="goppi"
    )


def _stage_record(stage: Json, marks: Json, slots: Mapping[str, list[SlotRecord]]) -> StageRecord:
    found = slots.get(stage["stage"])
    return StageRecord(
        slots=ABSENT if found is None else tuple(found),
        status=stage["execution_status"],
        other_claims_passed=marks.get("other_claims_passed", ABSENT),
        screen_passed=marks.get("screen_passed", ABSENT),
    )


def check_result(
    documents: ExchangeDocuments, recorded: Json, exact_upper: ExactUpper
) -> CheckOutcome:
    """Calculate the result again and compare it. Raise ComparisonRefusal for a refused record.

    A refusal of the contract comes first. Then the documents must agree with each other. So a
    wrong mark of the screen is reported only for a record that is complete.
    """
    answer: Answer | None = None
    try:
        try:
            answer = calculate(documents.execution, documents.rows, exact_upper)
        except ComparisonRefusal as refusal:
            if refusal.code != "SCREEN_DOES_NOT_AGREE":
                raise
        check_v4(documents)
        if (
            recorded["producer"]["version"]
            != documents.execution["export_build"]["package_version"]
        ):
            raise ExchangeInconsistency("EXCHANGE_SOURCE_LINK_MISMATCH", "/result/producer/version")
    except ExchangeInconsistency as found:
        differences = (
            (Difference(found.location.removeprefix("/"), *found.values),)
            if found.values is not None
            else ()
        )
        return CheckOutcome((INCONSISTENCY_REASONS[found.reason],), differences, recorded)
    mark = documents.execution["comparison"]["stages"]["held_in"].get("screen_passed")
    calculated = answer.screen_passed if answer is not None else not mark
    if answer is None or recorded["screen_passed"] is not calculated:
        shown = recorded["screen_passed"]
        # If result.json has the calculated value, the other file has the wrong one.
        different = Difference("screen_passed", mark if shown is calculated else shown, calculated)
        return CheckOutcome(("result_screen_mismatch",), (different,), recorded)
    return _compare(documents, recorded, answer)


def _compare(documents: ExchangeDocuments, recorded: Json, answer: Answer) -> CheckOutcome:
    comparison: Json = documents.execution["comparison"]
    marks = {name: comparison["stages"][name].get("other_claims_passed") for name in STAGES}
    values: Json = {
        "question": comparison["question"],
        "result": answer.result,
        "reason": answer.reason,
        "stage": answer.stage,
        "other_claims_passed": marks,
    }
    failed = _failed(documents.rows)
    other = next((item for item in answer.evaluated if item.stage != answer.stage), None)
    counts: Json = {
        "counts": _counts(answer.counts, failed),
        "other_stage_counts": _counts(other, failed),
    }
    parts = (
        ("result_value_mismatch", values),
        ("result_count_mismatch", counts),
        ("result_notice_mismatch", {"notices": list(answer.notices)}),
    )
    reasons: list[str] = []
    differences: list[Difference] = []
    for reason, calculated in parts:
        found = list(_differences({name: recorded[name] for name in calculated}, calculated))
        if found:
            reasons.append(reason)
            differences += found
    return CheckOutcome(tuple(reasons), tuple(differences), recorded, answer)


def _failed(rows: Sequence[Json]) -> Counter[tuple[str, str]]:
    return Counter(
        (row["stage"], row["arm"])
        for row in rows
        if row["repeat_index"] == 0 and _outcome(row["result"]) == "fail"
    )


def _counts(counts: StageCounts | None, failed: Mapping[tuple[str, str], int]) -> Json | None:
    """Give the counts of one stage in the form of `paired/result.json`."""
    if counts is None:
        return None
    return {
        "stage": counts.stage,
        "planned_cases": counts.planned_cases,
        "rule": counts.rule,
        "units": counts.units,
        "readings": {
            name: {"improved": reading.improved, "worsened": reading.worsened}
            for name, reading in counts.readings.items()
        },
        "slots": {
            arm: {
                "failed": failed.get((str(counts.stage), arm), 0),
                "stopped": {
                    name: slots.stopped_or_failed.get(name, 0) for name in STOPPED_OUTCOMES
                },
                "blanks": dict(slots.blanks),
            }
            for arm, slots in zip(ARMS, (counts.baseline, counts.candidate), strict=True)
        },
        "other_repeat_outcomes": counts.other_repeats,
    }


def _fields(value: object) -> Json:
    return cast(Json, value) if type(value) is dict else {}


def _differences(recorded: object, calculated: object, path: str = "") -> Iterator[Difference]:
    """Compare two values field by field. A field that one of them does not have is null there."""
    if dict in (type(recorded), type(calculated)):
        old, new = _fields(recorded), _fields(calculated)
        for name in dict.fromkeys([*new, *old]):
            yield from _differences(
                old.get(name), new.get(name), f"{path}/{name}" if path else name
            )
    elif type(recorded) is not type(calculated) or recorded != calculated:
        yield Difference(path, recorded, calculated)


def report(checked: CheckedFiles, outcome: CheckOutcome, version: str) -> Json:
    """Give the answer `eosa.result_check.v1`. It approves no change."""
    passed = not outcome.reasons
    recorded, answer = outcome.recorded, outcome.answer
    result = answer.result if answer is not None else "not_available"
    question = cast(Question, answer.locked.question if answer is not None else "non_regression")
    marks = tuple(
        stage.other_claims_passed is True for stage in (answer.evaluated if answer else ())
    )
    found = conclusion(
        question, result, other_claims_passed=marks, eosa_check="passed" if passed else "failed"
    )
    accepted = found.conclusion == "needs_human_review"
    return {
        "schema": RESULT_SCHEMA,
        "checker": {"name": "eosa", "version": version},
        "status": "passed" if passed else "failed",
        "reasons": list(outcome.reasons),
        "differences": [
            {"field": row.field, "recorded": row.recorded, "calculated": row.calculated}
            for row in outcome.differences
        ],
        "goppi": None
        if recorded is None
        else {
            "version": recorded["producer"]["version"],
            **{name: recorded[name] for name in ("result", "reason", "stage")},
        },
        "recomputed": None
        if answer is None
        else {
            "result": answer.result,
            "reason": answer.reason,
            "stage": answer.stage,
            "notices": list(answer.notices),
        },
        "conclusion": "human_review_required" if accepted else "rejected",
        "conclusion_reason": found.reason,
        "manifest": {"sha256": checked.manifest_sha256, "reference": checked.reference},
        "files": [{"path": path, "sha256": sha256} for path, sha256 in checked.files],
        "human_review": "required",
        "merge_authorized": False,
    }
