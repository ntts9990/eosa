"""Common CLI routing, source identity, and verified exchange boundaries."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from io import StringIO
from pathlib import Path
from typing import Any, cast

import pytest
from _child_limit import CHILD_LIMIT_SECONDS
from _repo_paths import repo_root
from drivers.goppi_trajectory_verifier_stub import verifier_response

from eosa.cli.evidence import EvidenceError
from eosa.cli.local_json import validate
from eosa.cli.main import main
from eosa.cli.statistics_paired import INPUT_MAX_BYTES, POLICY_MAX_BYTES
from eosa.instrument.evidence.common_paired import (
    EXACT_MAX_CASES,
    MC_REPORT_SCHEMA,
    MC_RESULT_SCHEMA,
)
from eosa.instrument.ingest import goppi_trajectory as ingest
from eosa.instrument.ingest.schema import packaged_validator

ROOT = repo_root(Path(__file__).resolve())
FIXTURES = ROOT / "fixtures/conformance/statistics-common-v1"
EXCHANGE = ROOT / "fixtures/conformance/goppi-execution-v2/paired-exchange-v2"
EXPECTED_CASES = 12
EXPECTED_EXCLUDED_SLOTS = 24
ERROR_EXIT = 2
ONE_MIB = 1 << 20
WRITE_LIMIT_BYTES = 65536
LARGE_REPLICATES = 5000
GOLDEN_CASES = 13
ALL_ASSUMPTIONS = (
    "--independent-units",
    "--sign-flip-invariance",
    "--fixed-sample",
    "--pre-outcome-uniform-sampling",
)


def _synthetic_cases(count: int, *, candidate: int = 1) -> list[dict[str, object]]:
    return [
        {
            "case_id": f"synthetic-{index}",
            "baseline": {"status": "observed", "value": 0},
            "candidate": {"status": "observed", "value": candidate},
        }
        for index in range(count)
    ]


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


@pytest.mark.parametrize("cases", (10, 12, 13, 87))
def test_generated_policy_round_trips_without_reading_outcomes_for_sampling(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], cases: int
) -> None:
    input_path, policy_path, fixture = _files(tmp_path, "12")
    data = fixture["input"]
    data["cases"] = _synthetic_cases(cases)
    input_path.write_text(json.dumps(data))
    source = ["statistics-paired", "--input", str(input_path)]
    generate = [*source, "--make-policy", "--seed-hex", "ab" * 32, "--replicates", "64"]
    if cases > EXACT_MAX_CASES:
        generate += ["--sign-iterations", "64"]
    assert main([*generate, "--json"]) == 0
    initial = _result(capsys)
    assert initial["independent_units"] is False
    assert ("sign_vectors" in initial) == (cases > EXACT_MAX_CASES)
    assert all(0 <= cell < cases for row in initial["bootstrap_indices"] for cell in row)
    if cases == GOLDEN_CASES:
        # Reperformed independently with Node's SHA-256 and big-endian u64 extraction.
        assert [row[:8] for row in initial["bootstrap_indices"][:2]] == [
            [9, 1, 7, 7, 11, 4, 12, 10],
            [10, 0, 6, 9, 1, 1, 10, 8],
        ]
        assert [row[:8] for row in initial["sign_vectors"][:2]] == [
            [1, 1, -1, 1, 1, -1, -1, -1],
            [-1, 1, 1, -1, 1, -1, 1, -1],
        ]
    data["cases"][0]["candidate"]["value"] = 0
    input_path.write_text(json.dumps(data))
    assert main([*generate, "--json"]) == 0
    assert _result(capsys) == initial
    assert (
        main(
            [
                *generate,
                *ALL_ASSUMPTIONS,
                "--json",
            ]
        )
        == 0
    )
    generated = capsys.readouterr()
    assert generated.err == ""
    assert "synthetic-" not in generated.out and str(input_path) not in generated.out
    policy_path.write_text(generated.out)
    analyze = [*source, "--policy", str(policy_path), "--json"]
    assert main(analyze) == 0
    result = _result(capsys)
    assert result["result"]["state"] == "measured"
    assert "smallest_reachable_p" not in result["result"]["test"]
    assert main([*analyze, "--include-mc-resolution"]) == 0
    with_resolution = _result(capsys)
    if cases > EXACT_MAX_CASES:
        assert with_resolution["schema"] == MC_REPORT_SCHEMA
        assert with_resolution["result"]["schema"] == MC_RESULT_SCHEMA
        with_resolution["schema"] = result["schema"]
        with_resolution["result"]["schema"] = result["result"]["schema"]
        test = with_resolution["result"]["test"]
        assert test.pop("smallest_reachable_p") == 1 / 65
        assert test["p_value"] == 1 / 65 and test["extreme"] == 0
    assert with_resolution == result


def _policy_save_example() -> str:
    guide = (ROOT / "AGENT_USAGE.md").read_text()
    blocks = re.findall(r"```sh\n(.*?)\n```", guide, re.DOTALL)
    (example,) = (block for block in blocks if "eosa statistics-paired --make-policy" in block)
    return example


def _limit_file_writes(command: list[str]) -> list[str]:
    return [
        sys.executable,
        "-c",
        "import os, resource, sys; limit=int(sys.argv[1]); "
        "resource.setrlimit(resource.RLIMIT_FSIZE, (limit, limit)); "
        "os.execv(sys.argv[2], sys.argv[2:])",
        str(WRITE_LIMIT_BYTES),
        *command,
    ]


def test_documented_policy_save_replaces_only_after_success(tmp_path: Path) -> None:
    input_path, _, fixture = _files(tmp_path, "12")
    fixture["input"]["cases"] = _synthetic_cases(87)
    input_path.write_text(json.dumps(fixture["input"]))
    target = tmp_path / "generated-policy.json"
    previous = b'{"previous":"saved policy"}\n'
    target.write_bytes(previous)
    inode = target.stat().st_ino
    environment = os.environ | {
        "PATH": str(Path(sys.executable).parent) + os.pathsep + os.environ["PATH"],
        "EOSA_PAIRED_INPUT": str(input_path),
        "EOSA_PAIRED_REPLICATES": "10000",
        "EOSA_PAIRED_SIGN_ITERATIONS": "10000",
    }
    command = ["/bin/sh", "-c", _policy_save_example()]
    refused = subprocess.run(
        command, cwd=tmp_path, env=environment, capture_output=True, check=False
    )
    assert (refused.returncode, refused.stdout) == (ERROR_EXIT, b"")
    assert json.loads(refused.stderr)["code"] == "COMPUTATION_LIMIT_EXCEEDED"
    assert target.read_bytes() == previous and target.stat().st_ino == inode
    assert not list(tmp_path.glob("generated-policy.json.*"))

    environment |= {"EOSA_PAIRED_REPLICATES": "5000", "EOSA_PAIRED_SIGN_ITERATIONS": "5000"}
    refused = subprocess.run(
        _limit_file_writes(command), cwd=tmp_path, env=environment, capture_output=True, check=False
    )
    assert (refused.returncode, refused.stdout) == (ERROR_EXIT, b"")
    assert json.loads(refused.stderr)["reason"] == "OUTPUT_WRITE_FAILED"
    assert target.read_bytes() == previous and target.stat().st_ino == inode
    assert not list(tmp_path.glob("generated-policy.json.*"))

    environment |= {"EOSA_PAIRED_REPLICATES": "64", "EOSA_PAIRED_SIGN_ITERATIONS": "64"}
    original_input = input_path.read_bytes()
    recheck_input = tmp_path / "changed-input.json"
    fixture["input"]["cases"].pop()
    recheck_input.write_text(json.dumps(fixture["input"]))
    wrapper = tmp_path / "eosa"
    wrapper.write_text(
        "#!/bin/sh\n"
        'if [ "$2" = --make-policy ]; then\n'
        '  "$EOSA_TEST_EXECUTABLE" "$@" && cp "$EOSA_TEST_RECHECK" "$EOSA_PAIRED_INPUT"\n'
        "else\n"
        '  exec "$EOSA_TEST_EXECUTABLE" "$@"\n'
        "fi\n"
    )
    wrapper.chmod(0o700)
    refused = subprocess.run(
        command,
        cwd=tmp_path,
        env=environment
        | {
            "PATH": str(tmp_path) + os.pathsep + environment["PATH"],
            "EOSA_TEST_EXECUTABLE": str(Path(sys.executable).with_name("eosa")),
            "EOSA_TEST_RECHECK": str(recheck_input),
        },
        capture_output=True,
        check=False,
    )
    assert (refused.returncode, refused.stdout) == (ERROR_EXIT, b"")
    assert json.loads(refused.stderr)["reason"] == "BOOTSTRAP_ROW_LENGTH_NOT_PLANNED_CASES"
    assert target.read_bytes() == previous and target.stat().st_ino == inode
    assert not list(tmp_path.glob("generated-policy.json.*"))
    input_path.write_bytes(original_input)

    generated = subprocess.run(
        command, cwd=tmp_path, env=environment, capture_output=True, check=True
    )
    assert (generated.stdout, generated.stderr) == (b"", b"")
    assert target.stat().st_ino != inode
    policy = json.loads(target.read_bytes())
    validate(
        packaged_validator("goppi_eosa.paired_binary_common_policy.v1"),
        policy,
        EvidenceError,
        "INVALID_INPUT",
    )
    assert not list(tmp_path.glob("generated-policy.json.*"))


def test_documented_policy_save_cleans_up_after_term(tmp_path: Path) -> None:
    target = tmp_path / "generated-policy.json"
    target.write_bytes(b"saved policy\n")
    wrapper = tmp_path / "eosa"
    wrapper.write_text('#!/bin/sh\n: > "$EOSA_TEST_READY"\nexec sleep 600\n')
    wrapper.chmod(0o700)
    ready = tmp_path / "ready"
    environment = os.environ | {
        "PATH": str(tmp_path) + os.pathsep + os.environ["PATH"],
        "EOSA_TEST_READY": str(ready),
    }
    with subprocess.Popen(
        ["/bin/sh", "-c", _policy_save_example()],
        cwd=tmp_path,
        env=environment,
        start_new_session=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    ) as process:
        try:
            deadline = time.monotonic() + CHILD_LIMIT_SECONDS
            while not ready.exists() and time.monotonic() < deadline:
                time.sleep(0.02)
            assert ready.exists() and list(tmp_path.glob("generated-policy.json.*"))
            os.killpg(process.pid, signal.SIGTERM)
            process.communicate(timeout=CHILD_LIMIT_SECONDS)
            assert process.returncode != 0
        finally:
            # The shell can end while its children stay. macOS reports a group that has only
            # ended processes with PermissionError.
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
    assert target.read_bytes() == b"saved policy\n"
    assert not list(tmp_path.glob("generated-policy.json.*"))


@pytest.mark.parametrize("failure", ("write", "short", "flush"))
def test_report_output_refuses_write_and_flush_failures(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    class FailingOutput(StringIO):
        def write(self, text: str) -> int:
            if failure == "write":
                raise OSError("private destination")
            return super().write(text[:-1] if failure == "short" else text)

        def flush(self) -> None:
            if failure == "flush":
                raise OSError("private destination")
            super().flush()

    with monkeypatch.context() as context:
        context.setattr(sys, "stdout", FailingOutput())
        assert (
            main(
                [
                    "statistics-bounds",
                    "--input",
                    str(ROOT / "fixtures/examples/statistics/common-input.json"),
                    "--json",
                ]
            )
            == ERROR_EXIT
        )
    error = capsys.readouterr().err
    assert "private destination" not in error
    assert json.loads(error)["reason"] == "OUTPUT_WRITE_FAILED"


def test_large_generated_policy_through_cli_process_and_failure_paths(tmp_path: Path) -> None:
    input_path, policy_path, fixture = _files(tmp_path, "12")
    cases = 87
    fixture["input"]["cases"] = _synthetic_cases(cases)
    input_path.write_text(json.dumps(fixture["input"]))
    command = [
        sys.executable,
        "-m",
        "eosa.cli.main",
        "statistics-paired",
        "--input",
        str(input_path),
    ]
    generate = [*command, "--make-policy", "--seed-hex", "ab" * 32, *ALL_ASSUMPTIONS, "--json"]
    generated = subprocess.run(generate, capture_output=True, check=True)
    assert generated.stderr == b""
    assert len(generated.stdout) > ONE_MIB
    policy = json.loads(generated.stdout)
    assert policy["bootstrap_replicates"] == policy["sign_flip_iterations"] == LARGE_REPLICATES
    policy_path.write_bytes(generated.stdout)
    analyze = [*command, "--policy", str(policy_path), "--include-mc-resolution", "--json"]
    measured = subprocess.run(analyze, capture_output=True, check=True)
    result = json.loads(measured.stdout)["result"]
    assert result["state"] == "measured"
    assert result["effect"] == result["interval"]["low"] == result["interval"]["high"] == 1
    assert result["test"]["p_value"] == result["test"]["smallest_reachable_p"] == 1 / 5001
    refused = subprocess.run([*generate, "--replicates", "10000"], capture_output=True, check=False)
    assert (refused.returncode, refused.stdout) == (ERROR_EXIT, b"")
    assert json.loads(refused.stderr)["code"] == "COMPUTATION_LIMIT_EXCEEDED"
    assert policy_path.read_bytes() == generated.stdout
    partial_path = tmp_path / "partial.json"
    with partial_path.open("wb") as destination:
        refused = subprocess.run(
            _limit_file_writes(generate), stdout=destination, stderr=subprocess.PIPE, check=False
        )
    assert refused.returncode == ERROR_EXIT
    assert json.loads(refused.stderr)["reason"] == "OUTPUT_WRITE_FAILED"
    assert partial_path.stat().st_size <= WRITE_LIMIT_BYTES
    if sys.platform == "linux":
        assert partial_path.stat().st_size == WRITE_LIMIT_BYTES
    oversized = tmp_path / "oversized-policy.json"
    with oversized.open("wb") as stream:
        stream.truncate(POLICY_MAX_BYTES + 1)
    refused = subprocess.run(
        [*command, "--policy", str(oversized), "--json"], capture_output=True, check=False
    )
    assert (refused.returncode, refused.stdout) == (ERROR_EXIT, b"")
    assert json.loads(refused.stderr)["reason"] == "BYTE_LIMIT_EXCEEDED"
    assert oversized.stat().st_size == POLICY_MAX_BYTES + 1


def test_declaration_seed_uses_raw_bytes_and_does_not_assert_preregistration(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    input_path, policy_path, _ = _files(tmp_path, "12")
    declaration = tmp_path / "declaration.json"
    raw = (ROOT / "fixtures/examples/statistics/selection-input.json").read_bytes()
    declaration.write_bytes(raw)
    source = ["statistics-paired", "--input", str(input_path)]
    generate = [*source, "--make-policy", "--replicates", "64", "--json"]
    assert main([*generate, "--seed-from-declaration", str(declaration)]) == 0
    generated = capsys.readouterr()
    assert generated.err == ""
    assert main([*generate, "--seed-hex", hashlib.sha256(raw).hexdigest()]) == 0
    assert capsys.readouterr().out == generated.out
    policy = json.loads(generated.out)
    assert not policy["pre_outcome_uniform_sampling"]
    policy_path.write_text(generated.out)
    assert main([*source, "--policy", str(policy_path), "--json"]) == 0
    result = _result(capsys)["result"]
    assert (result["state"], result["reason"]) == ("not_measured", "independent_units_unasserted")

    invalid = json.loads(raw)
    invalid["result"] = "private_value"
    declaration.write_text(json.dumps(invalid))
    assert main([*generate, "--seed-from-declaration", str(declaration)]) == ERROR_EXIT
    refused = capsys.readouterr()
    assert refused.out == "" and "private_value" not in refused.err
    assert json.loads(refused.err)["reason"] == "RESULT_VALUES_NOT_ALLOWED"


@pytest.mark.parametrize("candidate,expected", ((1, 1 / 65), (0, 1.0)))
def test_mc_summary_distinguishes_resolution_from_reported_p(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], candidate: int, expected: float
) -> None:
    input_path, policy_path, fixture = _files(tmp_path, "13")
    fixture["input"]["cases"] = _synthetic_cases(13, candidate=candidate)
    input_path.write_text(json.dumps(fixture["input"]))
    policy = fixture["policy"]
    policy["sign_vectors"] = [[-1, *([1] * 12)] for _ in range(64)]
    policy_path.write_text(json.dumps(policy))
    command = ["statistics-paired", "--input", str(input_path), "--policy", str(policy_path)]
    assert main([*command, "--include-mc-resolution", "--json"]) == 0
    test = _result(capsys)["result"]["test"]
    assert test["p_value"] == expected
    assert test["smallest_reachable_p"] == 1 / 65
    assert main([*command, "--view", "summary"]) == 0
    streams = capsys.readouterr()
    assert streams.err == ""
    assert f"p = {expected:.6g}" in streams.out
    assert "Smallest attainable Monte Carlo p = 0.0153846" in streams.out
    assert ("reported p is at this floor" in streams.out) == (candidate == 1)
    assert "p <=" not in streams.out
    assert "gives no upper bound on the underlying p-value" in streams.out


def test_fixed_condition_changes_coverage_and_zero_effect_can_mean_both_fail(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    input_path, policy_path, fixture = _files(tmp_path, "12")
    data = fixture["input"]
    policy = fixture["policy"]
    policy["bootstrap_indices"] = [[0, 1]] * policy["bootstrap_replicates"]
    policy_path.write_text(json.dumps(policy))
    command = [
        "statistics-paired",
        "--input",
        str(input_path),
        "--policy",
        str(policy_path),
        "--json",
    ]
    for include_integrity_check in (False, True):
        # Both arms satisfy the format check and both fail the fixed integrity check.
        checks = {"format": True, "integrity": False}
        checklist = ("format", "integrity") if include_integrity_check else ("format",)
        outcome = int(all(checks[criterion] for criterion in checklist))
        data["cases"] = _synthetic_cases(2, candidate=outcome)
        for case in data["cases"]:
            case["baseline"]["value"] = outcome
        input_path.write_text(json.dumps(data))
        assert main(command) == 0
        result = _result(capsys)["result"]
        assert result["state"] == "measured" and result["effect"] == 0
        assert result["transitions"]["fail_fail"] == (2 if include_integrity_check else 0)
        assert result["transitions"]["pass_pass"] == (0 if include_integrity_check else 2)

    # A shared run leaves case independence unasserted, though the outcomes are observable.
    policy["independent_units"] = False
    policy_path.write_text(json.dumps(policy))
    assert main(command) == 0
    result = _result(capsys)["result"]
    assert (result["state"], result["reason"], result["test"]) == (
        "not_measured",
        "independent_units_unasserted",
        None,
    )
    data["cases"] = data["cases"][:1]
    input_path.write_text(json.dumps(data))
    policy["bootstrap_indices"] = [[0]] * policy["bootstrap_replicates"]
    policy_path.write_text(json.dumps(policy))
    assert main(command) == 0
    result = _result(capsys)["result"]
    assert (result["state"], result["reason"], result["test"]) == (
        "not_measured",
        "insufficient_cases",
        None,
    )
    del data["cases"][0]["baseline"]
    input_path.write_text(json.dumps(data))
    assert main(command) == ERROR_EXIT
    refused = capsys.readouterr()
    assert refused.out == ""
    assert json.loads(refused.err)["reason"] == "SCHEMA_VALIDATION_FAILED"


@pytest.mark.parametrize(
    "name,field,edit,expected",
    (
        (
            "13",
            "sign_vectors",
            None,
            ("POLICY_SIGN_VECTORS_REQUIRED_ABOVE_EXACT_LIMIT", "/policy/sign_vectors"),
        ),
        (
            "13",
            "sign_flip_iterations",
            None,
            ("POLICY_SIGN_VECTORS_REQUIRED_ABOVE_EXACT_LIMIT", "/policy/sign_flip_iterations"),
        ),
        (
            "12",
            "sign_flip_iterations",
            64,
            ("POLICY_SIGN_VECTORS_NOT_ALLOWED_AT_EXACT_LIMIT", "/policy/sign_flip_iterations"),
        ),
        ("12", "alpha", None, ("POLICY_MEMBER_MISSING", "/policy/alpha")),
        ("12", "private_member", "private_value", ("POLICY_UNKNOWN_MEMBER", "/policy")),
        (
            "12",
            "bootstrap_indices",
            [[0]] * 64,
            ("BOOTSTRAP_ROW_LENGTH_NOT_PLANNED_CASES", "/policy/bootstrap_indices/0"),
        ),
    ),
)
def test_invalid_policy_names_only_known_fields(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    name: str,
    field: str,
    edit: object,
    expected: tuple[str, str],
) -> None:
    input_path, policy_path, fixture = _files(tmp_path, name)
    policy = fixture["policy"]
    if edit is None:
        del policy[field]
    else:
        policy[field] = edit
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
    assert "private_" not in streams.err and str(policy_path) not in streams.err
    error = json.loads(streams.err)
    assert (error["reason"], error["location"]) == expected
    validate(packaged_validator("evidence_error.v2"), error, EvidenceError, "INVALID_INPUT")
    assert "schema_failure" not in error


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
