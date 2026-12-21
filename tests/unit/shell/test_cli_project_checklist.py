from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, cast

import pytest

from eosa.cli.main import main

FIXTURE = Path(__file__).parents[3] / "fixtures/examples/statistics/checklist-table.json"
ERROR_EXIT = 2


def _call(
    capsys: pytest.CaptureFixture[str],
    *args: str | Path,
    output: Path | None = None,
) -> dict[str, Any]:
    assert main([*map(str, args), "--json"]) == 0
    text = capsys.readouterr().out
    if output is not None:
        output.write_text(text)
    return cast(dict[str, Any], json.loads(text))


def _declaration() -> dict[str, object]:
    return {
        "schema": "statistics_selection_input.v2",
        "goals": ["compare_versions", "judge_validity"],
        "measurement": {"kind": "binary", "levels": None},
        "structure": {
            "arms": 2,
            "pairing": "paired_by_case",
            "unit_of_analysis": "case",
            "planned_inventory": True,
            "dependence": "clustered",
            "cluster_unit": "document",
            "strata_declared": True,
        },
        "counts": {
            "planned_cases": 6,
            "complete_cases": 4,
            "unavailable_slots": 4,
            "judges": 1,
            "dimensions": 1,
            "agent_configs": 2,
            "repeats": 1,
            "clusters": 1,
            "strata": [
                {"stratum": "known_bad", "planned_cases": 2},
                {"stratum": "known_good", "planned_cases": 4},
            ],
        },
    }


def test_projection_artifacts_work_with_installed_contract_consumers(
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    envelope = _call(capsys, "project-checklist", "--input", FIXTURE)
    evidence_path = tmp_path / "evidence.json"
    evidence = _call(
        capsys,
        "project-checklist",
        "--input",
        FIXTURE,
        "--view",
        "evidence",
        "--unit-id",
        "candidate-0",
        output=evidence_path,
    )
    inspection = _call(capsys, "inspect-result", evidence_path)
    assert evidence == envelope["evidence"][1]["evidence_result"]
    assert inspection["schema"] == "common_result_inspection.v3"
    inventory_path = tmp_path / "inventory.json"
    inventory = _call(
        capsys,
        "project-checklist",
        "--input",
        FIXTURE,
        "--view",
        "inventory",
        output=inventory_path,
    )
    audit = _call(capsys, "audit-run", "--input", inventory_path)
    assert inventory == envelope["binary_run_inventory"]
    assert audit["schema"] == "binary_run_audit.v1"


def _paired_artifacts(
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> tuple[Path, Path]:
    paired = tmp_path / "paired.json"
    groups = tmp_path / "groups.json"
    _call(capsys, "project-checklist", "--input", FIXTURE, "--view", "paired", output=paired)
    result = _call(
        capsys, "project-checklist", "--input", FIXTURE, "--view", "groups", output=groups
    )
    assert result["input_identity"] == "sha256:" + hashlib.sha256(paired.read_bytes()).hexdigest()
    return paired, groups


def _judge(
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    paired: Path,
    groups: Path,
) -> tuple[dict[str, Any], Path]:
    policy = tmp_path / "judge-policy.json"
    policy.write_text(
        json.dumps(
            {
                "schema": "judge_validity_policy.v1",
                "known_good_expected": 1,
                "known_bad_expected": 0,
                "confidence": 0.95,
                "dependence": "clustered",
                "independent_clusters": False,
            }
        )
    )
    output = tmp_path / "judge.json"
    result = _call(
        capsys,
        "statistics-judge",
        "--input",
        paired,
        "--groups",
        groups,
        "--policy",
        policy,
        output=output,
    )
    return result, output


def _ledger(
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    judge: Path,
    paired: Path,
) -> tuple[dict[str, Any], Path, Path]:
    decl = tmp_path / "declaration.json"
    decl.write_text(json.dumps(_declaration()))
    bounds = tmp_path / "bounds.json"
    _call(capsys, "statistics-bounds", "--input", paired, output=bounds)
    output = tmp_path / "ledger.json"
    ledger = _call(
        capsys,
        "statistics-ledger",
        "--declaration",
        decl,
        "--checklist",
        FIXTURE,
        "--result",
        judge,
        "--result",
        bounds,
        output=output,
    )
    return ledger, decl, output


def test_checklist_ledger_binds_group_bytes_and_both_wrong_results(
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    paired, groups = _paired_artifacts(capsys, tmp_path)
    result, judge = _judge(capsys, tmp_path, paired, groups)
    strata = {row["stratum"]: row for row in result["strata"]}
    assert strata["known_good"]["both_wrong"] == 1
    assert strata["known_bad"]["both_wrong"] == 1
    assert strata["known_good"]["arms"]["candidate"]["counts"]["unavailable"] == 2  # noqa: PLR2004
    assert strata["known_good"]["arms"]["candidate"]["exact_case_interval"] is None
    ledger, decl, ledger_path = _ledger(capsys, tmp_path, judge, paired)
    assert ledger["schema"] == "statistics_ledger.v5"
    assert ledger["checklist_binding"]["groups_file_sha256"] == (
        "sha256:" + hashlib.sha256(groups.read_bytes()).hexdigest()
    )
    synthesized = _call(
        capsys, "statistics-ledger", "--ledger", ledger_path, "--checklist", FIXTURE
    )
    assert synthesized["conclusion"] == "needs_human_review"
    assert main(["statistics-ledger", "--ledger", str(ledger_path), "--json"]) == ERROR_EXIT
    assert json.loads(capsys.readouterr().err)["reason"] == "CHECKLIST_REQUIRED_FOR_LEDGER_REPLAY"
    altered = tmp_path / "checklist-reformatted.json"
    altered.write_bytes(FIXTURE.read_bytes() + b"\n")
    assert (
        main(
            [
                "statistics-ledger",
                "--ledger",
                str(ledger_path),
                "--checklist",
                str(altered),
                "--json",
            ]
        )
        == ERROR_EXIT
    )
    assert json.loads(capsys.readouterr().err)["reason"] == "CHECKLIST_LEDGER_IDENTITY_MISMATCH"
    groups.write_bytes(groups.read_bytes() + b"\n")
    _, judge = _judge(capsys, tmp_path, paired, groups)
    assert (
        main(
            [
                "statistics-ledger",
                "--declaration",
                str(decl),
                "--checklist",
                str(FIXTURE),
                "--result",
                str(judge),
                "--json",
            ]
        )
        == ERROR_EXIT
    )
    assert json.loads(capsys.readouterr().err)["reason"] == "CHECKLIST_GROUPS_IDENTITY_MISMATCH"
