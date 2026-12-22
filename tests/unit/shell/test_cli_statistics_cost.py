from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, cast

import pytest
from eosa_core.canonical import content_digest
from test_cli_statistics_design import report_from_ledger

from eosa.cli.main import main

ERROR_EXIT = 2


def _write(path: Path, data: object) -> str:
    path.write_text(json.dumps(data))
    return str(path)


def _run(command: str, options: list[str], capsys: pytest.CaptureFixture[str]) -> dict[str, Any]:
    assert main([command, *options, "--json"]) == 0
    return cast(dict[str, Any], json.loads(capsys.readouterr().out))


def _endpoint(state: str, elapsed: int | None) -> dict[str, object]:
    return {"state": state, "elapsed_ms": elapsed}


def cost_inventory(n: int = 6, *, paired: bool = False) -> dict[str, Any]:
    arms = ("baseline", "candidate") if paired else ("candidate",)
    return {
        "schema": "statistics_cost_time_input.v1",
        "dependence": "independent",
        "cluster_unit": None,
        "pairing": "paired_by_case" if paired else "unpaired",
        "clock_scope": "start_to_endpoint",
        "currency": "USD",
        "confidence": 0.95,
        "fixed_sample": True,
        "sign_flip_invariance": paired,
        "runs": [
            {
                "run_id": f"{arm}-{i}",
                "case_id": f"case-{i}",
                "arm": arm,
                "cluster_id": None,
                "clock_scope": "start_to_endpoint",
                "measurement_grade": True,
                "completion": _endpoint("reached", 10 if arm == "baseline" else 20),
                "acceptance": _endpoint("reached", 20 if arm == "baseline" else 30),
                "human_touches": 0,
                "tokens_total": None,
                "cost_minor": 5,
            }
            for i in range(n)
            for arm in arms
        ],
    }


def cost_declaration() -> dict[str, Any]:
    return {
        "schema": "statistics_selection_input.v3",
        "goals": ["compare_versions"],
        "measurement": {"kind": "cost_time", "levels": None, "clock_scope": "start_to_endpoint"},
        "structure": {
            "arms": 1,
            "pairing": "unpaired",
            "unit_of_analysis": "case",
            "planned_inventory": True,
            "dependence": "independent",
            "cluster_unit": None,
            "strata_declared": False,
        },
        "counts": {
            "planned_cases": 6,
            "complete_cases": 6,
            "unavailable_slots": 0,
            "judges": 1,
            "dimensions": 1,
            "agent_configs": 1,
            "repeats": 1,
            "clusters": None,
        },
    }


