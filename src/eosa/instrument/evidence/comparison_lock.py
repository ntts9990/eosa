"""The locked values of a test with two versions, and the refusals before the calculation.

The rule is `docs/contract/COMPARISON_QUESTION_V1.md`, sections "Inputs" and "Refused before
the calculation". The form comes first: each new object refuses a value of another type, a
value that is absent, and a value without an effect, if the table has no line for it. Then
`check_lock` and `answer_question` use the table in its order, and report the first code that
applies. A value that the document does not have is `ABSENT`, and never null.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from decimal import Decimal, InvalidOperation
from enum import Enum
from types import MappingProxyType
from typing import Final, Literal, NoReturn, cast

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
_CALCULATED_CLAIMS: Final = (TARGET_IMPROVEMENT, DATA_COMPLETENESS)
# Why a plan cannot require a claim. It can require only the two calculated ones, and only for
# `held_in` of `improvement`.
_NOT_MEASURED: Final = "no run of goppi measures it yet"
_CLAIM_REASONS: Final = {
    TARGET_IMPROVEMENT: "only `improvement` looks for an improvement, and only in `held_in`",
    DATA_COMPLETENESS: "here `missing_outcomes` already says what a blank does",
    "non_regression": "the question asks it, so it is not a claim of a stage",
    "confirmation_readiness": f"{_NOT_MEASURED}, because confirmation is disabled",
    "evaluation_reliability": _NOT_MEASURED,
    "catastrophe_absence": f"{_NOT_MEASURED}. A critical failure counts without this claim",
    "selection_validity": _NOT_MEASURED,
}
STAGES: Final = ("held_in", "held_out")
# A plan of goppi can have this stage too. The comparison does not read it.
_NOT_READ: Final = "same_batch"
LARGEST_NUMBER: Final = 2**53 - 1
_DECIMAL_NAMES: Final = (
    "error_per_direction",
    "improvement_threshold",
    "margin",
    "harm_margin",
    "maximum_case_drop_rate",
)
_DECIMAL: Final = re.compile(r"(0|[1-9][0-9]*)(\.[0-9]{0,5}[1-9])?")
_NUMBER_FOR_HINT: Final = re.compile(
    r"[+-]?(?:[0-9]+(?:[.][0-9]*)?|[.][0-9]+)(?:[eE][+-]?[0-9]+|%)?"
)


class Absent(Enum):
    """The value of a field that the document does not have. It is not null."""

    ABSENT = "absent"


ABSENT: Final = Absent.ABSENT

type Stage = Literal["held_in", "held_out"]
type Rule = Literal["cases", "groups"]
type LockNotice = Literal["not_worse_not_reachable"]
type RefusalCode = Literal[
    "RECORD_FORM_INVALID",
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
    "REQUIRED_CLAIM_NOT_ALLOWED",
    "CASE_DROP_RATE_INVALID",
    "OUTCOMES_WITHOUT_EVALUATION",
    "GROUP_REQUIRED",
    "CASE_IN_TWO_STAGES",
    "CASE_NOT_PLANNED",
    "SLOT_RECORDED_TWICE",
    "ONE_RUN_FOR_TWO_ARMS",
    "DECLINE_NOT_REACHABLE",
    "SCREEN_DOES_NOT_AGREE",
]


type _Row = tuple[object, ...]
# The claims that a plan requires in each of its stages.
type RequiredClaims = Mapping[Stage, Sequence[str]]
_NO_CLAIMS: Final[RequiredClaims] = MappingProxyType({})


class ComparisonRefusal(ValueError):
    """The contract refuses this input before the calculation. It is not a result."""

    def __init__(
        self, code: RefusalCode, message: str, *, public_message: str | None = None
    ) -> None:
        super().__init__(f"{code}: {message}")
        self.code: RefusalCode = code
        self.public_message = public_message


def refuse(code: RefusalCode, message: str, *, public_message: str | None = None) -> NoReturn:
    raise ComparisonRefusal(code, message, public_message=public_message)


def require_form(condition: bool, message: str) -> None:
    """Refuse a record that breaks the rule for its form."""
    if not condition:
        refuse("RECORD_FORM_INVALID", message)


def known[T](value: T | Absent) -> T:
    """Give a value that the checks require for this question."""
    if value is ABSENT:
        refuse("RECORD_FORM_INVALID", "this question has no such value")
    return value


def is_number(value: object) -> bool:
    """Tell if a value is a number. `1.0` and `1` are the same number, and true is not one.

    Each program reads a number up to `LARGEST_NUMBER` in the same way, and not a larger one.
    """
    return (
        isinstance(value, int | float)
        and not isinstance(value, bool)
        and -LARGEST_NUMBER <= value <= LARGEST_NUMBER
    )


def is_text_or_absent(value: object) -> bool:
    return value is ABSENT or type(value) is str


def has_exact_stages(stages: Sequence[PlannedStage]) -> bool:
    """Tell if the stages are `held_in` and `held_out`, in any order and without repeats."""
    names = tuple(stage.name for stage in stages)
    return len(names) == len(STAGES) and set(names) == set(STAGES)


def is_flag(value: object, *, null: bool = False) -> bool:
    """Tell if a value is true or false. Only some fields can be null."""
    return type(value) is bool or (null and value is None)


def _permitted_claims(question: str | Absent, stage: Stage) -> tuple[str, ...]:
    """Give the claims that a plan can require for a stage. A run measures only these."""
    return _CALCULATED_CLAIMS if question == "improvement" and stage == "held_in" else ()


def _check_claims(
    code: RefusalCode, question: str | Absent, stage: Stage, claims: Sequence[str]
) -> None:
    permitted = _permitted_claims(question, stage)
    for claim in claims:
        if claim not in permitted:
            reason = _CLAIM_REASONS.get(claim, "no program knows this name")
            names = " and ".join(f"`{name}`" for name in permitted) or "no claim"
            details = (
                f"from the claims of `{stage}`: {reason}. "
                f"This question permits {names} for this stage"
            )
            label = f"`{claim}`"
            public_label = label if claim in _CLAIM_REASONS else "the unrecognized claim"
            guidance = f"remove {public_label} {details}."
            if claim == DATA_COMPLETENESS and stage == "held_in":
                guidance += " Also remove `maximum_case_drop_rate` if present."
            refuse(
                code,
                f"remove {label} {details}",
                public_message=guidance,
            )


def check_outcome_meaning(
    one_means: str | Absent, violation_value: float | Absent, input_meanings: Sequence[str | Absent]
) -> None:
    """Refuse a record or a policy that does not say what the recorded value 1 is.

    `input_meanings` has the `one_means` of each input that is read together with the policy.
    """
    require_form(
        all(is_text_or_absent(value) for value in (one_means, *input_meanings))
        and (violation_value is ABSENT or is_number(violation_value)),
        "`one_means` is not text, or `violation_value` is not a number",
    )
    if any(value not in ("pass", "bad_event") for value in (one_means, *input_meanings)):
        refuse("OUTCOME_MEANING_REQUIRED", "write `pass` or `bad_event` in `one_means`")
    if any(value != one_means for value in input_meanings):
        refuse("OUTCOME_MEANING_MISMATCH", "the policy and the input have different `one_means`")
    if violation_value not in (ABSENT, 0 if one_means == "pass" else 1):
        refuse("OUTCOME_MEANING_MISMATCH", "`one_means` does not agree with `violation_value`")


def _are_names(values: _Row) -> bool:
    return all(type(value) is str for value in values) and len(set(values)) == len(values)


def _shortest(value: object, *, exact: bool) -> str | None:
    """Keep the policy JSON spelling. Public corrections must preserve the exact value."""
    if exact and type(value) not in (str, float, int):
        return None
    raw = str(value)
    if exact:
        if not _NUMBER_FOR_HINT.fullmatch(raw):
            return None
        if raw.endswith("%"):
            raw = raw[:-1] + "e-2"
    try:
        number = Decimal(raw)
    except InvalidOperation:
        return None
    if not number.is_finite() or (number != 0 and not MIN_ERROR <= number <= 1):
        return None
    text = f"{abs(number).normalize():f}"
    if exact and Decimal(text) != number:
        return None
    return text if _DECIMAL.fullmatch(text) else None


def _valid_decimal(name: str, question: object, text: str) -> bool:
    """Check a shortest decimal against the same limits for admission and guidance."""
    number = Decimal(text)
    if name == "error_per_direction":
        smallest = MIN_ERROR if question == "improvement" else MAX_ERROR
        return smallest <= number <= MAX_ERROR
    if name == "improvement_threshold" and question == "non_regression":
        return number <= MAX_WORSE_THRESHOLD
    if name in ("margin", "harm_margin"):
        return number <= MAX_MARGIN
    return number < 1


def _decimal_condition(name: str, question: object, claims: object) -> str | None:
    """Check where the field applies, even when its type fails before the lock is built."""
    if name == "harm_margin" and question is not ABSENT:
        return "For a comparison with a question, remove `harm_margin`."
    if question is ABSENT and name in ("margin", "improvement_threshold"):
        return f"For a harm margin policy, remove `{name}`."
    if name == "margin" and question == "improvement":
        return "For `improvement`, remove `margin`."
    complete = isinstance(claims, (tuple, list)) and DATA_COMPLETENESS in claims
    if complete and question != "improvement":
        return (
            "Only `improvement` permits `data_completeness`. Otherwise remove "
            "`maximum_case_drop_rate` and `data_completeness`."
        )
    if name == "maximum_case_drop_rate" and not complete:
        return "Without `data_completeness`, remove `maximum_case_drop_rate`."
    return None


def _decimal_guidance(name: str, question: object, value: object, claims: object) -> str:
    if condition := _decimal_condition(name, question, claims):
        return condition
    text = _shortest(value, exact=True)
    if text is not None and _valid_decimal(name, question, text):
        return f'Write "{text}".'
    return 'Check the locked value and use quoted decimal text, for example "0.05".'


def _refuse_decimal(name: str, question: object, value: object, claims: object) -> NoReturn:
    if type(value) is str:
        code: RefusalCode = "DECIMAL_TEXT"
        problem = f"`{name}` is not in the shortest form."
    else:
        code = "RECORD_FORM_INVALID"
        problem = f"`{name}` is not text."
    guidance = f"{problem} {_decimal_guidance(name, question, value, claims)}"
    message = guidance
    if name == "harm_margin":
        # statistics-ledger serializes this policy diagnostic in evidence_error.v4.
        form = _shortest(value, exact=False) or "0.1"
        message = f'{problem} Write "{form}".'
    refuse(code, message, public_message=guidance)


def _check_rate_claim(claims: Sequence[object]) -> None:
    if DATA_COMPLETENESS not in claims:
        message = f"`maximum_case_drop_rate` has an effect only with `{DATA_COMPLETENESS}`"
        refuse(
            "RECORD_FORM_INVALID", message,
            public_message=message + ". Without that claim, remove `maximum_case_drop_rate`.",
        )


def refuse_comparison_form(comparison: object) -> NoReturn:
    """Explain decimal fields rejected by the exchange schema before the lock is built."""
    if isinstance(comparison, dict):
        values = cast(dict[str, object], comparison)
        if "harm_margin" in values:
            refuse(
                "RECORD_FORM_INVALID", "a record has no harm margin",
                public_message="For a comparison record, remove `harm_margin`.",
            )
        raw_claims = values.get("screen_requires")
        claims = cast(list[object], raw_claims) if isinstance(raw_claims, list) else None
        if "maximum_case_drop_rate" in values and claims is not None:
            _check_rate_claim(claims)
        for name in _DECIMAL_NAMES:
            if name in values and type(values[name]) is not str:
                _refuse_decimal(name, values.get("question"), values[name], claims)
    refuse("RECORD_FORM_INVALID", "the block `comparison` has another form")


@dataclass(frozen=True, slots=True)
class PlannedStage:
    """The planned cases of one stage. A test with one stage has no name for it.

    Each case has its name and the name of its group, or null for a single case.
    """

    cases: tuple[tuple[str | Absent, str | None], ...]
    name: Stage | None = None

    @property
    def units(self) -> tuple[tuple[str, ...], ...]:
        """The cases of each independent unit, in the order of the plan."""
        found: dict[str, list[str]] = {}
        for case, group in self.cases:
            name = known(case)
            found.setdefault(name if group is None else group, []).append(name)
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
    `screen_requires` has the calculated claims that the plan requires for `held_in`.

    Each new object checks the form of its values. The table comes later, because the form of
    the full record comes before it.
    """

    one_means: str | Absent
    question: str | Absent
    stages: tuple[PlannedStage, ...]
    error_per_direction: str | Absent
    missing_outcomes: str | Absent
    independence_declared: bool | None | Absent
    grouped: bool | Absent
    control_arm: bool | Absent
    # The meaning in each input that is read together with these values.
    input_meanings: tuple[str | Absent, ...]
    # The names of the fields that the reader does not know, also those inside a stage.
    unknown_fields: tuple[str, ...]
    # The calculation of the exact binomial limit. It is not a value of the plan.
    exact_upper: ExactUpper = field(compare=False, repr=False)
    improvement_threshold: str | Absent = ABSENT
    margin: str | Absent = ABSENT
    harm_margin: str | Absent = ABSENT
    minimum_pairs: float | Absent = ABSENT
    screen_requires: tuple[str, ...] | Absent = ABSENT
    maximum_case_drop_rate: str | Absent = ABSENT
    violation_value: float | Absent = ABSENT

    def __post_init__(self) -> None:
        require_form(not self.unknown_fields, f"unknown fields: {', '.join(self.unknown_fields)}")
        self._check_types()
        if self.is_policy and (
            self.margin is not ABSENT or self.improvement_threshold is not ABSENT
        ):
            refuse(
                "RECORD_FORM_INVALID", "a harm margin has no other margin and no threshold",
                public_message="With `harm_margin`, remove `margin` and `improvement_threshold`.",
            )
        for stage in self.stages:
            # Another stage has its own code in the table, so nobody looks at its cases.
            if stage.name is None or stage.name in STAGES:
                self._check_case_types(stage)

    def check_case_form(self, *, goppi: bool) -> None:
        """Condition 4 for planned cases: absent name, empty stage, duplicate case, or group."""
        for stage in self.stages:
            if stage.name is not None and stage.name not in STAGES:
                continue
            if stage.name is None and goppi:
                # A goppi plan or record without `stages` has its own code (`STAGES_REQUIRED`),
                # so Condition 4 does not look at its top-level cases.
                continue
            cases = tuple(case for case, _ in stage.cases)
            groups = tuple(group for _, group in stage.cases if group is not None)
            require_form(
                bool(cases) and _are_names(cases),
                "a stage has no planned case, or its cases do not have different names",
            )
            require_form(
                self.grouped is True or not groups,
                "a case has a group and the plan has no groups",
            )

    def check_rate_form(self) -> None:
        """Refuse a rate without its claim. At the lock, this needs the claims of the plan."""
        if self.maximum_case_drop_rate is not ABSENT:
            _check_rate_claim(self.claims)

    def _check_types(self) -> None:
        texts = (self.one_means, self.question, self.missing_outcomes, *self.input_meanings)
        require_form(
            all(is_text_or_absent(value) for value in texts),
            "`one_means`, `question` or `missing_outcomes` is not text",
        )
        for name in _DECIMAL_NAMES:
            value = getattr(self, name)
            if not is_text_or_absent(value):
                _refuse_decimal(name, self.question, value, self.screen_requires)
        for value in (self.minimum_pairs, self.violation_value):
            require_form(
                value is ABSENT or is_number(value),
                "`minimum_pairs` or `violation_value` is not a number",
            )
        require_form(
            is_flag(self.control_arm)
            and is_flag(self.grouped)
            and is_flag(self.independence_declared, null=True),
            "the mark of a third arm, of the groups or of the independence is not true or false",
        )
        claims = cast(object, self.screen_requires)
        require_form(
            claims is ABSENT or (isinstance(claims, tuple) and _are_names(cast(_Row, claims))),
            "`screen_requires` is not a list of different names",
        )

    def _check_case_types(self, stage: PlannedStage) -> None:
        """Conditions 1 to 3 for planned cases: types and null."""
        cases = tuple(case for case, _ in stage.cases)
        groups = tuple(group for _, group in stage.cases if group is not None)
        require_form(
            all(is_text_or_absent(name) for name in cases)
            and all(type(name) is str for name in groups),
            "the name of a case or of a group is not text",
        )

    @property
    def is_policy(self) -> bool:
        """Tell if this is a policy of eosa with a harm margin and without a question."""
        return self.harm_margin is not ABSENT and self.question is ABSENT

    @property
    def claims(self) -> tuple[str, ...]:
        return () if self.screen_requires is ABSENT else self.screen_requires

    def check_values(self) -> None:
        """Use the first part of the table: the values that need no stage and no record."""
        # Eosa always reads its policy together with an input.
        inputs = self.input_meanings or ((ABSENT,) if self.is_policy else ())
        check_outcome_meaning(self.one_means, self.violation_value, inputs)
        self._check_question()
        for name in _DECIMAL_NAMES:
            value = getattr(self, name)
            if value is not ABSENT and _DECIMAL.fullmatch(value) is None:
                _refuse_decimal(name, self.question, value, self.screen_requires)
        self._check_error_and_threshold()
        self._check_margins()
        if self.missing_outcomes not in ("count_against_candidate", "refuse"):
            refuse("MISSING_OUTCOMES_INVALID", "write `count_against_candidate` or `refuse`")
        self._check_minimum_pairs()

    def _check_question(self) -> None:
        has_question = self.question is not ABSENT
        has_harm = self.harm_margin is not ABSENT
        if self.one_means == "bad_event" and (has_question or has_harm):
            message = (
                "1 is a bad event, so a larger value is worse. Use a limit on the number of bad "
                "events: `violation_rate.max_violations`"
            )
            refuse(
                "COMPARISON_NEEDS_PASS_OUTCOMES",
                message,
                public_message=message + ". Supply a comparison where 1 means pass.",
            )
        if has_harm and has_question:
            refuse(
                "HARM_MARGIN_WITH_QUESTION", "use a question or a harm margin, not the two",
                public_message=_decimal_condition("harm_margin", self.question, self.claims),
            )
        if not has_harm and self.question not in ("improvement", "non_regression"):
            refuse("QUESTION_REQUIRED", "write `improvement` or `non_regression`")
        if self.control_arm and self.question == "non_regression":
            refuse("CONTROL_ARM_NOT_ALLOWED", "`non_regression` compares two arms only")

    def _check_error_and_threshold(self) -> None:
        error, threshold = self.error_per_direction, self.improvement_threshold
        if error is ABSENT or not _valid_decimal("error_per_direction", self.question, error):
            smallest = MIN_ERROR if self.question == "improvement" else MAX_ERROR
            refuse("ERROR_INVALID", f"write an error from {smallest} to {MAX_ERROR}")
        if self.question is ABSENT or (
            threshold is not ABSENT
            and _valid_decimal("improvement_threshold", self.question, threshold)
        ):
            return
        if self.question == "improvement":
            refuse("IMPROVEMENT_THRESHOLD_INVALID", "write a threshold from 0 to below 1")
        if self.question == "non_regression":
            refuse(
                "IMPROVEMENT_THRESHOLD_INVALID",
                f"write a threshold from 0 to {MAX_WORSE_THRESHOLD}",
            )

    def _check_margins(self) -> None:
        if self.question == "non_regression" and self.margin is ABSENT:
            refuse("MARGIN_REQUIRED", "`non_regression` needs a margin")
        if self.question == "improvement" and self.margin is not ABSENT:
            refuse(
                "MARGIN_NOT_ALLOWED", "`improvement` has no margin",
                public_message=_decimal_condition("margin", self.question, self.claims),
            )
        for name, text in (("margin", self.margin), ("harm_margin", self.harm_margin)):
            if text is not ABSENT and not _valid_decimal(name, self.question, text):
                refuse("MARGIN_TOO_LARGE", f"`{name}` is above {MAX_MARGIN}")

    def _check_minimum_pairs(self) -> None:
        pairs = self.minimum_pairs
        if self.question != "improvement":
            if pairs is not ABSENT:
                refuse("MINIMUM_PAIRS_INVALID", "only `improvement` has this value")
        elif pairs is ABSENT or pairs < 1 or not float(pairs).is_integer():
            refuse("MINIMUM_PAIRS_INVALID", "write an integer from 1")

    def check_claims(self, required_claims: RequiredClaims = _NO_CLAIMS) -> None:
        """Refuse a claim that no run measures at its place, or a screen without its limit.

        Eosa reads the record and not the plan. So only the lock sees the required claims.
        """
        _check_claims("SCREEN_CLAIM_NOT_ALLOWED", self.question, "held_in", self.claims)
        for stage in STAGES:
            if stage in required_claims:
                _check_claims(
                    "REQUIRED_CLAIM_NOT_ALLOWED", self.question, stage, required_claims[stage]
                )
        rate = self.maximum_case_drop_rate
        if DATA_COMPLETENESS in self.claims and (
            rate is ABSENT or not _valid_decimal("maximum_case_drop_rate", self.question, rate)
        ):
            refuse("CASE_DROP_RATE_INVALID", "write `maximum_case_drop_rate` from 0 to below 1")

    def check_cases(self) -> None:
        """Refuse a case without its group, and a case that is in the two stages."""
        if self.grouped and any(group is None for stage in self.stages for _, group in stage.cases):
            refuse("GROUP_REQUIRED", "the plan has groups, so write the group of each case")
        seen: set[str] = set()
        for stage in self.stages:
            cases = {known(case) for case, _ in stage.cases}
            if both := sorted(seen & cases):
                refuse("CASE_IN_TWO_STAGES", f"the two stages have the case `{both[0]}`")
            seen |= cases

    def check_decline(self) -> None:
        if self.question == "non_regression" and not self.decline_reachable():
            refuse("DECLINE_NOT_REACHABLE", "no result of the planned cases can be `worse`")

    def check_lock(self, required_claims: RequiredClaims | None = None) -> tuple[LockNotice, ...]:
        """Use the lines of the table for a lock, and give the notices for the author.

        A plan of goppi gives the claims that it requires in each of its two stages. The lock
        makes `screen_requires` from them. Without these claims, it is a plan with one stage.
        The planned units possibly cannot give `not_worse`, also when no case changes.
        """
        require_form(self.screen_requires is ABSENT, "the lock makes `screen_requires` itself")
        names = [stage.name for stage in self.stages]
        if required_claims is None:
            require_form(names == [None], "a plan with stages gives its required claims")
            return self._lock(_NO_CLAIMS)
        require_form(
            set(names) & set(STAGES) <= set(required_claims) <= set(STAGES)
            and all(_are_names(tuple(claims)) for claims in required_claims.values()),
            "`held_in` and `held_out` each have a list of the different claims that they require",
        )
        calculated = [
            name for name in required_claims.get("held_in", ()) if name in _CALCULATED_CLAIMS
        ]
        return replace(
            self,
            stages=tuple(stage for stage in self.stages if str(stage.name) != _NOT_READ),
            screen_requires=tuple(calculated),
        )._lock(required_claims, check_rate="held_in" in names)

    def _lock(
        self, required_claims: RequiredClaims, *, check_rate: bool = True
    ) -> tuple[LockNotice, ...]:
        self.check_case_form(goppi=self.screen_requires is not ABSENT)
        if check_rate:
            self.check_rate_form()
        self.check_values()
        if self.screen_requires is not ABSENT and not has_exact_stages(self.stages):
            refuse("STAGES_REQUIRED", "a plan of goppi has exactly `held_in` and `held_out`")
        self.check_claims(required_claims)
        self.check_cases()
        self.check_decline()
        if self.question != "non_regression":
            return ()
        same = [0] * len(self.main_stage.units)
        reachable = self.is_above(self.main_stage, same, self.minus_m)
        return () if reachable else ("not_worse_not_reachable",)

    @property
    def main_stage(self) -> PlannedStage:
        if len(self.stages) == 1:
            return self.stages[0]
        target: Stage = "held_in" if self.question == "improvement" else "held_out"
        return next(stage for stage in self.stages if stage.name == target)

    @property
    def d(self) -> str:
        """The threshold of "worse". A harm margin is `d` and also `m`."""
        return known(self.improvement_threshold if self.harm_margin is ABSENT else self.harm_margin)

    @property
    def minus_m(self) -> str:
        """The threshold of "not worse": the loss that the author accepts, as a difference."""
        margin = known(self.margin if self.harm_margin is ABSENT else self.harm_margin)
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
