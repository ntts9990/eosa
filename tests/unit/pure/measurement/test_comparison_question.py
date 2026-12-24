"""The function of the comparison question gives each answer of the contract."""

from __future__ import annotations

import json
import random
import re
from collections.abc import Sequence
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any, cast, get_args

import pytest
from _repo_paths import repo_root

from eosa.instrument.evidence import comparison_question as module
from eosa.instrument.evidence.comparison_question import (
    HARM_TABLE,
    Answer,
    ArmSlots,
    ComparisonInputError,
    ComparisonRefusal,
    LockedValues,
    Pair,
    Source,
    answer_question,
    check_outcome_meaning,
    conclusion,
    harm_finding,
    non_regression_from_stages,
)
from eosa.instrument.evidence.outcome_classes import OUTCOME_TABLE, slot_class
from eosa.instrument.evidence.paired_case_decision import paired_case_table

ROOT = repo_root(Path(__file__).resolve())
DOCUMENT = cast(
    dict[str, Any],
    json.loads((ROOT / "fixtures/conformance/comparison-question-v1/samples.json").read_text()),
)
CONTRACT = (ROOT / "docs/contract/COMPARISON_QUESTION_V1.md").read_text()
SAMPLES = cast(list[dict[str, Any]], [*DOCUMENT["samples"], *DOCUMENT["harm_samples"]])
OUTCOMES = (*(outcome for outcome in OUTCOME_TABLE if outcome != "asked"), "infrastructure")
# A person or a gate reads the results of one rank in the same way.
RANK = {
    "worse": 0,
    "unchanged": 1,
    "inconclusive": 1,
    "not_available": 1,
    "better": 2,
    "not_worse": 2,
}
type Units = list[list[Pair]]


def name_of(row: dict[str, Any]) -> str:
    return cast(str, row["name"])


def pairs(rows: list[dict[str, Any]]) -> list[Pair]:
    return [(row["baseline"], row["candidate"]) for row in rows for _ in range(row["cases"])]


def locked_values(given: dict[str, Any], sizes: Sequence[int]) -> LockedValues:
    names = ("improvement_threshold", "margin", "harm_margin", "violation_value", "stage")
    return LockedValues(
        one_means=given.get("one_means"),
        question=given.get("question"),
        unit_sizes=tuple(sizes),
        error_per_direction=given["error_per_direction"],
        missing_outcomes=given["missing_outcomes"],
        independence_declared=given["independence_declared"],
        control_arm=given.get("control_arm", False),
        **{name: given[name] for name in names if name in given},
    )


def answer_sample(given: dict[str, Any]) -> Answer:
    if "groups" in given:
        units = [pairs(row["outcomes"]) for row in given["groups"] for _ in range(row["count"])]
        sizes = [row["planned_cases"] for row in given["groups"] for _ in range(row["count"])]
    else:
        units = [[pair] for pair in pairs(given["outcomes"])]
        sizes = [1] * given["planned_cases"]
        units += [[]] * (len(sizes) - len(units))
    return answer_question(
        locked_values(given, sizes),
        units,
        mixed_order_kept=given["mixed_order_kept"],
        source=given["source"],
        cases_with_one_run_for_two_arms=given.get("cases_with_one_run_for_two_arms", 0),
    )


def slot_counts(arm: ArmSlots) -> dict[str, int]:
    others = dict(arm.stopped_or_failed)
    timeouts = others.pop("agent_timeout", 0)
    return {
        "agent_timeout": timeouts,
        "other_failed_slots": sum(others.values()),
        "blanks": sum(arm.blanks.values()),
    }


@pytest.mark.parametrize("sample", SAMPLES, ids=name_of)
def test_each_shared_sample_gives_its_expected_answer(sample: dict[str, Any]) -> None:
    answer = answer_sample(sample["input"])
    found: dict[str, Any] = {
        "readings": {name: asdict(counts) for name, counts in answer.readings.items()},
        "slots": {
            "baseline": slot_counts(answer.baseline),
            "candidate": slot_counts(answer.candidate),
        },
        "result": answer.result,
        "reason": answer.reason,
        "notices": list(answer.notices),
    }
    if "harm_margin" in sample["input"]:
        found |= asdict(harm_finding(answer))
    assert found == sample["expected"]


