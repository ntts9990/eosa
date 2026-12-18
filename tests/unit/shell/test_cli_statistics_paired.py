"""Common CLI routing, source identity, and verified exchange boundaries."""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any, cast

import pytest
from _repo_paths import repo_root
from drivers.goppi_trajectory_verifier_stub import verifier_response

from eosa.cli.main import main
from eosa.cli.statistics_paired import INPUT_MAX_BYTES
from eosa.instrument.ingest import goppi_trajectory as ingest

ROOT = repo_root(Path(__file__).resolve())
FIXTURES = ROOT / "fixtures/conformance/statistics-common-v1"
EXCHANGE = ROOT / "fixtures/conformance/goppi-execution-v2/paired-exchange-v2"
EXPECTED_CASES = 12
EXPECTED_EXCLUDED_SLOTS = 24
ERROR_EXIT = 2


def _files(tmp_path: Path, name: str) -> tuple[Path, Path, dict[str, Any]]:
    fixture = cast(dict[str, Any], json.loads((FIXTURES / f"common-{name}-v1.json").read_text()))
    input_path = tmp_path / "input.json"
    policy_path = tmp_path / "policy.json"
    input_path.write_text(json.dumps(fixture["input"]))
    policy_path.write_text(json.dumps(fixture["policy"]))
    return input_path, policy_path, fixture


def _result(capsys: pytest.CaptureFixture[str]) -> dict[str, Any]:
    streams = capsys.readouterr()
    assert streams.err == ""
    return cast(dict[str, Any], json.loads(streams.out))


@pytest.mark.parametrize(
    "name",
    (
        "12",
        "13",
        "missing",
        "endpoint",
        "zeros",
        "one-case",
        "threshold-equal",
        "threshold-below",
        "negative",
    ),
)
def test_explicit_common_input_preserves_fixture_result_and_raw_identities(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], name: str
) -> None:
    input_path, policy_path, fixture = _files(tmp_path, name)
    assert (
        main(
            [
                "statistics-paired",
                "--input",
                str(input_path),
                "--policy",
                str(policy_path),
                "--json",
            ]
        )
        == 0
    )
    report = _result(capsys)
    assert report["schema"] == "goppi_eosa.paired_binary_common_report.v1"
    assert report["result"] == fixture["expected"]
    assert report["source"] == {
        "kind": "operator_supplied",
        "identity": "sha256:" + hashlib.sha256(input_path.read_bytes()).hexdigest(),
        "identity_scope": "input_file_bytes",
        "portable_content_verified": False,
        "authentication": "not_independently_verified",
    }
    assert (
        report["policy"]["file_sha256"]
        == "sha256:" + hashlib.sha256(policy_path.read_bytes()).hexdigest()
    )
    assert report["selection"] == {
        "stage": fixture["input"]["stage"],
        "split": fixture["input"]["split"],
        "primary_repeat_index": 0,
    }
    assert report["limitations"] == [
        "source_authentication_not_independently_verified",
        "independence_not_verified",
        "resampling_declaration_not_verified",
        "statistical_result_advisory",
    ]


class StubVerifier:
    def verify(self, snapshot: Path) -> bytes:
        return json.dumps(verifier_response(snapshot)).encode()


def _exchange(tmp_path: Path) -> Path:
    target = tmp_path / "exchange"
    target.mkdir()
    for family in ("paired", "trajectory"):
        shutil.copytree(EXCHANGE / family, target / family)
    return target


