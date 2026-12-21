from __future__ import annotations

import json
from pathlib import Path
from typing import Any, cast

import pytest

from eosa.instrument.evidence.checklist_table import ChecklistError, project_checklist

TABLE_SHA = "sha256:" + "a" * 64


def checklist() -> dict[str, Any]:
    fixture = Path(__file__).parents[4] / "fixtures/examples/statistics/checklist-table.json"
    return cast(dict[str, Any], json.loads(fixture.read_bytes()))


def test_projection_preserves_conditions_omissions_and_cross_pair_dependence() -> None:
    result = cast(dict[str, Any], project_checklist(checklist(), TABLE_SHA))
    assert result["omitted_cells"] == 2  # noqa: PLR2004
    baseline = result["evidence"][0]["evidence_result"]["items"][2]
    candidate = result["evidence"][1]["evidence_result"]["items"][2]
    assert (baseline["availability"], baseline["applicability"]) == ("missing", "unknown")
    assert (candidate["availability"], candidate["applicability"]) == (
        "abstained",
        "not_applicable",
    )
    assert result["case_groups"]["clusters"] == [
        {
            "group_id": "shared",
            "case_ids": [
                f"pair-{i}:{item}"
                for i in range(2)
                for item in ("normal", "negative-control", "conditional")
            ],
        }
    ]
    assert result["binary_run_inventory"]["groups"][0]["records"][1]["outcome"] == 0


@pytest.mark.parametrize(
    "member,change,reason",
    [
        ("units", {"unit_id": "candidate-0"}, "DUPLICATE_UNIT_ID"),
        ("units", {"cluster_id": "other"}, "PAIR_CLUSTER_MISMATCH"),
        ("items", {"item_id": "unknown"}, "ITEM_NOT_PLANNED"),
        ("items", {"item_id": "negative-control"}, "DUPLICATE_UNIT_ITEM"),
        ("items", {"null_reason": "not_applicable"}, "ITEM_CONDITION_INCONSISTENT"),
        ("items", {"value": None}, "ITEM_CONDITION_INCONSISTENT"),
        ("planned_items", {"item_id": "negative-control"}, "DUPLICATE_PLANNED_ITEM"),
    ],
)
def test_projection_refuses_inconsistent_cells_and_identifiers(
    member: str,
    change: dict[str, object],
    reason: str,
) -> None:
    document = checklist()
    rows = document["units"][0]["items"] if member == "items" else document[member]
    rows[0].update(change)
    with pytest.raises(ChecklistError, match=f"^{reason}$"):
        project_checklist(document, TABLE_SHA)


def test_missing_paired_run_must_be_declared_explicitly() -> None:
    document = checklist()
    document["units"].pop()
    with pytest.raises(ChecklistError, match="^PLANNED_PAIR_ARM_MISSING$"):
        project_checklist(document, TABLE_SHA)
    document = checklist()
    document["units"][-1]["items"] = []
    result = cast(dict[str, Any], project_checklist(document, TABLE_SHA))
    assert result["paired_input"]["cases"][-1]["candidate"]["status"] == "missing"


def test_single_arm_inventory_has_zero_one_or_missing_run_verdict() -> None:
    document = checklist()
    document.update(stage=None, split=None, cluster_unit=None)
    template = document["units"][0]
    document["units"] = [
        template
        | {
            "unit_id": f"example-{i}",
            "pair_id": None,
            "cluster_id": None,
            "items": [
                {
                    "item_id": item["item_id"],
                    "value": value,
                    "null_reason": "abstained" if value is None else None,
                }
                for item, value in zip(document["planned_items"], values, strict=True)
            ],
        }
        for i, values in enumerate([(True, True, True), (True, True, None), (False, True, None)])
    ]
    result = cast(dict[str, Any], project_checklist(document, TABLE_SHA))
    assert result["paired_input"] is None
    assert result["case_groups"] is None
    first, second, third = result["binary_run_inventory"]["groups"][0]["records"]
    assert first["outcome"] == 1
    assert second["missing_reason"] == "unknown"
    assert third["outcome"] == 0


def test_a_run_that_never_started_stays_missing_in_every_projection() -> None:
    document = checklist()
    document["units"][-1]["items"] = []
    result = cast(dict[str, Any], project_checklist(document, TABLE_SHA))
    items = result["evidence"][-1]["evidence_result"]["items"]
    assert len(items) == len(document["planned_items"])
    assert {(item["availability"], item["value"], item["reason"]) for item in items} == {
        ("missing", None, "SOURCE_MISSING")
    }
    cells = [case["candidate"] for case in result["paired_input"]["cases"][-len(items) :]]
    assert cells == [{"status": "missing", "reason": "unknown"}] * len(items)
    record = result["binary_run_inventory"]["groups"][0]["records"][-1]
    assert record["missing_reason"] == "unknown" and "outcome" not in record
