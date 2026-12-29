"""How blanks count against a registered violation limit, as the user chose it.

`expected` is a second calculation. It reads only the raw outcomes and imports nothing of the
calculation in eosa. All outcomes are synthetic.
"""

from __future__ import annotations

import argparse
import functools
import hashlib
import json
from collections.abc import Sequence
from itertools import combinations_with_replacement
from pathlib import Path
from typing import Any, cast

import pytest
from _comparison_inputs import slot
from _repo_paths import repo_root
from test_cli_statistics_design import report_from_ledger
from test_statistics_decision_rules import REVIEW, Bench

from eosa.cli import statistics_input, statistics_rare
from eosa.cli.main import main
from eosa.instrument.evidence.common_paired import ENDPOINT_REASONS
from eosa.instrument.evidence.document_versions import PAIRED_INPUT_V2
from eosa.instrument.evidence.paired_input import ENDPOINT_REASONS_V2, MISSING_REASONS_V2
from eosa.instrument.evidence.statistics_blanks import split_arm
from eosa.instrument.evidence.statistics_selection import parse_declaration
from eosa.instrument.evidence.statistics_synthesis import (
    SuppliedResult,
    build_ledger,
    check_ledger,
    parse_policy_v4,
    synthesize,
)
from eosa.instrument.ingest.schema import packaged_validator
from eosa.instrument.service.rare_violation import exact_upper_limit

ROOT = repo_root(Path(__file__).resolve())
RULES = ("count_as_failures", "person_decides")
SENTENCE = "With the blanks counted, the limit is exceeded."
ERROR_EXIT = 2
SHA = "sha256:" + "1" * 64
# These versions were in no release or retired under COMPARISON_QUESTION_V1.md.
REMOVED = (
    "rare_violation_upper.v2", "rare_violation_upper.v3", "rare_violation_upper.v4",
    "paired_binary_cluster_result.v1", "paired_binary_cluster_result.v2",
    "paired_binary_cluster_report.v1", "paired_binary_cluster_report.v2",
    "statistics_ledger.v8", "statistics_synthesis.v6", "statistics_synthesis_policy.v3",
)
type Cell = int | str
type Document = dict[str, Any]


