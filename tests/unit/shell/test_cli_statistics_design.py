from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from eosa.cli.statistics_select import main
from eosa.instrument.evidence.statistics_selection import SelectionInputError, parse_declaration


def declaration_document() -> dict[str, Any]:
    return {
        "schema": "statistics_selection_input.v2",
        "goals": ["compare_versions", "violation_rate"],
        "measurement": {"kind": "binary", "levels": None},
        "structure": {
            "arms": 2, "pairing": "paired_by_case", "unit_of_analysis": "case",
            "dependence": "clustered", "cluster_unit": "document",
            "strata_declared": True, "planned_inventory": True,
        },
        "counts": {
            "planned_cases": 3, "complete_cases": 3, "unavailable_slots": 0, "clusters": 2,
            "repeats": 1, "judges": 1, "dimensions": 1, "agent_configs": 2,
            "strata": [{"stratum": "known_good", "planned_cases": 2},
                       {"stratum": "known_bad", "planned_cases": 1}],
        },
    }


def report_from_ledger(
    ledger_file: str | Path,
    capsys: pytest.CaptureFixture[str],
    *options: str,
    render_options: tuple[str, ...] = (),
) -> tuple[dict[str, Any], str]:
    """Synthesize one ledger, then return that synthesis and its Markdown report."""
    from eosa.cli.main import main as cli

    ledger = Path(ledger_file)
    selection = ledger.with_name("report-selection.json")
    selection.write_text(json.dumps(json.loads(ledger.read_text())["selection"]))
    command = ["statistics-ledger", "--ledger", str(ledger), *options, "--report-ready", "--json"]
    assert cli(command) == 0
    synthesis_text = capsys.readouterr().out
    synthesis = ledger.with_name("report-synthesis.json")
    synthesis.write_text(synthesis_text)
    assert cli([
        "render-report", "--selection", str(selection), "--synthesis", str(synthesis),
        "--ledger", str(ledger), "--format", "md", *render_options,
    ]) == 0
    return json.loads(synthesis_text), capsys.readouterr().out


