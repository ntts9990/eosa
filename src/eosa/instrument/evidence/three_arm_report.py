"""Bind a sealed three-arm declaration to common grouped paired evidence."""

from __future__ import annotations

import re
from typing import cast

from eosa_core.canonical import content_digest

from eosa.instrument.evidence.common_paired import (
    CASE_ORDER,
    MAX_WORK,
    CommonPairedError,
    CommonPolicy,
    parse_bootstrap_indices,
)
from eosa.instrument.evidence.statistics_case_groups import CaseGroupsError, bind_case_groups
from eosa.instrument.evidence.statistics_cluster_paired import ClusterPolicy
from eosa.instrument.evidence.three_arm_budget import (
    MAX_SAFE_INT,
    BudgetCap,
    BudgetError,
    assess_budget,
)
from eosa.instrument.evidence.three_arm_comparison import (
    COMPARISON_ARMS,
    compare_three_arms,
    resolve_final_decision,
    uses_transcribed_judgment,
)
from eosa.instrument.evidence.three_arm_input import (
    INVALID_RECORD_CODE,
    ThreeArmInputError,
    ThreeArmProjection,
    parse_three_arm_input,
)

DECLARATION_SCHEMA = "goppi_eosa.paired_binary_common_declaration.v2"
PARTITION_SCHEMA = "goppi_eosa.paired_binary_partition.v2"
RESULT_SCHEMA = "goppi_eosa.three_arm_comparison.v1"
NOMINAL_CONFIDENCE = 0.95
ARMS = ("baseline", "candidate", "control")


def _record(value: object, keys: set[str]) -> dict[str, object]:
    if type(value) is not dict:
        raise ThreeArmInputError(INVALID_RECORD_CODE)
    fields = cast(dict[str, object], value)
    if not keys <= fields.keys() or any(type(key) is not str for key in fields):
        raise ThreeArmInputError(INVALID_RECORD_CODE)
    return fields


def _exact(value: object, keys: set[str]) -> dict[str, object]:
    fields = _record(value, keys)
    if len(fields) != len(keys):
        raise ThreeArmInputError(INVALID_RECORD_CODE)
    return fields


def _planned(declaration: dict[str, object]) -> list[tuple[str, int, str]]:
    repeat_index = declaration["primary_repeat_index"]
    if (
        declaration["schema"] != DECLARATION_SCHEMA
        or type(repeat_index) is not int
        or repeat_index != 0
    ):
        raise ThreeArmInputError("INVALID_DECLARATION")
    arms = declaration["planned_arms"]
    if type(arms) is not list or cast(list[object], arms) not in (
        ["baseline", "candidate"],
        ["baseline", "candidate", "control"],
    ):
        raise ThreeArmInputError("INVALID_PLANNED_ARMS")
    raw = declaration["planned_slots"]
    rows = (
        [_exact(row, {"case_id", "repeat_id", "arm"}) for row in cast(list[object], raw)]
        if type(raw) is list
        else []
    )
    if not rows or any(
        (type(row["case_id"]), type(row["repeat_id"]), type(row["arm"])) != (str, int, str)
        for row in rows
    ):
        raise ThreeArmInputError("INVALID_PLANNED_SLOTS")
    slots = [
        (cast(str, row["case_id"]), cast(int, row["repeat_id"]), cast(str, row["arm"]))
        for row in rows
    ]
    if set(arm for _, _, arm in slots) != set(cast(list[str], arms)):
        raise ThreeArmInputError("PLANNED_ARMS_MISMATCH")
    primary_cases = {case for case, repeat, _ in slots if repeat == 0}
    if not primary_cases:
        raise ThreeArmInputError("PRIMARY_PLAN_INCOMPLETE")
    if any((case, 0, arm) not in slots for case in primary_cases for arm in cast(list[str], arms)):
        raise ThreeArmInputError("PRIMARY_PLAN_INCOMPLETE")
    return slots


def _partition(value: object) -> list[dict[str, object]]:
    fields = _record(value, {"clusters"})
    if set(fields) != {"clusters"}:
        raise ThreeArmInputError("INVALID_PARTITION")
    clusters = fields["clusters"]
    if type(clusters) is not list:
        raise ThreeArmInputError("INVALID_PARTITION")
    return [cast(dict[str, object], item) for item in cast(list[object], clusters)]


