"""Error, worst-case, and withholding rules of the unit-level paired decision."""

from __future__ import annotations

import itertools
import math
from collections.abc import Iterator, Sequence
from functools import cache
from typing import Any

import pytest

from eosa.instrument.evidence.paired_decision import (
    CASE_METHOD,
    DECISION_ERROR,
    DECISION_LEVEL,
    GROUP_METHOD,
    LARGEST_ERROR,
    OUTWARD,
    SMALLEST_ERROR,
    PairedDecision,
    PairedDecisionError,
    PairedUnit,
    decide_paired_difference,
)

ROUNDING = 1e-9
MARGIN = 0.1
SAMPLE_UNITS = 6
UNIT_COUNT = 20
NEGLIGIBLE = 1e-7
RARE = 1e-4


@cache
def exact_upper(events: int, trials: int, *, confidence: float) -> float:
    """Invert the binomial tail without SciPy, which the pure test environment lacks."""
    if events == trials:
        return 1.0
    low, high = 0.0, 1.0
    for _ in range(60):
        middle = (low + high) / 2
        tail = math.fsum(
            math.comb(trials, count) * middle**count * (1 - middle) ** (trials - count)
            for count in range(events + 1)
        )
        low, high = (middle, high) if tail > 1 - confidence else (low, middle)
    return high


def decide(
    units: Sequence[PairedUnit],
    threshold: float = -MARGIN,
    *,
    declared: Any = True,
    error: float = DECISION_ERROR,
) -> PairedDecision:
    return decide_paired_difference(
        units,
        independence_declared=declared,
        threshold=threshold,
        error_per_direction=error,
        exact_upper=exact_upper,
    )


def fixed(sizes: Sequence[int], changes: Sequence[int]) -> list[PairedUnit]:
    return [PairedUnit(size, net, net) for size, net in zip(sizes, changes, strict=True)]


def outcomes(sizes: Sequence[int], steps: Sequence[Sequence[int]]) -> Iterator[list[PairedUnit]]:
    for changes in itertools.product(*steps):
        yield fixed(sizes, changes)


def test_the_error_of_each_direction_matches_the_stated_level() -> None:
    assert math.isclose(1 - 2 * DECISION_ERROR, DECISION_LEVEL)


@pytest.mark.parametrize("declared", (None, False, 1, "true"))
def test_no_decision_without_declared_independence(declared: Any) -> None:
    """Only the value true declares it. A number or a text that looks like true does not."""
    result = decide(fixed([1] * 100, [-1] * 100), declared=declared)
    assert (result.state, result.reason) == ("withheld", "independence_not_declared")
    assert result.lower is None and result.upper is None


def test_too_few_units_are_named_with_the_count_that_could_decide() -> None:
    result = decide(fixed([1] * SAMPLE_UNITS, [0] * SAMPLE_UNITS))
    assert (result.state, result.reason) == ("withheld", "too_few_independent_units")
    assert result.independent_units == SAMPLE_UNITS
    above, below = result.minimum_units_at_or_above, result.minimum_units_below
    assert above is not None and below is not None
    for change, minimum, state in ((1, above, "at_or_above"), (-1, below, "below")):
        assert decide(fixed([1] * minimum, [change] * minimum)).state == state
        assert decide(fixed([1] * (minimum - 1), [change] * (minimum - 1))).state == "withheld"
    enough = decide(fixed([1] * UNIT_COUNT, [0] * UNIT_COUNT))
    assert (enough.state, enough.reason) == ("withheld", "interval_crosses_threshold")


@pytest.mark.parametrize("sizes", ([10] * 9, [30, *[3] * 39]))
def test_group_minimum_uses_the_same_size_profile(sizes: list[int]) -> None:
    """A minimum above the count means that even the best outcome is withheld."""
    for sign in (1, -1):
        result = decide(fixed(sizes, [sign * size for size in sizes]))
        minimum = (
            result.minimum_units_at_or_above if sign > 0 else result.minimum_units_below
        )
        assert minimum is not None
        assert (result.state != "withheld") == (minimum <= len(sizes))


