"""Internal work-stage codes stay out of every tracked path, text file and archive member."""

from __future__ import annotations

import io
import re
import subprocess
import tarfile
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
# Two retired internal stage codes, matched with any non-alphanumeric neighbour so that
# `code_x`, `code-x`, `goppi.code` and Korean-suffixed prose count, while hex digests do
# not. The classes keep this file from matching itself.
STAGE_CODE = re.compile(
    r"(?<![0-9A-Za-z])[Cc]5{2}(?![0-9A-Za-z])"
    r"|(?<![0-9A-Za-z])[Pp]7(?![0-9A-Za-z])"
    r"|goppi[.:][Pp]7"
)
# Frozen evaluation input pinned by digest in scripts/evaluate_agent_surface_v2.py. It keeps
# the names it was evaluated with; see fixtures/agent-surface/README.md.
FROZEN_RECORDS = frozenset({"fixtures/agent-surface/tool-catalog-twenty-two.v2.json"})
# JSON, Python and JavaScript spell a character as \\uXXXX; decode before matching.
UNICODE_ESCAPE = re.compile(r"\\u([0-9A-Fa-f]{4})")
ARCHIVE_SUFFIXES = (".tar.gz", ".tgz", ".tar")
# Tracked files (or archive members, as "archive!member") that cannot be read as UTF-8 text.
# A new entry fails the gate until someone decides how to scan it.
UNSCANNED = frozenset[str]()


def _tracked_files() -> list[str]:
    listing = subprocess.run(
        ["git", "ls-files", "-z"], cwd=REPO_ROOT, capture_output=True, check=True
    ).stdout
    return sorted(name for name in listing.decode("utf-8").split("\0") if name)


def _names_stage_code(line: str) -> bool:
    decoded = UNICODE_ESCAPE.sub(lambda match: chr(int(match.group(1), 16)), line)
    return STAGE_CODE.search(line) is not None or STAGE_CODE.search(decoded) is not None


def _scan_text(label: str, text: str, hits: list[str]) -> None:
    for number, line in enumerate(text.splitlines(), 1):
        if _names_stage_code(line):
            hits.append(f"{label}:{number}")


def _scan_archive(name: str, path: Path, hits: list[str], unscanned: list[str]) -> None:
    try:
        with tarfile.open(path) as archive:
            for member in archive.getmembers():
                label = f"{name}!{member.name}"
                if STAGE_CODE.search(member.name):
                    hits.append(f"{label}: path")
                if member.issym() or member.islnk():
                    if STAGE_CODE.search(member.linkname):
                        hits.append(f"{label}: link target")
                stream = archive.extractfile(member) if member.isfile() else None
                if stream is None:
                    continue
                try:
                    _scan_text(label, stream.read().decode("utf-8"), hits)
                except UnicodeDecodeError:
                    unscanned.append(label)
    except tarfile.TarError:
        unscanned.append(name)


def stage_code_scan(root: Path, names: list[str]) -> tuple[list[str], list[str]]:
    """Return stage-code hits and the files or archive members that could not be read."""
    hits: list[str] = []
    unscanned: list[str] = []
    for name in names:
        if name in FROZEN_RECORDS:
            continue
        if STAGE_CODE.search(name):
            hits.append(f"{name}: path")
        path = root / name
        if not path.is_file():
            continue
        if name.endswith(ARCHIVE_SUFFIXES):
            _scan_archive(name, path, hits, unscanned)
            continue
        try:
            _scan_text(name, path.read_text(encoding="utf-8"), hits)
        except UnicodeDecodeError:
            unscanned.append(name)
    return hits, unscanned


def stage_code_hits(root: Path, names: list[str]) -> list[str]:
    return stage_code_scan(root, names)[0]


def test_no_tracked_file_names_an_internal_stage_code() -> None:
    if not (REPO_ROOT / ".git").exists():
        pytest.skip("requires a git checkout")
    tracked = _tracked_files()
    assert FROZEN_RECORDS <= set(tracked)
    hits, unscanned = stage_code_scan(REPO_ROOT, tracked)
    assert hits == []
    assert sorted(unscanned) == sorted(UNSCANNED)


