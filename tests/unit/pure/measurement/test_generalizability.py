"""Case-by-repeat variance components against the R ANOVA and lme4 fixture."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, cast

import pytest
from _repo_paths import repo_root
from hypothesis import given
from hypothesis import strategies as st

from eosa.instrument.evidence.generalizability import (
    CASE_X_REPEAT,
    DESIGNS,
    REPEAT_WITHIN_CASE,
    CaseRepeatAnalysis,
    GeneralizabilityError,
    case_repeat_analysis,
    reliability,
)

FIXTURE = (
    repo_root(Path(__file__).resolve())
    / "fixtures/conformance/statistics-gtheory-v1/case-repeat-v1.json"
)
DATA = cast(dict[str, Any], json.loads(FIXTURE.read_text(encoding="utf-8")))
ANOVA_REL = float(DATA["tolerance"]["anova"]["relative"])
ANOVA_ABS = float(DATA["tolerance"]["anova"]["absolute"])
LME4_ABS = float(DATA["tolerance"]["lme4"]["absolute"])
DECLARED_LME4_ABS = 1e-7
MIN_LME4_COMPARISONS = 10
CASES = [
    pytest.param(dataset, design, id=f"{dataset['name']}-{design}")
    for dataset in DATA["datasets"]
    for design in DESIGNS
]


def _close(actual: float, expected: float) -> bool:
    return math.isclose(actual, expected, rel_tol=ANOVA_REL, abs_tol=ANOVA_ABS)


def _analysis(dataset: dict[str, Any], design: str) -> CaseRepeatAnalysis:
    return case_repeat_analysis(dataset["scores"], design=design)


def test_fixture_declares_its_reference_and_tolerance() -> None:
    assert DATA["reference"]["lme4"] == "2.0.1"
    assert DATA["reference"]["r"].startswith("R version 4.5.2 ")
    assert LME4_ABS == DECLARED_LME4_ABS
    comparable = [
        (dataset["name"], design)
        for dataset in DATA["datasets"]
        for design in DESIGNS
        if dataset["designs"][design]["lme4_comparable"]
    ]
    assert len(comparable) >= MIN_LME4_COMPARISONS


@pytest.mark.parametrize(("dataset", "design"), CASES)
def test_mean_squares_and_components_match_r_anova(dataset: dict[str, Any], design: str) -> None:
    expected = dataset["designs"][design]
    result = _analysis(dataset, design)
    assert (result.cases, result.repeats) == (dataset["cases"], dataset["repeats"])
    squares = {square.source: square for square in result.mean_squares}
    assert list(squares) == list(expected["anova"]["mean_squares"])
    for source, want in expected["anova"]["mean_squares"].items():
        got = squares[source]
        assert got.df == want["df"]
        assert _close(got.sum_of_squares, want["sum_of_squares"]), source
        assert _close(got.mean_square, want["mean_square"]), source
    assert [name for name, _ in result.components] == list(expected["anova"]["components"])
    for source, want in expected["anova"]["components"].items():
        assert _close(result.component(source), want), source
    assert list(result.negative_components) == expected["negative_components"]


@pytest.mark.parametrize(("dataset", "design"), CASES)
def test_components_match_lme4_reml_within_declared_tolerance(
    dataset: dict[str, Any], design: str
) -> None:
    expected = dataset["designs"][design]
    if not expected["lme4_comparable"]:
        # A negative ANOVA estimate puts REML on the boundary. The two
        # estimators then differ by definition.
        assert expected["negative_components"] or expected["lme4"]["singular"]
        return
    result = _analysis(dataset, design)
    for source, want in expected["lme4"]["components"].items():
        assert abs(result.component(source) - want) <= LME4_ABS, source


@pytest.mark.parametrize(("dataset", "design"), CASES)
def test_reliability_matches_r_reference(dataset: dict[str, Any], design: str) -> None:
    want = dataset["designs"][design]["anova"]["coefficients"]
    got = reliability(_analysis(dataset, design), repeats=dataset["repeats"])
    assert got.repeats == dataset["repeats"]
    for name, value in (("relative", got.relative), ("absolute", got.absolute)):
        if want[name] is None:
            assert value is None
        else:
            assert value is not None
            assert _close(value, want[name]), name


def test_negative_case_estimate_gives_zero_coefficient() -> None:
    dataset = next(item for item in DATA["datasets"] if item["name"] == "negative-case-12x3")
    result = _analysis(dataset, REPEAT_WITHIN_CASE)
    assert result.negative_components == ("case",)
    assert result.component("case") < 0
    coefficients = reliability(result, repeats=3)
    assert coefficients.relative == 0.0
    assert coefficients.absolute == 0.0


def test_nested_design_has_equal_relative_and_absolute_coefficients() -> None:
    dataset = DATA["datasets"][0]
    coefficients = reliability(_analysis(dataset, REPEAT_WITHIN_CASE), repeats=5)
    assert coefficients.relative == coefficients.absolute


def test_crossed_repeat_variance_lowers_only_the_absolute_coefficient() -> None:
    dataset = DATA["datasets"][0]
    result = _analysis(dataset, CASE_X_REPEAT)
    assert result.component("repeat") > 0
    coefficients = reliability(result, repeats=3)
    assert coefficients.relative is not None and coefficients.absolute is not None
    assert coefficients.absolute < coefficients.relative


def test_more_decision_repeats_raise_reliability() -> None:
    result = _analysis(DATA["datasets"][3], CASE_X_REPEAT)
    values = [reliability(result, repeats=count).relative for count in (1, 3, 10)]
    assert all(value is not None for value in values)
    assert cast(list[float], values) == sorted(cast(list[float], values))


def test_constant_scores_have_no_coefficient() -> None:
    for design in DESIGNS:
        result = case_repeat_analysis([[1, 1], [1, 1], [1, 1]], design=design)
        assert all(value == 0 for _, value in result.components)
        coefficients = reliability(result, repeats=2)
        assert coefficients.relative is None
        assert coefficients.absolute is None


def test_cases_differ_and_repeats_agree_gives_full_reliability() -> None:
    result = case_repeat_analysis([[0, 0, 0], [1, 1, 1], [1, 1, 1]], design=CASE_X_REPEAT)
    coefficients = reliability(result, repeats=1)
    assert coefficients.relative == 1.0
    assert coefficients.absolute == 1.0


@pytest.mark.parametrize(
    ("rows", "design", "code"),
    (
        ([[1, 0], [0, 1]], "case_by_repeat", "UNKNOWN_DESIGN"),
        ([[1, 0]], CASE_X_REPEAT, "INSUFFICIENT_CASES"),
        ([], CASE_X_REPEAT, "INSUFFICIENT_CASES"),
        ([[1], [0]], CASE_X_REPEAT, "INSUFFICIENT_REPEATS"),
        ([[1, 0], [0, 1, 1]], CASE_X_REPEAT, "UNBALANCED_DESIGN"),
        ([[1, 0], [0]], REPEAT_WITHIN_CASE, "UNBALANCED_DESIGN"),
        ([[1, 0], "01"], CASE_X_REPEAT, "UNBALANCED_DESIGN"),
        ([[1, 0], [0, None]], CASE_X_REPEAT, "INVALID_SCORE"),
        ([[1, 0], [0, True]], CASE_X_REPEAT, "INVALID_SCORE"),
        ([[1, 0], [0, math.nan]], CASE_X_REPEAT, "INVALID_SCORE"),
        ([[1, 0], [0, math.inf]], REPEAT_WITHIN_CASE, "INVALID_SCORE"),
        ([[1, 0], [0, "1"]], CASE_X_REPEAT, "INVALID_SCORE"),
    ),
)
def test_invalid_input_is_refused(rows: Any, design: str, code: str) -> None:
    with pytest.raises(GeneralizabilityError) as caught:
        case_repeat_analysis(rows, design=design)
    assert caught.value.code == code


def test_too_many_scores_is_refused() -> None:
    rows = [[0.0, 1.0]] * 500_001
    with pytest.raises(GeneralizabilityError) as caught:
        case_repeat_analysis(rows, design=CASE_X_REPEAT)
    assert caught.value.code == "TOO_MANY_SCORES"


@pytest.mark.parametrize("repeats", (0, -1, 1.5, True))
def test_invalid_decision_repeats_are_refused(repeats: Any) -> None:
    result = case_repeat_analysis([[1, 0], [0, 0]], design=CASE_X_REPEAT)
    with pytest.raises(GeneralizabilityError) as caught:
        reliability(result, repeats=repeats)
    assert caught.value.code == "INVALID_DECISION_REPEATS"


SCORES = st.integers(min_value=2, max_value=6).flatmap(
    lambda width: st.lists(
        st.lists(
            st.integers(min_value=-50, max_value=50).map(lambda value: value / 10),
            min_size=width,
            max_size=width,
        ),
        min_size=2,
        max_size=8,
    )
)


@given(rows=SCORES, design=st.sampled_from(DESIGNS), shift=st.integers(-5, 5))
def test_components_ignore_a_constant_shift(
    rows: list[list[float]], design: str, shift: int
) -> None:
    base = case_repeat_analysis(rows, design=design)
    moved = case_repeat_analysis([[value + shift for value in row] for row in rows], design=design)
    for (name, left), (_, right) in zip(base.components, moved.components, strict=True):
        assert math.isclose(left, right, rel_tol=1e-9, abs_tol=1e-9), name


@given(rows=SCORES, design=st.sampled_from(DESIGNS))
def test_components_ignore_case_order(rows: list[list[float]], design: str) -> None:
    base = case_repeat_analysis(rows, design=design)
    reordered = case_repeat_analysis(list(reversed(rows)), design=design)
    for (name, left), (_, right) in zip(base.components, reordered.components, strict=True):
        assert math.isclose(left, right, rel_tol=1e-9, abs_tol=1e-12), name


@given(rows=SCORES, design=st.sampled_from(DESIGNS))
def test_sums_of_squares_add_up_to_the_total(rows: list[list[float]], design: str) -> None:
    result = case_repeat_analysis(rows, design=design)
    values = [value for row in rows for value in row]
    mean = math.fsum(values) / len(values)
    total = math.fsum((value - mean) ** 2 for value in values)
    parts = math.fsum(square.sum_of_squares for square in result.mean_squares)
    assert math.isclose(parts, total, rel_tol=1e-9, abs_tol=1e-9)
    assert sum(square.df for square in result.mean_squares) == len(values) - 1
