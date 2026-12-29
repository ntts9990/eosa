"""Optional common paired statistic over explicitly planned binary cases.

The input is an operator claim or a separately verified exchange projection.
This method leaves the existing paired binary policy and producer gates alone.
"""

from __future__ import annotations

import hashlib
import itertools
import math
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal, cast

from eosa.instrument.evidence._resampling import sign_flip_extremes
from eosa.instrument.evidence.statistics_numbers import MAX_SAFE_INTEGER as MAX_SAFE_INTEGER
from eosa.instrument.evidence.statistics_numbers import checked_integer

INPUT_SCHEMA = "goppi_eosa.paired_binary_common_input.v1"
POLICY_SCHEMA = "goppi_eosa.paired_binary_common_policy.v1"
RESULT_SCHEMA = "goppi_eosa.paired_binary_common_result.v1"
MC_RESULT_SCHEMA = "goppi_eosa.paired_binary_common_result.v2"
REPORT_SCHEMA = "goppi_eosa.paired_binary_common_report.v1"
MC_REPORT_SCHEMA = "goppi_eosa.paired_binary_common_report.v2"
# Only a result with two or more reasons has these versions.
REASONS_RESULT_SCHEMA = "goppi_eosa.paired_binary_common_result.v3"
REASONS_REPORT_SCHEMA = "goppi_eosa.paired_binary_common_report.v3"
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
# Above 12 cases, each case needs the smallest number of bootstrap rows and of sign rows.
MAX_MEASURED_CASES = min(MAX_CASES, MAX_WORK // (2 * MIN_REPLICATES))
EXACT_MAX_CASES = 12
MIN_MEASURED_CASES = 2
MAX_ALPHA = 0.5
DEFAULT_REPLICATES = 5000
# The largest number of cases for which a policy with the default numbers of rows is possible.
MAX_DEFAULT_POLICY_CASES = MAX_WORK // (2 * DEFAULT_REPLICATES)
SEED_BYTES = 32
GENERATOR_ID = "eosa.resample_sha256_counter.v1"
ASSUMPTIONS = (
    "independent_units",
    "sign_flip_invariance",
    "fixed_sample",
    "pre_outcome_uniform_sampling",
)
SIGN_MEMBERS = ("sign_flip_iterations", "sign_vectors")
POLICY_MEMBERS = frozenset(
    {
        "schema",
        "method",
        "alpha",
        "case_order",
        *ASSUMPTIONS,
        "bootstrap_replicates",
        "bootstrap_indices",
        "max_work",
    }
)


class CommonPairedError(ValueError):
    """Invalid input, policy, or reserved work for the common method."""

    def __init__(self, code: str, path: str = "") -> None:
        self.code = code
        self.path = path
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
class InputFacts:
    """What version 2 of the input says about the test. Version 1 has none of these facts."""

    one_means: Literal["pass", "bad_event"]
    # Null if this is not known.
    mixed_order_kept: bool | None
    source: Literal["external", "eosa"]


@dataclass(frozen=True, slots=True)
class CommonInput:
    stage: str
    split: str
    additional_repeat_slots_excluded: int
    cases: tuple[Case, ...]
    facts: InputFacts | None = None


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
    try:
        return checked_integer(value, minimum, maximum)
    except ValueError as exc:
        raise CommonPairedError("INVALID_INTEGER") from exc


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
    try:
        checked_integer(data["primary_repeat_index"], 0, 0)
    except ValueError as exc:
        raise CommonPairedError("INVALID_PRIMARY_REPEAT") from exc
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


def _policy_members(document: object, *, exact: bool) -> dict[str, object]:
    if type(document) is not dict:
        raise CommonPairedError("INVALID_SHAPE")
    data = cast(dict[str, object], document)
    for member in sorted(POLICY_MEMBERS - data.keys()):
        raise CommonPairedError("POLICY_MEMBER_MISSING", f"/{member}")
    for member in SIGN_MEMBERS:
        if exact and member in data:
            raise CommonPairedError("POLICY_SIGN_VECTORS_NOT_ALLOWED_AT_EXACT_LIMIT", f"/{member}")
        if not exact and member not in data:
            raise CommonPairedError("POLICY_SIGN_VECTORS_REQUIRED_ABOVE_EXACT_LIMIT", f"/{member}")
    allowed = POLICY_MEMBERS if exact else POLICY_MEMBERS.union(SIGN_MEMBERS)
    if any(type(member) is not str or member not in allowed for member in data):
        raise CommonPairedError("POLICY_UNKNOWN_MEMBER")
    return data


def _policy_integer(value: object, minimum: int, maximum: int, member: str) -> int:
    try:
        return checked_integer(value, minimum, maximum)
    except ValueError as exc:
        raise CommonPairedError("INVALID_INTEGER", f"/{member}") from exc


def _policy_alpha(raw_alpha: object) -> float:
    if type(raw_alpha) not in (int, float):
        raise CommonPairedError("INVALID_ALPHA", "/alpha")
    try:
        alpha = float(cast(float, raw_alpha))
    except OverflowError as exc:
        raise CommonPairedError("INVALID_ALPHA", "/alpha") from exc
    if (
        not math.isfinite(alpha)
        or not 0 < alpha < MAX_ALPHA
        or alpha / 2 == 0
        or 1 - alpha / 2 == 1
        or 1 - alpha == 1
    ):
        raise CommonPairedError("INVALID_ALPHA", "/alpha")
    return alpha


def _sampling_plan(
    planned_cases: int, replicates: object, sign_iterations: object, max_work: object
) -> tuple[int, int, int]:
    samples = _policy_integer(replicates, MIN_REPLICATES, MAX_REPLICATES, "bootstrap_replicates")
    iterations = (
        2**planned_cases
        if planned_cases <= EXACT_MAX_CASES
        else _policy_integer(
            sign_iterations, MIN_REPLICATES, MAX_REPLICATES, "sign_flip_iterations"
        )
    )
    budget = _policy_integer(max_work, 1, MAX_WORK, "max_work")
    if planned_cases * (samples + iterations) > budget:
        raise CommonPairedError("COMPUTATION_LIMIT_EXCEEDED", "/max_work")
    return samples, iterations, budget


def _policy_matrix(
    value: object, *, member: str, rows: int, planned_cases: int
) -> tuple[tuple[int, ...], ...]:
    path = f"/{member}"
    if type(value) is not list or len(cast(list[object], value)) != rows:
        raise CommonPairedError("POLICY_MATRIX_ROW_COUNT_MISMATCH", path)
    bootstrap = member == "bootstrap_indices"
    length_reason = (
        "BOOTSTRAP_ROW_LENGTH_NOT_PLANNED_CASES"
        if bootstrap
        else "SIGN_ROW_LENGTH_NOT_PLANNED_CASES"
    )
    cell_reason = "INVALID_BOOTSTRAP_INDEX" if bootstrap else "INVALID_SIGN_VECTOR"
    minimum, maximum = (0, planned_cases - 1) if bootstrap else (-1, 1)
    parsed: list[tuple[int, ...]] = []
    for row_index, row in enumerate(cast(list[object], value)):
        if type(row) is not list or len(cast(list[object], row)) != planned_cases:
            raise CommonPairedError(length_reason, f"{path}/{row_index}")
        cells: list[int] = []
        for column, cell in enumerate(cast(list[object], row)):
            try:
                index = checked_integer(cell, minimum, maximum)
            except ValueError as exc:
                raise CommonPairedError(cell_reason, f"{path}/{row_index}/{column}") from exc
            if not bootstrap and index == 0:
                raise CommonPairedError(cell_reason, f"{path}/{row_index}/{column}")
            cells.append(index)
        parsed.append(tuple(cells))
    return tuple(parsed)


def parse_common_policy(document: object, planned_cases: int) -> CommonPolicy:
    """Validate explicit matrices and reserve all sign and bootstrap traversals."""
    if type(planned_cases) is not int or not 1 <= planned_cases <= MAX_CASES:
        raise CommonPairedError("INVALID_PLANNED_CASE_COUNT")
    exact = planned_cases <= EXACT_MAX_CASES
    data = _policy_members(document, exact=exact)
    for member, expected in (
        ("schema", POLICY_SCHEMA),
        ("method", METHOD),
        ("case_order", CASE_ORDER),
    ):
        if data[member] != expected:
            raise CommonPairedError("UNSUPPORTED_POLICY_SCHEMA", f"/{member}")
    alpha = _policy_alpha(data["alpha"])
    assumptions: list[tuple[str, bool]] = []
    for name in ASSUMPTIONS:
        value = data[name]
        if type(value) is not bool:
            raise CommonPairedError("INVALID_ASSUMPTION", f"/{name}")
        assumptions.append((name, value))
    replicates, iterations, max_work = _sampling_plan(
        planned_cases,
        data["bootstrap_replicates"],
        data.get("sign_flip_iterations"),
        data["max_work"],
    )
    bootstrap = _policy_matrix(
        data["bootstrap_indices"],
        member="bootstrap_indices",
        rows=replicates,
        planned_cases=planned_cases,
    )
    signs = (
        None
        if exact
        else _policy_matrix(
            data["sign_vectors"],
            member="sign_vectors",
            rows=iterations,
            planned_cases=planned_cases,
        )
    )
    return CommonPolicy(alpha, tuple(assumptions), bootstrap, signs, max_work)


def _frame(part: bytes) -> bytes:
    return len(part).to_bytes(4, "big") + part


def _sample_matrix(
    seed: bytes,
    member: str,
    rows: int,
    columns: int,
    *,
    population: Sequence[int],
) -> list[list[int]]:
    prefix = _frame(GENERATOR_ID.encode("ascii")) + _frame(seed) + _frame(member.encode("ascii"))
    word_range = 1 << 64
    bound = len(population)
    limit = word_range - word_range % bound
    matrix: list[list[int]] = []
    for row_index in range(rows):
        row: list[int] = []
        row_prefix = prefix + _frame(str(row_index).encode("ascii"))
        for column in range(columns):
            cell_prefix = row_prefix + _frame(str(column).encode("ascii"))
            for attempt in itertools.count():
                word = int.from_bytes(
                    hashlib.sha256(cell_prefix + _frame(str(attempt).encode("ascii"))).digest()[:8],
                    "big",
                )
                if word < limit:
                    row.append(population[word % bound])
                    break
        matrix.append(row)
    return matrix


def generate_common_policy(
    planned_cases: int,
    seed: bytes,
    *,
    replicates: int = DEFAULT_REPLICATES,
    sign_iterations: int | None = None,
    alpha: float = 0.05,
    asserted_assumptions: frozenset[str] = frozenset(),
) -> dict[str, object]:
    """Make a reproducible v1 policy from a case count, explicit seed and assertions."""
    if type(planned_cases) is not int or not 1 <= planned_cases <= MAX_CASES:
        raise CommonPairedError("INVALID_PLANNED_CASE_COUNT")
    if type(seed) is not bytes or len(seed) != SEED_BYTES:
        raise CommonPairedError("INVALID_RESAMPLING_SEED")
    if not asserted_assumptions.issubset(ASSUMPTIONS):
        raise CommonPairedError("INVALID_ASSUMPTION")
    alpha = _policy_alpha(alpha)
    exact = planned_cases <= EXACT_MAX_CASES
    if exact and sign_iterations is not None:
        raise CommonPairedError(
            "POLICY_SIGN_VECTORS_NOT_ALLOWED_AT_EXACT_LIMIT", "/sign_flip_iterations"
        )
    samples, iterations, max_work = _sampling_plan(
        planned_cases,
        replicates,
        DEFAULT_REPLICATES if sign_iterations is None else sign_iterations,
        MAX_WORK,
    )
    result: dict[str, object] = {
        "schema": POLICY_SCHEMA,
        "method": METHOD,
        "case_order": CASE_ORDER,
        "alpha": alpha,
        "bootstrap_replicates": samples,
        "bootstrap_indices": _sample_matrix(
            seed,
            "bootstrap_indices",
            samples,
            planned_cases,
            population=range(planned_cases),
        ),
        "max_work": max_work,
        **{name: name in asserted_assumptions for name in ASSUMPTIONS},
    }
    if not exact:
        result["sign_flip_iterations"] = iterations
        result["sign_vectors"] = _sample_matrix(
            seed,
            "sign_vectors",
            iterations,
            planned_cases,
            population=(-1, 1),
        )
    return result


def monte_carlo_resolution(total: int) -> float:
    """Smallest attainable plus-one p-value for a positive Monte Carlo sample count."""
    return 1 / (total + 1)


def _rank(ordered: Sequence[float], probability: float) -> float:
    position = (len(ordered) - 1) * probability
    low = math.floor(position)
    high = math.ceil(position)
    if low == high:
        return ordered[low]
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def _count_reasons(planned: int, complete: int) -> list[str]:
    """List the reasons that the case counts alone show."""
    return [
        *(["insufficient_cases"] if planned < MIN_MEASURED_CASES else []),
        *(["primary_unavailable"] if complete != planned else []),
    ]


def direction(net: int) -> str:
    return "positive" if net > 0 else "negative" if net < 0 else "zero"


def _inference(
    differences: tuple[int, ...], policy: CommonPolicy
) -> tuple[float, dict[str, object], dict[str, object]]:
    n = len(differences)
    samples = sorted(
        sum(differences[index] for index in row) / n for row in policy.bootstrap_indices
    )
    lower = _rank(samples, policy.alpha / 2)
    upper = _rank(samples, 1 - policy.alpha / 2)
    signs = policy.sign_vectors
    extreme, total = sign_flip_extremes(differences, signs)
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


def _all_reasons(data: CommonInput, policy: CommonPolicy, complete: int) -> list[str]:
    """List every reason that blocks the result. A version 1 result names only the first."""
    return [
        *_count_reasons(len(data.cases), complete),
        *(name + "_unasserted" for name, holds in policy.assumptions if not holds),
    ]


@dataclass(frozen=True, slots=True)
class PairedCounts:
    """What the cases alone give, without an assumption or a resampling policy."""

    planned: int
    differences: tuple[int, ...]
    counts: dict[str, object]
    transitions: dict[str, int]
    unavailable_by_reason: list[dict[str, object]]

    def report(self) -> dict[str, object]:
        return {
            "counts": self.counts,
            "transitions": self.transitions,
            "unavailable_by_reason": self.unavailable_by_reason,
        }


def paired_counts(data: CommonInput) -> PairedCounts:
    """Count the slots, the complete pairs and the reasons of the planned cases."""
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
    return PairedCounts(
        planned=n,
        differences=tuple(differences),
        counts={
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
        transitions=transitions,
        unavailable_by_reason=[
            {"source_status": status, "reason": reason, "count": count}
            for (status, reason), count in sorted(
                unavailable.items(), key=lambda item: (item[0][0].encode(), item[0][1].encode())
            )
        ],
    )


def compute_common_paired(
    data: CommonInput, policy: CommonPolicy, *, include_mc_resolution: bool = False
) -> dict[str, object]:
    """Compute from validated, owned input and policy records."""
    counted = paired_counts(data)
    reasons = _all_reasons(data, policy, len(counted.differences))
    reason = reasons[0] if reasons else None
    effect: float | None = None
    way: str | None = None
    interval: dict[str, object] | None = None
    test: dict[str, object] | None = None
    if reason is None:
        effect, interval, test = _inference(counted.differences, policy)
        if include_mc_resolution and policy.sign_vectors is not None:
            test["smallest_reachable_p"] = monte_carlo_resolution(len(policy.sign_vectors))
        way = direction(sum(counted.differences))
    result: dict[str, object] = {
        "schema": MC_RESULT_SCHEMA
        if test is not None and "smallest_reachable_p" in test
        else RESULT_SCHEMA,
        "method": METHOD,
        "state": "measured" if reason is None else "not_measured",
        "reason": reason,
        "stage": data.stage,
        "split": data.split,
        "primary_repeat_index": 0,
        **counted.report(),
        "effect": effect,
        "direction": way,
        "interval": interval,
        "test": test,
        "human_review": "required",
        "merge_authorized": False,
        "execution_authorized": False,
    }
    if len(reasons) > 1:
        result |= {"schema": REASONS_RESULT_SCHEMA, "reasons": reasons}
    return result


def _slots_consistent(
    counts: Mapping[str, int], moves: Mapping[str, int], unavailable: Sequence[Mapping[str, object]]
) -> bool:
    """Compare the slot totals with the complete pairs and the unavailable groups."""
    missing_cases = counts["missing_cases"]
    changed = moves["fail_pass"] + moves["pass_fail"]
    # Values outside complete pairs: at most one for each incomplete case.
    spare_one = counts["observed_one_slots"] - 2 * moves["pass_pass"] - changed
    spare_zero = counts["observed_zero_slots"] - 2 * moves["fail_fail"] - changed
    groups = [(cast(str, item["source_status"]), cast(str, item["reason"])) for item in unavailable]
    totals: Counter[str] = Counter()
    for (status, _), item in zip(groups, unavailable, strict=True):
        totals[status] += cast(int, item["count"])
    return (
        counts["planned_slots"] == 2 * counts["planned_cases"]
        and counts["complete_cases"] + missing_cases == counts["planned_cases"]
        and counts["complete_cases"] == sum(moves.values())
        and min(spare_one, spare_zero) >= 0
        and spare_one + spare_zero <= missing_cases
        and spare_one + spare_zero + totals.total() == 2 * missing_cases
        and totals["missing"] == counts["missing_slots"]
        and totals["endpoint_failure"] == counts["endpoint_failure_slots"]
        and groups == sorted(set(groups))
        and all(
            reason in (MISSING_REASONS if status == "missing" else ENDPOINT_REASONS)
            for status, reason in groups
        )
    )


def _test_consistent(
    test: Mapping[str, object], level: float, differences: tuple[int, ...]
) -> bool:
    """Check the p-value and its decision; only the exact test can be counted again."""
    extreme, total = test["extreme"], test["total"]
    if type(extreme) is not int or type(total) is not int:
        return False
    if len(differences) <= EXACT_MAX_CASES:
        holds = test["mode"] == "exact" and (extreme, total) == sign_flip_extremes(differences)
        p_value = extreme / total
    else:
        holds = test["mode"] == "supplied_monte_carlo" and extreme <= total
        p_value = (extreme + 1) / (total + 1)
    # The report has 1 - alpha. Rounding keeps this order, so equality permits both decisions.
    confidence = 1 - p_value
    decided = (
        confidence >= level if test["test_decision"] == "reject_null" else confidence <= level
    )
    return holds and test["p_value"] == p_value and decided


def common_result_consistent(result: Mapping[str, object]) -> bool:
    """Tell whether a schema-valid result agrees with its own whole numbers.

    The interval depends on the policy matrix, so this check does not cover its ends.
    """
    counts = cast(Mapping[str, int], result["counts"])
    moves = cast(Mapping[str, int], result["transitions"])
    unavailable = cast(Sequence[Mapping[str, object]], result["unavailable_by_reason"])
    numbers = (*counts.values(), *moves.values(), *(item["count"] for item in unavailable))
    if any(type(number) is not int for number in numbers) or not _slots_consistent(
        counts, moves, unavailable
    ):
        return False
    planned, reason = counts["planned_cases"], result["reason"]
    measured = result["state"] == "measured"
    counted = _count_reasons(planned, counts["complete_cases"])
    if counted or not measured:
        # Version 3 lists two or more reasons. A result of another version has only `reason`.
        named = cast(list[object], result.get("reasons", [reason]))
        others = named[len(counted):]
        return (
            not measured
            and named[:1] == [reason]
            and named[:len(counted)] == counted
            and others == [n for a in ASSUMPTIONS if (n := a + "_unasserted") in others]
        )
    gained, lost = moves["fail_pass"], moves["pass_fail"]
    differences = (1,) * gained + (-1,) * lost + (0,) * (planned - gained - lost)
    level = cast(Mapping[str, float], result["interval"])["level"]
    return (
        reason is None
        and result["effect"] == (gained - lost) / planned
        and result["direction"] == direction(gained - lost)
        and _test_consistent(cast(Mapping[str, object], result["test"]), level, differences)
    )


def evaluate_common_paired(
    input_doc: object, policy_doc: object, *, include_mc_resolution: bool = False
) -> dict[str, object]:
    """Validate and compute the shared method without granting authority."""
    data = parse_common_input(input_doc)
    policy = parse_common_policy(policy_doc, len(data.cases))
    return compute_common_paired(data, policy, include_mc_resolution=include_mc_resolution)
