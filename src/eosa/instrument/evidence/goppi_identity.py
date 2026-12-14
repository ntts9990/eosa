"""Card: baseline-event | Paper: ADR-020 | Stage: producer-bridge.

Goppi UTF-8 decimal-length-framed identities, distinct from eosa tags.
"""

import json
from collections.abc import Iterable
from typing import cast

from eosa_core.canonical import CanonicalizationError, canonical_bytes, digest_bytes


def length_prefixed_digest(parts: Iterable[str]) -> str:
    """Hash each ordered UTF-8 part as its decimal byte length, colon, then bytes."""
    framed = b"".join(
        str(len(encoded)).encode("ascii") + b":" + encoded
        for encoded in (part.encode("utf-8") for part in parts)
    )
    return digest_bytes(framed)


def goppi_canonical_bytes(value: object) -> bytes:
    """Encode Goppi canonicalJson, including non-NFC public text."""
    return _goppi_json(value).encode("utf-8")


def _goppi_string(value: str) -> str:
    return json.dumps(value, ensure_ascii=False).encode("utf-8", "backslashreplace").decode("utf-8")


def _goppi_json(value: object) -> str:
    if value is None or type(value) in (bool, int, float):
        return canonical_bytes(value).decode("utf-8")
    if type(value) is str:
        return _goppi_string(value)
    if type(value) is list:
        return "[" + ",".join(_goppi_json(item) for item in cast(list[object], value)) + "]"
    if type(value) is dict:
        fields = cast(dict[object, object], value)
        if any(type(key) is not str for key in fields):
            raise CanonicalizationError("UNSUPPORTED_TYPE")
        mapping = cast(dict[str, object], fields)
        return (
            "{"
            + ",".join(
                _goppi_string(key) + ":" + _goppi_json(mapping[key])
                for key in sorted(
                    mapping, key=lambda item: item.encode("utf-16-be", "surrogatepass")
                )
            )
            + "}"
        )
    raise CanonicalizationError("UNSUPPORTED_TYPE")
