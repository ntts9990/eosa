"""Only a statistics calculation loads SciPy, and a long load is not silent in a terminal.

The first load after an installation can take many seconds. A command that does not
calculate with SciPy must not have this wait.
"""

from __future__ import annotations

import io
import json
import shlex
import subprocess
import sys
import time
from pathlib import Path

import pytest
from _repo_paths import repo_root

from eosa.instrument.service import rare_violation

ROOT = repo_root(Path(__file__).resolve())
EXCHANGE = ROOT / "fixtures/conformance/goppi-trajectory/exchange"
BLOCKED = 86
# An attempt to load SciPy or NumPy stops the process, so no handler can hide it.
RUN_WITHOUT_SCIPY = f"""
import os, sys

class Blocked:
    def find_spec(self, name, path=None, target=None):
        if name.partition(".")[0] in {{"scipy", "numpy"}}:
            os.write(2, f"loaded {{name}}".encode())
            os._exit({BLOCKED})

sys.meta_path.insert(0, Blocked())
from {{module}} import main
raise SystemExit(main(sys.argv[1:]))
"""


def _run(module: str, *arguments: str, stdin: str = "") -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-c", RUN_WITHOUT_SCIPY.replace("{module}", module), *arguments],
        cwd=ROOT,
        input=stdin,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.fixture
def goppi(tmp_path: Path) -> Path:
    """An executable that answers `run verify-paired --input DIR --json`."""
    script = tmp_path / "goppi.py"
    script.write_text(
        "import json, sys\n"
        "from pathlib import Path\n"
        f"sys.path.insert(0, {str(ROOT / 'tests')!r})\n"
        "from drivers.goppi_trajectory_verifier_stub import verifier_response\n"
        "print(json.dumps(verifier_response(Path(sys.argv[sys.argv.index('--input') + 1]))))\n",
        encoding="utf-8",
    )
    executable = tmp_path / "goppi"
    executable.write_text(
        f'#!/bin/sh\nexec {shlex.quote(sys.executable)} {shlex.quote(str(script))} "$@"\n',
        encoding="utf-8",
    )
    executable.chmod(0o755)
    return executable


def test_the_readme_trajectory_check_does_not_load_scipy(goppi: Path) -> None:
    result = _run(
        "eosa.cli.main",
        *("audit-trajectory", "--exchange", str(EXCHANGE)),
        *("--goppi-executable", str(goppi), "--json"),
    )
    assert (result.returncode, result.stderr) == (0, "")
    assert json.loads(result.stdout)["schema"] == "goppi_trajectory_review.v3"


@pytest.mark.parametrize(
    "arguments",
    [
        ("--version",),
        ("--help",),
        ("capabilities", "--json"),
        ("statistics-rare", "--help"),
        ("audit-deepeval", "fixtures/examples/deepeval-auto-4.3.1/ordinary.json", "--json"),
    ],
)
def test_a_command_without_a_statistics_calculation_does_not_load_scipy(
    arguments: tuple[str, ...],
) -> None:
    result = _run("eosa.cli.main", *arguments)
    assert (result.returncode, result.stderr) == (0, "")
    assert result.stdout


def test_the_mcp_server_starts_without_scipy() -> None:
    result = _run(
        "eosa.agent_surface.server", stdin='{"jsonrpc":"2.0","id":1,"method":"ping"}\n'
    )
    assert (result.returncode, result.stderr) == (0, "")
    assert json.loads(result.stdout)["result"] == {}


def test_the_block_stops_a_statistics_calculation() -> None:
    """Without this, a block that does nothing would let the tests above pass."""
    script = RUN_WITHOUT_SCIPY.partition("from {module}")[0] + (
        "from eosa.instrument.service.rare_violation import exact_interval\n"
        "exact_interval(1, 2, 0.95)\n"
    )
    result = subprocess.run([sys.executable, "-c", script], capture_output=True, check=False)
    assert result.returncode == BLOCKED


class _Terminal(io.StringIO):
    def isatty(self) -> bool:
        return True


def _load(monkeypatch: pytest.MonkeyPatch, stream: io.StringIO | None, notice_after: float) -> None:
    monkeypatch.setattr(sys, "stderr", stream)
    monkeypatch.setattr(rare_violation, "NOTICE_AFTER_SECONDS", notice_after)
    with rare_violation.long_load_notice():
        time.sleep(0.2)


def test_a_long_load_tells_the_person_at_the_terminal_what_it_waits_for(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stream = _Terminal()
    _load(monkeypatch, stream, 0.01)
    assert stream.getvalue() == rare_violation.LOAD_NOTICE + "\n"
    assert "SciPy" in rare_violation.LOAD_NOTICE


def test_a_short_load_prints_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    stream = _Terminal()
    _load(monkeypatch, stream, 60)
    assert stream.getvalue() == ""


def test_a_program_that_reads_standard_error_gets_no_notice(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The error contract allows only one JSON object there."""
    stream = io.StringIO()
    _load(monkeypatch, stream, 0.01)
    assert stream.getvalue() == ""
    _load(monkeypatch, None, 0.01)
