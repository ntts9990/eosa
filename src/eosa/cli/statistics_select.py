"""Select registered statistics methods from one shape-only declaration."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import cast

from eosa.cli.evidence import ReportOutput, run_cli
from eosa.cli.statistics_input import common_input_error, read_declaration
from eosa.cli.statistics_summary import configure_output, render_selection
from eosa.instrument.evidence.statistics_selection import (
    COST_SELECTION_SCHEMA,
    RESULT_SCHEMA,
    RESULT_SCHEMA_V2,
    SelectionInputError,
    parse_declaration,
    select_methods,
)


def configure(parser: argparse.ArgumentParser) -> None:
    parser.description = (
        "Select registered statistics methods from a shape-only declaration. "
        "The declaration holds no result values. The selection is not a result or an approval."
    )
    parser.add_argument("--input", type=Path, required=True, metavar="FILE")
    configure_output(parser)


def produce(args: argparse.Namespace) -> dict[str, object]:
    document, identity = read_declaration(cast(Path, args.input))
    try:
        declaration = parse_declaration(document)
    except SelectionInputError as exc:
        raise common_input_error(exc.code, "/input") from exc
    return select_methods(declaration, identity)


def main(argv: list[str]) -> int:
    return run_cli(
        "statistics-select",
        argv,
        configure,
        produce,
        ReportOutput(
            (RESULT_SCHEMA, RESULT_SCHEMA_V2, COST_SELECTION_SCHEMA), summary=render_selection
        ),
    )
