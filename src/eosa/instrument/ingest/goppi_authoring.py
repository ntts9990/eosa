"""Read one public authoring exchange and bind an offline Goppi report."""

from __future__ import annotations

import os
import re
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Protocol, cast

from eosa.instrument.evidence.goppi_authoring import (
    MEMBERS,
    RESULT_SCHEMA,
    AuthoringInputError,
    review_authoring_exchange,
)
from eosa.instrument.evidence.goppi_identity import goppi_canonical_bytes
from eosa.instrument.ingest.goppi_verifier import (
    STDOUT_MAX_BYTES,
    GoppiCliVerifier,
    VerifierError,
)
from eosa.instrument.ingest.local_capture import (
    CapturedBytes,
    CaptureError,
    CapturePolicy,
    RootReader,
    decode_captured_object,
)
from eosa.instrument.ingest.schema import SchemaConfigurationError, packaged_validator
from eosa.instrument.ingest.transport import DecodeError, decode_json

FILE_MAX = 8 * 1024 * 1024
_DIGEST = re.compile(r"sha256:[0-9a-f]{64}\Z")
POLICY = CapturePolicy(5, FILE_MAX, FILE_MAX * 5, 1)
_CORE = ("manifest.json", "draft-binding.json", "authoring-view.json")
_LAYOUTS = (
    _CORE,
    (*_CORE, "generation.json"),
    (*_CORE, "evalset-approval.json"),
    MEMBERS,
)


class AuthoringVerifier(Protocol):
    """Return bounded raw JSON about the private snapshot."""

    def verify(self, snapshot: Path) -> bytes: ...


def _capture(exchange: Path) -> dict[str, CapturedBytes]:
    for names in _LAYOUTS:
        try:
            with RootReader.open(exchange, POLICY) as reader:
                return reader.capture_exact_tree({name: FILE_MAX for name in names})
        except CaptureError as exc:
            if exc.reason != "CAPTURE_TOPOLOGY_INVALID":
                raise
    raise AuthoringInputError("INVALID_INPUT", "AUTHORING_COMPLETE_HANDOFF_REQUIRED")


