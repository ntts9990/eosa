"""Compare a planned candidate with baseline and an optional fixed control."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from typing import cast

from eosa.instrument.evidence.common_paired import ArmValue
from eosa.instrument.evidence.statistics_case_groups import CaseGroups
from eosa.instrument.evidence.statistics_cluster_paired import (
    ClusterPolicy,
    compute_cluster_paired,
)

NOMINAL_ALPHA = 0.05
TRANSCRIBED_JUDGMENT = "external_judgment_transcribed"
COMPARISON_ARMS = {
    "candidate_vs_baseline": ("baseline", "candidate"),
    "candidate_vs_control": ("control", "candidate"),
}


def uses_transcribed_judgment(name: str, slot_issues: Mapping[str, object]) -> bool:
    """Return whether an arm of one comparison reports a judgment made elsewhere."""
    return any(
        cast(int, slot_issues.get(f"{arm}:{TRANSCRIBED_JUDGMENT}", 0)) > 0
        for arm in COMPARISON_ARMS[name]
    )


def resolve_final_decision(
    state: str,
    reason: str | None,
    statistical_decision: str,
    split: str,
    budget_claim: Mapping[str, object],
    *,
    transcribed: bool,
) -> tuple[str, str | None]:
    """Apply one decision table to emitted and independently read reports."""
    if state != "measured":
        return "withheld", reason
    if split != "confirm":
        return "exploratory", "exploratory_split"
    if transcribed:
        return "withheld", TRANSCRIBED_JUDGMENT
    if budget_claim["state"] != "reported_within_cap":
        return "withheld", cast(str | None, budget_claim["reason"])
    return statistical_decision, None


def _comparison(
    groups: CaseGroups, policy: ClusterPolicy, minimum_difference: float, *, simultaneous: bool
) -> dict[str, object]:
    measured = compute_cluster_paired(groups, policy)
    counts = cast(dict[str, object], measured["counts"])
    both_wrong = sum(case.baseline.value == case.candidate.value == 0 for case in groups.data.cases)
    interval = measured["interval"]
    if interval is None:
        return {
            "state": "not_measured",
            "reason": measured["reason"],
            "effect": measured["effect"],
            "interval_95": None,
            "simultaneous_interval": None,
            "decision": "withheld",
            "equivalent": False,
            "counts": counts,
            "both_wrong": both_wrong,
        }
    adjusted = (
        compute_cluster_paired(
            groups,
            replace(
                policy, resampling=replace(policy.resampling, alpha=policy.resampling.alpha / 2)
            ),
        )["interval"]
        if simultaneous
        else interval
    )
    bound = cast(dict[str, object], adjusted)
    return {
        "state": "measured",
        "reason": None,
        "effect": measured["effect"],
        "interval_95": interval,
        "simultaneous_interval": adjusted,
        "decision": "supported"
        if cast(float, bound["low"]) > minimum_difference
        else "not_supported",
        "equivalent": False,
        "counts": counts,
        "both_wrong": both_wrong,
    }


def compare_three_arms(
    groups: CaseGroups,
    policy: ClusterPolicy,
    controls: Mapping[str, ArmValue] | None,
    *,
    minimum_difference: float,
) -> dict[str, object]:
    """Use the same case weights and cluster draws for both planned comparisons.

    The caller validates the declaration, source claims, and optional control slots.
    A planned control uses a two-comparison Bonferroni family even if one contrast
    is unavailable. Repeats never enter this primary-repeat calculation.
    """
    if type(minimum_difference) not in (int, float) or not 0 <= minimum_difference < 1:
        raise ValueError("INVALID_MINIMUM_DIFFERENCE")
    if policy.resampling.alpha != NOMINAL_ALPHA:
        raise ValueError("EXPECTED_95_PERCENT_POLICY")
    simultaneous = controls is not None
    baseline = _comparison(groups, policy, minimum_difference, simultaneous=simultaneous)
    if controls is None:
        control: dict[str, object] = {
            "state": "not_planned",
            "reason": "control_not_planned",
            "effect": None,
            "interval_95": None,
            "simultaneous_interval": None,
            "decision": "withheld",
            "equivalent": False,
            "counts": None,
            "both_wrong": None,
        }
    else:
        if set(controls) != {case.case_id for case in groups.data.cases}:
            raise ValueError("CONTROL_CASE_SET_MISMATCH")
        control_cases = tuple(
            replace(case, baseline=controls[case.case_id]) for case in groups.data.cases
        )
        control_groups = replace(groups, data=replace(groups.data, cases=control_cases))
        control = _comparison(control_groups, policy, minimum_difference, simultaneous=True)
    return {
        "comparisons": {
            "candidate_vs_baseline": baseline,
            "candidate_vs_control": control,
        },
        "minimum_difference": minimum_difference,
        "multiplicity": "bonferroni_two_comparisons" if simultaneous else "single_comparison",
        "resampling_unit": "case_group",
        "case_weight": "equal_per_case",
        "primary_repeat_index": 0,
    }
