"""Human projections of validated statistics results."""

from __future__ import annotations

import argparse
from typing import Final, cast

from eosa.instrument.evidence.case_repeat_reliability import (
    RESULT_SCHEMA as CASE_REPEAT_SCHEMA,
)
from eosa.instrument.evidence.common_paired import (
    POLICY_SCHEMA,
    monte_carlo_resolution,
)
from eosa.instrument.evidence.statistics_cluster_paired import (
    POLICY_SCHEMA as CLUSTER_POLICY_SCHEMA,
)
from eosa.instrument.evidence.statistics_cost import RULE as COST_RULE
from eosa.instrument.evidence.statistics_selection import (
    CLUSTER_REPORT_SCHEMA,
    CLUSTER_RULE,
    JUDGE_VALIDITY_RULE,
    STRATUM_RATE_RULE,
)
from eosa.instrument.evidence.statistics_synthesis import (
    BOUNDS_RULE,
    CHECKLIST_LEDGER_SCHEMA,
    COST_LEDGER_SCHEMA,
    DESIGN_LEDGER_SCHEMA,
    LEDGER_SCHEMA,
    MC_LEDGER_SCHEMA,
    PAIRED_RULE,
    RARE_RULE,
)

REASON_TEXT: Final = {
    "HARM_PAIRED_DIFFERENCE_BELOW_MARGIN": (
        "The paired interval and missingness bounds fall below the allowed difference."
    ),
    "HARM_VIOLATIONS_ABOVE_LIMIT": "Observed violations exceed the registered count limit.",
    "HARM_COST_TIME_ABOVE_LIMIT": "A cost/time median interval exceeds the registered limit.",
    "NO_METHOD_SELECTED": "The declaration did not qualify for a registered method.",
    "PRECONDITION_FAILED": "A method precondition failed or remained unasserted.",
    "METHOD_NOT_MEASURED": "The criterion needs a result that was unavailable.",
    "INTERVAL_CROSSES_MARGIN": "The paired interval does not resolve the harm threshold.",
    "MISSINGNESS_CAN_FLIP": "The available outcomes leave room for a different finding.",
    "MULTIVERSE_UNSTABLE": "At least one goal finding differs across the analysis choices.",
    "NO_HARM_CRITERION": "A goal has no registered harm criterion.",
    "HUMAN_DECISION_REQUIRED": "A person must make the decision.",
}
FINDING_TEXT: Final = {
    "harm_established": "harm found under the registered criterion",
    "no_harm_found": "no harm found under the registered criterion",
    "undetermined": "evidence leaves the finding undetermined",
    "no_criterion": "no harm criterion registered",
    "no_method_selected": "no method selected",
}
THREE_ARM_REASON_TEXT: Final = {
    "cap_absent": (
        "The declaration has no budget cap.",
        "Declare a budget cap before the next run.",
    ),
    "usage_unreported": (
        "The reported usage of a compared arm is incomplete.",
        "Find the slots without usage in the full report.",
    ),
    "reported_over_cap": (
        "A compared arm reports usage above the declared cap.",
        "Find the slots above the cap in the full report.",
    ),
    "external_judgment_transcribed": (
        "The source copied the judgments of a compared arm and did not recompute them.",
        "Declare a verifier that the source can recompute before the next run.",
    ),
    "exploratory_split": (
        "An explore split does not support a conclusion.",
        "Test the difference on a held-out confirm split.",
    ),
    "duplicate_slot": (
        "The input repeats a planned slot of a compared arm.",
        "Find the repeated slot in the source export.",
    ),
    "condition_mismatch": (
        "A slot of a compared arm names another condition or declaration.",
        "Check the condition of the affected slot in the source.",
    ),
    "condition_unreported": (
        "An attached slot of a compared arm reports no observed condition.",
        "Find out why the affected slot has no condition value.",
    ),
    "missing_planned_slot": (
        "The input has no row for a planned slot of a compared arm.",
        "Find the missing slot in the source export.",
    ),
    "primary_unavailable": (
        "A primary slot of a compared arm has no observed outcome.",
        "Find out why the outcome is missing in the source.",
    ),
    "no_between_cluster_resampling": (
        "One group cannot give an interval.",
        "Plan more independent groups before the next run.",
    ),
    "independent_clusters_unasserted": (
        "The declaration does not assert independent groups.",
        "Check group independence before the next declaration.",
    ),
    "fixed_sample_unasserted": (
        "The declaration does not assert a fixed sample.",
        "Fix the sample before the next declaration.",
    ),
    "pre_outcome_uniform_sampling_unasserted": (
        "The declaration does not assert that bootstrap rows were drawn before the outcomes.",
        "Draw the bootstrap rows before the next outcomes.",
    ),
    "control_not_planned": (
        "The declaration has no control arm.",
        "Plan a control arm if you need this comparison.",
    ),
}
ADVISORY = "Human review required. This report grants no approval."
MC_RESOLUTION_LIMIT = "This resolution gives no upper bound on the underlying p-value."


