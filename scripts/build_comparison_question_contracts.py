"""Compose the contracts of the documents that come from version 2 of the paired input.

`docs/contract/COMPARISON_QUESTION_V1.md` has the rules. Each document of this file says in
`paired_input` what the input said about the test.
"""

from __future__ import annotations

import json
from typing import Any, get_args

from eosa.cli.evidence import MAX_ERROR_MESSAGE_LENGTH, REFUSAL_ERROR_SCHEMA
from eosa.instrument.evidence.common_paired import MAX_CASES, MAX_REPLICATES, MIN_REPLICATES
from eosa.instrument.evidence.comparison_question import (
    HARM_FINDINGS,
    HARM_TABLE,
    RULE,
    Notice,
    Reading,
)
from eosa.instrument.evidence.harm_margin import (
    ERROR_PER_DIRECTION,
    POLICY_SCHEMA_V4,
)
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
from eosa.instrument.evidence.statistics_numbers import MAX_SAFE_INTEGER
from eosa.instrument.evidence.statistics_selection import RULES_V2
from eosa.instrument.evidence.statistics_synthesis import (
    EXTERNAL_LIMITATION,
    REJECTING_CODES,
    RULE_BY_STATED_SCHEMA,
    STATED_LEDGER_SCHEMA,
    STATED_SYNTHESIS_SCHEMA,
)
from scripts import build_statistics_blanks_contracts as with_blanks
from scripts.build_common_statistics_report_contract import (
    ROOT,
    build_grouped_report,
    contract,
    count,
    renamed,
)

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
    if OUTCOMES not in result["required"]:
        result["required"].append(OUTCOMES)
    return result


