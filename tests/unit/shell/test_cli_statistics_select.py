"""statistics-select CLI: byte-stable selection and refusal of result values."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, cast

import pytest
from _repo_paths import repo_root

from eosa.cli.evidence import EvidenceError
from eosa.cli.local_json import validate
from eosa.cli.main import main
from eosa.instrument.ingest.schema import packaged_validator

ROOT = repo_root(Path(__file__).resolve())
EXAMPLE = ROOT / "fixtures/examples/statistics/selection-input.json"
COMMON_INPUT = ROOT / "fixtures/examples/statistics/common-input.json"
ERROR_EXIT = 2


def _run(argv: list[str], capsys: pytest.CaptureFixture[str]) -> tuple[int, str, str]:
    code = main(argv)
    streams = capsys.readouterr()
    return code, streams.out, streams.err


def _write(tmp_path: Path, document: object) -> Path:
    path = tmp_path / "declaration.json"
    path.write_text(json.dumps(document))
    return path


def test_example_declaration_selects_registered_methods(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code, out, err = _run(["statistics-select", "--input", str(EXAMPLE), "--json"], capsys)
    assert (code, err) == (0, "")
    report = cast(dict[str, Any], json.loads(out))
    validate(packaged_validator("statistics_selection.v1"), report, EvidenceError, "INVALID_INPUT")
    assert report["state"] == "methods_selected"
    selected = [method["command"] for goal in report["goals"] for method in goal["selected"]]
    assert selected == ["statistics-paired", "statistics-bounds", "statistics-rare"]
    reliability = report["goals"][-1]
    assert reliability["goal"] == "judge_reliability"
    assert reliability["goal_refusal"] is None
    assert reliability["refused"][0]["codes"] == ["INSUFFICIENT_RUNS"]


def test_example_declaration_meets_the_input_contract() -> None:
    document = json.loads(EXAMPLE.read_text())
    validate(
        packaged_validator("statistics_selection_input.v1"),
        document,
        EvidenceError,
        "INVALID_INPUT",
    )


def test_same_input_gives_the_same_output_bytes(capsys: pytest.CaptureFixture[str]) -> None:
    argv = ["statistics-select", "--input", str(EXAMPLE), "--json"]
    first = _run(argv, capsys)
    second = _run(argv, capsys)
    assert first[0] == 0
    assert first == second


@pytest.mark.parametrize("key", ("cases", "outcome", "p_value", "interval"))
def test_declaration_with_result_values_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], key: str
) -> None:
    document = json.loads(EXAMPLE.read_text())
    document["counts"][key] = 1
    code, out, err = _run(
        ["statistics-select", "--input", str(_write(tmp_path, document)), "--json"], capsys
    )
    assert (code, out) == (ERROR_EXIT, "")
    error = json.loads(err)
    assert error["reason"] == "RESULT_VALUES_NOT_ALLOWED"
    assert error["code"] == "INVALID_INPUT" and error["location"] == "/input"


def test_paired_outcome_input_is_refused_as_result_values(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code, out, err = _run(["statistics-select", "--input", str(COMMON_INPUT), "--json"], capsys)
    assert (code, out) == (ERROR_EXIT, "")
    assert json.loads(err)["reason"] == "RESULT_VALUES_NOT_ALLOWED"


def test_unknown_field_fails_the_closed_schema(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    document = json.loads(EXAMPLE.read_text())
    document["structure"]["note"] = "free text"
    code, out, err = _run(
        ["statistics-select", "--input", str(_write(tmp_path, document)), "--json"], capsys
    )
    assert (code, out) == (ERROR_EXIT, "")
    assert json.loads(err)["reason"] == "SCHEMA_VALIDATION_FAILED"


def test_cross_field_inconsistency_is_an_input_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    document = json.loads(EXAMPLE.read_text())
    document["counts"]["complete_cases"] = 13
    code, _, err = _run(
        ["statistics-select", "--input", str(_write(tmp_path, document)), "--json"], capsys
    )
    assert code == ERROR_EXIT
    assert json.loads(err)["reason"] == "COMPLETE_CASES_EXCEED_PLANNED"


@pytest.mark.parametrize(
    "change,action",
    (
        (("structure", "planned_inventory", False), "DECLARE_PLANNED_CASE_INVENTORY"),
        (("structure", "unit_of_analysis", "repeat"), "USE_CASE_PRIMARY_REPEAT_UNIT"),
        (("structure", "independent_units", False), "REVIEW_UNIT_INDEPENDENCE"),
        (("counts", "complete_cases", 1), "COLLECT_MORE_COMPLETE_PAIRS"),
    ),
)
def test_each_refusal_code_gives_its_next_action(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    change: tuple[str, str, object],
    action: str,
) -> None:
    document = json.loads(EXAMPLE.read_text())
    section, key, value = change
    document[section][key] = value
    if key == "complete_cases":
        document["counts"]["unavailable_slots"] = 11
    code, out, err = _run(
        ["statistics-select", "--input", str(_write(tmp_path, document)), "--json"], capsys
    )
    assert (code, err) == (0, "")
    report = json.loads(out)
    validate(packaged_validator("statistics_selection.v1"), report, EvidenceError, "INVALID_INPUT")
    assert action in report["next_actions"]


def test_declaration_with_too_many_values_is_a_limit_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    document = json.loads(EXAMPLE.read_text())
    document["padding"] = [0] * 5000
    code, out, err = _run(
        ["statistics-select", "--input", str(_write(tmp_path, document)), "--json"], capsys
    )
    assert (code, out) == (ERROR_EXIT, "")
    error = json.loads(err)
    assert (error["code"], error["reason"]) == ("INPUT_LIMIT_EXCEEDED", "DECLARATION_TOO_LARGE")


def test_integer_with_a_fraction_part_is_an_invalid_declaration(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    document = json.loads(EXAMPLE.read_text())
    document["counts"]["runs"] = 1.0
    code, out, err = _run(
        ["statistics-select", "--input", str(_write(tmp_path, document)), "--json"], capsys
    )
    assert (code, out) == (ERROR_EXIT, "")
    error = json.loads(err)
    assert (error["code"], error["reason"]) == ("INVALID_INPUT", "INVALID_DECLARATION")