def test_cost_endpoint_harm_is_bound_to_arm_clock_and_strict_limit(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    path = _write(tmp_path / "input.json", cost_inventory())
    report = _run("statistics-cost", ["--input", path], capsys)
    assert (
        report["source"]["identity"]
        == "sha256:" + hashlib.sha256(Path(path).read_bytes()).hexdigest()
    )
    assert report["arms"]["candidate"]["tokens_total"]["recorded"] == 0
    assert report["arms"]["candidate"]["human_touches"]["median"] == 0
    declaration = _write(tmp_path / "declaration.json", cost_declaration())
    selection = _run("statistics-select", ["--input", declaration], capsys)
    assert selection["goals"][0]["selected"][0]["command"] == "statistics-cost"
    result = _write(tmp_path / "report.json", report)
    ledger = _run("statistics-ledger", ["--declaration", declaration, "--result", result], capsys)
    assert ledger["input_identity"] == report["source"]["identity"]
    assert ledger["entries"][0]["result"] == report
    ledger_path = _write(tmp_path / "ledger.json", ledger)
    criterion = {
        "arm": "candidate",
        "endpoint": "completion",
        "clock_scope": "start_to_endpoint",
        "max_median_elapsed_ms": 20,
        "max_human_touches": None,
    }
    policy = {"schema": "statistics_synthesis_policy.v2", "cost_time": criterion}
    options = ["--ledger", ledger_path, "--policy", str(tmp_path / "policy.json")]
    _write(tmp_path / "policy.json", policy)
    synthesis = _run("statistics-ledger", options, capsys)
    assert synthesis["conclusion"] == "needs_human_review"
    assert synthesis["goals"][0]["finding"] == "no_harm_found"
    criterion["endpoint"] = "acceptance"
    _write(tmp_path / "policy.json", policy)
    synthesis = _run("statistics-ledger", options, capsys)
    assert synthesis["conclusion"] == "reject"
    assert synthesis["reasons"] == ["HARM_COST_TIME_ABOVE_LIMIT"]
    selection_path = _write(tmp_path / "selection.json", selection)
    sealed = _run("statistics-ledger", [*options, "--report-ready"], capsys)
    synthesis_path = _write(tmp_path / "synthesis.json", sealed)
    assert main([
        "render-report", "--selection", selection_path, "--synthesis", synthesis_path,
        "--ledger", ledger_path, "--format", "md",
    ]) == 0
    text = capsys.readouterr().out
    assert "Declared complete cases: 6" in text and "Declared complete pairs" not in text
    assert "Declared repetitions: 1" in text
    assert "candidate start to completion: reached-only median 20 ms" in text
    assert "candidate start to acceptance: reached-only median 30 ms" in text
    assert "start_to_endpoint" not in text
    changed = cost_declaration()
    changed["measurement"]["clock_scope"] = "different_origin"
    _write(tmp_path / "declaration.json", changed)
    assert main([
        "statistics-ledger", "--declaration", declaration, "--result", result, "--json",
    ]) == ERROR_EXIT
    assert json.loads(capsys.readouterr().err)["reason"] == "DECLARATION_COUNTS_MISMATCH"


def test_incomplete_acceptance_keeps_failure_censoring_and_missing_distinct(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    data = cost_inventory()
    for index, state, time in [
        (0, "failed_before_endpoint", None),
        (1, "censored", 25),
        (2, "missing", None),
    ]:
        data["runs"][index]["acceptance"] = _endpoint(state, time)
    path = _write(tmp_path / "input.json", data)
    report = _run("statistics-cost", ["--input", path], capsys)
    endpoints = report["arms"]["candidate"]["endpoints"]
    assert endpoints["acceptance"]["counts"] == {
        "reached": 3,
        "censored": 1,
        "failed_before_endpoint": 1,
        "missing": 1,
    }
    assert endpoints["acceptance"]["possible_reach_fraction"] == {"low": 0.5, "high": 5 / 6}
    assert endpoints["acceptance"]["kaplan_meier_median"] is None
    assert endpoints["acceptance"]["clopper_pearson"] is None
    assert endpoints["completion"]["clopper_pearson"]["high"] == 1


def test_grouping_and_grade_keep_iid_intervals_and_p_values_unavailable(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    data = cost_inventory(paired=True)
    path = _write(tmp_path / "input.json", data)
    independent = _run("statistics-cost", ["--input", path], capsys)
    assert independent["paired"]["completion"]["exact_sign_flip"] == {
        "extreme": 2,
        "total": 64,
        "p_value": 2 / 64,
    }
    data["runs"][0]["measurement_grade"] = False
    _write(tmp_path / "input.json", data)
    descriptive = _run("statistics-cost", ["--input", path], capsys)
    assert descriptive["reason"] == "runs_not_measurement_grade"
    assert descriptive["paired"]["completion"]["exact_sign_flip"] is None
    data["runs"][0]["measurement_grade"] = True
    data.update(dependence="clustered", cluster_unit="document")
    for row in data["runs"]:
        row["cluster_id"] = "shared"
    _write(tmp_path / "input.json", data)
    grouped = _run("statistics-cost", ["--input", path], capsys)
    assert grouped["state"] == "descriptive_only"
    assert grouped["counts"]["clusters"] == 1
    assert grouped["paired"]["completion"]["exact_sign_flip"] is None
    assert grouped["arms"]["candidate"]["endpoints"]["completion"]["clopper_pearson"] is None


@pytest.mark.parametrize(
    "change, reason",
    [
        ({"clock_scope": "another_start"}, "CLOCK_SCOPE_MIXED"),
        ({"acceptance": _endpoint("reached", 19)}, "ENDPOINT_ORDER_INCONSISTENT"),
        ({"run_id": "candidate-1"}, "DUPLICATE_RUN_ID"),
        ({"cluster_id": "undeclared"}, "CLUSTER_ASSIGNMENT_INCONSISTENT"),
    ],
)
def test_invalid_cost_population_rejected(
    change: dict[str, object],
    reason: str,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    data = cost_inventory()
    data["runs"][0].update(change)
    path = _write(tmp_path / "input.json", data)
    assert main(["statistics-cost", "--input", path, "--json"]) == ERROR_EXIT
    assert json.loads(capsys.readouterr().err)["reason"] == reason


@pytest.mark.parametrize(
    "touches, elapsed_cap, finding, codes",
    [
        (10, None, "harm_established", ["HARM_COST_TIME_ABOVE_LIMIT"]),
        (1, None, "no_harm_found", []),
        (10, 100, "harm_established", ["HARM_COST_TIME_ABOVE_LIMIT"]),
        (1, 100, "undetermined", ["METHOD_NOT_MEASURED"]),
        (None, None, "undetermined", ["METHOD_NOT_MEASURED"]),
    ],
)
def test_touch_cap_is_evaluated_when_endpoint_outcomes_are_missing(  # noqa: PLR0913
    touches: int | None,
    elapsed_cap: int | None,
    finding: str,
    codes: list[str],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Two registered limits need 97.5% coverage each, and eight runs reach it.
    planned = 8
    data = cost_inventory(planned)
    data["confidence"] = 0.975
    for row in data["runs"]:
        missing = _endpoint("missing", None)
        row.update(completion=missing, acceptance=missing, human_touches=touches)
    result = _run("statistics-cost", ["--input", _write(tmp_path / "in.json", data)], capsys)
    assert (result["state"], result["reason"]) == ("not_measured", "all_endpoint_outcomes_missing")
    source = cost_declaration()
    source["counts"].update(planned_cases=planned, complete_cases=0, unavailable_slots=planned)
    ledger = _run("statistics-ledger", [
        "--declaration", _write(tmp_path / "declaration.json", source),
        "--result", _write(tmp_path / "result.json", result),
    ], capsys)
    policy = _write(tmp_path / "policy.json", {
        "schema": "statistics_synthesis_policy.v2",
        "cost_time": {
            "arm": "candidate", "endpoint": "completion", "clock_scope": "start_to_endpoint",
            "max_median_elapsed_ms": elapsed_cap, "max_human_touches": 1,
        },
    })
    synthesis, text = report_from_ledger(
        _write(tmp_path / "ledger.json", ledger), capsys, "--policy", policy
    )
    assert (synthesis["goals"][0]["finding"], synthesis["goals"][0]["codes"]) == (finding, codes)
    assert synthesis["conclusion"] == (
        "reject" if finding == "harm_established" else "needs_human_review"
    )
    assert "Not measured. Reason: all_endpoint_outcomes_missing." in text
    conclusion = text.split("## 1 ")[1].split("## 2 ")[0]
    if elapsed_cap is None:
        assert "elapsed time" not in conclusion.lower()
    if codes == [] and elapsed_cap is None:
        assert "The human touch interval meets its registered limit." in conclusion
    if finding == "harm_established" and elapsed_cap is None:
        assert "The human touch interval exceeds its registered limit." in conclusion


@pytest.mark.parametrize(
    "elapsed, touches, statement",
    [
        (20, None, "The elapsed time interval meets its registered limit."),
        (19, None, "The elapsed time interval exceeds its registered limit."),
        (20, 0, "The relevant elapsed time and human touch intervals meet"),
        (19, 0, "An elapsed time or human touch interval exceeds its registered limit."),
    ],
)
def test_report_names_only_the_registered_caps(
    elapsed: int,
    touches: int | None,
    statement: str,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Two registered limits need 97.5% coverage each, and eight runs reach it.
    planned = 8
    data = cost_inventory(planned)
    data["confidence"] = 0.975
    source = cost_declaration()
    source["counts"].update(planned_cases=planned, complete_cases=planned)
    result = _run("statistics-cost", ["--input", _write(tmp_path / "in.json", data)], capsys)
    ledger = _run("statistics-ledger", [
        "--declaration", _write(tmp_path / "declaration.json", source),
        "--result", _write(tmp_path / "result.json", result),
    ], capsys)
    policy = _write(tmp_path / "policy.json", {
        "schema": "statistics_synthesis_policy.v2",
        "cost_time": {
            "arm": "candidate", "endpoint": "completion", "clock_scope": "start_to_endpoint",
            "max_median_elapsed_ms": elapsed, "max_human_touches": touches,
        },
    })
    _, text = report_from_ledger(
        _write(tmp_path / "ledger.json", ledger), capsys, "--policy", policy
    )
    conclusion = text.split("## 1 ")[1].split("## 2 ")[0]
    assert statement in conclusion
    assert ("human touch" in conclusion) == (touches is not None)


def test_report_does_not_relabel_another_clock_scope(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    scope = "queued_to_endpoint"
    data = cost_inventory()
    data["clock_scope"] = scope
    for row in data["runs"]:
        row["clock_scope"] = scope
    source = cost_declaration()
    source["measurement"]["clock_scope"] = scope
    result = _run("statistics-cost", ["--input", _write(tmp_path / "in.json", data)], capsys)
    ledger = _run("statistics-ledger", [
        "--declaration", _write(tmp_path / "declaration.json", source),
        "--result", _write(tmp_path / "result.json", result),
    ], capsys)
    ledger_file = _write(tmp_path / "ledger.json", ledger)
    _, shared = report_from_ledger(ledger_file, capsys)
    assert "start to completion" not in shared
    assert "candidate recorded clock to completion: reached-only median 20 ms" in shared
    assert "candidate recorded clock to acceptance: reached-only median 30 ms" in shared
    assert f"Recorded clock scope: {content_digest(scope)}" in shared
    assert scope not in shared

    labels = _write(tmp_path / "labels.json", {content_digest(scope): "queue entry to endpoint"})
    _, local = report_from_ledger(
        ledger_file, capsys, render_options=("--local", "--labels", labels)
    )
    assert "(queue entry to endpoint)" in local
