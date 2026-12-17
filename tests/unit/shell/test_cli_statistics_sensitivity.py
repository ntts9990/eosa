"""Missingness bounds and explicit-polarity rare-violation CLI behavior."""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any, cast

import pytest
from _repo_paths import repo_root

from eosa.cli.main import main

FIXTURES = repo_root(Path(__file__).resolve()) / "fixtures/conformance/statistics-common-v1"
ERROR_EXIT = 2
R_ZERO_OF_TWENTY = 0.13910834066826516
PLANNED_MISSING_CASES = 12
UNICODE_CASES = 2


def _report(capsys: pytest.CaptureFixture[str]) -> dict[str, Any]:
    streams = capsys.readouterr()
    assert streams.err == ""
    return cast(dict[str, Any], json.loads(streams.out))


def _missing_input(tmp_path: Path) -> Path:
    fixture = json.loads((FIXTURES / "common-missing-v1.json").read_text())
    path = tmp_path / "input.json"
    path.write_text(json.dumps(fixture["input"]))
    return path


def _rare_policy(tmp_path: Path, **changes: object) -> Path:
    policy: dict[str, object] = {
        "schema": "rare_violation_policy.v1",
        "arm": "candidate",
        "violation_value": 0,
        "confidence": 0.95,
        "independent_units": True,
    }
    policy.update(changes)
    path = tmp_path / "rare-policy.json"
    path.write_text(json.dumps(policy))
    return path


def test_missingness_bound_retains_eleven_observed_pairs(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    input_path = _missing_input(tmp_path)
    assert main(["statistics-bounds", "--input", str(input_path), "--json"]) == 0
    report = _report(capsys)
    assert report["state"] == "bounded"
    assert report["counts"] == {
        "planned_cases": 12,
        "complete_cases": 11,
        "incomplete_cases": 1,
        "unavailable_slots": 2,
        "additional_repeat_slots_excluded": 0,
    }
    assert report["bounds"] == {
        "lower_numerator": 10,
        "upper_numerator": 12,
        "denominator": 12,
        "lower": 10 / 12,
        "upper": 1.0,
    }
    assert report["interpretation"] == "identification_bounds_not_confidence_interval"
    assert report["human_review"] == "required" and report["merge_authorized"] is False
    assert report["execution_authorized"] is False


def test_rare_upper_requires_planned_independent_opportunities_and_polarity(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = {
        "schema": "goppi_eosa.paired_binary_common_input.v1",
        "stage": "held_out",
        "split": "confirm",
        "primary_repeat_index": 0,
        "additional_repeat_slots_excluded": 0,
        "cases": [
            {
                "case_id": f"case-{index:02d}",
                "baseline": {"status": "observed", "value": 0},
                "candidate": {"status": "observed", "value": 1},
            }
            for index in range(20)
        ],
    }
    input_path = tmp_path / "input.json"
    input_path.write_text(json.dumps(source))
    policy_path = _rare_policy(tmp_path)
    assert (
        main(
            ["statistics-rare", "--input", str(input_path), "--policy", str(policy_path), "--json"]
        )
        == 0
    )
    report = _report(capsys)
    assert report["state"] == "measured" and report["reason"] is None
    assert report["counts"] == {
        "planned_opportunities": 20,
        "observed_opportunities": 20,
        "unavailable_opportunities": 0,
        "observed_violations": 0,
        "worst_case_violations": 0,
    }
    assert math.isclose(report["exact_upper_complete"], R_ZERO_OF_TWENTY, abs_tol=1e-10)
    assert report["upper_missing_as_violation"] == report["exact_upper_complete"]
    assert report["policy"]["violation_value"] == 0
    assert report["human_review"] == "required" and report["merge_authorized"] is False
    assert report["execution_authorized"] is False


def test_missing_opportunity_withholds_complete_bound_but_keeps_worst_case(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    input_path = _missing_input(tmp_path)
    policy_path = _rare_policy(tmp_path)
    assert (
        main(
            ["statistics-rare", "--input", str(input_path), "--policy", str(policy_path), "--json"]
        )
        == 0
    )
    report = _report(capsys)
    assert report["state"] == "not_measured"
    assert report["reason"] == "unavailable_opportunities"
    assert report["exact_upper_complete"] is None
    assert report["counts"]["planned_opportunities"] == PLANNED_MISSING_CASES
    assert report["counts"]["worst_case_violations"] == 1
    assert math.isclose(report["upper_missing_as_violation"], 0.3386806684340324, abs_tol=1e-10)


def test_unasserted_independence_and_missing_polarity_withhold_or_refuse(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    input_path = _missing_input(tmp_path)
    policy_path = _rare_policy(tmp_path, independent_units=False)
    assert (
        main(
            ["statistics-rare", "--input", str(input_path), "--policy", str(policy_path), "--json"]
        )
        == 0
    )
    report = _report(capsys)
    assert report["reason"] == "independent_units_unasserted"
    assert report["exact_upper_complete"] is None
    assert report["upper_missing_as_violation"] is None
    policy_path = _rare_policy(tmp_path, violation_value=None)
    assert (
        main(
            ["statistics-rare", "--input", str(input_path), "--policy", str(policy_path), "--json"]
        )
        == ERROR_EXIT
    )
    assert json.loads(capsys.readouterr().err)["code"] == "INVALID_INPUT"


def test_three_direct_commands_keep_nfc_and_nfd_case_ids_distinct(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fixture = json.loads((FIXTURES / "common-zeros-v1.json").read_text())
    common_input = cast(dict[str, Any], fixture["input"])
    common_input["cases"] = [
        {
            "case_id": "\u00e9",
            "baseline": {"status": "observed", "value": 0},
            "candidate": {"status": "observed", "value": 1},
        },
        {
            "case_id": "e\u0301",
            "baseline": {"status": "observed", "value": 1},
            "candidate": {"status": "observed", "value": 0},
        },
    ]
    input_path = tmp_path / "unicode-input.json"
    raw = json.dumps(common_input, ensure_ascii=False).encode("utf-8")
    assert b"\xc3\xa9" in raw and b"e\xcc\x81" in raw
    input_path.write_bytes(raw)
    identity = "sha256:" + hashlib.sha256(raw).hexdigest()
    common_policy = tmp_path / "common-policy.json"
    common_policy.write_text(json.dumps(fixture["policy"]))
    rare_policy = _rare_policy(tmp_path)

    assert (
        main(
            [
                "statistics-paired",
                "--input",
                str(input_path),
                "--policy",
                str(common_policy),
                "--json",
            ]
        )
        == 0
    )
    paired = _report(capsys)
    assert paired["source"]["identity"] == identity
    assert paired["result"]["counts"]["planned_cases"] == UNICODE_CASES
    assert paired["result"]["transitions"]["fail_pass"] == 1
    assert paired["result"]["transitions"]["pass_fail"] == 1

    assert main(["statistics-bounds", "--input", str(input_path), "--json"]) == 0
    bounds = _report(capsys)
    assert bounds["source"]["identity"] == identity
    assert (bounds["counts"]["planned_cases"], bounds["counts"]["complete_cases"]) == (2, 2)
    assert bounds["bounds"]["denominator"] == UNICODE_CASES

    assert (
        main(
            ["statistics-rare", "--input", str(input_path), "--policy", str(rare_policy), "--json"]
        )
        == 0
    )
    rare = _report(capsys)
    assert rare["source"]["identity"] == identity
    assert rare["counts"]["planned_opportunities"] == UNICODE_CASES
    assert rare["counts"]["observed_violations"] == 1
