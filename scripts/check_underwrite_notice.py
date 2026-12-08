"""Check the built final release under the former name before it is published.

The notice distribution must carry no dependencies or evaluation code, keep its
version above the last working release, and fail loudly with directions.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import tempfile
import tomllib
import zipfile
from email.parser import BytesParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT / "legacy/underwrite-notice"
LAST_WORKING_RELEASE = (0, 2, 0)
EXPECTED_EXIT = 2


class NoticeCheckError(Exception):
    """The built notice distribution is not safe to publish."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise NoticeCheckError(message)


def _version() -> str:
    project = tomllib.loads((PROJECT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    version = str(project["version"])
    parts = tuple(int(part) for part in version.split("."))
    _require(parts > LAST_WORKING_RELEASE, "notice version must exceed the last working release")
    return version


def check_distributions(dist: Path) -> Path:
    """Validate archive names, metadata and contents; return the wheel."""
    version = _version()
    wheel = dist / f"underwrite-{version}-py3-none-any.whl"
    sdist = dist / f"underwrite-{version}.tar.gz"
    names = {path.name for path in dist.iterdir() if path.name != ".gitignore"}
    _require(names == {wheel.name, sdist.name}, f"unexpected notice archives: {sorted(names)}")
    with zipfile.ZipFile(wheel) as archive:
        members = archive.namelist()
        metadata_name = next(name for name in members if name.endswith(".dist-info/METADATA"))
        metadata = BytesParser().parsebytes(archive.read(metadata_name))
    _require(metadata["Name"] == "underwrite", "notice must keep the former distribution name")
    _require(metadata["Version"] == version, "notice metadata version differs from source")
    _require(not metadata.get_all("Requires-Dist"), "notice must not depend on another package")
    modules = {name.split("/", 1)[0] for name in members if name.endswith(".py")}
    _require(modules == {"underwrite", "underwrite_renamed"}, "notice carries unexpected code")
    return wheel


def smoke_wheel(wheel: Path) -> None:
    """Install the wheel in a fresh environment and observe both failure paths."""
    with tempfile.TemporaryDirectory(prefix="mapae-notice-smoke-") as directory:
        venv = Path(directory) / "venv"
        subprocess.run(["uv", "venv", "-q", "--python", "3.12", str(venv)], check=True)
        python = venv / "bin/python"
        subprocess.run(
            ["uv", "pip", "install", "-q", "--offline", "--python", str(python), str(wheel)],
            check=True,
        )
        for command in ("underwrite", "underwrite-mcp"):
            result = subprocess.run(
                [str(venv / "bin" / command), "--help"],
                capture_output=True,
                text=True,
                check=False,
                stdin=subprocess.DEVNULL,
            )
            _require(result.returncode == EXPECTED_EXIT, f"{command} did not fail with exit 2")
            _require(result.stdout == "", f"{command} wrote to stdout")
            _require("renamed to mapae" in result.stderr, f"{command} omitted the directions")
        imported = subprocess.run(
            [str(python), "-I", "-c", "import underwrite"],
            capture_output=True,
            text=True,
            check=False,
        )
        _require(
            imported.returncode != 0
            and "ImportError" in imported.stderr
            and "renamed to mapae" in imported.stderr,
            "importing the former package did not explain the rename",
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dist", type=Path, required=True, help="Built notice archives")
    args = parser.parse_args(argv)
    try:
        smoke_wheel(check_distributions(args.dist))
    except NoticeCheckError as exc:
        print(f"underwrite notice check failed: {exc}", file=sys.stderr)
        return 1
    print("underwrite notice check passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
