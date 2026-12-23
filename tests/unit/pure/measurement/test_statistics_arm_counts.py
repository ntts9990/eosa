"""Compare the count check of the ledger with every cohort of two to four cases."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterator, Sequence
from itertools import combinations_with_replacement, product
from typing import Any

import pytest

from eosa.instrument.evidence.paired_sensitivity import missingness_bounds
from eosa.instrument.evidence.statistics_selection import parse_declaration
from eosa.instrument.evidence.statistics_synthesis import (
    StatisticsLedgerError,
    SuppliedResult,
    build_ledger,
)

type Cohort = Sequence[tuple[int | None, int | None]]
type Counts = tuple[int, int]

SHA = "sha256:" + "1" * 64
ARMS = ("baseline", "candidate")
CELLS = {(0, 0): "fail_fail", (0, 1): "fail_pass", (1, 0): "pass_fail", (1, 1): "pass_pass"}
OUTCOMES = (0, 1, None)
SHARED: dict[str, Any] = {
    "source": {"identity": SHA},
    "selection": {"stage": "held_out", "split": "confirm", "primary_repeat_index": 0},
}


def _cohorts() -> Iterator[Cohort]:
    """List the cohorts with the two complete pairs that the paired method needs."""
    cases = tuple(product(OUTCOMES, OUTCOMES))
    for size in range(2, 5):
        for cohort in combinations_with_replacement(cases, size):
            if sum(None not in case for case in cohort) >= 2:  # noqa: PLR2004
                yield cohort


def _paired(cohort: Cohort) -> dict[str, Any]:
    observed = [value for case in cohort for value in case if value is not None]
    cells = Counter(CELLS[case] for case in cohort if None not in case)  # type: ignore[index]
    measured = cells.total() == len(cohort)
    net = cells["fail_pass"] - cells["pass_fail"]
    return SHARED | {
        "schema": "goppi_eosa.paired_binary_common_report.v1",
        "policy": {"file_sha256": SHA},
        "result": {
            "state": "measured" if measured else "not_measured",
            "effect": net / len(cohort) if measured else None,
            "direction": ("zero", "positive", "negative")[(net > 0) - (net < 0)]
            if measured else None,
            "counts": {
                "planned_cases": len(cohort), "complete_cases": cells.total(),
                "planned_slots": 2 * len(cohort),
                "observed_zero_slots": observed.count(0), "observed_one_slots": observed.count(1),
            },
            "transitions": {name: cells[name] for name in CELLS.values()},
        },
    }


def _bounds(cohort: Cohort) -> dict[str, Any]:
    limits = missingness_bounds(cohort)
    return SHARED | {
        "schema": "paired_missingness_bounds.v1",
        "counts": {
            "planned_cases": limits.planned_cases, "complete_cases": limits.complete_cases,
            "unavailable_slots": limits.unavailable_slots,
        },
        "bounds": {
            "lower_numerator": limits.lower_numerator, "upper_numerator": limits.upper_numerator,
            "denominator": limits.denominator, "lower": limits.lower, "upper": limits.upper,
        },
    }


def _rate(cohort: Cohort, arm: str, value: int, counts: Counts) -> dict[str, Any]:
    violations, missing = counts
    return SHARED | {
        "schema": "rare_violation_upper.v1",
        "policy": {"file_sha256": SHA, "arm": arm, "violation_value": value},
        "counts": {
            "planned_opportunities": len(cohort), "observed_violations": violations,
            "unavailable_opportunities": missing,
        },
    }


def _accepted(cohort: Cohort, results: Sequence[dict[str, Any]]) -> bool:
    missing = [sum(value is None for value in case) for case in cohort]
    source = {
        "schema": "statistics_selection_input.v1",
        "goals": ["compare_versions", "violation_rate"],
        "measurement": {"kind": "binary", "levels": None},
        "structure": {
            "arms": 2, "pairing": "paired_by_case", "unit_of_analysis": "case",
            "independent_units": True, "planned_inventory": True,
        },
        "counts": {
            "planned_cases": len(cohort), "complete_cases": missing.count(0),
            "unavailable_slots": sum(missing), "runs": 1, "judges": 1, "dimensions": 1,
            "agent_configs": 2,
        },
    }
    supplied = [SuppliedResult(row["schema"], row, SHA) for row in results]
    try:
        build_ledger(source, parse_declaration(source), SHA, supplied)
    except StatisticsLedgerError as exc:
        assert exc.code in ("PAIRED_COUNTS_MISMATCH", "DECLARATION_COUNTS_MISMATCH")
        return False
    return True


@pytest.mark.parametrize("arm", ARMS)
@pytest.mark.parametrize("value", (0, 1))
@pytest.mark.parametrize("bounded", (True, False))
def test_the_ledger_accepts_exactly_the_counts_that_a_cohort_can_give(
    arm: str, value: int, bounded: bool
) -> None:
    """No true count is refused, and each accepted count is true for some cohort."""
    possible: dict[str, set[Counts]] = defaultdict(set)
    shown: dict[str, tuple[Cohort, list[dict[str, Any]]]] = {}
    for cohort in _cohorts():
        results = [_paired(cohort), *([_bounds(cohort)] if bounded else [])]
        key = repr(results)
        shown[key] = cohort, results
        outcomes = [case[ARMS.index(arm)] for case in cohort]
        possible[key].add((outcomes.count(value), outcomes.count(None)))
    for key, (cohort, results) in shown.items():
        accepted = {
            (violations, missing)
            for violations in range(len(cohort) + 1)
            for missing in range(len(cohort) + 1 - violations)
            if _accepted(cohort, [*results, _rate(cohort, arm, value, (violations, missing))])
        }
        assert accepted == possible[key]
        # The missingness bounds leave one count for each number of gaps, and not a range.
        assert not bounded or len(accepted) == len({missing for _, missing in accepted})


def test_the_bounds_and_the_paired_result_give_the_count_of_the_candidate() -> None:
    """Each gap is 0 for the candidate and 1 for the baseline in the lower numerator."""
    for cohort in _cohorts():
        baseline, candidate = zip(*cohort, strict=True)
        ones = _paired(cohort)["result"]["counts"]["observed_one_slots"]
        lower = _bounds(cohort)["bounds"]["lower_numerator"]
        assert 2 * candidate.count(1) == lower + baseline.count(None) + ones