@pytest.mark.parametrize("sample", DOCUMENT["refused"], ids=name_of)
def test_each_refused_sample_gives_its_code(sample: dict[str, Any]) -> None:
    given = sample["input"]
    with pytest.raises(ComparisonRefusal) as refusal:
        if "planned_cases" in given:
            answer_sample(given)
        else:
            # This policy has no comparison.
            check_outcome_meaning(given["one_means"], given["violation_value"])
    assert refusal.value.code == sample["code"]


# The contract gets these codes next. The tests below have an input for each of them.
WITHOUT_SAMPLE = {
    "HARM_MARGIN_WITH_QUESTION",
    "IMPROVEMENT_THRESHOLD_INVALID",
    "ERROR_INVALID",
    "MISSING_OUTCOMES_INVALID",
}


def test_each_refusal_code_has_a_sample() -> None:
    codes = {row["code"] for row in DOCUMENT["refused"]}
    assert codes | WITHOUT_SAMPLE == set(get_args(module.RefusalCode.__value__))


@pytest.mark.parametrize(
    "row",
    DOCUMENT["conclusions"],
    ids=lambda row: "-".join(str(value) for value in list(row.values())[:4]),
)
def test_each_combination_gives_its_conclusion(row: dict[str, Any]) -> None:
    found = conclusion(
        row["question"],
        row["result"],
        required_conditions_met=row["required_conditions_met"],
        eosa_check=row["eosa_check"],
    )
    assert found == row["conclusion"]


@pytest.mark.parametrize(
    "row", DOCUMENT["tables"], ids=lambda row: f"{row['planned_cases']}-{row['threshold']}"
)
def test_each_shared_table_is_the_table_of_the_calculation(row: dict[str, Any]) -> None:
    table = paired_case_table(
        row["planned_cases"], threshold=row["threshold"], error_per_direction=row["error"]
    )
    assert list(table.required_improved) == row["required_improved"]


def test_a_result_of_the_other_question_is_refused() -> None:
    for question, result in (("improvement", "not_worse"), ("non_regression", "better")):
        found = conclusion(
            cast(Any, question),
            cast(Any, result),
            required_conditions_met=True,
            eosa_check="passed",
        )
        assert found == "refused"


def table_after(heading: str) -> list[list[str]]:
    """Read the first table after a heading or a sentence of the contract."""
    lines = CONTRACT.split(heading, 1)[1].splitlines()
    start = next(place for place, line in enumerate(lines) if line.startswith("|"))
    rows: list[list[str]] = []
    for line in lines[start + 2 :]:
        if not line.startswith("|"):
            break
        rows.append([cell.strip() for cell in line.strip("|").split("|")])
    return rows


def test_the_outcome_table_is_the_table_of_the_contract() -> None:
    written: dict[str, list[str]] = {}
    for row in table_after("No other place in a program decides the class."):
        name = re.match(r"`([a-z_]+)`", row[1])
        written["asked" if row[0] == "`asked`" else name[1] if name else "other"] = row[2:]
    found = {
        outcome: [
            slot_class(outcome, question, arm)
            for question in ("improvement", "non_regression")
            for arm in ("baseline", "candidate")
        ]
        for outcome in (*OUTCOME_TABLE, "other")
    }
    assert found == written


def test_the_readings_are_the_table_of_the_contract() -> None:
    written = {
        (row[0], arm): {
            name: value == "pass"
            for name, value in zip(("blanks_for", "blanks_against", "strict"), row[2:], strict=True)
        }
        for row in table_after("Only this table defines them")
        for arm in (("baseline", "candidate") if "two arms" in row[1] else (row[1].lower(),))
    }
    known = module._READINGS  # pyright: ignore[reportPrivateUsage]
    found = {
        key: {name: value for name, value in values.items() if name != "strict_blanks_for"}
        for key, values in known.items()
    }
    assert cast(object, found) == written
    # The fourth reading is `strict`, but a blank has its value of `blanks_for`.
    for (kind, _), values in known.items():
        usual = "blanks_for" if kind == "blank" else "strict"
        assert values["strict_blanks_for"] is values[usual]


def test_the_harm_table_is_the_table_of_the_contract() -> None:
    written = {
        tuple(re.findall(r"`([a-z_]+)`", row[0])): [cell.strip("`") for cell in row[1:]]
        for row in table_after("## Harm margin in eosa alone")
    }
    # Two rows have a result with one reason only, so the contract does not name the reason.
    for result, reason in (("not_worse", "margin_met"), ("worse", "decline_confirmed")):
        written[result, reason] = written.pop((result,))
    found = {
        key: [row.finding, row.code or "none", row.conclusion] for key, row in HARM_TABLE.items()
    }
    assert cast(object, found) == written


