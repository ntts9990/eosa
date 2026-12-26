"""The stderr note names the cause of unknown pairs and leaves the report unchanged."""

from __future__ import annotations

import io
import json
import shutil
import sys
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from _repo_paths import repo_root
from drivers.goppi_trajectory_verifier_stub import verifier_response
from eosa_core.canonical import canonical_bytes

from eosa.cli.main import main
from eosa.instrument.ingest import goppi_trajectory as ingest
from eosa.instrument.ingest.goppi_trajectory import audit_goppi_trajectory

CONFORMANCE = repo_root(Path(__file__).resolve()) / "fixtures/conformance"
# 72 comparable pairs from a runner that records its conditions, in six units for each arm.
RETAINED = CONFORMANCE / "goppi-trajectory/exchange"
EXAMPLES = CONFORMANCE / "goppi-exchange-contract/exchange-contract/examples"
# 36 pairs that `goppi try` made, and 12 pairs of which one has no outcome.
TRY_V2 = EXAMPLES / "paired-run-exchange.v2/complete"
INCOMPLETE_V1 = EXAMPLES / "paired-run-exchange.v1/incomplete"
CLAUDE = "claude_code_2_1_341_native"
EXAMPLE_TEXT = "The example of `goppi try`"
NO_NEW_EXPORT = "A new export of the same run does not add the conditions."

Units = list[dict[str, Any]]


class StubVerifier:
    def verify(self, snapshot: Path) -> bytes:
        return json.dumps(verifier_response(snapshot)).encode()


