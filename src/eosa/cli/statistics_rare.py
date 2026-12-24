"""Exact rare-violation upper limit over declared planned case opportunities."""

from __future__ import annotations

import argparse
import math
from pathlib import Path
from typing import cast

from eosa.cli.evidence import EvidenceError, ReportOutput, run_cli, usage_error
from eosa.cli.local_json import validate
from eosa.cli.statistics_groups import group_binding, read_resampling
from eosa.cli.statistics_input import common_input_error, decoded_object, refusal_error
from eosa.cli.statistics_paired import configure_source, read_common_input, read_grouped_input
from eosa.cli.statistics_summary import configure_output, render_rare
from eosa.instrument.evidence.common_paired import CommonInput
from eosa.instrument.evidence.comparison_lock import ComparisonRefusal, check_outcome_meaning
from eosa.instrument.evidence.paired_outcomes import stated
from eosa.instrument.evidence.paired_sensitivity import (
    PairedSensitivityError,
    rare_violation_counts,
)
from eosa.instrument.evidence.statistics_blanks import (
    SPLIT_GROUPED_RESULT_SCHEMA,
    SPLIT_RESULT_SCHEMA,
    STATED_SCHEMAS,
    split_slice,
)
from eosa.instrument.evidence.statistics_stratum import (
    Arm,
    CaseSlice,
    StratumError,
    count_events,
    slice_cases,
)
from eosa.instrument.ingest.schema import packaged_validator
from eosa.instrument.service.rare_violation import RareViolationLimitError, exact_upper_limit
from eosa.instrument.service.statistics_rates import (
    RateDesign,
    rare_report,
    split_rare_report,
)

POLICY_SCHEMA = "rare_violation_policy.v1"
POLICY_SCHEMA_V2 = "rare_violation_policy.v2"
RESULT_SCHEMA = "rare_violation_upper.v1"
RESULT_SCHEMA_V2 = "rare_violation_upper.v2"
METHOD_V2 = "rare_violation_case_and_cluster_rates.v1"
METHOD = "clopper_pearson_one_sided_upper.v1"
# eosa cannot see if an outcome timed out or was lost. It reads the recorded status.
SOURCE_REASONS_LIMIT = "endpoint_failures_and_reasons_are_source_claims"
POLICY_MAX_BYTES = 64 * 1024


def configure(parser: argparse.ArgumentParser) -> None:
    parser.description = (
        "Compute an exact one-sided violation-rate upper limit over declared independent "
        "planned cases. Missing cases stay in the worst-case denominator."
    )
    configure_source(parser)
    parser.add_argument("--groups", type=Path, metavar="FILE")
    parser.add_argument("--cluster-policy", type=Path, metavar="FILE")
    parser.add_argument("--policy", type=Path, required=True, metavar="FILE")
    parser.add_argument("--split-blanks", action="store_true", help=(
        "Count observed failures and blanks separately for the two arms, with the reason of each "
        "blank. A timeout, a cost overrun, a build failure or no acceptable answer is then an "
        "observed failure. A limit in statistics_synthesis_policy.v3 needs this result."
    ))
    configure_output(parser)


def _policy(document: dict[str, object]) -> tuple[str, int, float, bool]:
    if set(document) != {"schema", "arm", "violation_value", "confidence", "independent_units"}:
        raise common_input_error("INVALID_RARE_POLICY", "/policy")
    arm = document["arm"]
    polarity = document["violation_value"]
    raw_confidence = document["confidence"]
    independent = document["independent_units"]
    if (
        document["schema"] != POLICY_SCHEMA
        or type(arm) is not str
        or arm not in ("baseline", "candidate")
        or type(polarity) is not int
        or polarity not in (0, 1)
        or type(raw_confidence) not in (int, float)
        or type(independent) is not bool
    ):
        raise common_input_error("INVALID_RARE_POLICY", "/policy")
    try:
        confidence = float(cast(float, raw_confidence))
    except OverflowError as exc:
        raise common_input_error("INVALID_RARE_POLICY", "/policy") from exc
    if not math.isfinite(confidence) or not 0 < confidence < 1:
        raise common_input_error("INVALID_RARE_POLICY", "/policy")
    return arm, polarity, confidence, independent


def _check_meaning(data: CommonInput, violation_value: int) -> bool:
    """Tell if the input says what 1 is. Then the counted value must be the bad outcome."""
    if data.facts is None:
        return False
    try:
        check_outcome_meaning(data.facts.one_means, violation_value, ())
    except ComparisonRefusal as exc:
        raise refusal_error(exc, "/policy/violation_value") from None
    return True


