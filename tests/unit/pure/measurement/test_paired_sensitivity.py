"""Independent completion enumeration for paired binary missingness bounds."""

from __future__ import annotations

import itertools
from fractions import Fraction

import pytest

from eosa.instrument.evidence.paired_sensitivity import (
    PairedSensitivityError,
    missingness_bounds,
    rare_violation_counts,
)


def _possible_differences(pair: tuple[int | None, int | None]) -> tuple[int, ...]:
    baseline, candidate = pair
    left = (0, 1) if baseline is None else (baseline,)
    right = (0, 1) if candidate is None else (candidate,)
    return tuple(
        candidate_value - baseline_value for baseline_value in left for candidate_value in right
    )


@pytest.mark.parametrize("pairs", list(itertools.product((0, 1, None), repeat=4)))
def test_bounds_match_all_binary_completions(pairs: tuple[int | None, ...]) -> None:
    joined = ((pairs[0], pairs[1]), (pairs[2], pairs[3]))
    expected = [
        sum(completion) for completion in itertools.product(*map(_possible_differences, joined))
    ]
    result = missingness_bounds(joined)
    assert result.planned_cases == len(joined)
    assert result.lower_numerator == min(expected)
    assert result.upper_numerator == max(expected)
    assert Fraction(result.lower_numerator, result.denominator) == Fraction(
        min(expected), len(joined)
    )
    assert Fraction(result.upper_numerator, result.denominator) == Fraction(
        max(expected), len(joined)
    )


def test_planned_cohort_preserves_observed_pair_and_counts_missing_slots() -> None:
    result = missingness_bounds(((0, 1), (None, 1), (1, None), (None, None)))
    assert (
        result.planned_cases,
        result.complete_cases,
        result.incomplete_cases,
        result.unavailable_slots,
    ) == (4, 1, 3, 4)
    assert (result.lower_numerator, result.upper_numerator) == (-1, 3)
    assert (result.lower, result.upper) == (-0.25, 0.75)


def test_held_out_missing_pair_keeps_observed_improvements() -> None:
    result = missingness_bounds(((0, 1),) * 11 + ((None, None),))
    assert (result.planned_cases, result.complete_cases, result.incomplete_cases) == (12, 11, 1)
    assert (result.lower_numerator, result.upper_numerator, result.denominator) == (10, 12, 12)


def test_empty_and_nonbinary_populations_are_refused() -> None:
    with pytest.raises(PairedSensitivityError, match="NO_PLANNED_CASES"):
        missingness_bounds(())
    with pytest.raises(PairedSensitivityError, match="INVALID_BINARY_VALUE"):
        missingness_bounds(((False, 1),))
    with pytest.raises(PairedSensitivityError, match="INVALID_BINARY_VALUE"):
        missingness_bounds(((0, 2),))


@pytest.mark.parametrize("violation_value", (0, 1))
def test_rare_violation_counts_keep_the_planned_denominator(violation_value: int) -> None:
    counts = rare_violation_counts((0, 1, None, 0), violation_value=violation_value)
    assert (
        counts.planned_opportunities,
        counts.observed_opportunities,
        counts.unavailable_opportunities,
    ) == (4, 3, 1)
    assert counts.observed_violations == (2 if violation_value == 0 else 1)
    assert counts.worst_case_violations == counts.observed_violations + 1
    assert counts.violation_value == violation_value


def test_rare_violation_refuses_implicit_polarity_and_nonbinary_values() -> None:
    for polarity in (None, True, 2):
        with pytest.raises(PairedSensitivityError, match="INVALID_VIOLATION_POLARITY"):
            rare_violation_counts((0, 1), violation_value=polarity)  # type: ignore[arg-type]
    with pytest.raises(PairedSensitivityError, match="NO_PLANNED_OPPORTUNITIES"):
        rare_violation_counts((), violation_value=1)
    with pytest.raises(PairedSensitivityError, match="INVALID_BINARY_VALUE"):
        rare_violation_counts((0, 2), violation_value=1)
