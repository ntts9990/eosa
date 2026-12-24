"""Write the reference samples of the paired decision rule with 50-digit arithmetic.

This is a separate calculation from `docs/contract/PAIRED_DECISION_V1.md`. It uses only the
Python standard library, and it does not import eosa. Run it from the repository root:

    python scripts/paired_decision_reference.py > samples.json

The committed file is `fixtures/conformance/paired-decision-v1/samples.json`.
"""

from __future__ import annotations

import json
import math
import re
import sys
from collections.abc import Callable, Iterator
from decimal import Decimal, localcontext
from typing import Any

DIGITS = 50
HALVINGS = 100
OUTWARD = Decimal("1e-9")
TOLERANCE = 1e-10
ERROR = 0.025
ZERO, ONE = Decimal(0), Decimal(1)
MOST_UNITS = 500

type Row = tuple[int, int, int, int]


def _bisect(is_low: Callable[[Decimal], bool], low: Decimal) -> Decimal:
    high = ONE
    for _ in range(HALVINGS):
        middle = (low + high) / 2
        low, high = (middle, high) if is_low(middle) else (low, middle)
    return high


def _tail(events: int, units: int, rate: Decimal) -> Decimal:
    """Give the probability of at most `events` events in `units` trials."""
    term = (1 - rate) ** units
    total = term
    for count in range(1, events + 1):
        term *= rate * (units - count + 1) / ((1 - rate) * count)
        total += term
    return total


def _divergence(share: Decimal, rate: Decimal) -> Decimal:
    return share * (share / rate).ln() + (1 - share) * ((1 - share) / (1 - rate)).ln()


def upper_limit(events: int, slots: int, units: int, error: Decimal) -> Decimal:
    """Give the one-sided upper limit for the share `events / slots` of `units` units."""
    if events == 0:
        return 1 - (error.ln() / units).exp()
    if events == slots:
        return ONE
    if slots == units:
        return _bisect(lambda rate: _tail(events, units, rate) > error, ZERO)
    share, budget = Decimal(events) / slots, -error.ln() / units
    return _bisect(lambda rate: _divergence(share, rate) < budget, share)


class Rule:
    """One size profile and one error for each limit."""

    def __init__(self, rows: list[Row], error_per_direction: float) -> None:
        self.count = sum(row[0] for row in rows)
        self.cases = sum(row[0] * row[1] for row in rows)
        self.largest = max(row[1] for row in rows)
        self.slots = self.count * self.largest
        self.ratio = Decimal(self.slots) / self.cases
        self.error = 1 - (-Decimal(error_per_direction) / 2).exp()

    def high(self, total: int) -> Decimal:
        limit = upper_limit(total, self.slots, self.count, self.error)
        return min(ONE, self.ratio * (limit + OUTWARD))

    def low(self, total: int) -> Decimal:
        limit = upper_limit(self.slots - total, self.slots, self.count, self.error)
        return max(ZERO, self.ratio * (1 - limit - OUTWARD))

    def bounds(self, rows: list[Row]) -> tuple[Decimal, Decimal]:
        def total(column: int, sign: int) -> int:
            return sum(row[0] * max(sign * row[column], 0) for row in rows)

        lower = self.low(total(2, 1)) - self.high(total(2, -1))
        return lower, self.high(total(3, 1)) - self.low(total(3, -1))

    def best(self, units: int) -> Decimal:
        """Give the lower bound for `units` units if each case changes from fail to pass."""
        rest, slots = self.slots - self.cases, self.slots
        # One-case units have no rest, so the binomial branch is not necessary here.
        if rest == 0:
            limit = 1 - (self.error.ln() / units).exp()
        else:
            share, budget = Decimal(rest) / slots, -self.error.ln() / units
            limit = _bisect(lambda rate: _divergence(share, rate) < budget, share)
        none = 1 - (self.error.ln() / units).exp()
        low = max(ZERO, self.ratio * (1 - limit - OUTWARD))
        return low - min(ONE, self.ratio * (none + OUTWARD))

    def no_change(self, limit: Decimal) -> int | None:
        """Give the smallest number of units for `at_or_above` if no case changes."""
        if limit >= 0:
            return None
        return next(
            units for units in range(1, MOST_UNITS)
            if -min(ONE, self.ratio * (1 - (self.error.ln() / units).exp() + OUTWARD)) >= limit
        )


