"""Decision-table rows, refusal codes, and result-value refusal for method selection."""

from __future__ import annotations

import ast
import sys
from copy import deepcopy
from pathlib import Path
from typing import Any, cast

import pytest
from _repo_paths import repo_root

from eosa.instrument.evidence.statistics_selection import (
    DECISION_TABLE_DIGEST,
    GOALS,
    RULES,
    SelectionInputError,
    parse_declaration,
    select_methods,
)

ROOT = repo_root(Path(__file__).resolve())
IDENTITY = "sha256:" + "0" * 64
# A changed rule, check, code, or next action must change this pin and the contract docs.
PINNED_TABLE_DIGEST = "sha256:c3ec0bf6d2e995b06359451b0ca22b5cd3e64bb5a113db2a35cb17c8aa30ac86"
PAIRED = "compare_versions.paired_common.v1"
BOUNDS = "compare_versions.missingness_bounds.v1"
RARE = "violation_rate.rare_upper.v1"
RELIABILITY = "judge_reliability.case_repeat_gtheory.v1"


def _declaration(**changes: Any) -> dict[str, Any]:
    document: dict[str, Any] = {
        "schema": "statistics_selection_input.v1",
        "goals": ["compare_versions", "violation_rate"],
        "measurement": {"kind": "binary", "levels": None},
        "structure": {
            "arms": 2,
            "pairing": "paired_by_case",
            "unit_of_analysis": "case",
            "independent_units": True,
            "planned_inventory": True,
        },
        "counts": {
            "planned_cases": 12,
            "complete_cases": 11,
            "unavailable_slots": 2,
            "runs": 3,
            "judges": 1,
            "dimensions": 1,
            "agent_configs": 2,
        },
    }
    for path, value in changes.items():
        target = document
        *parents, leaf = path.split("__")
        for parent in parents:
            target = target[parent]
        target[leaf] = value
    return document


def _outcome(document: dict[str, Any]) -> dict[str, list[str] | None]:
    """Map each rule to None when selected, or to its refusal codes."""
    report = cast(dict[str, Any], select_methods(parse_declaration(document), IDENTITY))
    outcome: dict[str, list[str] | None] = {}
    goal: dict[str, Any]
    for goal in report["goals"]:
        for method in goal["selected"]:
            outcome[method["rule"]] = None
        for method in goal["refused"]:
            outcome[method["rule"]] = method["codes"]
    return outcome


def test_decision_table_digest_is_pinned() -> None:
    assert DECISION_TABLE_DIGEST == PINNED_TABLE_DIGEST


def test_only_existing_eosa_methods_are_registered() -> None:
    assert [(rule.rule, rule.command) for rule in RULES] == [
        (PAIRED, "statistics-paired"),
        (BOUNDS, "statistics-bounds"),
        (RARE, "statistics-rare"),
        (RELIABILITY, "statistics-ledger"),
    ]


def test_complete_binary_paired_declaration_selects_every_registered_row() -> None:
    assert _outcome(_declaration()) == {PAIRED: None, BOUNDS: None, RARE: None}


