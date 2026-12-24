"""Name the installed eosa code by one short number made from its files.

The number is the first 12 hex digits of a SHA-256 over one line for each file of the
packages ``eosa`` and ``eosa_core``: ``<SHA-256 in hex>  <path>\\n``, sorted by path.
The hashes come from the files as they are now, so an edited file gives another number.
RECORD says which files belong to the installation. The result is ``unknown`` when a
file is missing, added, or not readable, or when RECORD does not describe the code that
is running. Compiled files in ``__pycache__`` are not part of the number.
"""

from __future__ import annotations

import csv
import hashlib
import io
import os
import re
import stat
from email.parser import BytesParser
from importlib.metadata import PackageNotFoundError, distributions, version
from pathlib import Path

import eosa_core

import eosa
from eosa._fileio import read_descriptor

UNKNOWN = "unknown"
_DIGITS = 12
_BYTECODE = "__pycache__"
_SHA256 = re.compile(r"sha256=[A-Za-z0-9_-]{43}")
# Both packages have less than 3 MiB. The limit only stops a damaged installation.
_MAX_BYTES = 64 * 1024 * 1024


class _UnknownCodeError(ValueError):
    """The installation cannot give a number for the running code."""


def _owner(distribution: str, init_file: str | None) -> Path | None:
    """Return the folder of the only installation record beside the running package.

    Another copy of eosa on the path, an editable installation, and a source folder
    have no record beside the running package.
    """
    if init_file is None:
        return None
    site = Path(init_file).parent.parent
    found = list(distributions(name=distribution, path=[str(site)]))
    folders = list(site.glob(f"{distribution.replace('-', '_')}-*.dist-info"))
    return folders[0] if len(found) == len(folders) == 1 else None


def _stop(error: OSError) -> None:
    raise error


def _files_on_disk(package: Path) -> set[str]:
    names: set[str] = set()
    for folder, folders, files in os.walk(package, onerror=_stop):
        folders[:] = [name for name in folders if name != _BYTECODE]
        # os.walk does not enter a linked folder, so its name stands for its files.
        links = [name for name in folders if (Path(folder) / name).is_symlink()]
        inside = Path(folder).relative_to(package.parent)
        names.update((inside / name).as_posix() for name in (*files, *links))
    return names


def read_stable_file(path: Path, max_bytes: int) -> bytes:
    """Read one regular file, or fail if it is too large or changes during the read.

    Links are followed because uv can install files as links to its cache. The open does
    not wait, so a link to a pipe cannot stop the command.
    """
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    fd = os.open(path, flags)
    try:
        before = os.fstat(fd)
        if stat.S_ISREG(before.st_mode) and before.st_size > max_bytes:
            raise _UnknownCodeError("FILE_TOO_LARGE")
        data = read_descriptor(fd, max_bytes)
        after = os.fstat(fd)
    finally:
        os.close(fd)
    if len(data) != before.st_size or (before.st_size, before.st_mtime_ns) != (
        after.st_size,
        after.st_mtime_ns,
    ):
        raise _UnknownCodeError("FILE_CHANGED_DURING_READ")
    return data


def _recorded_files(owner: Path, package: Path) -> set[str]:
    """Return the files that the installer recorded for one package."""
    record = read_stable_file(owner / "RECORD", _MAX_BYTES).decode("utf-8")
    recorded: set[str] = set()
    for row in csv.reader(io.StringIO(record, newline=""), strict=True):
        if not row:
            continue
        if len(row) != 3:  # noqa: PLR2004 - path, hash, size
            raise _UnknownCodeError("RECORD_DAMAGED")
        # The wheel format allows either separator in a record written on Windows.
        path = row[0].replace("\\", "/")
        parts = path.split("/")
        if parts[0] != package.name or _BYTECODE in parts:
            continue
        if _SHA256.fullmatch(row[1]) is None or path in recorded:
            raise _UnknownCodeError("RECORD_WITHOUT_USABLE_HASH")
        recorded.add(path)
    return recorded


def _package_files(owner: Path, init_file: str | None) -> dict[str, Path]:
    """Map each file of one package to its place, if the disk and RECORD agree."""
    package = Path(init_file or "").parent
    names = _files_on_disk(package)
    if not names or names != _recorded_files(owner, package):
        raise _UnknownCodeError("FILES_DIFFER_FROM_RECORD")
    # A line break in a name could make the lines of two file sets equal.
    if not all(name.isprintable() for name in names):
        raise _UnknownCodeError("CONTROL_CHARACTER_IN_FILE_NAME")
    return {name: package.parent / name for name in names}


def _code_number(app: Path | None) -> str:
    core = _owner("eosa-core", eosa_core.__file__)
    if app is None or core is None:
        return UNKNOWN
    total = hashlib.sha256()
    remaining = _MAX_BYTES
    try:
        files = {
            **_package_files(app, eosa.__file__),
            **_package_files(core, eosa_core.__file__),
        }
        for name in sorted(files):
            data = read_stable_file(files[name], remaining)
            remaining = max(remaining - len(data), 1)
            total.update(f"{hashlib.sha256(data).hexdigest()}  {name}\n".encode())
    except (OSError, ValueError, csv.Error):
        return UNKNOWN
    return total.hexdigest()[:_DIGITS]


def _version(app: Path | None) -> str:
    try:
        if app is None:
            return version("eosa") or UNKNOWN
        metadata = read_stable_file(app / "METADATA", _MAX_BYTES)
        return BytesParser().parsebytes(metadata, headersonly=True)["Version"] or UNKNOWN
    except (PackageNotFoundError, KeyError, OSError, ValueError):
        return UNKNOWN


def installed_version() -> str:
    """Return the version in that line, without the number of the code."""
    return _version(_owner("eosa", eosa.__file__))


def version_line() -> str:
    """Return the line that ``eosa --version`` prints."""
    app = _owner("eosa", eosa.__file__)
    return f"eosa {_version(app)} (code {_code_number(app)})"
