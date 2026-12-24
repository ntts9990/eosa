"""Human projections of validated statistics results."""

from __future__ import annotations

import argparse
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from typing import Final, cast

from eosa.cli.statistics_comparison_text import (
    comparison_statements,
    external_statement,
    gate_statement,
    points,
)
from eosa.cli.statistics_run_statement_text import ledger_statement, synthesis_statements
from eosa.instrument.evidence.case_repeat_reliability import (
    RESULT_SCHEMA as CASE_REPEAT_SCHEMA,
)
from eosa.instrument.evidence.common_paired import (
    MAX_WORK,
    MIN_REPLICATES,
    POLICY_SCHEMA,
    monte_carlo_resolution,
)
from eosa.instrument.evidence.paired_outcomes import GROUPED_REPORT, PAIRED_INPUT
from eosa.instrument.evidence.statistics_blanks import (
    ARMS,
    COUNT_AS_FAILURES,
    is_split,
    reason_counts,
    split_arm,
)
from eosa.instrument.evidence.statistics_cluster_paired import (
    POLICY_SCHEMA as CLUSTER_POLICY_SCHEMA,
)
from eosa.instrument.evidence.statistics_cluster_paired import (
    REASONS_REPORT_SCHEMA as CLUSTER_REASONS_REPORT_SCHEMA,
)
from eosa.instrument.evidence.statistics_cost import RULE as COST_RULE
from eosa.instrument.evidence.statistics_external_paired import (
    LEDGER_SCHEMA as EXTERNAL_LEDGER_SCHEMA,
)
from eosa.instrument.evidence.statistics_external_paired import (
    REPORT_SCHEMA as EXTERNAL_REPORT_SCHEMA,
)
from eosa.instrument.evidence.statistics_selection import (
    CLUSTER_REPORT_SCHEMA,
    CLUSTER_RULE,
    JUDGE_VALIDITY_RULE,
    MAX_COUNT,
    STRATUM_RATE_RULE,
)
from eosa.instrument.evidence.statistics_synthesis import (
    BOUNDS_RULE,
    CHECKLIST_LEDGER_SCHEMA,
    COST_LEDGER_SCHEMA,
    DECISION_ARM,
    DESIGN_LEDGER_SCHEMA,
    EXTENDED_LEDGER_SCHEMAS,
    FAILED_FINDINGS,
    LEDGER_SCHEMA,
    MC_LEDGER_SCHEMA,
    MET_FINDINGS,
    OUTCOME_COUNTS,
    PAIRED_RULE,
    RARE_RULE,
    REJECTING_CODES,
    STATED_LEDGER_SCHEMA,
    has_criterion_without_goal,
    result_reasons,
)

