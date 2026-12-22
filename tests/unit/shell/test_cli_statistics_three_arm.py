from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest
from _repo_paths import repo_root
from eosa_core.canonical import canonical_bytes

from eosa.cli import statistics_three_arm
from eosa.cli.evidence import EvidenceError
from eosa.cli.local_json import validate
from eosa.cli.statistics_summary import THREE_ARM_REASON_TEXT
from eosa.cli.statistics_three_arm import main
from eosa.instrument.evidence.three_arm_budget import MAX_ATTEMPTS, MAX_SAFE_INT
from eosa.instrument.evidence.three_arm_comparison import COMPARISON_ARMS
from eosa.instrument.evidence.three_arm_result import (
    ResultConsistencyError,
    validate_three_arm_result,
)
from eosa.instrument.ingest.schema import packaged_validator

EXPECTED_BINDING_EXIT = 2
RESERVATION_LIMIT = 4
ARMS = ("baseline", "candidate", "control")
GRADED, TRANSCRIBED = "goppi_verifier_recomputed", "external_judgment_transcribed"
COPIED_PROFILE = "operator_json_stdio_v1"
MISSING_CONDITION = (
    repo_root(Path(__file__).resolve()) / "fixtures/conformance/three-arm-missing-condition-v1"
)
MISSING_CONDITION_SHA256 = {
    "input": "4167d053560dd1c2fde4a9c00c400ba97f7900aba49c1aec8fd87c503a74f9d8",
    "manifest": "0a6e7de4e755e739c3d998c25594cd00723e2ba0c5b095b11a27abc7634e58f4",
    "declaration": "e2df470de1554e1fc614adf1bf7c880578462d05fd60884d5d31c7cef4b320ad",
    "partition": "a8f2204c03287758a9b9a0e2f1cae15b2af3416de012e1935729640a31500ad0",
    "sidecar": "472f05a04bb624d9226f286017fb00f9442232d33e21e7f6c7f45a1af20b9a66",
}
Exchange = tuple[dict[str, Any], dict[str, Any]]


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
    partition_raw = canonical_bytes(partition) + b"\n"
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
        "control_rule": None,
        "multiple_comparison": "bonferroni_for_joint_claim",
        "stage": "held_out",
        "split": "confirm",
        "runner": {},
        "verifier_profile": "goppi_exact_match_v1",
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
        ("sidecar", canonical_bytes(sidecar) + b"\n"),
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


def _rebind(args: list[str], *, retries: int, candidate: dict[str, object]) -> None:
    """Declare a retry limit, replace one candidate slot, and reseal the four files."""
    source_path, declaration_path, sidecar_path = Path(args[1]), Path(args[3]), Path(args[7])
    declaration = json.loads(declaration_path.read_bytes())
    declaration["policy"]["max_infra_retries"] = retries
    declaration_raw = canonical_bytes(declaration) + b"\n"
    declaration_path.write_bytes(declaration_raw)
    source = json.loads(source_path.read_bytes())
    source["condition_digest"] = _sha(declaration_raw)
    source["cases"][0]["repeats"][0]["candidate"] = candidate
    for case in source["cases"]:
        for arm in ("baseline", "candidate"):
            slot = case["repeats"][0][arm]
            slot["condition_digest"] = _sha(declaration_raw)
            slot["history"]["max_infra_retries"] = retries
    source_raw = canonical_bytes(source) + b"\n"
    source_path.write_bytes(source_raw)
    sidecar = json.loads(sidecar_path.read_bytes())
    sidecar["input_identity"] = _sha(source_raw)
    sidecar_path.write_bytes(canonical_bytes(sidecar) + b"\n")


def _unattached(reservations: int, terminal: str) -> dict[str, object]:
    return {
        "observed_condition": None,
        "observed_action": None,
        "outcome": {"status": "missing", "reason": "unknown"},
        "outcome_origin": "not_evaluated",
        "history": {
            "reserved": True,
            "reservation_count": reservations,
            "terminal_state": terminal,
            "outcome_origin": "not_evaluated",
        },
        "attempts": [
            {
                "attempt_index": index,
                "reservation_sequence": index + 1,
                "retry_reason": "runner_crashed" if index else None,
                "attachment_sha256": None,
                "duration_ms": None,
                "duration_source": "unavailable",
                "cost_usd": None,
                "cost_source": "unavailable",
            }
            for index in range(reservations)
        ],
    }


@pytest.mark.parametrize(
    ("retries", "reservations", "terminal"),
    [
        (0, 1, "abandoned_retry_limit"),
        (1, 1, "abandoned"),
        (1, 2, "abandoned_retry_limit"),
        (3, 3, "abandoned"),
        (3, 4, "abandoned_retry_limit"),
    ],
)
def test_cli_accepts_each_reservation_boundary(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    retries: int,
    reservations: int,
    terminal: str,
) -> None:
    args = _files(tmp_path, canonical_input=True)
    _rebind(args, retries=retries, candidate=_unattached(reservations, terminal))
    assert main([*args, "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    slot = next(
        row
        for row in report["budget"]["slots"]
        if (row["case_id"], row["arm"]) == ("c01", "candidate")
    )
    assert len(slot["attempts"]) == slot["missing_duration_attempts"] == reservations
    assert report["slot_issues"] == {}

    _rebind(args, retries=retries, candidate=_unattached(reservations, "missing"))
    assert main([*args, "--json"]) == EXPECTED_BINDING_EXIT
    error = json.loads(capsys.readouterr().err)
    assert error["reason"] == "OUTCOME_HISTORY_INCONSISTENT"


@pytest.mark.parametrize(("retries", "reservations"), [(3, 5), (4, 1), (16, 17)])
def test_cli_rejects_inputs_beyond_the_retry_bound(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], retries: int, reservations: int
) -> None:
    args = _files(tmp_path, canonical_input=True)
    _rebind(args, retries=retries, candidate=_unattached(reservations, "abandoned_retry_limit"))
    assert main([*args, "--json"]) == EXPECTED_BINDING_EXIT
    error = json.loads(capsys.readouterr().err)
    assert (error["reason"], error["location"]) == ("SCHEMA_VALIDATION_FAILED", "/input")


