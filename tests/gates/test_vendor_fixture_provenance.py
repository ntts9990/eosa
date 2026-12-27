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
PINNED_COMMIT_KEYS = ("source_commit", "goppi_commit")
PINNED_SOURCE_FIXTURES = frozenset(
    {
        "fixtures/conformance/goppi-exchange-contract",
        "fixtures/conformance/goppi-external-paired",
        "fixtures/conformance/goppi-operator-answer-exchange",
        "fixtures/conformance/goppi-execution-v2-candidate-005",
        "fixtures/conformance/goppi-trajectory",
        "fixtures/conformance/goppi-trajectory-neutral",
        "fixtures/conformance/ume4",
        "tests/fixtures/goppi-trajectory-pi15",
    }
) | {
    # Each Goppi release adds one candidate fixture. It joins these checks without an edit here.
    path.relative_to(REPO_ROOT).as_posix()
    for path in (REPO_ROOT / "fixtures/conformance").glob("goppi-execution-v2-candidate-*")
}
# Pinned fixtures that record no single producer source commit under source_commit. ume4
# names its producer commit as goppi_commit; execution.v2 pins a handoff and a tarball.
PINS_WITHOUT_SOURCE_COMMIT = frozenset(
    {"fixtures/conformance/goppi-execution-v2", "fixtures/conformance/ume4"}
)
# Commits a SOURCE.md may name besides its pin, each for a stated non-source role.
OTHER_NAMED_COMMITS = {
    # This repository's commit whose evidence_result.v1 schema Goppi exports.
    "goppi-operator-answer-exchange": frozenset({"36f6ace6d9cf2c2a278feb0cf56b26fb42c90b6a"}),
    "goppi-trajectory": frozenset[str](),
    "goppi-trajectory-neutral": frozenset[str](),
    # The local consumer commit used for the recorded acceptance run.
    "goppi-trajectory-pi15": frozenset({"5323d21"}),
    # The consumer base commit used for the negative probes (pins.json underwrite_base_commit).
    "ume4": frozenset({"1fb05456f4fd77c2d72744e128a03979f9b12b73"}),
}
SOURCE_COMMIT_LINE = re.compile(r"^Source commit: `([0-9a-f]{40})`$", re.MULTILINE)
GOPPI_COMMIT_LINK = re.compile(
    r"github\.com/ntts9990/goppi/(?:commit|tree|blob)/([0-9a-f]{7,40})", re.IGNORECASE
)
# ASCII letter/digit neighbours, not word boundaries: a sha followed by Korean text or "_" is
# still named, a hex run inside an English word ("feedback") is not, and a 64-digit sha256
# digest never contains a 7-40 digit token.
COMMIT_TOKEN = re.compile(r"(?<![0-9A-Za-z])[0-9a-f]{7,40}(?![0-9A-Za-z])", re.IGNORECASE)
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


def _pins_documents() -> dict[str, dict[str, object]]:
    return {
        path.parent.relative_to(REPO_ROOT).as_posix(): json.loads(path.read_bytes())
        for root in PINNED_FIXTURE_ROOTS
        for path in root.rglob("pins.json")
    }


def _pinned_source_fixtures() -> list[Path]:
    """Every fixture directory whose pins.json names the producer commit it was copied from."""
    return sorted(
        REPO_ROOT / name
        for name, pins in _pins_documents().items()
        if any(key in pins for key in PINNED_COMMIT_KEYS)
    )


def _is_prefix_of_any(token: str, commits: frozenset[str]) -> bool:
    return any(commit.startswith(token) for commit in commits)


def source_commit_problems(fixture: Path) -> list[str]:
    """SOURCE.md must declare the pinned commit, and name or link no other unexplained commit."""
    pins = json.loads((fixture / "pins.json").read_bytes())
    pinned = next(pins[key] for key in PINNED_COMMIT_KEYS if key in pins).lower()
    source = fixture / "SOURCE.md"
    if not source.is_file():
        return ["SOURCE.md is missing"]
    text = source.read_text(encoding="utf-8")
    problems: list[str] = []
    declared = SOURCE_COMMIT_LINE.findall(text)
    if declared != [pinned]:
        problems.append(f"SOURCE.md declares source commit {declared}, pins.json has {pinned}")
    linked = sorted(
        {link for link in GOPPI_COMMIT_LINK.findall(text) if not pinned.startswith(link.lower())}
    )
    if linked:
        problems.append(f"SOURCE.md links other source commits {linked}, pins.json has {pinned}")
    allowed = frozenset({pinned}) | OTHER_NAMED_COMMITS.get(fixture.name, frozenset())
    named = sorted(
        {
            token
            for token in COMMIT_TOKEN.findall(text)
            if not _is_prefix_of_any(token.lower(), allowed)
        }
    )
    if named:
        problems.append(f"SOURCE.md names other commits {named}, pins.json has {pinned}")
    return problems


def test_every_pinned_fixture_source_names_the_pinned_commit() -> None:
    fixtures = _pinned_source_fixtures()
    assert {path.relative_to(REPO_ROOT).as_posix() for path in fixtures} == PINNED_SOURCE_FIXTURES
    for fixture in fixtures:
        assert source_commit_problems(fixture) == [], fixture


def test_pins_without_source_commit_are_the_known_exceptions() -> None:
    """A new pinned fixture cannot leave the source-commit check by naming its key differently."""
    pins = _pins_documents()
    assert {name for name, document in pins.items() if "source_commit" not in document} == (
        PINS_WITHOUT_SOURCE_COMMIT
    )