@pytest.mark.parametrize(
    "line",
    [
        "Goppi " + "C" + "55 exchange",
        "c" + "55_selected.py",
        "goppi-" + "c" + "55-common",
        "Goppi " + "C" + "55를 읽어요",
        "goppi." + "p" + "7_regrade_consumer_handoff.v1",
        "goppi:" + "p" + "7-offline-regrade-trace:v1",
        "goppi_" + "p" + "7_handoff.py",
        "the " + "P" + "7 study",
    ],
)
def test_stage_code_pattern_catches_prose_paths_and_identifiers(
    tmp_path: Path, line: str
) -> None:
    (tmp_path / "doc.md").write_text(f"before\n{line}\n", encoding="utf-8")
    assert stage_code_hits(tmp_path, ["doc.md"]) == ["doc.md:2"]


@pytest.mark.parametrize(
    "line",
    [
        "sha256:3f1761f142e3609d8fa89bda1ecec473f0c558f0200c472da83280a4ce477b1e",
        "ebc55a14a21cb14062aa4162f906cd962b28e2e9ea38f9b4391244cd8de4ae0b",
        "OPERATOR_ANSWER_RESULT_ITEM_MISMATCH",
        "HTTP/1.1 and SHA256 and P70",
    ],
)
def test_stage_code_pattern_ignores_digests_and_other_tokens(tmp_path: Path, line: str) -> None:
    (tmp_path / "doc.md").write_text(line, encoding="utf-8")
    assert stage_code_hits(tmp_path, ["doc.md"]) == []


def test_frozen_record_is_the_only_exception(tmp_path: Path) -> None:
    (frozen,) = FROZEN_RECORDS
    target = tmp_path / frozen
    target.parent.mkdir(parents=True)
    target.write_text("goppi-" + "c" + "55|x", encoding="utf-8")
    (tmp_path / "other.json").write_text("goppi-" + "c" + "55|x", encoding="utf-8")
    assert stage_code_hits(tmp_path, [frozen, "other.json"]) == ["other.json:1"]


def _write_archive(
    path: Path, members: dict[str, bytes], links: dict[str, tuple[bytes, str]] | None = None
) -> None:
    with tarfile.open(path, "w:gz") as archive:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
        for name, (kind, target) in (links or {}).items():
            info = tarfile.TarInfo(name)
            info.type = kind
            info.linkname = target
            archive.addfile(info)


def test_archive_member_names_and_text_are_scanned(tmp_path: Path) -> None:
    _write_archive(
        tmp_path / "bundle.tar.gz",
        {
            "clean.json": b"{}",
            "goppi-" + "c" + "55/x.json": b"{}",
            "notes.md": ("ok\ngoppi." + "p" + "7_x\n").encode(),
        },
    )
    hits, unscanned = stage_code_scan(tmp_path, ["bundle.tar.gz"])
    assert hits == ["bundle.tar.gz!goppi-" + "c" + "55/x.json: path", "bundle.tar.gz!notes.md:2"]
    assert unscanned == []


def test_unreadable_files_and_members_are_reported_not_skipped(tmp_path: Path) -> None:
    (tmp_path / "blob.bin").write_bytes(b"\xff\xfe" + ("C" + "55").encode())
    _write_archive(tmp_path / "bundle.tgz", {"image.bin": b"\xff\xfe"})
    (tmp_path / "broken.tar.gz").write_bytes(b"not an archive")
    names = ["blob.bin", "bundle.tgz", "broken.tar.gz"]
    hits, unscanned = stage_code_scan(tmp_path, names)
    assert hits == []
    assert unscanned == ["blob.bin", "bundle.tgz!image.bin", "broken.tar.gz"]


@pytest.mark.parametrize("kind", [tarfile.SYMTYPE, tarfile.LNKTYPE])
def test_archive_link_targets_are_scanned(tmp_path: Path, kind: bytes) -> None:
    _write_archive(
        tmp_path / "bundle.tar.gz",
        {"clean.json": b"{}"},
        {"alias": (kind, "goppi-" + "c" + "55/x.json"), "ok": (kind, "clean.json")},
    )
    hits, unscanned = stage_code_scan(tmp_path, ["bundle.tar.gz"])
    assert hits == ["bundle.tar.gz!alias: link target"]
    assert unscanned == []


@pytest.mark.parametrize(
    "line",
    [
        '{"profile": "goppi-\\u0063" + "55|x"}'.replace('" + "', ""),
        '{"id": "goppi\\u002e" + "p" + "7_x"}'.replace('" + "', ""),
        '{"label": "\\u0043' + '\\u0035\\u0035"}',
    ],
)
def test_unicode_escaped_stage_codes_are_caught(tmp_path: Path, line: str) -> None:
    (tmp_path / "doc.json").write_text(line, encoding="utf-8")
    assert stage_code_hits(tmp_path, ["doc.json"]) == ["doc.json:1"]
