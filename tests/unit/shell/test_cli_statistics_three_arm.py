from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from eosa_core.canonical import canonical_bytes

from eosa.cli.statistics_three_arm import main

EXPECTED_BINDING_EXIT = 2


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
    declaration_raw = (json.dumps(declaration, separators=(",", ":")) + "\n").encode()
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
