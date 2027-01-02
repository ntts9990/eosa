"""Generate the bounded comparison-claim review summary from its full contract."""

from __future__ import annotations

import argparse
import json
from copy import deepcopy
from pathlib import Path
from typing import Any, cast

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "contracts/comparison_claim_review.v1.schema.json"
TARGET = ROOT / "contracts/comparison_claim_review_summary.v1.schema.json"


def _summary_declared(full_declared: dict[str, Any]) -> dict[str, Any]:
    declared = deepcopy(full_declared)
    declared["description"] = (
        "The closed claim values, and the counts and cost amounts of each setting "
        "(without operator-chosen cost units), as the operator declared them. "
        "eosa did not check them and does not judge their size."
    )
    cost = declared["properties"]["settings"]["items"]["properties"]["cost_per_run"]
    cost_obj = cost["oneOf"][1]
    cost_obj["required"] = ["amount"]
    cost_obj["properties"] = {"amount": cost_obj["properties"]["amount"]}
    return declared


def build_schema() -> dict[str, Any]:
    full = cast(dict[str, Any], json.loads(SOURCE.read_text(encoding="utf-8")))
    fields = cast(dict[str, Any], full["properties"])
    definitions = cast(dict[str, Any], full["$defs"])
    flag_props = cast(dict[str, Any], definitions["flag"]["properties"])
    better_rule = deepcopy(cast(list[dict[str, Any]], full["allOf"])[0])
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "urn:eosa:contract:comparison_claim_review_summary.v1",
        "title": "comparison_claim_review_summary.v1",
        "description": (
            "Content-minimized summary of one operator-declared comparison claim review. "
            "Flagged evidence pointers, recorded operator values, and cost units are omitted. "
            "No flag does not mean that the claim is true. No score or approval is granted."
        ),
        "type": "object",
        "additionalProperties": False,
        "required": [
            "schema",
            "view",
            "input_digest",
            "input_basis",
            "claim_state",
            "declared_not_checked",
            "better_basis_statement",
            "rules_applied",
            "flag_total",
            "flag_counts",
            "next_actions",
            "detail_state",
            "limitations",
            "human_review",
            "merge_authorized",
        ],
        "properties": {
            "schema": {"const": "comparison_claim_review_summary.v1"},
            "view": {"const": "summary"},
            "input_digest": deepcopy(fields["input_digest"]),
            "input_basis": deepcopy(fields["input_basis"]),
            "claim_state": deepcopy(fields["claim_state"]),
            "declared_not_checked": _summary_declared(fields["declared_not_checked"]),
            "better_basis_statement": deepcopy(fields["better_basis_statement"]),
            "rules_applied": deepcopy(fields["rules_applied"]),
            "flag_total": {"type": "integer", "minimum": 0, "maximum": 128},
            "flag_counts": {
                "type": "array",
                "maxItems": len(flag_props["code"]["enum"]),
                "items": {"$ref": "#/$defs/flag_count"},
                "uniqueItems": True,
            },
            "next_actions": {
                "type": "array",
                "maxItems": len(flag_props["next_action"]["enum"]),
                "items": {"$ref": "#/$defs/next_action"},
                "uniqueItems": True,
            },
            "detail_state": {
                "type": "object",
                "additionalProperties": False,
                "required": ["flagged_evidence", "cost_units", "full_view"],
                "properties": {
                    "flagged_evidence": {"enum": ["intentionally_omitted", "not_applicable"]},
                    "cost_units": {"enum": ["intentionally_omitted", "not_applicable"]},
                    "full_view": {"const": "review-claim --view full"},
                },
            },
            "limitations": deepcopy(fields["limitations"]),
            "human_review": deepcopy(fields["human_review"]),
            "merge_authorized": deepcopy(fields["merge_authorized"]),
        },
        "allOf": [
            better_rule,
            {
                "if": {
                    "properties": {
                        "flag_counts": {
                            "contains": {
                                "type": "object",
                                "required": ["code"],
                                "properties": {
                                    "code": {"enum": ["SINGLE_RUN", "RUN_COUNT_NOT_REPORTED"]}
                                },
                            }
                        }
                    }
                },
                "then": {"properties": {"claim_state": {"const": "unconfirmed"}}},
                "else": {"properties": {"claim_state": {"const": "not_assessed"}}},
            },
            {
                "if": {"properties": {"flag_total": {"const": 0}}},
                "then": {
                    "properties": {
                        "flag_counts": {"maxItems": 0},
                        "next_actions": {"maxItems": 0},
                        "detail_state": {
                            "properties": {"flagged_evidence": {"const": "not_applicable"}}
                        },
                    }
                },
                "else": {
                    "properties": {
                        "flag_counts": {"minItems": 1},
                        "next_actions": {"minItems": 1},
                        "detail_state": {
                            "properties": {"flagged_evidence": {"const": "intentionally_omitted"}}
                        },
                    }
                },
            },
            {
                "if": {
                    "properties": {
                        "declared_not_checked": {
                            "properties": {
                                "settings": {
                                    "contains": {
                                        "properties": {"cost_per_run": {"type": "object"}}
                                    }
                                }
                            }
                        }
                    }
                },
                "then": {
                    "properties": {
                        "detail_state": {
                            "properties": {"cost_units": {"const": "intentionally_omitted"}}
                        }
                    }
                },
                "else": {
                    "properties": {
                        "detail_state": {
                            "properties": {"cost_units": {"const": "not_applicable"}}
                        }
                    }
                },
            },
        ],
        "$defs": {
            "count": deepcopy(definitions["count"]),
            "next_action": deepcopy(flag_props["next_action"]),
            "flag_count": {
                "type": "object",
                "additionalProperties": False,
                "required": ["rule", "code", "count", "statement", "next_action"],
                "properties": {
                    "rule": deepcopy(flag_props["rule"]),
                    "code": deepcopy(flag_props["code"]),
                    "count": {"type": "integer", "minimum": 1, "maximum": 128},
                    "statement": deepcopy(flag_props["statement"]),
                    "next_action": {"$ref": "#/$defs/next_action"},
                },
            },
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    raw = (json.dumps(build_schema(), ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    if args.check:
        if not TARGET.exists() or TARGET.read_bytes() != raw:
            print("comparison_claim_review_summary.v1.schema.json is stale")
            return 1
    else:
        TARGET.write_bytes(raw)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
