"""Check the shared samples of the comparison question. No command uses them yet.

The script that makes the file does not import eosa. This file runs it again, compares its
calculation with the functions of eosa, and checks the claims of the contract about blanks.
"""

from __future__ import annotations

import importlib.util
import json
import random
import re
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
SAMPLES = cast(list[dict[str, Any]], [*DOCUMENT["samples"], *DOCUMENT["harm_samples"]])
OUTCOMES = ("pass", "fail", "agent_timeout", "agent_answer", "unplanned_image", "infrastructure")
BLANK = "infrastructure"
DRAWS = 1500


@pytest.fixture(scope="module")
def reference() -> ModuleType:
    path = ROOT / DOCUMENT["reference"]["script"]
    spec = importlib.util.spec_from_file_location("comparison_question_reference", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_script_makes_the_committed_file(reference: ModuleType) -> None:
    assert cast(str, reference.render()) == FILE.read_text()


@pytest.mark.parametrize(
    "row", DOCUMENT["tables"], ids=lambda row: f"{row['planned_cases']}-{row['threshold']}"
)
def test_eosa_calculates_the_same_tables(row: dict[str, Any]) -> None:
    table = paired_case_table(
        row["planned_cases"], threshold=row["threshold"], error_per_direction=row["error"]
    )
    assert list(table.required_improved) == row["required_improved"]


def test_eosa_gives_the_same_state_for_each_group_sample(reference: ModuleType) -> None:
    checked = 0
    for sample in SAMPLES:
        given = sample["input"]
        if "groups" not in given:
            continue
        seen = reference.Evidence(given, {})
        margin = given.get("harm_margin") or given.get("margin")
        decline = given.get("harm_margin") or given["improvement_threshold"]
        for reading in DOCUMENT["samples"][0]["expected"]["readings"]:
            for exchanged, limit in ((False, f"-{margin}" if margin else decline), (True, decline)):
                units: list[PairedUnit] = []
                for count, size, slots in seen.groups:
                    improved, worsened = seen.changes(slots, reading, None)
                    change = worsened - improved if exchanged else improved - worsened
                    units += [PairedUnit(size, change, change)] * count
                decision = decide_paired_difference(
                    units,
                    independence_declared=True,
                    threshold=float(limit),
                    error_per_direction=float(given["error_per_direction"]),
                    exact_upper=exact_upper_limit,
                )
                found = seen.exceeds(reading, limit, exchanged=exchanged)
                assert (decision.state == "at_or_above") is found, (sample["name"], reading, limit)
                checked += 1
    assert checked > 0


@pytest.mark.parametrize("make", ["not_worse", "better", "harm"])
@pytest.mark.parametrize("missing", ["count_against_candidate", "refuse"])
def test_a_blank_never_helps_the_candidate(
    reference: ModuleType, make: str, missing: str
) -> None:
    """Replace one outcome by a blank. No result becomes better, and no `reject` goes away."""
    draw = random.Random(20)
    known = {
        (row["planned_cases"], row["threshold"]): row["required_improved"]
        for row in DOCUMENT["tables"]
    }
    accepted = rejected = 0
    for _ in range(DRAWS):
        # Most cases do not change, so that the results are near the limits.
        first = draw.choice(("pass", "pass", "fail"))
        cases = [(first, "pass" if make == "better" else first)] * 30
        for place in range(draw.randint(0, 14)):
            cases[place] = (draw.choice(OUTCOMES), draw.choice(OUTCOMES))
        place, arm = draw.randrange(30), draw.randrange(2)
        blanked = list(cases)
        pair = list(cases[place])
        pair[arm] = BLANK
        blanked[place] = (pair[0], pair[1])
        found: list[tuple[str, str]] = []
        for rows in (cases, blanked):
            given = getattr(reference, make)(
                30, *(f"{old}>{new}*1" for old, new in rows), missing_outcomes=missing
            )
            answer = reference.expected(given, known)
            found.append((answer["result"], reference.HARM.get(answer["reason"], ("",) * 3)[2]))
        (before, decision), (after, later) = found
        if after in ("better", "not_worse"):
            accepted += 1
            assert before == after, (cases, place, arm)
        if make == "harm" and decision == "reject":
            rejected += 1
            assert later == "reject", (cases, place, arm)
    assert make == "harm" or missing == "refuse" or accepted > 0
    assert make != "harm" or rejected > 0


def test_the_contract_and_the_samples_name_the_same_codes(reference: ModuleType) -> None:
    text = CONTRACT.read_text()
    codes = {row["code"] for row in DOCUMENT["refused"]}
    used = {sample["expected"]["reason"] for sample in SAMPLES}
    used |= {notice for sample in SAMPLES for notice in sample["expected"]["notices"]}
    used |= {code for _, code, _ in reference.HARM.values() if code}
    assert {code for code in codes | used if f"`{code}`" not in text} == set()
    refusals = text.split("### Refused before the calculation")[1].split("### Kind of test")[0]
    assert set(re.findall(r"`([A-Z][A-Z_]+[A-Z])`", refusals)) == codes
    # Each reason of the two result tables and of the harm table has a sample.
    reasons = {sample["expected"]["reason"] for sample in DOCUMENT["harm_samples"]}
    assert reasons == set(reference.HARM)


def test_each_outcome_of_the_table_has_a_sample_for_each_question_and_arm(
    reference: ModuleType,
) -> None:
    names = {sample["name"] for sample in DOCUMENT["samples"]}
    for outcome in (*reference.CLASSES, "infrastructure"):
        for question in ("improvement", "non-regression"):
            for arm in ("baseline", "candidate"):
                assert f"row-{question}-{outcome}-{arm}" in names
