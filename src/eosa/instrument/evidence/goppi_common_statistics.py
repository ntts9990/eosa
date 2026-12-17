"""Project one verified Goppi v2 stage to the optional common input."""

from __future__ import annotations

from typing import cast

from eosa.instrument.evidence.common_paired import (
    INPUT_SCHEMA,
    STAGE_SPLIT,
    CommonPairedError,
    parse_common_input,
)


def _source_arm(outcome: object) -> dict[str, object]:
    source = cast(dict[str, object], outcome)
    status = source["status"]
    if status == "observed":
        if source["value_kind"] != "binary" or type(source["verifier_value"]) is not bool:
            raise CommonPairedError("NONBINARY_OUTCOME")
        return {"status": "observed", "value": int(source["verifier_value"])}
    if status in ("missing", "endpoint_failure"):
        return {"status": status, "reason": source["reason"]}
    raise CommonPairedError("UNSUPPORTED_OUTCOME")


def project_verified_stage(
    execution: dict[str, object],
    rows: tuple[dict[str, object], ...],
    *,
    stage: str,
    split: str,
) -> dict[str, object]:
    """Use only rows admitted by the caller's same-capture v2 audit."""
    if STAGE_SPLIT.get(stage) != split:
        raise CommonPairedError("INVALID_STAGE_SPLIT")
    raw_stages = cast(list[dict[str, object]], execution["stages"])
    selected_stages = [item for item in raw_stages if item["stage"] == stage]
    if len(selected_stages) != 1:
        raise CommonPairedError("STAGE_NOT_FOUND")
    selected_stage = selected_stages[0]
    if (
        selected_stage["execution_status"] != "evaluated"
        or selected_stage["split"] != split
        or selected_stage["primary_inference_repeat_index"] != 0
    ):
        raise CommonPairedError("STAGE_NOT_ELIGIBLE")
    stage_rows = [row for row in rows if row["stage"] == stage]
    if any(row["split"] != split for row in stage_rows):
        raise CommonPairedError("MIXED_STAGE_SPLIT")
    primary = [row for row in stage_rows if row["repeat_index"] == 0]
    planned_count = cast(int, selected_stage["planned_case_count"])
    if len(primary) != 2 * planned_count or any(
        row["planned"] is not True or row["primary_inference"] is not True for row in primary
    ):
        raise CommonPairedError("PRIMARY_SLOT_COVERAGE_MISMATCH")
    by_case: dict[str, dict[str, dict[str, object]]] = {}
    for row in primary:
        case_id = cast(str, row["case_id"])
        arm = cast(str, row["arm"])
        arms = by_case.setdefault(case_id, {})
        if arm in arms:
            raise CommonPairedError("DUPLICATE_SLOT")
        arms[arm] = _source_arm(row["result"])
    if len(by_case) != planned_count or any(
        set(arms) != {"baseline", "candidate"} for arms in by_case.values()
    ):
        raise CommonPairedError("PRIMARY_SLOT_COVERAGE_MISMATCH")
    common_input: dict[str, object] = {
        "schema": INPUT_SCHEMA,
        "stage": stage,
        "split": split,
        "primary_repeat_index": 0,
        "additional_repeat_slots_excluded": len(stage_rows) - len(primary),
        "cases": [
            {"case_id": case_id, **by_case[case_id]}
            for case_id in sorted(by_case, key=lambda value: value.encode("utf-8"))
        ],
    }
    parse_common_input(common_input)
    return common_input
