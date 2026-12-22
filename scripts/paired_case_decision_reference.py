"""Write the reference samples of the paired case decision rule.

This is a separate calculation from `docs/contract/PAIRED_CASE_DECISION_V1.md`. It uses only
the Python standard library, and it does not import eosa. It finds each largest probability
with a fine search over the family of truths, not with a bound. It then calculates the
probability of the found truth again, from the single results, with 50-digit arithmetic.
Run it from the repository root:

    python scripts/paired_case_decision_reference.py --jobs 3 > samples.json

A full run takes more than one hour. `--only NAME` writes the entries whose name starts with
`NAME`. `--cache FILE` keeps the finished entries, so that a second run is short.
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
TIE = Decimal("1e-9")
OUTWARD = Decimal("1e-9")
STEP = Decimal("0.001")
TOLERANCE = 1e-10
ANY, SEPARATE = "any_fixed_set", "separate_runs"
GRID = 240
NEAR_END = 30
REFINED = 10
GOLDEN = (math.sqrt(5) - 1) / 2
HALF = Decimal("0.5")

type Table = list[list[float]]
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
            if score >= value - TIE:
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


@cache
def _third_kind(kind: str, varying: int) -> list[list[tuple[float, int, int]]]:
    """For each success count of the third kind, give the weights of (improved, worse).

    For any fixed set, each of the `varying` cases improves or gets worse, so the success
    count is the improved count. For separate runs, each case has two events with one rate:
    the candidate passes, and the baseline fails. A case improves when both occur. It gets
    worse when no one occurs. The success count is the number of events.
    """
    if kind == ANY:
        return [[(1.0, count, varying - count)] for count in range(varying + 1)]
    rows: list[list[tuple[float, int, int]]] = []
    for events in range(2 * varying + 1):
        ways = math.comb(2 * varying, events)
        row: list[tuple[float, int, int]] = []
        for improved in range(max(0, events - varying), events // 2 + 1):
            single = events - 2 * improved
            count = math.comb(varying, improved) * math.comb(varying - improved, single)
            row.append((count * 2**single / ways, improved, improved + varying - events))
        rows.append(row)
    return rows


def _matrix(kind: str, varying: int, region: Region, sign: int) -> Table:
    """Give P(result in the region) for each success count and each count of the other cases."""
    others = region.cases - varying
    matrix: Table = []
    for row in _third_kind(kind, varying):
        total = [0.0] * (others + 1)
        for weight, improved, worse in row:
            if sign > 0:
                part = region.by_worse[worse][improved : improved + others + 1]
            else:
                part = region.by_improved[improved][worse : worse + others + 1]
            total = [left + weight * right for left, right in zip(total, part, strict=True)]
        matrix.append(total)
    return matrix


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
    """The truths with one count of varying cases and one direction of the other cases."""

    def __init__(self, kind: str, region: Region, varying: int, sign: int) -> None:
        self.cases, self.varying, self.sign = region.cases, varying, sign
        self.trials = varying if kind == ANY else 2 * varying
        self.matrix = _matrix(kind, varying, region, sign)

    def value(self, mean: float, chance: float) -> float:
        rate = _rate(self.cases, self.varying, mean, self.sign, chance)
        others = _binomial(self.cases - self.varying, chance)
        weights = _binomial(self.trials, rate)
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


def search(kind: str, region: Region, mean: float) -> tuple[float, Member]:
    """Find the largest probability of the region over the family, with a fine search."""
    families: dict[tuple[int, int], Family] = {}
    found: list[tuple[float, int, int, float, float, float]] = []
    for varying in range(region.cases + 1):
        for sign in (1, -1):
            span = _span(region.cases, varying, mean, sign)
            if span is None:
                continue
            family = families[varying, sign] = Family(kind, region, varying, sign)
            points = _points(*span)
            values = [family.value(mean, point) for point in points]
            for index in sorted(range(len(points)), key=values.__getitem__)[-2:]:
                left, right = points[max(index - 1, 0)], points[min(index + 1, len(points) - 1)]
                found.append((values[index], varying, sign, points[index], left, right))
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


def _exact_rate(cases: int, varying: int, mean: Decimal, sign: int, chance: Decimal) -> Decimal:
    if varying == 0:
        return HALF
    return HALF + (cases * mean - sign * (cases - varying) * chance) / (2 * varying)


def _exact_chance(cases: int, member: Member, mean: Decimal) -> Decimal:
    """Move the found probability into the exact range, where rounding put it outside."""
    varying, sign, chance = member
    exact, others = Decimal(chance), cases - varying
    if varying == 0:
        return abs(mean)
    if others == 0:
        return Decimal(0)
    ends = sorted(sign * (cases * mean + side * varying) / others for side in (-1, 1))
    return min(max(exact, ends[0], Decimal(0)), ends[1], Decimal(1))


def exact(kind: str, region: Region, mean: Decimal, member: Member) -> Decimal:
    """Add the probabilities of the single results of the region, for one truth."""
    varying, sign, _ = member
    cases, others = region.cases, region.cases - varying
    chance = _exact_chance(cases, member, mean)
    rate = _exact_rate(cases, varying, mean, sign, chance)
    other = [
        math.comb(others, count) * _power(chance, count) * _power(1 - chance, others - count)
        for count in range(others + 1)
    ]
    total = Decimal(0)
    for improved in range(varying + 1):
        for worse in range(varying + 1 - improved) if kind == SEPARATE else (varying - improved,):
            same = varying - improved - worse
            ways = math.comb(varying, improved) * math.comb(varying - improved, worse)
            if kind == SEPARATE:
                weight = ways * _power(rate, 2 * improved) * _power(1 - rate, 2 * worse)
                weight *= _power(2 * rate * (1 - rate), same)
            else:
                weight = ways * _power(rate, improved) * _power(1 - rate, worse)
            if sign > 0:
                inside = region.by_worse[worse][improved : improved + others + 1]
            else:
                inside = region.by_improved[improved][worse : worse + others + 1]
            total += weight * sum(
                (share for share, member_of in zip(other, inside, strict=True) if member_of),
                Decimal(0),
            )
    return total


def probability(kind: str, region: Region, mean: Decimal) -> tuple[Decimal, Member]:
    """Give the largest probability of the region, before the outward step."""
    _, member = search(kind, region, float(mean))
    return exact(kind, region, mean, member), member


def smallest_improved(
    kind: str, cases: int, threshold: Decimal, error: Decimal
) -> list[int | None]:
    """For each count of worse cases, give the smallest improved count that is above."""
    rows = order(cases, threshold)
    # The results before `outside` are above. The first result is the most favorable one.
    inside, outside = -1, len(rows)
    while outside - inside > 1:
        middle = (inside + outside) // 2
        region = Region(cases, threshold, rows[middle][0])
        value, member = search(kind, region, float(threshold))
        if abs(Decimal(value) + OUTWARD - error) < Decimal("1e-7"):
            value = float(exact(kind, region, threshold, member))
        if Decimal(value) + OUTWARD <= error:
            inside = middle
        else:
            outside = middle
    table: list[int | None] = [None] * (cases + 1)
    for _, improved, worse in rows[:outside]:
        known = table[worse]
        table[worse] = improved if known is None else min(known, improved)
    return table


def canonical(number: Decimal) -> str:
    """Write a decimal number without an exponent and without zeros at the end."""
    text = format(number.normalize(), "f")
    return "0" if text in ("-0", "0") else text


def digest(
    kind: str, cases: int, threshold: Decimal, error: Decimal, table: list[int | None]
) -> str:
    text = json.dumps(
        {
            "cases": cases,
            "error_per_direction": canonical(error),
            "rule": RULE,
            "smallest_improved": table,
            "threshold": canonical(threshold),
            "truths": kind,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return "sha256:" + hashlib.sha256(text.encode()).hexdigest()


def lower_limit(kind: str, region: Region, threshold: Decimal, error: Decimal) -> Decimal:
    """Find the largest threshold on the grid that the fixed region is above."""

    def above(steps: int) -> bool:
        value, _ = search(kind, region, float(threshold + steps * STEP))
        return Decimal(value) + OUTWARD <= error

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
    kind = SEPARATE if given["arms_separate"] is True else ANY
    score = statistic(cases, improved, worse, threshold)
    expected: dict[str, Any] = {
        "state": "withheld",
        "reason": "independence_not_declared",
        "truths": None,
        "statistic": _number(score),
        "probability": None,
    }
    if given["cases_independent"] is not True:
        return expected
    region = Region(cases, threshold, score)
    value, member = probability(kind, region, threshold)
    rounded = min(Decimal(1), value + OUTWARD)
    best = Region(cases, threshold, statistic(cases, cases, 0, threshold))
    reach = probability(kind, best, threshold)[0] + OUTWARD <= error
    expected["truths"] = kind
    expected["probability"] = _number(rounded)
    if rounded <= error:
        expected["state"], expected["reason"] = "above", None
    else:
        expected["reason"] = "not_enough_improved_cases" if reach else "too_few_cases"
    if limit:
        expected["lower_limit"] = canonical(lower_limit(kind, region, threshold, error))
    varying, sign, _ = member
    change = Decimal(sign) * _exact_chance(cases, member, threshold)
    return expected | {
        "worst_truth": {"varying_cases": varying, "other_cases_change": _number(change)}
    }


type Sample = tuple[str, str, dict[str, Any], bool]

SIZES = (6, 8, 10, 12, 14, 16, 20, 23, 30, 43, 50, 100, 200)
TABLE_SIZES = (*range(6, 61), 80, 100, 150, 200)
TABLE_THRESHOLDS = ("0.05", "0.1")
# The smallest improved counts with no worse case and with one, from the tables.
LIMIT_SIZE = 100


def _given(  # noqa: PLR0913
    cases: int,
    improved: int,
    worse: int,
    threshold: str = "0.05",
    error: str = "0.05",
    *,
    independent: bool | None = True,
    separate: bool | None = True,
) -> dict[str, Any]:
    return {
        "cases": cases,
        "improved": improved,
        "worsened": worse,
        "threshold": threshold,
        "error_per_direction": error,
        "cases_independent": independent,
        "arms_separate": separate,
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
    yield "no-change-margin-40", text, _given(40, 0, 0, "-0.05"), True
    yield "no-change-margin-100", text, _given(100, 0, 0, "-0.05"), True
    for cases in (2, 3, 4):
        yield f"all-improved-{cases}", "Each case improves.", _given(cases, cases, 0), True
    yield "all-worse-12", "Each case gets worse.", _given(12, 0, 12), True
    yield "all-worse-margin-12", "Each case gets worse.", _given(12, 0, 12, "-0.1"), True
    for name, improved, worse in (("improved", 1, 0), ("same", 0, 0), ("worse", 0, 1)):
        for threshold in ("0.05", "0", "-0.05"):
            text = f"One case. It is {name}."
            yield f"one-case-{name}-{threshold}", text, _given(1, improved, worse, threshold), True
    yield "zero-12-7-2", "Threshold 0.", _given(12, 7, 2, "0"), True
    yield "zero-12-8-2", "Threshold 0.", _given(12, 8, 2, "0"), True
    yield (
        "zero-any-12-8-2",
        "Threshold 0, any fixed set.",
        _given(12, 8, 2, "0", separate=None),
        True,
    )
    yield "margin-50-3-3", "A margin of 0.1 below zero.", _given(50, 3, 3, "-0.1"), True
    yield "margin-50-3-6", "A margin of 0.1 below zero.", _given(50, 3, 6, "-0.1"), True
    yield (
        "margin-any-50-3-3",
        "A margin of 0.1, any fixed set.",
        _given(50, 3, 3, "-0.1", separate=False),
        True,
    )
    text = "The arms are exchanged to ask if the candidate is worse: 9 cases got worse."
    yield "exchanged-30-9-1", text, _given(30, 9, 1, "0"), True


def _declarations() -> Iterator[Sample]:
    text = "Independent cases are not declared."
    yield "independence-false", text, _given(20, 9, 0, independent=False), False
    yield "independence-unknown", text, _given(20, 9, 0, independent=None), False
    yield (
        "no-declaration",
        "No declaration is made.",
        _given(20, 9, 0, independent=None, separate=None),
        False,
    )
    text = "Separate runs are not declared. The table for any fixed set applies."
    yield "arms-false-20-5", text, _given(20, 5, 0, separate=False), True
    yield "arms-unknown-20-5", text, _given(20, 5, 0, separate=None), True
    yield "arms-declared-20-5", "The same result with both declarations.", _given(20, 5, 0), True
    yield "arms-unknown-20-6", text, _given(20, 6, 0, separate=None), True


def _levels() -> Iterator[Sample]:
    for error in ("0.025", "0.0125", "0.01", "0.005"):
        for cases, improved in ((20, 6), (20, 7), (50, 8), (50, 9), (50, 10), (100, 12)):
            text = f"A share of the error: {error} for each direction."
            name = f"level-{error}-{cases}-{improved}"
            yield name, text, _given(cases, improved, 0, error=error), cases <= LIMIT_SIZE // 2


def _limits() -> Iterator[Sample]:
    """Give the pairs of thresholds where the order of each threshold leaves a gap."""
    text = "The displayed limit uses the order of this registered threshold for all thresholds."
    rows = (
        (12, 9, 3, "0.05", ("0", "0.03")),
        (14, 10, 3, "0.05", ("0.045", "0.085")),
        (20, 9, 2, "0.025", ("0.015", "0.025")),
        (30, 13, 1, "0.05", ("0.2", "0.205")),
    )
    for cases, improved, worse, error, thresholds in rows:
        for threshold in thresholds:
            name = f"limit-{cases}-{improved}-{worse}-at-{threshold}"
            yield name, text, _given(cases, improved, worse, threshold, error), True
            yield (
                name + "-any",
                text,
                _given(cases, improved, worse, threshold, error, separate=None),
                True,
            )


def _boundaries(tables: dict[tuple[int, str, str], list[int | None]]) -> Iterator[Sample]:
    for separate, kind in ((True, SEPARATE), (None, ANY)):
        for cases in SIZES:
            table = tables[cases, "0.05", kind]
            for worse in (0, 1):
                first = table[worse]
                if first is None:
                    continue
                for improved, word in (
                    (first, "smallest count that is above"),
                    (first - 1, "one fewer"),
                ):
                    name = f"boundary-{kind}-{cases}-{improved}-{worse}"
                    text = f"{cases} cases, {worse} worse: the {word}."
                    given = _given(cases, improved, worse, separate=separate)
                    yield name, text, given, cases <= LIMIT_SIZE


def _table_entry(key: tuple[int, str, str]) -> dict[str, Any]:
    cases, threshold, kind = key
    with localcontext() as context:
        context.prec = DIGITS
        table = smallest_improved(kind, cases, Decimal(threshold), Decimal("0.05"))
        return {
            "cases": cases,
            "threshold": threshold,
            "error_per_direction": "0.05",
            "truths": kind,
            "smallest_improved": table,
            "digest": digest(kind, cases, Decimal(threshold), Decimal("0.05"), table),
        }


def _sample_entry(sample: Sample) -> dict[str, Any]:
    name, description, given, limit = sample
    with localcontext() as context:
        context.prec = DIGITS
        expected = decide(given, limit)
    return {"name": name, "description": description, "input": given, "expected": expected}


class Store:
    """Keep finished entries in a file, so that a second run does not repeat them."""

    def __init__(self, path: Path | None) -> None:
        self.path = path
        self.done: dict[str, Any] = {}
        if path is not None and path.exists():
            self.done = json.loads(path.read_text())

    def run(self, jobs: int, items: list[tuple[str, Callable[[Any], Any], Any]]) -> list[Any]:
        missing = [item for item in items if item[0] not in self.done]
        with ProcessPoolExecutor(jobs) as pool:
            futures = [
                (key, pool.submit(function, argument)) for key, function, argument in missing
            ]
            for key, future in futures:
                self.done[key] = future.result()
                if self.path is not None:
                    self.path.write_text(json.dumps(self.done))
        return [self.done[key] for key, _, _ in items]


def _table_name(key: tuple[int, str, str]) -> str:
    return f"table-{key[2]}-{key[1]}-{key[0]}"


def _samples_without_tables() -> list[Sample]:
    return [sample for source in (_special, _declarations, _levels, _limits) for sample in source()]


def document(store: Store, jobs: int, only: str) -> dict[str, Any]:
    keys = [
        (cases, threshold, kind)
        for kind in (SEPARATE, ANY)
        for threshold in TABLE_THRESHOLDS
        for cases in TABLE_SIZES
    ]
    needed = {(cases, "0.05", kind) for kind in (SEPARATE, ANY) for cases in SIZES}
    with_boundaries = not only or only.startswith("boundary")
    wanted = [
        key
        for key in keys
        if _table_name(key).startswith(only) or (with_boundaries and key in needed)
    ]
    first = [sample for sample in _samples_without_tables() if sample[0].startswith(only)]
    # The short entries come first, so that the cache has them early.
    work: list[tuple[str, Callable[[Any], Any], Any]] = [
        (f"sample-{sample[0]}", _sample_entry, sample) for sample in first
    ]
    work += [(_table_name(key), _table_entry, key) for key in sorted(wanted)]
    done = dict(zip([item[0] for item in work], store.run(jobs, work), strict=True))
    tables = {key: done[_table_name(key)]["smallest_improved"] for key in wanted}
    last = [
        sample
        for sample in (_boundaries(tables) if with_boundaries else ())
        if sample[0].startswith(only)
    ]
    done |= dict(
        zip(
            [f"sample-{sample[0]}" for sample in last],
            store.run(jobs, [(f"sample-{sample[0]}", _sample_entry, sample) for sample in last]),
            strict=True,
        )
    )
    return {
        "schema": "eosa.paired_case_decision_samples.v1",
        "rule": "docs/contract/PAIRED_CASE_DECISION_V1.md",
        "reference": {
            "script": "scripts/paired_case_decision_reference.py",
            "method": (
                "Python standard library. The statistic and the set of results use decimal "
                f"arithmetic with {DIGITS} digits. The largest probability comes from a search: "
                f"{GRID} equal steps of the one-direction probability for each count of varying "
                "cases, more points near the two ends, and a golden-section search from the "
                f"{REFINED} largest values. The probability of the found truth is then the sum "
                f"over the single results with {DIGITS} digits. A table entry uses that sum "
                "only if the searched value is nearer than 1e-7 to the error. "
                "The script does not import eosa, and it calculates no bound."
            ),
        },
        "data": "Synthetic counts.",
        "tolerance": {
            "absolute": TOLERANCE,
            "applies_to": ["statistic", "probability"],
            "note": (
                "All other expected values must be equal. The tolerance never decides a state. "
                "`worst_truth` is information only."
            ),
        },
        "tables": [done[_table_name(key)] for key in keys if _table_name(key) in done],
        "samples": [done[f"sample-{sample[0]}"] for sample in (*first, *last)],
        "refused": _refused(),
    }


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
        {"name": name, "comment": comment, "given": _given(20, 9, 0) | {field: text}}
        for name, field, text, comment in REFUSED
    ]


def render(document_: dict[str, Any]) -> str:
    """Write the file with one line for each table."""
    tables = document_["tables"]
    text = json.dumps(document_ | {"tables": ["@tables@"]}, indent=2)
    lines = ",\n".join("    " + json.dumps(table) for table in tables)
    return text.replace('    "@tables@"', lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--jobs", type=int, default=1)
    parser.add_argument("--only", default="")
    parser.add_argument("--cache", type=Path, default=None)
    arguments = parser.parse_args()
    sys.stdout.write(render(document(Store(arguments.cache), arguments.jobs, arguments.only)))


if __name__ == "__main__":
    main()
