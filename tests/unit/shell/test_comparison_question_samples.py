"""Check the shared samples of the comparison question. No command uses them yet.

The script that makes the file does not import eosa. This file runs it again, compares its
calculation with the functions of eosa, and checks the claims of the contract about blanks.
"""

from __future__ import annotations

import importlib.util
import json
import random
import re
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any, cast

import pytest
from _repo_paths import repo_root

from eosa.instrument.evidence.paired_case_decision import paired_case_table
from eosa.instrument.evidence.paired_decision import PairedUnit, decide_paired_difference
from eosa.instrument.service.rare_violation import exact_upper_limit

ROOT = repo_root(Path(__file__).resolve())
FILE = ROOT / "fixtures/conformance/comparison-question-v1/samples.json"
CONTRACT = ROOT / "docs/contract/COMPARISON_QUESTION_V1.md"
DOCUMENT = cast(dict[str, Any], json.loads(FILE.read_text()))
QUESTIONS = cast(list[dict[str, Any]], DOCUMENT["samples"])
HARMS = cast(list[dict[str, Any]], DOCUMENT["harm_samples"])
SAMPLES = [*QUESTIONS, *HARMS]
OUTCOMES = ("pass", "fail", "agent_timeout", "agent_answer", "unplanned_image", "infra")
BLANK = "infra"
CASES = 30
DRAWS = 1000

type Pairs = list[tuple[str, str]]


