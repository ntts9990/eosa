"""Check the shared samples of the comparison question.

The script that makes the file does not import eosa. This file runs it again, compares its
calculation with the functions of eosa, and checks the claims of the contract about blanks.
"""

from __future__ import annotations

import importlib.util
import json
import random
import re
from collections.abc import Callable, Iterator
from itertools import product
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
    stage = sample["expected"]["stage"]
    seen = reference.Evidence(given["stages"][stage] if stage else given, given, {})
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


def _changed(value: Any, where: tuple[Any, ...] = ()) -> Iterator[tuple[str, Any, Any]]:
    """Give the record once for each field: without it, with null, and with another type."""
    if isinstance(value, list):
        for place, item in enumerate(cast(list[Any], value)):
            for path, old, new in _changed(item, (*where, place)):
                yield path, old, [*value[:place], new, *value[place + 1 :]]
    if not isinstance(value, dict):
        return
    record = cast(dict[str, Any], value)
    for name, held in record.items():
        path = ".".join(map(str, (*where, name)))
        yield f"{path} left out", held, {k: v for k, v in record.items() if k != name}
        other: list[Any] = [None, "no", [], {}]
        other += [int(held)] if isinstance(held, bool) else []
        other += [str(held)] if isinstance(held, int) else []
        for wrong in other:
            if type(wrong) is not type(held) or wrong != held:
                yield f"{path} is {wrong!r}", held, record | {name: wrong}
        for inner, old, new in _changed(held, (*where, name)):
            yield inner, old, record | {name: new}
    yield f"{'.'.join(map(str, where))} has a new field", None, record | {"new_field": True}


@pytest.mark.parametrize(
    "name",
    [
        "stages-not-worse-equal",
        "stages-better-met",
        "equal-30",
        "size-200-16-improved",
        "harm-30-8",
        "harm-one-group-of-two",
    ],
)
def test_no_field_can_be_left_out_or_have_another_form(reference: ModuleType, name: str) -> None:
    """Each such record is refused, or the changed value has a reading that never helps."""
    known = _tables()
    given = next(row["input"] for row in SAMPLES if row["name"] == name)
    assert reference.refusal(given, known) is None
    allowed: set[str] = set()
    for change, _, record in _changed(given):
        code = reference.refusal(record, known)
        permitted = ("left out", "is 'no'", "is []", "is {}")
        if "stages" in given and change == "independence_declared is None":
            assert code == "SCREEN_DOES_NOT_AGREE"
        elif change == "stages has a new field":
            assert code == "STAGES_REQUIRED"
        elif not change.endswith(permitted) and code is not None:
            assert code == "RECORD_FORM_INVALID", change  # The form comes before each value.
        if code is not None:
            continue
        allowed.add(change)
        if change.endswith("outcomes is []"):  # Each planned case then has two blanks.
            assert reference.expected(record, known)["result"] not in ("better", "not_worse")
            allowed.remove(change)
        elif "independence" in change:
            assert reference.expected(record, known)["result"] == "not_available"
        elif "order" in change:
            assert "order_not_kept" in reference.expected(record, known)["notices"]
    # In a record of goppi the mark of the screen then no longer agrees.
    unknown: set[str] = set() if "stages" in given else {"independence_declared is None"}
    unknown |= set() if given["mixed_order_kept"] is None else {"mixed_order_kept is None"}
    unknown |= {"screen_requires is []"} if given.get("screen_requires") else set()
    names = {c for c in allowed if c.split(" ")[0].rsplit(".", 1)[-1] in ("baseline", "candidate")}
    assert allowed - names == unknown
    assert all(change.endswith("is 'no'") for change in names)


type Place = tuple[str, ...]


def _places(value: Any, where: Place = ()) -> Iterator[tuple[Place, Any]]:
    """Give each field with its place. The places in a list are `0`, `1`, ..."""
    named: dict[str, Any] = {}
    if isinstance(value, dict):
        named = cast(dict[str, Any], value)
    elif isinstance(value, list):
        named = {str(place): item for place, item in enumerate(cast(list[Any], value))}
    for name, held in named.items():
        yield (*where, name), held
        yield from _places(held, (*where, name))


def _edited(record: dict[str, Any], *edits: tuple[Place, Any]) -> dict[str, Any] | None:
    """Copy the record with other values. The value `...` removes the field."""
    copy = json.loads(json.dumps(record))
    for place, new in edits:
        outer = dict(_places(copy)).get(place[:-1]) if place[1:] else copy
        if not isinstance(outer, dict):
            return None
        inner = cast(dict[str, Any], outer)
        if new is ...:
            inner.pop(place[-1], None)
        else:
            inner[place[-1]] = new
    return copy


