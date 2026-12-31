"""Read a paired exchange of goppi that has a result, from its bytes alone.

The order is: the hash that the caller gave, the version, the set of files with their hashes, the
form of each document. So a record of another version is "not read", and never "changed".

A large trajectory is decoded one unit at a time. Its text is canonical, so a unit always starts
with the same bytes, and those bytes cannot be inside a text. Before a part is decoded, the number
of its values is limited. So a file of many empty lists is refused before it uses memory.

This module starts no process, opens no network connection and writes nothing.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any, Final, Literal, cast, overload

from eosa_core.canonical import CanonicalizationError, digest_bytes

from eosa.instrument.evidence.comparison_lock import refuse_comparison_form
from eosa.instrument.evidence.goppi_exchange_consistency import ExchangeDocuments
from eosa.instrument.evidence.goppi_identity import goppi_canonical_bytes, length_prefixed_digest
from eosa.instrument.evidence.goppi_result_check import (
    DIGEST_MISMATCH,
    NOT_CANONICAL,
    SCHEMA_INVALID,
    CheckedFiles,
    CheckOutcome,
    Difference,
    TooManyPlannedCases,
    check_result,
)
from eosa.instrument.evidence.paired_decision import ExactUpper
from eosa.instrument.ingest.local_capture import (
    CaptureError,
    CapturePolicy,
    RootReader,
    TreeFile,
)
from eosa.instrument.ingest.pinned_schema import Check, compile_schema
from eosa.instrument.ingest.schema import packaged_validator
from eosa.instrument.ingest.transport import DecodeError, decode_json

type Json = dict[str, Any]
type RefusalReason = Literal[
    "VERSION_NOT_READ", "RECORD_HAS_NO_RESULT", "RECORD_NOT_READABLE", "RECORD_TOO_LARGE"
]

FORMAT: Final = "goppi.paired_run_exchange.manifest.v2"
EXECUTION_FORMAT: Final = "goppi.paired_run_exchange.execution.v4"
# These kinds of a record have no result. Their manifest is in `paired/`.
FORMATS_WITHOUT_RESULT: Final = frozenset(
    {"goppi.paired_run_exchange.manifest.v1", "goppi.external_paired_exchange.manifest.v1"}
)
PAIRED_SCHEMA_SHA256: Final = "ad324788b915bfdf0c8b8b1e8dd2d09ed70c41ab3cd68cd4e850f2c6b13bd561"
TRAJECTORY_SCHEMA_SHA256: Final = "e322cf973985ce4ebc9b9d645f2ac3e73f0969d6b3f0be056a9294e0fb3e533d"

MANIFEST: Final = "manifest.json"
ROWS: Final = "paired/rows.jsonl"
EXECUTION: Final = "paired/execution.json"
SCHEMA: Final = "paired/schema.json"
RESULT: Final = "paired/result.json"
PAIRED_MANIFEST: Final = "paired/manifest.json"
TRAJECTORY: Final = "trajectory/trajectory.json"
TRAJECTORY_SCHEMA: Final = "trajectory/schema.json"
TRAJECTORY_MANIFEST: Final = "trajectory/manifest.json"

MIB: Final = 1024 * 1024
MANIFEST_MAX_BYTES: Final = 64 * 1024
FAMILY_MAX_BYTES: Final = 64 * MIB
MAX_ROWS: Final = 10_000
MAX_UNITS: Final = 600
MAX_DEPTH: Final = 32
MAX_TEXT_BYTES: Final = 4 * 1024
# The files in the order of the outer manifest, each with its largest size.
FILES: Final[Mapping[str, int]] = {
    ROWS: FAMILY_MAX_BYTES,
    EXECUTION: MIB,
    SCHEMA: MIB,
    RESULT: MIB,
    PAIRED_MANIFEST: MANIFEST_MAX_BYTES,
    TRAJECTORY: FAMILY_MAX_BYTES,
    TRAJECTORY_SCHEMA: MIB,
    TRAJECTORY_MANIFEST: MANIFEST_MAX_BYTES,
}
# More files than this in the directory are not an exchange with some files too many.
MAX_FILES_FOUND: Final = 64
_POLICY: Final = CapturePolicy(MAX_FILES_FOUND, FAMILY_MAX_BYTES, 4 * FAMILY_MAX_BYTES, 8)
_INNER: Final = {
    PAIRED_MANIFEST: ((ROWS, EXECUTION, SCHEMA), "goppi:paired-run-exchange-manifest:v1"),
    TRAJECTORY_MANIFEST: (
        (TRAJECTORY, TRAJECTORY_SCHEMA),
        "goppi:paired-trajectory-exchange-manifest:v1",
    ),
}

# A row has about 40 values. A unit has at most 10,000 cases with about 40 values each, and 10,000
# spans with 5. The other part of a trajectory is smaller than a row.
_ROW_VALUES: Final = 200
_UNIT_VALUES: Final = 600_000
_TOKEN: Final = re.compile(rb'"(?:[^"\\]|\\.)*+"|[\[{]|[^\[\]{}",:]+', re.DOTALL)
# The first key of a unit. In a text, a quotation mark always has a backslash before it.
_UNIT_START: Final = b'{"bundle_digest":'
_TRAJECTORY_END: Final = b"]}\n"
_BACKSLASH: Final = ord("\\")
_encode: Final = json.JSONEncoder(
    ensure_ascii=False, sort_keys=True, separators=(",", ":"), check_circular=False
).encode


class ExchangeRefusal(ValueError):
    """The check cannot be made. No text of the record is repeated."""

    def __init__(self, reason: RefusalReason, location: str = "") -> None:
        self.reason: RefusalReason = reason
        self.location = location
        super().__init__(reason)


class _Fault(ValueError):
    """The bytes are the recorded ones, but they are not a correct record."""

    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(reason)


@dataclass(frozen=True)
class ExchangeCheck:
    """The files that were read, and what the check found."""

    files: CheckedFiles
    outcome: CheckOutcome
    # The one runner that Goppi declared for both versions, or null if it was not read.
    runner: Mapping[str, Any] | None = None


def check_result_exchange(
    exchange: Path, *, expected_manifest_sha256: str | None, exact_upper: ExactUpper
) -> ExchangeCheck:
    """Read the directory once, and compare the recorded result with a new calculation.

    The path must have no symbolic link. Raise ExchangeRefusal if this record cannot be checked,
    and ComparisonRefusal if the contract of the question refuses it.
    """
    try:
        with RootReader.open(exchange, _POLICY) as reader:
            return _read(reader, expected_manifest_sha256, exact_upper)
    except CaptureError as exc:
        reason: RefusalReason = (
            "RECORD_TOO_LARGE" if exc.code == "INPUT_LIMIT_EXCEEDED" else "RECORD_NOT_READABLE"
        )
        raise ExchangeRefusal(reason) from None
    except TooManyPlannedCases:
        raise ExchangeRefusal("RECORD_TOO_LARGE", "/paired/execution.json/stages") from None


def _read(reader: RootReader, expected: str | None, exact_upper: ExactUpper) -> ExchangeCheck:
    if not reader.has_file(MANIFEST):
        raise _without_manifest(reader)
    data = _capture(reader, MANIFEST, MANIFEST_MAX_BYTES)
    sha256 = _hex(data)
    if expected is not None and expected != sha256:
        return ExchangeCheck(
            CheckedFiles(sha256, "different"), CheckOutcome(("record_pin_mismatch",))
        )
    manifest = _outer_manifest(data)
    before = reader.list_files(MAX_FILES_FOUND)
    # A large record can have a correct manifest, so its size comes before the form.
    _check_sizes(before)
    claims = _claims(manifest)
    checked = CheckedFiles(
        sha256,
        "not_given" if expected is None else "matched",
        tuple((name, digest) for name, digest, _ in claims),
    )
    members, found = _compare_files(reader, claims, before)
    if reader.list_files(MAX_FILES_FOUND) != before:
        raise ExchangeRefusal("RECORD_NOT_READABLE")
    if found is not None:
        return ExchangeCheck(checked, found)
    return _check_members(checked, members, exact_upper)


def _capture(reader: RootReader, name: str, limit: int) -> bytes:
    return reader.capture_relative(
        name, logical_name=name, max_bytes=limit, location=f"/{name}"
    ).data


def _hex(data: bytes) -> str:
    return digest_bytes(data).removeprefix("sha256:")


def _without_manifest(reader: RootReader) -> ExchangeRefusal:
    """Tell an older record from an export that did not finish."""
    if reader.has_file(RESULT) or _schema_name(reader, EXECUTION, MIB) == EXECUTION_FORMAT:
        return ExchangeRefusal("RECORD_NOT_READABLE", "/manifest.json")
    name = _schema_name(reader, PAIRED_MANIFEST, MANIFEST_MAX_BYTES)
    if name is None:
        return ExchangeRefusal("RECORD_NOT_READABLE", "/manifest.json")
    return _other_version(name, "/paired/manifest.json/schema")


def _schema_name(reader: RootReader, path: str, limit: int) -> str | None:
    return _name_of(_capture(reader, path, limit)) if reader.has_file(path) else None


def _name_of(data: bytes) -> str | None:
    """Read only the name of the version. Another version can have another form of text."""
    try:
        value = decode_json(data, MAX_DEPTH)
    except DecodeError:
        return None
    name = cast(Json, value).get("schema") if type(value) is dict else None
    return name if type(name) is str else None


def _other_version(name: str, location: str) -> ExchangeRefusal:
    if name in FORMATS_WITHOUT_RESULT:
        return ExchangeRefusal("RECORD_HAS_NO_RESULT", location)
    return ExchangeRefusal("VERSION_NOT_READ", location)


def _outer_manifest(data: bytes) -> Json:
    """Read the version. Only a manifest of the known version has a known form."""
    location = "/manifest.json"
    name = _name_of(data)
    if name is None:
        raise ExchangeRefusal("RECORD_NOT_READABLE", location)
    if name != FORMAT:
        raise _other_version(name, f"{location}/schema")
    try:
        return _document(data)
    except _Fault:
        raise ExchangeRefusal("RECORD_NOT_READABLE", location) from None


def _claims(manifest: Json) -> list[tuple[str, str, int]]:
    """Give the path, the hash and the size of each file that the manifest names."""
    if not _outer_form()(manifest):
        raise ExchangeRefusal("RECORD_NOT_READABLE", "/manifest.json")
    return [
        (item["path"], item["sha256"].removeprefix("sha256:"), item["bytes"])
        for item in manifest["files"]
    ]


@cache
def _outer_form() -> Check:
    return compile_schema(cast(Json, packaged_validator(FORMAT).schema))


def _check_sizes(found: Mapping[str, TreeFile]) -> None:
    """Refuse a large record before it is read. Each directory has one limit for all its files."""
    for name, file in found.items():
        if file.size > FILES.get(name, FAMILY_MAX_BYTES):
            raise ExchangeRefusal("RECORD_TOO_LARGE", f"/{name}" if name in FILES else "")
    for family in ("paired", "trajectory"):
        names = [name for name in FILES if name.startswith(f"{family}/") and name in found]
        if sum(found[name].size for name in names) > FAMILY_MAX_BYTES:
            raise ExchangeRefusal("RECORD_TOO_LARGE", f"/{family}")
    if sum(file.size for name, file in found.items() if name not in FILES) > FAMILY_MAX_BYTES:
        raise ExchangeRefusal("RECORD_TOO_LARGE")


def _compare_files(
    reader: RootReader, claims: Sequence[tuple[str, str, int]], found: Mapping[str, TreeFile]
) -> tuple[dict[str, bytes], CheckOutcome | None]:
    """Compare the directory with the manifest. Each file that differs has one row."""
    members = {name: _capture(reader, name, FILES[name]) for name, _, _ in claims if name in found}
    rows: dict[str, list[Difference]] = {
        "record_file_missing": [],
        "record_file_unexpected": [],
        DIGEST_MISMATCH: [],
    }
    for name, recorded, _ in claims:
        calculated = _hex(members[name]) if name in members else None
        if recorded != calculated:
            reason = "record_file_missing" if calculated is None else DIGEST_MISMATCH
            rows[reason].append(Difference(f"files/{name}", recorded, calculated))
    for name in sorted(found.keys() - FILES.keys() - {MANIFEST}):
        digest = _hex(_capture(reader, name, FAMILY_MAX_BYTES))
        rows["record_file_unexpected"].append(Difference(f"files/{name}", None, digest))
    reasons = [reason for reason, items in rows.items() if items]
    wrong_size = any(name in members and len(members[name]) != size for name, _, size in claims)
    if wrong_size and DIGEST_MISMATCH not in reasons:
        reasons.append(DIGEST_MISMATCH)
    if not reasons:
        return members, None
    differences = tuple(row for items in rows.values() for row in items)
    recorded_result = _readable_result(members)
    return members, CheckOutcome(tuple(reasons), differences, recorded_result)


def _readable_result(members: Mapping[str, bytes]) -> Json | None:
    """Give the recorded result, or null. Only the pinned schema can say what its form is."""
    schema = members.get(SCHEMA)
    if RESULT not in members or schema is None or _hex(schema) != PAIRED_SCHEMA_SHA256:
        return None
    try:
        return _form(_document(members[RESULT]), _forms(schema, "$defs")["result"])
    except _Fault:
        return None


def _check_members(
    checked: CheckedFiles, members: dict[str, bytes], exact_upper: ExactUpper
) -> ExchangeCheck:
    for name, digest in (
        (SCHEMA, PAIRED_SCHEMA_SHA256),
        (TRAJECTORY_SCHEMA, TRAJECTORY_SCHEMA_SHA256),
    ):
        if _hex(members[name]) != digest:
            raise ExchangeRefusal("VERSION_NOT_READ", f"/{name}")
    recorded = _readable_result(members)
    try:
        if recorded is None:
            raise _Fault(SCHEMA_INVALID)
        documents = _documents(members)
    except _Fault as fault:
        return ExchangeCheck(checked, CheckOutcome((fault.reason,), recorded=recorded))
    return ExchangeCheck(
        checked,
        check_result(documents, recorded, exact_upper),
        documents.execution["source"]["runner_declaration"],
    )


def _documents(members: dict[str, bytes]) -> ExchangeDocuments:
    paired, companion = (
        _forms(members[SCHEMA], "$defs"),
        _forms(members[TRAJECTORY_SCHEMA], "documents"),
    )
    manifest = _inner_manifest(members, PAIRED_MANIFEST, paired["manifest"])
    trajectory_manifest = _inner_manifest(members, TRAJECTORY_MANIFEST, companion["manifest"])
    execution = _document(members[EXECUTION])
    # The contract of the question has its own code for a wrong form of the locked values.
    if not _comparison_form(members[SCHEMA])(execution.get("comparison")):
        refuse_comparison_form(execution.get("comparison"))
    _form(execution, paired["execution"])
    # The bytes of the rows are not needed after this.
    rows = _rows(members.pop(ROWS), paired["row"])
    return ExchangeDocuments(
        execution=execution,
        rows=rows,
        paired_manifest=manifest,
        paired_manifest_sha256=digest_bytes(members[PAIRED_MANIFEST]),
        trajectory=_trajectory(members[TRAJECTORY], members[TRAJECTORY_SCHEMA], companion),
        trajectory_manifest=trajectory_manifest,
    )


@cache
def _forms(schema: bytes, container: str) -> Mapping[str, Check]:
    """Make the checks from pinned bytes. The caller compared their hash."""
    definitions = cast(Json, decode_json(schema, MAX_DEPTH))[container]
    return {name: compile_schema(definition) for name, definition in definitions.items()}


@cache
def _comparison_form(schema: bytes) -> Check:
    document = cast(Json, decode_json(schema, MAX_DEPTH))["$defs"]["execution"]
    return compile_schema(document["properties"]["comparison"])


def _form(value: Json, check: Check) -> Json:
    if not check(value):
        raise _Fault(SCHEMA_INVALID)
    return value


def _document(data: bytes) -> Json:
    """Decode a small document whose bytes are its canonical JSON and one newline."""
    try:
        value = decode_json(data, MAX_DEPTH)
        canonical = goppi_canonical_bytes(value, large_integers=True) + b"\n"
    except DecodeError:
        raise _Fault(SCHEMA_INVALID) from None
    except CanonicalizationError:
        raise _Fault(NOT_CANONICAL) from None
    if type(value) is not dict:
        raise _Fault(SCHEMA_INVALID)
    if canonical != data:
        raise _Fault(NOT_CANONICAL)
    return cast(Json, value)


def _part(data: bytes, values: int, check: Check, location: str) -> Json:
    """Decode one part of a large file with the fast decoder and compare its canonical form.

    The fast encoder is equal to the canonical form for each value that can pass the check: such a
    value has only integers in the safe range, and only the ASCII keys of a pinned schema.
    """
    _check_texts(data, MAX_TEXT_BYTES, location)
    if _has_more_values(data, values):
        raise _Fault(SCHEMA_INVALID)
    try:
        text = data.decode("utf-8")
        value = json.loads(text)
        del text
        canonical = _encode(value).encode("utf-8")
    except (ValueError, RecursionError):
        raise _Fault(SCHEMA_INVALID) from None
    if canonical != data:
        raise _Fault(NOT_CANONICAL)
    return _form(value, check)


def _closing_quote(data: bytes, start: int) -> int:
    """Find the unescaped closing quote of a JSON string token, or -1 if unclosed."""
    end = data.find(b'"', start + 1)
    while end > 0:
        back = end - 1
        while back > start and data[back] == _BACKSLASH:
            back -= 1
        if (end - 1 - back) % 2 == 0:
            return end
        end = data.find(b'"', end + 1)
    return -1


def _check_texts(data: bytes, limit: int, location: str) -> None:
    """Refuse an oversized JSON string token before UTF-8 decoding expands its memory."""
    if len(data) <= limit:
        return
    position = 0
    while (start := data.find(b'"', position)) >= 0:
        end = _closing_quote(data, start)
        if end < 0:
            raise _Fault(SCHEMA_INVALID)
        if end - start - 1 > limit:
            raise ExchangeRefusal("RECORD_TOO_LARGE", location)
        position = end + 1


def _has_more_values(data: bytes, limit: int) -> bool:
    """Tell if JSON text has more values than the limit, before memory is used for them."""
    if data.count(b",") + data.count(b"[") + data.count(b"{") < limit:
        return False
    # A text can have these characters, so count what is outside of the texts.
    return any(count > 2 * limit for count, _ in enumerate(_TOKEN.finditer(data)))


def _rows(data: bytes, check: Check) -> list[Json]:
    if data and not data.endswith(b"\n"):
        raise _Fault(NOT_CANONICAL)
    if data.count(b"\n") > MAX_ROWS:
        raise ExchangeRefusal("RECORD_TOO_LARGE", f"/{ROWS}")
    location = f"/{ROWS}"
    rows: list[Json] = []
    start = 0
    while (end := data.find(b"\n", start)) >= 0:
        rows.append(_part(data[start:end], _ROW_VALUES, check, location))
        start = end + 1
    return rows


def _inner_manifest(members: Mapping[str, bytes], name: str, check: Check) -> Json:
    """Bind the files of one directory to its manifest, and the manifest to its own digest."""
    names, domain = _INNER[name]
    manifest = _form(_document(members[name]), check)
    files = [
        {
            "path": path.partition("/")[2],
            "sha256": digest_bytes(members[path]),
            "bytes": len(members[path]),
        }
        for path in names
    ]
    payload = {key: value for key, value in manifest.items() if key != "content_digest"}
    text = goppi_canonical_bytes(payload, large_integers=True).decode("utf-8")
    if (
        manifest["files"] != files
        or length_prefixed_digest((domain, text)) != manifest["content_digest"]
    ):
        raise _Fault(DIGEST_MISMATCH)
    return manifest


def _trajectory(data: bytes, schema: bytes, forms: Mapping[str, Check]) -> Json:
    """Check a trajectory one unit at a time, and decode each unit again when it is read."""
    starts = _unit_starts(data)
    end = len(data) - len(_TRAJECTORY_END)
    if data[end:] != _TRAJECTORY_END:
        raise _Fault(NOT_CANONICAL)
    head = data[: starts[0]] if starts else data[:end]
    location = f"/{TRAJECTORY}"
    trajectory = _part(head + b"]}", _ROW_VALUES, forms["trajectory"], location)
    spans: list[tuple[int, int]] = []
    if starts:
        check = _unit_form(schema)
        for start, following in zip(starts, [*starts[1:], None], strict=True):
            # One comma is between two units.
            stop = end if following is None else following - 1
            if following is not None and data[stop : stop + 1] != b",":
                raise _Fault(NOT_CANONICAL)
            _part(data[start:stop], _UNIT_VALUES, check, location)
            spans.append((start, stop))
    trajectory["units"] = _Units(data, spans)
    return trajectory


def _unit_starts(data: bytes) -> list[int]:
    starts: list[int] = []
    place = data.find(_UNIT_START)
    while place >= 0:
        starts.append(place)
        if len(starts) > MAX_UNITS:
            raise _Fault(SCHEMA_INVALID)
        place = data.find(_UNIT_START, place + 1)
    return starts


@cache
def _unit_form(schema: bytes) -> Check:
    document = cast(Json, decode_json(schema, MAX_DEPTH))["documents"]["trajectory"]
    return compile_schema(document["properties"]["units"]["items"])


class _Units(Sequence[Json]):
    """Units that were already checked. Only the unit that is read is in memory."""

    def __init__(self, data: bytes, spans: Sequence[tuple[int, int]]) -> None:
        self._data, self._spans = data, spans

    def __len__(self) -> int:
        return len(self._spans)

    def __iter__(self) -> Iterator[Json]:
        return (self[index] for index in range(len(self)))

    @overload
    def __getitem__(self, index: int) -> Json: ...
    @overload
    def __getitem__(self, index: slice) -> list[Json]: ...
    def __getitem__(self, index: int | slice) -> Json | list[Json]:
        if isinstance(index, slice):
            return [self[place] for place in range(len(self))[index]]
        start, stop = self._spans[index]
        return cast(Json, json.loads(self._data[start:stop].decode("utf-8")))
