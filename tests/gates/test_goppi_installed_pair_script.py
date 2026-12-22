"""Adversarial boundaries for the optional installed-pair acceptance script."""

from __future__ import annotations

import copy
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import time
from pathlib import Path
from typing import Any, Literal, cast

import pytest
from _child_limit import CHILD_LIMIT_SECONDS
from _script_loader import load_module_from_path

ROOT = Path(__file__).resolve().parents[2]
CANDIDATE_FIXTURE_MEMBERS = 8
check = cast(
    Any,
    load_module_from_path(
        "check_goppi_installed_pair", ROOT / "scripts/check_goppi_installed_pair.py"
    ),
)
CANDIDATE_005 = check.CONFORMANCE / "goppi-execution-v2-candidate-005"
EXPORTED = "paired-exchange-v2/paired/execution.json"


def _candidate_pins(version: str = "0.0.5") -> tuple[dict[str, Any], str]:
    pins = json.loads((check.FIXTURE_V2 / "pins.json").read_bytes())
    candidate = "a" * 64
    source_commit = "c" * 40
    pins["release"] = {
        "goppi_version": version,
        "source_commit": source_commit,
        "tarball_sha256": candidate,
    }
    pins["candidate_verification"] = {
        "schema": check.candidate_pin.CANDIDATE_EVIDENCE_SCHEMA,
        "goppi_version": version,
        "source_commit": source_commit,
        "tarball_sha256": candidate,
        "package_json_sha256": "b" * 64,
        "status": "match",
    }
    return pins, "sha256:" + candidate


@pytest.mark.parametrize("version", ["0.0.5", "0.0.6"])
def test_candidate_record_can_differ_from_fixture_provenance(version: str) -> None:
    pins, actual = _candidate_pins(version)
    fixture_sha256 = pins["goppi_tarball_sha256"]
    version, record = check.candidate_identity(pins, actual)
    assert version == pins["release"]["goppi_version"]
    assert record["evidence"] == "committed_candidate_verification"
    assert actual != "sha256:" + fixture_sha256
    assert pins["goppi_tarball_sha256"] == fixture_sha256


def test_candidate_fixture_pin_keeps_exact_member_and_source_claims(tmp_path: Path) -> None:
    fixture = json.loads((CANDIDATE_005 / "pins.json").read_bytes())
    work = tmp_path / "candidate"
    work.mkdir()
    assert check.select_candidate_fixture("0.0.5") == CANDIDATE_005
    exchange, rejections, checked, export_hash = check.snapshot_candidate_fixture(work, "0.0.5")
    assert checked == fixture
    assert len(checked["members"]) == CANDIDATE_FIXTURE_MEMBERS
    assert checked["producer"]["source_commit"] == (
        "22aff618b0657ea5f4e9ba06b6ca6eb0c624bd83"
    )
    assert export_hash == "7002266400de3e7421646e134bcaa69d5f7c9e3afe269bf4c58fb347b8d31920"
    assert (exchange / "paired/execution.json").is_file()
    assert (rejections / "refused-v2-schema-corrupt/paired/schema.json").is_file()


@pytest.mark.parametrize(
    "field", ["source_commit", "producer", "members", "goppi_tarball_sha256"]
)
def test_candidate_record_cannot_replace_fixture_provenance(field: str) -> None:
    fixture = json.loads((CANDIDATE_005 / "pins.json").read_bytes())
    candidate = copy.deepcopy(fixture)
    check.validate_candidate_fixture_provenance(fixture, candidate)
    candidate[field] = "changed"
    with pytest.raises(check.Failure) as caught:
        check.validate_candidate_fixture_provenance(fixture, candidate)
    assert caught.value.reason == "CANDIDATE_FIXTURE_PROVENANCE_MISMATCH"
    assert caught.value.next_action == "CORRECT_ARGUMENTS"


def test_candidate_refusal_uses_its_own_phase_and_public_error() -> None:
    expected = check.CANDIDATE_V2_REFUSAL_EXPECTATIONS
    name = "refused-v2-schema-corrupt"
    check.validate_v2_refusal_case_names([name], expected)
    refusal = expected[name]
    payload = {
        "schema": "evidence_error.v2",
        "code": refusal.code,
        "reason": refusal.reason,
        "location": refusal.location,
        "exit_code": refusal.exit_code,
        "next_action": refusal.next_action,
        "retryable": refusal.retryable,
    }
    result = subprocess.CompletedProcess([], refusal.exit_code, b"", json.dumps(payload).encode())
    assert check.validate_v2_eosa_refusal(result, name, expected) == "pre_verifier"
    with pytest.raises(check.Failure, match="FIXTURE_V2_REFUSAL_SET_DRIFT"):
        check.validate_v2_refusal_case_names([], expected)


def _vendor_candidate(version: str, name: str) -> Path:
    """Write a synthetic fixture into the patched root from 0.0.5 bytes. It is not an export."""
    fixture = shutil.copytree(CANDIDATE_005, check.CONFORMANCE / f"goppi-execution-v2-{name}")
    exported = fixture / EXPORTED
    exported.write_bytes(
        exported.read_bytes().replace(
            b'"package_version":"0.0.5"', f'"package_version":"{version}"'.encode()
        )
    )
    pins = json.loads((fixture / "pins.json").read_bytes())
    pins["producer"]["goppi_version"] = version
    pins["members"][EXPORTED] = {
        "bytes": exported.stat().st_size,
        "sha256": check.digest(exported),
    }
    (fixture / "pins.json").write_text(json.dumps(pins), encoding="utf-8")
    return fixture


