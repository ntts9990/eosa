"""The outcome table of `docs/contract/COMPARISON_QUESTION_V1.md`.

A slot is one arm of one planned case. A record names its outcome. Only this table gives the
class of an outcome, for a test in which 1 means that the task was done.
"""

from __future__ import annotations

from typing import Final, Literal

type Arm = Literal["baseline", "candidate"]
type Question = Literal["improvement", "non_regression"]
type SlotClass = Literal["pass", "fail", "stopped", "blank"]
type _Row = dict[tuple[Question, Arm], SlotClass]


def _row(
    improvement_baseline: SlotClass,
    improvement_candidate: SlotClass,
    non_regression_baseline: SlotClass,
    non_regression_candidate: SlotClass,
) -> _Row:
    return {
        ("improvement", "baseline"): improvement_baseline,
        ("improvement", "candidate"): improvement_candidate,
        ("non_regression", "baseline"): non_regression_baseline,
        ("non_regression", "candidate"): non_regression_candidate,
    }


# The columns have the order of the table in the contract.
OUTCOME_TABLE: Final[dict[str, _Row]] = {
    "pass": _row("pass", "pass", "pass", "pass"),
    "fail": _row("fail", "fail", "fail", "fail"),
    "agent_timeout": _row("stopped", "fail", "stopped", "fail"),
    "agent_budget": _row("stopped", "fail", "stopped", "fail"),
    "agent_answer": _row("stopped", "fail", "stopped", "fail"),
    "agent_build": _row("stopped", "fail", "stopped", "fail"),
    "unplanned_image": _row("blank", "blank", "blank", "blank"),
    "abstained": _row("blank", "blank", "blank", "blank"),
}
# Each other reason, and a planned case with no record.
OTHER_OUTCOMES: Final = _row("blank", "blank", "blank", "blank")


def slot_class(outcome: str, question: Question, arm: Arm) -> SlotClass:
    return OUTCOME_TABLE.get(outcome, OTHER_OUTCOMES)[question, arm]


def is_blank(outcome: str) -> bool:
    """Tell if an outcome gives no information. This is equal for each question and arm."""
    return slot_class(outcome, "improvement", "baseline") == "blank"


# The reasons of a stopped or failed slot, in the order of the table above.
STOPPED_OUTCOMES: Final = tuple(
    outcome
    for outcome in OUTCOME_TABLE
    if slot_class(outcome, "improvement", "baseline") == "stopped"
)
