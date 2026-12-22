"""Human sentences for what the operator states about a run."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Final, cast

from eosa.instrument.evidence.statistics_run_statement import CODE_DID_NOT_RUN

SOURCE_TEXT: Final = "Stated by the operator. eosa did not check it."
NO_DECLARATION_TEXT: Final = "The statement does not name the declaration of this run."
DID_NOT_RUN_TEXT: Final = (
    "The changed code did not run. These results say nothing about the effect of the change."
)
NOT_STATED: Final = "not stated"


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
        line += f" Plan deviations: {count}."
        if not show_texts:
            line += f" The texts are in the statement file {statement['file_sha256']}."
    return line


def render_statements(
    statements: Sequence[tuple[str, Mapping[str, object]]], *, show_texts: bool = True
) -> list[str]:
    """Write the projected statements, each with the prefix of its lines.

    The counts and answers of all statements come before the longer texts, so that they
    stay near the conclusion. Without `show_texts`, a file digest replaces the texts.
    """
    if not statements:
        return []
    first: list[str] = []
    details: list[str] = []
    for prefix, statement in statements:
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
