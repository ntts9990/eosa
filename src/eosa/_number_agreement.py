"""Decide if a calculated number agrees with a stored or received one.

Computers and languages can give different last digits for the same calculation: `log`,
`exp`, and `lgamma` come from the platform, and Python and JavaScript add floating-point
numbers differently. Use this only for a number with such a cause.
"""

from __future__ import annotations

import math
from typing import Final

RELATIVE_TOLERANCE: Final = 1e-9


def numbers_agree(calculated: int | float, stored: int | float) -> bool:
    """Compare exactly, except when the calculated number is a float.

    The calculated number gives the type, because JSON writes the float 1.0 as 1. An integer
    is a count and has no rounding error. The tolerance is relative, so zero agrees only with
    zero. A number that is not finite never agrees.
    """
    if isinstance(calculated, int):
        return calculated == stored
    try:
        return (
            math.isfinite(calculated)
            and math.isfinite(stored)
            and math.isclose(calculated, stored, rel_tol=RELATIVE_TOLERANCE, abs_tol=0.0)
        )
    except OverflowError:  # a stored integer that no float can represent
        return False
