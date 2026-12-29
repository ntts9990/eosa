"""Write the lines below the conclusion for a comparison that uses the recorded outcomes.

`docs/contract/COMPARISON_QUESTION_V1.md`, section "Text below the conclusion", gives the order.
Each number is in the synthesis. This module calculates no result.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from decimal import Decimal
from typing import Final, cast

from eosa.cli.evidence import plain_report
from eosa.instrument.evidence.comparison_question import Notice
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
_VERSIONS: Final = (("candidate", "new version"), ("baseline", "old version"))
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


def _stops(slots: Row) -> str:
    """Count the time limits always, and each other stop or failure if there is one."""
    arms = [(_object(slots[arm]), name) for arm, name in _VERSIONS]
    limits = ", ".join(f"{name} {arm['agent_timeout']}" for arm, name in arms)
    found: dict[str, list[str]] = {}
    for arm, name in arms:
        for row in _rows(arm["stopped_or_failed"]):
            found.setdefault(cast(str, row["reason"]), []).append(f"{name} {row['count']}")
    others = [
        f"{_STOPS.get(reason, reason)}: {', '.join(counts)}."
        for reason, counts in sorted(found.items())
    ]
    return " ".join([f"Time limits: {limits}.", *others])


def _blanks(slots: Row) -> str | None:
    shown = [
        f"{name} " + ", ".join(f"{row['count']} ({row['reason']})" for row in rows)
        for arm, name in _VERSIONS if (rows := _rows(_object(slots[arm])["blanks"]))
    ]
    return f"Missing outcomes: {'; '.join(shown)}." if shown else None


def _question(block: Row) -> str:
    locked = _object(block["locked"])
    rule = "single cases" if block["calculation"] == "cases" else "groups"
    repeats = block["other_repeats"]
    return (
        "Question: is the new version worse by more than the margin? "
        f"Margin: {points(locked['harm_margin'])} percentage points. "
        f"Planned cases: {block['planned_cases']}. Rule: {rule} ({block['units']}). "
        f"{_MISSING[cast(str, locked['missing_outcomes'])]}"
        + (f" Results of other repeats that are not used: {repeats}." if repeats else "")
    )


def _lines(block: Row) -> list[str]:
    slots = _object(block["slots"])
    return [
        _stops(slots),
        *filter(None, [_blanks(slots)]),
        _question(block),
        *(NOTICE_TEXT[notice] for notice in cast(Sequence[Notice], block["notices"])),
    ]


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
