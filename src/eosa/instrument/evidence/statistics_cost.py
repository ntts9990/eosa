"""Declared run populations, endpoint timing, and deterministic cost summaries."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from itertools import groupby
from statistics import median
from types import NoneType
from typing import Final, cast

from eosa.instrument.evidence._resampling import sign_flip_extremes
from eosa.instrument.evidence.common_paired import (
    EXACT_MAX_CASES,
    MAX_CASES,
    MAX_SAFE_INTEGER,
    MIN_MEASURED_CASES,
)
from eosa.instrument.evidence.statistics_case_groups import CLUSTER_UNITS

INPUT_SCHEMA: Final = "statistics_cost_time_input.v1"
RESULT_SCHEMA: Final = "statistics_cost_time_summary.v1"
METHOD: Final = "cost_time_run_summary.v1"
RULE: Final = "compare_versions.cost_time_summary.v1"
ARMS: Final = ("baseline", "candidate")
ENDPOINTS: Final = ("completion", "acceptance")
STATES: Final = ("reached", "censored", "failed_before_endpoint", "missing")
LIMIT: Final = 10**12
LIMITATIONS: Final = (
    "run_inventory_and_assumptions_operator_declared",
    "registration_time_not_verified",
    "reached_time_interval_conditions_on_reaching_endpoint",
    "kaplan_meier_assumes_noninformative_censoring",
    "no_approval_authority",
)
_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")


class CostTimeError(ValueError):
    """The run inventory or measurement definitions are inconsistent."""


@dataclass(frozen=True, slots=True)
class Endpoint:
    state: str
    elapsed_ms: int | None


@dataclass(frozen=True, slots=True)
class Run:
    run_id: str
    case_id: str
    arm: str
    cluster_id: str | None
    measurement_grade: bool
    completion: Endpoint
    acceptance: Endpoint
    human_touches: int | None
    tokens_total: int | None
    cost_amount: int | float | None
    run_elapsed_ms: int | None

    def endpoint(self, name: str) -> Endpoint:
        return self.completion if name == "completion" else self.acceptance


@dataclass(frozen=True, slots=True)
class CostTimeInput:
    dependence: str
    cluster_unit: str | None
    pairing: str
    clock_scope: str
    currency: str | None
    confidence: float
    fixed_sample: bool
    sign_flip_invariance: bool
    additional_repeat_slots_excluded: int
    runs: tuple[Run, ...]

    @property
    def inferential(self) -> bool:
        return (
            self.dependence == "independent"
            and self.fixed_sample
            and all(run.measurement_grade for run in self.runs)
        )


def _record(raw: object, fields: str) -> Mapping[str, object]:
    if type(raw) is not dict or cast(dict[str, object], raw).keys() != set(fields.split()):
        raise CostTimeError("INVALID_COST_TIME_INPUT")
    return cast(dict[str, object], raw)


def _choice(value: object, choices: tuple[str, ...]) -> str:
    if type(value) is not str or value not in choices:
        raise CostTimeError("INVALID_COST_TIME_INPUT")
    return value


def _token(value: object) -> str:
    if type(value) is not str or not _TOKEN.fullmatch(value):
        raise CostTimeError("INVALID_COST_TIME_IDENTIFIER")
    return value


def _optional_token(value: object) -> str | None:
    return None if value is None else _token(value)


def _quantity(value: object, kinds: tuple[type, ...], limit: int) -> object:
    """Refuse another type, a negative number, NaN, and a number above the limit."""
    if type(value) not in kinds or (
        value is not None and not 0 <= cast(float, value) <= limit
    ):
        raise CostTimeError("INVALID_COST_TIME_QUANTITY")
    return value


def _count(value: object) -> int | None:
    return cast(int | None, _quantity(value, (int, NoneType), LIMIT))


def _amount(value: object) -> int | float | None:
    return cast(int | float | None, _quantity(value, (int, float, NoneType), LIMIT))


def _bool(value: object) -> bool:
    if type(value) is not bool:
        raise CostTimeError("INVALID_COST_TIME_INPUT")
    return value


def _endpoint(raw: object) -> Endpoint:
    row = _record(raw, "state elapsed_ms")
    state = _choice(row["state"], STATES)
    elapsed = _count(row["elapsed_ms"])
    if (elapsed is not None) != (state in ("reached", "censored")):
        raise CostTimeError("ENDPOINT_TIME_INCONSISTENT")
    return Endpoint(state, elapsed)


def _check_endpoints(
    completion: Endpoint, acceptance: Endpoint, run_elapsed_ms: int | None
) -> None:
    """Acceptance can come after the end of the run. Completion cannot."""
    if completion.state != "reached":
        if completion != acceptance:
            raise CostTimeError("ENDPOINT_ORDER_INCONSISTENT")
    elif completion.elapsed_ms is not None and any(
        later is not None and later < completion.elapsed_ms
        for later in (acceptance.elapsed_ms, run_elapsed_ms)
    ):
        raise CostTimeError("ENDPOINT_ORDER_INCONSISTENT")


def _run(raw: object, clock: str, currency: str | None) -> Run:
    row = _record(
        raw,
        "run_id case_id arm cluster_id clock_scope measurement_grade "
        "completion acceptance human_touches tokens_total cost_amount run_elapsed_ms",
    )
    if row["clock_scope"] != clock:
        raise CostTimeError("CLOCK_SCOPE_MIXED")
    completion, acceptance = _endpoint(row["completion"]), _endpoint(row["acceptance"])
    run_elapsed_ms = _count(row["run_elapsed_ms"])
    _check_endpoints(completion, acceptance, run_elapsed_ms)
    cost = _amount(row["cost_amount"])
    if cost is not None and currency is None:
        raise CostTimeError("COST_UNIT_REQUIRED")
    return Run(
        _token(row["run_id"]),
        _token(row["case_id"]),
        _choice(row["arm"], ARMS),
        _optional_token(row["cluster_id"]),
        _bool(row["measurement_grade"]),
        completion,
        acceptance,
        _count(row["human_touches"]),
        _count(row["tokens_total"]),
        cost,
        run_elapsed_ms,
    )


def _check_population(data: CostTimeInput) -> None:
    by_case: dict[str, list[Run]] = defaultdict(list)
    for run in data.runs:
        by_case[run.case_id].append(run)
    if len({run.run_id for run in data.runs}) != len(data.runs):
        raise CostTimeError("DUPLICATE_RUN_ID")
    if len({(run.case_id, run.arm) for run in data.runs}) != len(data.runs):
        raise CostTimeError("DUPLICATE_RUN_SLOT")
    if len(by_case) > MAX_CASES:
        raise CostTimeError("TOO_MANY_PLANNED_CASES")
    for runs in by_case.values():
        if data.pairing == "paired_by_case" and {run.arm for run in runs} != set(ARMS):
            raise CostTimeError("PAIRED_RUN_SLOT_REQUIRED")
        if data.pairing == "unpaired" and len(runs) != 1:
            raise CostTimeError("UNPAIRED_CASE_ID_REUSED")
        groups = {run.cluster_id for run in runs}
        if len(groups) != 1 or (None not in groups) != (data.dependence == "clustered"):
            raise CostTimeError("CLUSTER_ASSIGNMENT_INCONSISTENT")


def parse_cost_time_input(raw: object) -> CostTimeInput:
    """Admit one explicit run inventory, including planned but unavailable slots."""
    row = _record(
        raw,
        "schema dependence cluster_unit pairing clock_scope currency confidence "
        "fixed_sample sign_flip_invariance additional_repeat_slots_excluded runs",
    )
    _choice(row["schema"], (INPUT_SCHEMA,))
    dependence = _choice(row["dependence"], ("independent", "clustered", "unknown"))
    cluster_unit = (
        _choice(row["cluster_unit"], CLUSTER_UNITS) if dependence == "clustered" else None
    )
    if row["cluster_unit"] != cluster_unit:
        raise CostTimeError("CLUSTER_ASSIGNMENT_INCONSISTENT")
    currency = _optional_token(row["currency"])
    if currency is not None and not re.fullmatch(r"[A-Z]{3}", currency):
        raise CostTimeError("INVALID_CURRENCY")
    confidence = row["confidence"]
    if type(confidence) not in (int, float) or not 0 < cast(float, confidence) < 1:
        raise CostTimeError("INVALID_CONFIDENCE")
    clock = _token(row["clock_scope"])
    raw_runs = row["runs"]
    if type(raw_runs) is not list or not 1 <= len(cast(list[object], raw_runs)) <= 2 * MAX_CASES:
        raise CostTimeError("INVALID_RUN_COUNT")
    data = CostTimeInput(
        dependence,
        cluster_unit,
        _choice(row["pairing"], ("unpaired", "paired_by_case")),
        clock,
        currency,
        float(cast(float, confidence)),
        _bool(row["fixed_sample"]),
        _bool(row["sign_flip_invariance"]),
        cast(int, _quantity(row["additional_repeat_slots_excluded"], (int,), MAX_SAFE_INTEGER)),
        tuple(_run(run, clock, currency) for run in cast(list[object], raw_runs)),
    )
    _check_population(data)
    return data


def median_interval(values: Sequence[int], confidence: float) -> dict[str, float] | None:
    """Return the tightest symmetric order-statistic interval meeting confidence."""
    n = len(values)
    if n == 0:
        return None
    ordered = sorted(values)
    denominator = 1 << n
    binomial_count, tail, best = 1, 0, None
    for rank in range(n // 2):
        tail += binomial_count
        coverage = Fraction(denominator - 2 * tail, denominator)
        if coverage < Fraction(str(confidence)):
            break
        best = {
            "low": float(ordered[rank]),
            "high": float(ordered[-1 - rank]),
            "coverage": float(coverage),
        }
        binomial_count = binomial_count * (n - rank) // (rank + 1)
    return best


def kaplan_meier_median(observations: Sequence[tuple[int, bool]]) -> dict[str, int | float] | None:
    """Use events before withdrawal at ties and return the first survival at or below half."""
    risk, survival = len(observations), Fraction(1)
    for time, at_time in groupby(sorted(observations), key=lambda row: row[0]):
        batch = list(at_time)
        events = sum(reached for _, reached in batch)
        survival *= Fraction(risk - events, risk)
        if survival <= Fraction(1, 2):
            return {"elapsed_ms": time, "survival": float(survival)}
        risk -= len(batch)
    return None


def _summary(values: Sequence[int]) -> dict[str, int | float | None]:
    return {
        "recorded": len(values),
        "median": median(values) if values else None,
        "max": max(values) if values else None,
    }


def _amount_summary(values: Sequence[int | float]) -> dict[str, int | float | None]:
    """Take the median of the shortest decimal texts. The arithmetic on them is exact."""

    def number(amount: Fraction) -> int | float:
        value = float(amount)
        return int(value) if value.is_integer() else value

    amounts = [Fraction(str(value)) for value in values]
    return {
        "recorded": len(amounts),
        "median": number(median(amounts)) if amounts else None,
        "max": number(max(amounts)) if amounts else None,
    }


def amount_text(value: float | str) -> str:
    """Write a number or its JSON text without an exponent."""
    return format(Decimal(str(value)), "f")


def _paired_result(data: CostTimeInput, name: str) -> dict[str, object] | None:
    if data.pairing != "paired_by_case":
        return None
    baseline = {
        run.case_id: run.endpoint(name).elapsed_ms
        for run in data.runs
        if run.arm == "baseline" and run.endpoint(name).state == "reached"
    }
    candidate = {
        run.case_id: run.endpoint(name).elapsed_ms
        for run in data.runs
        if run.arm == "candidate" and run.endpoint(name).state == "reached"
    }
    differences = tuple(
        after - before
        for case, before in sorted(baseline.items())
        if before is not None and (after := candidate.get(case)) is not None
    )
    planned = len(data.runs) // 2
    enough = MIN_MEASURED_CASES <= planned <= EXACT_MAX_CASES
    test = None
    if enough and len(differences) == planned and data.inferential and data.sign_flip_invariance:
        extreme, total = sign_flip_extremes(differences)
        test = {"extreme": extreme, "total": total, "p_value": extreme / total}
    return {
        "planned_pairs": planned,
        "reached_pairs": len(differences),
        "mean_candidate_minus_baseline_ms": sum(differences) / len(differences)
        if differences
        else None,
        "exact_sign_flip": test,
    }


ExactInterval = Callable[[int, int, float], dict[str, float]]


def _endpoint_summary(
    endpoints: list[Endpoint],
    data: CostTimeInput,
    exact_interval: ExactInterval,
) -> dict[str, object]:
    counts = Counter(endpoint.state for endpoint in endpoints)
    n, events = len(endpoints), counts["reached"]
    unresolved = counts["censored"] + counts["missing"]
    reached = [
        row.elapsed_ms for row in endpoints if row.state == "reached" and row.elapsed_ms is not None
    ]
    observations = [
        (row.elapsed_ms, row.state == "reached") for row in endpoints if row.elapsed_ms is not None
    ]
    return {
        "counts": {state: counts[state] for state in STATES},
        "observed_reached_fraction": events / n,
        "possible_reach_fraction": {"low": events / n, "high": (events + unresolved) / n},
        "clopper_pearson": exact_interval(events, n, data.confidence)
        if data.inferential and not unresolved
        else None,
        "reached_elapsed_ms": _summary(reached),
        "reached_median_interval_ms": median_interval(reached, data.confidence)
        if data.inferential
        else None,
        "kaplan_meier_median": kaplan_meier_median(observations)
        if len(observations) == n
        else None,
    }


def _arm_summary(
    runs: list[Run],
    data: CostTimeInput,
    exact_interval: ExactInterval,
) -> dict[str, object]:
    touches = [run.human_touches for run in runs if run.human_touches is not None]
    return {
        "planned_runs": len(runs),
        "clusters": len({run.cluster_id for run in runs}) if data.cluster_unit else None,
        "endpoints": {
            name: _endpoint_summary([run.endpoint(name) for run in runs], data, exact_interval)
            for name in ENDPOINTS
        },
        "human_touches": _summary(touches),
        "human_touches_median_interval": median_interval(touches, data.confidence)
        if data.inferential and len(touches) == len(runs)
        else None,
        "tokens_total": _summary(
            [run.tokens_total for run in runs if run.tokens_total is not None]
        ),
        "cost_amount": _amount_summary(
            [run.cost_amount for run in runs if run.cost_amount is not None]
        ),
        "run_elapsed_ms": _summary(
            [run.run_elapsed_ms for run in runs if run.run_elapsed_ms is not None]
        ),
    }


def descriptive_reasons(result: Mapping[str, object]) -> list[str]:
    """List every reason that a recorded summary shows for a state that is not `measured`.

    The summary names the first reason only, but its design and its counts show each one.
    """
    counts, design = (cast(Mapping[str, object], result[key]) for key in ("counts", "design"))
    arms = cast(Mapping[str, Mapping[str, object]], result["arms"]).values()

    def all_missing(arm: Mapping[str, object]) -> bool:
        completion = cast(Mapping[str, Mapping[str, object]], arm["endpoints"])["completion"]
        states = cast(Mapping[str, object], completion["counts"])
        return states["missing"] == arm["planned_runs"]

    blocked = (
        (
            "runs_not_measurement_grade",
            counts["measurement_grade_runs"] != counts["planned_runs"],
        ),
        (
            "inference_assumptions_unasserted",
            design["dependence"] != "independent" or design["fixed_sample"] is not True,
        ),
        ("all_endpoint_outcomes_missing", all(all_missing(arm) for arm in arms)),
    )
    return [reason for reason, applies in blocked if applies]


def summarize_cost_time(
    data: CostTimeInput,
    input_identity: str,
    exact_interval: ExactInterval,
) -> dict[str, object]:
    """Summarize both endpoints independently under one explicit clock and run population."""
    cases = {run.case_id for run in data.runs}
    incomplete = [run for run in data.runs if run.acceptance.state == "missing"]
    graded = sum(run.measurement_grade for run in data.runs)
    by_arm = {arm: [run for run in data.runs if run.arm == arm] for arm in ARMS}
    state, reason = "measured", None
    if graded != len(data.runs):
        state, reason = "descriptive_only", "runs_not_measurement_grade"
    elif not data.inferential:
        state, reason = "descriptive_only", "inference_assumptions_unasserted"
    elif all(run.completion.state == "missing" for run in data.runs):
        state, reason = "not_measured", "all_endpoint_outcomes_missing"
    actions = ["review_cost_time_evidence"]
    if incomplete:
        actions.append("collect_missing_observations")
    return {
        "schema": RESULT_SCHEMA,
        "method": METHOD,
        "state": state,
        "reason": reason,
        "source": {"identity": input_identity, "identity_scope": "input_file_bytes"},
        "design": {
            "pairing": data.pairing,
            "dependence": data.dependence,
            "cluster_unit": data.cluster_unit,
            "clock_scope": data.clock_scope,
            "elapsed_unit": "ms",
            "currency": data.currency,
            "cost_unit": "currency_unit",
            "confidence": data.confidence,
            "fixed_sample": data.fixed_sample,
            "sign_flip_invariance": data.sign_flip_invariance,
        },
        "counts": {
            "planned_cases": len(cases),
            "complete_cases": len(cases) - len({run.case_id for run in incomplete}),
            "unavailable_slots": len(incomplete),
            "measurement_grade_runs": graded,
            "planned_runs": len(data.runs),
            "clusters": len({run.cluster_id for run in data.runs}) if data.cluster_unit else None,
            "additional_repeat_slots_excluded": data.additional_repeat_slots_excluded,
        },
        "arms": {
            arm: _arm_summary(runs, data, exact_interval) for arm, runs in by_arm.items() if runs
        },
        "paired": {name: _paired_result(data, name) for name in ENDPOINTS},
        "next_actions": actions,
        "limitations": list(LIMITATIONS),
    }
