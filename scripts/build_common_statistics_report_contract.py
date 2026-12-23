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
REASONS_RESULT = "goppi_eosa.paired_binary_common_result.v3"
REASONS_REPORT = "goppi_eosa.paired_binary_common_report.v3"
GROUPED_REASONS_RESULT = "paired_binary_cluster_result.v2"
GROUPED_REASONS_REPORT = "paired_binary_cluster_report.v2"
OUTCOME_LEDGER = "statistics_ledger.v6"
OUTCOME_COST_LEDGER = "statistics_ledger.v7"
OUTCOME_SYNTHESIS = "statistics_synthesis.v4"
OUTCOME_COST_SYNTHESIS = "statistics_synthesis.v5"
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


def _contract(name: str) -> dict[str, Any]:
    return _read(ROOT / f"contracts/{name}.schema.json")


def _renamed(document: dict[str, Any], name: str, description: str) -> dict[str, Any]:
    document.update(
        {"$id": f"urn:eosa:contract:{name}", "title": name, "description": description}
    )
    document["properties"]["schema"] = {"const": name}
    return document


def _reason_list(codes: list[str], *, minimum: int = 2) -> dict[str, Any]:
    return {
        "type": "array",
        "minItems": minimum,
        "maxItems": len(codes),
        "uniqueItems": True,
        "items": {"enum": codes},
    }


def _with_reasons(result: dict[str, Any], names: dict[str, tuple[str, int]]) -> dict[str, Any]:
    properties = result["properties"]
    properties["state"] = {"const": "not_measured"}
    for name, (single, minimum) in names.items():
        codes = [code for code in properties[single]["enum"] if code is not None]
        properties[name] = _reason_list(codes, minimum=minimum)
        result["required"].append(name)
    return result


def build_reasons_result() -> dict[str, Any]:
    result = _renamed(_read(RESULT), REASONS_RESULT, (
        "A paired result that two or more reasons block. `reason` is the first one."
    ))
    return _with_reasons(result, {"reasons": ("reason", 2)})


def build_grouped_reasons_result() -> dict[str, Any]:
    result = _renamed(_contract(GROUPED_RESULT), GROUPED_REASONS_RESULT, (
        "A grouped paired result whose sign-flip test two or more reasons block. `reason` and "
        "`test_reason` are the first ones. Each reason of the interval also blocks the test."
    ))
    return _with_reasons(result, {"reasons": ("reason", 1), "test_reasons": ("test_reason", 2)})


def _count(minimum: int, maximum: int) -> dict[str, Any]:
    return {"type": "integer", "minimum": minimum, "maximum": maximum}


def _outcome_counts(rule: dict[str, Any], codes: dict[str, Any]) -> dict[str, Any]:
    def numbers(unavailable: dict[str, Any], *, nullable: bool = False) -> dict[str, Any]:
        return {
            "type": ["object", "null"] if nullable else "object",
            "additionalProperties": False,
            "required": ["complete_cases", "unavailable_slots"],
            "properties": {"complete_cases": _count(0, 10000), "unavailable_slots": unavailable},
        }

    return {
        "description": "The outcomes of a declaration that states no unavailable outcome, next "
        "to the outcomes that the results count. `counted` is null if the results have "
        "unavailable outcomes, but no result counts both arms of all planned cases. "
        "`refused_methods` names each selected method that the counted numbers do not permit.",
        "type": "object",
        "additionalProperties": False,
        "required": ["declared", "counted", "refused_methods"],
        "properties": {
            "declared": numbers({"const": 0}),
            "counted": numbers(_count(1, 640000), nullable=True),
            "refused_methods": {
                "type": "array",
                "maxItems": 8,
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["rule", "codes"],
                    "properties": {
                        "rule": rule,
                        "codes": {
                            "type": "array", "minItems": 1, "maxItems": 6, "uniqueItems": True,
                            "items": codes,
                        },
                    },
                },
            },
        },
    }


def _refusal_codes(synthesis: dict[str, Any]) -> dict[str, Any]:
    refused = synthesis["properties"]["refused_methods"]["items"]["properties"]["codes"]
    return cast(dict[str, Any], refused["items"])


def build_outcome_ledger(*, cost: bool = False) -> dict[str, Any]:
    """Extend the widest ledger of each kind with the counted outcomes."""
    ledger = _contract("statistics_ledger.v4" if cost else "statistics_ledger.v3")
    name = OUTCOME_COST_LEDGER if cost else OUTCOME_LEDGER
    _renamed(ledger, name, (
        "A statistics ledger with outcomes that a locked declaration does not have, or with a "
        "result that two or more reasons block. The declaration, the selection, and each result "
        "meet their own contracts; eosa checks these separately. A ledger grants no approval."
    ))
    properties, entry = ledger["properties"], ledger["$defs"]["entry"]["properties"]
    synthesis = _contract("statistics_synthesis.v3" if cost else "statistics_synthesis.v2")
    properties["outcome_counts"] = _outcome_counts(entry["rule"], _refusal_codes(synthesis))
    if cost:
        ledger["required"].append("outcome_counts")
        return ledger
    properties["selection"]["properties"]["schema"] = {
        "enum": ["statistics_selection.v1", "statistics_selection.v2"]
    }
    properties["limitations"] = {"enum": [
        _read(LEDGER)["properties"]["limitations"]["const"], properties["limitations"]["const"]
    ]}
    schemas = [REASONS_REPORT, GROUPED_REASONS_REPORT]
    entry["result_schema"]["enum"] += schemas
    properties["checklist_binding"] = _contract("statistics_ledger.v5")["properties"][
        "checklist_binding"
    ]
    ledger["anyOf"] = [
        {"required": ["outcome_counts"]},
        {"properties": {"entries": {"contains": {
            "required": ["result_schema"], "properties": {"result_schema": {"enum": schemas}},
        }}}},
    ]
    return ledger