def lock(
    question: str = "non_regression", *, sizes: Any = (1,) * 30, **change: Any
) -> LockedValues:
    """Give the values of the usual test. The question `harm` is a policy of eosa."""
    given: dict[str, Any] = {
        "one_means": "pass",
        "error_per_direction": "0.05",
        "missing_outcomes": "count_against_candidate",
        "independence_declared": True,
    }
    if question == "harm":
        given |= {"harm_margin": "0.2"}
    else:
        given |= {"question": question, "improvement_threshold": "0.05"}
    if question == "non_regression":
        given |= {"margin": "0.2"}
    return locked_values(given | change, sizes)


def singles(*rows: tuple[str, str, int]) -> Units:
    return [[(baseline, candidate)] for baseline, candidate, count in rows for _ in range(count)]


def ask(
    locked: LockedValues, units: Units, order: bool | None = True, source: Source = "goppi"
) -> Answer:
    return answer_question(locked, units, mixed_order_kept=order, source=source)


def draw_units(draw: random.Random, question: str, sizes: Sequence[int], steps: int) -> Units:
    """Give outcomes near the limits of the results: most cases have a usual pair."""
    usual = draw.choice(
        [("pass", "pass"), ("fail", "pass"), ("pass", "fail"), ("agent_timeout", "pass")]
        if question == "improvement"
        else [("pass", "pass"), ("pass", "pass"), ("pass", "fail"), ("fail", "fail")]
    )
    share = draw.random()
    flat: list[Pair] = [
        usual if draw.random() < share else ("pass", "pass") for _ in range(sum(sizes))
    ]
    for _ in range(draw.randint(0, steps)):
        flat[draw.randrange(len(flat))] = (draw.choice(OUTCOMES), draw.choice(OUTCOMES))
    units: Units = []
    for size in sizes:
        units.append([flat.pop() for _ in range(size)])
    return units


SHAPES = {"cases": (1,) * 30, "groups": (3,) * 38 + (1,) * 4}
# A candidate outcome and one that is worse for it. The same for the baseline.
WORSE_CANDIDATE = [
    *(("pass", outcome) for outcome in OUTCOMES if outcome != "pass"),
    *((blank, "fail") for blank in ("unplanned_image", "infrastructure")),
]
WORSE_BASELINE = [(outcome, "pass") for outcome in OUTCOMES if outcome != "pass"]


@pytest.mark.parametrize("shape", SHAPES)
@pytest.mark.parametrize("question", ["non_regression", "improvement", "harm"])
def test_one_worse_outcome_of_the_candidate_never_gives_a_better_answer(
    question: str, shape: str
) -> None:
    """Change one slot to an outcome that is worse for the candidate, in each possible way.

    With `refuse`, a recorded failure in the place of a blank removes the reason of the
    refusal. That is a new outcome and not a worse one, so these steps are for the default.
    """
    draw = random.Random(f"{question} {shape}")
    locked = lock(question, sizes=SHAPES[shape])
    ranks: set[int] = set()
    changed = 0
    for _ in range(120 if shape == "cases" else 25):
        units = draw_units(draw, question, SHAPES[shape], 12)
        order = draw.choice((True, False, None))
        before = ask(locked, units, order)
        ranks.add(RANK[before.result])
        for arm, steps in ((1, WORSE_CANDIDATE), (0, WORSE_BASELINE)):
            for old, new in steps:
                places = [
                    (row, column)
                    for row, unit in enumerate(units)
                    for column, pair in enumerate(unit)
                    if pair[arm] == old
                ]
                if not places:
                    continue
                row, column = draw.choice(places)
                pair = list(units[row][column])
                pair[arm] = new
                worse = [list(unit) for unit in units]
                worse[row][column] = (pair[0], pair[1])
                after = ask(locked, worse, order)
                assert RANK[after.result] <= RANK[before.result], (units, row, arm, old, new)
                changed += RANK[after.result] < RANK[before.result]
                # A blank can hide a confirmed decline, but it never removes a `reject`.
                if question == "harm" and harm_finding(before).conclusion == "reject":
                    assert harm_finding(after).conclusion == "reject", (units, row, arm, old, new)
    assert ranks == {0, 1, 2}
    assert changed > 0


