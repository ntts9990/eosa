"""One rule decides if a calculated and a stored number agree, for sums and for replays."""

from __future__ import annotations

import math

import pytest

from eosa._number_agreement import RELATIVE_TOLERANCE, numbers_agree

BELOW, ABOVE = 0.99e-9, 1.01e-9


def test_the_tolerance_is_one_billionth() -> None:
    assert f"{RELATIVE_TOLERANCE:g}" == "1e-09"


@pytest.mark.parametrize(
    "value", [1e-300, 0.001, 0.1111111111111111, 40.0, 4267.573627000007, 1e300]
)
@pytest.mark.parametrize("sign", [-1, 1])
def test_floats_agree_only_within_the_relative_tolerance(value: float, sign: int) -> None:
    assert numbers_agree(value, value)
    assert numbers_agree(value, math.nextafter(value, math.inf))
    assert numbers_agree(value, value * (1 + sign * BELOW))
    assert not numbers_agree(value, value * (1 + sign * ABOVE))
    assert not numbers_agree(value, value * (1 + sign * 1e-6))
    assert not numbers_agree(value, -value)


def test_zero_agrees_only_with_zero() -> None:
    assert numbers_agree(0.0, 0) and numbers_agree(0, 0.0) and numbers_agree(0.0, -0.0)
    for tiny in (5e-324, 1e-300, 1e-12):
        assert not numbers_agree(0.0, tiny)
        assert not numbers_agree(tiny, 0.0)
        assert not numbers_agree(0, tiny)


@pytest.mark.parametrize("value", [math.nan, math.inf, -math.inf])
def test_a_number_that_is_not_finite_never_agrees(value: float) -> None:
    for other in (value, 0, 1, 1.0, 1e308):
        assert not numbers_agree(value, other)
        assert not numbers_agree(other, value)


def test_an_integer_too_large_for_a_float_does_not_agree_with_a_float() -> None:
    assert not numbers_agree(1.0, 10**400)
    assert not numbers_agree(10**400, 1.0)
    assert numbers_agree(10**400, 10**400)


def test_a_calculated_integer_is_exact() -> None:
    assert numbers_agree(8, 8) and numbers_agree(8, 8.0)
    assert not numbers_agree(8, math.nextafter(8.0, 9.0))
    assert not numbers_agree(10**12, 10**12 + 1)


def test_a_calculated_float_can_be_stored_without_a_fraction() -> None:
    # Canonical JSON writes 1.0 as 1, so the stored text cannot show the type.
    assert numbers_agree(1.0, 1)
    assert numbers_agree(math.nextafter(1.0, 0.0), 1)
    assert not numbers_agree(1.0 - 1e-6, 1)
