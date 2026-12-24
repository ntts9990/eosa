"""Compose the contracts of the documents that come from version 2 of the paired input.

`docs/contract/COMPARISON_QUESTION_V1.md` has the rules. Each document of this file says in
`paired_input` what the input said about the test.
"""

from __future__ import annotations

import json
from typing import Any

from eosa.cli.evidence import MAX_ERROR_MESSAGE_LENGTH, REFUSAL_ERROR_SCHEMA
from eosa.instrument.evidence.common_paired import MAX_CASES
from eosa.instrument.evidence.paired_input import (
    ENDPOINT_REASONS_V2,
    INPUT_SCHEMA_V2,
    MISSING_REASONS_V2,
    ONE_MEANS,
    SOURCES,
    VALUE_NAMES,
)
from eosa.instrument.evidence.paired_outcomes import (
    BOUNDS_RESULT,
    GROUPED_REPORT,
    GROUPED_RESULT,
    JUDGE_RESULT,
    OUTCOMES,
    PAIRED_INPUT,
    PAIRED_REPORT,
    PAIRED_RESULT,
)
from eosa.instrument.evidence.statistics_blanks import (
    STATED_GROUPED_RESULT_SCHEMA,
    STATED_RESULT_SCHEMA,
)
from eosa.instrument.evidence.statistics_selection import RULES_V2
from eosa.instrument.evidence.statistics_synthesis import (
    RULE_BY_STATED_SCHEMA,
    STATED_LEDGER_SCHEMA,
)
from scripts.build_common_statistics_report_contract import ROOT, contract, count, renamed

type Document = dict[str, Any]
_REASONS = {
    "endpoint_failure": sorted(ENDPOINT_REASONS_V2), "missing": sorted(MISSING_REASONS_V2)
}
_ALL_REASONS = [reason for reasons in _REASONS.values() for reason in reasons]
_OUTCOMES = [name for names in VALUE_NAMES.values() for name in names] + _ALL_REASONS


def closed(properties: Document, **more: Any) -> Document:
    return {
        "type": "object", "additionalProperties": False, "required": list(properties),
        "properties": properties, **more,
    }


def paired_input() -> Document:
    return closed({
        "schema": {"const": INPUT_SCHEMA_V2},
        "one_means": {
            "description": "What the recorded value 1 is: the task was done, or a bad event "
            "occurred.",
            "enum": list(ONE_MEANS),
        },
        "mixed_order_kept": {
            "description": "If the test kept the registered mixed order of the two versions. "
            "Null if this is not known.",
            "type": ["boolean", "null"],
        },
        "source": {
            "description": "Who ran the test. `external`: a test that ran outside goppi. Then "
            "this document describes the difference, and it is not a result of the comparison.",
            "enum": list(SOURCES),
        },
    }, description="What the paired input said about the test. eosa does not check it.")


def outcomes(*, grouped: bool) -> Document:
    """Describe the outcomes. No case has a name here, and equal units are one row."""
    outcome: Document = {"enum": _OUTCOMES}
    cells: Document = {
        "type": "array", "minItems": 1, "maxItems": len(_ALL_REASONS + ["0", "1"]) ** 2,
        "items": closed({
            "baseline": outcome, "candidate": outcome, "cases": count(1, MAX_CASES),
        }),
    }
    size = count(1, MAX_CASES)
    if not grouped:
        cells["maxItems"] = 1
        cells["items"]["properties"]["cases"] = size = {"const": 1}
    unit = "group" if grouped else "planned case"
    return closed({"units": {
        "description": f"Each {unit} is one unit. Equal units are one row with their count.",
        "type": "array", "minItems": 1, "maxItems": MAX_CASES,
        "items": closed({
            "count": count(1, MAX_CASES), "planned_cases": size, "outcomes": cells,
        }),
    }}, description="The outcomes of the planned cases. No name of a case is here. The counts of "
        "this result come from these outcomes, and a reader can calculate them again.")