@pytest.fixture
def vendored(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """An empty fixture root. Fixtures for versions without a release exist only here."""
    root = tmp_path / "conformance"
    root.mkdir()
    monkeypatch.setattr(check, "CONFORMANCE", root)
    return root


@pytest.mark.usefixtures("vendored")
def test_the_record_and_not_the_directory_name_selects_the_fixture() -> None:
    newer = _vendor_candidate("0.0.6", "candidate-005")
    older = _vendor_candidate("0.0.5", "candidate-006")
    assert check.select_candidate_fixture("0.0.6") == newer
    assert check.select_candidate_fixture("0.0.5") == older


@pytest.mark.usefixtures("vendored")
@pytest.mark.parametrize(
    ("versions", "reason", "action"),
    [
        (("0.0.5",), "CANDIDATE_FIXTURE_NOT_FOUND", "ADD_CANDIDATE_FIXTURE"),
        ((), "CANDIDATE_FIXTURE_NOT_FOUND", "ADD_CANDIDATE_FIXTURE"),
        (("0.0.6", "0.0.6"), "CANDIDATE_FIXTURE_AMBIGUOUS", "CORRECT_FIXTURE_RECORD"),
    ],
)
def test_a_version_needs_exactly_one_fixture_and_never_an_older_one(
    versions: tuple[str, ...], reason: str, action: str
) -> None:
    for index, version in enumerate(versions):
        _vendor_candidate(version, f"candidate-{index}")
    with pytest.raises(check.Failure) as caught:
        check.select_candidate_fixture("0.0.6")
    assert caught.value.payload() == {
        "phase": "snapshot",
        "reason": reason,
        "location": "/candidate_fixtures/0.0.6",
        "next_action": action,
    }


@pytest.mark.usefixtures("vendored")
@pytest.mark.parametrize(
    ("record", "reason"),
    [
        (None, "CANDIDATE_FIXTURE_RECORD_MISSING"),
        (b"{", "CANDIDATE_FIXTURE_RECORD_INVALID"),
        (b"[]", "CANDIDATE_FIXTURE_RECORD_INVALID"),
        ({"schema": "other"}, "CANDIDATE_FIXTURE_RECORD_INVALID"),
        ({"producer": None}, "CANDIDATE_FIXTURE_RECORD_INVALID"),
        ({"producer": {}}, "CANDIDATE_FIXTURE_RECORD_INVALID"),
        ({"producer": {"goppi_version": 6}}, "CANDIDATE_FIXTURE_RECORD_INVALID"),
        ({"producer": {"goppi_version": "0.0.6-rc.1"}}, "CANDIDATE_FIXTURE_RECORD_INVALID"),
    ],
)
def test_an_unusable_record_stops_selection_beside_a_matching_one(
    record: bytes | dict[str, object] | None, reason: str
) -> None:
    _vendor_candidate("0.0.6", "candidate-006")
    pins = _vendor_candidate("0.0.5", "candidate-broken") / "pins.json"
    if record is None:
        pins.unlink()
    elif isinstance(record, bytes):
        pins.write_bytes(record)
    else:
        pins.write_text(json.dumps({**json.loads(pins.read_bytes()), **record}), encoding="utf-8")
    with pytest.raises(check.Failure) as caught:
        check.select_candidate_fixture("0.0.6")
    assert (caught.value.reason, caught.value.location, caught.value.next_action) == (
        reason,
        "/candidate_fixtures/goppi-execution-v2-candidate-broken",
        "CORRECT_FIXTURE_RECORD",
    )


@pytest.mark.parametrize(
    ("fault", "reason"),
    [
        ("changed_member", "FIXTURE_V2_BYTES_DRIFT"),
        ("relabelled_old_export", "CANDIDATE_FIXTURE_VERSION_MISMATCH"),
    ],
)
def test_selected_fixture_bytes_must_match_its_record(
    tmp_path: Path, vendored: Path, fault: str, reason: str
) -> None:
    fixture = _vendor_candidate("0.0.6", "candidate-006")
    if fault == "changed_member":
        rows = fixture / "paired-exchange-v2/paired/rows.jsonl"
        rows.write_bytes(rows.read_bytes()[:-1] + b" ")
    else:
        shutil.copyfile(CANDIDATE_005 / EXPORTED, fixture / EXPORTED)
        pins = json.loads((fixture / "pins.json").read_bytes())
        original = json.loads((CANDIDATE_005 / "pins.json").read_bytes())
        pins["members"][EXPORTED] = original["members"][EXPORTED]
        (fixture / "pins.json").write_text(json.dumps(pins), encoding="utf-8")
    assert check.select_candidate_fixture("0.0.6").parent == vendored
    with pytest.raises(check.Failure) as caught:
        check.snapshot_candidate_fixture(tmp_path, "0.0.6")
    assert caught.value.reason == reason


@pytest.mark.parametrize(
    "fixture",
    sorted(check.CONFORMANCE.glob(check.CANDIDATE_FIXTURES)),
    ids=lambda fixture: cast(Path, fixture).name,
)
def test_every_vendored_candidate_fixture_is_ready_for_its_release(
    tmp_path: Path, fixture: Path
) -> None:
    pins = json.loads((fixture / "pins.json").read_bytes())
    version = pins["producer"]["goppi_version"]
    assert check.select_candidate_fixture(version) == fixture
    # Goppi's release check finds this directory by the patch number.
    assert fixture.name == f"goppi-execution-v2-candidate-{int(version.split('.')[2]):03d}"
    assert pins["producer"]["source_commit"] == pins["source_commit"]
    assert pins["producer"]["origin_tarball_sha256"] == pins["goppi_tarball_sha256"]
    _, rejections, _, _ = check.snapshot_candidate_fixture(tmp_path, version)
    check.validate_v2_refusal_case_names(
        [case.name for case in rejections.iterdir()], check.CANDIDATE_V2_REFUSAL_EXPECTATIONS
    )


@pytest.mark.parametrize(
    "fixture",
    sorted(check.CONFORMANCE.glob(check.CANDIDATE_FIXTURES)),
    ids=lambda fixture: cast(Path, fixture).name,
)
def test_every_vendored_candidate_export_has_only_its_two_directories(fixture: Path) -> None:
    """A copy into an existing fixture leaves the new export in ``exchange/`` beside old files."""
    exported = {path.name for path in (fixture / "paired-exchange-v2").iterdir()}
    assert exported == {"paired", "trajectory"}


def test_the_release_pin_has_a_vendored_candidate_fixture() -> None:
    """A new release pin cannot reach main before the fixture that its pair check needs."""
    committed = json.loads((check.FIXTURE_V2 / "pins.json").read_bytes())
    release = committed["release"]
    fixture = json.loads(
        (check.select_candidate_fixture(release["goppi_version"]) / "pins.json").read_bytes()
    )
    record = {
        **fixture,
        "release": release,
        "candidate_verification": committed["candidate_verification"],
    }
    check.validate_candidate_fixture_provenance(fixture, record)
    version, _ = check.candidate_identity(record, "sha256:" + release["tarball_sha256"])
    assert version == release["goppi_version"]


def _candidate_review(export_hash: str, version: str) -> dict[str, Any]:
    return {
        "schema": check.CONTRACTS["eosa_review_v2"],
        "state": "analyzed",
        "populations": {
            "case_stage_repeat_pairs": check.CANDIDATE_V2_REPEAT_PAIRS,
            "paired_rows": check.CANDIDATE_V2_PAIRED_ROWS,
            "primary_repeat_pairs": check.CANDIDATE_V2_REPEAT_PAIRS,
            "stage_case_slots": check.CANDIDATE_V2_REPEAT_PAIRS,
            "unique_source_case_ids": 24,
        },
        "cycle": {"status": "stopped", "stages_absent_from_export": []},
        "authority": dict(check.REVIEW_AUTHORITY),
        "trust_scope": {**check.REVIEW_TRUST, "outcome_harness_binding": "v1_not_reverified"},
        "stages": [
            {"stage": stage, "execution_status": "evaluated", "classification": class_name,
             "not_run_reason": None}
            for stage, class_name in (
                ("same_batch", "screened"), ("held_in", "screened"),
                ("held_out", "indeterminate")
            )
        ],
        "producer_declarations": {
            "builds": {"identity_assurance": "self_reported", "independently_verified": False,
                       "export": {"dir_hash": export_hash, "package_version": version}}
        },
        "comparisons": [
            {"difference": {"state": "unavailable", "outcome_changed": True},
             "baseline": {"outcome": {"scored_value": False}},
             "candidate": {"outcome": {"scored_value": True}}}
            for _ in range(check.CANDIDATE_V2_REPEAT_PAIRS)
        ],
    }


@pytest.mark.parametrize(
    "mutation", ["population", "trust", "build_version", "comparison"]
)
def test_candidate_review_rejects_declared_drift(mutation: str) -> None:
    export_hash = "7002266400de3e7421646e134bcaa69d5f7c9e3afe269bf4c58fb347b8d31920"
    review = _candidate_review(export_hash, "0.0.5")
    check.validate_candidate_v2_review(review, export_hash, "0.0.5")
    if mutation == "population":
        review["populations"]["paired_rows"] += 1
    elif mutation == "trust":
        review["trust_scope"]["outcome_harness_binding"] = "v2_verified_against_patch_manifest"
    elif mutation == "build_version":
        review["producer_declarations"]["builds"]["export"]["package_version"] = "0.0.4"
    else:
        review["comparisons"][0]["difference"]["outcome_changed"] = False
    with pytest.raises(check.Failure, match="EOSA_CANDIDATE_V2_CONTRACT_DRIFT"):
        check.validate_candidate_v2_review(review, export_hash, "0.0.5")


@pytest.mark.parametrize(
    ("mutation", "reason"),
    [
        ("actual", "GOPPI_TARBALL_SHA256_MISMATCH"),
        ("record_hash", "GOPPI_CANDIDATE_RECORD_MISMATCH"),
        ("record_status", "GOPPI_CANDIDATE_RECORD_INVALID"),
        ("record_version", "GOPPI_CANDIDATE_RECORD_MISMATCH"),
        ("missing_record", "GOPPI_CANDIDATE_RECORD_MISMATCH"),
    ],
)
def test_candidate_record_or_bytes_mismatch_refuses(mutation: str, reason: str) -> None:
    pins, actual = _candidate_pins()
    if mutation == "actual":
        actual = "sha256:" + "d" * 64
    elif mutation == "record_hash":
        pins["candidate_verification"]["tarball_sha256"] = "d" * 64
    elif mutation == "record_status":
        pins["candidate_verification"]["status"] = "mismatch"
    elif mutation == "record_version":
        pins["candidate_verification"]["goppi_version"] = "0.0.4"
    else:
        del pins["candidate_verification"]
    with pytest.raises(check.Failure) as caught:
        check.candidate_identity(pins, actual)
    assert caught.value.reason == reason
    assert caught.value.next_action == "CORRECT_ARGUMENTS"


def test_fixture_member_mismatch_refuses_independently(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixture = shutil.copytree(check.FIXTURE_V2, tmp_path / "fixture-source")
    pins = json.loads((fixture / "pins.json").read_bytes())
    member = fixture / next(iter(pins["members"]))
    member.write_bytes(member.read_bytes() + b"x")
    monkeypatch.setattr(check, "FIXTURE_V2", fixture)
    work = tmp_path / "work"
    work.mkdir()
    with pytest.raises(check.Failure) as caught:
        check.snapshot_fixture_v2(work)
    assert caught.value.reason == "FIXTURE_V2_BYTES_DRIFT"


@pytest.mark.parametrize("name", ["eosa", "eosa-core"])
def test_installed_python_versions_must_match_candidate(name: str) -> None:
    summary = {
        "python_resolution": {
            "packages": [
                {"name": "eosa", "version": "0.0.5"},
                {"name": "eosa-core", "version": "0.0.5"},
            ]
        }
    }
    check.validate_installed_versions(summary, "0.0.5")
    next(item for item in summary["python_resolution"]["packages"] if item["name"] == name)[
        "version"
    ] = "0.0.4"
    with pytest.raises(check.Failure) as caught:
        check.validate_installed_versions(summary, "0.0.5")
    assert caught.value.reason == "EOSA_PACKAGE_VERSION_MISMATCH"


def test_goppi_package_version_and_manifest_match_candidate() -> None:
    pins, _ = _candidate_pins()
    package = check.PackageCli(
        check.candidate_pin.PACKAGE,
        "0.0.5",
        "dist/cli.js",
        "sha256:" + "b" * 64,
        "sha256:" + "c" * 64,
        (),
    )
    check.validate_goppi_candidate_package(package, pins, "0.0.5")
    with pytest.raises(check.Failure, match="GOPPI_PACKAGE_VERSION_MISMATCH"):
        check.validate_goppi_candidate_package(package._replace(version="0.0.4"), pins, "0.0.5")
    with pytest.raises(check.Failure, match="GOPPI_PACKAGE_METADATA_MISMATCH"):
        check.validate_goppi_candidate_package(
            package._replace(manifest_sha256="sha256:" + "d" * 64), pins, "0.0.5"
        )


def test_artifact_snapshots_survive_source_replacement(tmp_path: Path) -> None:
    inputs: dict[str, Path] = {}
    originals: dict[str, bytes] = {}
    for index, role in enumerate(check.ARTIFACT_ROLES):
        source = tmp_path / f"source-{index}"
        originals[role] = f"original-{role}".encode()
        source.write_bytes(originals[role])
        inputs[role] = source

    snapshots, identities = check.snapshot_artifacts(inputs, tmp_path / "private")
    for role, source in inputs.items():
        replacement = source.with_suffix(".replacement")
        replacement.write_bytes(b"replacement")
        os.replace(replacement, source)
        assert snapshots[role].read_bytes() == originals[role]
        assert identities[role]["sha256"] == check.digest(snapshots[role])


@pytest.mark.parametrize(
    ("mode", "expected"),
    [("flood", "PROCESS_OUTPUT_LIMIT"), ("timeout", "PROCESS_TIMEOUT")],
)
def test_process_failure_kills_descendants(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mode: str,
    expected: str,
) -> None:
    marker = tmp_path / "escaped"
    child = (
        f"import pathlib,time;time.sleep(.5);pathlib.Path({str(marker)!r}).write_text('escaped')"
    )
    action = "import os;os.write(1,b'x'*4096);os.write(2,b'y'*4096)" if mode == "flood" else "pass"
    parent = (
        "import subprocess,sys,time;"
        f"subprocess.Popen([sys.executable,'-c',{child!r}]);"
        f"{action};time.sleep(10)"
    )
    monkeypatch.setattr(check, "STDOUT_MAX_BYTES", 64 if mode == "flood" else 4096)
    monkeypatch.setattr(check, "STDERR_MAX_BYTES", 64 if mode == "flood" else 4096)
    limit = 0.1 if mode == "timeout" else CHILD_LIMIT_SECONDS
    monkeypatch.setattr(check, "DEADLINE_SECONDS", limit)

    with pytest.raises(check.Failure) as caught:
        check.run([sys.executable, "-c", parent], tmp_path)
    assert caught.value.reason == expected
    time.sleep(0.7)
    assert not marker.exists()


def test_runtime_environment_does_not_forward_provider_credentials(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "private")
    node = tmp_path / "artifacts/node"
    node.parent.mkdir()
    node.touch()
    env = check.isolated_env(tmp_path, node)

    assert "OPENAI_API_KEY" not in env
    assert env["UV_PYTHON_DOWNLOADS"] == "never"
    assert env["NPM_CONFIG_USERCONFIG"].startswith(str(tmp_path))
    assert env["UV_CACHE_DIR"].startswith(str(tmp_path))

    fake = tmp_path / "fake-goppi.py"
    fake.write_text(
        "import json,os;print(json.dumps({'credential':os.getenv('OPENAI_API_KEY')}))",
        encoding="utf-8",
    )
    result = check.native(Path(sys.executable), fake, tmp_path, tmp_path, env)
    assert json.loads(result.stdout) == {"credential": None}


def _positive_review() -> dict[str, Any]:
    stable = {
        "difference": {"outcome_changed": True},
        "baseline": {
            "outcome": {"status": "observed", "scored_value": False},
            "tool_status_counts": [{"tool_name": "read", "status": "error"}],
        },
        "candidate": {
            "outcome": {"status": "observed", "scored_value": True},
            "tool_status_counts": [{"tool_name": "read", "status": "ok"}],
        },
    }
    return {
        "schema": check.CONTRACTS["eosa_review"],
        "state": "analyzed",
        "trust_scope": dict(check.REVIEW_TRUST),
        "cycle": dict(check.REVIEW_CYCLE),
        "authority": dict(check.REVIEW_AUTHORITY),
        "populations": dict(check.POPULATIONS),
        "comparisons": [copy.deepcopy(stable) for _ in range(72)],
    }


@pytest.mark.parametrize("mutation", ["population", "stable_change", "undisclosed_cycle"])
def test_positive_review_rejects_population_or_semantic_drift(mutation: str) -> None:
    review = _positive_review()
    check.validate_review(review)
    if mutation == "population":
        review["populations"]["paired_rows"] = 143
    elif mutation == "undisclosed_cycle":
        review.pop("cycle")
    else:
        for comparison in review["comparisons"]:
            comparison["difference"]["outcome_changed"] = False
    with pytest.raises(check.Failure, match="EOSA_POSITIVE_CONTRACT_DRIFT"):
        check.validate_review(review)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("native_verification", "local_goppi_same_byte_snapshot"),
        ("verifier_identity_verified", True),
        ("content_closure", "self_consistent_content_closure"),
    ],
)
def test_positive_review_rejects_native_or_elevated_eosa_trust(
    field: str, value: object
) -> None:
    review = _positive_review()
    review["trust_scope"][field] = value
    with pytest.raises(check.Failure, match="EOSA_POSITIVE_CONTRACT_DRIFT"):
        check.validate_review(review)


