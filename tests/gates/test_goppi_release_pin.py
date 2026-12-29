"""The release pin binds one Goppi version to candidate or published bytes."""

from __future__ import annotations

import hashlib
import io
import json
import tarfile
from pathlib import Path
from typing import Any

import pytest

from scripts import goppi_release_pin as pin

COMMIT = "a" * 40
OTHER_COMMIT = "b" * 40
ERROR_EXIT = 2


def _tarball(version: str = "0.0.5", *, payload: bytes = b"first") -> bytes:
    target = io.BytesIO()
    with tarfile.open(fileobj=target, mode="w:gz") as archive:
        for name, data in (
            (
                "package/package.json",
                json.dumps({"name": pin.PACKAGE, "version": version}).encode(),
            ),
            ("package/payload", payload),
        ):
            member = tarfile.TarInfo(name)
            member.size = len(data)
            archive.addfile(member, io.BytesIO(data))
    return target.getvalue()


def _pins(body: bytes) -> dict[str, Any]:
    return {
        "schema": pin.SCHEMA,
        "members": {"fixture": {"bytes": 1, "sha256": "sha256:" + "0" * 64}},
        "goppi_tarball_sha256": "fixture-hash-unchanged",
        "release": {
            "goppi_version": "0.0.5",
            "source_commit": COMMIT,
            "tarball_sha256": hashlib.sha256(body).hexdigest(),
        },
        "release_history": {},
    }


def test_candidate_matches_confirmed_version_source_and_bytes() -> None:
    body = _tarball()
    result = pin.inspect(
        mode="candidate",
        pins=_pins(body),
        eosa="0.0.5",
        candidate=body,
        candidate_version="0.0.5",
        source_commit=COMMIT,
    )
    assert result["status"] == "match"
    assert result["expected_sha256"] == result["actual_sha256"]
    assert result["major_minor"] == "0.0"


@pytest.mark.parametrize(
    ("version", "commit", "body_version", "payload", "eosa", "reason"),
    [
        ("0.0.4", COMMIT, "0.0.5", b"first", "0.0.5", "candidate and pinned"),
        ("0.0.5", OTHER_COMMIT, "0.0.5", b"first", "0.0.5", "source commits"),
        ("0.0.5", COMMIT, "0.0.4", b"first", "0.0.5", "tarball and pinned"),
        ("0.0.5", COMMIT, "0.0.5", b"changed", "0.0.5", "SHA-256 differs"),
        ("0.0.5", COMMIT, "0.0.5", b"first", "0.0.4", "eosa and pinned"),
    ],
)
def test_candidate_mismatch_reports_actual_hash(
    version: str,
    commit: str,
    body_version: str,
    payload: bytes,
    eosa: str,
    reason: str,
) -> None:
    expected_body = _tarball()
    actual_body = _tarball(body_version, payload=payload)
    result = pin.inspect(
        mode="candidate",
        pins=_pins(expected_body),
        eosa=eosa,
        candidate=actual_body,
        candidate_version=version,
        source_commit=commit,
    )
    assert result["status"] == "mismatch"
    assert reason in result["reason"]
    assert result["actual_sha256"] == hashlib.sha256(actual_body).hexdigest()


def test_published_compares_downloaded_bytes_and_exact_pinned_version() -> None:
    expected = _tarball()
    pins = _pins(expected)
    urls: list[str] = []

    def fetch(url: str) -> bytes:
        urls.append(url)
        return expected

    result = pin.inspect(mode="published", pins=pins, eosa="0.0.5", fetch=fetch)
    assert result["status"] == "match"
    assert urls == ["https://registry.npmjs.org/@ntts9990/goppi/-/goppi-0.0.5.tgz"]
    changed = pin.inspect(
        mode="published",
        pins=pins,
        eosa="0.0.5",
        fetch=lambda _: _tarball(payload=b"changed"),
    )
    assert changed["status"] == "mismatch"
    assert changed["reason"] == "tarball SHA-256 differs from release pin"


