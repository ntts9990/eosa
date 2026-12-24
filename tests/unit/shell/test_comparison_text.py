"""A person reads the stops and the missing outcomes first, and where the test ran."""

from __future__ import annotations

import json
from pathlib import Path
from typing import get_args

import pytest
from _comparison_inputs import Document, make_ledger, paired_input, result, run, write

from eosa.cli import statistics_input
from eosa.cli.main import main
from eosa.cli.statistics_comparison_text import (
    EXTERNAL_SENTENCE,
    NOTICE_TEXT,
    comparison_statements,
    points,
)
from eosa.instrument.evidence.comparison_question import Notice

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


@pytest.fixture(autouse=True)
def version_2(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(statistics_input, "READS_VERSION_2", True)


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
        option = ["--summary"] if name == "summary" else []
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
    ledger = make_ledger(tmp_path, paired_input([("pass", "pass")] * 4, source=source))
    _, texts = _views(capsys, tmp_path, ledger, policy=_policy(tmp_path))
    declared = ["--declaration", tmp_path / "declaration.json",
                "--result", tmp_path / "paired.json"]
    measured = ["--input", tmp_path / "input.json", "--policy", tmp_path / "policy.json"]
    texts["ledger"] = run("ledger", *declared)[1]
    texts["ledger summary"] = run("ledger", *declared, "--summary")[1]
    texts["paired"] = run("paired", *measured)[1]
    texts["paired summary"] = run("paired", *measured, "--summary")[1]
    assert all(texts.values())
    for name, text in texts.items():
        assert (EXTERNAL_SENTENCE in text) is (source == "external"), name


def test_each_choice_has_its_lines(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    ledgers: list[Path] = []
    for name in ("one", "two"):
        folder = tmp_path / name
        folder.mkdir()
        pairs = MIXED if name == "two" else [("pass", "pass")] * 30
        ledgers.append(make_ledger(folder, paired_input(pairs)))
    policy = _policy(tmp_path, multiverse={"primary": "one", "choices": ["one", "two"]})
    synthesis, texts = _views(capsys, tmp_path, *ledgers, policy=policy)
    assert f"Analysis choice two. {LINES[0]}" in comparison_statements(synthesis)
    assert f"Analysis choice 2. {LINES[0]}" in texts["md"]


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