def configure_output(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--view",
        choices=("full", "summary"),
        default="full",
        help="Choose the human view. JSON always contains the full report.",
    )
    output = parser.add_mutually_exclusive_group()
    output.add_argument("--json", action="store_true", help="Emit the full JSON result.")
    output.add_argument("--human", action="store_true", help="Use the default human format.")


def _object(value: object) -> dict[str, object]:
    return cast(dict[str, object], value)


def _rows(value: object) -> list[dict[str, object]]:
    return cast(list[dict[str, object]], value)


def _number(value: object) -> str:
    return "unavailable" if value is None else format(cast(float, value), ".6g")


def _percent(value: object) -> str:
    return "unavailable" if value is None else format(cast(float, value), ".4%")


def _range(low: object, high: object) -> str:
    return f"[{_percent(low)}, {_percent(high)}]"


def render_paired(report: dict[str, object]) -> str:
    if report["schema"] == CLUSTER_REPORT_SCHEMA:
        result = _object(report["result"])
        counts = _object(result["counts"])
        interval = result["interval"]
        test = result["test"]
        lines = [
            f"Grouped paired comparison: {result['state']}.",
            f"Complete pairs: {counts['complete_cases']}/{counts['planned_cases']}. "
            f"Clusters: {counts['clusters']}. Effect: {_percent(result['effect'])}.",
        ]
        if interval is None:
            lines.append(f"Interval unavailable: {result['reason']}.")
        else:
            bounds = _object(interval)
            lines.append(
                f"Grouped bootstrap interval: {_range(bounds['low'], bounds['high'])}. "
                "Coverage for this design is unestablished."
            )
        if test is not None:
            lines.append(f"Sign-flip p = {_number(_object(test)['p_value'])}.")
        else:
            lines.append(f"Sign-flip test unavailable: {result['test_reason']}.")
        return "\n".join([*lines, ADVISORY])
    if report["schema"] in (POLICY_SCHEMA, CLUSTER_POLICY_SCHEMA):
        return (
            f"Paired policy generated with {report['bootstrap_replicates']} bootstrap rows.\n"
            "Use --json to save the policy. Assumptions reflect operator assertions."
        )
    result = _object(report["result"])
    counts = _object(result["counts"])
    transitions = _object(result["transitions"])
    lines = [
        f"Paired comparison: {result['state']}",
        f"Complete pairs: {counts['complete_cases']}/{counts['planned_cases']}. "
        f"Fail to pass: {transitions['fail_pass']}. Pass to fail: {transitions['pass_fail']}.",
    ]
    if result["test"] is None:
        lines.append(f"Reason: {result['reason']}")
    else:
        interval = _object(result["interval"])
        test = _object(result["test"])
        lines.append(
            f"Candidate minus baseline: {_percent(result['effect'])}. "
            f"{_percent(interval['level'])} bootstrap interval "
            f"{_range(interval['low'], interval['high'])}. "
            f"Sign-flip p = {_number(test['p_value'])} ({test['mode']}, {test['total']} vectors)."
        )
        if test["mode"] == "supplied_monte_carlo":
            floor = monte_carlo_resolution(cast(int, test["total"]))
            lines.append(
                f"Smallest attainable Monte Carlo p = {_number(floor)} for this many vectors. "
                f"{MC_RESOLUTION_LIMIT}"
            )
            if test["extreme"] == 0:
                lines.append(
                    "The reported p is at this floor. Zero sampled vectors were as extreme."
                )
    return "\n".join([*lines, ADVISORY])


