"""A person reads the stops and the missing outcomes first, and where the test ran."""

from __future__ import annotations

import json
from pathlib import Path
from typing import get_args

import pytest
from _comparison_inputs import (
    Document,
    groups_of,
    ledger_arguments,
    make_ledger,
    make_results,
    paired_input,
    refusal,
    result,
    run,
    write,
)
from _repo_paths import repo_root
from _statistics_snapshot import record

from eosa.cli.main import main
from eosa.cli.statistics_comparison_text import (
    EXTERNAL_SENTENCE,
    GATE_SENTENCE,
    NOTICE_TEXT,
    comparison_statements,
    points,
)
from eosa.instrument.evidence.comparison_question import Notice

ROOT = repo_root(Path(__file__).resolve())
MIXED = [
    *[("pass", "pass")] * 25, ("agent_timeout", "pass"), ("agent_answer", "pass"),
    ("pass", "agent_timeout"), ("pass", "infra"), ("abstained", "pass"),
]
LINES = [
    "Time limits: new version 1, old version 1. No usable answer: old version 1.",
    "Missing outcomes: new version 1 (infra); old version 1 (abstained).",
    "Question: is the new version worse by more than the margin? Margin: 7.5 percentage points. "
    "Planned cases: 30. Rule: single cases (30). A missing outcome counts against the new version.",
]


def _policy(folder: Path, **more: object) -> Path:
    return write(folder / "criteria.json", {
        "schema": "statistics_synthesis_policy.v4", "one_means": "pass",
        "compare_versions": {
            "harm_margin": "0.075", "missing_outcomes": "count_against_candidate",
        },
        "violation_rate": None,
    } | more)


def _views(capsys: pytest.CaptureFixture[str], folder: Path, *ledgers: Path,
           policy: Path) -> tuple[Document, dict[str, str]]:
    """Give the synthesis, and each view of it that a person reads."""
    named = [item for ledger in ledgers for item in ("--ledger", ledger)]
    arguments = [*named, "--policy", policy, "--report-ready"]
    synthesis = result("ledger", *arguments)
    texts: dict[str, str] = {}
    for name in ("text", "summary"):
        option = ["--view", "summary"] if name == "summary" else []
        code, texts[name], _ = run("ledger", *arguments, *option)
        assert code == 0
    ledger = json.loads(ledgers[0].read_text(encoding="utf-8"))
    selection = write(folder / "selection.json", ledger["selection"])
    for form in ("md", "html"):
        code = main([str(part) for part in (
            "render-report", "--selection", selection,
            "--synthesis", write(folder / "synthesis.json", synthesis), *named, "--format", form,
        )])
        shown = capsys.readouterr()
        assert code == 0, shown.err
        texts[form] = shown.out
    return synthesis, texts


