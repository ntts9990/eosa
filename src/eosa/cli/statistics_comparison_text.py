"""Write the lines below the conclusion for a comparison that uses the recorded outcomes.

`docs/contract/COMPARISON_QUESTION_V1.md`, section "Text below the conclusion", gives the order.
Each number is in the synthesis or the sealed comparison answer. This module calculates no result.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from decimal import Decimal
from typing import Final, cast

from eosa.cli.evidence import plain_report
from eosa.instrument.evidence.comparison_lock import (
    ABSENT,
    DATA_COMPLETENESS,
    TARGET_IMPROVEMENT,
    known,
)
from eosa.instrument.evidence.comparison_question import Answer, ArmSlots, Notice
from eosa.instrument.evidence.paired_outcomes import PAIRED_INPUT
from eosa.instrument.evidence.statistics_synthesis import EXTERNAL_LIMITATION

type Row = Mapping[str, object]

EXTERNAL_SENTENCE: Final = (
    "The test ran outside goppi, and goppi has no sealed result of it. "
    "So this is not a result of the comparison."
)
GATE_SENTENCE: Final = (
    "This is the old rule of the self-improvement gate. "
    "For another test, use statistics_synthesis_policy.v4."
)
# An outcome without a word here is shown with the name from the record.
_STOPS: Final = {
    "agent_answer": "No usable answer",
    "agent_budget": "Budget limits",
    "agent_build": "Failed builds",
}
_MISSING: Final = {
    "count_against_candidate": "A missing outcome counts against the new version.",
    "refuse": "One missing outcome is enough to reject.",
}
NOTICE_TEXT: Final[Mapping[Notice, str]] = {
    "depends_on_stopped_baseline": (
        "The result depends on cases on which the old version stopped. Run the test again."
    ),
    "blocked_by_stopped_baseline": (
        "Without the stops of the old version, the answer is possible. Remove the cause, or run "
        "a new test with a higher limit."
    ),
    "blocked_by_blanks": (
        "Without the missing outcomes, the answer is possible. The numbers are above."
    ),
    "blocked_by_stopped_baseline_and_blanks": (
        "The answer is possible only without the stops of the old version and without the "
        "missing outcomes."
    ),
    "weak_baseline": (
        "The old version passes so few cases that this result is possible also if the new "
        "version passes no case."
    ),
    "harm_not_reachable": "There are too few cases for a harm finding with this margin.",
    "failure_without_reason": (
        "A failure without a reason can be a time limit. The programs cannot see this."
    ),
    "order_not_kept": (
        "The two versions did not run in the registered mixed order, or this is not known."
    ),
}


def _object(value: object) -> Row:
    return cast(Row, value)


def _rows(value: object) -> Sequence[Row]:
    return cast(Sequence[Row], value)


def points(margin: object) -> str:
    """Write a margin in percentage points: "0.075" is 7.5, and 0.1 is 10."""
    if isinstance(margin, str):
        return f"{Decimal(margin) * 100:f}".rstrip("0").rstrip(".") if Decimal(margin) else "0"
    return f"{cast(float, margin) * 100:.10g}"


def _slot_statements(candidate: ArmSlots, baseline: ArmSlots) -> list[str]:
    """Count time limits, other stops or failures, and blanks, in that order."""
    arms = [(candidate, "new version"), (baseline, "old version")]
    limits = ", ".join(
        f"{name} {arm.stopped_or_failed.get('agent_timeout', 0)}" for arm, name in arms
    )
    found: dict[str, list[str]] = {}
    for arm, name in arms:
        for reason, count in arm.stopped_or_failed.items():
            if reason != "agent_timeout":
                found.setdefault(reason, []).append(f"{name} {count}")
    others = [
        f"{_STOPS.get(reason, reason)}: {', '.join(counts)}."
        for reason, counts in sorted(found.items())
    ]
    blanks = [
        f"{name} " + ", ".join(f"{count} ({reason})" for reason, count in arm.blanks.items())
        for arm, name in arms if arm.blanks
    ]
    lines = [" ".join([f"Time limits: {limits}.", *others])]
    if blanks:
        lines.append(f"Missing outcomes: {'; '.join(blanks)}.")
    return lines


def _ledger_slots(arm: Row) -> ArmSlots:
    return ArmSlots(
        {
            "agent_timeout": cast(int, arm["agent_timeout"]),
            **{
                cast(str, row["reason"]): cast(int, row["count"])
                for row in _rows(arm["stopped_or_failed"])
            },
        },
        {cast(str, row["reason"]): cast(int, row["count"]) for row in _rows(arm["blanks"])},
    )


def _other_repeats(count: int) -> str:
    return f"Results of other repeats that are not used: {count}."


def _question(block: Row) -> str:
    locked = _object(block["locked"])
    rule = "single cases" if block["calculation"] == "cases" else "groups"
    repeats = cast(int, block["other_repeats"])
    return (
        "Question: is the new version worse by more than the margin? "
        f"Margin: {points(locked['harm_margin'])} percentage points. "
        f"Planned cases: {block['planned_cases']}. Rule: {rule} ({block['units']}). "
        f"{_MISSING[cast(str, locked['missing_outcomes'])]}"
        + (f" {_other_repeats(repeats)}" if repeats else "")
    )


def _lines(block: Row) -> list[str]:
    slots = _object(block["slots"])
    return [
        *_slot_statements(
            _ledger_slots(_object(slots["candidate"])), _ledger_slots(_object(slots["baseline"]))
        ),
        _question(block),
        *(NOTICE_TEXT[notice] for notice in cast(Sequence[Notice], block["notices"])),
    ]


def _sealed_settings(answer: Answer) -> str:
    locked = answer.locked
    improvement = locked.question == "improvement"
    question = "did it get better?" if improvement else "did it not get worse?"
    margin = (
        f" Margin: {points(locked.margin)} percentage points."
        if locked.margin is not ABSENT else ""
    )
    threshold = "Improvement threshold" if improvement else "Worse from"
    settings = (
        f"Question: {question}{margin} "
        f"{threshold}: {points(known(locked.improvement_threshold))} percentage points."
    )
    counts = answer.counts
    if counts is None:
        planned = next(stage for stage in locked.stages if stage.name == answer.stage)
        settings += f" Stage: {answer.stage} (not evaluated). Planned cases: {len(planned.cases)}."
    else:
        settings += f" Stage: {counts.stage}. Planned cases: {counts.planned_cases}."
    shown = counts or next(iter(answer.evaluated), None)
    if shown is None:
        settings += " Rule unavailable. Evaluated units: 0."
    else:
        rule = "single cases" if shown.rule == "cases" else "groups"
        stage = f" in {shown.stage}" if counts is None else ""
        settings += f" Rule: {rule} ({shown.units} units{stage})."
    return (
        f"{settings} One means: {known(locked.one_means)}. "
        f"Error per direction: {known(locked.error_per_direction)}."
    )


def _improvement_requirements(answer: Answer) -> list[str]:
    locked = answer.locked
    pairs = int(known(locked.minimum_pairs))
    minimum = f"{pairs} complete {'pair' if pairs == 1 else 'pairs'}"
    lines: list[str] = []
    required: list[str] = []
    if TARGET_IMPROVEMENT in locked.claims:
        required.extend((minimum, "an improvement"))
    else:
        lines.append(f"Required for improvement: {minimum}.")
    if DATA_COMPLETENESS in locked.claims:
        rate = points(known(locked.maximum_case_drop_rate))
        required.append(f"at most {rate} percent of cases with a missing outcome")
    else:
        required.append("nothing about missing outcomes")
    return [*lines, f"Required for held_in: {', '.join(required)}."]


def sealed_comparison_statements(answer: Answer) -> list[str]:
    """Explain the already evaluated stages and locked settings of a sealed comparison."""
    lines: list[str] = []
    for counts in answer.evaluated:
        if counts.other_claims_passed is False:
            lines.append(f"{counts.stage}. Goppi recorded a critical failure.")
        if counts.stage == "held_in":
            lines.extend(
                f"held_in. Required screen claim did not pass: {claim}."
                for claim in answer.failed_screen_claims
            )
    if not answer.evaluated:
        lines.append("No comparison stage was evaluated.")
    # Show the stage of the result first, if it was evaluated.
    evaluated = sorted(answer.evaluated, key=lambda stage: stage.stage != answer.stage)
    for counts in evaluated:
        lines.extend(
            f"{counts.stage}. {line}"
            for line in _slot_statements(counts.candidate, counts.baseline)
        )
    lines.extend(
        f"{counts.stage}. {_other_repeats(counts.other_repeats)}"
        for counts in evaluated if counts.other_repeats > 0
    )
    lines.append(_sealed_settings(answer))
    if answer.locked.question == "improvement":
        lines.extend(_improvement_requirements(answer))
    lines.append(_MISSING[known(answer.locked.missing_outcomes)])
    lines.extend(NOTICE_TEXT[notice] for notice in answer.notices)
    return lines


def gate_statement(synthesis: Row) -> list[str]:
    """Name the rule of version 1 of the policy. Only this version has none of these members."""
    policy = synthesis.get("policy")
    old = policy is not None and _object(policy).keys().isdisjoint({"blanks", "cost_time"})
    return [GATE_SENTENCE] if old else []


def external_statement(document: Row) -> list[str]:
    """Say that a test that ran outside goppi has no result of the comparison."""
    source = _object(document.get(PAIRED_INPUT) or {}).get("source")
    # A synthesis has the input of the primary choice, but the limits of all choices.
    limits = cast(Sequence[str], document.get("limitations", ()))
    return [EXTERNAL_SENTENCE] if source == "external" or EXTERNAL_LIMITATION in limits else []


def human_with_external(report: dict[str, object]) -> str:
    """Say before the JSON that a test that ran elsewhere has no result of the comparison."""
    head, body = plain_report(report).split("\n", 1)
    return "\n".join([head, *external_statement(report), body])


def comparison_statements(synthesis: Row, *, numbered: bool = False) -> list[str]:
    """Write the lines of one ledger, or of each analysis choice, and where the test ran."""
    if synthesis.get("multiverse") is None:
        views = [("", synthesis)]
    else:
        choices = _rows(_object(synthesis["multiverse"])["choices"])
        views = [
            (f"Analysis choice {index if numbered else choice['choice']}. ", choice)
            for index, choice in enumerate(choices, 1)
        ]
    lines = [
        prefix + line
        for prefix, view in views for goal in _rows(view["goals"])
        if goal.get("comparison") is not None for line in _lines(_object(goal["comparison"]))
    ]
    return [*lines, *external_statement(synthesis)]
