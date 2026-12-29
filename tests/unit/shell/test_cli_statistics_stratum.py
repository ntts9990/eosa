from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, cast

import pytest
from test_cli_statistics_design import (
    declaration_document,
    paired_document,
    report_from_ledger,
)

from eosa.cli.main import main
from eosa.instrument.evidence.statistics_selection import parse_declaration
from eosa.instrument.evidence.statistics_synthesis import (
    StatisticsLedgerError,
    SuppliedResult,
    build_ledger,
)

EXACT_PREMISE = (
    "exact_endpoints_require_independent_units_and_target_their_mean_event_probability"
)


def _write(path: Path, document: object) -> str:
    path.write_text(json.dumps(document))
    return str(path)


def _artifacts(root: Path, *, unavailable: bool = False) -> tuple[str, str]:
    document = paired_document()
    cases = cast(list[dict[str, Any]], document["cases"])
    cases[2]["candidate"] = {"status": "observed", "value": 1, "run": None}
    if unavailable:
        cases[0]["candidate"] = {"status": "missing", "reason": "abstained", "run": None}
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
    assert result["case_rate"]["upper_without_blanks"] is None
    assert result["case_rate"]["independent_case_reference_upper"] == pytest.approx(1 - .05**.5)
    assert result["cluster_prevalence"]["upper_without_blanks"] == pytest.approx(1 - .05**.5)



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
    assert EXACT_PREMISE in judge["limitations"] and EXACT_PREMISE in rare["limitations"]
    assert "Upper limit of the any-violation cluster prevalence:" in summary

    _, text = report_from_ledger(ledger_file, capsys)
    for expected in (
        "known_good specificity, baseline: 0 correct, 2 incorrect, 0 unavailable of 2 planned "
        "cases. Estimate: 0.000000%.",
        "known_good specificity, candidate: 2 correct, 0 incorrect, 0 unavailable of 2 planned "
        "cases. Estimate: 100.000000%.",
        "known_bad sensitivity, candidate: 0 correct, 1 incorrect, 0 unavailable of 1 planned "
        "cases. Estimate: 0.000000%.",
        "known_bad cases where both arms were wrong: 1.",
        EXACT_PREMISE,
        "known_labels_operator_declared",
        "label_representativeness_not_verified",
    ):
        assert expected in text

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
    argv = ["--input", input_file, "--groups", groups, "--policy", policy, "--view", "summary"]
    assert main(["statistics-rare", *argv]) == 0
    human = capsys.readouterr().out
    assert "Upper limit of the any-violation cluster prevalence:" in human
    assert "needs independent clusters" in human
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


def _judge_result(
    root: Path, capsys: pytest.CaptureFixture[str], *, unavailable: bool = False
) -> dict[str, Any]:
    input_file, groups = _artifacts(root, unavailable=unavailable)
    policy = _write(root / "judge-policy.json", {
        "schema": "judge_validity_policy.v1", "known_good_expected": 1, "known_bad_expected": 0,
        "confidence": 0.95, "dependence": "clustered", "independent_clusters": True,
    })
    return _run("statistics-judge", input_file, groups, policy, capsys)


def _judge_declaration(complete: int, unavailable: int) -> dict[str, Any]:
    source = declaration_document()
    source["goals"] = ["judge_validity"]
    source["counts"].update(complete_cases=complete, unavailable_slots=unavailable)
    return source


@pytest.mark.parametrize("missing_in_result", [True, False])
def test_known_label_missingness_binds_to_the_declaration(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], missing_in_result: bool
) -> None:
    result = _judge_result(tmp_path, capsys, unavailable=missing_in_result)
    result_file = _write(tmp_path / "judge.json", result)
    matching = _judge_declaration(*((2, 1) if missing_in_result else (3, 0)))
    conflicting = _judge_declaration(*((1, 2) if missing_in_result else (2, 1)))
    declaration = _write(tmp_path / "declaration.json", matching)
    command = [
        "statistics-ledger", "--declaration", declaration, "--result", result_file, "--json",
    ]
    assert main(command) == 0
    ledger = json.loads(capsys.readouterr().out)
    _write(Path(declaration), conflicting)
    refused = 2
    assert main(command) == refused
    assert json.loads(capsys.readouterr().err)["reason"] == "DECLARATION_COUNTS_MISMATCH"

    ledger["declaration"]["document"] = conflicting
    ledger_file = _write(tmp_path / "ledger.json", ledger)
    assert main(["statistics-ledger", "--ledger", ledger_file, "--json"]) == refused
    assert json.loads(capsys.readouterr().err)["reason"] == "DECLARATION_COUNTS_MISMATCH"


@pytest.mark.parametrize(
    "complete, unavailable, accepted",
    [(4, 0, True), (3, 1, True), (2, 2, True), (2, 3, True), (2, 4, False)],
)
def test_known_label_missingness_allows_only_slots_outside_both_strata(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    complete: int,
    unavailable: int,
    accepted: bool,
) -> None:
    """One known-label slot is missing. One case with two slots is in another stratum.

    The first declaration states no missing slot, as one that is written before the run.
    """
    result = _judge_result(tmp_path, capsys, unavailable=True)
    other = {"stratum": "unlabelled", "planned_cases": 1}
    result["case_groups"]["strata"].append(other | {"label_source": "operator_declared"})
    source = _judge_declaration(complete, unavailable)
    source["counts"]["planned_cases"] = 4
    source["counts"]["strata"].append(other)
    supplied = SuppliedResult(result["schema"], result, "sha256:" + "1" * 64)
    arguments = (source, parse_declaration(source), "sha256:" + "2" * 64, [supplied])
    if accepted:
        assert build_ledger(*arguments)["entries"]
    else:
        with pytest.raises(StatisticsLedgerError, match="DECLARATION_COUNTS_MISMATCH"):
            build_ledger(*arguments)


