"""The example refuses changed source coordinates and false zero scores."""

from __future__ import annotations

import json
import runpy
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / "fixtures/examples/goppi-paper-p0/check.py"
CHECK = runpy.run_path(str(EXAMPLE))
REPORT = CHECK["report"]
SHA256 = CHECK["sha256"]
PROJECTION_SHA256 = CHECK["projection_sha256"]
CASE_COUNT = 4
COMPLETE_PAIRS = 3
UNSCORED_ROWS = 7
LABEL_CASE_INDEX = 3


def write_jsonl(path: Path, values: list[dict[str, Any]]) -> None:
    path.write_text("".join(json.dumps(value) + "\n" for value in values), encoding="utf-8")


def make_export(tmp_path: Path) -> tuple[Path, Path, list[dict[str, Any]]]:
    exchange = tmp_path / "exchange"
    holdout = tmp_path / "holdout"
    exchange.mkdir()
    holdout.mkdir()
    cases: list[dict[str, Any]] = [
        {"case_id": f"case-{index}", "evidence": [{"evidence_id": f"ev-{index}"}]}
        for index in range(CASE_COUNT)
    ]
    gold: list[dict[str, Any]] = [
        {"case_id": f"case-{index}",
         "status": "missing" if index == LABEL_CASE_INDEX else "available",
         "response": None if index == LABEL_CASE_INDEX else "right",
         "evidence_ids": [] if index == LABEL_CASE_INDEX else [f"ev-{index}"],
         "reason": "label_missing" if index == LABEL_CASE_INDEX else None}
        for index in range(CASE_COUNT)
    ]
    rows: list[dict[str, Any]] = []
    omissions: dict[tuple[str, str, int], tuple[str, str]] = {
        ("case-0", "baseline", 1): ("missing", "no_response"),
        ("case-1", "candidate", 1): ("error", "synthetic_endpoint_error"),
        ("case-2", "baseline", 1): ("not_run", "planned_not_started"),
    }
    for case in cases:
        for arm in ("baseline", "candidate"):
            for repeat in range(2):
                case_id = str(case["case_id"])
                omission = omissions.get((case_id, arm, repeat))
                label_missing = case_id == "case-3"
                response = (
                    "wrong" if (case_id, arm, repeat) == ("case-0", "candidate", 0) else "right"
                )
                rows.append({
                    "case_id": case_id, "arm": arm, "repeat_index": repeat,
                    "status": omission[0] if omission else "observed",
                    "response": None if omission else response,
                    "evidence_ids": [] if omission else [f"ev-{case_id[-1]}"],
                    "reason": omission[1] if omission else None,
                    "execution_ms": 0.1,
                    "score": None if omission or label_missing else int(response == "right"),
                    "score_status": "unscored" if omission or label_missing else "scored",
                    "score_reason": omission[1] if omission else
                                    ("label_missing" if label_missing else None),
                })
    cases_path = exchange / "cases.jsonl"
    runs_path = exchange / "runs.jsonl"
    holdout_path = holdout / "expectations.jsonl"
    write_jsonl(cases_path, cases)
    write_jsonl(runs_path, rows)
    write_jsonl(holdout_path, gold)
    counts = {
        "planned_case_count": CASE_COUNT, "planned_row_count": 16,
        "planned_pair_count": 8, "observed_row_count": 13,
        "missing_row_count": 1, "error_row_count": 1, "not_run_row_count": 1,
        "no_response_or_error_denominator": 2, "evidence_missing_denominator": 0,
        "label_missing_denominator": 4, "observed_pair_denominator": 5,
        "complete_pair_denominator": 3,
        "omitted_as_zero_count": 0,
    }
    baseline_iterations = 20_000
    baseline_row_count = CASE_COUNT * 2 * baseline_iterations
    checksum_per_iteration = sum(
        len((row["response"] if row["response"] is not None else row["reason"])
            .encode("utf-16-le")) // 2
        for row in rows if row["arm"] == "baseline"
    )
    elapsed_values = [10.0, 11.0, 12.0, 13.0, 14.0]
    baseline = [
        {"sample_index": index, "iterations": baseline_iterations,
         "row_count": baseline_row_count, "raw_elapsed_ms": elapsed,
         "throughput_rows_per_second": baseline_row_count * 1000 / elapsed,
         "checksum": checksum_per_iteration * baseline_iterations}
        for index, elapsed in enumerate(elapsed_values)
    ]
    aggregate = {
        "row_count_total": baseline_row_count * len(baseline),
        "raw_elapsed_ms_total": sum(elapsed_values),
        "throughput_rows_per_second": baseline_row_count * len(baseline) * 1000 /
                                      sum(elapsed_values),
        "p95_batch_ms": max(elapsed_values), "p95_method": "nearest_rank",
    }
    manifest = {
        "schema": "goppi.synthetic_paper_p0.v1", "synthetic_only": True,
        "model_calls": 0, "measurement_scope": "local_scripted_replay_only",
        "path_root": "export_directory", "repeat_count": 2,
        "paths": {"cases": "exchange/cases.jsonl", "runs": "exchange/runs.jsonl",
                  "expectations": "holdout/expectations.jsonl"},
        "counts": counts,
        "timing": {"execution_ms": 1, "validation_ms": 1,
                   "baseline_benchmark_ms": 70, "export_ms_excluding_manifest": 1,
                   "baseline_batch_samples": baseline, "baseline_aggregate": aggregate,
                   "timer_probe": {"read_count": baseline_iterations,
                                   "raw_elapsed_ms": 0.5, "subtracted": False}},
    }
    (exchange / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    fixed = {
        "schema": "goppi_paper_p0_example_expectations.v1",
        "cases_sha256": SHA256(cases_path), "holdout_sha256": SHA256(holdout_path),
        "runs_projection_sha256": PROJECTION_SHA256(rows), "counts": counts,
    }
    fixed_path = tmp_path / "expected.json"
    fixed_path.write_text(json.dumps(fixed), encoding="utf-8")
    return exchange, fixed_path, rows


def test_report_checks_installed_pair_cli_and_keeps_missing_out_of_zero(tmp_path: Path) -> None:
    exchange, fixed_path, _ = make_export(tmp_path)
    report = REPORT(exchange, [str(Path(sys.executable).with_name("eosa"))], fixed_path)
    assert report["counts"]["complete_pair_denominator"] == COMPLETE_PAIRS
    assert report["counts"]["omitted_as_zero_count"] == 0
    assert report["counts"]["not_run_row_count"] == 1
    assert sum(item["complete_pair_count"] for item in report["paired_cli"]["per_repeat"]) == (
        COMPLETE_PAIRS
    )
    primary = report["paired_cli"]["accounting"]["primary_repeat_zero"]
    repeats = report["paired_cli"]["accounting"]["additional_repeats"]
    assert primary["observed_zero"] + repeats["observed_zero"] == 1
    assert sum(primary["missing_by_reason"].values()) + sum(
        repeats["missing_by_reason"].values()
    ) == UNSCORED_ROWS
    assert repeats["missing_by_reason"]["not_started"] == 1


@pytest.mark.parametrize(
    "change", ["duplicate_key", "wrong_evidence", "wrong_reason", "false_zero",
               "false_label_zero", "false_unrun_zero"]
)
def test_report_rejects_changed_export_projection(tmp_path: Path, change: str) -> None:
    exchange, fixed_path, rows = make_export(tmp_path)
    if change == "duplicate_key":
        rows[1]["repeat_index"] = rows[0]["repeat_index"]
    elif change == "wrong_evidence":
        rows[0]["evidence_ids"] = ["ev-1"]
    elif change == "wrong_reason":
        next(row for row in rows if row["status"] == "missing")["reason"] = "other"
    elif change == "false_zero":
        next(row for row in rows if row["status"] == "missing")["score"] = 0
    elif change == "false_label_zero":
        next(row for row in rows if row["score_reason"] == "label_missing")["score"] = 0
    else:
        next(row for row in rows if row["status"] == "not_run")["score"] = 0
    write_jsonl(exchange / "runs.jsonl", rows)
    with pytest.raises(ValueError, match="Export differs from fixed example expectations"):
        REPORT(exchange, [str(Path(sys.executable).with_name("eosa"))], fixed_path)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ("missing_as_zero", "Incomplete row has an observed value"),
        ("label_missing_as_zero", "Missing label was scored"),
        ("not_run_as_zero", "Incomplete row has an observed value"),
        ("duplicate_key", "Unexpected or duplicate run row"),
        ("duplicate_evidence", "Invalid selected evidence IDs"),
        ("cross_case_evidence", "Invalid selected evidence IDs"),
    ],
)
def test_semantic_checks_reject_rehashed_changes(
    tmp_path: Path, change: str, message: str,
) -> None:
    exchange, fixed_path, rows = make_export(tmp_path)
    if change == "missing_as_zero":
        next(row for row in rows if row["status"] == "missing")["score"] = 0
    elif change == "label_missing_as_zero":
        next(row for row in rows if row["score_reason"] == "label_missing")["score"] = 0
    elif change == "not_run_as_zero":
        next(row for row in rows if row["status"] == "not_run")["score"] = 0
    elif change == "duplicate_key":
        rows[1]["repeat_index"] = rows[0]["repeat_index"]
    elif change == "duplicate_evidence":
        rows[0]["evidence_ids"] = ["ev-0", "ev-0"]
    else:
        rows[0]["evidence_ids"] = ["ev-1"]
    write_jsonl(exchange / "runs.jsonl", rows)
    fixed = json.loads(fixed_path.read_text(encoding="utf-8"))
    fixed["runs_projection_sha256"] = PROJECTION_SHA256(rows)
    fixed_path.write_text(json.dumps(fixed), encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        REPORT(exchange, [str(Path(sys.executable).with_name("eosa"))], fixed_path)


def test_report_recomputes_batch_p95_from_raw_samples(tmp_path: Path) -> None:
    exchange, fixed_path, _ = make_export(tmp_path)
    manifest_path = exchange / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    timing = manifest["timing"]
    changed = timing["baseline_batch_samples"][-1]
    changed["raw_elapsed_ms"] = 15.0
    changed["throughput_rows_per_second"] = changed["row_count"] * 1000 / 15.0
    aggregate = timing["baseline_aggregate"]
    aggregate["raw_elapsed_ms_total"] = 61.0
    aggregate["throughput_rows_per_second"] = aggregate["row_count_total"] * 1000 / 61.0
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="Baseline batch p95 differs from raw samples"):
        REPORT(exchange, [str(Path(sys.executable).with_name("eosa"))], fixed_path)