@pytest.fixture(scope="module")
def reference() -> ModuleType:
    path = ROOT / DOCUMENT["reference"]["script"]
    spec = importlib.util.spec_from_file_location("comparison_question_reference", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _tables() -> dict[tuple[int, str, str], list[int]]:
    return {
        (row["planned_cases"], row["threshold"], row["error"]): row["required_improved"]
        for row in DOCUMENT["tables"]
    }


def test_the_script_makes_the_committed_file(reference: ModuleType) -> None:
    assert cast(str, reference.render()) == FILE.read_text()


@pytest.mark.parametrize(
    "row",
    DOCUMENT["tables"],
    ids=lambda row: f"{row['planned_cases']}-{row['threshold']}-{row['error']}",
)
def test_eosa_calculates_the_same_tables(row: dict[str, Any]) -> None:
    table = paired_case_table(
        row["planned_cases"], threshold=row["threshold"], error_per_direction=row["error"]
    )
    assert list(table.required_improved) == row["required_improved"]


GROUPED = [row for row in SAMPLES if row["expected"]["rule"] == "groups"]


@pytest.mark.parametrize("sample", GROUPED, ids=[row["name"] for row in GROUPED])
def test_eosa_gives_the_same_state_with_the_rule_for_groups(
    reference: ModuleType, sample: dict[str, Any]
) -> None:
    given = sample["input"]
    seen = reference.Evidence(given, given, {})
    margin = given.get("harm_margin") or given.get("margin")
    decline = given.get("harm_margin") or given["improvement_threshold"]
    checks = ((False, f"-{margin}" if margin else decline), (True, decline))
    for reading in sample["expected"]["readings"]:
        for exchanged, limit in checks:
            units = [
                PairedUnit(cases, lowest, highest)
                for count, cases, lowest, highest in seen.unit_rows(reading, exchanged)
                for _ in range(count)
            ]
            assert len(units) == sample["expected"]["units"]
            decision = decide_paired_difference(
                units,
                independence_declared=True,
                threshold=float(limit),
                error_per_direction=float(given["error_per_direction"]),
                exact_upper=exact_upper_limit,
            )
            found = seen.exceeds(reading, limit, exchanged=exchanged)
            assert (decision.state == "at_or_above") is found, (reading, limit)


def _draw(draw: random.Random, improved: bool) -> Pairs:
    """Most cases do not change, so that the results are near the limits."""
    first = draw.choice(("pass", "pass", "fail"))
    cases = [(first, "pass" if improved else first)] * CASES
    for place in range(draw.randint(0, 14)):
        cases[place] = (draw.choice(OUTCOMES), draw.choice(OUTCOMES))
    return cases


def _blanked(draw: random.Random, cases: Pairs) -> Pairs:
    place, arm = draw.randrange(CASES), draw.randrange(2)
    pair = list(cases[place])
    pair[arm] = BLANK
    return [*cases[:place], (pair[0], pair[1]), *cases[place + 1 :]]


def _texts(cases: Pairs) -> list[str]:
    return [f"{old}>{new}" for old, new in cases]


def _check(
    make: str, answers: list[tuple[str, str]], context: object
) -> tuple[bool, bool]:
    """Compare the answer before and after one more blank."""
    (before, decision), (after, later) = answers
    accepted, rejected = after in ("better", "not_worse"), make == "harm" and decision == "reject"
    if accepted:
        assert before == after, context
    if rejected:
        assert later == "reject", context
    return accepted, rejected


@pytest.mark.parametrize("make", ["not_worse", "better", "harm"])
@pytest.mark.parametrize("missing", ["count_against_candidate", "refuse"])
def test_a_blank_never_helps_the_candidate(
    reference: ModuleType, make: str, missing: str
) -> None:
    """Replace one outcome by a blank. No result becomes better, and no `reject` goes away."""
    draw, known = random.Random(20), _tables()
    seen: list[tuple[bool, bool]] = []
    for _ in range(DRAWS):
        cases = _draw(draw, make == "better")
        answers: list[tuple[str, str]] = []
        for rows in (cases, _blanked(draw, cases)):
            given = getattr(reference, make)(CASES, *_texts(rows), missing_outcomes=missing)
            answer = reference.expected(given, known)
            answers.append((answer["result"], reference.HARM.get(answer["reason"], ("",) * 3)[2]))
        seen.append(_check(make, answers, cases))
    assert missing == "refuse" or make == "harm" or any(accepted for accepted, _ in seen)
    assert make != "harm" or any(rejected for _, rejected in seen)


@pytest.mark.parametrize("make", ["not_worse", "better"])
def test_a_blank_in_one_of_two_stages_never_helps_the_candidate(
    reference: ModuleType, make: str
) -> None:
    draw, known = random.Random(21), _tables()
    seen: list[bool] = []
    for _ in range(DRAWS):
        stages = [_draw(draw, make == "better" and first) for first in (True, False)]
        changed = list(stages)
        place = draw.randrange(2)
        changed[place] = _blanked(draw, stages[place])
        minimum = {"minimum_pairs": draw.randint(24, 30)} if make == "better" else {}
        answers: list[tuple[str, str]] = []
        for rows in (stages, changed):
            texts = [" ".join([str(CASES), *_texts(cases)]) for cases in rows]
            given = reference.staged(getattr(reference, make)(0, **minimum), *texts)
            answers.append((reference.expected(given, known)["result"], ""))
        seen.append(_check(make, answers, stages)[0])
    assert any(seen)


@pytest.mark.parametrize("make", ["not_worse", "better"])
@pytest.mark.parametrize("stop", ["not_run", "closed"])
def test_a_stage_that_is_not_evaluated_never_helps_the_candidate(
    reference: ModuleType, make: str, stop: str
) -> None:
    """A changed mark of the screen has no effect either."""
    draw, known = random.Random(23), _tables()
    for _ in range(DRAWS // 4):
        text = " ".join([str(CASES), *_texts(_draw(draw, make == "better"))])
        other = draw.choice((True, True, True, False))
        given = reference.staged(getattr(reference, make)(0), text, stop, other)
        answer = reference.expected(given, known)
        assert answer["result"] not in ("better", "not_worse"), text
        changed = reference.marked(given, known, wrong=True)
        assert reference.expected(changed, known) == answer
        assert reference.refusal(changed, known) == "SCREEN_DOES_NOT_AGREE"


@pytest.mark.parametrize("make", ["not_worse", "better", "harm"])
def test_a_confirmed_decline_stays_for_each_value_of_the_blanks(
    reference: ModuleType, make: str
) -> None:
    """Also for a plan that refuses blanks, and for a decline of one of two stages."""
    draw, known = random.Random(22), _tables()
    seen = 0
    for _ in range(DRAWS):
        cases = [("pass", "pass")] * CASES
        for place in range(draw.randint(6, 14)):
            cases[place] = ("pass", draw.choice(("fail", "fail", "fail", "infra")))
        for place in range(20, 20 + draw.randint(0, 6)):
            cases[place] = (draw.choice(OUTCOMES), draw.choice(OUTCOMES))
        filled = [
            (_value(draw, old), _value(draw, new)) for old, new in cases
        ]
        results: list[str] = []
        for rows, missing in ((cases, "refuse"), (filled, "count_against_candidate")):
            given = getattr(reference, make)(0, missing_outcomes=missing)
            text = " ".join([str(CASES), *_texts(rows)])
            if make == "harm":
                given = getattr(reference, make)(CASES, *_texts(rows), missing_outcomes=missing)
            else:
                stages = [f"{CASES} pass>pass*29 pass>{rows[0][1]}", text]
                given = reference.staged(given, *stages)
            results.append(reference.expected(given, known)["result"])
        if results[0] == "worse":
            seen += 1
            assert results[1] == "worse", cases
    assert 0 < seen < DRAWS


def _value(draw: random.Random, outcome: str) -> str:
    blanks = (BLANK, "unplanned_image", "abstained")
    return draw.choice(("pass", "fail")) if outcome in blanks else outcome


def test_the_contract_and_the_samples_name_the_same_codes(reference: ModuleType) -> None:
    text = CONTRACT.read_text()

    def part(start: str, end: str) -> str:
        return text.split(f"\n{start}\n")[1].split(f"\n{end}")[0]

    def column(section: str, place: int) -> set[str]:
        rows = [line.split(" | ") for line in section.splitlines() if line.startswith("| ")]
        return {name for row in rows for name in re.findall(r"^\|? ?`(\w+)`", row[place])}

    refusals = part("### Refused before the calculation", "### Kind of test")
    assert column(refusals, 0) == {row["code"] for row in DOCUMENT["refused"]}
    for question, section in (
        ("improvement", part("### Question `improvement`", "## Harm margin")),
        ("non_regression", part("### Question `non_regression`", "### Question `improvement`")),
    ):
        rows = [row["expected"] for row in QUESTIONS if row["input"]["question"] == question]
        assert column(section, 4) == {row["reason"] for row in rows}
        assert column(section, 3) == {row["result"] for row in rows}
    versions = part("## Versions", "### Not read any more")
    assert column(versions, 0) == {row["code"] for row in DOCUMENT["versions"]} - {None}
    removed = part("### Not read any more", "### Still read")
    short = {name.removeprefix("goppi.") for name in reference.NOT_READ}
    assert all(name.rsplit(".v", 1)[0] in removed for name in short)
    notices = {name for row in SAMPLES for name in row["expected"]["notices"]}
    assert column(part("### Notices", "## Versions"), 0) == notices
    harm = part("## Harm margin in eosa alone", "## Conclusion")
    codes = {code for _, code, _ in reference.HARM.values() if code}
    assert column(harm, 2) == codes
    assert {row["expected"]["reason"] for row in HARMS} == set(reference.HARM)
    assert all(f"`{name}`" in text for name in reference.READINGS)


def test_each_outcome_of_the_table_has_a_sample_for_each_question_and_arm(
    reference: ModuleType,
) -> None:
    names = {sample["name"] for sample in QUESTIONS}
    for outcome in (*reference.CLASSES, BLANK, "no_record"):
        for question in ("improvement", "non-regression"):
            for arm in ("baseline", "candidate"):
                assert f"row-{question}-{outcome}-{arm}" in names


def test_the_samples_that_show_a_limit_have_an_answer_on_each_side() -> None:
    results = {row["name"]: row["expected"]["result"] for row in QUESTIONS}
    values = [name for name in results if name.startswith("value-")]
    limits = {name.rsplit("-", 1)[0] for name in values}
    answers: Callable[[str], list[str]] = lambda limit: [  # noqa: E731
        results[name] for name in values if name.rsplit("-", 1)[0] == limit
    ]
    assert limits and all(answers(limit) == ["unchanged", "better"] for limit in limits)
