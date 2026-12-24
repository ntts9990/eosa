"""Shared R fixture values and refusal boundaries for the optional method."""

from __future__ import annotations

import json
from copy import deepcopy
from itertools import product
from pathlib import Path
from typing import Any, cast

import pytest
from _repo_paths import repo_root

from eosa.instrument.evidence.common_paired import (
    ASSUMPTIONS,
    CommonPairedError,
    evaluate_common_paired,
)

FIXTURES = repo_root(Path(__file__).resolve()) / "fixtures/conformance/statistics-common-v1"


def _fixture(name: str) -> dict[str, Any]:
    return cast(dict[str, Any], json.loads((FIXTURES / f"common-{name}-v1.json").read_text()))


@pytest.mark.parametrize(
    "name",
    (
        "12",
        "13",
        "missing",
        "endpoint",
        "zeros",
        "one-case",
        "threshold-equal",
        "threshold-below",
        "negative",
    ),
)
def test_common_result_matches_independent_fixture(name: str) -> None:
    fixture = _fixture(name)
    assert evaluate_common_paired(fixture["input"], fixture["policy"]) == fixture["expected"]


def test_case_order_uses_ids_instead_of_input_position() -> None:
    fixture = _fixture("12")
    reordered = deepcopy(fixture["input"])
    reordered["cases"].reverse()
    assert evaluate_common_paired(reordered, fixture["policy"]) == fixture["expected"]


def _apply_patch(fixture: dict[str, Any], change: dict[str, Any]) -> None:
    path = change["path"].split("/")[1:]
    parent: object = fixture
    for segment in path[:-1]:
        if isinstance(parent, list):
            parent = cast(list[object], parent)[int(segment)]
        else:
            parent = cast(dict[str, object], parent)[segment]
    if isinstance(parent, list):
        items = cast(list[object], parent)
        index = int(path[-1])
        if change["op"] == "remove":
            items.pop(index)
        else:
            items[index] = change["value"]
    else:
        mapping = cast(dict[str, object], parent)
        if change["op"] == "remove":
            mapping.pop(path[-1])
        else:
            mapping[path[-1]] = change["value"]


@pytest.mark.parametrize("case", _fixture("invalid")["cases"], ids=lambda case: case["id"])
def test_common_invalid_fixture_is_refused(case: dict[str, Any]) -> None:
    fixture = _fixture(case["base"].removeprefix("common-").removesuffix("-v1.json"))
    for change in case["patch"]:
        _apply_patch(fixture, change)
    with pytest.raises(CommonPairedError):
        evaluate_common_paired(fixture["input"], fixture["policy"])


@pytest.mark.parametrize("case", _fixture("unasserted")["cases"], ids=lambda case: case["id"])
def test_unasserted_assumptions_withhold_inference(case: dict[str, Any]) -> None:
    fixture = _fixture("12")
    for change in case["patch"]:
        _apply_patch(fixture, change)
    result = evaluate_common_paired(fixture["input"], fixture["policy"])
    assert result["state"] == case["expected_state"]
    assert result["reason"] == case["expected_reason"]
    assert result["effect"] is None and result["interval"] is None and result["test"] is None


def test_alpha_overflow_is_an_input_error() -> None:
    fixture = _fixture("12")
    fixture["policy"]["alpha"] = 10**1000
    with pytest.raises(CommonPairedError, match="INVALID_ALPHA"):
        evaluate_common_paired(fixture["input"], fixture["policy"])


def test_alpha_that_rounds_interval_level_to_one_is_refused() -> None:
    fixture = _fixture("12")
    fixture["policy"]["alpha"] = 5e-324
    with pytest.raises(CommonPairedError, match="INVALID_ALPHA"):
        evaluate_common_paired(fixture["input"], fixture["policy"])


@pytest.mark.parametrize("case", _fixture("mc-threshold")["cases"], ids=lambda case: case["id"])
def test_supplied_sign_threshold_decision_uses_full_precision(case: dict[str, Any]) -> None:
    fixture = _fixture("13")
    fixture["policy"]["alpha"] = case["alpha"]
    result = evaluate_common_paired(fixture["input"], fixture["policy"])
    test = cast(dict[str, Any], result["test"])
    assert test["mode"] == "supplied_monte_carlo"
    assert test["p_value"] == case["expected_p"]
    assert test["test_decision"] == case["expected_decision"]


def test_additional_repeat_count_uses_exact_javascript_safe_integer_boundary() -> None:
    fixture = _fixture("12")
    fixture["input"]["additional_repeat_slots_excluded"] = 2**53 - 1
    result = evaluate_common_paired(fixture["input"], fixture["policy"])
    counts = cast(dict[str, object], result["counts"])
    assert counts["additional_repeat_slots_excluded"] == 2**53 - 1
    fixture["input"]["additional_repeat_slots_excluded"] = 2**53
    with pytest.raises(CommonPairedError, match="INVALID_INTEGER"):
        evaluate_common_paired(fixture["input"], fixture["policy"])


def test_a_result_lists_every_reason_and_keeps_the_first() -> None:
    fixture = _fixture("12")
    for blank, single, broken in product(
        (False, True), (False, True), product((False, True), repeat=len(ASSUMPTIONS))
    ):
        document, policy = deepcopy(fixture["input"]), deepcopy(fixture["policy"])
        if single:
            document["cases"] = document["cases"][:1]
            policy["bootstrap_indices"] = [[0]] * policy["bootstrap_replicates"]
        if blank:
            document["cases"][0]["candidate"] = {"status": "missing", "reason": "infra"}
        policy |= {name: not gone for name, gone in zip(ASSUMPTIONS, broken, strict=True)}
        expected = [
            *(["insufficient_cases"] if single else []),
            *(["primary_unavailable"] if blank else []),
            *(f"{name}_unasserted"
              for name, gone in zip(ASSUMPTIONS, broken, strict=True) if gone),
        ]
        result = evaluate_common_paired(document, policy)
        assert result["reason"] == (expected[0] if expected else None)
        if len(expected) > 1:
            assert result["schema"] == "goppi_eosa.paired_binary_common_result.v3"
            assert result["reasons"] == expected
        else:
            assert result["schema"] == "goppi_eosa.paired_binary_common_result.v1"
            assert "reasons" not in result
