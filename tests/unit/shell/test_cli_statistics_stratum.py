from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, cast

import pytest
from test_cli_statistics_design import declaration_document, paired_document

from eosa.cli.main import main


def _write(path: Path, document: object) -> str:
    path.write_text(json.dumps(document))
    return str(path)


def _artifacts(root: Path, *, unavailable: bool = False) -> tuple[str, str]:
    document = paired_document()
    cases = cast(list[dict[str, Any]], document["cases"])
    cases[2]["candidate"] = {"status": "observed", "value": 1}
    if unavailable:
        cases[0]["candidate"] = {"status": "missing", "reason": "abstained"}
    path = root / "input.json"
    input_file = _write(path, document)
    groups = _write(root / "groups.json", {
        "schema": "statistics_case_groups.v1",
        "input_identity": "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest(),
        "cluster_unit": "document",
        "clusters": [
            {"group_id": "first", "case_ids": ["case-1", "case-3"]},
            {"group_id": "second", "case_ids": ["case-2"]},
        ],
        "strata": [
            {"stratum": "known_good", "label_source": "reference_label",
             "case_ids": ["case-1", "case-2"]},
            {"stratum": "known_bad", "label_source": "injected_mutation", "case_ids": ["case-3"]},
        ],
    })
    return input_file, groups


def _run(
    command: str, input_file: str, groups: str, policy: str, capsys: pytest.CaptureFixture[str]
) -> dict[str, Any]:
    argv = [command, "--input", input_file, "--groups", groups, "--policy", policy, "--json"]
    assert main(argv) == 0
    return cast(dict[str, Any], json.loads(capsys.readouterr().out))