def test_committed_candidate_record_checks_version_commit_and_hash() -> None:
    body = _tarball()
    pins = _pins(body)
    pins["producer"] = {"goppi_version": "0.0.5", "source_commit": COMMIT}
    pins["goppi_tarball_sha256"] = pins["release"]["tarball_sha256"]
    matched = pin.inspect(mode="candidate-record", pins=pins, eosa="0.0.5")
    assert matched["status"] == "match"
    assert matched["actual_sha256"] == matched["expected_sha256"]
    assert matched["evidence"] == "legacy_fixture_candidate_record"
    pins["goppi_tarball_sha256"] = "0" * 64
    assert pin.inspect(mode="candidate-record", pins=pins, eosa="0.0.5")["status"] == "mismatch"
    pins["goppi_tarball_sha256"] = matched["expected_sha256"]
    pins["producer"]["source_commit"] = OTHER_COMMIT
    assert pin.inspect(mode="candidate-record", pins=pins, eosa="0.0.5")["status"] == "mismatch"
    pins["producer"]["source_commit"] = COMMIT
    pins["producer"]["goppi_version"] = "0.0.4"
    assert pin.inspect(mode="candidate-record", pins=pins, eosa="0.0.5")["status"] == "mismatch"


def test_refresh_preserves_older_version_and_fixture_pin() -> None:
    old = _tarball("0.0.3")
    pins = _pins(old)
    pins["release"]["goppi_version"] = "0.0.3"
    pins["release"]["source_commit"] = None
    original = pins["release"].copy()
    updated = pin.refresh(
        pins=pins,
        version="0.0.5",
        body=_tarball(),
        source_commit=COMMIT,
        eosa="0.0.5",
    )
    assert updated["release_history"] == {"0.0.3": original}
    assert updated["goppi_tarball_sha256"] == "fixture-hash-unchanged"
    assert updated["members"]["fixture"]["bytes"] == 1
    evidence = updated["candidate_verification"]
    assert evidence["schema"] == pin.CANDIDATE_EVIDENCE_SCHEMA
    assert evidence["package_json_sha256"] == pin.tarball_metadata(_tarball())[1]
    checked = pin.inspect(mode="candidate-record", pins=updated, eosa="0.0.5")
    assert checked["status"] == "match"
    assert checked["evidence"] == "committed_candidate_verification"
    with pytest.raises(pin.PinError, match="historical release pin already exists"):
        pin.refresh(pins=updated, version="0.0.3", body=old, source_commit=None, eosa="0.0.3")


def test_refresh_same_version_is_idempotent_or_refused() -> None:
    body = _tarball()
    pins = _pins(body)
    original_release = pins["release"].copy()
    assert (
        pin.refresh(pins=pins, version="0.0.5", body=body, source_commit=COMMIT, eosa="0.0.5")
        == pins
    )
    assert pins["release"] == original_release
    original = json.dumps(pins, sort_keys=True)
    with pytest.raises(pin.PinError, match="already exists with different content"):
        pin.refresh(
            pins=pins,
            version="0.0.5",
            body=_tarball(payload=b"other"),
            source_commit=COMMIT,
            eosa="0.0.5",
        )
    with pytest.raises(pin.PinError, match="already exists with different content"):
        pin.refresh(
            pins=pins,
            version="0.0.5",
            body=body,
            source_commit=OTHER_COMMIT,
            eosa="0.0.5",
        )
    assert json.dumps(pins, sort_keys=True) == original