def _embedded(result: Document) -> Document:
    return {key: value for key, value in result.items() if key not in {"$schema", "$id", "title"}}


def _all_reasons(result: Document, names: dict[str, str]) -> None:
    """A result always has each list. An empty list means that nothing blocks the numbers."""
    for name, first in names.items():
        codes = [code for code in result["properties"][first]["enum"] if code is not None]
        result["properties"][name] = {
            "description": f"Each reason, in a fixed order. `{first}` is the first one.",
            "type": "array", "maxItems": len(codes), "uniqueItems": True,
            "items": {"enum": codes},
        }
        result["required"].append(name)


def _with_outcomes(result: Document, *, grouped: bool) -> Document:
    result["properties"][OUTCOMES] = outcomes(grouped=grouped)
    result["required"].append(OUTCOMES)
    return result


def _with_input(document: Document) -> Document:
    document["properties"][PAIRED_INPUT] = paired_input()
    document["required"].append(PAIRED_INPUT)
    return document


def build_paired_result() -> Document:
    result = renamed(contract("goppi_eosa.paired_binary_common_result.v1"), PAIRED_RESULT, (
        "The description of the difference between two versions, with the outcomes of the planned "
        "cases. The interval and the test describe the difference. They do not answer if the new "
        "version is better or not worse."
    ))
    _all_reasons(result, {"reasons": "reason"})
    properties = result["properties"]
    test = properties["test"]["oneOf"][1]
    test["required"].append("smallest_reachable_p")
    test["properties"]["smallest_reachable_p"] = {
        "description": "The smallest p that this number of Monte Carlo rows can give. Null for "
        "the exact test.",
        "type": ["number", "null"], "exclusiveMinimum": 0, "maximum": 1,
    }
    rows = properties["unavailable_by_reason"]
    rows["maxItems"] = len(_ALL_REASONS)
    rows["items"]["properties"]["reason"] = {"enum": _ALL_REASONS}
    return _with_outcomes(result, grouped=False)


def build_grouped_result() -> Document:
    result = renamed(contract("paired_binary_cluster_result.v1"), GROUPED_RESULT, (
        "The description of the difference between two versions with groups of cases, with the "
        "outcomes of each group. It does not answer if the new version is better or not worse."
    ))
    _all_reasons(result, {"reasons": "reason", "test_reasons": "test_reason"})
    return _with_outcomes(result, grouped=True)


def build_report(name: str, first: str, result: Document) -> Document:
    report = renamed(contract(first), name, (
        "A paired result with the identity of its input and its policy, and with what the input "
        "said about the test."
    ))
    report["properties"]["result"] = {"$ref": "#/$defs/result"}
    report["$defs"] = {"result": _embedded(result)}
    return _with_input(report)


def build_bounds() -> Document:
    return _with_input(renamed(contract("paired_missingness_bounds.v1"), BOUNDS_RESULT, (
        "The smallest and the largest difference that the missing outcomes permit, with what the "
        "input said about the test."
    )))


def build_judge() -> Document:
    return _with_input(renamed(contract("judge_validity_known_label.v1"), JUDGE_RESULT, (
        "The answers of two judges for cases with a known label, with what the input said about "
        "the test."
    )))


