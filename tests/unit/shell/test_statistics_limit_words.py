"""Words of a conclusion that must agree with the recorded evidence.

A registered limit compares one count or interval with a number, so its findings do not
say "harm". A review conclusion says if the criteria are met or the evidence is too weak.
All outcomes are synthetic.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any, cast

import pytest
from _gate_option import GATE
from _repo_paths import repo_root
from eosa_core.canonical import content_digest
from jsonschema import Draft202012Validator
from test_cli_statistics_cost import cost_declaration, cost_inventory
from test_cli_statistics_design import report_from_ledger
from test_statistics_decision_rules import ERROR_EXIT, REVIEW, Bench, Pair, cost_views

from eosa.cli.main import main
from eosa.cli.statistics_summary import MAX_PAIRED_CASES, REASON_TEXT
from eosa.instrument.evidence import statistics_synthesis
from eosa.instrument.evidence.common_paired import MAX_WORK, MIN_REPLICATES
from eosa.instrument.evidence.statistics_synthesis import (
    FAILED_FINDINGS,
    MET_FINDINGS,
    REJECT_REASONS,
    REVIEW_REASONS,
    synthesize,
)
from eosa.instrument.service.rare_violation import exact_upper_limit

ROOT = repo_root(Path(__file__).resolve())
EARLIER = ROOT / "tests/fixtures/statistics-ledger-earlier"
GOALS = ("compare_versions", "violation_rate")
Outcome = tuple[str, str, list[str]]
EXCEEDED: Outcome = ("reject", "limit_exceeded", ["VIOLATIONS_ABOVE_LIMIT"])
WITHIN: Outcome = (REVIEW, "limit_not_exceeded", [])
NO_TEST: Outcome = (REVIEW, "undetermined", ["LIMIT_CANNOT_BE_EXCEEDED"])
CAN_FLIP: Outcome = (REVIEW, "undetermined", ["MISSINGNESS_CAN_FLIP"])
GAP = "The policy registers a criterion for a goal that the declaration does not have."
COUNT_NOTE = (
    "Counted outcome value: 0. This is a limit on the count, not evidence about the rate. "
    "eosa does not test the difference of the two counts."
)
PERSON = "Every registered criterion is met. A person makes the decision now."
WEAK = "The evidence does not decide at least one registered criterion."
STRONG_WORDS = ("approv", "safe", "harm", "worse", "proved", "verified")


@pytest.fixture
def bench(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> Bench:
    return Bench(tmp_path, capsys)


class Views:
    """One synthesis with the three texts that show it."""

    def __init__(self, report: dict[str, Any], summary: str, markdown: str, html: str) -> None:
        self.report = report
        self.summary = summary
        self.texts = (summary, markdown, html)

    def goal(self, name: str) -> dict[str, Any]:
        return next(row for row in self.report["goals"] if row["goal"] == name)

    def outcome(self, name: str) -> tuple[str, str, list[str]]:
        row = self.goal(name)
        return self.report["conclusion"], row["finding"], row["codes"]

    def shows(self, sentence: str) -> bool:
        return all(sentence in text for text in self.texts)

    def hides(self, sentence: str) -> bool:
        return not any(sentence in text for text in self.texts)


def _views(bench: Bench, ledger: str, *options: str) -> Views:
    report, markdown = report_from_ledger(ledger, bench.capsys, *options)
    folder = Path(ledger).parent
    assert main([
        "render-report", "--selection", str(folder / "report-selection.json"),
        "--synthesis", str(folder / "report-synthesis.json"), "--ledger", ledger,
        "--format", "html",
    ]) == 0
    html = bench.capsys.readouterr().out
    assert main(["statistics-ledger", "--ledger", ledger, *options, "--view", "summary"]) == 0
    return Views(report, bench.capsys.readouterr().out, markdown, html)


def _ledger(  # noqa: PLR0913 - one synthetic cohort with its independent choices
    bench: Bench, pairs: Sequence[Pair], goals: Sequence[str] = GOALS, *,
    arm: str = "candidate", violation_value: int = 0, replicates: str = "200",
) -> str:
    """Run each selected method on one cohort and record the results in one ledger."""
    source = bench.pairs(pairs)
    declaration = bench.declaration(pairs, goals[0])
    document = bench.load(declaration)
    bench.write("declaration.json", document | {"goals": list(goals)})
    results: list[str] = []
    if "compare_versions" in goals:
        policy = bench.write("policy.json", bench.paired_policy(
            source, *(("--sign-iterations", replicates) if len(pairs) > 20 else ())  # noqa: PLR2004
        ))
        results += [
            bench.run("paired.json", "statistics-paired", "--input", source, "--policy", policy),
            bench.run("bounds.json", "statistics-bounds", "--input", source),
        ]
    if "violation_rate" in goals:
        rare = bench.write("rare-policy.json", {
            "schema": "rare_violation_policy.v1", "arm": arm,
            "violation_value": violation_value, "confidence": 0.95, "independent_units": True,
        })
        results.append(
            bench.run("rare.json", "statistics-rare", "--input", source, "--policy", rare)
        )
    return bench.ledger(declaration, *results)


def _policy(bench: Bench, margin: float | None, limit: int | None) -> tuple[str, str, str]:
    return "--for-self-improvement-gate", "--policy", bench.write("synthesis-policy.json", {
        "schema": "statistics_synthesis_policy.v1",
        "compare_versions": None if margin is None else {"harm_margin": margin},
        "violation_rate": None if limit is None else {"max_violations": limit},
    })


def _decide(  # noqa: PLR0913 - one synthetic cohort with its independent choices
    bench: Bench, pairs: Sequence[Pair], goals: Sequence[str] = GOALS, *,
    margin: float | None = None, limit: int | None = None, arm: str = "candidate",
    violation_value: int = 0,
) -> Views:
    ledger = _ledger(bench, pairs, goals, arm=arm, violation_value=violation_value)
    return _views(bench, ledger, *_policy(bench, margin, limit))


def _arm(views: Views, arm: str) -> tuple[int, int] | None:
    counts = views.goal("violation_rate")["limit_counts"][arm]
    if counts is None:
        return None
    return counts["observed_violations"], counts["unavailable_opportunities"]


@pytest.mark.parametrize(
    "pairs, cells",
    (
        ([(1, 1)] * 3 + [(0, 0)] * 3, "Both failed: 3. Both passed: 3."),
        ([(1, 1)] * 6, "Both failed: 0. Both passed: 6."),
        ([(0, 0)] * 6, "Both failed: 6. Both passed: 0."),
    ),
)
def test_pairs_without_a_change_show_the_counts_of_both_arms(
    bench: Bench, pairs: Sequence[Pair], cells: str
) -> None:
    """A difference of zero must not look like six passes."""
    views = _decide(bench, pairs, ("compare_versions",), margin=0.0)
    assert views.outcome("compare_versions") == (
        REVIEW, "undetermined", ["INSUFFICIENT_INDEPENDENT_UNITS"]
    )
    assert views.report["evidence_state"] == "evidence_insufficient"
    sentence = f"Fail to pass: 0. Pass to fail: 0. {cells}"
    assert views.shows(sentence)
    assert views.summary.startswith(f"Synthesis: needs_human_review. {WEAK}\n")
    assert views.shows(f"needs_human_review. {WEAK}")
    paired = [
        "statistics-paired", "--input", str(bench.root / "input.json"),
        "--policy", str(bench.root / "policy.json"), "--view", "summary",
    ]
    assert main(paired) == 0
    assert sentence in bench.capsys.readouterr().out
    values = views.report["methods"][0]["values"]
    assert (values["fail_fail_cases"], values["pass_pass_cases"]) == (
        sum(pair == (0, 0) for pair in pairs), sum(pair == (1, 1) for pair in pairs),
    )


def test_a_smallest_number_of_units_names_the_limit_of_the_paired_command(bench: Bench) -> None:
    """A number of units above the cases that the paired command accepts says so."""
    views = _decide(bench, [(1, 1)] * 6, ("compare_versions",), margin=0.0005)
    limit = "(statistics-paired accepts at most 7812 cases)"
    assert views.shows(f"needs at least 8775 units {limit} if no case changes")
    assert views.shows("No harm found needs at least 7 units if every case changes")
    work = MIN_REPLICATES + MIN_REPLICATES
    assert MAX_PAIRED_CASES * work <= MAX_WORK < (MAX_PAIRED_CASES + 1) * work


def test_a_paired_result_that_was_not_measured_shows_no_counts_of_both_arms(bench: Bench) -> None:
    """Five complete pairs are not the planned cohort. The reasons of the gaps are shown."""
    pairs: Sequence[Pair] = [(0, 0)] * 3 + [(1, 1)] * 2 + [(1, None)]
    views = _decide(bench, pairs, ("compare_versions",), margin=0.1)
    assert views.report["methods"][0]["result_state"] == "not_measured"
    assert views.hides("Both failed") and views.hides("Both passed")
    assert views.shows("Unavailable outcomes by reason: infra 1.")
    assert views.report["methods"][0]["values"]["unavailable_by_reason"] == [
        {"source_status": "missing", "reason": "infra", "count": 1}
    ]
    paired = [
        "statistics-paired", "--input", str(bench.root / "input.json"),
        "--policy", str(bench.root / "policy.json"), "--view", "summary",
    ]
    assert main(paired) == 0
    shown = bench.capsys.readouterr().out
    assert "Both" not in shown and "Unavailable outcomes by reason: infra 1." in shown


@pytest.mark.parametrize(
    "pairs, candidate, baseline",
    (
        # The two versions fail the same three cases.
        ([(0, 0)] * 3 + [(1, 1)] * 3, 3, 3),
        # The baseline fails each case, and the candidate fails three.
        ([(0, 0)] * 3 + [(0, 1)] * 17, 3, 20),
    ),
)
def test_a_count_above_the_limit_is_not_called_harm(
    bench: Bench, pairs: Sequence[Pair], candidate: int, baseline: int
) -> None:
    views = _decide(bench, pairs, limit=1)
    assert views.outcome("violation_rate") == EXCEEDED
    assert views.report["reasons"] == ["VIOLATIONS_ABOVE_LIMIT"]
    assert views.report["evidence_state"] == "criteria_not_met"
    assert (_arm(views, "candidate"), _arm(views, "baseline")) == ((candidate, 0), (baseline, 0))
    assert views.goal("violation_rate")["limit_counts"]["baseline_source"] == "paired_result"
    assert views.shows(
        f"Limit exceeded. Candidate: {candidate}. Baseline: {baseline}. Registered limit: 1. "
        f"Planned cases: {len(pairs)}. {COUNT_NOTE}"
    )
    assert views.summary.startswith(
        "Synthesis: reject. At least one registered criterion is not met. "
        "Failed: violation_rate (above the limit)."
    )
    assert "violation_rate: above the limit (max_violations)" in views.summary
    assert views.shows("The observed violations of the candidate are above the limit")
    row = views.goal("violation_rate")
    for shown in (json.dumps(row), *(_goal_lines(text) for text in views.texts)):
        assert not [word for word in ("harm", "worse") if word in shown.lower()]


def _goal_lines(text: str) -> str:
    """Keep the lines that state the violation goal or the reasons of the conclusion."""
    keep = ("violation_rate:", "Limit ", "VIOLATIONS_ABOVE_LIMIT", "No finding on the limit")
    return "\n".join(line for line in text.splitlines() if any(part in line for part in keep))


@pytest.mark.parametrize(
    "failed, limit, expected",
    (
        (1, 1, WITHIN),
        (2, 1, EXCEEDED),
        (0, 0, WITHIN),
        (1, 0, EXCEEDED),
    ),
)
def test_the_limit_itself_is_not_exceeded(
    bench: Bench, failed: int, limit: int, expected: tuple[str, str, list[str]]
) -> None:
    pairs: Sequence[Pair] = [(1, 0)] * failed + [(1, 1)] * (6 - failed)
    views = _decide(bench, pairs, ("violation_rate",), limit=limit)
    assert views.outcome("violation_rate") == expected
    head = "Limit exceeded." if expected == EXCEEDED else "Limit not exceeded."
    assert views.shows(
        f"{head} Candidate: {failed}. Baseline: not in the ledger. Registered limit: {limit}. "
        f"Planned cases: 6. {COUNT_NOTE}"
    )
    assert _arm(views, "baseline") is None
    assert views.goal("violation_rate")["limit_counts"]["baseline_source"] is None


def test_a_count_within_the_limit_says_nothing_about_the_rate(bench: Bench) -> None:
    """One violation in two cases is within a limit of one. The rate can be 97%."""
    views = _decide(bench, [(1, 0), (1, 1)], ("violation_rate",), limit=1)
    assert views.outcome("violation_rate") == WITHIN
    assert views.report["evidence_state"] == "criteria_met"
    counts = views.goal("violation_rate")["limit_counts"]
    assert counts["planned_opportunities"] == 2  # noqa: PLR2004
    assert counts["rate_upper_limit"] == pytest.approx(0.974679, abs=1e-6)
    assert views.shows(
        "Limit not exceeded. Candidate: 1. Baseline: not in the ledger. Registered limit: 1. "
        f"Planned cases: 2. {COUNT_NOTE} "
        "95.0000% one-sided upper limit of the candidate violation rate: 97.4679%."
    )
    assert views.shows(
        f"needs_human_review. {PERSON} Met: violation_rate (not above the limit, 2 planned cases)."
    )
    for text in views.texts:
        assert not [word for word in STRONG_WORDS if word in _goal_lines(text).lower()]


def test_missing_outcomes_that_can_pass_the_limit_give_no_finding(bench: Bench) -> None:
    pairs: Sequence[Pair] = [(1, 0)] + [(1, 1)] * 3 + [(1, None), (None, None)]
    views = _decide(bench, pairs, margin=0.1, limit=1)
    assert views.outcome("violation_rate") == (REVIEW, "undetermined", ["MISSINGNESS_CAN_FLIP"])
    assert views.report["evidence_state"] == "evidence_insufficient"
    assert (_arm(views, "candidate"), _arm(views, "baseline")) == ((1, 2), (0, 1))
    assert views.shows(
        "No finding on the limit. Candidate: 1 (unavailable outcomes: 2). "
        "Baseline: 0 (unavailable outcomes: 1). Registered limit: 1. Planned cases: 6."
    )
    assert views.shows("Unavailable outcomes by reason: infra 3.")
    assert views.shows(f"needs_human_review. {WEAK}")


@pytest.mark.parametrize(
    "pairs, expected",
    (
        # Two observed violations are above the limit for each value of the missing outcome.
        ([(1, 0)] * 2 + [(1, 1)] * 3 + [(1, None)], EXCEEDED),
        # One observed violation and no gap: the worst case is at the limit.
        ([(1, 0)] + [(1, 1)] * 4 + [(None, 1)], WITHIN),
    ),
)
def test_missing_outcomes_keep_the_rule_of_the_worst_case(
    bench: Bench, pairs: Sequence[Pair], expected: tuple[str, str, list[str]]
) -> None:
    views = _decide(bench, pairs, ("violation_rate",), limit=1)
    assert views.outcome("violation_rate") == expected


def test_met_criteria_leave_the_decision_to_a_person(bench: Bench) -> None:
    pairs: Sequence[Pair] = [(0, 1)] * 20 + [(0, 0)]
    views = _decide(bench, pairs, margin=0.1, limit=1)
    assert views.outcome("compare_versions") == (REVIEW, "no_harm_found", [])
    assert views.outcome("violation_rate") == WITHIN
    assert views.report["evidence_state"] == "criteria_met"
    assert views.report["reasons"] == ["HUMAN_DECISION_REQUIRED"]
    sentence = (
        f"needs_human_review. {PERSON} Met: compare_versions "
        "(no harm found under the registered criterion, 21 planned cases), "
        "violation_rate (not above the limit, 21 planned cases)."
    )
    assert views.summary.startswith(f"Synthesis: {sentence}\n")
    assert views.shows(sentence)
    assert views.hides("Goals without a registered criterion")
    assert _arm(views, "baseline") == (21, 0)
    first = views.summary.splitlines()[0].lower()
    assert "approv" not in first and "safe" not in first
    assert not [word for word in ("approved", "safe") if word in json.dumps(views.report)]


@pytest.mark.parametrize(
    "margin, limit, pairs, state, sentence",
    (
        # One criterion is met, and the other goal has no criterion.
        (None, 1, [(0, 1)] * 20 + [(0, 0)], "criteria_met",
         f"needs_human_review. {PERSON} Met: violation_rate (not above the limit, 21 planned "
         "cases). Goals without a registered criterion: 1 of 2."),
        # One criterion is met, and the evidence does not decide the other.
        (0.1, 1, [(1, 1)] * 6, "evidence_insufficient",
         f"needs_human_review. {WEAK}"),
        # One criterion failed. A criterion that is not decided does not change this.
        (0.1, 1, [(1, 0)] * 2 + [(1, 1)] * 4, "criteria_not_met",
         "reject. At least one registered criterion is not met. "
         "Failed: violation_rate (above the limit)."),
        (None, None, [(1, 0)] * 2 + [(1, 1)] * 4, "no_criterion_registered",
         "needs_human_review. No goal has a registered criterion, so eosa makes no finding."),
    ),
)
def test_the_evidence_state_of_several_goals(  # noqa: PLR0913
    bench: Bench, margin: float | None, limit: int | None, pairs: Sequence[Pair], state: str,
    sentence: str,
) -> None:
    views = _decide(bench, pairs, margin=margin, limit=limit)
    assert views.report["evidence_state"] == state
    assert views.shows(sentence)
    assert views.summary.startswith(f"Synthesis: {sentence}\n")
    if limit is None:
        assert views.goal("violation_rate")["limit_counts"] is None
        assert views.outcome("violation_rate") == (
            REVIEW, "no_criterion", ["NO_CRITERION_REGISTERED"]
        )


def test_a_goal_with_a_criterion_and_without_a_method_is_not_decided(bench: Bench) -> None:
    """Five planned cases are too few for the violation method, so its limit stays open."""
    pairs: Sequence[Pair] = [(1, 1)] * 5
    declaration = bench.declaration(pairs, "violation_rate")
    document = bench.load(declaration)
    document["structure"]["independent_units"] = False
    ledger = bench.ledger(bench.write("declaration.json", document))
    views = _views(bench, ledger, *_policy(bench, None, 1))
    assert views.goal("violation_rate")["criterion"] == "max_violations"
    assert views.outcome("violation_rate") == (
        REVIEW, "no_method_selected", ["NO_METHOD_SELECTED"]
    )
    assert views.report["evidence_state"] == "evidence_insufficient"
    assert views.shows(f"needs_human_review. {WEAK}")


def test_a_policy_criterion_without_its_goal_is_not_met(bench: Bench) -> None:
    """Leaving the violation goal out of the declaration cannot make its limit look met."""
    pairs: Sequence[Pair] = [(0, 1)] * 41 + [(0, 0)]
    views = _decide(bench, pairs, ("compare_versions",), margin=0.1, limit=0)
    assert views.outcome("compare_versions") == (REVIEW, "no_harm_found", [])
    assert views.report["evidence_state"] == "evidence_insufficient"
    assert views.report["reasons"] == ["CRITERION_WITHOUT_GOAL", "HUMAN_DECISION_REQUIRED"]
    assert views.shows(f"needs_human_review. {WEAK} {GAP}")
    assert views.hides(PERSON)
    # Without the unused limit, the same evidence meets each registered criterion.
    met = _views(bench, str(bench.root / "ledger.json"), *_policy(bench, 0.1, None))
    assert met.report["evidence_state"] == "criteria_met"
    assert met.shows(f"needs_human_review. {PERSON}")


def test_the_first_line_separates_harm_from_a_count_above_a_limit(bench: Bench) -> None:
    """Each rejection names its failed criterion in the first line."""
    not_met = "reject. At least one registered criterion is not met."
    worse = "compare_versions (harm found under the registered criterion)"
    above = "violation_rate (above the limit)"
    pairs: Sequence[Pair] = [(1, 0)] * 8
    harm = _decide(bench, pairs, margin=0.1, limit=8)
    assert harm.report["reasons"] == ["HARM_PAIRED_DIFFERENCE_BELOW_MARGIN"]
    assert harm.shows(f"{not_met} Failed: {worse}.")
    assert harm.summary.startswith(f"Synthesis: {not_met} Failed: {worse}.\n")
    ledger = str(bench.root / "ledger.json")
    limit = _views(bench, ledger, *_policy(bench, None, 7))
    assert limit.report["reasons"] == ["VIOLATIONS_ABOVE_LIMIT"]
    assert limit.shows(f"{not_met} Failed: {above}. Goals without a registered criterion: 1 of 2.")
    both = _views(bench, ledger, *_policy(bench, 0.1, 7))
    assert both.shows(f"{not_met} Failed: {worse}, {above}.")


def test_a_goal_without_a_criterion_can_differ_between_analysis_choices(bench: Bench) -> None:
    """One choice selects the violation method and one does not. No limit is registered."""
    ledgers: list[str] = []
    for name, independent in (("first", True), ("second", False)):
        folder = bench.root / name
        folder.mkdir()
        choice = Bench(folder, bench.capsys)
        pairs: Sequence[Pair] = [(1, 0)] * 3 + [(1, 1)] * 3
        if independent:
            ledgers.append(_ledger(choice, pairs, ("violation_rate",)))
            continue
        document = choice.load(choice.declaration(pairs, "violation_rate"))
        document["structure"]["independent_units"] = False
        ledgers.append(choice.ledger(choice.write("declaration.json", document)))
    policy = bench.write("synthesis-policy.json", {
        "schema": "statistics_synthesis_policy.v1", "compare_versions": None,
        "violation_rate": None,
        "multiverse": {"primary": "first", "choices": ["first", "second"]},
    })
    options = [part for ledger in ledgers for part in ("--ledger", ledger)]
    assert main(["statistics-ledger", *options, *GATE, policy, "--json"]) == 0
    report = json.loads(bench.capsys.readouterr().out)
    goal = report["goals"][0]
    assert (goal["criterion"], goal["finding"]) == (None, "undetermined")
    assert goal["codes"][-1] == "MULTIVERSE_UNSTABLE"
    assert report["evidence_state"] == "no_criterion_registered"
    assert main(["statistics-ledger", *options, *GATE, policy, "--view", "summary"]) == 0
    assert bench.capsys.readouterr().out.startswith(
        "Synthesis: needs_human_review. No goal has a registered criterion"
    )


def test_a_violation_result_for_the_baseline_gives_no_finding(bench: Bench) -> None:
    """The operator cannot meet the limit with the counts of the other arm."""
    pairs: Sequence[Pair] = [(1, 0)] * 3 + [(1, 1)] * 3
    views = _decide(bench, pairs, limit=1, arm="baseline")
    assert views.outcome("violation_rate") == (
        REVIEW, "undetermined", ["VIOLATION_ARM_NOT_CANDIDATE"]
    )
    assert views.report["evidence_state"] == "evidence_insufficient"
    assert (_arm(views, "candidate"), _arm(views, "baseline")) == (None, (0, 0))
    assert views.goal("violation_rate")["limit_counts"]["baseline_source"] == "violation_result"
    assert views.shows(
        "No finding on the limit. Candidate: not counted by the violation result. Baseline: 0. "
        "Registered limit: 1. Planned cases: 6."
    )


def test_the_baseline_count_uses_the_violation_value_of_the_policy(bench: Bench) -> None:
    """With the value 1 as the violation, the same cohort gives the other counts."""
    pairs: Sequence[Pair] = [(0, 0)] * 3 + [(0, 1)] * 17
    views = _decide(bench, pairs, limit=1, violation_value=1)
    assert views.goal("violation_rate")["limit_counts"]["violation_value"] == 1
    assert (_arm(views, "candidate"), _arm(views, "baseline")) == ((17, 0), (0, 0))
    assert views.outcome("violation_rate") == EXCEEDED
    assert views.shows("Violation arm: candidate. Violation value: 1.")
    assert views.shows("Planned cases: 20. Counted outcome value: 1. This is a limit")


def test_a_candidate_count_that_the_paired_result_excludes_is_refused(bench: Bench) -> None:
    """A lower count in the violation result cannot pass the limit next to the paired counts."""
    ledger = bench.load(_ledger(bench, [(1, 0)] * 3 + [(1, 1)] * 3))
    rare = next(entry for entry in ledger["entries"] if entry["command"] == "statistics-rare")
    rare["result"]["counts"] |= {"observed_violations": 1, "worst_case_violations": 1}
    rare["result_digest"] = content_digest(rare["result"])
    edited = bench.write("edited.json", ledger)
    status = main(["statistics-ledger", "--ledger", edited, *_policy(bench, None, 1), "--json"])
    assert status == ERROR_EXIT
    assert json.loads(bench.capsys.readouterr().err)["reason"] == "PAIRED_COUNTS_MISMATCH"


@pytest.mark.parametrize(
    "failed, limit, expected",
    ((10_000, 10_000, NO_TEST), (10_000, 9_999, EXCEEDED), (9_999, 9_999, WITHIN)),
)
def test_the_largest_cohort_and_limit_keep_the_rule(
    bench: Bench, failed: int, limit: int, expected: Outcome
) -> None:
    pairs: Sequence[Pair] = [(1, 0)] * failed + [(1, 1)] * (10_000 - failed)
    views = _decide(bench, pairs, ("violation_rate",), limit=limit)
    assert views.outcome("violation_rate") == expected
    assert views.shows(
        f"Candidate: {failed}. Baseline: not in the ledger. Registered limit: {limit}."
    )


def _cost_views(bench: Bench, times: Sequence[int]) -> Views:
    inventory = cost_inventory()
    for run, elapsed in zip(inventory["runs"], times, strict=True):
        reached = {"state": "reached", "elapsed_ms": elapsed}
        run.update(completion=reached, acceptance=reached, run_elapsed_ms=elapsed)
    result = bench.run(
        "cost.json", "statistics-cost", "--input", bench.write("runs.json", inventory)
    )
    ledger = bench.ledger(bench.write("declaration.json", cost_declaration()), result)
    policy = bench.write("cost-policy.json", {
        "schema": "statistics_synthesis_policy.v2",
        "cost_time": {
            "arm": "candidate", "endpoint": "completion", "clock_scope": "start_to_endpoint",
            "max_median_elapsed_ms": 1000, "max_human_touches": None,
        },
    })
    return _views(bench, ledger, *GATE, policy)


@pytest.mark.parametrize(
    "times, expected, state, sentence",
    (
        ((2000, 3000, 4000, 5000, 6000, 7000),
         ("reject", "limit_exceeded", ["COST_TIME_ABOVE_LIMIT"]), "criteria_not_met",
         "Limit exceeded. The elapsed time interval is above its registered limit."),
        ((100, 200, 300, 400, 500, 600), WITHIN, "criteria_met",
         "Limit not exceeded. The elapsed time interval is at or below its registered limit."),
        ((100, 200, 900, 950, 6000, 7000),
         (REVIEW, "undetermined", ["INTERVAL_CROSSES_LIMIT"]), "evidence_insufficient",
         "The interval of a cost or time median contains the registered limit."),
    ),
)
def test_a_cost_limit_has_the_words_of_a_limit(
    bench: Bench, times: Sequence[int], expected: tuple[str, str, list[str]], state: str,
    sentence: str,
) -> None:
    views = _cost_views(bench, times)
    assert views.outcome("compare_versions") == expected
    assert views.report["evidence_state"] == state
    assert sentence in views.texts[1] and sentence in views.texts[2]
    for text in (json.dumps(views.report["goals"]), json.dumps(views.report["reasons"]),
                 *views.texts):
        assert "harm" not in text.lower()


def test_analysis_choices_with_different_limit_findings_give_no_finding(bench: Bench) -> None:
    ledgers: list[str] = []
    for name, failed in (("first", 3), ("second", 1)):
        folder = bench.root / name
        folder.mkdir()
        choice = Bench(folder, bench.capsys)
        pairs: Sequence[Pair] = [(1, 0)] * failed + [(1, 1)] * (6 - failed)
        ledgers.append(_ledger(choice, pairs, ("violation_rate",)))
    policy = bench.write("synthesis-policy.json", {
        "schema": "statistics_synthesis_policy.v1", "compare_versions": None,
        "violation_rate": {"max_violations": 1},
        "multiverse": {"primary": "first", "choices": ["first", "second"]},
    })
    options = [part for ledger in ledgers for part in ("--ledger", ledger)]
    assert main(["statistics-ledger", *options, *GATE, policy, "--json"]) == 0
    report = json.loads(bench.capsys.readouterr().out)
    goal = report["goals"][0]
    assert (report["conclusion"], goal["finding"], goal["codes"]) == (
        REVIEW, "undetermined", ["MULTIVERSE_UNSTABLE"]
    )
    assert report["evidence_state"] == "evidence_insufficient"
    findings = [row["goals"][0]["finding"] for row in report["multiverse"]["choices"]]
    assert findings == ["limit_exceeded", "limit_not_exceeded"]
    assert main(["statistics-ledger", *options, *GATE, policy, "--view", "summary"]) == 0
    summary = bench.capsys.readouterr().out
    assert "No finding on the limit. Candidate: 3. " in summary
    assert "These counts are of the primary choice." in summary
    # The report says it too, in the row of the goal that shows the counts of one choice.
    ready = [*options, *GATE, policy, "--report-ready", "--json"]
    assert main(["statistics-ledger", *ready]) == 0
    synthesis = bench.write("synthesis.json", json.loads(bench.capsys.readouterr().out))
    selection = bench.write("selection.json", bench.load(ledgers[0])["selection"])
    for form in ("md", "html"):
        assert main([
            "render-report", "--selection", selection, "--synthesis", synthesis, *options,
            "--format", form,
        ]) == 0
        (row,) = (
            line for line in bench.capsys.readouterr().out.splitlines()
            if "violation_rate: No finding on the limit. Candidate: 3. " in line
            and "Analysis choice" not in line
        )
        assert "These counts are of the primary choice." in row


def test_the_text_of_each_choice_fits_its_own_counts(bench: Bench) -> None:
    """The limit of 6 tests nothing in the first choice. The second, primary choice fails it."""
    options: list[str] = []
    for name, cases in (("first", 6), ("second", 8)):
        folder = bench.root / name
        folder.mkdir()
        options += ["--ledger", _ledger(
            Bench(folder, bench.capsys), [(1, 0)] * cases, ("violation_rate",)
        )]
    policy = bench.write("synthesis-policy.json", {
        "schema": "statistics_synthesis_policy.v1", "compare_versions": None,
        "violation_rate": {"max_violations": 6},
        "multiverse": {"primary": "second", "choices": ["first", "second"]},
    })
    options += [*GATE, policy]
    note = "These counts are of the primary choice."
    general = "The registered limit is equal to or above the number of planned cases"
    partial = f"In at least one analysis choice, {general[0].lower()}{general[1:]}"
    assert main(["statistics-ledger", *options, "--view", "summary"]) == 0
    summary = bench.capsys.readouterr().out
    assert "Candidate: 8. " in summary and summary.count(note) == 1
    assert f"LIMIT_CANNOT_BE_EXCEEDED: {partial}" in summary and general not in summary
    assert main(["statistics-ledger", *options, "--report-ready", "--json"]) == 0
    synthesis = bench.write("synthesis.json", json.loads(bench.capsys.readouterr().out))
    selection = bench.write("selection.json", bench.load(options[3])["selection"])
    for form in ("md", "html"):
        assert main([
            "render-report", "--selection", selection, "--synthesis", synthesis, *options[:4],
            "--format", form,
        ]) == 0
        lines = bench.capsys.readouterr().out.splitlines()
        (row,) = (line for line in lines if "violation_rate: No finding on the limit." in line
                  and "Analysis choice" not in line)
        assert note in row and partial in row and general not in row
        (first,) = (line for line in lines if "Analysis choice 1. violation_rate: " in line)
        assert "Candidate: 6. " in first and general in first
        (second,) = (line for line in lines if "Analysis choice 2. violation_rate: " in line)
        assert "Limit exceeded. Candidate: 8. " in second and general not in second
        assert note not in first + second


def test_met_choices_show_the_cases_of_the_primary_choice(bench: Bench) -> None:
    """The first line shows one number of cases, so it says which choice has it."""
    options: list[str] = []
    for name, cases in (("first", 6), ("second", 9)):
        folder = bench.root / name
        folder.mkdir()
        options += ["--ledger", _ledger(
            Bench(folder, bench.capsys), [(1, 1)] * cases, ("violation_rate",)
        )]
    policy = bench.write("synthesis-policy.json", {
        "schema": "statistics_synthesis_policy.v1", "compare_versions": None,
        "violation_rate": {"max_violations": 1},
        "multiverse": {"primary": "second", "choices": ["first", "second"]},
    })
    assert main(["statistics-ledger", *options, *GATE, policy, "--view", "summary"]) == 0
    assert bench.capsys.readouterr().out.startswith(
        f"Synthesis: needs_human_review. {PERSON} Met: violation_rate "
        "(not above the limit, 9 planned cases in the primary choice).\n"
    )


ALL_MISSING: Sequence[Pair] = [(1, None)] * 6


@pytest.mark.parametrize(
    "pairs, limit, expected",
    (
        ([(1, 0)] + [(1, 1)] * 5, 5, WITHIN),
        ([(1, 0)] + [(1, 1)] * 5, 6, NO_TEST),
        ([(1, 0)] + [(1, 1)] * 5, 7, NO_TEST),
        ([(1, 0)] + [(1, 1)] * 5, 100, NO_TEST),
        # Each case fails, and the limit permits it.
        ([(1, 0)] * 6, 6, NO_TEST),
        ([(1, 0)] * 6, 5, EXCEEDED),
        ([(1, 0)], 1, NO_TEST),
        # No outcome of the candidate was observed.
        (ALL_MISSING, 5, CAN_FLIP),
        (ALL_MISSING, 6, NO_TEST),
        (ALL_MISSING, 100, NO_TEST),
    ),
)
def test_a_limit_that_no_count_can_exceed_is_not_met(
    bench: Bench, pairs: Sequence[Pair], limit: int, expected: Outcome
) -> None:
    """The side that writes the policy cannot choose a limit that makes the criterion empty."""
    views = _decide(bench, pairs, ("violation_rate",), limit=limit)
    assert views.outcome("violation_rate") == expected
    if expected != NO_TEST:
        return
    assert views.report["evidence_state"] == "evidence_insufficient"
    assert views.report["reasons"] == ["LIMIT_CANNOT_BE_EXCEEDED", "HUMAN_DECISION_REQUIRED"]
    assert views.shows(f"needs_human_review. {WEAK}") and views.hides(PERSON)
    assert views.shows(f"Registered limit: {limit}. Planned cases: {len(pairs)}.")
    assert views.shows("No finding on the limit. Candidate: ")
    assert views.shows(
        "Register a limit below the number of planned cases before the next test."
    )
    # One ledger has one analysis choice, so the words for several choices do not apply.
    assert views.hides("In at least one analysis choice")


ROUTES = ("stratified", "grouped")


def _design_ledger(  # noqa: PLR0913 - one synthetic cohort with its independent choices
    bench: Bench, route: str, pairs: Sequence[Pair], *, arm: str = "candidate",
    stratum: str | None = None, goals: Sequence[str] = GOALS,
) -> str:
    """Record one cohort with two strata of equal size. Only the grouped route has clusters."""
    clustered, half = route == "grouped", len(pairs) // 2
    size = 2 if clustered else 1
    clusters = [range(start, start + size) for start in range(0, len(pairs), size)]
    strata = {"known_bad": range(half, len(pairs)), "known_good": range(half)}
    source = bench.pairs_v2(pairs)
    declaration = bench.declaration(
        pairs, goals[0], dependence="clustered" if clustered else "independent",
        clusters=len(clusters) if clustered else None,
        strata={name: len(cases) for name, cases in strata.items()},
    )
    bench.write("declaration.json", bench.load(declaration) | {"goals": list(goals)})
    groups = bench.groups(source, clusters, strata)
    results: list[str] = []
    if "compare_versions" in goals:
        policy = bench.write("policy.json", bench.paired_policy(source))
        results += [
            bench.run("paired.json", "statistics-paired", "--input", source, "--policy", policy),
            bench.run("bounds.json", "statistics-bounds", "--input", source),
        ]
    rate = bench.write("rate-policy.json", {
        "schema": "rare_violation_policy.v2", "arm": arm, "violation_value": 0,
        "confidence": 0.95, "stratum": stratum, "independent_clusters": clustered,
        "dependence": "clustered" if clustered else "independent",
    })
    results.append(bench.run(
        "rate.json", "statistics-rare", "--input", source, "--groups", groups, "--policy", rate
    ))
    return bench.ledger(declaration, *results)


def _v4_policy(bench: Bench, margin: str | None, limit: int | None) -> tuple[str, ...]:
    path = bench.write("synthesis-policy-v4.json", {
        "schema": "statistics_synthesis_policy.v4", "one_means": "pass",
        "compare_versions": None if margin is None else {
            "harm_margin": margin, "missing_outcomes": "count_against_candidate",
        },
        "violation_rate": None if limit is None else {
            "max_violations": limit, "blanks": "person_decides",
        },
    })
    return ("--policy", path)


@pytest.mark.parametrize("route", ROUTES)
def test_a_grouped_or_stratified_rate_has_the_same_rule_for_the_limit(
    bench: Bench, route: str
) -> None:
    pairs: Sequence[Pair] = [(1, 0)] + [(1, 1)] * 5
    ledger = _design_ledger(bench, route, pairs, goals=("violation_rate",))
    for limit, expected in ((0, EXCEEDED), (5, WITHIN), (6, NO_TEST)):
        views = _views(bench, ledger, *_v4_policy(bench, None, limit))
        assert views.outcome("violation_rate") == expected


def _refused(bench: Bench, ledger: str, **counts: int) -> str | None:
    """Change the recorded counts of the violation result, and give the reason of a refusal."""
    document = bench.load(ledger)
    (entry,) = (row for row in document["entries"] if row["command"] == "statistics-rare")
    entry["result"]["counts"] |= counts
    entry["result_digest"] = content_digest(entry["result"])
    edited = bench.write("edited.json", document)
    status = main(["statistics-ledger", "--ledger", edited, *_policy(bench, None, 1), "--json"])
    streams = bench.capsys.readouterr()
    if status == 0:
        return None
    assert (status, streams.out) == (ERROR_EXIT, "")
    return json.loads(streams.err)["reason"]


def test_a_false_count_next_to_missing_outcomes_is_refused(bench: Bench) -> None:
    """The paired result permits 0 or 1 violations here. The missingness bounds permit only 1."""
    pairs: Sequence[Pair] = [(1, 1)] * 4 + [(None, 0), (1, None)]
    ledger = _ledger(bench, pairs)
    views = _views(bench, ledger, *_policy(bench, None, 1))
    assert views.outcome("violation_rate") == CAN_FLIP
    assert (_arm(views, "candidate"), _arm(views, "baseline")) == ((1, 1), (0, 1))
    false = {"observed_violations": 0, "worst_case_violations": 1}
    assert _refused(bench, ledger, **false) == "PAIRED_COUNTS_MISMATCH"
    # Without the bounds, the ledger has no result that excludes this count.
    document = bench.load(ledger)
    results = [str(bench.root / name) for name in ("paired.json", "rare.json")]
    assert len(document["entries"]) == len(results) + 1
    fewer = bench.ledger(str(bench.root / "declaration.json"), *results)
    assert _refused(bench, fewer, **false) is None


def test_the_count_of_a_stratified_rate_is_compared_with_the_pairs(bench: Bench) -> None:
    ledger = _design_ledger(bench, "stratified", [(1, 0)] * 2 + [(1, 1)] * 2 + [(1, 0), (1, 1)])
    document = bench.load(ledger)
    policy = _v4_policy(bench, None, 1)
    assert main(["statistics-ledger", "--ledger", ledger, *policy, "--json"]) == 0
    bench.capsys.readouterr()
    (entry,) = (row for row in document["entries"] if row["command"] == "statistics-rare")
    entry["result"]["counts"]["candidate"]["observed_failures"] = 1
    entry["result"]["case_rate"]["estimate"] = 1 / 6
    entry["result_digest"] = content_digest(entry["result"])
    edited = bench.write("edited.json", document)
    status = main(["statistics-ledger", "--ledger", edited, *policy, "--json"])
    streams = bench.capsys.readouterr()
    assert (status, streams.out) == (ERROR_EXIT, "")
    assert json.loads(streams.err)["reason"] in {
        "RESULT_OUTCOMES_MISMATCH", "PAIRED_COUNTS_MISMATCH",
    }


def test_the_count_of_one_stratum_is_not_compared_or_shown_as_the_cohort(bench: Bench) -> None:
    """Three violations are in the cohort, and two are in the stratum that the result counts."""
    pairs: Sequence[Pair] = [(1, 0)] * 2 + [(1, 1)] * 2 + [(1, 0), (1, 1)]
    ledger = _design_ledger(bench, "stratified", pairs, stratum="known_good")
    views = _views(bench, ledger, *_v4_policy(bench, None, 2))
    assert views.outcome("violation_rate") == (REVIEW, "undetermined", ["PRECONDITION_FAILED"])
    assert views.goal("violation_rate")["limit_counts"] is None
    assert views.report["evidence_state"] == "evidence_insufficient"
    assert views.hides("Registered limit: 2. Planned cases:")


@pytest.mark.parametrize("route", ("cases", "stratified"))
def test_the_rate_limit_of_the_baseline_is_not_shown_for_the_candidate(
    bench: Bench, route: str
) -> None:
    pairs: Sequence[Pair] = [(1, 0)] * 2 + [(1, 1)] * 4
    shown: dict[str, object] = {}
    for arm in ("baseline", "candidate"):
        ledger = (
            _ledger(bench, pairs, arm=arm) if route == "cases"
            else _design_ledger(bench, route, pairs, arm=arm)
        )
        policy = _policy(bench, None, 2) if route == "cases" else _v4_policy(bench, None, 2)
        views = _views(bench, ledger, *policy)
        shown[arm] = views.goal("violation_rate")["limit_counts"]["rate_upper_limit"]
        sentence = "one-sided upper limit of the candidate violation rate"
        assert views.shows(sentence) if arm == "candidate" else views.hides(sentence)
    assert shown == {"baseline": None, "candidate": pytest.approx(0.728662, abs=1e-6)}


def test_a_margin_without_its_goal_is_not_met(bench: Bench) -> None:
    """Leaving the comparison out of the declaration cannot make its margin look met."""
    views = _decide(bench, [(1, 1)] * 6, ("violation_rate",), margin=0.1, limit=1)
    assert views.outcome("violation_rate") == WITHIN
    assert views.report["evidence_state"] == "evidence_insufficient"
    assert views.report["reasons"] == ["CRITERION_WITHOUT_GOAL", "HUMAN_DECISION_REQUIRED"]
    assert views.shows(f"needs_human_review. {WEAK} {GAP}") and views.hides(PERSON)


@pytest.mark.parametrize(
    "goal, margin, limit, failed",
    (
        ("violation_rate", 0.1, 1, "violation_rate (above the limit)"),
        ("compare_versions", 0.1, 1,
         "compare_versions (harm found under the registered criterion)"),
    ),
)
def test_a_rejection_also_names_a_criterion_without_its_goal(
    bench: Bench, goal: str, margin: float, limit: int, failed: str
) -> None:
    views = _decide(bench, [(1, 0)] * 8, (goal,), margin=margin, limit=limit)
    assert (views.report["conclusion"], views.report["evidence_state"]) == (
        "reject", "criteria_not_met"
    )
    # The contract keeps the reasons of a rejection to the codes of the failed criteria.
    assert "CRITERION_WITHOUT_GOAL" not in views.report["reasons"]
    sentence = f"At least one registered criterion is not met. Failed: {failed}. {GAP}"
    assert views.summary.startswith(f"Synthesis: reject. {sentence}\n")
    assert views.shows(sentence)


def test_one_planned_case_is_visible_in_the_first_line(bench: Bench) -> None:
    views = _decide(bench, [(1, 1)], ("violation_rate",), limit=0)
    assert views.report["evidence_state"] == "criteria_met"
    assert views.summary.startswith(
        f"Synthesis: needs_human_review. {PERSON} "
        "Met: violation_rate (not above the limit, 1 planned case).\n"
    )
    assert views.shows("Met: violation_rate (not above the limit, 1 planned case).")


@pytest.mark.parametrize("margin, shown, finding", (
    (0, "0", "harm_established"), (0.125, "12.5", "undetermined"), (0.9, "90", "no_harm_found"),
))
def test_the_registered_margin_is_next_to_the_finding(
    bench: Bench, margin: float, shown: str, finding: str
) -> None:
    """With a margin of 0.9, a clear loss is still no harm. The reader must see the margin."""
    pairs: Sequence[Pair] = [(1, 0)] * 10 + [(1, 1)] * 10
    views = _decide(bench, pairs, ("compare_versions",), margin=margin)
    assert views.goal("compare_versions")["finding"] == finding
    text = (
        f"Registered margin: {shown} percentage points. "
        "A loss up to this margin is not called harm."
    )
    assert views.shows(text)
    row = next(line for line in views.texts[1].splitlines() if f"({finding})" in line)
    assert text in row
    views = _decide(bench, pairs, ("compare_versions",))
    assert views.hides("Registered margin:")


@pytest.mark.parametrize("arm", ("candidate", "baseline"))
def test_a_cost_criterion_for_the_baseline_arm_is_never_met(bench: Bench, arm: str) -> None:
    """The two arms are far below the limit, so only the arm of the criterion differs."""
    cost_views(bench, cost_inventory(20, paired=True), arm=arm)
    views = _views(
        bench, str(bench.root / "ledger.json"), "--policy", str(bench.root / "cost-policy.json")
    )
    if arm == "candidate":
        assert views.outcome("compare_versions") == WITHIN
        assert views.report["evidence_state"] == "criteria_met"
        assert views.shows(
            f"{PERSON} Met: compare_versions (not above the limit, 20 planned runs)."
        )
        return
    assert views.outcome("compare_versions") == (
        REVIEW, "undetermined", ["COST_ARM_NOT_CANDIDATE"]
    )
    assert views.report["evidence_state"] == "evidence_insufficient"
    assert views.report["reasons"] == ["COST_ARM_NOT_CANDIDATE", "HUMAN_DECISION_REQUIRED"]
    assert views.shows(f"needs_human_review. {WEAK}")
    assert views.hides(PERSON) and views.hides("Met:")


def test_no_finding_says_that_the_candidate_is_better(bench: Bench) -> None:
    """All six cases change from fail to pass. The report must not look like an improvement."""
    views = _decide(bench, [(0, 1)] * 6, margin=0.1, limit=1)
    assert views.report["evidence_state"] == "criteria_met"
    for report in views.texts[1:]:
        assert "No finding of eosa says that the candidate is better." in report


# The cost and time route has its own ledger, so its codes are only in the third schema.
COST_CODES = {
    "COST_TIME_ABOVE_LIMIT", "COST_ARM_NOT_CANDIDATE", "INTERVAL_LEVEL_BELOW_DECISION_LEVEL",
    "INTERVAL_CROSSES_LIMIT",
}
BINARY_CODES = {
    "HARM_PAIRED_DIFFERENCE_BELOW_MARGIN", "VIOLATIONS_ABOVE_LIMIT", "VIOLATION_ARM_NOT_CANDIDATE",
    "INSUFFICIENT_INDEPENDENT_UNITS", "INTERVAL_CROSSES_MARGIN",
    "LIMIT_CANNOT_BE_EXCEEDED", "CRITERION_WITHOUT_GOAL",
}


def test_each_schema_and_each_table_has_the_same_codes() -> None:
    codes = {*REJECT_REASONS, *REVIEW_REASONS}
    assert set(REASON_TEXT) == codes
    blanks = {"VIOLATIONS_AND_BLANKS_ABOVE_LIMIT", "BLANKS_WOULD_EXCEED_LIMIT"}
    # Only a comparison that uses the outcomes of the planned cases has these codes.
    outcomes = {
        "HARM_WITH_BLANKS_BELOW_MARGIN", "MISSING_OUTCOME_REFUSED",
        "STOPPED_BASELINE_CAN_HIDE_HARM", "MARGIN_NOT_MET",
    }
    absent = {
        "v1": COST_CODES | blanks | outcomes,
        "v2": COST_CODES | blanks | outcomes, "v3": BINARY_CODES | blanks | outcomes,
        "v7": COST_CODES | {
            "INSUFFICIENT_INDEPENDENT_UNITS",
            "INTERVAL_CROSSES_MARGIN",
        },
    }
    for version, without in absent.items():
        contract = json.loads(
            (ROOT / f"contracts/statistics_synthesis.{version}.schema.json").read_text()
        )
        reasons, definitions = contract["properties"]["reasons"], contract["$defs"]
        review = definitions["review_reason"]["enum"]
        reject = definitions["reject_reason"]
        assert set(reasons["items"]["enum"]) == codes - without
        assert {*reject.get("enum", [reject.get("const")]), *review} == codes - without
        # A review can have each of its codes at the same time.
        assert reasons["maxItems"] == len(review)
        of_goals = definitions["goal_report"]["properties"]["codes"]["items"]["enum"]
        assert set(of_goals) == codes - without - {
            "CRITERION_WITHOUT_GOAL", "HUMAN_DECISION_REQUIRED"
        }
    ledger = (ROOT / "docs/contract/STATISTICS_LEDGER_V1.md").read_text()
    cost = (ROOT / "docs/contract/STATISTICS_COST_TIME_V1.md").read_text()
    guide = (ROOT / "docs/REPORT_GUIDE.md").read_text()
    for code in codes:
        assert f"| `{code}` |" in guide
        assert f"`{code}`" in (cost if code in COST_CODES else ledger)


def _one_goal(finding: str, criterion: str | None) -> dict[str, Any]:
    """Give the synthesis one goal row with this finding, without a real ledger."""
    code = {
        "harm_established": "HARM_PAIRED_DIFFERENCE_BELOW_MARGIN",
        "harm_with_blanks": "HARM_WITH_BLANKS_BELOW_MARGIN",
        "limit_exceeded": "VIOLATIONS_ABOVE_LIMIT",
        "undetermined": "METHOD_NOT_MEASURED",
        "no_criterion": "NO_CRITERION_REGISTERED",
        "no_method_selected": "NO_METHOD_SELECTED",
    }.get(finding)
    return {
        "goal": "violation_rate", "criterion": criterion, "finding": finding,
        "codes": [] if code is None else [code],
    }


FINDING_CASES = (
    ("harm_established", "harm_margin", "reject", "criteria_not_met"),
    ("harm_with_blanks", "harm_margin", "reject", "criteria_not_met"),
    ("limit_exceeded", "max_violations", "reject", "criteria_not_met"),
    ("no_harm_found", "harm_margin", REVIEW, "criteria_met"),
    ("limit_not_exceeded", "max_violations", REVIEW, "criteria_met"),
    ("undetermined", "max_violations", REVIEW, "evidence_insufficient"),
    ("no_method_selected", "max_violations", REVIEW, "evidence_insufficient"),
    ("no_method_selected", None, REVIEW, "no_criterion_registered"),
    ("no_criterion", None, REVIEW, "no_criterion_registered"),
)


@pytest.mark.parametrize("finding, criterion, conclusion, state", FINDING_CASES)
def test_each_finding_has_one_conclusion_and_one_evidence_state(
    finding: str, criterion: str | None, conclusion: str, state: str
) -> None:
    goal = _one_goal(finding, criterion)
    assert statistics_synthesis.conclude([goal]) == (
        conclusion,
        [*goal["codes"], "HUMAN_DECISION_REQUIRED"] if conclusion == REVIEW else goal["codes"],
        state,
    )


def test_one_table_holds_the_findings_that_reject() -> None:
    """The cases above name each finding, so a changed table fails one named case."""
    assert set(FAILED_FINDINGS) == {"harm_established", "harm_with_blanks", "limit_exceeded"}
    assert {case[0] for case in FINDING_CASES} == (
        set(FAILED_FINDINGS) | MET_FINDINGS | {"undetermined", "no_method_selected", "no_criterion"}
    )
    for schema in ("v1", "v2", "v3", "v7"):
        contract = json.loads(
            (ROOT / f"contracts/statistics_synthesis.{schema}.schema.json").read_text()
        )
        findings = set(contract["$defs"]["goal_report"]["properties"]["finding"]["enum"])
        # The cost and time schema has one goal, and its criterion is a limit.
        harm: set[str] = {"harm_established", "no_harm_found"} if schema == "v3" else set()
        # Only the versions for the outcomes of the planned cases tell the blanks apart.
        blanks: set[str] = set() if schema == "v7" else {"harm_with_blanks"}
        assert findings == {case[0] for case in FINDING_CASES} - harm - blanks


def test_a_ledger_made_before_this_change_gets_the_new_words(bench: Bench) -> None:
    """The ledger format did not change. Its recorded synthesis is from the earlier rules."""
    earlier = json.loads((EARLIER / "synthesis.json").read_text())
    assert [row["finding"] for row in earlier["goals"]] == ["no_harm_found", "harm_established"]
    assert "evidence_state" not in earlier
    views = _views(
        bench, bench.write("ledger.json", json.loads((EARLIER / "ledger.json").read_text())),
        *GATE, str(EARLIER / "synthesis-policy.json"),
    )
    assert views.report["conclusion"] == earlier["conclusion"] == "reject"
    assert views.outcome("violation_rate") == EXCEEDED
    assert views.outcome("compare_versions")[1] == "no_harm_found"
    assert (_arm(views, "candidate"), _arm(views, "baseline")) == ((3, 0), (20, 0))
    assert views.shows("Limit exceeded. Candidate: 3. Baseline: 20. Registered limit: 1.")


def test_a_synthesis_made_before_this_change_is_refused(bench: Bench) -> None:
    """The earlier synthesis has other words, so the reader must not render it."""
    ledger = bench.write("ledger.json", json.loads((EARLIER / "ledger.json").read_text()))
    selection = bench.write("selection.json", bench.load(ledger)["selection"])
    status = main([
        "render-report", "--selection", selection, "--synthesis",
        str(EARLIER / "synthesis.json"), "--ledger", ledger, "--format", "md",
    ])
    streams = bench.capsys.readouterr()
    assert (status, streams.out) == (ERROR_EXIT, "")
    assert '"reason":"SYNTHESIS_MUST_BE_MADE_AGAIN_FROM_LEDGER"' in streams.err
    # The message names no field, because a field that a reader adds would hide the old rules.
    assert "evidence_state" not in streams.err and "expected" not in streams.err


def _valid(validator: Draft202012Validator, instance: object) -> bool:
    return bool(validator.is_valid(cast(Any, instance)))  # pyright: ignore[reportUnknownMemberType]


@pytest.mark.parametrize("field", ("evidence_state", "limit_counts"))
def test_the_contract_requires_the_new_fields(bench: Bench, field: str) -> None:
    views = _decide(bench, [(1, 0)] * 3 + [(1, 1)] * 3, limit=1)
    contract = json.loads((ROOT / "contracts/statistics_synthesis.v1.schema.json").read_text())
    validator = Draft202012Validator(contract)
    report = {key: value for key, value in views.report.items() if key != "report_binding"}
    assert _valid(validator, report)
    if field == "evidence_state":
        del report[field]
    else:
        del report["goals"][1][field]
    assert not _valid(validator, report)
    # The contract binds the two conclusions to their evidence states.
    report = {key: value for key, value in views.report.items() if key != "report_binding"}
    assert not _valid(validator, report | {"evidence_state": "criteria_met"})


def test_the_pure_synthesis_reads_the_counts_from_the_ledger_only(bench: Bench) -> None:
    ledger = bench.load(_ledger(bench, [(0, 0)] * 3 + [(0, 1)] * 17))
    policy = statistics_synthesis.parse_policy(
        {"schema": "statistics_synthesis_policy.v1", "compare_versions": None,
         "violation_rate": {"max_violations": 1}}, "sha256:" + "0" * 64,
    )
    report = synthesize(ledger, "sha256:" + "1" * 64, policy, exact_upper_limit)
    counts = report["goals"][1]["limit_counts"]  # type: ignore[index]
    assert counts == {
        "limit": 1, "violation_value": 0, "planned_opportunities": 20,
        "candidate": {"observed_violations": 3, "unavailable_opportunities": 0},
        "baseline": {"observed_violations": 20, "unavailable_opportunities": 0},
        "baseline_source": "paired_result",
        "rate_upper_limit": counts["rate_upper_limit"], "rate_confidence": 0.95,
    }