@pytest.mark.parametrize(
    ("original_commit", "source_commit", "partial_contract"),
    [
        (COMMIT, OTHER_COMMIT, {}),
        (None, COMMIT, {}),
        (COMMIT, None, {}),
        (COMMIT, COMMIT, {"exchange_contract_path": "goppi-exchange-contract.json"}),
        (COMMIT, COMMIT, {"exchange_contract_sha256": "sha256:" + "0" * 64}),
    ],
)
def test_refresh_requires_matching_source_and_absent_contract_fields_for_backfill(
    original_commit: str | None, source_commit: str | None, partial_contract: dict[str, str]
) -> None:
    body = _tarball()
    pins = _pins(body)
    pins["release"].update({"source_commit": original_commit, **partial_contract})
    before = json.dumps(pins, sort_keys=True)
    contract = pin.EXCHANGE_CONTRACT_COPY / "exchange-contract/contract.json"
    with pytest.raises(pin.PinError, match="already exists with different content"):
        pin.refresh(
            pins=pins,
            version="0.0.5",
            body=body,
            source_commit=source_commit,
            eosa="0.0.5",
            contract_bytes=contract.read_bytes(),
        )
    assert json.dumps(pins, sort_keys=True) == before


@pytest.mark.parametrize(
    ("record", "field"),
    [
        ("release", "source_commit"),
        ("release", "goppi_version"),
        ("release", "tarball_sha256"),
        *[
            ("candidate_verification", key)
            for key in (
                "source_commit",
                "goppi_version",
                "tarball_sha256",
                "package_json_sha256",
                "status",
                "schema",
            )
        ],
    ],
)
@pytest.mark.parametrize("invalid_type", [False, True], ids=["missing", "invalid-type"])
def test_refresh_rejects_malformed_fields_without_writing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], record: str, field: str, invalid_type: bool
) -> None:
    body = _tarball()
    pins = _pins(body)
    pins["candidate_verification"] = {
        "schema": pin.CANDIDATE_EVIDENCE_SCHEMA,
        "goppi_version": "0.0.5",
        "source_commit": COMMIT,
        "tarball_sha256": hashlib.sha256(body).hexdigest(),
        "package_json_sha256": pin.tarball_metadata(body)[1],
        "status": "match",
    }
    if invalid_type:
        pins[record][field] = []
    else:
        del pins[record][field]
    path = tmp_path / "pins.json"
    original = json.dumps(pins).encode()
    path.write_bytes(original)
    tarball = tmp_path / "candidate.tgz"
    tarball.write_bytes(body)
    project = tmp_path / "pyproject.toml"
    project.write_text('[project]\nversion = "0.0.5"\n')
    contract = pin.EXCHANGE_CONTRACT_COPY / "exchange-contract/contract.json"
    assert (
        pin.main(
            [
                "refresh",
                "--mode",
                "candidate",
                "--pins",
                str(path),
                "--project",
                str(project),
                "--tarball",
                str(tarball),
                "--version",
                "0.0.5",
                "--source-commit",
                COMMIT,
                "--contract",
                str(contract),
            ]
        )
        == ERROR_EXIT
    )
    assert json.loads(capsys.readouterr().out)["reason"]
    assert path.read_bytes() == original
    assert not (tmp_path / "goppi-exchange-contract.json").exists()


@pytest.mark.parametrize(
    ("record", "field", "reason"),
    [
        ("release", "exchange_contract_path", "exchange_contract_path is invalid"),
        ("release", "exchange_contract_sha256", "exchange_contract_sha256 is invalid"),
        (
            "candidate_verification",
            "source_commit",
            "candidate verification source commit is invalid",
        ),
    ],
)
def test_refresh_refuses_null_fields_on_a_confirmed_pin(
    record: str, field: str, reason: str
) -> None:
    body = _tarball()
    pins = pin.refresh(
        pins=_pins(body), version="0.0.5", body=body, source_commit=COMMIT, eosa="0.0.5"
    )
    pins[record][field] = None
    original = json.dumps(pins, sort_keys=True)
    with pytest.raises(pin.PinError, match=reason):
        pin.refresh(
            pins=pins,
            version="0.0.6",
            body=_tarball("0.0.6"),
            source_commit=OTHER_COMMIT,
            eosa="0.0.6",
        )
    assert json.dumps(pins, sort_keys=True) == original


