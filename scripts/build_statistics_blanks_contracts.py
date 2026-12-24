"""Compose the contracts in which the user says how blanks count against a limit."""

from __future__ import annotations

import json
from typing import Any, cast

from eosa.instrument.evidence.common_paired import ENDPOINT_REASONS, MAX_CASES
from eosa.instrument.evidence.statistics_blanks import (
    BLANK_RULES,
    RATE_NAMES,
    REASON_ROWS,
    SPLIT_GROUPED_RESULT_SCHEMA,
    SPLIT_RESULT_SCHEMA,
    SPLIT_SCHEMAS,
)
from eosa.instrument.evidence.statistics_synthesis import (
    BLANKS_LEDGER_SCHEMA,
    BLANKS_POLICY_SCHEMA,
    BLANKS_SYNTHESIS_SCHEMA,
)
from scripts.build_common_statistics_report_contract import ROOT, contract, count, renamed

ERROR = "evidence_error.v3"
SOURCE_REASONS_LIMIT = "endpoint_failures_and_reasons_are_source_claims"
RULES = " ".join(f"`{name}`: {effect}" for name, effect in BLANK_RULES.items())
NULLABLE_COUNT = {"type": ["integer", "null"], "minimum": 0, "maximum": MAX_CASES}


def _closed(properties: dict[str, Any], **more: Any) -> dict[str, Any]:
    return {
        "type": "object", "additionalProperties": False, "required": list(properties),
        "properties": properties, **more,
    }


def arm_counts() -> dict[str, Any]:
    """Describe the counts of one arm. The input format gives the permitted reasons."""
    statuses = sorted({status for status, _ in REASON_ROWS})
    return _closed({
        "observed_failures": count(0, MAX_CASES) | {
            "description": "Recorded outcomes with the violation value, plus the counted "
            "endpoint failures. Results of earlier versions do not count endpoint failures."
        },
        "endpoint_failures_counted": count(0, MAX_CASES) | {
            "description": "The part of observed_failures that has no recorded outcome. It is 0 "
            "if the violation value is 1: an endpoint failure then stays a blank."
        },
        "endpoint_failures_by_reason": {
            "type": "array", "maxItems": len(ENDPOINT_REASONS),
            "items": _closed({
                "reason": {"enum": sorted(ENDPOINT_REASONS)}, "count": count(1, MAX_CASES),
            }),
        },
        "blanks": count(0, MAX_CASES) | {
            "description": "Planned outcomes that are not available and are not in "
            "observed_failures."
        },
        "blanks_by_reason": {
            "type": "array", "maxItems": len(REASON_ROWS),
            "items": _closed({
                "source_status": {"enum": statuses},
                "reason": {"enum": [reason for _, reason in REASON_ROWS]},
                "count": count(1, MAX_CASES),
            }, oneOf=[
                {"properties": {
                    "source_status": {"const": status},
                    "reason": {"enum": [reason for own, reason in REASON_ROWS if own == status]},
                }}
                for status in statuses
            ]),
        },
    })


def _split_counts(arm: dict[str, Any]) -> dict[str, Any]:
    return {
        "planned_opportunities": count(1, MAX_CASES),
        "complete_cases": count(0, MAX_CASES) | {
            "description": "Cases in which both arms have a recorded outcome, as the paired "
            "comparison counts them."
        },
        "baseline": arm,
        "candidate": arm,
    }


def _rename_key(block: dict[str, Any], old: str, new: str) -> None:
    block["properties"][new] = block["properties"].pop(old)
    block["required"] = [new if name == old else name for name in block["required"]]


def _rename_all(block: dict[str, Any]) -> None:
    for old, new in RATE_NAMES.items():
        if old in block["properties"]:
            _rename_key(block, old, new)


def _rename_rates(properties: dict[str, Any]) -> None:
    for name in ("case_rate", "cluster_prevalence"):
        _rename_all(properties[name])
        properties[name]["description"] = (
            "The numbers of the arm of the policy. A counted endpoint failure is a failure in "
            "each of them, also in the estimate and in the bootstrap limit."
        )


