"""The standalone CLI emits one typed report or one bounded typed error."""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import pytest
from jsonschema import Draft202012Validator

from eosa.cli.accept import main as accept_main
from eosa.cli.main import main as root_main
from eosa.cli.pair_binary import main

if TYPE_CHECKING:
    from jsonschema.protocols import Validator

PAIRED_COUNT = 2
ERROR_EXIT = 2
ROOT = Path(__file__).resolve().parents[3]


def input_doc() -> dict[str, Any]:
    planned = [
        {"case_id": case_id, "arm": arm, "repeat": 0}
        for case_id in ("a", "b")
        for arm in ("baseline", "candidate")
    ]
    return {
        "schema": "paired_binary_input.v1",
        "source": {"producer": "shell-fixture", "version": "1", "run_id": "one"},
        "outcome_definition": {"name": "success", "positive_means": "the task passed"},
        "metadata": {
            "baseline_context_id": "baseline-fixture",
            "candidate_context_id": "candidate-fixture",
            "evaluator_id": "binary-fixture",
        },
        "primary_case_ids": ["a", "b"],
        "planned_slots": planned,
        "slot_records": [{**slot, "outcome": int(slot["arm"] == "candidate")} for slot in planned],
    }


def policy_doc() -> dict[str, Any]:
    return {
        "schema": "paired_binary_policy.v1",
        "seed": 7,
        "permutation_iterations": 10_000,
        "bootstrap_iterations": 1_000,
        "confidence": 0.95,
        "max_work": 2_000_000,
        "assumptions": {
            "independent_units": True,
            "sign_flip_invariance": True,
            "fixed_sample": True,
        },
    }


def write(path: Path, value: object) -> None:
    path.write_text(json.dumps(value), encoding="utf-8")


def invoke(
    tmp_path: Path,
    capsys: Any,
    *,
    value: dict[str, Any] | None = None,
    policy: dict[str, Any] | None = None,
) -> tuple[int, dict[str, Any], str]:
    input_path = tmp_path / "input.json"
    policy_path = tmp_path / "policy.json"
    write(input_path, input_doc() if value is None else value)
    write(policy_path, policy_doc() if policy is None else policy)
    status = main(["--input", str(input_path), "--policy", str(policy_path), "--json"])
    streams = capsys.readouterr()
    data = json.loads(streams.out if status == 0 else streams.err)
    return status, data, streams.out if status != 0 else streams.err


def test_complete_cohort_reports_descriptive_evidence_with_no_approval(
    tmp_path: Path, capsys: Any
) -> None:
    status, report, other = invoke(tmp_path, capsys)
    assert status == 0 and other == ""
    assert report["schema"] == "paired_binary_evidence.v1"
    assert report["status"] == "measured" and report["estimate"]["n"] == PAIRED_COUNT
    assert report["source_claims"]["verified"] is False
    assert "NO_APPROVAL_OR_DEPLOYMENT_AUTHORITY" in report["limitations"]
    assert report["input_digest"].startswith("sha256:")
    assert report["policy_digest"].startswith("sha256:")
    assert report["accounting"]["primary_transitions"] == {
        "scope": "primary_repeat_zero",
        "complete_pair_count": PAIRED_COUNT,
        "incomplete_pair_count": 0,
        "zero_to_zero": 0,
        "zero_to_one": PAIRED_COUNT,
        "one_to_zero": 0,
        "one_to_one": 0,
    }
    validator = cast(
        "Validator",
        Draft202012Validator(
            json.loads((ROOT / "contracts/paired_binary_evidence.v1.schema.json").read_text())
        ),
    )
    validator.validate(report)
    del report["accounting"]["primary_transitions"]
    validator.validate(report)  # Historical reports remain accepted.


def _evidence_validator() -> Validator:
    return cast(
        "Validator",
        Draft202012Validator(
            json.loads((ROOT / "contracts/paired_binary_evidence.v1.schema.json").read_text())
        ),
    )


