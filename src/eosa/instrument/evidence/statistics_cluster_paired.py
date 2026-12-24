"""Case-weighted paired effects and grouped resampling for declared clusters."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final, cast

from eosa_core.canonical import content_digest

from eosa.instrument.evidence._resampling import sign_flip_extremes, sorted_linear_percentile
from eosa.instrument.evidence.common_paired import (
    CASE_ORDER,
    MAX_CASES,
    MAX_REPLICATES,
    Case,
    CommonPairedError,
    CommonPolicy,
    parse_common_policy,
)
from eosa.instrument.evidence.common_paired import METHOD as CASE_METHOD
from eosa.instrument.evidence.common_paired import POLICY_SCHEMA as CASE_POLICY_SCHEMA
from eosa.instrument.evidence.statistics_case_groups import CaseGroups

POLICY_SCHEMA: Final = "paired_binary_cluster_policy.v1"
RESULT_SCHEMA: Final = "paired_binary_cluster_result.v1"
# Only a result with two or more reasons has these versions.
REASONS_RESULT_SCHEMA: Final = "paired_binary_cluster_result.v2"
REASONS_REPORT_SCHEMA: Final = "paired_binary_cluster_report.v2"
METHOD: Final = "paired_cluster_ratio_percentile_sign_flip.v1"
# A single observed cluster has no between-cluster variation to resample.
_MIN_RESAMPLE_UNITS: Final = 2

LIMITATIONS: Final = (
    "groups_and_assumptions_operator_declared",
    "registration_time_not_verified",
    "interval_coverage_not_established_for_design",
    "no_approval_authority",
)


@dataclass(frozen=True, slots=True)
class ClusterPolicy:
    count: int
    resampling: CommonPolicy
    content_digest: str


def _check_widths(policy: dict[str, object], clusters: int) -> None:
    for field, reason in (
        ("bootstrap_indices", "BOOTSTRAP_ROW_LENGTH_NOT_CLUSTER_COUNT"),
        ("sign_vectors", "SIGN_ROW_LENGTH_NOT_CLUSTER_COUNT"),
    ):
        raw = policy.get(field)
        if type(raw) is not list:
            continue
        matrix = cast(list[object], raw)
        if len(matrix) <= MAX_REPLICATES and any(
            type(row) is list and len(cast(list[object], row)) != clusters for row in matrix
        ):
            raise CommonPairedError(reason)


def parse_cluster_policy(document: object, clusters: int) -> ClusterPolicy:
    """Admit explicit K-wide resamples with the same work and index rules as the case method."""
    if type(clusters) is not int or not 1 <= clusters <= MAX_CASES:
        raise CommonPairedError("INVALID_CLUSTER_COUNT")
    if type(document) is not dict:
        raise CommonPairedError("INVALID_CLUSTER_POLICY")
    original = cast(dict[str, object], document)
    supplied = dict(original)
    if (
        supplied.get("schema") != POLICY_SCHEMA
        or supplied.get("method") != METHOD
        or supplied.pop("cluster_order", None) != CASE_ORDER
        or {"case_order", "independent_units", "sign_flip_invariance"} & supplied.keys()
    ):
        raise CommonPairedError("INVALID_CLUSTER_POLICY")
    _check_widths(supplied, clusters)
    independence = supplied.pop("independent_clusters", None)
    invariance = supplied.pop("cluster_sign_flip_invariance", None)
    case_form = supplied | {
        "schema": CASE_POLICY_SCHEMA,
        "method": CASE_METHOD,
        "case_order": CASE_ORDER,
        "independent_units": independence,
        "sign_flip_invariance": invariance,
    }
    resampling = parse_common_policy(case_form, clusters)
    return ClusterPolicy(clusters, resampling, content_digest(original))


def cluster_ratio_percentiles(
    cluster_totals: tuple[tuple[int, int], ...],
    indices: tuple[tuple[int, ...], ...],
    alpha: float,
) -> tuple[float, float]:
    """Sum numerators and denominators over cluster draws, then take linear percentiles."""
    samples: list[float] = []
    for row in indices:
        numerator = sum(cluster_totals[index][0] for index in row)
        denominator = sum(cluster_totals[index][1] for index in row)
        samples.append(numerator / denominator)
    samples.sort()
    return sorted_linear_percentile(samples, alpha / 2), sorted_linear_percentile(
        samples, 1 - alpha / 2
    )


def _sign_flip(cluster_sums: tuple[int, ...], policy: CommonPolicy) -> dict[str, object]:
    supplied = policy.sign_vectors
    extreme, count = sign_flip_extremes(cluster_sums, supplied)
    nonzero_clusters = sum(change != 0 for change in cluster_sums)
    smallest = 2 ** (1 - nonzero_clusters) if nonzero_clusters else 1.0
    return {
        "mode": "exact" if supplied is None else "supplied_monte_carlo",
        "total": count,
        "extreme": extreme,
        "p_value": extreme / count if supplied is None else (extreme + 1) / (count + 1),
        "smallest_reachable_p": smallest if supplied is None else None,
        "monte_carlo_resolution_floor": None if supplied is None else 1 / (count + 1),
    }


def _interval_reasons(
    complete: int, planned: int, clusters: int, assumptions: dict[str, bool]
) -> list[str]:
    """List every reason that blocks the interval. Each of them also blocks the test."""
    blocked = (
        ("primary_unavailable", complete != planned),
        ("no_between_cluster_resampling", clusters < _MIN_RESAMPLE_UNITS),
        ("independent_clusters_unasserted", not assumptions["independent_units"]),
        ("fixed_sample_unasserted", not assumptions["fixed_sample"]),
        (
            "pre_outcome_uniform_sampling_unasserted",
            not assumptions["pre_outcome_uniform_sampling"],
        ),
    )
    return [reason for reason, applies in blocked if applies]


def cluster_totals(units: Sequence[Sequence[Case]]) -> tuple[tuple[int, int], ...]:
    """Sum the differences of the complete pairs of each cluster, beside its planned cases."""
    return tuple(
        (
            sum(
                case.candidate.value - case.baseline.value
                for case in unit
                if case.baseline.value is not None and case.candidate.value is not None
            ),
            len(unit),
        )
        for unit in units
    )


def cluster_counts(units: Sequence[Sequence[Case]], excluded: int) -> dict[str, object]:
    """Give the numbers of a grouped result that need no assumption and no resampling."""
    complete = unavailable = 0
    for unit in units:
        for case in unit:
            absent = (case.baseline.value is None) + (case.candidate.value is None)
            unavailable += absent
            complete += not absent
    totals = cluster_totals(units)
    sizes = [size for _, size in totals]
    planned = sum(sizes)
    return {
        "counts": {
            "planned_cases": planned,
            "complete_cases": complete,
            "unavailable_slots": unavailable,
            "clusters": len(totals),
            "additional_repeat_slots_excluded": excluded,
        },
        "cluster_sizes": {"min": min(sizes), "max": max(sizes)},
        "effect": (
            sum(numerator for numerator, _ in totals) / planned if complete == planned else None
        ),
    }


def compute_cluster_paired(
    groups: CaseGroups, policy: ClusterPolicy
) -> dict[str, object]:
    """Keep the complete-cohort effect, bootstrap interval and sign test separately available."""
    if len(groups.clusters) != policy.count:
        raise CommonPairedError("POLICY_CLUSTER_COUNT_MISMATCH")
    data = groups.data
    by_id = {case.case_id: case for case in data.cases}
    units = tuple(
        tuple(by_id[case_id] for case_id in cluster.case_ids) for cluster in groups.clusters
    )
    totals = cluster_totals(units)
    counted = cluster_counts(units, data.additional_repeat_slots_excluded)
    counts = cast(dict[str, int], counted["counts"])
    complete = counts["complete_cases"]
    planned = len(data.cases)
    matrix = policy.resampling
    assumptions = dict(matrix.assumptions)
    reasons = _interval_reasons(complete, planned, policy.count, assumptions)
    test_reasons = list(reasons)
    if not assumptions["sign_flip_invariance"]:
        test_reasons.append("cluster_sign_flip_invariance_unasserted")
    interval = test = None
    if not reasons:
        low, high = cluster_ratio_percentiles(totals, matrix.bootstrap_indices, matrix.alpha)
        interval = {
            "nominal_level": 1 - matrix.alpha,
            "low": low,
            "high": high,
            "replicates": len(matrix.bootstrap_indices),
        }
        if not test_reasons:
            test = _sign_flip(tuple(numerator for numerator, _ in totals), matrix)
    result: dict[str, object] = {
        "schema": RESULT_SCHEMA,
        "method": METHOD,
        "state": "not_measured" if interval is None else "measured",
        "reason": reasons[0] if reasons else None,
        "source": {"identity": groups.input_identity},
        "case_groups": {"content_digest": groups.content_digest},
        "policy": {"content_digest": policy.content_digest},
        "selection": {"stage": data.stage, "split": data.split, "primary_repeat_index": 0},
        "counts": counted["counts"],
        "cluster_unit": groups.cluster_unit,
        "cluster_sizes": counted["cluster_sizes"],
        "effect": counted["effect"],
        "interval": interval,
        "test": test,
        "test_reason": test_reasons[0] if test_reasons else None,
        "limitations": list(LIMITATIONS),
        "human_review": "required",
        "merge_authorized": False,
        "execution_authorized": False,
    }
    if len(test_reasons) > 1:
        result |= {
            "schema": REASONS_RESULT_SCHEMA, "reasons": reasons, "test_reasons": test_reasons
        }
    return result