def test_native_missing_trajectory_reason_is_exact() -> None:
    native = subprocess.CompletedProcess(
        [],
        3,
        json.dumps({"data": {"storage_code": "WRONG_REASON"}}).encode(),
        b"",
    )
    audit = subprocess.CompletedProcess(
        [],
        2,
        b"",
        json.dumps({"reason": "TRAJECTORY_COMPLETE_HANDOFF_REQUIRED"}).encode(),
    )
    with pytest.raises(check.Failure, match="NATIVE_MISSING_TRAJECTORY_REASON_DRIFT"):
        check.validate_missing(native, audit)


V2_PRE_VERIFIER_REFUSAL_NAMES = {
    "malformed-assignment-commitment",
    "malformed-export-build",
    "missing-execution-binding",
    "missing-export-build",
    "not-run-stage-build",
    "not-run-stage-rows",
    "runner-default-level-mismatch",
    "split-salt-limit-mismatch",
    "unknown-classification",
    "unknown-not-run-reason",
}
V2_AFTER_VERIFIER_REFUSAL_NAMES = {
    "missing-trajectory-binding",
    "runner-model-mismatch",
    "trajectory-assignment-mismatch",
}


def test_v2_refusal_expectations_pin_exact_fixture_set_and_public_errors() -> None:
    fixture_root = ROOT / "fixtures/conformance/goppi-execution-v2/paired-exchange-v2-rejections"
    fixture_names = {
        path.name for path in fixture_root.iterdir() if path.is_dir()
    }
    expected_names = V2_PRE_VERIFIER_REFUSAL_NAMES | V2_AFTER_VERIFIER_REFUSAL_NAMES
    assert fixture_names == expected_names == set(check.V2_REFUSAL_EXPECTATIONS)
    assert len(fixture_names) == check.V2_REFUSAL_CASES
    check.validate_v2_refusal_case_names(sorted(expected_names))
    assert check.V2_PRE_VERIFIER_REFUSAL == check.V2RefusalExpectation(
        phase="pre_verifier",
        code="INPUT_BINDING_MISMATCH",
        reason="GOPPI_VERIFIER_BINDING_MISMATCH",
        location="/trajectory/manifest.json",
        exit_code=2,
        next_action="CORRECT_INPUT_BINDING",
        retryable=False,
    )
    assert check.V2_AFTER_VERIFIER_REFUSAL == check.V2RefusalExpectation(
        phase="after_verifier",
        code="INVALID_INPUT",
        reason="GOPPI_VERIFIER_REFUSED",
        location="/exchange",
        exit_code=2,
        next_action="CORRECT_INPUT",
        retryable=False,
    )
    assert {
        name
        for name, expected in check.V2_REFUSAL_EXPECTATIONS.items()
        if expected.phase == "pre_verifier"
    } == V2_PRE_VERIFIER_REFUSAL_NAMES
    assert {
        name
        for name, expected in check.V2_REFUSAL_EXPECTATIONS.items()
        if expected.phase == "after_verifier"
    } == V2_AFTER_VERIFIER_REFUSAL_NAMES
    assert all(
        check.V2_REFUSAL_EXPECTATIONS[name] == check.V2_PRE_VERIFIER_REFUSAL
        for name in V2_PRE_VERIFIER_REFUSAL_NAMES
    )
    assert all(
        check.V2_REFUSAL_EXPECTATIONS[name] == check.V2_AFTER_VERIFIER_REFUSAL
        for name in V2_AFTER_VERIFIER_REFUSAL_NAMES
    )


@pytest.mark.parametrize("mutation", ["missing", "extra", "duplicate"])
def test_v2_refusal_case_set_rejects_fixture_drift(mutation: str) -> None:
    names = sorted(check.V2_REFUSAL_EXPECTATIONS)
    if mutation == "missing":
        names.pop()
    elif mutation == "extra":
        names.append("unrecognized-refusal")
    else:
        names.append(names[0])
    with pytest.raises(check.Failure, match="FIXTURE_V2_REFUSAL_SET_DRIFT"):
        check.validate_v2_refusal_case_names(names)


@pytest.mark.parametrize("case_name", sorted(check.V2_REFUSAL_EXPECTATIONS))
def test_v2_eosa_refusal_validates_each_case_contract(case_name: str) -> None:
    expected = check.V2_REFUSAL_EXPECTATIONS[case_name]
    payload = {
        "schema": "evidence_error.v2",
        "code": expected.code,
        "reason": expected.reason,
        "location": expected.location,
        "exit_code": expected.exit_code,
        "next_action": expected.next_action,
        "retryable": expected.retryable,
    }
    result = subprocess.CompletedProcess(
        [], expected.exit_code, b"", json.dumps(payload).encode()
    )
    assert check.validate_v2_eosa_refusal(result, case_name) == expected.phase


@pytest.mark.parametrize(
    ("case_name", "expected_phase"),
    [
        ("malformed-assignment-commitment", "pre_verifier"),
        ("missing-trajectory-binding", "after_verifier"),
    ],
)
def test_v2_refusal_report_marks_phase_as_inferred(
    case_name: str, expected_phase: Literal["pre_verifier", "after_verifier"]
) -> None:
    record = check.v2_refusal_check_record(case_name, expected_phase)
    assert record == {
        "name": "refusal_v2:" + case_name,
        "expected_phase": expected_phase,
        "phase_basis": "inferred_from_exact_public_error_contract",
        "status": "passed",
    }
    assert "phase" not in record


