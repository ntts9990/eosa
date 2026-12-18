"""Select registered statistics methods from one shape-only declaration."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import cast

from eosa.cli.evidence import EvidenceError, run_cli
from eosa.cli.local_json import validate
from eosa.cli.statistics_paired import common_input_error, decoded_object
from eosa.instrument.evidence.statistics_selection import (
    INPUT_SCHEMA,
    RESULT_SCHEMA,
    SelectionInputError,
    parse_declaration,
    result_value_keys_present,
    select_methods,
)
from eosa.instrument.ingest.schema import packaged_validator

INPUT_MAX_BYTES = 64 * 1024


def configure(parser: argparse.ArgumentParser) -> None:
    parser.description = (
        "Select registered statistics methods from a shape-only declaration. "
        "The declaration holds no result values. The selection is not a result or an approval."
    )
    parser.add_argument("--input", type=Path, required=True, metavar="FILE")
    parser.add_argument("--json", action="store_true")


def read_declaration(path: Path) -> tuple[dict[str, object], str]:
    """Refuse result values first, then apply the closed declaration schema."""
    document, identity = decoded_object(path, location="/input", maximum=INPUT_MAX_BYTES)
    try:
        if result_value_keys_present(document):
            raise common_input_error("RESULT_VALUES_NOT_ALLOWED", "/input")
    except SelectionInputError as exc:
        raise common_input_error(exc.code, "/input", code="INPUT_LIMIT_EXCEEDED") from exc
    validate(packaged_validator(INPUT_SCHEMA), document, EvidenceError, "INVALID_INPUT", "/input")
    return document, identity


def produce(args: argparse.Namespace) -> dict[str, object]:
    document, identity = read_declaration(cast(Path, args.input))
    try:
        declaration = parse_declaration(document)
    except SelectionInputError as exc:
        raise common_input_error(exc.code, "/input") from exc
    return select_methods(declaration, identity)


def main(argv: list[str]) -> int:
    return run_cli("statistics-select", argv, configure, produce, RESULT_SCHEMA)