@pytest.mark.parametrize("missing", ["count_against_candidate", "refuse"])
@pytest.mark.parametrize("question", ["non_regression", "improvement", "harm"])
def test_a_blank_in_the_place_of_an_outcome_never_helps(question: str, missing: str) -> None:
    draw = random.Random(f"blank {question} {missing}")
    locked = lock(question, missing_outcomes=missing)
    accepted = rejected = 0
    for _ in range(400):
        units = draw_units(draw, question, locked.unit_sizes, 10)
        order = draw.choice((True, False, None))
        before = ask(locked, units, order)
        blanked = [list(unit) for unit in units]
        row, arm = draw.randrange(30), draw.randrange(3)
        old, new = units[row][0]
        change: list[list[Pair]] = [[("infrastructure", new)], [(old, "infrastructure")], []]
        blanked[row] = change[arm]
        after = ask(locked, blanked, order)
        if RANK[after.result] == 2:  # noqa: PLR2004
            accepted += 1
            assert RANK[before.result] == 2, (units, row, arm)  # noqa: PLR2004
        if question == "harm" and harm_finding(before).conclusion == "reject":
            rejected += 1
            assert harm_finding(after).conclusion == "reject", (units, row, arm)
    # With `refuse`, no answer with a blank is accepted.
    assert (accepted > 0) is (missing == "count_against_candidate")
    assert question != "harm" or rejected > 0


@pytest.mark.parametrize("shape", SHAPES)
@pytest.mark.parametrize("question", ["non_regression", "improvement", "harm"])
def test_the_order_of_the_cases_and_the_groups_changes_nothing(question: str, shape: str) -> None:
    draw = random.Random(f"order {question} {shape}")
    for _ in range(40):
        sizes = SHAPES[shape]
        units = draw_units(draw, question, sizes, 20)
        if draw.random() < 0.5:  # noqa: PLR2004
            units[0].pop()
        first = ask(lock(question, sizes=sizes), units, source="eosa")
        together = [
            (size, draw.sample(unit, len(unit))) for size, unit in zip(sizes, units, strict=True)
        ]
        draw.shuffle(together)
        second = ask(
            lock(question, sizes=[size for size, _ in together]),
            [unit for _, unit in together],
            source="eosa",
        )
        assert replace(first, locked=second.locked) == second


def test_a_case_with_no_record_has_two_blanks_that_have_their_own_name() -> None:
    answer = ask(lock(), [*singles(("pass", "pass", 27), ("fail", "infrastructure", 1)), [], []])
    assert answer.baseline == ArmSlots({}, {"no_record": 2})
    assert answer.candidate == ArmSlots({}, {"infrastructure": 1, "no_record": 2})


def test_a_missing_case_of_a_group_is_a_blank_of_that_group() -> None:
    units: Units = [[("fail", "pass")] * 2, *[[("pass", "pass")] * 3] * 39]
    answer = ask(lock(sizes=[3] * 40), units)
    assert asdict(answer.readings["blanks_for"]) == {"improved": 3, "worsened": 0}
    assert asdict(answer.readings["strict"]) == {"improved": 2, "worsened": 1}


def test_one_larger_group_selects_the_rule_for_groups() -> None:
    """20 single cases with no change meet the margin. The rule for groups needs more."""
    assert ask(lock(sizes=[1] * 20), singles(("pass", "pass", 20))).result == "not_worse"
    units: Units = [[("pass", "pass")] * 2, *singles(("pass", "pass", 19))]
    assert ask(lock(sizes=[2] + [1] * 19), units).result == "inconclusive"


def test_the_changes_inside_one_group_are_added() -> None:
    """Each group has one improved and one worsened case, so its net change is zero."""
    mixed: Units = [[("fail", "pass"), ("pass", "fail"), ("pass", "pass")]] * 40
    answer = ask(lock(sizes=[3] * 40), mixed)
    assert asdict(answer.readings["strict"]) == {"improved": 40, "worsened": 40}
    assert (answer.result, answer.reason) == ("not_worse", "margin_met")


