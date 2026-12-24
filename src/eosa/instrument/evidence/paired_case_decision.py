"""Decide one paired binary difference for cases that are single independent units.

The calculation follows `docs/contract/PAIRED_CASE_DECISION_V1.md`. It gives a table: for
each count of worsened cases, the smallest count of improved cases that is above the
registered threshold. The decision then compares integers.

The largest probability of a set of results is an upper limit over a family of truths. It
is not a largest value on a grid. Whether the family has the largest probability of all
truths is a search result, not a part of this calculation.
"""

from __future__ import annotations

import hashlib
import heapq
import json
import math
import re
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from decimal import Decimal
from functools import cache, lru_cache
from itertools import accumulate, repeat
from operator import mul
from typing import Final, Literal

from eosa.instrument.evidence.outcome_classes import STOPPED_OUTCOMES, slot_class

RULE: Final = "goppi_eosa.paired_case_decision.v1"
METHOD: Final = "tango_score_case_table.v1"
TABLE_SCHEMA: Final = "goppi_eosa.paired_case_decision_table.v1"
MAX_CASES: Final = 200
MAX_ERROR: Final = Decimal("0.05")
# Two results whose statistics are nearer than this are always in one set.
TIE: Final = 1e-9
# The largest probability moves outward by this amount before the comparison with the error.
OUTWARD: Final = 1e-9
# The upper limit is at most this much above the largest value that the search found.
GAP: Final = 5e-11
# The quick check of one family tries at most this many truths before the full calculation.
QUICK_TRUTHS: Final = 400
LIMIT_STEP: Final = Decimal("0.001")
# A slot with one of these reasons counts as a failure of its arm, also if its answer
# is right. Each other outcome that is not `pass` or `fail` is a missing outcome.
FAILED_SLOT_REASONS: Final = STOPPED_OUTCOMES
_DECIMAL: Final = re.compile(r"-?(0|[1-9][0-9]*)(\.[0-9]{1,6})?")

type State = Literal["above", "withheld"]
type Stage = Literal["held_in", "held_out"]
type Reason = Literal[
    "independence_not_declared",
    "too_many_cases",
    "too_few_cases",
    "not_enough_improved_cases",
]
# A truth of the family: varying cases, direction of the other cases, their probability.
type _Member = tuple[int, int, float]
# A piece of a range: largest number (negative), order, varying cases, direction, the two
# ends, and the Bernstein numbers.
type _Piece = tuple[float, int, int, int, float, float, list[float]]
# One truth of the quick check: probability of the other cases, weight of each count of
# improved varying cases, chance of the set for each such count, value, and information.
type _Truth = tuple[float, list[float], list[float], float, float]


class PairedCaseDecisionError(ValueError):
    """The counts, the outcomes, the threshold, or the error do not define one calculation."""


@dataclass(frozen=True, slots=True)
class PairedCaseCounts:
    """The planned cases and the cases that changed.

    `improved` cases changed from fail to pass. `worsened` cases changed from pass to fail.
    `failed_baseline_improved` and `failed_baseline_same` are the cases whose baseline slot
    failed: the improved ones, and the ones that count as the same. `failed_baseline_reasons`
    has the count of these slots for each reason of `FAILED_SLOT_REASONS`.
    `count_paired_cases` gives all counts from outcomes.
    """

    cases: int
    improved: int
    worsened: int
    failed_baseline_improved: int = 0
    failed_baseline_same: int = 0
    failed_baseline_reasons: tuple[int, ...] = (0,) * len(FAILED_SLOT_REASONS)

    def __post_init__(self) -> None:
        counts = (
            self.cases,
            self.improved,
            self.worsened,
            self.failed_baseline_improved,
            self.failed_baseline_same,
            *self.failed_baseline_reasons,
        )
        if (
            any(type(value) is not int for value in counts)
            or self.cases < 1
            or min(counts) < 0
            or self.failed_baseline_improved > self.improved
            or self.failed_baseline_same > self.cases - self.improved - self.worsened
            or len(self.failed_baseline_reasons) != len(FAILED_SLOT_REASONS)
            or sum(self.failed_baseline_reasons) != self.failed_baseline_slots
        ):
            raise PairedCaseDecisionError("the counts do not describe the planned cases")

    @property
    def failed_baseline_slots(self) -> int:
        return self.failed_baseline_improved + self.failed_baseline_same

    def failed_baseline_slots_by_reason(self) -> dict[str, int]:
        return dict(zip(FAILED_SLOT_REASONS, self.failed_baseline_reasons, strict=True))

    def with_failed_baseline_missing(self) -> PairedCaseCounts:
        """Give the counts if each failed baseline slot is a missing outcome.

        A missing baseline outcome counts as a pass. So an improved case becomes the same,
        and a case that was the same becomes worsened.
        """
        return PairedCaseCounts(
            self.cases,
            self.improved - self.failed_baseline_improved,
            self.worsened + self.failed_baseline_same,
        )