def _pin_other_commit(fixture: Path) -> tuple[str, ...]:
    pins_path = fixture / "pins.json"
    pins = json.loads(pins_path.read_bytes())
    key = next(key for key in PINNED_COMMIT_KEYS if key in pins)
    pins[key] = "0" * 40
    pins_path.write_text(json.dumps(pins), encoding="utf-8")
    # The old commit is now the declared commit, a named commit and, where SOURCE.md links
    # the producer commit, a linked commit.
    if GOPPI_COMMIT_LINK.search((fixture / "SOURCE.md").read_text("utf-8")):
        return ("declares source commit", "links other source commits", "names other commits")
    return ("declares source commit", "names other commits")


def _declare_other_commit(fixture: Path) -> tuple[str, ...]:
    source = fixture / "SOURCE.md"
    text = SOURCE_COMMIT_LINE.sub("Source commit: `" + "0" * 40 + "`", source.read_text("utf-8"))
    source.write_text(text, encoding="utf-8")
    return ("declares source commit", "names other commits")


def _drop_declaration(fixture: Path) -> tuple[str, ...]:
    source = fixture / "SOURCE.md"
    source.write_text(SOURCE_COMMIT_LINE.sub("", source.read_text("utf-8")), encoding="utf-8")
    return ("declares source commit []",)


PREVIOUS_PIN = "df9fb6b8e84059f855ba59e1684a717dc1edaf73"


def _append(fixture: Path, text: str) -> None:
    source = fixture / "SOURCE.md"
    source.write_text(source.read_text("utf-8") + f"\n{text}\n", encoding="utf-8")


def _link_other_commit(fixture: Path) -> tuple[str, ...]:
    _append(fixture, f"Earlier: https://github.com/ntts9990/goppi/commit/{PREVIOUS_PIN}")
    return ("links other source commits", "names other commits")


def _link_tree(fixture: Path) -> tuple[str, ...]:
    _append(fixture, f"Earlier: https://github.com/ntts9990/goppi/tree/{PREVIOUS_PIN}")
    return ("links other source commits", "names other commits")


def _link_blob(fixture: Path) -> tuple[str, ...]:
    _append(fixture, f"Earlier: https://github.com/ntts9990/goppi/blob/{PREVIOUS_PIN}/README.md")
    return ("links other source commits", "names other commits")


def _uppercase(fixture: Path) -> tuple[str, ...]:
    _append(fixture, f"Earlier: https://github.com/ntts9990/Goppi/commit/{PREVIOUS_PIN.upper()}")
    return ("links other source commits", "names other commits")


def _prose_sha(fixture: Path) -> tuple[str, ...]:
    _append(fixture, f"The members were first copied from Goppi commit `{PREVIOUS_PIN}`.")
    return ("names other commits",)


def _short_sha(fixture: Path) -> tuple[str, ...]:
    _append(fixture, f"The members were first copied from Goppi commit `{PREVIOUS_PIN[:12]}`.")
    return ("names other commits",)


def _prose_sha_korean(fixture: Path) -> tuple[str, ...]:
    _append(fixture, f"Goppi 커밋 {PREVIOUS_PIN}에서 복사했어요.")
    return ("names other commits",)


def _prose_sha_underscore(fixture: Path) -> tuple[str, ...]:
    _append(fixture, f"Copied at commit_{PREVIOUS_PIN}.")
    return ("names other commits",)


SOURCE_COMMIT_FAULTS = {
    "pin_other_commit": _pin_other_commit,
    "declare_other_commit": _declare_other_commit,
    "drop_declaration": _drop_declaration,
    "link_other_commit": _link_other_commit,
    "link_tree": _link_tree,
    "link_blob": _link_blob,
    "uppercase": _uppercase,
    "prose_sha": _prose_sha,
    "short_sha": _short_sha,
    "prose_sha_korean": _prose_sha_korean,
    "prose_sha_underscore": _prose_sha_underscore,
}


@pytest.mark.parametrize("pinned", sorted(PINNED_SOURCE_FIXTURES))
@pytest.mark.parametrize("fault", sorted(SOURCE_COMMIT_FAULTS))
def test_source_commit_check_fails_when_source_and_pins_disagree(
    tmp_path: Path, fault: str, pinned: str
) -> None:
    fixture = tmp_path / Path(pinned).name
    shutil.copytree(REPO_ROOT / pinned, fixture)
    assert source_commit_problems(fixture) == []
    expected = SOURCE_COMMIT_FAULTS[fault](fixture)
    problems = source_commit_problems(fixture)
    assert len(problems) == len(expected), (fault, problems)
    assert all(text in problem for text, problem in zip(expected, problems, strict=True)), (
        fault,
        problems,
    )


@pytest.mark.parametrize(
    "line",
    [
        "Reviewer feedback was applied.",
        "Deadbeefs are not commits.",
        "sha256:3f1761f142e3609d8fa89bda1ecec473f0c558f0200c472da83280a4ce477b1e",
    ],
)
def test_commit_token_ignores_words_and_digests(tmp_path: Path, line: str) -> None:
    fixture = tmp_path / "goppi-operator-answer-exchange"
    shutil.copytree(REPO_ROOT / "fixtures/conformance/goppi-operator-answer-exchange", fixture)
    _append(fixture, line)
    assert source_commit_problems(fixture) == []