def build_rare(*, grouped: bool) -> Document:
    name = STATED_GROUPED_RESULT_SCHEMA if grouped else STATED_RESULT_SCHEMA
    result = contract("rare_violation_upper.v4" if grouped else "rare_violation_upper.v3")
    renamed(result, name, result["description"] + (
        " A wrong answer with the reason `unplanned_image` counts in the same way. The result "
        "also has what the input said about the test."
    ))
    arm = result["$defs"]["arm_counts"]["properties"]
    arm["endpoint_failures_counted"]["description"] = (
        "The part of observed_failures for which the input has a reason and no value: the "
        "endpoint failures and `unplanned_image`, which is the reason of a wrong answer. It is 0 "
        "if the violation value is 1: these slots are then blanks."
    )
    counted = [*_REASONS["endpoint_failure"], "unplanned_image"]
    rows = arm["endpoint_failures_by_reason"]
    rows["maxItems"] = len(counted)
    rows["items"]["properties"]["reason"] = {"enum": counted}
    blanks = arm["blanks_by_reason"]
    blanks["maxItems"] = len(_ALL_REASONS)
    blanks["items"]["properties"]["reason"] = {"enum": _ALL_REASONS}
    blanks["items"]["oneOf"] = [
        {"properties": {"source_status": {"const": status}, "reason": {"enum": reasons}}}
        for status, reasons in _REASONS.items()
    ]
    return _with_input(result)


def build_error() -> Document:
    error = renamed(contract("evidence_error.v2"), REFUSAL_ERROR_SCHEMA, (
        "A statistics command refused an input before the calculation, and `message` says what to "
        "write. No successful report was emitted. This is not a measurement verdict."
    ))
    properties = error["properties"]
    del properties["count_mismatch"]
    error["allOf"] = error["allOf"][:1]
    error["allOf"][0]["then"]["properties"]["reason"] = {"const": "RECORD_FORM_INVALID"}
    properties["code"] = {"enum": ["INVALID_INPUT", "INPUT_BINDING_MISMATCH"]}
    properties["next_action"] = {"enum": ["CORRECT_INPUT", "CORRECT_INPUT_BINDING"]}
    properties["message"] = {
        "description": "Fixed text of the contract. It has no name and no text of the input.",
        "type": "string", "minLength": 1, "maxLength": MAX_ERROR_MESSAGE_LENGTH,
    }
    error["required"].append("message")
    return error


def build_ledger() -> Document:
    ledger = renamed(contract("statistics_ledger.v8"), STATED_LEDGER_SCHEMA, (
        "A statistics ledger with results from version 2 of the paired input. All these results "
        "have the same `paired_input`. The counts of each result agree with the outcomes of the "
        "comparison result, if the ledger has one. The declaration, the selection, and each "
        "result meet their own contracts; eosa checks these separately. A ledger grants no "
        "approval."
    ))
    stated = list(RULE_BY_STATED_SCHEMA)
    versions = ledger["$defs"]["entry"]["properties"]["result_schema"]
    # An entry without a result has the name in the decision table.
    first = [rule.result_schema for rule in RULES_V2]
    versions["enum"] = [*first, *stated]
    ledger["properties"]["entries"]["contains"]["properties"]["result_schema"] = {"enum": stated}
    return _with_input(ledger)


def build_contracts() -> dict[str, Document]:
    paired, grouped = build_paired_result(), build_grouped_result()
    return {
        PAIRED_RESULT: paired,
        PAIRED_REPORT: build_report(
            PAIRED_REPORT, "goppi_eosa.paired_binary_common_report.v1", paired
        ),
        GROUPED_RESULT: grouped,
        GROUPED_REPORT: build_report(GROUPED_REPORT, "paired_binary_cluster_report.v1", grouped),
        BOUNDS_RESULT: build_bounds(),
        JUDGE_RESULT: build_judge(),
        STATED_RESULT_SCHEMA: build_rare(grouped=False),
        STATED_GROUPED_RESULT_SCHEMA: build_rare(grouped=True),
        STATED_LEDGER_SCHEMA: build_ledger(),
        REFUSAL_ERROR_SCHEMA: build_error(),
    }


def main() -> None:
    for name, document in build_contracts().items():
        path = ROOT / f"contracts/{name}.schema.json"
        path.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        link = ROOT / f"src/eosa/_contracts/{name}.schema.json"
        if not link.is_symlink():
            link.symlink_to(f"../../../contracts/{name}.schema.json")


if __name__ == "__main__":
    main()
