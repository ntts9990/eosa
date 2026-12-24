"""Bind the configuration-selected Goppi verifier to a closed external v1 capture."""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Final, cast

from eosa_core.canonical import CanonicalizationError

from eosa.instrument.evidence.common_paired import CommonPairedError
from eosa.instrument.evidence.goppi_identity import goppi_canonical_bytes, length_prefixed_digest
from eosa.instrument.evidence.statistics_external_paired import (
    MAX_ROWS,
    SCOPE,
    TRACE_CLAIMS,
    Document,
    ExternalPairedError,
    ExternalProjection,
    execution_verifier,
    grading_accounting,
    project_external_paired,
    retry_limit,
    same_document,
)
from eosa.instrument.ingest.goppi_trajectory import (
    TrajectoryInputError,
    require_verifier_response_size,
    verifier_binding_error,
)
from eosa.instrument.ingest.goppi_verifier import GoppiCliVerifier
from eosa.instrument.ingest.local_capture import (
    CapturedBytes,
    CaptureError,
    CapturePolicy,
    RootReader,
    decode_captured_object,
    write_private_snapshot,
)
from eosa.instrument.ingest.transport import DecodeError, decode_json

_PAIRED = ("rows.jsonl", "execution.json", "schema.json", "manifest.json")
_TRAJECTORY = ("trajectory.json", "schema.json", "manifest.json")
_FAMILIES: Final = {"paired": _PAIRED, "trajectory": _TRAJECTORY}
_MIB = 1_048_576
_DEPTH = 32
_MEMBERS: Final = {
    f"{family}/{name}": 16 * _MIB if name == "rows.jsonl" else _MIB
    for family, names in _FAMILIES.items()
    for name in names
}
_POLICY = CapturePolicy(len(_MEMBERS), 16 * _MIB, sum(_MEMBERS.values()), 2)
_VERIFICATION = "goppi.external_paired_verification.v1"
# Each other reason is INVALID_INPUT.
_REASON_CODES: Final = {
    "EXTERNAL_PAIRED_PROFILE_REQUIRED": "UNSUPPORTED_FORMAT",
    "EXTERNAL_PAIRED_EXPORT_AGAIN_REQUIRED": "UNSUPPORTED_FORMAT",
    "EXTERNAL_PAIRED_ATTACHMENT_HISTORY_MISMATCH": "INPUT_BINDING_MISMATCH",
}
type Capture = dict[str, CapturedBytes]


def _capture(root: Path) -> Capture:
    with RootReader.open(root, _POLICY) as reader:
        return reader.capture_exact_tree(_MEMBERS)


def _document(captured: Capture, name: str) -> Document:
    return decode_captured_object(captured[name], max_depth=_DEPTH, location="/exchange/" + name)


def _decode_rows(captured: CapturedBytes) -> tuple[Document, ...]:
    lines = captured.data.split(b"\n", MAX_ROWS + 1)
    if len(lines) > MAX_ROWS + 1:
        raise ExternalPairedError("EXTERNAL_PAIRED_COUNT_MISMATCH")
    if lines[-1] != b"":
        raise ExternalPairedError("EXTERNAL_PAIRED_ROWS_INVALID")
    rows: list[Document] = []
    for line in lines[:-1]:
        value = decode_json(line, _DEPTH)
        row = cast(Document, value) if isinstance(value, dict) else None
        if row is None or goppi_canonical_bytes(row) != line:
            raise ExternalPairedError("EXTERNAL_PAIRED_ROWS_INVALID")
        rows.append(row)
    return tuple(rows)


def _producer_digest(domain: str, document: Document) -> str:
    return length_prefixed_digest((domain, goppi_canonical_bytes(document).decode("utf-8")))


def _manifest_digest(
    captured: Capture,
    family: str,
    common: Document,
    import_id: str,
) -> str:
    expected: Document = {
        **common,
        "schema": f"goppi.external_{family}_exchange.manifest.v1",
        "format_scope": SCOPE,
        "import_id": import_id,
        "files": [
            {
                "path": name,
                "sha256": captured[f"{family}/{name}"].sha256,
                "bytes": captured[f"{family}/{name}"].size,
            }
            for name in _FAMILIES[family][:-1]
        ],
    }
    digest = _producer_digest(f"goppi:external-{family}-manifest:v1", expected)
    expected["content_digest"] = digest
    if captured[f"{family}/manifest.json"].data != goppi_canonical_bytes(expected) + b"\n":
        raise ExternalPairedError("EXTERNAL_PAIRED_MANIFEST_MISMATCH")
    return digest