PROFILES: tuple[tuple[int, ...], ...] = (
    (1,), (4,), (1, 2), (1, 3), (1, 1, 1, 20), (30, *[3] * 12),
)
# With this error each limit uses 1/128, so 7 units give a limit of exactly one half.
TIE_ERROR = -2 * math.log1p(-1 / 128)


@pytest.mark.parametrize("profile", PROFILES)
@pytest.mark.parametrize("error", (DECISION_ERROR, DECISION_ERROR / 2, TIE_ERROR))
def test_the_reason_and_the_minimum_agree_with_the_rule_on_best_outcomes(
    profile: tuple[int, ...], error: float
) -> None:
    """Repeating a size profile keeps its size ratio, so the minimum stays the same."""
    for threshold in (-0.5, -0.2, -0.1, -0.05, 0.0, 0.03, 0.1, 0.2, 0.5):
        minimums: set[tuple[int | None, int | None]] = set()
        for repeats in (*range(1, 25), 60, 200):
            sizes = profile * repeats
            best, worst, plain = (
                decide(fixed(sizes, [sign * size for size in sizes]), threshold, error=error)
                for sign in (1, -1, 0)
            )
            above, below = best.minimum_units_at_or_above, best.minimum_units_below
            minimums.add((above, below))
            assert above is not None and below is not None
            assert (best.state == "at_or_above") == (len(sizes) >= above)
            assert (worst.state == "below") == (len(sizes) >= below)
            few = len(sizes) < max(above, below)
            if plain.state == "withheld":
                assert (plain.reason == "too_few_independent_units") == few
        assert len(minimums) == 1


@pytest.mark.parametrize("profile", PROFILES)
@pytest.mark.parametrize("threshold", (-0.5, -0.2, -0.1, -0.05))
def test_the_minimum_without_a_change_agrees_with_the_rule(
    profile: tuple[int, ...], threshold: float
) -> None:
    for repeats in (*range(1, 60), 400):
        sizes = profile * repeats
        result = decide(fixed(sizes, [0] * len(sizes)), threshold)
        minimum = result.minimum_units_no_change
        assert minimum is not None
        assert (result.state == "at_or_above") == (len(sizes) >= minimum)


@pytest.mark.parametrize("threshold", (0.0, 0.1))
def test_no_number_of_unchanged_units_reaches_a_threshold_of_zero_or_more(threshold: float) -> None:
    result = decide(fixed([1] * UNIT_COUNT, [0] * UNIT_COUNT), threshold)
    assert result.minimum_units_no_change is None


def test_an_exact_tie_with_the_threshold_gives_no_finding() -> None:
    """Seven improved units put the lower bound at 1/2 - 1/2, which is the threshold."""
    for change in (1, -1):
        tie = decide(fixed([1] * 7, [change] * 7), 0.0, error=TIE_ERROR)
        assert (tie.state, tie.reason) == ("withheld", "too_few_independent_units")
        assert (tie.minimum_units_at_or_above, tie.minimum_units_below) == (8, 8)
        assert decide(fixed([1] * 8, [change] * 8), 0.0, error=TIE_ERROR).state != "withheld"


@pytest.mark.parametrize("size", (1, 4))
def test_a_threshold_equal_to_a_rounded_bound_is_at_or_above_or_withheld(size: int) -> None:
    """The lower bound can be equal to the threshold for a state. The upper bound cannot."""
    units = fixed([size] * 40, [size] * 9 + [-size] * 6 + [0] * 25)
    bounds = decide(units)
    assert bounds.lower is not None and bounds.upper is not None
    assert decide(units, bounds.lower).state == "at_or_above"
    assert decide(units, math.nextafter(bounds.lower, 1)).state == "withheld"
    assert decide(units, bounds.upper).state == "withheld"
    assert decide(units, math.nextafter(bounds.upper, 1)).state == "below"


