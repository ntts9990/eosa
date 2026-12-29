"""Local, disclosure-controlled Markdown and HTML projection of a checked synthesis."""

from __future__ import annotations

import argparse
import re
from pathlib import Path
from typing import cast
from unicodedata import category

from eosa.cli.evidence import (
    REPORT_MAX_BYTES,
    EvidenceArgumentParser,
    EvidenceError,
    emit_error,
    emit_text,
    output_limit_error,
    output_line_size,
    usage_error,
)
from eosa.cli.local_json import validate
from eosa.cli.statistics_input import (
    common_input_error,
    decoded_object,
    read_report_pair,
    refusal_error,
)
from eosa.cli.statistics_ledger import MAX_LEDGERS, checked_ledger
from eosa.cli.statistics_report_text import render
from eosa.instrument.evidence.document_versions import VersionRefusal, check_removed_version
from eosa.instrument.evidence.statistics_report_binding import Artifact, verify_report
from eosa.instrument.evidence.statistics_selection import (
    COST_SELECTION_SCHEMA,
    RESULT_SCHEMA,
    RESULT_SCHEMA_V2,
)
from eosa.instrument.evidence.statistics_synthesis import (
    COST_SYNTHESIS_SCHEMA,
    OUTCOME_COST_SYNTHESIS_SCHEMA,
    OUTCOME_SYNTHESIS_SCHEMA,
    STATED_SYNTHESIS_SCHEMA,
    SYNTHESIS_SCHEMA,
    SYNTHESIS_SCHEMA_V2,
    StatisticsLedgerError,
)
from eosa.instrument.ingest.schema import SchemaConfigurationError, packaged_validator
from eosa.instrument.service.rare_violation import exact_upper_limit

SYNTHESIS_SCHEMAS = (
    SYNTHESIS_SCHEMA, SYNTHESIS_SCHEMA_V2, COST_SYNTHESIS_SCHEMA,
    OUTCOME_SYNTHESIS_SCHEMA, OUTCOME_COST_SYNTHESIS_SCHEMA,
)
# `render-report` lists `STATED_SYNTHESIS_SCHEMA` in its own profile because one capability
# profile holds at most 16 schemas; `statistics-ledger` profiles use `READ_SCHEMAS`.
READ_SCHEMAS = (*SYNTHESIS_SCHEMAS, STATED_SYNTHESIS_SCHEMA)
SELECTION_SCHEMAS = (RESULT_SCHEMA, RESULT_SCHEMA_V2, COST_SELECTION_SCHEMA)
SYNTHESIS_MAX_BYTES = 1_048_576
_DIGEST = re.compile(r"sha256:[0-9a-f]{64}")


def configure(parser: argparse.ArgumentParser) -> None:
    parser.description = "Render a previously synthesized statistics decision in Markdown or HTML."
    parser.add_argument("--selection", type=Path, required=True, metavar="FILE")
    parser.add_argument("--synthesis", type=Path, required=True, metavar="FILE")
    parser.add_argument(
        "--ledger",
        type=Path,
        action="append",
        required=True,
        metavar="FILE",
        help="Repeat in synthesis choice order.",
    )
    parser.add_argument("--pair-binary", type=Path, metavar="FILE")
    parser.add_argument("--labels", type=Path, metavar="FILE", help="Local digest-to-label map.")
    parser.add_argument("--format", required=True, choices=("md", "html"))
    parser.add_argument("--local", action="store_true",
                        help="Show private labels and the texts of a run statement.")
    parser.add_argument(
        "--synthesis-sha256",
        metavar="DIGEST",
        help="Trusted raw file digest. Required for a legacy synthesis.",
    )


def _read_profile(path: Path, location: str, schemas: tuple[str, ...]) -> Artifact:
    document, identity = decoded_object(path, location=location, maximum=SYNTHESIS_MAX_BYTES)
    schema = document.get("schema")
    try:
        check_removed_version(schema)
    except VersionRefusal as exc:
        raise refusal_error(exc, location) from None
    if schema not in schemas:
        raise common_input_error("UNSUPPORTED_REPORT_INPUT_SCHEMA", location)
    if schema in READ_SCHEMAS and "evidence_state" not in document:
        # The file has the findings of earlier rules. A field that a reader adds would hide this.
        raise common_input_error("SYNTHESIS_MUST_BE_MADE_AGAIN_FROM_LEDGER", location)
    validate(
        packaged_validator(cast(str, schema)), document, EvidenceError, "INVALID_INPUT", location
    )
    return Artifact(document, identity)


def _read_labels(path: Path | None) -> dict[str, str]:
    if path is None:
        return {}
    document, _ = decoded_object(path, location="/labels", maximum=16_384)
    labels: dict[str, str] = {}
    for digest, label in document.items():
        if (
            _DIGEST.fullmatch(digest) is None
            or not isinstance(label, str)
            or not label.strip()
            or len(label) > 160  # noqa: PLR2004
            or any(category(character).startswith("C") for character in label)
        ):
            raise common_input_error("INVALID_REPORT_LABELS", "/labels")
        labels[digest] = label
    return labels


def _produce(args: argparse.Namespace) -> str:
    paths = cast(list[Path], args.ledger)
    pin = cast(str | None, args.synthesis_sha256)
    if len(paths) > MAX_LEDGERS or (args.labels is not None and not args.local):
        raise usage_error()
    if pin is not None and _DIGEST.fullmatch(pin) is None:
        raise usage_error()
    synthesis = _read_profile(cast(Path, args.synthesis), "/synthesis", READ_SCHEMAS)
    if pin is not None and pin != synthesis.identity:
        raise common_input_error(
            "REPORT_SYNTHESIS_FILE_MISMATCH", "/synthesis", code="INPUT_BINDING_MISMATCH"
        )
    selection = _read_profile(cast(Path, args.selection), "/selection", SELECTION_SCHEMAS)
    ledgers = [
        Artifact(*checked_ledger(path, f"/ledger/{index}", None, require_checklist=False))
        for index, path in enumerate(paths)
    ]
    pair = read_report_pair(cast(Path | None, args.pair_binary))
    try:
        primary = verify_report(
            synthesis.document,
            ledgers,
            selection.document,
            pair,
            exact_upper_limit,
            pinned=pin is not None,
        )
    except StatisticsLedgerError as exc:
        raise common_input_error(exc.code, "/synthesis", code="INPUT_BINDING_MISMATCH") from exc
    return render(
        synthesis,
        selection,
        ledgers,
        primary,
        pair,
        _read_labels(cast(Path | None, args.labels)),
        html=args.format == "html",
        local=args.local,
        pinned=pin is not None,
    )


def main(argv: list[str]) -> int:
    parser = EvidenceArgumentParser(prog="eosa render-report")
    configure(parser)
    try:
        output = _produce(parser.parse_args(argv))
        if output_line_size(output) > REPORT_MAX_BYTES:
            raise output_limit_error()
    except EvidenceError as exc:
        return emit_error(exc, as_json=False)
    except SchemaConfigurationError:
        return emit_error(
            EvidenceError("SCHEMA_CONFIGURATION_ERROR", "INVALID_PACKAGED_CONTRACT"), as_json=False
        )
    except Exception:
        return emit_error(EvidenceError("INTERNAL_ERROR", "INTERNAL_ERROR"), as_json=False)
    return emit_text(output)
