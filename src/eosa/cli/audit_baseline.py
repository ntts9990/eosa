"""Audit a completed goppi baseline exchange as descriptive common evidence."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import cast

from eosa.cli.evidence import EvidenceError, ReportOutput, run_cli
from eosa.instrument.evidence.goppi_baseline import (
    RESULT_SCHEMA,
    USAGE_SCHEMA,
    BaselineProjectionError,
)
from eosa.instrument.ingest.goppi_baseline import (
    audit_baseline_exchange,
    audit_baseline_usage,
)
from eosa.instrument.ingest.local_capture import CaptureError


def configure(parser: argparse.ArgumentParser) -> None:
    parser.description = (
        "Audit the exact goppi baseline exchange v2 as descriptive source claims. "
        "No statistical direction, independent provenance, or approval is inferred."
    )
    parser.epilog = (
        "Each item's coordinate.index is the zero-based position in scope.json's "
        "ordered selection.case_ids array. Keep the source directory to resolve "
        "original case IDs or bytes; hashes identify bytes, not retrieval locations. "
        "Case IDs and private text are omitted from the result."
    )
    parser.add_argument("--exchange", type=Path, required=True, metavar="DIR")
    parser.add_argument(
        "--view",
        choices=("outcomes", "usage"),
        default="outcomes",
        help="Select the default outcomes or the tokens and the cost of each case.",
    )
    parser.add_argument("--json", action="store_true", help="Emit the selected view as JSON.")


def produce(args: argparse.Namespace) -> dict[str, object]:
    audit = audit_baseline_usage if args.view == "usage" else audit_baseline_exchange
    try:
        return audit(cast(Path, args.exchange))
    except (CaptureError, BaselineProjectionError) as exc:
        raise EvidenceError(exc.code, exc.reason, exc.location or "/exchange") from None


def main(argv: list[str]) -> int:
    return run_cli(
        "audit-baseline",
        argv,
        configure,
        produce,
        ReportOutput(lambda args: USAGE_SCHEMA if args.view == "usage" else RESULT_SCHEMA),
    )
