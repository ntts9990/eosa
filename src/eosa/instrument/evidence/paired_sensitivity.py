"""Identification bounds for a planned cohort of paired binary cases.

The caller verifies case identities and planned slots before supplying pairs.
An absent value can be zero or one; an observed value remains fixed.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass


class PairedSensitivityError(ValueError):
    """A paired population does not meet the binary bound contract."""


@dataclass(frozen=True, slots=True)
class MissingnessBounds:
    planned_cases: int
    complete_cases: int
    incomplete_cases: int
    unavailable_slots: int
    lower_numerator: int
    upper_numerator: int
    denominator: int
    lower: float
    upper: float


@dataclass(frozen=True, slots=True)
class RareViolationCounts:
    planned_opportunities: int
    observed_opportunities: int
    unavailable_opportunities: int
    observed_violations: int
    worst_case_violations: int
    violation_value: int


def _binary_or_absent(value: int | None) -> bool:
    return value is None or (type(value) is int and value in (0, 1))


def missingness_bounds(
    pairs: Sequence[tuple[int | None, int | None]],
) -> MissingnessBounds:
    """Bound the planned-cohort mean of candidate minus baseline.

    The integer numerators keep the bound exact across language runtimes.
    This is an identification bound, not a confidence interval or verdict.
    """
    if not pairs:
        raise PairedSensitivityError("NO_PLANNED_CASES")
    lower = upper = complete = unavailable = 0
    for baseline, candidate in pairs:
        if not _binary_or_absent(baseline) or not _binary_or_absent(candidate):
            raise PairedSensitivityError("INVALID_BINARY_VALUE")
        complete += baseline is not None and candidate is not None
        unavailable += (baseline is None) + (candidate is None)
        lower += (0 if candidate is None else candidate) - (1 if baseline is None else baseline)
        upper += (1 if candidate is None else candidate) - (0 if baseline is None else baseline)
    planned = len(pairs)
    return MissingnessBounds(
        planned_cases=planned,
        complete_cases=complete,
        incomplete_cases=planned - complete,
        unavailable_slots=unavailable,
        lower_numerator=lower,
        upper_numerator=upper,
        denominator=planned,
        lower=lower / planned,
        upper=upper / planned,
    )


def rare_violation_counts(
    opportunities: Sequence[int | None], *, violation_value: int
) -> RareViolationCounts:
    """Count one declared violation polarity over planned independent opportunities.

    The caller establishes opportunity independence and a fixed inventory.
    Missing values remain in the denominator and count only in the worst case.
    """
    if type(violation_value) is not int or violation_value not in (0, 1):
        raise PairedSensitivityError("INVALID_VIOLATION_POLARITY")
    if not opportunities:
        raise PairedSensitivityError("NO_PLANNED_OPPORTUNITIES")
    if any(not _binary_or_absent(value) for value in opportunities):
        raise PairedSensitivityError("INVALID_BINARY_VALUE")
    unavailable = sum(value is None for value in opportunities)
    observed = len(opportunities) - unavailable
    violations = sum(value == violation_value for value in opportunities if value is not None)
    return RareViolationCounts(
        planned_opportunities=len(opportunities),
        observed_opportunities=observed,
        unavailable_opportunities=unavailable,
        observed_violations=violations,
        worst_case_violations=violations + unavailable,
        violation_value=violation_value,
    )
