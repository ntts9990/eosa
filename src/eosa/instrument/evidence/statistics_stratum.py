"""Count planned stratum outcomes and any-event clusters from one bound paired input."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from eosa.instrument.evidence.common_paired import Case
from eosa.instrument.evidence.paired_sensitivity import RareViolationCounts, rare_violation_counts
from eosa.instrument.evidence.statistics_case_groups import CaseGroups

type Arm = Literal["baseline", "candidate"]
KNOWN_LABELS = ("known_good", "known_bad")


class StratumError(ValueError):
    """The operator's selected strata do not supply the requested populations."""


@dataclass(frozen=True, slots=True)
class CaseSlice:
    name: str | None
    label_source: str | None
    cluster_cases: tuple[tuple[Case, ...], ...]


@dataclass(frozen=True, slots=True)
class EventCounts:
    cases: RareViolationCounts
    clusters: int
    clusters_with_events: int
    clusters_with_unavailable: int
    clusters_with_possible_events: int
    totals: tuple[tuple[int, int], ...]


def independence_asserted(dependence: object, independent_clusters: object) -> bool:
    """Say if a policy asserts that its cases, or the clusters of its cases, are independent."""
    return dependence == "independent" or (
        dependence == "clustered" and independent_clusters is True
    )


def slice_cases(groups: CaseGroups, stratum: str | None) -> CaseSlice:
    """Keep the original cluster order, including clusters absent from this stratum."""
    cases = {case.case_id: case for case in groups.data.cases}
    if stratum is None:
        return CaseSlice(
            None, None,
            tuple(tuple(cases[case_id] for case_id in cluster.case_ids)
                  for cluster in groups.clusters),
        )
    for selected in groups.strata:
        if selected.name == stratum:
            eligible = set(selected.case_ids)
            return CaseSlice(
                selected.name, selected.label_source,
                tuple(tuple(cases[case_id] for case_id in cluster.case_ids if case_id in eligible)
                      for cluster in groups.clusters),
            )
    raise StratumError("UNDECLARED_STRATUM")


def _value(case: Case, arm: Arm) -> int | None:
    return (case.baseline if arm == "baseline" else case.candidate).value


def count_events(slice_: CaseSlice, arm: Arm, event_value: int) -> EventCounts:
    """Keep the case event rate and the cluster any-event proportion distinct."""
    population = tuple(_value(case, arm) for cases in slice_.cluster_cases for case in cases)
    case_counts = rare_violation_counts(population, violation_value=event_value)
    totals: list[tuple[int, int]] = []
    clusters = event_clusters = unavailable_clusters = possible_clusters = 0
    for cases in slice_.cluster_cases:
        observed = 0
        unavailable = 0
        for case in cases:
            value_ = _value(case, arm)
            observed += value_ == event_value
            unavailable += value_ is None
        totals.append((observed, len(cases)))
        clusters += bool(cases)
        event_clusters += observed > 0
        unavailable_clusters += unavailable > 0
        possible_clusters += observed > 0 or unavailable > 0
    return EventCounts(
        cases=case_counts,
        clusters=clusters,
        clusters_with_events=event_clusters,
        clusters_with_unavailable=unavailable_clusters,
        clusters_with_possible_events=possible_clusters,
        totals=tuple(totals),
    )


def both_wrong(slice_: CaseSlice, expected: int) -> int:
    """Count complete pairs where agreement is an error relative to the declared label."""
    return sum(
        case.baseline.value == case.candidate.value == 1 - expected
        for cases in slice_.cluster_cases
        for case in cases
    )