def test_verified_exchange_projects_one_evaluated_stage_without_reopening_source(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def verifier_factory(_: Path | None) -> StubVerifier:
        return StubVerifier()

    monkeypatch.setattr(ingest, "GoppiCliVerifier", verifier_factory)
    exchange = _exchange(tmp_path)
    _, policy_path, _ = _files(tmp_path, "12")
    assert (
        main(
            [
                "statistics-paired",
                "--exchange",
                str(exchange),
                "--stage",
                "same_batch",
                "--split",
                "explore",
                "--policy",
                str(policy_path),
                "--json",
            ]
        )
        == 0
    )
    report = _result(capsys)
    assert report["source"]["kind"] == "verified_goppi_exchange"
    assert report["source"]["portable_content_verified"] is True
    assert report["result"]["counts"]["planned_cases"] == EXPECTED_CASES
    assert report["result"]["counts"]["additional_repeat_slots_excluded"] == EXPECTED_EXCLUDED_SLOTS
    assert report["result"]["human_review"] == "required"
    assert report["result"]["merge_authorized"] is False
    assert (
        main(
            [
                "statistics-paired",
                "--exchange",
                str(exchange),
                "--stage",
                "held_in",
                "--split",
                "explore",
                "--policy",
                str(policy_path),
                "--json",
            ]
        )
        == ERROR_EXIT
    )
    error = cast(dict[str, Any], json.loads(capsys.readouterr().err))
    assert error["reason"] == "STAGE_NOT_ELIGIBLE"


def test_stage_flags_on_explicit_input_are_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    input_path, policy_path, _ = _files(tmp_path, "12")
    assert (
        main(
            [
                "statistics-paired",
                "--input",
                str(input_path),
                "--stage",
                "held_in",
                "--policy",
                str(policy_path),
                "--json",
            ]
        )
        == ERROR_EXIT
    )
    assert json.loads(capsys.readouterr().err)["code"] == "USAGE_ERROR"


def test_supplied_sign_threshold_decision_does_not_use_numeric_tolerance(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    input_path, policy_path, _ = _files(tmp_path, "13")
    cases = cast(
        dict[str, Any], json.loads((FIXTURES / "common-mc-threshold-v1.json").read_text())
    )["cases"]
    for case in cases:
        policy = cast(dict[str, Any], json.loads(policy_path.read_text()))
        policy["alpha"] = case["alpha"]
        policy_path.write_text(json.dumps(policy))
        assert (
            main(
                [
                    "statistics-paired",
                    "--input",
                    str(input_path),
                    "--policy",
                    str(policy_path),
                    "--json",
                ]
            )
            == 0
        )
        report = _result(capsys)
        test = report["result"]["test"]
        assert test["p_value"] == case["expected_p"]
        assert test["test_decision"] == case["expected_decision"]


@pytest.mark.parametrize("mutation", ("duplicate_case", "short_bootstrap_row", "tiny_alpha"))
def test_structurally_invalid_common_input_or_policy_returns_only_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], mutation: str
) -> None:
    input_path, policy_path, _ = _files(tmp_path, "12")
    if mutation == "duplicate_case":
        data = cast(dict[str, Any], json.loads(input_path.read_text()))
        data["cases"][1]["case_id"] = data["cases"][0]["case_id"]
        input_path.write_text(json.dumps(data))
    else:
        policy = cast(dict[str, Any], json.loads(policy_path.read_text()))
        if mutation == "short_bootstrap_row":
            policy["bootstrap_indices"][0].pop()
        else:
            policy["alpha"] = 5e-324
        policy_path.write_text(json.dumps(policy))
    assert (
        main(
            [
                "statistics-paired",
                "--input",
                str(input_path),
                "--policy",
                str(policy_path),
                "--json",
            ]
        )
        == ERROR_EXIT
    )
    streams = capsys.readouterr()
    assert streams.out == ""
    error = json.loads(streams.err)
    assert error["schema"] == "evidence_error.v2"
    assert error["code"] == "INVALID_INPUT"


@pytest.mark.parametrize(
    "mutation,code,reason",
    (
        ("duplicate_json_key", "INVALID_INPUT", "INVALID_JSON_INPUT"),
        ("too_deep", "INPUT_LIMIT_EXCEEDED", "DEPTH_LIMIT_EXCEEDED"),
        ("wrong_schema", "INVALID_INPUT", "SCHEMA_VALIDATION_FAILED"),
        ("too_large", "INPUT_LIMIT_EXCEEDED", "BYTE_LIMIT_EXCEEDED"),
    ),
)
def test_direct_reader_keeps_strict_json_schema_and_byte_limits(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    mutation: str,
    code: str,
    reason: str,
) -> None:
    input_path, policy_path, _ = _files(tmp_path, "12")
    if mutation == "duplicate_json_key":
        input_path.write_bytes(b'{"a":1,"a":2}')
    elif mutation == "too_deep":
        input_path.write_bytes(b'{"x":' + b"[" * 17 + b"0" + b"]" * 17 + b"}")
    elif mutation == "wrong_schema":
        input_path.write_bytes(b"{}")
    else:
        input_path.write_bytes(b" " * (INPUT_MAX_BYTES + 1))
    assert (
        main(
            [
                "statistics-paired",
                "--input",
                str(input_path),
                "--policy",
                str(policy_path),
                "--json",
            ]
        )
        == ERROR_EXIT
    )
    streams = capsys.readouterr()
    assert streams.out == ""
    error = json.loads(streams.err)
    assert error["code"] == code
    assert error["reason"] == reason