def test_shape_only_cluster_route_and_unverified_timing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = tmp_path / "declaration.json"
    source.write_text(json.dumps(declaration_document()))
    assert main(["--input", str(source), "--json"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["schema"] == "statistics_selection.v2"
    assert result["decision_table"]["id"] == "eosa.statistics_decision_table.v2"
    assert result["result_values_read"] is False
    assert "registration_time_not_verified" in result["limitations"]
    goals = {entry["goal"]: entry for entry in result["goals"]}
    comparison = goals["compare_versions"]
    assert [rule["rule"] for rule in comparison["selected"]] == [
        "compare_versions.missingness_bounds.v1", "compare_versions.paired_cluster.v1",
    ]
    assert comparison["refused"][0]["codes"] == ["NOT_INDEPENDENT_UNITS"]


def test_clustered_declaration_requires_a_cluster_unit() -> None:
    document = declaration_document()
    document["structure"]["cluster_unit"] = None
    with pytest.raises(SelectionInputError, match="CLUSTER_DESIGN_INCONSISTENT"):
        parse_declaration(document)


def test_stratum_counts_describe_complete_planned_partition() -> None:
    document = declaration_document()
    document["counts"]["strata"][0]["planned_cases"] = 1
    with pytest.raises(SelectionInputError, match="STRATUM_COUNTS_INCONSISTENT"):
        parse_declaration(document)



def test_grouped_cli_policy_result_and_ledger_share_identity(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from eosa.cli.main import main as cli

    input_file = tmp_path / "paired.json"
    groups_file = tmp_path / "groups.json"
    declaration_file = tmp_path / "declaration.json"
    policy_file = tmp_path / "policy.json"
    result_file = tmp_path / "result.json"
    ledger_file = tmp_path / "ledger.json"

    base = paired_document()
    raw = json.dumps(base).encode()
    input_file.write_bytes(raw)
    groups_file.write_text(json.dumps({
        "schema": "statistics_case_groups.v1",
        "input_identity": "sha256:" + hashlib.sha256(raw).hexdigest(),
        "cluster_unit": "document",
        "clusters": [
            {"group_id": "cluster-b", "case_ids": ["case-3"]},
            {"group_id": "cluster-a", "case_ids": ["case-1", "case-2"]},
        ],
        "strata": [
            {"stratum": "known_good", "label_source": "reference_label",
             "case_ids": ["case-1", "case-2"]},
            {"stratum": "known_bad", "label_source": "injected_mutation", "case_ids": ["case-3"]},
        ],
    }))
    declaration_file.write_text(json.dumps(declaration_document()))
    expected_clusters = 2
    common = [
        "statistics-paired", "--input", str(input_file), "--groups", str(groups_file), "--json",
    ]
    assert cli([
        *common, "--make-policy", "--seed-from-declaration", str(declaration_file),
        "--independent-clusters", "--cluster-sign-flip-invariance",
        "--fixed-sample", "--pre-outcome-uniform-sampling", "--replicates", "64",
    ]) == 0
    policy_text = capsys.readouterr().out
    policy = json.loads(policy_text)
    assert policy["schema"] == "paired_binary_cluster_policy.v1"
    assert all(len(row) == expected_clusters for row in policy["bootstrap_indices"])
    policy_file.write_text(policy_text)

    assert cli([*common, "--policy", str(policy_file)]) == 0
    result_text = capsys.readouterr().out
    result = json.loads(result_text)
    assert result["schema"] == "paired_binary_cluster_report.v3"
    assert result["result"]["effect"] == pytest.approx(1 / 3)
    assert result["result"]["test"]["total"] == 2**expected_clusters
    result_file.write_text(result_text)

    assert cli([
        "statistics-ledger", "--declaration", str(declaration_file), "--result", str(result_file),
        "--json",
    ]) == 0
    ledger_text = capsys.readouterr().out
    ledger = json.loads(ledger_text)
    assert ledger["schema"] == "statistics_ledger.v9"
    assert ledger["input_identity"] == result["source"]["identity"]
    ledger_file.write_text(ledger_text)

    assert cli(["statistics-ledger", "--ledger", str(ledger_file), "--json"]) == 0
    synthesis = json.loads(capsys.readouterr().out)
    assert synthesis["schema"] == "statistics_synthesis.v7"
    assert synthesis["conclusion"] == "needs_human_review"
    assert synthesis["methods"][1]["values"]["clusters"] == expected_clusters
    assert cli(["statistics-ledger", "--ledger", str(ledger_file), "--view", "summary"]) == 0
    assert "Grouped bootstrap interval" in capsys.readouterr().out

    _, text = report_from_ledger(ledger_file, capsys)
    interval_line, coverage_line = text.split("compare_versions.paired_cluster.v1: ")[1].split(
        "\n"
    )[:2]
    assert "-100.000000%, 100.000000%" in interval_line and "Nominal level: 95" in interval_line
    assert "interval_coverage_not_established_for_design" in coverage_line
    # The grouped result stores no slot count, so the report gives only the stored exclusion.
    assert "Primary-result slots" not in text
    assert "Additional repeat slots excluded from the primary result: 0." in text


def paired_document() -> dict[str, object]:
    return {
        "schema": "goppi_eosa.paired_binary_common_input.v2",
        "stage": "held_out",
        "split": "confirm",
        "primary_repeat_index": 0,
        "additional_repeat_slots_excluded": 0,
        "one_means": "pass",
        "mixed_order_kept": True,
        "source": "eosa",
        "cases": [
            {
                "case_id": case_id,
                "baseline": {"status": "observed", "value": baseline, "run": None},
                "candidate": {"status": "observed", "value": candidate, "run": None},
            }
            for case_id, baseline, candidate in (
                ("case-1", 0, 1), ("case-2", 0, 1), ("case-3", 1, 0),
            )
        ],
    }