def _three_arm_comparison(title: str, row: dict[str, object]) -> tuple[list[str], str]:
    """Describe one comparison and give the next step that its decision needs."""
    lines = [f"{title}: {row['decision']}."]
    interval = row["simultaneous_interval"]
    if interval is None:
        lines.append(f"  Difference: {_percent(row['effect'])}. Interval unavailable.")
    else:
        bounds = _object(interval)
        lines.append(
            f"  Difference: {_percent(row['effect'])}. {_percent(bounds['nominal_level'])} "
            f"interval: {_range(bounds['low'], bounds['high'])}."
        )
    if row["counts"] is not None:
        counts = _object(row["counts"])
        planned = 2 * cast(int, counts["planned_cases"])
        lines.append(f"  Missing primary slots: {counts['unavailable_slots']}/{planned}.")
    code = cast(str | None, row["decision_reason"])
    if code is None:
        return lines, (
            "Review the evidence and its limits before a decision."
            if row["decision"] == "supported"
            else "Treat the difference as unresolved, not as equivalence."
        )
    reason, action = THREE_ARM_REASON_TEXT.get(
        code, ("The full report gives this reason.", "Read the full report.")
    )
    lines.append(f"  Reason: {reason} ({code})")
    return lines, action


def render_three_arm(report: dict[str, object]) -> str:
    comparisons = _object(report["comparisons"])
    scope = _object(report["scope"])
    lines = [f"Three-arm comparison: {report['state']}. Split: {scope['split']}."]
    actions: list[str] = []
    for name, title in (
        ("candidate_vs_baseline", "Candidate minus baseline"),
        ("candidate_vs_control", "Candidate minus control"),
    ):
        described, action = _three_arm_comparison(title, _object(comparisons[name]))
        lines.extend(described)
        if action not in actions:
            actions.append(action)
    issues = _object(report["slot_issues"])
    if issues:
        found = ", ".join(f"{name} {count}" for name, count in sorted(issues.items()))
        lines.append(f"Slot counts by reason: {found}.")
    lines.extend(f"Next: {action}" for action in actions)
    return "\n".join([*lines, ADVISORY])


def render_bounds(report: dict[str, object]) -> str:
    counts = _object(report["counts"])
    bounds = _object(report["bounds"])
    return (
        f"Complete pairs: {counts['complete_cases']}/{counts['planned_cases']}. "
        f"Unavailable slots: {counts['unavailable_slots']}.\n"
        f"Missingness identification bounds: {_range(bounds['lower'], bounds['upper'])}.\n"
        f"These endpoints allow each missing outcome to be zero or one. {ADVISORY}"
    )


def render_rare(report: dict[str, object]) -> str:
    if report["schema"] == "rare_violation_upper.v2":
        case_block = _object(report["case_rate"])
        cluster_block = _object(report["cluster_prevalence"])
        return (
            f"Case violation rate: {_percent(case_block['estimate'])}. "
            f"Clusters with a violation: {_percent(cluster_block['estimate'])}.\n"
            f"Cluster-prevalence upper endpoint: {_percent(cluster_block['exact_upper'])}. "
            + ADVISORY
        )
    counts = _object(report["counts"])
    policy = _object(report["policy"])
    reason = "" if report["reason"] is None else f" ({report['reason']})"
    return (
        f"Violation rate: {report['state']}{reason}. Arm: {policy['arm']}.\n"
        f"Observed violations: {counts['observed_violations']}/{counts['observed_opportunities']}. "
        f"Unavailable opportunities: {counts['unavailable_opportunities']}/"
        f"{counts['planned_opportunities']}.\n"
        f"{_percent(policy['confidence'])} one-sided upper limit: "
        f"{_percent(report['exact_upper_complete'])}. "
        "Upper limit counting missing as violations: "
        f"{_percent(report['upper_missing_as_violation'])}.\n"
        f"{ADVISORY}"
    )


def render_selection(report: dict[str, object]) -> str:
    lines = [f"Method selection: {report['state']} (declaration only)"]
    for goal in _rows(report["goals"]):
        lines.append(f"{goal['goal']}: {goal['state']}")
        if goal["goal_refusal"] is not None:
            lines.append(f"  {goal['goal_refusal']}")
        for method in _rows(goal["selected"]):
            lines.append(f"  Selected {method['rule']} ({method['command']})")
        for method in _rows(goal["refused"]):
            codes = ", ".join(cast(list[str], method["codes"]))
            lines.append(f"  Refused {method['rule']}: {codes}")
    actions = ", ".join(cast(list[str], report["next_actions"]))
    return "\n".join([*lines, f"Next: {actions}", ADVISORY])


def _reliability(values: dict[str, object]) -> str:
    return (
        f"Relative reliability: {_number(values['relative'])}. "
        f"Absolute reliability: {_number(values['absolute'])}. "
        f"Decision repeats: {values['decision_repeats']}."
    )