def decide(
    rows: list[Row], threshold: float, error: float, declared: bool | None
) -> dict[str, object]:
    """Follow the numbered steps of the contract."""
    rule, limit = Rule(rows, error), Decimal(threshold)
    minimum_above = next(n for n in range(1, MOST_UNITS) if rule.best(n) >= limit)
    minimum_below = next(n for n in range(1, MOST_UNITS) if -rule.best(n) < limit)
    lower = upper = None
    state, reason = "withheld", "independence_not_declared"
    if declared is True:
        lower, upper = rule.bounds(rows)
        best = [(count, cases, cases, cases) for count, cases, _, _ in rows]
        worst = [(count, cases, -cases, -cases) for count, cases, _, _ in rows]
        if lower >= limit:
            state, reason = "at_or_above", None
        elif upper < limit:
            state, reason = "below", None
        elif rule.bounds(best)[0] < limit or rule.bounds(worst)[1] >= limit:
            reason = "too_few_independent_units"
        else:
            reason = "interval_crosses_threshold"
    lowest, highest = (sum(row[0] * row[column] for row in rows) for column in (2, 3))
    single = rule.largest == 1
    return {
        "state": state,
        "reason": reason,
        "method": "clopper_pearson_paired_union.v1" if single else "chernoff_kl_group_union.v1",
        "independent_units": rule.count,
        "planned_cases": rule.cases,
        "size_ratio": _number(rule.ratio),
        "estimate": _number(Decimal(lowest) / rule.cases) if lowest == highest else None,
        "lower": None if lower is None else _number(lower),
        "upper": None if upper is None else _number(upper),
        "minimum_units_at_or_above": minimum_above,
        "minimum_units_below": minimum_below,
    }


def _number(value: Decimal) -> str:
    """Mark one number for output with 17 significant digits."""
    return f"@{float(value):.16e}@"


def cases_of(improved: int, regressed: int, same: int, *open_rows: Row) -> list[Row]:
    rows = [(improved, 1, 1, 1), (regressed, 1, -1, -1), (same, 1, 0, 0), *open_rows]
    return [row for row in rows if row[0]]


type Sample = tuple[str, str, list[Row], float, float, bool | None]


def _plain() -> Iterator[Sample]:
    mixed = cases_of(15, 5, 80)
    yield "declared", "Independence is declared.", mixed, -0.1, ERROR, True
    yield "not-declared", "Independence is declared as false.", mixed, -0.1, ERROR, False
    yield "unknown", "Independence is unknown.", mixed, -0.1, ERROR, None
    yield "all-improved", "Each case changes to pass.", cases_of(20, 0, 0), 0.0, ERROR, True
    yield "all-worse", "Each case changes to fail.", cases_of(0, 20, 0), 0.0, ERROR, True
    yield "no-change", "No case changes.", cases_of(0, 0, 60), -0.1, ERROR, True
    yield "one-case", "One unit of one case.", cases_of(1, 0, 0), -0.1, ERROR, True
    yield "one-group", "One unit of five cases.", [(1, 5, 5, 5)], -0.1, ERROR, True
    yield "large", "A binomial tail with many terms.", cases_of(130, 90, 780), 0.0, ERROR, True
    equal = "The observed difference is equal to the threshold."
    yield "difference-equal", equal, cases_of(10, 0, 30), 0.25, ERROR, True
    yield "difference-equal-groups", equal, [(8, 4, 2, 2), (8, 4, 0, 0)], 0.25, ERROR, True


