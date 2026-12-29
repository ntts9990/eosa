"""Synthetic report pipeline with six paired cases and two declared repeats."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from html import unescape
from pathlib import Path
from typing import Any, cast

import pytest
from _comparison_inputs import make_ledger, paired_input
from _gate_option import GATE
from _repo_paths import repo_root
from eosa_core.canonical import content_digest
from test_cli_statistics_cost import cost_declaration, cost_inventory
from test_statistics_decision_rules import Bench, Pair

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
    synthesis = _synth(run, tmp_path, ledger, *GATE, _policy(tmp_path))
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
        run, tmp_path, primary, "--ledger", alternate, *GATE, _policy(tmp_path, multi=True)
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


NO_REFUSAL = "No refusal and no missing method result is recorded."
PARTIAL = "This number does not describe all planned cases."
DOWNGRADED = (
    "eosa also accepts a synthesis that somebody changed, if its digest was calculated again."
)


def _reports(run: Runner, tmp: Path, *ledgers: Path, extra: tuple[str | Path, ...] = ()) -> str:
    """Render the last synthesis of `Bench` in both formats, and return the Markdown text."""
    selection, synthesis = (tmp / f"report-{name}.json" for name in ("selection", "synthesis"))
    chosen = [part for path in ledgers or (tmp / "ledger.json",) for part in ("--ledger", path)]
    base = ("render-report", "--selection", selection, "--synthesis", synthesis, *chosen, *extra)
    texts: list[str] = []
    for fmt in ("md", "html"):
        code, out, err = run(*base, "--format", fmt)
        assert (code, err) == (0, ""), err
        texts.append(out)
    markdown, html = texts
    lines = [unescape(line[2:]) for line in markdown.splitlines() if line.startswith("- ")]
    shown = [unescape(line[3:-4]) for line in html.splitlines() if line.startswith("<p>")]
    assert lines == shown
    return unescape(markdown)


def _stratum_rate(
    tmp: Path, capsys: pytest.CaptureFixture[str], stratum: str | None, *,
    asserted: bool = True, missing: bool = False, size: int = 2,
) -> str:
    """Count forty cases in groups of `size`. Ten cases of the second stratum fail."""
    dependence = "independent" if size == 1 else "clustered"
    bench = Bench(tmp, capsys)
    first_pair: Pair = (1, None) if missing else (1, 1)
    pairs = [first_pair, *[(1, 1)] * 19, *[(1, 0)] * 10, *[(1, 1)] * 10]
    source = bench.pairs_v2(pairs)
    clusters = [range(start, start + size) for start in range(0, 40, size)]
    first = "known_good" if stratum in (None, "known_bad") else stratum
    strata = {first: range(20), "known_bad": range(20, 40)}
    groups = bench.groups(source, clusters, strata)
    rate = bench.run(
        "rate.json", "statistics-rare", "--input", source, "--groups", groups,
        "--policy", bench.write("rate-policy.json", {
            "schema": "rare_violation_policy.v2", "arm": "candidate", "violation_value": 0,
            "confidence": 0.95, "stratum": stratum, "dependence": dependence,
            "independent_clusters": asserted and size > 1,
        }),
    )
    declaration = bench.declaration(
        pairs, "violation_rate", dependence=dependence,
        clusters=len(clusters) if size > 1 else None,
        strata=dict.fromkeys(strata, 20),
    )
    return bench.synthesis(bench.ledger(declaration, rate), limit=2)[1]


def test_a_rate_for_one_stratum_does_not_look_like_the_rate_of_all_cases(
    run: Runner, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    summary = _stratum_rate(tmp_path, capsys, "known_good")
    result = _section(_reports(run, tmp_path), 4)
    assert "Candidate: observed failures 0" in result
    for shown, upper in ((summary, "25.8866%"), (result, "25.886555%")):
        assert f"Counted stratum: known_good. {PARTIAL}" in shown
        assert (
            f"Upper limit of the any-violation cluster prevalence: {upper} "
            f"(needs independent clusters and no blank). With blanks as violations: {upper}."
        ) in shown
    summary = _stratum_rate(tmp_path, capsys, None)
    result = _section(_reports(run, tmp_path), 4)
    assert "Candidate: observed failures 10" in result
    for shown in (summary, result):
        assert "needs independent clusters" in shown
        assert "Counted stratum" not in shown and PARTIAL not in shown


@pytest.mark.parametrize("asserted", (True, False))
def test_an_upper_limit_that_a_grouped_rate_cannot_give_is_not_hidden(
    run: Runner, tmp_path: Path, capsys: pytest.CaptureFixture[str], asserted: bool
) -> None:
    summary = _stratum_rate(tmp_path, capsys, "known_good", asserted=asserted, missing=True)
    result = _section(_reports(run, tmp_path), 4)
    for shown, absent, upper in (
        (summary, "unavailable", "39.4163%"), (result, "not measured", "39.416330%")
    ):
        assert (
            f"cluster prevalence: {absent} (needs independent clusters and no blank). "
            f"With blanks as violations: {upper if asserted else absent}."
        ) in shown


def test_a_rate_of_independent_cases_names_that_independence(
    run: Runner, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    summary = _stratum_rate(tmp_path, capsys, "known_good", size=1)
    result = _section(_reports(run, tmp_path), 4)
    for shown, upper in ((summary, "13.9108%"), (result, "13.910834%")):
        assert (
            f"Upper limit of the case violation rate: {upper} "
            f"(needs independent cases and no blank). "
            f"With blanks as violations: {upper}."
        ) in shown
        assert "independent clusters" not in shown


def test_a_private_stratum_name_stays_out_of_the_shared_report(
    run: Runner, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    name = "private-customer\nviolation_rate: fine"
    summary = _stratum_rate(tmp_path, capsys, name)
    assert "Counted stratum: 'private-customer\\nviolation_rate: fine'." in summary
    report = _reports(run, tmp_path)
    digest = content_digest(name)
    assert f"Counted stratum: {digest}. {PARTIAL}" in _section(report, 4)
    assert "private-customer" not in report
    labels = _save(tmp_path / "labels.json", {digest: "Local name"})
    report = _reports(run, tmp_path, extra=("--local", "--labels", labels))
    assert f"Counted stratum: {digest} (Local name). {PARTIAL}" in _section(report, 4)


def test_the_report_says_if_a_trusted_digest_was_given(
    run: Runner, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A changed synthesis with a new digest passes without the trusted digest only."""
    Bench(tmp_path, capsys).compare([(1, 0)] * 20 + [(1, 1)] * 22, 0.1)
    path = tmp_path / "report-synthesis.json"
    trusted = _sha(path)
    limits = _section(_reports(run, tmp_path), 9)
    assert "No trusted digest of the synthesis file was given." in limits
    assert DOWNGRADED in limits
    limits = _section(_reports(run, tmp_path, extra=("--synthesis-sha256", trusted)), 9)
    assert "The synthesis file has the trusted digest that was given." in limits
    assert DOWNGRADED not in limits

    changed = _load(path)
    changed |= {
        "conclusion": "needs_human_review", "reasons": ["HUMAN_DECISION_REQUIRED"],
        "evidence_state": "criteria_met",
    }
    changed["goals"][0] |= {"finding": "no_harm_found", "codes": []}
    seal = changed["report_binding"]
    del seal["content_digest"]
    seal["content_digest"] = content_digest(changed)
    _save(path, changed)
    assert DOWNGRADED in _section(_reports(run, tmp_path), 9)
    code, out, err = run(
        "render-report", "--selection", tmp_path / "report-selection.json", "--synthesis", path,
        "--ledger", tmp_path / "ledger.json", "--synthesis-sha256", trusted, "--format", "md",
    )
    assert code == ERROR_EXIT and not out and "REPORT_SYNTHESIS_FILE_MISMATCH" in err


