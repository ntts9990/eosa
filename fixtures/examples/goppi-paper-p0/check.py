"""Check a generated synthetic paper P0 exchange and its paired accounting."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, cast

SYNTHETIC_INCOMPLETE_REASONS = {
    "missing": frozenset({"no_response", "evidence_missing"}),
    "error": frozenset({"synthetic_endpoint_error"}),
    "not_run": frozenset({"planned_not_started"}),
}


def read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"Expected an object: {path.name}")
    return cast(dict[str, Any], value)


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    if not rows or any(not isinstance(row, dict) for row in rows):
        raise ValueError(f"Expected nonempty object rows: {path.name}")
    return cast(list[dict[str, Any]], rows)


def sha256(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def projection_sha256(rows: list[dict[str, Any]]) -> str:
    projected = sorted(
        ({key: value for key, value in row.items() if key != "execution_ms"} for row in rows),
        key=lambda row: (row["case_id"], row["arm"], row["repeat_index"]),
    )
    content = json.dumps(projected, sort_keys=True, separators=(",", ":"),
                         ensure_ascii=False).encode("utf-8")
    return "sha256:" + hashlib.sha256(content).hexdigest()


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def call_paired_cli(
    input_doc: dict[str, Any], policy_path: Path, input_path: Path, command: list[str],
) -> dict[str, Any]:
    input_path.write_text(json.dumps(input_doc), encoding="utf-8")
    result = subprocess.run([*command, "pair-binary", "--input", str(input_path),
                             "--policy", str(policy_path), "--json"],
                            capture_output=True, text=True, check=False)
    require(result.returncode == 0, f"Paired CLI refused input: {result.stderr.strip()}")
    paired = cast(dict[str, Any], json.loads(result.stdout))
    require(paired["schema"] == "paired_binary_evidence.v1" and
            paired["status"] == "not_measured", "Unexpected paired contract or status")
    return paired


def paired_cli_report(
    manifest: dict[str, Any], manifest_path: Path, case_ids: list[str],
    planned: set[tuple[str, str, int]],
    by_key: dict[tuple[str, str, int], dict[str, Any]], command: list[str],
) -> dict[str, Any]:
    paired_input: dict[str, Any] = {
        "schema": "paired_binary_input.v1",
        "source": {"producer": "goppi", "version": manifest["schema"],
                   "run_id": sha256(manifest_path)[7:23]},
        "outcome_definition": {"name": "synthetic row score",
                               "positive_means": "producer reports score 1"},
        "metadata": {"baseline_context_id": "synthetic-baseline",
                     "candidate_context_id": "synthetic-candidate",
                     "evaluator_id": "producer-holdout-score"},
        "primary_case_ids": case_ids,
        "planned_slots": [{"case_id": case_id, "arm": arm, "repeat": repeat}
                          for case_id, arm, repeat in sorted(planned)],
        "slot_records": [
            {"case_id": case_id, "arm": arm, "repeat": repeat,
             **({"outcome": row["score"]} if row["score_status"] == "scored" else
                {"missing_reason": "not_started" if row["status"] == "not_run" else "unknown",
                 "source_reason": row["score_reason"]})}
            for (case_id, arm, repeat), row in sorted(by_key.items())
        ],
    }
    policy = {"schema": "paired_binary_policy.v1", "seed": 42,
              "permutation_iterations": 10000, "bootstrap_iterations": 1000,
              "confidence": 0.95, "max_work": 2000000,
              "assumptions": {"independent_units": False,
                              "sign_flip_invariance": False, "fixed_sample": True}}
    with tempfile.TemporaryDirectory(prefix="goppi-paper-p0-") as work:
        input_path = Path(work) / "paired.json"
        policy_path = Path(work) / "policy.json"
        policy_path.write_text(json.dumps(policy), encoding="utf-8")
        paired = call_paired_cli(paired_input, policy_path, input_path, command)
        per_repeat: list[dict[str, int]] = []
        all_slots = cast(list[dict[str, Any]], paired_input["planned_slots"])
        all_records = cast(list[dict[str, Any]], paired_input["slot_records"])
        source = cast(dict[str, Any], paired_input["source"])
        for repeat in range(manifest["repeat_count"]):
            selected_slots = [slot for slot in all_slots if slot["repeat"] == repeat]
            selected_records = [slot for slot in all_records if slot["repeat"] == repeat]
            repeat_input: dict[str, Any] = {
                **paired_input,
                "source": {**source, "run_id": f"{source['run_id']}-repeat-{repeat}"},
                "planned_slots": [{**slot, "repeat": 0} for slot in selected_slots],
                "slot_records": [{**slot, "repeat": 0} for slot in selected_records],
            }
            repeat_report = call_paired_cli(repeat_input, policy_path, input_path, command)
            transitions = repeat_report["accounting"]["primary_transitions"]
            expected_pairs = sum(
                by_key[(case_id, "baseline", repeat)]["score_status"] == "scored" and
                by_key[(case_id, "candidate", repeat)]["score_status"] == "scored"
                for case_id in case_ids
            )
            require(transitions["complete_pair_count"] == expected_pairs and
                    repeat_report["accounting"]["planned_slot_count"] == len(selected_slots),
                    "Paired CLI repeat denominator differs")
            per_repeat.append({"repeat_index": repeat,
                               "complete_pair_count": transitions["complete_pair_count"],
                               "incomplete_pair_count": transitions["incomplete_pair_count"]})
    primary_pairs = sum(
        by_key[(case_id, "baseline", 0)]["score_status"] == "scored" and
        by_key[(case_id, "candidate", 0)]["score_status"] == "scored"
        for case_id in case_ids
    )
    require(paired["accounting"]["primary_transitions"]["complete_pair_count"] ==
            primary_pairs, "Paired CLI primary denominator differs")
    require(paired["accounting"]["planned_slot_count"] == len(planned) and
            paired["accounting"]["slot_record_count"] == len(by_key),
            "Paired CLI row denominator differs")
    accounting = paired["accounting"]
    buckets = (accounting["primary_repeat_zero"], accounting["additional_repeats"])
    observed_zero = sum(row["score_status"] == "scored" and row["score"] == 0
                        for row in by_key.values())
    observed_one = sum(row["score_status"] == "scored" and row["score"] == 1
                       for row in by_key.values())
    incomplete = sum(row["score_status"] == "unscored" for row in by_key.values())
    require(sum(bucket["observed_zero"] for bucket in buckets) == observed_zero and
            sum(bucket["observed_one"] for bucket in buckets) == observed_one and
            sum(sum(bucket["missing_by_reason"].values()) for bucket in buckets) == incomplete,
            "Paired CLI score or missing denominator differs")
    source_missing = {
        (case_id, arm, repeat, row["score_reason"])
        for (case_id, arm, repeat), row in by_key.items() if row["score_status"] == "unscored"
    }
    cli_missing = {
        (item["case_id"], item["arm"], item["repeat"], item["source_reason"])
        for item in accounting["missing_examples"]
    }
    require(accounting["missing_examples_omitted"] == 0 and cli_missing == source_missing,
            "Paired CLI missing keys or source reasons differ")
    require(sum(item["complete_pair_count"] for item in per_repeat) ==
            manifest["counts"]["complete_pair_denominator"],
            "Paired CLI complete pair denominator differs")
    return {"schema": paired["schema"], "status": paired["status"],
            "accounting": paired["accounting"], "per_repeat": per_repeat}


def check_timing(
    timing: dict[str, Any], case_count: int, repeats: int, rows: list[dict[str, Any]],
) -> None:
    for name in ("execution_ms", "validation_ms", "baseline_benchmark_ms",
                 "export_ms_excluding_manifest"):
        value = timing[name]
        require(type(value) in (int, float) and math.isfinite(value) and value >= 0,
                "Invalid timing value")
    samples = timing["baseline_batch_samples"]
    sample_count = 5
    iterations = 20_000
    require(type(samples) is list and len(samples) == sample_count,
            "Baseline needs five raw batch samples")
    baseline_rows = [row for row in rows if row["arm"] == "baseline"]
    require(len(baseline_rows) == case_count * repeats, "Baseline plan differs")
    text_units = sum(
        len((row["response"] if row["response"] is not None else row["reason"])
            .encode("utf-16-le")) // 2
        for row in baseline_rows
    )
    elapsed_values: list[float] = []
    row_count_total = 0
    for index, sample in enumerate(samples):
        require(sample["sample_index"] == index and sample["iterations"] == iterations,
                "Invalid baseline sample")
        row_count = case_count * repeats * iterations
        require(sample["row_count"] == row_count, "Baseline row count differs")
        require(sample["checksum"] == text_units * iterations,
                "Baseline replay checksum differs")
        elapsed = sample["raw_elapsed_ms"]
        throughput = sample["throughput_rows_per_second"]
        require(all(type(value) in (int, float) and math.isfinite(value) and value > 0
                    for value in (elapsed, throughput)), "Invalid baseline measurement")
        expected_throughput = row_count * 1000 / elapsed
        require(math.isclose(throughput, expected_throughput, rel_tol=1e-9),
                "Baseline throughput denominator differs")
        elapsed_values.append(float(elapsed))
        row_count_total += row_count
    aggregate = timing["baseline_aggregate"]
    elapsed_total = sum(elapsed_values)
    require(aggregate["row_count_total"] == row_count_total and
            math.isclose(aggregate["raw_elapsed_ms_total"], elapsed_total, rel_tol=1e-9),
            "Baseline aggregate totals differ")
    require(math.isclose(aggregate["throughput_rows_per_second"],
                         row_count_total * 1000 / elapsed_total, rel_tol=1e-9),
            "Baseline aggregate throughput differs")
    rank = math.ceil(sample_count * 0.95) - 1
    p95 = sorted(elapsed_values)[rank]
    require(aggregate["p95_method"] == "nearest_rank" and
            math.isclose(aggregate["p95_batch_ms"], p95, rel_tol=1e-9),
            "Baseline batch p95 differs from raw samples")
    probe = timing["timer_probe"]
    require(probe["read_count"] == iterations and probe["subtracted"] is False and
            type(probe["raw_elapsed_ms"]) in (int, float) and
            math.isfinite(probe["raw_elapsed_ms"]) and probe["raw_elapsed_ms"] > 0,
            "Invalid separate timer probe")
    require(timing["baseline_benchmark_ms"] + 1e-6 >=
            elapsed_total + probe["raw_elapsed_ms"],
            "Benchmark duration excludes raw measurements")


def report(  # noqa: PLR0915
    exchange: Path, command: list[str], fixed_path: Path | None = None,
) -> dict[str, Any]:
    root = exchange.resolve(strict=True)
    require(root.name == "exchange", "Select the producer's exchange directory")
    manifest_path = root / "manifest.json"
    manifest = read_json(manifest_path)
    require(manifest.get("schema") == "goppi.synthetic_paper_p0.v1", "Unsupported manifest")
    require(manifest.get("synthetic_only") is True and manifest.get("model_calls") == 0,
            "Expected a synthetic, model-free export")
    require(manifest.get("measurement_scope") == "local_scripted_replay_only",
            "Unsupported timing scope")
    require(manifest.get("path_root") == "export_directory", "Unsupported path root")
    paths = manifest.get("paths")
    require(paths == {
        "cases": "exchange/cases.jsonl",
        "runs": "exchange/runs.jsonl",
        "expectations": "holdout/expectations.jsonl",
    }, "Unsupported export paths")
    cases_path = root / "cases.jsonl"
    runs_path = root / "runs.jsonl"
    holdout_path = root.parent / "holdout" / "expectations.jsonl"
    cases = read_jsonl(cases_path)
    rows = read_jsonl(runs_path)
    holdout = read_jsonl(holdout_path)
    expected_path = fixed_path or Path(__file__).with_name("expected.json")
    fixed = read_json(expected_path)
    require(fixed["schema"] == "goppi_paper_p0_example_expectations.v1",
            "Unsupported example expectations")
    require(sha256(cases_path) == fixed["cases_sha256"] and
            sha256(holdout_path) == fixed["holdout_sha256"] and
            projection_sha256(rows) == fixed["runs_projection_sha256"],
            "Export differs from fixed example expectations")
    case_ids = [item["case_id"] for item in cases]
    require(len(case_ids) == len(set(case_ids)) == len(holdout), "Case IDs are not unique")
    expectations = {item["case_id"]: item for item in holdout}
    require(set(case_ids) == set(expectations), "Holdout case IDs differ")
    evidence = {item["case_id"]: {piece["evidence_id"] for piece in item["evidence"]}
                for item in cases}
    require(all(len(evidence[item]) == len(cases[index]["evidence"]) and evidence[item]
                for index, item in enumerate(case_ids)), "Evidence IDs are not unique")
    all_evidence_ids = [piece["evidence_id"] for item in cases for piece in item["evidence"]]
    require(len(all_evidence_ids) == len(set(all_evidence_ids)),
            "Evidence IDs are reused across cases")
    for case_id, expected in expectations.items():
        require(expected["status"] in ("available", "missing"), "Unknown holdout status")
        if expected["status"] == "available":
            require(set(expected["evidence_ids"]) <= evidence[case_id] and
                    expected["evidence_ids"], "Holdout evidence ID is outside its case")
        else:
            require(expected["reason"] == "label_missing" and
                    expected["response"] is None and not expected["evidence_ids"],
                    "Invalid missing label")
    repeats = manifest["repeat_count"]
    require(type(repeats) is int and repeats > 0, "Invalid repeat count")
    planned = {(case_id, arm, repeat) for case_id in case_ids
               for arm in ("baseline", "candidate") for repeat in range(repeats)}
    by_key: dict[tuple[str, str, int], dict[str, Any]] = {}
    states = {"observed": 0, "missing": 0, "error": 0, "not_run": 0}
    zero_substitutions = 0
    for row in rows:
        key = (row["case_id"], row["arm"], row["repeat_index"])
        require(key in planned and key not in by_key, "Unexpected or duplicate run row")
        by_key[key] = row
        state = row["status"]
        require(state in states, "Unknown run state")
        states[state] += 1
        duration = row["execution_ms"]
        require(type(duration) in (int, float) and math.isfinite(duration) and duration >= 0,
                "Invalid row duration")
        selected = cast(list[str], row["evidence_ids"])
        require(type(selected) is list and len(selected) == len(set(selected)) and
                set(selected) <= evidence[row["case_id"]], "Invalid selected evidence IDs")
        if state == "observed":
            require(row["response"] is not None and bool(selected) and row["reason"] is None,
                    "Observed row lacks response or evidence")
            expected = expectations[row["case_id"]]
            if expected["status"] == "missing":
                require(row["score"] is None and row["score_status"] == "unscored" and
                        row["score_reason"] == "label_missing", "Missing label was scored")
            else:
                score = int(row["response"] == expected["response"] and
                            set(selected) == set(expected["evidence_ids"]))
                require(row["score"] == score and row["score_status"] == "scored" and
                        row["score_reason"] is None, "Producer score differs from holdout")
        else:
            require(row["reason"] in SYNTHETIC_INCOMPLETE_REASONS[state],
                    "Incomplete status and reason differ")
            require(row["response"] is None and not selected and row["reason"] and
                    row["score"] is None and row["score_status"] == "unscored" and
                    row["score_reason"] == row["reason"],
                    "Incomplete row has an observed value")
        zero_substitutions += int(row["score_status"] == "unscored" and row["score"] == 0)
    require(set(by_key) == planned, "Planned run row is absent")
    observed_pairs = sum(
        by_key[(case_id, "baseline", repeat)]["status"] == "observed" and
        by_key[(case_id, "candidate", repeat)]["status"] == "observed"
        for case_id in case_ids for repeat in range(repeats)
    )
    complete_pairs = sum(
        by_key[(case_id, "baseline", repeat)]["score_status"] == "scored" and
        by_key[(case_id, "candidate", repeat)]["score_status"] == "scored"
        for case_id in case_ids for repeat in range(repeats)
    )
    counts = {
        "planned_case_count": len(cases),
        "planned_row_count": len(planned),
        "planned_pair_count": len(cases) * repeats,
        "observed_row_count": states["observed"],
        "missing_row_count": states["missing"],
        "error_row_count": states["error"],
        "not_run_row_count": states["not_run"],
        "no_response_or_error_denominator": sum(row["reason"] == "no_response"
                                                for row in rows) + states["error"],
        "evidence_missing_denominator": sum(row["reason"] == "evidence_missing"
                                            for row in rows),
        "label_missing_denominator": sum(row["score_reason"] == "label_missing"
                                         for row in rows),
        "observed_pair_denominator": observed_pairs,
        "complete_pair_denominator": complete_pairs,
        "omitted_as_zero_count": zero_substitutions,
    }
    require(manifest["counts"] == counts, "Manifest counts differ from rows")
    require(fixed["counts"] == counts, "Counts differ from fixed example expectations")
    timing = manifest["timing"]
    check_timing(timing, len(cases), repeats, rows)

    paired = paired_cli_report(manifest, manifest_path, case_ids, planned, by_key, command)
    return {
        "schema": "goppi_paper_p0_example_report.v1",
        "source_sha256": {"manifest": sha256(manifest_path), "cases": sha256(cases_path),
                          "runs": sha256(runs_path), "holdout": sha256(holdout_path),
                          "expectations": sha256(expected_path)},
        "runs_projection_sha256": projection_sha256(rows),
        "case_ids": case_ids,
        "evidence_ids_by_case": {key: sorted(value) for key, value in evidence.items()},
        "run_rows": [
            {key: row[key] for key in ("case_id", "arm", "repeat_index", "status",
                                      "evidence_ids", "reason", "score", "score_status",
                                      "score_reason")}
            for row in rows
        ],
        "counts": counts,
        "timing": timing,
        "paired_cli": paired,
        "limits": ["synthetic_only", "producer_scores_are_source_claims",
                   "paired_binary_does_not_retain_evidence_ids_status_or_timing",
                   "label_missing_is_reported_as_unscored",
                   "baseline_measures_local_scripted_replay_only"],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exchange", type=Path, required=True)
    parser.add_argument("--eosa-executable", default="eosa")
    args = parser.parse_args()
    try:
        print(json.dumps(report(args.exchange, [args.eosa_executable]), ensure_ascii=False,
                         indent=2))
    except (ValueError, KeyError, TypeError, OSError) as error:
        print(f"Synthetic P0 check failed: {error}", file=sys.stderr)
        raise SystemExit(2) from error


if __name__ == "__main__":
    main()