def _produce_v2(
    args: argparse.Namespace, policy: dict[str, object], policy_hash: str,
) -> dict[str, object]:
    if args.groups is None:
        raise usage_error()
    groups, groups_hash, source = read_grouped_input(args)
    design = RateDesign(cast(str, policy["dependence"]), cast(bool, policy["independent_clusters"]))
    plan_path = cast(Path | None, args.cluster_policy)
    if plan_path is not None and not design.clustered:
        raise usage_error()
    plan, plan_hash = read_resampling(plan_path, len(groups.clusters))
    data = groups.data
    split = _check_meaning(data, cast(int, policy["violation_value"])) or args.split_blanks
    try:
        population = slice_cases(groups, cast(str | None, policy["stratum"]))
        arm, value = cast(Arm, policy["arm"]), cast(int, policy["violation_value"])
        confidence = float(cast(float, policy["confidence"]))
        report = (
            split_rare_report(population, arm, value, design, confidence, plan)
            if split
            else rare_report(count_events(population, arm, value), design, confidence, plan)
        )
    except StratumError as exc:
        raise common_input_error(str(exc), "/groups") from exc
    except (PairedSensitivityError, RareViolationLimitError) as exc:
        raise common_input_error(str(exc), "/policy") from exc
    return stated({
        "schema": SPLIT_GROUPED_RESULT_SCHEMA if split else RESULT_SCHEMA_V2,
        "method": METHOD_V2,
        "source": source,
        "policy": {**policy, "file_sha256": policy_hash, "resampling_file_sha256": plan_hash},
        "case_groups": group_binding(groups, groups_hash),
        "selection": {"stage": data.stage, "split": data.split, "primary_repeat_index": 0},
        **report,
        "limitations": [
            "case_rate_and_cluster_prevalence_have_distinct_targets",
            "independence_and_registration_time_not_verified",
            "bootstrap_coverage_not_established_for_design",
            "exact_endpoints_require_independent_units_and_target_their_mean_event_probability",
            *([SOURCE_REASONS_LIMIT] if split else []),
            "no_approval_authority",
        ],
        "human_review": "required",
        "merge_authorized": False,
        "execution_authorized": False,
    }, data)


def produce(args: argparse.Namespace) -> dict[str, object]:
    legacy = (
        read_common_input(args) if args.groups is None and args.cluster_policy is None else None
    )
    policy_doc, policy_sha = decoded_object(
        cast(Path, args.policy), location="/policy", maximum=POLICY_MAX_BYTES
    )
    schema = POLICY_SCHEMA_V2 if policy_doc.get("schema") == POLICY_SCHEMA_V2 else POLICY_SCHEMA
    validate(packaged_validator(schema), policy_doc, EvidenceError, "INVALID_INPUT", "/policy")
    if schema == POLICY_SCHEMA_V2:
        return _produce_v2(args, policy_doc, policy_sha)
    if legacy is None:
        raise usage_error()
    data, source = legacy
    arm, polarity, confidence, independent = _policy(policy_doc)
    separate = _check_meaning(data, polarity) or args.split_blanks
    try:
        split, population = split_slice(CaseSlice(None, None, (data.cases,)), polarity)
        cases = population.cluster_cases[0] if separate else data.cases
        counts = rare_violation_counts(
            tuple(getattr(case, arm).value for case in cases), violation_value=polarity
        )
    except PairedSensitivityError as exc:
        raise common_input_error(str(exc), "/input") from exc
    complete = independent and counts.unavailable_opportunities == 0
    sensitivity = None
    exact = None
    if independent:
        try:
            sensitivity = exact_upper_limit(
                counts.worst_case_violations, counts.planned_opportunities, confidence=confidence
            )
            if complete:
                exact = sensitivity
        except RareViolationLimitError as exc:
            raise common_input_error(str(exc), "/policy") from exc
    result: dict[str, object] = {
        "schema": RESULT_SCHEMA,
        "method": METHOD,
        "state": "measured" if complete else "not_measured",
        "reason": None
        if complete
        else "independent_units_unasserted"
        if not independent
        else "unavailable_opportunities",
        "source": source,
        "policy": {
            "file_sha256": policy_sha,
            "arm": arm,
            "violation_value": polarity,
            "confidence": confidence,
            "independent_units": independent,
        },
        "selection": {"stage": data.stage, "split": data.split, "primary_repeat_index": 0},
        "counts": {
            "planned_opportunities": counts.planned_opportunities,
            "observed_opportunities": counts.observed_opportunities,
            "unavailable_opportunities": counts.unavailable_opportunities,
            "observed_violations": counts.observed_violations,
            "worst_case_violations": counts.worst_case_violations,
        },
        "exact_upper_complete": exact,
        "upper_missing_as_violation": sensitivity,
        "human_review": "required",
        "merge_authorized": False,
        "execution_authorized": False,
        "limitations": [
            "source_authentication_not_independently_verified",
            "independence_declaration_not_verified",
            "missing_as_violation_is_a_sensitivity_case",
            "no_approval_authority",
        ],
    }
    if not separate:
        return result
    del result["exact_upper_complete"], result["upper_missing_as_violation"]
    return stated(result | {
        "schema": SPLIT_RESULT_SCHEMA,
        "counts": split,
        "upper_without_blanks": exact,
        "upper_blanks_as_violations": sensitivity,
        "limitations": [
            "source_authentication_not_independently_verified",
            "independence_declaration_not_verified",
            SOURCE_REASONS_LIMIT,
            "no_approval_authority",
        ],
    }, data)


def main(argv: list[str]) -> int:
    return run_cli(
        "statistics-rare",
        argv,
        configure,
        produce,
        ReportOutput(
            (
                RESULT_SCHEMA, RESULT_SCHEMA_V2, SPLIT_RESULT_SCHEMA, SPLIT_GROUPED_RESULT_SCHEMA,
                *STATED_SCHEMAS,
            ),
            summary=render_rare,
        ),
    )