def _single_cases(shown: dict[str, Any]) -> dict[str, Any]:
    """Write the cases of a stage as groups with one case."""
    rest = {k: v for k, v in shown.items() if k not in ("planned_cases", "outcomes")}
    rows = shown.get("outcomes", [{"cases": shown["planned_cases"]}])
    groups = [
        {"count": row["cases"], "planned_cases": 1}
        | ({"outcomes": [row | {"cases": 1}]} if "outcomes" in shown else {})
        for row in rows
    ]
    return rest | {"groups": groups}


def _corrections(record: dict[str, Any]) -> Iterator[dict[str, Any] | None]:
    """Give the record with one correction. The kind of test and the source have two fields."""
    pool: dict[Place, dict[str, Any]] = {}
    for sample in SAMPLES:
        for place, value in _places(sample["input"]):
            pool.setdefault(place, {})[json.dumps(value)] = value
    for place, _ in _places(record):
        yield _edited(record, (place, ...))
    meaning, stated = ("one_means",), ("one_means_of_the_input",)
    yield _edited(record, (meaning, "pass"), (stated, "pass"))
    sources: tuple[tuple[str, Any], ...] = (
        ("external", ...),
        ("eosa", ...),
        ("goppi", []),
        ("goppi", ["target_improvement"]),
    )
    for source, required in sources:
        yield _edited(record, (("source",), source), (("screen_requires",), required))
    for place, value in _places(record):
        if place[:-1] == ("stages",) and "planned_cases" in value:
            yield _edited(record, (place, _single_cases(value)))
    for place, values in sorted(pool.items(), key=lambda item: len(item[1])):
        for text in sorted(values, key=len)[:40]:
            yield _edited(record, (place, values[text]))


REFUSED = cast(list[dict[str, Any]], DOCUMENT["refused"])


@pytest.mark.parametrize("sample", REFUSED, ids=[row["name"] for row in REFUSED])
def test_each_refused_sample_has_one_error(reference: ModuleType, sample: dict[str, Any]) -> None:
    """A second error could hide a wrong order. Only the samples of the order can have two."""
    known = _tables()
    given = sample["input"]
    assert reference.refusal(given, known) == sample["code"]
    assert sample["name"].startswith("first-code-") or any(
        record is not None and reference.refusal(record, known) is None
        for record in _corrections(given)
    )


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
    claims = {row["code"] for row in DOCUMENT["required_claims"]} - {None}
    assert column(refusals, 0) == {row["code"] for row in DOCUMENT["refused"]} | claims
    order = re.findall(r"^\| `([A-Z_]+)`", refusals, re.MULTILINE)
    assert [code for code in order if code in reference.PROBLEM_ORDER] == list(
        reference.PROBLEM_ORDER
    )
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
    reasons = {row["conclusion_reason"] for row in DOCUMENT["conclusions"]} - {None}
    assert column(part("## Conclusion", "## Text below"), 3) == reasons
    fields = part("### Form of a record", "### Form of a value")
    named = set(re.findall(r"`([A-Z_]{6,})`", fields)) - {"INVALID_JSON_INPUT"}
    assert named <= column(refusals, 0)
    harm = part("## Harm margin in eosa alone", "## Conclusion")
    codes = {code for _, code, _ in reference.HARM.values() if code}
    assert column(harm.split("### More than one choice")[0], 2) == codes
    assert {row["expected"]["reason"] for row in HARMS} == set(reference.HARM)
    assert all(f"`{name}`" in text for name in reference.READINGS)


def test_the_table_of_the_claims_and_the_samples_agree() -> None:
    """Each cell of the table permits a claim for a stage, or it does not."""
    text = CONTRACT.read_text().split("### Claims that a plan requires\n")[1].split("\n### ")[0]
    rows = [line.split(" | ") for line in text.splitlines() if line.startswith("| ")][2:]
    cells = {row[0].removeprefix("| ").strip("`"): row[1] for row in rows}
    for row in DOCUMENT["required_claims"]:
        given = row["input"]
        required = [(stage, name) for stage in ("held_in", "held_out") for name in given[stage]]
        permitted = all(
            f"`{stage}`" in cell and (f"`{given['question']}`" in cell or "two questions" in cell)
            for stage, name in required
            for cell in [cells.get(name, cells["Each name that is not in this table"])]
        )
        assert permitted is (row["code"] is None), row["name"]
    named = {name for row in DOCUMENT["required_claims"] for name in row["input"]["held_in"]}
    assert set(cells) - {"Each name that is not in this table"} < named


