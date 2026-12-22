"""Tokens and costs of a baseline exchange: unknown stays unknown, and sources never mix."""

from __future__ import annotations

from pathlib import Path
from typing import Any, cast

import pytest
from _baseline_exchange import SyntheticBaselineExchange, build_pi13_v2_exchange
from _repo_paths import repo_root

from eosa.cli.local_json import Validator
from eosa.instrument.evidence.goppi_baseline import (
    USAGE_SCHEMA,
    BaselineProjectionError,
    project_baseline_result,
    project_baseline_usage,
)
from eosa.instrument.ingest.schema import packaged_validator

EXTENDED_SCHEMA = (
    repo_root(Path(__file__).resolve())
    / "fixtures/conformance/goppi-exchange-contract/exchange-contract/schemas"
    / "goppi.baseline_case_exchange.v2.extended.schema.json"
).read_bytes()
PI = "pi_reported_runner_usage"
PRICES = "user_declared_token_prices"
PROVIDER = "provider_reported"
RESULT_TOTAL = "source_result.runner_reported_cost_usd"
WITHHELD: dict[str, Any] = {"status": "withheld", "value_usd": None, "source": None}


def _case(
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


UNKNOWN_COST = _case("cost_unknown", None, "runner_unknown_cost")
UNKNOWN_USAGE = _case("unknown", None, "runner_unknown_cost", lower_bound=True)
NOT_STORED = _case("not_stored_per_case", None, "product_result_stores_aggregate_only")


def _exchange(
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


def _usage(exchange: SyntheticBaselineExchange) -> dict[str, Any]:
    documents = exchange.documents()
    assert project_baseline_result(documents)["schema"] == "evidence_result.v2"
    usage = project_baseline_usage(documents)
    cast(Validator, packaged_validator(USAGE_SCHEMA)).validate(usage)
    return cast(dict[str, Any], usage)


def _refusal(exchange: SyntheticBaselineExchange) -> str:
    with pytest.raises(BaselineProjectionError) as caught:
        project_baseline_result(exchange.documents())
    assert caught.value.code == "INVALID_INPUT"
    return caught.value.reason


def test_known_tokens_with_an_unknown_cost_stay_visible_without_a_cost_total() -> None:
    usage = _usage(_exchange([UNKNOWN_COST, _case("observed", 0.25, PI), UNKNOWN_COST], value=0.25))
    assert usage["usage_counts"] == {
        "observed": 1,
        "partial": 0,
        "cost_unknown": 2,
        "unknown": 0,
        "not_stored_per_case": 0,
    }
    assert usage["cases"][0] == {
        "index": 0,
        "status": "cost_unknown",
        "input_tokens": 3,
        "output_tokens": 2,
        "total_tokens": 5,
        "cache_read_tokens": None,
        "cache_write_tokens": None,
        "cost_usd": None,
        "source": "runner_unknown_cost",
        "lower_bound": False,
    }
    assert usage["cost_total"] == {
        **WITHHELD, "reasons": ["COST_UNKNOWN_FOR_CASES", "COST_IS_A_LOWER_BOUND"]
    }
    assert usage["producer_cost_total"] == {
        "status": "reported_estimate",
        "value_usd": 0.25,
        "source": RESULT_TOTAL,
        "lower_bound": True,
    }
    assert "UNKNOWN_COST_IS_NOT_ZERO" in usage["limitations"]
    assert "NO_COST_COMPARISON_BETWEEN_RUNS" in usage["limitations"]


@pytest.mark.parametrize("source", [PRICES, PROVIDER])
def test_a_cost_total_keeps_its_one_source(source: str) -> None:
    cases = [_case("observed", cost, source) for cost in (0.25, 0, 0.5)]
    usage = _usage(_exchange(cases, source, 0.75, lower_bound=False))
    assert [case["source"] for case in usage["cases"]] == [source] * 3
    assert usage["cost_total"] == {
        "status": "available", "value_usd": 0.75, "source": source, "reasons": []
    }


def test_costs_of_different_sources_get_no_total() -> None:
    cases = [_case("observed", 0.25, PRICES), _case("observed", 0.5, PROVIDER)]
    usage = _usage(_exchange([*cases, cases[0]], "mixed_cost_sources"))
    assert usage["cost_total"] == {
        **WITHHELD, "reasons": ["COST_IS_A_LOWER_BOUND", "COST_SOURCES_DIFFER"]
    }


@pytest.mark.parametrize(
    "case,lower_bound,reasons",
    [
        (UNKNOWN_USAGE, True, ["COST_UNKNOWN_FOR_CASES", "COST_IS_A_LOWER_BOUND"]),
        (NOT_STORED, True, ["COST_NOT_STORED_FOR_CASES", "COST_IS_A_LOWER_BOUND"]),
        (NOT_STORED, False, ["COST_NOT_STORED_FOR_CASES"]),
        (_case("partial", 0.5, PI, lower_bound=True), True, ["COST_IS_A_LOWER_BOUND"]),
        (_case("partial", 0.5, PI, lower_bound=True), False, ["COST_IS_A_LOWER_BOUND"]),
        # Goppi 0.0.5 or earlier can write an unknown cost as 0. The exchange has no version.
        (_case("observed", 0, PI), False, ["ZERO_COST_WITH_TOKENS"]),
    ],
)
def test_an_incomplete_or_doubtful_cost_gets_no_total(
    case: dict[str, Any], lower_bound: bool, reasons: list[str]
) -> None:
    known = _case("observed", 0.25, PI)
    exchange = _exchange([known, case, known], value=0.5, lower_bound=lower_bound, extended=False)
    assert _usage(exchange)["cost_total"] == {**WITHHELD, "reasons": reasons}


@pytest.mark.parametrize(
    "change",
    [
        {"reported_cost": 0},
        {"input_tokens": None},
        {"source": PI},
        {"source": PRICES},
        {"status": "observed"},
        {"status": "unknown"},
    ],
)
def test_a_contradictory_unknown_cost_is_refused(change: dict[str, Any]) -> None:
    exchange = _exchange([UNKNOWN_COST, {**UNKNOWN_COST, **change}, UNKNOWN_COST])
    assert _refusal(exchange) == "BASELINE_USAGE_STATE_MISMATCH"


ONE_SOURCE = [_case("observed", 0.25, PRICES)] * 3
TWO_SOURCES = [*ONE_SOURCE[:2], _case("observed", 0.25, PROVIDER)]


@pytest.mark.parametrize(
    "cases,source,value,lower_bound",
    [
        (TWO_SOURCES, PRICES, 0.75, False),
        (TWO_SOURCES, RESULT_TOTAL, 0.75, False),
        (TWO_SOURCES, "mixed_cost_sources", 0.75, True),
        (TWO_SOURCES, "mixed_cost_sources", None, False),
        (ONE_SOURCE, "mixed_cost_sources", None, True),
        (ONE_SOURCE, PROVIDER, 0.75, False),
        (ONE_SOURCE, RESULT_TOTAL, 0.75, False),
        ([UNKNOWN_COST] * 3, PRICES, None, True),
        ([UNKNOWN_COST] * 3, RESULT_TOTAL, 0, False),
    ],
)
def test_a_total_that_hides_its_sources_or_an_unknown_cost_is_refused(
    cases: list[dict[str, Any]], source: str, value: float | None, lower_bound: bool
) -> None:
    exchange = _exchange(cases, source, value, lower_bound=lower_bound)
    assert _refusal(exchange) == "BASELINE_COST_SOURCE_MISMATCH"


def test_the_schema_document_must_match_the_values() -> None:
    known = [_case("observed", 0.25, PI)] * 3
    for cases, source, extended in (
        ([UNKNOWN_COST] * 3, RESULT_TOTAL, False),
        (ONE_SOURCE, PRICES, False),
        (known, RESULT_TOTAL, True),
    ):
        exchange = _exchange(cases, source, extended=extended)
        assert _refusal(exchange) == "BASELINE_SCHEMA_CONTENT_MISMATCH"


@pytest.mark.parametrize(
    "profile,scope",
    [("pi_1_8_0", "existing_pi"), ("claude_code_2_1_341_native", "native_claude")],
)
def test_current_runner_profiles_are_read(profile: str, scope: str) -> None:
    exchange = build_pi13_v2_exchange()
    runner = exchange.export["source"]["runner"]
    runner.update(profile=profile, support_scope=scope)
    for row in exchange.rows:
        row["runner"] = dict(runner)
    assert _usage(exchange)["source"]["runner_profile"] == profile
