"""Units from recorded outcomes, and the second calculation for failed baseline slots."""

from __future__ import annotations

import itertools
import math
from collections.abc import Sequence
from functools import cache

import pytest

from eosa.instrument.evidence.paired_case_decision import FAILED_SLOT_REASONS
from eosa.instrument.evidence.paired_decision import (
    DECISION_ERROR,
    LARGEST_ERROR,
    PairedDecisionError,
    PairedUnit,
    decide_paired_difference,
)
from eosa.instrument.evidence.paired_outcome_decision import (
    PairedOutcomeDecision,
    decide_paired_outcomes,
    paired_unit,
)

type Pair = tuple[str, str]
type Unit = tuple[int, Sequence[Pair]]

THRESHOLD = 0.05
MARGIN = 0.1
GROUP_SIZE = 3
ROUNDING = 1e-9
# The smallest and the largest value of one slot. A pass is 1.
PASS, FAIL, OPEN = (1, 1), (0, 0), (0, 1)
SLOTS: dict[str, tuple[int, int]] = {
    "pass": PASS,
    "fail": FAIL,
    **dict.fromkeys(FAILED_SLOT_REASONS, FAIL),
    "infrastructure": OPEN,
    "verifier": OPEN,
    "retries_used_up": OPEN,
    "not_started": OPEN,
    "missing": OPEN,
    "": OPEN,
    "PASS": OPEN,
    "agent_timeout ": OPEN,
}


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
    units: Sequence[Unit],
    threshold: float = THRESHOLD,
    *,
    declared: bool | None = True,
    error: float = LARGEST_ERROR,
) -> PairedOutcomeDecision:
    return decide_paired_outcomes(
        units,
        independence_declared=declared,
        threshold=threshold,
        error_per_direction=error,
        exact_upper=exact_upper,
    )


def cases(*rows: tuple[str, str, int]) -> list[Unit]:
    """Give units of one case. Each row is the two outcomes and the number of such cases."""
    return [
        (1, [(baseline, candidate)]) for baseline, candidate, count in rows for _ in range(count)
    ]


def test_the_outcome_names_of_the_test_cover_each_reason_of_the_list() -> None:
    assert set(FAILED_SLOT_REASONS) < set(SLOTS)
    assert FAILED_SLOT_REASONS == ("agent_timeout", "agent_budget", "agent_answer", "agent_build")


@pytest.mark.parametrize("baseline", SLOTS)
@pytest.mark.parametrize("candidate", SLOTS)
def test_each_pair_of_outcomes_gives_the_range_of_the_written_table(
    baseline: str, candidate: str
) -> None:
    """A failed slot is a failure. A missing outcome leaves the two values open."""
    before, after = SLOTS[baseline], SLOTS[candidate]
    first = paired_unit(1, [(baseline, candidate)])
    assert first == PairedUnit(1, after[0] - before[1], after[1] - before[0])
    second = paired_unit(1, [(baseline, candidate)], failed_baseline_missing=True)
    if baseline in FAILED_SLOT_REASONS:
        assert second == PairedUnit(1, after[0] - 1, after[1])
        assert second.lowest == first.lowest - 1
    else:
        assert second == first


def test_a_failed_candidate_slot_is_a_failure_in_the_two_calculations() -> None:
    for reason in FAILED_SLOT_REASONS:
        for missing in (False, True):
            unit = paired_unit(1, [("pass", reason)], failed_baseline_missing=missing)
            assert unit == PairedUnit(1, -1, -1)


def test_a_unit_adds_its_cases_and_a_case_without_a_record_is_open() -> None:
    pairs = [("fail", "pass"), ("pass", "fail"), ("pass", "infrastructure")]
    assert paired_unit(3, pairs) == PairedUnit(3, -1, 0)
    # This is the written example: the fourth case has no outcome.
    assert paired_unit(4, pairs) == PairedUnit(4, -2, 1)
    assert paired_unit(2, []) == PairedUnit(2, -2, 2)
    assert paired_unit(2, [], failed_baseline_missing=True) == PairedUnit(2, -2, 2)


