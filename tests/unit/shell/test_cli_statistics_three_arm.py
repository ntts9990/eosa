from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from eosa_core.canonical import canonical_bytes

from eosa.cli.evidence import EvidenceError
from eosa.cli.local_json import validate
from eosa.cli.statistics_three_arm import main
from eosa.instrument.ingest.schema import packaged_validator

EXPECTED_BINDING_EXIT = 2


def _result_valid(value: dict[str, Any]) -> bool:
    try:
        validate(
            packaged_validator("goppi_eosa.three_arm_comparison.v1"),
            value,
            EvidenceError,
            "INVALID_INPUT",
            "/result",
        )
    except EvidenceError:
        return False
    return True


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _files(directory: Path, *, canonical_input: bool) -> list[str]:
    partition = {
        "clusters": [
            {"group_id": "g01", "case_ids": ["c01"]},
            {"group_id": "g02", "case_ids": ["c02"]},
        ]
    }
    partition_raw = (json.dumps(partition, separators=(",", ":")) + "\n").encode()
    declaration = {
        "schema": "goppi_eosa.paired_binary_common_declaration.v2",
        "planned_arms": ["baseline", "candidate"],
        "primary_repeat_index": 0,
        "cases": [
            {
                "case_id": case,
                "expected_action": "reserve",
                "opposite_action": "cancel",
                "answer_digest": "sha256:" + "a" * 64,
                "instruction_digest": "sha256:" + "b" * 64,
                "verifier_digest": "sha256:" + "c" * 64,
            }
            for case in ("c01", "c02")
        ],
        "planned_slots": [
            {"case_id": case, "repeat_id": 0, "arm": arm}
            for case in ("c01", "c02")
            for arm in ("baseline", "candidate")
        ],
        "partition_digest": _sha(partition_raw),
        "minimum_difference": 0.03,
        "policy": {"invariant_expected": "same-task-information-budget", "max_infra_retries": 1},
        "arm_identities": {
            arm: {"kind": "opaque_label", "value": arm} for arm in ("baseline", "candidate")
        },
        "multiple_comparison": "bonferroni_for_joint_claim",
        "stage": "held_out",
        "split": "confirm",
        "runner": {},
        "verifier_profile": "fixed",
        "bootstrap": {
            "seed": 41,
            "resamples": 64,
            "confidence": 0.95,
            "simultaneous_method": "bonferroni",
            "group_order": "utf8_bytewise_ascending",
            "generator": "cpython312_random_mt19937_randrange_v1",
            "independent_clusters": True,
            "fixed_sample": True,
            "pre_outcome_uniform_sampling": True,
            "bootstrap_indices": [[0, 1]] * 64,
        },
    }
    declaration_raw = canonical_bytes(declaration) + b"\n"
    digest = _sha(declaration_raw)
    slot: dict[str, object] = {
        "condition_digest": digest,
        "observed_condition": "same-task-information-budget",
        "outcome": {"status": "missing", "reason": "not_started"},
        "outcome_origin": "not_evaluated",
        "history": {
            "reserved": False,
            "reservation_count": 0,
            "max_infra_retries": 1,
            "terminal_state": "not_started",
            "outcome_origin": "not_evaluated",
        },
        "attempts": [],
    }
    source: dict[str, object] = {
        "schema": "goppi_eosa.paired_binary_common_input.v2",
        "condition_digest": digest,
        "cases": [
            {"case_id": case, "repeats": [{"repeat_id": 0, "baseline": slot, "candidate": slot}]}
            for case in ("c01", "c02")
        ],
    }
    input_raw = canonical_bytes(source) + b"\n"
    if not canonical_input:
        input_raw = json.dumps(source, indent=2).encode() + b"\n"
    sidecar = {
        "schema": "goppi_eosa.paired_binary_partition.v2",
        "partition_digest": _sha(partition_raw),
        "input_identity": _sha(input_raw),
        "clusters": partition["clusters"],
    }
    documents: list[tuple[str, bytes]] = [
        ("input", input_raw),
        ("declaration", declaration_raw),
        ("partition", partition_raw),
        ("sidecar", (json.dumps(sidecar, separators=(",", ":")) + "\n").encode()),
    ]
    paths: list[str] = []
    for name, raw in documents:
        path = directory / f"{name}.json"
        path.write_bytes(raw)
        paths.extend((f"--{name}", str(path)))
    return paths