REASON_TEXT: Final = {
    "HARM_PAIRED_DIFFERENCE_BELOW_MARGIN": (
        "The paired decision interval falls below the allowed difference."
    ),
    "HARM_WITH_BLANKS_BELOW_MARGIN": "With the blanks counted, the margin is exceeded.",
    "MISSING_OUTCOME_REFUSED": (
        "The policy refuses a missing outcome, and at least one outcome is missing."
    ),
    "VIOLATIONS_ABOVE_LIMIT": (
        "The observed violations of the candidate are above the limit that was registered."
    ),
    "VIOLATIONS_AND_BLANKS_ABOVE_LIMIT": (
        "The observed failures and the blanks of the candidate are together above the limit that "
        "was registered. The policy counts blanks as failures."
    ),
    "COST_TIME_ABOVE_LIMIT": (
        "The interval of a cost or time median is above the limit that was registered."
    ),
    "NO_METHOD_SELECTED": "The declaration did not qualify for a registered method.",
    "PRECONDITION_FAILED": "A method precondition failed or remained unasserted.",
    "VIOLATION_ARM_NOT_CANDIDATE": (
        "The recorded violation counts describe an arm other than the candidate."
    ),
    "COST_ARM_NOT_CANDIDATE": (
        "The registered cost/time criterion names an arm other than the candidate."
    ),
    "GROUP_OUTCOMES_NOT_RECORDED": (
        "The grouped result does not record the change of each group that a decision needs."
    ),
    "METHOD_NOT_MEASURED": "The criterion needs a result that was unavailable.",
    "INSUFFICIENT_INDEPENDENT_UNITS": (
        "With this many independent units, at least one of the two findings is out of reach. "
        "The evidence does not decide if the candidate is worse by more than the registered margin."
    ),
    "INTERVAL_LEVEL_BELOW_DECISION_LEVEL": (
        "A recorded interval has a level below the fixed decision level. "
        "Register an input confidence of 0.95 for one cost/time limit, "
        "or 0.975 if the policy has two limits."
    ),
    "INTERVAL_CROSSES_MARGIN": "The decision interval does not resolve the harm threshold.",
    "STOPPED_BASELINE_CAN_HIDE_HARM": (
        "The margin is exceeded only if the cases on which the old version stopped count as "
        "passed for it. So the stops can hide harm."
    ),
    "MARGIN_NOT_MET": (
        "The outcomes do not show that the candidate is worse by more than the registered "
        "margin, and they do not show that it is not."
    ),
    "INTERVAL_CROSSES_LIMIT": (
        "The interval of a cost or time median contains the registered limit."
    ),
    "LIMIT_CANNOT_BE_EXCEEDED": (
        "The registered limit is equal to or above the number of planned cases, so no result "
        "can exceed it. Register a limit below the number of planned cases before the next test."
    ),
    "MISSINGNESS_CAN_FLIP": "The available outcomes leave room for a different finding.",
    "BLANKS_WOULD_EXCEED_LIMIT": (
        "With the blanks counted as failures, the candidate is above the registered limit."
    ),
    "MULTIVERSE_UNSTABLE": "At least one goal finding differs across the analysis choices.",
    "NO_CRITERION_REGISTERED": "A goal has no registered criterion.",
    "CRITERION_WITHOUT_GOAL": (
        "The policy registers a criterion for a goal that the declaration does not have."
    ),
    "HUMAN_DECISION_REQUIRED": "A person must make the decision.",
}
# With several analysis choices, a goal has the codes of all of them next to the counts of one.
CHOICES_REASON_TEXT: Final = REASON_TEXT | {
    "LIMIT_CANNOT_BE_EXCEEDED": (
        "In at least one analysis choice, the registered limit is equal to or above the number "
        "of planned cases, so no result can exceed it. Register a limit below the number of "
        "planned cases before the next test."
    ),
    "BLANKS_WOULD_EXCEED_LIMIT": (
        "In at least one analysis choice, the candidate is above the registered limit with the "
        "blanks counted as failures."
    ),
}
FINDING_TEXT: Final = {
    "harm_established": "harm found under the registered criterion",
    "harm_with_blanks": "the margin is exceeded with the blanks counted",
    "no_harm_found": "no harm found under the registered criterion",
    "limit_exceeded": "above the limit",
    "limit_not_exceeded": "not above the limit",
    "undetermined": "evidence leaves the finding undetermined",
    "no_criterion": "no criterion registered",
    "no_method_selected": "no method selected",
}
EXTERNAL_LIMIT: Final = (
    "This report only describes the difference. It is not a result of the comparison: "
    "no number here says better, unchanged or worse."
)
EXTERNAL_NEXT_STEP: Final = {
    "insufficient_cases": "Keep the comparison unmeasured. Declare at least two cases before a "
    "new external run.",
    "primary_unavailable": "Keep the comparison unmeasured. A new external run needs a graded "
    "result for every planned slot of repeat zero.",
}
# The first line separates a review with met criteria from a review with weak evidence.
EVIDENCE_TEXT: Final = {
    "criteria_met": "Every registered criterion is met. A person makes the decision now.",
    "criteria_not_met": "At least one registered criterion is not met.",
    "evidence_insufficient": "The evidence does not decide at least one registered criterion.",
    "no_criterion_registered": "No goal has a registered criterion, so eosa makes no finding.",
}
LIMIT_HEAD: Final = {
    "limit_exceeded": "Limit exceeded.",
    "limit_not_exceeded": "Limit not exceeded.",
}
PRIMARY_NOTE: Final = " These counts are of the primary choice."
LIMIT_NOTE = (
    "This is a limit on the count, not evidence about the rate. "
    "eosa does not test the difference of the two counts."
)
# statistics-paired needs this much work for each case, so it stops above this many cases.
MAX_PAIRED_CASES: Final = MAX_WORK // (2 * MIN_REPLICATES)
ADVISORY = "Human review required. This report grants no approval."
BOOTSTRAP_LIMIT = "Coverage at this level is not established for small samples."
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


# The interval of a comparison result decides nothing in a synthesis of version 7.
_OUTCOME_REASON_TEXT: Final = {
    "HARM_PAIRED_DIFFERENCE_BELOW_MARGIN": (
        "The candidate is worse by more than the registered margin."
    ),
}


def reason_wording(*, choices: bool, outcomes: bool) -> dict[str, str]:
    """Give the words of each code. `outcomes` is true if the recorded outcomes decided."""
    words = CHOICES_REASON_TEXT if choices else REASON_TEXT
    return words | _OUTCOME_REASON_TEXT if outcomes else words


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