def _write_snapshot(snapshot: Path, captured: Mapping[str, CapturedBytes]) -> None:
    os.chmod(snapshot, 0o700)
    for name, member in captured.items():
        descriptor = os.open(snapshot / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(member.data)


def _postcheck(snapshot: Path, captured: Mapping[str, CapturedBytes]) -> None:
    try:
        observed = _capture(snapshot)
    except (CaptureError, AuthoringInputError):
        raise AuthoringInputError(
            "INPUT_BINDING_MISMATCH", "AUTHORING_SNAPSHOT_CHANGED", "/verifier"
        ) from None
    if observed != captured:
        raise AuthoringInputError(
            "INPUT_BINDING_MISMATCH", "AUTHORING_SNAPSHOT_CHANGED", "/verifier"
        )


def _response(raw: bytes, report: dict[str, object]) -> None:
    if type(raw) is not bytes or len(raw) > STDOUT_MAX_BYTES:
        raise AuthoringInputError(
            "OUTPUT_LIMIT_EXCEEDED", "GOPPI_VERIFIER_OUTPUT_LIMIT", "/verifier"
        )
    try:
        parsed = decode_json(raw, 32)
    except DecodeError:
        raise AuthoringInputError(
            "INVALID_INPUT", "GOPPI_VERIFIER_RESPONSE_INVALID", "/verifier"
        ) from None
    if type(parsed) is not dict:
        raise AuthoringInputError(
            "UNSUPPORTED_FORMAT", "GOPPI_VERIFIER_RESPONSE_UNSUPPORTED", "/verifier"
        )
    envelope = cast(dict[str, Any], parsed)
    if set(envelope) != {
        "schema",
        "command",
        "status",
        "code",
        "exit_code",
        "data",
        "human_review",
        "merge_authorized",
        "revert_authorized",
        "content_digest",
    }:
        raise AuthoringInputError(
            "UNSUPPORTED_FORMAT", "GOPPI_VERIFIER_RESPONSE_UNSUPPORTED", "/verifier"
        )
    data_value: object = envelope["data"]
    if type(data_value) is not dict:
        raise AuthoringInputError(
            "UNSUPPORTED_FORMAT", "GOPPI_VERIFIER_RESPONSE_UNSUPPORTED", "/verifier"
        )
    data = cast(dict[str, Any], data_value)
    expected = {
        "schema": "goppi.evalset_authoring_exchange_verify_result.v1",
        "action": "evalset_verify_authoring_exchange",
        "state": report["state"],
        "draft_digest": cast(dict[str, Any], report["public_draft"])["draft_digest"],
        "approval_receipt_digest": (
            None
            if report["approval"] is None
            else cast(dict[str, Any], report["approval"])["content_digest"]
        ),
        "generation_digest": (
            None
            if report["generation"] is None
            else cast(dict[str, Any], report["generation"])["generation_digest"]
        ),
        "manifest_digest": report["manifest_digest"],
        "integrity_scope": "self_consistent_content_closure",
        "authenticity": "content_digest_only",
        "private_draft_digest_independently_recomputed": False,
        "profile_criteria_sealed": False,
        "independent_provenance_established": False,
        "next_command": None,
    }
    if (
        set(data) != set(expected)
        or envelope["schema"] != "goppi.command_result.v1"
        or envelope["command"] != "evalset"
        or envelope["status"] != "success"
        or envelope["code"] != "COMMAND_COMPLETED"
        or type(envelope["exit_code"]) is not int
        or envelope["exit_code"] != 0
        or envelope["human_review"] != "required"
        or envelope["merge_authorized"] is not False
        or envelope["revert_authorized"] is not False
        or type(envelope["content_digest"]) is not str
        or _DIGEST.fullmatch(envelope["content_digest"]) is None
    ):
        raise AuthoringInputError(
            "UNSUPPORTED_FORMAT", "GOPPI_VERIFIER_RESPONSE_UNSUPPORTED", "/verifier"
        )
    if any(
        type(data[key]) is not type(value) or data[key] != value for key, value in expected.items()
    ):
        raise AuthoringInputError(
            "INPUT_BINDING_MISMATCH", "GOPPI_VERIFIER_BINDING_MISMATCH", "/verifier"
        )


def audit_authoring_exchange(
    exchange: Path,
    *,
    verifier: AuthoringVerifier | None = None,
    goppi_executable: object = None,
) -> dict[str, object]:
    """Audit the public bytes without endorsing private draft or source identities."""
    if verifier is not None and goppi_executable is not None:
        raise AuthoringInputError(
            "USAGE_ERROR", "AUTHORING_VERIFIER_SELECTION_AMBIGUOUS", "/verifier"
        )
    if goppi_executable is not None and not isinstance(goppi_executable, Path):
        raise AuthoringInputError(
            "USAGE_ERROR", "AUTHORING_VERIFIER_EXECUTABLE_INVALID", "/goppi_executable"
        )
    selected = (
        verifier
        if verifier is not None
        else GoppiCliVerifier(goppi_executable, command=("evalset", "verify-authoring-exchange"))
    )
    source = (
        "caller_supplied_python_port" if verifier is not None else "operator_configured_executable"
    )
    validator = packaged_validator(RESULT_SCHEMA)
    captured = _capture(exchange)
    documents = {
        name: decode_captured_object(member, max_depth=32, location="/exchange/" + name)
        for name, member in captured.items()
    }
    report = review_authoring_exchange(
        documents,
        {name: member.data for name, member in captured.items()},
        {name: (member.sha256, member.size) for name, member in captured.items()},
    )
    try:
        with tempfile.TemporaryDirectory(prefix="eosa-authoring-") as directory:
            snapshot = Path(directory).resolve()
            _write_snapshot(snapshot, captured)
            _response(selected.verify(snapshot), report)
            _postcheck(snapshot, captured)
    except VerifierError as exc:
        raise AuthoringInputError(exc.code, exc.reason, "/verifier") from None
    except OSError:
        raise AuthoringInputError(
            "SOURCE_READ_FAILED", "AUTHORING_SNAPSHOT_FAILED", "/verifier"
        ) from None
    cast(dict[str, object], report["trust_scope"]).update(
        verifier_report_state="report_accepted",
        verifier_source=source,
    )
    try:
        validator.validate(report)  # pyright: ignore[reportUnknownMemberType]
    except Exception as exc:
        raise SchemaConfigurationError("AUTHORING_RESULT_CONTRACT_FAILED") from exc
    if len(goppi_canonical_bytes(report)) + 1 > FILE_MAX:
        raise AuthoringInputError("OUTPUT_LIMIT_EXCEEDED", "AUTHORING_REPORT_LIMIT", "/result")
    return report
