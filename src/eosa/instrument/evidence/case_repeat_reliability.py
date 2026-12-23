"""Case-by-repeat reliability result for one balanced score table.

The input holds one score per case and repeat for one arm. The result keeps
the ANOVA estimates, including negative values, and the coefficients for the
declared number of decision repeats. See
docs/contract/STATISTICS_CASE_REPEAT_METHOD.md for the rules.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Final, cast

from eosa.instrument.evidence.generalizability import (
    GeneralizabilityError,
    case_repeat_analysis,
    reliability,
)

INPUT_SCHEMA: Final = "statistics_case_repeat_input.v1"
RESULT_SCHEMA: Final = "statistics_case_repeat_reliability.v1"
METHOD: Final = "balanced_case_repeat_expected_mean_squares.v1"
LIMITATIONS: Final = (
    "input_is_operator_claim",
    "anova_estimates_can_be_negative",
    "repeats_are_exchangeable_draws",
    "no_registered_criterion",
)


class CaseRepeatInputError(ValueError):
    """The score table is not a valid balanced case-by-repeat input."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _cases(document: Mapping[str, object]) -> list[Sequence[object]]:
    raw = document.get("cases")
    if not isinstance(raw, list):
        raise CaseRepeatInputError("INVALID_SCORE_TABLE")
    seen: set[str] = set()
    rows: list[Sequence[object]] = []
    for item in cast(list[object], raw):
        if not isinstance(item, dict):
            raise CaseRepeatInputError("INVALID_SCORE_TABLE")
        case = cast(dict[str, object], item)
        case_id = case.get("case_id")
        if type(case_id) is not str or not case_id:
            raise CaseRepeatInputError("INVALID_SCORE_TABLE")
        if case_id in seen:
            raise CaseRepeatInputError("DUPLICATE_CASE_ID")
        seen.add(case_id)
        scores = case.get("scores")
        if not isinstance(scores, list):
            raise CaseRepeatInputError("INVALID_SCORE_TABLE")
        rows.append(cast(list[object], scores))
    return rows


def evaluate_case_repeat(document: Mapping[str, object], identity: str) -> dict[str, object]:
    """Return the reliability result for a schema-checked input document."""
    if document.get("schema") != INPUT_SCHEMA:
        raise CaseRepeatInputError("INVALID_SCORE_TABLE")
    design = document.get("design")
    decision_repeats = document.get("decision_repeats")
    rows = _cases(document)
    try:
        analysis = case_repeat_analysis(
            cast(Sequence[Sequence[float]], rows), design=cast(str, design)
        )
        coefficients = reliability(analysis, repeats=cast(int, decision_repeats))
    except GeneralizabilityError as exc:
        raise CaseRepeatInputError(exc.code) from exc
    return {
        "schema": RESULT_SCHEMA,
        "method": METHOD,
        "source": {
            "kind": "operator_supplied",
            "identity": identity,
            "identity_scope": "input_file_bytes",
        },
        "state": "measured",
        "design": analysis.design,
        "counts": {
            "cases": analysis.cases,
            "repeats": analysis.repeats,
            "scores": analysis.cases * analysis.repeats,
        },
        "grand_mean": analysis.grand_mean,
        "mean_squares": [
            {
                "source": square.source,
                "df": square.df,
                "sum_of_squares": square.sum_of_squares,
                "mean_square": square.mean_square,
            }
            for square in analysis.mean_squares
        ],
        "components": [
            {"source": source, "estimate": estimate} for source, estimate in analysis.components
        ],
        "negative_components": list(analysis.negative_components),
        "reliability": {
            "decision_repeats": coefficients.repeats,
            "relative": coefficients.relative,
            "absolute": coefficients.absolute,
        },
        "limitations": list(LIMITATIONS),
    }
