"""Decide one paired binary difference with bounds that hold at any sample size.

The bounds count independent units, not pairs. They use only the recorded outcomes of
each unit. No resampling matrix, seed, replicate count, or operator-chosen level can
change them.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Final, Literal, Protocol

DECISION_LEVEL: Final = 0.95
# The two-sided level leaves this error for each direction of a finding. The harm search
# of eosa uses it.
DECISION_ERROR: Final = 0.025
# The largest permitted error. A statement that is checked in one direction can use it.
LARGEST_ERROR: Final = 0.05
# Below this error, `1 - error` has too few digits left for the exact limits.
SMALLEST_ERROR: Final = 1e-6
CASE_METHOD: Final = "clopper_pearson_paired_union.v1"
GROUP_METHOD: Final = "chernoff_kl_group_union.v1"
# Every one-sided limit moves outward by this amount. It is far above the solver error of
# each limit, so rounding cannot create a finding and an exact tie gives none.
OUTWARD: Final = 1e-9
_MAX_UNITS: Final = 2**40
_BISECTIONS: Final = 200

type State = Literal["at_or_above", "below", "withheld"]
type Reason = Literal[
    "independence_not_declared", "too_few_independent_units", "interval_crosses_threshold"
]


class ExactUpper(Protocol):
    """One-sided exact binomial upper limit, such as `rare_violation.exact_upper_limit`.

    Its numerical error must be smaller than `OUTWARD`.
    """

    def __call__(self, events: int, trials: int, *, confidence: float) -> float: ...


class PairedDecisionError(ValueError):
    """The units, the threshold, or the error rate do not define one decision."""


@dataclass(frozen=True, slots=True)
class PairedUnit:
    """One independent unit: its planned cases and the range of its net change.

    The net change is improved minus regressed cases. `lowest` and `highest` differ only
    when an unavailable outcome leaves the net change open, as in the missingness bounds.
    A unit without any outcome has the range from `-cases` to `cases`.
    """

    cases: int
    lowest: int
    highest: int

    def __post_init__(self) -> None:
        if (
            any(type(value) is not int for value in (self.cases, self.lowest, self.highest))
            or self.cases < 1
            or not -self.cases <= self.lowest <= self.highest <= self.cases
        ):
            raise PairedDecisionError("INVALID_PAIRED_UNIT")


@dataclass(frozen=True, slots=True)
class PairedDecision:
    """The position of the expected paired difference against one threshold.

    `at_or_above` and `below` name that position only. With a positive threshold,
    `at_or_above` does not state that the candidate is better.

    `lower` and `upper` are null only when independence was not declared. Each
    `minimum_units_` value is the smallest number of units whose best possible outcome
    reaches that state at the same `size_ratio`, the largest to the mean planned unit size.
    `minimum_units_no_change` is the smallest number that reaches `at_or_above` when no
    case changes. It is null when no number of units does, as for a threshold of zero.
    """

    state: State
    reason: Reason | None
    method: str
    independent_units: int
    planned_cases: int
    size_ratio: float
    estimate: float | None
    lower: float | None
    upper: float | None
    error_per_direction: float
    minimum_units_at_or_above: int | None
    minimum_units_below: int | None
    minimum_units_no_change: int | None


def _kl_upper(mean: float, units: int, error: float) -> float:
    """Solve units * KL(mean || u) = ln(1 / error) for u at or above the mean.

    This is the Chernoff-Hoeffding limit for the average expectation of independent
    values in [0, 1]. The values can have different distributions.
    """
    if mean >= 1:
        return 1.0
    budget = -math.log(error) / units
    if mean <= 0:
        return -math.expm1(-budget)
    inside, outside = mean, 1.0
    for _ in range(_BISECTIONS):
        middle = (inside + outside) / 2
        if middle in (inside, outside):
            break
        divergence = mean * math.log(mean / middle) + (1 - mean) * (
            math.log1p(-mean) - math.log1p(-middle)
        )
        inside, outside = (middle, outside) if divergence < budget else (inside, middle)
    return outside


@dataclass(frozen=True, slots=True)
class _Rule:
    """The one-sided limits for one registered size profile at one error for each limit."""

    largest: int
    scale: float
    error: float
    exact_upper: ExactUpper

    def _limit(self, mean: float, units: int) -> float:
        # Both methods have the same closed form when no unit or every unit has the event.
        if self.largest == 1 and 0 < mean < 1:
            return self.exact_upper(round(mean * units), units, confidence=1 - self.error)
        return _kl_upper(mean, units, self.error)

    def high(self, mean: float, units: int) -> float:
        return min(1.0, self.scale * (self._limit(mean, units) + OUTWARD))

    def low(self, rest: float, units: int) -> float:
        """Give the lower limit from the complement of the mean."""
        return max(0.0, self.scale * (1 - self._limit(rest, units) - OUTWARD))

    def best_lower(self, rest: float, units: int) -> float:
        """Give the lower bound when every case of every unit improves."""
        return self.low(rest, units) - self.high(0.0, units)


def _bounds(units: Sequence[PairedUnit], rule: _Rule) -> tuple[float, float]:
    """Combine one-sided limits on the mean positive and the mean negative net change."""
    count, slots = len(units), len(units) * rule.largest

    def high(net: int) -> float:
        return rule.high(net / slots, count)

    def low(net: int) -> float:
        return rule.low((slots - net) / slots, count)

    worst, best = [unit.lowest for unit in units], [unit.highest for unit in units]
    return (
        low(sum(max(net, 0) for net in worst)) - high(sum(max(-net, 0) for net in worst)),
        high(sum(max(net, 0) for net in best)) - low(sum(max(-net, 0) for net in best)),
    )


def _both_reachable(units: Sequence[PairedUnit], rule: _Rule, threshold: float) -> bool:
    """Run the rule on the best possible outcomes of the planned units in each direction."""
    improved = [PairedUnit(unit.cases, unit.cases, unit.cases) for unit in units]
    regressed = [PairedUnit(unit.cases, -unit.cases, -unit.cases) for unit in units]
    return _bounds(improved, rule)[0] >= threshold and _bounds(regressed, rule)[1] < threshold


def _smallest(reached: Callable[[int], bool]) -> int | None:
    """Find the smallest unit count for a condition that stays true once it holds."""
    high = 1
    while not reached(high):
        high *= 2
        if high > _MAX_UNITS:
            return None
    low = high // 2
    while high - low > 1:
        middle = (low + high) // 2
        low, high = (low, middle) if reached(middle) else (middle, high)
    return high


def decide_paired_difference(
    units: Sequence[PairedUnit],
    *,
    independence_declared: bool | None,
    threshold: float,
    error_per_direction: float,
    exact_upper: ExactUpper,
) -> PairedDecision:
    """Compare the expected paired difference with a threshold.

    Estimand: the expected candidate-minus-baseline change per planned case, with the
    planned unit sizes held fixed. Every case has equal weight, as in the recorded paired
    effect, so a larger unit has a larger weight.

    Premise: a fixed sample of independent units. The units can have different change
    probabilities. Without a declaration of independence the decision is withheld. Units
    of one case use Clopper-Pearson limits on the improved and the regressed count. Larger
    units use Chernoff-Hoeffding limits on the positive and the negative net change of
    each unit, divided by the largest unit size, for any dependence inside a unit. The
    scale factor, the largest divided by the mean unit size, returns the limits to the
    estimand.

    By the union bound, a wrong `at_or_above` and a wrong `below` each have at most the
    probability `error_per_direction`. Each of the two limits in a bound uses the error
    a = 1 - exp(-error_per_direction / 2). For units with different probabilities, a
    Clopper-Pearson limit at a misses the average rate at most -ln(1 - a) of the time
    (Hoeffding 1956), and that is half of `error_per_direction`.
    The planned unit sizes choose the method. The outcomes do not. Every limit is rounded
    outward, and a tie with the threshold gives no finding.
    The error rate must come from a fixed rule. A rate above LARGEST_ERROR or below
    SMALLEST_ERROR is refused. A family of comparisons passes a smaller share. An
    unavailable outcome takes its worst case for each end.

    `withheld` leaves the position against the threshold open. The bounds can still show a
    change in one direction. `too_few_independent_units` means that at least one of the two
    states is out of reach for this many units.
    """
    if not units or type(threshold) is not float or not -1 < threshold < 1:
        raise PairedDecisionError("INVALID_DECISION_THRESHOLD" if units else "NO_PLANNED_UNITS")
    if (
        type(error_per_direction) is not float
        or not SMALLEST_ERROR <= error_per_direction <= LARGEST_ERROR
    ):
        raise PairedDecisionError("INVALID_DECISION_ERROR")
    count, cases = len(units), sum(unit.cases for unit in units)
    largest = max(unit.cases for unit in units)
    slots = largest * count
    rule = _Rule(largest, slots / cases, -math.expm1(-error_per_direction / 2), exact_upper)
    rest = (slots - cases) / slots
    above = _smallest(lambda size: rule.best_lower(rest, size) >= threshold)
    below = _smallest(lambda size: rule.best_lower(rest, size) > -threshold)
    unchanged = _smallest(lambda size: rule.low(1.0, size) - rule.high(0.0, size) >= threshold)
    lower = upper = None
    state: State = "withheld"
    reason: Reason | None = "independence_not_declared"
    if independence_declared is True:
        lower, upper = _bounds(units, rule)
        if lower >= threshold:
            state, reason = "at_or_above", None
        elif upper < threshold:
            state, reason = "below", None
        elif not _both_reachable(units, rule, threshold):
            reason = "too_few_independent_units"
        else:
            reason = "interval_crosses_threshold"
    lowest, highest = sum(unit.lowest for unit in units), sum(unit.highest for unit in units)
    return PairedDecision(
        state=state,
        reason=reason,
        method=CASE_METHOD if largest == 1 else GROUP_METHOD,
        independent_units=count,
        planned_cases=cases,
        size_ratio=slots / cases,
        estimate=lowest / cases if lowest == highest else None,
        lower=lower,
        upper=upper,
        error_per_direction=error_per_direction,
        minimum_units_at_or_above=above,
        minimum_units_below=below,
        minimum_units_no_change=unchanged,
    )