def build_outcome_synthesis(*, cost: bool = False) -> dict[str, Any]:
    """Extend the widest synthesis of each kind with counted outcomes and all reasons."""
    synthesis = _contract("statistics_synthesis.v3" if cost else "statistics_synthesis.v2")
    name = OUTCOME_COST_SYNTHESIS if cost else OUTCOME_SYNTHESIS
    _renamed(synthesis, name, (
        "A statistics synthesis that shows the counted outcomes of a locked declaration, or every "
        "reason of a result that two or more reasons block. The conclusion rules are those of "
        "the earlier versions. The synthesis grants no approval."
    ))
    properties, definitions = synthesis["properties"], synthesis["$defs"]
    outcomes = _outcome_counts({"$ref": "#/$defs/rule"}, _refusal_codes(synthesis))
    definitions["outcome_counts"] = outcomes
    properties["outcome_counts"] = {"$ref": "#/$defs/outcome_counts"}
    method = definitions["method_report"]["properties"]
    codes = [
        code for code in method["result_reason"]["enum"]
        if code not in (None, "result_not_supplied")
    ]
    if not cost:
        codes.append("cluster_sign_flip_invariance_unasserted")
        properties["decision_table"]["properties"]["id"] = {
            "enum": ["eosa.statistics_decision_table.v1", "eosa.statistics_decision_table.v2"]
        }
        choice = properties["multiverse"]["properties"]["choices"]["items"]
        choice["properties"]["outcome_counts"] = {"$ref": "#/$defs/outcome_counts"}
    method["result_reasons"] = _reason_list(codes) | {
        "description": "Every reason that blocks the result. `result_reason` is the first one."
    }
    return synthesis


def build(*, mc: bool = False, reasons: bool = False) -> dict[str, Any]:
    result = (
        build_mc_result() if mc else build_reasons_result() if reasons else _read(RESULT)
    )
    name = (
        MC_REPORT if mc else REASONS_REPORT if reasons
        else "goppi_eosa.paired_binary_common_report.v1"
    )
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


def build_grouped_report(*, reasons: bool = False) -> dict[str, Any]:
    report = build()
    name = GROUPED_REASONS_REPORT if reasons else GROUPED_REPORT
    report.update({
        "$id": f"urn:eosa:contract:{name}",
        "title": name,
        "description": "A grouped paired result bound to selected input, group file and policy.",
        "required": ["schema", "source", "policy", "selection", "case_groups", "result"],
    })
    properties = report["properties"]
    properties["schema"] = {"const": name}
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
    result = build_grouped_reasons_result() if reasons else _contract(GROUPED_RESULT)
    properties["result"] = {"$ref": "#/$defs/result"}
    embedded = {
        key: value for key, value in result.items() if key not in {"$schema", "$id", "title"}
    }
    report["$defs"] = {"result": embedded}
    return report


def build_outcome_contracts() -> dict[str, dict[str, Any]]:
    """Build each version that keeps all reasons or the counted outcomes."""
    return {
        REASONS_RESULT: build_reasons_result(),
        REASONS_REPORT: build(reasons=True),
        GROUPED_REASONS_RESULT: build_grouped_reasons_result(),
        GROUPED_REASONS_REPORT: build_grouped_report(reasons=True),
        OUTCOME_LEDGER: build_outcome_ledger(),
        OUTCOME_COST_LEDGER: build_outcome_ledger(cost=True),
        OUTCOME_SYNTHESIS: build_outcome_synthesis(),
        OUTCOME_COST_SYNTHESIS: build_outcome_synthesis(cost=True),
    }


def main() -> None:
    for path, document in (
        (REPORT, build()),
        (RESULT.with_name(f"{MC_RESULT}.schema.json"), build_mc_result()),
        (REPORT.with_name(f"{MC_REPORT}.schema.json"), build(mc=True)),
        (LEDGER.with_name(f"{MC_LEDGER}.schema.json"), build_mc_ledger()),
        (REPORT.with_name(f"{GROUPED_REPORT}.schema.json"), build_grouped_report()),
        *((ROOT / f"contracts/{name}.schema.json", document)
          for name, document in build_outcome_contracts().items()),
    ):
        path.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