# One variant per check. Each variant breaks one premise of the decision table.
@pytest.mark.parametrize(
    "changes,expected",
    (
        (
            {"measurement__kind": "continuous"},
            {
                PAIRED: ["MEASUREMENT_TYPE_MISMATCH"],
                BOUNDS: ["MEASUREMENT_TYPE_MISMATCH"],
                RARE: ["MEASUREMENT_TYPE_MISMATCH"],
            },
        ),
        (
            {"structure__pairing": "unpaired"},
            {
                PAIRED: ["DESIGN_MISMATCH"],
                BOUNDS: ["DESIGN_MISMATCH"],
                RARE: ["DESIGN_MISMATCH"],
            },
        ),
        (
            {"structure__arms": 3},
            {
                PAIRED: ["DESIGN_MISMATCH"],
                BOUNDS: ["DESIGN_MISMATCH"],
                RARE: ["DESIGN_MISMATCH"],
            },
        ),
        (
            {"structure__planned_inventory": False},
            {
                PAIRED: ["NO_PLANNED_INVENTORY"],
                BOUNDS: ["NO_PLANNED_INVENTORY"],
                RARE: ["NO_PLANNED_INVENTORY"],
            },
        ),
        (
            {"structure__unit_of_analysis": "repeat"},
            {
                PAIRED: ["UNIT_OF_ANALYSIS_MISMATCH"],
                BOUNDS: ["UNIT_OF_ANALYSIS_MISMATCH"],
                RARE: ["UNIT_OF_ANALYSIS_MISMATCH"],
            },
        ),
        (
            {"structure__independent_units": False},
            {PAIRED: ["NOT_INDEPENDENT_UNITS"], BOUNDS: None, RARE: ["NOT_INDEPENDENT_UNITS"]},
        ),
        (
            {"counts__complete_cases": 1, "counts__unavailable_slots": 11},
            {PAIRED: ["INSUFFICIENT_PAIRS"], BOUNDS: None, RARE: None},
        ),
    ),
)
def test_each_check_refuses_only_the_rows_that_need_it(
    changes: dict[str, Any], expected: dict[str, list[str] | None]
) -> None:
    assert _outcome(_declaration(**changes)) == expected


def test_refusal_lists_every_failed_check_in_table_order() -> None:
    document = _declaration(
        **{
            "measurement__kind": "ordinal",
            "measurement__levels": 5,
            "structure__planned_inventory": False,
            "structure__independent_units": False,
        }
    )
    assert _outcome(document)[PAIRED] == [
        "MEASUREMENT_TYPE_MISMATCH",
        "NO_PLANNED_INVENTORY",
        "NOT_INDEPENDENT_UNITS",
    ]


UNREGISTERED_GOALS = [
    goal
    for goal in GOALS
    if goal not in {"compare_versions", "violation_rate", "judge_reliability"}
]


def _reliability(**changes: Any) -> list[str] | None:
    return _outcome(_declaration(goals=["judge_reliability"], **changes))[RELIABILITY]


@pytest.mark.parametrize("kind", ("binary", "continuous"))
def test_case_repeat_reliability_is_selected_for_repeated_scores(kind: str) -> None:
    assert _reliability(measurement__kind=kind) is None
    assert _reliability(counts__runs=2, counts__planned_cases=12) is None


@pytest.mark.parametrize(
    ("changes", "codes"),
    (
        ({"counts__runs": 1}, ["INSUFFICIENT_RUNS"]),
        (
            {
                "counts__planned_cases": 11,
                "counts__complete_cases": 11,
                "counts__unavailable_slots": 0,
            },
            ["INSUFFICIENT_CASES"],
        ),
        ({"measurement__kind": "cost_time"}, ["MEASUREMENT_TYPE_MISMATCH"]),
        (
            {"measurement__kind": "ordinal", "measurement__levels": 5},
            ["MEASUREMENT_TYPE_MISMATCH"],
        ),
        ({"structure__planned_inventory": False}, ["NO_PLANNED_INVENTORY"]),
        ({"structure__independent_units": False}, ["NOT_INDEPENDENT_UNITS"]),
        (
            {"counts__runs": 1, "structure__independent_units": False},
            ["NOT_INDEPENDENT_UNITS", "INSUFFICIENT_RUNS"],
        ),
    ),
)
def test_case_repeat_reliability_refusals(changes: dict[str, Any], codes: list[str]) -> None:
    assert _reliability(**changes) == codes


def test_case_repeat_reliability_does_not_need_two_paired_arms() -> None:
    assert (
        _reliability(
            structure__arms=1,
            structure__pairing="unpaired",
            structure__unit_of_analysis="repeat",
            counts__complete_cases=12,
            counts__unavailable_slots=0,
        )
        is None
    )


def test_reliability_refusal_codes_have_their_next_actions() -> None:
    report = select_methods(
        parse_declaration(_declaration(goals=["judge_reliability"], counts__runs=1)), IDENTITY
    )
    assert report["next_actions"] == ["COLLECT_MORE_RUNS"]


