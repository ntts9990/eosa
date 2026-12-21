"""Exact rare-violation upper limit over declared planned case opportunities."""

from __future__ import annotations

import argparse
import math
from pathlib import Path
from typing import cast

from eosa.cli.evidence import ReportOutput, run_cli
from eosa.cli.statistics_input import common_input_error, validated_file
from eosa.cli.statistics_paired import configure_source, read_common_input
from eosa.cli.statistics_summary import configure_output, render_rare
from eosa.instrument.evidence.common_paired import CommonPairedError, parse_common_input
from eosa.instrument.evidence.paired_sensitivity import (
    PairedSensitivityError,
    rare_violation_counts,
)
from eosa.instrument.service.rare_violation import RareViolationLimitError, exact_upper_limit

POLICY_SCHEMA = "rare_violation_policy.v1"
RESULT_SCHEMA = "rare_violation_upper.v1"
METHOD = "clopper_pearson_one_sided_upper.v1"
POLICY_MAX_BYTES = 64 * 1024


def configure(parser: argparse.ArgumentParser) -> None:
    parser.description = (
        "Compute an exact one-sided violation-rate upper limit over declared independent "
        "planned cases. Missing cases stay in the worst-case denominator."
    )
    configure_source(parser)
    parser.add_argument("--policy", type=Path, required=True, metavar="FILE")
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


def produce(args: argparse.Namespace) -> dict[str, object]:
    document, source = read_common_input(args)
    policy_doc, policy_sha = validated_file(
        cast(Path, args.policy), schema=POLICY_SCHEMA, location="/policy", maximum=POLICY_MAX_BYTES
    )
    arm, polarity, confidence, independent = _policy(policy_doc)
    try:
        data = parse_common_input(document)
        counts = rare_violation_counts(
            tuple(getattr(case, arm).value for case in data.cases), violation_value=polarity
        )
    except (CommonPairedError, PairedSensitivityError) as exc:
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
    return {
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


def main(argv: list[str]) -> int:
    return run_cli(
        "statistics-rare",
        argv,
        configure,
        produce,
        ReportOutput(RESULT_SCHEMA, summary=render_rare),
    )
