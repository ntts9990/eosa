"""Read and bind the shared groups sidecar for paired measurement commands."""

from __future__ import annotations

from pathlib import Path

from eosa.cli.statistics_input import common_input_error, validated_file
from eosa.instrument.evidence.common_paired import CommonInput
from eosa.instrument.evidence.statistics_case_groups import (
    SCHEMA,
    CaseGroups,
    CaseGroupsError,
    bind_case_groups,
)

_GROUPS_MAX_BYTES = 8 * 1024 * 1024


def read_groups(path: Path, data: CommonInput, input_identity: str) -> tuple[CaseGroups, str]:
    fields, file_sha = validated_file(
        path, schema=SCHEMA, location="/groups", maximum=_GROUPS_MAX_BYTES
    )
    try:
        return bind_case_groups(fields, data, input_identity), file_sha
    except CaseGroupsError as exc:
        reason = str(exc)
        code = "INPUT_BINDING_MISMATCH" if reason == "INPUT_BINDING_MISMATCH" else "INVALID_INPUT"
        raise common_input_error(reason, "/groups", code=code) from exc