def build_split_result(*, grouped: bool = False) -> dict[str, Any]:
    result = contract("rare_violation_upper.v2" if grouped else "rare_violation_upper.v1")
    renamed(result, SPLIT_GROUPED_RESULT_SCHEMA if grouped else SPLIT_RESULT_SCHEMA, (
        "A violation result that counts observed failures and blanks separately for the two "
        "arms. A timeout, a cost overrun, a build failure or no acceptable answer is an observed "
        "failure if the violation value is 0. Every rate and limit is for the arm of the policy "
        "and uses this count."
    ))
    properties = result["properties"]
    result["$defs"] = {"arm_counts": arm_counts()}
    properties["counts"] = _closed(_split_counts({"$ref": "#/$defs/arm_counts"}))
    limits = properties["limitations"]["const"]
    if grouped:
        _rename_rates(properties)
    else:
        _rename_all(result)
        limits.remove("missing_as_violation_is_a_sensitivity_case")
    limits.insert(-1, SOURCE_REASONS_LIMIT)
    return result


def build_policy() -> dict[str, Any]:
    policy = contract("statistics_synthesis_policy.v1")
    renamed(policy, BLANKS_POLICY_SCHEMA, (
        policy["description"] + " A limit on violations must say how blanks count. eosa has no "
        "default for this and recommends no value."
    ))
    rate = policy["properties"]["violation_rate"]["oneOf"][1]
    rate["required"].append("blanks")
    rate["properties"]["blanks"] = {
        "description": f"How planned outcomes that are not available count. {RULES}",
        "enum": list(BLANK_RULES),
    }
    return policy


def build_ledger() -> dict[str, Any]:
    ledger = contract("statistics_ledger.v6")
    renamed(ledger, BLANKS_LEDGER_SCHEMA, (
        "A statistics ledger with a violation result that counts observed failures and blanks "
        "separately. It can also have the content of statistics_ledger.v6. The declaration, the "
        "selection, and each result meet their own contracts; eosa checks these separately. A "
        "ledger grants no approval."
    ))
    schemas = list(SPLIT_SCHEMAS)
    ledger["$defs"]["entry"]["properties"]["result_schema"]["enum"] += schemas
    del ledger["anyOf"]
    ledger["properties"]["entries"]["contains"] = {
        "required": ["result_schema", "state"],
        "properties": {"result_schema": {"enum": schemas}, "state": {"const": "recorded"}},
    }
    return ledger


def _limit_counts(limit: dict[str, Any]) -> None:
    limit["description"] = (
        "The observed failures and the blanks of each arm next to the registered limit. The "
        "candidate count comes only from a violation result that counts the candidate. The "
        "baseline is counted in the same way. It is context, and no test compares the two arms. "
        "An arm is null if the ledger has no source for its count."
    )
    block = limit["oneOf"][1]
    added = {
        "blanks_rule": {
            "enum": list(BLANK_RULES), "description": "The value of blanks in the policy.",
        },
        "counted_against_limit": NULLABLE_COUNT | {
            "description": "The number that eosa compares with the limit: the observed failures "
            "of the candidate, plus its blanks if the policy counts them as failures."
        },
        "limit_exceeded_with_blanks": {
            "type": ["boolean", "null"],
            "description": "True if the observed failures plus the blanks of the candidate are "
            "above the limit, with either value of the policy. It is also true if the observed "
            "failures alone are above it.",
        },
    }
    block["properties"] |= added
    block["required"] += list(added)
    block["properties"]["rate_upper_limit"]["description"] = (
        "The one-sided upper limit of the candidate rate for counted_against_limit. It is null "
        "if a person decides about blanks and the candidate has some, or if the violation result "
        "has no such limit."
    )


