"""Public commands identify fixed input fields without exposing source values."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from _baseline_exchange import build_baseline_exchange
from jsonschema import Draft202012Validator

from eosa.cli.main import main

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
