"""Read one verified Goppi v2 exchange for the optional common statistic."""

from __future__ import annotations

from pathlib import Path
from typing import cast

from eosa.instrument.evidence.common_paired import CommonPairedError
from eosa.instrument.evidence.goppi_common_statistics import project_verified_stage
from eosa.instrument.ingest.goppi_trajectory import (
    TrajectoryInputError,
    audit_captured_goppi_trajectory,
    capture_goppi_trajectory,
    decode_captured_trajectory_rows,
)
from eosa.instrument.ingest.local_capture import decode_captured_object


def project_goppi_common_input(
    exchange: Path, *, stage: str, split: str, goppi_executable: Path | None
) -> tuple[dict[str, object], str]:
    """Verify one fixed capture, then project its same bytes without reopening files."""
    captured = capture_goppi_trajectory(exchange)
    analysis = audit_captured_goppi_trajectory(captured, goppi_executable=goppi_executable)
    if analysis.error is not None:
        raise analysis.error
    if analysis.report is None or analysis.report.get("schema") != "goppi_trajectory_review.v4":
        raise TrajectoryInputError("INVALID_INPUT", "COMMON_EXECUTION_V2_REQUIRED", "/exchange")
    execution = decode_captured_object(
        captured["paired/execution.json"],
        max_depth=32,
        location="/exchange/paired/execution.json",
    )
    manifest = decode_captured_object(
        captured["paired/manifest.json"],
        max_depth=32,
        location="/exchange/paired/manifest.json",
    )
    try:
        projected = project_verified_stage(
            execution,
            decode_captured_trajectory_rows(captured["paired/rows.jsonl"]),
            stage=stage,
            split=split,
        )
    except CommonPairedError as exc:
        raise TrajectoryInputError("INVALID_INPUT", exc.code, "/exchange") from exc
    return projected, cast(str, manifest["content_digest"])