def _verifier_slot(row: Document) -> Document:
    verifier, result = row.get("verifier"), row.get("result")
    if not isinstance(verifier, dict) or not isinstance(result, dict):
        raise ExternalPairedError("EXTERNAL_PAIRED_SLOT_HISTORY_INVALID")
    return {
        "slot_key": row.get("slot_key"),
        "history": row.get("slot_history"),
        "outcome_origin": cast(Document, verifier).get("outcome_origin"),
        "result_status": cast(Document, result).get("status"),
    }


def _binding(
    captured: Capture,
    execution: Document,
    rows: tuple[Document, ...],
    trajectory: Document,
    origin: str,
) -> Document:
    count = len(rows)
    import_id = execution.get("import_id")
    if not isinstance(import_id, str) or not import_id:
        raise ExternalPairedError("EXTERNAL_PAIRED_PROFILE_REQUIRED")
    paired = _manifest_digest(
        captured,
        "paired",
        {
            "status": "complete",
            "row_count": count,
        },
        import_id,
    )
    crosslink: Document = {
        "paired_manifest_digest": paired,
        "paired_manifest_sha256": captured["paired/manifest.json"].sha256,
    }
    if any(trajectory.get(key) != value for key, value in crosslink.items()):
        raise ExternalPairedError("EXTERNAL_PAIRED_MANIFEST_MISMATCH")
    companion = _manifest_digest(captured, "trajectory", crosslink, import_id)
    slots = [_verifier_slot(row) for row in rows]
    grading = grading_accounting(slots)
    return {
        "schema": _VERIFICATION,
        "verified": True,
        "format_scope": SCOPE,
        "import_id": import_id,
        "row_count": count,
        "unsupported_units": count,
        "outcome_origin": origin,
        "paired_manifest_digest": paired,
        "trajectory_manifest_digest": companion,
        "file_sha256": {
            family: {name: captured[f"{family}/{name}"].sha256 for name in names}
            for family, names in _FAMILIES.items()
        },
        "slots": slots,
        "claims": grading.claims,
        "origin_counts": grading.origin_counts(),
        "integrity_scope": "self_consistent_content_closure",
        "authenticity": "content_digest_only",
    }


def _check_response(raw: bytes, binding: Document) -> None:
    require_verifier_response_size(raw, location="/verifier")
    try:
        decoded = decode_json(raw, _DEPTH)
        envelope = cast(Document, decoded) if isinstance(decoded, dict) else {}
        data_value = envelope.get("data")
        data = cast(Document, data_value) if isinstance(data_value, dict) else {}
        expected: Document = {
            "schema": "goppi.command_result.v1",
            "command": "run",
            "status": "success",
            "code": "COMMAND_COMPLETED",
            "exit_code": 0,
            "data": data,
            "human_review": "required",
            "merge_authorized": False,
            "revert_authorized": False,
        }
        expected["content_digest"] = _producer_digest("goppi:command-result:v1", expected)
        if (
            type(envelope.get("exit_code")) is not int
            or data.get("schema") != _VERIFICATION
            or not same_document(envelope, expected)
        ):
            raise DecodeError("EXTERNAL_VERIFIER_ENVELOPE_INVALID")
        matches = (
            type(data.get("row_count")) is int
            and type(data.get("unsupported_units")) is int
            and same_document(data, binding)
        )
    except (DecodeError, CanonicalizationError):
        raise TrajectoryInputError(
            "UNSUPPORTED_FORMAT",
            "GOPPI_EXTERNAL_VERIFIER_RESPONSE_UNSUPPORTED",
            "/verifier",
        ) from None
    if not matches:
        raise verifier_binding_error(
            "GOPPI_EXTERNAL_VERIFIER_BINDING_MISMATCH", location="/verifier",
        )


