"""Optional common paired statistic over explicit input or verified Goppi v2."""

from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
from typing import cast

from eosa._json import DecodeError, decode_json
from eosa.cli.audit_trajectory import trajectory_cli_error
from eosa.cli.evidence import EvidenceError, run_cli, usage_error
from eosa.cli.local_json import read_source, validate
from eosa.instrument.evidence.common_paired import (
    INPUT_SCHEMA,
    POLICY_SCHEMA,
    CommonPairedError,
    compute_common_paired,
    parse_common_input,
    parse_common_policy,
)
from eosa.instrument.ingest.goppi_common_statistics import project_goppi_common_input
from eosa.instrument.ingest.goppi_trajectory import TrajectoryInputError
from eosa.instrument.ingest.goppi_verifier import VerifierError
from eosa.instrument.ingest.local_capture import CaptureError
from eosa.instrument.ingest.schema import packaged_validator

REPORT_SCHEMA = "goppi_eosa.paired_binary_common_report.v1"
INPUT_MAX_BYTES = 8_388_608
POLICY_MAX_BYTES = 33_554_432
# The shared contract numbers the root object at depth zero. The decoder counts it at one.
JSON_DECODER_MAX_DEPTH = 17
LIMITATIONS = [
    "source_authentication_not_independently_verified",
    "independence_not_verified",
    "resampling_declaration_not_verified",
    "statistical_result_advisory",
]


def common_input_error(reason: str, location: str, *, code: str = "INVALID_INPUT") -> EvidenceError:
    """Use one bounded error projection for the new statistics commands."""
    return EvidenceError(code, reason, location)


def configure(parser: argparse.ArgumentParser) -> None:
    parser.description = (
        "Compute the optional common paired statistic from one explicit input or one "
        "verified Goppi v2 stage. Results are advisory and require human review."
    )
    configure_source(parser)
    parser.add_argument("--policy", type=Path, required=True, metavar="FILE")
    parser.add_argument("--json", action="store_true")


def configure_source(parser: argparse.ArgumentParser) -> None:
    """Register the common explicit-file or verified-exchange source choice."""
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--input", type=Path, metavar="FILE")
    source.add_argument("--exchange", type=Path, metavar="DIR")
    parser.add_argument("--stage", choices=("same_batch", "held_in", "held_out"))
    parser.add_argument("--split", choices=("explore", "confirm"))
    parser.add_argument("--goppi-executable", type=Path, metavar="PATH")


def _sha(raw: bytes) -> str:
    return "sha256:" + hashlib.sha256(raw).hexdigest()


def decoded_object(path: Path, *, location: str, maximum: int) -> tuple[dict[str, object], str]:
    """Read one bounded JSON object and its file-byte identity before schema checks."""
    raw = read_source(path, maximum, location, "INVALID_INPUT", EvidenceError)
    try:
        decoded = decode_json(raw, JSON_DECODER_MAX_DEPTH)
    except DecodeError as exc:
        if exc.args == ("DEPTH_LIMIT_EXCEEDED",):
            raise common_input_error(
                "DEPTH_LIMIT_EXCEEDED", location, code="INPUT_LIMIT_EXCEEDED"
            ) from None
        raise common_input_error("INVALID_JSON_INPUT", location) from None
    if type(decoded) is not dict:
        raise common_input_error("OBJECT_REQUIRED", location)
    return cast(dict[str, object], decoded), _sha(raw)


def validated_file(
    path: Path, *, schema: str, location: str, maximum: int
) -> tuple[dict[str, object], str]:
    document, identity = decoded_object(path, location=location, maximum=maximum)
    validate(packaged_validator(schema), document, EvidenceError, "INVALID_INPUT", location)
    return document, identity


def read_common_input(args: argparse.Namespace) -> tuple[dict[str, object], dict[str, object]]:
    input_path = cast(Path | None, args.input)
    exchange = cast(Path | None, args.exchange)
    stage = cast(str | None, args.stage)
    split = cast(str | None, args.split)
    executable = cast(Path | None, args.goppi_executable)
    if input_path is not None:
        if stage is not None or split is not None or executable is not None:
            raise usage_error()
        document, identity = validated_file(
            input_path, schema=INPUT_SCHEMA, location="/input", maximum=INPUT_MAX_BYTES
        )
        return document, {
            "kind": "operator_supplied",
            "identity": identity,
            "identity_scope": "input_file_bytes",
            "portable_content_verified": False,
            "authentication": "not_independently_verified",
        }
    if exchange is None or stage is None or split is None:
        raise usage_error()
    try:
        document, identity = project_goppi_common_input(
            exchange, stage=stage, split=split, goppi_executable=executable
        )
    except (CaptureError, TrajectoryInputError, VerifierError) as exc:
        raise trajectory_cli_error(exc) from None
    validate(packaged_validator(INPUT_SCHEMA), document, EvidenceError, "INTERNAL_ERROR")
    return document, {
        "kind": "verified_goppi_exchange",
        "identity": identity,
        "identity_scope": "paired_manifest_content",
        "portable_content_verified": True,
        "authentication": "not_independently_verified",
    }


def produce(args: argparse.Namespace) -> dict[str, object]:
    document, source = read_common_input(args)
    policy_doc, policy_sha = validated_file(
        cast(Path, args.policy), schema=POLICY_SCHEMA, location="/policy", maximum=POLICY_MAX_BYTES
    )
    try:
        data = parse_common_input(document)
    except CommonPairedError as exc:
        raise common_input_error(exc.code, "/input") from exc
    try:
        policy = parse_common_policy(policy_doc, len(data.cases))
    except CommonPairedError as exc:
        raise common_input_error(exc.code, "/policy") from exc
    result = compute_common_paired(data, policy)
    return {
        "schema": REPORT_SCHEMA,
        "source": source,
        "policy": {"file_sha256": policy_sha},
        "selection": {
            "stage": data.stage,
            "split": data.split,
            "primary_repeat_index": 0,
        },
        "limitations": LIMITATIONS,
        "result": result,
    }


def main(argv: list[str]) -> int:
    return run_cli("statistics-paired", argv, configure, produce, REPORT_SCHEMA)