@pytest.mark.parametrize(
    "size, pairs",
    (
        (1, [("pass", "pass"), ("pass", "pass")]),
        (0, []),
        (-1, []),
        (True, []),
        (1.0, []),
        (1, [("pass", 1)]),
        (1, [(None, "pass")]),
        (1, [(b"pass", "pass")]),
    ),
)
def test_outcomes_that_do_not_describe_the_planned_unit_are_refused(
    size: int, pairs: Sequence[Pair]
) -> None:
    with pytest.raises(PairedDecisionError):
        paired_unit(size, pairs)
    with pytest.raises(PairedDecisionError):
        decide([(size, pairs)])


def test_the_first_calculation_is_the_group_rule_on_the_units_of_the_outcomes() -> None:
    units = [
        (GROUP_SIZE, [("fail", "pass")] * 3),
        (GROUP_SIZE, [("agent_timeout", "pass"), ("pass", "pass")]),
        (1, [("pass", "agent_answer")]),
    ]
    result = decide(units, -0.1)
    expected = decide_paired_difference(
        [PairedUnit(3, 3, 3), PairedUnit(3, 0, 2), PairedUnit(1, -1, -1)],
        independence_declared=True,
        threshold=-0.1,
        error_per_direction=LARGEST_ERROR,
        exact_upper=exact_upper,
    )
    assert result.decision == expected
    assert result.units == (PairedUnit(3, 3, 3), PairedUnit(3, 0, 2), PairedUnit(1, -1, -1))


@pytest.mark.parametrize("reason", FAILED_SLOT_REASONS)
def test_each_reason_gives_a_notice_when_the_state_depends_on_its_slots(reason: str) -> None:
    """Twenty cases at 0.05: nine improved cases are at or above, and six are not."""
    depends = decide(cases((reason, "pass", 3), ("fail", "pass", 6), ("pass", "pass", 11)))
    assert depends.decision.state == "at_or_above"
    assert depends.state_with_failed_baseline_missing == "withheld"
    assert depends.baseline_failure_notice is True
    assert depends.failed_baseline_slots == 3  # noqa: PLR2004
    assert depends.failed_baseline_slots_by_reason() == dict.fromkeys(FAILED_SLOT_REASONS, 0) | {
        reason: 3
    }
    stays = decide(cases((reason, "pass", 1), ("fail", "pass", 12), ("pass", "pass", 7)))
    assert stays.decision.state == "at_or_above"
    assert stays.state_with_failed_baseline_missing == "at_or_above"
    assert stays.baseline_failure_notice is False
    assert stays.failed_baseline_slots == 1


def test_the_second_calculation_changes_only_the_failed_baseline_slots() -> None:
    units = cases(("agent_budget", "pass", 2), ("agent_build", "fail", 1), ("fail", "pass", 17))
    result = decide(units)
    second = result.decision_with_failed_baseline_missing
    assert second is not None
    changed = cases(("missing", "pass", 2), ("missing", "fail", 1), ("fail", "pass", 17))
    assert second == decide(changed).decision
    assert second.lower is not None and result.decision.lower is not None
    assert second.lower < result.decision.lower
    assert second.upper == result.decision.upper
    assert second.planned_cases == result.decision.planned_cases
    assert second.independent_units == result.decision.independent_units


def test_the_notice_does_not_change_the_first_result() -> None:
    failed = cases(("agent_timeout", "pass", 3), ("fail", "pass", 6), ("pass", "pass", 11))
    with_reason = decide(failed)
    plain = decide(cases(("fail", "pass", 9), ("pass", "pass", 11)))
    assert with_reason.baseline_failure_notice is True
    assert with_reason.decision == plain.decision
    assert plain.decision_with_failed_baseline_missing is None
    assert plain.baseline_failure_notice is False
    assert plain.failed_baseline_slots == 0


def test_a_first_state_that_is_not_at_or_above_has_no_second_calculation() -> None:
    few = cases(("agent_timeout", "pass", 2), ("fail", "pass", 2), ("pass", "pass", 16))
    withheld = decide(few)
    below = decide(cases(("agent_timeout", "fail", 2), ("pass", "fail", 18)))
    undeclared = decide(cases(("agent_timeout", "pass", 3), ("fail", "pass", 17)), declared=None)
    for result, state in ((withheld, "withheld"), (below, "below"), (undeclared, "withheld")):
        assert result.decision.state == state
        assert result.failed_baseline_slots > 0
        assert result.decision_with_failed_baseline_missing is None
        assert result.state_with_failed_baseline_missing is None
        assert result.baseline_failure_notice is False


