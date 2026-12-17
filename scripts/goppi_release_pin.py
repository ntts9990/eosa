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
PINS = ROOT / "fixtures/conformance/goppi-execution-v2/pins.json"
PROJECT = ROOT / "pyproject.toml"
SCHEMA = "eosa.goppi_execution_v2_fixture_pins.v1"
VERSION = re.compile(r"0|[1-9][0-9]*")
COMMIT = re.compile(r"[0-9a-f]{40}\Z")
SHA256 = re.compile(r"[0-9a-f]{64}\Z")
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


def version_pair(value: str) -> tuple[int, int]:
    major, minor, _ = valid_version(value).split(".")
    return int(major), int(minor)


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
    return value


def tarball_version(body: bytes) -> str:
    import io

    try:
        with tarfile.open(fileobj=io.BytesIO(body), mode="r:gz") as archive:
            members = [m for m in archive if m.name == "package/package.json" and m.isfile()]
            if len(members) != 1 or members[0].size > 1024 * 1024:
                raise PinError("tarball has no single bounded package/package.json")
            stream = archive.extractfile(members[0])
            if stream is None:
                raise PinError("tarball package metadata cannot be read")
            package = cast(dict[str, Any], json.load(stream))
    except (OSError, tarfile.TarError, ValueError, UnicodeDecodeError) as error:
        raise PinError(f"invalid Goppi tarball: {error}") from error
    if package.get("name") != PACKAGE or not isinstance(package.get("version"), str):
        raise PinError("tarball package identity is invalid")
    return valid_version(cast(str, package["version"]))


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
    if mode == "candidate":
        if candidate is None or candidate_version is None or source_commit is None:
            raise PinError("candidate mode requires tarball, version, and confirmed source commit")
        if not COMMIT.fullmatch(source_commit):
            raise PinError("candidate source commit must be a full lowercase Git SHA")
        body = candidate
    elif mode == "published":
        body = published_tarball(pinned_version, fetch)
    else:
        raise PinError(f"invalid mode: {mode}")
    actual = hashlib.sha256(body).hexdigest()
    result["actual_sha256"] = actual
    actual_version = tarball_version(body)
    if version_pair(pinned_version) != version_pair(eosa) or pinned_version != eosa:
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


def refresh(
    *,
    pins: dict[str, Any],
    version: str,
    body: bytes,
    source_commit: str | None,
    eosa: str,
) -> dict[str, Any]:
    valid_version(version)
    if version != eosa:
        raise PinError("eosa and Goppi release versions must match")
    if tarball_version(body) != version:
        raise PinError("tarball and requested Goppi versions differ")
    if source_commit is not None and not COMMIT.fullmatch(source_commit):
        raise PinError("source commit must be a full lowercase Git SHA")
    previous = release_pin(pins)
    history = pins.get("release_history", {})
    if not isinstance(history, dict):
        raise PinError("release_history is invalid")
    old_version = cast(str, previous["goppi_version"])
    if old_version != version:
        if version in history:
            raise PinError(f"historical release pin already exists: {version}")
        history[old_version] = previous.copy()
    elif previous["source_commit"] is not None and source_commit is None:
        source_commit = cast(str, previous["source_commit"])
    pins["release_history"] = history
    pins["release"] = {
        "goppi_version": version,
        "source_commit": source_commit,
        "tarball_sha256": hashlib.sha256(body).hexdigest(),
    }
    return pins


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("check", "refresh"))
    parser.add_argument("--mode", choices=("candidate", "published"), required=True)
    parser.add_argument("--pins", type=Path, default=PINS)
    parser.add_argument("--project", type=Path, default=PROJECT)
    parser.add_argument("--tarball", type=Path, help="tarball made by the candidate release gate")
    parser.add_argument("--version", help="confirmed candidate Goppi version")
    parser.add_argument("--source-commit", help="confirmed full candidate source commit")
    args = parser.parse_args(argv)
    try:
        pins = load_pins(args.pins)
        eosa = eosa_version(args.project)
        if args.mode == "candidate":
            if args.tarball is None or args.version is None or args.source_commit is None:
                raise PinError("candidate mode requires --tarball, --version, and --source-commit")
            body = cast(Path, args.tarball).read_bytes()
            version = valid_version(cast(str, args.version))
        else:
            if args.tarball is not None:
                raise PinError("published mode reads the npm tarball, not --tarball")
            version = valid_version(
                cast(str, args.version)
                if args.version
                else cast(str, release_pin(pins)["goppi_version"])
            )
            body = published_tarball(version)
        if args.action == "refresh":
            updated = refresh(
                pins=pins,
                version=version,
                body=body,
                source_commit=args.source_commit,
                eosa=eosa,
            )
            args.pins.write_text(
                json.dumps(updated, indent=2, sort_keys=True) + "\n", encoding="utf-8"
            )
            outcome = inspect(
                mode=args.mode,
                pins=updated,
                eosa=eosa,
                candidate=body if args.mode == "candidate" else None,
                candidate_version=version if args.mode == "candidate" else None,
                source_commit=args.source_commit,
                fetch=lambda _: body,
            )
        else:
            if (
                args.mode == "published"
                and args.version
                and version != release_pin(pins)["goppi_version"]
            ):
                raise PinError("published check must use the pinned Goppi version")
            outcome = inspect(
                mode=args.mode,
                pins=pins,
                eosa=eosa,
                candidate=body if args.mode == "candidate" else None,
                candidate_version=version if args.mode == "candidate" else None,
                source_commit=args.source_commit,
                fetch=lambda _: body,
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
                },
                sort_keys=True,
            )
        )
        return 2


if __name__ == "__main__":
    sys.exit(main())