@pytest.mark.parametrize("retries", [-1, 4, 16])
def test_cli_rejects_a_declared_retry_limit_outside_zero_to_three(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], retries: int
) -> None:
    args = _files(tmp_path, canonical_input=True)
    path = Path(args[3])
    declaration = json.loads(path.read_bytes())
    declaration["policy"]["max_infra_retries"] = retries
    path.write_bytes(canonical_bytes(declaration) + b"\n")
    assert main([*args, "--json"]) == EXPECTED_BINDING_EXIT
    error = json.loads(capsys.readouterr().err)
    assert (error["reason"], error["location"]) == ("SCHEMA_VALIDATION_FAILED", "/declaration")


def test_saved_report_rejects_a_fifth_attempt(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    args = _files(tmp_path, canonical_input=True)
    _rebind(args, retries=3, candidate=_unattached(4, "abandoned_retry_limit"))
    assert main([*args, "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    path = tmp_path / "report.json"
    path.write_text(json.dumps(report))
    assert main(["--validate-report", str(path), "--json"]) == 0
    capsys.readouterr()
    slot = next(row for row in report["budget"]["slots"] if row["attempts"])
    slot["attempts"].append(deepcopy(slot["attempts"][-1]))
    slot["missing_duration_attempts"] = slot["missing_cost_attempts"] = RESERVATION_LIMIT + 1
    path.write_text(json.dumps(report))
    assert main(["--validate-report", str(path), "--json"]) == EXPECTED_BINDING_EXIT
    assert json.loads(capsys.readouterr().err)["reason"] == "SCHEMA_VALIDATION_FAILED"
    with pytest.raises(ResultConsistencyError, match="INVALID_BUDGET_REPORT"):
        validate_three_arm_result(report)


def test_packaged_contracts_share_the_parser_retry_bound() -> None:
    assert MAX_ATTEMPTS == RESERVATION_LIMIT
    declaration: Any = packaged_validator("goppi_eosa.paired_binary_common_declaration.v2").schema
    source: Any = packaged_validator("goppi_eosa.paired_binary_common_input.v2").schema
    result: Any = packaged_validator("goppi_eosa.three_arm_comparison.v1").schema
    policy = declaration["properties"]["policy"]["properties"]
    assert policy["max_infra_retries"]["maximum"] == MAX_ATTEMPTS - 1
    repeat = source["properties"]["cases"]["items"]["properties"]["repeats"]["items"]
    for arm in ("baseline", "candidate", "control"):
        slot = repeat["properties"][arm]["properties"]
        history = slot["history"]["properties"]
        assert history["max_infra_retries"]["maximum"] == MAX_ATTEMPTS - 1
        assert history["reservation_count"]["maximum"] == MAX_ATTEMPTS
        assert slot["attempts"]["maxItems"] == MAX_ATTEMPTS
        index = slot["attempts"]["items"]["properties"]["attempt_index"]
        assert index["maximum"] == MAX_ATTEMPTS - 1
        for field in ("duration_ms", "cost_usd"):
            assert slot["unreported_attempts"]["properties"][field]["maximum"] == MAX_ATTEMPTS
    assert result["$defs"]["budget_slot"]["properties"]["attempts"]["maxItems"] == MAX_ATTEMPTS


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
    changed["budget"]["slots"][0]["known_duration_ms"] = "1"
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
            duration_ms_total="1",
            cost_usd_total="0",
            known_duration_ms="1",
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
    slot["known_duration_ms"] = slot["duration_ms_total"] = "101"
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


def _graded(case_index: int, arm: str) -> dict[str, Any]:
    return {
        "observed_condition": "same-task-information-budget",
        "observed_action": "reserve",
        "outcome": {"status": "observed", "value": int(arm == "candidate")},
        "outcome_origin": "goppi_verifier_recomputed",
        "history": {
            "reserved": True,
            "reservation_count": 1,
            "max_infra_retries": 3,
            "terminal_state": "graded_observed",
            "outcome_origin": "goppi_verifier_recomputed",
        },
        "attempts": [
            {
                "attempt_index": 0,
                "reservation_sequence": 1 + 10 * (3 * case_index + ARMS.index(arm)),
                "retry_reason": None,
                "attachment_sha256": "sha256:" + "d" * 64,
                "duration_ms": 1,
                "duration_source": "operator_declared_unverified",
                "cost_usd": 0,
                "cost_source": "operator_declared_unverified",
            }
        ],
        "budget_state": "reported_within_cap",
        "actual_compliance": "not_authenticated",
        "unreported_attempts": {"duration_ms": 0, "cost_usd": 0},
    }


def _three_arms(directory: Path, change: Callable[[Exchange], object]) -> list[str]:
    """Grade every slot of three capped arms, apply one change, and reseal the files."""
    args = _files(directory, canonical_input=True)
    source_path, declaration_path, sidecar_path = Path(args[1]), Path(args[3]), Path(args[7])
    declaration = json.loads(declaration_path.read_bytes())
    declaration["policy"].update(max_infra_retries=3, invariant_mismatch="exclude")
    declaration.update(
        planned_arms=list(ARMS),
        planned_slots=[
            {"case_id": case, "repeat_id": 0, "arm": arm} for case in ("c01", "c02") for arm in ARMS
        ],
        arm_identities={arm: {"kind": "opaque_label", "value": arm} for arm in ARMS},
        control_rule={"rule_id": "simple", "version": "1", "rule_source": "fixed"},
        budget_cap={
            "scope": "per_case_repeat_arm_cumulative_attempts",
            "duration_ms": 100,
            "cost_usd": 0,
        },
    )
    source = json.loads(source_path.read_bytes())
    source["cases"] = [
        {
            "case_id": case,
            "repeats": [{"repeat_id": 0, **{arm: _graded(index, arm) for arm in ARMS}}],
        }
        for index, case in enumerate(("c01", "c02"))
    ]
    change((declaration, source))
    declaration_raw = canonical_bytes(declaration) + b"\n"
    declaration_path.write_bytes(declaration_raw)
    source["condition_digest"] = _sha(declaration_raw)
    for case in source["cases"]:
        for repeat in case["repeats"]:
            for arm in declaration["planned_arms"]:
                repeat[arm]["condition_digest"] = _sha(declaration_raw)
    source_raw = canonical_bytes(source) + b"\n"
    source_path.write_bytes(source_raw)
    sidecar = json.loads(sidecar_path.read_bytes())
    sidecar["input_identity"] = _sha(source_raw)
    sidecar_path.write_bytes(canonical_bytes(sidecar) + b"\n")
    return args


def _slot_of(exchange: Exchange, arm: str) -> dict[str, Any]:
    slot: dict[str, Any] = exchange[1]["cases"][0]["repeats"][0][arm]
    return slot


def _report(args: list[str], capsys: pytest.CaptureFixture[str]) -> dict[str, Any]:
    """Measure one exchange, then submit the printed result to the saved-report check."""
    assert main([*args, "--json"]) == 0
    report: dict[str, Any] = json.loads(capsys.readouterr().out)
    path = Path(args[1]).with_name("report.json")
    path.write_bytes(canonical_bytes(report) + b"\n")
    assert main(["--validate-report", str(path), "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == report
    return report


def _error(args: list[str], capsys: pytest.CaptureFixture[str]) -> tuple[str, str]:
    assert main([*args, "--json"]) == EXPECTED_BINDING_EXIT
    error = json.loads(capsys.readouterr().err)
    return error["reason"], error["location"]


@pytest.mark.parametrize("arm", ARMS)
def test_cli_counts_an_excluded_slot_without_a_condition_as_missing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], arm: str
) -> None:
    reference = _report(_three_arms(tmp_path, lambda _: None), capsys)
    for comparison in reference["comparisons"].values():
        assert comparison["decision"] == "supported"

    def exclude(exchange: Exchange) -> None:
        _slot_of(exchange, arm).update(
            observed_condition=None, outcome={"status": "missing", "reason": "unknown"}
        )

    report = _report(_three_arms(tmp_path, exclude), capsys)
    assert report["slot_issues"] == {f"{arm}:condition_unreported": 1}
    unaffected = {"baseline": "candidate_vs_control", "control": "candidate_vs_baseline"}.get(arm)
    for name, comparison in report["comparisons"].items():
        if name == unaffected:
            assert comparison == reference["comparisons"][name]
        else:
            assert comparison["reason"] == comparison["decision_reason"] == "condition_unreported"
    assert report["budget"] == reference["budget"]


@pytest.mark.parametrize("arm", ARMS)
@pytest.mark.parametrize("value", [0, 1])
def test_cli_rejects_a_result_without_a_condition_under_exclusion(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], arm: str, value: int
) -> None:
    def claim(exchange: Exchange) -> None:
        _slot_of(exchange, arm).update(
            observed_condition=None, outcome={"status": "observed", "value": value}
        )

    assert _error(_three_arms(tmp_path, claim), capsys) == (
        "OUTCOME_HISTORY_INCONSISTENT",
        "/input",
    )


def test_cli_rejects_an_unknown_mismatch_rule(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    args = _three_arms(
        tmp_path, lambda exchange: exchange[0]["policy"].update(invariant_mismatch="ignore")
    )
    assert _error(args, capsys) == ("SCHEMA_VALIDATION_FAILED", "/declaration")


@pytest.mark.parametrize(
    ("durations", "state", "total"),
    [
        ((10.5,), "reported_within_cap", "10.5"),
        ((0.1, 0.2), "reported_within_cap", "0.3"),
        ((32.1, 32.2, 35.7), "reported_within_cap", "100"),
        ((99.9, 0.10000000000000002), "reported_over_cap", "100.00000000000000002"),
    ],
)
def test_cli_adds_fractional_durations_exactly(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    durations: tuple[float, ...],
    state: str,
    total: str,
) -> None:
    def retry(exchange: Exchange) -> None:
        slot = _slot_of(exchange, "control")
        final = slot["attempts"][0]
        slot["attempts"] = [
            {
                **final,
                "attempt_index": index,
                "reservation_sequence": final["reservation_sequence"] + index,
                "retry_reason": "runner_crashed" if index else None,
                "attachment_sha256": final["attachment_sha256"]
                if index == len(durations) - 1
                else None,
                "duration_ms": duration,
            }
            for index, duration in enumerate(durations)
        ]
        slot["history"]["reservation_count"] = len(durations)
        slot["budget_state"] = state

    report = _report(_three_arms(tmp_path, retry), capsys)
    row = next(
        row
        for row in report["budget"]["slots"]
        if (row["case_id"], row["arm"]) == ("c01", "control")
    )
    assert (row["state"], row["duration_ms_total"]) == (state, total)
    assert [attempt["duration_ms"] for attempt in row["attempts"]] == list(durations)


def test_cli_rejects_a_fractional_duration_cap(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    args = _three_arms(
        tmp_path, lambda exchange: exchange[0]["budget_cap"].update(duration_ms=10.5)
    )
    assert _error(args, capsys) == ("SCHEMA_VALIDATION_FAILED", "/declaration")


def _transcribe(exchange: Exchange, *, capped: bool = True) -> None:
    """Declare copied judgments and give every graded slot the matching origin."""
    exchange[0]["verifier_profile"] = COPIED_PROFILE
    if not capped:
        del exchange[0]["budget_cap"]
    for case in exchange[1]["cases"]:
        for arm in ARMS:
            slot = case["repeats"][0][arm]
            slot["outcome_origin"] = slot["history"]["outcome_origin"] = TRANSCRIBED
            if not capped:
                for key in ("budget_state", "actual_compliance", "unreported_attempts"):
                    del slot[key]


@pytest.mark.parametrize("capped", [True, False])
def test_cli_accepts_copied_judgments_and_withholds_the_conclusion(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], capped: bool
) -> None:
    args = _three_arms(tmp_path, lambda exchange: _transcribe(exchange, capped=capped))
    report = _report(args, capsys)
    assert report["slot_issues"] == {f"{arm}:{TRANSCRIBED}": 2 for arm in ARMS}
    for comparison in report["comparisons"].values():
        assert (comparison["state"], comparison["effect"]) == ("measured", 1)
        assert comparison["counts"]["complete_cases"] == comparison["counts"]["planned_cases"]
        assert comparison["statistical_decision"] == "supported"
        assert (comparison["decision"], comparison["decision_reason"]) == ("withheld", TRANSCRIBED)


@pytest.mark.parametrize("arm", ARMS)
@pytest.mark.parametrize("excluded", [False, True])
@pytest.mark.parametrize("copied", [False, True])
def test_cli_rejects_a_graded_origin_outside_the_declared_profile(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    arm: str,
    excluded: bool,
    copied: bool,
) -> None:
    def mislabel(exchange: Exchange) -> None:
        if copied:
            _transcribe(exchange)
        slot = _slot_of(exchange, arm)
        origin = GRADED if copied else TRANSCRIBED
        slot["outcome_origin"] = slot["history"]["outcome_origin"] = origin
        if excluded:
            slot["observed_condition"] = None
            slot["outcome"] = {"status": "missing", "reason": "unknown"}

    assert _error(_three_arms(tmp_path, mislabel), capsys) == (
        "VERIFIER_PROFILE_MISMATCH",
        "/input",
    )


def test_cli_rejects_recomputed_origins_under_a_copied_profile(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    args = _three_arms(
        tmp_path, lambda exchange: exchange[0].update(verifier_profile=COPIED_PROFILE)
    )
    assert _error(args, capsys) == ("VERIFIER_PROFILE_MISMATCH", "/input")


@pytest.mark.parametrize(
    ("terminal", "origin"), [("graded_observed", "not_evaluated"), ("graded_missing", TRANSCRIBED)]
)
def test_input_contract_binds_a_graded_result_to_a_judgment_origin(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], terminal: str, origin: str
) -> None:
    def mislabel(exchange: Exchange) -> None:
        slot = _slot_of(exchange, "control")
        slot["outcome"] = {"status": "missing", "reason": "unknown"}
        slot["outcome_origin"] = slot["history"]["outcome_origin"] = origin
        slot["history"]["terminal_state"] = terminal

    assert _error(_three_arms(tmp_path, mislabel), capsys) == (
        "SCHEMA_VALIDATION_FAILED",
        "/input",
    )


def _with_decision(
    report: dict[str, Any], name: str, decision: str, reason: str | None
) -> dict[str, Any]:
    changed = deepcopy(report)
    changed["comparisons"][name].update(decision=decision, decision_reason=reason)
    return changed


@pytest.mark.parametrize("capped", [True, False])
@pytest.mark.parametrize("name", ["candidate_vs_baseline", "candidate_vs_control"])
def test_result_contract_binds_the_transcribed_reason_to_its_slot_count(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], capped: bool, name: str
) -> None:
    args = _three_arms(tmp_path, lambda exchange: _transcribe(exchange, capped=capped))
    report = _report(args, capsys)
    for decision, reason in (
        ("supported", None),
        ("withheld", "cap_absent"),
        ("exploratory", "exploratory_split"),
    ):
        assert not _result_valid(_with_decision(report, name, decision, reason))
    for issues in ({}, {f"{arm}:{TRANSCRIBED}": 0 for arm in ARMS}):
        assert not _result_valid({**deepcopy(report), "slot_issues": issues})


@pytest.mark.parametrize("name", ["candidate_vs_baseline", "candidate_vs_control"])
def test_result_contract_rejects_a_transcribed_reason_without_copied_judgments(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], name: str
) -> None:
    report = _report(_three_arms(tmp_path, lambda _: None), capsys)
    assert not _result_valid(_with_decision(report, name, "withheld", TRANSCRIBED))


def test_cli_reads_the_pinned_exchange_with_an_unreported_condition(
    capsys: pytest.CaptureFixture[str],
) -> None:
    for name, digest in MISSING_CONDITION_SHA256.items():
        assert _sha((MISSING_CONDITION / f"{name}.json").read_bytes()) == digest
    manifest = json.loads((MISSING_CONDITION / "manifest.json").read_bytes())
    assert {row["path"]: row["sha256"] for row in manifest["files"]} == {
        f"{name}.json": digest
        for name, digest in MISSING_CONDITION_SHA256.items()
        if name != "manifest"
    }
    files = ("input", "declaration", "partition", "sidecar")
    args = [
        part for name in files for part in (f"--{name}", str(MISSING_CONDITION / f"{name}.json"))
    ]
    expected = ["--expected-input-sha256", MISSING_CONDITION_SHA256["input"]]
    assert main([*args, *expected, "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert _result_valid(report)
    validate_three_arm_result(report)
    assert report["slot_issues"] == {"control:condition_unreported": 1}

    baseline = report["comparisons"]["candidate_vs_baseline"]
    assert (baseline["effect"], baseline["counts"]["complete_cases"]) == (1, 1)
    assert baseline["counts"]["unavailable_slots"] == 0
    assert baseline["reason"] == "no_between_cluster_resampling"
    assert (
        report["budget"]["comparisons"]["candidate_vs_baseline"]["state"] == "reported_within_cap"
    )
    control = report["comparisons"]["candidate_vs_control"]
    assert (control["state"], control["decision"]) == ("not_measured", "withheld")
    assert control["reason"] == control["decision_reason"] == "condition_unreported"
    assert control["counts"]["complete_cases"] == 0


def test_packaged_contracts_share_the_judgment_and_duration_fields() -> None:
    declaration: Any = packaged_validator("goppi_eosa.paired_binary_common_declaration.v2").schema
    source: Any = packaged_validator("goppi_eosa.paired_binary_common_input.v2").schema
    result: Any = packaged_validator("goppi_eosa.three_arm_comparison.v1").schema
    policy = declaration["properties"]["policy"]
    assert policy["properties"]["invariant_mismatch"] == {"enum": ["record", "exclude"]}
    assert "invariant_mismatch" not in policy["required"]
    profile = declaration["properties"]["verifier_profile"]
    assert profile["enum"] == ["operator_json_stdio_v1", "goppi_exact_match_v1"]
    assert all(name in profile["description"] for name in profile["enum"])
    assert declaration["properties"]["budget_cap"]["properties"]["duration_ms"]["type"] == "integer"
    repeat = source["properties"]["cases"]["items"]["properties"]["repeats"]["items"]
    for arm in ARMS:
        slot = repeat["properties"][arm]["properties"]
        origins = {"goppi_verifier_recomputed", TRANSCRIBED, "not_evaluated"}
        assert set(slot["outcome_origin"]["enum"]) == origins
        assert set(slot["history"]["properties"]["outcome_origin"]["enum"]) == origins
        assert slot["attempts"]["items"]["properties"]["duration_ms"]["type"] == ["number", "null"]
    budget_slot = result["$defs"]["budget_slot"]["properties"]
    for field in ("duration_ms_total", "known_duration_ms", "cost_usd_total", "known_cost_usd"):
        assert budget_slot[field] == {
            "type": ["string", "null"],
            "pattern": r"^(0|[1-9][0-9]*)(\.[0-9]*[1-9])?$",
        }


def test_cli_accepts_whole_numbers_in_every_numeric_field(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def whole(exchange: Exchange) -> None:
        exchange[0]["minimum_difference"] = 0
        exchange[0]["budget_cap"].update(duration_ms=2, cost_usd=3)
        for case in exchange[1]["cases"]:
            for arm in ARMS:
                case["repeats"][0][arm]["attempts"][0].update(duration_ms=2, cost_usd=3)

    args = _three_arms(tmp_path, whole)
    assert b'"minimum_difference":0,' in Path(args[3]).read_bytes()
    report = _report(args, capsys)
    assert report["minimum_difference"] == 0
    for comparison in report["comparisons"].values():
        assert comparison["decision"] == "supported"
    for slot in report["budget"]["slots"]:
        assert (slot["state"], slot["duration_ms_total"], slot["cost_usd_total"]) == (
            "reported_within_cap",
            "2",
            "3",
        )


def test_cli_adds_whole_and_fractional_amounts_in_one_report(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def mixed(exchange: Exchange) -> None:
        exchange[0]["budget_cap"].update(cost_usd=0.5)
        _slot_of(exchange, "control")["attempts"][0].update(duration_ms=0, cost_usd=0.5)

    report = _report(_three_arms(tmp_path, mixed), capsys)
    row = next(
        row
        for row in report["budget"]["slots"]
        if (row["case_id"], row["arm"]) == ("c01", "control")
    )
    assert (row["duration_ms_total"], row["cost_usd_total"]) == ("0", "0.5")


def _drop_control(exchange: Exchange) -> None:
    declaration, source = exchange
    declaration.update(planned_arms=["baseline", "candidate"], control_rule=None)
    declaration["planned_slots"] = [
        slot for slot in declaration["planned_slots"] if slot["arm"] != "control"
    ]
    del declaration["arm_identities"]["control"]
    for case in source["cases"]:
        del case["repeats"][0]["control"]


def _drop_condition(exchange: Exchange) -> None:
    exchange[0]["policy"]["invariant_expected"] = None
    for case in exchange[1]["cases"]:
        for arm in ARMS:
            case["repeats"][0][arm]["observed_condition"] = None


def test_cli_measures_an_exchange_without_a_control(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    args = _three_arms(tmp_path, _drop_control)
    assert b'"control_rule":null,' in Path(args[3]).read_bytes()
    report = _report(args, capsys)
    assert report["slot_issues"] == {}
    assert report["population"]["planned_primary_slots"] == len(report["budget"]["slots"])
    baseline, control = report["comparisons"].values()
    assert (baseline["effect"], baseline["decision"]) == (1, "supported")
    assert (control["state"], control["decision"]) == ("not_planned", "withheld")
    assert control["decision_reason"] == "control_not_planned"


@pytest.mark.parametrize("rule", ["record", "exclude"])
def test_cli_measures_an_exchange_without_a_declared_condition(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], rule: str
) -> None:
    def change(exchange: Exchange) -> None:
        _drop_condition(exchange)
        exchange[0]["policy"]["invariant_mismatch"] = rule

    report = _report(_three_arms(tmp_path, change), capsys)
    assert report["slot_issues"] == {}
    for comparison in report["comparisons"].values():
        assert (comparison["effect"], comparison["decision"]) == (1, "supported")
        assert comparison["counts"]["unavailable_slots"] == 0


def test_cli_rejects_an_observed_condition_without_a_declared_condition(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def change(exchange: Exchange) -> None:
        _drop_condition(exchange)
        _slot_of(exchange, "control")["observed_condition"] = "same-task-information-budget"

    assert _error(_three_arms(tmp_path, change), capsys) == ("INVALID_OBSERVED_CONDITION", "/input")


@pytest.mark.parametrize("field", ["duration_ms", "cost_usd"])
def test_cli_accepts_the_largest_amount_and_rejects_a_larger_one(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], field: str
) -> None:
    def set_both(value: float) -> Callable[[Exchange], None]:
        def change(exchange: Exchange) -> None:
            exchange[0]["budget_cap"][field] = MAX_SAFE_INT
            _slot_of(exchange, "control")["attempts"][0][field] = value

        return change

    report = _report(_three_arms(tmp_path, set_both(MAX_SAFE_INT)), capsys)
    totals = {row[f"{field}_total"] for row in report["budget"]["slots"]}
    assert str(MAX_SAFE_INT) in totals
    assert {row["state"] for row in report["budget"]["slots"]} == {"reported_within_cap"}

    assert _error(_three_arms(tmp_path, set_both(1e21)), capsys) == (
        "SCHEMA_VALIDATION_FAILED",
        "/input",
    )


@pytest.mark.parametrize(("seed", "valid"), [(0, True), (MAX_SAFE_INT, True), (-1, False)])
def test_cli_reads_only_a_nonnegative_seed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], seed: int, valid: bool
) -> None:
    args = _three_arms(tmp_path, lambda exchange: exchange[0]["bootstrap"].update(seed=seed))
    if valid:
        _report(args, capsys)
    else:
        assert _error(args, capsys) == ("SCHEMA_VALIDATION_FAILED", "/declaration")


@pytest.mark.parametrize("minimum", [True, False, 1, -1])
def test_cli_rejects_a_minimum_difference_outside_the_contract(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], minimum: object
) -> None:
    args = _three_arms(tmp_path, lambda exchange: exchange[0].update(minimum_difference=minimum))
    assert _error(args, capsys) == ("SCHEMA_VALIDATION_FAILED", "/declaration")


@pytest.mark.parametrize("field", ["duration_ms", "cost_usd"])
@pytest.mark.parametrize("place", ["cap", "attempt"])
def test_cli_rejects_a_boolean_amount(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], field: str, place: str
) -> None:
    def change(exchange: Exchange) -> None:
        if place == "cap":
            exchange[0]["budget_cap"][field] = False
        else:
            _slot_of(exchange, "control")["attempts"][0][field] = False

    location = "/declaration" if place == "cap" else "/input"
    assert _error(_three_arms(tmp_path, change), capsys) == ("SCHEMA_VALIDATION_FAILED", location)


def test_an_inconsistent_emitted_result_is_an_internal_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(_: object) -> None:
        raise ResultConsistencyError("BUDGET_REPORT_MISMATCH")

    args = _three_arms(tmp_path, lambda _: None)
    monkeypatch.setattr(statistics_three_arm, "validate_three_arm_result", refuse)
    assert main([*args, "--json"]) != 0
    captured = capsys.readouterr()
    assert captured.out == ""
    assert json.loads(captured.err)["code"] == "INTERNAL_ERROR"


def _summary(args: list[str], capsys: pytest.CaptureFixture[str]) -> str:
    """Read the text for one exchange and confirm that a saved result gives the same text."""
    report = _report(args, capsys)
    assert main([*args, "--view", "summary"]) == 0
    text = capsys.readouterr().out
    saved = Path(args[1]).with_name("report.json")
    assert main(["--validate-report", str(saved), "--view", "summary"]) == 0
    assert capsys.readouterr().out == text
    assert main([*args, "--view", "summary", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == report
    return text


def test_summary_view_gives_both_supported_decisions(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    text = _summary(_three_arms(tmp_path, lambda _: None), capsys)
    interval = "Difference: 100.0000%. 97.5000% interval: [100.0000%, 100.0000%]."
    assert text.splitlines() == [
        "Three-arm comparison: measured. Split: confirm.",
        "Candidate minus baseline: supported.",
        f"  {interval}",
        "  Missing primary slots: 0/4.",
        "Candidate minus control: supported.",
        f"  {interval}",
        "  Missing primary slots: 0/4.",
        "Next: Review the evidence and its limits before a decision.",
        "Human review required. This report grants no approval.",
    ]


def test_summary_view_gives_the_withheld_reason_missing_count_and_next_step(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def exclude(exchange: Exchange) -> None:
        _slot_of(exchange, "control").update(
            observed_condition=None, outcome={"status": "missing", "reason": "unknown"}
        )

    text = _summary(_three_arms(tmp_path, exclude), capsys)
    assert "Candidate minus baseline: supported." in text
    assert text.split("Candidate minus control: ")[1].splitlines() == [
        "withheld.",
        "  Difference: unavailable. Interval unavailable.",
        "  Missing primary slots: 1/4.",
        "  Reason: An attached slot of a compared arm reports no observed condition. "
        "(condition_unreported)",
        "Slot counts by reason: control:condition_unreported 1.",
        "Next: Review the evidence and its limits before a decision.",
        "Next: Find out why the affected slot has no condition value.",
        "Human review required. This report grants no approval.",
    ]


def test_summary_view_covers_copied_judgments_and_an_absent_control(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    text = _summary(_three_arms(tmp_path, _transcribe), capsys)
    assert text.count("Difference: 100.0000%.") == text.count(f"({TRANSCRIBED})") == len(ARMS) - 1
    assert text.count("Next: ") == 1

    args = _files(tmp_path, canonical_input=True)
    assert main([*args, "--view", "summary"]) == 0
    text = capsys.readouterr().out
    assert "Missing primary slots: 4/4." in text
    assert text.count("Missing primary slots") == 1
    assert "(control_not_planned)" in text


def test_summary_view_explains_every_reason_that_can_withhold_a_decision() -> None:
    assert THREE_ARM_REASON_TEXT.keys() == {
        "cap_absent",
        "usage_unreported",
        "reported_over_cap",
        TRANSCRIBED,
        "exploratory_split",
        "duplicate_slot",
        "condition_mismatch",
        "condition_unreported",
        "missing_planned_slot",
        "primary_unavailable",
        "no_between_cluster_resampling",
        "independent_clusters_unasserted",
        "fixed_sample_unasserted",
        "pre_outcome_uniform_sampling_unasserted",
        "control_not_planned",
    }
    assert all(reason and action for reason, action in THREE_ARM_REASON_TEXT.values())


def _repeat_once(exchange: Exchange) -> None:
    """Plan and report one extra repeat of every slot."""
    declaration, source = exchange
    declaration["planned_slots"] += [
        {**slot, "repeat_id": 1} for slot in declaration["planned_slots"]
    ]
    for case in source["cases"]:
        repeat: dict[str, Any] = {**deepcopy(case["repeats"][0]), "repeat_id": 1}
        for arm in ARMS:
            repeat[arm]["attempts"][0]["reservation_sequence"] += 100
        case["repeats"].append(repeat)


@pytest.mark.parametrize("arm", ARMS)
@pytest.mark.parametrize(
    ("condition", "issue"), [("other", "condition_mismatch"), (None, "condition_unreported")]
)
def test_cli_supports_a_gain_and_shows_a_condition_problem_in_a_later_repeat(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    arm: str,
    condition: str | None,
    issue: str,
) -> None:
    def change(exchange: Exchange) -> None:
        _repeat_once(exchange)
        exchange[1]["cases"][0]["repeats"][1][arm]["observed_condition"] = condition

    args = _three_arms(tmp_path, change)
    report = _report(args, capsys)
    assert report["slot_issues"] == {f"{arm}:{issue}": 1}
    assert report["budget"]["arms"][arm]["states"] == {"reported_within_cap": 4}
    for comparison in report["comparisons"].values():
        assert (comparison["decision"], comparison["decision_reason"]) == ("supported", None)
    assert f"Slot counts by reason: {arm}:{issue} 1." in _summary(args, capsys).splitlines()


@pytest.mark.parametrize("arm", ARMS)
def test_cli_never_supports_a_comparison_with_a_primary_condition_problem(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], arm: str
) -> None:
    def change(exchange: Exchange) -> None:
        exchange[0]["policy"]["invariant_mismatch"] = "record"
        _slot_of(exchange, arm)["observed_condition"] = "other"

    report = _report(_three_arms(tmp_path, change), capsys)
    assert report["budget"]["arms"][arm]["state"] == "reported_within_cap"
    for name, comparison in report["comparisons"].items():
        used = arm in COMPARISON_ARMS[name]
        assert comparison["decision"] == ("withheld" if used else "supported")
        assert comparison["decision_reason"] == ("condition_mismatch" if used else None)


@pytest.mark.parametrize("problem", ["other", None])
def test_cli_checks_the_claimed_state_of_a_slot_with_a_condition_problem(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], problem: str | None
) -> None:
    def spend(state: str) -> Callable[[Exchange], None]:
        def change(exchange: Exchange) -> None:
            exchange[0]["policy"]["invariant_mismatch"] = "record"
            slot = _slot_of(exchange, "control")
            slot.update(observed_condition=problem, budget_state=state)
            slot["attempts"][0]["duration_ms"] = 101

        return change

    refused = _error(_three_arms(tmp_path, spend("reported_within_cap")), capsys)
    assert refused == ("BUDGET_STATE_MISMATCH", "/input")
    report = _report(_three_arms(tmp_path, spend("reported_over_cap")), capsys)
    states = {"reported_over_cap": 1, "reported_within_cap": 1}
    assert report["budget"]["arms"]["control"]["states"] == states
    row = next(row for row in report["budget"]["slots"] if row["state"] == "reported_over_cap")
    assert row["duration_ms_total"] == "101"


def test_cli_rejects_an_unknown_verifier_profile(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def rename(exchange: Exchange) -> None:
        _transcribe(exchange)
        exchange[0]["verifier_profile"] = "other_profile_v1"

    assert _error(_three_arms(tmp_path, rename), capsys) == (
        "SCHEMA_VALIDATION_FAILED",
        "/declaration",
    )


def test_cli_rejects_two_arms_that_differ_only_in_kind(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    identity = {"kind": "git_commit", "value": "baseline"}
    args = _three_arms(
        tmp_path, lambda exchange: exchange[0]["arm_identities"].update(control=identity)
    )
    assert _error(args, capsys) == ("INVALID_ARM_IDENTITIES", "/input")


def _regroup(args: list[str], partition_raw: bytes, clusters: object) -> None:
    """Reseal every file around other partition bytes."""
    source_path, declaration_path, partition_path, sidecar_path = map(Path, args[1::2])
    partition_path.write_bytes(partition_raw)
    declaration = json.loads(declaration_path.read_bytes())
    declaration["partition_digest"] = _sha(partition_raw)
    declaration_raw = canonical_bytes(declaration) + b"\n"
    declaration_path.write_bytes(declaration_raw)
    source = json.loads(source_path.read_bytes())
    source["condition_digest"] = _sha(declaration_raw)
    for case in source["cases"]:
        for arm in ARMS:
            case["repeats"][0][arm]["condition_digest"] = _sha(declaration_raw)
    source_raw = canonical_bytes(source) + b"\n"
    source_path.write_bytes(source_raw)
    sidecar = json.loads(sidecar_path.read_bytes())
    sidecar.update(
        partition_digest=_sha(partition_raw), input_identity=_sha(source_raw), clusters=clusters
    )
    sidecar_path.write_bytes(_line(sidecar))


def _line(value: object) -> bytes:
    """Write sorted keys without the string checks of canonical JSON."""
    text = json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    return (text + "\n").encode()


@pytest.mark.parametrize(
    ("name", "refused"), [("\u1112\u1161\u11ab", True), ("e\u0301", True), ("\ud55c", False)]
)
def test_cli_names_the_file_with_a_group_name_outside_nfc(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], name: str, refused: bool
) -> None:
    args = _three_arms(tmp_path, lambda _: None)
    clusters = json.loads(Path(args[5]).read_bytes())["clusters"]
    clusters[0]["group_id"] = name
    _regroup(args, _line({"clusters": clusters}), clusters)
    if refused:
        assert _error(args, capsys) == ("NONCANONICAL_JSON_INPUT", "/partition")
    else:
        assert _report(args, capsys)["population"]["groups"] == len(clusters)


OTHER_SPELLINGS: dict[str, Callable[[bytes], bytes]] = {
    "no-newline": lambda raw: raw.removesuffix(b"\n"),
    "two-newlines": lambda raw: raw + b"\n",
    "crlf": lambda raw: raw.replace(b"\n", b"\r\n"),
    "space": lambda raw: raw.replace(b'":', b'": ', 1),
    "escape": lambda raw: raw.replace(b"g01", b"g\\u00301"),
    "indent": lambda raw: json.dumps(json.loads(raw), indent=1).encode() + b"\n",
}


@pytest.mark.parametrize("name", ["partition", "sidecar"])
@pytest.mark.parametrize("spelling", list(OTHER_SPELLINGS))
def test_cli_rejects_other_bytes_of_the_partition_and_the_sidecar(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    name: str,
    spelling: str,
) -> None:
    args = _three_arms(tmp_path, lambda _: None)
    path = Path(args[5 if name == "partition" else 7])
    raw = OTHER_SPELLINGS[spelling](path.read_bytes())
    assert raw != path.read_bytes()
    if name == "partition":
        _regroup(args, raw, json.loads(raw)["clusters"])
    else:
        path.write_bytes(raw)
    assert _error(args, capsys) == ("NONCANONICAL_JSON_INPUT", f"/{name}")