def _render_external(report: dict[str, object]) -> str:
    source = _object(report["source"])
    conditions = _object(report["conditions"])
    grading = _object(report["grading"])
    counts = _object(_object(report["result"])["counts"])
    slots = _rows(report["slot_history"])
    states = Counter(slot["terminal_state"] for slot in slots)
    # The slots are in the order case, arm, repeat. Only repeat zero enters the statistic.
    primary = slots[::len(slots) // cast(int, counts["planned_slots"])]
    used = {
        arm: sum(slot["result_status"] == "observed" for slot in primary[index::len(ARMS)])
        for index, arm in enumerate(ARMS)
    }
    reserved = sum(slot["reserved"] is True for slot in slots)
    reservations = sum(cast(int, slot["reservation_count"]) for slot in slots)
    outcome = (
        "Declared verifier: Goppi exact-match."
        if source["declared_outcome_origin"] == "goppi_verifier_recomputed"
        else "Declared verifier: operator-supplied JSON."
    )
    return "\n".join([
        "Graded cases that the comparison can use: "
        + ", ".join(f"{arm} {used[arm]}/{counts['planned_cases']}" for arm in ARMS) + ".",
        f"Unsupported trajectory units: {source['unsupported_units']}/{source['row_count']}.",
        f"Execution unobserved by Goppi. {outcome}",
        f"Transcription: {grading['transcription_scope']}. "
        f"Transcribed judgment slots: {grading['transcribed_slots']}/{grading['planned_slots']}. "
        f"Recomputed: {grading['recomputed_slots']}. "
        f"Unevaluated: {grading['not_evaluated_slots']}.",
        f"Recorded reservations: {reservations} across {reserved} slots. "
        f"Declared infrastructure retry limit per slot: {source['max_infra_retries']}.",
        f"Unreserved slots: {states['not_started']}. "
        f"Reserved without an attachment: {states['abandoned'] + states['abandoned_retry_limit']}. "
        f"Of those, reservation limit reached: {states['abandoned_retry_limit']}. "
        f"Attached without a usable grade: {states['graded_missing']}.",
        f"Reported fixed-condition mismatches: {conditions['reported_mismatch_cases']}. "
        f"Excluded cases: {conditions['excluded_mismatch_cases']}. "
        f"Cases without a mismatch but with an incomplete check: {conditions['unassessed_cases']}.",
        "Reviewer and verifier identities are not authenticated.",
        "Preregistration unverified. Confirmation unestablished.",
    ])


def _external_next_step(reason: str) -> str:
    step = EXTERNAL_NEXT_STEP.get(reason)
    if step is None:
        assumption = reason.removesuffix("_unasserted")
        step = (
            f"Review whether {assumption} holds for these cases, and assert it in the policy "
            "only if it does."
        )
    return f"Next step: {step}"


def _external_notes(result: Mapping[str, object]) -> list[str]:
    """Give a next step for each reason, or the significance level of the policy."""
    if result["test"] is None:
        return [
            _external_next_step(reason)
            for reason in cast(list[str], result.get("reasons", [result["reason"]]))
        ]
    level = 1 - cast(float, _object(result["interval"])["level"])
    return [
        f"Significance level of the supplied policy: {_percent(level)}."
    ]


def reason_words(first: object, reasons: object) -> str:
    """Write every reason of a result, or the one reason that it names."""
    return ", ".join(cast(Sequence[str], reasons)) if reasons else str(first)


def outcome_statement(outcomes: Mapping[str, object]) -> str:
    """Put the outcomes of the locked declaration next to the outcomes that were counted."""
    declared = _object(outcomes["declared"])
    if outcomes["counted"] is None:
        shown = (
            f"Complete cases: {declared['complete_cases']} declared, not known after the run. "
            f"Unavailable outcomes: {declared['unavailable_slots']} declared, not known after the "
            "run. The results have unavailable outcomes, but no result counts both arms of all "
            "planned cases."
        )
    else:
        counted = _object(outcomes["counted"])
        shown = (
            f"Complete cases: {declared['complete_cases']} declared, "
            f"{counted['complete_cases']} counted. "
            f"Unavailable outcomes: {declared['unavailable_slots']} declared, "
            f"{counted['unavailable_slots']} counted. All findings use the counted numbers."
        )
    refused = ", ".join(
        f"{row['rule']} ({', '.join(cast(list[str], row['codes']))})"
        for row in _rows(outcomes["refused_methods"])
    )
    return shown + (f" The counted numbers do not permit: {refused}." if refused else "")


def outcome_statements(report: Mapping[str, object], *, numbered: bool = False) -> list[str]:
    """Write the counted outcomes of one ledger, or of each analysis choice that has them."""
    if report.get("multiverse") is None:
        rows = [("", report)]
    else:
        choices = _rows(_object(report["multiverse"])["choices"])
        rows = [
            (f"Analysis choice {index if numbered else choice['choice']}. ", choice)
            for index, choice in enumerate(choices, 1)
        ]
    return [
        prefix + outcome_statement(_object(row[OUTCOME_COUNTS]))
        for prefix, row in rows if OUTCOME_COUNTS in row
    ]


def _reasons(rows: object) -> str:
    return ", ".join(f"{row['reason']} {row['count']}" for row in _rows(rows))


def _kept_as_blank(counts: Mapping[str, object]) -> int:
    """Count the endpoint failures that stay blanks, because the policy counts the value 1."""
    rows = _rows(counts["blanks_by_reason"])
    return sum(cast(int, r["count"]) for r in rows if r["source_status"] == "endpoint_failure")


def _endpoint_rows(counts: Mapping[str, object]) -> list[dict[str, object]]:
    """List the endpoint failures of one arm, counted as failures or kept as blanks."""
    return [
        *_rows(counts["endpoint_failures_by_reason"]),
        *(r for r in _rows(counts["blanks_by_reason"]) if r["source_status"] == "endpoint_failure"),
    ]


def _arm_numbers(counts: Mapping[str, object]) -> str:
    """Give the two numbers of an arm, and each reason beside the number that includes it."""
    failed = _reasons(counts["endpoint_failures_by_reason"])
    kept = _reasons(counts["blanks_by_reason"]) if _kept_as_blank(counts) else ""
    return (
        f"Observed failures {counts['observed_failures']}"
        + (f" (including {failed})" if failed else "")
        + f", blanks {counts['blanks']}"
        + (f" ({kept})" if kept else "")
    )


def _endpoint_note(values: Mapping[str, object]) -> str:
    """Say how the endpoint failures that occurred are counted. Other lines count them otherwise."""
    arms = {arm: _endpoint_rows(_object(values[arm])) for arm in ARMS if values[arm] is not None}
    names = sorted({cast(str, row["reason"]) for rows in arms.values() for row in rows})
    if not names:
        return ""
    baseline = f" Baseline: {_reasons(arms['baseline'])}." if arms.get("baseline") else ""
    one = len(names) == 1
    subject = names[0] if one else f"{', '.join(names[:-1])} and {names[-1]}"
    if values["violation_value"] == 1:
        counted = f"{'is a blank' if one else 'are blanks'} here, because the counted value is 1."
    else:
        counted = (
            f"{'is an observed failure' if one else 'are observed failures'} here. "
            f"The numbers of unavailable outcomes include {'it' if one else 'them'}."
        )
    return f"{baseline} {subject} {counted}"


def _not_compared(view: Mapping[str, object]) -> str | None:
    """Give the numbers of a result that eosa does not compare with the limit."""
    for method in _rows(view["methods"]):
        values = _object(method["values"] or {})
        if "blanks_by_reason" not in _object(values.get("candidate") or {}):
            continue
        stratum = values.get("stratum") is not None
        if not stratum and values["arm"] == "candidate":
            continue
        arm = _object(values["candidate"])
        subject = "one stratum" if stratum else "the baseline"
        if stratum and values["arm"] != "candidate":
            subject = "one stratum of the baseline"
        return (
            f"{_arm_numbers(arm)} of the candidate{' in this stratum' if stratum else ''}. "
            f"The violation result is for {subject}, so eosa does not compare them with "
            f"the limit.{_endpoint_note(values)}"
        )
    return None


def _not_shown(arm: str, subject: str = "The violation result") -> str:
    """Say that a result without the separate counts does not tell the outcomes of one arm."""
    return (
        f"{subject} does not show if the {arm} had timeouts or other unavailable outcomes. "
        "To see them, run statistics-rare again with --split-blanks."
    )


def _candidate_beside_baseline(row: Mapping[str, object], view: Mapping[str, object]) -> str:
    """Give the candidate beside a result that counts only the baseline, if the ledger has it.

    A version 3 policy accepts such a result only if the baseline has every outcome. So all
    unavailable outcomes of the paired result are of the candidate.
    """
    paired = next((m for m in _rows(view["methods"]) if m["rule"] == PAIRED_RULE), None)
    if paired is None or paired["values"] is None:
        return f"The violation result is for the baseline. {_not_shown('candidate', 'It')}"
    values, value = _object(paired["values"]), cast(int, row["violation_value"])
    word = ("fail", "pass")[value]
    recorded = sum(cast(int, values[f"{before}_{word}_cases"]) for before in ("fail", "pass"))
    arm = split_arm(recorded, reason_counts(values["unavailable_by_reason"]), value).report()
    note = _endpoint_note({"violation_value": value, "candidate": arm, "baseline": None})
    return (
        f"{_arm_numbers(arm)} of the candidate. The violation result is for the baseline, so "
        f"eosa does not compare them with the limit.{note}"
    )


def _blank_statement(goal: Mapping[str, object], view: Mapping[str, object]) -> str | None:
    """Put the failures and the blanks of the candidate next to what the policy says."""
    if goal["criterion"] != "max_violations":
        return None
    row = _object(goal.get("limit_counts") or {})
    if row.get("blanks_rule") is None:
        return _not_compared(view)
    if row["candidate"] is None:
        return _not_compared(view) or _candidate_beside_baseline(row, view)
    unknown = f" {_not_shown('baseline')}" if row["baseline"] is None else ""
    return _compared(row) + _endpoint_note(row) + unknown


def _compared(row: Mapping[str, object]) -> str:
    arm, limit = _object(row["candidate"]), cast(int, row["limit"])
    observed, shown = cast(int, arm["observed_failures"]), f"{_arm_numbers(arm)}."
    if row["blanks_rule"] == COUNT_AS_FAILURES:
        return (
            f"{shown} The policy counts blanks as failures: {row['counted_against_limit']} "
            f"against the limit of {limit}."
        )
    if row["limit_exceeded_with_blanks"] and observed <= limit:
        shown += " With the blanks counted, the limit is exceeded."
    return f"{shown} The limit is {limit}. The policy leaves blanks to a person."


def blank_statements(report: Mapping[str, object], *, numbered: bool = False) -> list[str]:
    """Write the statement of one ledger, or of each analysis choice. It has no other source."""
    if report.get("multiverse") is None:
        rows = [("", report)]
    else:
        choices = _rows(_object(report["multiverse"])["choices"])
        rows = [
            (f"Analysis choice {index if numbered else choice['choice']}. ", choice)
            for index, choice in enumerate(choices, 1)
        ]
    return [
        prefix + text
        for prefix, row in rows for goal in _rows(row["goals"])
        if (text := _blank_statement(goal, row)) is not None
    ]


def split_arm_text(counts: Mapping[str, object], violation_value: object) -> str:
    """Give the observed failures and the blanks of one arm with the reason of each."""
    text = f"observed failures {counts['observed_failures']}"
    if counts["endpoint_failures_counted"]:
        named = _reasons(counts["endpoint_failures_by_reason"])
        text += f" (of these without a recorded outcome: {named})"
    text += f", blanks {counts['blanks']}"
    if not counts["blanks"]:
        return text
    text += f" ({_reasons(counts['blanks_by_reason'])})"
    if not (kept := _kept_as_blank(counts)):
        return text
    return (
        f"{text}. {kept} of these blanks: a timeout, a cost overrun, a build failure or no "
        "acceptable answer has the value 0. The violation policy counts the value "
        f"{violation_value}, so eosa keeps it as a blank and does not read it as a good outcome"
    )


def pair_cells(cells: Mapping[str, object], names: tuple[str, ...], *, measured: bool) -> str:
    """Count the complete pairs by outcome. A difference of zero does not show these counts.

    `names` gives the fields for fail to pass, pass to fail, both failed, and both passed.
    A result that was not measured has complete pairs that are not the planned cohort,
    so it shows only the two changes.
    """
    changed = f"Fail to pass: {cells[names[0]]}. Pass to fail: {cells[names[1]]}."
    if not measured:
        return changed
    return f"{changed} Both failed: {cells[names[2]]}. Both passed: {cells[names[3]]}."


def unavailable_reasons(rows: object) -> str | None:
    """Count the unavailable outcomes of the two arms for each recorded reason."""
    counted = [f"{row['reason']} {row['count']}" for row in _rows(rows)]
    return f"Unavailable outcomes by reason: {', '.join(counted)}." if counted else None


def _planned(report: Mapping[str, object], goal: Mapping[str, object]) -> str:
    """Count the planned cases, or the planned runs, that the finding of a met goal covers."""
    unit = "case"
    if goal.get("limit_counts") is not None:
        count = _object(goal["limit_counts"])["planned_opportunities"]
    elif goal.get("comparison") is not None:
        count = _object(goal["comparison"])["planned_cases"]
    elif goal.get("decision_interval") is not None:
        # Each planned case is one independent unit of the paired decision.
        count = _object(goal["decision_interval"])["independent_units"]
    else:
        unit = "run"
        arms = [
            _object(_object(row["values"])["arms"])
            for row in _rows(report["methods"])
            if row["rule"] == COST_RULE and row["values"] is not None
        ]
        if not arms or DECISION_ARM not in arms[0]:
            return ""
        count = _object(arms[0][DECISION_ARM])["planned_runs"]
    choice = "" if report["multiverse"] is None else " in the primary choice"
    return f", {count} planned {unit}{'' if count == 1 else 's'}{choice}"


def _failed(goal: Mapping[str, object]) -> str | None:
    """Name the failed criterion of a goal, or give None if the goal does not reject."""
    codes = cast(Sequence[str], goal["codes"])
    if goal["finding"] not in FAILED_FINDINGS:
        refused = not set(REJECTING_CODES).isdisjoint(codes)
        return f"{goal['goal']} (a missing outcome is refused)" if refused else None
    alone = "VIOLATIONS_AND_BLANKS_ABOVE_LIMIT" in codes and "VIOLATIONS_ABOVE_LIMIT" not in codes
    blanks = " with the blanks counted as failures" if alone else ""
    return f"{goal['goal']} ({FINDING_TEXT[cast(str, goal['finding'])]}{blanks})"


def conclusion_statement(report: Mapping[str, object]) -> str:
    """Say the conclusion with the state of the evidence, in the same words in each view.

    A rejection names each failed criterion, so harm and a count above a limit differ here.
    Met criteria show their number of cases, so one case does not look like many.
    """
    state = cast(str, report["evidence_state"])
    goals = _rows(report["goals"])
    failed = ", ".join(words for goal in goals if (words := _failed(goal)) is not None)
    named = f" Failed: {failed}." if failed else ""
    if state == "criteria_met":
        met = ", ".join(
            f"{goal['goal']} ({FINDING_TEXT[cast(str, goal['finding'])]}{_planned(report, goal)})"
            for goal in goals
            if goal["finding"] in MET_FINDINGS
        )
        named = f" Met: {met}."
    policy = _object(report["policy"] or {})
    # The reasons of a rejection hold only failure codes, so the policy and the goals tell this.
    if has_criterion_without_goal(policy.get("harm_margin"), policy.get("max_violations"), goals):
        named += f" {REASON_TEXT['CRITERION_WITHOUT_GOAL']}"
    open_goals = sum(goal["criterion"] is None for goal in goals)
    mixed = (
        f" Goals without a registered criterion: {open_goals} of {len(goals)}."
        if open_goals and state != "no_criterion_registered"
        else ""
    )
    return f"{report['conclusion']}. {EVIDENCE_TEXT[state]}{named}{mixed}"


def _limit_basis(row: Mapping[str, object]) -> str:
    """Name the count of a rate limit if it is not only the observed failures."""
    counted = row.get("blanks_rule") == COUNT_AS_FAILURES and _object(row["candidate"])["blanks"]
    return " with the blanks counted as failures" if counted else ""


def limit_statement(goal: Mapping[str, object], *, choices: bool = False) -> str | None:
    """Put the count of each arm next to the registered limit of a violation goal.

    With several analysis choices, the goal row has the counts of the primary choice only.
    """
    if goal.get("limit_counts") is None:
        return None
    row = _object(goal["limit_counts"])

    def arm(name: str, absent: str) -> str:
        if row[name] is None:
            return absent
        counts = _object(row[name])
        if "blanks_rule" in row:
            return split_arm_text(counts, row["violation_value"])
        missing = counts["unavailable_opportunities"]
        return f"{counts['observed_violations']}" + (
            f" (unavailable outcomes: {missing})" if missing else ""
        )

    upper = (
        ""
        if row["rate_upper_limit"] is None
        else f" {_percent(row['rate_confidence'])} one-sided upper limit of the candidate "
        f"violation rate{_limit_basis(row)}: {_percent(row['rate_upper_limit'])}."
    )
    return (
        f"{LIMIT_HEAD.get(cast(str, goal['finding']), 'No finding on the limit.')} "
        f"Candidate: {arm('candidate', 'not counted by the violation result')}. "
        f"Baseline: {arm('baseline', 'not in the ledger')}. "
        f"Registered limit: {row['limit']}. Planned cases: {row['planned_opportunities']}. "
        f"Counted outcome value: {row['violation_value']}. "
        f"{LIMIT_NOTE}{upper}{PRIMARY_NOTE if choices else ''}"
    )


RESULT_CELLS = ("fail_pass", "pass_fail", "fail_fail", "pass_pass")
VALUE_CELLS = ("fail_pass_cases", "pass_fail_cases", "fail_fail_cases", "pass_pass_cases")


def render_paired(report: dict[str, object]) -> str:
    if report["schema"] in (
        CLUSTER_REPORT_SCHEMA, CLUSTER_REASONS_REPORT_SCHEMA, GROUPED_REPORT
    ):
        result = _object(report["result"])
        counts = _object(result["counts"])
        interval = result["interval"]
        test = result["test"]
        lines = [
            f"Grouped paired comparison: {result['state']}.", *external_statement(report),
            f"Complete pairs: {counts['complete_cases']}/{counts['planned_cases']}. "
            f"Clusters: {counts['clusters']}. Effect: {_percent(result['effect'])}.",
        ]
        if interval is None:
            named = reason_words(result["reason"], result.get("reasons"))
            lines.append(f"Interval unavailable: {named}.")
        else:
            bounds = _object(interval)
            lines.append(
                f"Grouped bootstrap interval: {_range(bounds['low'], bounds['high'])}. "
                "Coverage for this design is unestablished."
            )
        if test is not None:
            lines.append(f"Sign-flip p = {_number(_object(test)['p_value'])}.")
        else:
            named = reason_words(result["test_reason"], result.get("test_reasons"))
            lines.append(f"Sign-flip test unavailable: {named}.")
        return "\n".join([*lines, ADVISORY])
    if report["schema"] in (POLICY_SCHEMA, CLUSTER_POLICY_SCHEMA):
        return (
            f"Paired policy generated with {report['bootstrap_replicates']} bootstrap rows.\n"
            "Use --json to save the policy. Assumptions reflect operator assertions."
        )
    result = _object(report["result"])
    counts = _object(result["counts"])
    transitions = _object(result["transitions"])
    external = report["schema"] == EXTERNAL_REPORT_SCHEMA
    lines = [
        f"Paired comparison: {result['state']}" + (f". {EXTERNAL_LIMIT}" if external else ""),
        *external_statement(report),
        f"Complete pairs: {counts['complete_cases']}/{counts['planned_cases']}. "
        + pair_cells(transitions, RESULT_CELLS, measured=result["state"] == "measured"),
        *filter(None, [unavailable_reasons(result["unavailable_by_reason"])]),
        *([_render_external(report)] if external else []),
    ]
    if result["test"] is None:
        named = reason_words(result["reason"], result.get("reasons"))
        lines.append(f"{'Reasons' if 'reasons' in result else 'Reason'}: {named}")
    else:
        interval = _object(result["interval"])
        test = _object(result["test"])
        lines.append(
            f"Candidate minus baseline: {_percent(result['effect'])}. "
            f"{_percent(interval['level'])} bootstrap interval "
            f"{_range(interval['low'], interval['high'])}. {BOOTSTRAP_LIMIT} "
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
    return "\n".join([*lines, *(_external_notes(result) if external else []), ADVISORY])


def render_bounds(report: dict[str, object]) -> str:
    counts = _object(report["counts"])
    bounds = _object(report["bounds"])
    return (
        f"Complete pairs: {counts['complete_cases']}/{counts['planned_cases']}. "
        f"Unavailable slots: {counts['unavailable_slots']}.\n"
        f"Missingness identification bounds: {_range(bounds['lower'], bounds['upper'])}.\n"
        f"These endpoints allow each missing outcome to be zero or one. {ADVISORY}"
    )


def _render_split_rare(report: dict[str, object]) -> str:
    """Show the two arms, and the rate limits of the arm that the policy names."""
    counts, policy = _object(report["counts"]), _object(report["policy"])
    value, grouped = policy["violation_value"], "case_rate" in report
    named = reason_words(
        report["reason"], result_reasons(STRATUM_RATE_RULE if grouped else RARE_RULE, report)
    )
    values = report | {"arm": policy["arm"], "violation_value": value}
    return "\n".join([
        f"Violation rate: {report['state']}"
        + ("" if report["reason"] is None else f" ({named})")
        + f". {violation_definition(values)} "
        f"Planned cases: {counts['planned_opportunities']}.",
        *(
            f"{arm.capitalize()}: {split_arm_text(_object(counts[arm]), value)}."
            for arm in ("candidate", "baseline")
        ),
        rate_upper_limits(values, _percent),
        ADVISORY,
    ])


def render_rare(report: dict[str, object]) -> str:
    if is_split(report):
        return _render_split_rare(report)
    if report["schema"] == "rare_violation_upper.v2":
        case_block = _object(report["case_rate"])
        cluster_block = _object(report["cluster_prevalence"])
        reasons = result_reasons(STRATUM_RATE_RULE, report)
        named = f"Reasons: {', '.join(reasons)}.\n" if len(reasons) > 1 else ""
        premise = (
            ""
            if cluster_block["exact_upper"] is None
            else "It needs independent clusters and bounds the average probability of a violation "
            "over the planned clusters. "
        )
        return (
            f"Violation arm: {_object(report['policy'])['arm']}. "
            f"Case violation rate: {_percent(case_block['estimate'])}. "
            f"Clusters with a violation: {_percent(cluster_block['estimate'])}.\n{named}"
            f"Cluster-prevalence upper endpoint: {_percent(cluster_block['exact_upper'])} "
            f"across {cluster_block['planned_clusters']} planned clusters. {premise}{ADVISORY}"
        )
    counts = _object(report["counts"])
    policy = _object(report["policy"])
    named = reason_words(report["reason"], result_reasons(RARE_RULE, report))
    reason = "" if report["reason"] is None else f" ({named})"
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


def violation_definition(values: Mapping[str, object]) -> str:
    """Name the counted arm and the value that counted as a violation."""
    return f"Violation arm: {values['arm']}. Violation value: {values['violation_value']}."


def stratum_scope(name: str) -> str:
    """Say that a rate of one stratum is not the rate of the planned cohort."""
    return f"Counted stratum: {name}. This number does not describe all planned cases."


def rate_upper_limits(values: Mapping[str, object], shown: Callable[[object], str]) -> str:
    """Give the upper limits of a rate with the independence that they need."""
    block, subject, unit = _object(values.get("case_rate", values)), "case violation rate", "cases"
    exact = "exact_upper" if "case_rate" in values else "exact_upper_complete"
    # A result that counts blanks separately has other names for the two limits.
    split = "upper_blanks_as_violations" in block
    if split:
        exact = "upper_without_blanks"
    second = "upper_blanks_as_violations" if split else "upper_missing_as_violation"
    if block[second] is None and "case_rate" in values:
        # Only a design with independent cases has limits for the case rate.
        block = _object(values["cluster_prevalence"])
        subject, unit = "any-violation cluster prevalence", "clusters"
    return (
        f"Upper limit of the {subject}: {shown(block[exact])} "
        f"(needs independent {unit}{' and no blank' if split else ''}). "
        f"With {'blanks' if split else 'missing'} as violations: {shown(block[second])}."
    )


def margin_statement(goal: Mapping[str, object], margin: object) -> str | None:
    """Show the registered margin, because a large one permits a large loss without a harm."""
    if goal["criterion"] != "harm_margin":
        return None
    return (
        f"Registered margin: {points(margin)} percentage points. "
        "A loss up to this margin is not called harm."
    )


def decision_interval(goal: Mapping[str, object], margin: object) -> str | None:
    """Describe the interval that decided a paired goal, when one exists."""
    if goal.get("decision_interval") is None:
        return None
    row = _object(goal["decision_interval"])
    minimum = row["minimum_units_no_harm_unchanged"]
    unchanged = (
        f". With a margin of {_number(margin)}, pairs that do not change can never show this"
        if minimum is None
        else f", and {_needs(minimum)} if no case changes"
    )
    return (
        f"Paired decision interval, coverage at least {cast(float, row['level']):.0%}: "
        f"{_range(row['low'], row['high'])} from {row['independent_units']} independent units. "
        f"No harm found {_needs(row['minimum_units_no_harm'])} if every case changes from fail "
        f"to pass{unchanged}. Harm established {_needs(row['minimum_units_harm'])} if every case "
        "changes from pass to fail."
    )


def _needs(minimum: object) -> str:
    """Say how many units a finding needs, also when no permitted number is sufficient."""
    if minimum is None:
        return "is not possible with any number of units"
    if cast(int, minimum) > MAX_COUNT:
        return f"needs more than the {MAX_COUNT} units that eosa accepts"
    if cast(int, minimum) > MAX_PAIRED_CASES:
        return (
            f"needs at least {minimum} units (statistics-paired accepts at most "
            f"{MAX_PAIRED_CASES} cases)"
        )
    return f"needs at least {minimum} units"


def cost_criterion(report: Mapping[str, object]) -> list[str]:
    """Show each registered cost/time limit with the interval that decides it."""
    criterion = _object(_object(report["policy"] or {}).get("cost_time") or {})
    recorded = [
        _object(method["values"])
        for method in _rows(report["methods"])
        if method["rule"] == COST_RULE and method["values"] is not None
    ]
    if not criterion or not recorded:
        return []
    (values,) = recorded
    head = f"Cost and time criterion for the {criterion['arm']} arm."
    arm = _object(values["arms"]).get(cast(str, criterion["arm"]))
    if arm is None:
        return [f"{head} The result has no runs of this arm."]
    if _object(values["design"])["clock_scope"] != criterion["clock_scope"]:
        return [f"{head} The result has a different clock scope."]
    block, name = _object(arm), criterion["endpoint"]
    endpoint = _object(_object(block["endpoints"])[cast(str, name)])
    reached, planned = _object(endpoint["counts"])["reached"], block["planned_runs"]
    lines: list[str] = []
    if criterion["max_median_elapsed_ms"] is not None:
        # The interval of the reached runs decides nothing if a planned run is not among them.
        interval = endpoint["reached_median_interval_ms"] if reached == planned else None
        lines.append(
            f"{head} Median time to {name}: limit {criterion['max_median_elapsed_ms']} ms, "
            f"{_median_interval(interval, ' ms')}. "
            f"Runs that reached {name}: {reached} of {planned} planned."
        )
    if criterion["max_human_touches"] is not None:
        lines.append(
            f"{head} Median human touches: limit {criterion['max_human_touches']}, "
            f"{_median_interval(block['human_touches_median_interval'], '')}."
        )
    return lines


def _median_interval(interval: object, unit: str) -> str:
    if interval is None:
        return "no interval for all planned runs"
    row = _object(interval)
    low, high = (f"{cast(float, row[name]):.15g}" for name in ("low", "high"))
    return f"interval [{low}, {high}]{unit}, coverage {_percent(row['coverage'])}"


def _stratum_method_values(rule: object, values: dict[str, object]) -> str:
    if rule == STRATUM_RATE_RULE:
        if "blanks_by_reason" in _object(values.get("candidate") or {}):
            return _split_values(values)
        case_block = _object(values["case_rate"])
        cluster_block = _object(values["cluster_prevalence"])
        name = cast(str | None, values["stratum"])
        # The name is operator text. A name with control characters could imitate a line.
        scope = "" if name is None else stratum_scope(name if name.isprintable() else ascii(name))
        return (
            f"{violation_definition(values)} {scope}{' ' if scope else ''}"
            f"Case violation rate {_percent(case_block['estimate'])}. "
            f"Clusters with a violation {_percent(cluster_block['estimate'])}. "
            f"{rate_upper_limits(values, _percent)}"
        )
    else:
        return " ".join(
            f"{row['estimand']}: baseline {_percent(row['baseline'])}, "
            f"candidate {_percent(row['candidate'])}, both wrong {row['both_wrong']}."
            for row in _rows(values["strata"])
        )


def _split_values(values: dict[str, object]) -> str:
    """Show the arm of the violation policy. The goal row has the two arms."""
    arm, name = cast(str, values["arm"]), cast(str | None, values.get("stratum"))
    scope = "" if name is None else f"{stratum_scope(name if name.isprintable() else ascii(name))} "
    return (
        f"{violation_definition(values)} {scope}"
        f"Counted: {split_arm_text(_object(values[arm]), values['violation_value'])}. "
        f"Planned cases: {values['planned_opportunities']}. {rate_upper_limits(values, _percent)}"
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
        counts = [
            pair_cells(values, VALUE_CELLS, measured=method["result_state"] == "measured"),
            unavailable_reasons(values["unavailable_by_reason"]),
        ]
        return (
            f"Effect {_percent(values['effect'])}, "
            f"{_percent(values['interval_level'])} bootstrap interval "
            f"{_range(values['interval_low'], values['interval_high'])}, "
            f"p = {_number(values['p_value'])}."
            + ("" if values["interval_level"] is None else f" {BOOTSTRAP_LIMIT}")
            + caveat
            + "".join(f" {text}" for text in counts if text is not None)
        )
    if method["rule"] == BOUNDS_RULE:
        return f"Missingness bounds {_range(values['lower'], values['upper'])}."
    if method["rule"] == RARE_RULE:
        return _rare_values(values)
    if method["rule"] in (STRATUM_RATE_RULE, JUDGE_VALIDITY_RULE):
        return _stratum_method_values(method["rule"], values)
    return _reliability(values)


def _rare_values(values: dict[str, object]) -> str:
    if "blanks_by_reason" in _object(values.get("candidate") or {}):
        return _split_values(values)
    return (
        f"{violation_definition(values)} "
        f"{values['observed_violations']} observed violations in "
        f"{values['planned_opportunities']} planned opportunities. "
        f"Complete-cohort upper limit: {_percent(values['exact_upper_complete'])}. "
        "Upper limit counting missing as violations: "
        f"{_percent(values['upper_missing_as_violation'])}."
    )


def _render_synthesis(report: dict[str, object]) -> str:
    lines = [
        f"Synthesis: {conclusion_statement(report)}",
        *(f"  {line}" for line in gate_statement(report)),
        *(f"  {line}" for line in comparison_statements(report)),
        *(f"  {line}" for line in blank_statements(report)),
        *(f"  {line}" for line in outcome_statements(report)),
        *synthesis_statements(report),
    ]
    for goal in _rows(report["goals"]):
        finding = FINDING_TEXT[cast(str, goal["finding"])]
        criterion = "" if goal["criterion"] is None else f" ({goal['criterion']})"
        lines.append(f"{goal['goal']}: {finding}{criterion}")
        margin = _object(report["policy"] or {}).get("harm_margin")
        counts = limit_statement(goal, choices=report["multiverse"] is not None)
        for detail in (margin_statement(goal, margin), decision_interval(goal, margin), counts):
            if detail is not None:
                lines.append(f"  {detail}")
    lines.extend(f"  {line}" for line in cost_criterion(report))
    if report["multiverse"] is not None:
        multiverse = _object(report["multiverse"])
        lines.append(
            f"Analysis choices: {len(_rows(multiverse['choices']))}. "
            "Method values use the primary choice."
        )
    for method in _rows(report["methods"]):
        state = method["result_state"] or method["ledger_state"]
        named = reason_words(method["result_reason"], method.get("result_reasons"))
        reason = "" if method["result_reason"] is None else f" ({named})"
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
    wording = reason_wording(
        choices=report["multiverse"] is not None, outcomes=PAIRED_INPUT in report
    )
    lines.extend(f"{code}: {wording[code]}" for code in cast(list[str], report["reasons"]))
    return "\n".join([*lines, ADVISORY])


def render_ledger(report: dict[str, object]) -> str:
    if report["schema"] == EXTERNAL_LEDGER_SCHEMA:
        return (
            "External paired ledger (recorded source claim)\n"
            + render_paired(_object(report["report"]))
        )
    if report["schema"] in (
        LEDGER_SCHEMA, MC_LEDGER_SCHEMA, DESIGN_LEDGER_SCHEMA, COST_LEDGER_SCHEMA,
        CHECKLIST_LEDGER_SCHEMA, *EXTENDED_LEDGER_SCHEMAS, STATED_LEDGER_SCHEMA,
    ):
        lines = [
            "Statistics ledger (recorded results are source claims)",
            *(f"  {line}" for line in external_statement(report)),
            *(f"  {line}" for line in outcome_statements(report)), *ledger_statement(report),
        ]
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
