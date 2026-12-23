"""Check from their bytes alone whether the files of a Goppi paired exchange agree.

A consistent result means that the seven files agree with each other and with the pinned
exchange contract. It does not show that the run happened. An exchange that was rewritten as a
whole, with every record, count and digest made to agree, also passes. The
`source_result_authentication_tag` needs a key that the exchange does not contain, so this
module compares its two copies but cannot check it.

The result is a Python value. The names of the refusal reasons can change until eosa and Goppi
agree on an output format.

This module starts no process, opens no network connection and writes nothing.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from types import MappingProxyType
from typing import Any, Final, Literal, cast

from eosa_core.canonical import CanonicalizationError, digest_bytes
from jsonschema import Draft202012Validator, validators
from jsonschema.exceptions import ValidationError

from eosa.instrument.evidence.goppi_exchange_consistency import (
    ExchangeDocuments,
    ExchangeInconsistency,
    Json,
    check_v1,
    check_v2,
)
from eosa.instrument.evidence.goppi_identity import goppi_canonical_bytes, length_prefixed_digest
from eosa.instrument.evidence.goppi_trajectory import (
    EXTENDED_PAIRED_SCHEMA_DIGEST,
    MAX_ROWS,
    MEMBERS,
)
from eosa.instrument.ingest.local_capture import CaptureError, CapturePolicy, RootReader
from eosa.instrument.ingest.transport import DecodeError, decode_json

FAMILY_MAX_BYTES: Final = 64 * 1024 * 1024
DOCUMENT_MAX_BYTES: Final = 1024 * 1024
MANIFEST_MAX_BYTES: Final = 64 * 1024
MAX_DEPTH: Final = 32
MEMBER_LIMITS: Final = MappingProxyType(
    {
        name: MANIFEST_MAX_BYTES
        if name.endswith("/manifest.json")
        else DOCUMENT_MAX_BYTES
        if name.endswith(("/schema.json", "/execution.json"))
        else FAMILY_MAX_BYTES
        for name in MEMBERS
    }
)
_POLICY = CapturePolicy(len(MEMBERS), FAMILY_MAX_BYTES, 2 * FAMILY_MAX_BYTES, 2)
_FAMILIES = {
    "paired": (
        ("rows.jsonl", "execution.json", "schema.json"),
        "goppi:paired-run-exchange-manifest:v1",
    ),
    "trajectory": (
        ("trajectory.json", "schema.json"),
        "goppi:paired-trajectory-exchange-manifest:v1",
    ),
}
_LIMIT_REASONS = frozenset(
    {"EXCHANGE_BYTE_LIMIT", "EXCHANGE_ROW_LIMIT", "EXCHANGE_SPAN_LIMIT", "EXCHANGE_JSON_DEPTH"}
)
_UNSUPPORTED_REASONS = frozenset(
    {
        "EXCHANGE_FORMAT_UNSUPPORTED",
        "EXCHANGE_FORMATS_MIXED",
        "EXCHANGE_FORMAT_RETIRED",
        "EXCHANGE_SCHEMA_NOT_IN_CONTRACT",
    }
)
_DECODE_REASONS = {
    "DEPTH_LIMIT_EXCEEDED": "EXCHANGE_JSON_DEPTH",
    "DUPLICATE_JSON_KEY": "EXCHANGE_JSON_DUPLICATE_KEY",
}


@dataclass(frozen=True)
class ExchangeFormat:
    """One exchange format: the schema bytes it accepts and its cross-document rules."""

    name: str
    paired_schemas: frozenset[str]
    trajectory_schemas: frozenset[str]
    check: Callable[[ExchangeDocuments], None]


# A new format adds one entry here. The published Goppi 0.0.6 verifier accepted an exchange with
# each of these schemas. The published 0.0.5 verifier accepted all but the second paired v2 schema.
# A schema.json with one of these digests is a known schema, so it can validate the other members.
FORMATS: Final[Mapping[str, ExchangeFormat]] = MappingProxyType(
    {
        "goppi.paired_run_exchange.execution.v1": ExchangeFormat(
            "v1",
            frozenset(
                {
                    # The exchange contract, 12,346 bytes.
                    "sha256:72dd71c70e6677c774643952bdc52f8a26cb34bd36531c5bf1abfd6a76d27ab8",
                    # The older v1 schema in fixtures/conformance/goppi-trajectory, 12,306 bytes.
                    "sha256:0e76595668255eecea653090b66d9948626fa55a01c2f947c1b5463440fe1c81",
                }
            ),
            frozenset(
                {
                    "sha256:deb84e4b465302e143e5f9b583fd429fac3fb18b69fbeac7414366fce5dcf6ea",
                    "sha256:56501dee20f0b2afc28066c6d8a2b8af04dbe31d62b46bd26107377be66cd8dd",
                }
            ),
            check_v1,
        ),
        "goppi.paired_run_exchange.execution.v2": ExchangeFormat(
            "v2",
            frozenset(
                {
                    "sha256:4deb9e768f2e31e198955597a78a10dada2da9acbbe712a5c498af198ebc553e",
                    # Only for an exchange with "not_sent". `check_v2` refuses other combinations.
                    EXTENDED_PAIRED_SCHEMA_DIGEST,
                }
            ),
            frozenset({"sha256:e322cf973985ce4ebc9b9d645f2ac3e73f0969d6b3f0be056a9294e0fb3e533d"}),
            check_v2,
        ),
    }
)
# Schema bytes that published npm packages of @ntts9990/goppi wrote. The published 0.0.5 and 0.0.6
# verifiers refused an exchange with each of them. The digests were computed from exports made with
# the packages that the values name.
RETIRED_SCHEMAS: Final[Mapping[str, str]] = MappingProxyType(
    {
        "sha256:e083e91c53652c9f5b7f0847123f147fd4a62bb09a8bf6aaa6d625b7e5f1242c": (
            "0.0.2 paired v1"
        ),
        "sha256:0dbde3bae61f2ff15f1df420f9ea09cb2b39f4141c11606f6ef97eacba10ca23": (
            "0.0.2 trajectory v1"
        ),
        "sha256:f73181df9dcb93c3179b54ad57b92c9645c92a570405fae8d1a9e15a779cbfb0": (
            "0.0.2 paired v2"
        ),
        "sha256:132608d4e117c1a36ef50779bc5a8046842d7613d2704fc38d30c22ffed77473": (
            "0.0.2 trajectory v2"
        ),
        "sha256:ceec340b3bcb8cdf750f6ec00aab440dfe527a673d65375d5a1c097b9dd15c8a": (
            "0.0.3 and 0.0.4 paired v1"
        ),
        "sha256:9c9a7fc5fef3b9e53ed0ad59cb19c906fd4e72c2ad19ed784263a48d4c591f0c": (
            "0.0.3 and 0.0.4 paired v2"
        ),
    }
)


@dataclass(frozen=True)
class ExchangeRefusal:
    """Why the exchange was refused. No text from the exchange is repeated."""

    code: str
    reason: str
    location: str


@dataclass(frozen=True)
class ExchangeFacts:
    """Values read from an exchange whose files agree with each other."""

    format: str
    cycle_status: str
    row_count: int
    paired_manifest_digest: str
    trajectory_manifest_digest: str
    availability_counts: Mapping[str, int]
    capture_profile: str


@dataclass(frozen=True)
class ExchangeIntegrity:
    """One outcome: the facts of a consistent exchange, or the refusal of another one."""

    facts: ExchangeFacts | None
    refusal: ExchangeRefusal | None
    scope: Literal["self_consistent_content_closure"] = "self_consistent_content_closure"
    source_authentication: Literal["not_checked"] = "not_checked"

    def __post_init__(self) -> None:
        if (self.facts is None) == (self.refusal is None):
            raise ValueError("EXCHANGE_INTEGRITY_REQUIRES_ONE_OUTCOME")

    @property
    def consistent(self) -> bool:
        return self.facts is not None


def check_goppi_exchange(exchange: Path) -> ExchangeIntegrity:
    """Read the outer directory once and check the bytes that were read.

    The path must have no symbolic link. A directory that changes during the read is refused.
    """
    try:
        with RootReader.open(exchange, _POLICY) as reader:
            captured = reader.capture_exact_tree(MEMBER_LIMITS)
    except CaptureError as exc:
        return ExchangeIntegrity(None, ExchangeRefusal(exc.code, exc.reason, exc.location))
    return check_goppi_exchange_bytes({name: item.data for name, item in captured.items()})


def check_goppi_exchange_bytes(members: Mapping[str, bytes]) -> ExchangeIntegrity:
    """Check bytes that the caller already read, without any file access."""
    try:
        return ExchangeIntegrity(_check(dict(members)), None)
    except ExchangeInconsistency as exc:
        return ExchangeIntegrity(None, ExchangeRefusal(_code(exc.reason), exc.reason, exc.location))


def _code(reason: str) -> str:
    if reason in _LIMIT_REASONS:
        return "INPUT_LIMIT_EXCEEDED"
    return "UNSUPPORTED_FORMAT" if reason in _UNSUPPORTED_REASONS else "INVALID_INPUT"


def _check(members: Mapping[str, bytes]) -> ExchangeFacts:
    _check_members(members)
    # An unknown format can have another manifest, so the format comes first.
    execution = _decode(members["paired/execution.json"], "/paired/execution.json")
    contract = _select_format(execution)
    manifests = {family: _check_manifest(members, family) for family in _FAMILIES}
    _check_schemas(contract, members)
    paired = _validators(members["paired/schema.json"], "$defs")
    companion = _validators(members["trajectory/schema.json"], "documents")
    _validate(paired["manifest"], manifests["paired"], "/paired/manifest.json")
    _validate(paired["execution"], execution, "/paired/execution.json")
    _validate(companion["manifest"], manifests["trajectory"], "/trajectory/manifest.json")
    trajectory = _decode(members["trajectory/trajectory.json"], "/trajectory/trajectory.json")
    _validate(companion["trajectory"], trajectory, "/trajectory/trajectory.json")
    documents = ExchangeDocuments(
        execution=execution,
        rows=_rows(members["paired/rows.jsonl"], paired["row"]),
        paired_manifest=manifests["paired"],
        paired_manifest_sha256=digest_bytes(members["paired/manifest.json"]),
        trajectory=trajectory,
        trajectory_manifest=manifests["trajectory"],
    )
    contract.check(documents)
    return ExchangeFacts(
        format=contract.name,
        cycle_status=execution["source"]["cycle_status"],
        row_count=len(documents.rows),
        paired_manifest_digest=manifests["paired"]["content_digest"],
        trajectory_manifest_digest=manifests["trajectory"]["content_digest"],
        availability_counts=MappingProxyType(dict(trajectory["availability_counts"])),
        capture_profile=trajectory["profile"],
    )


def _check_members(members: Mapping[str, bytes]) -> None:
    if set(members) != set(MEMBERS):
        raise ExchangeInconsistency("EXCHANGE_MEMBERS_INVALID", "")
    for name, limit in MEMBER_LIMITS.items():
        if len(members[name]) > limit:
            raise ExchangeInconsistency("EXCHANGE_BYTE_LIMIT", f"/{name}")
    for family in _FAMILIES:
        if sum(len(members[n]) for n in MEMBERS if n.startswith(f"{family}/")) > FAMILY_MAX_BYTES:
            raise ExchangeInconsistency("EXCHANGE_BYTE_LIMIT", f"/{family}")


def _decode(data: bytes, location: str) -> Json:
    """Decode one object whose bytes are its canonical JSON and one newline."""
    try:
        value = decode_json(data, MAX_DEPTH)
        canonical = goppi_canonical_bytes(value, large_integers=True) + b"\n"
    except DecodeError as exc:
        reason = _DECODE_REASONS.get(str(exc), "EXCHANGE_JSON_INVALID")
        raise ExchangeInconsistency(reason, location) from None
    except CanonicalizationError:
        raise ExchangeInconsistency("EXCHANGE_JSON_NOT_CANONICAL", location) from None
    if type(value) is not dict:
        raise ExchangeInconsistency("EXCHANGE_SHAPE_INVALID", location)
    if canonical != data:
        raise ExchangeInconsistency("EXCHANGE_JSON_NOT_CANONICAL", location)
    return cast(Json, value)


def _check_manifest(members: Mapping[str, bytes], family: str) -> Json:
    """Bind the other files of one family to its manifest, then the manifest to its digest."""
    names, domain = _FAMILIES[family]
    location = f"/{family}/manifest.json"
    manifest = _decode(members[f"{family}/manifest.json"], location)
    files = [
        {"path": name, "sha256": digest_bytes(data), "bytes": len(data)}
        for name in names
        for data in (members[f"{family}/{name}"],)
    ]
    if manifest.get("files") != files:
        raise ExchangeInconsistency("EXCHANGE_FILE_HASH_MISMATCH", f"{location}/files")
    payload = {name: value for name, value in manifest.items() if name != "content_digest"}
    text = goppi_canonical_bytes(payload, large_integers=True).decode("utf-8")
    digest = length_prefixed_digest((domain, text))
    if manifest.get("content_digest") != digest:
        raise ExchangeInconsistency(
            "EXCHANGE_MANIFEST_DIGEST_MISMATCH", f"{location}/content_digest"
        )
    return manifest


def _select_format(execution: Json) -> ExchangeFormat:
    identifier: object = execution.get("schema")
    contract = FORMATS.get(identifier) if type(identifier) is str else None
    if contract is None:
        raise ExchangeInconsistency("EXCHANGE_FORMAT_UNSUPPORTED", "/paired/execution.json/schema")
    return contract


def _check_schemas(contract: ExchangeFormat, members: Mapping[str, bytes]) -> None:
    for name, accepted in (
        ("paired/schema.json", contract.paired_schemas),
        ("trajectory/schema.json", contract.trajectory_schemas),
    ):
        digest = digest_bytes(members[name])
        if digest not in accepted:
            raise ExchangeInconsistency(_schema_refusal(digest), f"/{name}")


def _schema_refusal(digest: str) -> str:
    """Tell an older or mixed export from schema bytes that no known export has."""
    if digest in RETIRED_SCHEMAS:
        return "EXCHANGE_FORMAT_RETIRED"
    if any(digest in item.paired_schemas | item.trajectory_schemas for item in FORMATS.values()):
        return "EXCHANGE_FORMATS_MIXED"
    return "EXCHANGE_SCHEMA_NOT_IN_CONTRACT"


def _pattern(validator: Any, pattern: str, instance: object, schema: object) -> Any:
    """Match like ECMAScript: ASCII classes, and `$` only at the end of the text."""
    del validator, schema
    if isinstance(instance, str) and (
        "\n" in instance or re.search(pattern, instance, re.ASCII) is None
    ):
        yield ValidationError("PATTERN_MISMATCH")


_ContractValidator = cast(Any, validators).extend(Draft202012Validator, {"pattern": _pattern})


@cache
def _validators(schema: bytes, container: str) -> Mapping[str, Any]:
    """Build validators from contract bytes. `_check_schemas` checked their digest."""
    definitions = cast(Json, decode_json(schema, MAX_DEPTH))[container]
    return MappingProxyType(
        {name: _ContractValidator(definition) for name, definition in definitions.items()}
    )


def _validate(validator: Any, document: Json, location: str) -> None:
    if not validator.is_valid(document):
        raise ExchangeInconsistency("EXCHANGE_SHAPE_INVALID", location)


def _rows(data: bytes, validator: Any) -> tuple[Json, ...]:
    # Split on the newline byte only, and stop soon after the limit.
    parts = data.split(b"\n", MAX_ROWS + 1)
    lines = [part + b"\n" for part in parts[:-1]] + ([parts[-1]] if parts[-1] else [])
    if len(lines) > MAX_ROWS:
        raise ExchangeInconsistency("EXCHANGE_ROW_LIMIT", "/paired/rows.jsonl")
    rows: list[Json] = []
    for index, line in enumerate(lines):
        location = f"/paired/rows.jsonl/{index}"
        row = _decode(line, location)
        _validate(validator, row, location)
        rows.append(row)
    return tuple(rows)
