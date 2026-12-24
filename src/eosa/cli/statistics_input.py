"""Bounded statistics input admission and raw file identity."""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from pathlib import Path
from typing import cast

from eosa._json import DecodeError, decode_json
from eosa.cli.evidence import EvidenceError
from eosa.cli.local_json import read_source, validate
from eosa.instrument.evidence.paired_binary import OUTPUT_MAX_BYTES
from eosa.instrument.evidence.statistics_report_binding import Artifact
from eosa.instrument.evidence.statistics_selection import (
    COST_INPUT_SCHEMA,
    INPUT_SCHEMA_V2,
    SelectionInputError,
    result_value_keys_present,
)
from eosa.instrument.evidence.statistics_selection import (
    INPUT_SCHEMA as DECLARATION_SCHEMA,
)
from eosa.instrument.ingest.schema import packaged_validator

DECLARATION_MAX_BYTES = 64 * 1024
# The shared contract numbers the root object at depth zero. The decoder counts it at one.
JSON_DECODER_MAX_DEPTH = 17


def common_input_error(
    reason: str,
    location: str,
    *,
    code: str = "INVALID_INPUT",
    accepted_formats: Sequence[str] = (),
) -> EvidenceError:
    """Use one bounded error projection for the new statistics commands."""
    return EvidenceError(code, reason, location, accepted_formats=accepted_formats)


def _sha(raw: bytes) -> str:
    return "sha256:" + hashlib.sha256(raw).hexdigest()


def decoded_object(path: Path, *, location: str, maximum: int) -> tuple[dict[str, object], str]:
    """Read one bounded JSON object and its file-byte identity before schema checks."""
    raw = read_source(path, maximum, location, "INVALID_INPUT", EvidenceError)
    try:
        decoded = decode_json(raw, JSON_DECODER_MAX_DEPTH)
    except DecodeError as exc:
        if exc.args == ("DEPTH_LIMIT_EXCEEDED",):
            raise common_input_error(
                "DEPTH_LIMIT_EXCEEDED", location, code="INPUT_LIMIT_EXCEEDED"
            ) from None
        raise common_input_error("INVALID_JSON_INPUT", location) from None
    if type(decoded) is not dict:
        raise common_input_error("OBJECT_REQUIRED", location)
    return cast(dict[str, object], decoded), _sha(raw)


def validated_file(
    path: Path, *, schema: str, location: str, maximum: int
) -> tuple[dict[str, object], str]:
    document, identity = decoded_object(path, location=location, maximum=maximum)
    validate(packaged_validator(schema), document, EvidenceError, "INVALID_INPUT", location)
    return document, identity


def read_report_pair(path: Path | None) -> Artifact | None:
    """Read optional paired accounting and bind the selected file bytes."""
    if path is None:
        return None
    document, identity = validated_file(
        path, schema="paired_binary_evidence.v1", location="/pair_binary",
        maximum=OUTPUT_MAX_BYTES,
    )
    return Artifact(document, identity)


def read_declaration(path: Path, *, location: str = "/input") -> tuple[dict[str, object], str]:
    """Refuse result values first, then apply the closed declaration schema."""
    document, identity = decoded_object(path, location=location, maximum=DECLARATION_MAX_BYTES)
    try:
        if result_value_keys_present(document):
            raise common_input_error("RESULT_VALUES_NOT_ALLOWED", location)
    except SelectionInputError as exc:
        raise common_input_error(exc.code, location, code="INPUT_LIMIT_EXCEEDED") from exc
    delivered = document.get("schema")
    schema = (
        cast(str, delivered) if delivered in (COST_INPUT_SCHEMA, INPUT_SCHEMA_V2)
        else DECLARATION_SCHEMA
    )
    validate(
        packaged_validator(schema), document, EvidenceError, "INVALID_INPUT", location
    )
    return document, identity