def _action_rates(  # noqa: C901, PLR0912
    case_claims: object, actions: dict[str, dict[str, str | None]], planned_arms: list[str]
) -> tuple[dict[str, object], dict[str, object]]:
    if type(case_claims) is not list:
        raise ThreeArmInputError("INVALID_CASE_DECLARATIONS")
    labels: dict[str, tuple[str, str | None]] = {}
    for item in cast(list[object], case_claims):
        row = _record(
            item,
            {
                "case_id",
                "expected_action",
                "opposite_action",
                "answer_digest",
                "instruction_digest",
                "verifier_digest",
            },
        )
        if any(
            type(row[key]) is not str
            or re.fullmatch(r"sha256:[0-9a-f]{64}", cast(str, row[key])) is None
            for key in ("answer_digest", "instruction_digest", "verifier_digest")
        ):
            raise ThreeArmInputError("INVALID_CASE_DIGEST")
        case_id, expected, opposite = row["case_id"], row["expected_action"], row["opposite_action"]
        if (
            type(case_id) is not str
            or type(expected) is not str
            or not expected
            or (opposite is not None and (type(opposite) is not str or not opposite))
            or (expected == "none" and opposite is not None)
            or (expected != "none" and opposite == expected)
            or case_id in labels
        ):
            raise ThreeArmInputError("INVALID_ACTION_DECLARATION")
        labels[case_id] = expected, opposite
    if labels.keys() != actions.keys():
        raise ThreeArmInputError("CASE_DECLARATION_MISMATCH")
    no_change: dict[str, object] = {}
    opposite_direction: dict[str, object] = {}
    for arm in planned_arms:
        for kind, target in (("unnecessary", no_change), ("opposite", opposite_direction)):
            numerator = denominator = missing = 0
            for case_id, (expected, opposite) in labels.items():
                eligible = expected == "none" if kind == "unnecessary" else opposite is not None
                if not eligible:
                    continue
                action = actions[case_id][arm]
                if action is None:
                    missing += 1
                    continue
                denominator += 1
                if action != "none" if kind == "unnecessary" else action == opposite:
                    numerator += 1
            target[arm] = {
                "state": "measured" if denominator else "not_measured",
                "reason": None if denominator else "no_observed_eligible_cases",
                "numerator": numerator,
                "denominator": denominator,
                "missing": missing,
                "rate": numerator / denominator if denominator else None,
            }
    return no_change, opposite_direction


def _policy(value: object, clusters: int) -> tuple[ClusterPolicy, float]:
    fields = _exact(
        value,
        {
            "seed",
            "resamples",
            "confidence",
            "simultaneous_method",
            "group_order",
            "bootstrap_indices",
            "generator",
            "independent_clusters",
            "fixed_sample",
            "pre_outcome_uniform_sampling",
        },
    )
    seed = fields["seed"]
    if (
        type(seed) is not int
        or not 0 <= seed <= MAX_SAFE_INT
        or fields["confidence"] != NOMINAL_CONFIDENCE
        or fields["simultaneous_method"] != "bonferroni"
        or fields["group_order"] != CASE_ORDER
        or type(fields["generator"]) is not str
        or not fields["generator"]
    ):
        raise ThreeArmInputError("INVALID_BOOTSTRAP_DECLARATION")
    assertions = (
        ("independent_units", fields["independent_clusters"]),
        ("sign_flip_invariance", False),
        ("fixed_sample", fields["fixed_sample"]),
        ("pre_outcome_uniform_sampling", fields["pre_outcome_uniform_sampling"]),
    )
    if any(type(value) is not bool for _, value in assertions):
        raise ThreeArmInputError("INVALID_BOOTSTRAP_ASSUMPTION")
    count = fields["resamples"]
    if type(count) is not int:
        raise ThreeArmInputError("INVALID_BOOTSTRAP_REPLICATES")
    try:
        indices = parse_bootstrap_indices(
            fields["bootstrap_indices"], units=clusters, replicates=count
        )
    except CommonPairedError as exc:
        raise ThreeArmInputError(exc.code) from exc
    return ClusterPolicy(
        clusters,
        CommonPolicy(0.05, cast(tuple[tuple[str, bool], ...], assertions), indices, None, MAX_WORK),
        content_digest(fields),
    ), cast(float, fields["confidence"])


