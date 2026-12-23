"""Name the installed eosa code by one short number taken from its installation records.

The number is the first 12 hex digits of a SHA-256 over one line for each file of the
packages ``eosa`` and ``eosa_core``: ``<SHA-256 in hex>  <path>\\n``, sorted by path.
The file hashes come from RECORD, so no package file is read: a file that was edited or
deleted after the installation does not change the number. The result is ``unknown`` when
the records do not describe the code that is running.
"""

from __future__ import annotations

import base64
import csv
import hashlib
import io
import os
import re
from importlib.metadata import Distribution, PackageNotFoundError, distributions, version
from pathlib import Path

import eosa_core

import eosa

UNKNOWN = "unknown"
_DIGITS = 12
_BYTECODE = "__pycache__"
_SHA256 = re.compile(r"sha256=([A-Za-z0-9_-]{43})")


class _RecordError(ValueError):
    """The installation record cannot name the running code."""


def _owner(distribution: str, init_file: str | None) -> Distribution | None:
    """Return the only distribution recorded beside the package that is running.

    Another copy of eosa on the path, an editable installation, and a source folder
    have no record beside the running package.
    """
    if init_file is None:
        return None
    site = Path(init_file).parent.parent
    found = list(distributions(name=distribution, path=[str(site)]))
    return found[0] if len(found) == 1 else None


def _files_on_disk(package: Path) -> set[str]:
    names: set[str] = set()
    for folder, folders, files in os.walk(package):
        folders[:] = [name for name in folders if name != _BYTECODE]
        inside = Path(folder).relative_to(package.parent)
        names.update((inside / name).as_posix() for name in files)
    return names


def _recorded_hashes(owner: Distribution, package: Path) -> dict[str, str]:
    """Map each recorded file of one package to its SHA-256 in hex."""
    record = owner.read_text("RECORD")
    if record is None:
        raise _RecordError("RECORD_MISSING")
    hashes: dict[str, str] = {}
    for row in csv.reader(io.StringIO(record), strict=True):
        if not row:
            continue
        if len(row) != 3:  # noqa: PLR2004 - path, hash, size
            raise _RecordError("RECORD_DAMAGED")
        # The wheel format allows either separator in a record written on Windows.
        path = row[0].replace("\\", "/")
        parts = path.split("/")
        if parts[0] != package.name or _BYTECODE in parts:
            continue
        digest = _SHA256.fullmatch(row[1])
        if digest is None or path in hashes:
            raise _RecordError("RECORD_WITHOUT_USABLE_HASH")
        hashes[path] = base64.urlsafe_b64decode(digest[1] + "=").hex()
    # A record that lost whole lines is still valid CSV. File names show the loss.
    on_disk = _files_on_disk(package)
    if not on_disk or not on_disk <= hashes.keys():
        raise _RecordError("RECORD_INCOMPLETE")
    return hashes


def _code_number(app: Distribution | None) -> str:
    core = _owner("eosa-core", eosa_core.__file__)
    if app is None or core is None:
        return UNKNOWN
    try:
        hashes = {
            **_recorded_hashes(app, Path(eosa.__file__ or "").parent),
            **_recorded_hashes(core, Path(eosa_core.__file__ or "").parent),
        }
    except (OSError, ValueError, csv.Error):
        return UNKNOWN
    lines = "".join(f"{hashes[path]}  {path}\n" for path in sorted(hashes))
    return hashlib.sha256(lines.encode("utf-8")).hexdigest()[:_DIGITS]


def _version(app: Distribution | None) -> str:
    try:
        return (version("eosa") if app is None else app.version) or UNKNOWN
    except (PackageNotFoundError, KeyError, OSError, ValueError):
        return UNKNOWN


def version_line() -> str:
    """Return the line that ``eosa --version`` prints."""
    app = _owner("eosa", eosa.__file__)
    return f"eosa {_version(app)} (code {_code_number(app)})"