def _with_input(document: Document) -> Document:
    document["properties"][PAIRED_INPUT] = paired_input()
    if PAIRED_INPUT not in document["required"]:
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
    result = contract(GROUPED_RESULT)
    properties = result["properties"]
    properties["counts"]["properties"].update({
        "additional_repeat_slots_excluded": count(0, MAX_SAFE_INTEGER),
        "clusters": count(1, MAX_CASES),
        "complete_cases": count(0, MAX_CASES),
        "planned_cases": count(1, MAX_CASES),
        "unavailable_slots": count(0, 2 * MAX_CASES),
    })
    properties["cluster_sizes"]["properties"].update({
        name: count(1, MAX_CASES) for name in ("min", "max")
    })
    properties["interval"]["oneOf"][0]["properties"]["replicates"] = count(
        MIN_REPLICATES, MAX_REPLICATES,
    )
    properties["test"]["oneOf"][0]["properties"].update({
        "extreme": count(0, MAX_REPLICATES), "total": count(1, MAX_REPLICATES),
    })
    _all_reasons(result, {"reasons": "reason", "test_reasons": "test_reason"})
    result["required"] = list(dict.fromkeys(result["required"]))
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
    result = with_blanks.build_split_result(grouped=grouped)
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
    ledger = renamed(with_blanks.build_ledger(), STATED_LEDGER_SCHEMA, (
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


_MISSING_OUTCOMES = {
    "description": "How the comparison counts a missing outcome. `count_against_candidate`: the "
    "comparison gives it the value that does not help the candidate. `refuse`: one missing "
    "outcome gives the conclusion reject.",
    "enum": ["count_against_candidate", "refuse"],
}
_HARM_MARGIN = {
    "description": "The largest decline that is permitted, as decimal text from 0 to 0.2 in the "
    'shortest form. Example: "0.1" is 10 percentage points.',
    "type": "string", "pattern": "^(?:0|0\\.[0-9]{0,5}[1-9])(?![\\s\\S])",
}


def build_policy() -> Document:
    policy = renamed(with_blanks.build_policy(), POLICY_SCHEMA_V4, (
        "The criteria of a test: what the recorded value 1 is, a harm margin for the comparison, "
        "and a limit on violations. Write them before the results exist. A null block registers "
        "no criterion for that goal. Without a multiverse block, the one ledger is the choice "
        "primary. docs/contract/COMPARISON_QUESTION_V1.md has the rules."
    ))
    properties = policy["properties"]
    properties["one_means"] = {
        "description": "What the recorded value 1 is. `pass`: the task was done. `bad_event`: a "
        "bad event occurred. A harm margin is only for `pass`.",
        "enum": list(ONE_MEANS),
    }
    policy["required"].insert(1, "one_means")
    comparison = closed({"harm_margin": _HARM_MARGIN, "missing_outcomes": _MISSING_OUTCOMES})
    properties["compare_versions"] = {"oneOf": [{"type": "null"}, comparison]}
    policy["if"] = {"properties": {"one_means": {"const": "bad_event"}}}
    policy["then"] = {"properties": {"compare_versions": {"type": "null"}}}
    return policy


def _comparison() -> Document:
    """Describe what decided the harm margin."""
    changed = count(0, MAX_CASES)
    rows: Document = {
        "type": "array", "maxItems": len(_ALL_REASONS), "items": closed({
            "reason": {"enum": _ALL_REASONS}, "count": count(1, MAX_CASES),
        }),
    }
    arm = closed({
        "agent_timeout": changed | {"description": "The time limits, also if there is none."},
        "stopped_or_failed": rows, "blanks": rows,
    })
    pairs = [
        {"properties": {"result": {"const": result}, "reason": {"const": reason}}}
        for result, reason in HARM_TABLE
    ]
    block = closed({
        "rule": {"const": RULE},
        "result": {"enum": sorted({result for result, _ in HARM_TABLE})},
        "reason": {"enum": [reason for _, reason in HARM_TABLE]},
        "calculation": {
            "description": "The calculation rule. The planned units choose it before an outcome "
            "is known.",
            "enum": ["cases", "groups"],
        },
        "units": count(1, MAX_CASES),
        "planned_cases": count(1, MAX_CASES),
        "notices": {
            "type": "array", "maxItems": len(get_args(Notice.__value__)),
            "items": {"enum": list(get_args(Notice.__value__))},
        },
        "readings": closed({
            name: closed({"improved": changed, "worsened": changed})
            for name in get_args(Reading.__value__)
        }, description="The cases that changed in each reading of the outcomes."),
        "slots": closed({"baseline": arm, "candidate": arm}),
        "other_repeats": count(0, MAX_SAFE_INTEGER),
        "locked": closed({
            "one_means": {"const": "pass"}, "harm_margin": _HARM_MARGIN,
            "error_per_direction": {"const": ERROR_PER_DIRECTION},
            "missing_outcomes": _MISSING_OUTCOMES,
            "independence_declared": {"type": "boolean"},
        }),
    }, oneOf=pairs)
    return {
        "description": "What decided the harm margin. It is null if no comparison was possible or "
        "if the policy has no harm margin.",
        "oneOf": [{"type": "null"}, block],
    }


def _new_codes(codes: list[str]) -> None:
    """Put the codes of the harm table at their place in the fixed order."""
    codes.insert(codes.index("HARM_PAIRED_DIFFERENCE_BELOW_MARGIN") + 1,
                 "HARM_WITH_BLANKS_BELOW_MARGIN")
    place = codes.index("VIOLATIONS_AND_BLANKS_ABOVE_LIMIT") + 1
    codes[place:place] = REJECTING_CODES


def _review_codes(codes: list[str]) -> None:
    place = codes.index("INTERVAL_CROSSES_MARGIN")
    codes[place:place + 1] = ["STOPPED_BASELINE_CAN_HIDE_HARM", "MARGIN_NOT_MET"]
    codes.remove("INSUFFICIENT_INDEPENDENT_UNITS")


def _goal_rows(goal: Document) -> None:
    properties = goal["properties"]
    del properties["decision_interval"]
    properties["comparison"] = {"$ref": "#/$defs/comparison"}
    goal["required"] = [
        "comparison" if name == "decision_interval" else name for name in goal["required"]
    ]
    findings = properties["finding"]["enum"]
    findings.insert(1, "harm_with_blanks")
    codes = properties["codes"]["items"]["enum"]
    _new_codes(codes)
    _review_codes(codes)
    shown, limits, *_ = goal["allOf"]
    harm = [*sorted(HARM_FINDINGS), "no_harm_found"]
    shown["if"]["properties"]["finding"]["enum"] = harm
    shown["then"]["properties"] = {"comparison": {"type": "object"}}
    limits["then"]["properties"]["finding"]["not"]["enum"] = harm


def _rejecting_goals(synthesis: Document) -> None:
    """A goal rejects by its finding, or by the code of a refused missing outcome."""
    reject, unmet = synthesis["allOf"][:2]
    assert reject["then"]["properties"]["evidence_state"] == {"const": "criteria_not_met"}
    rejecting: Document = {"contains": {"anyOf": [
        {"properties": {"finding": {"enum": [*sorted(HARM_FINDINGS), "limit_exceeded"]}}},
        {"properties": {"codes": {"contains": {"enum": list(REJECTING_CODES)}}}},
    ]}}
    unmet["then"]["properties"]["goals"] = rejecting
    unmet["else"]["properties"]["goals"] = {"not": rejecting}


def _method_values(definitions: Document) -> None:
    """Permit the two new reasons in the values of each method."""
    definitions["split_counts"] = build_rare(grouped=False)["$defs"]["arm_counts"]
    paired = definitions["method_report"]["properties"]["values"]["oneOf"][1]
    rows = paired["properties"]["unavailable_by_reason"]
    rows["maxItems"] = len(_ALL_REASONS)
    rows["items"]["properties"]["reason"]["enum"] = _ALL_REASONS


def build_synthesis() -> Document:
    synthesis = renamed(with_blanks.build_synthesis(), STATED_SYNTHESIS_SCHEMA, (
        "A statistics synthesis of a ledger from version 2 of the paired input. The harm margin "
        "uses the outcomes of the planned cases with the rule goppi_eosa.comparison_question.v1. "
        "The synthesis grants no approval."
    ))
    properties, definitions = synthesis["properties"], synthesis["$defs"]
    del definitions["decision_interval"]
    definitions["comparison"] = _comparison()
    _goal_rows(definitions["goal_report"])
    _rejecting_goals(synthesis)
    _method_values(definitions)
    scalar, _, refusal_shape = definitions["refusal_value"]["oneOf"]
    scalar.update(minimum=-MAX_SAFE_INTEGER, maximum=MAX_SAFE_INTEGER)
    for name in ("arms", "minimum"):
        refusal_shape["properties"][name]["maximum"] = MAX_SAFE_INTEGER
    for codes in (properties["reasons"]["items"]["enum"], definitions["reject_reason"]["enum"]):
        _new_codes(codes)
    for codes in (properties["reasons"]["items"]["enum"], definitions["review_reason"]["enum"]):
        _review_codes(codes)
    properties["reasons"]["maxItems"] = len(definitions["review_reason"]["enum"])
    policy = properties["policy"]["oneOf"][1]
    policy["properties"] |= {
        "one_means": {"enum": list(ONE_MEANS)},
        "missing_outcomes": {"enum": [None, *_MISSING_OUTCOMES["enum"]]},
        "harm_margin": {"oneOf": [{"type": "null"}, _HARM_MARGIN]},
    }
    policy["required"] += ["one_means", "missing_outcomes", "blanks"]
    limits = properties["limitations"]["const"]
    properties["limitations"] = {"enum": [limits, [*limits, EXTERNAL_LIMITATION]]}
    return _with_input(synthesis)


def build_contracts() -> dict[str, Document]:
    paired, grouped = build_paired_result(), build_grouped_result()
    return {
        PAIRED_RESULT: paired,
        PAIRED_REPORT: build_report(
            PAIRED_REPORT, "goppi_eosa.paired_binary_common_report.v1", paired
        ),
        GROUPED_RESULT: grouped,
        GROUPED_REPORT: _with_input(renamed(
            build_grouped_report(GROUPED_REPORT, grouped),
            GROUPED_REPORT,
            "A paired result with the identity of its input and its policy, and with what the "
            "input said about the test.",
        )),
        BOUNDS_RESULT: build_bounds(),
        JUDGE_RESULT: build_judge(),
        STATED_RESULT_SCHEMA: build_rare(grouped=False),
        STATED_GROUPED_RESULT_SCHEMA: build_rare(grouped=True),
        STATED_LEDGER_SCHEMA: build_ledger(),
        POLICY_SCHEMA_V4: build_policy(),
        STATED_SYNTHESIS_SCHEMA: build_synthesis(),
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
