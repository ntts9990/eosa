"""Internal work-stage codes stay out of every tracked path and text file."""

from __future__ import annotations

import re
import subprocess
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


def _tracked_files() -> list[str]:
    listing = subprocess.run(
        ["git", "ls-files", "-z"], cwd=REPO_ROOT, capture_output=True, check=True
    ).stdout
    return sorted(name for name in listing.decode("utf-8").split("\0") if name)


def stage_code_hits(root: Path, names: list[str]) -> list[str]:
    hits: list[str] = []
    for name in names:
        if name in FROZEN_RECORDS:
            continue
        if STAGE_CODE.search(name):
            hits.append(f"{name}: path")
        path = root / name
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for number, line in enumerate(text.splitlines(), 1):
            if STAGE_CODE.search(line):
                hits.append(f"{name}:{number}")
    return hits


def test_no_tracked_file_names_an_internal_stage_code() -> None:
    if not (REPO_ROOT / ".git").exists():
        pytest.skip("requires a git checkout")
    tracked = _tracked_files()
    assert FROZEN_RECORDS <= set(tracked)
    assert stage_code_hits(REPO_ROOT, tracked) == []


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
