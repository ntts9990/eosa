"""Exact integer fields shared by the statistics contracts and readers."""

from typing import Final

from eosa_core.canonical import safe_integer_value

MAX_SAFE_INTEGER: Final = 2**53 - 1


def checked_integer(
    value: object, minimum: int = -MAX_SAFE_INTEGER, maximum: int = MAX_SAFE_INTEGER,
) -> int:
    """Read an integral JSON number within the field bounds and JavaScript's safe range."""
    number = safe_integer_value(value)
    if not minimum <= number <= maximum or abs(number) > MAX_SAFE_INTEGER:
        raise ValueError("INVALID_INTEGER")
    return number
