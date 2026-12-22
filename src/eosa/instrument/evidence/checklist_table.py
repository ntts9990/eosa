"""Project a declared run-by-item table into existing evidence contracts."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final, cast

from eosa_core.canonical import canonical_bytes, digest_bytes

from eosa.instrument.evidence import common_paired, run_audit, statistics_case_groups

INPUT_SCHEMA: Final = "checklist_table.v1"
RESULT_SCHEMA: Final = "checklist_projection.v1"
EVIDENCE_SCHEMA: Final = "evidence_result.v1"
INVENTORY_SCHEMA: Final = "binary_run_inventory.v1"
MAX_CELLS: Final = 2 * common_paired.MAX_CASES
ARMS: Final = ("baseline", "candidate")
NULL_REASONS: Final = ("missing", "abstained", "error", "not_applicable")
LIMITATIONS: Final = (
    "planned_items_and_labels_operator_declared",
    "producer_bytes_not_verified",
    "run_pairs_and_cluster_assignments_operator_declared",
    "no_approval_authority",
)
_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
_FORMAT = re.compile(r"[A-Za-z][A-Za-z0-9._-]{0,127}")
_DIGEST = re.compile(r"sha256:[a-f0-9]{64}")


class ChecklistError(ValueError):
    """The declared checklist table is inconsistent."""


@dataclass(frozen=True, slots=True)
class PlannedItem:
    item_id: str
    stratum: str | None
    label_source: str | None


@dataclass(frozen=True, slots=True)
class Cell:
    value: bool | None
    null_reason: str | None


_MISSING = Cell(None, "missing")


@dataclass(frozen=True, slots=True)
class Unit:
    unit_id: str
    arm: str
    pair_id: str | None
    cluster_id: str | None
    items: Mapping[str, Cell]


@dataclass(frozen=True, slots=True)
class Table:
    source: Mapping[str, object]
    planned_items: tuple[PlannedItem, ...]
    units: tuple[Unit, ...]
    stage: str | None
    split: str | None
    cluster_unit: str | None


@dataclass(frozen=True, slots=True)
class Pair:
    pair_id: str
    baseline: Unit
    candidate: Unit


def _record(raw: object, required: str) -> dict[str, object]:
    if type(raw) is not dict or set(cast(dict[str, object], raw)) != set(required.split()):
        raise ChecklistError("INVALID_CHECKLIST_TABLE")
    return cast(dict[str, object], raw)


def _rows(raw: object, maximum: int, *, minimum: int = 1) -> list[object]:
    if type(raw) is not list or not minimum <= len(cast(list[object], raw)) <= maximum:
        raise ChecklistError("INVALID_CHECKLIST_TABLE")
    return cast(list[object], raw)


def _identifier(raw: object, pattern: re.Pattern[str] = _TOKEN) -> str:
    if type(raw) is not str or not pattern.fullmatch(raw):
        raise ChecklistError("INVALID_CHECKLIST_IDENTIFIER")
    return raw


def _optional_identifier(raw: object) -> str | None:
    return None if raw is None else _identifier(raw)


def _source(raw: object) -> dict[str, object]:
    source = _record(raw, "format format_version raw_hash")
    return {
        "format": _identifier(source["format"], _FORMAT),
        "format_version": _identifier(source["format_version"]),
        "raw_hash": _identifier(source["raw_hash"], _DIGEST),
    }


def _plan(raw: object) -> tuple[PlannedItem, ...]:
    planned: dict[str, PlannedItem] = {}
    strata: dict[str, str] = {}
    for entry in _rows(raw, common_paired.MAX_CASES):
        row = _record(entry, "item_id stratum label_source")
        item_id = _identifier(row["item_id"])
        if item_id in planned:
            raise ChecklistError("DUPLICATE_PLANNED_ITEM")
        name = _optional_identifier(row["stratum"])
        label_source = row["label_source"]
        if name is None:
            if label_source is not None:
                raise ChecklistError("STRATUM_LABEL_INCONSISTENT")
            planned[item_id] = PlannedItem(item_id, None, None)
            continue
        if (
            type(label_source) is not str
            or label_source not in statistics_case_groups.LABEL_SOURCES
        ):
            raise ChecklistError("STRATUM_LABEL_INCONSISTENT")
        if strata.setdefault(name, label_source) != label_source:
            raise ChecklistError("STRATUM_LABEL_INCONSISTENT")
        planned[item_id] = PlannedItem(item_id, name, label_source)
    if strata and any(item.stratum is None for item in planned.values()):
        raise ChecklistError("INCOMPLETE_STRATUM_PARTITION")
    return tuple(planned.values())


def _cell(row: Mapping[str, object]) -> Cell:
    value, reason = row["value"], row["null_reason"]
    if value is None and type(reason) is str and reason in NULL_REASONS:
        return Cell(None, reason)
    if type(value) is bool and reason is None:
        return Cell(value, None)
    raise ChecklistError("ITEM_CONDITION_INCONSISTENT")


def _unit(raw: object, planned: set[str]) -> Unit:
    row = _record(raw, "unit_id arm pair_id cluster_id items")
    arm = row["arm"]
    if type(arm) is not str or arm not in ARMS:
        raise ChecklistError("INVALID_ARM")
    items: dict[str, Cell] = {}
    for entry in _rows(row["items"], common_paired.MAX_CASES, minimum=0):
        cell = _record(entry, "item_id value null_reason")
        item_id = _identifier(cell["item_id"])
        if item_id not in planned:
            raise ChecklistError("ITEM_NOT_PLANNED")
        if item_id in items:
            raise ChecklistError("DUPLICATE_UNIT_ITEM")
        items[item_id] = _cell(cell)
    return Unit(
        _identifier(row["unit_id"]),
        arm,
        _optional_identifier(row["pair_id"]),
        _optional_identifier(row["cluster_id"]),
        items,
    )


def _paired_units(table: Table) -> tuple[Pair, ...] | None:
    arms = {unit.arm for unit in table.units}
    if len(arms) == 1:
        if table.stage is not None or any(unit.pair_id is not None for unit in table.units):
            raise ChecklistError("PAIRING_REQUIRES_TWO_ARMS")
        return None
    if table.stage is None:
        raise ChecklistError("PAIRED_SELECTION_REQUIRED")
    slots: dict[str, dict[str, Unit]] = defaultdict(dict)
    for unit in table.units:
        if unit.pair_id is None:
            raise ChecklistError("PAIR_ID_REQUIRED")
        if unit.arm in slots[unit.pair_id]:
            raise ChecklistError("DUPLICATE_PAIR_ARM")
        slots[unit.pair_id][unit.arm] = unit
    pairs: list[Pair] = []
    for pair_id, members in sorted(slots.items()):
        if members.keys() != set(ARMS):
            raise ChecklistError("PLANNED_PAIR_ARM_MISSING")
        baseline, candidate = members["baseline"], members["candidate"]
        if baseline.cluster_id != candidate.cluster_id:
            raise ChecklistError("PAIR_CLUSTER_MISMATCH")
        pairs.append(Pair(pair_id, baseline, candidate))
    return tuple(pairs)


def _table(document: object) -> Table:
    row = _record(document, "schema planned_items units source stage split cluster_unit")
    if row["schema"] != INPUT_SCHEMA:
        raise ChecklistError("INVALID_CHECKLIST_TABLE")
    stage, split, cluster_unit = row["stage"], row["split"], row["cluster_unit"]
    if (stage is not None or split is not None) and (
        type(stage) is not str or common_paired.STAGE_SPLIT.get(stage) != split or split is None
    ):
        raise ChecklistError("INVALID_STAGE_SPLIT")
    if cluster_unit is not None and cluster_unit not in statistics_case_groups.CLUSTER_UNITS:
        raise ChecklistError("INVALID_CLUSTER_UNIT")
    plan = _plan(row["planned_items"])
    raw_units = _rows(row["units"], run_audit.MAX_RECORDS)
    if len(plan) * len(raw_units) > MAX_CELLS:
        raise ChecklistError("CHECKLIST_CELL_LIMIT_EXCEEDED")
    ids = {item.item_id for item in plan}
    units = tuple(_unit(unit, ids) for unit in raw_units)
    if len({unit.unit_id for unit in units}) != len(units):
        raise ChecklistError("DUPLICATE_UNIT_ID")
    if any((unit.cluster_id is None) != (cluster_unit is None) for unit in units):
        raise ChecklistError("CLUSTER_ASSIGNMENT_INCONSISTENT")
    return Table(
        _source(row["source"]),
        plan,
        units,
        stage,
        cast(str | None, split),
        cast(str | None, cluster_unit),
    )


def _evidence_item(index: int, case_index: int, cell: Cell) -> dict[str, object]:
    if cell.value is not None:
        availability, reason, action = "observed", None, "none"
    elif cell.null_reason in ("abstained", "not_applicable"):
        availability, reason, action = "abstained", "SOURCE_ABSTAINED", "inspect_source"
    elif cell.null_reason == "error":
        availability, reason, action = "error", "SOURCE_ERROR", "rerun_source"
    else:
        availability, reason, action = "missing", "SOURCE_MISSING", "inspect_source"
    applicability = (
        "not_applicable"
        if cell.null_reason == "not_applicable"
        else "unknown"
        if cell.null_reason == "missing"
        else "applicable"
    )
    return {
        "coordinate": {
            "kind": "metric_occurrence",
            "case_index": case_index,
            "metric_index": index,
        },
        "metric": {"semantic_binding": "unbound", "source_metric_index": index},
        "applicability": applicability,
        "availability": availability,
        "value": cell.value,
        "reason": reason,
        "next_action": action,
        "origin": "source_claim",
        "method": None,
        "policy": None,
        "permitted_effect": "descriptive",
    }


def _evidence(table: Table, unit: Unit, index: int) -> dict[str, object]:
    planned = len(table.planned_items)
    return {
        "schema": EVIDENCE_SCHEMA,
        "source": {
            "format": table.source["format"],
            "format_version": table.source["format_version"],
            "identity": {"kind": "single_file", "raw_hash": table.source["raw_hash"]},
        },
        "processing": {"state": "analyzed", "reason": None, "next_action": "none"},
        "population": {
            "unit": "metric_occurrence",
            "observed_count": planned,
            "planned_count": planned,
        },
        "items": [
            _evidence_item(ordinal, index, unit.items.get(item.item_id, _MISSING))
            for ordinal, item in enumerate(table.planned_items)
        ],
        "verification": [],
    }


def output_identity(document: Mapping[str, object]) -> str:
    """Identify the exact JSON line emitted by project-checklist --json."""
    return digest_bytes(canonical_bytes(dict(document)) + b"\n")


def _arm_cell(unit: Unit, item: PlannedItem) -> dict[str, object]:
    cell = unit.items.get(item.item_id, _MISSING)
    if cell.value is not None:
        return {"status": "observed", "value": int(cell.value)}
    reasons = {"abstained": "abstained", "not_applicable": "abstained", "error": "verifier"}
    return {"status": "missing", "reason": reasons.get(cell.null_reason or "", "unknown")}


def _paired(
    table: Table,
    pairs: tuple[Pair, ...],
) -> tuple[dict[str, object], dict[str, object]]:
    cases: list[dict[str, object]] = []
    clusters: dict[str, list[str]] = defaultdict(list)
    strata: dict[tuple[str, str], list[str]] = defaultdict(list)
    for pair in pairs:
        cluster_id = pair.baseline.cluster_id or pair.pair_id
        for item in table.planned_items:
            case_id = f"{pair.pair_id}:{item.item_id}"
            cases.append(
                {
                    "case_id": case_id,
                    "baseline": _arm_cell(pair.baseline, item),
                    "candidate": _arm_cell(pair.candidate, item),
                }
            )
            clusters[cluster_id].append(case_id)
            if item.stratum is not None and item.label_source is not None:
                strata[item.stratum, item.label_source].append(case_id)
    paired: dict[str, object] = {
        "schema": common_paired.INPUT_SCHEMA,
        "stage": table.stage,
        "split": table.split,
        "primary_repeat_index": 0,
        "additional_repeat_slots_excluded": 0,
        "cases": cases,
    }
    groups: dict[str, object] = {
        "schema": statistics_case_groups.SCHEMA,
        "input_identity": output_identity(paired),
        "cluster_unit": table.cluster_unit or "producer_run",
        "clusters": [{"group_id": key, "case_ids": ids} for key, ids in sorted(clusters.items())],
    }
    if strata:
        groups["strata"] = [
            {"stratum": name, "label_source": source, "case_ids": ids}
            for (name, source), ids in sorted(strata.items())
        ]
    return paired, groups


def _inventory_record(unit: Unit, plan: tuple[PlannedItem, ...]) -> dict[str, object]:
    values = [unit.items.get(item.item_id, _MISSING).value for item in plan]
    record: dict[str, object] = {
        "unit_id": unit.unit_id,
        "case_id": unit.pair_id or unit.unit_id,
        "arm": unit.arm,
        "repeat_index": 0,
        "source_reason": None,
        "source_refs": [],
    }
    if False in values:
        record["outcome"] = 0
    elif None in values:
        record.update(missing_reason="unknown", source_reason="planned_checklist_item_unavailable")
    else:
        record["outcome"] = 1
    return record


def _inventory(table: Table, identity: str) -> dict[str, object]:
    return {
        "schema": INVENTORY_SCHEMA,
        "source": {
            "producer": table.source["format"],
            "format": INPUT_SCHEMA,
            "format_version": "1",
            "artifact_digest": identity,
            "files": [],
        },
        "outcome_definition": {
            "name": "all_planned_checklist_items_true",
            "positive_means": "Every planned checklist item has a recorded true value.",
        },
        "unit": "producer_execution_unit",
        "groups": [
            {
                "group_id": "checklist_runs",
                "context": {},
                "planned_units": [
                    {"unit_id": unit.unit_id, "arm": unit.arm} for unit in table.units
                ],
                "records": [_inventory_record(unit, table.planned_items) for unit in table.units],
            }
        ],
    }


def project_checklist(document: object, identity: str) -> dict[str, object]:
    """Make deterministic projections from one predeclared checklist table."""
    _identifier(identity, _DIGEST)
    table = _table(document)
    pairs = _paired_units(table)
    paired, groups = (None, None) if pairs is None else _paired(table, pairs)
    return {
        "schema": RESULT_SCHEMA,
        "source": dict(table.source) | {"table_file_sha256": identity},
        "planned_items": [item.item_id for item in table.planned_items],
        "evidence": [
            {"unit_id": unit.unit_id, "evidence_result": _evidence(table, unit, index)}
            for index, unit in enumerate(table.units)
        ],
        "paired_input": paired,
        "case_groups": groups,
        "pairing": "single_arm" if pairs is None else "paired_by_run",
        "binary_run_inventory": _inventory(table, identity),
        "omitted_cells": sum(len(table.planned_items) - len(unit.items) for unit in table.units),
        "next_actions": ["inspect_evidence", "audit_run_inventory"]
        if pairs is None
        else ["inspect_evidence", "audit_run_inventory", "analyze_paired_with_groups"],
        "limitations": list(LIMITATIONS),
    }


def checklist_binding(document: object, identity: str) -> dict[str, object]:
    """Reproject the selected pairing and expose the byte identities for ledger checks."""
    _identifier(identity, _DIGEST)
    table = _table(document)
    pairs = _paired_units(table)
    if pairs is None:
        raise ChecklistError("PAIRING_REQUIRED_FOR_CHECKLIST_LEDGER")
    paired, groups = _paired(table, pairs)
    data = common_paired.parse_common_input(paired)
    group_set = statistics_case_groups.bind_case_groups(
        groups,
        data,
        cast(str, groups["input_identity"]),
    )
    full = 0
    unavailable = 0
    for case in data.cases:
        missing = (case.baseline.value is None) + (case.candidate.value is None)
        full += not missing
        unavailable += missing
    return {
        "table_file_sha256": identity,
        "paired_input_identity": groups["input_identity"],
        "groups_file_sha256": output_identity(groups),
        "selection": {"stage": data.stage, "split": data.split, "primary_repeat_index": 0},
        "cluster_unit": group_set.cluster_unit,
        "counts": {
            "planned_cases": len(data.cases),
            "complete_cases": full,
            "unavailable_slots": unavailable,
            "clusters": len(group_set.clusters),
            "strata": [
                {"stratum": stratum.name, "planned_cases": len(stratum.case_ids)}
                for stratum in group_set.strata
            ],
        },
    }
