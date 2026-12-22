"""Project a local, predeclared checklist table without running the producer."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import cast

from eosa.cli.evidence import EvidenceError, ReportOutput, run_cli, usage_error
from eosa.cli.local_json import validate
from eosa.cli.statistics_input import common_input_error, validated_file
from eosa.instrument.evidence import checklist_table, common_paired, statistics_case_groups
from eosa.instrument.evidence.checklist_table import ChecklistError
from eosa.instrument.ingest.schema import packaged_validator

VIEWS = {
    "projection": ("", checklist_table.RESULT_SCHEMA),
    "paired": ("paired_input", common_paired.INPUT_SCHEMA),
    "groups": ("case_groups", statistics_case_groups.SCHEMA),
    "inventory": ("binary_run_inventory", checklist_table.INVENTORY_SCHEMA),
    "evidence": ("", checklist_table.EVIDENCE_SCHEMA),
}
INPUT_MAX_BYTES = 8 * 1_048_576
OUTPUT_MAX_BYTES = 16 * 1_048_576


def read_checklist(path: Path, *, location: str) -> tuple[dict[str, object], str]:
    return validated_file(
        path,
        schema=checklist_table.INPUT_SCHEMA,
        location=location,
        maximum=INPUT_MAX_BYTES,
    )


def configure(parser: argparse.ArgumentParser) -> None:
    parser.description = (
        "Project declared checklist items to common evidence and statistics inputs."
    )
    parser.add_argument("--input", type=Path, required=True, metavar="FILE")
    parser.add_argument("--view", choices=tuple(VIEWS), default="projection")
    parser.add_argument("--unit-id", help="Select one unit for the evidence view.")
    parser.add_argument("--json", action="store_true")


def _evidence(report: dict[str, object], unit_id: str) -> dict[str, object]:
    for row in cast(list[dict[str, object]], report["evidence"]):
        if row["unit_id"] == unit_id:
            return cast(dict[str, object], row["evidence_result"])
    raise common_input_error("UNIT_NOT_PLANNED", "/unit_id")


def _validate_artifacts(report: dict[str, object]) -> None:
    for view in ("paired", "groups", "inventory"):
        key, schema = VIEWS[view]
        if report[key] is not None:
            validate(packaged_validator(schema), report[key], EvidenceError, "INTERNAL_ERROR")
    validator = packaged_validator(checklist_table.EVIDENCE_SCHEMA)
    for row in cast(list[dict[str, object]], report["evidence"]):
        validate(validator, row["evidence_result"], EvidenceError, "INTERNAL_ERROR")


def produce(args: argparse.Namespace) -> dict[str, object]:
    view, unit_id = cast(str, args.view), cast(str | None, args.unit_id)
    if (view == "evidence") != (unit_id is not None):
        raise usage_error()
    document, identity = read_checklist(cast(Path, args.input), location="/input")
    try:
        report = checklist_table.project_checklist(document, identity)
    except ChecklistError as exc:
        raise common_input_error(str(exc), "/input") from exc
    if unit_id is not None:
        return _evidence(report, unit_id)
    if view == "projection":
        _validate_artifacts(report)
        return report
    field, _ = VIEWS[view]
    value = report[field]
    if value is None:
        raise common_input_error("PAIRING_REQUIRES_TWO_ARMS", "/view")
    return cast(dict[str, object], value)


def _output_schema(args: argparse.Namespace) -> str:
    return VIEWS[cast(str, args.view)][1]


def main(argv: list[str]) -> int:
    return run_cli(
        "project-checklist",
        argv,
        configure,
        produce,
        ReportOutput(_output_schema, max_bytes=OUTPUT_MAX_BYTES),
    )