def test_assumption_declared_false_differs_from_assumption_left_out(
    tmp_path: Path, capsys: Any
) -> None:
    declared_false = policy_doc()
    declared_false["assumptions"]["independent_units"] = False
    status, report, other = invoke(tmp_path, capsys, policy=declared_false)
    assert status == 0 and other == ""
    assert report["status"] == "not_measured"
    assert report["reason"] == "ASSUMPTIONS_DECLARED_FALSE"
    assert report["assumptions"]["declared_false"] == ["independent_units"]
    assert report["assumptions"]["declared"]["independent_units"] is False
    validator = _evidence_validator()
    validator.validate(report)
    inconsistent = json.loads(json.dumps(report))
    inconsistent["assumptions"]["declared_false"] = []
    assert not validator.is_valid(inconsistent)
    historical = json.loads(json.dumps(report))
    del historical["assumptions"]["declared_false"]
    historical["reason"] = "ASSUMPTIONS_NOT_DECLARED"
    validator.validate(historical)  # Reports from 0.0.2 and earlier remain accepted.

    left_out = policy_doc()
    del left_out["assumptions"]["independent_units"]
    status, error, other = invoke(tmp_path, capsys, policy=left_out)
    assert status == ERROR_EXIT and other == ""
    assert error["schema"] == "evidence_error.v2" and error["code"] == "INVALID_INPUT"
    assert error["location"] == "/policy"


def _one_case_input() -> dict[str, Any]:
    value = input_doc()
    value["primary_case_ids"] = ["a"]
    value["planned_slots"] = [s for s in value["planned_slots"] if s["case_id"] == "a"]
    value["slot_records"] = [s for s in value["slot_records"] if s["case_id"] == "a"]
    return value


def _declared_false_report(
    tmp_path: Path, capsys: Any, *false_names: str, value: dict[str, Any] | None = None
) -> dict[str, Any]:
    settings = policy_doc()
    for name in false_names:
        settings["assumptions"][name] = False
    status, report, other = invoke(tmp_path, capsys, value=value, policy=settings)
    assert status == 0 and other == ""
    return report


@pytest.mark.parametrize(
    ("false_names", "claimed"),
    [
        (("fixed_sample",), ["independent_units"]),
        (("fixed_sample",), ["fixed_sample", "independent_units"]),
        (("fixed_sample", "sign_flip_invariance"), ["fixed_sample"]),
    ],
)
def test_declared_false_must_name_exactly_the_assumptions_declared_false(
    tmp_path: Path, capsys: Any, false_names: tuple[str, ...], claimed: list[str]
) -> None:
    report = _declared_false_report(tmp_path, capsys, *false_names)
    assert report["reason"] == "ASSUMPTIONS_DECLARED_FALSE"
    validator = _evidence_validator()
    validator.validate(report)
    assert report["assumptions"]["declared_false"] == sorted(false_names)
    forged = json.loads(json.dumps(report))
    forged["assumptions"]["declared_false"] = claimed
    assert not validator.is_valid(forged)


def test_declared_false_is_checked_when_an_earlier_reason_applies(
    tmp_path: Path, capsys: Any
) -> None:
    report = _declared_false_report(tmp_path, capsys, "fixed_sample", value=_one_case_input())
    assert report["reason"] == "INSUFFICIENT_PRIMARY_CASES"
    assert report["assumptions"]["declared_false"] == ["fixed_sample"]
    validator = _evidence_validator()
    validator.validate(report)
    forged = json.loads(json.dumps(report))
    forged["assumptions"]["declared_false"] = []
    assert not validator.is_valid(forged)


