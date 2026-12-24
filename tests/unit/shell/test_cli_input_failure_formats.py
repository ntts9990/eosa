"""Public commands identify fixed input fields without exposing source values."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, cast

import pytest
from _baseline_exchange import (
    SyntheticBaselineExchange,
    build_baseline_exchange,
    build_pi13_v2_exchange,
)
from jsonschema import Draft202012Validator

from eosa.cli.evidence import EvidenceError
from eosa.cli.inspect_result import INPUT_SCHEMAS
from eosa.cli.main import main
from eosa.instrument.evidence.statistics_synthesis import RULE_BY_SCHEMA, RULE_BY_STATED_SCHEMA

ROOT = Path(__file__).resolve().parents[3]
SECRET = "PRIVATE_INPUT_VALUE"
ERROR_EXIT = 2


def _invoke(capsys: pytest.CaptureFixture[str], *args: str) -> dict[str, object]:
    assert main([*args, "--json"]) in (1, 2)
    streams = capsys.readouterr()
    assert streams.out == ""
    assert SECRET not in streams.err
    result: dict[str, object] = json.loads(streams.err)
    contract = json.loads((ROOT / "contracts" / f"{result['schema']}.schema.json").read_bytes())
    Draft202012Validator(contract).validate(result)  # pyright: ignore[reportUnknownMemberType]
    return result


def _write(path: Path, value: object) -> Path:
    path.write_text(json.dumps(value), encoding="utf-8")
    return path


def test_deepeval_field_and_expected_array(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _write(tmp_path / "deepeval.json", {"testCases": SECRET})
    error = _invoke(capsys, "audit-deepeval", str(path))
    assert (error["reason"], error["location"], error["schema_failure"]) == (
        "DEEPEVAL_ARRAY_REQUIRED",
        "/testCases",
        {"path": "", "keyword": "type", "expected": "array"},
    )
    assert error["exit_code"] == ERROR_EXIT


def test_langfuse_field_and_expected_number(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fixture = ROOT / "fixtures/golden/external/langfuse"
    observations = fixture / "observations_v2-2026-09-14T06-40-00.json"
    scores = json.loads((fixture / "scores-2026-09-14T06-40-00.json").read_bytes())
    scores[0]["value"] = SECRET
    path = _write(tmp_path / "scores.json", scores)
    error = _invoke(
        capsys, "audit-langfuse", "--observations", str(observations), "--scores", str(path)
    )
    assert (error["reason"], error["location"], error["schema_failure"]) == (
        "LANGFUSE_NUMBER_INVALID",
        "/scores/0/value",
        {"path": "", "keyword": "type", "expected": "number"},
    )


def test_goppi_field_and_expected_digest(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exchange = build_baseline_exchange()
    exchange.scope["cases"][0]["verifier_digest"] = SECRET
    for name, raw in exchange.files().items():
        (tmp_path / name).write_bytes(raw)
    error = _invoke(capsys, "audit-baseline", "--exchange", str(tmp_path))
    assert (error["reason"], error["location"], error["schema_failure"]) == (
        "BASELINE_DIGEST_INVALID",
        "/scope/cases/0/verifier_digest",
        {"path": "", "keyword": "pattern", "expected": "^sha256:[0-9a-f]{64}$"},
    )


def _set_invalid_goppi_digest(exchange: SyntheticBaselineExchange, member: str) -> None:
    if member == "approved":
        exchange.scope["approved"]["draft_digest"] = SECRET
    elif member == "manifest_source":
        exchange.manifest["source_result_digest"] = SECRET
    elif member == "export_source":
        exchange.export["source"]["result_digest"] = SECRET
    elif member == "snapshot_source":
        exchange.export["source"]["snapshot_material"]["source_digest"] = SECRET
    elif member == "snapshot_graph":
        exchange.export["source"]["snapshot_material"]["graph_digest"] = SECRET
    elif member == "row_observation":
        exchange.rows[0]["observation_id"] = SECRET
    elif member == "row_attempt":
        exchange.rows[0]["attempt"].update(
            status="available",
            attempt_id="synthetic-attempt",
            request_digest=SECRET,
            receipt_digest=exchange.export["source"]["result_digest"],
            termination_reason="completed",
            duration_ms=1,
            local_receipt_content_digest_checked=True,
        )


def _invalid_goppi_files(member: str) -> dict[str, bytes]:
    exchange = build_pi13_v2_exchange() if member == "snapshot_graph" else build_baseline_exchange()
    _set_invalid_goppi_digest(exchange, member)
    files = exchange.files()
    if member in ("manifest_file", "manifest_tag"):
        manifest = json.loads(files["manifest.json"])
        if member == "manifest_file":
            manifest["files"][0]["sha256"] = SECRET
        else:
            manifest["content_digest"] = SECRET
        files["manifest.json"] = json.dumps(manifest).encode()
    return files


@pytest.mark.parametrize(
    ("member", "location"),
    [
        ("approved", "/scope/approved/draft_digest"),
        ("manifest_source", "/manifest/source_result_digest"),
        ("manifest_file", "/manifest/files/0/sha256"),
        ("manifest_tag", "/manifest/content_digest"),
        ("export_source", "/export/source/result_digest"),
        ("snapshot_source", "/export/source/snapshot_material/source_digest"),
        ("snapshot_graph", "/export/source/snapshot_material/graph_digest"),
        ("row_observation", "/rows/0/observation_id"),
        ("row_attempt", "/rows/0/attempt/request_digest"),
    ],
)
def test_goppi_digest_errors_name_the_field(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], member: str, location: str
) -> None:
    for name, raw in _invalid_goppi_files(member).items():
        (tmp_path / name).write_bytes(raw)
    error = _invoke(capsys, "audit-baseline", "--exchange", str(tmp_path))
    assert error["code"] == "INVALID_INPUT"
    assert error["reason"] == "BASELINE_DIGEST_INVALID"
    assert error["location"] == location
    assert error["schema_failure"] == {
        "path": "", "keyword": "pattern", "expected": "^sha256:[0-9a-f]{64}$"
    }
    assert error["exit_code"] == ERROR_EXIT


@pytest.mark.parametrize("value", [None, 19, SECRET])
def test_goppi_missing_type_and_format_keep_fixed_expectation(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], value: object
) -> None:
    exchange = build_baseline_exchange()
    exchange.scope["approved"]["draft_digest"] = value
    for name, raw in exchange.files().items():
        (tmp_path / name).write_bytes(raw)
    error = _invoke(capsys, "audit-baseline", "--exchange", str(tmp_path))
    assert error["location"] == "/scope/approved/draft_digest"
    assert error["reason"] == "BASELINE_DIGEST_INVALID"
    detail = cast(dict[str, object], error["schema_failure"])
    assert detail["expected"] == "^sha256:[0-9a-f]{64}$"


def test_goppi_well_formed_wrong_digest_keeps_mismatch_reason(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exchange = build_baseline_exchange()
    exchange.manifest["source_result_digest"] = "sha256:" + "f" * 64
    for name, raw in exchange.files().items():
        (tmp_path / name).write_bytes(raw)
    error = _invoke(capsys, "audit-baseline", "--exchange", str(tmp_path))
    assert error["code"] == "INVALID_INPUT"
    assert error["reason"] == "BASELINE_SOURCE_JOIN_MISMATCH"
    assert "schema_failure" not in error
    assert "sha256:" + "f" * 64 not in json.dumps(error)
    assert error["exit_code"] == ERROR_EXIT


def test_goppi_absent_digest_key_keeps_shape_refusal(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exchange = build_baseline_exchange()
    del exchange.scope["approved"]["draft_digest"]
    for name, raw in exchange.files().items():
        (tmp_path / name).write_bytes(raw)
    error = _invoke(capsys, "audit-baseline", "--exchange", str(tmp_path))
    assert error["code"] == "INVALID_INPUT"
    assert error["reason"] == "BASELINE_SHAPE_INVALID"
    assert "schema_failure" not in error
    assert error["exit_code"] == ERROR_EXIT


def test_promptfoo_field_and_expected_object(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _write(tmp_path / "promptfoo.json", {"results": SECRET})
    error = _invoke(capsys, "audit-promptfoo", str(path))
    assert (error["reason"], error["location"], error["schema_failure"]) == (
        "PROMPTFOO_SUMMARY_OBJECT_REQUIRED",
        "/results",
        {"path": "", "keyword": "type", "expected": "object"},
    )


def test_common_result_field_and_expected_schema(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _write(tmp_path / "result.json", {"schema": SECRET})
    error = _invoke(capsys, "inspect-result", str(path))
    assert (error["reason"], error["location"], error["schema_failure"]) == (
        "UNSUPPORTED_RESULT_SCHEMA",
        "/result/schema",
        {"path": "", "keyword": "enum", "expected": ["evidence_result.v1", "evidence_result.v2"]},
    )


@pytest.mark.parametrize(
    "command,location,accepted",
    [
        (("inspect-result",), "/result/schema", list(INPUT_SCHEMAS)),
        (
            (
                "statistics-ledger",
                "--declaration",
                str(ROOT / "fixtures/examples/statistics/selection-input.json"),
                "--result",
            ),
            "/result/0",
            [*RULE_BY_SCHEMA, *RULE_BY_STATED_SCHEMA],
        ),
    ],
    ids=["inspect-result", "statistics-ledger"],
)
def test_unsupported_result_hint_names_only_formats_the_command_accepts(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    command: tuple[str, ...],
    location: str,
    accepted: list[str],
) -> None:
    path = _write(tmp_path / "result.json", {"schema": SECRET})
    error = _invoke(capsys, *command, str(path))
    assert (error["code"], error["reason"], error["location"], error["exit_code"]) == (
        "INVALID_INPUT",
        "UNSUPPORTED_RESULT_SCHEMA",
        location,
        ERROR_EXIT,
    )
    detail = cast(dict[str, Any], error["schema_failure"])
    assert (detail["path"], detail["keyword"]) == ("", "enum")
    named = cast(list[str], detail["expected"])
    assert named
    # A named format passes the format check and reaches its own contract.
    answers = {
        name: _invoke(capsys, *command, str(_write(path, {"schema": name})))["reason"]
        for name in named
    }
    assert answers == dict.fromkeys(named, "SCHEMA_VALIDATION_FAILED")
    assert named == accepted


def test_record_error_leaves_out_the_accepted_formats() -> None:
    error = EvidenceError(
        "INVALID_INPUT",
        "UNSUPPORTED_RESULT_SCHEMA",
        "/result/0",
        accepted_formats=tuple(RULE_BY_SCHEMA),
    )
    assert "schema_failure" in error.payload
    assert _valid("evidence_error.v2", error.payload)
    stored = error.record_payload
    assert (stored["schema"], stored["reason"]) == (
        "evidence_error.v1",
        "UNSUPPORTED_RESULT_SCHEMA",
    )
    assert "schema_failure" not in stored
    assert _valid("evidence_error.v1", stored)


def test_inspect_ai_field_and_expected_version(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fixture = next((ROOT / "fixtures/golden/external/inspect").glob("2026*.json"))
    log = json.loads(fixture.read_bytes())
    log["version"] = 3
    log["metadata"] = {"private": SECRET}
    path = _write(tmp_path / "inspect.json", log)
    error = _invoke(
        capsys,
        "ingest",
        "--format",
        "inspect.eval-log",
        "--version",
        "0.3.263",
        "--file",
        str(path),
    )
    assert (error["reason"], error["schema_failure"], error["exit_code"]) == (
        "MALFORMED_INSPECT_PAYLOAD",
        {"path": "/version", "keyword": "const", "expected": 2},
        1,
    )


def _valid(name: str, document: object) -> bool:
    contract = json.loads((ROOT / "contracts" / f"{name}.schema.json").read_bytes())
    validator = Draft202012Validator(contract)
    return bool(validator.is_valid(cast(Any, document)))  # pyright: ignore[reportUnknownMemberType]


def _record_inputs(tmp_path: Path) -> dict[str, list[str]]:
    deepeval = _write(tmp_path / "deepeval.json", {"testCases": SECRET})
    promptfoo = _write(tmp_path / "promptfoo.json", {"results": SECRET})
    fixture = ROOT / "fixtures/golden/external/langfuse"
    scores = json.loads((fixture / "scores-2026-09-14T06-40-00.json").read_bytes())
    scores[0]["value"] = SECRET
    langfuse = _write(tmp_path / "scores.json", scores)
    exchange = build_baseline_exchange()
    exchange.scope["cases"][0]["verifier_digest"] = SECRET
    baseline = tmp_path / "exchange"
    baseline.mkdir()
    for name, raw in exchange.files().items():
        (baseline / name).write_bytes(raw)
    return {
        "deepeval_record.v3": ["audit-deepeval", str(deepeval)],
        "promptfoo_record.v2": ["audit-promptfoo", str(promptfoo)],
        "langfuse_record.v2": [
            "audit-langfuse",
            "--observations",
            str(fixture / "observations_v2-2026-09-14T06-40-00.json"),
            "--scores",
            str(langfuse),
        ],
        "baseline_record.v2": ["audit-baseline", "--exchange", str(baseline)],
    }


@pytest.mark.parametrize(
    "record_schema",
    ["deepeval_record.v3", "promptfoo_record.v2", "langfuse_record.v2", "baseline_record.v2"],
)
def test_records_keep_v1_error_without_manual_detail(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], record_schema: str
) -> None:
    root = tmp_path.resolve() / "records"
    argv = _record_inputs(tmp_path.resolve())[record_schema]
    assert main(["records", *argv, "--root", str(root), "--id", "r1", "--json"]) == ERROR_EXIT
    streams = capsys.readouterr()
    assert streams.err == ""
    assert SECRET not in streams.out
    report = json.loads(streams.out)
    assert _valid(record_schema, report)
    error = cast(dict[str, object], report["analysis"]["error"])
    stored = json.loads(next(root.rglob("analysis/error.json")).read_bytes())
    assert stored == error
    assert error["schema"] == "evidence_error.v1"
    assert error["code"] == "INVALID_INPUT"
    assert "schema_failure" not in error
    assert _valid("evidence_error.v1", error)
    assert not _valid("evidence_error.v2", error)


def _v2_detail() -> dict[str, object]:
    return {
        "schema": "evidence_error.v2",
        "code": "INVALID_INPUT",
        "reason": "DEEPEVAL_ARRAY_REQUIRED",
        "location": "/testCases",
        "next_action": "CORRECT_INPUT",
        "retryable": False,
        "exit_code": ERROR_EXIT,
        "schema_failure": {"path": "", "keyword": "type", "expected": "array"},
    }


def test_v2_error_contract_rejects_wrong_version_field_and_value() -> None:
    detail = _v2_detail()
    assert _valid("evidence_error.v2", detail)
    assert not _valid("evidence_error.v1", {**detail, "schema": "evidence_error.v1"})
    assert not _valid("evidence_error.v2", {**detail, "schema": "evidence_error.v1"})
    assert not _valid("evidence_error.v2", {**detail, "source_value": SECRET})
    assert not _valid("evidence_error.v2", {**detail, "reason": "OTHER_REASON"})
    unknown_detail = {"path": "", "keyword": "type", "actual": SECRET}
    assert not _valid("evidence_error.v2", {**detail, "schema_failure": unknown_detail})
    input_path = {"path": SECRET, "keyword": "type"}
    assert not _valid("evidence_error.v2", {**detail, "schema_failure": input_path})


def test_v2_instrument_error_contract_rejects_wrong_version_field_and_value() -> None:
    detail: dict[str, object] = {
        "schema": "instrument_error.v2",
        "command": "ingest",
        "code": "INVALID_INPUT",
        "reason": "MALFORMED_INSPECT_PAYLOAD",
        "exit_code": 1,
        "schema_failure": {"path": "/version", "keyword": "const", "expected": 2},
    }
    assert _valid("instrument_error.v2", detail)
    assert not _valid("instrument_error.v1", {**detail, "schema": "instrument_error.v1"})
    assert not _valid("instrument_error.v2", {**detail, "schema": "instrument_error.v1"})
    assert not _valid("instrument_error.v2", {**detail, "source_value": SECRET})
    wrong_value = {"path": "/version", "keyword": "const", "expected": 3}
    assert not _valid("instrument_error.v2", {**detail, "schema_failure": wrong_value})
    other_reason = {**detail, "reason": "INSPECT_LOG_VERSION_UNSUPPORTED"}
    assert not _valid("instrument_error.v2", other_reason)
