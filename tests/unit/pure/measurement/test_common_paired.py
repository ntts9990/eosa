"""Shared R fixture values and refusal boundaries for the optional method."""

from __future__ import annotations

import json
import random
from copy import deepcopy
from itertools import product
from pathlib import Path
from typing import Any, cast

import pytest
from _repo_paths import repo_root

from eosa.instrument.evidence.common_paired import (
    ASSUMPTIONS,
    ENDPOINT_REASONS,
    EXACT_MAX_CASES,
    INPUT_SCHEMA,
    MISSING_REASONS,
    CommonPairedError,
    common_result_consistent,
    evaluate_common_paired,
    generate_common_policy,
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
    assert common_result_consistent(fixture["expected"])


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


def _drawn_result(draw: random.Random, *, complete: bool) -> dict[str, Any]:
    """Compute one result from drawn arms, a drawn alpha and drawn assumptions."""
    reasons = {"missing": sorted(MISSING_REASONS), "endpoint_failure": sorted(ENDPOINT_REASONS)}

    def arm() -> dict[str, object]:
        if complete or draw.random() < 0.8:  # noqa: PLR2004
            return {"status": "observed", "value": draw.randint(0, 1)}
        status = draw.choice(sorted(reasons))
        return {"status": status, "reason": draw.choice(reasons[status])}

    planned = draw.randint(1, EXACT_MAX_CASES + 28)
    cases = [
        {"case_id": f"case-{index:02d}", "baseline": arm(), "candidate": arm()}
        for index in range(planned)
    ]
    policy = generate_common_policy(
        planned,
        draw.randbytes(32),
        replicates=64,
        sign_iterations=64 if planned > EXACT_MAX_CASES else None,
        alpha=draw.choice((0.05, 0.1, 0.25, 0.3, 0.45)),
        asserted_assumptions=frozenset(ASSUMPTIONS[: draw.choice((3, 4, 4, 4))]),
    )
    result = evaluate_common_paired(
        {
            "schema": INPUT_SCHEMA,
            "stage": "held_out",
            "split": "confirm",
            "primary_repeat_index": 0,
            "additional_repeat_slots_excluded": 0,
            "cases": cases,
        },
        policy,
        include_mc_resolution=draw.random() < 0.5,  # noqa: PLR2004
    )
    return cast(dict[str, Any], json.loads(json.dumps(result)))


@pytest.mark.parametrize("complete", [True, False])
def test_every_computed_result_agrees_with_its_own_numbers(complete: bool) -> None:
    draw = random.Random(20261222)
    results = [_drawn_result(draw, complete=complete) for _ in range(150)]
    assert all(common_result_consistent(result) for result in results)
    states = {(result["state"], result["reason"]) for result in results}
    assert (("measured", None) if complete else ("not_measured", "primary_unavailable")) in states


@pytest.mark.parametrize(
    ("name", "path", "value"),
    [
        ("negative", ("effect",), 0.5),
        ("negative", ("direction",), "positive"),
        ("13", ("test", "p_value"), 0.5),
        ("13", ("test", "mode"), "exact"),
        ("13", ("test", "extreme"), 10**6),
        ("13", ("test", "extreme"), 1.0),
        ("12", ("test", "mode"), "supplied_monte_carlo"),
        ("12", ("reason",), "primary_unavailable"),
        ("missing", ("reason",), None),
        ("missing", ("state",), "measured"),
        ("endpoint", ("counts", "endpoint_failure_slots"), 0),
        ("endpoint", ("unavailable_by_reason", 0, "reason"), "unknown"),
        ("one-case", ("reason",), "independent_units_unasserted"),
    ],
)
def test_a_changed_result_disagrees_with_its_own_numbers(
    name: str, path: tuple[str | int, ...], value: object
) -> None:
    result = deepcopy(_fixture(name)["expected"])
    assert common_result_consistent(result)
    parent: Any = result
    for segment in path[:-1]:
        parent = parent[segment]
    assert parent[path[-1]] != value or type(parent[path[-1]]) is not type(value)
    parent[path[-1]] = value
    assert not common_result_consistent(result)


@pytest.mark.parametrize("name", ["12", "13"])
@pytest.mark.parametrize("member", ["extreme", "total"])
def test_a_count_must_stay_a_whole_number_type(name: str, member: str) -> None:
    result = deepcopy(_fixture(name)["expected"])
    result["test"][member] = float(result["test"][member])
    assert not common_result_consistent(result)


def test_an_incomplete_case_cannot_have_two_observed_slots() -> None:
    result = deepcopy(_fixture("missing")["expected"])
    counts = result["counts"]
    hidden = counts["missing_slots"]
    counts["observed_one_slots"] += hidden
    counts["missing_slots"] = 0
    result["unavailable_by_reason"] = []
    observed = counts["observed_one_slots"] + counts["observed_zero_slots"]
    assert observed == counts["planned_slots"]
    assert not common_result_consistent(result)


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
