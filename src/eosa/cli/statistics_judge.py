"""Compare declared verifier decisions with two known-label strata."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import cast

from eosa.cli.evidence import ReportOutput, run_cli, usage_error
from eosa.cli.statistics_comparison_text import human_with_external
from eosa.cli.statistics_groups import group_binding, read_resampling
from eosa.cli.statistics_input import common_input_error, validated_file
from eosa.cli.statistics_paired import configure_source, read_grouped_input
from eosa.instrument.evidence.paired_outcomes import JUDGE_RESULT, stated
from eosa.instrument.evidence.statistics_numbers import checked_integer
from eosa.instrument.evidence.statistics_stratum import (
    KNOWN_LABELS,
    Arm,
    StratumError,
    both_wrong,
    count_events,
    slice_cases,
)
from eosa.instrument.service.rare_violation import RareViolationLimitError
from eosa.instrument.service.statistics_rates import RateDesign, judge_arm

POLICY_SCHEMA = "judge_validity_policy.v1"
RESULT_SCHEMA = "judge_validity_known_label.v1"
METHOD = "known_label_confusion.v1"


def configure(parser: argparse.ArgumentParser) -> None:
    parser.description = "Measure declared known-good and known-bad verifier outcomes."
    configure_source(parser)
    parser.add_argument("--groups", type=Path, required=True, metavar="FILE")
    parser.add_argument("--policy", type=Path, required=True, metavar="FILE")
    parser.add_argument("--cluster-policy", type=Path, metavar="FILE")
    parser.add_argument("--json", action="store_true")


def produce(args: argparse.Namespace) -> dict[str, object]:
    groups, group_hash, source = read_grouped_input(args)
    policy, policy_hash = validated_file(
        cast(Path, args.policy), schema=POLICY_SCHEMA, location="/policy", maximum=65_536
    )
    design = RateDesign(cast(str, policy["dependence"]), cast(bool, policy["independent_clusters"]))
    plan_path = cast(Path | None, args.cluster_policy)
    if plan_path is not None and not design.clustered:
        raise usage_error()
    plan, plan_hash = read_resampling(plan_path, len(groups.clusters))
    confidence = float(cast(float, policy["confidence"]))
    attributes = (("known_good", "specificity"), ("known_bad", "sensitivity"))
    expected_values = {
        f"{name}_expected": checked_integer(policy[f"{name}_expected"], 0, 1)
        for name, _ in attributes
    }
    arms: tuple[Arm, ...] = ("baseline", "candidate")
    strata: list[dict[str, object]] = []
    missing = 0
    if not set(KNOWN_LABELS) <= {row.name for row in groups.strata}:
        raise common_input_error("KNOWN_LABEL_STRATA_REQUIRED", "/groups")
    try:
        for name, estimand in attributes:
            cases = slice_cases(groups, name)
            expected = expected_values[f"{name}_expected"]
            arm_results: dict[str, object] = {}
            arm_counts = {}
            for arm in arms:
                counts = count_events(cases, arm, expected)
                missing += counts.cases.unavailable_opportunities
                arm_results[arm] = judge_arm(counts, design, confidence, plan)
                arm_counts[arm] = counts.totals
            strata.append({
                "stratum": name,
                "label_source": cases.label_source,
                "estimand": estimand,
                "planned_cases": sum(map(len, cases.cluster_cases)),
                "both_wrong": both_wrong(cases, expected),
                "arms": arm_results,
                "cluster_counts": [
                    {
                        "cluster_index": index,
                        "planned_cases": len(cluster),
                        "baseline_correct": arm_counts["baseline"][index][0],
                        "candidate_correct": arm_counts["candidate"][index][0],
                        "baseline_unavailable": sum(
                            case.baseline.value is None for case in cluster
                        ),
                        "candidate_unavailable": sum(
                            case.candidate.value is None for case in cluster
                        ),
                    }
                    for index, cluster in enumerate(cases.cluster_cases)
                    if cluster
                ],
            })
    except StratumError as exc:
        raise common_input_error(str(exc), "/groups") from exc
    except RareViolationLimitError as exc:
        raise common_input_error(str(exc), "/policy") from exc
    data = groups.data
    return stated({
        "schema": RESULT_SCHEMA,
        "method": METHOD,
        "state": "not_measured" if missing else "measured",
        "reason": "unavailable_opportunities" if missing else None,
        "source": source,
        "policy": {
            **policy, **expected_values, "file_sha256": policy_hash,
            "resampling_file_sha256": plan_hash,
        },
        "case_groups": group_binding(groups, group_hash),
        "selection": {"stage": data.stage, "split": data.split, "primary_repeat_index": 0},
        "strata": strata,
        "limitations": [
            "known_labels_operator_declared",
            "label_representativeness_not_verified",
            "independence_and_registration_time_not_verified",
            "bootstrap_coverage_not_established_for_design",
            "exact_endpoints_require_independent_units_and_target_their_mean_event_probability",
            "no_approval_authority",
        ],
        "human_review": "required",
        "merge_authorized": False,
        "execution_authorized": False,
    }, data)


def main(argv: list[str]) -> int:
    return run_cli(
        "statistics-judge", argv, configure, produce,
        ReportOutput(
            (RESULT_SCHEMA, JUDGE_RESULT),
            max_bytes=4 * 1024 * 1024,
            human=human_with_external,
        ),
    )
