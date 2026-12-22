"""Read sealed three-arm evidence and report paired group comparisons."""

from __future__ import annotations

import argparse
import re
from pathlib import Path

from eosa.cli.evidence import EvidenceError, ReportOutput, run_cli, usage_error
from eosa.cli.local_json import validate
from eosa.cli.statistics_input import common_input_error, decoded_object, validated_file
from eosa.cli.statistics_summary import configure_output, render_three_arm
from eosa.instrument.evidence.three_arm_input import ThreeArmInputError
from eosa.instrument.evidence.three_arm_report import (
    DECLARATION_SCHEMA,
    PARTITION_SCHEMA,
    RESULT_SCHEMA,
    evaluate_three_arm_v2,
)
from eosa.instrument.evidence.three_arm_result import (
    ResultConsistencyError,
    validate_three_arm_result,
)
from eosa.instrument.ingest.schema import packaged_validator

INPUT_SCHEMA = "goppi_eosa.paired_binary_common_input.v2"
INPUT_MAX_BYTES = 8 * 1024 * 1024
DECLARATION_MAX_BYTES = 32 * 1024 * 1024
PARTITION_MAX_BYTES = 8 * 1024 * 1024
REPORT_MAX_BYTES = 8 * 1024 * 1024


def configure(parser: argparse.ArgumentParser) -> None:
    parser.description = "Compare sealed candidate results with baseline and a planned control."
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--input", type=Path)
    source.add_argument("--validate-report", type=Path)
    parser.add_argument("--declaration", type=Path)
    parser.add_argument("--partition", type=Path)
    parser.add_argument("--sidecar", type=Path)
    parser.add_argument(
        "--expected-input-sha256",
        metavar="HEX",
        help="Require an independently retained input SHA-256 digest.",
    )
    configure_output(parser)


def _validated_report(args: argparse.Namespace) -> dict[str, object]:
    if any(value is not None for value in (args.declaration, args.partition, args.sidecar)):
        raise usage_error()
    report, _ = validated_file(
        args.validate_report,
        schema=RESULT_SCHEMA,
        location="/report",
        maximum=REPORT_MAX_BYTES,
    )
    if (
        args.expected_input_sha256 is not None
        and report["input_identity"] != args.expected_input_sha256
    ):
        raise common_input_error(
            "INPUT_IDENTITY_MISMATCH", "/report", code="INPUT_BINDING_MISMATCH"
        )
    try:
        validate_three_arm_result(report)
    except ResultConsistencyError as exc:
        raise common_input_error(str(exc), "/report") from exc
    return report


def produce(args: argparse.Namespace) -> dict[str, object]:
    if args.validate_report is not None:
        return _validated_report(args)
    if any(value is None for value in (args.declaration, args.partition, args.sidecar)):
        raise usage_error()
    source, input_sha = decoded_object(
        args.input, location="/input", maximum=INPUT_MAX_BYTES, canonical_line=True
    )
    expected = args.expected_input_sha256
    if expected is not None:
        if type(expected) is not str or re.fullmatch(r"[0-9a-f]{64}", expected) is None:
            raise common_input_error("INVALID_EXPECTED_INPUT_IDENTITY", "/expected_input_sha256")
        if input_sha.removeprefix("sha256:") != expected:
            raise common_input_error(
                "INPUT_IDENTITY_MISMATCH", "/input", code="INPUT_BINDING_MISMATCH"
            )
    validate(packaged_validator(INPUT_SCHEMA), source, EvidenceError, "INVALID_INPUT", "/input")
    declaration, declaration_sha = validated_file(
        args.declaration,
        schema=DECLARATION_SCHEMA,
        location="/declaration",
        maximum=DECLARATION_MAX_BYTES,
        canonical_line=True,
    )
    partition, partition_sha = decoded_object(
        args.partition, location="/partition", maximum=PARTITION_MAX_BYTES, canonical_line=True
    )
    sidecar, _ = validated_file(
        args.sidecar,
        schema=PARTITION_SCHEMA,
        location="/sidecar",
        maximum=PARTITION_MAX_BYTES,
        canonical_line=True,
    )
    try:
        report = evaluate_three_arm_v2(
            source,
            declaration,
            partition,
            sidecar,
            input_identity=input_sha.removeprefix("sha256:"),
            declaration_digest=declaration_sha.removeprefix("sha256:"),
            partition_digest=partition_sha.removeprefix("sha256:"),
        )
    except ThreeArmInputError as exc:
        raise common_input_error(str(exc), "/input") from exc
    report["external_input_identity_checked"] = expected is not None
    # The shared runner reports a failure here as INTERNAL_ERROR, not as an input error.
    validate_three_arm_result(report)
    return report


def main(argv: list[str]) -> int:
    return run_cli(
        "statistics-three-arm",
        argv,
        configure,
        produce,
        ReportOutput(RESULT_SCHEMA, max_bytes=REPORT_MAX_BYTES, summary=render_three_arm),
    )
