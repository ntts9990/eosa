"""Explain existing selection refusals with goal-local declarations and actions."""

from __future__ import annotations

from collections.abc import Mapping
from typing import cast

from eosa.instrument.evidence.statistics_selection import (
    CHECKS,
    CHECKS_V2,
    COST_CHECKS,
    COST_RULES,
    MIN_COMPLETE_PAIRS,
    MIN_RELIABILITY_CASES,
    MIN_RUNS,
    RULES,
    RULES_V2,
    Declaration,
    refusal_next_action,
)


def _conditions(declaration: Declaration) -> dict[str, tuple[object, object]]:
    """Map decision table check names to observed values and required values."""
    return {
        "binary_measurement": (declaration.measurement, ["binary"]),
        "score_measurement": (declaration.measurement, ["binary", "continuous"]),
        "two_paired_arms": (
            {"arms": declaration.arms, "pairing": declaration.pairing},
            {"arms": 2, "pairing": "paired_by_case"},
        ),
        "planned_inventory": (declaration.planned_inventory, True),
        "case_unit": (declaration.unit_of_analysis, "case"),
        "independent_units": (declaration.independent_units, True),
        "two_complete_pairs": (declaration.complete_cases, {"minimum": MIN_COMPLETE_PAIRS}),
        "two_runs": (declaration.runs, {"minimum": MIN_RUNS}),
        "twelve_planned_cases": (declaration.planned_cases, {"minimum": MIN_RELIABILITY_CASES}),
        "clustered_design": (declaration.dependence, "clustered"),
        "without_strata": (declaration.strata_declared, False),
        "cluster_or_stratum": (
            {"dependence": declaration.dependence, "strata_declared": declaration.strata_declared},
            {"any_of": [{"dependence": "clustered"}, {"strata_declared": True}]},
        ),
        "declared_dependence": (declaration.dependence, ["independent", "clustered"]),
        "known_label_strata": (
            {
                "declared": declaration.strata_declared,
                "known_good": "known_good" in dict(declaration.strata),
                "known_bad": "known_bad" in dict(declaration.strata),
            },
            {"declared": True, "known_good": True, "known_bad": True},
        ),
    }


def _explain_check(
    code: str,
    check: str | None,
    declaration: Declaration,
    conditions: Mapping[str, tuple[object, object]],
) -> dict[str, object]:
    current, required = (None, None) if check is None else conditions[check]
    return {
        "code": code,
        "check": check,
        "current": current,
        "required": required,
        "next_action": refusal_next_action(code, grouped=declaration.dependence is not None),
    }


def refusal_details(
    declaration: Declaration, selection: Mapping[str, object]
) -> list[dict[str, object]]:
    """Join only each refused method's own codes to checks and next actions."""
    goals = cast(list[dict[str, object]], selection["goals"])
    registered_rules, registered_checks = RULES, CHECKS
    if declaration.clock_scope is not None:
        registered_rules, registered_checks = COST_RULES, COST_CHECKS
    elif declaration.dependence is not None:
        registered_rules, registered_checks = RULES_V2, CHECKS_V2
    rules = {rule.rule: rule for rule in registered_rules}
    checks = {check.name: check.code for check in registered_checks}
    conditions = _conditions(declaration)
    details: list[dict[str, object]] = []
    for goal in goals:
        alternatives = [
            {"goal": other["goal"], "state": other["state"]} for other in goals if other is not goal
        ]
        common = {"goal": goal["goal"], "state": goal["state"], "other_goals": alternatives}
        if goal["goal_refusal"] == "NO_REGISTERED_METHOD":
            details.append(
                common
                | {
                    "rule": None,
                    "conditions": [
                        _explain_check("NO_REGISTERED_METHOD", None, declaration, conditions)
                    ],
                }
            )
        for method in cast(list[dict[str, object]], goal["refused"]):
            rule = rules[cast(str, method["rule"])]
            failed = cast(list[str], method["codes"])
            details.append(
                common
                | {
                    "rule": rule.rule,
                    "conditions": [
                        _explain_check(checks[check], check, declaration, conditions)
                        for check in rule.checks
                        if checks[check] in failed
                    ],
                }
            )
    return details
