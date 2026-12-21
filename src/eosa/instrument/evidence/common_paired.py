"""Optional common paired statistic over explicitly planned binary cases.

The input is an operator claim or a separately verified exchange projection.
This method leaves the existing paired binary policy and producer gates alone.
"""

from __future__ import annotations

import itertools
import math
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from typing import cast

INPUT_SCHEMA = "goppi_eosa.paired_binary_common_input.v1"
POLICY_SCHEMA = "goppi_eosa.paired_binary_common_policy.v1"
RESULT_SCHEMA = "goppi_eosa.paired_binary_common_result.v1"
METHOD = "paired_case_mean_percentile_sign_flip.v1"
CASE_ORDER = "utf8_bytewise_ascending"
STAGE_SPLIT = {"same_batch": "explore", "held_in": "explore", "held_out": "confirm"}
MISSING_REASONS = frozenset(
    {
        "infra",
        "verifier_infra",
        "exhausted_retries",
        "not_started",
        "verifier",
        "unknown",
        "abstained",
    }
)
ENDPOINT_REASONS = frozenset({"agent_timeout", "agent_budget", "agent_answer"})
MAX_CASES = 10_000
MIN_REPLICATES = 64
MAX_REPLICATES = 10_000
MAX_WORK = 1_000_000
MAX_SAFE_INTEGER = 2**53 - 1
EXACT_MAX_CASES = 12
MIN_MEASURED_CASES = 2
MAX_ALPHA = 0.5


