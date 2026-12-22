"""Synthetic report pipeline with six paired cases and two declared repeats."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

import pytest
from _repo_paths import repo_root

from eosa.cli.main import main

ROOT = repo_root(Path(__file__).resolve())
EXAMPLES = ROOT / "fixtures/examples/statistics"
ERROR_EXIT = 2
Runner = Callable[..., tuple[int, str, str]]


@pytest.fixture
def run(capsys: pytest.CaptureFixture[str]) -> Runner:
    def _run(*argv: str | Path) -> tuple[int, str, str]:
        code = main([str(value) for value in argv])
        streams = capsys.readouterr()
        return code, streams.out, streams.err

    return _run


def _save(path: Path, value: object) -> Path:
    path.write_text(json.dumps(value))
    return path


def _load(path: Path) -> dict[str, Any]:
    return cast(dict[str, Any], json.loads(path.read_text()))


def _command_file(run: Runner, path: Path, *argv: str | Path) -> Path:
    code, out, err = run(*argv, "--json")
    assert (code, err) == (0, ""), err
    path.write_text(out)
    return path


def _sha(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def _declaration(tmp: Path, *, runs: int = 2, missing: bool = False) -> Path:
    source = _load(EXAMPLES / "selection-input.json")
    source["counts"].update(
        planned_cases=6,
        complete_cases=5 if missing else 6,
        runs=runs,
        unavailable_slots=int(missing),
    )
    return _save(tmp / "declaration.json", source)


def _ledger(
    run: Runner, tmp: Path, *, runs: int = 2, missing: bool = False, asserted: bool = True,
    with_paired: bool = True,
) -> tuple[Path, Path, Path]:
    tmp.mkdir()
    declaration = _declaration(tmp, runs=runs, missing=missing)
    source = _load(EXAMPLES / "common-input.json")
    source["cases"] = source["cases"][:6]
    source["additional_repeat_slots_excluded"] = 12
    if missing:
        source["cases"][0]["candidate"] = {"status": "missing", "reason": "infra"}
    common = _save(tmp / "common.json", source)
    paired_policy = _command_file(
        run,
        tmp / "paired-policy.json",
        "statistics-paired",
        "--input",
        common,
        "--make-policy",
        "--seed-from-declaration",
        declaration,
        "--independent-units",
        "--sign-flip-invariance",
        *(("--fixed-sample",) if asserted else ()),
        "--pre-outcome-uniform-sampling",
        "--replicates",
        "200",
    )
    paired = _command_file(
        run, tmp / "paired.json", "statistics-paired", "--input", common, "--policy", paired_policy
    )
    bounds = _command_file(run, tmp / "bounds.json", "statistics-bounds", "--input", common)
    rare = _command_file(
        run,
        tmp / "rare.json",
        "statistics-rare",
        "--input",
        common,
        "--policy",
        EXAMPLES / "rare-violation-policy.json",
    )
    selection = _command_file(
        run, tmp / "selection.json", "statistics-select", "--input", declaration
    )
    ledger = _command_file(
        run,
        tmp / "ledger.json",
        "statistics-ledger",
        "--declaration",
        declaration,
        *(("--result", paired) if with_paired else ()),
        "--result",
        bounds,
        "--result",
        rare,
    )
    return selection, ledger, common


def _policy(tmp: Path, *, multi: bool = False) -> Path:
    doc: dict[str, object] = {
        "schema": "statistics_synthesis_policy.v1",
        "compare_versions": {"harm_margin": 0.1},
        "violation_rate": {"max_violations": 2},
    }
    if multi:
        doc["multiverse"] = {
            "primary": "private_choice_name",
            "choices": ["private_choice_name", "private_alternative_name"],
        }
    return _save(tmp / "policy.json", doc)


def _synth(run: Runner, tmp: Path, ledger: Path, *extra: str | Path, ready: bool = True) -> Path:
    return _command_file(
        run,
        tmp / "synthesis.json",
        "statistics-ledger",
        "--ledger",
        ledger,
        *extra,
        *(("--report-ready",) if ready else ()),
    )


def test_report_determinism_privacy_and_authority(run: Runner, tmp_path: Path) -> None:
    selection, ledger, _ = _ledger(run, tmp_path / "private-path")
    synthesis = _synth(run, tmp_path, ledger, "--policy", _policy(tmp_path))
    prefix = (
        "render-report",
        "--selection",
        selection,
        "--synthesis",
        synthesis,
        "--ledger",
        ledger,
    )
    marker = "<script>alert(1)</script> [private-name](javascript:alert(1))"
    labels = _save(tmp_path / "private-labels.json", {_sha(synthesis): marker})
    for fmt in ("md", "html"):
        args = (*prefix, "--format", fmt)
        code, report, err = run(*args)
        assert (code, err) == (0, ""), err
        assert run(*args) == (code, report, err)
        assert "private-" not in report
        for expected in (
            "0 머리표",
            "12 셈법·근거·용어·점검표",
            "human_review: required",
            "merge_authorized: false",
            "execution_authorized: false",
            "6/6 planned cases",
            "Primary-result slots in the paired analysis: 12.",
            "Additional repeat slots excluded from the primary result: 12.",
            "Allowed violation count: 2",
            "Paired harm baseline: -10.000000%",
            "INSUFFICIENT_CASES",
        ):
            assert expected in report
        code, out, err = run(*args, "--labels", labels)
        assert code == ERROR_EXIT and not out and "private-" not in err
        code, out, err = run(*args, "--local", "--labels", labels)
        assert (code, err) == (0, ""), err
        assert "private-name" in out and "<script>" not in out
        assert ("<a " not in out) if fmt == "html" else ("](javascript:" not in out)


def test_report_detects_edited_synthesis_ledger_and_choice_order(
    run: Runner, tmp_path: Path
) -> None:
    selection, primary, _ = _ledger(run, tmp_path / "original")
    alternate_selection, alternate, _ = _ledger(run, tmp_path / "alt", runs=1, missing=True)
    synthesis = _synth(
        run, tmp_path, primary, "--ledger", alternate, "--policy", _policy(tmp_path, multi=True)
    )
    base = ("render-report", "--synthesis", synthesis, "--format", "md")
    args = (*base, "--selection", selection, "--ledger", primary, "--ledger", alternate)
    status, report, err = run(*args)
    assert (status, err) == (0, ""), err
    assert "Analysis choice 2" in report and "private_alt" not in report
    for supplied in (
        (*base, "--selection", selection, "--ledger", alternate, "--ledger", primary),
        (*base, "--selection", selection, "--ledger", primary),
        (*base, "--selection", alternate_selection, "--ledger", primary, "--ledger", alternate),
    ):
        code, out, err = run(*supplied)
        assert code == ERROR_EXIT and not out and "INPUT_BINDING_MISMATCH" in err
    source = _load(synthesis)
    source["goals"][0]["finding"] = "harm_established"
    _save(synthesis, source)
    code, out, err = run(*args)
    assert code == ERROR_EXIT and not out and "REPORT_SYNTHESIS_DIGEST_MISMATCH" in err


def test_legacy_synthesis_requires_an_independent_pin(run: Runner, tmp_path: Path) -> None:
    selection, ledger, _ = _ledger(run, tmp_path / "inputs")
    synthesis = _synth(run, tmp_path, ledger, ready=False)
    args = (
        "render-report",
        "--selection",
        selection,
        "--ledger",
        ledger,
        "--synthesis",
        synthesis,
        "--format",
        "md",
    )
    code, out, err = run(*args)
    assert code == ERROR_EXIT and not out and "REPORT_SYNTHESIS_BINDING_REQUIRED" in err
    assert run(*args, "--synthesis-sha256", _sha(synthesis))[0] == 0
    code, out, err = run(*args, "--synthesis-sha256", _sha(selection))
    assert code == ERROR_EXIT and not out and "REPORT_SYNTHESIS_FILE_MISMATCH" in err


def _standalone_pair(run: Runner, tmp: Path, common: Path) -> Path:
    source = _load(common)
    slots = [
        {"case_id": case["case_id"], "arm": arm, "repeat": repeat}
        for case in source["cases"]
        for arm in ("baseline", "candidate")
        for repeat in range(2)
    ]
    by_id = {case["case_id"]: case for case in source["cases"]}
    records = [
        slot | {"outcome": by_id[slot["case_id"]][slot["arm"]]["value"]}
        for slot in slots
        if by_id[slot["case_id"]][slot["arm"]]["status"] == "observed"
    ]
    pair_input = _save(
        tmp / "standalone-pair-input.json",
        {
            "schema": "paired_binary_input.v1",
            "source": {"producer": "private-source", "version": "1", "run_id": "private-run"},
            "outcome_definition": {"name": "private-event", "positive_means": "synthetic pass"},
            "metadata": {
                "baseline_context_id": "private-baseline",
                "candidate_context_id": "private-candidate",
                "evaluator_id": "private-judge",
            },
            "primary_case_ids": list(by_id),
            "planned_slots": slots,
            "slot_records": records,
        },
    )
    policy = _save(
        tmp / "standalone-pair-policy.json",
        {
            "schema": "paired_binary_policy.v1",
            "seed": 7,
            "permutation_iterations": 10_000,
            "bootstrap_iterations": 1_000,
            "confidence": 0.95,
            "max_work": 100_000,
            "assumptions": {
                "independent_units": True,
                "sign_flip_invariance": True,
                "fixed_sample": True,
            },
        },
    )
    return _command_file(
        run, tmp / "standalone-pair.json", "pair-binary", "--input", pair_input, "--policy", policy
    )


def test_report_binds_pair_bytes_and_preserves_missing_slots(run: Runner, tmp_path: Path) -> None:
    selection, ledger, common = _ledger(run, tmp_path / "inputs", missing=True)
    pair = _standalone_pair(run, tmp_path, common)
    synthesis = _synth(run, tmp_path, ledger, "--pair-binary", pair)
    args = (
        "render-report",
        "--selection",
        selection,
        "--ledger",
        ledger,
        "--synthesis",
        synthesis,
        "--pair-binary",
        pair,
        "--format",
        "md",
    )
    code, out, err = run(*args)
    assert (code, err) == (0, ""), err
    assert "Planned slots (all repeats): 24" in out
    assert "Reported slots (all repeats): 22" in out
    assert "Primary-result slots in the paired analysis: 12." in out
    assert "Additional repeat slots excluded from the primary result: 12." in out
    assert "complete pairs: 5" in out
    # One outcome is missing: the reason is shown, and the pairs without a change are not.
    assert "Standalone primary transitions among 5 complete pairs. Fail to pass: " in out
    assert "Unavailable outcomes by reason: infra 1." in out
    assert "Both failed" not in out
    assert "Both passed" not in out
    assert "private-" not in out
    pair.write_text(pair.read_text() + "\n")
    code, out, err = run(*args)
    assert code == ERROR_EXIT and not out and "REPORT_PAIR_IDENTITY_MISMATCH" in err


@pytest.mark.parametrize(
    "missing, asserted, with_paired, shown",
    (
        (False, True, True, True),
        # Each pair is complete, but nobody asserted the fixed sample. So nothing was measured.
        (False, False, True, False),
        # The ledger has no paired result, and the pair file has one incomplete pair.
        (True, True, False, False),
        (False, True, False, True),
    ),
)
def test_a_standalone_pair_file_shows_unchanged_pairs_only_for_a_whole_cohort(  # noqa: PLR0913
    run: Runner, tmp_path: Path, missing: bool, asserted: bool, with_paired: bool, shown: bool
) -> None:
    selection, ledger, common = _ledger(
        run, tmp_path / "inputs", missing=missing, asserted=asserted, with_paired=with_paired
    )
    pair = _standalone_pair(run, tmp_path, common)
    synthesis = _synth(run, tmp_path, ledger, "--pair-binary", pair)
    for form in ("md", "html"):
        code, out, err = run(
            "render-report", "--selection", selection, "--ledger", ledger, "--synthesis",
            synthesis, "--pair-binary", pair, "--format", form,
        )
        assert (code, err) == (0, ""), err
        (line,) = (row for row in out.splitlines() if "Standalone primary transitions" in row)
        assert "Fail to pass: " in line
        assert ("Both failed: " in line, "Both passed: " in line) == (shown, shown)


def _section(report: str, number: int) -> str:
    return report.split(f"\n## {number} ")[1].split("\n## ")[0]


def test_report_says_when_the_bound_pair_file_is_not_given(run: Runner, tmp_path: Path) -> None:
    selection, ledger, common = _ledger(run, tmp_path / "inputs", missing=True)
    pair = _standalone_pair(run, tmp_path, common)
    base = ("render-report", "--selection", selection, "--ledger", ledger, "--format", "md")
    notice = "paired accounting file bound to this synthesis was not given"

    bound = _synth(run, tmp_path, ledger, "--pair-binary", pair)
    code, out, err = run(*base, "--synthesis", bound)
    assert (code, err) == (0, ""), err
    assert [number for number in range(13) if notice in _section(out, number)] == [3, 4, 7]
    code, html, err = run(*base[:-1], "html", "--synthesis", bound)
    assert (code, err) == (0, ""), err
    assert html.count(notice) == out.count(notice)
    code, out, err = run(*base, "--synthesis", bound, "--pair-binary", pair)
    assert (code, err) == (0, ""), err
    assert notice not in out

    unbound = _synth(run, tmp_path, ledger)
    code, out, err = run(*base, "--synthesis", unbound)
    assert (code, err) == (0, ""), err
    assert notice not in out


def test_render_does_not_derive_a_new_finding(
    run: Runner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    selection, ledger, _ = _ledger(run, tmp_path / "inputs")
    synthesis = _synth(run, tmp_path, ledger)

    def fail() -> None:
        pytest.fail("render called the statistics synthesis engine")

    monkeypatch.setattr("eosa.instrument.evidence.statistics_synthesis._goal_finding", fail)
    code, _, err = run(
        "render-report",
        "--selection",
        selection,
        "--ledger",
        ledger,
        "--synthesis",
        synthesis,
        "--format",
        "md",
    )
    assert (code, err) == (0, ""), err


@pytest.mark.parametrize(
    "runs,expected_codes",
    [
        (2, {"INSUFFICIENT_CASES"}),
        (1, {"INSUFFICIENT_CASES", "INSUFFICIENT_RUNS"}),
    ],
)
def test_synthesis_explains_only_goal_local_refusal_conditions(
    run: Runner, tmp_path: Path, runs: int, expected_codes: set[str]
) -> None:
    selection, ledger, _ = _ledger(run, tmp_path / "inputs", runs=runs)
    legacy = _load(_synth(run, tmp_path, ledger, ready=False))
    assert "refusal_details" not in legacy
    explained = _load(_synth(run, tmp_path, ledger, "--explain-refusals", ready=False))
    assert legacy["decision_table"] == explained["decision_table"]
    assert legacy["goals"] == explained["goals"]
    assert legacy["refused_methods"] == explained["refused_methods"]
    details = explained["refusal_details"]
    assert len(details) == 1
    refusal = details[0]
    assert refusal["goal"] == "judge_reliability"
    assert refusal["state"] == "no_method_selected"
    assert {other["goal"]: other["state"] for other in refusal["other_goals"]} == {
        "compare_versions": "methods_selected",
        "violation_rate": "methods_selected",
    }
    conditions = {condition["code"]: condition for condition in refusal["conditions"]}
    assert set(conditions) == expected_codes
    assert conditions["INSUFFICIENT_CASES"] == {
        "code": "INSUFFICIENT_CASES",
        "check": "twelve_planned_cases",
        "current": 6,
        "required": {"minimum": 12},
        "next_action": "COLLECT_MORE_CASES",
    }
    assert all(
        item["next_action"] in ("COLLECT_MORE_CASES", "COLLECT_MORE_RUNS")
        for item in conditions.values()
    )
    if runs == 1:
        assert conditions["INSUFFICIENT_RUNS"]["current"] == 1
        assert conditions["INSUFFICIENT_RUNS"]["required"] == {"minimum": 2}
    sealed = _synth(run, tmp_path, ledger)
    assert _load(sealed)["refusal_details"] == details
    code, out, err = run(
        "render-report",
        "--selection",
        selection,
        "--synthesis",
        sealed,
        "--ledger",
        ledger,
        "--format",
        "html",
    )
    assert (code, err) == (0, ""), err
    assert "Current: 6" in out and "COLLECT_MORE_CASES" in out
