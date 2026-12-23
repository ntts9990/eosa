"""Both console entry points answer --help and --version without starting work."""

from __future__ import annotations

import io
import re
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import BinaryIO

import pytest
from _repo_paths import repo_root

from eosa.agent_surface import server

ROOT = repo_root(Path(__file__).resolve())
PROJECT_VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"][
    "version"
]
USAGE_EXIT = 2


def _stdio(raw: BinaryIO) -> io.TextIOWrapper:
    return io.TextIOWrapper(raw, encoding="utf-8")


def _cli(*arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "eosa.cli.main", *arguments],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


def _unreadable_stdin(monkeypatch: pytest.MonkeyPatch) -> None:
    class Unreadable(io.BytesIO):
        def readline(self, size: int | None = -1) -> bytes:
            raise AssertionError("stdin must not be read")

    monkeypatch.setattr(sys, "stdin", _stdio(Unreadable()))


def test_cli_version_prints_the_package_version() -> None:
    # The development environment is editable, so no installation record names the code.
    result = _cli("--version")
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        f"eosa {PROJECT_VERSION} (code unknown)\n",
        "",
    )


@pytest.mark.parametrize("guide", ["docs/GUIDE.md", "docs/GUIDE.ko.md"])
def test_guides_show_both_forms_of_the_version_line(guide: str) -> None:
    text = (ROOT / guide).read_text(encoding="utf-8")
    shown = re.findall(r"^eosa \d+\.\d+\.\d+ \(.*$", text, flags=re.MULTILINE)
    assert [re.sub(r"\d+\.\d+\.\d+", "V", line) for line in shown] == [
        "eosa V (code 3f9a1c2b7d04)",
        "eosa V (code unknown)",
    ]


def test_cli_help_uses_user_terms_for_goppi_inputs() -> None:
    result = _cli("--help")
    assert result.returncode == 0
    assert "show the version and the number of the installed code" in result.stdout
    assert re.search(r"\b[Cc]5{2}\b", result.stdout) is None
    assert "Goppi exchange" in result.stdout


@pytest.mark.parametrize("flag", ["--help", "-h"])
def test_mcp_help_exits_without_serving(
    flag: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _unreadable_stdin(monkeypatch)
    assert server.main([flag]) == 0
    captured = capsys.readouterr()
    assert captured.out == server.USAGE
    assert captured.out.startswith("usage: eosa-mcp ")
    assert captured.err == ""


def test_mcp_version_exits_without_serving(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _unreadable_stdin(monkeypatch)
    assert server.main(["--version"]) == 0
    assert capsys.readouterr() == (f"eosa-mcp {PROJECT_VERSION}\n", "")


@pytest.mark.parametrize("arguments", [["--verbose"], ["--help", "--version"], ["serve"]])
def test_mcp_unknown_arguments_are_usage_errors(
    arguments: list[str], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _unreadable_stdin(monkeypatch)
    assert server.main(arguments) == USAGE_EXIT
    assert capsys.readouterr() == ("", server.USAGE)


def test_mcp_without_arguments_still_serves_stdio(monkeypatch: pytest.MonkeyPatch) -> None:
    written = io.BytesIO()
    monkeypatch.setattr(
        sys, "stdin", _stdio(io.BytesIO(b'{"jsonrpc":"2.0","id":1,"method":"ping"}\n'))
    )
    monkeypatch.setattr(sys, "stdout", _stdio(written))
    assert server.main([]) == 0
    assert written.getvalue() == b'{"id":1,"jsonrpc":"2.0","result":{}}\n'