type Slot = tuple[str, str]


def _four_case_results(
    root: Path, capsys: pytest.CaptureFixture[str], missing: set[Slot], stratum: str | None
) -> list[SuppliedResult]:
    """Measure two known strata with the judge, and one candidate rate for `stratum`."""
    document = paired_document()
    cases = cast(list[dict[str, Any]], document["cases"])
    cases.append(cases[0] | {"case_id": "case-4"})
    for case_id, arm in missing:
        cases[int(case_id[-1]) - 1][arm] = {"status": "missing", "reason": "infra", "run": None}
    path = root / "input.json"
    input_file = _write(path, document)
    groups = _write(root / "groups.json", {
        "schema": "statistics_case_groups.v1",
        "input_identity": "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest(),
        "cluster_unit": "document",
        "clusters": [
            {"group_id": "first", "case_ids": ["case-1", "case-3"]},
            {"group_id": "second", "case_ids": ["case-2", "case-4"]},
        ],
        "strata": [
            {"stratum": "known_good", "label_source": "reference_label",
             "case_ids": ["case-1", "case-2"]},
            {"stratum": "known_bad", "label_source": "injected_mutation", "case_ids": ["case-3"]},
            {"stratum": "unlabelled", "label_source": "operator_declared", "case_ids": ["case-4"]},
        ],
    })
    shared = {"confidence": 0.95, "dependence": "clustered", "independent_clusters": True}
    judge = _write(root / "judge-policy.json", {
        "schema": "judge_validity_policy.v1", "known_good_expected": 1, "known_bad_expected": 0,
        **shared,
    })
    rate = _write(root / "rate-policy.json", {
        "schema": "rare_violation_policy.v2", "arm": "candidate", "violation_value": 0,
        "stratum": stratum, **shared,
    })
    results = [
        _run("statistics-judge", input_file, groups, judge, capsys),
        _run("statistics-rare", input_file, groups, rate, capsys),
    ]
    return [SuppliedResult(row["schema"], row, "sha256:" + "1" * 64) for row in results]


def _four_case_ledger(results: list[SuppliedResult], complete: int, unavailable: int) -> None:
    source = _judge_declaration(complete, unavailable)
    source["goals"] = ["judge_validity", "violation_rate"]
    source["counts"]["planned_cases"] = 4
    source["counts"]["strata"].append({"stratum": "unlabelled", "planned_cases": 1})
    build_ledger(source, parse_declaration(source), "sha256:" + "2" * 64, results)


KNOWN_SLOT = ("case-1", "candidate")
OTHER_KNOWN_SLOT = ("case-3", "candidate")
OUTSIDE_SLOT = ("case-4", "candidate")


@pytest.mark.parametrize(
    "missing, stratum, accepted, refused",
    [
        # Judge covers known strata and v6 rate covers both arms of unlabelled, fixing all 4 cases.
        ({KNOWN_SLOT, OUTSIDE_SLOT}, "unlabelled", [(2, 2)], [(2, 3), (3, 1), (3, 2)]),
        # A whole-cohort v6 rate records both arms and complete_cases, so unavailable=3 is refused.
        ({KNOWN_SLOT}, None, [(3, 1), (4, 0)], [(2, 3)]),
        ({KNOWN_SLOT, OUTSIDE_SLOT}, None, [(2, 2)], [(2, 3), (3, 1), (3, 2)]),
        # Both results measure the same slot of the same stratum.
        ({KNOWN_SLOT}, "known_good", [(3, 1), (2, 2), (4, 0)], [(2, 4)]),
        # One missing slot in each known stratum leaves at most two complete cases.
        ({KNOWN_SLOT, OTHER_KNOWN_SLOT}, "known_good", [(2, 2), (1, 3)], [(3, 2)]),
        # Different arms are missing in different clusters, so two cases are incomplete.
        ({KNOWN_SLOT, ("case-2", "baseline")}, "known_good", [(2, 2)], [(3, 2)]),
        # Both arms of one case are missing.
        ({KNOWN_SLOT, ("case-1", "baseline")}, "known_good", [(3, 2), (2, 3)], [(2, 2)]),
    ],
)
def test_results_together_bound_the_declared_missing_cases(  # noqa: PLR0913
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    missing: set[Slot],
    stratum: str | None,
    accepted: list[tuple[int, int]],
    refused: list[tuple[int, int]],
) -> None:
    results = _four_case_results(tmp_path, capsys, missing, stratum)
    for complete, unavailable in accepted:
        _four_case_ledger(results, complete, unavailable)
    for complete, unavailable in refused:
        with pytest.raises(StatisticsLedgerError, match="DECLARATION_COUNTS_MISMATCH"):
            _four_case_ledger(results, complete, unavailable)


def test_rate_result_alone_bounds_the_declared_missing_cases(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Two missing slots of one arm belong to two cases."""
    _, rate = _four_case_results(tmp_path, capsys, {KNOWN_SLOT, OUTSIDE_SLOT}, None)
    _four_case_ledger([rate], 2, 2)
    with pytest.raises(StatisticsLedgerError, match="DECLARATION_COUNTS_MISMATCH"):
        _four_case_ledger([rate], 3, 2)
