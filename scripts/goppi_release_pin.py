"""Check or refresh the Goppi release pin without changing fixture provenance."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import tarfile
import tomllib
import urllib.error
import urllib.request
from collections.abc import Callable
from http import HTTPStatus
from pathlib import Path
from typing import Any, cast

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import import_goppi_exchange_contract as exchange_contract  # noqa: E402

PINS = ROOT / "fixtures/conformance/goppi-execution-v2/pins.json"
EXCHANGE_CONTRACT_COPY = exchange_contract.TARGET
PROJECT = ROOT / "pyproject.toml"
SCHEMA = "eosa.goppi_execution_v2_fixture_pins.v1"
CANDIDATE_EVIDENCE_SCHEMA = "eosa.goppi_candidate_verification.v1"
VERSION = re.compile(r"0|[1-9][0-9]*")
COMMIT = re.compile(r"[0-9a-f]{40}\Z")
SHA256 = re.compile(r"[0-9a-f]{64}\Z")
CONTRACT_SHA256 = re.compile(r"sha256:[0-9a-f]{64}\Z")
PACKAGE = "@ntts9990/goppi"
REGISTRY = "https://registry.npmjs.org"
VERSION_PARTS = 3
Fetch = Callable[[str], bytes]


class PinError(Exception):
    """A release identity, archive, or pin cannot be verified."""


def valid_version(value: str) -> str:
    if len(value.split(".")) != VERSION_PARTS or any(
        not VERSION.fullmatch(p) for p in value.split(".")
    ):
        raise PinError(f"invalid version: {value}")
    return value


def valid_commit(value: str) -> str:
    if not COMMIT.fullmatch(value):
        raise PinError("source commit must be a full lowercase Git SHA")
    return value


def eosa_version(path: Path = PROJECT) -> str:
    project = cast(dict[str, Any], tomllib.loads(path.read_text(encoding="utf-8"))["project"])
    return valid_version(cast(str, project["version"]))


def load_pins(path: Path = PINS) -> dict[str, Any]:
    pins = cast(dict[str, Any], json.loads(path.read_bytes()))
    if pins.get("schema") != SCHEMA or not isinstance(pins.get("members"), dict):
        raise PinError(f"invalid fixture pins: {path}")
    return pins


def release_pin(pins: dict[str, Any]) -> dict[str, Any]:
    value = pins.get("release")
    if not isinstance(value, dict):
        raise PinError("release pin is missing")
    value = cast(dict[str, Any], value)
    version = value.get("goppi_version")
    digest = value.get("tarball_sha256")
    commit = value.get("source_commit")
    if not isinstance(version, str):
        raise PinError("release goppi_version is invalid")
    valid_version(version)
    if not isinstance(digest, str) or not SHA256.fullmatch(digest):
        raise PinError("release tarball_sha256 is invalid")
    if commit is not None and (not isinstance(commit, str) or not COMMIT.fullmatch(commit)):
        raise PinError("release source_commit is invalid")
    contract_sha = value.get("exchange_contract_sha256")
    if contract_sha is not None and (
        not isinstance(contract_sha, str) or not CONTRACT_SHA256.fullmatch(contract_sha)
    ):
        raise PinError("release exchange_contract_sha256 is invalid")
    contract_path = value.get("exchange_contract_path")
    if contract_path is not None and not exchange_contract.is_safe_relative_path(contract_path):
        raise PinError("release exchange_contract_path is invalid")
    return value


def tarball_metadata(body: bytes) -> tuple[str, str]:
    import io

    try:
        with tarfile.open(fileobj=io.BytesIO(body), mode="r:gz") as archive:
            members = [m for m in archive if m.name == "package/package.json" and m.isfile()]
            if len(members) != 1 or members[0].size > 1024 * 1024:
                raise PinError("tarball has no single bounded package/package.json")
            stream = archive.extractfile(members[0])
            if stream is None:
                raise PinError("tarball package metadata cannot be read")
            metadata = stream.read()
            package = cast(dict[str, Any], json.loads(metadata))
    except (OSError, tarfile.TarError, ValueError, UnicodeDecodeError) as error:
        raise PinError(f"invalid Goppi tarball: {error}") from error
    if package.get("name") != PACKAGE or not isinstance(package.get("version"), str):
        raise PinError("tarball package identity is invalid")
    return valid_version(cast(str, package["version"])), hashlib.sha256(metadata).hexdigest()


def tarball_version(body: bytes) -> str:
    return tarball_metadata(body)[0]


def fetch_url(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "eosa-goppi-pin-check"})
    with urllib.request.urlopen(request, timeout=60) as response:
        return cast(bytes, response.read())


def published_tarball(version: str, fetch: Fetch = fetch_url) -> bytes:
    valid_version(version)
    url = f"{REGISTRY}/@ntts9990/goppi/-/goppi-{version}.tgz"
    try:
        return fetch(url)
    except urllib.error.HTTPError as error:
        if error.code == HTTPStatus.NOT_FOUND:
            raise PinError(f"published Goppi {version} tarball is unavailable") from error
        raise


def _candidate_record(pins: dict[str, Any]) -> tuple[str, str, str, str]:
    evidence = pins.get("candidate_verification")
    if evidence is None:
        # Existing fixture pins predate the separate candidate record.
        producer = pins.get("producer")
        if not isinstance(producer, dict):
            raise PinError("candidate producer record is missing")
        producer = cast(dict[str, Any], producer)
        actual_version = producer.get("goppi_version")
        actual_commit = producer.get("source_commit")
        actual = pins.get("goppi_tarball_sha256")
        source = "legacy_fixture_candidate_record"
    else:
        if not isinstance(evidence, dict):
            raise PinError("candidate verification record is invalid")
        evidence = cast(dict[str, Any], evidence)
        if (
            set(evidence)
            != {
                "schema",
                "goppi_version",
                "source_commit",
                "tarball_sha256",
                "package_json_sha256",
                "status",
            }
            or evidence.get("schema") != CANDIDATE_EVIDENCE_SCHEMA
            or evidence.get("status") != "match"
            or not isinstance(evidence.get("package_json_sha256"), str)
            or not SHA256.fullmatch(evidence["package_json_sha256"])
        ):
            raise PinError("candidate verification evidence is invalid")
        actual_version = evidence.get("goppi_version")
        actual_commit = evidence.get("source_commit")
        actual = evidence.get("tarball_sha256")
        source = "committed_candidate_verification"
    if not isinstance(actual_version, str):
        raise PinError("candidate verification version is missing")
    valid_version(actual_version)
    if not isinstance(actual_commit, str) or not COMMIT.fullmatch(actual_commit):
        raise PinError("candidate verification source commit is invalid")
    if not isinstance(actual, str) or not SHA256.fullmatch(actual):
        raise PinError("candidate verification tarball SHA-256 is invalid")
    return actual_version, actual_commit, actual, source


def _inspect_candidate_record(
    pins: dict[str, Any], eosa: str, pin: dict[str, Any], result: dict[str, Any]
) -> dict[str, Any]:
    actual_version, actual_commit, actual, source = _candidate_record(pins)
    result["actual_sha256"] = actual
    result["evidence"] = source
    if pin["goppi_version"] != eosa or actual_version != pin["goppi_version"]:
        result["reason"] = "eosa, candidate, and pinned Goppi versions differ"
    elif actual_commit != pin["source_commit"]:
        result["reason"] = "candidate and pinned source commits differ"
    elif actual != pin["tarball_sha256"]:
        result["reason"] = "candidate and release tarball SHA-256 differ"
    else:
        result["status"] = "match"
    return result


def inspect(  # noqa: PLR0913
    *,
    mode: str,
    pins: dict[str, Any],
    eosa: str,
    candidate: bytes | None = None,
    candidate_version: str | None = None,
    source_commit: str | None = None,
    fetch: Fetch = fetch_url,
) -> dict[str, Any]:
    pin = release_pin(pins)
    pinned_version = cast(str, pin["goppi_version"])
    expected = cast(str, pin["tarball_sha256"])
    result: dict[str, Any] = {
        "schema": "eosa.goppi_release_pin_check.v1",
        "mode": mode,
        "eosa_version": eosa,
        "goppi_version": pinned_version,
        "major_minor": ".".join(pinned_version.split(".")[:2]),
        "source_commit": pin["source_commit"],
        "expected_sha256": expected,
        "actual_sha256": None,
        "status": "mismatch",
        "reason": None,
    }
    if mode == "candidate-record":
        return _inspect_candidate_record(pins, eosa, pin, result)
    if mode == "candidate":
        if candidate is None or candidate_version is None or source_commit is None:
            raise PinError("candidate mode requires tarball, version, and confirmed source commit")
        valid_commit(source_commit)
        body = candidate
    elif mode == "published":
        body = published_tarball(pinned_version, fetch)
    else:
        raise PinError(f"invalid mode: {mode}")
    actual = hashlib.sha256(body).hexdigest()
    result["actual_sha256"] = actual
    actual_version = tarball_version(body)
    if pinned_version != eosa:
        result["reason"] = "eosa and pinned Goppi versions differ"
    elif mode == "candidate" and candidate_version != pinned_version:
        result["reason"] = "candidate and pinned Goppi versions differ"
    elif mode == "candidate" and source_commit != pin["source_commit"]:
        result["reason"] = "candidate and pinned source commits differ"
    elif actual_version != pinned_version:
        result["reason"] = "tarball and pinned Goppi versions differ"
    elif actual != expected:
        result["reason"] = "tarball SHA-256 differs from release pin"
    else:
        result["status"] = "match"
    return result


def inspect_exchange_contract(
    *, pins_path: Path = PINS, eosa_copy: Path = EXCHANGE_CONTRACT_COPY
) -> dict[str, Any]:
    """Check offline that ``eosa_copy`` matches its pin and contains the pinned Goppi contract."""
    problems = exchange_contract.pinned_containment_problems(pins_path, eosa_copy)
    goppi_version: str | None = None
    contract_path: str | None = None
    expected_contract_sha256: str | None = None
    actual_contract_sha256: str | None = None
    goppi_contract_version: str | None = None
    eosa_contract_version: str | None = None
    try:
        pins = load_pins(pins_path)
        pin_entry = release_pin(pins)
        goppi_version = cast(str, pin_entry["goppi_version"])
        raw_path = pin_entry.get("exchange_contract_path")
        raw_sha = pin_entry.get("exchange_contract_sha256")
        if isinstance(raw_path, str):
            contract_path = raw_path
        if isinstance(raw_sha, str):
            expected_contract_sha256 = raw_sha
        if contract_path is not None and exchange_contract.is_safe_relative_path(contract_path):
            raw_contract = exchange_contract.read_safe_regular_file(
                pins_path.parent,
                contract_path,
                max_bytes=exchange_contract.MAX_CONTRACT_BYTES,
            )
            actual_contract_sha256 = exchange_contract.sha256(raw_contract)
            parsed_goppi, _ = exchange_contract.parse_contract_index(
                raw_contract, "goppi contract.json"
            )
            if parsed_goppi is not None:
                goppi_contract_version = cast(str, parsed_goppi["contract_version"])
    except (PinError, exchange_contract.ContractError, OSError, json.JSONDecodeError):
        pass
    try:
        eosa_raw = exchange_contract.read_safe_regular_file(
            eosa_copy,
            exchange_contract.CONTRACT,
            max_bytes=exchange_contract.MAX_CONTRACT_BYTES,
        )
        parsed_eosa, _ = exchange_contract.parse_contract_index(
            eosa_raw, f"eosa {exchange_contract.CONTRACT}"
        )
        if parsed_eosa is not None:
            eosa_contract_version = cast(str, parsed_eosa["contract_version"])
    except (exchange_contract.ContractError, OSError):
        pass
    reason = (
        None
        if not problems
        else (
            "; ".join(problems)
            + ". Update fixtures/conformance/goppi-exchange-contract with "
            "scripts/import_goppi_exchange_contract.py or refresh the release pin with "
            "scripts/goppi_release_pin.py refresh --contract."
        )
    )
    return {
        "schema": "eosa.goppi_release_pin_check.v1",
        "mode": "exchange-contract",
        "goppi_version": goppi_version,
        "exchange_contract_path": contract_path,
        "expected_contract_sha256": expected_contract_sha256,
        "actual_contract_sha256": actual_contract_sha256,
        "goppi_contract_version": goppi_contract_version,
        "eosa_contract_version": eosa_contract_version,
        "status": "match" if not problems else "mismatch",
        "reason": reason,
        "problems": problems,
    }


def _contract_release_fields(
    contract_bytes: bytes | None, contract_path: str
) -> dict[str, Any]:
    if contract_bytes is None:
        return {}
    if not exchange_contract.is_safe_relative_path(contract_path):
        raise PinError("exchange_contract_path must be a relative contract path")
    parsed_contract, contract_problems = exchange_contract.parse_contract_index(
        contract_bytes, "goppi contract.json"
    )
    if parsed_contract is None:
        raise PinError(f"invalid Goppi exchange contract: {'; '.join(contract_problems)}")
    return {
        "exchange_contract_path": contract_path,
        "exchange_contract_sha256": exchange_contract.sha256(contract_bytes),
    }


def refresh(  # noqa: PLR0913
    *,
    pins: dict[str, Any],
    version: str,
    body: bytes,
    source_commit: str | None,
    eosa: str,
    contract_bytes: bytes | None = None,
    contract_path: str = exchange_contract.DEFAULT_RELEASE_CONTRACT_FILE,
) -> dict[str, Any]:
    valid_version(version)
    if version != eosa:
        raise PinError("eosa and Goppi release versions must match")
    if tarball_version(body) != version:
        raise PinError("tarball and requested Goppi versions differ")
    if source_commit is not None and not COMMIT.fullmatch(source_commit):
        raise PinError("source commit must be a full lowercase Git SHA")
    contract_fields = _contract_release_fields(contract_bytes, contract_path)
    previous = release_pin(pins)
    history = pins.get("release_history", {})
    if not isinstance(history, dict):
        raise PinError("release_history is invalid")
    old_version = cast(str, previous["goppi_version"])
    new_release: dict[str, Any] = {
        "goppi_version": version,
        "source_commit": source_commit,
        "tarball_sha256": hashlib.sha256(body).hexdigest(),
        **contract_fields,
    }
    if old_version != version:
        if version in history:
            raise PinError(f"historical release pin already exists: {version}")
        history[old_version] = {
            key: value for key, value in previous.items() if key != "exchange_contract_path"
        }
    else:
        if previous["source_commit"] is not None and source_commit is None:
            source_commit = cast(str, previous["source_commit"])
            new_release["source_commit"] = source_commit
        if previous != new_release:
            raise PinError(f"release pin for {version} already exists with different content")
    pins["release_history"] = history
    pins["release"] = new_release
    pins["candidate_verification"] = {
        "schema": CANDIDATE_EVIDENCE_SCHEMA,
        "goppi_version": version,
        "source_commit": source_commit,
        "tarball_sha256": hashlib.sha256(body).hexdigest(),
        "package_json_sha256": tarball_metadata(body)[1],
        "status": "match",
    }
    return pins


def _run_exchange_contract_cli(args: argparse.Namespace) -> int:
    if args.action != "check" or any(
        value is not None
        for value in (args.tarball, args.version, args.source_commit, args.contract)
    ):
        print(
            json.dumps(
                {
                    "schema": "eosa.goppi_release_pin_check.v1",
                    "mode": args.mode,
                    "status": "error",
                    "reason": (
                        "exchange-contract mode checks the committed pins and contract copy only"
                    ),
                },
                sort_keys=True,
            )
        )
        return 2
    outcome = inspect_exchange_contract(pins_path=args.pins, eosa_copy=args.exchange_contract_copy)
    print(json.dumps(outcome, sort_keys=True))
    return 0 if outcome["status"] == "match" else 1


def _read_cli_contract(args: argparse.Namespace) -> bytes | None:
    if args.action != "refresh":
        if args.contract is not None:
            raise PinError("--contract is only accepted with refresh")
        return None
    if args.contract is None:
        raise PinError(
            "refresh requires --contract pointing to Goppi's "
            "fixtures/exchange-contract/contract.json"
        )
    if args.contract.is_symlink() or not args.contract.is_file():
        raise PinError(f"invalid --contract file: {args.contract}")
    if args.contract.stat().st_size > exchange_contract.MAX_CONTRACT_BYTES:
        raise PinError(
            f"invalid --contract file: exceeds {exchange_contract.MAX_CONTRACT_BYTES} bytes"
        )
    return cast(Path, args.contract).read_bytes()


def _load_cli_inputs(
    args: argparse.Namespace, pins: dict[str, Any], error_context: dict[str, Any]
) -> tuple[str, bytes | None, bytes | None]:
    contract_bytes = _read_cli_contract(args)
    if args.mode == "candidate":
        if args.tarball is None or args.version is None or args.source_commit is None:
            raise PinError("candidate mode requires --tarball, --version, and --source-commit")
        body: bytes | None = cast(Path, args.tarball).read_bytes()
        error_context["actual_sha256"] = hashlib.sha256(body).hexdigest()
        version = valid_version(cast(str, args.version))
    elif args.mode == "published":
        if args.tarball is not None:
            raise PinError("published mode reads the npm tarball, not --tarball")
        version = valid_version(
            cast(str, args.version)
            if args.version
            else cast(str, release_pin(pins)["goppi_version"])
        )
        body = published_tarball(version)
        error_context["actual_sha256"] = hashlib.sha256(body).hexdigest()
    else:
        if args.action != "check" or any(
            value is not None for value in (args.tarball, args.version, args.source_commit)
        ):
            raise PinError("candidate-record mode reads the committed pins only")
        version = cast(str, release_pin(pins)["goppi_version"])
        body = None
    return version, body, contract_bytes


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("check", "refresh"))
    parser.add_argument(
        "--mode",
        choices=("candidate", "candidate-record", "published", "exchange-contract"),
        required=True,
    )
    parser.add_argument("--pins", type=Path, default=PINS)
    parser.add_argument("--project", type=Path, default=PROJECT)
    parser.add_argument("--tarball", type=Path, help="tarball made by the candidate release gate")
    parser.add_argument("--version", help="confirmed candidate Goppi version")
    parser.add_argument("--source-commit", help="confirmed full candidate source commit")
    parser.add_argument(
        "--contract",
        type=Path,
        help="Goppi fixtures/exchange-contract/contract.json for refresh",
    )
    parser.add_argument(
        "--exchange-contract-copy",
        type=Path,
        default=EXCHANGE_CONTRACT_COPY,
        help="imported eosa exchange-contract copy directory",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    if args.mode == "exchange-contract":
        return _run_exchange_contract_cli(args)
    error_context: dict[str, Any] = {
        "goppi_version": None,
        "expected_sha256": None,
        "actual_sha256": None,
    }
    try:
        pins = load_pins(args.pins)
        pinned = release_pin(pins)
        error_context["goppi_version"] = pinned["goppi_version"]
        error_context["expected_sha256"] = pinned["tarball_sha256"]
        eosa = eosa_version(args.project)
        version, body, contract_bytes = _load_cli_inputs(args, pins, error_context)
        if args.action == "refresh":
            contract_dest = args.pins.parent / exchange_contract.DEFAULT_RELEASE_CONTRACT_FILE
            if contract_dest.is_symlink():
                raise PinError(f"refusing to write symbolic link: {contract_dest}")
            updated = refresh(
                pins=pins,
                version=version,
                body=cast(bytes, body),
                source_commit=args.source_commit,
                eosa=eosa,
                contract_bytes=contract_bytes,
            )
            if contract_bytes is not None:
                contract_dest.write_bytes(contract_bytes)
            args.pins.write_text(
                json.dumps(updated, indent=2, sort_keys=True) + "\n", encoding="utf-8"
            )
            target_pins = updated
        else:
            if (
                args.mode == "published"
                and args.version
                and version != release_pin(pins)["goppi_version"]
            ):
                raise PinError("published check must use the pinned Goppi version")
            target_pins = pins
        outcome = inspect(
            mode=args.mode,
            pins=target_pins,
            eosa=eosa,
            candidate=body if args.mode == "candidate" else None,
            candidate_version=version if args.mode == "candidate" else None,
            source_commit=args.source_commit,
            fetch=lambda _: cast(bytes, body),
        )
        print(json.dumps(outcome, sort_keys=True))
        return 0 if outcome["status"] == "match" else 1
    except (PinError, OSError, json.JSONDecodeError, urllib.error.URLError) as error:
        print(
            json.dumps(
                {
                    "schema": "eosa.goppi_release_pin_check.v1",
                    "mode": args.mode,
                    "status": "error",
                    "reason": str(error),
                    **error_context,
                },
                sort_keys=True,
            )
        )
        return 2


if __name__ == "__main__":
    sys.exit(main())