def _groups() -> Iterator[Sample]:
    yield (
        "groups-equal", "Forty groups of ten cases with partial changes.",
        [(12, 10, 10, 10), (4, 10, 3, 3), (3, 10, -5, -5), (21, 10, 0, 0)], 0.03, ERROR, True,
    )
    yield (
        "groups-look-like-cases", "Whole-group changes. The planned size chooses the method.",
        [(5, 10, 10, 10), (15, 10, 0, 0)], -0.1, ERROR, True,
    )
    yield (
        "one-larger-unit", "One unit has two cases, so the group method applies to all units.",
        [(1, 2, 0, 0), (59, 1, 0, 0)], -0.2, ERROR, True,
    )
    yield (
        "small-gains-large-loss", "Small groups gain and large groups lose.",
        [(14, 1, 1, 1), (2, 1, 0, 0), (2, 20, -20, -20), (2, 20, 0, 0)], -0.1, ERROR, True,
    )
    yield (
        "sizes-differ-above", "Sizes one and three, and a finding at or above the threshold.",
        [(30, 1, 1, 1), (30, 3, 3, 3)], 0.03, ERROR, True,
    )
    yield (
        "sizes-differ-below", "Sizes one and three, and a finding below the threshold.",
        [(30, 1, -1, -1), (30, 3, -3, -3)], -0.1, ERROR, True,
    )


def _missing() -> Iterator[Sample]:
    one, several = (1, 1, -1, 0), (8, 1, -1, 0)
    yield "missing-none", "The complete cohort.", cases_of(12, 0, 48), -0.1, ERROR, True
    yield (
        "missing-one", "One case passed in the baseline and has no candidate outcome.",
        cases_of(12, 0, 47, one), -0.1, ERROR, True,
    )
    yield (
        "missing-several", "Eight such cases.", cases_of(12, 0, 40, several), -0.1, ERROR, True,
    )
    yield (
        "missing-open-both-ways", "Two failed in the baseline. One case has no outcome.",
        cases_of(12, 0, 45, (2, 1, 0, 1), (1, 1, -1, 1)), -0.1, ERROR, True,
    )
    yield (
        "missing-in-groups", "One group has a partial range, and one group has no outcome.",
        [(10, 3, 3, 3), (1, 3, 1, 2), (1, 3, -3, 3)], -0.1, ERROR, True,
    )
    yield (
        "missing-still-below", "The finding holds for each possible value of the open cases.",
        cases_of(0, 30, 6, (4, 1, -1, 1)), -0.1, ERROR, True,
    )