def test_the_threshold_and_the_error_of_the_record_are_used() -> None:
    declined = singles(("pass", "pass", 72), ("pass", "fail", 10))
    sizes = [1] * 82
    assert ask(lock(sizes=sizes), declined).result == "worse"
    assert ask(lock(sizes=sizes, improvement_threshold="0.1"), declined).result != "worse"
    assert ask(lock(sizes=sizes, error_per_direction="0.01"), declined).result != "worse"
    groups: Units = [[("pass", "pass")] * 3] * 40
    assert ask(lock(sizes=[3] * 40), groups).result == "not_worse"
    assert ask(lock(sizes=[3] * 40, margin="0.05"), groups).result == "inconclusive"
    assert (
        ask(lock(sizes=[3] * 40, margin="0.1", error_per_direction="0.001"), groups).result
        == "inconclusive"
    )


def test_a_refused_blank_comes_after_a_confirmed_decline_and_before_the_other_lines() -> None:
    for question in ("non_regression", "improvement"):
        locked = lock(question, missing_outcomes="refuse")
        for rest, result in (
            (singles(("pass", "fail", 29)), "worse"),
            (singles(("fail", "pass", 29)), "not_available"),
            (singles(("pass", "pass", 29)), "not_available"),
        ):
            assert ask(locked, [*rest, [("pass", "unplanned_image")]]).result == result


@pytest.mark.parametrize("declared", [False, None])
@pytest.mark.parametrize("question", ["non_regression", "improvement", "harm"])
def test_independence_that_is_not_declared_is_the_first_line(
    question: str, declared: bool | None
) -> None:
    answer = ask(lock(question, independence_declared=declared), singles(("pass", "fail", 30)))
    assert (answer.result, answer.reason) == ("not_available", "independence_not_declared")
    # The counts and the numbers of slots are in the answer also then.
    assert answer.readings["strict"].worsened == 30  # noqa: PLR2004


def test_line_4_of_improvement_is_before_line_5() -> None:
    """Enough judged failures improve, so the answer does not depend on the stopped slot."""
    units = singles(("fail", "pass", 12), ("agent_timeout", "pass", 1), ("pass", "pass", 17))
    for order in (True, False, None):
        answer = ask(lock("improvement"), units, order)
        assert (answer.result, answer.reason) == ("better", "improvement_met")
        assert "depends_on_stopped_baseline" not in answer.notices


@pytest.mark.parametrize(
    ("question", "passes", "weak"),
    [("non_regression", 10, True), ("non_regression", 11, False), ("harm", 10, True)],
)
def test_the_baseline_is_weak_up_to_the_accepted_number_of_passes(
    question: str, passes: int, weak: bool
) -> None:
    units = singles(("pass", "pass", passes), ("fail", "fail", 50 - passes))
    answer = ask(lock(question, sizes=[1] * 50), units)
    assert answer.result == "not_worse"
    assert ("weak_baseline" in answer.notices) is weak


def test_a_blank_that_does_not_decide_the_answer_gives_no_notice() -> None:
    """Without the blank, the margin is also not met."""
    units = singles(("pass", "pass", 24), ("pass", "fail", 5), ("pass", "infrastructure", 1))
    answer = ask(lock(), units)
    assert answer.result == "inconclusive"
    assert answer.notices == ()


def test_the_accepted_number_of_passes_is_a_decimal_number() -> None:
    """29 passes are 0.145 of 200 cases. With binary numbers the product is below 29."""
    assert float("0.145") * 200 < 29  # noqa: PLR2004
    units: Units = [[("pass", "pass")] * 2] * 14 + [[("pass", "pass"), ("fail", "fail")]]
    units += [[("fail", "fail")] * 2] * 85
    answer = ask(lock(margin="0.145", sizes=[2] * 100), units)
    assert (answer.result, answer.notices) == ("not_worse", ("weak_baseline",))


def test_a_weak_baseline_is_named_only_for_not_worse() -> None:
    answer = ask(lock(sizes=[1] * 10), singles(("fail", "fail", 10)))
    assert (answer.result, answer.notices) == ("inconclusive", ())


def blocked_units(stopped: int, blank: int, rest: int = 30) -> Units:
    rows = (("agent_build", "fail", stopped), ("pass", "infrastructure", blank))
    return singles(("pass", "pass", rest - stopped - blank), *rows)