@pytest.mark.parametrize(
    "case_name", ["malformed-assignment-commitment", "missing-trajectory-binding"]
)
@pytest.mark.parametrize("field", ["code", "reason", "location", "exit_code", "next_action"])
def test_v2_eosa_refusal_rejects_each_public_error_field_drift(
    case_name: str, field: str
) -> None:
    expected = check.V2_REFUSAL_EXPECTATIONS[case_name]
    payload = {
        "schema": "evidence_error.v2",
        "code": expected.code,
        "reason": expected.reason,
        "location": expected.location,
        "exit_code": expected.exit_code,
        "next_action": expected.next_action,
        "retryable": expected.retryable,
    }
    result_exit_code = expected.exit_code
    if field == "exit_code":
        payload[field] = expected.exit_code + 1
        result_exit_code += 1
    else:
        payload[field] = "DRIFT"
    result = subprocess.CompletedProcess(
        [], result_exit_code, b"", json.dumps(payload).encode()
    )
    with pytest.raises(check.Failure, match="EOSA_V2_REFUSAL_DRIFT"):
        check.validate_v2_eosa_refusal(result, case_name)


@pytest.mark.parametrize("field", ["schema", "status", "code", "exit_code", "storage_code"])
def test_v2_native_refusal_requires_exact_command_and_storage_error(field: str) -> None:
    payload: dict[str, Any] = {
        "schema": "goppi.command_result.v1",
        "status": "refused",
        "code": "COMMAND_FAILED",
        "exit_code": 3,
        "data": {"storage_code": "PAIRED_VERIFY_EXCHANGE_INVALID"},
    }
    valid = subprocess.CompletedProcess([], 3, json.dumps(payload).encode(), b"")
    check.validate_v2_native_refusal(valid, "malformed-assignment-commitment")
    result_exit_code = 3
    if field == "storage_code":
        payload["data"][field] = "DRIFT"
    elif field == "exit_code":
        payload[field] = 4
        result_exit_code = 4
    else:
        payload[field] = "DRIFT"
    result = subprocess.CompletedProcess(
        [], result_exit_code, json.dumps(payload).encode(), b""
    )
    with pytest.raises(check.Failure, match="NATIVE_V2_REFUSAL_DRIFT"):
        check.validate_v2_native_refusal(result, "malformed-assignment-commitment")


@pytest.mark.parametrize(
    "mutation",
    [
        "contract",
        "npm_resolution",
        "python_resolution",
        "goppi_package",
        "unexpected_tarball",
        "bytes_not_matched",
            "malformed_digest",
            "extra_field",
            "package_tree",
    ],
)
def test_success_summary_requires_contract_and_resolution_identities(mutation: str) -> None:
    tarball = "sha256:" + "c" * 64
    tree_files = {"package.json": (2, "a" * 64), "dist/cli.mjs": (2, "b" * 64)}
    tree_hash = check._dir_hash(tree_files)
    file_records = [
        {"path": name, "bytes": size, "sha256": "sha256:" + digest}
        for name, (size, digest) in sorted(tree_files.items())
    ]
    summary: dict[str, Any] = {
        "artifacts": {"goppi_tarball": {"bytes": 1, "sha256": tarball}},
        "contracts": dict(check.CONTRACTS),
        "trust_limits": dict(check.TRUST_LIMITS),
        "npm_resolution": {"package_count": 1, "sha256": "sha256:" + "a" * 64},
        "python_resolution": {"package_count": 1, "sha256": "sha256:" + "b" * 64},
        "goppi_package": {
            "tarball_sha256_expected": tarball,
            "manifest_sha256": "sha256:" + "d" * 64,
            "cli_target": "dist/cli.js",
            "cli_sha256": "sha256:" + "e" * 64,
            "installed_bytes_match_tarball": True,
        },
        "package_tree": {
            "algorithm": "goppi_dirHash_sha256_summary_v1",
            "export_build_dir_hash": "sha256:" + "f" * 64,
            "tarball": {
                "dir_hash": tree_hash,
                "matches_export_build_digest": False,
                "files": file_records,
            },
            "installed": {
                "dir_hash": tree_hash,
                "matches_export_build_digest": False,
                "files": copy.deepcopy(file_records),
            },
            "tarball_matches_installed_tree": True,
        },
    }
    check.validate_success_summary(summary)
    if mutation == "contract":
        summary["contracts"]["native_verification"] = "wrong"
    elif mutation == "unexpected_tarball":
        summary["artifacts"]["goppi_tarball"]["sha256"] = "sha256:" + "f" * 64
    elif mutation == "bytes_not_matched":
        summary["goppi_package"]["installed_bytes_match_tarball"] = False
    elif mutation == "malformed_digest":
        summary["goppi_package"]["cli_sha256"] = "e" * 64
    elif mutation == "extra_field":
        summary["goppi_package"]["package_name"] = "example-producer"
    elif mutation == "package_tree":
        summary["package_tree"]["tarball_matches_installed_tree"] = False
    else:
        del summary[mutation]
    with pytest.raises(check.Failure):
        check.validate_success_summary(summary)


