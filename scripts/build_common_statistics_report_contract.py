"""Compose the common statistics reports and the opt-in resolution contracts."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, cast

ROOT = Path(__file__).resolve().parents[1]
RESULT = ROOT / "contracts/goppi_eosa.paired_binary_common_result.v1.schema.json"
REPORT = ROOT / "contracts/goppi_eosa.paired_binary_common_report.v1.schema.json"
LEDGER = ROOT / "contracts/statistics_ledger.v1.schema.json"
MC_RESULT = "goppi_eosa.paired_binary_common_result.v2"
MC_REPORT = "goppi_eosa.paired_binary_common_report.v2"
MC_LEDGER = "statistics_ledger.v2"
GROUPED_RESULT = "paired_binary_cluster_result.v1"
GROUPED_REPORT = "paired_binary_cluster_report.v1"
SHA = "^sha256:[0-9a-f]{64}$"
LIMITATIONS = [
    "source_authentication_not_independently_verified",
    "independence_not_verified",
    "resampling_declaration_not_verified",
    "statistical_result_advisory",
]


def _read(path: Path) -> dict[str, Any]:
    return cast(dict[str, Any], json.loads(path.read_text(encoding="utf-8")))


def build_mc_result() -> dict[str, Any]:
    result = _read(RESULT)
    result.update({"$id": f"urn:eosa:contract:{MC_RESULT}", "title": MC_RESULT})
    properties = result["properties"]
    properties["schema"] = {"const": MC_RESULT}
    properties["state"] = {"const": "measured"}
    test = properties["test"]["oneOf"][1]
    test["required"].append("smallest_reachable_p")
    test["properties"]["mode"] = {"const": "supplied_monte_carlo"}
    test["properties"]["smallest_reachable_p"] = {
        "description": "Resolution of the plus-one Monte Carlo calculation, 1 / (total + 1).",
        "type": "number",
        "exclusiveMinimum": 0,
        "maximum": 1,
    }
    properties["test"] = test
    return result


def build_mc_ledger() -> dict[str, Any]:
    ledger = _read(LEDGER)
    ledger.update({"$id": f"urn:eosa:contract:{MC_LEDGER}", "title": MC_LEDGER})
    properties = ledger["properties"]
    properties["schema"] = {"const": MC_LEDGER}
    properties["entries"]["contains"] = {
        "required": ["result_schema", "state"],
        "properties": {"result_schema": {"const": MC_REPORT}, "state": {"const": "recorded"}},
    }
    ledger["$defs"]["entry"]["properties"]["result_schema"]["enum"].append(MC_REPORT)
    return ledger


def build(*, mc: bool = False) -> dict[str, Any]:
    result = build_mc_result() if mc else _read(RESULT)
    name = MC_REPORT if mc else "goppi_eosa.paired_binary_common_report.v1"
    nested = {key: value for key, value in result.items() if key not in {"$schema", "$id", "title"}}
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": f"urn:eosa:contract:{name}",
        "title": name,
        "type": "object",
        "additionalProperties": False,
        "required": ["schema", "source", "policy", "selection", "limitations", "result"],
        "properties": {
            "schema": {"const": name},
            "source": {
                "type": "object",
                "additionalProperties": False,
                "required": [
                    "kind",
                    "identity",
                    "identity_scope",
                    "portable_content_verified",
                    "authentication",
                ],
                "properties": {
                    "kind": {"enum": ["operator_supplied", "verified_goppi_exchange"]},
                    "identity": {"type": "string", "pattern": SHA},
                    "identity_scope": {"enum": ["input_file_bytes", "paired_manifest_content"]},
                    "portable_content_verified": {"type": "boolean"},
                    "authentication": {"const": "not_independently_verified"},
                },
                "allOf": [
                    {
                        "if": {"properties": {"kind": {"const": "operator_supplied"}}},
                        "then": {
                            "properties": {
                                "identity_scope": {"const": "input_file_bytes"},
                                "portable_content_verified": {"const": False},
                            }
                        },
                    },
                    {
                        "if": {"properties": {"kind": {"const": "verified_goppi_exchange"}}},
                        "then": {
                            "properties": {
                                "identity_scope": {"const": "paired_manifest_content"},
                                "portable_content_verified": {"const": True},
                            }
                        },
                    },
                ],
            },
            "policy": {
                "type": "object",
                "additionalProperties": False,
                "required": ["file_sha256"],
                "properties": {"file_sha256": {"type": "string", "pattern": SHA}},
            },
            "selection": {
                "type": "object",
                "additionalProperties": False,
                "required": ["stage", "split", "primary_repeat_index"],
                "properties": {
                    "stage": {"enum": ["same_batch", "held_in", "held_out"]},
                    "split": {"enum": ["explore", "confirm"]},
                    "primary_repeat_index": {"const": 0},
                },
            },
            "limitations": {"const": LIMITATIONS},
            "result": nested,
        },
    }


def build_grouped_report() -> dict[str, Any]:
    report = build()
    report.update({
        "$id": f"urn:eosa:contract:{GROUPED_REPORT}",
        "title": GROUPED_REPORT,
        "description": "A grouped paired result bound to selected input, group file and policy.",
        "required": ["schema", "source", "policy", "selection", "case_groups", "result"],
    })
    properties = report["properties"]
    properties["schema"] = {"const": GROUPED_REPORT}
    properties.pop("limitations")
    properties["case_groups"] = {
        "type": "object",
        "additionalProperties": False,
        "required": ["file_sha256", "strata"],
        "properties": {
            "file_sha256": {"type": "string", "pattern": SHA},
            "strata": {
                "type": "array",
                "maxItems": 10000,
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["stratum", "planned_cases"],
                    "properties": {
                        "stratum": {"type": "string", "minLength": 1, "maxLength": 128},
                        "planned_cases": {"type": "integer", "minimum": 1, "maximum": 10000},
                    },
                },
            },
        },
    }
    result = _read(RESULT.with_name(f"{GROUPED_RESULT}.schema.json"))
    properties["result"] = {"$ref": "#/$defs/result"}
    embedded = {
        key: value for key, value in result.items() if key not in {"$schema", "$id", "title"}
    }
    report["$defs"] = {"result": embedded}
    return report


def main() -> None:
    for path, document in (
        (REPORT, build()),
        (RESULT.with_name(f"{MC_RESULT}.schema.json"), build_mc_result()),
        (REPORT.with_name(f"{MC_REPORT}.schema.json"), build(mc=True)),
        (LEDGER.with_name(f"{MC_LEDGER}.schema.json"), build_mc_ledger()),
        (REPORT.with_name(f"{GROUPED_REPORT}.schema.json"), build_grouped_report()),
    ):
        path.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