@dataclass(frozen=True, slots=True)
class PairedCaseTable:
    """For each count of worsened cases, the smallest improved count that is above.

    Entry `c` of `required_improved` is for `c` worsened cases. The array ends before the
    first count of worsened cases that no result can reach. An empty array means that this
    number of cases is never above.
    """

    cases: int
    threshold: str
    error_per_direction: str
    required_improved: tuple[int, ...]

    def record(self, stage: Stage) -> dict[str, object]:
        """Give the table in the form of a record. `alpha` is the error of each direction."""
        return {
            "schema": TABLE_SCHEMA,
            "stage": stage,
            "planned_cases": self.cases,
            "alpha": self.error_per_direction,
            "threshold": self.threshold,
            "required_improved": list(self.required_improved),
        }

    def canonical(self, stage: Stage) -> str:
        """Give the one line of JSON that the digest covers."""
        return json.dumps(self.record(stage), sort_keys=True, separators=(",", ":"))

    def digest(self, stage: Stage) -> str:
        return "sha256:" + hashlib.sha256(self.canonical(stage).encode()).hexdigest()

    def state(self, counts: PairedCaseCounts) -> State:
        """Compare the improved count with the table entry of the worsened count."""
        if counts.worsened >= len(self.required_improved):
            return "withheld"
        needed = self.required_improved[counts.worsened]
        return "above" if counts.improved >= needed else "withheld"


@dataclass(frozen=True, slots=True)
class PairedCaseDecision:
    """The position of the mean difference against one threshold.

    `above` names that position only. `table` is null when independent cases were not
    declared, and for more cases than the rule calculates.
    `state_with_failed_baseline_missing` is the second calculation. It has a value only
    if the state is `above` and one or more baseline slots failed. The notice is true if
    the second calculation is not `above`.
    """

    state: State
    reason: Reason | None
    table: PairedCaseTable | None
    counts: PairedCaseCounts
    state_with_failed_baseline_missing: State | None = None
    baseline_failure_notice: bool = False


@dataclass(frozen=True, slots=True)
class PairedCasePlanning:
    """Numbers for a plan. They are never a part of a result."""

    required_improved_without_worsened: int | None
    chance_of_above: float


def _decimal(text: object) -> Decimal:
    if not isinstance(text, str) or _DECIMAL.fullmatch(text) is None:
        raise PairedCaseDecisionError("a value is not decimal text")
    value = Decimal(text)
    if value == 0 and text.startswith("-"):
        raise PairedCaseDecisionError("a zero has a minus sign")
    return value


def _threshold(text: object) -> Decimal:
    value = _decimal(text)
    if not -1 < value < 1:
        raise PairedCaseDecisionError("the threshold is not between -1 and 1")
    return value


def _error(text: object) -> Decimal:
    value = _decimal(text)
    if not 0 < value <= MAX_ERROR:
        raise PairedCaseDecisionError("the error is not above 0 and at most 0.05")
    return value


def _canonical(value: Decimal) -> str:
    """Write a decimal number without an exponent and without zeros at the end."""
    text = format(value.normalize(), "f")
    return "0" if text in ("0", "-0") else text


