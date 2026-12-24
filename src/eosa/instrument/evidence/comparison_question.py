"""Answer the locked question of a test with two versions.

The rule is `docs/contract/COMPARISON_QUESTION_V1.md`. This module has all of it except the
outcome table, which is in `outcome_classes`. The two calculation rules give each position
against a threshold. If a case needs a different answer, change the contract and its samples
first, and do not add an exception here.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, replace
from decimal import Decimal
from typing import Final, Literal, NoReturn

from eosa.instrument.evidence.outcome_classes import Arm, Question, SlotClass, slot_class
from eosa.instrument.evidence.paired_case_decision import (
    MAX_CASES,
    MAX_ERROR,
    PairedCaseCounts,
    paired_case_table,
)
from eosa.instrument.evidence.paired_decision import PairedUnit, decide_paired_difference

RULE: Final = "goppi_eosa.comparison_question.v1"
MAX_MARGIN: Final = Decimal("0.2")
NO_RECORD: Final = "no_record"
_DECIMAL: Final = re.compile(r"(0|[1-9][0-9]*)(\.[0-9]{0,5}[1-9])?")

type Stage = Literal["held_in", "held_out"]
# `strict_blanks_for` is `strict` with each blank as in `blanks_for`. Only a notice uses it.
type Reading = Literal["blanks_for", "blanks_against", "strict", "strict_blanks_for"]
type Result = Literal["better", "worse", "unchanged", "not_worse", "inconclusive", "not_available"]
type Reason = Literal[
    "independence_not_declared",
    "decline_confirmed",
    "missing_outcome_refused",
    "decline_with_blanks_counted",
    "decline_with_stopped_baseline_as_pass",
    "margin_met",
    "margin_not_met",
    "improvement_met",
    "stopped_baseline_without_mixed_order",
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
type LockNotice = Literal["not_worse_not_reachable"]
type Source = Literal["goppi", "external", "eosa"]
type EosaCheck = Literal["passed", "worsening_not_assessed", "failed"]
type RefusalCode = Literal[
    "OUTCOME_MEANING_REQUIRED",
    "OUTCOME_MEANING_MISMATCH",
    "COMPARISON_NEEDS_PASS_OUTCOMES",
    "QUESTION_REQUIRED",
    "HARM_MARGIN_WITH_QUESTION",
    "MARGIN_TOO_LARGE",
    "MARGIN_REQUIRED",
    "MARGIN_NOT_ALLOWED",
    "IMPROVEMENT_THRESHOLD_INVALID",
    "ERROR_INVALID",
    "MISSING_OUTCOMES_INVALID",
    "TOO_MANY_CASES",
    "DECLINE_NOT_REACHABLE",
    "CONTROL_ARM_NOT_ALLOWED",
    "OUTCOME_NOT_DECIDED",
    "ONE_RUN_FOR_TWO_ARMS",
    "DECIMAL_TEXT",
]
# The baseline outcome and the candidate outcome of one planned case that has a record.
type Pair = tuple[str, str]


class ComparisonInputError(ValueError):
    """The input does not define one comparison. The contract has no code for this input."""


class ComparisonRefusal(ComparisonInputError):
    """The contract refuses this input before the calculation. It is not a result."""

    def __init__(self, code: RefusalCode, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code: RefusalCode = code


def _refuse(code: RefusalCode, message: str) -> NoReturn:
    raise ComparisonRefusal(code, message)


def check_outcome_meaning(one_means: object, violation_value: object = None) -> None:
    """Refuse a record or a policy that does not say what the recorded value 1 is."""
    if one_means not in ("pass", "bad_event"):
        _refuse("OUTCOME_MEANING_REQUIRED", "write `pass` or `bad_event` in `one_means`")
    if violation_value is None:
        return
    if type(violation_value) is not int or violation_value not in (0, 1):
        raise ComparisonInputError("the violation value is not 0 or 1")
    if violation_value != (0 if one_means == "pass" else 1):
        _refuse("OUTCOME_MEANING_MISMATCH", "`one_means` does not agree with `violation_value`")


def _decimal(name: str, text: object) -> Decimal:
    """Read a decimal value in its only form: the shortest text, without a sign."""
    if not isinstance(text, str) or _DECIMAL.fullmatch(text) is None:
        _refuse("DECIMAL_TEXT", f'write `{name}` as the shortest text: "0.1", not "0.10" or 0.1')
    return Decimal(text)


@dataclass(frozen=True, slots=True)
class LockedValues:
    """The values that are fixed before the first outcome is known.

    `question` is for a plan with a question. `harm_margin` is for a policy of eosa, which has
    no question. `unit_sizes` has the planned cases of each independent unit: 1 for a single
    case. `stage` is for a test with two stages: each stage has its own object. The checks run
    again each time that a reader makes an object, and the first code is reported.
    """

    one_means: str | None
    question: str | None
    unit_sizes: tuple[int, ...]
    error_per_direction: str | None
    missing_outcomes: str | None
    independence_declared: bool | None
    improvement_threshold: str | None = None
    margin: str | None = None
    harm_margin: str | None = None
    violation_value: int | None = None
    control_arm: bool = False
    stage: Stage | None = None

    def __post_init__(self) -> None:
        check_outcome_meaning(self.one_means, self.violation_value)
        if self.one_means == "bad_event":
            _refuse(
                "COMPARISON_NEEDS_PASS_OUTCOMES",
                "1 is a bad event, so a larger value is worse. Use a limit on the number of bad "
                "events: `violation_rate.max_violations`",
            )
        self._check_question()
        self._check_values()
        self._check_units()
        if self.control_arm and self.question == "non_regression":
            _refuse("CONTROL_ARM_NOT_ALLOWED", "`non_regression` compares two arms only")

    def _check_question(self) -> None:
        if self.harm_margin is not None:
            if self.question is not None:
                _refuse("HARM_MARGIN_WITH_QUESTION", "use a question or a harm margin, not the two")
            if self.margin is not None or self.improvement_threshold is not None:
                raise ComparisonInputError("a harm margin has no other margin and no threshold")
        elif self.question not in ("improvement", "non_regression"):
            _refuse("QUESTION_REQUIRED", "write `improvement` or `non_regression`")

    def _check_values(self) -> None:
        for name, text in (("margin", self.margin), ("harm_margin", self.harm_margin)):
            if text is not None and _decimal(name, text) > MAX_MARGIN:
                _refuse("MARGIN_TOO_LARGE", f"`{name}` is above {MAX_MARGIN}")
        if self.question == "non_regression" and self.margin is None:
            _refuse("MARGIN_REQUIRED", "`non_regression` needs a margin")
        if self.question == "improvement" and self.margin is not None:
            _refuse("MARGIN_NOT_ALLOWED", "`improvement` has no margin")
        if self.d is None or _decimal("improvement_threshold", self.d) >= 1:
            _refuse("IMPROVEMENT_THRESHOLD_INVALID", "write a threshold from 0 to below 1")
        error = self.error_per_direction
        if error is None or not 0 < _decimal("error_per_direction", error) <= MAX_ERROR:
            _refuse("ERROR_INVALID", f"write an error above 0 and at most {MAX_ERROR}")
        if self.missing_outcomes not in ("count_against_candidate", "refuse"):
            _refuse("MISSING_OUTCOMES_INVALID", "write `count_against_candidate` or `refuse`")

    def _check_units(self) -> None:
        if not self.unit_sizes or any(
            type(size) is not int or size < 1 for size in self.unit_sizes
        ):
            raise ComparisonInputError("there is no planned case, or a group has no planned case")
        if self.single_cases and self.planned_cases > MAX_CASES:
            _refuse(
                "TOO_MANY_CASES",
                f"more than {MAX_CASES} single independent units. Use the rule for groups",
            )
        # The stage `held_out` gives the answer, so only it must be able to give `worse`.
        if (
            self.question == "non_regression"
            and self.stage != "held_in"
            and not self.decline_reachable()
        ):
            _refuse("DECLINE_NOT_REACHABLE", "no result of the planned cases can be `worse`")

    @property
    def single_cases(self) -> bool:
        return max(self.unit_sizes) == 1

    @property
    def planned_cases(self) -> int:
        return sum(self.unit_sizes)

    @property
    def d(self) -> str | None:
        """The threshold of "worse". A harm margin is `d` and also `m`."""
        return self.improvement_threshold if self.harm_margin is None else self.harm_margin

    @property
    def m(self) -> str | None:
        """The loss that the author accepts. The question `improvement` has none."""
        return self.margin if self.harm_margin is None else self.harm_margin

    @property
    def table(self) -> Question:
        """The result table, and the columns of the outcome table."""
        return "improvement" if self.question == "improvement" else "non_regression"

    def decline_reachable(self) -> bool:
        """Tell if the planned units can give `worse` when each case gets worse."""
        return _is_above(self, self.unit_sizes, _known(self.d))

    def notices(self) -> tuple[LockNotice, ...]:
        """Give the notices for the author at the lock.

        The planned units possibly cannot give `not_worse`, also when no case changes.
        """
        if self.question != "non_regression" or self.stage == "held_in":
            return ()
        same = [0] * len(self.unit_sizes)
        return () if _is_above(self, same, _minus(self.m)) else ("not_worse_not_reachable",)


# The class, the arm, and the value in each reading, in the order of `_READING_NAMES`.
# True is a pass.
_READING_NAMES: Final[tuple[Reading, ...]] = (
    "blanks_for",
    "blanks_against",
    "strict",
    "strict_blanks_for",
)
_READING_ROWS: Final[tuple[tuple[SlotClass, Arm, tuple[bool, bool, bool, bool]], ...]] = (
    ("pass", "baseline", (True, True, True, True)),
    ("pass", "candidate", (True, True, True, True)),
    ("fail", "baseline", (False, False, False, False)),
    ("fail", "candidate", (False, False, False, False)),
    ("stopped", "baseline", (False, False, True, True)),
    ("blank", "candidate", (True, False, False, True)),
    ("blank", "baseline", (False, True, True, False)),
)
_READINGS: Final[dict[tuple[SlotClass, Arm], dict[Reading, bool]]] = {
    (kind, arm): dict(zip(_READING_NAMES, values, strict=True))
    for kind, arm, values in _READING_ROWS
}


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
class Answer:
    """The answer to the locked question. It approves no change.

    `locked` has the question, the thresholds, the planned units, and the stage.
    """

    locked: LockedValues
    result: Result
    reason: Reason
    notices: tuple[Notice, ...]
    readings: dict[Reading, ReadingCounts]
    baseline: ArmSlots
    candidate: ArmSlots


def _known(text: str | None) -> str:
    if text is None:
        raise ComparisonInputError("this question has no such value")
    return text


def _minus(text: str | None) -> str:
    return "0" if _known(text) == "0" else f"-{text}"


def _no_single_case_limit(events: int, trials: int, *, confidence: float) -> float:
    raise ComparisonInputError(f"groups need no binomial limit: {events}, {trials}, {confidence}")


def _is_above(locked: LockedValues, changes: Sequence[int], threshold: str) -> bool:
    """Tell if the calculation rule puts the net changes of the units above the threshold.

    The planned units choose the rule. A net change is improved minus worsened cases.
    """
    if locked.single_cases:
        improved = sum(change > 0 for change in changes)
        worsened = sum(change < 0 for change in changes)
        table = paired_case_table(
            len(changes),
            threshold=threshold,
            error_per_direction=_known(locked.error_per_direction),
        )
        return table.state(PairedCaseCounts(len(changes), improved, worsened)) == "above"
    decision = decide_paired_difference(
        [
            PairedUnit(size, change, change)
            for size, change in zip(locked.unit_sizes, changes, strict=True)
        ],
        independence_declared=True,
        threshold=float(threshold),
        error_per_direction=float(_known(locked.error_per_direction)),
        exact_upper=_no_single_case_limit,
    )
    return decision.state == "at_or_above"


@dataclass(frozen=True, slots=True)
class _Values:
    """One reading: the values of the two slots of each planned case of each unit."""

    locked: LockedValues
    units: tuple[tuple[tuple[bool, bool], ...], ...]

    def counts(self) -> ReadingCounts:
        cases = [case for unit in self.units for case in unit]
        return ReadingCounts(cases.count((False, True)), cases.count((True, False)))

    def _changes(self) -> list[int]:
        return [sum(after - before for before, after in unit) for unit in self.units]

    def exceeds(self, threshold: str) -> bool:
        """Ask if the candidate is better than the baseline by more than the threshold."""
        return _is_above(self.locked, self._changes(), threshold)

    def declines(self) -> bool:
        """Ask the same at `d` with the two arms exchanged."""
        return _is_above(
            self.locked, [-change for change in self._changes()], _known(self.locked.d)
        )


@dataclass(frozen=True, slots=True)
class _Slots:
    """The recorded outcome of each planned slot. A case with no record has two blanks."""

    locked: LockedValues
    units: tuple[tuple[Pair, ...], ...]

    def class_of(self, outcome: str, arm: Arm) -> SlotClass:
        return slot_class(outcome, self.locked.table, arm)

    def of(self, arm: Arm) -> list[str]:
        place = 0 if arm == "baseline" else 1
        return [pair[place] for unit in self.units for pair in unit]

    def read(self, reading: Reading) -> _Values:
        def value(outcome: str, arm: Arm) -> bool:
            return _READINGS[self.class_of(outcome, arm), arm][reading]

        return _Values(
            self.locked,
            tuple(
                tuple((value(old, "baseline"), value(new, "candidate")) for old, new in unit)
                for unit in self.units
            ),
        )

    def without_answer(self, arm: Arm) -> ArmSlots:
        stopped: Counter[str] = Counter()
        blanks: Counter[str] = Counter()
        for outcome in self.of(arm):
            if self.class_of(outcome, arm) == "blank":
                blanks[outcome] += 1
            elif outcome not in ("pass", "fail"):
                stopped[outcome] += 1
        return ArmSlots(dict(sorted(stopped.items())), dict(sorted(blanks.items())))


def _planned_slots(locked: LockedValues, recorded: Sequence[Sequence[Pair]]) -> _Slots:
    if len(recorded) != len(locked.unit_sizes):
        raise ComparisonInputError("the outcomes do not describe the planned units")
    units: list[tuple[Pair, ...]] = []
    for size, pairs in zip(locked.unit_sizes, recorded, strict=True):
        if len(pairs) > size:
            raise ComparisonInputError("there are more outcomes than planned cases")
        units.append((*pairs, *[(NO_RECORD, NO_RECORD)] * (size - len(pairs))))
    slots = _Slots(locked, tuple(units))
    arms: tuple[Arm, Arm] = ("baseline", "candidate")
    for arm in arms:
        for outcome in slots.of(arm):
            if type(outcome) is not str:
                raise ComparisonInputError("an outcome is not text")
            if slots.class_of(outcome, arm) == "refused":
                _refuse("OUTCOME_NOT_DECIDED", f"the contract has no class for `{outcome}`")
    return slots


type _Line = tuple[Result, Reason]


def _lines_4_to_7(against: _Values, strict: _Values) -> _Line:
    """The end of the table for `non_regression`. Three notices ask it with other readings."""
    if against.declines():
        return "inconclusive", "decline_with_blanks_counted"
    if strict.declines():
        return "inconclusive", "decline_with_stopped_baseline_as_pass"
    if strict.exceeds(_minus(against.locked.m)):
        return "not_worse", "margin_met"
    return "inconclusive", "margin_not_met"


def _improvement_lines(against: _Values, strict: _Values, order_kept: bool) -> _Line:
    """The end of the table for `improvement`, from line 4."""
    d = _known(against.locked.d)
    if strict.exceeds(d):
        return "better", "improvement_met"
    if against.exceeds(d):
        if order_kept:
            return "better", "improvement_met"
        return "not_available", "stopped_baseline_without_mixed_order"
    if against.declines():
        return "unchanged", "decline_with_blanks_counted"
    return "unchanged", "improvement_not_met"


def _blocked(slots: _Slots, against: _Values) -> Notice | None:
    """Tell what prevents `not_worse`: the first replacement that gives it."""
    helped, filled = slots.read("blanks_for"), slots.read("strict_blanks_for")
    replaced: tuple[tuple[Notice, _Values, _Values], ...] = (
        ("blocked_by_stopped_baseline", against, against),
        ("blocked_by_blanks", helped, filled),
        ("blocked_by_stopped_baseline_and_blanks", helped, helped),
    )
    for notice, new_against, new_strict in replaced:
        if _lines_4_to_7(new_against, new_strict)[0] == "not_worse":
            return notice
    return None


def answer_question(
    locked: LockedValues,
    recorded: Sequence[Sequence[Pair]],
    *,
    mixed_order_kept: bool | None,
    source: Source,
    cases_with_one_run_for_two_arms: int = 0,
) -> Answer:
    """Answer the locked question from the outcome of each slot.

    `recorded` has one entry for each planned unit: the outcomes of its cases that have a
    record. `mixed_order_kept` is null if this is not known.
    """
    slots = _planned_slots(locked, recorded)
    if cases_with_one_run_for_two_arms:
        _refuse("ONE_RUN_FOR_TWO_ARMS", "the two slots of a case name the same run")
    if source not in ("goppi", "external", "eosa"):
        raise ComparisonInputError("the source of the outcomes is unknown")
    order_kept = mixed_order_kept is True
    helped, against, strict = map(slots.read, ("blanks_for", "blanks_against", "strict"))
    baseline, candidate = slots.without_answer("baseline"), slots.without_answer("candidate")
    result: Result
    reason: Reason
    # Lines 1 to 3 are the same in the two tables.
    if locked.independence_declared is not True:
        result, reason = "not_available", "independence_not_declared"
    elif helped.declines():
        result, reason = "worse", "decline_confirmed"
    elif locked.missing_outcomes == "refuse" and (baseline.blanks or candidate.blanks):
        result, reason = "not_available", "missing_outcome_refused"
    elif locked.table == "improvement":
        result, reason = _improvement_lines(against, strict, order_kept)
    else:
        result, reason = _lines_4_to_7(against, strict)

    old = slots.of("baseline")
    blocked = _blocked(slots, against) if result == "inconclusive" else None
    applies: tuple[tuple[Notice | None, bool], ...] = (
        (
            "depends_on_stopped_baseline",
            result == "better" and not strict.exceeds(_known(locked.d)),
        ),
        (blocked, blocked is not None),
        (
            "weak_baseline",
            result == "not_worse"
            and old.count("pass") <= Decimal(_known(locked.m)) * locked.planned_cases,
        ),
        ("harm_not_reachable", locked.harm_margin is not None and not locked.decline_reachable()),
        (
            "failure_without_reason",
            source != "goppi" and "fail" in (*old, *slots.of("candidate")),
        ),
        ("order_not_kept", not order_kept),
    )
    return Answer(
        locked,
        result,
        reason,
        tuple(notice for notice, applied in applies if applied and notice),
        {
            "blanks_for": helped.counts(),
            "blanks_against": against.counts(),
            "strict": strict.counts(),
        },
        baseline,
        candidate,
    )


def non_regression_from_stages(held_in: Answer, held_out: Answer) -> Answer:
    """Answer `non_regression` for a test with two stages. The answer names its stage.

    The stage `held_out` gives the answer, but `held_in` gives it in two conditions: its
    decline is confirmed, or it has a blank and the plan refuses missing outcomes.
    """
    first, last = held_in.locked, held_out.locked
    if (first.stage, last.stage, last.question) != ("held_in", "held_out", "non_regression"):
        raise ComparisonInputError("the answers are not the two stages of `non_regression`")
    if replace(first, stage=last.stage, unit_sizes=last.unit_sizes) != last:
        raise ComparisonInputError("the two stages have different locked values")
    if held_in.result == "worse" or held_in.reason == "missing_outcome_refused":
        return held_in
    return held_out


@dataclass(frozen=True, slots=True)
class HarmFinding:
    """What a harm margin of eosa alone gives for one result and reason."""

    finding: Literal["harm_established", "harm_with_blanks", "undetermined", "no_harm_found"]
    code: str | None
    conclusion: Literal["reject", "needs_human_review"]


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


# The combinations for which a person must decide. Each other combination is a refusal.
_FOR_A_PERSON: Final[frozenset[tuple[Question, Result, EosaCheck]]] = frozenset(
    {
        ("improvement", "better", "passed"),
        ("improvement", "better", "worsening_not_assessed"),
        ("non_regression", "not_worse", "passed"),
    }
)


def conclusion(
    question: Question, result: Result, *, required_conditions_met: bool, eosa_check: EosaCheck
) -> Literal["needs_human_review", "refused"]:
    """Give the conclusion for a sealed result of goppi. No conclusion approves a change."""
    if required_conditions_met is True and (question, result, eosa_check) in _FOR_A_PERSON:
        return "needs_human_review"
    return "refused"