@pytest.mark.parametrize(
    ("stopped", "blank", "notices"),
    [
        (2, 0, ("blocked_by_stopped_baseline",)),
        (0, 2, ("blocked_by_blanks",)),
        (2, 1, ("blocked_by_stopped_baseline",)),
        (1, 2, ("blocked_by_blanks",)),
        (2, 2, ("blocked_by_stopped_baseline_and_blanks",)),
        # Each replacement alone is sufficient. The first notice of the table is shown.
        (1, 1, ("blocked_by_stopped_baseline",)),
        (1, 0, ()),
    ],
)
def test_one_notice_names_what_prevents_the_answer(
    stopped: int, blank: int, notices: tuple[str, ...]
) -> None:
    for question in ("non_regression", "harm"):
        answer = ask(lock(question), blocked_units(stopped, blank))
        assert answer.result == ("inconclusive" if notices else "not_worse")
        assert answer.notices == notices


def test_a_blocked_answer_can_also_have_a_hidden_decline() -> None:
    """9 of 82 cases are worse. A blank and a stopped slot each hide the tenth."""
    base = singles(("pass", "fail", 9), ("pass", "pass", 71))
    locked = lock(sizes=[1] * 82)
    blank, stopped = [("pass", "infrastructure")], [("agent_timeout", "agent_timeout")]
    same: list[Pair] = [("pass", "pass")]
    for pair, reason, notice in (
        (blank, "decline_with_blanks_counted", "blocked_by_blanks"),
        (stopped, "decline_with_stopped_baseline_as_pass", "blocked_by_stopped_baseline"),
    ):
        answer = ask(locked, [*base, pair, same])
        assert (answer.reason, answer.notices) == (reason, (notice,))
    both = ask(locked, [*base, blank, stopped])
    assert both.reason == "decline_with_blanks_counted"
    assert both.notices == ("blocked_by_stopped_baseline_and_blanks",)


def test_a_decline_that_blanks_hide_has_its_own_reason_for_improvement() -> None:
    base = singles(("pass", "pass", 72), ("pass", "fail", 9))
    locked = lock("improvement", sizes=[1] * 82)
    hidden = ask(locked, [*base, [("pass", "infrastructure")]])
    assert (hidden.result, hidden.reason) == ("unchanged", "decline_with_blanks_counted")
    for last in ([("pass", "pass")], [("agent_timeout", "agent_timeout")]):
        answer = ask(locked, [*base, last])
        assert (answer.result, answer.reason) == ("unchanged", "improvement_not_met")


@pytest.mark.parametrize("source", ["goppi", "external", "eosa"])
@pytest.mark.parametrize("order", [True, False, None])
def test_the_notices_about_the_source_and_the_order(source: Source, order: bool | None) -> None:
    for pair, failure in (
        (("fail", "pass"), True),
        (("pass", "fail"), True),
        (("pass", "pass"), False),
    ):
        answer = ask(lock(), [*singles(("pass", "pass", 29)), [pair]], order, source)
        assert ("failure_without_reason" in answer.notices) is (failure and source != "goppi")
        assert ("order_not_kept" in answer.notices) is (order is not True)


@pytest.mark.parametrize(("cases", "notices"), [(14, ("not_worse_not_reachable",)), (15, ())])
def test_the_lock_tells_if_equal_versions_cannot_get_an_answer(
    cases: int, notices: tuple[str, ...]
) -> None:
    assert lock(sizes=[1] * cases).notices() == notices
    assert lock(sizes=[1] * cases, stage="held_out").notices() == notices
    # These have no answer `not_worse` of their own.
    assert lock(sizes=[1] * cases, stage="held_in").notices() == ()
    assert lock("improvement", sizes=[1] * cases).notices() == ()
    assert lock("harm", sizes=[1] * cases).notices() == ()


def test_a_margin_of_zero_is_never_reachable_without_a_change() -> None:
    assert lock(sizes=[1] * 50, margin="0").notices() == ("not_worse_not_reachable",)


SAME, DOWN = singles(("pass", "pass", 30)), singles(("pass", "fail", 30))
ONE_BLANK = [*SAME[1:], [("pass", "infrastructure")]]
SOME_DOWN = singles(("pass", "pass", 25), ("pass", "fail", 5))


def in_stages(first: Units, last: Units, **change: Any) -> Answer:
    locked = {
        stage: lock(sizes=[1] * len(units), **({"stage": stage} | change))
        for stage, units in (("held_in", first), ("held_out", last))
    }
    return non_regression_from_stages(ask(locked["held_in"], first), ask(locked["held_out"], last))