def test_every_limit_is_rounded_outward() -> None:
    """The binomial tail at each limit is strictly inside the error of that limit."""
    error = -math.expm1(-DECISION_ERROR / 2)
    for count in (2, 7, 20, 60):
        for events in range(count):
            result = decide(fixed([1] * count, [-1] * events + [0] * (count - events)))
            assert result.lower is not None and result.upper is not None
            for rate, low, high in ((-result.lower, 0, events), (None, events, count)):
                if rate is None:
                    # The upper bound is the limit at no improved unit minus a lower limit.
                    rate = -(result.upper - (-math.expm1(math.log(error) / count) + OUTWARD))
                    if events == 0:
                        continue
                tail = math.fsum(
                    math.comb(count, k) * rate**k * (1 - rate) ** (count - k)
                    for k in range(low, high + 1)
                )
                assert tail < error


def test_the_planned_sizes_and_not_the_outcomes_choose_the_method() -> None:
    """Whole-group changes look like single cases, and they still get the group limits."""
    changed = [1] * 5 + [0] * 15
    groups = decide(fixed([10] * 20, [10 * change for change in changed]))
    cases = decide(fixed([1] * 20, changed))
    assert (groups.method, cases.method) == (GROUP_METHOD, CASE_METHOD)
    assert decide(fixed([1] * 19 + [2], [0] * 20)).method == GROUP_METHOD
    assert groups.estimate == cases.estimate
    assert groups.lower is not None and cases.lower is not None and groups.lower < cases.lower
    assert (groups.size_ratio, cases.size_ratio) == (1.0, 1.0)


def test_a_smaller_error_share_gives_a_wider_interval() -> None:
    units = fixed([1] * UNIT_COUNT, [1] * 9 + [-1] * 2 + [0] * 9)
    one, half = decide(units), decide(units, error=DECISION_ERROR / 2)
    assert one.lower is not None and half.lower is not None and half.lower < one.lower
    assert one.upper is not None and half.upper is not None and half.upper > one.upper


@pytest.mark.parametrize("sizes", ([1, 1, 1, 1], [2, 2], [3, 2]))
def test_unavailable_outcomes_take_the_worst_case_of_every_completion(sizes: list[int]) -> None:
    ranges = [
        [(low, high) for low in range(-size, size + 1) for high in range(low, size + 1)]
        for size in sizes
    ]
    for observed in itertools.product(*ranges):
        units = [
            PairedUnit(size, low, high) for size, (low, high) in zip(sizes, observed, strict=True)
        ]
        open_result = decide(units)
        assert open_result.lower is not None and open_result.upper is not None
        for ends in itertools.product(*observed):
            closed = decide(fixed(sizes, ends))
            assert closed.lower is not None and closed.upper is not None
            assert open_result.lower <= closed.lower + ROUNDING
            assert open_result.upper >= closed.upper - ROUNDING


def test_group_limits_equal_the_exact_binomial_limit_at_zero_events() -> None:
    changed = [0] * UNIT_COUNT
    case, group = decide(fixed([1] * UNIT_COUNT, changed)), decide(fixed([5] * UNIT_COUNT, changed))
    assert (case.method, group.method) == (CASE_METHOD, GROUP_METHOD)
    assert case.lower == pytest.approx(group.lower) == pytest.approx(-0.197010, abs=1e-6)
    assert case.upper == pytest.approx(group.upper)


def test_estimate_and_bounds_weight_cases_when_group_sizes_differ() -> None:
    sizes = [8, 1, 1, 2]
    result = decide(fixed(sizes, [8, -1, 0, 0]))
    assert result.estimate == pytest.approx(7 / 12)
    assert result.lower is not None and result.upper is not None
    assert result.lower <= 7 / 12 <= result.upper


