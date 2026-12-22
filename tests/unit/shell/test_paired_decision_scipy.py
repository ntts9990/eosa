"""Exact error of the paired decision for independent cases, with the SciPy limits."""

from __future__ import annotations

import math
from functools import cache
from pathlib import Path

import pytest
from _repo_paths import repo_root
from scipy.stats import binom

from eosa.instrument.evidence.paired_decision import (
    DECISION_ERROR,
    OUTWARD,
    PairedUnit,
    decide_paired_difference,
)
from eosa.instrument.service.rare_violation import exact_upper_limit

ROUNDING = 1e-9
NUISANCE_STEPS = 24
cached_upper = cache(exact_upper_limit)


def _state(cases: int, improved: int, regressed: int, margin: float) -> str:
    changes = [1] * improved + [-1] * regressed + [0] * (cases - improved - regressed)
    return decide_paired_difference(
        [PairedUnit(1, change, change) for change in changes],
        independence_declared=True,
        threshold=-margin,
        error_per_direction=DECISION_ERROR,
        exact_upper=cached_upper,
    ).state


@pytest.mark.parametrize("margin", (0.0, 0.05, 0.1, 0.2))
@pytest.mark.parametrize("cases", (2, 3, 6, 12, 20, 40))
def test_wrong_findings_stay_within_the_error_by_enumeration(cases: int, margin: float) -> None:
    """Sum the trinomial probability of each wrong outcome at the harm boundary.

    More regressions at a fixed improvement probability only lower the bounds, so the
    boundary has the largest error of every harmful state, and of every harmless state.
    """
    tables = [
        (improved, regressed, _state(cases, improved, regressed, margin))
        for improved in range(cases + 1)
        for regressed in range(cases + 1 - improved)
    ]
    for step in range(NUISANCE_STEPS + 1):
        improve = (1 - margin) / 2 * step / NUISANCE_STEPS
        regress = improve + margin
        same = max(0.0, 1 - improve - regress)
        wrong = {"at_or_above": 0.0, "below": 0.0, "withheld": 0.0}
        for improved, regressed, state in tables:
            wrong[state] += (
                math.comb(cases, improved)
                * math.comb(cases - improved, regressed)
                * improve**improved
                * regress**regressed
                * same ** (cases - improved - regressed)
            )
        assert wrong["at_or_above"] <= DECISION_ERROR + ROUNDING
        assert wrong["below"] <= DECISION_ERROR + ROUNDING


@pytest.mark.parametrize("margin, fewest", ((0.05, 86), (0.1, 42), (0.2, 20)))
def test_smallest_cohort_without_any_change_that_shows_no_harm(margin: float, fewest: int) -> None:
    assert _state(fewest, 0, 0, margin) == "at_or_above"
    assert _state(fewest - 1, 0, 0, margin) == "withheld"


@pytest.mark.parametrize("trials", (2, 20, 1000, 10000))
def test_the_solver_error_of_the_exact_limit_is_inside_the_outward_step(trials: int) -> None:
    error = -math.expm1(-DECISION_ERROR / 2)
    for events in {0, 1, trials // 10, trials // 2, trials - 1}:
        limit = exact_upper_limit(events, trials, confidence=1 - error)
        assert binom.cdf(events, trials, limit + OUTWARD) < error
        assert binom.cdf(events, trials, limit - OUTWARD) > error


def test_the_documented_call_gives_the_documented_decision() -> None:
    contract = repo_root(Path(__file__).resolve()) / "docs/contract/STATISTICS_LEDGER_V1.md"
    blocks = contract.read_text().split("```python\n")[1:]
    assert len(blocks) == 1
    exec(compile(blocks[0].split("```")[0], str(contract), "exec"), {})  # noqa: S102