@pytest.mark.parametrize("goal", UNREGISTERED_GOALS)
def test_goal_without_registered_method_is_refused(goal: str) -> None:
    report = select_methods(parse_declaration(_declaration(goals=[goal])), IDENTITY)
    assert report["state"] == "no_method_selected"
    assert report["goals"] == [
        {
            "goal": goal,
            "state": "no_method_selected",
            "goal_refusal": "NO_REGISTERED_METHOD",
            "selected": [],
            "refused": [],
        }
    ]
    assert report["next_actions"] == ["REVIEW_WITHOUT_REGISTERED_METHOD"]


def test_goals_follow_table_order_and_actions_are_fixed() -> None:
    document = _declaration(
        goals=["case_difficulty", "violation_rate", "compare_versions"],
        **{"structure__independent_units": False},
    )
    report = cast(dict[str, Any], select_methods(parse_declaration(document), IDENTITY))
    assert [goal["goal"] for goal in report["goals"]] == [
        "compare_versions",
        "violation_rate",
        "case_difficulty",
    ]
    assert report["state"] == "methods_selected"
    assert report["next_actions"] == [
        "RUN_SELECTED_METHODS",
        "REVIEW_UNIT_INDEPENDENCE",
        "REVIEW_WITHOUT_REGISTERED_METHOD",
    ]
    assert report["result_values_read"] is False
    assert report["human_review"] == "required"
    assert report["merge_authorized"] is False and report["execution_authorized"] is False


def test_same_declaration_gives_equal_reports() -> None:
    first = select_methods(parse_declaration(_declaration()), IDENTITY)
    second = select_methods(parse_declaration(deepcopy(_declaration())), IDENTITY)
    assert first == second


@pytest.mark.parametrize(
    "key", ("cases", "rows", "outcome", "value", "score", "effect", "interval", "p_value")
)
def test_result_values_are_refused_at_any_depth(key: str) -> None:
    top = _declaration()
    top[key] = []
    nested = _declaration()
    nested["counts"][key] = 0
    for document in (top, nested):
        with pytest.raises(SelectionInputError) as caught:
            parse_declaration(document)
        assert caught.value.code == "RESULT_VALUES_NOT_ALLOWED"


@pytest.mark.parametrize(
    "changes,code",
    (
        ({"counts__complete_cases": 13}, "COMPLETE_CASES_EXCEED_PLANNED"),
        ({"counts__unavailable_slots": 0}, "UNAVAILABLE_SLOTS_INCONSISTENT"),
        ({"counts__unavailable_slots": 3}, "UNAVAILABLE_SLOTS_INCONSISTENT"),
        ({"measurement__kind": "ordinal"}, "ORDINAL_LEVELS_INCONSISTENT"),
        ({"measurement__levels": 4}, "ORDINAL_LEVELS_INCONSISTENT"),
        ({"structure__arms": 1}, "PAIRING_REQUIRES_TWO_ARMS"),
        ({"goals": ["compare_versions", "compare_versions"]}, "INVALID_DECLARATION"),
        ({"goals": []}, "INVALID_DECLARATION"),
        ({"counts__runs": True}, "INVALID_DECLARATION"),
    ),
)
def test_inconsistent_shape_is_an_input_error(changes: dict[str, Any], code: str) -> None:
    with pytest.raises(SelectionInputError) as caught:
        parse_declaration(_declaration(**changes))
    assert caught.value.code == code


def test_selection_module_imports_no_provider_or_network_package() -> None:
    path = ROOT / "src/eosa/instrument/evidence/statistics_selection.py"
    imported: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            imported.add(node.module)
    assert {name for name in imported if name.split(".")[0] not in sys.stdlib_module_names} == {
        "eosa_core.canonical",
        "eosa.instrument.evidence.statistics_case_groups",
        "eosa.instrument.evidence.statistics_cluster_paired",
        "eosa.instrument.evidence.statistics_cost",
    }