def _wrong(
    sizes: Sequence[int],
    chances: Sequence[dict[int, float]],
    threshold: float,
    error: float = DECISION_ERROR,
) -> tuple[float, float]:
    """Add the exact probability of every outcome that gives a wrong state."""
    truth = sum(net * chance for unit in chances for net, chance in unit.items()) / sum(sizes)
    wrong_above = wrong_below = 0.0
    for units in outcomes(sizes, [list(unit) for unit in chances]):
        state = decide(units, threshold, error=error).state
        probability = math.prod(
            unit[row.lowest] for unit, row in zip(chances, units, strict=True)
        )
        wrong_above += probability * (state == "at_or_above" and truth < threshold)
        wrong_below += probability * (state == "below" and truth >= threshold)
    return wrong_above, wrong_below


TIED_SIZES = ([10] * 2, [10] * 5, [10] * 7, [10, 10, 10, 10, 1, 1, 1], [30, 3, 3, 3, 30, 3, 3])


@pytest.mark.parametrize("sizes", TIED_SIZES)
@pytest.mark.parametrize("threshold", (0.0, -0.1))
@pytest.mark.parametrize("improve", (0.0, 0.2, 0.45))
def test_tied_groups_keep_the_error_of_each_direction(
    sizes: list[int], threshold: float, improve: float
) -> None:
    """Every case of a group moves together, and the true difference is next to the threshold."""
    for shift in (1e-9, -1e-9):
        regress = improve - threshold + shift
        chance = {size: {size: improve, -size: regress, 0: 1 - improve - regress} for size in sizes}
        wrong = _wrong(sizes, [chance[size] for size in sizes], threshold)
        assert max(wrong) <= DECISION_ERROR + ROUNDING


@pytest.mark.parametrize("error", (DECISION_ERROR, LARGEST_ERROR))
def test_unequal_group_probabilities_keep_the_error_of_each_direction(error: float) -> None:
    """The largest groups regress and the small groups improve, so cases and groups disagree."""
    sizes = [4, 4, 1, 1, 1, 1, 1, 1]
    chances = [{4: 0.05, 0: 0.45, -4: 0.5}] * 2 + [{1: 0.5, 0: 0.5}] * 6
    truth = (2 * 4 * -0.45 + 6 * 0.5) / 14
    for threshold in (truth + 1e-9, truth - 1e-9):
        assert max(_wrong(sizes, chances, threshold, error)) <= error + ROUNDING


@pytest.mark.parametrize("sizes", ([10] * 5, [10, 10, 10, 10, 1, 1, 1]))
@pytest.mark.parametrize("improve", (0.0, 0.2, 0.45))
def test_tied_groups_keep_the_largest_permitted_error(sizes: list[int], improve: float) -> None:
    """The same truths as above, next to a threshold of zero, with an error of 0.05."""
    for shift in (1e-9, -1e-9):
        regress = improve + shift
        chance = {size: {size: improve, -size: regress, 0: 1 - improve - regress} for size in sizes}
        wrong = _wrong(sizes, [chance[size] for size in sizes], 0.0, LARGEST_ERROR)
        assert max(wrong) <= LARGEST_ERROR + ROUNDING


type Rates = tuple[float, float]


def _binomial(count: int, trials: int, rate: float) -> float:
    return math.comb(trials, count) * rate**count * (1 - rate) ** (trials - count)


def test_many_small_improving_groups_cannot_hide_a_large_loss() -> None:
    """Sixteen single cases improve at 90%, and four groups of twenty regress at 50%.

    The average of the groups is +0.62, but the change for each case is -0.267.
    """
    sizes = [1] * 16 + [20] * 4
    wrong = 0.0
    for improved, regressed in itertools.product(range(17), range(5)):
        nets = [1] * improved + [0] * (16 - improved) + [-20] * regressed + [0] * (4 - regressed)
        result = decide(fixed(sizes, nets), -0.1)
        assert result.size_ratio == pytest.approx(20 / 4.8)
        if result.state == "at_or_above":
            wrong += _binomial(improved, 16, 0.9) * _binomial(regressed, 4, 0.5)
    assert wrong == 0.0