def _calculated(cases: object) -> int:
    if type(cases) is not int or not 1 <= cases <= MAX_CASES:
        raise PairedCaseDecisionError("the rule calculates for 1 to 200 planned cases")
    return cases


def _statistic(cases: int, improved: int, worsened: int, threshold: float) -> float:
    """Give the score statistic of Tango (1998) for `difference = threshold`."""
    if threshold < 0:
        return -_statistic(cases, worsened, improved, -threshold)
    middle = -improved - worsened + (2 * cases - improved + worsened) * threshold
    spread = cases * threshold * (1 - threshold)
    root = math.sqrt(middle * middle + 8 * worsened * spread)
    variance = (root - middle) / 2 + spread
    if variance == 0:
        return 0.0
    return (improved - worsened - cases * threshold) / math.sqrt(variance)


def _ordered(cases: int, threshold: float) -> list[tuple[float, int, int]]:
    """List all results with their statistics, the most favorable first."""
    rows = [
        (_statistic(cases, improved, worsened, threshold), improved, worsened)
        for improved in range(cases + 1)
        for worsened in range(cases + 1 - improved)
    ]
    rows.sort(key=lambda row: -row[0])
    return rows


@dataclass(frozen=True, slots=True)
class _Region:
    """The results that are at least as favorable as one result.

    `forward[worsened][improved]` is 1.0 for a result of the set.
    `mirror[improved][worsened]` is the same set with the two arms exchanged.
    """

    cases: int
    forward: tuple[list[float], ...]
    mirror: tuple[list[float], ...]


def _region(cases: int, rows: Sequence[tuple[float, int, int]], value: float) -> _Region:
    forward = tuple([0.0] * (cases + 1 - worsened) for worsened in range(cases + 1))
    mirror = tuple([0.0] * (cases + 1 - improved) for improved in range(cases + 1))
    for score, improved, worsened in rows:
        if score < value - TIE:
            break
        forward[worsened][improved] = 1.0
        mirror[improved][worsened] = 1.0
    return _Region(cases, forward, mirror)


@cache
def _choose(total: int) -> tuple[float, ...]:
    return tuple(float(math.comb(total, count)) for count in range(total + 1))


def _binomial(total: int, rate: float) -> list[float]:
    """Give the probabilities of 0 to `total` events."""
    events = accumulate(repeat(rate, total), mul, initial=1.0)
    others = list(accumulate(repeat(1 - rate, total), mul, initial=1.0))
    return list(map(mul, map(mul, _choose(total), events), reversed(others)))


def _triangle(total: int, rate: float) -> list[list[float]]:
    """Give the binomial probabilities for 0 to `total` trials, one row for each."""
    rest = 1 - rate
    rows = [[1.0]]
    for _ in range(total):
        last = rows[-1]
        rows.append(
            [
                rest * stay + rate * more
                for stay, more in zip([*last, 0.0], [0.0, *last], strict=True)
            ]
        )
    return rows


def _to_interval(
    values: Sequence[float],
    ends: tuple[float, float],
    tops: Sequence[Sequence[float]],
    parts: Sequence[Sequence[float]],
) -> Sequence[float]:
    """Change Bernstein numbers on [0, 1] to numbers on the range from `low` to `high`.

    Entry `count` of the result is the mean of `values` when `count` trials have the rate
    `high` and the others have the rate `low`.
    """
    low, high = ends
    total = len(values) - 1
    if high < 1:
        values = [math.sumprod(tops[count], values[: count + 1]) for count in range(total + 1)]
    if low > 0:
        values = [math.sumprod(parts[total - count], values[count:]) for count in range(total + 1)]
    return values


def _rows_to_interval(
    rows: Sequence[Sequence[float]], low: float, high: float
) -> list[Sequence[float]]:
    total = len(rows[0]) - 1
    tops = _triangle(total, high) if high < 1 else []
    # After the first step the values are on [0, high]. There `low` is at `low / high`.
    parts = _triangle(total, low / high) if low > 0 else []
    return [_to_interval(row, (low, high), tops, parts) for row in rows]


