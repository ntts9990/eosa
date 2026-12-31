"""The commands in CONTRIBUTING.md that make a candidate fixture, run with a stand-in Goppi.

The stand-in refuses what Goppi refuses: format v2 for the run of `goppi try`, and a plan of the
self-improvement gate without its flag. It does not show that a real Goppi still has these rules.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
COMMIT = "a" * 40
GOPPI = """#!{python}
import pathlib, sys
args = sys.argv[1:]
def value(flag): return args[args.index(flag) + 1]
def need(condition):
    if not condition or args[0] == "{broken}": sys.exit(3)
plan = "synthetic-local-better-proposal-v1-native-plan"
gate = "--for-self-improvement-gate" in args
if args[0] == "try":
    need(True)
    pathlib.Path("goppi-try").mkdir()
elif args[:3] == ["config", "plan", "seal"]:
    need(gate and value("--spec").endswith("/better/native-plan-authoring.json"))
    pathlib.Path(plan).touch()
elif args[0] == "cycle":
    need(gate and pathlib.Path(value("--plan")).exists())
    pathlib.Path("run-" + value("--run")).touch()
elif args[:2] == ["run", "export-paired"]:
    need(value("--exchange-format") == "v2" and pathlib.Path("run-" + value("--run")).exists())
    for name in ("paired/schema.json", "trajectory/schema.json"):
        path = pathlib.Path(value("--output"), name)
        path.parent.mkdir(parents=True)
        path.write_text('{{"a":1}}\\n')
    pathlib.Path(value("--assignment-salt-output")).mkdir()
else:
    sys.exit(64)
"""
NPM = """#!{python}
import pathlib, shutil, sys
target = pathlib.Path(sys.argv[sys.argv.index("--prefix") + 1], "node_modules/.bin")
target.mkdir(parents=True)
shutil.copy({goppi!r}, target / "goppi")
"""


def _steps() -> str:
    text = (ROOT / "CONTRIBUTING.md").read_text()
    blocks = [
        block
        for block in re.findall(r"^```sh\n(.*?)^```$", text, re.DOTALL | re.MULTILINE)
        if "export-paired" in block
    ]
    assert len(blocks) == 1, "one block must make the candidate fixture"
    return blocks[0]


def _run(tmp_path: Path, broken: str = "") -> tuple[subprocess.CompletedProcess[str], Path]:
    """Run the documented block in an empty directory that has a fixture of the same version."""
    shell = shutil.which("bash")
    assert shell is not None
    tools, checkout = tmp_path / "tools", tmp_path / "checkout"
    tools.mkdir()
    checkout.mkdir()
    goppi = tmp_path / "goppi"
    goppi.write_text(GOPPI.format(python=sys.executable, broken=broken))
    goppi.chmod(0o755)
    npm = tools / "npm"
    npm.write_text(NPM.format(python=sys.executable, goppi=str(goppi)))
    npm.chmod(0o755)
    tarball = tmp_path / "goppi.tgz"
    tarball.write_bytes(b"tarball")
    steps = _steps()
    for name, value in (("COMMIT", COMMIT), ("TARBALL", str(tarball))):
        steps, count = re.subn(rf"^{name}=.*$", f"{name}={value}", steps, flags=re.MULTILINE)
        assert count == 1
    match = re.search(r'^FIXTURE="\$PWD/(.+)"$', steps, re.MULTILINE)
    assert match is not None
    fixture = checkout / match[1]
    fixture.mkdir(parents=True)
    (fixture / "SOURCE.md").write_text("old")
    environment = {**os.environ, "PATH": f"{tools}:{os.environ['PATH']}", "TMPDIR": str(tmp_path)}
    result = subprocess.run(  # noqa: S603
        [shell, "-c", steps], cwd=checkout, env=environment, capture_output=True, text=True,
        check=False, timeout=60,
    )
    return result, fixture


def test_documented_steps_make_the_candidate_fixture(tmp_path: Path) -> None:
    result, fixture = _run(tmp_path)
    assert result.returncode == 0, result.stderr
    assert result.stdout.endswith("fixture ready\n")
    pins = json.loads((fixture / "pins.json").read_bytes())
    refused = "paired-exchange-v2-rejections/refused-v2-schema-corrupt/paired/schema.json"
    assert set(pins["members"]) == {
        "paired-exchange-v2/paired/schema.json",
        "paired-exchange-v2/trajectory/schema.json",
        refused,
    }
    assert (fixture / refused).read_text() == '["a":1}\n'
    assert pins["source_commit"] == COMMIT
    patch = int(pins["producer"]["goppi_version"].split(".")[2])
    assert fixture.name == f"goppi-execution-v2-candidate-{patch:03d}"
    assert not (fixture / "SOURCE.md").exists()


@pytest.mark.parametrize("command", ["try", "config", "cycle", "run"])
def test_documented_steps_stop_at_a_refused_command(tmp_path: Path, command: str) -> None:
    result, fixture = _run(tmp_path, broken=command)
    assert result.returncode != 0
    assert "fixture ready" not in result.stdout
    assert [path.name for path in fixture.iterdir()] == ["SOURCE.md"]