@pytest.fixture
def bench(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> Bench:
    return Bench(tmp_path, capsys)


def cell(value: Cell) -> Document:
    if isinstance(value, int):
        return {"status": "observed", "value": value, "run": None}
    return slot(value)


def expected(
    cells: Sequence[Cell], limit: int, rule: str, value: int = 0
) -> tuple[str, str, list[str]]:
    """Give the answer from the raw outcomes of the candidate."""
    failed = [c for c in cells if c == value or (value == 0 and c in ENDPOINT_REASONS)]
    blank = [c for c in cells if isinstance(c, str) and c not in failed]
    if len(failed) > limit:
        return "reject", "limit_exceeded", ["VIOLATIONS_ABOVE_LIMIT"]
    if limit >= len(cells):
        return REVIEW, "undetermined", ["LIMIT_CANNOT_BE_EXCEEDED"]
    if len(failed) + len(blank) <= limit:
        return REVIEW, "limit_not_exceeded", []
    if rule == "count_as_failures":
        return "reject", "limit_exceeded", ["VIOLATIONS_AND_BLANKS_ABOVE_LIMIT"]
    return REVIEW, "undetermined", ["MISSINGNESS_CAN_FLIP", "BLANKS_WOULD_EXCEED_LIMIT"]


class Run:
    """Run the public commands on one cohort with a violation limit."""

    def __init__(self, bench: Bench) -> None:
        self.bench = bench
        self.one_means = "pass"

    def source(self, candidate: Sequence[Cell], baseline: Sequence[Cell] | None = None) -> str:
        baseline = [1] * len(candidate) if baseline is None else baseline
        return self.bench.write("input.json", {
            "schema": PAIRED_INPUT_V2, "one_means": self.one_means,
            "mixed_order_kept": None, "source": "eosa",
            "stage": "held_out", "split": "confirm",
            "primary_repeat_index": 0, "additional_repeat_slots_excluded": 0,
            "cases": [
                {"case_id": f"case-{i:03d}", "baseline": cell(b), "candidate": cell(c)}
                for i, (b, c) in enumerate(zip(baseline, candidate, strict=True))
            ],
        })

    def rare(
        self, source: str, *options: str, name: str = "rare.json", **changes: object
    ) -> str:
        """The counted value must be the bad outcome of the input, so set what 1 is there."""
        self.one_means = "bad_event" if changes.get("violation_value") == 1 else "pass"
        document = self.bench.load(source) | {"one_means": self.one_means}
        Path(source).write_text(json.dumps(document))
        policy = self.bench.write("rare-policy.json", {
            "schema": "rare_violation_policy.v1", "arm": "candidate", "violation_value": 0,
            "confidence": 0.95, "independent_units": True,
        } | changes)
        return self.bench.run(
            name, "statistics-rare", "--input", source, "--policy", policy, *options
        )

    def ledger(self, planned: int, *results: str) -> str:
        """Use a declaration without blanks, as the user writes it before the run."""
        declaration = self.bench.declaration([(1, 1)] * planned, "violation_rate")
        return self.bench.ledger(declaration, *results)

    def policy(self, limit: int | None, rule: str | None, **more: object) -> str:
        rate: Document | None = None if limit is None else {"max_violations": limit}
        if rate is not None and rule is not None:
            rate["blanks"] = rule
        return self.bench.write("synthesis-policy.json", {
            "schema": "statistics_synthesis_policy.v4", "one_means": self.one_means,
            "compare_versions": None, "violation_rate": rate,
        } | more)

    def synthesis(self, ledger: str, policy: str) -> Document:
        return self.bench.load(self.bench.run(
            "synthesis.json", "statistics-ledger", "--ledger", ledger, "--policy", policy
        ))

    def refusal(self, *argv: str) -> Document:
        assert main([*argv, "--json"]) == ERROR_EXIT
        streams = self.bench.capsys.readouterr()
        assert not streams.out
        return json.loads(streams.err)

    def texts(self, ledger: str, policy: str) -> dict[str, str]:
        """Return each text view. The report is Markdown and HTML."""
        _, markdown = report_from_ledger(ledger, self.bench.capsys, "--policy", policy)
        folder = Path(ledger).parent
        assert main([
            "render-report", "--selection", str(folder / "report-selection.json"),
            "--synthesis", str(folder / "report-synthesis.json"), "--ledger", ledger,
            "--format", "html",
        ]) == 0
        texts = {"markdown": markdown, "html": self.bench.capsys.readouterr().out}
        for name, options in (("summary", ("--view", "summary")), ("human", ("--human",))):
            assert main([
                "statistics-ledger", "--ledger", ledger, "--policy", policy, *options
            ]) == 0
            texts[name] = self.bench.capsys.readouterr().out
        return texts


@pytest.fixture
def run(bench: Bench) -> Run:
    return Run(bench)


def outcome(report: Document) -> tuple[str, str, list[str]]:
    goal = report["goals"][0]
    return report["conclusion"], goal["finding"], goal["codes"]


TABLE: list[tuple[list[Cell], int, int, str, str]] = [
    # candidate, limit, violation value, conclusion for each of the two choices
    ([0, "infra", "unknown", 1, 1, 1], 1, 0, "reject", REVIEW),
    (["agent_timeout", 1, 1, 1, 1, 1], 0, 0, "reject", "reject"),
    (["infra", 1, 1, 1, 1, 1], 0, 0, "reject", REVIEW),
    ([0, 0, 1, 1, 1, 1], 1, 0, "reject", "reject"),
    ([0, "agent_answer", 1, 1, 1, 1], 1, 0, "reject", "reject"),
    ([0, 1, 1, 1, 1, 1], 1, 0, REVIEW, REVIEW),
    ([0, "infra", 1, 1, 1, 1], 2, 0, REVIEW, REVIEW),
    ([0, "infra", "unknown", 1, 1, 1], 6, 0, REVIEW, REVIEW),
    (["agent_timeout", 0, 0, 0, 0, 0], 0, 1, "reject", REVIEW),
]


@pytest.mark.parametrize("candidate,limit,value,counted,person", TABLE)
def test_the_table_that_was_written_before_the_code(  # noqa: PLR0913 - one table row
    run: Run, candidate: list[Cell], limit: int, value: int, counted: str, person: str
) -> None:
    result = run.rare(run.source(candidate), violation_value=value)
    ledger = run.ledger(len(candidate), result)
    for rule, conclusion in zip(RULES, (counted, person), strict=True):
        policy = run.policy(limit, rule)
        report = run.synthesis(ledger, policy)
        assert report["conclusion"] == conclusion
        assert outcome(report) == expected(candidate, limit, rule, value)
        assert report["schema"] == "statistics_synthesis.v7"
        assert report["policy"]["blanks"] == rule
        digest = hashlib.sha256(Path(policy).read_bytes()).hexdigest()
        assert report["policy"]["file_sha256"] == f"sha256:{digest}"
        assert report["merge_authorized"] is False


def test_the_result_shows_failures_blanks_and_reasons_of_the_two_arms(run: Run) -> None:
    source = run.source(
        [0, "infra", "unknown", "unknown", "agent_timeout", 1],
        [0, 0, "infra", 1, "agent_answer", "agent_budget"],
    )
    ledger = run.ledger(6, run.rare(source))
    counts = run.synthesis(ledger, run.policy(4, RULES[0]))["goals"][0]["limit_counts"]
    assert counts["candidate"] == {
        "observed_failures": 2, "endpoint_failures_counted": 1,
        "endpoint_failures_by_reason": [{"reason": "agent_timeout", "count": 1}],
        "blanks": 3, "blanks_by_reason": [
            {"source_status": "missing", "reason": "infra", "count": 1},
            {"source_status": "missing", "reason": "unknown", "count": 2},
        ],
    }
    baseline = counts["baseline"]
    assert (baseline["observed_failures"], baseline["blanks"]) == (4, 1)
    assert baseline["endpoint_failures_counted"] == 2  # noqa: PLR2004
    assert (counts["blanks_rule"], counts["counted_against_limit"]) == (RULES[0], 5)
    texts = run.texts(ledger, run.policy(4, RULES[0]))
    del texts["human"]  # It shows the two numbers, and then the JSON with the reasons.
    for text in texts.values():
        assert "observed failures 2" in text
        assert "blanks 3 (infra 1, unknown 2)" in text
        assert "blanks 1 (infra 1)" in text


@pytest.mark.parametrize("rule", RULES)
def test_each_text_says_directly_below_the_conclusion_what_the_blanks_do(
    run: Run, rule: str
) -> None:
    ledger = run.ledger(6, run.rare(run.source([0, "infra", "unknown", 1, 1, 1])))
    for name, text in run.texts(ledger, run.policy(1, rule)).items():
        lines = [line for line in text.splitlines() if line.strip()]
        at = next(i for i, line in enumerate(lines) if "Observed failures 1, blanks 2." in line)
        # The HTML has each line of the report in its own element, in the same order.
        assert "reject" in lines[at - 1] or REVIEW in lines[at - 1]
        assert (SENTENCE in text) == (rule == "person_decides"), name
        told = "leaves blanks to a person" if rule == RULES[1] else "counts blanks as failures: 3"
        assert told in lines[at] or name == "html" and told in text


def test_no_blank_sentence_without_blanks_or_with_enough_room(run: Run) -> None:
    for candidate, limit in (([0, 1, 1], 1), ([0, "infra", 1], 2)):
        ledger = run.ledger(3, run.rare(run.source(candidate)))
        for text in run.texts(ledger, run.policy(limit, "person_decides")).values():
            assert SENTENCE not in text


@pytest.mark.parametrize("value", (None, "decide_later", ["count_as_failures"], True, 0))
def test_a_policy_without_a_known_choice_stops_and_explains_the_two_values(
    run: Run, value: object
) -> None:
    ledger = run.ledger(3, run.rare(run.source([0, "infra", 1])))
    policy = run.policy(1, None)
    if value is not None:
        document = run.bench.load(policy)
        document["violation_rate"]["blanks"] = value
        run.bench.write("synthesis-policy.json", document)
    error = run.refusal("statistics-ledger", "--ledger", ledger, "--policy", policy)
    packaged_validator("evidence_error.v3").validate(error)  # pyright: ignore[reportUnknownMemberType]
    assert (error["reason"], error["location"]) == ("BLANKS_RULE_REQUIRED", "/policy")
    choice = error["choice_required"]
    assert choice["path"] == "/violation_rate/blanks"
    assert [row["value"] for row in choice["choices"]] == list(RULES)
    assert all("max_violations" in row["effect"] for row in choice["choices"])
    assert not any(
        word in json.dumps(error).lower() for word in ("recommend", "default", "suggest")
    )


def test_a_policy_without_a_limit_needs_no_choice(run: Run) -> None:
    ledger = run.ledger(3, run.rare(run.source([0, "infra", 1])))
    report = run.synthesis(ledger, run.policy(None, None))
    assert outcome(report) == (REVIEW, "no_criterion", ["NO_CRITERION_REGISTERED"])


CELLS: tuple[Cell, ...] = (0, 1, "agent_timeout", "infra", "unknown")


@pytest.mark.parametrize("value", (0, 1))
def test_each_small_cohort_has_the_expected_answer(
    run: Run, value: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Test each candidate of three planned cases, each limit, and the two choices."""
    # Each contract stays the same during the test, so one check of its own schema is enough.
    cached = functools.cache(packaged_validator)
    monkeypatch.setattr(statistics_rare, "packaged_validator", cached)
    monkeypatch.setattr(statistics_input, "packaged_validator", cached)
    run.rare(run.source([1]), violation_value=value)
    parser = argparse.ArgumentParser()
    statistics_rare.configure(parser)
    declaration = run.bench.load(run.bench.declaration([(1, 1)] * 3, "violation_rate"))
    shape = parse_declaration(declaration)
    policies = {
        (limit, rule): parse_policy_v4(
            run.bench.load(run.policy(limit, rule)), SHA, exact_upper_limit
        )
        for limit in range(4) for rule in RULES
    }
    answers: dict[tuple[tuple[Cell, ...], int, str], tuple[str, str]] = {}
    for candidate in combinations_with_replacement(CELLS, 3):
        result = statistics_rare.produce(parser.parse_args([
            "--input", run.source(candidate),
            "--policy", str(run.bench.root / "rare-policy.json"),
        ]))
        supplied = SuppliedResult("rare_violation_upper.v5", result, SHA)
        ledger = build_ledger(declaration, shape, SHA, [supplied])
        check_ledger(ledger, shape)
        for (limit, rule), policy in policies.items():
            report = cast(Document, synthesize(ledger, SHA, policy, exact_upper_limit))
            assert outcome(report) == expected(candidate, limit, rule, value)
            answers[candidate, limit, rule] = report["conclusion"], report["evidence_state"]
    order = {"criteria_not_met": 0, "evidence_insufficient": 1, "criteria_met": 2}
    for (candidate, limit, rule), (conclusion, state) in answers.items():
        # The choice "count as failures" never gives a better answer.
        if rule == RULES[0]:
            assert order[state] <= order[answers[candidate, limit, RULES[1]][1]]
        # Another reason of a blank changes nothing.
        other = [CELLS[4] if c == CELLS[3] else c for c in candidate]
        assert answers[tuple(sorted(other, key=CELLS.index)), limit, rule] == (conclusion, state)
        # A blank in the place of an observed failure never removes this reject.
        for failure in (value, CELLS[2]) if rule == RULES[0] and conclusion == "reject" else ():
            if failure in candidate:
                blank = list(candidate)
                blank[blank.index(failure)] = "infra"
                changed = tuple(sorted(blank, key=CELLS.index))
                assert answers[changed, limit, rule][0] == "reject"
        # If the value 1 is the violation, an endpoint failure is a blank like the others.
        if value == 1:
            other = [CELLS[3] if c == CELLS[2] else c for c in candidate]
            assert answers[tuple(sorted(other, key=CELLS.index)), limit, rule] == (
                conclusion, state
            )


@pytest.mark.parametrize("rule", RULES)
def test_the_upper_limit_of_the_rate_uses_the_same_count(run: Run, rule: str) -> None:
    candidate: list[Cell] = [0, "agent_timeout", "infra", 1, 1, 1, 1, 1]
    result = run.rare(run.source(candidate))
    ledger = run.ledger(8, result)
    counts = run.synthesis(ledger, run.policy(2, rule))["goals"][0]["limit_counts"]
    with_blanks = exact_upper_limit(3, 8, confidence=0.95)
    assert counts["rate_upper_limit"] == (with_blanks if rule == RULES[0] else None)
    document = run.bench.load(result)
    assert document["upper_blanks_as_violations"] == with_blanks
    assert document["upper_without_blanks"] is None
    # The names of the earlier counts, which exclude endpoint failures, do not occur.
    assert not {"observed_violations", "worst_case_violations", "unavailable_opportunities"} & set(
        document["counts"]
    )
    measured = run.bench.load(
        run.rare(run.source([0, "agent_timeout", 1, 1]))
    )
    assert measured["state"] == "measured"
    assert measured["upper_without_blanks"] == exact_upper_limit(2, 4, confidence=0.95)


def test_an_endpoint_failure_stays_a_blank_if_the_policy_counts_the_value_one(run: Run) -> None:
    ledger = run.ledger(3, run.rare(
        run.source(["agent_timeout", 0, 0]), violation_value=1
    ))
    policy = run.policy(0, "person_decides")
    texts = run.texts(ledger, policy)
    assert "agent_timeout is a blank here, because the counted value is 1." in texts.pop("human")
    candidate = run.synthesis(ledger, policy)["goals"][0]["limit_counts"]["candidate"]
    assert (candidate["observed_failures"], candidate["blanks"]) == (0, 1)
    assert candidate["blanks_by_reason"][0]["source_status"] == "endpoint_failure"
    for text in texts.values():
        assert "blanks 1 (agent_timeout 1" in text
        assert "does not read it as a good outcome" in text


type Line = tuple[int, list[Cell], list[Cell], str, str]
LINES: list[Line] = [
    # value, candidate, baseline, the two numbers with their reasons, the end of the line
    (1, ["agent_timeout"] * 3 + [0] * 2, [0] * 5,
     "Observed failures 0, blanks 3 (agent_timeout 3).",
     " agent_timeout is a blank here, because the counted value is 1."),
    (0, ["agent_timeout"] * 3 + [1] * 2, [1] * 5,
     "Observed failures 3 (including agent_timeout 3), blanks 0.",
     " agent_timeout is an observed failure here. The numbers of unavailable outcomes include it."),
    (1, ["agent_timeout", "agent_budget", "agent_timeout", "infra", 0], ["agent_answer", *[0] * 4],
     "Observed failures 0, blanks 4 (agent_budget 1, agent_timeout 2, infra 1).",
     " Baseline: agent_answer 1. agent_answer, agent_budget and agent_timeout are blanks here, "
     "because the counted value is 1."),
    (0, ["agent_timeout", "agent_budget", 0, "infra", 1], ["agent_timeout", *[1] * 4],
     "Observed failures 3 (including agent_budget 1, agent_timeout 1), blanks 1.",
     " Baseline: agent_timeout 1. agent_budget and agent_timeout are observed failures here. "
     "The numbers of unavailable outcomes include them."),
    (1, [1, "infra", 0, 0, 0], [0] * 5, "Observed failures 1, blanks 1.", ""),
    (0, [0, "infra", 1, 1, 1], [1] * 5, "Observed failures 1, blanks 1.", ""),
]


@pytest.mark.parametrize("limit", (0, 4))
@pytest.mark.parametrize("rule", RULES)
@pytest.mark.parametrize("line", LINES)
def test_the_line_below_the_conclusion_names_each_timeout(
    run: Run, line: Line, rule: str, limit: int
) -> None:
    """The reasons are there with each choice, above the limit and within it."""
    value, candidate, baseline, numbers, note = line
    source = run.source(candidate, baseline)
    ledger = run.ledger(5, run.rare(source, violation_value=value))
    policy = run.policy(limit, rule)
    counts = run.synthesis(ledger, policy)["goals"][0]["limit_counts"]
    total = counts["candidate"]["observed_failures"] + counts["candidate"]["blanks"]
    if rule == RULES[0]:
        told = f" The policy counts blanks as failures: {total} against the limit of {limit}."
    else:
        blanks_decide = counts["candidate"]["observed_failures"] <= limit < total
        told = f" {SENTENCE}" if blanks_decide else ""
        told += f" The limit is {limit}. The policy leaves blanks to a person."
    for view in (("--view", "summary"), ("--human",)):
        assert main(["statistics-ledger", "--ledger", ledger, "--policy", policy, *view]) == 0
        lines = run.bench.capsys.readouterr().out.splitlines()
        at = next(i for i, line in enumerate(lines) if line.startswith("Synthesis: "))
        assert lines[at + 1].strip() == numbers + told + note


def test_the_report_names_each_timeout_below_the_conclusion(run: Run) -> None:
    source = run.source(["agent_timeout", "agent_timeout", 0])
    ledger = run.ledger(3, run.rare(source, violation_value=1))
    for rule in RULES:
        for text in run.texts(ledger, run.policy(1, rule)).values():
            assert "Observed failures 0, blanks 2 (agent_timeout 2)." in text


@pytest.mark.parametrize("changes", ({"arm": "baseline"}, {"independent_units": False}))
@pytest.mark.parametrize("rule", RULES)
def test_blanks_decide_nothing_for_another_arm_or_without_independence(
    run: Run, rule: str, changes: Document
) -> None:
    source = run.source([0, "infra", 1], [0, "infra", 0])
    ledger = run.ledger(3, run.rare(source, **changes))
    report = run.synthesis(ledger, run.policy(0, rule))
    assert (report["conclusion"], report["goals"][0]["finding"]) == (REVIEW, "undetermined")
    code = "VIOLATION_ARM_NOT_CANDIDATE" if "arm" in changes else "PRECONDITION_FAILED"
    assert code in report["goals"][0]["codes"]
    shown = "The violation result is for the baseline, so eosa does not compare them"
    for text in run.texts(ledger, run.policy(0, rule)).values():
        assert "Observed failures 1, blanks 1" in text
        assert (shown in text) == ("arm" in changes)


@pytest.mark.parametrize("rule", RULES)
@pytest.mark.parametrize("stratum", (None, "first"))
def test_groups_and_strata_have_the_same_rules(run: Run, rule: str, stratum: str | None) -> None:
    candidate: list[Cell] = [0, "infra", "unknown", 1, 1, "agent_timeout"]
    source, strata = run.source(candidate), {"first": 3, "second": 3}
    groups = run.bench.groups(
        source, [(0, 1), (2, 3), (4, 5)], {"first": (0, 1, 2), "second": (3, 4, 5)}
    )
    policy = run.bench.write("rate-policy.json", {
        "schema": "rare_violation_policy.v2", "arm": "candidate", "violation_value": 0,
        "stratum": stratum, "confidence": 0.95, "dependence": "clustered",
        "independent_clusters": True,
    })
    result = run.bench.run(
        "rates.json", "statistics-rare", "--input", source, "--groups", groups,
        "--policy", policy,
    )
    declaration = run.bench.declaration(
        [(1, 1)] * 6, "violation_rate", dependence="clustered", clusters=3, strata=strata
    )
    ledger = run.bench.ledger(declaration, result)
    report = run.synthesis(ledger, run.policy(2, rule))
    document = run.bench.load(result)
    assert document["schema"] == "rare_violation_upper.v6"
    rates, clusters = document["case_rate"], document["cluster_prevalence"]
    assert (rates["estimate"], rates["upper_without_blanks"]) == (None, None)
    if stratum is None:
        assert [clusters[f"clusters_with_{name}"] for name in (
            "failures", "blanks", "failures_or_blanks"
        )] == [2, 2, 3]
        assert outcome(report) == expected(candidate, 2, rule)
        counted = run.bench.load(ledger)["outcome_counts"]["counted"]
        assert counted == {"complete_cases": 3, "unavailable_slots": 3}
    else:
        assert outcome(report)[:2] == (REVIEW, "undetermined")
        assert document["counts"]["candidate"]["blanks"] == 2  # noqa: PLR2004
        for name, text in run.texts(ledger, run.policy(2, rule)).items():
            assert (
                "Observed failures 1, blanks 2 of the candidate in this stratum. The violation "
                "result is for one stratum, so eosa does not compare them with the limit."
            ) in text, name


def test_the_rule_for_the_limit_does_not_change_the_comparison(run: Run) -> None:
    bench = run.bench
    source = run.source([0, "infra", 1] * 4)
    ledger = _paired_ledger(run, source, 12, run.rare(source))
    margin = {"harm_margin": "0.1", "missing_outcomes": "count_against_candidate"}
    goals = [
        run.synthesis(ledger, run.policy(4, rule, compare_versions=margin))["goals"]
        for rule in RULES
    ]
    assert goals[0][0] == goals[1][0]
    assert goals[0][0]["comparison"]["slots"]["candidate"]["blanks"] == [
        {"reason": "infra", "count": 4}
    ]
    assert [goal[1]["finding"] for goal in goals] == ["limit_exceeded", "undetermined"]
    assert bench.load(ledger)["schema"] == "statistics_ledger.v9"


@pytest.mark.parametrize("change", (
    {"observed_failures": 0}, {"blanks": 0}, {"blanks_by_reason": []},
    {"endpoint_failures_counted": 0}, {"observed_failures": 4},
))
@pytest.mark.parametrize("arm", ("candidate", "baseline"))
def test_edited_counts_are_refused(run: Run, arm: str, change: Document) -> None:
    cells: list[Cell] = [0, "agent_timeout", "infra", 1]
    result = run.rare(run.source(cells, cells))
    document = run.bench.load(result)
    document["counts"][arm] |= change
    edited = run.bench.write("edited.json", document)
    declaration = run.bench.declaration([(1, 1)] * 4, "violation_rate")
    error = run.refusal("statistics-ledger", "--declaration", declaration, "--result", edited)
    assert error["reason"] == "RESULT_BLANKS_MISMATCH"


def _edited_refusal(run: Run, document: Document, *results: str) -> str:
    planned = document["counts"]["planned_opportunities"]
    edited = run.bench.write("edited.json", document)
    declaration = run.bench.declaration([(1, 1)] * planned, "violation_rate")
    if results:
        goals = {"goals": ["compare_versions", "violation_rate"]}
        run.bench.write("declaration.json", run.bench.load(declaration) | goals)
    supplied = [part for path in (edited, *results) for part in ("--result", path)]
    return run.refusal("statistics-ledger", "--declaration", declaration, *supplied)["reason"]


def test_a_timeout_that_became_a_lost_result_is_refused_beside_the_paired_result(run: Run) -> None:
    """The edited counts agree with each other. Only the reasons of the paired result differ."""
    bench = run.bench
    source = run.source([0, "agent_timeout", "infra", 1])
    paired = bench.run(
        "paired.json", "statistics-paired", "--input", source,
        "--policy", bench.write("policy.json", bench.paired_policy(source)),
    )
    document = bench.load(run.rare(source))
    document["counts"]["candidate"] |= {
        "observed_failures": 1, "endpoint_failures_counted": 0, "endpoint_failures_by_reason": [],
        "blanks": 2,
        "blanks_by_reason": [{"source_status": "missing", "reason": "infra", "count": 2}],
    }
    assert _edited_refusal(run, document, paired) == "PAIRED_COUNTS_MISMATCH"


@pytest.mark.parametrize("complete", (2, 4))
def test_complete_cases_must_agree_with_the_blanks_of_the_two_arms(
    run: Run, complete: int
) -> None:
    document = run.bench.load(run.rare(run.source([0, "infra", 1, 1])))
    assert document["counts"]["complete_cases"] == 3  # noqa: PLR2004
    document["counts"]["complete_cases"] = complete
    assert _edited_refusal(run, document) == "RESULT_BLANKS_MISMATCH"


def test_a_result_with_a_blank_cannot_be_measured(run: Run) -> None:
    document = run.bench.load(run.rare(run.source([0, "infra", 1, 1])))
    document |= {"state": "measured", "reason": None}
    assert _edited_refusal(run, document) == "RESULT_BLANKS_MISMATCH"


def test_a_result_with_a_blank_has_no_limit_without_blanks(run: Run) -> None:
    document = run.bench.load(run.rare(run.source([0, "infra", 1, 1])))
    assert document["upper_without_blanks"] is None
    document["upper_without_blanks"] = 0.0
    assert _edited_refusal(run, document) == "RESULT_BLANKS_MISMATCH"


@pytest.mark.parametrize("block", ("case_rate", "cluster_prevalence"))
def test_a_grouped_result_with_a_blank_has_no_limit_without_blanks(run: Run, block: str) -> None:
    source = run.source([0, "infra", 1, 1])
    policy = run.bench.write("rate-policy.json", {
        "schema": "rare_violation_policy.v2", "arm": "candidate", "violation_value": 0,
        "stratum": None, "confidence": 0.95, "dependence": "clustered",
        "independent_clusters": True,
    })
    document = run.bench.load(run.bench.run(
        "rates.json", "statistics-rare", "--input", source, "--policy", policy,
        "--groups", run.bench.groups(source, [(0, 1), (2, 3)]),
    ))
    declaration = run.bench.declaration(
        [(1, 1)] * 4, "violation_rate", dependence="clustered", clusters=2
    )
    run.bench.ledger(declaration, run.bench.write("same.json", document))
    assert document[block]["upper_without_blanks"] is None
    document[block]["upper_without_blanks"] = 0.0
    edited = run.bench.write("edited.json", document)
    error = run.refusal("statistics-ledger", "--declaration", declaration, "--result", edited)
    assert error["reason"] == "RESULT_BLANKS_MISMATCH"


@pytest.mark.parametrize("stable", (True, False))
def test_analysis_choices_use_the_same_choice_for_blanks(run: Run, *, stable: bool) -> None:
    ledgers: list[str] = []
    first: list[Cell] = [0, "infra", 1]
    second: list[Cell] = [0, "unknown", 1] if stable else [0, 1, 1]
    for index, candidate in enumerate((first, second)):
        path = run.ledger(3, run.rare(run.source(candidate)))
        ledgers.append(str(Path(path).rename(Path(path).with_name(f"choice-{index}.json"))))
    for rule in RULES:
        policy = run.policy(1, rule, multiverse={"primary": "one", "choices": ["one", "two"]})
        report = run.bench.load(run.bench.run(
            "multiverse.json", "statistics-ledger",
            *(part for path in ledgers for part in ("--ledger", path)), "--policy", policy,
        ))
        assert (report["conclusion"] == "reject") == (stable and rule == RULES[0])
        assert ("MULTIVERSE_UNSTABLE" in report["reasons"]) == (not stable)


def test_the_contract_permits_the_same_reasons_as_the_input_format() -> None:
    def enum(name: str, *path: str) -> set[str]:
        node = json.loads((ROOT / f"contracts/{name}.schema.json").read_text())
        for key in path:
            node = node[key]
        return set(node["enum"])

    for name, counts in (
        ("rare_violation_upper.v5", "arm_counts"), ("rare_violation_upper.v6", "arm_counts"),
        ("statistics_synthesis.v7", "split_counts"),
    ):
        rows = ("$defs", counts, "properties")
        blank = (*rows, "blanks_by_reason", "items", "properties", "reason")
        failed = (*rows, "endpoint_failures_by_reason", "items", "properties", "reason")
        assert enum(name, *blank) == ENDPOINT_REASONS_V2 | MISSING_REASONS_V2
        assert enum(name, *failed) == ENDPOINT_REASONS_V2 | {"unplanned_image"}


def test_no_command_names_the_removed_versions(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["capabilities", "--schema-version", "v2", "--json"]) == 0
    text = capsys.readouterr().out
    for name in REMOVED:
        assert f'"{name}"' not in text
        assert not (ROOT / f"contracts/{name}.schema.json").exists()


@pytest.mark.parametrize("option", ((), ("--for-self-improvement-gate",)))
def test_version_3_of_the_policy_is_refused_with_what_to_do(
    run: Run, option: tuple[str, ...]
) -> None:
    ledger = run.ledger(3, run.rare(run.source([0, "infra", 1])))
    policy = run.policy(1, RULES[0], schema="statistics_synthesis_policy.v3")
    error = run.refusal("statistics-ledger", "--ledger", ledger, *option, "--policy", policy)
    assert (error["reason"], error["location"]) == ("VERSION_NOT_READ", "/policy")
    assert error["message"].endswith("is not read any more. Write version 4.")


def test_the_removed_ledger_is_refused(run: Run) -> None:
    path = run.ledger(3, run.rare(run.source([0, "infra", 1])))
    document = run.bench.load(path) | {"schema": "statistics_ledger.v8"}
    error = run.refusal(
        "statistics-ledger", "--ledger", run.bench.write("old.json", document)
    )
    assert (error["schema"], error["reason"], error["location"]) == (
        "evidence_error.v4", "VERSION_NOT_READ", "/ledger"
    )
    assert "statistics_ledger.v8" in error["message"]


@pytest.mark.parametrize("schema", (
    "rare_violation_upper.v2",
    "rare_violation_upper.v3",
    "rare_violation_upper.v4",
    "paired_binary_cluster_result.v1",
    "paired_binary_cluster_result.v2",
    "paired_binary_cluster_report.v1",
    "paired_binary_cluster_report.v2",
))
def test_removed_rare_result_versions_return_version_not_read(run: Run, schema: str) -> None:
    rare_path = run.rare(run.source([0, "infra", 1]))
    removed = run.bench.write(f"{schema}.json", run.bench.load(rare_path) | {"schema": schema})
    declaration = run.bench.declaration([(1, 1)] * 3, "violation_rate")
    error = run.refusal(
        "statistics-ledger", "--declaration", declaration, "--result", removed
    )
    assert (error["schema"], error["reason"], error["location"]) == (
        "evidence_error.v4", "VERSION_NOT_READ", "/result/0"
    )
    assert f"`{schema}` is not read any more." in error["message"]


def test_grouped_v1_input_is_refused_by_paired_and_rare(run: Run) -> None:
    v1_input = run.bench.pairs([(1, 1), (1, 0), (1, 1), (1, 1)])
    groups = run.bench.groups(v1_input, [range(2), range(2, 4)])
    paired_err = run.refusal(
        "statistics-paired", "--input", v1_input, "--groups", groups,
        "--make-policy", "--seed-hex", "07" * 32,
    )
    assert (paired_err["schema"], paired_err["reason"], paired_err["location"]) == (
        "evidence_error.v4", "VERSION_NOT_READ", "/input"
    )
    assert "with groups is not read any more." in paired_err["message"]
    rare_pol = run.bench.write("rare-v2.json", {
        "schema": "rare_violation_policy.v2", "arm": "candidate", "violation_value": 0,
        "confidence": 0.95, "dependence": "clustered", "independent_clusters": True,
        "stratum": None,
    })
    rare_err = run.refusal(
        "statistics-rare", "--input", v1_input, "--groups", groups, "--policy", rare_pol
    )
    assert (rare_err["schema"], rare_err["reason"], rare_err["location"]) == (
        "evidence_error.v4", "VERSION_NOT_READ", "/input"
    )
    assert "with groups is not read any more." in rare_err["message"]


def test_removed_synthesis_v6_in_render_report_returns_version_not_read(run: Run) -> None:
    ledger = run.ledger(3, run.rare(run.source([0, "infra", 1])))
    policy = run.policy(1, RULES[0])
    synthesis = run.bench.run(
        "synth.json", "statistics-ledger", "--ledger", ledger, "--policy", policy, "--report-ready"
    )
    selection = run.bench.write("selection.json", run.bench.load(ledger)["selection"])
    removed_synth = run.bench.write(
        "synth-v6.json", run.bench.load(synthesis) | {"schema": "statistics_synthesis.v6"}
    )
    assert main([
        "render-report", "--selection", selection, "--synthesis", removed_synth,
        "--ledger", ledger, "--format", "md",
    ]) == ERROR_EXIT
    streams = run.bench.capsys.readouterr()
    assert not streams.out
    error = json.loads(streams.err.removeprefix("Evidence command could not complete: "))
    assert (error["schema"], error["reason"], error["location"]) == (
        "evidence_error.v4", "VERSION_NOT_READ", "/synthesis"
    )
    assert "`statistics_synthesis.v6` is not read any more." in error["message"]


def test_the_error_text_without_json_also_gives_the_two_values(
    run: Run, capsys: pytest.CaptureFixture[str]
) -> None:
    ledger = run.ledger(2, run.rare(run.source([0, 1])))
    assert main(["statistics-ledger", "--ledger", ledger, "--policy", run.policy(1, None)]) == (
        ERROR_EXIT
    )
    error = capsys.readouterr().err
    assert all(f'"value":"{rule}"' in error for rule in RULES)


def _below(run: Run, ledger: str, policy: str) -> str:
    """Return the line directly below the conclusion. The two text views must agree."""
    found: set[str] = set()
    for view in (("--view", "summary"), ("--human",)):
        assert main(["statistics-ledger", "--ledger", ledger, "--policy", policy, *view]) == 0
        lines = run.bench.capsys.readouterr().out.splitlines()
        at = next(i for i, line in enumerate(lines) if line.startswith("Synthesis: "))
        found.add(lines[at + 1].strip())
    (line,) = found
    return line


def _paired_ledger(run: Run, source: str, planned: int, rate: str) -> str:
    bench = run.bench
    paired = bench.run(
        "paired.json", "statistics-paired", "--input", source,
        "--policy", bench.write("policy.json", bench.paired_policy(source)),
    )
    declaration = bench.declaration([(1, 1)] * planned, "violation_rate")
    goals = {"goals": ["compare_versions", "violation_rate"]}
    bench.write("declaration.json", bench.load(declaration) | goals)
    return bench.ledger(declaration, paired, rate)


@pytest.mark.parametrize("rule", RULES)
@pytest.mark.parametrize("value", (0, 1))
@pytest.mark.parametrize("candidate", (
    ["agent_timeout"] * 3 + [1] * 3,
    ["agent_timeout", "infra", 0, 0, 1, "agent_answer"],
    [0, 0, 1, 1, 1, 1],
))
def test_a_result_for_the_baseline_names_the_timeouts_of_the_candidate(
    run: Run, candidate: list[Cell], value: int, rule: str
) -> None:
    source = run.source(candidate, [1, 0, 1, 0, 1, 1])
    rate = run.rare(source, arm="baseline", violation_value=value)
    line = _below(run, _paired_ledger(run, source, 6, rate), run.policy(2, rule))
    timeouts = candidate.count("agent_timeout")
    assert (f"agent_timeout {timeouts}" in line) == (timeouts > 0)
    assert "blanks" in line


def test_an_unknown_reason_is_never_left_out_of_the_count() -> None:
    with pytest.raises(ValueError, match="outside the input format"):
        split_arm(0, {("missing", "new_reason"): 1}, 0)