def _method_values(options: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return the method values of the two results with separate counts."""
    added: list[dict[str, Any]] = []
    for option in options:
        properties = cast(dict[str, Any], option.get("properties", {}))
        if "observed_violations" not in properties:
            continue
        fresh = json.loads(json.dumps(option))
        kept = {
            name: value for name, value in fresh["properties"].items()
            if name not in (
                "observed_violations", "worst_case_violations", "observed_opportunities",
                "unavailable_opportunities", "planned_opportunities",
            )
        }
        fresh = _closed(_split_counts({"$ref": "#/$defs/split_counts"}) | kept)
        if "case_rate" in kept:
            _rename_rates(fresh["properties"])
        else:
            _rename_all(fresh)
        added.append(fresh)
    return added


def build_synthesis() -> dict[str, Any]:
    synthesis = contract("statistics_synthesis.v4")
    renamed(synthesis, BLANKS_SYNTHESIS_SCHEMA, (
        "A statistics synthesis for a policy that says how blanks count against the limit, or "
        "for a violation result that counts observed failures and blanks separately. It can also "
        "have the content of statistics_synthesis.v4. The synthesis grants no approval."
    ))
    definitions, properties = synthesis["$defs"], synthesis["properties"]
    failed, review = "VIOLATIONS_AND_BLANKS_ABOVE_LIMIT", "BLANKS_WOULD_EXCEED_LIMIT"
    for codes in (
        properties["reasons"]["items"]["enum"],
        definitions["goal_report"]["properties"]["codes"]["items"]["enum"],
    ):
        codes.insert(codes.index("VIOLATIONS_ABOVE_LIMIT") + 1, failed)
        codes.insert(codes.index("MISSINGNESS_CAN_FLIP") + 1, review)
    definitions["reject_reason"]["enum"].append(failed)
    codes = definitions["review_reason"]["enum"]
    codes.insert(codes.index("MISSINGNESS_CAN_FLIP") + 1, review)
    properties["reasons"]["maxItems"] = len(codes)
    del definitions["arm_counts"]
    definitions["split_counts"] = arm_counts()
    limit = definitions["limit_counts"]
    for arm in ("baseline", "candidate"):
        limit["oneOf"][1]["properties"][arm] = {
            "oneOf": [{"type": "null"}, {"$ref": "#/$defs/split_counts"}]
        }
    _limit_counts(limit)
    options = definitions["method_report"]["properties"]["values"]["oneOf"]
    options += _method_values(options)
    policy = properties["policy"]["oneOf"][1]
    policy["properties"]["blanks"] = {
        "description": f"The value that the user chose. {RULES} It is null if the policy "
        "registers no limit.",
        "enum": [None, *BLANK_RULES],
    }
    return synthesis


def build_error() -> dict[str, Any]:
    error = contract("evidence_error.v2")
    renamed(error, ERROR, (
        "An evidence command stopped because the user must make a choice that eosa does not make. "
        "No successful report was emitted. This is not a measurement verdict."
    ))
    properties = error["properties"]
    del error["allOf"], properties["schema_failure"], properties["count_mismatch"]
    properties["code"] = {"enum": ["INVALID_INPUT"]}
    properties["next_action"] = {"const": "CORRECT_INPUT"}
    properties["choice_required"] = _closed({
        "path": {
            "description": "The field of the input document that must have one of the values.",
            "type": "string", "maxLength": 512,
            "pattern": "^(?:/(?:[A-Za-z_][A-Za-z0-9_.-]*|0|[1-9][0-9]*))*$",
        },
        "choices": {
            "type": "array", "minItems": 2, "maxItems": 8, "uniqueItems": True,
            "items": _closed({
                "value": {"type": "string", "minLength": 1, "maxLength": 64},
                "effect": {"type": "string", "minLength": 1, "maxLength": 256},
            }),
        },
    }, description="Each permitted value with its effect. The order is not a recommendation.")
    error["required"].append("choice_required")
    return error


def build_contracts() -> dict[str, dict[str, Any]]:
    return {
        SPLIT_RESULT_SCHEMA: build_split_result(),
        SPLIT_GROUPED_RESULT_SCHEMA: build_split_result(grouped=True),
        BLANKS_POLICY_SCHEMA: build_policy(),
        BLANKS_LEDGER_SCHEMA: build_ledger(),
        BLANKS_SYNTHESIS_SCHEMA: build_synthesis(),
        ERROR: build_error(),
    }


def main() -> None:
    for name, document in build_contracts().items():
        path = ROOT / f"contracts/{name}.schema.json"
        path.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
