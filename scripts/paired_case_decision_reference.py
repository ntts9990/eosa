"""Write the reference samples of the paired case decision rule.

This is a separate calculation from `docs/contract/PAIRED_CASE_DECISION_V1.md`. It uses only
the Python standard library, and it does not import eosa. It finds each largest probability
with a fine search over the family of truths, not with a bound. It then calculates the
probability of the found truth again, from the single results, with 50-digit arithmetic.
Run it from the repository root:

    python scripts/paired_case_decision_reference.py --jobs 3 > samples.json

A full run takes more than one hour. `--cache FILE` keeps the finished entries, so that a
second run is short. `--partial` writes only the entries that the cache has.
The committed file is `fixtures/conformance/paired-case-decision-v1/samples.json`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from collections.abc import Callable, Iterator
from concurrent.futures import ProcessPoolExecutor
from decimal import Decimal, localcontext
from functools import cache
from pathlib import Path
from typing import Any

DIGITS = 50
RULE = "goppi_eosa.paired_case_decision.v1"
METHOD = "tango_score_case_table.v1"
TABLE_SCHEMA = "goppi_eosa.paired_case_decision_table.v1"
# The stage is a member of the table in a record, so the digest changes with it.
STAGE = "held_out"
MAX_CASES = 200
TIE = Decimal("1e-9")
OUTWARD = Decimal("1e-9")
STEP = Decimal("0.001")
TOLERANCE = 1e-10
# A searched value nearer than this to the error is calculated again with 50 digits.
NEAR = Decimal("1e-7")
GRID = 240
NEAR_END = 30
REFINED = 10
GOLDEN = (math.sqrt(5) - 1) / 2
HALF = Decimal("0.5")

type Table = list[list[float]]
# A truth of the family: varying cases, direction of the other cases, their probability.
type Member = tuple[int, int, float]


def statistic(cases: int, improved: int, worse: int, threshold: Decimal) -> Decimal:
    """Give the score statistic of Tango (1998) for `difference = threshold`."""
    if threshold < 0:
        return -statistic(cases, worse, improved, -threshold)
    middle = -improved - worse + (2 * cases - improved + worse) * threshold
    root = (middle * middle + 8 * cases * worse * threshold * (1 - threshold)).sqrt()
    variance = (root - middle) / 2 + cases * threshold * (1 - threshold)
    if variance == 0:
        return Decimal(0)
    return (improved - worse - cases * threshold) / variance.sqrt()


@cache
def order(cases: int, threshold: Decimal) -> list[tuple[Decimal, int, int]]:
    """List all results, the most favorable first."""
    rows = [
        (statistic(cases, improved, worse, threshold), improved, worse)
        for improved in range(cases + 1)
        for worse in range(cases + 1 - improved)
    ]
    return sorted(rows, key=lambda row: (-row[0], -row[1], row[2]))


class Region:
    """The results that are at least as favorable as one statistic value."""

    def __init__(self, cases: int, threshold: Decimal, value: Decimal) -> None:
        self.cases = cases
        self.by_worse: Table = [[0.0] * (cases + 1 - worse) for worse in range(cases + 1)]
        self.by_improved: Table = [[0.0] * (cases + 1 - count) for count in range(cases + 1)]
        for score, improved, worse in order(cases, threshold):
            if score < value - TIE:
                break
            self.by_worse[worse][improved] = 1.0
            self.by_improved[improved][worse] = 1.0


@cache
def _choose(total: int) -> list[float]:
    return [float(math.comb(total, count)) for count in range(total + 1)]


def _binomial(total: int, rate: float) -> list[float]:
    rest = 1 - rate
    return [
        chosen * rate**count * rest ** (total - count)
        for count, chosen in enumerate(_choose(total))
    ]


def _span(cases: int, varying: int, mean: float, sign: int) -> tuple[float, float] | None:
    """Give the range of the one-direction probability for one count of varying cases."""
    others = cases - varying
    if varying == 0:
        return (abs(mean), abs(mean)) if sign * mean > 0 or (mean == 0 and sign > 0) else None
    if others == 0:
        return (0.0, 0.0) if sign > 0 else None
    ends = sorted(sign * (cases * mean + side * varying) / others for side in (-1, 1))
    low, high = max(0.0, ends[0]), min(1.0, ends[1])
    if low > high or (sign < 0 and high <= 0):
        return None
    return low, high


def _rate(cases: int, varying: int, mean: float, sign: int, chance: float) -> float:
    if varying == 0:
        return 0.5
    rate = 0.5 + (cases * mean - sign * (cases - varying) * chance) / (2 * varying)
    return min(1.0, max(0.0, rate))


class Family:
    """The truths with one count of varying cases and one direction of the other cases.

    Each varying case improves or gets worse. Row `count` of the matrix is for `count`
    improved varying cases. The column is the number of other cases that changed.
    """

    def __init__(self, region: Region, varying: int, sign: int) -> None:
        self.cases, self.varying, self.sign = region.cases, varying, sign
        others = region.cases - varying
        if sign > 0:
            self.matrix = [
                region.by_worse[varying - improved][improved : improved + others + 1]
                for improved in range(varying + 1)
            ]
        else:
            self.matrix = [
                region.by_improved[improved][varying - improved : varying - improved + others + 1]
                for improved in range(varying + 1)
            ]

    def value(self, mean: float, chance: float) -> float:
        rate = _rate(self.cases, self.varying, mean, self.sign, chance)
        others = _binomial(self.cases - self.varying, chance)
        weights = _binomial(self.varying, rate)
        return math.fsum(
            weight * math.sumprod(row, others)
            for weight, row in zip(weights, self.matrix, strict=True)
            if weight
        )


def _points(low: float, high: float) -> list[float]:
    """Give a grid with more points near the two ends."""
    if high <= low:
        return [low]
    width = high - low
    points = {low + width * step / GRID for step in range(GRID + 1)}
    for power in range(2, NEAR_END):
        points.add(low + width / 2**power)
        points.add(high - width / 2**power)
    return sorted(points)


def _climb(function: Callable[[float], float], low: float, high: float) -> tuple[float, float]:
    """Find a local maximum between two grid points with a golden-section search."""
    left, right = high - GOLDEN * (high - low), low + GOLDEN * (high - low)
    at_left, at_right = function(left), function(right)
    for _ in range(90):
        if at_left < at_right:
            low, left, at_left = left, right, at_right
            right = low + GOLDEN * (high - low)
            at_right = function(right)
        else:
            high, right, at_right = right, left, at_left
            left = high - GOLDEN * (high - low)
            at_left = function(left)
    return (at_left, left) if at_left >= at_right else (at_right, right)


def search(region: Region, mean: float, stop: float | None = None) -> tuple[float, Member]:
    """Find the largest probability of the region over the family, with a fine search.

    With `stop`, the search ends at the first grid value above `stop`.
    """
    families: dict[tuple[int, int], Family] = {}
    found: list[tuple[float, int, int, float, float, float]] = []
    for varying in range(region.cases + 1):
        for sign in (1, -1):
            span = _span(region.cases, varying, mean, sign)
            if span is None:
                continue
            family = families[varying, sign] = Family(region, varying, sign)
            points = _points(*span)
            values = [family.value(mean, point) for point in points]
            for index in sorted(range(len(points)), key=values.__getitem__)[-2:]:
                left, right = points[max(index - 1, 0)], points[min(index + 1, len(points) - 1)]
                found.append((values[index], varying, sign, points[index], left, right))
            if stop is not None and found[-1][0] > stop:
                return found[-1][0], found[-1][1:4]
    found.sort(reverse=True)
    best, member = found[0][0], found[0][1:4]
    for _, varying, sign, _, left, right in found[:REFINED]:
        family = families[varying, sign]
        if right > left:
            value, point = _climb(lambda chance: family.value(mean, chance), left, right)  # noqa: B023
            if value > best:
                best, member = value, (varying, sign, point)
    return best, member


def _power(base: Decimal, exponent: int) -> Decimal:
    """Give the power, with 1 for the exponent 0 also when the base is 0."""
    return Decimal(1) if exponent == 0 else base**exponent


def _exact_chance(cases: int, member: Member, mean: Decimal) -> Decimal:
    """Move the found probability into the exact range, where rounding put it outside."""
    varying, sign, chance = member
    others = cases - varying
    if varying == 0:
        return abs(mean)
    if others == 0:
        return Decimal(0)
    ends = sorted(sign * (cases * mean + side * varying) / others for side in (-1, 1))
    return min(max(Decimal(chance), ends[0], Decimal(0)), ends[1], Decimal(1))


def exact(region: Region, mean: Decimal, member: Member) -> Decimal:
    """Add the probabilities of the single results of the region, for one truth."""
    varying, sign, _ = member
    cases, others = region.cases, region.cases - varying
    chance = _exact_chance(cases, member, mean)
    rate = HALF if varying == 0 else HALF + (cases * mean - sign * others * chance) / (2 * varying)
    other = [
        math.comb(others, count) * _power(chance, count) * _power(1 - chance, others - count)
        for count in range(others + 1)
    ]
    total = Decimal(0)
    for improved in range(varying + 1):
        worse = varying - improved
        weight = math.comb(varying, improved) * _power(rate, improved) * _power(1 - rate, worse)
        if sign > 0:
            inside = region.by_worse[worse][improved : improved + others + 1]
        else:
            inside = region.by_improved[improved][worse : worse + others + 1]
        total += weight * sum(
            (share for share, member_of in zip(other, inside, strict=True) if member_of),
            Decimal(0),
        )
    return total


def probability(region: Region, mean: Decimal) -> tuple[Decimal, Member]:
    """Give the largest probability of the region, before the outward step."""
    _, member = search(region, float(mean))
    return exact(region, mean, member), member


def _accepts(region: Region, mean: Decimal, error: Decimal, value: float, member: Member) -> bool:
    """Tell if the probability of one truth, moved outward, is at most the error."""
    rounded = Decimal(value) + OUTWARD
    if abs(rounded - error) < NEAR:
        rounded = exact(region, mean, member) + OUTWARD
    return rounded <= error


def is_above(region: Region, mean: Decimal, error: Decimal) -> tuple[bool, Member]:
    """Tell if no truth of the family gives the region a probability above the error."""
    value, member = search(region, float(mean), float(error + 10 * NEAR))
    return _accepts(region, mean, error, value, member), member


def smallest_improved(cases: int, threshold: Decimal, error: Decimal) -> list[int | None]:
    """For each count of worse cases, give the smallest improved count that is above.

    A truth that refuses one result is tried first on the other results, because one
    truth is quicker than a full search. The answer for each result does not change.
    """
    rows = order(cases, threshold)
    mean = float(threshold)
    truths: list[Member] = []

    def refused(index: int) -> bool:
        region = Region(cases, threshold, rows[index][0])
        return any(
            not _accepts(
                region, threshold, error, Family(region, *member[:2]).value(mean, member[2]), member
            )
            for member in truths
        )

    last = len(rows) - 1
    while last >= 0:
        inside, outside = -1, last + 1
        while outside - inside > 1:
            middle = (inside + outside) // 2
            inside, outside = (inside, middle) if refused(middle) else (middle, outside)
        last = inside
        if last < 0:
            break
        above, member = is_above(Region(cases, threshold, rows[last][0]), threshold, error)
        if above:
            break
        truths.append(member)
        last -= 1
    table: list[int | None] = [None] * (cases + 1)
    for _, improved, worse in rows[: last + 1]:
        known = table[worse]
        table[worse] = improved if known is None else min(known, improved)
    return table


def canonical(number: Decimal) -> str:
    """Write a decimal number without an exponent and without zeros at the end."""
    text = format(number.normalize(), "f")
    return "0" if text in ("-0", "0") else text


def required_improved(table: list[int | None]) -> list[int]:
    """Give the table without the places that no result can reach.

    The short form has one meaning only if the needed count never falls, and if no
    place with a number comes after a place without one.
    """
    reached = [needed for needed in table if needed is not None]
    if table[: len(reached)] != reached or sorted(reached) != reached:
        raise ValueError("the table does not have the short form")
    return reached


def table_record(cases: int, threshold: Decimal, error: Decimal, table: list[int | None]) -> Any:
    """Give the table in the form of a record, with its digest."""
    record = {
        "schema": TABLE_SCHEMA,
        "stage": STAGE,
        "planned_cases": cases,
        "alpha": canonical(error),
        "threshold": canonical(threshold),
        "required_improved": required_improved(table),
    }
    text = json.dumps(record, sort_keys=True, separators=(",", ":"))
    return record | {"digest": "sha256:" + hashlib.sha256(text.encode()).hexdigest()}


def lower_limit(region: Region, threshold: Decimal, error: Decimal) -> Decimal:
    """Find the largest threshold on the grid that the fixed region is above."""

    def above(steps: int) -> bool:
        return is_above(region, threshold + steps * STEP, error)[0]

    low = -int((threshold + 1) / STEP) - 1
    high = int((1 - threshold) / STEP) + 1
    while threshold + (low + 1) * STEP <= -1:
        low += 1
    while threshold + (high - 1) * STEP >= 1:
        high -= 1
    if above(0):
        low = 0
    else:
        high = 0
    while high - low > 1:
        middle = (low + high) // 2
        low, high = (middle, high) if above(middle) else (low, middle)
    return max(Decimal(-1), threshold + low * STEP)


def _number(value: Decimal) -> float:
    return float(f"{value:.17e}")


def decide(given: dict[str, Any], limit: bool) -> dict[str, Any]:
    """Follow the steps of the contract for one result."""
    cases, improved, worse = given["cases"], given["improved"], given["worsened"]
    threshold, error = Decimal(given["threshold"]), Decimal(given["error_per_direction"])
    score = statistic(cases, improved, worse, threshold)
    expected: dict[str, Any] = {
        "method": METHOD,
        "state": "withheld",
        "reason": "independence_not_declared",
        "statistic": _number(score),
        "probability": None,
    }
    if given["cases_independent"] is not True:
        return expected
    region = Region(cases, threshold, score)
    value, member = probability(region, threshold)
    rounded = min(Decimal(1), value + OUTWARD)
    best = Region(cases, threshold, statistic(cases, cases, 0, threshold))
    expected["probability"] = _number(rounded)
    if rounded <= error:
        expected["state"], expected["reason"] = "above", None
    elif is_above(best, threshold, error)[0]:
        expected["reason"] = "not_enough_improved_cases"
    else:
        expected["reason"] = "too_few_cases"
    if limit:
        expected["lower_limit"] = canonical(lower_limit(region, threshold, error))
    varying, sign, _ = member
    change = Decimal(sign) * _exact_chance(cases, member, threshold)
    return expected | {
        "worst_truth": {"varying_cases": varying, "other_cases_change": _number(change)}
    }


# A slot with one of these reasons counts as a failure of its arm, also if its answer
# is right. Each other outcome that is not `pass` or `fail` is a missing outcome.
FAILED_SLOT_REASONS = ("agent_timeout", "agent_budget", "agent_answer", "agent_build")


def passes(outcome: str, when_missing: bool) -> bool:
    """Tell how one slot counts. `when_missing` is the value of a missing outcome."""
    if outcome in ("pass", "fail", *FAILED_SLOT_REASONS):
        return outcome == "pass"
    return when_missing


def count(cases: int, outcomes: list[dict[str, Any]], failed_as_missing: bool) -> tuple[int, int]:
    """Give the improved and the worsened count for the recorded outcomes.

    A missing candidate outcome counts as a failure. A missing baseline outcome counts
    as a pass.
    """
    improved = worse = recorded = 0
    for row in outcomes:
        failed = row["baseline"] in FAILED_SLOT_REASONS
        baseline = True if failed and failed_as_missing else passes(row["baseline"], True)
        candidate = passes(row["candidate"], False)
        improved += row["count"] * (candidate and not baseline)
        worse += row["count"] * (baseline and not candidate)
        recorded += row["count"]
    # A planned case with no record has two missing outcomes.
    return improved, worse + cases - recorded


def decide_outcomes(given: dict[str, Any]) -> dict[str, Any]:
    """Count the cases, decide, and decide again with each failed baseline slot as missing."""
    cases, outcomes = given["cases"], given["outcomes"]
    threshold, error = Decimal(given["threshold"]), Decimal(given["error_per_direction"])
    reasons = {
        reason: sum(row["count"] for row in outcomes if row["baseline"] == reason)
        for reason in FAILED_SLOT_REASONS
    }
    table = smallest_improved(cases, threshold, error)

    def state(counts: tuple[int, int]) -> str:
        needed = table[counts[1]]
        return "above" if needed is not None and counts[0] >= needed else "withheld"

    first, second = count(cases, outcomes, False), count(cases, outcomes, True)
    expected: dict[str, Any] = {
        "method": METHOD,
        "improved": first[0],
        "worsened": first[1],
        "failed_baseline_slots": sum(reasons.values()),
        "failed_baseline_slots_by_reason": reasons,
        "improved_with_failed_baseline_missing": second[0],
        "worsened_with_failed_baseline_missing": second[1],
        "state": "withheld",
        "reason": "independence_not_declared",
        "state_with_failed_baseline_missing": None,
        "baseline_failure_notice": False,
    }
    if given["cases_independent"] is not True:
        return expected
    expected["state"] = state(first)
    if expected["state"] == "above":
        expected["reason"] = None
        if sum(reasons.values()):
            expected["state_with_failed_baseline_missing"] = state(second)
            expected["baseline_failure_notice"] = state(second) != "above"
    else:
        expected["reason"] = "too_few_cases" if table[0] is None else "not_enough_improved_cases"
    return expected


def chance_of_above(table: list[int | None], improve: Decimal, worsen: Decimal) -> Decimal:
    """Add the probabilities of the results that are above, for equal cases."""
    cases = len(table) - 1
    same = 1 - improve - worsen
    total = Decimal(0)
    for worse, needed in enumerate(table):
        if needed is None:
            continue
        for improved in range(needed, cases - worse + 1):
            ways = math.comb(cases, improved) * math.comb(cases - improved, worse)
            rest = cases - improved - worse
            total += ways * _power(improve, improved) * _power(worsen, worse) * _power(same, rest)
    return total


type Sample = tuple[str, str, dict[str, Any], bool]

SIZES = (6, 8, 10, 12, 14, 16, 20, 23, 30, 43, 50, 100, 200)
TABLE_THRESHOLDS = ("0.05", "0.1")
# More tables for a threshold of zero and for a margin below zero, up to this case count.
MORE_THRESHOLDS = ("0", "-0.05")
MORE_SIZE = 60
ERROR = "0.05"
# A sample with more cases has no displayed lower limit, because that search is slow.
LIMIT_SIZE = 100
PLANNING_SIZES = (5, 12, 20, 50, 100, 200)


def _given(  # noqa: PLR0913
    cases: int,
    improved: int,
    worse: int,
    threshold: str = "0.05",
    error: str = ERROR,
    *,
    independent: bool | None = True,
) -> dict[str, Any]:
    return {
        "cases": cases,
        "improved": improved,
        "worsened": worse,
        "threshold": threshold,
        "error_per_direction": error,
        "cases_independent": independent,
    }


def _special() -> Iterator[Sample]:
    yield "no-change-20", "No case changes.", _given(20, 0, 0), True
    yield (
        "no-change-zero",
        "No case changes, and the threshold is 0. The statistic is 0.",
        _given(20, 0, 0, "0"),
        True,
    )
    text = "No case changes. The threshold is a margin of 0.05 below zero."
    for cases in (40, 62, 63, 100):
        yield f"no-change-margin-{cases}", text, _given(cases, 0, 0, "-0.05"), True
    text = (
        "The largest probability is at a truth in which the other cases get worse with a "
        "probability between 0 and 1. A family without these truths gives a value below the "
        "error here. The result is withheld."
    )
    yield "one-direction-cases-16-3-0", text, _given(16, 3, 0, "-0.05"), True
    for cases in (3, 4, 5, 6):
        yield f"all-improved-{cases}", "Each case improves.", _given(cases, cases, 0), True
    yield "all-worse-12", "Each case gets worse.", _given(12, 0, 12), True
    yield "all-worse-margin-12", "Each case gets worse.", _given(12, 0, 12, "-0.1"), True
    for name, improved, worse in (("improved", 1, 0), ("same", 0, 0), ("worse", 0, 1)):
        for threshold in ("0.05", "0", "-0.05"):
            text = f"One case. It is {name}."
            yield f"one-case-{name}-{threshold}", text, _given(1, improved, worse, threshold), True
    text = "One improved case. The largest probability is (1 + t) / 2, and 2e - 1 is -0.9."
    for threshold in ("-0.95", "-0.900001", "-0.9", "-0.899999"):
        yield f"one-case-improved-{threshold}", text, _given(1, 1, 0, threshold), True
    text = "One case that is the same. For a threshold below zero the largest probability is 1 + t."
    for threshold in ("-0.96", "-0.95"):
        yield f"one-case-same-{threshold}", text, _given(1, 0, 0, threshold), True
    for improved in (7, 8, 9):
        yield f"zero-12-{improved}-2", "Threshold 0.", _given(12, improved, 2, "0"), True
    text = "Threshold 0. The results (15, 3) and (8, 0) have equal statistics, and one probability."
    yield "equal-statistics-20-15-3", text, _given(20, 15, 3, "0"), True
    yield "equal-statistics-20-8-0", text, _given(20, 8, 0, "0"), True
    for worse in (3, 6):
        text = "A margin of 0.1 below zero."
        yield f"margin-50-3-{worse}", text, _given(50, 3, worse, "-0.1"), True
    text = "The arms are exchanged to ask if the candidate is worse: 9 cases got worse."
    yield "exchanged-30-9-1", text, _given(30, 9, 1, "0"), True
    text = "Zeros at the end of the threshold and the error. The values are 0.05."
    yield "zeros-at-the-end-20-6", text, _given(20, 6, 0, "0.050", "0.0500"), True
    text = "Independent cases are not declared."
    yield "independence-false", text, _given(20, 9, 0, independent=False), False
    yield "independence-unknown", text, _given(20, 9, 0, independent=None), False


def _levels() -> Iterator[Sample]:
    for error in ("0.025", "0.0125", "0.01", "0.005"):
        for cases, improved in ((20, 7), (20, 8), (50, 9), (50, 10), (50, 11), (100, 13)):
            text = f"A share of the error: {error} for each direction."
            name = f"level-{error}-{cases}-{improved}"
            yield name, text, _given(cases, improved, 0, error=error), cases <= LIMIT_SIZE // 2


def _limits() -> Iterator[Sample]:
    """Give results that are above at one registered threshold and not at a smaller one."""
    text = "The displayed limit uses the order of this registered threshold for all thresholds."
    rows = (
        (17, 12, 4, ("0", "0.005")),
        (20, 13, 4, ("0.05", "0.055")),
        (23, 13, 4, ("0.045", "0.05")),
        (28, 17, 2, ("0.24", "0.245")),
    )
    for cases, improved, worse, thresholds in rows:
        for threshold in thresholds:
            name = f"limit-{cases}-{improved}-{worse}-at-{threshold}"
            yield name, text, _given(cases, improved, worse, threshold), True


def _edges() -> Iterator[Sample]:
    """Put the largest probability next to the error, where the outward rounding decides.

    All 15 cases improve, so the largest probability is ((1 + t) / 2)^15. A step of
    0.000001 in the threshold moves it by 4.6e-10. The error is 0.000031.
    """
    rows = (
        ("under", "0.001043", "4.7e-10 below the error minus 1e-9. The result is above."),
        ("inside", "0.001045", "4.6e-10 above the error minus 1e-9, and below the error."),
    )
    for name, threshold, text in rows:
        text = "The largest probability is " + text
        yield f"edge-15-{name}", text, _given(15, 15, 0, threshold, "0.000031"), True


def _boundaries(tables: dict[tuple[int, str], list[int | None]]) -> Iterator[Sample]:
    for cases in SIZES:
        table = tables[cases, "0.05"]
        for worse in (0, 1):
            first = table[worse]
            if first is None:
                continue
            for improved, word in (
                (first, "smallest count that is above"),
                (first - 1, "one fewer"),
            ):
                name = f"boundary-{cases}-{improved}-{worse}"
                text = f"{cases} cases, {worse} worse: the {word}."
                yield name, text, _given(cases, improved, worse), cases <= LIMIT_SIZE


def _rows(*rows: str) -> list[dict[str, Any]]:
    """Read rows of the form `baseline candidate count`."""
    return [
        {"baseline": baseline, "candidate": candidate, "count": int(number)}
        for baseline, candidate, number in (row.split() for row in rows)
    ]


# Each row: name, description, planned cases, and the recorded outcomes.
# The table for 20 cases at the threshold 0.05 starts with 6, 8, 10.
OUTCOMES: tuple[tuple[str, str, int, list[dict[str, Any]]], ...] = (
    (
        "no-failed-slot",
        "No slot failed. There is no second calculation.",
        20,
        _rows("fail pass 8", "pass pass 10", "fail fail 2"),
    ),
    (
        "timeout-improved-notice",
        "Three improved cases have a baseline slot that reached its time limit. "
        "Without them, 4 improved cases stay.",
        20,
        _rows("agent_timeout pass 3", "fail pass 4", "pass pass 13"),
    ),
    (
        "timeout-improved-no-notice",
        "One improved case has a baseline slot that reached its time limit. "
        "Without it, 7 improved cases stay.",
        20,
        _rows("agent_timeout pass 1", "fail pass 7", "pass pass 12"),
    ),
    (
        "budget-both-failed-notice",
        "The two versions failed one case, and its baseline slot used up its budget. "
        "As missing, the case is worsened, and 7 improved cases are not sufficient.",
        20,
        _rows("agent_budget fail 1", "fail pass 7", "pass pass 12"),
    ),
    (
        "budget-both-failed-no-notice",
        "The two versions failed one case, and its baseline slot used up its budget. "
        "As missing, the case is worsened, and 8 improved cases are sufficient.",
        20,
        _rows("agent_budget fail 1", "fail pass 8", "pass pass 11"),
    ),
    (
        "answer-two-kinds-notice",
        "A baseline slot gave no answer on an improved case and on a case that the two "
        "versions failed.",
        20,
        _rows(
            "agent_answer pass 1",
            "agent_answer fail 1",
            "fail pass 7",
            "pass pass 11",
        ),
    ),
    (
        "answer-two-kinds-no-notice",
        "A baseline slot gave no answer on an improved case and on a case that the two "
        "versions failed.",
        20,
        _rows(
            "agent_answer pass 1",
            "agent_answer fail 1",
            "fail pass 8",
            "pass pass 10",
        ),
    ),
    (
        "build-improved-notice",
        "The build of two baseline slots failed, on improved cases.",
        20,
        _rows("agent_build pass 2", "fail pass 5", "pass pass 13"),
    ),
    (
        "build-improved-no-notice",
        "The build of two baseline slots failed, on improved cases.",
        20,
        _rows("agent_build pass 2", "fail pass 6", "pass pass 12"),
    ),
    (
        "several-reasons-notice",
        "Four failed baseline slots with four reasons. "
        "The second calculation has 9 improved and 2 worsened cases.",
        20,
        _rows(
            "agent_timeout pass 1",
            "agent_build pass 1",
            "agent_budget fail 1",
            "agent_answer fail 1",
            "fail pass 9",
            "pass pass 7",
        ),
    ),
    (
        "several-reasons-no-notice",
        "Three failed baseline slots. The second calculation has 10 improved and 1 worsened case.",
        20,
        _rows(
            "agent_timeout pass 2",
            "agent_budget fail 1",
            "fail pass 10",
            "pass pass 7",
        ),
    ),
    (
        "first-withheld",
        "The first result is withheld. A second calculation is not necessary.",
        20,
        _rows("agent_timeout pass 2", "fail pass 3", "pass pass 15"),
    ),
    (
        "two-arms-failed-notice",
        "The two slots of one case failed. As missing, the baseline slot is a pass, "
        "and the case is worsened.",
        20,
        _rows("agent_timeout agent_timeout 1", "fail pass 7", "pass pass 12"),
    ),
    (
        "two-arms-failed-no-notice",
        "The two slots of one case failed. As missing, the baseline slot is a pass, "
        "and the case is worsened.",
        20,
        _rows("agent_build agent_build 1", "fail pass 8", "pass pass 11"),
    ),
    (
        "candidate-failed-only",
        "A failed candidate slot is a failure in each calculation. There is no notice for it.",
        20,
        _rows("pass agent_timeout 1", "fail pass 8", "pass pass 11"),
    ),
    (
        "failed-baseline-missing-candidate",
        "A failed baseline slot with a missing candidate outcome.",
        20,
        _rows("agent_budget missing 1", "fail pass 7", "pass pass 12"),
    ),
    (
        "reason-outside-the-list",
        "Three baseline slots have a reason that is not in the list. They are missing outcomes "
        "and count as passes. There is no second calculation.",
        20,
        _rows("infrastructure pass 3", "fail pass 6", "pass pass 11"),
    ),
    (
        "reason-outside-the-list-candidate",
        "A candidate slot has a reason that is not in the list. It is a missing outcome "
        "and counts as a failure.",
        20,
        _rows("pass not_started 1", "fail pass 8", "pass pass 11"),
    ),
    (
        "unplanned-image",
        "In six baseline slots the model opened an image itself, the plan did not say that it "
        "accepts images, and the answer is wrong. The reason is not in the list, so these slots "
        "count as passes. As failures, they would give 6 improved cases, and that is sufficient.",
        20,
        _rows("unplanned_image pass 6", "pass pass 14"),
    ),
    (
        "missing",
        "Each kind of missing outcome one time. Three cases count as worsened.",
        20,
        _rows(
            "pass missing 1",
            "fail missing 1",
            "missing pass 1",
            "missing fail 1",
            "missing missing 1",
            "fail pass 12",
            "pass pass 3",
        ),
    ),
    (
        "no-record",
        "Two planned cases have no record. They count as worsened.",
        20,
        _rows("fail pass 10", "pass pass 8"),
    ),
    (
        "each-pair",
        "Each pair of seven outcomes one time, and 12 improved cases.",
        70,
        _rows(
            *(
                f"{baseline} {candidate} 1"
                for baseline in ("pass", "fail", *FAILED_SLOT_REASONS, "missing")
                for candidate in ("pass", "fail", *FAILED_SLOT_REASONS, "missing")
            ),
            "fail pass 12",
            "pass pass 9",
        ),
    ),
)


def _outcomes() -> Iterator[tuple[str, str, dict[str, Any]]]:
    def given(cases: int, rows: list[dict[str, Any]], independent: bool | None = True) -> Any:
        return {
            "cases": cases,
            "outcomes": rows,
            "threshold": "0.05",
            "error_per_direction": ERROR,
            "cases_independent": independent,
        }

    for name, text, cases, rows in OUTCOMES:
        yield name, text, given(cases, rows)
    text = "Independent cases are not declared. There is no second calculation."
    rows = _rows("agent_timeout pass 3", "fail pass 9", "pass pass 8")
    yield "failed-not-independent", text, given(20, rows, None)


# Each of these texts is refused as a threshold or as an error. No result is calculated.
REFUSED = (
    ("refused-threshold-minus-zero", "threshold", "-0", "A zero with a minus sign."),
    ("refused-threshold-minus-zero-point", "threshold", "-0.0", "A zero with a minus sign."),
    ("refused-threshold-plus-sign", "threshold", "+0.05", "A plus sign."),
    ("refused-threshold-no-integer-part", "threshold", ".05", "No digit before the point."),
    ("refused-threshold-exponent", "threshold", "5e-2", "An exponent."),
    ("refused-threshold-leading-zero", "threshold", "00.05", "A zero before the integer part."),
    (
        "refused-threshold-leading-zero-integer",
        "threshold",
        "01",
        "A zero before the integer part.",
    ),
    ("refused-threshold-no-fraction", "threshold", "0.", "A point with no digit after it."),
    ("refused-threshold-seven-digits", "threshold", "0.0500000", "Seven digits after the point."),
    ("refused-threshold-space", "threshold", " 0.05", "A space."),
    ("refused-threshold-comma", "threshold", "0,05", "A comma."),
    ("refused-threshold-empty", "threshold", "", "No character."),
    ("refused-threshold-number", "threshold", 0.05, "A JSON number, not a string."),
    ("refused-threshold-one", "threshold", "1", "The threshold is not below 1."),
    ("refused-threshold-minus-one", "threshold", "-1", "The threshold is not above -1."),
    ("refused-error-zero", "error_per_direction", "0", "The error is not above 0."),
    ("refused-error-large", "error_per_direction", "0.050001", "The error is above 0.05."),
    ("refused-error-plus-sign", "error_per_direction", "+0.05", "A plus sign."),
    ("refused-error-exponent", "error_per_direction", "5e-2", "An exponent."),
    ("refused-error-number", "error_per_direction", 0.05, "A JSON number, not a string."),
)


def _refused() -> list[dict[str, Any]]:
    return [
        {"name": name, "description": text, "input": _given(20, 9, 0) | {field: value}}
        for name, field, value, text in REFUSED
    ]


def _table_entry(key: tuple[int, str]) -> dict[str, Any]:
    cases, threshold = key
    with localcontext() as context:
        context.prec = DIGITS
        table = smallest_improved(cases, Decimal(threshold), Decimal(ERROR))
    return {"cases": cases, "threshold": threshold, "smallest_improved": table}


def _sample_entry(sample: Sample) -> dict[str, Any]:
    name, description, given, limit = sample
    with localcontext() as context:
        context.prec = DIGITS
        expected = decide(given, limit)
    return {"name": name, "description": description, "input": given, "expected": expected}


def _outcome_entry(sample: tuple[str, str, dict[str, Any]]) -> dict[str, Any]:
    name, description, given = sample
    with localcontext() as context:
        context.prec = DIGITS
        expected = decide_outcomes(given)
    return {"name": name, "description": description, "input": given, "expected": expected}


def _planning(tables: dict[tuple[int, str], list[int | None]]) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    with localcontext() as context:
        context.prec = DIGITS
        for cases in PLANNING_SIZES:
            for improve, worsen in (("0.3", "0.05"), ("0.2", "0.05"), ("0.05", "0.05")):
                table = tables[cases, "0.05"]
                chance = chance_of_above(table, Decimal(improve), Decimal(worsen))
                entries.append(
                    {
                        "name": f"planning-{cases}-{improve}-{worsen}",
                        "description": (
                            f"{cases} equal cases. Each improves with the probability {improve} "
                            f"and gets worse with the probability {worsen}."
                        ),
                        "input": {
                            "cases": cases,
                            "threshold": "0.05",
                            "error_per_direction": ERROR,
                            "improve": improve,
                            "worsen": worsen,
                        },
                        "expected": {
                            "required_improved_without_worsened": table[0],
                            "chance_of_above": _number(chance),
                        },
                    }
                )
    return entries


type Work = tuple[str, Callable[[Any], Any], Any]


class Store:
    """Keep finished entries in a file, so that a second run does not repeat them."""

    def __init__(self, path: Path | None, partial: bool) -> None:
        self.path, self.partial = path, partial
        self.done: dict[str, Any] = {}
        if path is not None and path.exists():
            self.done = json.loads(path.read_text())

    def run(self, jobs: int, items: list[Work]) -> dict[str, Any]:
        """Give the entries by name. A partial run calculates nothing."""
        missing = [] if self.partial else [item for item in items if item[0] not in self.done]
        with ProcessPoolExecutor(jobs) as pool:
            futures = [
                (key, pool.submit(function, argument)) for key, function, argument in missing
            ]
            for key, future in futures:
                self.done[key] = future.result()
                if self.path is not None:
                    self.path.write_text(json.dumps(self.done))
        return {key: self.done[key] for key, _, _ in items if key in self.done}


def _table_name(key: tuple[int, str]) -> str:
    return f"table-{key[1]}-{key[0]}"


def _method() -> str:
    return (
        "Python standard library. The statistic and the set of results use decimal "
        f"arithmetic with {DIGITS} digits. The largest probability comes from a search: "
        f"{GRID} equal steps of the one-direction probability for each count of varying "
        "cases, more points near the two ends, and a golden-section search from the "
        f"{REFINED} largest values. The probability of the found truth is then the sum "
        f"over the single results with {DIGITS} digits. A table entry uses that sum "
        f"only if the searched value is nearer than {NEAR} to the error. "
        "The script does not import eosa, and it calculates no bound."
    )


def document(store: Store, jobs: int) -> dict[str, Any]:
    keys = [
        (cases, threshold) for threshold in TABLE_THRESHOLDS for cases in range(1, MAX_CASES + 1)
    ]
    keys += [
        (cases, threshold) for threshold in MORE_THRESHOLDS for cases in range(1, MORE_SIZE + 1)
    ]
    first = [*_special(), *_levels(), *_limits(), *_edges()]
    outcomes = list(_outcomes())
    # The short entries come first, so that the cache has them early.
    work: list[Work] = [(f"sample-{sample[0]}", _sample_entry, sample) for sample in first]
    work += [(f"outcome-{sample[0]}", _outcome_entry, sample) for sample in outcomes]
    work += [(_table_name(key), _table_entry, key) for key in sorted(keys)]
    done = store.run(jobs, work)
    tables = {
        key: done[_table_name(key)]["smallest_improved"] for key in keys if _table_name(key) in done
    }
    complete = len(tables) == len(keys)
    last = list(_boundaries(tables)) if all((size, "0.05") in tables for size in SIZES) else []
    done |= store.run(jobs, [(f"sample-{sample[0]}", _sample_entry, sample) for sample in last])
    samples = [done.get(f"sample-{sample[0]}") for sample in (*first, *last)]
    result = {
        "schema": "eosa.paired_case_decision_samples.v1",
        "rule": "docs/contract/PAIRED_CASE_DECISION_V1.md",
        "method": METHOD,
        "reference": {"script": "scripts/paired_case_decision_reference.py", "method": _method()},
        "data": "Synthetic counts.",
        "tolerance": {
            "absolute": TOLERANCE,
            "applies_to": ["statistic", "probability", "chance_of_above"],
            "note": (
                "All other expected values must be equal. The tolerance never decides a state. "
                "`worst_truth` is information only."
            ),
        },
        "tables": [
            table_record(key[0], Decimal(key[1]), Decimal(ERROR), tables[key])
            for key in keys
            if key in tables
        ],
        "samples": [sample for sample in samples if sample is not None],
        "outcome_samples": [
            done[f"outcome-{sample[0]}"] for sample in outcomes if f"outcome-{sample[0]}" in done
        ],
        "planning": (
            _planning(tables) if all((size, "0.05") in tables for size in PLANNING_SIZES) else []
        ),
        "refused": _refused(),
    }
    if not complete or None in samples or len(result["outcome_samples"]) < len(outcomes):
        result["draft"] = "Partial draft: the reference run is not finished."
    return result


def render(document_: dict[str, Any]) -> str:
    """Write the file with one line for each table."""
    tables = document_["tables"]
    text = json.dumps(document_ | {"tables": ["@tables@"]}, indent=2)
    lines = ",\n".join("    " + json.dumps(table) for table in tables)
    return text.replace('    "@tables@"', lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--jobs", type=int, default=1)
    parser.add_argument("--cache", type=Path, default=None)
    parser.add_argument("--partial", action="store_true")
    arguments = parser.parse_args()
    store = Store(arguments.cache, arguments.partial)
    sys.stdout.write(render(document(store, arguments.jobs)))


if __name__ == "__main__":
    main()