def test_hiding_the_candidate_outcome_of_every_regression_gives_no_harm_clearance() -> None:
    """Fifty cases, 5% improve and 25% regress. Each regressed case loses its candidate slot."""
    planned = 50
    complete_only = worst_case = 0.0
    for regressed in range(planned + 1):
        for improved in range(planned - regressed + 1):
            chance = _binomial(regressed, planned, 0.25) * _binomial(
                improved, planned - regressed, 0.05 / 0.75
            )
            if chance < NEGLIGIBLE:
                continue
            seen = [PairedUnit(1, 1, 1)] * improved
            seen += [PairedUnit(1, 0, 0)] * (planned - regressed - improved)
            hidden = [PairedUnit(1, -1, 0)] * regressed
            complete_only += chance * (decide(seen).state == "at_or_above")
            worst_case += chance * (decide(seen + hidden).state == "at_or_above")
    assert complete_only == pytest.approx(0.465, abs=0.01)
    assert worst_case < RARE


def test_a_unit_without_outcomes_counts_as_a_full_change_in_each_direction() -> None:
    sizes = [2] * 10
    open_units = [*fixed(sizes, [1] * 10), PairedUnit(2, -2, 2)]
    result = decide(open_units)
    lowest = decide(fixed([*sizes, 2], [*[1] * 10, -2]))
    highest = decide(fixed([*sizes, 2], [*[1] * 10, 2]))
    assert (result.lower, result.upper) == (lowest.lower, highest.upper)
    assert (result.planned_cases, result.estimate) == (22, None)