@pytest.fixture(autouse=True)
def _stub_verifier(  # pyright: ignore[reportUnusedFunction]
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def factory(_: Path | None) -> StubVerifier:
        return StubVerifier()

    monkeypatch.setattr(ingest, "GoppiCliVerifier", factory)


def _edited(tmp_path: Path, edit: Callable[[Units], None], runner: str | None = None) -> Path:
    """Copy the retained export, edit its units, and count their availability again."""
    exchange = Path(shutil.copytree(RETAINED, tmp_path / "exchange"))
    path = exchange / "trajectory/trajectory.json"
    trajectory = json.loads(path.read_bytes())
    edit(trajectory["units"])
    counts = dict.fromkeys(trajectory["availability_counts"], 0)
    for unit in trajectory["units"]:
        for name in (unit["source_availability"], "total"):
            counts[name] += len(unit["cases"])
    trajectory["availability_counts"] = counts
    path.write_text(json.dumps(trajectory), encoding="utf-8")
    if runner is not None:
        execution_path = exchange / "paired/execution.json"
        execution = json.loads(execution_path.read_bytes())
        execution["source"]["runner"]["profile"] = runner
        execution_path.write_text(json.dumps(execution), encoding="utf-8")
    return exchange


def _without_context(unit: dict[str, Any], availability: str, reason: str) -> None:
    unit.update(
        source_availability=availability,
        capture_completeness="incomplete",
        unavailable_reason=reason,
        capture_profile=None,
        context=None,
    )
    for case in unit["cases"]:
        case["spans"] = []


def _run(
    exchange: Path, capsys: pytest.CaptureFixture[str], *options: str
) -> tuple[dict[str, Any], str]:
    """Return the report and the note. Check that stdout has only the canonical report."""
    assert main(["audit-trajectory", "--exchange", str(exchange), *options, "--json"]) == 0
    streams = capsys.readouterr()
    report = json.loads(streams.out)
    assert streams.out.encode() == canonical_bytes(report) + b"\n"
    return report, streams.err


def _states(report: dict[str, Any]) -> dict[str, int]:
    return dict(Counter(item["comparability"]["state"] for item in report["comparisons"]))


@pytest.mark.parametrize("options", [(), ("--view", "outcome-actions")])
def test_the_example_gets_one_note_with_its_cause_and_next_step(
    capsys: pytest.CaptureFixture[str], options: tuple[str, ...]
) -> None:
    report, note = _run(TRY_V2, capsys, *options)
    view = "outcome-actions" if options else "review"
    expected: Any = audit_goppi_trajectory(TRY_V2, verifier=StubVerifier(), view=view)
    expected["trust_scope"]["verifier_source"] = "operator_configured_executable"
    assert report == expected
    assert _states(report) == {"unknown": 36}
    assert note == (
        "Note: eosa cannot tell if the two versions had the same conditions in 36 of 36 pairs "
        "(`comparability` is `unknown`). This is not an error.\n"
        "  Cause, 36 pairs: for the runner deterministic_node_conformance, goppi does not export "
        "the run conditions, for example the model and the budget (profile_not_supported). "
        "This runner calls no model. The example of `goppi try` uses it, so this is normal for "
        "the example.\n"
        "  A new export of the same run does not add the conditions.\n"
        "  Next: report the outcomes as goppi recorded them. For the `unknown` pairs, do not say "
        "that the conditions were the same, or that they were different.\n"
    )


def test_two_causes_in_one_pair_are_both_named(capsys: pytest.CaptureFixture[str]) -> None:
    report, note = _run(INCOMPLETE_V1, capsys)
    assert _states(report) == {"unknown": 12}
    assert "in 12 of 12 pairs" in note
    assert "Cause, 12 pairs: for the runner deterministic_node_conformance" in note
    assert "Cause, 1 pair: at least one version has no value from the grader." in note
    assert "A pair can have more than one cause." in note


def test_an_unsupported_runner_that_calls_a_model_is_not_called_the_example(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def edit(units: Units) -> None:
        for unit in units:
            _without_context(unit, "unsupported", "profile_not_supported")

    report, note = _run(_edited(tmp_path, edit, CLAUDE), capsys)
    assert _states(report) == {"unknown": 72}
    assert f"Cause, 72 pairs: for the runner {CLAUDE}, goppi does not export" in note
    assert NO_NEW_EXPORT + " To check them, read the settings of the run" in note
    assert EXAMPLE_TEXT not in note and "calls no model" not in note


def test_a_run_without_a_record_of_its_conditions_is_not_called_unsupported(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def edit(units: Units) -> None:
        for unit in units:
            _without_context(unit, "not_retained", "capture_policy_unrecorded")

    report, note = _run(_edited(tmp_path, edit), capsys)
    assert _states(report) == {"unknown": 72}
    assert "Cause, 72 pairs: the run has no record of its conditions" in note
    assert NO_NEW_EXPORT in note
    assert "profile_not_supported" not in note and EXAMPLE_TEXT not in note


def test_a_partly_missing_record_names_only_the_missing_fields(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def edit(units: Units) -> None:
        units[1]["context"]["budget_policy_digest"] = None
        units[1]["context"]["runner_model"] = None

    report, note = _run(_edited(tmp_path, edit), capsys)
    assert _states(report) == {"unknown": 12, "comparable": 60}
    assert "in 12 of 72 pairs" in note
    assert (
        "Cause, 12 pairs: the export does not have these fields for at least one version: "
        "context.budget_policy_digest, context.runner_model.\n"
    ) in note
    assert "profile_not_supported" not in note and EXAMPLE_TEXT not in note
    assert NO_NEW_EXPORT not in note


def test_many_missing_fields_stay_short(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def edit(units: Units) -> None:
        for name in units[0]["context"]:
            if name != "runner_profile":
                units[0]["context"][name] = None

    report, note = _run(_edited(tmp_path, edit), capsys)
    missing = [
        len(item["comparability"]["reasons"])
        for item in report["comparisons"]
        if item["comparability"]["state"] == "unknown"
    ]
    assert missing == [15] * 12
    assert ", and 10 more.\n" in note


def test_different_conditions_alone_give_no_note_about_unknown_pairs(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def edit(units: Units) -> None:
        units[1]["context"]["runner_model"] = "example-model-2"

    report, note = _run(_edited(tmp_path, edit), capsys)
    assert _states(report) == {"not_comparable": 12, "comparable": 60}
    assert note == ""


def test_mixed_causes_and_different_conditions_are_counted_apart(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def edit(units: Units) -> None:
        units[1]["context"]["runner_model"] = "example-model-2"
        for unit in units[4:8]:
            _without_context(unit, "not_retained", "capture_policy_unrecorded")
        units[9]["context"]["plan_digest"] = None

    report, note = _run(_edited(tmp_path, edit), capsys)
    assert _states(report) == {"unknown": 36, "not_comparable": 12, "comparable": 24}
    lines = note.splitlines()
    assert "in 36 of 72 pairs" in lines[0]
    assert lines[1].startswith("  Cause, 24 pairs: the run has no record of its conditions")
    assert lines[2] == (
        "  Cause, 12 pairs: the export does not have these fields for at least one version: "
        "context.plan_digest."
    )
    assert lines[3] == (
        "  Different conditions, 12 pairs (`not_comparable`): context.runner_model."
    )
    assert "more than one cause" not in note


def test_comparable_pairs_give_no_note(capsys: pytest.CaptureFixture[str]) -> None:
    report, note = _run(RETAINED, capsys)
    assert _states(report) == {"comparable": 72} and note == ""


def test_the_note_stays_on_stderr_without_json(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["audit-trajectory", "--exchange", str(TRY_V2)]) == 0
    streams = capsys.readouterr()
    assert streams.out.startswith("Completed evidence computation;")
    assert "Note: eosa" not in streams.out and streams.err.startswith("Note: eosa cannot tell")


class _Refusing(io.StringIO):
    def write(self, text: str, /) -> int:
        raise OSError("closed")


def test_a_closed_stderr_keeps_the_report_and_the_exit_code(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    with monkeypatch.context() as patch:
        patch.setattr(sys, "stderr", _Refusing())
        assert main(["audit-trajectory", "--exchange", str(TRY_V2), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["state"] == "analyzed"


def test_a_failed_report_write_gives_the_error_and_no_note(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    with monkeypatch.context() as patch:
        patch.setattr(sys, "stdout", _Refusing())
        assert main(["audit-trajectory", "--exchange", str(TRY_V2), "--json"]) != 0
    assert json.loads(capsys.readouterr().err)["reason"] == "OUTPUT_WRITE_FAILED"
