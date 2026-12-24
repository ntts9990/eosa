"""Bind what the operator states about a run to one ledger.

eosa cannot see if the plan was followed or how often the changed code ran. The operator
can state both after the run. No finding, conclusion, reason, or exit code reads the
statement: `with_run_statements` is the one place where it meets a synthesis, and it runs
after the conclusion is complete.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Final, cast
from unicodedata import category

from eosa_core.canonical import content_digest

from eosa.instrument.evidence.statistics_synthesis import PRIMARY_CHOICE, StatisticsLedgerError

SCHEMA: Final = "statistics_run_statement.v1"
MEMBER: Final = "run_statement"
ROWS: Final = "run_statements"
CLAIM_SCOPE: Final = "operator_declared_unverified"
PLAN_NOT_FOLLOWED: Final = "PLAN_NOT_FOLLOWED"
CODE_DID_NOT_RUN: Final = "CHANGED_CODE_DID_NOT_RUN"
MAX_DEVIATIONS: Final = 16
MAX_DEVIATION_LENGTH: Final = 200
MAX_COUNT: Final = 2**53 - 1
FIELDS: Final = (
    "declaration_identity",
    "plan_followed",
    "plan_deviations",
    "changed_code_executions",
    "changed_code_opportunities",
)
# Controls, direction marks, lone surrogates, and line separators can change shown text.
_REFUSED_CATEGORIES: Final = frozenset({"Cc", "Cf", "Cs", "Zl", "Zp"})
# Unicode classifies these fillers as letters or a symbol, but they show nothing.
_FILLERS: Final = frozenset("\u115f\u1160\u2800\u3164\uffa0")


def _shows_nothing(text: str) -> bool:
    """Tell if a text has no visible letter, number, punctuation mark, or symbol."""
    return not any(
        category(character)[0] in "LNPS" and character not in _FILLERS for character in text
    )


def _check_deviations(followed: object, raw: object) -> None:
    if not isinstance(raw, list) or (followed is not None and followed not in ("yes", "no")):
        raise StatisticsLedgerError("INVALID_RUN_STATEMENT")
    texts = cast(list[object], raw)
    if len(texts) > MAX_DEVIATIONS or (followed == "no") != bool(texts):
        raise StatisticsLedgerError("PLAN_DEVIATIONS_INCONSISTENT")
    for text in texts:
        if (
            type(text) is not str
            or len(text) > MAX_DEVIATION_LENGTH
            or _shows_nothing(text)
            or any(category(character) in _REFUSED_CATEGORIES for character in text)
        ):
            raise StatisticsLedgerError("INVALID_PLAN_DEVIATION_TEXT")


def _check_statement(document: Mapping[str, object], declaration_identity: str) -> None:
    if set(document) != {"schema", *FIELDS} or document["schema"] != SCHEMA:
        raise StatisticsLedgerError("INVALID_RUN_STATEMENT")
    _check_deviations(document["plan_followed"], document["plan_deviations"])
    counts = [document["changed_code_executions"], document["changed_code_opportunities"]]
    if any(
        value is not None and (type(value) is not int or not 0 <= value <= MAX_COUNT)
        for value in counts
    ):
        raise StatisticsLedgerError("INVALID_RUN_STATEMENT")
    executions, opportunities = cast(list[int | None], counts)
    if executions is not None and opportunities is not None and executions > opportunities:
        raise StatisticsLedgerError("EXECUTIONS_EXCEED_OPPORTUNITIES")
    if document["declaration_identity"] not in (None, declaration_identity):
        raise StatisticsLedgerError("RUN_STATEMENT_DECLARATION_MISMATCH", binding=True)


def _declaration_identity(ledger: Mapping[str, object]) -> str:
    return cast(str, cast(Mapping[str, object], ledger["declaration"])["identity"])


def with_run_statement(
    ledger: Mapping[str, object], document: Mapping[str, object], file_sha256: str
) -> dict[str, object]:
    """Add one checked statement to a ledger. Change nothing else."""
    _check_statement(document, _declaration_identity(ledger))
    return dict(ledger) | {
        MEMBER: {
            "file_sha256": file_sha256,
            "statement_digest": content_digest(dict(document)),
            "claim_scope": CLAIM_SCOPE,
            "statement": dict(document),
        }
    }


def check_run_statement(ledger: Mapping[str, object]) -> None:
    """Check the recorded statement again. A ledger without one stays valid."""
    if MEMBER not in ledger:
        return
    member = cast(Mapping[str, object], ledger[MEMBER])
    statement = cast(Mapping[str, object], member["statement"])
    if content_digest(dict(statement)) != member["statement_digest"]:
        raise StatisticsLedgerError("RUN_STATEMENT_DIGEST_MISMATCH", binding=True)
    _check_statement(statement, _declaration_identity(ledger))


def statement_report(ledger: Mapping[str, object]) -> dict[str, object] | None:
    """Project the recorded statement and its codes, or None when the ledger has none."""
    if MEMBER not in ledger:
        return None
    member = cast(Mapping[str, object], ledger[MEMBER])
    statement = cast(Mapping[str, object], member["statement"])
    codes: list[str] = []
    if statement["plan_followed"] == "no":
        codes.append(PLAN_NOT_FOLLOWED)
    # Only a stated zero has this meaning. A count that is not stated is null.
    if statement["changed_code_executions"] == 0:
        codes.append(CODE_DID_NOT_RUN)
    return {
        "file_sha256": member["file_sha256"],
        "statement_digest": member["statement_digest"],
        "claim_scope": member["claim_scope"],
        **{name: statement[name] for name in FIELDS},
        "codes": codes,
    }


def statement_rows(
    synthesis: Mapping[str, object], ledgers: Sequence[Mapping[str, object]]
) -> list[dict[str, object]]:
    """List one row for each ledger that has a statement, with the name of its analysis choice."""
    names = [PRIMARY_CHOICE]
    if synthesis["multiverse"] is not None:
        block = cast(Mapping[str, object], synthesis["multiverse"])
        choices = cast(Sequence[Mapping[str, object]], block["choices"])
        names = [cast(str, choice["choice"]) for choice in choices]
    reports = [(name, statement_report(item)) for name, item in zip(names, ledgers, strict=True)]
    return [{"choice": name, **report} for name, report in reports if report is not None]


def with_run_statements(
    synthesis: Mapping[str, object], ledgers: Sequence[Mapping[str, object]]
) -> dict[str, object]:
    """Show the statements next to a complete synthesis. Keep each decided field.

    This function holds the rule for a run in which the changed code never ran: the codes
    are shown, and the conclusion and the evidence state stay as they are. Without a
    statement, the synthesis gets no new member.
    """
    rows = statement_rows(synthesis, ledgers)
    return dict(synthesis) | ({ROWS: rows} if rows else {})
