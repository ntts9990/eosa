"""The locked values of a test with two versions, and the refusals before the calculation.

The rule is `docs/contract/COMPARISON_QUESTION_V1.md`, sections "Inputs" and "Refused before
the calculation". The checks have the order of that table, and the first code is reported.
No condition is left out because a value is absent or has another type.
`comparison_question` answers the locked question.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any, Final, Literal, NoReturn, cast

from eosa.instrument.evidence.outcome_classes import Question
from eosa.instrument.evidence.paired_case_decision import (
    MAX_CASES,
    PairedCaseCounts,
    paired_case_table,
)
from eosa.instrument.evidence.paired_decision import (
    ExactUpper,
    PairedUnit,
    decide_paired_difference,
)

MAX_MARGIN: Final = Decimal("0.2")
MAX_ERROR: Final = Decimal("0.05")
MIN_ERROR: Final = Decimal("0.000001")
# The largest improvement threshold of `non_regression`.
MAX_WORSE_THRESHOLD: Final = Decimal("0.05")
# The claims of the screen of `held_in` that are calculated from the outcomes.
TARGET_IMPROVEMENT: Final = "target_improvement"
DATA_COMPLETENESS: Final = "data_completeness"
STAGES: Final = ("held_in", "held_out")
# A reader gives this value for a field that the document does not have, if null has another
# meaning for that field. The checks of the form refuse it.
ABSENT: Final[Any] = object()
_DECIMAL_NAMES: Final = (
    "error_per_direction",
    "improvement_threshold",
    "margin",
    "harm_margin",
    "maximum_case_drop_rate",
)
_DECIMAL: Final = re.compile(r"(0|[1-9][0-9]*)(\.[0-9]{0,5}[1-9])?")

type Stage = Literal["held_in", "held_out"]
type Rule = Literal["cases", "groups"]
type LockNotice = Literal["not_worse_not_reachable"]
type RefusalCode = Literal[
    "OUTCOME_MEANING_REQUIRED",
    "OUTCOME_MEANING_MISMATCH",
    "COMPARISON_NEEDS_PASS_OUTCOMES",
    "HARM_MARGIN_WITH_QUESTION",
    "QUESTION_REQUIRED",
    "CONTROL_ARM_NOT_ALLOWED",
    "DECIMAL_TEXT",
    "ERROR_INVALID",
    "IMPROVEMENT_THRESHOLD_INVALID",
    "MARGIN_REQUIRED",
    "MARGIN_NOT_ALLOWED",
    "MARGIN_TOO_LARGE",
    "MISSING_OUTCOMES_INVALID",
    "MINIMUM_PAIRS_INVALID",
    "STAGES_REQUIRED",
    "STAGES_NOT_ALLOWED",
    "SCREEN_CLAIM_NOT_ALLOWED",
    "CASE_DROP_RATE_INVALID",
    "OUTCOMES_WITHOUT_EVALUATION",
    "RECORD_FORM_INVALID",
    "GROUP_REQUIRED",
    "CASE_NOT_PLANNED",
    "SLOT_RECORDED_TWICE",
    "ONE_RUN_FOR_TWO_ARMS",
    "DECLINE_NOT_REACHABLE",
    "SCREEN_DOES_NOT_AGREE",
]


class ComparisonRefusal(ValueError):
    """The contract refuses this input before the calculation. It is not a result."""

    def __init__(self, code: RefusalCode, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code: RefusalCode = code


def refuse(code: RefusalCode, message: str) -> NoReturn:
    raise ComparisonRefusal(code, message)


def require_form(condition: bool, message: str) -> None:
    """Refuse a record that breaks the rule for its form, if no other code names the field."""
    if not condition:
        refuse("RECORD_FORM_INVALID", message)


def known[T](value: T | None) -> T:
    """Give a value that the checks require for this question."""
    if value is None:
        refuse("RECORD_FORM_INVALID", "this question has no such value")
    return value


def check_outcome_meaning(
    one_means: object, violation_values: Sequence[object], input_meanings: Sequence[object]
) -> None:
    """Refuse a record or a policy that does not say what the recorded value 1 is.

    `violation_values` has the `violation_value` of the policy if the policy has this field.
    `input_meanings` has the `one_means` of each input that is read together with the policy.
    """
    if any(value not in ("pass", "bad_event") for value in (one_means, *input_meanings)):
        refuse("OUTCOME_MEANING_REQUIRED", "write `pass` or `bad_event` in `one_means`")
    if any(value != one_means for value in input_meanings):
        refuse("OUTCOME_MEANING_MISMATCH", "the policy and the input have different `one_means`")
    counted = 0 if one_means == "pass" else 1
    if any(type(value) is not int or value != counted for value in violation_values):
        refuse("OUTCOME_MEANING_MISMATCH", "`one_means` does not agree with `violation_value`")


def is_true_false_or_null(value: object) -> bool:
    return value is None or type(value) is bool


def _shortest(value: object) -> str:
    """Give the form to write for a value. If there is none, give an example."""
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        return "0.1"
    if not number.is_finite() or (number != 0 and not MIN_ERROR <= number <= 1):
        return "0.1"
    text = f"{abs(number).normalize():f}"
    return text if _DECIMAL.fullmatch(text) else "0.1"


def _check_decimal(name: str, value: object) -> None:
    if not isinstance(value, str) or _DECIMAL.fullmatch(value) is None:
        refuse("DECIMAL_TEXT", f'`{name}` is not in the shortest form. Write "{_shortest(value)}".')


@dataclass(frozen=True, slots=True)
class PlannedStage:
    """The planned cases of one stage. A test with one stage has no name for it.

    Each case has its name and the name of its group, or null for a single case.
    """

    cases: tuple[tuple[str, str | None], ...]
    name: Stage | None = None

    @property
    def units(self) -> tuple[tuple[str, ...], ...]:
        """The cases of each independent unit, in the order of the plan."""
        found: dict[tuple[bool, str], list[str]] = {}
        for case, group in self.cases:
            found.setdefault((group is None, case if group is None else group), []).append(case)
        return tuple(tuple(cases) for cases in found.values())

    @property
    def rule(self) -> Rule:
        """The calculation rule. Only the planned units choose it."""
        single = len(self.units) == len(self.cases)
        return "cases" if single and len(self.cases) <= MAX_CASES else "groups"


@dataclass(frozen=True, slots=True)
class LockedValues:
    """The values that are fixed before the first outcome is known.

    `question` is for a plan with a question. `harm_margin` is for a policy of eosa, which has
    no question. `stages` has one stage without a name, or `held_in` and `held_out`.
    `screen_requires` has the calculated claims that the plan requires for `held_in`. It is null
    for a test with one stage. A value that the document does not have is null too.

    Each new object has the checks of its values. `lock_notices` and `answer_question` make the
    other checks, because a record has conditions between them.
    """

    one_means: str | None
    question: str | None
    stages: tuple[PlannedStage, ...]
    error_per_direction: str | None
    missing_outcomes: str | None
    independence_declared: bool | None
    grouped: bool
    control_arm: bool
    # The meaning in each input that is read together with these values.
    input_meanings: tuple[str | None, ...]
    # The names of the fields that the reader does not know, also those inside a stage.
    unknown_fields: tuple[str, ...]
    # The calculation of the exact binomial limit. It is not a value of the plan.
    exact_upper: ExactUpper = field(compare=False, repr=False)
    improvement_threshold: str | None = None
    margin: str | None = None
    harm_margin: str | None = None
    minimum_pairs: int | None = None
    screen_requires: tuple[str, ...] | None = None
    maximum_case_drop_rate: str | None = None
    # The value of the document, if it has this field.
    violation_values: tuple[int | None, ...] = ()

    def __post_init__(self) -> None:
        is_policy = self.harm_margin is not None and self.question is None
        # Eosa always reads its policy together with an input.
        inputs = self.input_meanings or ((None,) if is_policy else ())
        check_outcome_meaning(self.one_means, self.violation_values, inputs)
        self._check_question()
        for name in _DECIMAL_NAMES:
            if getattr(self, name) is not None:
                _check_decimal(name, getattr(self, name))
        self._check_error_and_threshold()
        self._check_margins()
        if self.missing_outcomes not in ("count_against_candidate", "refuse"):
            refuse("MISSING_OUTCOMES_INVALID", "write `count_against_candidate` or `refuse`")
        self._check_minimum_pairs()

    def _check_question(self) -> None:
        has_question, has_harm = self.question is not None, self.harm_margin is not None
        if self.one_means == "bad_event" and (has_question or has_harm):
            refuse(
                "COMPARISON_NEEDS_PASS_OUTCOMES",
                "1 is a bad event, so a larger value is worse. Use a limit on the number of bad "
                "events: `violation_rate.max_violations`",
            )
        if has_harm and has_question:
            refuse("HARM_MARGIN_WITH_QUESTION", "use a question or a harm margin, not the two")
        if not has_harm and self.question not in ("improvement", "non_regression"):
            refuse("QUESTION_REQUIRED", "write `improvement` or `non_regression`")
        if self.control_arm and self.question == "non_regression":
            refuse("CONTROL_ARM_NOT_ALLOWED", "`non_regression` compares two arms only")

    def _check_error_and_threshold(self) -> None:
        error, threshold = self.error_per_direction, self.improvement_threshold
        smallest = MIN_ERROR if self.question == "improvement" else MAX_ERROR
        if error is None or not smallest <= Decimal(error) <= MAX_ERROR:
            refuse("ERROR_INVALID", f"write an error from {smallest} to {MAX_ERROR}")
        if self.question == "improvement" and (threshold is None or Decimal(threshold) >= 1):
            refuse("IMPROVEMENT_THRESHOLD_INVALID", "write a threshold from 0 to below 1")
        if self.question == "non_regression" and (
            threshold is None or Decimal(threshold) > MAX_WORSE_THRESHOLD
        ):
            refuse(
                "IMPROVEMENT_THRESHOLD_INVALID",
                f"write a threshold from 0 to {MAX_WORSE_THRESHOLD}",
            )

    def _check_margins(self) -> None:
        if self.question == "non_regression" and self.margin is None:
            refuse("MARGIN_REQUIRED", "`non_regression` needs a margin")
        if self.question == "improvement" and self.margin is not None:
            refuse("MARGIN_NOT_ALLOWED", "`improvement` has no margin")
        for name, text in (("margin", self.margin), ("harm_margin", self.harm_margin)):
            if text is not None and Decimal(text) > MAX_MARGIN:
                refuse("MARGIN_TOO_LARGE", f"`{name}` is above {MAX_MARGIN}")

    def _check_minimum_pairs(self) -> None:
        pairs = self.minimum_pairs
        if (pairs is None) if self.question == "improvement" else (pairs is not None):
            refuse("MINIMUM_PAIRS_INVALID", "`improvement` needs this value, and only it")
        if pairs is not None and (type(pairs) is not int or pairs < 1):
            refuse("MINIMUM_PAIRS_INVALID", "write an integer from 1")

    def check_claims(self) -> None:
        """Refuse a screen with a claim that is not calculated, or without its limit."""
        required = cast(object, () if self.screen_requires is None else self.screen_requires)
        allowed = (TARGET_IMPROVEMENT, DATA_COMPLETENESS) if self.question == "improvement" else ()
        if not isinstance(required, tuple) or any(
            name not in allowed for name in cast(tuple[object, ...], required)
        ):
            refuse(
                "SCREEN_CLAIM_NOT_ALLOWED",
                f"for this question, `screen_requires` is a list with only {list(allowed)}. Each "
                "other claim goes into `other_claims_passed`",
            )
        rate = self.maximum_case_drop_rate
        if self._limits_blanks() and (rate is None or Decimal(rate) >= 1):
            refuse("CASE_DROP_RATE_INVALID", "write `maximum_case_drop_rate` from 0 to below 1")

    def _limits_blanks(self) -> bool:
        return DATA_COMPLETENESS in (self.screen_requires or ())

    def check_form(self) -> None:
        """Refuse an absent value, a value without an effect, and a value of another type."""
        require_form(not self.unknown_fields, f"unknown fields: {', '.join(self.unknown_fields)}")
        require_form(
            self.harm_margin is None
            or (self.margin is None and self.improvement_threshold is None),
            "a harm margin has no other margin and no threshold",
        )
        require_form(
            self.maximum_case_drop_rate is None or self._limits_blanks(),
            f"`maximum_case_drop_rate` has an effect only with `{DATA_COMPLETENESS}`",
        )
        require_form(
            type(self.control_arm) is bool and type(self.grouped) is bool,
            "the plan does not say if it has a third arm, or if it has groups",
        )
        require_form(
            is_true_false_or_null(self.independence_declared),
            "`independence_declared` is not true, false or null",
        )
        names = tuple(stage.name for stage in self.stages)
        require_form(
            names in ((None,), STAGES), "the stages are not one stage, or `held_in` and `held_out`"
        )
        require_form(
            (self.screen_requires is None) == (names == (None,)),
            "a test with two stages has `screen_requires`, and a test with one stage does not",
        )
        for stage in self.stages:
            self._check_cases(stage)

    def _check_cases(self, stage: PlannedStage) -> None:
        cases = [case for case, _ in stage.cases]
        groups = [group for _, group in stage.cases if group is not None]
        require_form(
            all(type(name) is str for name in (*cases, *groups)),
            "the name of a planned case or of a group is not text",
        )
        require_form(
            bool(cases) and len(set(cases)) == len(cases),
            "a stage has no planned case, or one case two times",
        )
        require_form(self.grouped or not groups, "a case has a group, and the plan has no groups")

    def check_groups(self) -> None:
        """Refuse a plan with groups in which a case of any stage has no group."""
        if self.grouped and any(group is None for stage in self.stages for _, group in stage.cases):
            refuse("GROUP_REQUIRED", "the plan has groups, so write the group of each case")

    def check_decline(self) -> None:
        if self.question == "non_regression" and not self.decline_reachable():
            refuse("DECLINE_NOT_REACHABLE", "no result of the planned cases can be `worse`")

    @property
    def main_stage(self) -> PlannedStage:
        return self.stages[0 if self.question == "improvement" else -1]

    @property
    def d(self) -> str:
        """The threshold of "worse". A harm margin is `d` and also `m`."""
        return known(self.harm_margin or self.improvement_threshold)

    @property
    def minus_m(self) -> str:
        """The threshold of "not worse": the loss that the author accepts, as a difference."""
        margin = known(self.harm_margin or self.margin)
        return "0" if margin == "0" else f"-{margin}"

    @property
    def table(self) -> Question:
        """The result table, and the columns of the outcome table."""
        return "improvement" if self.question == "improvement" else "non_regression"

    def is_above(self, stage: PlannedStage, changes: Sequence[int], threshold: str) -> bool:
        """Tell if the calculation rule puts the net changes of the units above the threshold.

        A net change is the improved minus the worsened cases of a unit.
        """
        error = known(self.error_per_direction)
        if stage.rule == "cases":
            improved = sum(change > 0 for change in changes)
            worsened = sum(change < 0 for change in changes)
            table = paired_case_table(len(changes), threshold=threshold, error_per_direction=error)
            return table.state(PairedCaseCounts(len(changes), improved, worsened)) == "above"
        decision = decide_paired_difference(
            [
                PairedUnit(len(unit), change, change)
                for unit, change in zip(stage.units, changes, strict=True)
            ],
            independence_declared=True,
            threshold=float(threshold),
            error_per_direction=float(error),
            exact_upper=self.exact_upper,
        )
        return decision.state == "at_or_above"

    def decline_reachable(self) -> bool:
        """Tell if the planned units can give `worse` when each case gets worse."""
        stage = self.main_stage
        return self.is_above(stage, [len(unit) for unit in stage.units], self.d)

    def lock_notices(self) -> tuple[LockNotice, ...]:
        """Finish the checks of a lock and give its notices for the author.

        The planned units possibly cannot give `not_worse`, also when no case changes.
        """
        self.check_claims()
        self.check_form()
        self.check_groups()
        self.check_decline()
        if self.question != "non_regression":
            return ()
        same = [0] * len(self.main_stage.units)
        reachable = self.is_above(self.main_stage, same, self.minus_m)
        return () if reachable else ("not_worse_not_reachable",)