@dataclass(frozen=True, slots=True)
class _Family:
    """The truths with one count of varying cases, for one view of the set of results.

    Each varying case improves with the rate `r` and gets worse with `1 - r`. Each other
    case improves with a probability from `low` to `high` and never gets worse.
    Row `improved` of the matrix is for that count of improved varying cases. The column
    is the number of other cases that improved.
    """

    cases: int
    varying: int
    mean: float
    low: float
    high: float
    matrix: list[list[float]]

    @property
    def others(self) -> int:
        return self.cases - self.varying

    def rate(self, chance: float) -> float:
        return _rate(self.cases, self.varying, self.mean, chance)

    def value(self, chance: float) -> float:
        """Give the probability of the set for one truth."""
        others = _binomial(self.others, chance)
        weights = _binomial(self.varying, self.rate(chance))
        return math.fsum(
            weight * math.sumprod(row, others)
            for weight, row in zip(weights, self.matrix, strict=True)
            if weight
        )

    def numbers(self) -> list[float]:
        """Give the Bernstein numbers of the probability on the full range."""
        # The range ends where the rate reaches 1 or 0, or where the chance does.
        first = 1.0 if self.low > 0 else self.rate(self.low)
        last = 0.0 if self.high < 1 else self.rate(self.high)
        rows = _rows_to_interval(self.matrix, self.low, self.high)
        columns = _rows_to_interval(list(zip(*rows, strict=True)), last, first)
        varying, others = self.varying, self.others
        total = [0.0] * (self.cases + 1)
        # Row `count` of the result has `varying - count` varying cases at the rate `last`.
        for count, row in enumerate(zip(*columns, strict=True)):
            at_last = varying - count
            ways = _choose(varying)[at_last]
            part = slice(at_last, at_last + others + 1)
            total[part] = [
                known + ways * chosen * value
                for known, chosen, value in zip(total[part], _choose(others), row, strict=True)
            ]
        return [value / ways for value, ways in zip(total, _choose(self.cases), strict=True)]


def _rate(cases: int, varying: int, mean: float, chance: float) -> float:
    """Give the rate of the varying cases that keeps the mean difference."""
    if varying == 0:
        return 0.5
    rate = 0.5 + (cases * mean - (cases - varying) * chance) / (2 * varying)
    return min(1.0, max(0.0, rate))


def _range(cases: int, varying: int, mean: float) -> tuple[float, float] | None:
    """Give the probabilities that the other cases can have, if the mean permits one."""
    others = cases - varying
    if varying == 0:
        low = high = mean
    elif others == 0:
        low = high = 0.0
    else:
        low = max(0.0, (cases * mean - varying) / others)
        high = min(1.0, (cases * mean + varying) / others)
    return (low, high) if 0 <= low <= high <= 1 else None


def _family(cases: int, varying: int, mean: float, view: Sequence[list[float]]) -> _Family | None:
    """Give the truths with this count of varying cases, if the mean permits one."""
    ends = _range(cases, varying, mean)
    if ends is None:
        return None
    others = cases - varying
    matrix = [
        view[varying - improved][improved : improved + others + 1]
        for improved in range(varying + 1)
    ]
    return _Family(cases, varying, mean, *ends, matrix)