def test_common_wrong_answer_and_missing_condition_are_distinct(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    input_file, groups = _artifacts(tmp_path, unavailable=True)
    policy = _write(tmp_path / "policy.json", {
        "schema": "judge_validity_policy.v1", "known_good_expected": 1, "known_bad_expected": 0,
        "confidence": 0.95, "dependence": "clustered", "independent_clusters": True,
    })
    result = _run("statistics-judge", input_file, groups, policy, capsys)
    strata = {row["stratum"]: row for row in result["strata"]}
    assert result["state"] == "not_measured"
    assert strata["known_bad"]["both_wrong"] == 1
    assert strata["known_bad"]["arms"]["candidate"]["estimate"] == 0
    assert strata["known_good"]["arms"]["candidate"]["estimate"] is None
    assert strata["known_good"]["arms"]["candidate"]["counts"]["unavailable"] == 1
    assert strata["known_bad"]["arms"]["candidate"]["exact_case_interval"] is None


def test_rare_stratum_preserves_input_but_changes_denominator(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    input_file, groups = _artifacts(tmp_path)
    policy = _write(tmp_path / "policy.json", {
        "schema": "rare_violation_policy.v2", "arm": "candidate", "violation_value": 0,
        "confidence": 0.95, "dependence": "clustered", "independent_clusters": True,
        "stratum": "known_good",
    })
    result = _run("statistics-rare", input_file, groups, policy, capsys)
    digest = "sha256:" + hashlib.sha256(Path(input_file).read_bytes()).hexdigest()
    assert result["source"]["identity"] == digest
    planned_cases = 2
    assert result["counts"]["planned_opportunities"] == planned_cases
    assert result["case_rate"]["estimate"] == result["cluster_prevalence"]["estimate"] == 0
    assert result["case_rate"]["exact_upper"] is None
    assert result["case_rate"]["independent_case_reference_upper"] == pytest.approx(1 - .05**.5)
    assert result["cluster_prevalence"]["exact_upper"] == pytest.approx(1 - .05**.5)



def test_two_stratum_results_share_one_v2_ledger(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    input_file, groups = _artifacts(tmp_path)
    source = declaration_document()
    source["goals"] = ["judge_validity", "violation_rate"]
    declaration = _write(tmp_path / "declaration.json", source)
    assert main(["statistics-select", "--input", declaration, "--json"]) == 0
    selection = json.loads(capsys.readouterr().out)
    methods = [row["method"] for goal in selection["goals"] for row in goal["selected"]]
    assert methods == ["rare_violation_case_and_cluster_rates.v1", "known_label_confusion.v1"]

    shared = {"confidence": 0.95, "dependence": "clustered", "independent_clusters": True}
    judge_policy = _write(tmp_path / "judge-policy.json", {
        "schema": "judge_validity_policy.v1",
        "known_good_expected": 1,
        "known_bad_expected": 0,
        **shared,
    })
    rare_policy = _write(tmp_path / "rare-policy.json", {
        "schema": "rare_violation_policy.v2",
        "arm": "candidate",
        "violation_value": 0,
        "stratum": "known_good",
        **shared,
    })
    judge = _run("statistics-judge", input_file, groups, judge_policy, capsys)
    rare = _run("statistics-rare", input_file, groups, rare_policy, capsys)
    judge_file = _write(tmp_path / "judge-result.json", judge)
    rare_file = _write(tmp_path / "rare-result.json", rare)
    command = [
        "statistics-ledger", "--declaration", declaration, "--result", judge_file,
        "--result", rare_file, "--json",
    ]
    assert main(command) == 0
    ledger = json.loads(capsys.readouterr().out)
    ledger_file = _write(tmp_path / "ledger.json", ledger)
    assert main(["statistics-ledger", "--ledger", ledger_file, "--json"]) == 0
    synthesis = json.loads(capsys.readouterr().out)
    assert synthesis["conclusion"] == "needs_human_review"
    assert synthesis["methods"][0]["values"]["stratum"] == "known_good"
    assert synthesis["methods"][1]["values"]["strata"][1]["both_wrong"] == 1
    assert synthesis["execution_authorized"] is False
    assert main(["statistics-ledger", "--ledger", ledger_file, "--view", "summary"]) == 0
    summary = capsys.readouterr().out
    assert "both wrong 1" in summary
    assert "Clusters with a violation" in summary

    rare["case_groups"]["file_sha256"] = "sha256:" + "0" * 64
    _write(Path(rare_file), rare)
    refused = 2
    assert main(command) == refused
    assert json.loads(capsys.readouterr().err)["reason"] == "RESULT_GROUPS_IDENTITY_MISMATCH"


def test_missing_labels_and_case_independence_conflict_are_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    input_file, groups = _artifacts(tmp_path)
    path = Path(groups)
    grouped_document = json.loads(path.read_text())
    without_labels = dict(grouped_document)
    del without_labels["strata"]
    missing_groups = _write(tmp_path / "missing.json", without_labels)
    policy = _write(tmp_path / "policy.json", {
        "schema": "judge_validity_policy.v1", "known_good_expected": 1, "known_bad_expected": 0,
        "confidence": 0.95, "dependence": "independent", "independent_clusters": False,
    })
    refused = 2
    command = ["statistics-judge", "--input", input_file, "--policy", policy, "--json"]
    assert main([*command, "--groups", missing_groups]) == refused
    assert json.loads(capsys.readouterr().err)["reason"] == "KNOWN_LABEL_STRATA_REQUIRED"

    grouped_document["clusters"] = [
        {"group_id": "first", "case_ids": ["case-1", "case-2"]},
        {"group_id": "second", "case_ids": ["case-3"]},
    ]
    _write(path, grouped_document)
    assert main([*command, "--groups", groups]) == refused
    result = json.loads(capsys.readouterr().err)
    assert result["reason"] == "CASE_INDEPENDENCE_CONFLICTS_WITH_GROUPING"



def test_case_rate_and_cluster_prevalence_are_separate_targets(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    input_file, groups = _artifacts(tmp_path)
    path = Path(input_file)
    document = json.loads(path.read_text())
    document["cases"][0]["candidate"]["value"] = 0
    _write(path, document)
    group_path = Path(groups)
    sidecar = json.loads(group_path.read_text())
    sidecar["input_identity"] = "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()
    _write(group_path, sidecar)
    policy = _write(tmp_path / "policy.json", {
        "schema": "rare_violation_policy.v2",
        "arm": "candidate",
        "violation_value": 0,
        "confidence": 0.95,
        "dependence": "clustered",
        "independent_clusters": True,
        "stratum": None,
    })
    result = _run("statistics-rare", input_file, groups, policy, capsys)
    assert result["case_rate"]["estimate"] == pytest.approx(1 / 3)
    assert result["cluster_prevalence"]["estimate"] == pytest.approx(1 / 2)

    args = ["--input", input_file, "--groups", groups, "--json"]
    assert main([
        "statistics-paired", *args, "--make-policy", "--seed-hex", "0" * 64,
        "--replicates", "64", "--independent-clusters", "--fixed-sample",
        "--pre-outcome-uniform-sampling",
    ]) == 0
    cluster_policy = tmp_path / "cluster-policy.json"
    cluster_policy.write_text(capsys.readouterr().out)
    assert main([
        "statistics-rare", *args, "--policy", policy, "--cluster-policy", str(cluster_policy),
    ]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["case_rate"]["cluster_bootstrap_upper"] == pytest.approx(1 / 2)


def test_select_does_not_infer_known_labels_from_a_strata_flag(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    document = declaration_document()
    document["goals"] = ["judge_validity"]
    del document["counts"]["strata"]
    source = _write(tmp_path / "declaration.json", document)
    assert main(["statistics-select", "--input", source, "--json"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["state"] == "no_method_selected"
    assert result["goals"][0]["refused"][0]["codes"] == ["NO_DECLARED_STRATA"]
    assert "DECLARE_KNOWN_LABEL_STRATA" in result["next_actions"]
