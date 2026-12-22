"""What the operator states about a run enters the ledger and changes no result."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

import pytest
from _repo_paths import repo_root
from eosa_core.canonical import content_digest
from test_statistics_decision_rules import Bench

from eosa.cli.main import main
from eosa.cli.statistics_ledger import RUN_STATEMENT_MAX_BYTES
from eosa.instrument.evidence.statistics_run_statement import (
    MAX_COUNT,
    MAX_DEVIATION_LENGTH,
    MAX_DEVIATIONS,
    check_run_statement,
    with_run_statement,
)
from eosa.instrument.evidence.statistics_synthesis import StatisticsLedgerError

ROOT = repo_root(Path(__file__).resolve())
EXAMPLES = ROOT / "fixtures/examples/statistics"
DECLARATION = str(EXAMPLES / "report-declaration.json")
ERROR_EXIT = 2


@pytest.fixture
def bench(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> Bench:
    return Bench(tmp_path, capsys)


def _identity(path: str) -> str:
    return "sha256:" + hashlib.sha256(Path(path).read_bytes()).hexdigest()


def statement(**values: object) -> dict[str, object]:
    document: dict[str, object] = {
        "schema": "statistics_run_statement.v1",
        "declaration_identity": None,
        "plan_followed": None,
        "plan_deviations": [],
        "changed_code_executions": None,
        "changed_code_opportunities": None,
    }
    return document | values


def _assemble(bench: Bench, document: object) -> dict[str, Any]:
    source = bench.write("statement.json", document)
    return bench.load(bench.run(
        "ledger.json", "statistics-ledger", "--declaration", DECLARATION,
        "--run-statement", source,
    ))


def _refused(bench: Bench, *argv: str) -> dict[str, Any]:
    assert main(["statistics-ledger", *argv, "--json"]) == ERROR_EXIT
    streams = bench.capsys.readouterr()
    assert streams.out == ""
    return cast(dict[str, Any], json.loads(streams.err))


def _refused_statement(bench: Bench, document: object) -> dict[str, Any]:
    source = bench.write("statement.json", document)
    error = _refused(bench, "--declaration", DECLARATION, "--run-statement", source)
    assert error["location"] == "/run_statement"
    return error


LONGEST = "\U0001f600" * MAX_DEVIATION_LENGTH
VALID: dict[str, dict[str, object]] = {
    "nothing stated": {},
    "plan followed": {"plan_followed": "yes"},
    "one symbol": {"plan_followed": "no", "plan_deviations": ["\U0001f6d1"]},
    "Korean text": {"plan_followed": "no", "plan_deviations": ["\uba48\ucda4"]},
    "plan broken": {"plan_followed": "no", "plan_deviations": ["The stop rule was not used."]},
    "largest": {"plan_followed": "no", "plan_deviations": [LONGEST] * MAX_DEVIATIONS,
                "changed_code_executions": MAX_COUNT, "changed_code_opportunities": MAX_COUNT},
    "zero executions": {"changed_code_executions": 0, "changed_code_opportunities": 28},
    "zero of zero": {"changed_code_executions": 0, "changed_code_opportunities": 0},
    "all executions": {"changed_code_executions": 28, "changed_code_opportunities": 28},
    "only executions": {"changed_code_executions": 3},
    "only opportunities": {"changed_code_opportunities": 28},
}


@pytest.mark.parametrize("values", VALID.values(), ids=VALID)
def test_a_ledger_records_the_statement_and_changes_nothing_else(
    bench: Bench, values: dict[str, object]
) -> None:
    document = statement(declaration_identity=_identity(DECLARATION), **values)
    ledger = _assemble(bench, document)
    member = ledger.pop("run_statement")
    assert member == {
        "file_sha256": _identity(str(bench.root / "statement.json")),
        "statement_digest": content_digest(document),
        "claim_scope": "operator_declared_unverified",
        "statement": document,
    }
    assert ledger == bench.load(bench.ledger(DECLARATION))


REFUSED: dict[str, tuple[dict[str, object], str]] = {
    "more executions than opportunities": (
        {"changed_code_executions": 29, "changed_code_opportunities": 28},
        "EXECUTIONS_EXCEED_OPPORTUNITIES",
    ),
    "another declaration": (
        {"declaration_identity": "sha256:" + "0" * 64}, "RUN_STATEMENT_DECLARATION_MISMATCH"
    ),
    "a fraction part": ({"changed_code_executions": 1.0}, "INVALID_RUN_STATEMENT"),
    "a blank text": (
        {"plan_followed": "no", "plan_deviations": [" \t"]}, "INVALID_PLAN_DEVIATION_TEXT"
    ),
    "a Hangul filler": (
        {"plan_followed": "no", "plan_deviations": ["\u3164"]}, "INVALID_PLAN_DEVIATION_TEXT"
    ),
    "a half-width filler": (
        {"plan_followed": "no", "plan_deviations": ["\uffa0 \uffa0"]},
        "INVALID_PLAN_DEVIATION_TEXT",
    ),
    "an empty Braille pattern": (
        {"plan_followed": "no", "plan_deviations": ["\u2800"]}, "INVALID_PLAN_DEVIATION_TEXT"
    ),
    "only combining marks": (
        {"plan_followed": "no", "plan_deviations": ["\u0301\u0301"]},
        "INVALID_PLAN_DEVIATION_TEXT",
    ),
    "a line break": (
        {"plan_followed": "no", "plan_deviations": ["a\nPlan followed: yes."]},
        "INVALID_PLAN_DEVIATION_TEXT",
    ),
    "a direction mark": (
        {"plan_followed": "no", "plan_deviations": ["a\u202eb"]}, "INVALID_PLAN_DEVIATION_TEXT"
    ),
    "a line separator": (
        {"plan_followed": "no", "plan_deviations": ["a\u2028b"]}, "INVALID_PLAN_DEVIATION_TEXT"
    ),
}


@pytest.mark.parametrize("values, reason", REFUSED.values(), ids=REFUSED)
def test_a_statement_that_contradicts_itself_or_the_run_is_refused(
    bench: Bench, values: dict[str, object], reason: str
) -> None:
    error = _refused_statement(bench, statement(**values))
    binding = reason == "RUN_STATEMENT_DECLARATION_MISMATCH"
    code = "INPUT_BINDING_MISMATCH" if binding else "INVALID_INPUT"
    assert (error["code"], error["reason"]) == (code, reason)


LIMITS: dict[str, tuple[dict[str, object], str, object]] = {
    "too many texts": (
        {"plan_followed": "no", "plan_deviations": ["x"] * (MAX_DEVIATIONS + 1)},
        "maxItems", MAX_DEVIATIONS,
    ),
    "a long text": (
        {"plan_followed": "no", "plan_deviations": ["x" * (MAX_DEVIATION_LENGTH + 1)]},
        "maxLength", MAX_DEVIATION_LENGTH,
    ),
    "a very long text": (
        {"plan_followed": "no", "plan_deviations": ["x" * 500_000]},
        "maxLength", MAX_DEVIATION_LENGTH,
    ),
    "an empty text": ({"plan_followed": "no", "plan_deviations": [""]}, "minLength", 1),
    "no text for a broken plan": ({"plan_followed": "no"}, "minItems", 1),
    "a text for a followed plan": (
        {"plan_followed": "yes", "plan_deviations": ["x"]}, "maxItems", 0
    ),
    "a text without an answer": ({"plan_deviations": ["x"]}, "maxItems", 0),
    "a negative count": ({"changed_code_executions": -1}, "minimum", 0),
    "a large count": ({"changed_code_executions": MAX_COUNT + 1}, "maximum", MAX_COUNT),
}


@pytest.mark.parametrize("values, keyword, expected", LIMITS.values(), ids=LIMITS)
def test_a_refusal_names_the_limit(
    bench: Bench, values: dict[str, object], keyword: str, expected: object
) -> None:
    failure = _refused_statement(bench, statement(**values))["schema_failure"]
    assert (failure["keyword"], failure["expected"]) == (keyword, expected)


@pytest.mark.parametrize("change", ({"plan_followed": True}, {"note": "x"}, {"schema": "other"}))
def test_the_contract_is_closed(bench: Bench, change: dict[str, object]) -> None:
    assert _refused_statement(bench, statement(**change))["reason"] == "SCHEMA_VALIDATION_FAILED"


@pytest.mark.parametrize("values, _reason", REFUSED.values(), ids=REFUSED)
def test_the_python_function_refuses_what_the_command_refuses(
    values: dict[str, object], _reason: str
) -> None:
    ledger = {"declaration": {"identity": "sha256:" + "1" * 64}}
    with pytest.raises(StatisticsLedgerError):
        with_run_statement(ledger, statement(**values), "sha256:" + "2" * 64)
    for wrong, _, _ in LIMITS.values():
        with pytest.raises(StatisticsLedgerError):
            with_run_statement(ledger, statement(**wrong), "sha256:" + "2" * 64)


def _reworded(member: dict[str, Any]) -> None:
    member["statement"]["plan_followed"] = "yes"
    member["statement"]["plan_deviations"] = []


def _rebound(member: dict[str, Any]) -> None:
    member["statement"]["declaration_identity"] = "sha256:" + "0" * 64
    member["statement_digest"] = content_digest(member["statement"])


def _invalid(member: dict[str, Any]) -> None:
    member["statement"]["changed_code_executions"] = -1


@pytest.mark.parametrize("edit, reason", (
    (_reworded, "RUN_STATEMENT_DIGEST_MISMATCH"),
    (_rebound, "RUN_STATEMENT_DECLARATION_MISMATCH"),
    (_invalid, "SCHEMA_VALIDATION_FAILED"),
))
def test_an_edited_statement_in_a_ledger_is_refused(
    bench: Bench, edit: Callable[[dict[str, Any]], None], reason: str
) -> None:
    ledger = _assemble(bench, statement(plan_followed="no", plan_deviations=["Late stop."]))
    edit(ledger["run_statement"])
    path = bench.write("edited.json", ledger)
    assert _refused(bench, "--ledger", path)["reason"] == reason


def test_a_file_above_the_byte_limit_is_refused(bench: Bench) -> None:
    error = _refused_statement(bench, statement(padding="x" * RUN_STATEMENT_MAX_BYTES))
    assert (error["code"], error["reason"]) == ("INPUT_LIMIT_EXCEEDED", "BYTE_LIMIT_EXCEEDED")


def test_a_statement_belongs_to_the_step_that_makes_a_ledger(bench: Bench) -> None:
    source = bench.write("statement.json", statement())
    ledger = bench.ledger(DECLARATION)
    for argv in (("--ledger", ledger), ("--case-repeat", str(EXAMPLES / "case-repeat-input.json"))):
        assert _refused(bench, *argv, "--run-statement", source)["code"] == "USAGE_ERROR"


def test_a_ledger_without_a_statement_stays_valid(bench: Bench) -> None:
    ledger = bench.load(bench.ledger(DECLARATION))
    assert "run_statement" not in ledger
    check_run_statement(ledger)


def test_the_example_statement_enters_a_ledger(bench: Bench) -> None:
    document = json.loads((EXAMPLES / "run-statement.json").read_text())
    assert _assemble(bench, document)["run_statement"]["statement"] == document