def _control_rule(value: object, *, planned: bool) -> None:
    """Require one complete rule for a planned control, and null without a control."""
    if planned:
        rule = _exact(value, {"rule_id", "version", "rule_source"})
        valid = all(type(item) is str and item for item in rule.values())
    else:
        valid = value is None
    if not valid:
        raise ThreeArmInputError("INVALID_CONTROL_RULE")


def _budget_cap(declaration: dict[str, object]) -> BudgetCap | None:
    if "budget_cap" not in declaration:
        return None
    fields = _exact(declaration["budget_cap"], {"scope", "duration_ms", "cost_usd"})
    return BudgetCap(
        cast(str, fields["scope"]),
        cast(int, fields["duration_ms"]),
        cast(int | float, fields["cost_usd"]),
    )


def _budget_result(declaration: dict[str, object], source: ThreeArmProjection) -> dict[str, object]:
    cap = _budget_cap(declaration)
    try:
        budget = assess_budget(
            cap,
            source.budget_slots,
            planned_arms=tuple(cast(list[str], declaration["planned_arms"])),
        )
    except BudgetError as exc:
        raise ThreeArmInputError(str(exc)) from exc
    budget_rows = {
        (cast(str, row["case_id"]), cast(int, row["repeat_id"]), cast(str, row["arm"])): cast(
            str, row["state"]
        )
        for row in cast(list[dict[str, object]], budget["slots"])
    }
    for key, claimed in source.budget_state_claims.items():
        if cap is not None and claimed is None:
            raise ThreeArmInputError("BUDGET_STATE_REQUIRED")
        if cap is not None and not source.budget_metadata_claims[key]:
            raise ThreeArmInputError("BUDGET_METADATA_REQUIRED")
        if claimed is not None and claimed != budget_rows[key]:
            raise ThreeArmInputError("BUDGET_STATE_MISMATCH")
    return budget


def _resolve_decisions(
    comparisons: dict[str, dict[str, object]],
    budget: dict[str, object],
    source: ThreeArmProjection,
) -> None:
    budget_claims = cast(dict[str, dict[str, object]], budget["comparisons"])
    for name, arms in COMPARISON_ARMS.items():
        comparison = comparisons[name]
        for issue in (
            "duplicate_slot",
            "condition_mismatch",
            "condition_unreported",
            "missing_planned_slot",
        ):
            if comparison["state"] == "not_measured" and any(
                source.slot_issues.get(f"{arm}:{issue}", 0) for arm in arms
            ):
                comparison["reason"] = issue
                break
        comparison["statistical_decision"] = comparison["decision"]
        comparison["decision"], comparison["decision_reason"] = resolve_final_decision(
            cast(str, comparison["state"]),
            cast(str | None, comparison["reason"]),
            cast(str, comparison["statistical_decision"]),
            source.primary.split,
            budget_claims[name],
            transcribed=uses_transcribed_judgment(name, source.slot_issues),
        )


