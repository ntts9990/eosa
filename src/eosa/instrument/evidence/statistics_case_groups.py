"""Bind an operator's case partition to one existing paired input identity."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final, cast

from eosa_core.canonical import content_digest

from eosa.instrument.evidence.common_paired import MAX_CASES, CommonInput

SCHEMA: Final = "statistics_case_groups.v1"
CLUSTER_UNITS: Final = ("producer_run", "conversation", "document", "operator_declared")
LABEL_SOURCES: Final = ("reference_label", "injected_mutation", "operator_declared")
_MAX_NAME_LENGTH: Final = 128
_IDENTITY = re.compile(r"sha256:[0-9a-f]{64}")


class CaseGroupsError(ValueError):
    """The declared partition or identity disagrees with its paired input."""


@dataclass(frozen=True, slots=True)
class Cluster:
    group_id: str
    case_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Stratum:
    name: str
    label_source: str
    case_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class CaseGroups:
    data: CommonInput
    input_identity: str
    content_digest: str
    cluster_unit: str
    clusters: tuple[Cluster, ...]
    strata: tuple[Stratum, ...]


def _record(
    value: object, required: set[str], optional: frozenset[str] = frozenset()
) -> Mapping[str, object]:
    if type(value) is not dict:
        raise CaseGroupsError("INVALID_CASE_GROUPS")
    fields = cast(dict[str, object], value)
    if not required <= fields.keys() <= required | optional:
        raise CaseGroupsError("INVALID_CASE_GROUPS")
    return fields


def _rows(value: object) -> list[object]:
    if type(value) is not list:
        raise CaseGroupsError("INVALID_CASE_GROUPS")
    rows = cast(list[object], value)
    if not 1 <= len(rows) <= MAX_CASES:
        raise CaseGroupsError("INVALID_CASE_GROUPS")
    return rows


def _name(value: object) -> str:
    if type(value) is not str or not 1 <= len(value) <= _MAX_NAME_LENGTH:
        raise CaseGroupsError("INVALID_GROUP_NAME")
    try:
        value.encode("utf-8")
    except UnicodeError as exc:
        raise CaseGroupsError("INVALID_GROUP_NAME") from exc
    return value


def _members(
    value: object, partition: set[str], planned: set[str], *, duplicate_code: str
) -> tuple[str, ...]:
    members: list[str] = []
    for case_id in _rows(value):
        if type(case_id) is not str or case_id not in planned:
            raise CaseGroupsError("UNKNOWN_GROUP_CASE")
        if case_id in partition:
            raise CaseGroupsError(duplicate_code)
        partition.add(case_id)
        members.append(case_id)
    return tuple(sorted(members, key=str.encode))


def _clusters(value: object, planned: set[str]) -> tuple[Cluster, ...]:
    clusters: dict[str, Cluster] = {}
    partition: set[str] = set()
    for item in _rows(value):
        row = _record(item, {"group_id", "case_ids"})
        group_id = _name(row["group_id"])
        if group_id in clusters:
            raise CaseGroupsError("DUPLICATE_CLUSTER_ID")
        members = _members(
            row["case_ids"], partition, planned, duplicate_code="CASE_IN_MULTIPLE_CLUSTERS"
        )
        clusters[group_id] = Cluster(group_id, members)
    if partition != planned:
        raise CaseGroupsError("CASE_WITHOUT_CLUSTER")
    return tuple(clusters[group_id] for group_id in sorted(clusters, key=str.encode))


def _strata(value: object, planned: set[str]) -> tuple[Stratum, ...]:
    strata: dict[str, Stratum] = {}
    partition: set[str] = set()
    for item in _rows(value):
        row = _record(item, {"stratum", "label_source", "case_ids"})
        name = _name(row["stratum"])
        if name in strata:
            raise CaseGroupsError("DUPLICATE_STRATUM")
        source = row["label_source"]
        if type(source) is not str or source not in LABEL_SOURCES:
            raise CaseGroupsError("INVALID_LABEL_SOURCE")
        members = _members(
            row["case_ids"], partition, planned, duplicate_code="CASE_IN_MULTIPLE_STRATA"
        )
        strata[name] = Stratum(name, source, members)
    if partition != planned:
        raise CaseGroupsError("CASE_WITHOUT_STRATUM")
    return tuple(strata[name] for name in sorted(strata, key=str.encode))


def bind_case_groups(document: object, data: CommonInput, input_identity: str) -> CaseGroups:
    """Require every planned case exactly once per partition and bind the selected input."""
    fields = _record(
        document, {"schema", "input_identity", "cluster_unit", "clusters"}, frozenset({"strata"})
    )
    if fields["schema"] != SCHEMA:
        raise CaseGroupsError("UNSUPPORTED_CASE_GROUPS_SCHEMA")
    identity = fields["input_identity"]
    if type(identity) is not str or _IDENTITY.fullmatch(identity) is None:
        raise CaseGroupsError("INVALID_GROUP_INPUT_IDENTITY")
    if identity != input_identity:
        raise CaseGroupsError("INPUT_BINDING_MISMATCH")
    cluster_unit = fields["cluster_unit"]
    if type(cluster_unit) is not str or cluster_unit not in CLUSTER_UNITS:
        raise CaseGroupsError("INVALID_CLUSTER_UNIT")
    planned = {case.case_id for case in data.cases}
    return CaseGroups(
        data=data,
        input_identity=identity,
        content_digest=content_digest(dict(fields)),
        cluster_unit=cluster_unit,
        clusters=_clusters(fields["clusters"], planned),
        strata=_strata(fields["strata"], planned) if "strata" in fields else (),
    )