def _stratum_method_values(rule: object, values: dict[str, object]) -> str:
    if rule == STRATUM_RATE_RULE:
        case_block = _object(values["case_rate"])
        cluster_block = _object(values["cluster_prevalence"])
        return (
            f"Case violation rate {_percent(case_block['estimate'])}. "
            f"Clusters with a violation {_percent(cluster_block['estimate'])}."
        )
    else:
        return " ".join(
            f"{row['estimand']}: baseline {_percent(row['baseline'])}, "
            f"candidate {_percent(row['candidate'])}, both wrong {row['both_wrong']}."
            for row in _rows(values["strata"])
        )


def _method_values(method: dict[str, object]) -> str:
    values = _object(method["values"])
    if method["rule"] == CLUSTER_RULE:
        return (
            f"Effect {_percent(values['effect'])} across {values['clusters']} clusters. "
            f"Grouped bootstrap interval {_range(values['interval_low'], values['interval_high'])}."
        )
    if method["rule"] == PAIRED_RULE:
        caveat = (
            f" For Monte Carlo tests, the smallest attainable p describes resolution. "
            f"{MC_RESOLUTION_LIMIT}"
            if values["p_value"] is not None
            else ""
        )
        return (
            f"Effect {_percent(values['effect'])}, bootstrap interval "
            f"{_range(values['interval_low'], values['interval_high'])}, "
            f"p = {_number(values['p_value'])}.{caveat}"
        )
    if method["rule"] == BOUNDS_RULE:
        return f"Missingness bounds {_range(values['lower'], values['upper'])}."
    if method["rule"] == RARE_RULE:
        return (
            f"{values['observed_violations']} observed violations in "
            f"{values['planned_opportunities']} planned opportunities. "
            f"Complete-cohort upper limit: {_percent(values['exact_upper_complete'])}. "
            "Upper limit counting missing as violations: "
            f"{_percent(values['upper_missing_as_violation'])}."
        )
    if method["rule"] in (STRATUM_RATE_RULE, JUDGE_VALIDITY_RULE):
        return _stratum_method_values(method["rule"], values)
    return _reliability(values)


def _render_synthesis(report: dict[str, object]) -> str:
    lines = [f"Synthesis: {report['conclusion']}"]
    for goal in _rows(report["goals"]):
        finding = FINDING_TEXT[cast(str, goal["finding"])]
        criterion = "" if goal["criterion"] is None else f" ({goal['criterion']})"
        lines.append(f"{goal['goal']}: {finding}{criterion}")
    if report["multiverse"] is not None:
        multiverse = _object(report["multiverse"])
        lines.append(
            f"Analysis choices: {len(_rows(multiverse['choices']))}. "
            "Method values use the primary choice."
        )
    for method in _rows(report["methods"]):
        state = method["result_state"] or method["ledger_state"]
        reason = "" if method["result_reason"] is None else f" ({method['result_reason']})"
        lines.append(f"{method['command']}: {state}{reason}")
        if method["rule"] == COST_RULE and method["values"] is not None:
            counts = _object(_object(method["values"])["counts"])
            lines.append(
                f"  Planned runs: {counts['planned_runs']}. "
                f"Unavailable slots: {counts['unavailable_slots']}."
            )
        elif method["values"] is not None:
            lines.append(f"  {_method_values(method)}")
    lines.append("Reasons for the conclusion:")
    lines.extend(f"{code}: {REASON_TEXT[code]}" for code in cast(list[str], report["reasons"]))
    return "\n".join([*lines, ADVISORY])


def render_ledger(report: dict[str, object]) -> str:
    if report["schema"] in (
        LEDGER_SCHEMA, MC_LEDGER_SCHEMA, DESIGN_LEDGER_SCHEMA, COST_LEDGER_SCHEMA,
        CHECKLIST_LEDGER_SCHEMA,
    ):
        lines = ["Statistics ledger (recorded results are source claims)"]
        for entry in _rows(report["entries"]):
            reason = "" if entry["reason"] is None else f" ({entry['reason']})"
            lines.append(f"{entry['command']}: {entry['state']}{reason}")
        return "\n".join([*lines, ADVISORY])
    if report["schema"] == CASE_REPEAT_SCHEMA:
        counts = _object(report["counts"])
        return (
            f"Case-repeat reliability: {report['state']} ({report['design']}). "
            f"Cases: {counts['cases']}. Repeats per case: {counts['repeats']}.\n"
            f"{_reliability(_object(report['reliability']))}\n{ADVISORY}"
        )
    return _render_synthesis(report)
