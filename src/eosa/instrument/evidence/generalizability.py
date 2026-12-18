"""Balanced case-by-repeat generalizability analysis from expected mean squares.

The input is one score per case and repeat. Every case must have the same
number of repeats. Two designs are available:

- ``case_x_repeat``: repeats are crossed with cases. Repeat index ``j`` is the
  same condition for every case, for example the same batch.
- ``repeat_within_case``: repeats are nested in cases. Repeat index ``j`` has no
  shared meaning across cases.

The estimates are the ANOVA (method of moments) estimates. They can be
negative. ``reliability`` sets negative estimates to zero before it computes a
coefficient. For a balanced design with positive estimates, these values equal
the REML estimates.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import cast

CASE_X_REPEAT = "case_x_repeat"
REPEAT_WITHIN_CASE = "repeat_within_case"
DESIGNS = (CASE_X_REPEAT, REPEAT_WITHIN_CASE)
MIN_CASES = 2
MIN_REPEATS = 2
MAX_CELLS = 1_000_000
# The magnitude limit keeps every square and sum of squares finite.
MAX_ABS_SCORE = 1e100
MAX_DECISION_REPEATS = 1_000_000


class GeneralizabilityError(ValueError):
    """Invalid scores, design, or decision-study size."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


@dataclass(frozen=True, slots=True)
class MeanSquare:
    source: str
    df: int
    sum_of_squares: float
    mean_square: float


@dataclass(frozen=True, slots=True)
class CaseRepeatAnalysis:
    design: str
    cases: int
    repeats: int
    grand_mean: float
    mean_squares: tuple[MeanSquare, ...]
    components: tuple[tuple[str, float], ...]

    def component(self, source: str) -> float:
        for name, value in self.components:
            if name == source:
                return value
        raise KeyError(source)

    @property
    def negative_components(self) -> tuple[str, ...]:
        return tuple(name for name, value in self.components if value < 0)


@dataclass(frozen=True, slots=True)
class Reliability:
    repeats: int
    relative: float | None
    absolute: float | None


def _score(value: object) -> float:
    if type(value) not in (int, float):
        raise GeneralizabilityError("INVALID_SCORE")
    try:
        number = float(cast(int | float, value))
    except OverflowError:
        raise GeneralizabilityError("SCORE_OUT_OF_RANGE") from None
    if math.isnan(number):
        raise GeneralizabilityError("INVALID_SCORE")
    if not abs(number) <= MAX_ABS_SCORE:
        raise GeneralizabilityError("SCORE_OUT_OF_RANGE")
    return number


def _scores(rows: object) -> tuple[tuple[float, ...], ...]:
    if not isinstance(rows, (list, tuple)):
        raise GeneralizabilityError("INVALID_SCORE_TABLE")
    table_rows = cast(Sequence[object], rows)
    if not all(isinstance(row, (list, tuple)) for row in table_rows):
        raise GeneralizabilityError("INVALID_SCORE_TABLE")
    rows_seq = cast(Sequence[Sequence[object]], table_rows)
    if len(rows_seq) < MIN_CASES:
        raise GeneralizabilityError("INSUFFICIENT_CASES")
    width = len(rows_seq[0])
    if width < MIN_REPEATS:
        raise GeneralizabilityError("INSUFFICIENT_REPEATS")
    if any(len(row) != width for row in rows_seq):
        raise GeneralizabilityError("UNBALANCED_DESIGN")
    if len(rows_seq) * width > MAX_CELLS:
        raise GeneralizabilityError("TOO_MANY_SCORES")
    return tuple(tuple(_score(value) for value in row) for row in rows_seq)


def _squares(values: Sequence[float], center: float) -> float:
    return math.fsum((value - center) ** 2 for value in values)


def case_repeat_analysis(rows: Sequence[Sequence[float]], *, design: str) -> CaseRepeatAnalysis:
    """Estimate variance components for a balanced case-by-repeat table.

    ``rows[i][j]`` is the score of case ``i`` in repeat ``j``.
    """
    if design not in DESIGNS:
        raise GeneralizabilityError("UNKNOWN_DESIGN")
    table = _scores(rows)
    cases, repeats = len(table), len(table[0])
    grand = math.fsum(value for row in table for value in row) / (cases * repeats)
    case_means = [math.fsum(row) / repeats for row in table]
    case_ss = repeats * _squares(case_means, grand)
    case_df = cases - 1
    if design == CASE_X_REPEAT:
        repeat_means = [math.fsum(row[j] for row in table) / cases for j in range(repeats)]
        repeat_ss = cases * _squares(repeat_means, grand)
        residual_ss = math.fsum(
            (value - case_means[i] - repeat_means[j] + grand) ** 2
            for i, row in enumerate(table)
            for j, value in enumerate(row)
        )
        repeat_df = repeats - 1
        residual_df = case_df * repeat_df
        squares = (
            MeanSquare("case", case_df, case_ss, case_ss / case_df),
            MeanSquare("repeat", repeat_df, repeat_ss, repeat_ss / repeat_df),
            MeanSquare("residual", residual_df, residual_ss, residual_ss / residual_df),
        )
        residual = squares[2].mean_square
        components = (
            ("case", (squares[0].mean_square - residual) / repeats),
            ("repeat", (squares[1].mean_square - residual) / cases),
            ("residual", residual),
        )
    else:
        residual_ss = math.fsum(_squares(row, case_means[i]) for i, row in enumerate(table))
        residual_df = cases * (repeats - 1)
        squares = (
            MeanSquare("case", case_df, case_ss, case_ss / case_df),
            MeanSquare("residual", residual_df, residual_ss, residual_ss / residual_df),
        )
        residual = squares[1].mean_square
        components = (
            ("case", (squares[0].mean_square - residual) / repeats),
            ("residual", residual),
        )
    return CaseRepeatAnalysis(design, cases, repeats, grand, squares, components)


def reliability(analysis: CaseRepeatAnalysis, *, repeats: int) -> Reliability:
    """Return the coefficients for a mean over ``repeats`` repeats per case.

    ``relative`` is the generalizability coefficient. ``absolute`` is the
    dependability coefficient. Negative component estimates count as zero.
    A coefficient is ``None`` when its denominator is zero.
    """
    if type(repeats) is not int or not 1 <= repeats <= MAX_DECISION_REPEATS:
        raise GeneralizabilityError("INVALID_DECISION_REPEATS")
    case = max(analysis.component("case"), 0.0)
    residual = max(analysis.component("residual"), 0.0)
    repeat = max(analysis.component("repeat"), 0.0) if analysis.design == CASE_X_REPEAT else 0.0
    return Reliability(
        repeats,
        _ratio(case, case + residual / repeats),
        _ratio(case, case + (repeat + residual) / repeats),
    )


def _ratio(numerator: float, denominator: float) -> float | None:
    return numerator / denominator if denominator > 0 else None
