"""Missingness identification bounds over one planned paired binary cohort."""

from __future__ import annotations

import argparse

from eosa.cli.evidence import ReportOutput, run_cli
from eosa.cli.statistics_comparison_text import human_with_external
from eosa.cli.statistics_input import common_input_error
from eosa.cli.statistics_paired import configure_source, read_common_input
from eosa.cli.statistics_summary import configure_output, render_bounds
from eosa.instrument.evidence.paired_outcomes import BOUNDS_RESULT, stated
from eosa.instrument.evidence.paired_sensitivity import (
    PairedSensitivityError,
    missingness_bounds,
)

RESULT_SCHEMA = "paired_missingness_bounds.v1"
METHOD = "planned_paired_binary_identification_bounds.v1"


def configure(parser: argparse.ArgumentParser) -> None:
    parser.description = (
        "Bound the planned paired binary difference while keeping observed arm values fixed. "
        "This is not a confidence interval or an approval."
    )
    configure_source(parser)
    configure_output(parser)


def produce(args: argparse.Namespace) -> dict[str, object]:
    data, source = read_common_input(args)
    try:
        bounds = missingness_bounds(
            tuple((case.baseline.value, case.candidate.value) for case in data.cases)
        )
    except PairedSensitivityError as exc:
        raise common_input_error(str(exc), "/input") from exc
    return stated({
        "schema": RESULT_SCHEMA,
        "method": METHOD,
        "state": "bounded",
        "source": source,
        "selection": {
            "stage": data.stage,
            "split": data.split,
            "primary_repeat_index": 0,
        },
        "counts": {
            "planned_cases": bounds.planned_cases,
            "complete_cases": bounds.complete_cases,
            "incomplete_cases": bounds.incomplete_cases,
            "unavailable_slots": bounds.unavailable_slots,
            "additional_repeat_slots_excluded": data.additional_repeat_slots_excluded,
        },
        "bounds": {
            "lower_numerator": bounds.lower_numerator,
            "upper_numerator": bounds.upper_numerator,
            "denominator": bounds.denominator,
            "lower": bounds.lower,
            "upper": bounds.upper,
        },
        "interpretation": "identification_bounds_not_confidence_interval",
        "human_review": "required",
        "merge_authorized": False,
        "execution_authorized": False,
        "limitations": [
            "source_authentication_not_independently_verified",
            "missing_values_can_be_zero_or_one",
            "no_approval_authority",
        ],
    }, data)


def main(argv: list[str]) -> int:
    return run_cli(
        "statistics-bounds",
        argv,
        configure,
        produce,
        ReportOutput(
            (RESULT_SCHEMA, BOUNDS_RESULT),
            human=human_with_external,
            summary=render_bounds,
        ),
    )