def test_the_lock_knows_each_code_of_a_plan(reference: ModuleType) -> None:
    codes = {row["code"] for row in (*DOCUMENT["plans"], *DOCUMENT["required_claims"])}
    assert codes - {None} <= reference._codes_of("lock")
    assert {"STAGES_REQUIRED", "RECORD_FORM_INVALID", None} < codes


def test_the_new_policy_names_each_field_of_the_comparison_policies(reference: ModuleType) -> None:
    text = CONTRACT.read_text().split("### The new policy of eosa\n")[1].split("\n## ")[0]
    named = set(re.findall(r"^\| `(\w+)` \|", text, re.MULTILINE))
    assert named == set(reference.POLICY_FORM)
    for version in ("v1", "v4"):
        path = ROOT / f"contracts/statistics_synthesis_policy.{version}.schema.json"
        schema = json.loads(path.read_text())
        if version == "v4":
            assert set(schema["properties"]) == named
        assert set(schema["properties"]) <= named
        assert set(schema["required"]) <= named - {"multiverse", "test_family"}


def test_a_policy_has_only_the_codes_for_a_policy(reference: ModuleType) -> None:
    """The column "Where" says which lines eosa applies when it reads a policy."""
    rows = DOCUMENT["policies"]
    assert {row["code"] for row in rows} - {None} == reference._codes_of("policy")
    only = [row for row in rows if row["input"].get("compare_versions", ...) is None]
    accepted = {row["input"]["one_means"] for row in only if row["code"] is None}
    assert accepted == {"pass", "bad_event"}


def test_a_record_problem_does_not_contradict_its_input() -> None:
    for row in DOCUMENT["refused"]:
        given = row["input"]
        problem = given.get("record_problem", "")
        assert "with_groups" not in problem or given["grouped"] is True
        assert "two_stages" not in problem or set(given["stages"]) == {"held_in", "held_out"}
        assert "run" not in problem or given["source"] != "goppi" or "stages" not in given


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


def _reverse_stages(record: dict[str, Any]) -> dict[str, Any]:
    stages = record["stages"]
    ordered = {name: stages[name] for name in reversed(list(stages))}
    return record | {"stages": ordered}


def test_reversing_stage_keys_never_changes_expected_or_refusal(reference: ModuleType) -> None:
    """JSON key order in `stages` must never alter stage precedence or reachability checks."""
    known = _tables()
    staged_samples = [row for row in QUESTIONS if "stages" in row["input"]]
    assert staged_samples
    for row in staged_samples:
        reversed_input = _reverse_stages(row["input"])
        assert list(reversed_input["stages"]) != list(row["input"]["stages"])
        assert reference.refusal(reversed_input, known) is None, row["name"]
        assert reference.expected(reversed_input, known) == row["expected"], row["name"]
    staged_refused = [
        row
        for row in REFUSED
        if isinstance(row["input"].get("stages"), dict) and len(row["input"]["stages"]) > 1
    ]
    assert staged_refused
    for row in staged_refused:
        reversed_input = _reverse_stages(row["input"])
        assert reference.refusal(reversed_input, known) == row["code"], row["name"]
    sample = next(
        row for row in QUESTIONS if row["name"] == "stages-better-held-out-equal-reversed-keys"
    )
    assert list(sample["input"]["stages"]) == ["held_out", "held_in"]
    assert sample["expected"]["result"] == "unchanged"
    assert sample["expected"]["stage"] == "held_out"
    asymmetric = next(
        row for row in QUESTIONS if row["name"] == "stages-not-worse-held-in-small-reversed-keys"
    )
    assert list(asymmetric["input"]["stages"]) == ["held_out", "held_in"]
    assert reference.refusal(asymmetric["input"], known) is None
    assert asymmetric["expected"]["result"] == "not_worse"
    assert asymmetric["expected"]["stage"] == "held_out"


def test_blocked_notices_require_held_in_other_claims_and_stopped_stage_matches() -> None:
    by_name = {row["name"]: row["expected"] for row in QUESTIONS}
    for name in (
        "stages-not-worse-screen-not-passed-held-out-blanks",
        "stages-not-worse-screen-not-passed-held-out-stops",
        "stages-not-worse-screen-not-passed-held-out-stops-and-blanks",
    ):
        assert by_name[name]["result"] == "inconclusive"
        assert by_name[name]["stage"] == "held_out"
        assert not [n for n in by_name[name]["notices"] if n.startswith("blocked_")]
    assert by_name["stages-not-worse-held-out-worse-with-a-stop"]["stage"] == "held_out"
    assert by_name["stages-not-worse-held-out-worse-with-a-stop"]["notices"] == [
        "blocked_by_stopped_baseline"
    ]
    assert by_name["stages-better-held-in-by-a-stop-order-unknown"]["stage"] == "held_in"
    assert by_name["stages-better-held-out-by-a-stop-order-unknown"]["stage"] == "held_out"
    assert by_name["stages-better-decline-by-stops-order-unknown"]["stage"] == "held_out"


