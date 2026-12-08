"""Standalone behavior and boundary checks."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from pathlib import Path
from typing import cast

import pytest
from _external_formats import EXTERNAL_CAPTURES, EXTERNAL_DIRECTORIES, ingestor
from _script_loader import load_module_from_path
from eosa_core.canonical import content_digest

from eosa.instrument.ingest import formats
from eosa.instrument.ingest.application import DEFAULT_MAX_BYTES
from eosa.instrument.ingest.project import Source
from eosa.instrument.ingest.transport import Ingestor

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = REPO_ROOT / "scripts" / "external_manifest.py"
EXTERNAL = REPO_ROOT / "fixtures/golden/external"
PINNED_FIXTURE_ROOTS = (REPO_ROOT / "fixtures", REPO_ROOT / "tests/fixtures")
PINNED_SOURCE_FIXTURES = frozenset(
    {
        "fixtures/conformance/goppi-c55-common",
        "fixtures/conformance/goppi-trajectory",
        "tests/fixtures/goppi-trajectory-pi15",
    }
)
SOURCE_COMMIT_LINE = re.compile(r"^Source commit: `([0-9a-f]{40})`$", re.MULTILINE)
GOPPI_COMMIT_LINK = re.compile(r"github\.com/ntts9990/goppi/commit/([0-9a-f]{40})")
RECORD_KEYS = frozenset({"source_record", "capture_kind", "tool", "files", "recipe"})

external_manifest = load_module_from_path("external_manifest", SCRIPT_PATH)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _records() -> dict[str, dict[str, object]]:
    return {
        path.parent.name: cast(dict[str, object], json.loads(path.read_text(encoding="utf-8")))
        for path in sorted(EXTERNAL.glob("*/observations.json"))
    }


def _files(record: dict[str, object]) -> dict[str, dict[str, object]]:
    return cast(dict[str, dict[str, object]], record["files"])


def _selector(entry: dict[str, object]) -> tuple[str, str]:
    source = cast(dict[str, str], entry["source"])
    return source["format"], source["format_version"]


def _ingestor() -> Ingestor:
    return ingestor(formats.external_codecs(), max_bytes=DEFAULT_MAX_BYTES)


def test_every_declared_capture_directory_has_a_record() -> None:
    present = {path.name for path in EXTERNAL.iterdir() if path.is_dir()}
    assert present == EXTERNAL_DIRECTORIES
    for name in sorted(present):
        assert (EXTERNAL / name / "observations.json").is_file(), name
        assert (EXTERNAL / name / "SOURCE.md").is_file(), name


def test_every_capture_record_is_complete_and_matches_its_bytes() -> None:
    ingestor = _ingestor()
    for vendor, record in _records().items():
        assert RECORD_KEYS <= record.keys(), vendor
        assert record["source_record"] == "SOURCE.md"
        tool_name, _, capture_kind = EXTERNAL_CAPTURES[vendor]
        assert record["capture_kind"] == capture_kind
        tool = cast(dict[str, str], record["tool"])
        version = tool.get("version", tool.get("server_version"))
        assert version, vendor
        assert tool["name"] == tool_name
        files = _files(record)
        assert files, vendor
        for name, entry in files.items():
            target = EXTERNAL / vendor / name
            digest = "sha256:" + _sha256(target)
            assert entry["ref"] == entry["raw_hash"] == digest, (vendor, name)
            selector = _selector(entry)
            assert selector in formats.external_codecs(), (vendor, name)
            assert selector[1] == version, (vendor, name)
            pinned = ingestor.file(target, Source(*selector, None)).observation
            assert content_digest(pinned) == entry["observation_digest"], (vendor, name)
        recipe = cast(dict[str, dict[str, str]], record["recipe"])
        assert recipe, vendor
        for name, item in recipe.items():
            assert _sha256(EXTERNAL / vendor / name) == item["sha256"], (vendor, name)


def test_readers_and_captures_cover_each_other_exactly() -> None:
    captured: set[tuple[str, str]] = set()
    for vendor, record in _records().items():
        for entry in _files(record).values():
            fmt, version = _selector(entry)
            assert fmt.startswith(EXTERNAL_CAPTURES[vendor][1] + "."), (vendor, fmt)
            captured.add((fmt, version))
    assert captured == set(formats.external_codecs())


def test_committed_manifest_is_exactly_the_derivation() -> None:
    assert external_manifest.check(EXTERNAL, REPO_ROOT) == []
    document = json.loads((EXTERNAL / "manifest.json").read_text(encoding="utf-8"))
    assert set(document) == {"formats"}
    manifest = document["formats"]
    assert manifest == external_manifest.derive(EXTERNAL, REPO_ROOT)
    for entry in manifest:
        assert set(entry) == {"format", "version", "path", "raw_sha256"}
        assert (REPO_ROOT / entry["path"]).is_file()
    assert {entry["format"] for entry in manifest} == {sel[0] for sel in formats.external_codecs()}
    assert [entry["path"] for entry in manifest] == sorted(entry["path"] for entry in manifest)


def _drop_vendor(external: Path) -> str:
    shutil.rmtree(external / "promptfoo")
    return f"{external / 'manifest.json'}: differs from the derivation; regenerate with --write"


def _drop_version(external: Path) -> str:
    record_path = external / "inspect/observations.json"
    record = json.loads(record_path.read_text(encoding="utf-8"))
    for entry in record["files"].values():
        del entry["source"]["format_version"]
    record_path.write_text(json.dumps(record), encoding="utf-8")
    return "incomplete source selector"


def _edit_bytes(external: Path) -> str:
    capture = external / "otlp-json/capture.json"
    capture.write_bytes(capture.read_bytes() + b"\n")
    return "raw digest does not match the bytes"


def _stale_manifest(external: Path) -> str:
    (external / "manifest.json").write_text('{"formats": []}\n', encoding="utf-8")
    return "differs from the derivation"


def _corrupt_record(external: Path) -> str:
    (external / "deepeval/observations.json").write_text("{not json", encoding="utf-8")
    return "not JSON"


FAULTS = {
    "drop_vendor": _drop_vendor,
    "drop_version": _drop_version,
    "edit_bytes": _edit_bytes,
    "stale_manifest": _stale_manifest,
    "corrupt_record": _corrupt_record,
}


@pytest.mark.parametrize("fault", sorted(FAULTS))
def test_matrix_cannot_pass_with_a_missing_or_altered_capture(tmp_path: Path, fault: str) -> None:
    repo = tmp_path / "repo"
    external = repo / "fixtures/golden/external"
    shutil.copytree(EXTERNAL, external)
    expected = FAULTS[fault](external)
    problems = external_manifest.check(external, repo)
    assert len(problems) == 1 and expected in problems[0], (fault, problems)
    if fault == "drop_vendor":
        # Another version may still cover the same namespace. Compare exact selectors to
        # expose the removed capture rather than only comparing producer names.
        derived = external_manifest.derive(external, repo)
        assert {(entry["format"], entry["version"]) for entry in derived} != set(
            formats.external_codecs()
        )


def _pinned_source_fixtures() -> list[Path]:
    """Every fixture directory whose pins.json names the producer commit it was copied from."""
    return sorted(
        path.parent
        for root in PINNED_FIXTURE_ROOTS
        for path in root.rglob("pins.json")
        if "source_commit" in json.loads(path.read_bytes())
    )


def source_commit_problems(fixture: Path) -> list[str]:
    """SOURCE.md must declare, and link only to, the commit that pins.json records."""
    pinned = json.loads((fixture / "pins.json").read_bytes())["source_commit"]
    source = fixture / "SOURCE.md"
    if not source.is_file():
        return ["SOURCE.md is missing"]
    text = source.read_text(encoding="utf-8")
    problems: list[str] = []
    declared = SOURCE_COMMIT_LINE.findall(text)
    if declared != [pinned]:
        problems.append(f"SOURCE.md declares source commit {declared}, pins.json has {pinned}")
    linked = sorted(set(GOPPI_COMMIT_LINK.findall(text)) - {pinned})
    if linked:
        problems.append(f"SOURCE.md links other source commits {linked}, pins.json has {pinned}")
    return problems


def test_every_pinned_fixture_source_names_the_pinned_commit() -> None:
    fixtures = _pinned_source_fixtures()
    assert {path.relative_to(REPO_ROOT).as_posix() for path in fixtures} == PINNED_SOURCE_FIXTURES
    for fixture in fixtures:
        assert source_commit_problems(fixture) == [], fixture


def _pin_other_commit(fixture: Path) -> tuple[str, ...]:
    pins_path = fixture / "pins.json"
    pins = json.loads(pins_path.read_bytes())
    pins["source_commit"] = "0" * 40
    pins_path.write_text(json.dumps(pins), encoding="utf-8")
    # The old commit is now both the declared commit and a linked commit other than the pin.
    return ("declares source commit", "links other source commits")


def _declare_other_commit(fixture: Path) -> tuple[str, ...]:
    source = fixture / "SOURCE.md"
    text = SOURCE_COMMIT_LINE.sub("Source commit: `" + "0" * 40 + "`", source.read_text("utf-8"))
    source.write_text(text, encoding="utf-8")
    return ("declares source commit",)


def _drop_declaration(fixture: Path) -> tuple[str, ...]:
    source = fixture / "SOURCE.md"
    source.write_text(SOURCE_COMMIT_LINE.sub("", source.read_text("utf-8")), encoding="utf-8")
    return ("declares source commit []",)


def _link_other_commit(fixture: Path) -> tuple[str, ...]:
    source = fixture / "SOURCE.md"
    link = "https://github.com/ntts9990/goppi/commit/" + "0" * 40
    source.write_text(source.read_text("utf-8") + f"\nEarlier: {link}\n", encoding="utf-8")
    return ("links other source commits",)


SOURCE_COMMIT_FAULTS = {
    "pin_other_commit": _pin_other_commit,
    "declare_other_commit": _declare_other_commit,
    "drop_declaration": _drop_declaration,
    "link_other_commit": _link_other_commit,
}


@pytest.mark.parametrize("fault", sorted(SOURCE_COMMIT_FAULTS))
def test_source_commit_check_fails_when_source_and_pins_disagree(
    tmp_path: Path, fault: str
) -> None:
    fixture = tmp_path / "goppi-c55-common"
    shutil.copytree(REPO_ROOT / "fixtures/conformance/goppi-c55-common", fixture)
    assert source_commit_problems(fixture) == []
    expected = SOURCE_COMMIT_FAULTS[fault](fixture)
    problems = source_commit_problems(fixture)
    assert len(problems) == len(expected), (fault, problems)
    assert all(text in problem for text, problem in zip(expected, problems, strict=True)), (
        fault,
        problems,
    )
