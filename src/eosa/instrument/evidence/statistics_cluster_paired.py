"""Case-weighted paired effects and grouped resampling for declared clusters."""

from __future__ import annotations

import itertools
from dataclasses import dataclass
from typing import Final, cast

from eosa_core.canonical import content_digest

from eosa.instrument.evidence._resampling import sorted_linear_percentile
from eosa.instrument.evidence.common_paired import (
    CASE_ORDER,
    MAX_CASES,
    MAX_REPLICATES,
    CommonPairedError,
    CommonPolicy,
    parse_common_policy,
)
from eosa.instrument.evidence.common_paired import METHOD as CASE_METHOD
from eosa.instrument.evidence.common_paired import POLICY_SCHEMA as CASE_POLICY_SCHEMA
from eosa.instrument.evidence.statistics_case_groups import CaseGroups

POLICY_SCHEMA: Final = "paired_binary_cluster_policy.v1"
RESULT_SCHEMA: Final = "paired_binary_cluster_result.v1"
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
    observed = abs(sum(cluster_sums))
    supplied = policy.sign_vectors
    vectors = itertools.product((-1, 1), repeat=len(cluster_sums)) if supplied is None else supplied
    count = 2 ** len(cluster_sums) if supplied is None else len(supplied)
    extreme = sum(
        abs(sum(sign * change for sign, change in zip(row, cluster_sums, strict=True))) >= observed
        for row in vectors
    )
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


def _interval_reason(
    complete: int, planned: int, clusters: int, assumptions: dict[str, bool]
) -> str | None:
    if complete != planned:
        return "primary_unavailable"
    if clusters < _MIN_RESAMPLE_UNITS:
        return "no_between_cluster_resampling"
    if not assumptions["independent_units"]:
        return "independent_clusters_unasserted"
    if not assumptions["fixed_sample"]:
        return "fixed_sample_unasserted"
    if not assumptions["pre_outcome_uniform_sampling"]:
        return "pre_outcome_uniform_sampling_unasserted"
    return None


def compute_cluster_paired(
    groups: CaseGroups, policy: ClusterPolicy
) -> dict[str, object]:
    """Keep the complete-cohort effect, bootstrap interval and sign test separately available."""
    if len(groups.clusters) != policy.count:
        raise CommonPairedError("POLICY_CLUSTER_COUNT_MISMATCH")
    data = groups.data
    by_id = {case.case_id: case for case in data.cases}
    totals: list[tuple[int, int]] = []
    complete = unavailable = 0
    for cluster in groups.clusters:
        numerator = 0
        for case_id in cluster.case_ids:
            case = by_id[case_id]
            baseline, candidate = case.baseline.value, case.candidate.value
            unavailable += (baseline is None) + (candidate is None)
            if baseline is not None and candidate is not None:
                numerator += candidate - baseline
                complete += 1
        totals.append((numerator, len(cluster.case_ids)))
    planned = len(data.cases)
    matrix = policy.resampling
    assumptions = dict(matrix.assumptions)
    interval_reason = _interval_reason(complete, planned, policy.count, assumptions)
    interval = test = None
    test_reason = interval_reason
    if interval_reason is None:
        low, high = cluster_ratio_percentiles(tuple(totals), matrix.bootstrap_indices, matrix.alpha)
        interval = {
            "nominal_level": 1 - matrix.alpha,
            "low": low,
            "high": high,
            "replicates": len(matrix.bootstrap_indices),
        }
        if assumptions["sign_flip_invariance"]:
            test = _sign_flip(tuple(numerator for numerator, _ in totals), matrix)
        else:
            test_reason = "cluster_sign_flip_invariance_unasserted"
    sizes = [size for _, size in totals]
    effect = sum(numerator for numerator, _ in totals) / planned if complete == planned else None
    return {
        "schema": RESULT_SCHEMA,
        "method": METHOD,
        "state": "not_measured" if interval is None else "measured",
        "reason": interval_reason,
        "source": {"identity": groups.input_identity},
        "case_groups": {"content_digest": groups.content_digest},
        "policy": {"content_digest": policy.content_digest},
        "selection": {"stage": data.stage, "split": data.split, "primary_repeat_index": 0},
        "counts": {
            "planned_cases": planned,
            "complete_cases": complete,
            "unavailable_slots": unavailable,
            "clusters": len(totals),
            "additional_repeat_slots_excluded": data.additional_repeat_slots_excluded,
        },
        "cluster_unit": groups.cluster_unit,
        "cluster_sizes": {"min": min(sizes), "max": max(sizes)},
        "effect": effect,
        "interval": interval,
        "test": test,
        "test_reason": test_reason,
        "limitations": list(LIMITATIONS),
        "human_review": "required",
        "merge_authorized": False,
        "execution_authorized": False,
    }