def _minimums() -> Iterator[Sample]:
    for error, label in ((ERROR, "one"), (ERROR / 2, "half")):
        rule = Rule([(1, 1, 0, 0)], error)
        above = next(n for n in range(1, 99) if rule.best(n) >= Decimal(-0.1))
        below = next(n for n in range(1, 99) if -rule.best(n) < Decimal(-0.1))
        for count in (above, above - 1):
            text = f"{count} cases, and each changes to pass. The smallest number is {above}."
            yield f"smallest-above-{label}-{count}", text, cases_of(count, 0, 0), -0.1, error, True
        for count in (below, below - 1):
            text = f"{count} cases, and each changes to fail. The smallest number is {below}."
            yield f"smallest-below-{label}-{count}", text, cases_of(0, count, 0), -0.1, error, True
    for count in (42, 41):
        text = f"{count} cases without a change. The smallest number is 42."
        yield f"smallest-no-change-{count}", text, cases_of(0, 0, count), -0.1, ERROR, True
    profile = Rule([(1, 1, 0, 0), (1, 3, 0, 0)], ERROR)
    first = next(n for n in range(2, 99, 2) if profile.best(n) >= Decimal(0.03))
    for count in (first, first - 2):
        text = f"{count} units: half have one case and half have three. Each case changes to pass."
        rows = [(count // 2, 1, 1, 1), (count // 2, 3, 3, 3)]
        yield f"smallest-sizes-differ-{count}", text, rows, 0.03, ERROR, True
    family = cases_of(24, 1, 25)
    text = "The same outcomes with the full error and with half of the error."
    limit = 0.18
    yield "family-one", text, family, limit, ERROR, True
    yield "family-half", text, family, limit, ERROR / 2, True


def _ties() -> Iterator[Sample]:
    share = -2 * math.log1p(-1 / 128)
    text = "Each limit has the error 1/128, so the limits of seven units are 1/2. "
    yield "tie-above", text + "They tie with zero.", cases_of(7, 0, 0), 0.0, share, True
    yield "tie-below", text + "They tie with zero.", cases_of(0, 7, 0), 0.0, share, True
    yield "tie-resolved", "One more unit than the tie.", cases_of(8, 0, 0), 0.0, share, True


def _edges() -> Iterator[Sample]:
    """Put the threshold near a bound, where a different rounding step changes the state."""
    profiles = (
        ("cases", cases_of(20, 10, 30), 1e-9),
        ("groups", [(6, 4, 4, 4), (4, 4, -2, -2), (20, 4, 0, 0)], 1e-9),
        ("sizes-differ", [(20, 1, 1, 1), (4, 6, 6, 6), (4, 6, -3, -3), (12, 6, 0, 0)], 2e-9),
        ("sizes-differ-more", [(60, 1, 1, 1), (6, 8, 8, 8), (4, 8, -8, -8), (20, 8, 0, 0)], 2e-9),
    )
    for name, rows, step in profiles:
        rule = Rule(rows, ERROR)
        for end, value in zip(("lower", "upper"), rule.bounds(rows), strict=True):
            for sign, side in ((1, "above"), (-1, "under")):
                threshold = float(value + sign * Decimal(repr(step)))
                text = f"The threshold is {step:.0e} {side} the {end} bound."
                yield f"edge-{name}-{end}-{side}", text, rows, threshold, ERROR, True


def _no_change() -> Iterator[Sample]:
    """Give the third minimum. Only these samples have it, after all earlier samples."""
    mixed = cases_of(2, 1, 9)
    sizes: list[Row] = [(10, 1, 0, 0), (1, 50, 0, 0)]
    for name, rows, threshold in (
        ("cases", mixed, -0.1), ("none", mixed, 0.0), ("sizes-differ", sizes, -0.1),
    ):
        least = Rule(rows, ERROR).no_change(Decimal(threshold))
        text = (
            "With a threshold of zero, units without a change never give at_or_above."
            if least is None
            else f"The smallest number of units without a change is {least}."
        )
        yield f"no-change-minimum-{name}", text, rows, threshold, ERROR, True


def document() -> dict[str, Any]:
    samples: list[dict[str, object]] = []
    for source in (_plain, _groups, _missing, _minimums, _ties, _edges, _no_change):
        for name, description, rows, threshold, error, declared in source():
            keys = ("count", "cases", "lowest", "highest")
            expected = decide(rows, threshold, error, declared)
            if source is _no_change:
                least = Rule(rows, error).no_change(Decimal(threshold))
                expected["minimum_units_no_change"] = least
            samples.append({
                "name": name,
                "description": description,
                "input": {
                    "units": [dict(zip(keys, row, strict=True)) for row in rows],
                    "independence_declared": declared,
                    "threshold": threshold,
                    "error_per_direction": error,
                },
                "expected": expected,
            })
    return {
        "schema": "eosa.paired_decision_samples.v1",
        "rule": "docs/contract/PAIRED_DECISION_V1.md",
        "reference": {
            "script": "scripts/paired_decision_reference.py",
            "method": (
                f"Python standard library, decimal arithmetic with {DIGITS} digits, and "
                f"{HALVINGS} bisection steps on the binomial tail and on the divergence. "
                "The script does not import eosa. "
                "The limits are written with 17 significant digits."
            ),
        },
        "data": "Synthetic. A unit row stands for `count` equal units.",
        "tolerance": {
            "absolute": TOLERANCE,
            "applies_to": ["size_ratio", "estimate", "lower", "upper"],
            "note": "All other expected values must be equal. The tolerance never decides a state.",
        },
        "samples": samples,
    }


def render() -> str:
    with localcontext() as context:
        context.prec = DIGITS
        text = json.dumps(document(), indent=2)
    # A unit row is easier to read on one line.
    text = re.sub(
        r'\{\s+"count": (\d+),\s+"cases": (\d+),\s+"lowest": (-?\d+),\s+"highest": (-?\d+)\s+\}',
        r'{"count": \1, "cases": \2, "lowest": \3, "highest": \4}', text,
    )
    return re.sub(r'"@([^"@]+)@"', r"\1", text) + "\n"


if __name__ == "__main__":
    sys.stdout.write(render())
