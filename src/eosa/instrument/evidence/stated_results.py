"""Check that the results of version 2 of one paired input agree with its outcomes.

A comparison result has the outcomes of the planned cases. So each count of the other results of
the same input can be calculated again. A known-label result and a limit for one stratum count
only a part of the cases, and nobody can calculate them from the outcomes: the outcomes have no
name of a stratum.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import cast

from eosa.instrument.evidence.paired_outcomes import (
    PAIRED_INPUT,
    OutcomesError,
    Units,
    outcomes_agree,
    result_units,
)
from eosa.instrument.evidence.paired_sensitivity import missingness_bounds
from eosa.instrument.evidence.statistics_blanks import split_slice
from eosa.instrument.evidence.statistics_numbers import checked_integer
from eosa.instrument.evidence.statistics_stratum import Arm, CaseSlice, count_events


@dataclass(frozen=True, slots=True)
class StatedResults:
    """The results that come from one paired input. Each of them can be absent."""

    comparison: Mapping[str, object] | None
    bounds: Mapping[str, object] | None
    limits: Sequence[Mapping[str, object]]


def shared_input(documents: Sequence[Mapping[str, object]]) -> Mapping[str, object] | None:
    """Return what the results say about their input. Results that differ have no common input."""
    stated = [document.get(PAIRED_INPUT) for document in documents]
    if any(value != stated[0] for value in stated):
        raise OutcomesError("RESULT_PAIRED_INPUTS_MISMATCH")
    return cast(Mapping[str, object] | None, stated[0]) if stated else None


def _object(value: object) -> Mapping[str, object]:
    return cast(Mapping[str, object], value)


def _bounds_agree(units: Units, document: Mapping[str, object]) -> bool:
    again = missingness_bounds(
        [(case.baseline.value, case.candidate.value) for unit in units for case in unit]
    )
    counts, bounds = _object(document["counts"]), _object(document["bounds"])
    return (
        all(
            counts[name] == getattr(again, name)
            for name in (
                "planned_cases", "complete_cases", "incomplete_cases", "unavailable_slots"
            )
        )
        and all(
            bounds[name] == getattr(again, name)
            for name in ("lower_numerator", "upper_numerator", "denominator", "lower", "upper")
        )
    )


def _violation_value(document: Mapping[str, object]) -> int:
    try:
        return checked_integer(_object(document["policy"])["violation_value"], 0, 1)
    except ValueError as exc:
        raise OutcomesError("INVALID_VIOLATION_POLARITY") from exc


def _limit_agrees(units: Units, document: Mapping[str, object], value: int) -> bool:
    policy = _object(document["policy"])
    if policy.get("stratum") is not None:
        return True
    counts, counted = split_slice(CaseSlice(None, None, units), value)
    if counts != document["counts"]:
        return False
    if "cluster_prevalence" not in document:
        return True
    events = count_events(counted, cast(Arm, policy["arm"]), value)
    clusters = _object(document["cluster_prevalence"])
    return (
        clusters["planned_clusters"] == events.clusters
        and clusters["clusters_with_failures"] == events.clusters_with_events
        and clusters["clusters_with_blanks"] == events.clusters_with_unavailable
        and clusters["clusters_with_failures_or_blanks"] == events.clusters_with_possible_events
    )


def check_stated_results(results: StatedResults) -> None:
    """Calculate each count again from the outcomes, and refuse a result with another one."""
    limits = [(document, _violation_value(document)) for document in results.limits]
    for document, value in limits:
        bad = 0 if _object(document[PAIRED_INPUT])["one_means"] == "pass" else 1
        if value != bad:
            raise OutcomesError("OUTCOME_MEANING_MISMATCH")
    if results.comparison is None:
        return
    units = result_units(results.comparison)
    if (
        units is None
        or not outcomes_agree(results.comparison)
        or (results.bounds is not None and not _bounds_agree(units, results.bounds))
        or not all(_limit_agrees(units, document, value) for document, value in limits)
    ):
        raise OutcomesError("RESULT_OUTCOMES_MISMATCH")