def test_a_reason_outside_the_list_is_a_missing_outcome_and_gives_no_notice() -> None:
    """The first calculation already takes the worst case of a missing baseline outcome."""
    rest = (("fail", "pass", 12), ("pass", "pass", 5))
    outside = decide(cases(("infrastructure", "pass", 3), *rest))
    missing = decide(cases(("missing", "pass", 3), *rest))
    assert outside.decision == missing.decision
    assert outside.failed_baseline_slots == 0
    assert outside.decision_with_failed_baseline_missing is None
    assert outside.baseline_failure_notice is False
    listed = decide(cases(("agent_timeout", "pass", 3), *rest))
    assert listed.decision_with_failed_baseline_missing == outside.decision


def test_groups_with_failed_baseline_slots_get_the_notice() -> None:
    """Ten groups of three cases improve. Each has one failed baseline slot."""
    improved = [("fail", "pass")] * GROUP_SIZE
    failed = [("agent_build", "pass"), ("fail", "pass"), ("fail", "pass")]
    depends = decide([(GROUP_SIZE, failed)] * 10)
    assert depends.decision.state == "at_or_above"
    assert depends.decision == decide([(GROUP_SIZE, improved)] * 10).decision
    assert depends.state_with_failed_baseline_missing == "withheld"
    assert depends.baseline_failure_notice is True
    assert depends.failed_baseline_slots == 10  # noqa: PLR2004
    stays = decide([(GROUP_SIZE, failed)] + [(GROUP_SIZE, improved)] * 29)
    assert stays.state_with_failed_baseline_missing == "at_or_above"
    assert stays.baseline_failure_notice is False


def test_a_failed_or_missing_slot_never_helps_the_candidate() -> None:
    """Change one recorded outcome to a reason. The lower bound that counts does not rise.

    A failed baseline slot can raise the first bound. Then the second calculation counts.
    """
    recorded = cases(
        ("fail", "pass", 9), ("pass", "pass", 6), ("pass", "fail", 2), ("fail", "fail", 3)
    )
    start = decide(recorded, -MARGIN).decision
    assert start.state == "at_or_above" and start.lower is not None
    for index, arm, reason in itertools.product(
        (0, 9, 15, 17), (0, 1), (*FAILED_SLOT_REASONS, "infrastructure")
    ):
        pair = list(recorded[index][1][0])
        pair[arm] = reason
        units = [*recorded[:index], (1, [(pair[0], pair[1])]), *recorded[index + 1 :]]
        result = decide(units, -MARGIN)
        counts = result.decision
        if arm == 0 and reason in FAILED_SLOT_REASONS:
            assert result.decision.lower is not None
            assert result.decision.lower >= start.lower
            assert result.decision_with_failed_baseline_missing is not None
            counts = result.decision_with_failed_baseline_missing
        else:
            assert result.decision_with_failed_baseline_missing is None
        assert counts.lower is not None
        assert counts.lower <= start.lower


@pytest.mark.parametrize("before", SLOTS)
@pytest.mark.parametrize("after", SLOTS)
def test_no_reason_gives_a_case_a_higher_smallest_change_than_its_recorded_outcomes(
    before: str, after: str
) -> None:
    """A reason in the place of `pass` or `fail` is not better for the candidate."""
    if {before, after} & {"pass", "fail"}:
        return
    for baseline, candidate in itertools.product(("pass", "fail"), repeat=2):
        recorded = paired_unit(1, [(baseline, candidate)]).lowest
        for pair in ((before, candidate), (baseline, after), (before, after)):
            assert paired_unit(1, [pair], failed_baseline_missing=True).lowest <= recorded


@pytest.mark.parametrize("error", (DECISION_ERROR, LARGEST_ERROR))
def test_the_two_permitted_error_values_give_their_own_bounds(error: float) -> None:
    units = cases(("fail", "pass", 9), ("pass", "pass", 11))
    result = decide(units, error=error)
    assert result.decision.error_per_direction == error
    assert result.decision.state == ("at_or_above" if error == LARGEST_ERROR else "withheld")
