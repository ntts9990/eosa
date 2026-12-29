"""Answer the locked question of a test with two versions.

The rule is `docs/contract/COMPARISON_QUESTION_V1.md`. This module has its readings, result
tables, notices and conclusions. `outcome_classes` has the outcome table, `comparison_lock` the
locked values and the refusals, and `document_versions` the refusals of other versions. If a
case needs a different answer, change the contract and its samples first, and do not add an
exception here.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from decimal import Decimal
from functools import cached_property
from typing import Final, Literal, get_args

from eosa.instrument.evidence.comparison_lock import (
    ABSENT,
    DATA_COMPLETENESS,
    STAGES,
    TARGET_IMPROVEMENT,
    Absent,
    LockedValues,
    PlannedStage,
    Rule,
    Stage,
    has_exact_stages,
    is_flag,
    is_number,
    is_text_or_absent,
    known,
    refuse,
    require_form,
)
from eosa.instrument.evidence.outcome_classes import (
    Arm,
    Question,
    SlotClass,
    is_blank,
    slot_class,
)

RULE: Final = "goppi_eosa.comparison_question.v1"
NO_RECORD: Final = "no_record"

type StageStatus = Literal["evaluated", "closed", "not_run"]
# The two last readings are only for notices.
type Reading = Literal[
    "blanks_for", "blanks_against", "strict", "strict_without_blanks", "recorded_without_blanks"
]
type Result = Literal["better", "worse", "unchanged", "not_worse", "inconclusive", "not_available"]
type Reason = Literal[
    "independence_not_declared",
    "decline_confirmed",
    "stage_not_evaluated",
    "missing_outcome_refused",
    "decline_with_blanks_counted",
    "decline_with_stopped_baseline_as_pass",
    "margin_met",
    "margin_not_met",
    "improvement_met",
    "stopped_baseline_without_mixed_order",
    "held_in_screen_not_passed",
    "minimum_pairs_not_met",
    "last_stage_not_positive",
    "improvement_not_met",
]
type Notice = Literal[
    "depends_on_stopped_baseline",
    "blocked_by_stopped_baseline",
    "blocked_by_blanks",
    "blocked_by_stopped_baseline_and_blanks",
    "weak_baseline",
    "harm_not_reachable",
    "failure_without_reason",
    "order_not_kept",
]
type Source = Literal["goppi", "external", "eosa"]
type EosaCheck = Literal["passed", "failed"]

# The class, the arm, and the value in each reading, in the order of `Reading`.
# "joint" is a pass if the candidate slot of the case is a blank, and a fail if it is not.
type _Value = Literal["pass", "fail", "joint"]
_READING_NAMES: Final[tuple[Reading, ...]] = get_args(Reading.__value__)
_READING_ROWS: Final[
    tuple[tuple[SlotClass, Arm, tuple[_Value, _Value, _Value, _Value, _Value]], ...]
] = (
    ("pass", "baseline", ("pass", "pass", "pass", "pass", "pass")),
    ("pass", "candidate", ("pass", "pass", "pass", "pass", "pass")),
    ("fail", "baseline", ("fail", "fail", "fail", "fail", "fail")),
    ("fail", "candidate", ("fail", "fail", "fail", "fail", "fail")),
    ("stopped", "baseline", ("fail", "fail", "pass", "pass", "joint")),
    ("blank", "candidate", ("pass", "fail", "fail", "pass", "pass")),
    ("blank", "baseline", ("fail", "pass", "pass", "joint", "joint")),
)
_READINGS: Final[dict[tuple[SlotClass, Arm], dict[Reading, _Value]]] = {
    (kind, arm): dict(zip(_READING_NAMES, values, strict=True))
    for kind, arm, values in _READING_ROWS
}


@dataclass(frozen=True, slots=True)
class SlotRecord:
    """One recorded outcome of one arm of one case.

    `run` is null if it is not known. This is possible only for a test that goppi did not run.
    Any field that the record omits has the value `ABSENT` (never null).
    """

    case: str | Absent
    arm: Arm | Absent
    outcome: str | Absent
    run: str | None | Absent
    repeat: int | Absent = 0


@dataclass(frozen=True, slots=True)
class StageRecord:
    """The record of one planned stage.

    `other_claims_passed` is for each evaluated stage of a test with two stages: it is false if
    a claim that the outcomes do not show did not pass, or if there was a critical failure.
    `screen_passed` is only for an evaluated `held_in`. It is the recorded mark of the screen.
    It is compared with the calculation, and it is never an input of a result.
    """

    slots: tuple[SlotRecord, ...] | Absent
    status: StageStatus | Absent
    other_claims_passed: bool | Absent = ABSENT
    screen_passed: bool | Absent = ABSENT


@dataclass(frozen=True, slots=True)
class ReadingCounts:
    """The planned cases that changed in one reading."""

    improved: int
    worsened: int


@dataclass(frozen=True, slots=True)
class ArmSlots:
    """The slots of one arm without a judged answer, for each reason."""

    stopped_or_failed: dict[str, int]
    blanks: dict[str, int]


@dataclass(frozen=True, slots=True)
class StageCounts:
    """What the output shows for one evaluated stage. Only repeat 0 has an effect on it."""

    stage: Stage | None
    rule: Rule
    units: int
    planned_cases: int
    # Only a test with two stages has this mark.
    other_claims_passed: bool | None
    readings: dict[Reading, ReadingCounts]
    baseline: ArmSlots
    candidate: ArmSlots
    other_repeats: int


@dataclass(frozen=True, slots=True)
class Answer:
    """The answer to the locked question. It approves no change.

    `stage` is the stage that decided the result, or null for a test with one stage.
    `screen_passed` is the calculated screen, or null if no evaluated stage has a screen.
    """

    locked: LockedValues
    result: Result
    reason: Reason
    stage: Stage | None
    screen_passed: bool | None
    notices: tuple[Notice, ...]
    evaluated: tuple[StageCounts, ...]
    failed_screen_claims: tuple[str, ...] = ()

    @property
    def counts(self) -> StageCounts | None:
        """The counts of the stage of the result, or null if it was not evaluated."""
        return next((counts for counts in self.evaluated if counts.stage == self.stage), None)


@dataclass(frozen=True, slots=True)
class _Evidence:
    """One stage: the baseline and the candidate outcome of each planned case of each unit."""

    locked: LockedValues
    plan: PlannedStage
    record: StageRecord
    units: tuple[tuple[tuple[str, str], ...], ...]

    def _class_of(self, outcome: str, arm: Arm) -> SlotClass:
        return slot_class(outcome, self.locked.table, arm)

    def _change(self, old: str, new: str, reading: Reading) -> int:
        """1 for an improved case, -1 for a worsened case, 0 for each other case."""
        candidate = self._class_of(new, "candidate")
        before = _READINGS[self._class_of(old, "baseline"), "baseline"][reading]
        after = _READINGS[candidate, "candidate"][reading]
        passed = candidate == "blank" if before == "joint" else before == "pass"
        return (after == "pass") - passed

    def _changes(self, reading: Reading) -> list[list[int]]:
        return [[self._change(old, new, reading) for old, new in unit] for unit in self.units]

    def counts(self, reading: Reading) -> ReadingCounts:
        changes = [change for unit in self._changes(reading) for change in unit]
        return ReadingCounts(changes.count(1), changes.count(-1))

    def exceeds(self, reading: Reading, threshold: str) -> bool:
        """Ask if the candidate is better than the baseline by more than the threshold."""
        changes = [sum(unit) for unit in self._changes(reading)]
        return self.locked.is_above(self.plan, changes, threshold)

    def declines(self, reading: Reading) -> bool:
        """Ask the same at `d` with the two arms exchanged."""
        changes = [-sum(unit) for unit in self._changes(reading)]
        return self.locked.is_above(self.plan, changes, self.locked.d)

    def outcomes(self, arm: Arm) -> list[str]:
        place = 0 if arm == "baseline" else 1
        return [pair[place] for unit in self.units for pair in unit]

    def without_answer(self, arm: Arm) -> ArmSlots:
        found = Counter(self.outcomes(arm))
        blanks = {
            outcome: count
            for outcome, count in sorted(found.items())
            if self._class_of(outcome, arm) == "blank"
        }
        stopped = {
            outcome: count
            for outcome, count in sorted(found.items())
            if outcome not in ("pass", "fail", *blanks)
        }
        return ArmSlots(stopped, blanks)

    def has_blank(self) -> bool:
        return bool(
            self.without_answer("baseline").blanks or self.without_answer("candidate").blanks
        )

    def complete_pairs(self) -> int:
        """The planned cases without a blank."""
        return sum(
            "blank" not in (self._class_of(old, "baseline"), self._class_of(new, "candidate"))
            for unit in self.units
            for old, new in unit
        )

    def is_complete(self) -> bool:
        """Compare the share of the cases with a blank with the limit of the plan."""
        cases = len(self.plan.cases)
        limit = Decimal(known(self.locked.maximum_case_drop_rate))
        return cases - self.complete_pairs() <= limit * cases

    def with_failed_candidate(self) -> _Evidence:
        units = tuple(tuple((old, "fail") for old, _ in unit) for unit in self.units)
        return replace(self, units=units)

    def shown(self) -> StageCounts:
        claims = self.record.other_claims_passed
        return StageCounts(
            self.plan.name,
            self.plan.rule,
            len(self.units),
            len(self.plan.cases),
            None if claims is ABSENT else claims,
            {reading: self.counts(reading) for reading in _READING_NAMES},
            self.without_answer("baseline"),
            self.without_answer("candidate"),
            sum(known(slot.repeat) > 0 for slot in _slots(self.record)),
        )


def _slots(record: StageRecord) -> tuple[SlotRecord, ...]:
    return () if record.slots is ABSENT else record.slots


def _check_form(
    locked: LockedValues,
    recorded: Sequence[StageRecord],
    source: Source | Absent,
    order: bool | None | Absent,
) -> None:
    """Refuse a record that breaks the rule for its form. This comes before the table.

    `LockedValues` does this for the locked values.
    """
    sources = ("eosa",) if locked.is_policy else ("goppi", "external", "eosa")
    require_form(source in sources, "the source is unknown, or a harm margin is not for it")
    require_form(
        (locked.screen_requires is not ABSENT) == (source == "goppi"),
        "each record of goppi has `screen_requires`, and no other record has it",
    )
    require_form(is_flag(order, null=True), "`mixed_order_kept` is not true, false or null")
    require_form(len(recorded) == len(locked.stages), "a stage has no plan or no record")
    locked.check_case_form(goppi=source == "goppi")
    locked.check_rate_form()
    for plan, record in zip(locked.stages, recorded, strict=True):
        # Another stage has its own code in the table, so nobody looks at its record.
        if plan.name is None or plan.name in STAGES:
            _check_stage_form(plan.name, record, goppi=source == "goppi")


def _check_stage_form(name: Stage | None, record: StageRecord, *, goppi: bool) -> None:
    # A record of goppi without stages has its own code in the table. So here only the types of
    # its outcomes count.
    only_types = goppi and name is None
    evaluated = record.status == "evaluated"
    require_form(
        evaluated or (name is not None and record.status in ("closed", "not_run")),
        "the state of a stage is unknown",
    )
    require_form(type(_slots(record)) is tuple, "the outcomes of a stage are not a list")
    require_form(
        only_types or not evaluated or record.slots is not ABSENT, "a stage has no outcomes"
    )
    for value, needed, message in (
        (record.other_claims_passed, name is not None, "each evaluated stage of goppi"),
        (record.screen_passed, name == "held_in", "only `held_in`"),
    ):
        require_form(
            is_flag(value) if evaluated and needed else value is ABSENT,
            f"{message} has this mark of its claims if it is evaluated: true or false",
        )
    for slot in _slots(record):
        require_form(
            all(is_text_or_absent(value) for value in (slot.case, slot.arm, slot.outcome))
            and (slot.repeat is ABSENT or is_number(slot.repeat)),
            "a slot has a case, arm, outcome or repeat of another type",
        )
        require_form(
            only_types
            or (
                slot.case is not ABSENT
                and slot.outcome is not ABSENT
                and slot.arm in ("baseline", "candidate")
                and slot.repeat is not ABSENT
                and slot.repeat >= 0
                and float(slot.repeat).is_integer()
            ),
            "a slot has no case, arm, outcome or repeat, or its arm or repeat is not permitted",
        )
        require_form(
            slot.run is None or is_text_or_absent(slot.run), "the `run` of a slot is not text"
        )
        without_run = slot.run is None and (
            not goppi or (slot.outcome is not ABSENT and is_blank(slot.outcome))
        )
        require_form(
            only_types or without_run or slot.run not in (None, ABSENT, ""),
            "a slot has no name of its run",
        )


def _check_stages(
    locked: LockedValues, recorded: Sequence[StageRecord], source: Source | Absent
) -> list[tuple[PlannedStage, StageRecord]]:
    """Use the lines of the table for the stages, and put two stages in contract order."""
    names = tuple(stage.name for stage in locked.stages)
    if source == "goppi" and not has_exact_stages(locked.stages):
        refuse("STAGES_REQUIRED", "a record of goppi has exactly `held_in` and `held_out`")
    if source != "goppi" and names != (None,):
        refuse("STAGES_NOT_ALLOWED", "only a test of goppi has stages")
    locked.check_claims()
    pairs = list(zip(locked.stages, recorded, strict=True))
    if source == "goppi":
        by_name = {plan.name: (plan, record) for plan, record in pairs}
        pairs = [by_name[name] for name in STAGES]
    for _, record in pairs:
        if record.status != "evaluated" and record.slots is not ABSENT:
            refuse("OUTCOMES_WITHOUT_EVALUATION", f"a stage is `{record.status}`")
    return pairs


def _check_slots(stages: Sequence[tuple[PlannedStage, StageRecord]]) -> None:
    """Refuse slots that do not agree with the plan, in the order of the contract."""
    for plan, record in stages:
        planned = {known(case) for case, _ in plan.cases}
        for slot in _slots(record):
            case = known(slot.case)
            if case not in planned:
                refuse("CASE_NOT_PLANNED", f"the plan does not have the case `{case}`")
    for _, record in stages:
        keys = Counter(
            (known(slot.case), known(slot.arm), known(slot.repeat)) for slot in _slots(record)
        )
        for (case, arm, repeat), count in keys.items():
            if count > 1:
                refuse(
                    "SLOT_RECORDED_TWICE",
                    f"the {arm} of the case `{case}` has two outcomes for the repeat {repeat}",
                )
    for _, record in stages:
        old, new = (
            {
                (known(slot.case), slot.run)
                for slot in _slots(record)
                if isinstance(slot.run, str) and slot.arm == arm
            }
            for arm in ("baseline", "candidate")
        )
        for case, run in sorted(old & new):
            refuse("ONE_RUN_FOR_TWO_ARMS", f"the two slots of the case `{case}` name `{run}`")


def _evidence(locked: LockedValues, plan: PlannedStage, record: StageRecord) -> _Evidence:
    """Give each planned case its two outcomes of repeat 0. A slot with no record is a blank."""
    found = {
        (known(slot.case), known(slot.arm)): known(slot.outcome)
        for slot in _slots(record)
        if known(slot.repeat) == 0
    }
    units = tuple(
        tuple(
            (found.get((case, "baseline"), NO_RECORD), found.get((case, "candidate"), NO_RECORD))
            for case in unit
        )
        for unit in plan.units
    )
    return _Evidence(locked, plan, record, units)


type _Line = tuple[Result, Reason, Stage | None]


@dataclass(frozen=True)
class _Test:
    """The stages of one test. The tables read outcomes only from the evaluated stages."""

    locked: LockedValues
    stages: tuple[_Evidence, ...]
    order_kept: bool

    @property
    def evaluated(self) -> list[_Evidence]:
        return [stage for stage in self.stages if stage.record.status == "evaluated"]

    @property
    def main(self) -> _Evidence:
        return self.stages[0 if self.locked.question == "improvement" else -1]

    def first(self, condition: Callable[[_Evidence], bool]) -> _Evidence | None:
        """Look at `held_in` first and then at `held_out`."""
        return next((stage for stage in self.evaluated if condition(stage)), None)

    def not_evaluated(self) -> _Evidence | None:
        """Give the first stage whose state prevents each answer other than `worse`.

        A closed stage comes first. A test can end after `held_in`. Then `held_out` is
        `not_run`, and the lines below give the reason if `held_in` is the cause.
        """
        first, last = self.stages[0], self.stages[-1]
        for stage in self.stages:
            if stage.record.status == "closed":
                return stage
        if first.record.status == "not_run":
            return first
        return last if self.screen_passed() and last.record.status == "not_run" else None

    def screen_passed(self) -> bool:
        """Calculate the screen of `held_in`. A test with one stage has no screen."""
        if len(self.stages) == 1:
            return True
        held_in, locked = self.stages[0], self.locked
        if (
            held_in.record.status != "evaluated"
            or held_in.record.other_claims_passed is not True
            # No answer is possible, so `held_out` has no use.
            or locked.independence_declared is not True
        ):
            return False
        if locked.table == "non_regression":
            refused = locked.missing_outcomes == "refuse" and held_in.has_blank()
            # A decline in one of the two other readings is always a decline in `strict` too.
            return not refused and not held_in.declines("strict")
        return not self.failed_screen_claims

    @cached_property
    def failed_screen_claims(self) -> tuple[str, ...]:
        """Name the calculated claims that failed in an evaluated held_in."""
        held_in, locked = self.stages[0], self.locked
        if held_in.record.status != "evaluated" or locked.independence_declared is not True:
            return ()
        failed: list[str] = []
        if TARGET_IMPROVEMENT in locked.claims and (
            not self.enough_pairs() or not held_in.exceeds("blanks_against", locked.d)
        ):
            failed.append(TARGET_IMPROVEMENT)
        if DATA_COMPLETENESS in locked.claims and not held_in.is_complete():
            failed.append(DATA_COMPLETENESS)
        return tuple(failed)

    def checked_screen(self) -> bool | None:
        """Give the calculated screen. Refuse a record in which its mark is another one."""
        record = self.stages[0].record
        if len(self.stages) == 1 or record.status != "evaluated":
            return None
        passed = self.screen_passed()
        if record.screen_passed is not passed:
            refuse(
                "SCREEN_DOES_NOT_AGREE",
                f"the record says {record.screen_passed}, and the outcomes give the opposite",
            )
        return passed

    def enough_pairs(self) -> bool:
        return self.main.complete_pairs() >= known(self.locked.minimum_pairs)

    def met(self, reading: Reading) -> bool:
        """The conditions of `better` for one reading."""
        last = self.stages[-1].counts(reading)
        return (
            self.main.exceeds(reading, self.locked.d)
            and self.screen_passed()
            and self.enough_pairs()
            and last.improved > last.worsened
        )

    def clear(self, reading: Reading) -> bool:
        """Tell if one reading alone gives `not_worse`. Only the notices ask it."""
        return (
            (len(self.stages) == 1 or self.stages[0].record.other_claims_passed is True)
            and self.main.record.status == "evaluated"
            and self.first(lambda stage: stage.declines(reading)) is None
            and self.main.exceeds(reading, self.locked.minus_m)
        )


def _line(test: _Test) -> _Line:
    """Give the first line that applies. Lines 1 to 4 are the same in the two tables."""
    if test.locked.independence_declared is not True:
        return "not_available", "independence_not_declared", test.main.plan.name
    if stage := test.first(lambda stage: stage.declines("blanks_for")):
        return "worse", "decline_confirmed", stage.plan.name
    if stage := test.not_evaluated():
        return "not_available", "stage_not_evaluated", stage.plan.name
    if test.locked.missing_outcomes == "refuse" and (stage := test.first(_Evidence.has_blank)):
        return "not_available", "missing_outcome_refused", stage.plan.name
    if test.locked.table == "improvement":
        return _improvement_line(test)
    return _non_regression_line(test)


def _hidden_decline(test: _Test, result: Result) -> _Line | None:
    """Find a decline that only the blanks or the stopped baselines hide."""
    if stage := test.first(lambda stage: stage.declines("blanks_against")):
        return result, "decline_with_blanks_counted", stage.plan.name
    if stage := test.first(lambda stage: stage.declines("strict")):
        return result, "decline_with_stopped_baseline_as_pass", stage.plan.name
    return None


def _non_regression_line(test: _Test) -> _Line:
    """The table for `non_regression`, from line 5."""
    if hidden := _hidden_decline(test, "inconclusive"):
        return hidden
    if not test.screen_passed():
        return "not_available", "held_in_screen_not_passed", "held_in"
    if test.main.record.status != "evaluated":
        return "not_available", "stage_not_evaluated", test.main.plan.name
    if test.main.exceeds("strict", test.locked.minus_m):
        return "not_worse", "margin_met", test.main.plan.name
    return "inconclusive", "margin_not_met", test.main.plan.name


def _improvement_line(test: _Test) -> _Line:
    """The table for `improvement`, from line 5."""
    main = test.main.plan.name
    if test.met("strict"):
        return "better", "improvement_met", main
    if test.met("blanks_against"):
        if test.order_kept:
            return "better", "improvement_met", main
        stop_stage = (
            main if not test.main.exceeds("strict", test.locked.d) else test.stages[-1].plan.name
        )
        return "not_available", "stopped_baseline_without_mixed_order", stop_stage
    if hidden := _hidden_decline(test, "unchanged"):
        return hidden
    if not test.main.exceeds("blanks_against", test.locked.d):
        return "unchanged", "improvement_not_met", main
    return _missing_condition(test)


def _missing_condition(test: _Test) -> _Line:
    """The cases improve enough, so name the first stage condition of `better` that fails."""
    main = test.main.plan.name
    if not test.enough_pairs():
        return "unchanged", "minimum_pairs_not_met", main
    if not test.screen_passed():
        return "unchanged", "held_in_screen_not_passed", main
    return "unchanged", "last_stage_not_positive", test.stages[-1].plan.name


def _blocked(test: _Test) -> list[Notice]:
    """Tell what prevents `not_worse`: the stops, the blanks, or only the two together."""
    alone: tuple[tuple[Notice, Reading], ...] = (
        ("blocked_by_stopped_baseline", "blanks_against"),
        ("blocked_by_blanks", "strict_without_blanks"),
    )
    found: list[Notice] = [notice for notice, reading in alone if test.clear(reading)]
    if not found and test.clear("recorded_without_blanks"):
        return ["blocked_by_stopped_baseline_and_blanks"]
    return found


def _is_weak(test: _Test) -> bool:
    """Tell if the result stays `not_worse` when the candidate passes no case."""
    stages = tuple(
        stage.with_failed_candidate() if stage is test.main else stage for stage in test.stages
    )
    return _line(replace(test, stages=stages))[0] == "not_worse"


def _notices(test: _Test, result: Result, source: Source | Absent) -> tuple[Notice, ...]:
    """Give the notices that apply, in the order of the contract. They change no result."""
    locked = test.locked
    outcomes = [
        outcome
        for stage in test.evaluated
        for arm in ("baseline", "candidate")
        for outcome in stage.outcomes(arm)
    ]
    blocked = _blocked(test) if result == "inconclusive" else []
    after: tuple[tuple[Notice, bool], ...] = (
        ("weak_baseline", result == "not_worse" and _is_weak(test)),
        ("harm_not_reachable", locked.harm_margin is not ABSENT and not locked.decline_reachable()),
        ("failure_without_reason", source != "goppi" and "fail" in outcomes),
        ("order_not_kept", not test.order_kept),
    )
    depends: list[Notice] = ["depends_on_stopped_baseline"]
    return (
        *(depends if result == "better" and not test.met("strict") else ()),
        *blocked,
        *(notice for notice, applies in after if applies),
    )


def answer_question(
    locked: LockedValues,
    recorded: Sequence[StageRecord],
    *,
    mixed_order_kept: bool | None | Absent,
    source: Source | Absent,
) -> Answer:
    """Answer the locked question from the record of each planned stage.

    `mixed_order_kept` is null if this is not known.
    """
    _check_form(locked, recorded, source, mixed_order_kept)
    locked.check_values()
    ordered = _check_stages(locked, recorded, source)
    locked.check_cases()
    _check_slots(ordered)
    locked.check_decline()
    stages = tuple(_evidence(locked, plan, record) for plan, record in ordered)
    test = _Test(locked, stages, mixed_order_kept is True)
    screen = test.checked_screen()
    result, reason, stage = _line(test)
    shown = tuple(evidence.shown() for evidence in test.evaluated)
    return Answer(
        locked, result, reason, stage, screen, _notices(test, result, source),
        shown, test.failed_screen_claims,
    )


@dataclass(frozen=True, slots=True)
class HarmFinding:
    """What a harm margin of eosa alone gives for one result and reason."""

    finding: Literal["harm_established", "harm_with_blanks", "undetermined", "no_harm_found"]
    code: str | None
    conclusion: Literal["reject", "needs_human_review"]


HARM_FINDINGS: Final = frozenset({"harm_established", "harm_with_blanks"})
HARM_TABLE: Final[dict[tuple[Result, Reason], HarmFinding]] = {
    ("worse", "decline_confirmed"): HarmFinding(
        "harm_established", "HARM_PAIRED_DIFFERENCE_BELOW_MARGIN", "reject"
    ),
    ("inconclusive", "decline_with_blanks_counted"): HarmFinding(
        "harm_with_blanks", "HARM_WITH_BLANKS_BELOW_MARGIN", "reject"
    ),
    ("not_available", "missing_outcome_refused"): HarmFinding(
        "undetermined", "MISSING_OUTCOME_REFUSED", "reject"
    ),
    ("not_worse", "margin_met"): HarmFinding("no_harm_found", None, "needs_human_review"),
    ("inconclusive", "decline_with_stopped_baseline_as_pass"): HarmFinding(
        "undetermined", "STOPPED_BASELINE_CAN_HIDE_HARM", "needs_human_review"
    ),
    ("inconclusive", "margin_not_met"): HarmFinding(
        "undetermined", "MARGIN_NOT_MET", "needs_human_review"
    ),
    ("not_available", "independence_not_declared"): HarmFinding(
        "undetermined", "PRECONDITION_FAILED", "needs_human_review"
    ),
}


def harm_finding(answer: Answer) -> HarmFinding:
    """Give the finding for an answer whose locked values have a harm margin."""
    return HARM_TABLE[answer.result, answer.reason]


@dataclass(frozen=True, slots=True)
class JoinedHarmFinding:
    """The joined finding of a multiverse for the comparison of two versions."""

    finding: Literal["harm_established", "harm_with_blanks", "undetermined", "no_harm_found"]
    codes: tuple[str, ...]
    conclusion: Literal["reject", "needs_human_review"]


def join_harm_findings(choices: Sequence[HarmFinding]) -> JoinedHarmFinding:
    """Join the findings of a multiverse by conclusion, in the order of the contract."""
    if not choices:
        raise ValueError("a multiverse has at least one choice")
    findings = {choice.finding for choice in choices}
    conclusions = {choice.conclusion for choice in choices}
    every = tuple(dict.fromkeys(choice.code for choice in choices if choice.code is not None))
    if conclusions == {"reject"}:
        if len(findings) == 1:
            return JoinedHarmFinding(choices[0].finding, every, "reject")
        if findings <= HARM_FINDINGS:
            return JoinedHarmFinding("harm_with_blanks", every, "reject")
        return JoinedHarmFinding("undetermined", every, "reject")
    if len(findings) == 1 and len(conclusions) == 1:
        return JoinedHarmFinding(choices[0].finding, every, "needs_human_review")
    rejected = {
        choice.code
        for choice in choices
        if choice.conclusion == "reject" and choice.code is not None
    }
    codes = (*[code for code in every if code not in rejected], "MULTIVERSE_UNSTABLE")
    return JoinedHarmFinding("undetermined", codes, "needs_human_review")


type ConclusionReason = Literal["check_failed", "result_not_accepted", "required_condition_not_met"]
# The results for which a person must decide. Each other result is a refusal.
_FOR_A_PERSON: Final[tuple[tuple[Question, Result], ...]] = (
    ("improvement", "better"),
    ("non_regression", "not_worse"),
)


@dataclass(frozen=True, slots=True)
class Conclusion:
    """The conclusion for a sealed result of goppi. No conclusion approves a change."""

    conclusion: Literal["needs_human_review", "refused"]
    reason: ConclusionReason | None


def conclusion(
    question: Question,
    result: Result,
    *,
    other_claims_passed: Sequence[bool],
    eosa_check: EosaCheck | None,
) -> Conclusion:
    """Give the first line of the table that applies. The check is null if there is none.

    `other_claims_passed` has the mark of each evaluated stage. The two accepted results need
    the two stages, so a mark that is not there is not a mark that passed.
    """
    if eosa_check != "passed":
        return Conclusion("refused", "check_failed")
    if (question, result) not in _FOR_A_PERSON:
        return Conclusion("refused", "result_not_accepted")
    if tuple(other_claims_passed) != (True, True):
        return Conclusion("refused", "required_condition_not_met")
    return Conclusion("needs_human_review", None)