@pytest.mark.parametrize(
    ("first", "last", "missing", "stage", "result"),
    [
        (SAME, SAME, "count_against_candidate", "held_out", "not_worse"),
        (SOME_DOWN, SAME, "count_against_candidate", "held_out", "not_worse"),
        (ONE_BLANK, SAME, "count_against_candidate", "held_out", "not_worse"),
        (SAME, SOME_DOWN, "count_against_candidate", "held_out", "inconclusive"),
        (SAME, DOWN, "count_against_candidate", "held_out", "worse"),
        (DOWN, SAME, "count_against_candidate", "held_in", "worse"),
        (DOWN, DOWN, "count_against_candidate", "held_in", "worse"),
        ([*DOWN[1:], ONE_BLANK[-1]], SAME, "refuse", "held_in", "worse"),
        (ONE_BLANK, SAME, "refuse", "held_in", "not_available"),
        (ONE_BLANK, DOWN, "refuse", "held_in", "not_available"),
        (SAME, ONE_BLANK, "refuse", "held_out", "not_available"),
        # The first stage can be too small to be `worse`.
        (SAME[:2], SAME, "refuse", "held_out", "not_worse"),
    ],
)
def test_the_answer_of_two_stages_names_its_stage(
    first: Units, last: Units, missing: str, stage: str, result: str
) -> None:
    answer = in_stages(first, last, missing_outcomes=missing)
    assert (answer.locked.stage, answer.result) == (stage, result)


def test_the_limits_on_the_cases_in_each_stage() -> None:
    lock(sizes=[1] * 2, stage="held_in")
    for sizes, stage, code in (
        ([1] * 2, "held_out", "DECLINE_NOT_REACHABLE"),
        ([1] * 201, "held_in", "TOO_MANY_CASES"),
        ([1] * 201, "held_out", "TOO_MANY_CASES"),
    ):
        with pytest.raises(ComparisonRefusal) as refusal:
            lock(sizes=sizes, stage=stage)
        assert refusal.value.code == code


def test_answers_that_are_not_two_stages_of_one_test_are_an_input_error() -> None:
    first, last = (ask(lock(stage=stage), SAME) for stage in ("held_in", "held_out"))
    other = ask(lock(stage="held_in", margin="0.1"), SAME)
    better = [ask(lock("improvement", stage=stage), SAME) for stage in ("held_in", "held_out")]
    for pair in ((last, first), (first, first), (other, last), (better[0], better[1])):
        with pytest.raises(ComparisonInputError):
            non_regression_from_stages(*pair)


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"improvement_threshold": None}, "IMPROVEMENT_THRESHOLD_INVALID"),
        ({"improvement_threshold": "1"}, "IMPROVEMENT_THRESHOLD_INVALID"),
        ({"error_per_direction": None}, "ERROR_INVALID"),
        ({"error_per_direction": "0"}, "ERROR_INVALID"),
        ({"error_per_direction": "0.050001"}, "ERROR_INVALID"),
        ({"missing_outcomes": None}, "MISSING_OUTCOMES_INVALID"),
        ({"missing_outcomes": "ignore"}, "MISSING_OUTCOMES_INVALID"),
        ({"harm_margin": "0.1"}, "HARM_MARGIN_WITH_QUESTION"),
        # Two conditions apply. The first code is reported.
        ({"one_means": "bad_event", "violation_value": 0}, "OUTCOME_MEANING_MISMATCH"),
        ({"one_means": "bad_event", "question": None}, "COMPARISON_NEEDS_PASS_OUTCOMES"),
        ({"question": None, "margin": "0.3"}, "QUESTION_REQUIRED"),
        ({"question": "improvement", "margin": "0.3"}, "MARGIN_TOO_LARGE"),
        ({"question": "improvement", "margin": "0.30"}, "DECIMAL_TEXT"),
        ({"margin": "0.3", "sizes": [1] * 201}, "MARGIN_TOO_LARGE"),
        ({"sizes": [1] * 2, "control_arm": True}, "DECLINE_NOT_REACHABLE"),
    ],
)
def test_a_locked_value_that_the_rule_refuses_gives_its_code(change: Any, code: str) -> None:
    with pytest.raises(ComparisonRefusal) as refusal:
        lock(**change)
    assert refusal.value.code == code