@dataclass(frozen=True, slots=True)
class _Quick:
    """A quick check that the probability of a set stays below a level for one family.

    The set is monotone: it keeps a result if a case improves more or gets worse less. On a
    range of truths, two upper limits need only the truths at its ends:

    - The best value of each of the two probabilities, also if they are not at one truth.
    - The larger end, plus `width**2 / 8` times a limit of the second derivative. Each case
      has a probability that is linear in the chance, so the second derivative is the
      covariance of the set with a sum over pairs of cases. Its size is at most
      `sqrt(2 * P * (1 - P))` times the information of all cases, and the information is
      convex, so it is largest at an end.
    """

    cases: int
    varying: int
    sign: int
    mean: float
    # For each count of improved varying cases, the place where the set starts or ends.
    steps: list[int]

    def truth(self, chance: float) -> _Truth:
        varying, others = self.varying, self.cases - self.varying
        rate = _rate(self.cases, varying, self.mean, chance)
        weights = _binomial(varying, rate)
        chances = _binomial(others, chance)
        if self.sign > 0:
            sums = list(accumulate(reversed(chances), initial=0.0))
            sums.reverse()
        else:
            sums = list(accumulate(chances, initial=0.0))
        inside = list(map(sums.__getitem__, self.steps))
        spread, turn = chance * (1 - chance), rate * (1 - rate)
        information = math.inf
        if spread > 0 and turn > 0 and varying:
            information = others / spread + others * others / (4 * varying * turn)
        return chance, weights, inside, math.sumprod(weights, inside), information

    def is_below(self, first: _Truth, last: _Truth, level: float) -> bool:
        """Tell if one of the two limits is at most `level` on this range."""
        ends = (first[1], last[2]) if self.sign > 0 else (last[1], first[2])
        corner = math.sumprod(*ends)
        if corner <= level:
            return True
        information = max(first[4], last[4])
        if information == math.inf:
            return False
        most = min(corner, 0.5)
        bend = math.sqrt(2 * most * (1 - most)) * information
        return max(first[3], last[3]) + bend * (last[0] - first[0]) ** 2 / 8 <= level


def _steps(view: Sequence[list[float]], sign: int) -> list[int] | None:
    """Give the start (or the end, for the exchanged arms) of the set in each row.

    The quick check is only for a set in which each row has one such step.
    """
    counts = [int(sum(row)) for row in view]
    if sign > 0:
        starts = [len(row) - count for row, count in zip(view, counts, strict=True)]
        if all(all(row[start:]) for row, start in zip(view, starts, strict=True)):
            return starts
    elif all(all(row[:count]) for row, count in zip(view, counts, strict=True)):
        return counts
    return None


def _halve(numbers: Sequence[float]) -> tuple[list[float], list[float]]:
    """Give the Bernstein numbers of the two halves of the range (de Casteljau)."""
    left, right = [numbers[0]], [numbers[-1]]
    row = list(numbers)
    for _ in range(len(numbers) - 1):
        row = [(first + second) / 2 for first, second in zip(row, row[1:], strict=False)]
        left.append(row[0])
        right.append(row[-1])
    right.reverse()
    return left, right