def test_refresh_preserves_an_explicitly_unconfirmed_older_pin() -> None:
    body = _tarball()
    pins = _pins(body)
    pins["release"]["source_commit"] = None
    pin.refresh(pins=pins, version="0.0.5", body=body, source_commit=None, eosa="0.0.5")
    assert pins["candidate_verification"]["source_commit"] is None
    before = json.dumps(pins, sort_keys=True)
    pin.refresh(pins=pins, version="0.0.5", body=body, source_commit=None, eosa="0.0.5")
    assert json.dumps(pins, sort_keys=True) == before


def test_command_json_and_failure_status(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    body = _tarball()
    pins_path = tmp_path / "pins.json"
    contract_bytes = (
        pin.ROOT / "fixtures/conformance/goppi-exchange-contract/exchange-contract/contract.json"
    ).read_bytes()
    contract_path = tmp_path / "contract.json"
    contract_path.write_bytes(contract_bytes)
    initial_pins = _pins(body)
    pins_path.write_text(json.dumps(initial_pins))
    project = tmp_path / "pyproject.toml"
    project.write_text('[project]\nversion = "0.0.5"\n')
    tarball = tmp_path / "candidate.tgz"
    tarball.write_bytes(body)
    args = [
        "check",
        "--mode",
        "candidate",
        "--pins",
        str(pins_path),
        "--project",
        str(project),
        "--tarball",
        str(tarball),
        "--version",
        "0.0.5",
        "--source-commit",
        COMMIT,
    ]
    assert pin.main(args) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "match"
    tarball.write_bytes(_tarball(payload=b"changed"))
    assert pin.main(args) == 1
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "mismatch"
    assert result["expected_sha256"] != result["actual_sha256"]
    before = pins_path.read_bytes()
    assert pin.main(["refresh", *args[1:]]) == ERROR_EXIT
    assert "refresh requires --contract" in json.loads(capsys.readouterr().out)["reason"]
    assert pin.main(["refresh", *args[1:], "--contract", str(contract_path)]) == ERROR_EXIT
    assert pins_path.read_bytes() == before
    assert "already exists with different content" in json.loads(capsys.readouterr().out)["reason"]
    tarball.write_bytes(body)
    refresh_args = ["refresh", *args[1:], "--contract", str(contract_path)]
    assert pin.main(refresh_args) == 0, capsys.readouterr().out
    assert json.loads(capsys.readouterr().out)["status"] == "match"
    updated = json.loads(pins_path.read_bytes())
    pinned_contract = tmp_path / updated["release"]["exchange_contract_path"]
    assert pinned_contract.read_bytes() == contract_bytes
    assert updated["release"] == {
        **initial_pins["release"],
        "exchange_contract_path": pinned_contract.name,
        "exchange_contract_sha256": "sha256:" + hashlib.sha256(contract_bytes).hexdigest(),
    }
    assert updated["release_history"] == initial_pins["release_history"]
    assert pin.main(refresh_args) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "match"
    assert json.loads(pins_path.read_bytes()) == updated
    contract_path.write_bytes(contract_bytes + b" ")
    assert pin.main(refresh_args) == ERROR_EXIT
    assert "already exists with different content" in json.loads(capsys.readouterr().out)["reason"]
    assert json.loads(pins_path.read_bytes()) == updated
    assert pinned_contract.read_bytes() == contract_bytes


def test_candidate_record_cli_and_error_identity(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    body = _tarball()
    pins = _pins(body)
    pins["producer"] = {"goppi_version": "0.0.5", "source_commit": COMMIT}
    pins["goppi_tarball_sha256"] = pins["release"]["tarball_sha256"]
    pins_path = tmp_path / "pins.json"
    pins_path.write_text(json.dumps(pins))
    project = tmp_path / "pyproject.toml"
    project.write_text('[project]\nversion = "0.0.5"\n')
    args = [
        "check",
        "--mode",
        "candidate-record",
        "--pins",
        str(pins_path),
        "--project",
        str(project),
    ]
    assert pin.main(args) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "match"
    pins["producer"]["source_commit"] = OTHER_COMMIT
    pins_path.write_text(json.dumps(pins))
    assert pin.main(args) == 1
    mismatch = json.loads(capsys.readouterr().out)
    assert mismatch["goppi_version"] == "0.0.5"
    assert mismatch["expected_sha256"] == mismatch["actual_sha256"]
    assert pin.main([*args, "--tarball", "unneeded.tgz"]) == ERROR_EXIT
    error = json.loads(capsys.readouterr().out)
    assert error["goppi_version"] == "0.0.5"
    assert error["expected_sha256"] == pins["release"]["tarball_sha256"]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("goppi_version", "0.0.4"),
        ("source_commit", OTHER_COMMIT),
        ("tarball_sha256", "0" * 64),
        ("package_json_sha256", "invalid"),
        ("status", "mismatch"),
        ("schema", "unknown"),
    ],
)
def test_new_candidate_record_refuses_mismatched_evidence(field: str, value: str) -> None:
    body = _tarball()
    pins = _pins(_tarball("0.0.4"))
    pins["release"]["goppi_version"] = "0.0.4"
    pins["release"]["source_commit"] = None
    pin.refresh(pins=pins, version="0.0.5", body=body, source_commit=COMMIT, eosa="0.0.5")
    pins["candidate_verification"][field] = value
    if field in {"schema", "package_json_sha256", "status"}:
        with pytest.raises(pin.PinError, match="candidate verification evidence is invalid"):
            pin.inspect(mode="candidate-record", pins=pins, eosa="0.0.5")
    else:
        assert pin.inspect(mode="candidate-record", pins=pins, eosa="0.0.5")["status"] == "mismatch"