def test_report_rejects_bad_replay_checksum(tmp_path: Path) -> None:
    exchange, fixed_path, _ = make_export(tmp_path)
    manifest_path = exchange / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["timing"]["baseline_batch_samples"][0]["checksum"] += 1
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="Baseline replay checksum differs"):
        REPORT(exchange, [str(Path(sys.executable).with_name("eosa"))], fixed_path)


def test_semantic_check_rejects_cross_case_evidence_alias_after_repin(tmp_path: Path) -> None:
    exchange, fixed_path, rows = make_export(tmp_path)
    cases_path = exchange / "cases.jsonl"
    holdout_path = tmp_path / "holdout" / "expectations.jsonl"
    cases = [json.loads(line) for line in cases_path.read_text(encoding="utf-8").splitlines()]
    gold = [json.loads(line) for line in holdout_path.read_text(encoding="utf-8").splitlines()]
    cases[1]["evidence"][0]["evidence_id"] = "ev-0"
    gold[1]["evidence_ids"] = ["ev-0"]
    for row in rows:
        if row["case_id"] == "case-1" and row["status"] == "observed":
            row["evidence_ids"] = ["ev-0"]
    write_jsonl(cases_path, cases)
    write_jsonl(holdout_path, gold)
    write_jsonl(exchange / "runs.jsonl", rows)
    fixed = json.loads(fixed_path.read_text(encoding="utf-8"))
    fixed["cases_sha256"] = SHA256(cases_path)
    fixed["holdout_sha256"] = SHA256(holdout_path)
    fixed["runs_projection_sha256"] = PROJECTION_SHA256(rows)
    fixed_path.write_text(json.dumps(fixed), encoding="utf-8")
    with pytest.raises(ValueError, match="Evidence IDs are reused across cases"):
        REPORT(exchange, [str(Path(sys.executable).with_name("eosa"))], fixed_path)