def _different_units() -> Iterator[list[Rates]]:
    """Give improvement and regression rates that differ between units.

    Hoeffding (1956) puts the extreme tails where each rate is 0, 1, or one shared value.
    """
    for shared in (0.002, 0.0125, 0.05, 0.3, 0.7, 0.95, 0.99, 0.998):
        for count in (2, 3, 6, 12):
            for certain in {0, 1, count // 2, count - 1}:
                rest = count - certain
                yield [(1.0, 0.0)] * certain + [(shared, 0.0)] * rest
                yield [(0.0, 1.0)] * certain + [(0.0, shared)] * rest
                yield [(0.0, 0.0)] * certain + [(shared / 2, 1 - shared)] * rest
                yield [(1.0, 0.0)] * certain + [(shared / 2, 1 - shared)] * rest
    yield [(index / 40, (12 - index) / 20) for index in range(12)]


@pytest.mark.parametrize("error", (DECISION_ERROR, LARGEST_ERROR))
def test_units_with_different_rates_keep_the_error_of_each_direction(error: float) -> None:
    """Build the exact law of both counts, then compare each bound with the average rate."""
    limits: dict[tuple[int, int, int], tuple[float, float]] = {}
    worst = 0.0
    for rates in _different_units():
        law: dict[tuple[int, int], float] = {(0, 0): 1.0}
        for improve, regress in rates:
            after: dict[tuple[int, int], float] = {}
            for (up, down), chance in law.items():
                for step, rate in (
                    ((up + 1, down), improve),
                    ((up, down + 1), regress),
                    ((up, down), 1 - improve - regress),
                ):
                    after[step] = after.get(step, 0.0) + chance * rate
            law = after
        count = len(rates)
        truth = sum(improve - regress for improve, regress in rates) / count
        too_high = too_low = 0.0
        for (up, down), chance in law.items():
            if chance <= 0:
                continue
            key = (count, up, down)
            if key not in limits:
                changes = [1] * up + [-1] * down + [0] * (count - up - down)
                result = decide(fixed([1] * count, changes), error=error)
                assert result.lower is not None and result.upper is not None
                limits[key] = result.lower, result.upper
            too_high += chance * (limits[key][0] > truth + ROUNDING)
            too_low += chance * (limits[key][1] < truth - ROUNDING)
        worst = max(worst, too_high, too_low)
    assert 0 < worst <= error


def test_counting_the_pairs_of_tied_groups_would_state_a_false_change() -> None:
    """Two tied groups of ten look like twenty pairs. Only the unit count keeps the error."""
    pairs = decide(fixed([1] * 20, [1] * 20), 0.0)
    groups = decide(fixed([10, 10], [10, 10]), 0.0)
    assert pairs.state == "at_or_above"
    assert (groups.state, groups.reason) == ("withheld", "too_few_independent_units")


@pytest.mark.parametrize(
    "cases, lowest, highest", ((0, 0, 0), (1, 1, 0), (1, -2, 0), (1, 0, 2), (True, 0, 0))
)
def test_impossible_units_are_refused(cases: int, lowest: int, highest: int) -> None:
    with pytest.raises(PairedDecisionError, match="INVALID_PAIRED_UNIT"):
        PairedUnit(cases, lowest, highest)


def test_the_smallest_permitted_error_gives_a_decision() -> None:
    result = decide(fixed([1] * UNIT_COUNT, [1] * UNIT_COUNT), error=SMALLEST_ERROR)
    assert (result.state, result.error_per_direction) == ("at_or_above", SMALLEST_ERROR)


def test_the_largest_permitted_error_is_twice_the_error_of_the_harm_search() -> None:
    assert LARGEST_ERROR == 2 * DECISION_ERROR
    units = fixed([1] * UNIT_COUNT, [1] * 9 + [0] * 11)
    wide, narrow = decide(units, 0.05, error=LARGEST_ERROR), decide(units, 0.05)
    assert (wide.state, wide.error_per_direction) == ("at_or_above", LARGEST_ERROR)
    assert (narrow.state, narrow.reason) == ("withheld", "interval_crosses_threshold")
    assert wide.lower is not None and narrow.lower is not None
    assert wide.upper is not None and narrow.upper is not None
    assert narrow.lower < wide.lower <= wide.upper < narrow.upper


def test_a_larger_error_never_makes_the_interval_wider() -> None:
    """Each error from the smallest to the largest: the bounds move inward or stay."""
    units = [*fixed([3] * 9, [3, 2, 2, 1, 0, 0, 0, -1, -3]), PairedUnit(3, -1, 2)]
    errors = (SMALLEST_ERROR, 0.001, 0.0125, DECISION_ERROR, 0.03, 0.04, LARGEST_ERROR)
    results = [decide(units, 0.0, error=error) for error in errors]
    for narrow, wide in itertools.pairwise(results):
        assert narrow.lower is not None and wide.lower is not None
        assert narrow.upper is not None and wide.upper is not None
        assert narrow.lower < wide.lower < wide.upper < narrow.upper


@pytest.mark.parametrize(
    "units, threshold, error, code",
    (
        (0, 0.0, 0.025, "NO_PLANNED_UNITS"),
        (2, 1.0, 0.025, "INVALID_DECISION_THRESHOLD"),
        (2, math.nan, 0.025, "INVALID_DECISION_THRESHOLD"),
        (2, 0.0, math.nextafter(LARGEST_ERROR, 1), "INVALID_DECISION_ERROR"),
        (2, 0.0, 0.051, "INVALID_DECISION_ERROR"),
        (2, 0.0, 0.1, "INVALID_DECISION_ERROR"),
        (2, 0.0, 1.0, "INVALID_DECISION_ERROR"),
        (2, 0.0, 0.0, "INVALID_DECISION_ERROR"),
        (2, 0.0, math.nextafter(SMALLEST_ERROR, 0), "INVALID_DECISION_ERROR"),
        (2, 0.0, math.nan, "INVALID_DECISION_ERROR"),
    ),
)
def test_undefined_decisions_are_refused(
    units: int, threshold: float, error: float, code: str
) -> None:
    with pytest.raises(PairedDecisionError, match=code):
        decide(fixed([1] * units, [0] * units), threshold, error=error)
