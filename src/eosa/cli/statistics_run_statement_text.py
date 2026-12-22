"""Human sentences for what the operator states about a run."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Final, cast

from eosa.instrument.evidence.statistics_run_statement import (
    CODE_DID_NOT_RUN,
    ROWS,
    statement_report,
)

SOURCE_TEXT: Final = "Stated by the operator. eosa did not check it."
NO_DECLARATION_TEXT: Final = "The statement does not name the declaration of this run."
DID_NOT_RUN_TEXT: Final = (
    "The changed code did not run. These results say nothing about the effect of the change."
)
DEVIATION_TEXT: Final = (
    "If the deviation changed which cases ran or when the run stopped, "
    "the stated coverage and error limits may not apply."
)
NOT_STATED: Final = "not stated"
NO_STATEMENT_TEXT: Final = "No statement."


def _executions(statement: Mapping[str, object]) -> str:
    ran, possible = (
        statement["changed_code_executions"], statement["changed_code_opportunities"]
    )
    if ran is not None and possible is not None:
        line = f"Changed code executions: {ran} of {possible}."
    else:
        line = f"Changed code executions: {NOT_STATED if ran is None else ran}."
        if possible is not None:
            line += f" Opportunities: {possible}."
    if CODE_DID_NOT_RUN in cast(Sequence[str], statement["codes"]):
        line += f" {DID_NOT_RUN_TEXT}"
    return line


def _plan(statement: Mapping[str, object], *, show_texts: bool) -> str:
    count = len(cast(Sequence[str], statement["plan_deviations"]))
    line = f"Plan followed: {statement['plan_followed'] or NOT_STATED}."
    if count:
        line += f" {DEVIATION_TEXT} Plan deviations: {count}."
        if not show_texts:
            line += f" The texts are in the statement file {statement['file_sha256']}."
    return line


def render_statements(
    statements: Sequence[tuple[str, Mapping[str, object] | None]], *, show_texts: bool = True
) -> list[str]:
    """Write the projected statements, each with the prefix of its lines.

    The counts and answers of all statements come before the longer texts, so that they
    stay near the conclusion. Without `show_texts`, a file digest replaces the texts.
    A None is an analysis choice without a statement next to choices that have one.
    """
    if not statements:
        return []
    first: list[str] = []
    details: list[str] = []
    for prefix, statement in statements:
        if statement is None:
            first.append(prefix + NO_STATEMENT_TEXT)
            continue
        first += [
            prefix + _executions(statement), prefix + _plan(statement, show_texts=show_texts)
        ]
        if show_texts:
            texts = cast(Sequence[str], statement["plan_deviations"])
            details += [
                f"{prefix}Plan deviation {index}: {text}" for index, text in enumerate(texts, 1)
            ]
        if statement["declaration_identity"] is None:
            details.append(prefix + NO_DECLARATION_TEXT)
    return [SOURCE_TEXT, *first, *details]


def choice_statements(
    synthesis: Mapping[str, object], prefix: str, *, numbered: bool = False
) -> list[tuple[str, Mapping[str, object] | None]]:
    """List each analysis choice with its statement, or nothing if no choice has one."""
    rows = cast(Sequence[Mapping[str, object]], synthesis.get(ROWS, []))
    if not rows or synthesis["multiverse"] is None:
        return [(prefix, row) for row in rows]
    block = cast(Mapping[str, object], synthesis["multiverse"])
    stated = {row["choice"]: row for row in rows}
    names = [choice["choice"] for choice in cast(Sequence[Mapping[str, object]], block["choices"])]
    return [
        (f"{prefix}Analysis choice {number if numbered else name}. ", stated.get(name))
        for number, name in enumerate(names, 1)
    ]


def ledger_statement(ledger: Mapping[str, object]) -> list[str]:
    """Write the statement that one ledger records."""
    stated = statement_report(ledger)
    return [] if stated is None else render_statements([("  ", stated)])


def synthesis_statements(synthesis: Mapping[str, object]) -> list[str]:
    """Write the statements that one synthesis shows."""
    return render_statements(choice_statements(synthesis, "  "))