def evaluate_three_arm_v2(  # noqa: C901, PLR0912, PLR0913
    document: object,
    declaration_document: object,
    partition_document: object,
    sidecar_document: object,
    *,
    input_identity: str,
    declaration_digest: str,
    partition_digest: str,
) -> dict[str, object]:
    """Project and compare planned primary slots from byte-bound source claims."""
    declaration = _record(
        declaration_document,
        {
            "schema",
            "planned_arms",
            "primary_repeat_index",
            "planned_slots",
            "partition_digest",
            "minimum_difference",
            "bootstrap",
            "cases",
            "arm_identities",
            "control_rule",
            "policy",
            "multiple_comparison",
            "stage",
            "split",
            "verifier_profile",
            "runner",
        },
    )
    if declaration["multiple_comparison"] != "bonferroni_for_joint_claim":
        raise ThreeArmInputError("INVALID_MULTIPLE_COMPARISON")
    if declaration["partition_digest"] != partition_digest:
        raise ThreeArmInputError("PARTITION_BINDING_MISMATCH")
    planned = _planned(declaration)
    minimum = declaration["minimum_difference"]
    if type(minimum) not in (int, float) or not 0 <= cast(float, minimum) < 1:
        raise ThreeArmInputError("INVALID_MINIMUM_DIFFERENCE")
    minimum = float(cast(float, minimum))
    _record(declaration["runner"], set())
    policy_claim = _record(declaration["policy"], {"invariant_expected"})
    retry_limit = policy_claim.get("max_infra_retries")
    if type(retry_limit) is not int:
        raise ThreeArmInputError("INVALID_DECLARED_RETRY_LIMIT")
    mismatch_rule = policy_claim.get("invariant_mismatch", "record")
    if mismatch_rule not in ("record", "exclude"):
        raise ThreeArmInputError("INVALID_DECLARED_MISMATCH_RULE")
    identities = _record(
        declaration["arm_identities"], set(cast(list[str], declaration["planned_arms"]))
    )
    if set(identities) != set(cast(list[str], declaration["planned_arms"])):
        raise ThreeArmInputError("INVALID_ARM_IDENTITIES")
    # A result file names its arm by the value alone, so the kind cannot separate two arms.
    values: set[object] = set()
    for identity in identities.values():
        item = _record(identity, {"kind", "value"})
        if (type(item["kind"]), type(item["value"])) != (str, str) or item["value"] in values:
            raise ThreeArmInputError("INVALID_ARM_IDENTITIES")
        values.add(item["value"])
    _control_rule(declaration["control_rule"], planned="control" in identities)
    source = parse_three_arm_input(
        document,
        planned,
        expected_digest=declaration_digest,
        verifier_profile=cast(str, declaration["verifier_profile"]),
        expected_condition=cast(str | None, policy_claim["invariant_expected"]),
        expected_retries=retry_limit,
        exclude_mismatch=mismatch_rule == "exclude",
        stage=cast(str, declaration["stage"]),
        split=cast(str, declaration["split"]),
    )
    clusters = _partition(partition_document)
    sidecar = _exact(
        sidecar_document,
        {
            "schema",
            "partition_digest",
            "input_identity",
            "clusters",
        },
    )
    if (
        sidecar["schema"] != PARTITION_SCHEMA
        or sidecar["partition_digest"] != partition_digest
        or sidecar["input_identity"] != input_identity
        or sidecar["clusters"] != clusters
    ):
        raise ThreeArmInputError("SIDECAR_BINDING_MISMATCH")
    try:
        groups = bind_case_groups(
            {
                "schema": "statistics_case_groups.v1",
                "input_identity": "sha256:" + input_identity,
                "cluster_unit": "operator_declared",
                "clusters": clusters,
            },
            source.primary,
            "sha256:" + input_identity,
        )
    except CaseGroupsError as exc:
        raise ThreeArmInputError(str(exc)) from exc
    policy, confidence = _policy(declaration["bootstrap"], len(groups.clusters))
    budget = _budget_result(declaration, source)
    compared = compare_three_arms(groups, policy, source.controls, minimum_difference=minimum)
    comparisons = cast(dict[str, dict[str, object]], compared["comparisons"])
    _resolve_decisions(comparisons, budget, source)
    no_change, opposite_direction = _action_rates(
        declaration["cases"],
        source.primary_actions,
        cast(list[str], declaration["planned_arms"]),
    )
    return {
        "schema": RESULT_SCHEMA,
        "state": "measured"
        if any(row["state"] == "measured" for row in comparisons.values())
        else "not_measured",
        "input_identity": input_identity,
        "external_input_identity_checked": False,
        "condition_digest": declaration_digest,
        "partition_digest": partition_digest,
        "policy_digest": policy.content_digest,
        "comparisons": comparisons,
        "minimum_difference": minimum,
        "nominal_confidence": confidence,
        "simultaneous_method": compared["multiplicity"],
        "resampling_unit": compared["resampling_unit"],
        "case_weight": compared["case_weight"],
        "primary_repeat_index": 0,
        "population": {
            "planned_cases": len(source.primary.cases),
            "planned_primary_slots": len(source.primary.cases)
            * len(cast(list[str], declaration["planned_arms"])),
            "planned_slots": len(planned),
            "groups": len(groups.clusters),
        },
        "slot_issues": source.slot_issues,
        "repeat_agreement": source.repeat_agreement,
        "budget": budget,
        "unnecessary_action_rate": no_change,
        "opposite_direction_error_rate": opposite_direction,
        "scope": {
            "stage": source.primary.stage,
            "split": source.primary.split,
            "generalization": "limited_to_declared_partition",
        },
        "limitations": [
            "source_claims_unverified",
            "registration_time_not_verified",
            "bootstrap_generator_claim_not_replayed",
            "no_automatic_approval",
        ],
    }