class _Search:
    """Bound the largest probability of one set of results over the family."""

    def __init__(self, region: _Region, mean: float, near: _Member | None = None) -> None:
        self.best = 0.0
        self.witness: _Member = (region.cases, 1, 0.0)
        self._region, self._mean = region, mean
        self._pieces: list[_Piece] = []
        # In the second view the two arms are exchanged. There the other cases never improve.
        self._members = [(sign, varying) for sign in (1, -1) for varying in range(region.cases + 1)]
        if near is not None:
            # A truth like the last one that refused a result can refuse the next one.
            self._members.sort(key=lambda it: (it[0] != near[1], abs(it[1] - near[0])))

    def _families(self) -> Iterator[tuple[int, _Family]]:
        """Give each part of the family of truths, with the direction of its other cases."""
        for sign, varying in self._members:
            view = self._region.forward if sign > 0 else self._region.mirror
            family = _family(self._region.cases, varying, sign * self._mean, view)
            if family is not None:
                yield sign, family

    def _found(self, value: float, varying: int, sign: int, chance: float) -> None:
        if value > self.best:
            self.best, self.witness = value, (varying, sign, chance)

    def _push(self, member: _Member, high: float, numbers: list[float]) -> None:
        piece = (-max(numbers), len(self._pieces), *member, high, numbers)
        heapq.heappush(self._pieces, piece)

    def _start(self, sign: int, family: _Family) -> None:
        low, high, varying = family.low, family.high, family.varying
        if low == high:
            value = family.value(low)
            self._found(value, varying, sign, low)
            self._push((varying, sign, low), high, [value])
            return
        numbers = family.numbers()
        self._found(numbers[0], varying, sign, low)
        self._found(numbers[-1], varying, sign, high)
        # The place of the largest number is a good truth to try.
        place = max(range(len(numbers)), key=numbers.__getitem__) / (len(numbers) - 1)
        chance = low + (high - low) * place
        self._found(family.value(chance), varying, sign, chance)
        self._push((varying, sign, low), high, numbers)

    def _split(self) -> None:
        _, _, varying, sign, low, high, numbers = heapq.heappop(self._pieces)
        middle = (low + high) / 2
        left, right = _halve(numbers)
        # The last number of the left half is the value at the middle.
        self._found(left[-1], varying, sign, middle)
        self._push((varying, sign, low), middle, left)
        self._push((varying, sign, middle), high, right)

    def limit(self) -> float:
        """Give an upper limit that is at most `GAP` above the largest probability."""
        for sign, family in self._families():
            self._start(sign, family)
        while -self._pieces[0][0] > self.best + GAP:
            self._split()
        return -self._pieces[0][0]

    def _quick(self, level: float) -> None:
        """Keep only the families that the quick check does not decide.

        It stops when one truth is above the level.
        """
        views = {1: self._region.forward, -1: self._region.mirror}
        steps = {sign: _steps(view, sign) for sign, view in views.items()}
        kept: list[tuple[int, int]] = []
        for sign, varying in self._members:
            known = steps[sign]
            if known is None or not self._stays_below(sign, varying, known, level):
                kept.append((sign, varying))
            if self.best > level:
                return
        self._members = kept

    def _stays_below(self, sign: int, varying: int, known: list[int], level: float) -> bool:
        cases, mean = self._region.cases, sign * self._mean
        ends = _range(cases, varying, mean)
        if ends is None:
            return True
        last = cases - varying + 1
        steps = [
            min(last, max(0, known[varying - improved] - improved))
            for improved in range(varying + 1)
        ]
        quick = _Quick(cases, varying, sign, mean, steps)

        def truth(chance: float) -> _Truth:
            found = quick.truth(chance)
            self._found(found[3], varying, sign, chance)
            return found

        ranges = [(truth(ends[0]), truth(ends[1]))]
        # The full calculation can be up to `GAP` above the largest probability.
        level -= GAP
        for _ in range(QUICK_TRUTHS):
            if not ranges or self.best > level + GAP:
                break
            low, high = ranges.pop()
            if not quick.is_below(low, high, level):
                middle = truth((low[0] + high[0]) / 2)
                ranges += [(low, middle), (middle, high)]
        return not ranges

    def is_at_most(self, level: float) -> bool:
        """Tell if the upper limit is at most `level`.

        The answer is the same as `limit() <= level`. It needs less work, because it stops
        when one truth is above the level, and the quick check decides most families.
        """
        self._quick(level)
        if self.best > level:
            return False
        # The full calculation of the other families stops at the same place as in `limit`.
        self.best = 0.0
        for sign, family in self._families():
            self._start(sign, family)
            if self.best > level:
                return False
        if not self._pieces:
            return True
        while self.best <= level < -self._pieces[0][0] and -self._pieces[0][0] > self.best + GAP:
            self._split()
        return -self._pieces[0][0] <= level


def _member_value(region: _Region, mean: float, member: _Member) -> float:
    """Give the probability of a set of results for one truth of the family."""
    varying, sign, chance = member
    view = region.forward if sign > 0 else region.mirror
    family = _family(region.cases, varying, sign * mean, view)
    return 0.0 if family is None else family.value(chance)


def _is_above(
    region: _Region, mean: float, error: float, near: _Member | None = None
) -> tuple[bool, _Member]:
    """Tell if the outward-rounded upper limit is at most the error."""
    search = _Search(region, mean, near)
    return search.is_at_most(error - OUTWARD), search.witness


@lru_cache(maxsize=1024)
def _required_improved(cases: int, threshold: Decimal, error: Decimal) -> tuple[int, ...]:
    mean, level = float(threshold), float(error)
    rows = _ordered(cases, mean)
    last = len(rows) - 1
    above, witness = _is_above(_region(cases, rows, rows[last][0]), mean, level)
    while not above:
        # Find the last result that this truth does not refuse. The results before it have a
        # smaller set, so the earlier truths do not refuse them.
        low, high = -1, last
        while high - low > 1:
            middle = (low + high) // 2
            region = _region(cases, rows, rows[middle][0])
            if _member_value(region, mean, witness) > level - OUTWARD:
                high = middle
            else:
                low = middle
        last = low
        if last < 0:
            break
        above, witness = _is_above(_region(cases, rows, rows[last][0]), mean, level, witness)
    return _short_table(cases, rows[: last + 1])


