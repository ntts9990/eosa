"""Contract URN identities for the JSON Schema resources mapae publishes."""

from __future__ import annotations

from typing import Final

CONTRACT_URN_PREFIX: Final = "urn:mapae:contract:"


def contract_urn(name: str) -> str:
    """Return the URN that identifies contract ``name``."""
    return CONTRACT_URN_PREFIX + name


def is_contract_urn(value: object, name: str) -> bool:
    """Whether ``value`` is exactly the URN of contract ``name``; non-strings never are."""
    return isinstance(value, str) and value == contract_urn(name)