def test_a_report_without_declared_false_cannot_contradict_its_assumptions(
    tmp_path: Path, capsys: Any
) -> None:
    validator = _evidence_validator()
    measured = _declared_false_report(tmp_path, capsys)
    assert measured["status"] == "measured"
    del measured["assumptions"]["declared_false"]
    validator.validate(measured)
    measured["assumptions"]["declared"]["fixed_sample"] = False
    assert not validator.is_valid(measured)  # Measured requires every assumption to hold.
    undeclared = _declared_false_report(tmp_path, capsys, "fixed_sample")
    del undeclared["assumptions"]["declared_false"]
    undeclared["reason"] = "ASSUMPTIONS_NOT_DECLARED"
    validator.validate(undeclared)
    undeclared["assumptions"]["declared"]["fixed_sample"] = True
    assert not validator.is_valid(undeclared)  # The old reason needs a false assumption.


def test_declared_false_consistency_applies_only_to_reports_that_carry_it(
    tmp_path: Path, capsys: Any
) -> None:
    report = _declared_false_report(tmp_path, capsys, "fixed_sample")
    validator = _evidence_validator()
    historical = json.loads(json.dumps(report))
    del historical["assumptions"]["declared_false"]
    historical["reason"] = "ASSUMPTIONS_NOT_DECLARED"
    validator.validate(historical)  # 0.0.2 reports never carried declared_false.
    mixed = json.loads(json.dumps(report))
    mixed["reason"] = "ASSUMPTIONS_NOT_DECLARED"
    assert not validator.is_valid(mixed)  # A report with the new field uses the new reason.


def test_equal_declared_contexts_do_not_upgrade_a_numeric_difference(
    tmp_path: Path, capsys: Any
) -> None:
    original_status, original, original_other = invoke(tmp_path, capsys)
    value = input_doc()
    value["metadata"]["candidate_context_id"] = value["metadata"]["baseline_context_id"]
    status, report, other = invoke(tmp_path, capsys, value=value)

    assert original_status == status == 0 and original_other == other == ""
    assert report["status"] == "measured"
    assert report["estimate"]["effect"] == 1.0
    assert report["estimate"]["direction"] == "positive"
    assert report["source_claims"]["metadata"]["baseline_context_id"] == "baseline-fixture"
    assert report["source_claims"]["metadata"]["candidate_context_id"] == "baseline-fixture"
    assert report["source_claims"]["verified"] is False
    assert {
        "SOURCE_CLAIMS_UNVERIFIED",
        "ASSUMPTIONS_DECLARED_NOT_VERIFIED",
        "OUTCOME_DEFINITION_UNVERIFIED",
        "NO_APPROVAL_OR_DEPLOYMENT_AUTHORITY",
        "descriptive_statistics_only",
    }.issubset(report["limitations"])
    assert "improvement" not in report and "merge_authorized" not in report

    original["input_digest"] = report["input_digest"]
    original["source_claims"]["metadata"]["candidate_context_id"] = "baseline-fixture"
    assert report == original


def test_observed_zero_and_one_reasons_remain_source_claims(tmp_path: Path, capsys: Any) -> None:
    value = input_doc()
    value["slot_records"][0]["source_reason"] = "ERROR-like text, still observed zero"
    value["slot_records"][1]["source_reason"] = "source says one"
    status, report, other = invoke(tmp_path, capsys, value=value)
    assert status == 0 and other == ""
    assert report["status"] == "measured"
    assert report["accounting"]["primary_repeat_zero"]["observed_zero"] == PAIRED_COUNT
    assert [item["outcome"] for item in report["accounting"]["observed_reason_examples"]] == [
        0,
        1,
    ]
    assert all(
        item["source_claim_unverified"] is True
        for item in report["accounting"]["observed_reason_examples"]
    )


@pytest.mark.parametrize("reason", [7, " \t ", "SENTINEL" * 19, "e\u0301"])
def test_invalid_observed_reason_fails_without_echoing_input(
    tmp_path: Path, capsys: Any, reason: object
) -> None:
    value = input_doc()
    value["slot_records"][0]["source_reason"] = reason
    input_path = tmp_path / "input.json"
    policy_path = tmp_path / "policy.json"
    write(input_path, value)
    write(policy_path, policy_doc())
    status = main(["--input", str(input_path), "--policy", str(policy_path), "--json"])
    streams = capsys.readouterr()
    assert status == ERROR_EXIT and streams.out == ""
    error = json.loads(streams.err)
    assert error["schema"] == "evidence_error.v2" and error["code"] == "INVALID_INPUT"
    assert "SENTINEL" not in streams.err


