"""Record selected statistics results in a ledger and synthesize one conclusion.

The ledger keeps one entry per selected method. Each entry holds the result that
the method's own command produced, with its input identity and method version.
The synthesis reads only the ledger. Its conclusion is `reject` or
`needs_human_review`; no rule in this module can approve a change.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final, cast

from eosa_core.canonical import content_digest

from eosa.instrument.evidence.statistics_selection import (
    DECISION_TABLE_DIGEST,
    DECISION_TABLE_ID,
    RULES,
    Declaration,
    Rule,
    select_methods,
)

LEDGER_SCHEMA: Final = "statistics_ledger.v1"
SYNTHESIS_SCHEMA: Final = "statistics_synthesis.v1"
POLICY_SCHEMA: Final = "statistics_synthesis_policy.v1"

PAIRED_RULE: Final = "compare_versions.paired_common.v1"
BOUNDS_RULE: Final = "compare_versions.missingness_bounds.v1"
RARE_RULE: Final = "violation_rate.rare_upper.v1"
RULE_BY_SCHEMA: Final = {rule.result_schema: rule for rule in RULES}
RULE_BY_ID: Final = {rule.rule: rule for rule in RULES}
RANDOMNESS: Final = {
    PAIRED_RULE: "caller_supplied_resampling_indices",
    BOUNDS_RULE: "none",
    RARE_RULE: "none",
}
ESTIMANDS: Final = {
    PAIRED_RULE: "paired_difference_complete_cases",
    BOUNDS_RULE: "paired_difference_planned_cohort_identification",
    RARE_RULE: "violation_rate_planned_opportunities",
}
PRECONDITION_REASONS: Final = frozenset(
    {
        "independent_units_unasserted",
        "sign_flip_invariance_unasserted",
        "fixed_sample_unasserted",
        "pre_outcome_uniform_sampling_unasserted",
    }
)
REJECT_REASONS: Final = (
    "HARM_PAIRED_DIFFERENCE_BELOW_MARGIN",
    "HARM_VIOLATIONS_ABOVE_LIMIT",
)
REVIEW_REASONS: Final = (
    "NO_METHOD_SELECTED",
    "PRECONDITION_FAILED",
    "METHOD_NOT_MEASURED",
    "INTERVAL_CROSSES_MARGIN",
    "MISSINGNESS_CAN_FLIP",
    "NO_HARM_CRITERION",
    "HUMAN_DECISION_REQUIRED",
)
LEDGER_LIMITATIONS: Final = (
    "results_are_source_claims",
    "independent_execution_not_verified",
    "ledger_not_authenticated",
    "no_approval_authority",
)
SYNTHESIS_LIMITATIONS: Final = (
    "deterministic_rules_only",
    "criteria_registration_time_not_verified",
    "ledger_not_authenticated",
    "no_approval_authority",
)


class StatisticsLedgerError(ValueError):
    """Results or a ledger do not bind to one declaration, selection, and input."""

    def __init__(self, code: str, *, binding: bool = False) -> None:
        super().__init__(code)
        self.code = code
        self.binding = binding


@dataclass(frozen=True, slots=True)
class SuppliedResult:
    schema: str
    document: Mapping[str, object]
    file_sha256: str


@dataclass(frozen=True, slots=True)
class SynthesisPolicy:
    file_sha256: str
    harm_margin: float | None
    max_violations: int | None


def parse_policy(document: Mapping[str, object], file_sha256: str) -> SynthesisPolicy:
    """Read the schema-checked harm criteria; a null block registers no criterion."""
    if document.get("schema") != POLICY_SCHEMA:
        raise StatisticsLedgerError("INVALID_SYNTHESIS_POLICY")
    compare = document.get("compare_versions")
    rate = document.get("violation_rate")
    margin = None if compare is None else _number(_mapping(compare)["harm_margin"])
    limit = None if rate is None else _int(_mapping(rate)["max_violations"])
    if (margin is not None and not 0 <= margin < 1) or (limit is not None and limit < 0):
        raise StatisticsLedgerError("INVALID_SYNTHESIS_POLICY")
    return SynthesisPolicy(file_sha256, margin, limit)


def _mapping(value: object) -> Mapping[str, object]:
    if not isinstance(value, dict):
        raise StatisticsLedgerError("INVALID_LEDGER")
    return cast(Mapping[str, object], value)


def _sequence(value: object) -> Sequence[object]:
    if not isinstance(value, list):
        raise StatisticsLedgerError("INVALID_LEDGER")
    return cast(Sequence[object], value)


def _int(value: object) -> int:
    if type(value) is not int:
        raise StatisticsLedgerError("INVALID_LEDGER")
    return value


def _number(value: object) -> float:
    if type(value) not in (int, float):
        raise StatisticsLedgerError("INVALID_LEDGER")
    return float(cast(float, value))


def _selected_rules(selection: Mapping[str, object]) -> list[Rule]:
    rules: list[Rule] = []
    for goal in _sequence(selection["goals"]):
        for method in _sequence(_mapping(goal)["selected"]):
            rules.append(RULE_BY_ID[cast(str, _mapping(method)["rule"])])
    return rules


def _result_binding(rule: Rule, document: Mapping[str, object]) -> tuple[str, object, object]:
    """Return the source identity, the stage and split selection, and the policy hash."""
    source = _mapping(document["source"])
    policy = document.get("policy")
    policy_sha = None if policy is None else _mapping(policy)["file_sha256"]
    return cast(str, source["identity"]), document["selection"], policy_sha


def _declared_counts_hold(
    rule: Rule, document: Mapping[str, object], declaration: Declaration
) -> bool:
    """Compare the shape declaration with the counts that the method observed."""
    if rule.rule == PAIRED_RULE:
        counts = _mapping(_mapping(document["result"])["counts"])
        unavailable = (
            _int(counts["planned_slots"])
            - _int(counts["observed_zero_slots"])
            - _int(counts["observed_one_slots"])
        )
        return (
            _int(counts["planned_cases"]) == declaration.planned_cases
            and _int(counts["complete_cases"]) == declaration.complete_cases
            and unavailable == declaration.unavailable_slots
        )
    counts = _mapping(document["counts"])
    if rule.rule == BOUNDS_RULE:
        return (
            _int(counts["planned_cases"]) == declaration.planned_cases
            and _int(counts["complete_cases"]) == declaration.complete_cases
            and _int(counts["unavailable_slots"]) == declaration.unavailable_slots
        )
    return _int(counts["planned_opportunities"]) == declaration.planned_cases and _int(
        counts["unavailable_opportunities"]
    ) <= min(declaration.unavailable_slots, declaration.planned_cases)


def _results_by_rule(
    selected: Sequence[Rule], results: Sequence[SuppliedResult]
) -> dict[str, SuppliedResult]:
    by_rule: dict[str, SuppliedResult] = {}
    for supplied in results:
        rule = RULE_BY_SCHEMA.get(supplied.schema)
        if rule is None:
            raise StatisticsLedgerError("UNSUPPORTED_RESULT_SCHEMA")
        if rule not in selected:
            raise StatisticsLedgerError("METHOD_NOT_SELECTED", binding=True)
        if rule.rule in by_rule:
            raise StatisticsLedgerError("DUPLICATE_METHOD_RESULT", binding=True)
        by_rule[rule.rule] = supplied
    return by_rule


def _check_bindings(by_rule: Mapping[str, SuppliedResult], declaration: Declaration) -> set[str]:
    """Require one input identity, one stage and split, and the declared counts."""
    bindings = [
        _result_binding(RULE_BY_ID[rule_id], supplied.document)
        for rule_id, supplied in by_rule.items()
    ]
    identities = {binding[0] for binding in bindings}
    if len(identities) > 1:
        raise StatisticsLedgerError("RESULT_INPUT_IDENTITY_MISMATCH", binding=True)
    if len({content_digest(binding[1]) for binding in bindings}) > 1:
        raise StatisticsLedgerError("RESULT_SELECTION_MISMATCH", binding=True)
    for rule_id, supplied in by_rule.items():
        if not _declared_counts_hold(RULE_BY_ID[rule_id], supplied.document, declaration):
            raise StatisticsLedgerError("DECLARATION_COUNTS_MISMATCH", binding=True)
    return identities


def _entry(rule: Rule, supplied: SuppliedResult | None) -> dict[str, object]:
    entry: dict[str, object] = {
        "rule": rule.rule,
        "goal": rule.goal,
        "method": rule.method,
        "command": rule.command,
        "result_schema": rule.result_schema,
        "randomness": {"kind": RANDOMNESS[rule.rule], "seed": None},
    }
    if supplied is None:
        return entry | {
            "state": "not_measured",
            "reason": "result_not_supplied",
            "input_identity": None,
            "policy_sha256": None,
            "result_file_sha256": None,
            "result_digest": None,
            "result": None,
        }
    identity, _, policy_sha = _result_binding(rule, supplied.document)
    return entry | {
        "state": "recorded",
        "reason": None,
        "input_identity": identity,
        "policy_sha256": policy_sha,
        "result_file_sha256": supplied.file_sha256,
        "result_digest": content_digest(dict(supplied.document)),
        "result": dict(supplied.document),
    }


def build_ledger(
    declaration_document: Mapping[str, object],
    declaration: Declaration,
    declaration_identity: str,
    results: Sequence[SuppliedResult],
) -> dict[str, object]:
    """Bind each supplied result to one selected rule and one shared input."""
    selection = select_methods(declaration, declaration_identity)
    selected = _selected_rules(selection)
    by_rule = _results_by_rule(selected, results)
    identities = _check_bindings(by_rule, declaration)
    entries = [_entry(rule, by_rule.get(rule.rule)) for rule in selected]
    return {
        "schema": LEDGER_SCHEMA,
        "declaration": {"identity": declaration_identity, "document": dict(declaration_document)},
        "selection": selection,
        "input_identity": next(iter(identities)) if identities else None,
        "entries": entries,
        "human_review": "required",
        "merge_authorized": False,
        "execution_authorized": False,
        "limitations": list(LEDGER_LIMITATIONS),
    }


def _checked_entry_identity(
    entry: Mapping[str, object], rule: Rule, declaration: Declaration
) -> str | None:
    """Check one entry against its rule and digest; return its input identity."""
    if (
        entry["method"] != rule.method
        or entry["command"] != rule.command
        or entry["result_schema"] != rule.result_schema
        or entry["goal"] != rule.goal
        or entry["randomness"] != {"kind": RANDOMNESS[rule.rule], "seed": None}
    ):
        raise StatisticsLedgerError("LEDGER_ENTRIES_MISMATCH", binding=True)
    if entry["state"] != "recorded":
        return None
    result = _mapping(entry["result"])
    if content_digest(dict(result)) != entry["result_digest"]:
        raise StatisticsLedgerError("LEDGER_ENTRY_DIGEST_MISMATCH", binding=True)
    identity, _, policy_sha = _result_binding(rule, result)
    if identity != entry["input_identity"] or policy_sha != entry["policy_sha256"]:
        raise StatisticsLedgerError("LEDGER_ENTRIES_MISMATCH", binding=True)
    if not _declared_counts_hold(rule, result, declaration):
        raise StatisticsLedgerError("DECLARATION_COUNTS_MISMATCH", binding=True)
    return identity


def check_ledger(ledger: Mapping[str, object], declaration: Declaration) -> None:
    """Recompute the selection and entry digests that the synthesis relies on."""
    declared = _mapping(ledger["declaration"])
    selection = _mapping(ledger["selection"])
    table = _mapping(selection["decision_table"])
    if table["id"] != DECISION_TABLE_ID or table["digest"] != DECISION_TABLE_DIGEST:
        raise StatisticsLedgerError("DECISION_TABLE_MISMATCH", binding=True)
    if select_methods(declaration, cast(str, declared["identity"])) != selection:
        raise StatisticsLedgerError("LEDGER_SELECTION_MISMATCH", binding=True)
    selected = _selected_rules(selection)
    entries = [_mapping(entry) for entry in _sequence(ledger["entries"])]
    if [entry["rule"] for entry in entries] != [rule.rule for rule in selected]:
        raise StatisticsLedgerError("LEDGER_ENTRIES_MISMATCH", binding=True)
    identities = {
        identity
        for entry, rule in zip(entries, selected, strict=True)
        if (identity := _checked_entry_identity(entry, rule, declaration)) is not None
    }
    expected_identity = next(iter(identities)) if len(identities) == 1 else None
    if len(identities) > 1 or ledger["input_identity"] != expected_identity:
        raise StatisticsLedgerError("RESULT_INPUT_IDENTITY_MISMATCH", binding=True)


def _summary(rule_id: str, result: Mapping[str, object]) -> tuple[str, object, dict[str, object]]:
    """Return the inner state, the inner reason, and the fixed per-method values."""
    if rule_id == PAIRED_RULE:
        inner = _mapping(result["result"])
        interval = inner["interval"]
        test = inner["test"]
        return (
            cast(str, inner["state"]),
            inner["reason"],
            {
                "effect": inner["effect"],
                "direction": inner["direction"],
                "interval_low": None if interval is None else _mapping(interval)["low"],
                "interval_high": None if interval is None else _mapping(interval)["high"],
                "interval_level": None if interval is None else _mapping(interval)["level"],
                "p_value": None if test is None else _mapping(test)["p_value"],
            },
        )
    if rule_id == BOUNDS_RULE:
        bounds = _mapping(result["bounds"])
        return (
            cast(str, result["state"]),
            None,
            {"lower": bounds["lower"], "upper": bounds["upper"]},
        )
    counts = _mapping(result["counts"])
    return (
        cast(str, result["state"]),
        result["reason"],
        {
            "observed_violations": counts["observed_violations"],
            "worst_case_violations": counts["worst_case_violations"],
            "planned_opportunities": counts["planned_opportunities"],
            "exact_upper_complete": result["exact_upper_complete"],
            "upper_missing_as_violation": result["upper_missing_as_violation"],
        },
    )


@dataclass(frozen=True, slots=True)
class MethodView:
    ledger_state: str
    result_state: str | None
    result_reason: object
    values: dict[str, object] | None


def _unusable(method: MethodView | None) -> str | None:
    """Name why a method cannot support a conclusion, or None when it can."""
    if method is not None and method.ledger_state == "refused":
        return "PRECONDITION_FAILED"
    if method is None or method.ledger_state != "recorded":
        return "METHOD_NOT_MEASURED"
    if method.result_reason in PRECONDITION_REASONS:
        return "PRECONDITION_FAILED"
    return None


def _paired_harm(margin: float, paired: MethodView | None) -> tuple[bool, list[str]]:
    problem = _unusable(paired)
    if problem is not None:
        return False, [problem]
    if paired is None or paired.result_state != "measured" or paired.values is None:
        return False, ["METHOD_NOT_MEASURED"]
    low = _number(paired.values["interval_low"])
    high = _number(paired.values["interval_high"])
    if high < -margin:
        return True, []
    return False, ["INTERVAL_CROSSES_MARGIN"] if low < -margin else []


def compare_versions_finding(
    margin: float | None, paired: MethodView | None, bounds: MethodView | None
) -> tuple[str, list[str]]:
    """Harm needs the paired interval and the best missing case below -margin.

    Both methods are needed. Without usable bounds, a complete-case result can
    neither establish harm nor show that missing outcomes cannot flip it.
    """
    if margin is None:
        return "no_criterion", ["NO_HARM_CRITERION"]
    harm, codes = _paired_harm(margin, paired)
    bounds_problem = _unusable(bounds)
    if bounds_problem is not None or bounds is None or bounds.values is None:
        problem = bounds_problem or "METHOD_NOT_MEASURED"
        if problem not in codes:
            codes.append(problem)
        harm = False
    else:
        lower = _number(bounds.values["lower"])
        upper = _number(bounds.values["upper"])
        if (harm and upper >= -margin) or (not harm and lower < -margin <= upper):
            codes.append("MISSINGNESS_CAN_FLIP")
            harm = False
    if harm:
        return "harm_established", ["HARM_PAIRED_DIFFERENCE_BELOW_MARGIN"]
    return ("undetermined" if codes else "no_harm_found"), codes


def violation_rate_finding(limit: int | None, rare: MethodView | None) -> tuple[str, list[str]]:
    """Missing outcomes only add violations, so an observed excess is robust harm."""
    if limit is None:
        return "no_criterion", ["NO_HARM_CRITERION"]
    problem = _unusable(rare)
    if problem is not None or rare is None or rare.values is None:
        return "undetermined", [problem or "METHOD_NOT_MEASURED"]
    if _int(rare.values["observed_violations"]) > limit:
        return "harm_established", ["HARM_VIOLATIONS_ABOVE_LIMIT"]
    if _int(rare.values["worst_case_violations"]) > limit:
        return "undetermined", ["MISSINGNESS_CAN_FLIP"]
    return "no_harm_found", []


def synthesize(
    ledger: Mapping[str, object], ledger_identity: str, policy: SynthesisPolicy | None
) -> dict[str, object]:
    """Apply the fixed conclusion rules to a checked ledger."""
    selection = _mapping(ledger["selection"])
    methods: dict[str, MethodView] = {}
    method_reports: list[dict[str, object]] = []
    for raw in _sequence(ledger["entries"]):
        entry = _mapping(raw)
        rule_id = cast(str, entry["rule"])
        if entry["state"] == "recorded":
            state, reason, values = _summary(rule_id, _mapping(entry["result"]))
            method = MethodView("recorded", state, reason, values)
        else:
            method = MethodView(cast(str, entry["state"]), None, entry["reason"], None)
        methods[rule_id] = method
        method_reports.append(
            {
                "rule": rule_id,
                "command": entry["command"],
                "estimand": ESTIMANDS[rule_id],
                "ledger_state": method.ledger_state,
                "result_state": method.result_state,
                "result_reason": method.result_reason
                if method.ledger_state == "recorded"
                else entry["reason"],
                "values": method.values,
            }
        )
    refused = [
        {"rule": _mapping(method)["rule"], "codes": _mapping(method)["codes"]}
        for goal in _sequence(selection["goals"])
        for method in _sequence(_mapping(goal)["refused"])
    ]
    for item in refused:
        methods[cast(str, item["rule"])] = MethodView("refused", None, None, None)
    goal_reports: list[dict[str, object]] = []
    for raw_goal in _sequence(selection["goals"]):
        goal = _mapping(raw_goal)
        name = cast(str, goal["goal"])
        criterion: str | None = None
        margin = None if policy is None else policy.harm_margin
        limit = None if policy is None else policy.max_violations
        if name == "compare_versions" and margin is not None:
            criterion = "harm_margin"
        elif name == "violation_rate" and limit is not None:
            criterion = "max_violations"
        if goal["state"] == "no_method_selected":
            finding, codes = "no_method_selected", ["NO_METHOD_SELECTED"]
        elif name == "compare_versions":
            finding, codes = compare_versions_finding(
                margin, methods.get(PAIRED_RULE), methods.get(BOUNDS_RULE)
            )
        else:
            finding, codes = violation_rate_finding(limit, methods.get(RARE_RULE))
        goal_reports.append(
            {"goal": name, "criterion": criterion, "finding": finding, "codes": codes}
        )
    found = {code for goal in goal_reports for code in cast(list[str], goal["codes"])}
    harms = [code for code in REJECT_REASONS if code in found]
    if harms:
        conclusion, reasons = "reject", harms
    else:
        conclusion = "needs_human_review"
        reasons = [
            code for code in REVIEW_REASONS if code in found or code == "HUMAN_DECISION_REQUIRED"
        ]
    return {
        "schema": SYNTHESIS_SCHEMA,
        "ledger": {"identity": ledger_identity, "input_identity": ledger["input_identity"]},
        "decision_table": selection["decision_table"],
        "policy": None
        if policy is None
        else {
            "file_sha256": policy.file_sha256,
            "harm_margin": policy.harm_margin,
            "max_violations": policy.max_violations,
        },
        "conclusion": conclusion,
        "reasons": reasons,
        "goals": goal_reports,
        "methods": method_reports,
        "refused_methods": refused,
        "human_review": "required",
        "merge_authorized": False,
        "execution_authorized": False,
        "limitations": list(SYNTHESIS_LIMITATIONS),
    }
