"""Read and bind the shared groups sidecar for paired measurement commands."""

from __future__ import annotations

from pathlib import Path

from eosa.cli.statistics_input import common_input_error, validated_file
from eosa.instrument.evidence.common_paired import CommonInput, CommonPairedError
from eosa.instrument.evidence.statistics_case_groups import (
    SCHEMA,
    CaseGroups,
    CaseGroupsError,
    bind_case_groups,
)
from eosa.instrument.evidence.statistics_cluster_paired import (
    POLICY_SCHEMA as CLUSTER_POLICY_SCHEMA,
)
from eosa.instrument.evidence.statistics_cluster_paired import ClusterPolicy, parse_cluster_policy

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


def group_binding(groups: CaseGroups, group_hash: str) -> dict[str, object]:
    return {
        "file_sha256": group_hash,
        "strata": [
            {"stratum": row.name, "planned_cases": len(row.case_ids)}
            for row in groups.strata
        ],
    }


def read_resampling(
    path: Path | None, clusters: int
) -> tuple[ClusterPolicy | None, str | None]:
    if path is None:
        return None, None
    raw, identity = validated_file(
        path, schema=CLUSTER_POLICY_SCHEMA, location="/cluster_policy", maximum=33_554_432
    )
    try:
        return parse_cluster_policy(raw, clusters), identity
    except CommonPairedError as exc:
        raise common_input_error(exc.code, "/cluster_policy") from exc
