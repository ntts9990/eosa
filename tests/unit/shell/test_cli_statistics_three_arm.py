from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest
from eosa_core.canonical import canonical_bytes

from eosa.cli.evidence import EvidenceError
from eosa.cli.local_json import validate
from eosa.cli.statistics_three_arm import main
from eosa.instrument.evidence.three_arm_budget import MAX_ATTEMPTS
from eosa.instrument.evidence.three_arm_result import (
    ResultConsistencyError,
    validate_three_arm_result,
)
from eosa.instrument.ingest.schema import packaged_validator

EXPECTED_BINDING_EXIT = 2
RESERVATION_LIMIT = 4
ARMS = ("baseline", "candidate", "control")
TRANSCRIBED = "external_judgment_transcribed"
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
        for arm in ARMS:
            case["repeats"][0][arm]["condition_digest"] = _sha(declaration_raw)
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
    changed = [
        (row["case_id"], row["arm"])
        for row, before in zip(report["budget"]["slots"], reference["budget"]["slots"], strict=True)
        if row != before
    ]
    assert changed == [("c01", arm)]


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
        ((32.1, 32.2, 35.7), "reported_within_cap", "100.0"),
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


def _transcribe(exchange: Exchange, arms: tuple[str, ...], *, capped: bool) -> None:
    if not capped:
        del exchange[0]["budget_cap"]
    for case in exchange[1]["cases"]:
        for arm in ARMS:
            slot = case["repeats"][0][arm]
            if not capped:
                for key in ("budget_state", "actual_compliance", "unreported_attempts"):
                    del slot[key]
            if arm in arms:
                slot["outcome_origin"] = slot["history"]["outcome_origin"] = TRANSCRIBED


@pytest.mark.parametrize("arms", [("control",), ("baseline",), ("candidate",), ARMS])
@pytest.mark.parametrize("capped", [True, False])
def test_cli_withholds_the_conclusion_for_transcribed_judgments(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], arms: tuple[str, ...], capped: bool
) -> None:
    args = _three_arms(tmp_path, lambda exchange: _transcribe(exchange, arms, capped=capped))
    report = _report(args, capsys)
    assert report["slot_issues"] == {f"{arm}:{TRANSCRIBED}": 2 for arm in arms}
    for name, pair in (
        ("candidate_vs_baseline", {"baseline", "candidate"}),
        ("candidate_vs_control", {"control", "candidate"}),
    ):
        comparison = report["comparisons"][name]
        assert (comparison["state"], comparison["effect"]) == ("measured", 1)
        assert comparison["counts"]["complete_cases"] == comparison["counts"]["planned_cases"]
        assert comparison["statistical_decision"] == "supported"
        expected = ("supported", None) if capped else ("withheld", "cap_absent")
        if pair & set(arms):
            expected = ("withheld", TRANSCRIBED)
        assert (comparison["decision"], comparison["decision_reason"]) == expected


@pytest.mark.parametrize("capped", [True, False])
def test_result_contract_binds_the_transcribed_reason_to_its_slot_count(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], capped: bool
) -> None:
    args = _three_arms(
        tmp_path, lambda exchange: _transcribe(exchange, ("control",), capped=capped)
    )
    report = _report(args, capsys)

    def valid(name: str, decision: str, reason: str | None) -> bool:
        changed = deepcopy(report)
        changed["comparisons"][name].update(decision=decision, decision_reason=reason)
        return _result_valid(changed)

    assert valid("candidate_vs_control", "withheld", TRANSCRIBED)
    assert not valid("candidate_vs_control", "supported", None)
    assert not valid("candidate_vs_control", "withheld", "cap_absent")
    assert not valid("candidate_vs_control", "exploratory", "exploratory_split")
    assert not valid("candidate_vs_baseline", "withheld", TRANSCRIBED)
    for issues in ({}, {f"control:{TRANSCRIBED}": 0}, {f"baseline:{TRANSCRIBED}": 2}):
        changed = deepcopy(report)
        changed["slot_issues"] = issues
        assert not _result_valid(changed)


def test_packaged_contracts_share_the_judgment_and_duration_fields() -> None:
    declaration: Any = packaged_validator("goppi_eosa.paired_binary_common_declaration.v2").schema
    source: Any = packaged_validator("goppi_eosa.paired_binary_common_input.v2").schema
    result: Any = packaged_validator("goppi_eosa.three_arm_comparison.v1").schema
    policy = declaration["properties"]["policy"]
    assert policy["properties"]["invariant_mismatch"] == {"enum": ["record", "exclude"]}
    assert "invariant_mismatch" not in policy["required"]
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
        assert budget_slot[field] == {"type": ["string", "null"]}