def test_cli_accepts_legacy_ab_shape_in_v2_and_marks_missing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main([*_files(tmp_path, canonical_input=True), "--json"]) == 0
    output = json.loads(capsys.readouterr().out)
    assert output["comparisons"]["candidate_vs_baseline"]["state"] == "not_measured"
    assert output["comparisons"]["candidate_vs_control"]["state"] == "not_planned"
    assert output["external_input_identity_checked"] is False
    assert output["budget"]["comparisons"]["candidate_vs_baseline"]["reason"] == "cap_absent"


def test_cli_rejects_noncanonical_input_bytes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main([*_files(tmp_path, canonical_input=False), "--json"]) != 0
    error = json.loads(capsys.readouterr().err)
    assert error["reason"] == "NONCANONICAL_JSON_INPUT"


def test_external_input_pin_rejects_rebound_tamper_before_measurement(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    args = _files(tmp_path, canonical_input=True)
    source_path = Path(args[1])
    original_sha = _sha(source_path.read_bytes())
    source = json.loads(source_path.read_bytes())
    source["cases"][0]["repeats"][0]["candidate"]["outcome"]["reason"] = "unknown"
    changed = canonical_bytes(source) + b"\n"
    source_path.write_bytes(changed)
    sidecar_path = Path(args[7])
    sidecar = json.loads(sidecar_path.read_bytes())
    sidecar["input_identity"] = _sha(changed)
    sidecar_path.write_bytes(canonical_bytes(sidecar) + b"\n")
    assert main([*args, "--expected-input-sha256", original_sha, "--json"]) == EXPECTED_BINDING_EXIT
    error = json.loads(capsys.readouterr().err)
    assert error["reason"] == "INPUT_IDENTITY_MISMATCH"


def test_noncanonical_decimal_cap_is_rejected_before_comparison(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    args = _files(tmp_path, canonical_input=True)
    path = Path(args[3])
    declaration = json.loads(path.read_bytes())
    declaration["budget_cap"] = {
        "scope": "per_case_repeat_arm_cumulative_attempts",
        "duration_ms": 100,
        "cost_usd": 0.3,
    }
    canonical = canonical_bytes(declaration) + b"\n"
    assert b'"cost_usd":0.3' in canonical
    path.write_bytes(canonical.replace(b'"cost_usd":0.3', b'"cost_usd":0.29999999999999999'))
    assert main([*args, "--json"]) == EXPECTED_BINDING_EXIT
    error = json.loads(capsys.readouterr().err)
    assert error["reason"] == "NONCANONICAL_JSON_INPUT"
    assert error["location"] == "/declaration"


def test_result_contract_rejects_empty_claims_and_missing_metrics(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main([*_files(tmp_path, canonical_input=True), "--json"]) == 0
    result: dict[str, Any] = json.loads(capsys.readouterr().out)
    assert _result_valid(result)
    mutations: tuple[Callable[[dict[str, Any]], object], ...] = (
        lambda row: row["comparisons"].update(candidate_vs_baseline={}),
        lambda row: row.pop("unnecessary_action_rate"),
        lambda row: row.pop("scope"),
        lambda row: row["unnecessary_action_rate"]["baseline"].update(rate=2),
        lambda row: row["scope"].update(stage="held_out", split="explore"),
        lambda row: row["comparisons"]["candidate_vs_baseline"].update(
            state="not_measured", reason=None
        ),
        lambda row: row["comparisons"]["candidate_vs_baseline"].update(
            state="measured", decision="supported", interval_95=None
        ),
    )
    for mutation in mutations:
        changed = json.loads(json.dumps(result))
        mutation(changed)
        assert not _result_valid(changed)

    measured = json.loads(json.dumps(result))
    measured["state"] = "measured"
    baseline = measured["comparisons"]["candidate_vs_baseline"]
    baseline.update(
        state="measured",
        reason=None,
        effect=1,
        interval_95={"nominal_level": 0.95, "low": 1, "high": 1, "replicates": 64},
        simultaneous_interval={"nominal_level": 0.95, "low": 1, "high": 1, "replicates": 64},
        statistical_decision="supported",
        decision="withheld",
        decision_reason="cap_absent",
    )
    baseline["counts"].update(complete_cases=2, unavailable_slots=0)
    assert _result_valid(measured)
    baseline["decision"] = "supported"
    baseline["decision_reason"] = None
    assert not _result_valid(measured)


def test_result_contract_binds_budget_cap_arms_and_final_decision(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main([*_files(tmp_path, canonical_input=True), "--json"]) == 0
    result: dict[str, Any] = json.loads(capsys.readouterr().out)
    assert _result_valid(result)

    absent_within = json.loads(json.dumps(result))
    absent_within["budget"]["comparisons"]["candidate_vs_baseline"] = {
        "state": "reported_within_cap",
        "reason": None,
    }
    assert not _result_valid(absent_within)

    false_support = json.loads(json.dumps(absent_within))
    false_support["state"] = "measured"
    baseline = false_support["comparisons"]["candidate_vs_baseline"]
    baseline.update(
        state="measured",
        reason=None,
        effect=1,
        interval_95={"nominal_level": 0.95, "low": 1, "high": 1, "replicates": 64},
        simultaneous_interval={"nominal_level": 0.95, "low": 1, "high": 1, "replicates": 64},
        statistical_decision="supported",
        decision="supported",
        decision_reason=None,
    )
    baseline["counts"].update(complete_cases=2, unavailable_slots=0)
    assert not _result_valid(false_support)

    cap_with_absent_arms = json.loads(json.dumps(result))
    cap_with_absent_arms["budget"]["cap"] = {
        "scope": "per_case_repeat_arm_cumulative_attempts",
        "duration_ms": 100,
        "cost_usd": 0,
    }
    assert not _result_valid(cap_with_absent_arms)

    absent_with_within_arm = json.loads(json.dumps(result))
    absent_with_within_arm["budget"]["arms"]["baseline"]["state"] = "reported_within_cap"
    assert not _result_valid(absent_with_within_arm)

    capped = json.loads(json.dumps(cap_with_absent_arms))
    for slot in capped["budget"]["slots"]:
        slot["state"] = "usage_unreported"
    for arm in ("baseline", "candidate"):
        capped["budget"]["arms"][arm]["state"] = "usage_unreported"
        capped["budget"]["arms"][arm]["states"] = {"usage_unreported": 2}
    capped["budget"]["comparisons"]["candidate_vs_baseline"] = {
        "state": "withheld",
        "reason": "usage_unreported",
    }
    assert _result_valid(capped)

    capped_with_false_within = json.loads(json.dumps(capped))
    capped_with_false_within["budget"]["comparisons"]["candidate_vs_baseline"] = {
        "state": "reported_within_cap",
        "reason": None,
    }
    assert not _result_valid(capped_with_false_within)

    capped_with_false_withheld = json.loads(json.dumps(capped))
    for arm in ("baseline", "candidate"):
        capped_with_false_withheld["budget"]["arms"][arm]["state"] = "reported_within_cap"
        capped_with_false_withheld["budget"]["arms"][arm]["states"] = {"reported_within_cap": 2}
    assert not _result_valid(capped_with_false_withheld)


def test_public_report_validation_recomputes_budget_after_schema_admission(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main([*_files(tmp_path, canonical_input=True), "--json"]) == 0
    report: dict[str, Any] = json.loads(capsys.readouterr().out)
    path = tmp_path / "result.json"
    path.write_bytes(canonical_bytes(report) + b"\n")
    assert main(["--validate-report", str(path), "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == report

    changed = json.loads(json.dumps(report))
    changed["budget"]["slots"][0]["known_duration_ms"] = 1
    assert _result_valid(changed)
    path.write_bytes(canonical_bytes(changed) + b"\n")
    assert main(["--validate-report", str(path), "--json"]) == EXPECTED_BINDING_EXIT
    error = json.loads(capsys.readouterr().err)
    assert error["reason"] == "BUDGET_REPORT_MISMATCH"


def test_result_schema_keeps_confirm_decision_when_cap_is_reported_within(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main([*_files(tmp_path, canonical_input=True), "--json"]) == 0
    report: dict[str, Any] = json.loads(capsys.readouterr().out)
    report["state"] = "measured"
    comparison = report["comparisons"]["candidate_vs_baseline"]
    comparison.update(
        state="measured",
        reason=None,
        effect=1,
        interval_95={"nominal_level": 0.95, "low": 1, "high": 1, "replicates": 64},
        simultaneous_interval={"nominal_level": 0.95, "low": 1, "high": 1, "replicates": 64},
        statistical_decision="supported",
        decision="supported",
        decision_reason=None,
    )
    comparison["counts"].update(complete_cases=2, unavailable_slots=0)
    budget = report["budget"]
    budget["cap"] = {
        "scope": "per_case_repeat_arm_cumulative_attempts",
        "duration_ms": 100,
        "cost_usd": 0,
    }
    for slot in budget["slots"]:
        slot.update(
            state="reported_within_cap",
            duration_ms_total=1,
            cost_usd_total="0",
            known_duration_ms=1,
            known_cost_usd="0",
            attempts=[
                {
                    "duration_ms": 1,
                    "duration_source": "operator_declared_unverified",
                    "cost_usd": 0,
                    "cost_source": "operator_declared_unverified",
                    "retry_reason": None,
                }
            ],
        )
    for arm in ("baseline", "candidate"):
        budget["arms"][arm]["state"] = "reported_within_cap"
        budget["arms"][arm]["states"] = {"reported_within_cap": 2}
    budget["comparisons"]["candidate_vs_baseline"] = {
        "state": "reported_within_cap",
        "reason": None,
    }
    assert _result_valid(report)
    path = tmp_path / "positive-result.json"
    path.write_bytes(canonical_bytes(report) + b"\n")
    assert main(["--validate-report", str(path), "--json"]) == 0
    capsys.readouterr()

    slot_over = json.loads(json.dumps(report))
    slot = next(row for row in slot_over["budget"]["slots"] if row["arm"] == "candidate")
    slot["attempts"][0]["duration_ms"] = 101
    slot["known_duration_ms"] = slot["duration_ms_total"] = 101
    slot["state"] = "reported_over_cap"
    assert _result_valid(slot_over)
    path.write_bytes(canonical_bytes(slot_over) + b"\n")
    assert main(["--validate-report", str(path), "--json"]) == EXPECTED_BINDING_EXIT
    assert json.loads(capsys.readouterr().err)["reason"] == "BUDGET_REPORT_MISMATCH"

    exploratory = json.loads(json.dumps(report))
    exploratory["comparisons"]["candidate_vs_baseline"].update(
        decision="exploratory", decision_reason="exploratory_split"
    )
    assert not _result_valid(exploratory)

    withheld = json.loads(json.dumps(report))
    withheld["comparisons"]["candidate_vs_baseline"].update(
        decision="withheld", decision_reason="usage_unreported"
    )
    assert not _result_valid(withheld)
