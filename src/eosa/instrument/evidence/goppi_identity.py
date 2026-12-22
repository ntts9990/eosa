"""Card: baseline-event | Paper: ADR-020 | Stage: producer-bridge.

Goppi UTF-8 decimal-length-framed identities, distinct from eosa tags.
"""

import json
from collections.abc import Iterable
from decimal import Decimal
from typing import cast

from eosa_core.canonical import (
    SAFE_INT_MAX,
    CanonicalizationError,
    canonical_bytes,
    digest_bytes,
)

_PLAIN_DIGITS_LIMIT = 1e21


def length_prefixed_digest(parts: Iterable[str]) -> str:
    """Hash each ordered UTF-8 part as its decimal byte length, colon, then bytes."""
    framed = b"".join(
        str(len(encoded)).encode("ascii") + b":" + encoded
        for encoded in (part.encode("utf-8") for part in parts)
    )
    return digest_bytes(framed)


def goppi_canonical_bytes(value: object, *, large_integers: bool = False) -> bytes:
    """Encode Goppi canonicalJson, including non-NFC public text.

    ``large_integers`` writes an integer above 2**53 as ECMAScript writes the nearest double.
    Without it, such an integer is refused.
    """
    return _goppi_json(value, large_integers).encode("utf-8")


def _goppi_string(value: str) -> str:
    return json.dumps(value, ensure_ascii=False).encode("utf-8", "backslashreplace").decode("utf-8")


def _large_integer(value: int) -> str:
    """ECMAScript Number::toString uses plain digits below 10**21."""
    try:
        number = float(value)
    except OverflowError:
        raise CanonicalizationError("INT_OUT_OF_SAFE_RANGE") from None
    # repr writes `.0` below 10**16.
    digits = Decimal(repr(number)).to_integral_value()
    return format(digits, "f" if abs(number) < _PLAIN_DIGITS_LIMIT else "e")


def _goppi_json(value: object, large_integers: bool) -> str:
    if large_integers and type(value) is int and abs(value) > SAFE_INT_MAX:
        return _large_integer(value)
    if value is None or type(value) in (bool, int, float):
        return canonical_bytes(value).decode("utf-8")
    if type(value) is str:
        return _goppi_string(value)
    if type(value) is list:
        items = cast(list[object], value)
        return "[" + ",".join(_goppi_json(item, large_integers) for item in items) + "]"
    if type(value) is dict:
        fields = cast(dict[object, object], value)
        if any(type(key) is not str for key in fields):
            raise CanonicalizationError("UNSUPPORTED_TYPE")
        mapping = cast(dict[str, object], fields)
        return (
            "{"
            + ",".join(
                _goppi_string(key) + ":" + _goppi_json(mapping[key], large_integers)
                for key in sorted(
                    mapping, key=lambda item: item.encode("utf-16-be", "surrogatepass")
                )
            )
            + "}"
        )
    raise CanonicalizationError("UNSUPPORTED_TYPE")
