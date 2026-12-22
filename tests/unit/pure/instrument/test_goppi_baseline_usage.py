"""Contradictory tokens and costs of a baseline exchange are refused."""

from __future__ import annotations

from typing import Any

import pytest
from _baseline_usage import (
    CLAUDE,
    NO_MODEL,
    ONE_SOURCE,
    PI,
    PRICES,
    PROVIDER,
    RESULT_TOTAL,
    TWO_SOURCES,
    UNKNOWN_COST,
    refusal_reason,
    usage_case,
    usage_exchange,
)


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
    exchange = usage_exchange([UNKNOWN_COST, {**UNKNOWN_COST, **change}, UNKNOWN_COST])
    assert refusal_reason(exchange) == "BASELINE_USAGE_STATE_MISMATCH"


@pytest.mark.parametrize(
    "case",
    [
        usage_case("partial", 0.25, PI, lower_bound=False),
        usage_case("observed", 0, "runner_unknown_cost"),
        usage_case("unknown", None, "runner_unknown_cost", lower_bound=False),
        usage_case("not_stored_per_case", None, "runner_unknown_cost"),
    ],
)
def test_a_case_with_the_source_or_the_bound_of_another_state_is_refused(
    case: dict[str, Any],
) -> None:
    exchange = usage_exchange([case] * 3, extended=False)
    assert refusal_reason(exchange) == "BASELINE_USAGE_STATE_MISMATCH"


@pytest.mark.parametrize(
    "cases,source,value,lower_bound",
    [
        (TWO_SOURCES, PRICES, 0.75, False),
        (TWO_SOURCES, RESULT_TOTAL, 0.75, False),
        (TWO_SOURCES, "mixed_cost_sources", 0.75, True),
        (ONE_SOURCE, "mixed_cost_sources", None, True),
        (ONE_SOURCE, PROVIDER, 0.75, False),
        (ONE_SOURCE, RESULT_TOTAL, 0.75, False),
        ([UNKNOWN_COST] * 3, PRICES, None, True),
        ([UNKNOWN_COST] * 3, NO_MODEL, None, True),
        ([usage_case("observed", 0, CLAUDE)] * 3, RESULT_TOTAL, 0, False),
    ],
)
def test_a_cost_source_that_the_cases_do_not_support_is_refused(
    cases: list[dict[str, Any]], source: str, value: float | None, lower_bound: bool
) -> None:
    exchange = usage_exchange(cases, source, value, lower_bound=lower_bound)
    assert refusal_reason(exchange) == "BASELINE_COST_SOURCE_MISMATCH"


def test_a_model_run_cannot_claim_a_known_zero_cost() -> None:
    exchange = usage_exchange([UNKNOWN_COST] * 3)
    exchange.export["aggregate_cost"].update(status="known_zero", value=0, source=NO_MODEL)
    assert refusal_reason(exchange) == "BASELINE_COST_SOURCE_MISMATCH"


def test_the_schema_document_must_match_the_values() -> None:
    known = [usage_case("observed", 0.25, PI)] * 3
    for cases, source, extended in (
        ([UNKNOWN_COST] * 3, RESULT_TOTAL, False),
        (ONE_SOURCE, PRICES, False),
        (known, RESULT_TOTAL, True),
    ):
        value = None if cases[0] == UNKNOWN_COST else 0.75
        exchange = usage_exchange(cases, source, value, extended=extended)
        assert refusal_reason(exchange) == "BASELINE_SCHEMA_CONTENT_MISMATCH"
