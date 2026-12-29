"""Decide one paired difference of units from the recorded outcomes of each slot.

The outcomes give the range of each unit for `decide_paired_difference`. A second
calculation tells if the state `at_or_above` depends on failed baseline slots.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from eosa.instrument.evidence.outcome_classes import slot_class
from eosa.instrument.evidence.paired_case_decision import FAILED_SLOT_REASONS
from eosa.instrument.evidence.paired_decision import (
    ExactUpper,
    PairedDecision,
    PairedDecisionError,
    PairedUnit,
    State,
    decide_paired_difference,
)

# One planned unit: its planned cases, and the baseline and the candidate outcome of each
# case that has a record.
type OutcomeUnit = tuple[int, Sequence[tuple[str, str]]]


@dataclass(frozen=True, slots=True)
class PairedOutcomeDecision:
    """The decision from recorded outcomes, and its dependence on failed baseline slots.

    `decision` counts each failed slot as a failure. `failed_baseline_reasons` has the
    count of failed baseline slots for each reason of `FAILED_SLOT_REASONS`.
    `decision_with_failed_baseline_missing` is the second calculation. It is null if the
    first state is not `at_or_above`, or if no baseline slot failed. The notice tells that
    the second state is not `at_or_above`. It never changes `decision`.
    """

    decision: PairedDecision
    units: tuple[PairedUnit, ...]
    failed_baseline_reasons: tuple[int, ...]
    decision_with_failed_baseline_missing: PairedDecision | None
    baseline_failure_notice: bool

    @property
    def failed_baseline_slots(self) -> int:
        return sum(self.failed_baseline_reasons)

    @property
    def state_with_failed_baseline_missing(self) -> State | None:
        second = self.decision_with_failed_baseline_missing
        return None if second is None else second.state

    def failed_baseline_slots_by_reason(self) -> dict[str, int]:
        return dict(zip(FAILED_SLOT_REASONS, self.failed_baseline_reasons, strict=True))


def _ends(outcome: object, failed_is_missing: bool = False) -> tuple[int, int]:
    """Give the smallest and the largest value of one slot. A pass is 1, a failure is 0."""
    if not isinstance(outcome, str):
        raise PairedDecisionError("an outcome is not text")
    kind = slot_class(outcome, "improvement", "baseline")
    if kind == "pass":
        return 1, 1
    if kind == "fail" or (kind == "stopped" and not failed_is_missing):
        return 0, 0
    return 0, 1


def paired_unit(
    cases: int, outcomes: Sequence[tuple[str, str]], *, failed_baseline_missing: bool = False
) -> PairedUnit:
    """Give the range of the net change of one unit from the outcomes of its cases.

    Each pair is the baseline outcome and the candidate outcome of one case. An outcome is
    `pass`, `fail`, or a reason. A reason of `FAILED_SLOT_REASONS` is a failed slot: it
    counts as a failure. Each other reason is a missing outcome: its slot can be a pass or
    a failure. A planned case with no pair has two missing outcomes.

    `failed_baseline_missing` makes each failed baseline slot a missing outcome. A failed
    candidate slot stays a failure.
    """
    if type(cases) is not int or cases < len(outcomes):
        raise PairedDecisionError("the outcomes do not describe the planned cases of the unit")
    open_cases = cases - len(outcomes)
    lowest, highest = -open_cases, open_cases
    for baseline, candidate in outcomes:
        before, after = _ends(baseline, failed_baseline_missing), _ends(candidate)
        lowest += after[0] - before[1]
        highest += after[1] - before[0]
    return PairedUnit(cases, lowest, highest)


def decide_paired_outcomes(
    units: Sequence[OutcomeUnit],
    *,
    independence_declared: bool | None,
    threshold: float,
    error_per_direction: float,
    exact_upper: ExactUpper,
) -> PairedOutcomeDecision:
    """Decide with `decide_paired_difference`, and tell if failed baseline slots decide it.

    A failed baseline slot counts as a failure of the baseline, and that helps the
    candidate. If the state is `at_or_above` and a baseline slot failed, the calculation
    runs a second time with the same planned units. In it, each failed baseline slot is a
    missing outcome. The state `below` has no second calculation.
    """
    first = tuple(paired_unit(cases, outcomes) for cases, outcomes in units)
    decision = decide_paired_difference(
        first,
        independence_declared=independence_declared,
        threshold=threshold,
        error_per_direction=error_per_direction,
        exact_upper=exact_upper,
    )
    failed = [baseline for _, outcomes in units for baseline, _ in outcomes]
    reasons = tuple(failed.count(reason) for reason in FAILED_SLOT_REASONS)
    second = None
    if decision.state == "at_or_above" and any(reasons):
        second = decide_paired_difference(
            [paired_unit(*unit, failed_baseline_missing=True) for unit in units],
            independence_declared=independence_declared,
            threshold=threshold,
            error_per_direction=error_per_direction,
            exact_upper=exact_upper,
        )
    notice = second is not None and second.state != "at_or_above"
    return PairedOutcomeDecision(decision, first, reasons, second, notice)