def test_the_lines_have_the_order_of_the_contract(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ledger = make_ledger(tmp_path, paired_input(MIXED))
    synthesis, texts = _views(capsys, tmp_path, ledger, policy=_policy(tmp_path))
    lines = comparison_statements(synthesis)
    assert lines[:len(LINES)] == LINES
    for name, text in texts.items():
        places = [text.index(line) for line in ("needs_human_review", *LINES)]
        assert places == sorted(places), name
        assert "interval stays" not in text and "decision interval" not in text
    # The line of the conclusion is the last one before them.
    shown = texts["summary"].splitlines()
    assert shown[0].startswith("Synthesis: ") and shown[1].strip() == LINES[0]


def test_the_time_limits_are_shown_if_there_is_none(tmp_path: Path) -> None:
    ledger = make_ledger(tmp_path, paired_input([("pass", "pass")] * 4), [2, 2])
    synthesis = result("ledger", "--ledger", ledger, "--policy", _policy(tmp_path))
    first, second, *_ = comparison_statements(synthesis)
    assert first == "Time limits: new version 0, old version 0."
    assert "Planned cases: 4. Rule: groups (2)." in second


@pytest.mark.parametrize("source", ["eosa", "external"])
def test_each_view_says_if_the_test_ran_elsewhere(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], source: str
) -> None:
    document = paired_input([("pass", "pass")] * 4, source=source)
    ledger = make_ledger(tmp_path, document)
    _, texts = _views(capsys, tmp_path, ledger, policy=_policy(tmp_path))
    source_path = tmp_path / "input.json"
    declared = ["--declaration", tmp_path / "declaration.json",
                "--result", tmp_path / "paired.json"]
    measured = ["--input", source_path, "--policy", tmp_path / "policy.json"]
    rare_args = ["--input", source_path, "--policy", tmp_path / "rare-policy.json"]
    names = [case["case_id"] for case in document["cases"]]
    groups = write(tmp_path / "groups.json", groups_of(document, source_path, [2, 2], strata=[
        {"stratum": "known_good", "label_source": "reference_label", "case_ids": names[:2]},
        {"stratum": "known_bad", "label_source": "reference_label", "case_ids": names[2:]},
    ]))
    rare_v2_policy = write(tmp_path / "rare-v2-policy.json", {
        "schema": "rare_violation_policy.v2", "arm": "candidate", "violation_value": 0,
        "confidence": 0.95, "dependence": "clustered", "independent_clusters": True,
        "stratum": None,
    })
    judge_policy = write(tmp_path / "judge-policy.json", {
        "schema": "judge_validity_policy.v1", "known_good_expected": 1, "known_bad_expected": 0,
        "confidence": 0.95, "dependence": "clustered", "independent_clusters": True,
    })
    texts["ledger"] = run("ledger", *declared)[1]
    texts["ledger summary"] = run("ledger", *declared, "--view", "summary")[1]
    texts["paired"] = run("paired", *measured)[1]
    texts["paired summary"] = run("paired", *measured, "--view", "summary")[1]
    texts["bounds"] = run("bounds", "--input", source_path)[1]
    texts["bounds summary"] = run("bounds", "--input", source_path, "--view", "summary")[1]
    texts["rare"] = run("rare", *rare_args)[1]
    texts["rare summary"] = run("rare", *rare_args, "--view", "summary")[1]
    texts["rare grouped"] = run(
        "rare", "--input", source_path, "--groups", groups, "--policy", rare_v2_policy
    )[1]
    texts["rare grouped summary"] = run(
        "rare", "--input", source_path, "--groups", groups, "--policy", rare_v2_policy,
        "--view", "summary",
    )[1]
    texts["judge"] = run(
        "judge", "--input", source_path, "--groups", groups, "--policy", judge_policy
    )[1]
    assert all(texts.values())
    for name, text in texts.items():
        assert (EXTERNAL_SENTENCE in text) is (source == "external"), name


def test_each_choice_has_its_lines(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    ledgers: list[Path] = []
    for name in ("one", "two"):
        folder = tmp_path / name
        folder.mkdir()
        pairs = MIXED if name == "two" else [("pass", "pass")] * 30
        source = "external" if name == "two" else "eosa"
        ledgers.append(make_ledger(folder, paired_input(pairs, source=source)))
    policy = _policy(tmp_path, multiverse={"primary": "one", "choices": ["one", "two"]})
    synthesis, texts = _views(capsys, tmp_path, *ledgers, policy=policy)
    assert f"Analysis choice two. {LINES[0]}" in comparison_statements(synthesis)
    assert f"Analysis choice 2. {LINES[0]}" in texts["md"]
    assert "external_test_not_a_comparison_result" in synthesis["limitations"]
    assert all(EXTERNAL_SENTENCE in text for text in texts.values())


@pytest.mark.parametrize(("count", "state", "words"), [
    (4, "evidence_insufficient", "The evidence does not decide at least one registered criterion."),
    (50, "criteria_met", "Every registered criterion is met. A person makes the decision now."),
])
def test_only_a_person_decides_even_when_the_criterion_is_met(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], count: int, state: str, words: str
) -> None:
    ledger = make_ledger(tmp_path, paired_input([("pass", "pass")] * count))
    synthesis, texts = _views(capsys, tmp_path, ledger, policy=_policy(tmp_path))
    assert (synthesis["conclusion"], synthesis["evidence_state"]) == ("needs_human_review", state)
    assert not synthesis["merge_authorized"] and not synthesis["execution_authorized"]
    assert all(words in text for text in texts.values())
    assert "Human review required. This report grants no approval." in texts["summary"]
    for form in ("md", "html"):
        assert "Source claims and execution provenance remain unverified." in texts[form]