@pytest.mark.parametrize(
    ("status", "reason"),
    [("error", "other_error"), ("missing", "synthetic_endpoint_error")],
)
def test_error_status_reason_binding_survives_repin(
    tmp_path: Path, status: str, reason: str,
) -> None:
    exchange, fixed_path, rows = make_export(tmp_path)
    error_row = next(row for row in rows if row["status"] == "error")
    error_row["status"] = status
    error_row["reason"] = reason
    error_row["score_reason"] = reason
    write_jsonl(exchange / "runs.jsonl", rows)
    fixed = json.loads(fixed_path.read_text(encoding="utf-8"))
    fixed["source_commit"] = "5707c7825009df45c04d60cf3c351af2567ce79f"
    fixed["runs_projection_sha256"] = PROJECTION_SHA256(rows)
    if status == "missing":
        manifest_path = exchange / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        for counts in (fixed["counts"], manifest["counts"]):
            counts["missing_row_count"] += 1
            counts["error_row_count"] -= 1
            counts["no_response_or_error_denominator"] -= 1
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    fixed_path.write_text(json.dumps(fixed), encoding="utf-8")
    with pytest.raises(ValueError, match="Incomplete status and reason differ"):
        REPORT(exchange, [str(Path(sys.executable).with_name("eosa"))], fixed_path)
