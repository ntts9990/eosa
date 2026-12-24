"""Import the Goppi and eosa exchange contract by its pinned digest, or check the imported copy."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sys
from pathlib import Path, PurePosixPath
from typing import Any, cast

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "fixtures/conformance/goppi-exchange-contract"
CONTRACT = "exchange-contract/contract.json"
CONTRACT_SCHEMA = "goppi_eosa.exchange_contract.v1"
PINS_SCHEMA = "eosa.goppi_exchange_contract_pins.v1"
OWN_FILES = frozenset({"pins.json", "SOURCE.md"})
COMMIT = re.compile(r"[0-9a-f]{40}\Z")
DIGEST = re.compile(r"sha256:[0-9a-f]{64}\Z")
SOURCE_LINE = re.compile(r"^Source commit: `[0-9a-f]{40}`$", re.MULTILINE)


class ContractError(Exception):
    """The contract cannot be imported."""


def sha256(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _member(root: Path, name: str) -> Path:
    path = PurePosixPath(name)
    if path.is_absolute() or not path.parts or ".." in path.parts or str(path) != name:
        raise ContractError(f"{name}: not a relative contract path")
    return root / path


def contract_files(root: Path, contract_sha256: str) -> dict[str, bytes]:
    """Read the contract and each file it lists. Refuse any byte that the digest does not pin."""
    raw = _member(root, CONTRACT).read_bytes()
    if sha256(raw) != contract_sha256:
        raise ContractError(f"{CONTRACT}: {sha256(raw)}, not {contract_sha256}")
    contract = cast(dict[str, Any], json.loads(raw))
    if contract.get("schema") != CONTRACT_SCHEMA:
        raise ContractError(f"{CONTRACT}: unknown schema {contract.get('schema')}")
    files = {CONTRACT: raw}
    for name, claim in cast(dict[str, dict[str, object]], contract["files"]).items():
        path = _member(root, name)
        data = path.read_bytes() if path.is_file() and not path.is_symlink() else None
        if data is None:
            raise ContractError(f"{name}: missing")
        if sha256(data) != claim["sha256"] or len(data) != claim["bytes"]:
            raise ContractError(f"{name}: bytes differ from the contract")
        files[name] = data
    return files


def copy_problems(target: Path) -> list[str]:
    """List each difference between the imported copy and its pin."""
    pins = cast(dict[str, str], json.loads((target / "pins.json").read_bytes()))
    try:
        files = contract_files(target, pins["contract_sha256"])
    except ContractError as error:
        return [str(error)]
    version = json.loads(files[CONTRACT])["contract_version"]
    problems = [] if version == pins["contract_version"] else [f"contract version is {version}"]
    present = {path.relative_to(target).as_posix() for path in target.rglob("*") if path.is_file()}
    extra = sorted(present - files.keys() - OWN_FILES)
    return problems + [f"{name}: not in the contract" for name in extra]


def import_contract(
    source: Path, contract_sha256: str, source_commit: str, target: Path = TARGET
) -> None:
    """Replace the imported copy with the pinned contract files of a Goppi checkout."""
    if not DIGEST.match(contract_sha256) or not COMMIT.match(source_commit):
        raise ContractError("give a sha256:<64 hex> digest and a 40 hex character commit")
    # Every source byte is checked before the current copy changes.
    files = contract_files(source / "fixtures", contract_sha256)
    record = target / "SOURCE.md"
    text, count = SOURCE_LINE.subn(f"Source commit: `{source_commit}`", record.read_text("utf-8"))
    if count != 1:
        raise ContractError("SOURCE.md must have one source commit line")
    for child in target.iterdir():
        if child.is_dir():
            shutil.rmtree(child)
    for name, data in files.items():
        path = _member(target, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    pins = {
        "schema": PINS_SCHEMA,
        "source_commit": source_commit,
        "contract_version": json.loads(files[CONTRACT])["contract_version"],
        "contract_sha256": contract_sha256,
    }
    (target / "pins.json").write_text(json.dumps(pins, indent=2) + "\n", encoding="utf-8")
    record.write_text(text, encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, help="Goppi checkout at the source commit")
    parser.add_argument("--contract-sha256", help="digest that Goppi reports, sha256:<64 hex>")
    parser.add_argument("--source-commit", help="full Goppi commit that contains the contract")
    parser.add_argument("--check", action="store_true", help="only check the imported copy")
    args = parser.parse_args(argv)
    values = (args.source, args.contract_sha256, args.source_commit)
    if args.check == any(value is not None for value in values):
        parser.error("give --check, or give --source, --contract-sha256 and --source-commit")
    try:
        if not args.check:
            if any(value is None for value in values):
                parser.error("--source, --contract-sha256 and --source-commit go together")
            import_contract(args.source, args.contract_sha256, args.source_commit)
        problems = copy_problems(TARGET)
    except (ContractError, OSError) as error:
        problems = [str(error)]
    for problem in problems:
        print(f"exchange contract: {problem}", file=sys.stderr)
    if not problems:
        print(f"exchange contract: {sha256((TARGET / CONTRACT).read_bytes())} matches its pin")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
