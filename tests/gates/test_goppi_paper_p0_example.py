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
    baseline = [
        {"sample_index": index, "iterations": 1, "elapsed_ms": 1,
         "throughput_rows_per_second": 8000, "p95_row_ms": 0.1}
        for index in range(2)
    ]
    manifest = {
        "schema": "goppi.synthetic_paper_p0.v1", "synthetic_only": True,
        "model_calls": 0, "path_root": "export_directory", "repeat_count": 2,
        "paths": {"cases": "exchange/cases.jsonl", "runs": "exchange/runs.jsonl",
                  "expectations": "holdout/expectations.jsonl"},
        "counts": counts,
        "timing": {"execution_ms": 1, "validation_ms": 1,
                   "export_ms_excluding_manifest": 1, "baseline_samples": baseline},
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