def _check_snapshot(snapshot: Path, captured: Capture) -> None:
    try:
        unchanged = _capture(snapshot) == captured
    except CaptureError:
        unchanged = False
    if not unchanged:
        raise verifier_binding_error(
            "GOPPI_VERIFIER_SNAPSHOT_CHANGED", location="/verifier",
        )


def _schema_headers(captured: Capture) -> None:
    for family, fields in (
        ("paired", {"row", "execution", "manifest"}),
        ("trajectory", {"document", "manifest"}),
    ):
        schema = _document(captured, f"{family}/schema.json")
        if (
            schema.keys() != fields | {"schema", "format_scope"}
            or schema["schema"] != f"goppi.external_{family}_exchange.schema.v1"
            or schema["format_scope"] != SCOPE
            or any(not isinstance(schema[key], dict) for key in fields)
        ):
            raise ExternalPairedError("EXTERNAL_PAIRED_PROFILE_REQUIRED")


def _verify(captured: Capture, binding: Document, executable: Path | None) -> None:
    try:
        with tempfile.TemporaryDirectory(prefix="eosa-external-paired-") as temporary:
            snapshot = Path(temporary).resolve()
            write_private_snapshot(snapshot, captured, tuple(_FAMILIES))
            _check_response(GoppiCliVerifier(executable).verify(snapshot), binding)
            _check_snapshot(snapshot, captured)
    except OSError:
        raise TrajectoryInputError(
            "SOURCE_READ_FAILED",
            "EXTERNAL_PAIRED_SNAPSHOT_FAILED",
            "/verifier",
        ) from None


def read_external_paired(
    exchange: Path,
    *,
    stage: str,
    split: str,
    goppi_executable: Path | None = None,
) -> tuple[ExternalProjection, Document]:
    """Return the bound projection, limited source metadata and condition counts."""
    captured = _capture(exchange)
    try:
        _schema_headers(captured)
        execution = _document(captured, "paired/execution.json")
        trajectory = _document(captured, "trajectory/trajectory.json")
        if (
            execution.get("schema") != "goppi.external_paired_exchange.execution.v1"
            or trajectory.get("schema") != "goppi.external_trajectory_exchange.document.v1"
            or execution.get("format_scope") != SCOPE
            or trajectory.get("format_scope") != SCOPE
        ):
            raise ExternalPairedError("EXTERNAL_PAIRED_PROFILE_REQUIRED")
        counts = execution.get("counts")
        if isinstance(counts, dict) and "origin_counts" not in counts:
            # Earlier producers wrote the same schema name without grade-origin counts.
            raise ExternalPairedError("EXTERNAL_PAIRED_EXPORT_AGAIN_REQUIRED")
        rows = _decode_rows(captured["paired/rows.jsonl"])
        profile, origin = execution_verifier(execution)
        binding = _binding(captured, execution, rows, trajectory, origin)
        _verify(captured, binding, goppi_executable)
        projection = project_external_paired(
            execution,
            rows,
            trajectory,
            stage=stage,
            split=split,
        )
    except (DecodeError, CanonicalizationError):
        raise TrajectoryInputError(
            "INVALID_INPUT",
            "EXTERNAL_PAIRED_JSON_INVALID",
            "/exchange",
        ) from None
    except (ExternalPairedError, CommonPairedError) as exc:
        reason = exc.code if isinstance(exc, CommonPairedError) else str(exc)
        code = _REASON_CODES.get(reason, "INVALID_INPUT")
        raise TrajectoryInputError(code, reason, "/exchange") from None
    return (
        projection,
        {
            "kind": "verified_goppi_external_exchange",
            "verifier_response_schema": _VERIFICATION,
            "verifier_profile": profile,
            "declared_outcome_origin": origin,
            "max_infra_retries": retry_limit(execution),
            "external_judgment_transcribed": projection.grading.claims[
                "external_judgment_transcribed"
            ],
            **{
                key: binding[key]
                for key in (
                    "verified",
                    "format_scope",
                    "row_count",
                    "unsupported_units",
                    "paired_manifest_digest",
                    "trajectory_manifest_digest",
                    "file_sha256",
                    "integrity_scope",
                    "authenticity",
                )
            },
            **TRACE_CLAIMS,
            "declaration_precedes_external_execution": "unverified",
            "independent_provenance_established": False,
        },
    )