def test_new_candidate_record_requires_evidence_and_matches_release_identity() -> None:
    body = _tarball()
    pins = _pins(_tarball("0.0.4"))
    pins["producer"] = {"goppi_version": "0.0.4", "source_commit": OTHER_COMMIT}
    pins["release"]["goppi_version"] = "0.0.4"
    pins["release"]["source_commit"] = OTHER_COMMIT
    pins["goppi_tarball_sha256"] = hashlib.sha256(_tarball("0.0.4")).hexdigest()
    fixture_hash = pins["goppi_tarball_sha256"]
    pin.refresh(pins=pins, version="0.0.5", body=body, source_commit=COMMIT, eosa="0.0.5")
    assert fixture_hash != pins["release"]["tarball_sha256"]
    assert pins["goppi_tarball_sha256"] == fixture_hash
    assert pins["producer"] == {"goppi_version": "0.0.4", "source_commit": OTHER_COMMIT}
    assert pin.inspect(mode="candidate-record", pins=pins, eosa="0.0.5")["status"] == "match"
    del pins["candidate_verification"]
    assert pin.inspect(mode="candidate-record", pins=pins, eosa="0.0.5")["status"] == "mismatch"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("goppi_version", "0.0.4"),
        ("source_commit", OTHER_COMMIT),
        ("tarball_sha256", "0" * 64),
    ],
)
def test_new_candidate_record_refuses_changed_release_pin(field: str, value: str) -> None:
    pins = _pins(_tarball("0.0.4"))
    pins["release"]["goppi_version"] = "0.0.4"
    pins["release"]["source_commit"] = None
    pin.refresh(pins=pins, version="0.0.5", body=_tarball(), source_commit=COMMIT, eosa="0.0.5")
    pins["release"][field] = value
    assert pin.inspect(mode="candidate-record", pins=pins, eosa="0.0.5")["status"] == "mismatch"
