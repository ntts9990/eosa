"""Holm adjustment against the R stats::p.adjust fixture."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, cast

import pytest
from _repo_paths import repo_root
from hypothesis import given
from hypothesis import strategies as st

from eosa.instrument.evidence.multiplicity import MultiplicityError, holm_adjust

FIXTURE = (
    repo_root(Path(__file__).resolve()) / "fixtures/conformance/statistics-gtheory-v1/holm-v1.json"
)
DATA = cast(dict[str, Any], json.loads(FIXTURE.read_text(encoding="utf-8")))


def test_fixture_declares_exact_tolerance() -> None:
    assert DATA["method"] == 'stats::p.adjust(method = "holm")'
    assert DATA["tolerance"] == "exact"


@pytest.mark.parametrize(
    "family", [pytest.param(item, id=item["name"]) for item in DATA["families"]]
)
def test_holm_matches_r_exactly(family: dict[str, Any]) -> None:
    assert holm_adjust(family["p_values"]) == tuple(float(v) for v in family["adjusted"])


@pytest.mark.parametrize(
    ("p_values", "code"),
    (
        ([], "EMPTY_FAMILY"),
        ("0.1", "INVALID_FAMILY"),
        (0.1, "INVALID_FAMILY"),
        (None, "INVALID_FAMILY"),
        ({"a": 0.1}, "INVALID_FAMILY"),
        ([10**400], "INVALID_P_VALUE"),
        ([0.1, 2], "INVALID_P_VALUE"),
        ([float("inf")], "INVALID_P_VALUE"),
        ([[0.1]], "INVALID_P_VALUE"),
        ([0.1, -0.01], "INVALID_P_VALUE"),
        ([0.1, 1.01], "INVALID_P_VALUE"),
        ([float("nan")], "INVALID_P_VALUE"),
        ([None], "INVALID_P_VALUE"),
        ([True], "INVALID_P_VALUE"),
        (["0.1"], "INVALID_P_VALUE"),
    ),
)
def test_invalid_family_is_refused(p_values: Any, code: str) -> None:
    with pytest.raises(MultiplicityError) as caught:
        holm_adjust(p_values)
    assert caught.value.code == code


def test_too_large_family_is_refused() -> None:
    with pytest.raises(MultiplicityError) as caught:
        holm_adjust([0.5] * 100_001)
    assert caught.value.code == "FAMILY_TOO_LARGE"


JSON_VALUES = st.recursive(
    st.none()
    | st.booleans()
    | st.integers(min_value=-(10**400), max_value=10**400)
    | st.floats()
    | st.text(max_size=3),
    lambda children: (
        st.lists(children, max_size=4) | st.dictionaries(st.text(max_size=2), children, max_size=3)
    ),
    max_leaves=20,
)


@given(p_values=JSON_VALUES)
def test_any_json_value_is_adjusted_or_refused_with_a_code(p_values: object) -> None:
    try:
        adjusted = holm_adjust(cast(Any, p_values))
    except MultiplicityError as error:
        assert error.code in {"INVALID_FAMILY", "EMPTY_FAMILY", "INVALID_P_VALUE"}
        return
    assert all(0 <= value <= 1 for value in adjusted)


FAMILIES = st.lists(st.floats(min_value=0, max_value=1), min_size=1, max_size=30)


@given(p_values=FAMILIES)
def test_adjusted_values_are_bounded_and_keep_the_order(p_values: list[float]) -> None:
    adjusted = holm_adjust(p_values)
    for raw, value in zip(p_values, adjusted, strict=True):
        assert raw <= value <= 1
        assert value <= min(1.0, len(p_values) * raw)
    ranked = sorted(range(len(p_values)), key=p_values.__getitem__)
    ordered = [adjusted[index] for index in ranked]
    assert ordered == sorted(ordered)


@given(p_values=FAMILIES, data=st.data())
def test_adjustment_does_not_depend_on_input_order(
    p_values: list[float], data: st.DataObject
) -> None:
    permutation = data.draw(st.permutations(range(len(p_values))))
    adjusted = holm_adjust(p_values)
    permuted = holm_adjust([p_values[index] for index in permutation])
    assert permuted == tuple(adjusted[index] for index in permutation)
