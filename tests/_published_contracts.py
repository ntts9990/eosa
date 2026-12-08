"""Contract bytes as published before the project rename."""

import re
from pathlib import Path

from mapae._contract_id import CONTRACT_URN_PREFIX, LEGACY_CONTRACT_URN_PREFIX

_CURRENT_ID = re.compile(rb'("\$id":\s*")' + re.escape(CONTRACT_URN_PREFIX.encode()))


def published_bytes(path: Path, renamed_prose: tuple[tuple[str, str], ...] = ()) -> bytes:
    """Return the bytes with the former ``$id`` namespace restored.

    The rename changed the namespace of each contract's ``$id`` and, in a few
    descriptions, the project name. Pins and copies taken before it still bind
    every other byte: each ``(current, former)`` prose pair must occur exactly once.
    """
    raw = path.read_bytes()
    for current, former in renamed_prose:
        assert raw.count(current.encode()) == 1, (path, current)
        raw = raw.replace(current.encode(), former.encode())
    restored, count = _CURRENT_ID.subn(
        lambda match: match.group(1) + LEGACY_CONTRACT_URN_PREFIX.encode(), raw
    )
    assert count == 1, path
    return restored