def test_the_report_gives_the_reason_of_a_descriptive_cost_result(
    run: Runner, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bench = Bench(tmp_path, capsys)
    inventory = bench.write("runs.json", cost_inventory() | {"fixed_sample": False})
    cost = bench.run("cost.json", "statistics-cost", "--input", inventory)
    ledger = bench.ledger(bench.write("declaration.json", cost_declaration()), cost)
    limit = {
        "arm": "candidate", "endpoint": "completion", "clock_scope": "start_to_endpoint",
        "max_median_elapsed_ms": 1000, "max_human_touches": None,
    }
    policy = {"schema": "statistics_synthesis_policy.v2", "cost_time": limit}
    bench.views(ledger, bench.write("policy.json", policy))
    assert (
        "compare_versions.cost_time_summary.v1: The result only describes the runs "
        "(descriptive_only). Reason: inference_assumptions_unasserted."
    ) in _section(_reports(run, tmp_path), 8)


def test_a_report_without_a_refusal_says_so(
    run: Runner, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bench = Bench(tmp_path, capsys)
    pairs = [(1, 1)] * 12
    bench.compare(pairs, 0.1)
    assert _section(_reports(run, tmp_path), 8).strip().splitlines()[2:] == [f"- {NO_REFUSAL}"]
    bench.synthesis(bench.ledger(bench.declaration(pairs, "compare_versions")), margin=0.1)
    refused = _section(_reports(run, tmp_path), 8)
    assert NO_REFUSAL not in refused and "result_not_supplied" in refused


@pytest.mark.parametrize("primary", (1, 2))
@pytest.mark.parametrize("family", (True, False))
def test_each_analysis_choice_keeps_its_number(
    run: Runner, tmp_path: Path, capsys: pytest.CaptureFixture[str], primary: int, family: bool
) -> None:
    """Only the second choice has a result that nobody supplied."""
    ledgers: list[Path] = []
    for name in ("first", "second"):
        folder = tmp_path / name
        folder.mkdir()
        bench = Bench(folder, capsys)
        bench.compare([(1, 1)] * 12, 0.1)
        if name == "second":
            bench.ledger(str(folder / "declaration.json"), str(folder / "bounds.json"))
        ledgers.append(folder / "ledger.json")
    names = ["private_a", "private_b"]
    rule = "compare_versions.paired_common.v1"
    policy = _save(tmp_path / "policy.json", {
        "schema": "statistics_synthesis_policy.v1",
        "compare_versions": {"harm_margin": 0.1}, "violation_rate": None,
        "multiverse": {"primary": names[primary - 1], "choices": names},
        "test_family": [{"choice": name, "rule": rule} for name in names] if family else None,
    })
    _command_file(
        run, tmp_path / "report-synthesis.json", "statistics-ledger",
        "--ledger", ledgers[0], "--ledger", ledgers[1], *GATE, policy, "--report-ready",
    )
    _save(tmp_path / "report-selection.json", _load(ledgers[primary - 1])["selection"])
    report = _reports(run, tmp_path, *ledgers)
    note = f"Values without a choice number are from analysis choice {primary}, the primary choice."
    assert [n for n in range(13) if note in _section(f"{report}\n", n)] == [2, 3, 4, 7]
    assert _section(report, 8).strip().splitlines()[2:] == [
        f"- Analysis choice 1. {NO_REFUSAL}",
        f"- Analysis choice 2. {rule}: Not measured. Reason: result_not_supplied.",
    ]
    assert ("`multiplicity`" in _section(report, 4)) == family
    assert "private_" not in report


@pytest.mark.parametrize("with_results", (True, False))
def test_a_pair_file_binds_to_a_locked_declaration_with_blanks(
    run: Runner, tmp_path: Path, with_results: bool
) -> None:
    """Without a result that counts the cohort, the pair file is the one source of the counts."""
    folder = tmp_path / "inputs"
    selection, ledger, common = _ledger(run, folder, missing=True)
    pair = _standalone_pair(run, tmp_path, common)
    locked = _load(folder / "declaration.json")
    locked["counts"].update(complete_cases=6, unavailable_slots=0)
    declaration = _save(folder / "declaration.json", locked)
    _command_file(run, selection, "statistics-select", "--input", declaration)
    supplied = ("--result", folder / "bounds.json") if with_results else ()
    _command_file(run, ledger, "statistics-ledger", "--declaration", declaration, *supplied)
    synthesis = _synth(run, tmp_path, ledger, "--pair-binary", pair)
    code, out, err = run(
        "render-report", "--selection", selection, "--ledger", ledger, "--synthesis", synthesis,
        "--pair-binary", pair, "--format", "md",
    )
    assert (code, err) == (0, ""), err
    assert ("Complete cases: 6 declared, 5 counted." in out) == with_results
    alone = (
        "Counted by the standalone paired accounting: 5 complete pairs and 1 unavailable "
        "primary slots."
    )
    assert (alone in out) != with_results


def test_a_pair_file_must_have_the_counts_of_the_results(run: Runner, tmp_path: Path) -> None:
    """The ledger counts all outcomes, so a pair file with a blank is another run."""
    _, ledger, _ = _ledger(run, tmp_path / "whole")
    _, _, common = _ledger(run, tmp_path / "blank", missing=True)
    pair = _standalone_pair(run, tmp_path, common)
    code, _, err = run(
        "statistics-ledger", "--ledger", ledger, "--report-ready", "--pair-binary", pair, "--json"
    )
    assert code == ERROR_EXIT and "REPORT_PAIR_POPULATION_MISMATCH" in err


@pytest.mark.parametrize("sizes", [None, [2, 2]], ids=["cases", "groups"])
def test_pair_population_integer_bounds(
    run: Runner, tmp_path: Path, sizes: list[int] | None
) -> None:
    cases = [("pass", "pass")] * 4
    if sizes is None:
        cases[0] = ("pass", "fail")
    ledger = make_ledger(tmp_path, paired_input(cases), sizes)
    document = _load(ledger)
    assert document["schema"] == "statistics_ledger.v9"
    selection = _save(tmp_path / "selection.json", document["selection"])
    pair = _standalone_pair(run, tmp_path, tmp_path / "input.json")
    evidence = _load(pair)
    slots = evidence["accounting"]["primary_repeat_zero"]
    fields = ("planned", "observed_one", "observed_zero")
    for field in fields:
        slots[field] = float(slots[field])
    _save(pair, evidence)
    synthesis = _synth(run, tmp_path, ledger, "--pair-binary", pair)
    render = (
        "render-report", "--ledger", ledger, "--selection", selection,
        "--synthesis", synthesis, "--format", "md", "--pair-binary", pair,
    )
    assert run(*render)[0] == 0
    bind = (
        "statistics-ledger", "--ledger", ledger, "--report-ready", "--pair-binary", pair, "--json",
    )
    for field in fields:
        for value in (2**53, float(2**53), 1e16):
            evidence["accounting"]["primary_repeat_zero"] = slots | {field: value}
            _save(pair, evidence)
            for command in (bind, render):
                code, out, err = run(*command)
                assert (code, out) == (ERROR_EXIT, "")
                error = json.loads(err.removeprefix("Evidence command could not complete: "))
                assert (error["code"], error["reason"], error["next_action"]) == (
                    "INPUT_BINDING_MISMATCH", "REPORT_PAIR_POPULATION_MISMATCH",
                    "CORRECT_INPUT_BINDING",
                ), (command[0], field, value)