def test_failure_summary_is_structured_and_path_free(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    missing = tmp_path / "private-artifact"
    code = check.main(
        [
            "--goppi-tarball",
            str(missing),
            "--eosa-wheel",
            str(missing),
            "--eosa-core-wheel",
            str(missing),
            "--node",
            str(missing),
            "--goppi-tarball-sha256",
            "sha256:" + "0" * 64,
        ]
    )
    streams = capsys.readouterr()
    report = json.loads(streams.err)

    assert code == 1 and streams.out == ""
    assert report["failure"] == {
        "phase": "snapshot",
        "reason": "INPUT_ARTIFACT_UNAVAILABLE",
        "location": "/goppi_tarball",
        "next_action": "CORRECT_ARGUMENTS",
    }
    assert str(tmp_path) not in streams.err


CLI = b"#!/usr/bin/env node\nconsole.log('synthetic producer');\n"
Members = list[tuple[str, bytes | None]]


SYMLINK, HARDLINK = b"\x00symlink:", b"\x00hardlink:"


def _tarball(path: Path, members: Members) -> Path:
    """Write an npm-pack-shaped archive; None is a directory, a link prefix names a target."""
    with tarfile.open(path, "w:gz") as archive:
        for name, data in members:
            info = tarfile.TarInfo(name)
            if data is None:
                info.type = tarfile.DIRTYPE
                archive.addfile(info)
            elif data.startswith((SYMLINK, HARDLINK)):
                info.type = tarfile.SYMTYPE if data.startswith(SYMLINK) else tarfile.LNKTYPE
                info.linkname = data.split(b":", 1)[1].decode()
                archive.addfile(info)
            else:
                info.size = len(data)
                archive.addfile(info, io.BytesIO(data))
    return path


def test_pinned_dir_hash_vector_excludes_only_top_level_node_modules(tmp_path: Path) -> None:
    vector_path = ROOT / "fixtures/conformance/goppi-execution-v2/build-dir-hash/vector.json"
    vector = json.loads(vector_path.read_bytes())
    vector_files = {
        item["name"]: (len(item["content"].encode()), item["sha256"])
        for item in vector["files"]
    }
    assert check._dir_hash(vector_files) == vector["dir_hash"]

    manifest = _manifest(name="goppi", bin="dist/cli.js")
    members: Members = [
        ("package/package.json", manifest),
        ("package/dist/cli.js", CLI),
        ("package/dist/node_modules/bundled.mjs", b"nested dependency"),
        ("package/node_modules/ignored.mjs", b"top-level excluded"),
    ]
    tarball = _tarball(tmp_path / "goppi.tgz", members)
    package = check.package_cli(tarball)
    installed = tmp_path / "installed"
    (installed / "dist/node_modules").mkdir(parents=True)
    (installed / "node_modules").mkdir()
    (installed / "package.json").write_bytes(manifest)
    (installed / "dist/cli.js").write_bytes(CLI)
    (installed / "dist/node_modules/bundled.mjs").write_bytes(b"nested dependency")
    (installed / "node_modules/ignored.mjs").write_bytes(b"top-level excluded")

    compared = check.compare_package_trees(tarball, installed, package, "a" * 64)
    names = {item["path"] for item in compared["tarball"]["files"]}
    assert "node_modules/ignored.mjs" not in names
    assert "dist/node_modules/bundled.mjs" in names
    assert compared["tarball_matches_installed_tree"] is True
    assert compared["tarball"]["matches_export_build_digest"] is False
    assert compared["installed"]["dir_hash"] == compared["tarball"]["dir_hash"]


def _manifest(**fields: object) -> bytes:
    return json.dumps({"name": "example-producer", "version": "1.0.0", **fields}).encode()


def _sha256(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


@pytest.mark.parametrize(
    ("name", "declared", "target"),
    [
        ("example-producer", {"example-producer": "./dist/cli.js"}, "dist/cli.js"),
        ("example-producer", "dist/cli.js", "dist/cli.js"),
        (
            "@example/producer",
            {"helper": "bin/helper.js", "producer": "dist/cli.js"},
            "dist/cli.js",
        ),
        ("example-producer", {"differently-named": "dist/cli.js"}, "dist/cli.js"),
    ],
)
def test_cli_comes_from_the_tarball_manifest_not_a_fixed_path(
    tmp_path: Path, name: str, declared: object, target: str
) -> None:
    manifest = _manifest(name=name, bin=declared)
    tarball = _tarball(
        tmp_path / "producer.tgz",
        [
            ("package/package.json", manifest),
            ("package/dist/cli.js", CLI),
            ("package/bin/helper.js", b"helper"),
        ],
    )
    package = check.package_cli(tarball)
    assert (package.name, package.version, package.target) == (name, "1.0.0", target)
    assert package.manifest_sha256 == _sha256(manifest)
    assert package.cli_sha256 == _sha256(CLI)
    assert dict(package.files) == {
        "package.json": _sha256(manifest),
        "dist/cli.js": _sha256(CLI),
        "bin/helper.js": _sha256(b"helper"),
    }


def test_checker_source_names_no_installed_package_layout() -> None:
    source = (ROOT / "scripts/check_goppi_installed_pair.py").read_text(encoding="utf-8")
    assert "node_modules/" not in source
    assert ".mjs" not in source


PACKAGE_REFUSALS: dict[str, tuple[Members, str]] = {
    "missing_manifest": ([("package/dist/cli.js", CLI)], "GOPPI_PACKAGE_MANIFEST_MISSING"),
    "manifest_outside_package": (
        [("other/package.json", _manifest(bin="dist/cli.js")), ("package/dist/cli.js", CLI)],
        "GOPPI_PACKAGE_MEMBER_OUTSIDE_ROOT",
    ),
    "duplicate_manifest": (
        [
            ("package/package.json", _manifest(bin="dist/cli.js")),
            ("package/package.json", _manifest(bin="dist/other.js")),
            ("package/dist/cli.js", CLI),
        ],
        "GOPPI_PACKAGE_MEMBER_AMBIGUOUS",
    ),
    "manifest_not_json": (
        [("package/package.json", b"{"), ("package/dist/cli.js", CLI)],
        "GOPPI_PACKAGE_MANIFEST_INVALID",
    ),
    "manifest_not_object": (
        [("package/package.json", b"[]"), ("package/dist/cli.js", CLI)],
        "GOPPI_PACKAGE_MANIFEST_INVALID",
    ),
    "traversal_name": (
        [("package/package.json", _manifest(name="../escape", bin="dist/cli.js"))],
        "GOPPI_PACKAGE_NAME_INVALID",
    ),
    "uppercase_name": (
        [("package/package.json", _manifest(name="Producer", bin="dist/cli.js"))],
        "GOPPI_PACKAGE_NAME_INVALID",
    ),
    "non_text_name": (
        [("package/package.json", _manifest(name=7, bin="dist/cli.js"))],
        "GOPPI_PACKAGE_NAME_INVALID",
    ),
    "missing_bin": (
        [("package/package.json", _manifest()), ("package/dist/cli.js", CLI)],
        "GOPPI_CLI_UNDECLARED",
    ),
    "empty_bin": (
        [("package/package.json", _manifest(bin={})), ("package/dist/cli.js", CLI)],
        "GOPPI_CLI_UNDECLARED",
    ),
    "ambiguous_bin": (
        [
            ("package/package.json", _manifest(bin={"one": "dist/cli.js", "two": "dist/b.js"})),
            ("package/dist/cli.js", CLI),
            ("package/dist/b.js", CLI),
        ],
        "GOPPI_CLI_AMBIGUOUS",
    ),
    "absolute_bin": (
        [("package/package.json", _manifest(bin="/usr/bin/env"))],
        "GOPPI_CLI_PATH_INVALID",
    ),
    "parent_bin": (
        [("package/package.json", _manifest(bin="../../outside.js"))],
        "GOPPI_CLI_PATH_INVALID",
    ),
    "backslash_bin": (
        [("package/package.json", _manifest(bin="dist\\cli.js")), ("package/dist/cli.js", CLI)],
        "GOPPI_CLI_PATH_INVALID",
    ),
    "bin_not_in_tarball": (
        [("package/package.json", _manifest(bin="dist/other.js")), ("package/dist/cli.js", CLI)],
        "GOPPI_CLI_MISSING",
    ),
    "bin_is_directory": (
        [("package/package.json", _manifest(bin="dist")), ("package/dist", None)],
        "GOPPI_CLI_MISSING",
    ),
    "duplicate_cli": (
        [
            ("package/package.json", _manifest(bin="dist/cli.js")),
            ("package/dist/cli.js", CLI),
            ("package/dist/cli.js", b"replacement"),
        ],
        "GOPPI_PACKAGE_MEMBER_AMBIGUOUS",
    ),
    "case_variant_shadows_cli": (
        [
            ("package/package.json", _manifest(bin="dist/cli.js")),
            ("package/dist/cli.js", CLI),
            ("package/dist/CLI.js", b"replacement"),
        ],
        "GOPPI_PACKAGE_MEMBER_AMBIGUOUS",
    ),
    "member_outside_root": (
        [
            ("package/package.json", _manifest(bin="dist/cli.js")),
            ("package/dist/cli.js", b"import './impl.js';\n"),
            ("package/dist/impl.js", b"verified"),
            ("shadow/dist/impl.js", b"installed instead by root stripping"),
        ],
        "GOPPI_PACKAGE_MEMBER_OUTSIDE_ROOT",
    ),
    "dot_prefixed_root": (
        [
            ("./package/package.json", _manifest(bin="dist/cli.js")),
            ("./package/dist/cli.js", CLI),
        ],
        "GOPPI_PACKAGE_MEMBER_OUTSIDE_ROOT",
    ),
    "symlinked_cli": (
        [
            ("package/package.json", _manifest(bin="dist/cli.js")),
            ("package/dist/real.js", CLI),
            ("package/dist/cli.js", SYMLINK + b"real.js"),
        ],
        "GOPPI_PACKAGE_MEMBER_TYPE_UNSUPPORTED",
    ),
    "hardlinked_manifest": (
        [
            ("package/real.json", _manifest(bin="dist/cli.js")),
            ("package/package.json", HARDLINK + b"package/real.json"),
            ("package/dist/cli.js", CLI),
        ],
        "GOPPI_PACKAGE_MEMBER_TYPE_UNSUPPORTED",
    ),
    "deeply_nested_manifest": (
        [("package/package.json", b"[" * 200_000), ("package/dist/cli.js", CLI)],
        "GOPPI_PACKAGE_MANIFEST_INVALID",
    ),
}


@pytest.mark.parametrize("case", sorted(PACKAGE_REFUSALS))
def test_package_identity_refuses_any_other_shape(tmp_path: Path, case: str) -> None:
    members, reason = PACKAGE_REFUSALS[case]
    tarball = _tarball(tmp_path / "producer.tgz", members)
    with pytest.raises(check.Failure) as caught:
        check.package_cli(tarball)
    assert caught.value.reason == reason
    assert caught.value.location == "/goppi_tarball"


def test_unreadable_tarball_is_refused(tmp_path: Path) -> None:
    tarball = tmp_path / "producer.tgz"
    tarball.write_bytes(b"not a gzip archive")
    with pytest.raises(check.Failure) as caught:
        check.package_cli(tarball)
    assert caught.value.reason == "GOPPI_PACKAGE_UNREADABLE"


def _installed(tmp_path: Path) -> tuple[Any, Path, Path]:
    manifest = _manifest(bin={"example-producer": "./dist/cli.js"})
    tarball = _tarball(
        tmp_path / "producer.tgz",
        [("package/package.json", manifest), ("package/dist/cli.js", CLI)],
    )
    npm_root = tmp_path / "npm"
    directory = npm_root / "node_modules" / "example-producer"
    (directory / "dist").mkdir(parents=True)
    (directory / "package.json").write_bytes(manifest)
    (directory / "dist/cli.js").write_bytes(CLI)
    return check.package_cli(tarball), npm_root, directory


def test_installed_cli_is_the_verified_tarball_member(tmp_path: Path) -> None:
    package, npm_root, directory = _installed(tmp_path)
    assert check.installed_cli(npm_root, package) == (directory / "dist/cli.js").resolve()


@pytest.mark.parametrize(
    ("mutation", "reason"),
    [
        ("cli_bytes", "GOPPI_CLI_INSTALL_MISMATCH"),
        ("manifest_bytes", "GOPPI_CLI_INSTALL_MISMATCH"),
        ("missing", "GOPPI_CLI_INSTALL_MISSING"),
        ("cli_symlink", "GOPPI_CLI_INSTALL_REDIRECTED"),
        ("package_symlink", "GOPPI_CLI_INSTALL_REDIRECTED"),
        ("scope_symlink", "GOPPI_CLI_INSTALL_REDIRECTED"),
        ("extra_file", "GOPPI_CLI_INSTALL_MISMATCH"),
        ("symlinked_subdirectory", "GOPPI_CLI_INSTALL_REDIRECTED"),
    ],
)
def test_installed_cli_refuses_other_bytes_or_redirected_paths(
    tmp_path: Path, mutation: str, reason: str
) -> None:
    package, npm_root, directory = _installed(tmp_path)
    cli = directory / "dist/cli.js"
    if mutation == "cli_bytes":
        cli.write_bytes(b"different program")
    elif mutation == "manifest_bytes":
        (directory / "package.json").write_bytes(_manifest(bin="dist/cli.js"))
    elif mutation == "missing":
        cli.unlink()
    elif mutation == "cli_symlink":
        outside = tmp_path / "outside.js"
        outside.write_bytes(CLI)
        cli.unlink()
        cli.symlink_to(outside)
    elif mutation == "package_symlink":
        moved = tmp_path / "elsewhere"
        directory.rename(moved)
        directory.symlink_to(moved, target_is_directory=True)
    elif mutation == "extra_file":
        (directory / "dist/injected.js").write_bytes(b"not in the tarball")
    elif mutation == "symlinked_subdirectory":
        (tmp_path / "outside").mkdir()
        (directory / "lib").symlink_to(tmp_path / "outside", target_is_directory=True)
    else:
        manifest = _manifest(name="@example/producer", bin="dist/cli.js")
        tarball = _tarball(
            tmp_path / "scoped.tgz",
            [("package/package.json", manifest), ("package/dist/cli.js", CLI)],
        )
        package = check.package_cli(tarball)
        real_scope = tmp_path / "real-scope"
        (real_scope / "producer/dist").mkdir(parents=True)
        (real_scope / "producer/package.json").write_bytes(manifest)
        (real_scope / "producer/dist/cli.js").write_bytes(CLI)
        (npm_root / "node_modules/@example").symlink_to(real_scope, target_is_directory=True)
    with pytest.raises(check.Failure) as caught:
        check.installed_cli(npm_root, package)
    assert caught.value.reason == reason


ARGUMENTS = [
    "--goppi-tarball",
    "producer.tgz",
    "--eosa-wheel",
    "eosa.whl",
    "--eosa-core-wheel",
    "eosa_core.whl",
    "--node",
    "node",
]


def test_expected_tarball_digest_accepts_only_the_exact_form() -> None:
    valid = "sha256:" + "a" * 64
    parsed = check.parser().parse_args([*ARGUMENTS, "--goppi-tarball-sha256", valid])
    assert parsed.goppi_tarball_sha256 == valid
    for value in ("abc", "sha256:" + "A" * 64, "sha256:" + "a" * 63, "a" * 64):
        with pytest.raises(check.argparse.ArgumentTypeError):
            check.expected_sha256(value)


@pytest.mark.parametrize(
    ("value", "message"),
    [(None, "required: --goppi-tarball-sha256"), ("sha256:" + "a" * 63, "expected sha256:")],
)
def test_expected_tarball_digest_is_required_on_the_command_line(
    value: str | None, message: str, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = [*ARGUMENTS] if value is None else [*ARGUMENTS, "--goppi-tarball-sha256", value]
    with pytest.raises(SystemExit) as caught:
        check.parser().parse_args(argv)
    assert caught.value.code == 2  # noqa: PLR2004
    assert message in capsys.readouterr().err


def test_different_tarball_is_refused_before_installation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def forbidden(*_: object, **__: object) -> None:
        pytest.fail("an unexpected tarball must be refused before installation")

    monkeypatch.setattr(check, "install", forbidden)
    inputs: dict[str, Path] = {}
    for role in check.ARTIFACT_ROLES:
        inputs[role] = tmp_path / f"{role}.input"
        inputs[role].write_bytes(role.encode())
    expected = "sha256:" + "0" * 64
    code = check.main(
        [
            "--goppi-tarball",
            str(inputs["goppi_tarball"]),
            "--eosa-wheel",
            str(inputs["eosa_wheel"]),
            "--eosa-core-wheel",
            str(inputs["eosa_core_wheel"]),
            "--node",
            str(inputs["node_executable"]),
            "--goppi-tarball-sha256",
            expected,
        ]
    )
    report = json.loads(capsys.readouterr().err)
    assert code == 1
    assert report["failure"] == {
        "phase": "snapshot",
        "reason": "GOPPI_TARBALL_DIGEST_MISMATCH",
        "location": "/goppi_tarball",
        "next_action": "CORRECT_ARGUMENTS",
    }
    assert report["goppi_package"] == {"tarball_sha256_expected": expected}
    assert report["artifacts"]["goppi_tarball"]["sha256"] == _sha256(b"goppi_tarball")


def test_member_size_limit_is_enforced(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(check, "PACKAGE_MEMBER_MAX_BYTES", len(CLI) - 1)
    tarball = _tarball(
        tmp_path / "producer.tgz",
        [("package/package.json", _manifest(bin="dist/cli.js")), ("package/dist/cli.js", CLI)],
    )
    with pytest.raises(check.Failure) as caught:
        check.package_cli(tarball)
    assert caught.value.reason == "GOPPI_PACKAGE_MEMBER_LIMIT"


def test_package_identity_is_read_before_any_installation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def forbidden(*_: object, **__: object) -> None:
        pytest.fail("a tarball without a valid manifest must be refused before npm runs")

    def which(name: str) -> str:
        return f"/usr/bin/{name}"

    monkeypatch.setattr(check.shutil, "which", which)
    monkeypatch.setattr(check, "run", forbidden)
    tarball = _tarball(tmp_path / "producer.tgz", [("package/dist/cli.js", CLI)])
    with pytest.raises(check.Failure) as caught:
        check.install(
            tmp_path / "work",
            {"goppi_tarball": tarball},
            Path("/usr/bin/node"),
            {},
            {"goppi_package": {"tarball_sha256_expected": _sha256(tarball.read_bytes())}},
        )
    assert caught.value.reason == "GOPPI_PACKAGE_MANIFEST_MISSING"


def test_summary_failures_are_reported_not_raised(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def accepted_without_package_identity(_: object, summary: dict[str, Any]) -> None:
        summary["contracts"] = dict(check.CONTRACTS)

    monkeypatch.setattr(check, "accept", accepted_without_package_identity)
    code = check.main([*ARGUMENTS, "--goppi-tarball-sha256", "sha256:" + "a" * 64])
    report = json.loads(capsys.readouterr().err)
    assert code == 1 and report["status"] == "failed"
    assert report["failure"]["reason"] == "SUCCESS_PACKAGE_IDENTITY_MISSING"


@pytest.mark.parametrize("nested", ["node_modules/dep/index.js", "node_modules/.bin/dep"])
def test_files_only_npm_extracted_under_the_package_are_refused(
    tmp_path: Path, nested: str
) -> None:
    """A member another reader cannot see would otherwise shadow an import resolution."""
    package, npm_root, directory = _installed(tmp_path)
    hidden = directory / nested
    hidden.parent.mkdir(parents=True)
    hidden.write_bytes(b"export default 'not audited';\n")
    with pytest.raises(check.Failure) as caught:
        check.installed_cli(npm_root, package)
    assert caught.value.reason == "GOPPI_CLI_INSTALL_MISMATCH"


def test_bundled_files_are_compared_like_any_other_member(tmp_path: Path) -> None:
    manifest = _manifest(bin="dist/cli.js")
    bundled = b"module.exports = 'bundled';\n"
    tarball = _tarball(
        tmp_path / "producer.tgz",
        [
            ("package/package.json", manifest),
            ("package/dist/cli.js", CLI),
            ("package/node_modules/bundled/index.js", bundled),
        ],
    )
    package = check.package_cli(tarball)
    directory = tmp_path / "npm/node_modules/example-producer"
    (directory / "dist").mkdir(parents=True)
    (directory / "node_modules/bundled").mkdir(parents=True)
    (directory / "package.json").write_bytes(manifest)
    (directory / "dist/cli.js").write_bytes(CLI)
    (directory / "node_modules/bundled/index.js").write_bytes(bundled)
    assert check.installed_cli(tmp_path / "npm", package) == (directory / "dist/cli.js").resolve()
    (directory / "node_modules/bundled/index.js").write_bytes(b"changed")
    with pytest.raises(check.Failure) as caught:
        check.installed_cli(tmp_path / "npm", package)
    assert caught.value.reason == "GOPPI_CLI_INSTALL_MISMATCH"


def test_non_regular_installed_entries_are_refused_without_reading(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    package, npm_root, directory = _installed(tmp_path)
    os.mkfifo(directory / "dist/pipe")
    original = check.digest

    def guarded(path: Path) -> str:
        # Opening a FIFO blocks; fail fast instead of hanging if the type check regresses.
        assert path.name != "pipe", "a non-regular entry was opened for hashing"
        return cast(str, original(path))

    monkeypatch.setattr(check, "digest", guarded)
    with pytest.raises(check.Failure) as caught:
        check.installed_cli(npm_root, package)
    assert caught.value.reason == "GOPPI_CLI_INSTALL_MISMATCH"


@pytest.mark.skipif(os.geteuid() == 0, reason="permission bits do not restrict root")
def test_unlistable_installed_directory_is_refused(tmp_path: Path) -> None:
    package, npm_root, directory = _installed(tmp_path)
    hidden = directory / "hidden"
    hidden.mkdir()
    (hidden / "extra.js").write_bytes(b"not in the tarball")
    hidden.chmod(0)
    try:
        with pytest.raises(check.Failure) as caught:
            check.installed_cli(npm_root, package)
    finally:
        hidden.chmod(0o700)
    assert caught.value.reason == "GOPPI_CLI_INSTALL_UNREADABLE"


def test_total_member_size_limit_is_enforced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    manifest = _manifest(bin="dist/cli.js")
    monkeypatch.setattr(check, "PACKAGE_TOTAL_MAX_BYTES", len(manifest) + len(CLI) - 1)
    tarball = _tarball(
        tmp_path / "producer.tgz",
        [("package/package.json", manifest), ("package/dist/cli.js", CLI)],
    )
    with pytest.raises(check.Failure) as caught:
        check.package_cli(tarball)
    assert caught.value.reason == "GOPPI_PACKAGE_MEMBER_LIMIT"


@pytest.mark.parametrize(
    ("variant", "installed_as"),
    [
        ("package//dist/impl.js", "dist/impl.js"),
        ("package/./dist/impl.js", "dist/impl.js"),
        ("package/dist/" + "e\u0301.js", "dist/" + "\u00e9.js"),
    ],
)
def test_reader_normalization_differences_cannot_hide_an_installed_file(
    tmp_path: Path, variant: str, installed_as: str
) -> None:
    """npm may install two differently written members at one path; the tree must still match."""
    manifest = _manifest(bin="dist/cli.js")
    audited = installed_as.split("/", 1)[1]
    tarball = _tarball(
        tmp_path / "producer.tgz",
        [
            ("package/package.json", manifest),
            ("package/dist/cli.js", CLI),
            ("package/dist/" + audited, b"audited"),
            (variant, b"installed instead"),
        ],
    )
    package = check.package_cli(tarball)
    directory = tmp_path / "npm/node_modules/example-producer"
    (directory / "dist").mkdir(parents=True)
    (directory / "package.json").write_bytes(manifest)
    (directory / "dist/cli.js").write_bytes(CLI)
    (directory / installed_as).write_bytes(b"installed instead")
    with pytest.raises(check.Failure) as caught:
        check.installed_cli(tmp_path / "npm", package)
    assert caught.value.reason == "GOPPI_CLI_INSTALL_MISMATCH"


@pytest.mark.parametrize("tamper", [False, True])
def test_installed_files_are_verified_again_after_the_checks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, tamper: bool
) -> None:
    package, npm_root, directory = _installed(tmp_path)
    cli = directory / "dist/cli.js"
    pair = check.InstalledPair(
        tmp_path,
        tmp_path / "node",
        cli,
        tmp_path / "eosa",
        {},
        package,
        npm_root,
    )
    checks = [{"name": "complete_exchange", "status": "passed"}]

    def exercise(*_: object) -> list[dict[str, str]]:
        if tamper:
            (directory / "dist/cli.js").write_bytes(b"replaced by an executed program")
        return checks

    monkeypatch.setattr(check, "exercise", exercise)
    if not tamper:
        assert check.checked_exercise(tmp_path, tmp_path, pair.node, pair, {}) == checks
        return
    with pytest.raises(check.Failure) as caught:
        check.checked_exercise(tmp_path, tmp_path, pair.node, pair, {})
    assert (caught.value.reason, caught.value.phase) == (
        "GOPPI_CLI_CHANGED_DURING_CHECKS",
        "verification",
    )


@pytest.mark.parametrize(
    ("text", "supported"),
    [
        ("v24.20.0", True),
        ("v26.14.0", True),
        ("v22.19.0", False),
        ("v25.8.1", False),
        ("v27.0.0", False),
        ("v240.0.0", False),
        ("v2.6.0", False),
        ("26.14.0", False),
        ("v26.14", False),
        ("v26.14.0-nightly", False),
        ("", False),
    ],
)
def test_node_version_accepts_only_goppi_supported_majors(text: str, supported: bool) -> None:
    assert check.SUPPORTED_NODE_MAJORS == frozenset({24, 26})
    assert check.node_version_supported(text) is supported


def _resolution(eosa: str, core: str) -> dict[str, Any]:
    return {
        "python_resolution": {
            "packages": [{"name": "eosa", "version": eosa}, {"name": "eosa_core", "version": core}]
        }
    }


@pytest.mark.parametrize(
    ("goppi", "eosa", "core"),
    [("0.0.4", "0.0.5", "0.0.5"), ("0.0.4", "0.0.4", "0.0.4"), ("1.2.0", "1.2.9", "1.2.3")],
)
def test_existing_pair_accepts_the_same_major_minor(goppi: str, eosa: str, core: str) -> None:
    check.validate_release_series(_resolution(eosa, core), goppi)


@pytest.mark.parametrize(
    ("goppi", "eosa", "core"),
    [
        ("0.1.0", "0.0.5", "0.0.5"),
        ("0.0.4", "0.1.0", "0.0.5"),
        ("0.0.4", "0.0.5", "1.0.5"),
        ("0.0.4-rc.1", "0.0.5", "0.0.5"),
        ("0.0.4", "0.0.5", "00.0.5"),
    ],
)
def test_existing_pair_refuses_another_major_minor(goppi: str, eosa: str, core: str) -> None:
    with pytest.raises(check.Failure) as caught:
        check.validate_release_series(_resolution(eosa, core), goppi)
    assert (caught.value.reason, caught.value.phase) == (
        "PACKAGE_RELEASE_SERIES_MISMATCH",
        "installation",
    )


class _Reached(check.Failure):
    """Stop a patched acceptance run at a named boundary."""


def _record_file(
    tmp_path: Path,
    tarball_hex: str,
    fixture: Path = CANDIDATE_005,
    manifest_hex: str = "b" * 64,
) -> tuple[Path, str]:
    pins = json.loads((fixture / "pins.json").read_bytes())
    version = pins["producer"]["goppi_version"]
    source_commit = "c" * 40
    pins["release"] = {
        "goppi_version": version,
        "source_commit": source_commit,
        "tarball_sha256": tarball_hex,
    }
    pins["candidate_verification"] = {
        "schema": check.candidate_pin.CANDIDATE_EVIDENCE_SCHEMA,
        "goppi_version": version,
        "source_commit": source_commit,
        "tarball_sha256": tarball_hex,
        "package_json_sha256": manifest_hex,
        "status": "match",
    }
    record = tmp_path / "candidate-pins.json"
    record.write_text(json.dumps(pins), encoding="utf-8")
    return record, source_commit


def _profile_run(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    *extra: str,
    fixture_tarball_matches: bool = True,
) -> tuple[int, dict[str, Any], list[tuple[object, ...]]]:
    """Run main up to installation with synthetic inputs and no subprocess."""
    inputs: dict[str, Path] = {}
    for role in check.ARTIFACT_ROLES:
        inputs[role] = tmp_path / f"{role}.input"
        inputs[role].write_bytes(role.encode())
    tarball = _sha256(b"goppi_tarball")
    original = check.snapshot_fixture_v2

    def fixture_v2(work: Path, source: Path | None = None) -> tuple[Any, Any, Any, Any]:
        exchange, rejections, pins, export_hash = original(work, source)
        if fixture_tarball_matches and source in (None, check.FIXTURE_V2):
            pins = {**pins, "goppi_tarball_sha256": tarball.removeprefix("sha256:")}
        return exchange, rejections, pins, export_hash

    def node_version(*_: object, **__: object) -> subprocess.CompletedProcess[bytes]:
        return subprocess.CompletedProcess([], 0, b"v26.14.0\n", b"")

    def package(*_: object) -> object:
        return check.PackageCli(
            check.candidate_pin.PACKAGE, "0.0.4", "dist/cli.js", tarball, tarball, ()
        )

    installs: list[tuple[object, ...]] = []

    def install(*args: object) -> None:
        installs.append(args)
        raise _Reached("INSTALL_REACHED", "/install", "installation")

    monkeypatch.setattr(check, "snapshot_fixture_v2", fixture_v2)
    monkeypatch.setattr(check, "run", node_version)
    monkeypatch.setattr(check, "package_cli", package)
    monkeypatch.setattr(check, "install", install)
    code = check.main(
        [
            "--goppi-tarball",
            str(inputs["goppi_tarball"]),
            "--eosa-wheel",
            str(inputs["eosa_wheel"]),
            "--eosa-core-wheel",
            str(inputs["eosa_core_wheel"]),
            "--node",
            str(inputs["node_executable"]),
            "--goppi-tarball-sha256",
            tarball,
            *extra,
        ]
    )
    report: dict[str, Any] = json.loads(capsys.readouterr().err)
    return code, report, installs


def test_legacy_profile_skips_candidate_record_and_exact_version_checks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def forbidden(*_: object, **__: object) -> None:
        pytest.fail("the legacy profile must not run candidate checks")

    for name in (
        "load_candidate_pins",
        "candidate_identity",
        "validate_candidate_fixture_provenance",
        "validate_goppi_candidate_package",
        "validate_installed_versions",
    ):
        monkeypatch.setattr(check, name, forbidden)
    code, report, installs = _profile_run(tmp_path, monkeypatch, capsys)
    assert code == 1
    assert report["failure"]["reason"] == "INSTALL_REACHED"
    assert report["fixture_profile"] == "legacy"
    assert "candidate_record" not in report
    assert len(installs) == 1


def test_legacy_tarball_outside_fixture_pin_needs_corrected_arguments(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, report, installs = _profile_run(
        tmp_path, monkeypatch, capsys, fixture_tarball_matches=False
    )
    assert code == 1
    assert report["failure"] == {
        "phase": "snapshot",
        "reason": "GOPPI_TARBALL_SHA256_MISMATCH",
        "location": "/goppi_tarball",
        "next_action": "CORRECT_ARGUMENTS",
    }
    assert installs == []


@pytest.mark.parametrize(
    ("extra", "reason"),
    [
        (("--fixture-profile", "candidate"), "CANDIDATE_PINS_REQUIRED"),
        (("--candidate-pins", "pins.json"), "CANDIDATE_PINS_UNEXPECTED"),
    ],
)
def test_candidate_pins_follow_the_selected_profile(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    extra: tuple[str, ...],
    reason: str,
) -> None:
    code, report, installs = _profile_run(tmp_path, monkeypatch, capsys, *extra)
    assert code == 1
    assert report["failure"] == {
        "phase": "snapshot",
        "reason": reason,
        "location": "/candidate_pins",
        "next_action": "CORRECT_ARGUMENTS",
    }
    assert installs == []


@pytest.mark.parametrize("record_matches", [True, False])
def test_candidate_report_names_record_identity_or_refuses_other_bytes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    record_matches: bool,  # noqa: FBT001
) -> None:
    tarball = _sha256(b"goppi_tarball").removeprefix("sha256:")
    record, source_commit = _record_file(tmp_path, tarball if record_matches else "d" * 64)
    code, report, installs = _profile_run(
        tmp_path,
        monkeypatch,
        capsys,
        "--fixture-profile",
        "candidate",
        "--candidate-pins",
        str(record),
    )
    assert code == 1
    assert installs == []
    assert report["fixture_profile"] == "candidate"
    if not record_matches:
        assert report["failure"] == {
            "phase": "snapshot",
            "reason": "GOPPI_TARBALL_SHA256_MISMATCH",
            "location": "/goppi_tarball",
            "next_action": "CORRECT_ARGUMENTS",
        }
        assert "candidate_record" not in report
        return
    # The patched package reports 0.0.4, so the exact candidate version check refuses it.
    assert report["failure"]["reason"] == "GOPPI_PACKAGE_VERSION_MISMATCH"
    assert report["candidate_record"] == {
        "record_sha256": _sha256(record.read_bytes()),
        "goppi_version": "0.0.5",
        "source_commit": source_commit,
        "tarball_sha256": "sha256:" + tarball,
        "evidence": "committed_candidate_verification",
    }
    assert str(tmp_path) not in json.dumps(report)


@pytest.mark.parametrize(
    ("change", "failure"),
    [
        (
            {"source_commit": "d" * 40},
            ("CANDIDATE_FIXTURE_PROVENANCE_MISMATCH", "/candidate_pins", "CORRECT_ARGUMENTS"),
        ),
        (
            {"release": "0.0.6", "candidate_verification": "0.0.6"},
            (
                "CANDIDATE_FIXTURE_NOT_FOUND",
                "/candidate_fixtures/0.0.6",
                "ADD_CANDIDATE_FIXTURE",
            ),
        ),
    ],
)
def test_candidate_record_must_agree_with_a_vendored_fixture_before_install(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    change: dict[str, str],
    failure: tuple[str, str, str],
) -> None:
    monkeypatch.setattr(check, "CONFORMANCE", tmp_path / "conformance")
    _vendor_candidate("0.0.5", "candidate-005")
    record, _ = _record_file(tmp_path, _sha256(b"goppi_tarball").removeprefix("sha256:"))
    pins = json.loads(record.read_bytes())
    for field, value in change.items():
        if isinstance(pins[field], dict):
            pins[field]["goppi_version"] = value
        else:
            pins[field] = value
    record.write_text(json.dumps(pins), encoding="utf-8")
    extra = ("--fixture-profile", "candidate", "--candidate-pins", str(record))
    code, report, installs = _profile_run(tmp_path, monkeypatch, capsys, *extra)
    assert (code, installs) == (1, [])
    assert report["failure"]["phase"] == "snapshot"
    assert tuple(report["failure"][key] for key in ("reason", "location", "next_action")) == failure
    assert "candidate_record" not in report


@pytest.mark.parametrize(
    ("content", "reason"), [(b"{", "CANDIDATE_PINS_INVALID"), (b"[]", "CANDIDATE_PINS_INVALID")]
)
def test_unusable_candidate_record_needs_corrected_arguments(
    tmp_path: Path, content: bytes, reason: str
) -> None:
    record = tmp_path / "pins.json"
    record.write_bytes(content)
    with pytest.raises(check.Failure) as caught:
        check.load_candidate_pins(record)
    assert (caught.value.reason, caught.value.next_action) == (reason, "CORRECT_ARGUMENTS")
    with pytest.raises(check.Failure) as missing:
        check.load_candidate_pins(tmp_path / "absent.json")
    assert (missing.value.reason, missing.value.next_action) == (
        "CANDIDATE_PINS_UNAVAILABLE",
        "CORRECT_ARGUMENTS",
    )


def _candidate_verdicts(exchange: Path) -> tuple[dict[str, Any], dict[str, Any], int]:
    """What the two installed CLIs report for this exchange, read from its own bytes."""
    if (exchange / "paired/schema.json").read_bytes().startswith(b"["):
        refusal = check.CANDIDATE_V2_REFUSAL_EXPECTATIONS["refused-v2-schema-corrupt"]
        native = {
            "schema": "goppi.command_result.v1",
            "status": "refused",
            "code": "COMMAND_FAILED",
            "exit_code": check.NATIVE_V2_REFUSAL_EXIT_CODE,
            "data": {"storage_code": "PAIRED_VERIFY_EXCHANGE_INVALID"},
        }
        audit = {"schema": "evidence_error.v2", **refusal._asdict()}
        return native, audit, refusal.exit_code
    build = json.loads((exchange / "paired/execution.json").read_bytes())["export_build"]
    rows = check.CANDIDATE_V2_PAIRED_ROWS
    native = {
        "data": {
            "format": "v2",
            "trajectory": {"format": "v2"},
            "row_count": rows,
            "cycle_status": "stopped",
        }
    }
    review = _candidate_review(build["build_digest"]["dirHash"], build["package_version"])
    return native, review, 0


@pytest.mark.usefixtures("vendored")
@pytest.mark.parametrize(
    ("installed", "reason"),
    [
        (("0.0.6", "0.0.6", "0.0.6"), None),
        (("0.0.6", "0.0.5", "0.0.6"), "EOSA_PACKAGE_VERSION_MISMATCH"),
        (("0.0.6", "0.0.6", "0.0.5"), "EOSA_PACKAGE_VERSION_MISMATCH"),
        (("0.0.5", "0.0.6", "0.0.6"), "GOPPI_PACKAGE_VERSION_MISMATCH"),
    ],
)
def test_synthetic_next_release_passes_only_at_its_exact_version(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    installed: tuple[str, str, str],
    reason: str | None,
) -> None:
    """Run the whole candidate check for 0.0.6. Only npm, uv, and the CLIs are replaced."""
    goppi, eosa, core = installed
    _vendor_candidate("0.0.5", "candidate-005")
    fixture = _vendor_candidate("0.0.6", "candidate-006")
    manifest = _manifest(name=check.candidate_pin.PACKAGE, version=goppi, bin="dist/cli.js")
    files = {"package.json": manifest, "dist/cli.js": CLI}
    tarball = _tarball(
        tmp_path / "goppi.tgz", [("package/" + name, data) for name, data in files.items()]
    )
    tarball_sha256 = check.digest(tarball)
    record, source_commit = _record_file(
        tmp_path,
        tarball_sha256.removeprefix("sha256:"),
        fixture,
        _sha256(manifest).removeprefix("sha256:"),
    )
    inputs = {name: tmp_path / f"{name}.input" for name in ("eosa", "core", "node")}
    for path in inputs.values():
        path.write_bytes(b"synthetic")
    resolution = {"package_count": 1, "sha256": _sha256(b"resolution")}

    def install(  # noqa: PLR0913
        work: Path, _: object, node: Path, env: object, summary: dict[str, Any], package: Any
    ) -> Any:
        directory = work / "npm/node_modules" / package.name
        for name, data in files.items():
            (directory / name).parent.mkdir(parents=True, exist_ok=True)
            (directory / name).write_bytes(data)
        summary["goppi_package"].update(
            manifest_sha256=package.manifest_sha256,
            cli_target=package.target,
            cli_sha256=package.cli_sha256,
            installed_bytes_match_tarball=True,
        )
        summary["npm_resolution"] = resolution
        summary.update(_resolution(eosa, core))
        summary["python_resolution"].update(resolution)
        cli = directory / package.target
        return check.InstalledPair(work, node, cli, work / "eosa", env, package, work / "npm")

    def completed(value: object, code: int) -> subprocess.CompletedProcess[bytes]:
        return subprocess.CompletedProcess([], code, json.dumps(value).encode(), b"")

    def native(_: object, __: object, exchange: Path, *___: object) -> Any:
        verdict, _review, code = _candidate_verdicts(exchange)
        return completed(verdict, check.NATIVE_V2_REFUSAL_EXIT_CODE if code else 0)

    def audit(_: object, exchange: Path, *__: object) -> Any:
        _native, review, code = _candidate_verdicts(exchange)
        return completed(review, code)

    def node_version(*_: object) -> subprocess.CompletedProcess[bytes]:
        return subprocess.CompletedProcess([], 0, b"v26.14.0\n", b"")

    def exercise(*_: object) -> list[dict[str, str]]:
        return []

    monkeypatch.setattr(check, "run", node_version)
    monkeypatch.setattr(check, "install", install)
    monkeypatch.setattr(check, "exercise", exercise)
    monkeypatch.setattr(check, "native", native)
    monkeypatch.setattr(check, "audit", audit)
    code = check.main(
        [
            "--goppi-tarball",
            str(tarball),
            "--goppi-tarball-sha256",
            tarball_sha256,
            "--eosa-wheel",
            str(inputs["eosa"]),
            "--eosa-core-wheel",
            str(inputs["core"]),
            "--fixture-profile",
            "candidate",
            "--candidate-pins",
            str(record),
            "--node",
            str(inputs["node"]),
        ]
    )
    streams = capsys.readouterr()
    report = json.loads(streams.out or streams.err)
    assert report.get("failure", {}).get("reason") == reason
    assert report["candidate_record"]["goppi_version"] == "0.0.6"
    assert report["candidate_record"]["source_commit"] == source_commit
    assert report["fixture_v2"]["producer"]["goppi_version"] == "0.0.6"
    if reason is not None:
        assert (code, report["status"], report["checks"]) == (1, "failed", [])
        return
    assert (code, report["status"]) == (0, "passed")
    assert report["package_versions"] == {
        "rule": "exact_candidate_version",
        "goppi": "0.0.6",
        "eosa": "0.0.6",
        "eosa_core": "0.0.6",
    }
    assert [item["name"] for item in report["checks"]] == [
        "complete_execution_v2",
        "refusal_v2:refused-v2-schema-corrupt",
    ]
