"""Holm step-down adjustment for one planned family of tests.

The plan fixes the family and its size before any result exists. The caller
puts one p-value in the family for each planned test. A test that was refused
or failed counts as ``p = 1``; the caller adds that value. This module does not
drop or add tests.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import cast

MAX_FAMILY_SIZE = 100_000


class MultiplicityError(ValueError):
    """Invalid family of p-values."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


def _p_value(value: object) -> float:
    if type(value) not in (int, float):
        raise MultiplicityError("INVALID_P_VALUE")
    try:
        number = float(cast(int | float, value))
    except OverflowError:
        raise MultiplicityError("INVALID_P_VALUE") from None
    if not 0 <= number <= 1:
        raise MultiplicityError("INVALID_P_VALUE")
    return number


def holm_adjust(p_values: Sequence[float]) -> tuple[float, ...]:
    """Return Holm-adjusted p-values in the input order.

    The arithmetic follows R ``stats::p.adjust(method = "holm")``:
    ``min(1, cummax((m - i + 1) * p_(i)))`` over ascending p-values.
    """
    if not isinstance(p_values, (list, tuple)):
        raise MultiplicityError("INVALID_FAMILY")
    family = cast(Sequence[object], p_values)
    if not family:
        raise MultiplicityError("EMPTY_FAMILY")
    if len(family) > MAX_FAMILY_SIZE:
        raise MultiplicityError("FAMILY_TOO_LARGE")
    values = [_p_value(value) for value in family]
    size = len(values)
    order = sorted(range(size), key=values.__getitem__)
    adjusted = [0.0] * size
    running = 0.0
    for rank, index in enumerate(order):
        running = max(running, float(size - rank) * values[index])
        adjusted[index] = min(1.0, running)
    return tuple(adjusted)
