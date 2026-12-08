"""Contract URN identities, including the namespace used before the rename.

New schemas are identified as ``urn:mapae:contract:<name>``. Files produced
under the former project name carry ``urn:underwrite:contract:<name>`` for the
same contract; readers accept both so existing artifacts stay readable.
"""

from __future__ import annotations

from typing import Final

CONTRACT_URN_PREFIX: Final = "urn:mapae:contract:"
LEGACY_CONTRACT_URN_PREFIX: Final = "urn:underwrite:contract:"


def contract_urn(name: str) -> str:
    """Return the URN that new schemas use for ``name``."""
    return CONTRACT_URN_PREFIX + name


def is_contract_urn(value: object, name: str) -> bool:
    """Whether ``value`` identifies contract ``name`` in the current or former namespace."""
    return value in {CONTRACT_URN_PREFIX + name, LEGACY_CONTRACT_URN_PREFIX + name}
