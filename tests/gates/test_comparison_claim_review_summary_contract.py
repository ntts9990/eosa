"""The bounded claim-review summary composes the full contract without operator strings."""

from __future__ import annotations

import argparse
import json
from copy import deepcopy
from pathlib import Path
from typing import Any, cast

import pytest
from jsonschema import ValidationError

from eosa.cli.review_claim import produce
from eosa.instrument.ingest.schema import packaged_validator
from scripts import build_comparison_claim_review_summary as builder

ROOT = Path(__file__).parents[2]
EXAMPLES = ROOT / "fixtures/examples/claims"


def test_summary_contract_is_generated_and_installed_from_full_owner() -> None:
    authored = builder.TARGET
    packaged = ROOT / "src/eosa/_contracts" / authored.name
    expected = (
        json.dumps(builder.build_schema(), ensure_ascii=False, indent=2) + "\n"
    ).encode("utf-8")
    assert authored.read_bytes() == expected
    assert packaged.resolve() == authored.resolve()
    assert packaged.read_bytes() == expected
    full = json.loads(builder.SOURCE.read_text(encoding="utf-8"))
    summary = json.loads(expected)
    for field in (
        "input_digest",
        "input_basis",
        "claim_state",
        "better_basis_statement",
        "rules_applied",
        "limitations",
        "human_review",
        "merge_authorized",
    ):
        assert summary["properties"][field] == full["properties"][field]
    full_flag = full["$defs"]["flag"]["properties"]
    summary_flag = summary["$defs"]["flag_count"]["properties"]
    for field in ("rule", "code", "statement"):
        assert summary_flag[field] == full_flag[field]
    assert summary["$defs"]["next_action"] == full_flag["next_action"]
    cost_schema = summary["properties"]["declared_not_checked"]["properties"]["settings"]["items"][
        "properties"
    ]["cost_per_run"]["oneOf"][1]
    assert cost_schema["required"] == ["amount"]
    assert set(cost_schema["properties"]) == {"amount"}
    packaged_validator("comparison_claim_review_summary.v1")


def test_summary_contract_refuses_authority_and_state_drift() -> None:
    validator = packaged_validator("comparison_claim_review_summary.v1")
    weak = produce(argparse.Namespace(input=EXAMPLES / "weak-claim.json", view="summary"))
    controlled = produce(
        argparse.Namespace(input=EXAMPLES / "controlled-claim.json", view="summary")
    )
    validator.validate(weak)  # pyright: ignore[reportUnknownMemberType]
    validator.validate(controlled)  # pyright: ignore[reportUnknownMemberType]

    mutations: list[dict[str, Any]] = []
    merged = cast(dict[str, Any], deepcopy(controlled))
    merged["merge_authorized"] = True
    mutations.append(merged)

    no_human = cast(dict[str, Any], deepcopy(controlled))
    no_human["human_review"] = "optional"
    mutations.append(no_human)

    wrong_state = cast(dict[str, Any], deepcopy(weak))
    wrong_state["claim_state"] = "not_assessed"
    mutations.append(wrong_state)

    wrong_better = cast(dict[str, Any], deepcopy(controlled))
    wrong_better["better_basis_statement"] = None
    mutations.append(wrong_better)

    wrong_zero_detail = cast(dict[str, Any], deepcopy(controlled))
    wrong_zero_detail["detail_state"]["flagged_evidence"] = "intentionally_omitted"
    mutations.append(wrong_zero_detail)

    wrong_flagged_detail = cast(dict[str, Any], deepcopy(weak))
    wrong_flagged_detail["detail_state"]["flagged_evidence"] = "not_applicable"
    mutations.append(wrong_flagged_detail)

    wrong_cost_detail = cast(dict[str, Any], deepcopy(controlled))
    wrong_cost_detail["detail_state"]["cost_units"] = "not_applicable"
    mutations.append(wrong_cost_detail)

    wrong_no_cost_detail = cast(dict[str, Any], deepcopy(weak))
    wrong_no_cost_detail["detail_state"]["cost_units"] = "intentionally_omitted"
    mutations.append(wrong_no_cost_detail)

    leaked_unit = cast(dict[str, Any], deepcopy(controlled))
    leaked_unit["declared_not_checked"]["settings"][0]["cost_per_run"]["unit"] = "usd"
    mutations.append(leaked_unit)

    for changed in mutations:
        with pytest.raises(ValidationError):
            validator.validate(changed)  # pyright: ignore[reportUnknownMemberType]
