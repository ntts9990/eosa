"""The generated usage contract follows the reader and refuses an unknown cost with a value."""

from __future__ import annotations

import copy
import subprocess
import sys
from pathlib import Path
from typing import Any, cast

import pytest

from eosa.instrument.ingest.goppi_baseline import audit_baseline_usage
from eosa.instrument.ingest.schema import packaged_validator

ROOT = Path(__file__).parents[2]
SCHEMA = "goppi_baseline_usage.v1"
CONTRACT = ROOT / f"contracts/{SCHEMA}.schema.json"
EXAMPLE = (
    ROOT / "fixtures/conformance/goppi-exchange-contract/exchange-contract/examples"
    / "baseline-case-exchange.v2/cost-unknown"
)


def _valid(usage: dict[str, Any]) -> bool:
    validator = packaged_validator(SCHEMA)
    return validator.is_valid(usage)  # pyright: ignore[reportUnknownMemberType]


def test_generated_usage_contract_is_current_and_installed() -> None:
    command = [sys.executable, "scripts/build_goppi_baseline_usage.py", "--check"]
    subprocess.run(command, cwd=ROOT, check=True)
    packaged = ROOT / "src/eosa/_contracts" / CONTRACT.name
    assert packaged.resolve() == CONTRACT.resolve()


@pytest.mark.parametrize(
    "path,value",
    [
        (("cases", 0, "cost_usd"), 0),
        (("cases", 0, "total_tokens"), None),
        (("cases", 0, "source"), "user_declared_token_prices"),
        (("cost_total", "value_usd"), 0),
        (("cost_total", "status"), "available"),
        (("cost_total", "reasons"), []),
        (("limitations",), []),
    ],
)
def test_usage_contract_refuses_an_unknown_cost_with_a_value(
    path: tuple[str | int, ...], value: object
) -> None:
    usage = cast(dict[str, Any], audit_baseline_usage(EXAMPLE))
    assert _valid(usage)
    changed = copy.deepcopy(usage)
    target: Any = changed
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    assert not _valid(changed)
