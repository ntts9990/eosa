"""Audit one public Goppi evalset authoring exchange."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import cast

from eosa.cli.evidence import EvidenceError, ReportOutput, run_cli
from eosa.instrument.evidence.goppi_authoring import RESULT_SCHEMA, AuthoringInputError
from eosa.instrument.evidence.goppi_identity import goppi_canonical_bytes
from eosa.instrument.ingest.goppi_authoring import audit_authoring_exchange
from eosa.instrument.ingest.local_capture import CaptureError


def configure(parser: argparse.ArgumentParser) -> None:
    parser.description = (
        "Check public Goppi evalset authoring evidence and a configured offline "
        "verifier report. Private draft and profile criteria remain unverified."
    )
    parser.add_argument("--exchange", type=Path, required=True, metavar="DIR")
    parser.add_argument("--goppi-executable", type=Path, metavar="PATH")
    parser.add_argument("--json", action="store_true", help=f"Emit {RESULT_SCHEMA} JSON.")


def produce(args: argparse.Namespace) -> dict[str, object]:
    try:
        return audit_authoring_exchange(
            cast(Path, args.exchange), goppi_executable=cast(Path | None, args.goppi_executable)
        )
    except (CaptureError, AuthoringInputError) as exc:
        unavailable = exc.reason == "GOPPI_VERIFIER_UNAVAILABLE"
        location = "/goppi_executable" if unavailable else exc.location or "/exchange"
        context = "verifier_executable" if unavailable else "default"
        raise EvidenceError(exc.code, exc.reason, location, context) from None


def main(argv: list[str]) -> int:
    return run_cli(
        "audit-authoring",
        argv,
        configure,
        produce,
        ReportOutput(
            RESULT_SCHEMA,
            8 * 1024 * 1024,
            json_encoder=lambda report: goppi_canonical_bytes(report).decode("utf-8"),
        ),
    )