class CommonPairedError(ValueError):
    """Invalid input, policy, or reserved work for the common method."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


@dataclass(frozen=True, slots=True)
class ArmValue:
    status: str
    value: int | None
    reason: str | None


@dataclass(frozen=True, slots=True)
class Case:
    case_id: str
    baseline: ArmValue
    candidate: ArmValue


@dataclass(frozen=True, slots=True)
class CommonInput:
    stage: str
    split: str
    additional_repeat_slots_excluded: int
    cases: tuple[Case, ...]


@dataclass(frozen=True, slots=True)
class CommonPolicy:
    alpha: float
    assumptions: tuple[tuple[str, bool], ...]
    bootstrap_indices: tuple[tuple[int, ...], ...]
    sign_vectors: tuple[tuple[int, ...], ...] | None
    max_work: int


def _object(value: object, keys: set[str]) -> dict[str, object]:
    if type(value) is not dict:
        raise CommonPairedError("INVALID_SHAPE")
    result = cast(dict[object, object], value)
    if set(result) != keys or any(type(key) is not str for key in result):
        raise CommonPairedError("INVALID_SHAPE")
    return cast(dict[str, object], result)


def _integer(value: object, minimum: int, maximum: int) -> int:
    if type(value) is not int or not minimum <= value <= maximum:
        raise CommonPairedError("INVALID_INTEGER")
    return value


def _array(value: object, minimum: int, maximum: int) -> list[object]:
    if type(value) is not list:
        raise CommonPairedError("INVALID_ARRAY")
    items = cast(list[object], value)
    if not minimum <= len(items) <= maximum:
        raise CommonPairedError("INVALID_ARRAY")
    return items


def _arm(value: object) -> ArmValue:
    if type(value) is not dict:
        raise CommonPairedError("INVALID_ARM")
    data = cast(dict[str, object], value)
    status = data.get("status")
    if status == "observed":
        _object(data, {"status", "value"})
        return ArmValue("observed", _integer(data["value"], 0, 1), None)
    if status == "missing":
        _object(data, {"status", "reason"})
        reason = data["reason"]
        if type(reason) is not str or reason not in MISSING_REASONS:
            raise CommonPairedError("INVALID_MISSING_REASON")
        return ArmValue("missing", None, reason)
    if status == "endpoint_failure":
        _object(data, {"status", "reason"})
        reason = data["reason"]
        if type(reason) is not str or reason not in ENDPOINT_REASONS:
            raise CommonPairedError("INVALID_ENDPOINT_REASON")
        return ArmValue("endpoint_failure", None, reason)
    raise CommonPairedError("INVALID_ARM")


def parse_common_input(document: object) -> CommonInput:
    """Validate the complete source claim before a statistic uses any slot."""
    data = _object(
        document,
        {
            "schema",
            "stage",
            "split",
            "primary_repeat_index",
            "additional_repeat_slots_excluded",
            "cases",
        },
    )
    if data["schema"] != INPUT_SCHEMA:
        raise CommonPairedError("UNSUPPORTED_INPUT_SCHEMA")
    stage = data["stage"]
    split = data["split"]
    if type(stage) is not str or type(split) is not str or STAGE_SPLIT.get(stage) != split:
        raise CommonPairedError("INVALID_STAGE_SPLIT")
    if data["primary_repeat_index"] != 0 or type(data["primary_repeat_index"]) is not int:
        raise CommonPairedError("INVALID_PRIMARY_REPEAT")
    excluded = _integer(data["additional_repeat_slots_excluded"], 0, MAX_SAFE_INTEGER)
    cases: list[Case] = []
    seen: set[str] = set()
    for raw in _array(data["cases"], 1, MAX_CASES):
        item = _object(raw, {"case_id", "baseline", "candidate"})
        case_id = item["case_id"]
        if type(case_id) is not str or not case_id or case_id in seen:
            raise CommonPairedError("INVALID_CASE_ID")
        try:
            case_id.encode("utf-8")
        except UnicodeError as exc:
            raise CommonPairedError("INVALID_CASE_ID") from exc
        seen.add(case_id)
        cases.append(Case(case_id, _arm(item["baseline"]), _arm(item["candidate"])))
    cases.sort(key=lambda case: case.case_id.encode("utf-8"))
    return CommonInput(stage, split, excluded, tuple(cases))


def _matrix(
    value: object, *, rows: int, columns: int, minimum: int, maximum: int
) -> tuple[tuple[int, ...], ...]:
    parsed: list[tuple[int, ...]] = []
    for raw_row in _array(value, rows, rows):
        parsed.append(
            tuple(_integer(item, minimum, maximum) for item in _array(raw_row, columns, columns))
        )
    return tuple(parsed)


def parse_common_policy(document: object, planned_cases: int) -> CommonPolicy:
    """Validate explicit matrices and reserve all sign and bootstrap traversals."""
    base = {
        "schema",
        "method",
        "alpha",
        "case_order",
        "independent_units",
        "sign_flip_invariance",
        "fixed_sample",
        "pre_outcome_uniform_sampling",
        "bootstrap_replicates",
        "bootstrap_indices",
        "max_work",
    }
    extra: set[str] = (
        {"sign_flip_iterations", "sign_vectors"} if planned_cases > EXACT_MAX_CASES else set()
    )
    data = _object(document, base | extra)
    if (
        data["schema"] != POLICY_SCHEMA
        or data["method"] != METHOD
        or data["case_order"] != CASE_ORDER
    ):
        raise CommonPairedError("UNSUPPORTED_POLICY_SCHEMA")
    raw_alpha = data["alpha"]
    if type(raw_alpha) not in (int, float):
        raise CommonPairedError("INVALID_ALPHA")
    try:
        alpha = float(cast(float, raw_alpha))
    except OverflowError as exc:
        raise CommonPairedError("INVALID_ALPHA") from exc
    if (
        not math.isfinite(alpha)
        or not 0 < alpha < MAX_ALPHA
        or alpha / 2 == 0
        or 1 - alpha / 2 == 1
        or 1 - alpha == 1
    ):
        raise CommonPairedError("INVALID_ALPHA")
    names = (
        "independent_units",
        "sign_flip_invariance",
        "fixed_sample",
        "pre_outcome_uniform_sampling",
    )
    assumptions: list[tuple[str, bool]] = []
    for name in names:
        value = data[name]
        if type(value) is not bool:
            raise CommonPairedError("INVALID_ASSUMPTION")
        assumptions.append((name, value))
    replicates = _integer(data["bootstrap_replicates"], MIN_REPLICATES, MAX_REPLICATES)
    max_work = _integer(data["max_work"], 1, MAX_WORK)
    iterations = (
        _integer(data["sign_flip_iterations"], MIN_REPLICATES, MAX_REPLICATES)
        if extra
        else 2**planned_cases
    )
    work = planned_cases * (replicates + iterations)
    if work > max_work:
        raise CommonPairedError("COMPUTATION_LIMIT_EXCEEDED")
    bootstrap = _matrix(
        data["bootstrap_indices"],
        rows=replicates,
        columns=planned_cases,
        minimum=0,
        maximum=planned_cases - 1,
    )
    signs = (
        _matrix(
            data["sign_vectors"],
            rows=iterations,
            columns=planned_cases,
            minimum=-1,
            maximum=1,
        )
        if extra
        else None
    )
    if signs is not None and any(value == 0 for row in signs for value in row):
        raise CommonPairedError("INVALID_SIGN_VECTOR")
    return CommonPolicy(alpha, tuple(assumptions), bootstrap, signs, max_work)


def sorted_linear_percentile(ordered: Sequence[float], probability: float) -> float:
    position = (len(ordered) - 1) * probability
    low = math.floor(position)
    high = math.ceil(position)
    if low == high:
        return ordered[low]
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def _reason(data: CommonInput, policy: CommonPolicy, complete: int) -> str | None:
    if len(data.cases) < MIN_MEASURED_CASES:
        return "insufficient_cases"
    if complete != len(data.cases):
        return "primary_unavailable"
    for name, holds in policy.assumptions:
        if not holds:
            return name + "_unasserted"
    return None


def _inference(
    differences: tuple[int, ...], policy: CommonPolicy
) -> tuple[float, dict[str, object], dict[str, object]]:
    n = len(differences)
    samples = sorted(
        sum(differences[index] for index in row) / n for row in policy.bootstrap_indices
    )
    lower = sorted_linear_percentile(samples, policy.alpha / 2)
    upper = sorted_linear_percentile(samples, 1 - policy.alpha / 2)
    observed = abs(sum(differences))
    signs = policy.sign_vectors
    vectors = itertools.product((-1, 1), repeat=n) if signs is None else signs
    extreme = sum(
        abs(sum(sign * difference for sign, difference in zip(row, differences, strict=True)))
        >= observed
        for row in vectors
    )
    total = 2**n if signs is None else len(signs)
    p_value = extreme / total if signs is None else (extreme + 1) / (total + 1)
    return (
        sum(differences) / n,
        {
            "method": "percentile_linear_v1",
            "level": 1 - policy.alpha,
            "low": lower,
            "high": upper,
            "replicates": len(samples),
        },
        {
            "method": "sign_flip_abs_sum_v1",
            "alternative": "two_sided",
            "mode": "exact" if signs is None else "supplied_monte_carlo",
            "extreme": extreme,
            "total": total,
            "p_value": p_value,
            "test_decision": "reject_null" if p_value <= policy.alpha else "retain_null",
        },
    )


def compute_common_paired(data: CommonInput, policy: CommonPolicy) -> dict[str, object]:
    """Compute from validated, owned input and policy records."""
    transitions = {name: 0 for name in ("fail_fail", "fail_pass", "pass_fail", "pass_pass")}
    observed_zero = observed_one = missing_slots = endpoint_slots = 0
    unavailable: Counter[tuple[str, str]] = Counter()
    differences: list[int] = []
    for case in data.cases:
        for arm in (case.baseline, case.candidate):
            if arm.status == "observed":
                observed_zero += arm.value == 0
                observed_one += arm.value == 1
            else:
                missing_slots += arm.status == "missing"
                endpoint_slots += arm.status == "endpoint_failure"
                unavailable[(arm.status, cast(str, arm.reason))] += 1
        if case.baseline.value is not None and case.candidate.value is not None:
            baseline, candidate = case.baseline.value, case.candidate.value
            transition = {
                (0, 0): "fail_fail",
                (0, 1): "fail_pass",
                (1, 0): "pass_fail",
                (1, 1): "pass_pass",
            }[(baseline, candidate)]
            transitions[transition] += 1
            differences.append(candidate - baseline)
    complete = len(differences)
    n = len(data.cases)
    reason = _reason(data, policy, complete)
    effect: float | None = None
    direction: str | None = None
    interval: dict[str, object] | None = None
    test: dict[str, object] | None = None
    if reason is None:
        effect, interval, test = _inference(tuple(differences), policy)
        numerator = transitions["fail_pass"] - transitions["pass_fail"]
        direction = "positive" if numerator > 0 else "negative" if numerator < 0 else "zero"
    return {
        "schema": RESULT_SCHEMA,
        "method": METHOD,
        "state": "measured" if reason is None else "not_measured",
        "reason": reason,
        "stage": data.stage,
        "split": data.split,
        "primary_repeat_index": 0,
        "counts": {
            "planned_cases": n,
            "complete_cases": complete,
            "missing_cases": n - complete,
            "planned_slots": 2 * n,
            "observed_zero_slots": observed_zero,
            "observed_one_slots": observed_one,
            "endpoint_failure_slots": endpoint_slots,
            "missing_slots": missing_slots,
            "additional_repeat_slots_excluded": data.additional_repeat_slots_excluded,
        },
        "transitions": transitions,
        "unavailable_by_reason": [
            {"source_status": status, "reason": reason, "count": count}
            for (status, reason), count in sorted(
                unavailable.items(), key=lambda item: (item[0][0].encode(), item[0][1].encode())
            )
        ],
        "effect": effect,
        "direction": direction,
        "interval": interval,
        "test": test,
        "human_review": "required",
        "merge_authorized": False,
        "execution_authorized": False,
    }


def evaluate_common_paired(input_doc: object, policy_doc: object) -> dict[str, object]:
    """Validate and compute the shared method without granting authority."""
    data = parse_common_input(input_doc)
    policy = parse_common_policy(policy_doc, len(data.cases))
    return compute_common_paired(data, policy)
