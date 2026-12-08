"""The final release under the former name builds as a loud, dependency-free notice."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from scripts import check_underwrite_notice as notice

ROOT = Path(__file__).parents[2]


@pytest.fixture(scope="module")
def notice_dist(tmp_path_factory: pytest.TempPathFactory) -> Path:
    dist = tmp_path_factory.mktemp("notice-dist")
    subprocess.run(
        [
            "uv",
            "build",
            "--no-sources",
            "--project",
            str(notice.PROJECT),
            "--out-dir",
            str(dist),
        ],
        check=True,
        capture_output=True,
    )
    return dist


def test_built_notice_is_dependency_free_and_fails_with_directions(notice_dist: Path) -> None:
    assert notice.main(["--dist", str(notice_dist)]) == 0


def test_unexpected_archive_is_refused(notice_dist: Path, tmp_path: Path) -> None:
    for path in notice_dist.iterdir():
        (tmp_path / path.name).write_bytes(path.read_bytes())
    (tmp_path / "mapae-0.0.2-py3-none-any.whl").write_bytes(b"")
    with pytest.raises(notice.NoticeCheckError, match="unexpected notice archives"):
        notice.check_distributions(tmp_path)


def test_notice_is_outside_the_release_workspace() -> None:
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert "legacy/underwrite-notice" not in pyproject