@pytest.mark.parametrize(
    "change",
    [
        {"violation_value": 2},
        {"violation_value": False},
        {"sizes": []},
        {"sizes": [0, 1]},
        {"sizes": [1.0]},
        {"sizes": [True] * 30},
        {"question": None, "improvement_threshold": None, "margin": "0.1", "harm_margin": "0.1"},
        {"question": None, "margin": None, "harm_margin": "0.1"},
    ],
)
def test_values_that_describe_no_plan_are_an_input_error(change: Any) -> None:
    with pytest.raises(ComparisonInputError) as refusal:
        lock(**change)
    assert not isinstance(refusal.value, ComparisonRefusal)


@pytest.mark.parametrize("name", ["margin", "improvement_threshold", "error_per_direction"])
@pytest.mark.parametrize(
    "text", ["-0.05", "-0", "0.050", "0.0", ".05", "5e-2", "0.0000001", 0.05, "", "\u0661"]
)
def test_each_decimal_value_has_one_form_and_the_message_shows_it(name: str, text: object) -> None:
    with pytest.raises(ComparisonRefusal, match='"0.1", not "0.10"') as refusal:
        lock(**cast(Any, {name: text}))
    assert refusal.value.code == "DECIMAL_TEXT"


def test_a_threshold_of_zero_and_the_largest_values_are_accepted() -> None:
    zero = lock(margin="0", improvement_threshold="0")
    assert ask(zero, DOWN).result == "worse"
    lock(margin="0.2", error_per_direction="0.05", improvement_threshold="0.2")


@pytest.mark.parametrize("declared", [True, False, None])
def test_the_limit_on_the_number_of_cases_is_for_single_cases(declared: bool | None) -> None:
    for question in ("non_regression", "improvement", "harm"):
        with pytest.raises(ComparisonRefusal) as refusal:
            lock(question, sizes=[1] * 201, independence_declared=declared)
        assert refusal.value.code == "TOO_MANY_CASES"
    assert lock(sizes=[2] + [1] * 200).planned_cases == 202  # noqa: PLR2004


def test_a_decline_that_the_groups_cannot_reach() -> None:
    with pytest.raises(ComparisonRefusal) as refusal:
        lock(sizes=[3] * 4)
    assert refusal.value.code == "DECLINE_NOT_REACHABLE"
    same: Units = [[("pass", "pass")] * 3] * 4
    assert ask(lock("improvement", sizes=[3] * 4), same).notices == ()
    assert ask(lock("harm", sizes=[3] * 4), same).notices == ("harm_not_reachable",)
    assert ask(lock("harm", sizes=[1] * 2), singles(("pass", "fail", 2))).notices == (
        "harm_not_reachable",
    )


def test_a_third_arm_is_refused_only_for_non_regression() -> None:
    assert lock("improvement", control_arm=True).control_arm is True


@pytest.mark.parametrize("pair", [("asked", "pass"), ("pass", "asked")])
@pytest.mark.parametrize("question", ["non_regression", "improvement", "harm"])
def test_an_open_outcome_is_refused_before_each_line(question: str, pair: Pair) -> None:
    locked = lock(question, independence_declared=False)
    with pytest.raises(ComparisonRefusal) as refusal:
        ask(locked, [*singles(("pass", "pass", 29)), [pair]])
    assert refusal.value.code == "OUTCOME_NOT_DECIDED"


@pytest.mark.parametrize(
    "units",
    [
        singles(("pass", "pass", 29)),
        singles(("pass", "pass", 31)),
        [*singles(("pass", "pass", 29)), [("pass", "pass")] * 2],
        [*singles(("pass", "pass", 29)), [("pass", cast(str, None))]],
        [*singles(("pass", "pass", 29)), [(cast(str, 1), "pass")]],
    ],
)
def test_outcomes_that_do_not_agree_with_the_plan_are_an_input_error(units: Units) -> None:
    with pytest.raises(ComparisonInputError) as refusal:
        ask(lock(), units)
    assert not isinstance(refusal.value, ComparisonRefusal)


def test_an_unknown_source_is_an_input_error_and_the_locked_values_can_change() -> None:
    with pytest.raises(ComparisonInputError):
        ask(lock(), singles(("pass", "pass", 30)), source=cast(Source, "other"))
    # Each new object runs the checks again.
    with pytest.raises(ComparisonRefusal):
        replace(lock(), margin="0.3")


def test_the_calculation_for_groups_never_needs_the_limit_for_single_cases() -> None:
    with pytest.raises(ComparisonInputError):
        module._no_single_case_limit(1, 2, confidence=0.95)  # pyright: ignore[reportPrivateUsage]
