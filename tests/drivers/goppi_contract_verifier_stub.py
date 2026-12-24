"""Replay the Goppi verifier results that the exchange contract records. Not a Goppi verifier.

It answers only for the exact bytes of a recorded example. Every other input is refused.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any

ARGC = 7


def _members(root: Path) -> dict[str, bytes]:
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in root.rglob("*")
        if path.is_file()
    }


def recorded_result(contract_root: Path, command: list[str], exchange: Path) -> str | None:
    """Return the recorded result for this exchange, or None."""
    contract: dict[str, Any] = json.loads(
        (contract_root / "exchange-contract/contract.json").read_bytes()
    )
    received = _members(exchange)
    for contract_format in contract["formats"]:
        for example in contract_format["examples"]:
            verifier = example.get("verifier")
            if verifier is None or verifier["command"] != command:
                continue
            if _members(contract_root / example["path"]) == received:
                text = (contract_root / verifier["result"]).read_text(encoding="utf-8")
                text = text.replace("<INPUT>", str(exchange))
                digest = "sha256:" + hashlib.sha256(text.encode()).hexdigest()
                return text.replace("<CONTENT_DIGEST>", digest)
    return None


def main() -> int:
    if len(sys.argv) != ARGC or sys.argv[4] != "--input" or sys.argv[6] != "--json":
        return 2
    result = recorded_result(Path(sys.argv[1]), sys.argv[2:4], Path(sys.argv[5]))
    if result is None:
        return 1
    print(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
