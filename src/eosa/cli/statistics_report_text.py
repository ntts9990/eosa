"""Fixed sections and disclosure rules for the statistics report formats."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from html import escape
from json import dumps
from typing import cast

from eosa_core.canonical import content_digest

from eosa.cli.statistics_comparison_text import comparison_statements, gate_statement
from eosa.cli.statistics_run_statement_text import choice_statements, render_statements
from eosa.cli.statistics_summary import (
    BOOTSTRAP_LIMIT,
    FINDING_TEXT,
    LIMIT_HEAD,
    RESULT_CELLS,
    blank_statements,
    conclusion_statement,
    cost_criterion,
    decision_interval,
    limit_statement,
    margin_statement,
    outcome_statement,
    outcome_statements,
    pair_cells,
    rate_upper_limits,
    reason_wording,
    reason_words,
    split_arm_text,
    stratum_scope,
    unavailable_reasons,
    violation_definition,
)
from eosa.instrument.evidence.paired_outcomes import PAIRED_INPUT
from eosa.instrument.evidence.statistics_cost import ARMS, ENDPOINTS, amount_text
from eosa.instrument.evidence.statistics_cost import RULE as COST_RULE
from eosa.instrument.evidence.statistics_report_binding import (
    Artifact,
    Document,
    explain_primary_refusals,
    object_at,
    rows_at,
)
from eosa.instrument.evidence.statistics_run_statement import MEMBER
from eosa.instrument.evidence.statistics_selection import (
    CLUSTER_RULE,
    JUDGE_VALIDITY_RULE,
    STRATUM_RATE_RULE,
)
from eosa.instrument.evidence.statistics_stratum import KNOWN_LABELS
from eosa.instrument.evidence.statistics_synthesis import (
    BOUNDS_RULE,
    OUTCOME_COUNTS,
    PAIRED_RULE,
    RARE_RULE,
    RELIABILITY_RULE,
)

SECTIONS = (
    "0 머리표 〔참조〕",
    "1 결론 〔결론〕",
    "2 질문과 설계 〔참조〕",
    "3 흐름도 〔참조〕",
    "4 주 결과 〔참조〕",
    "5 항목별 전이 〔참조〕",
    "6 비용·시간·사람 개입 〔참조〕",
    "7 실행 건강 〔참조〕",
    "8 거부·측정 안 된 것 〔설명〕",
    "9 말할 수 있는 것·없는 것 〔설명〕",
    "10 도구가 한 일 〔설명〕",
    "11 다음 행동 〔작업 방법〕",
    "12 셈법·근거·용어·점검표 〔참조〕",
)
NOT_MEASURED = "Not measured."
NO_REFUSAL = "No refusal and no missing method result is recorded."
PAIR_METHODS = (PAIRED_RULE, CLUSTER_RULE)
UNCALIBRATED_INTERVAL = "interval_coverage_not_established_for_design"
START_CLOCK = "start_to_endpoint"
GOAL_WORDING = {
    "compare_versions": (
        "The candidate is worse than the registered paired difference threshold.",
        "The paired decision interval stays at or above the registered harm baseline.",
    ),
    "cost_time": (
        "An elapsed time or human touch interval is above its registered limit.",
        "The elapsed time and human touch intervals are at or below their registered limits.",
    ),
}
DECIDED = ("harm_established", "limit_exceeded", "no_harm_found", "limit_not_exceeded")
STANDALONE_CELLS = ("zero_to_one", "one_to_zero", "zero_to_zero", "one_to_one")
REFUSAL_TEXT = {
    "INSUFFICIENT_PAIRS": "Too few complete pairs",
    "INSUFFICIENT_RUNS": "Too few repetitions",
    "INSUFFICIENT_CASES": "Too few planned cases",
    "NOT_INDEPENDENT_UNITS": "Independent units are required",
    "UNIT_OF_ANALYSIS_MISMATCH": "The analysis unit does not meet the method requirement",
    "DESIGN_MISMATCH": "The comparison design does not meet the method requirement",
    "MEASUREMENT_TYPE_MISMATCH": "The measurement type does not meet the method requirement",
    "NO_PLANNED_INVENTORY": "The planned case inventory was not declared",
    "NO_REGISTERED_METHOD": "This goal has no registered method",
    "NOT_CLUSTERED_DESIGN": "The method requires a clustered design",
    "STRATUM_METHOD_REQUIRED": "Use the method that accounts for the declared strata",
    "NO_CLUSTER_OR_STRATUM": "The method requires clustering or a declared stratum",
    "DEPENDENCE_UNKNOWN": "The dependence structure was not declared",
    "NO_DECLARED_STRATA": "The method requires known-good and known-bad strata",
}


def _number(value: object) -> str:
    return "not measured" if type(value) not in (int, float) else str(value)


def _amount(value: object) -> str:
    return "not measured" if type(value) not in (int, float) else amount_text(cast(float, value))


def _rate(value: object) -> str:
    return "not measured" if type(value) not in (int, float) else f"{value:.6%}"


def _tokens(value: object, wording: Mapping[str, str]) -> str:
    return ". ".join(f"{wording[code]} ({code})" for code in cast(list[str], value))


def _cost_wording(policy: Document) -> tuple[str, str]:
    """Name the one registered cap. The general text covers a policy with both caps."""
    caps = object_at(policy.get("cost_time") or {})
    names = {"max_median_elapsed_ms": "elapsed time", "max_human_touches": "human touch"}
    registered = [name for key, name in names.items() if caps.get(key) is not None]
    if len(registered) != 1:
        return GOAL_WORDING["cost_time"]
    subject = f"The {registered[0]} interval"
    return (
        f"{subject} is above its registered limit.",
        f"{subject} is at or below its registered limit.",
    )


def _finding(goal: Document, policy: Document, *, choices: bool) -> str:
    """Say the finding of a goal. `choices` is true for a row that combines analysis choices."""
    code = cast(str, goal["finding"])
    name = cast(str, goal["goal"])
    criterion = cast(str | None, goal["criterion"])
    table = _cost_wording(policy) if criterion == "cost_time" else GOAL_WORDING.get(name)
    counts = limit_statement(goal, choices=choices)
    statement = counts or FINDING_TEXT[code].capitalize() + "."
    stated = "comparison" in goal
    if table is not None and code in DECIDED and not stated:
        statement = table[DECIDED.index(code) // 2]
        if code in LIMIT_HEAD:
            statement = f"{LIMIT_HEAD[code]} {statement}"
    if (margin := margin_statement(goal, policy.get("harm_margin"))) is not None:
        statement = f"{statement} {margin}"
    reasons = _tokens(goal["codes"], reason_wording(choices=choices, outcomes=stated))
    return f"{name}: {statement} ({code})" + (f" {reasons}." if reasons else "")


def _paired(values: Document) -> str:
    return (
        f"Candidate minus baseline: {_rate(values['effect'])}. "
        f"Interval: [{_rate(values['interval_low'])}, {_rate(values['interval_high'])}]. "
        f"Nominal level: {_rate(values['interval_level'])}."
    )


def _decisions(view: Document, margin: object) -> list[str]:
    """List the intervals that decided the goals of one synthesis or choice."""
    return [
        line
        for goal in rows_at(view["goals"])
        if (line := decision_interval(goal, margin)) is not None
    ]


def _analysis(
    synthesis: Document, ledger: Document, ledgers: Sequence[Artifact], labels: Mapping[str, str]
) -> list[str]:
    policy = object_at(synthesis["policy"] or {})
    margin = policy.get("harm_margin")
    out = (
        [
            f"Paired harm baseline: {_rate(-cast(float, margin))}. "
            "Interval and baseline use candidate minus baseline."
        ]
        if margin is not None and PAIRED_INPUT not in synthesis
        else []
    )
    out.extend(_decisions(synthesis, margin))
    out.extend(cost_criterion(synthesis))
    if policy.get("max_violations") is not None:
        out.append(f"Allowed violation count: {_number(policy['max_violations'])}.")
    for method in rows_at(synthesis["methods"]):
        out.extend(_method(method, ledger, labels))
    multiverse = synthesis["multiverse"]
    if multiverse is not None:
        for index, choice in enumerate(rows_at(object_at(multiverse)["choices"]), 1):
            out.extend(
                f"Analysis choice {index}. {_finding(goal, policy, choices=False)}"
                for goal in rows_at(choice["goals"])
            )
            out.extend(f"Analysis choice {index}. {line}" for line in _decisions(choice, margin))
            for method in rows_at(choice["methods"]):
                out.extend(
                    f"Analysis choice {index}. {line}"
                    for line in _method(method, ledgers[index - 1].document, labels)
                )
    if synthesis["multiplicity"] is not None:
        out.append(
            "The Holm-adjusted p-values are only in `multiplicity` in the synthesis file. "
            "No finding uses them."
        )
    return out


def _method(method: Document, ledger: Document, labels: Mapping[str, str]) -> list[str]:
    rule = method["rule"]
    values = method["values"]
    if values is None:
        return [f"{rule}: {NOT_MEASURED}"]
    facts = object_at(values)
    if rule in PAIR_METHODS:
        source = object_at(_method_result(ledger, rule).get("result", {}))
        counts = object_at(source.get("counts", {}))
        measured = facts.get("interval_low") is not None and facts.get("interval_high") is not None
        population = (
            f"{_number(counts.get('complete_cases'))}/"
            f"{_number(counts.get('planned_cases'))} planned cases"
        )
        caveat = f"Interval coverage is not established ({UNCALIBRATED_INTERVAL})."
        uncalibrated = measured and UNCALIBRATED_INTERVAL in _limitations(source)
        described = measured and rule == PAIRED_RULE
        return [
            f"{rule}: "
            + (_paired(facts) if measured else NOT_MEASURED)
            + (f" {BOOTSTRAP_LIMIT} This interval decides no finding." if described else ""),
            *([caveat] if uncalibrated else []),
            f"Complete-case paired analysis: {population}."
            if measured
            else f"Observed complete pairs: {population}. Effect analysis: {NOT_MEASURED}",
        ]
    if rule == BOUNDS_RULE:
        return [
            f"Missingness identification bounds: [{_rate(facts['lower'])}, "
            f"{_rate(facts['upper'])}]."
        ]
    if rule in (RARE_RULE, STRATUM_RATE_RULE):
        return _violation(facts, _method_result(ledger, rule), labels)
    return _judge(rule, facts, _method_result(ledger, rule))


def _method_result(ledger: Document, rule: object) -> Document:
    for row in rows_at(ledger["entries"]):
        if row["rule"] == rule and row["result"] is not None:
            return object_at(row["result"])
    return {}


def _limitations(result: Document) -> list[str]:
    return cast(list[str], result.get("limitations", []))


def _judge(rule: object, values: Document, result: Document) -> list[str]:
    """Project the measurements of the judge. Section 6 projects a cost and time result."""
    if rule == RELIABILITY_RULE:
        negative = ", ".join(cast(list[str], values["negative_components"])) or "none"
        return [
            f"{rule}: relative reliability {_number(values['relative'])}, absolute reliability "
            f"{_number(values['absolute'])} for {_number(values['decision_repeats'])} decision "
            f"repeats. Measured on {_number(values['cases'])} cases with "
            f"{_number(values['repeats'])} repeats per case.",
            f"Variance components: case {_number(values['case_variance'])}, "
            f"repeat {_number(values['repeat_variance'])}, "
            f"residual {_number(values['residual_variance'])}. "
            f"Negative components: {negative}.",
        ]
    if rule == COST_RULE:
        return [f"{rule}: section 6 gives the recorded medians of each arm."]
    if rule != JUDGE_VALIDITY_RULE:
        return []
    out: list[str] = []
    for row in rows_at(result["strata"]):
        arms = object_at(row["arms"])
        for arm in ARMS:
            block = object_at(arms[arm])
            counts = object_at(block["counts"])
            out.append(
                f"{row['stratum']} {row['estimand']}, {arm}: {_number(counts['correct'])} correct, "
                f"{_number(counts['incorrect'])} incorrect, {_number(counts['unavailable'])} "
                f"unavailable of {_number(counts['planned'])} planned cases. "
                f"Estimate: {_rate(block['estimate'])}."
            )
        out.append(
            f"{row['stratum']} cases where both arms were wrong: {_number(row['both_wrong'])}."
        )
    return out


def _violation(values: Document, result: Document, labels: Mapping[str, str]) -> list[str]:
    counts = object_at(result.get("counts", {}))
    name = cast(str | None, values.get("stratum"))
    scope: list[str] = []
    if name in KNOWN_LABELS:
        scope = [stratum_scope(name)]
    elif name is not None:
        # Another name is operator text, so shared output identifies it by digest.
        digest = content_digest(name)
        label = f" ({labels[digest]})" if digest in labels else ""
        scope = [stratum_scope(f"{digest}{label}")]
    if "upper_blanks_as_violations" in object_at(values.get("case_rate", values)):
        out = [
            *scope,
            f"{violation_definition(values)} Planned cases: "
            f"{_number(values['planned_opportunities'])}.",
            *(
                f"{arm.capitalize()}: "
                f"{split_arm_text(object_at(values[arm]), values['violation_value'])}."
                for arm in ("candidate", "baseline")
            ),
        ]
        return [*out, rate_upper_limits(values, _rate)]
    out = [
        *scope,
        f"{violation_definition(values)} "
        f"Observed violations: {_number(values.get('observed_violations'))}/"
        f"{_number(counts.get('observed_opportunities'))} observed opportunities. "
        f"Worst-case count: {_number(values.get('worst_case_violations'))}/"
        f"{_number(values.get('planned_opportunities'))} planned opportunities."
    ]
    if "case_rate" in values:
        cases = object_at(values["case_rate"])
        clusters = object_at(values["cluster_prevalence"])
        out.append(
            f"Case violation rate: {_rate(cases['estimate'])}. "
            f"Any-violation cluster prevalence: {_rate(clusters['estimate'])}."
        )
        out.append(rate_upper_limits(values, _rate))
    else:
        out.append(
            f"One-sided violation rate upper endpoint: {_rate(values['exact_upper_complete'])}. "
            f"Upper endpoint with missing as violations: "
            f"{_rate(values['upper_missing_as_violation'])}."
        )
    return out


def _primary_transitions(ledger: Document, pair: Artifact | None) -> list[str]:
    result = object_at(_method_result(ledger, PAIRED_RULE).get("result", {}))
    measured = result.get("state", "measured") == "measured"
    reasons = unavailable_reasons(result.get("unavailable_by_reason", []))
    if pair is not None:
        accounting = object_at(pair.document["accounting"])
        values = object_at(accounting["primary_transitions"])
        # The standalone file has no state. An incomplete pair or a paired result of the
        # ledger that was not measured hides the counts of pairs without a change.
        whole = measured and values["incomplete_pair_count"] == 0
        return [
            f"Standalone primary transitions among {_number(values['complete_pair_count'])} "
            f"complete pairs. {pair_cells(values, STANDALONE_CELLS, measured=whole)}",
            *filter(None, [reasons]),
        ]
    if not result:
        return []
    cells = pair_cells(object_at(result["transitions"]), RESULT_CELLS, measured=measured)
    return [f"Primary complete-pair transitions. {cells}", *filter(None, [reasons])]


def _pair_not_given(synthesis: Document, pair: Artifact | None) -> list[str]:
    """Disclose a pair file that the synthesis commits to and the caller left out."""
    if pair is not None or "report_binding" not in synthesis:
        return []
    if object_at(synthesis["report_binding"])["pair_binary"] is None:
        return []
    return [
        "The standalone paired accounting file bound to this synthesis was not given. "
        "Its values are not shown here."
    ]


def _primary_slots(ledger: Document) -> list[str]:
    """Show the slot counts that the recorded results store for the primary result."""
    stored: dict[str, object] = {}
    for rule in (*PAIR_METHODS, BOUNDS_RULE, COST_RULE):
        result = _method_result(ledger, rule)
        stored = {**object_at(object_at(result.get("result", result)).get("counts", {})), **stored}
    wording = {
        "planned_slots": "Primary-result slots in the paired analysis",
        "additional_repeat_slots_excluded": (
            "Additional repeat slots excluded from the primary result"
        ),
    }
    return [f"{text}: {_number(stored[key])}." for key, text in wording.items() if key in stored]


def _flows(
    declaration: Document, ledger: Document, pair: Artifact | None
) -> tuple[list[str], list[str]]:
    counts = object_at(declaration.get("counts", {}))
    structure = object_at(declaration["structure"])
    measurement = object_at(declaration["measurement"])
    population = (
        "pairs"
        if structure["pairing"] == "paired_by_case" and measurement["kind"] == "binary"
        else "cases"
    )
    flow = [
        f"Declared planned cases: {_number(counts.get('planned_cases'))}. "
        f"Declared complete {population}: {_number(counts.get('complete_cases'))}. "
        f"Declared unavailable slots: {_number(counts.get('unavailable_slots'))}.",
        *([outcome_statement(object_at(ledger[OUTCOME_COUNTS]))]
          if OUTCOME_COUNTS in ledger else []),
        *_primary_slots(ledger),
        f"Execution attempts and retries: {NOT_MEASURED}",
    ]
    health: list[str] = []
    if pair is not None:
        accounting = object_at(pair.document["accounting"])
        primary = object_at(accounting["primary_repeat_zero"])
        flow.append(
            f"Planned slots (all repeats): {_number(accounting['planned_slot_count'])}. "
            f"Reported slots (all repeats): {_number(accounting['slot_record_count'])}. "
            f"Unreported planned primary slots: {_number(primary['unreported_planned'])}."
        )
        whole = object_at(accounting["primary_transitions"])["complete_pair_count"]
        blank = sum(
            sign * cast(int, primary[key])
            for key, sign in (("planned", 1), ("observed_one", -1), ("observed_zero", -1))
        )
        recorded = object_at(ledger.get(OUTCOME_COUNTS, {})).get("counted")
        declared = (counts.get("complete_cases"), counts.get("unavailable_slots"))
        if recorded is None and (whole, blank) != declared:
            flow.append(
                f"Counted by the standalone paired accounting: {_number(whole)} complete pairs "
                f"and {_number(blank)} unavailable primary slots."
            )
        missing = object_at(primary["missing_by_reason"])
        health.append(
            "Reported missing primary slots: "
            + ", ".join(f"{reason} {_number(missing[reason])}" for reason in sorted(missing))
            + "."
        )
    return flow, health


def _cost(ledger: Document, labels: Mapping[str, str]) -> list[str]:
    result = _method_result(ledger, COST_RULE)
    if not result:
        return []
    out: list[str] = []
    origin = "start"
    design = object_at(result["design"])
    scope, currency = design["clock_scope"], design["currency"]
    if scope != START_CLOCK:
        # The scope name is operator text, so shared output identifies it by digest.
        origin = "recorded clock"
        out.append(_identity("Recorded clock scope", content_digest(scope), labels))
    arms = object_at(result["arms"])
    for arm in ARMS:
        if arm not in arms:
            continue
        block = object_at(arms[arm])
        endpoints = object_at(block["endpoints"])
        for endpoint in ENDPOINTS:
            report = object_at(endpoints[endpoint])
            time = object_at(report["reached_elapsed_ms"])
            out.append(
                f"{arm} {origin} to {endpoint}: reached-only median "
                f"{_number(time['median'])} ms for {_number(time['recorded'])}/"
                f"{_number(block['planned_runs'])} planned runs."
            )
        units = {
            "run_elapsed_ms": "run time in ms",
            "tokens_total": "total tokens",
            "cost_amount": "cost (no declared currency)"
            if currency is None
            else f"cost in {currency}",
            "human_touches": "human touches",
        }
        for key, unit in units.items():
            observed = object_at(block[key])
            shown = (_amount if key == "cost_amount" else _number)(observed["median"])
            out.append(
                f"{arm} median {unit}: {shown} for "
                f"{_number(observed['recorded'])}/{_number(block['planned_runs'])} planned runs."
            )
        out.append(f"{arm} respondent identity: {NOT_MEASURED}")
    return out


def _refusals(synthesis: Document, ledger: Document) -> list[str]:
    lines: list[str] = []
    rows = (
        rows_at(synthesis["refusal_details"])
        if "refusal_details" in synthesis
        else explain_primary_refusals(ledger)
    )
    for row in rows:
        name = f"{row['goal']} / {row['rule']}" if row["rule"] is not None else str(row["goal"])
        for condition in rows_at(row["conditions"]):
            code = cast(str, condition["code"])
            lines.append(
                f"{name}: {REFUSAL_TEXT[code]} ({code}). "
                f"Current: {dumps(condition['current'], sort_keys=True)}. "
                f"Required: {dumps(condition['required'], sort_keys=True)}. "
                f"Next action: {condition['next_action']}."
            )
        other_goals = ", ".join(
            f"{other['goal']} ({other['state']})" for other in rows_at(row["other_goals"])
        )
        if other_goals:
            lines.append(f"Other goals in the same declaration: {other_goals}.")
    for method in rows_at(synthesis["methods"]):
        descriptive = method["result_state"] == "descriptive_only"
        if method["values"] is None or method["result_state"] == "not_measured" or descriptive:
            reasons = method.get("result_reasons")
            reason = method["result_reason"]
            head = "Reasons" if reasons else "Reason"
            state = "The result only describes the runs (descriptive_only)."
            lines.append(
                f"{method['rule']}: {state if descriptive else NOT_MEASURED}"
                + (f" {head}: {reason_words(reason, reasons)}." if reason is not None else "")
            )
    return lines or [NO_REFUSAL]


def _choice_refusals(
    synthesis: Document, ledger: Document, ledgers: Sequence[Artifact]
) -> list[str]:
    """List the refusals of the one ledger, or of each analysis choice with its number."""
    if synthesis["multiverse"] is None:
        return _refusals(synthesis, ledger)
    choices = rows_at(object_at(synthesis["multiverse"])["choices"])
    return [
        f"Analysis choice {index}. {line}"
        for index, (choice, item) in enumerate(zip(choices, ledgers, strict=True), 1)
        for line in _refusals(choice, item.document)
    ]


def _identity(name: str, value: object, labels: Mapping[str, str]) -> str:
    if value is None:
        return f"{name}: {NOT_MEASURED}"
    label = labels.get(cast(str, value))
    return f"{name}: {value}" + (f" ({label})" if label is not None else "")


def _evidence(
    ledgers: Sequence[Artifact], pair: Artifact | None, labels: Mapping[str, str]
) -> list[str]:
    lines = [
        "Paired effect uses the stored complete-case estimate. Missingness bounds use the "
        "planned population. Observed violation rates use observed opportunities."
    ]
    for index, item in enumerate(ledgers, 1):
        ledger = item.document
        declaration = object_at(ledger["declaration"])
        lines.extend(
            [
                _identity(f"Ledger {index}", item.identity, labels),
                _identity("Declaration file", declaration["identity"], labels),
                _identity("Measurement input", ledger["input_identity"], labels),
            ]
        )
        if MEMBER in ledger:
            stated = object_at(ledger[MEMBER])["file_sha256"]
            lines.append(_identity("Run statement file", stated, labels))
        for entry in rows_at(ledger["entries"]):
            if entry["state"] == "recorded":
                lines.extend(
                    [
                        _identity(
                            f"{entry['rule']} result file", entry["result_file_sha256"], labels
                        ),
                        _identity("Canonical result digest", entry["result_digest"], labels),
                    ]
                )
    if pair is not None:
        lines.extend(
            [
                _identity("Standalone paired accounting file", pair.identity, labels),
                _identity("Standalone paired input digest", pair.document["input_digest"], labels),
            ]
        )
    return lines


def _method_limits(ledgers: Sequence[Artifact]) -> list[str]:
    """List the limitations that each recorded method result states about itself."""
    lines: dict[str, None] = {}
    for item in ledgers:
        for entry in rows_at(item.document["entries"]):
            if entry["result"] is not None:
                result = object_at(entry["result"])
                stated = [*_limitations(result), *_limitations(object_at(result.get("result", {})))]
                lines[f"{entry['rule']}: " + ", ".join(dict.fromkeys(stated))] = None
    return list(lines)


def _limits(
    synthesis: Document, selection: Document, ledger: Document, pair: Artifact | None,
    *, pinned: bool,
) -> list[str]:
    lines = [
        "Digests check file identity and consistency. Source claims and execution provenance "
        "remain unverified.",
        "The synthesis file has the trusted digest that was given."
        if pinned
        else "No trusted digest of the synthesis file was given. Without it, eosa also accepts a "
        "synthesis that somebody changed, if its digest was calculated again.",
        "Synthesis: " + ", ".join(cast(list[str], synthesis["limitations"])),
        "Selection: " + ", ".join(cast(list[str], selection["limitations"])),
        "Ledger: " + ", ".join(cast(list[str], ledger["limitations"])),
    ]
    if pair is not None:
        lines.append(
            "Standalone paired accounting is a separate source with a matching "
            "declared primary population."
        )
        lines.append(
            "Standalone paired accounting: "
            + ", ".join(cast(list[str], pair.document["limitations"]))
        )
    return lines


def _section_lines(  # noqa: PLR0913 - independent admitted projection inputs
    synthesis: Artifact,
    selection: Artifact,
    ledgers: Sequence[Artifact],
    primary: int,
    pair: Artifact | None,
    labels: Mapping[str, str],
    *,
    local: bool,
    pinned: bool,
) -> list[list[str]]:
    result = synthesis.document
    absent = _pair_not_given(result, pair)
    main = ledgers[primary].document
    table = object_at(result["decision_table"])
    declaration = object_at(object_at(main["declaration"])["document"])
    counts = object_at(declaration["counts"])
    flow, health = _flows(declaration, main, pair)
    chosen = (
        []
        if result["multiverse"] is None
        else [
            f"Values without a choice number are from analysis choice {primary + 1}, "
            "the primary choice."
        ]
    )
    return [
        [
            _identity("Synthesis file", synthesis.identity, labels),
            _identity("Decision table " + cast(str, table["id"]), table["digest"], labels),
        ],
        [
            f"Recorded conclusion: {conclusion_statement(result)}",
            *gate_statement(result),
            *comparison_statements(result, numbered=True),
            *blank_statements(result, numbered=True),
            *outcome_statements(result, numbered=True),
            # The line of a choice has its number, as in section 4.
            *render_statements(
                choice_statements(result, "Operator statement. ", numbered=True), show_texts=local
            ),
            *(
                _finding(
                    goal, object_at(result["policy"] or {}),
                    choices=result["multiverse"] is not None,
                )
                for goal in rows_at(result["goals"])
            ),
            "No finding of eosa says that the candidate is better.",
        ],
        [
            *chosen,
            "Declared goals: " + ", ".join(cast(list[str], declaration["goals"])) + ".",
            "Declared repetitions: "
            + _number(counts.get("runs", counts.get("repeats")))
            + ".",
            _identity("Selection file", selection.identity, labels),
        ],
        [*chosen, *flow, *absent],
        [
            *chosen,
            *_analysis(result, main, ledgers, labels),
            *_primary_transitions(main, pair),
            *absent,
        ],
        [],
        _cost(main, labels),
        [*chosen, *health, *absent],
        _choice_refusals(result, main, ledgers),
        [
            *_limits(result, selection.document, main, pair, pinned=pinned),
            *_method_limits(ledgers),
        ],
        ["eosa displays the stored selection and synthesis."],
        [
            f"human_review: {result['human_review']}.",
            f"merge_authorized: {str(result['merge_authorized']).lower()}.",
            f"execution_authorized: {str(result['execution_authorized']).lower()}.",
            "Selection actions (global): "
            + ", ".join(cast(list[str], selection.document["next_actions"]))
            + ".",
        ],
        _evidence(ledgers, pair, labels),
    ]


def _markdown_text(value: str) -> str:
    # HTML entities prevent CommonMark from interpreting punctuation in text.
    special = "\\&<>*_~|[]!@" + chr(96)
    escaped = "".join(
        f"&#{ord(c)};"
        if c in special
        and not (
            c == "_"
            and 0 < index < len(value) - 1
            and value[index - 1].isalnum()
            and value[index + 1].isalnum()
        )
        else c
        for index, c in enumerate(value)
    )
    # Suppress bare autolinks in Markdown implementations that support them.
    return escaped.replace("://", "&#58;//").replace("www.", "www&#46;")


def render(  # noqa: PLR0913 - independent admitted projection inputs
    synthesis: Artifact,
    selection: Artifact,
    ledgers: Sequence[Artifact],
    primary: int,
    pair: Artifact | None,
    labels: Mapping[str, str],
    *,
    html: bool,
    local: bool,
    pinned: bool,
) -> str:
    entries_by_section = _section_lines(
        synthesis, selection, ledgers, primary, pair, labels, local=local, pinned=pinned
    )
    sections = zip(SECTIONS, entries_by_section, strict=True)
    if html:
        lines = [
            "<!doctype html>",
            '<html lang="ko"><head><meta charset="utf-8">',
            "<title>통계 근거 보고서</title></head><body><h1>통계 근거 보고서</h1>",
        ]
        for heading, entries in sections:
            lines += [
                f"<section><h2>{escape(heading)}</h2>",
                *(f"<p>{escape(entry)}</p>" for entry in entries or [NOT_MEASURED]),
                "</section>",
            ]
        return "\n".join([*lines, "</body></html>"])
    lines = ["# 통계 근거 보고서"]
    for heading, entries in sections:
        lines += [
            "",
            f"## {heading}",
            "",
            *(f"- {_markdown_text(entry)}" for entry in entries or [NOT_MEASURED]),
        ]
    return "\n".join(lines)