def test_multiline_reason_is_accepted_and_escaped_on_stdout(tmp_path: Path, capsys: Any) -> None:
    value = input_doc()
    value["slot_records"][0]["source_reason"] = "source\ncontrol"
    input_path = tmp_path / "input.json"
    policy_path = tmp_path / "policy.json"
    write(input_path, value)
    write(policy_path, policy_doc())
    status = main(["--input", str(input_path), "--policy", str(policy_path), "--json"])
    streams = capsys.readouterr()
    assert status == 0 and streams.err == ""
    assert streams.out.count("\n") == 1
    assert "source\\ncontrol" in streams.out
    assert json.loads(streams.out)["accounting"]["observed_reason_examples"][0]["outcome"] == 0


def test_observed_and_missing_fields_are_exclusive(tmp_path: Path, capsys: Any) -> None:
    value = input_doc()
    value["slot_records"][0]["missing_reason"] = "infra"
    status, error, other = invoke(tmp_path, capsys, value=value)
    assert status == ERROR_EXIT and other == ""
    assert error["code"] == "INVALID_INPUT"


def test_abstained_slot_is_accepted_and_reported_apart_from_verifier(
    tmp_path: Path, capsys: Any
) -> None:
    value = input_doc()
    value["slot_records"][1] = {
        "case_id": "a",
        "arm": "candidate",
        "repeat": 0,
        "missing_reason": "abstained",
        "source_reason": "SOURCE_ABSTAINED",
    }
    status, report, other = invoke(tmp_path, capsys, value=value)
    assert status == 0 and other == ""
    assert report["status"] == "not_measured"
    assert report["reason"] == "PRIMARY_COHORT_INCOMPLETE"
    reasons = report["accounting"]["primary_repeat_zero"]["missing_by_reason"]
    assert reasons["abstained"] == 1 and reasons["verifier"] == 0
    assert report["accounting"]["missing_examples"][0]["missing_reason"] == "abstained"
    validator = cast(
        "Validator",
        Draft202012Validator(
            json.loads((ROOT / "contracts/paired_binary_evidence.v1.schema.json").read_text())
        ),
    )
    validator.validate(report)
    historical = json.loads(json.dumps(report))
    historical["accounting"]["missing_examples"][0]["missing_reason"] = "verifier"
    for bucket in ("primary_repeat_zero", "additional_repeats", "unscoped_repeat_zero"):
        del historical["accounting"][bucket]["missing_by_reason"]["abstained"]
    validator.validate(historical)  # Reports from 0.0.2 and earlier remain accepted.

    value["slot_records"][1]["missing_reason"] = "verifier_abstained"
    status, error, other = invoke(tmp_path, capsys, value=value)
    assert status == ERROR_EXIT and other == ""
    assert error["code"] == "INVALID_INPUT"


def test_incomplete_cohort_is_valid_not_measured_with_null_estimates(
    tmp_path: Path, capsys: Any
) -> None:
    value = input_doc()
    value["slot_records"].pop()
    status, report, other = invoke(tmp_path, capsys, value=value)
    assert status == 0 and other == ""
    assert report["status"] == "not_measured"
    assert report["reason"] == "PRIMARY_COHORT_INCOMPLETE"
    assert report["estimate"]["effect"] is None
    assert report["accounting"]["primary_repeat_zero"]["unreported_planned"] == 1


def test_unknown_slot_emits_typed_error_without_stdout(tmp_path: Path, capsys: Any) -> None:
    value = input_doc()
    value["slot_records"].append({"case_id": "a", "arm": "candidate", "repeat": 1, "outcome": 1})
    status, error, other = invoke(tmp_path, capsys, value=value)
    assert status == ERROR_EXIT and other == ""
    assert error["schema"] == "evidence_error.v2"
    assert error["code"] == "INVALID_INPUT" and error["reason"] == "UNPLANNED_SLOT"
    assert error["exit_code"] == ERROR_EXIT