def _short_table(cases: int, above: Sequence[tuple[float, int, int]]) -> tuple[int, ...]:
    """Give the smallest improved count for each worsened count that a result can reach.

    The short form has one meaning only if these three conditions are true. The results
    that are above have, for each worsened count, all improved counts from the smallest
    one. The smallest count never falls when the worsened count grows. No worsened count
    with a result comes after one without a result.
    """
    smallest = [cases + 1] * (cases + 1)
    counts = [0] * (cases + 1)
    for _, improved, worsened in above:
        smallest[worsened] = min(smallest[worsened], improved)
        counts[worsened] += 1
    reached = [needed for needed, count in zip(smallest, counts, strict=True) if count]
    if (
        any(counts[len(reached) :])
        or sorted(reached) != reached
        or any(
            count != cases - worsened - needed + 1
            for worsened, (needed, count) in enumerate(zip(reached, counts, strict=False))
        )
    ):
        raise PairedCaseDecisionError("the order of the results is not monotone")
    return tuple(reached)


def _passes(outcome: object, when_missing: bool) -> bool:
    """Tell how one slot counts. `when_missing` is the value of a missing outcome."""
    if not isinstance(outcome, str):
        raise PairedCaseDecisionError("an outcome is not text")
    kind = slot_class(outcome, "improvement", "baseline")
    return kind == "pass" if kind in ("pass", "fail", "stopped") else when_missing


def count_paired_cases(
    cases: int, outcomes: Iterable[tuple[str, str]], *, exchange_arms: bool = False
) -> PairedCaseCounts:
    """Count the planned cases from the recorded outcomes of the two slots of each case.

    Each pair is the baseline outcome and the candidate outcome of one case. An outcome is
    `pass`, `fail`, or a reason. A reason of `FAILED_SLOT_REASONS` is a failed slot: it
    counts as a failure. Each other reason is a missing outcome: it counts as a failure for
    the candidate and as a pass for the baseline. A planned case with no pair has two
    missing outcomes.

    This is for a test in which `pass` means that the task was done. The function cannot
    see the kind of the test.

    `exchange_arms` asks the opposite question. The counts then have no failed baseline
    slot, because that question has no second calculation.
    """
    improved = worsened = recorded = failed_improved = failed_same = 0
    reasons = dict.fromkeys(FAILED_SLOT_REASONS, 0)
    for baseline, candidate in outcomes:
        before, after = baseline, candidate
        if exchange_arms:
            before, after = candidate, baseline
        was, now = _passes(before, True), _passes(after, False)
        recorded += 1
        improved += now and not was
        worsened += was and not now
        if baseline in reasons and not exchange_arms:
            reasons[baseline] += 1
            failed_improved += now
            failed_same += not now
    if type(cases) is not int or recorded > cases:
        raise PairedCaseDecisionError("there are more outcomes than planned cases")
    unrecorded = cases - recorded
    return PairedCaseCounts(
        cases,
        improved,
        worsened + unrecorded,
        failed_improved,
        failed_same,
        tuple(reasons.values()),
    )


def paired_case_statistic(counts: PairedCaseCounts, threshold: str) -> float:
    """Give the score statistic of the result at the registered threshold."""
    return _statistic(counts.cases, counts.improved, counts.worsened, float(_threshold(threshold)))


def paired_case_table(cases: int, *, threshold: str, error_per_direction: str) -> PairedCaseTable:
    """Calculate the table of one planned case count.

    Premise: a fixed set of independent cases. Each case has its own probabilities, with
    no condition on the two arms of a case. The table depends on no recorded outcome.
    """
    limit, error = _threshold(threshold), _error(error_per_direction)
    table = _required_improved(_calculated(cases), limit, error)
    return PairedCaseTable(cases, _canonical(limit), _canonical(error), table)


