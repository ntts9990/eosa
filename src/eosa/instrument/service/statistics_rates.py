"""Exact and grouped interval projections for selected planned populations."""

from __future__ import annotations

from dataclasses import dataclass
from typing import cast

from eosa.instrument.evidence.statistics_blanks import RATE_NAMES, split_slice
from eosa.instrument.evidence.statistics_cluster_paired import (
    ClusterPolicy,
    cluster_ratio_percentiles,
)
from eosa.instrument.evidence.statistics_stratum import (
    Arm,
    CaseSlice,
    EventCounts,
    StratumError,
    count_events,
    independence_asserted,
)
from eosa.instrument.service.rare_violation import exact_interval, exact_upper_limit


@dataclass(frozen=True, slots=True)
class RateDesign:
    dependence: str
    independent_clusters: bool

    def assert_compatible(self, counted: EventCounts) -> None:
        if self.independent_cases and counted.clusters != counted.cases.planned_opportunities:
            raise StratumError("CASE_INDEPENDENCE_CONFLICTS_WITH_GROUPING")

    @property
    def clustered(self) -> bool:
        return self.dependence == "clustered"

    @property
    def independent_cases(self) -> bool:
        return self.dependence == "independent"


def bootstrap_interval(
    totals: tuple[tuple[int, int], ...], policy: ClusterPolicy | None, alpha: float,
) -> tuple[float, float] | None:
    if policy is None or sum(denominator > 0 for _, denominator in totals) < 2:  # noqa: PLR2004
        return None
    resampling = policy.resampling
    assumptions = dict(resampling.assumptions)
    if not all(assumptions[name] for name in
               ("independent_units", "fixed_sample", "pre_outcome_uniform_sampling")):
        return None
    if any(not any(totals[index][1] for index in row) for row in resampling.bootstrap_indices):
        return None
    return cluster_ratio_percentiles(totals, resampling.bootstrap_indices, alpha)


def rare_report(
    counted: EventCounts, design: RateDesign, confidence: float, policy: ClusterPolicy | None,
) -> dict[str, object]:
    design.assert_compatible(counted)
    population = counted.cases
    n = population.planned_opportunities
    events = population.observed_violations
    complete = population.unavailable_opportunities == 0
    exact_case = design.independent_cases and complete
    exact_cluster = design.clustered and design.independent_clusters and complete
    point = events / n if complete else None
    grouped_bootstrap = None
    if exact_cluster and 0 < events < n:
        interval = bootstrap_interval(counted.totals, policy, 2 * (1 - confidence))
        grouped_bootstrap = None if interval is None else interval[1]
    reference = exact_upper_limit(events, n, confidence=confidence) if complete else None
    cluster_point = counted.clusters_with_events / counted.clusters if complete else None
    measured = exact_case or exact_cluster
    # A missing outcome must not hide an assumption that nobody asserted.
    asserted = independence_asserted(design.dependence, design.independent_clusters)
    unmeasured = "unavailable_opportunities" if asserted else "independence_unasserted"
    return {
        "state": "measured" if measured else "not_measured",
        "reason": None if measured else unmeasured,
        "counts": {
            "planned_opportunities": n,
            "observed_opportunities": population.observed_opportunities,
            "unavailable_opportunities": population.unavailable_opportunities,
            "observed_violations": events,
            "worst_case_violations": population.worst_case_violations,
        },
        "case_rate": {
            "estimate": point,
            "exact_upper": reference if exact_case else None,
            "independent_case_reference_upper": reference if design.clustered else None,
            "cluster_bootstrap_upper": grouped_bootstrap,
            "upper_missing_as_violation": exact_upper_limit(
                population.worst_case_violations, n, confidence=confidence
            ) if design.independent_cases else None,
        },
        "cluster_prevalence": {
            "planned_clusters": counted.clusters,
            "clusters_with_events": counted.clusters_with_events,
            "clusters_with_unavailable": counted.clusters_with_unavailable,
            "clusters_with_possible_events": counted.clusters_with_possible_events,
            "estimate": cluster_point,
            "exact_upper": exact_upper_limit(
                counted.clusters_with_events, counted.clusters, confidence=confidence
            ) if exact_cluster else None,
            "upper_missing_as_violation": exact_upper_limit(
                counted.clusters_with_possible_events, counted.clusters, confidence=confidence,
            ) if design.clustered and design.independent_clusters else None,
        },
    }


def _renamed(block: object) -> dict[str, object]:
    rows = cast(dict[str, object], block)
    return {RATE_NAMES.get(key, key): value for key, value in rows.items()}


def split_rare_report(  # noqa: PLR0913 - the separate parts of one violation policy
    population: CaseSlice, arm: Arm, value: int, design: RateDesign, confidence: float,
    policy: ClusterPolicy | None,
) -> dict[str, object]:
    """Give the same rates with each endpoint failure as an observed failure.

    Every rate and limit uses the new count, so the limits and the cluster counts have other
    names than in `rare_report`, where an endpoint failure is an unavailable outcome.
    """
    counts, counted = split_slice(population, value)
    report = rare_report(count_events(counted, arm, value), design, confidence, policy)
    return report | {
        "counts": counts,
        "case_rate": _renamed(report["case_rate"]),
        "cluster_prevalence": _renamed(report["cluster_prevalence"]),
    }


def judge_arm(
    counted: EventCounts, design: RateDesign, confidence: float, policy: ClusterPolicy | None,
) -> dict[str, object]:
    design.assert_compatible(counted)
    population = counted.cases
    n = population.planned_opportunities
    correct = population.observed_violations
    complete = population.unavailable_opportunities == 0
    misses = sum(numerator < denominator for numerator, denominator in counted.totals)
    exact = grouped = cluster_miss_upper = None
    if complete and design.independent_cases:
        exact = exact_interval(correct, n, confidence)
    if complete and design.clustered and design.independent_clusters:
        if 0 < correct < n:
            interval = bootstrap_interval(counted.totals, policy, 1 - confidence)
            if interval is not None:
                grouped = {"low": interval[0], "high": interval[1]}
        cluster_miss_upper = exact_upper_limit(misses, counted.clusters, confidence=confidence)
    return {
        "estimate": correct / n if complete else None,
        "counts": {
            "correct": correct,
            "incorrect": population.observed_opportunities - correct,
            "unavailable": population.unavailable_opportunities,
            "planned": n,
        },
        "exact_case_interval": exact,
        "cluster_bootstrap_interval": grouped,
        "clusters_with_any_incorrect": misses if complete else None,
        "cluster_any_incorrect_upper": cluster_miss_upper,
    }