def test_work_limit_is_configuration_error_not_negative_evidence(
    tmp_path: Path, capsys: Any
) -> None:
    policy = policy_doc()
    policy["max_work"] = 1
    status, error, other = invoke(tmp_path, capsys, policy=policy)
    assert status == ERROR_EXIT and other == ""
    assert error["code"] == "COMPUTATION_LIMIT_EXCEEDED"
    assert error["next_action"] == "REDUCE_COMPUTATION"


def test_work_budget_boundary_and_insufficient_cohort_cli(tmp_path: Path, capsys: Any) -> None:
    policy = policy_doc()
    reserved = 2 * (4 + policy["bootstrap_iterations"])
    policy["max_work"] = reserved
    status, report, other = invoke(tmp_path, capsys, policy=policy)
    assert status == 0 and other == ""
    assert report["status"] == "measured"
    assert report["estimate"]["reserved_work"] == reserved

    policy["max_work"] = reserved - 1
    status, error, other = invoke(tmp_path, capsys, policy=policy)
    assert status == ERROR_EXIT and other == ""
    assert error["code"] == "COMPUTATION_LIMIT_EXCEEDED"
    assert error["next_action"] == "REDUCE_COMPUTATION"

    one_case = input_doc()
    one_case["primary_case_ids"] = ["a"]
    one_case["planned_slots"] = [
        slot for slot in one_case["planned_slots"] if slot["case_id"] == "a"
    ]
    one_case["slot_records"] = [slot for slot in one_case["slot_records"] if slot["case_id"] == "a"]
    policy["max_work"] = 1
    status, report, other = invoke(tmp_path, capsys, value=one_case, policy=policy)
    assert status == 0 and other == ""
    assert report["status"] == "not_measured"
    assert report["reason"] == "INSUFFICIENT_PRIMARY_CASES"
    assert report["estimate"]["reserved_work"] is None


def test_missing_argument_is_bounded_usage_error(capsys: Any) -> None:
    assert main(["--json"]) == ERROR_EXIT
    streams = capsys.readouterr()
    assert streams.out == ""
    error = json.loads(streams.err)
    assert error["code"] == "USAGE_ERROR"
    assert error["reason"] == "INVALID_ARGUMENTS_SEE_HELP"


def test_blank_identity_is_rejected_by_contract(tmp_path: Path, capsys: Any) -> None:
    value = input_doc()
    value["metadata"]["evaluator_id"] = " \t "
    status, error, other = invoke(tmp_path, capsys, value=value)
    assert status == ERROR_EXIT and other == ""
    assert error["code"] == "INVALID_INPUT"
    assert error["reason"] == "SCHEMA_VALIDATION_FAILED"


def test_root_help_describes_bounded_nonapproval_command(capsys: Any) -> None:
    with pytest.raises(SystemExit) as exc:
        root_main(["pair-binary", "--help"])
    assert exc.value.code == 0
    stdout = " ".join(capsys.readouterr().out.split())
    assert "declared primary repeat-zero pairs" in stdout
    assert "not approval" in stdout


def test_paired_evidence_is_not_a_native_accept_read(tmp_path: Path, capsys: Any) -> None:
    status, report, other = invoke(tmp_path, capsys)
    assert status == 0 and other == ""
    report_path = tmp_path / "paired.json"
    write(report_path, report)
    fixtures = ROOT / "fixtures/examples/event-acceptance"
    exit_code = accept_main(
        [
            "--candidate",
            str(fixtures / "candidate.json"),
            "--claims",
            str(fixtures / "claims.json"),
            "--read",
            str(report_path),
            "--json",
        ]
    )
    streams = capsys.readouterr()
    assert exit_code == ERROR_EXIT and streams.out == ""
    error = json.loads(streams.err)
    assert error["code"] == "INVALID_READ"
