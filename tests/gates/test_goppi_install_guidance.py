"""Public Goppi install guidance points at the published npm release, not a source build."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
# The Goppi npm release paired with this eosa version. It carries `run export-paired`
# and `run verify-paired`. Update it together with the guidance when a new pair ships.
GOPPI_NPM_RELEASE = "0.0.6"
INSTALL_COMMAND = f"npm install -g @ntts9990/goppi@{GOPPI_NPM_RELEASE}"
# Pages that tell a user how to obtain Goppi for the trajectory handoff.
INSTALL_PAGES = (
    "README.md",
    "README.ko.md",
    "AGENT_USAGE.md",
    "docs/GUIDE.md",
    "docs/GUIDE.ko.md",
)
SCANNED_PAGES = (
    *INSTALL_PAGES,
    "CONTRIBUTING.md",
    "docs/plan/PRODUCT_IMPROVEMENT_MILESTONES.ko.md",
)
# Wording written before Goppi 0.0.2 reached npm: the handoff needs a local source
# build, or public npm offers only 0.0.1.
RETIRED_WORDING = re.compile(
    r"local (?:source[- ])?(?:Goppi )?build"
    r"|source[- ]build path"
    r"|lacks the commands"
    r"|does not supply it"
    r"|npm `?0\.0\.1`?(?:에는|의| lacks| does not supply)"
    r"|명령이 없습니다"
    r"|소스 빌드",
    re.IGNORECASE,
)


@pytest.mark.parametrize("page", INSTALL_PAGES)
def test_install_pages_name_the_published_npm_release(page: str) -> None:
    text = (REPO_ROOT / page).read_text(encoding="utf-8")
    assert INSTALL_COMMAND in text


@pytest.mark.parametrize("page", SCANNED_PAGES)
def test_guidance_does_not_require_a_goppi_source_build(page: str) -> None:
    lines = (REPO_ROOT / page).read_text(encoding="utf-8").splitlines()
    stale = [
        f"{page}:{number}: {line.strip()}"
        for number, line in enumerate(lines, start=1)
        if RETIRED_WORDING.search(line)
    ]
    assert stale == []


@pytest.mark.parametrize(
    "line",
    [
        "The Goppi handoff currently requires a compatible local source build;",
        "the public Goppi npm `0.0.1` lacks the commands.",
        "Public Goppi npm `0.0.1` does not supply it.",
        "The current handoff is a local source-build path.",
        "With that compatible local Goppi build and an eligible run,",
        "공개 npm `0.0.1`에는 필요한 명령이 없습니다",
    ],
)
def test_retired_wording_pattern_catches_the_reported_sentences(line: str) -> None:
    assert RETIRED_WORDING.search(line)