def paired_case_probability(counts: PairedCaseCounts, *, threshold: str) -> float:
    """Give the outward-rounded largest probability of a result as favorable as this one."""
    mean = float(_threshold(threshold))
    cases = _calculated(counts.cases)
    score = _statistic(cases, counts.improved, counts.worsened, mean)
    region = _region(cases, _ordered(cases, mean), score)
    return min(1.0, _Search(region, mean).limit() + OUTWARD)


def paired_case_lower_limit(
    counts: PairedCaseCounts, *, threshold: str, error_per_direction: str
) -> str:
    """Give the largest threshold on the grid for which the same set of results is above.

    The set of results comes from the registered threshold, so the limit depends on it.
    """
    registered, level = _threshold(threshold), float(_error(error_per_direction))
    cases = _calculated(counts.cases)
    score = _statistic(cases, counts.improved, counts.worsened, float(registered))
    region = _region(cases, _ordered(cases, float(registered)), score)

    def above(steps: int) -> bool:
        return _is_above(region, float(registered + steps * LIMIT_STEP), level)[0]

    low = math.floor((-1 - registered) / LIMIT_STEP)
    high = math.ceil((1 - registered) / LIMIT_STEP)
    if above(0):
        low = 0
    else:
        high = 0
    while high - low > 1:
        middle = (low + high) // 2
        low, high = (middle, high) if above(middle) else (low, middle)
    return _canonical(max(Decimal(-1), registered + low * LIMIT_STEP))


def paired_case_planning(
    cases: int, *, threshold: str, error_per_direction: str, improve: str, worsen: str
) -> PairedCasePlanning:
    """Give numbers for a plan with equal cases. They are never a part of a result.

    Each case improves with the probability `improve` and gets worse with the probability
    `worsen`. The chance is the sum of the probabilities of the results that are above.
    """
    table = paired_case_table(cases, threshold=threshold, error_per_direction=error_per_direction)
    up, down = _decimal(improve), _decimal(worsen)
    if up < 0 or down < 0 or up + down > 1:
        raise PairedCaseDecisionError("the two probabilities do not describe a case")
    rise, fall, same = float(up), float(down), float(1 - up - down)
    terms: list[float] = []
    for worsened, needed in enumerate(table.required_improved):
        rest = cases - worsened
        ways = math.comb(cases, worsened) * fall**worsened
        terms.extend(
            ways * math.comb(rest, improved) * rise**improved * same ** (rest - improved)
            for improved in range(needed, rest + 1)
        )
    first = table.required_improved[0] if table.required_improved else None
    return PairedCasePlanning(first, math.fsum(terms))


def decide_paired_case_difference(
    counts: PairedCaseCounts,
    *,
    threshold: str,
    error_per_direction: str,
    cases_independent: bool | None,
) -> PairedCaseDecision:
    """Compare the mean paired difference of single cases with a threshold.

    Without a declaration of independent cases the decision is withheld. `above` needs at
    least as many improved cases as the table gives for the worsened count.
    If the state is `above` and a baseline slot failed, the comparison runs a second time
    with each failed baseline slot as a missing outcome. The notice tells that the second
    state is not `above`. The first state does not change.
    """
    _threshold(threshold)
    _error(error_per_direction)
    if cases_independent is not True:
        return PairedCaseDecision("withheld", "independence_not_declared", None, counts)
    if counts.cases > MAX_CASES:
        return PairedCaseDecision("withheld", "too_many_cases", None, counts)
    table = paired_case_table(
        counts.cases, threshold=threshold, error_per_direction=error_per_direction
    )
    if table.state(counts) == "above":
        if not counts.failed_baseline_slots:
            return PairedCaseDecision("above", None, table, counts)
        second = table.state(counts.with_failed_baseline_missing())
        return PairedCaseDecision("above", None, table, counts, second, second != "above")
    if not table.required_improved:
        return PairedCaseDecision("withheld", "too_few_cases", table, counts)
    return PairedCaseDecision("withheld", "not_enough_improved_cases", table, counts)
