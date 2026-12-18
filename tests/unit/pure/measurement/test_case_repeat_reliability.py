"""Case-by-repeat reliability result against the R ANOVA fixture."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, cast

import pytest
from _repo_paths import repo_root

from eosa.instrument.evidence.case_repeat_reliability import (
    INPUT_SCHEMA,
    METHOD,
    RESULT_SCHEMA,
    CaseRepeatInputError,
    evaluate_case_repeat,
)
from eosa.instrument.evidence.generalizability import DESIGNS

FIXTURE = (
    repo_root(Path(__file__).resolve())
    / "fixtures/conformance/statistics-gtheory-v1/case-repeat-v1.json"
)
DATA = cast(dict[str, Any], json.loads(FIXTURE.read_text(encoding="utf-8")))
IDENTITY = "sha256:" + "1" * 64
ANOVA_REL = 1e-10
ANOVA_ABS = 1e-12


def _document(scores: list[list[float]], design: str, decision_repeats: int) -> dict[str, Any]:
    return {
        "schema": INPUT_SCHEMA,
        "design": design,
        "decision_repeats": decision_repeats,
        "cases": [
            {"case_id": f"case-{index:03d}", "scores": row} for index, row in enumerate(scores)
        ],
    }


def _close(actual: object, expected: object) -> bool:
    if expected is None:
        return actual is None
    return math.isclose(
        cast(float, actual), cast(float, expected), rel_tol=ANOVA_REL, abs_tol=ANOVA_ABS
    )


@pytest.mark.parametrize(
    ("dataset", "design"),
    [
        pytest.param(dataset, design, id=f"{dataset['name']}-{design}")
        for dataset in DATA["datasets"]
        for design in DESIGNS
    ],
)
def test_result_matches_the_r_anova_fixture(dataset: dict[str, Any], design: str) -> None:
    expected = dataset["designs"][design]["anova"]
    result = evaluate_case_repeat(
        _document(dataset["scores"], design, dataset["repeats"]), IDENTITY
    )
    assert result["schema"] == RESULT_SCHEMA
    assert result["method"] == METHOD
    assert result["source"] == {
        "kind": "operator_supplied",
        "identity": IDENTITY,
        "identity_scope": "input_file_bytes",
    }
    assert result["counts"] == {
        "cases": dataset["cases"],
        "repeats": dataset["repeats"],
        "scores": dataset["cases"] * dataset["repeats"],
    }
    components = {
        item["source"]: item["estimate"]
        for item in cast(list[dict[str, Any]], result["components"])
    }
    assert list(components) == list(expected["components"])
    for source, value in expected["components"].items():
        assert _close(components[source], value), source
    squares = cast(list[dict[str, Any]], result["mean_squares"])
    assert [item["source"] for item in squares] == list(expected["mean_squares"])
    for item in squares:
        want = expected["mean_squares"][item["source"]]
        assert item["df"] == want["df"]
        assert _close(item["mean_square"], want["mean_square"])
    coefficients = cast(dict[str, Any], result["reliability"])
    assert coefficients["decision_repeats"] == dataset["repeats"]
    assert _close(coefficients["relative"], expected["coefficients"]["relative"])
    assert _close(coefficients["absolute"], expected["coefficients"]["absolute"])
    assert result["negative_components"] == dataset["designs"][design]["negative_components"]


def test_case_order_does_not_change_the_result() -> None:
    dataset = DATA["datasets"][1]
    document = _document(dataset["scores"], "case_x_repeat", 5)
    reordered = dict(document, cases=list(reversed(document["cases"])))
    assert evaluate_case_repeat(document, IDENTITY) == evaluate_case_repeat(reordered, IDENTITY)


@pytest.mark.parametrize(
    ("change", "code"),
    (
        (
            {"cases": [{"case_id": "a", "scores": [1, 0]}, {"case_id": "a", "scores": [0, 1]}]},
            "DUPLICATE_CASE_ID",
        ),
        (
            {"cases": [{"case_id": "a", "scores": [1, 0]}, {"case_id": "b", "scores": [0]}]},
            "UNBALANCED_DESIGN",
        ),
        ({"cases": [{"case_id": "a", "scores": [1, 0]}]}, "INSUFFICIENT_CASES"),
        (
            {"cases": [{"case_id": "a", "scores": [1, 0]}, {"case_id": "", "scores": [0, 1]}]},
            "INVALID_SCORE_TABLE",
        ),
        ({"cases": [{"case_id": "a", "scores": [1, 0]}, ["b", [0, 1]]]}, "INVALID_SCORE_TABLE"),
        (
            {"cases": [{"case_id": "a", "scores": [1, 0]}, {"case_id": "b", "scores": [0, True]}]},
            "INVALID_SCORE",
        ),
        ({"cases": {"a": [1, 0]}}, "INVALID_SCORE_TABLE"),
        ({"design": "crossed"}, "UNKNOWN_DESIGN"),
        ({"decision_repeats": 0}, "INVALID_DECISION_REPEATS"),
        ({"schema": "statistics_case_repeat_input.v2"}, "INVALID_SCORE_TABLE"),
    ),
)
def test_invalid_input_is_refused(change: dict[str, Any], code: str) -> None:
    document = _document([[1, 0], [0, 1]], "case_x_repeat", 2) | change
    with pytest.raises(CaseRepeatInputError) as caught:
        evaluate_case_repeat(document, IDENTITY)
    assert caught.value.code == code