def test_plan_drop_rate_and_policy_large_number_exemptions(reference: ModuleType) -> None:
    plans = {row["name"]: row for row in DOCUMENT["plans"]}
    assert plans["no-stages"]["code"] == "STAGES_REQUIRED"
    assert plans["no-stages-with-case-drop-rate"]["code"] == "STAGES_REQUIRED"
    assert plans["first-code-stages-before-case-drop-rate"]["code"] == "STAGES_REQUIRED"
    for name in (
        "stages-is-null",
        "first-code-form-before-stages-case-drop-rate-is-a-number",
        "first-code-form-before-stages-case-drop-rate-is-null",
        "first-code-form-before-stages-case-drop-rate-too-large",
        "first-code-form-before-no-stages-case-drop-rate-is-null",
        "first-code-form-before-no-stages-case-drop-rate-is-a-number",
        "first-code-form-before-no-stages-case-drop-rate-too-large",
    ):
        assert plans[name]["code"] == "RECORD_FORM_INVALID", name
        assert reference.plan_refusal(plans[name]["input"]) == "RECORD_FORM_INVALID", name
    policies = {row["name"]: row for row in DOCUMENT["policies"]}
    for name in (
        "violation-rate-large-number",
        "multiverse-large-number",
        "test-family-large-number",
    ):
        assert policies[name]["code"] is None, name
        assert reference.policy_refusal(policies[name]["input"]) is None, name


def test_all_392_multiverse_combinations_follow_the_table(reference: ModuleType) -> None:
    named = ("finding", "code", "conclusion")
    entries = [dict(zip(named, values, strict=True)) for values in reference.HARM.values()]
    checked = 0
    for count in (2, 3):
        for combo in product(entries, repeat=count):
            checked += 1
            choices = list(combo)
            got = reference.joined(choices)
            findings = {c["finding"] for c in choices}
            conclusions = {c["conclusion"] for c in choices}
            all_codes = list(dict.fromkeys(c["code"] for c in choices if c["code"]))
            if conclusions == {"reject"}:
                assert got["conclusion"] == "reject"
                assert got["codes"] == all_codes
                if len(findings) == 1:
                    assert got["finding"] == choices[0]["finding"]
                elif findings <= {"harm_established", "harm_with_blanks"}:
                    assert got["finding"] == "harm_with_blanks"
                else:
                    assert got["finding"] == "undetermined"
            elif len(findings) == 1 and len(conclusions) == 1:
                assert got == {
                    "finding": choices[0]["finding"],
                    "codes": all_codes,
                    "conclusion": "needs_human_review",
                }
            else:
                rejected_codes = {c["code"] for c in choices if c["conclusion"] == "reject"}
                expected_codes = [c for c in all_codes if c not in rejected_codes] + [
                    "MULTIVERSE_UNSTABLE"
                ]
                assert got == {
                    "finding": "undetermined",
                    "codes": expected_codes,
                    "conclusion": "needs_human_review",
                }
    assert checked == len(entries) ** 2 + len(entries) ** 3


def test_versions_cover_external_paired_and_old_lock_without_purpose(
    reference: ModuleType,
) -> None:
    still_read = CONTRACT.read_text().split("### Still read\n")[1].split("\n### ")[0]
    by_input = {
        json.dumps(row["input"], sort_keys=True): row["code"] for row in DOCUMENT["versions"]
    }
    for schema in (
        "eosa.statistics_paired_external_report.v1",
        "eosa.statistics_paired_external_ledger.v1",
    ):
        assert f"`{schema}`" in still_read
        assert (ROOT / f"contracts/{schema}.schema.json").is_file()
        key = json.dumps({"action": "read", "version": schema}, sort_keys=True)
        assert by_input[key] is None
    old_continue = {
        "version": "goppi.measurement_policy.v2",
        "action": "continue",
        "stated_for_the_gate": True,
    }
    assert by_input[json.dumps(old_continue, sort_keys=True)] == "VERSION_ONLY_FOR_THE_GATE"
    assert reference.version_refusal(old_continue) == "VERSION_ONLY_FOR_THE_GATE"
    assert (
        reference.version_refusal(old_continue | {"lock_stated_for_the_gate": False})
        == "VERSION_ONLY_FOR_THE_GATE"
    )
    assert reference.version_refusal(old_continue | {"lock_stated_for_the_gate": True}) is None
