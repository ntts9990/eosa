"""Tokens and costs of a baseline exchange: unknown stays unknown, and sources never mix.

Each projected usage is validated with its packaged schema. That needs `jsonschema`, which the
environment of the pure tests does not have.
"""

from __future__ import annotations

from typing import Any, cast

import pytest
from _baseline_exchange import SyntheticBaselineExchange, build_pi13_v2_exchange
from _baseline_usage import (
    CLAUDE,
    NO_TOKENS,
    NOT_STORED,
    ONE_SOURCE,
    PI,
    PRICES,
    PROVIDER,
    RESULT_TOTAL,
    TWO_SOURCES,
    UNKNOWN_COST,
    UNKNOWN_USAGE,
    refusal_reason,
    usage_case,
    usage_exchange,
)

from eosa.cli.local_json import Validator
from eosa.instrument.evidence.goppi_baseline import (
    USAGE_SCHEMA,
    project_baseline_result,
    project_baseline_usage,
)
from eosa.instrument.ingest.schema import packaged_validator

WITHHELD: dict[str, Any] = {"status": "withheld", "value_usd": None, "source": None}


def _usage(exchange: SyntheticBaselineExchange) -> dict[str, Any]:
    documents = exchange.documents()
    assert project_baseline_result(documents)["schema"] == "evidence_result.v2"
    usage = project_baseline_usage(documents)
    cast(Validator, packaged_validator(USAGE_SCHEMA)).validate(usage)
    return cast(dict[str, Any], usage)


def test_known_tokens_with_an_unknown_cost_stay_visible_without_a_cost_total() -> None:
    cases = [UNKNOWN_COST, usage_case("observed", 0.25, PI), UNKNOWN_COST]
    usage = _usage(usage_exchange(cases, value=0.25))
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
    cases = [usage_case("observed", cost, source) for cost in (0.25, 0, 0.5)]
    usage = _usage(usage_exchange(cases, source, 0.75, lower_bound=False))
    assert [case["source"] for case in usage["cases"]] == [source] * 3
    assert usage["cost_total"] == {
        "status": "available", "value_usd": 0.75, "source": source, "reasons": []
    }


def test_costs_of_different_sources_get_no_total() -> None:
    cases = [usage_case("observed", 0.25, PRICES), usage_case("observed", 0.5, PROVIDER)]
    usage = _usage(usage_exchange([*cases, cases[0]], "mixed_cost_sources"))
    assert usage["cost_total"] == {
        **WITHHELD, "reasons": ["COST_IS_A_LOWER_BOUND", "COST_SOURCES_DIFFER"]
    }


@pytest.mark.parametrize(
    "case,lower_bound,reasons",
    [
        (UNKNOWN_USAGE, True, ["COST_UNKNOWN_FOR_CASES", "COST_IS_A_LOWER_BOUND"]),
        (NOT_STORED, True, ["COST_NOT_STORED_FOR_CASES", "COST_IS_A_LOWER_BOUND"]),
        (NOT_STORED, False, ["COST_NOT_STORED_FOR_CASES"]),
        (usage_case("partial", 0, PRICES, lower_bound=True), True, ["COST_IS_A_LOWER_BOUND"]),
        # Goppi 0.0.5 or earlier can write an unknown cost as 0. The exchange has no version.
        (usage_case("observed", 0, PI), False, ["PI_REPORTED_ZERO_COST"]),
        ({**usage_case("observed", 0, PI), **NO_TOKENS}, False, ["PI_REPORTED_ZERO_COST"]),
    ],
)
def test_an_incomplete_or_doubtful_cost_gets_no_total(
    case: dict[str, Any], lower_bound: bool, reasons: list[str]
) -> None:
    declared = case["source"] == PRICES
    known = usage_case("observed", 0.25, PRICES if declared else PI)
    exchange = usage_exchange(
        [known, case, known],
        PRICES if declared else RESULT_TOTAL,
        0.5,
        lower_bound=lower_bound,
        extended=declared,
    )
    assert _usage(exchange)["cost_total"] == {**WITHHELD, "reasons": reasons}


@pytest.mark.parametrize(
    "cases,source,change",
    [
        ([UNKNOWN_COST] * 3, RESULT_TOTAL, {"value": 5}),
        ([UNKNOWN_COST] * 3, RESULT_TOTAL, {"lower_bound": False}),
        ([*ONE_SOURCE[:2], UNKNOWN_COST], PRICES, {"lower_bound": False}),
        (ONE_SOURCE, PRICES, {"value": 0}),
        (ONE_SOURCE, PRICES, {"value": 99}),
        (ONE_SOURCE, PRICES, {"value": None}),
        ([UNKNOWN_USAGE] * 3, RESULT_TOTAL, {"lower_bound": False}),
        (TWO_SOURCES, "mixed_cost_sources", {"lower_bound": False}),
    ],
)
def test_a_total_that_differs_from_its_cases_is_refused(
    cases: list[dict[str, Any]], source: str, change: dict[str, Any]
) -> None:
    known = [case["reported_cost"] for case in cases if case["reported_cost"] is not None]
    value = sum(known) if known and source == PRICES else None
    exchange = usage_exchange(cases, source, value, extended=UNKNOWN_USAGE not in cases)
    assert _usage(exchange)["producer_cost_total"]["source"] == source
    exchange.export["aggregate_cost"].update(change)
    assert refusal_reason(exchange) == "BASELINE_COST_TOTAL_MISMATCH"


def test_a_total_adds_the_costs_as_goppi_adds_them() -> None:
    costs = (0.1, 0.2, 0.3)
    total = 0.1 + 0.2 + 0.3  # A compensated sum gives 0.6.
    cases = [usage_case("observed", cost, PRICES) for cost in costs]
    usage = _usage(usage_exchange(cases, PRICES, total, lower_bound=False))
    assert usage["cost_total"]["value_usd"] == usage["producer_cost_total"]["value_usd"] == total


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
        if scope == "native_claude" and row["usage"]["source"] == PI:
            row["usage"]["source"] = CLAUDE
    assert _usage(exchange)["source"]["runner_profile"] == profile
