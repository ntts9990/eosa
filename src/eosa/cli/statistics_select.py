"""Select registered statistics methods from one shape-only declaration."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import cast

from eosa.cli.evidence import ReportOutput, plain_report, run_cli
from eosa.cli.statistics_input import common_input_error, read_declaration
from eosa.cli.statistics_preview_text import render_previews
from eosa.cli.statistics_summary import configure_output, render_selection
from eosa.instrument.evidence.statistics_preview import with_previews
from eosa.instrument.evidence.statistics_selection import (
    COST_SELECTION_SCHEMA,
    RESULT_SCHEMA,
    RESULT_SCHEMA_V2,
    SelectionInputError,
    parse_declaration,
    select_methods,
)
from eosa.instrument.service.rare_violation import exact_upper_limit


def configure(parser: argparse.ArgumentParser) -> None:
    parser.description = (
        "Select registered statistics methods from a shape-only declaration. "
        "The declaration holds no result values. The selection is not a result or an approval. "
        "The output also says what the declared number of cases or groups can show."
    )
    parser.add_argument("--input", type=Path, required=True, metavar="FILE")
    configure_output(parser)


def produce(args: argparse.Namespace) -> dict[str, object]:
    document, identity = read_declaration(cast(Path, args.input))
    try:
        declaration = parse_declaration(document)
    except SelectionInputError as exc:
        raise common_input_error(exc.code, "/input") from exc
    return with_previews(select_methods(declaration, identity), declaration, exact_upper_limit)


def _human(report: dict[str, object]) -> str:
    return "\n".join([plain_report(report), *render_previews(report)])


def _summary(report: dict[str, object]) -> str:
    return "\n".join([render_selection(report), *render_previews(report)])


def main(argv: list[str]) -> int:
    return run_cli(
        "statistics-select",
        argv,
        configure,
        produce,
        ReportOutput(
            (RESULT_SCHEMA, RESULT_SCHEMA_V2, COST_SELECTION_SCHEMA),
            human=_human,
            summary=_summary,
        ),
    )
