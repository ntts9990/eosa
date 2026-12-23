"""Summarize a declared cost/time run inventory."""

from __future__ import annotations

import argparse
import re
from pathlib import Path
from typing import cast

from eosa.cli.evidence import ReportOutput, plain_report, run_cli
from eosa.cli.statistics_input import common_input_error, validated_file
from eosa.instrument.evidence.statistics_cost import (
    INPUT_SCHEMA,
    RESULT_SCHEMA,
    CostTimeError,
    amount_text,
    parse_cost_time_input,
    summarize_cost_time,
)
from eosa.instrument.service.rare_violation import exact_interval

# A member value only: identifiers in this result cannot contain a space.
_EXPONENT_NUMBER = re.compile(r"(?<=: )-?[0-9]+(?:\.[0-9]+)?e-[0-9]+")


def configure(parser: argparse.ArgumentParser) -> None:
    parser.description = "Summarize completion, acceptance, elapsed time, and recorded run costs."
    parser.add_argument("--input", type=Path, required=True, metavar="FILE")
    parser.add_argument("--json", action="store_true")


def produce(args: argparse.Namespace) -> dict[str, object]:
    document, identity = validated_file(
        cast(Path, args.input),
        schema=INPUT_SCHEMA,
        location="/input",
        maximum=16 * 1_048_576,
    )
    try:
        return summarize_cost_time(parse_cost_time_input(document), identity, exact_interval)
    except CostTimeError as exc:
        raise common_input_error(str(exc), "/input") from exc


def human(report: dict[str, object]) -> str:
    """Show small amounts such as 0.000042 in positional form."""
    return _EXPONENT_NUMBER.sub(lambda match: amount_text(match[0]), plain_report(report))


def main(argv: list[str]) -> int:
    output = ReportOutput(RESULT_SCHEMA, human=human)
    return run_cli("statistics-cost", argv, configure, produce, output)