@pytest.mark.parametrize(("outcome", "missing", "words"), [
    ("fail", "count_against_candidate", "worse by more than the registered margin"),
    ("infra", "count_against_candidate", "With the blanks counted, the margin is exceeded."),
    ("infra", "refuse", "compare_versions (a missing outcome is refused)"),
])
def test_a_rejection_says_why(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], outcome: str, missing: str, words: str
) -> None:
    ledger = make_ledger(tmp_path, paired_input([("pass", outcome)] * 30))
    policy = _policy(tmp_path, compare_versions={
        "harm_margin": "0.1", "missing_outcomes": missing,
    })
    synthesis, texts = _views(capsys, tmp_path, ledger, policy=policy)
    assert synthesis["conclusion"] == "reject"
    assert words in texts["summary"] and words in texts["md"]


def test_each_notice_has_a_text() -> None:
    assert set(NOTICE_TEXT) == set(get_args(Notice.__value__))


@pytest.mark.parametrize(("margin", "shown"), [
    ("0", "0"), ("0.1", "10"), ("0.075", "7.5"), ("0.000001", "0.0001"), ("0.2", "20"), (0.1, "10"),
])
def test_a_margin_is_shown_in_points(margin: str | float, shown: str) -> None:
    assert points(margin) == shown


def test_the_old_rule_needs_its_option_and_names_itself(tmp_path: Path) -> None:
    record("second-declaration", tmp_path / "old")
    ledger = tmp_path / "old/ledger.json"
    policy = write(tmp_path / "criteria.json", {
        "schema": "statistics_synthesis_policy.v1",
        "compare_versions": {"harm_margin": 0.1}, "violation_rate": None,
    })
    error = refusal("ledger", "--ledger", ledger, "--policy", policy)
    assert (error["reason"], error["location"]) == ("VERSION_ONLY_FOR_THE_GATE", "/policy")
    assert "statistics_synthesis_policy.v4" in error["message"]
    arguments = ["--ledger", ledger, "--policy", policy, "--for-self-improvement-gate"]
    assert GATE_SENTENCE not in json.dumps(result("ledger", *arguments))
    code, text, _ = run("ledger", *arguments, "--view", "summary")
    assert code == 0
    assert text.splitlines()[1].strip() == GATE_SENTENCE


def test_the_new_rule_does_not_name_the_gate(tmp_path: Path) -> None:
    ledger = make_ledger(tmp_path, paired_input([("pass", "pass")] * 4))
    text = run("ledger", "--ledger", ledger, "--policy", _policy(tmp_path), "--view", "summary")[1]
    assert text and GATE_SENTENCE not in text


@pytest.mark.parametrize("guide", ["GUIDE.md", "GUIDE.ko.md"])
def test_the_guide_shows_the_real_output(tmp_path: Path, guide: str) -> None:
    text = (ROOT / "docs" / guide).read_text(encoding="utf-8")

    def written(name: str) -> Document:
        return json.loads(text.split(f"{name}\" <<'JSON'\n", 1)[1].split("\nJSON\n", 1)[0])

    example = ROOT / "fixtures/examples/statistics/comparison-input.json"
    document = json.loads(example.read_text(encoding="utf-8"))
    results = make_results(tmp_path, document)
    declared = write(tmp_path / "declaration.json", written("plan.json"))
    ledger = write(tmp_path / "ledger.json", result("ledger", *ledger_arguments(
        declared, {name: results[name] for name in ("paired", "bounds")}
    )))
    policy = write(tmp_path / "criteria.json", written("criteria.json"))
    output = run("ledger", "--ledger", ledger, "--policy", policy, "--view", "summary")[1]
    assert f"```text\n{output.split('  Complete cases:', 1)[0]}```\n" in text
