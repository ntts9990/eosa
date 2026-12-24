"""Cases and exchanges for the tests of baseline tokens and costs."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from _baseline_exchange import SyntheticBaselineExchange, build_pi13_v2_exchange
from _repo_paths import repo_root

from eosa.instrument.evidence.goppi_baseline import (
    BaselineProjectionError,
    project_baseline_result,
)

EXTENDED_SCHEMA = (
    repo_root(Path(__file__).resolve())
    / "fixtures/conformance/goppi-exchange-contract/exchange-contract/schemas"
    / "goppi.baseline_case_exchange.v2.extended.schema.json"
).read_bytes()
PI = "pi_reported_runner_usage"
PRICES = "user_declared_token_prices"
PROVIDER = "provider_reported"
CLAUDE = "claude_cli_reported"
NO_MODEL = "deterministic_runner_no_model_cost"
RESULT_TOTAL = "source_result.runner_reported_cost_usd"


def usage_case(
    status: str, cost: float | None, source: str, *, lower_bound: bool = False
) -> dict[str, Any]:
    tokens = status in ("observed", "partial", "cost_unknown")
    return {
        "status": status,
        "input_tokens": 3 if tokens else None,
        "output_tokens": 2 if tokens else None,
        "total_tokens": 5 if tokens else None,
        "reported_cost": cost,
        "source": source,
        "lower_bound": lower_bound,
    }


NO_TOKENS = {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0}
UNKNOWN_COST = usage_case("cost_unknown", None, "runner_unknown_cost")
UNKNOWN_USAGE = usage_case("unknown", None, "runner_unknown_cost", lower_bound=True)
NOT_STORED = usage_case("not_stored_per_case", None, "product_result_stores_aggregate_only")
ONE_SOURCE = [usage_case("observed", 0.25, PRICES)] * 3
TWO_SOURCES = [*ONE_SOURCE[:2], usage_case("observed", 0.25, PROVIDER)]


def usage_exchange(
    cases: list[dict[str, Any]],
    source: str = RESULT_TOTAL,
    value: float | None = None,
    *,
    lower_bound: bool = True,
    extended: bool = True,
) -> SyntheticBaselineExchange:
    exchange = build_pi13_v2_exchange()
    assert len(exchange.rows) == len(cases)
    for row, case in zip(exchange.rows, cases, strict=True):
        row["usage"].update(case)
    exchange.export["aggregate_cost"].update(
        status="unknown" if value is None else "reported_estimate",
        value=value,
        source=source,
        lower_bound=lower_bound,
    )
    if extended:
        exchange.schema = EXTENDED_SCHEMA
    return exchange


def refusal_reason(exchange: SyntheticBaselineExchange) -> str:
    with pytest.raises(BaselineProjectionError) as caught:
        project_baseline_result(exchange.documents())
    assert caught.value.code == "INVALID_INPUT"
    return caught.value.reason
