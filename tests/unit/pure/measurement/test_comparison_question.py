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

from eosa.instrument.evidence import comparison_lock, document_versions
from eosa.instrument.evidence import comparison_question as module
from eosa.instrument.evidence.comparison_lock import (
    ABSENT,
    ComparisonRefusal,
    LockedValues,
    PlannedStage,
    Stage,
    check_outcome_meaning,
)
from eosa.instrument.evidence.comparison_question import (
    HARM_TABLE,
    Answer,
    ArmSlots,
    SlotRecord,
    Source,
    StageCounts,
    StageRecord,
    answer_question,
    conclusion,
    harm_finding,
)
from eosa.instrument.evidence.document_versions import VersionRefusal, check_version
from eosa.instrument.evidence.outcome_classes import OUTCOME_TABLE, slot_class
from eosa.instrument.evidence.paired_case_decision import paired_case_table
from eosa.instrument.service.rare_violation import exact_upper_limit

ROOT = repo_root(Path(__file__).resolve())
DOCUMENT = cast(
    dict[str, Any],
    json.loads((ROOT / "fixtures/conformance/comparison-question-v1/samples.json").read_text()),
)
CONTRACT = (ROOT / "docs/contract/COMPARISON_QUESTION_V1.md").read_text()
SAMPLES = cast(list[dict[str, Any]], [*DOCUMENT["samples"], *DOCUMENT["harm_samples"]])
OUTCOMES = (*OUTCOME_TABLE, "infrastructure")
STAGES: tuple[Stage, Stage] = ("held_in", "held_out")
# A person or a gate reads the results of one rank in the same way.
RANK = {
    "worse": 0,
    "unchanged": 1,
    "inconclusive": 1,
    "not_available": 1,
    "better": 2,
    "not_worse": 2,
}
type Pair = tuple[str, str]
type Units = list[list[Pair]]


def name_of(row: dict[str, Any]) -> str:
    return cast(str, row["name"])


def pairs(rows: list[dict[str, Any]]) -> list[Pair]:
    return [(row["baseline"], row["candidate"]) for row in rows for _ in range(row["cases"])]


def plan(
    sizes: Sequence[int], name: Stage | None = None, grouped: bool | None = None
) -> PlannedStage:
    """Name the cases. A plan with one larger unit has a group for each unit."""
    single = all(size == 1 for size in sizes) if grouped is None else not grouped
    return PlannedStage(
        tuple(
            (f"{unit}-{case}", None if single else f"group {unit}")
            for unit, size in enumerate(sizes)
            for case in range(size)
        ),
        name,
    )


def record(units: Units, other: bool | None = None, mark: bool | None = None) -> StageRecord:
    """Record the outcomes. A case at the end of a unit can have no record.

    `other` tells if the other claims of the screen passed, and `mark` is the recorded screen.
    """
    return StageRecord(
        tuple(
            SlotRecord(f"{unit}-{case}", arm, outcome, f"{unit}-{case} {arm}")
            for unit, cases in enumerate(units)
            for case, pair in enumerate(cases)
            for arm, outcome in zip(("baseline", "candidate"), pair, strict=True)
        ),
        "evaluated",
        other_claims_passed=other,
        screen_passed=mark,
    )


NAMES = {
    "one_means",
    "question",
    "error_per_direction",
    "missing_outcomes",
    "independence_declared",
    "improvement_threshold",
    "margin",
    "harm_margin",
    "minimum_pairs",
    "maximum_case_drop_rate",
    "control_arm",
    "grouped",
}


def unknown_fields(given: dict[str, Any]) -> tuple[str, ...]:
    """Give the names that no field of this reader has, also inside the stages."""
    found = set(given) - READ_INPUTS
    for stage in given.get("stages", {}).values():
        found |= set(stage) - {"status", "screen", "planned_cases", "outcomes", "groups"}
        found |= set(stage.get("screen", {})) - {"other_claims_passed", "passed"}
    return tuple(sorted(found))


def locked_values(given: dict[str, Any], stages: Sequence[PlannedStage]) -> LockedValues:
    """Give the values of a record, as a reader does for a field that is not there."""
    values: dict[str, Any] = {name: given.get(name) for name in NAMES}
    values["independence_declared"] = given.get("independence_declared", ABSENT)
    values["input_meanings"] = tuple(
        given[name] for name in ("one_means_of_the_input",) if name in given
    )
    values["violation_values"] = tuple(
        given[name] for name in ("violation_value",) if name in given
    )
    values["unknown_fields"] = unknown_fields(given)
    required = given.get("screen_requires")
    values["screen_requires"] = (
        tuple(cast(list[Any], required)) if isinstance(required, list) else required
    )
    return LockedValues(stages=tuple(stages), exact_upper=exact_upper_limit, **values)


def sample_stage(given: dict[str, Any], name: Stage | None) -> tuple[PlannedStage, StageRecord]:
    """Read the planned cases and the record of one stage of a sample."""
    status = given.get("status", ABSENT) if name else "evaluated"
    if status in ("closed", "not_run"):
        slots = record([[pair] for pair in pairs(given.get("outcomes", []))]).slots
        return plan([1] * 30, name), StageRecord(slots, status)
    if "groups" in given:
        units = [pairs(row["outcomes"]) for row in given["groups"] for _ in range(row["count"])]
        sizes = [row["planned_cases"] for row in given["groups"] for _ in range(row["count"])]
    else:
        units = [[pair] for pair in pairs(given.get("outcomes", []))]
        sizes = [1] * given.get("planned_cases", 0)
    screen = given.get("screen", {})
    recorded = record(units, screen.get("other_claims_passed"), screen.get("passed"))
    if "outcomes" not in given and "groups" not in given:
        recorded = replace(recorded, slots=ABSENT)
    return plan(sizes, name, "groups" in given), replace(recorded, status=status)


def with_problem(
    planned: PlannedStage, recorded: StageRecord, problem: str | None
) -> tuple[PlannedStage, StageRecord]:
    """Put the problem that a sample names into the plan or the record."""
    if problem is None:
        return planned, recorded
    first, *others = recorded.slots
    if problem == "case_that_is_not_planned":
        others += [replace(first, case="other")]
    elif problem == "two_records_for_one_slot":
        others += [replace(first, outcome="fail")]
    elif problem == "one_run_for_two_arms":
        first = replace(first, run="run 1")
        others = [replace(others[0], run="run 1"), *others[1:]]
    elif problem == "case_without_group_in_a_plan_with_groups":
        (alone, _), *rest = planned.cases
        named = [(case, group or "a group") for case, group in rest]
        planned = replace(planned, cases=((alone, None), *named))
    elif problem == "slot_without_a_run":
        first = replace(first, run=ABSENT)
    else:
        raise AssertionError(problem)
    return planned, replace(recorded, slots=(first, *others))


READ_INPUTS = NAMES | {
    "violation_value",
    "one_means_of_the_input",
    "screen_requires",
    "stages",
    "groups",
    "planned_cases",
    "outcomes",
    "mixed_order_kept",
    "source",
    "record_problem",
}


def answer_sample(given: dict[str, Any]) -> Answer:
    problem = given.get("record_problem")
    if problem == "case_without_group_in_a_plan_with_groups" and given.get("grouped") is False:
        given = given | {"grouped": True}
    if "stages" in given:
        assert set(given["stages"]) <= set(STAGES)
        read = [sample_stage(given["stages"][name], name) for name in given["stages"]]
    else:
        read = [with_problem(*sample_stage(given, None), problem)]
    return answer_question(
        locked_values(given, [planned for planned, _ in read]),
        [recorded for _, recorded in read],
        mixed_order_kept=given.get("mixed_order_kept", ABSENT),
        source=given.get("source", ABSENT),
    )


def shown_slots(arm: ArmSlots) -> dict[str, Any]:
    return {"agent_timeout": arm.stopped_or_failed.get("agent_timeout", 0)} | asdict(arm)


def shown(answer: Answer) -> dict[str, Any]:
    """Give the answer in the form of `expected`, with each field of it."""
    counts = answer.counts
    found: dict[str, Any] = {
        "result": answer.result,
        "reason": answer.reason,
        "stage": answer.stage,
        "notices": list(answer.notices),
        "rule": counts and counts.rule,
        "units": counts and counts.units,
        "readings": counts and {name: asdict(reading) for name, reading in counts.readings.items()},
        "slots": counts
        and {
            "baseline": shown_slots(counts.baseline),
            "candidate": shown_slots(counts.candidate),
        },
    }
    if answer.locked.harm_margin is not None:
        found |= asdict(harm_finding(answer))
    return found


@pytest.mark.parametrize("sample", SAMPLES, ids=name_of)
def test_each_shared_sample_gives_its_expected_answer(sample: dict[str, Any]) -> None:
    """The two sides must have the same fields, so a new field of `expected` is a failure."""
    assert shown(answer_sample(sample["input"])) == sample["expected"]


# The tests of this file read each of these kinds, and each field of its entries.
KINDS = {
    "samples": {"name", "text", "input", "expected"},
    "harm_samples": {"name", "text", "input", "expected"},
    "planning": {"name", "units", "margin", "improvement_threshold", "notices"},
    "refused": {"name", "input", "code", "eosa_check"},
    "versions": {"input", "code"},
    "conclusions": {
        "question",
        "result",
        "required_conditions_met",
        "eosa_check",
        "conclusion",
    },
    "tables": {"planned_cases", "threshold", "error", "required_improved"},
}


def test_each_kind_of_sample_and_each_field_is_read() -> None:
    kinds = {name for name, value in DOCUMENT.items() if isinstance(value, list)}
    assert kinds == set(KINDS)
    for kind, fields in KINDS.items():
        assert DOCUMENT[kind]
        assert {field for row in DOCUMENT[kind] for field in row} == fields, kind


@pytest.mark.parametrize("sample", DOCUMENT["refused"], ids=name_of)
def test_each_refused_sample_gives_its_code(sample: dict[str, Any]) -> None:
    given = sample["input"]
    with pytest.raises(ComparisonRefusal) as refusal:
        if "violation_rate" not in given:
            answer_sample(given)
        else:
            # This policy has no comparison.
            assert set(given) == {"one_means", "violation_rate", "violation_value"}
            check_outcome_meaning(given["one_means"], (given["violation_value"],), ())
    assert refusal.value.code == sample["code"]
    # Only this refusal is also an answer of the check of eosa.
    check = "failed" if refusal.value.code == "SCREEN_DOES_NOT_AGREE" else None
    assert sample.get("eosa_check") == check


def test_each_refusal_code_has_a_sample_and_the_order_of_the_contract() -> None:
    known = get_args(comparison_lock.RefusalCode.__value__)
    assert {row["code"] for row in DOCUMENT["refused"]} == set(known)
    written = [row[0].strip("`") for row in table_after("Report the first code that applies.")]
    assert written == list(known)


@pytest.mark.parametrize("row", DOCUMENT["planning"], ids=name_of)
def test_each_planned_sample_gives_its_notices_at_the_lock(row: dict[str, Any]) -> None:
    sizes = [unit["cases"] for unit in row["units"] for _ in range(unit["count"])]
    locked = lock(
        sizes=sizes, margin=row["margin"], improvement_threshold=row["improvement_threshold"]
    )
    assert list(locked.lock_notices()) == row["notices"]


@pytest.mark.parametrize(
    "row",
    DOCUMENT["versions"],
    ids=lambda row: "-".join(str(value) for value in row["input"].values()),
)
def test_each_version_is_read_or_refused_with_its_code(row: dict[str, Any]) -> None:
    given = dict(row["input"])
    version = given.pop("version")
    if row["code"] is None:
        check_version(version, **given)
        return
    with pytest.raises(VersionRefusal) as refusal:
        check_version(version, **given)
    assert refusal.value.code == row["code"]


def test_the_versions_that_are_not_read_are_the_table_of_the_contract() -> None:
    written: dict[str, str] = {}
    advice = before = ""
    for row in table_after("### Not read any more"):
        advice = advice if row[3] == "The same" else row[3]
        # Two versions of one document have one row: `name.v1`, `.v2`.
        text = re.sub(r"\.v1` to `\.v5`", ".v1`, `.v2`, `.v3`, `.v4`, `.v5`", row[0])
        names = re.findall(r"`([\w.]+)`", text)
        for name in names:
            whole = name if "." in name.strip(".") else f"{before}{name}"
            before = whole.rsplit(".", 1)[0]
            written[whole] = advice
    # Only its groups are not read any more.
    grouped = written.pop(document_versions.PAIRED_INPUT_V1)
    assert written == document_versions.NOT_READ
    with pytest.raises(VersionRefusal, match=re.escape(grouped)):
        check_version(document_versions.PAIRED_INPUT_V1, groups=True)
    for version, advice in document_versions.NOT_READ.items():
        message = f"VERSION_NOT_READ: `{version}` is not read any more. {advice}"
        with pytest.raises(VersionRefusal, match=re.escape(message)):
            check_version(version)
    for unknown in ("statistics_synthesis_policy.v99", None, 4, ["goppi.measurement_policy.v2"]):
        with pytest.raises(VersionRefusal, match="is not a known version"):
            check_version(unknown)
    # This policy has no comparison, so its ledger has no condition.
    check_version("statistics_synthesis_policy.v2", action="calculate")
    assert not document_versions.READ & set(document_versions.NOT_READ)


def test_the_policies_of_the_gate_need_its_statement_except_to_show_a_result() -> None:
    for policy, advice in (
        ("goppi.measurement_policy.v2", "`improvement_threshold`"),
        ("statistics_synthesis_policy.v1", "`statistics_synthesis_policy.v4`"),
    ):
        for action in get_args(document_versions.Action.__value__):
            source = document_versions.INPUT_OF_POLICY.get(policy)
            check_version(
                policy, action=action, stated_for_the_gate=True, input_of_the_ledger=source
            )
            if action == "show":
                check_version(policy, action=action)
                continue
            with pytest.raises(VersionRefusal, match=advice) as refusal:
                check_version(policy, action=action)
            assert refusal.value.code == "VERSION_ONLY_FOR_THE_GATE"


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
        written[name[1] if name else "other"] = row[2:]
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
    joint = "fail, or pass if the candidate slot is a blank"
    names = get_args(module.Reading.__value__)
    written = {
        (row[0], arm): dict(zip(names, row[2:], strict=True))
        for row in table_after("Only this table defines the readings")
        for arm in (("baseline", "candidate") if "two arms" in row[1] else (row[1].lower(),))
    }
    found = {
        key: {name: joint if value == "joint" else value for name, value in values.items()}
        for key, values in module._READINGS.items()  # pyright: ignore[reportPrivateUsage]
    }
    assert cast(object, found) == written


def test_the_results_the_reasons_and_the_notices_are_those_of_the_contract() -> None:
    results: set[str] = set()
    reasons: set[str] = set()
    for question in ("non_regression", "improvement"):
        for row in table_after(f"### Question `{question}`"):
            results.add(row[3].strip("`"))
            reasons.add(row[4].strip("`"))
    assert results == set(get_args(module.Result.__value__))
    assert reasons == set(get_args(module.Reason.__value__))
    notices = [row[0].strip("`") for row in table_after("### Notices")]
    # The first table after the heading is the table of the notices, and it has their order.
    assert notices == list(get_args(module.Notice.__value__))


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
    question: str = "non_regression",
    *,
    sizes: Sequence[int] = (1,) * 30,
    held_in: Sequence[int] | None = None,
    **change: Any,
) -> LockedValues:
    """Give the values of the usual test. The question `harm` is a policy of eosa.

    With `held_in`, the test has two stages, and `sizes` has the units of `held_out`.
    """
    given: dict[str, Any] = {
        "one_means": "pass",
        "error_per_direction": "0.05",
        "missing_outcomes": "count_against_candidate",
        "independence_declared": True,
        "control_arm": False,
    }
    if question == "harm":
        given |= {"harm_margin": "0.2", "one_means_of_the_input": "pass"}
    else:
        given |= {"question": question, "improvement_threshold": "0.05"}
    if question == "non_regression":
        given |= {"margin": "0.2"}
    if question == "improvement":
        given |= {"minimum_pairs": 1}
    if held_in is not None:
        given |= {"screen_requires": []}
    stages = (
        [plan(sizes)] if held_in is None else [plan(held_in, "held_in"), plan(sizes, "held_out")]
    )
    given["grouped"] = any(group is not None for stage in stages for _, group in stage.cases)
    return locked_values(given | change, stages)


def singles(*rows: tuple[str, str, int]) -> Units:
    return [[(baseline, candidate)] for baseline, candidate, count in rows for _ in range(count)]


def ask(
    locked: LockedValues, units: Units, order: bool | None = True, source: Source = "eosa"
) -> Answer:
    return answer_question(locked, [record(units)], mixed_order_kept=order, source=source)


def counts_of(answer: Answer) -> StageCounts:
    assert answer.counts is not None
    return answer.counts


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
    *((blank, "fail") for blank in ("unplanned_image", "abstained", "infrastructure")),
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
    # The rule for groups is slower, and an improvement of groups is near its limit less often.
    for _ in range(120 if shape == "cases" or question == "improvement" else 40):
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
                # The next step starts here, so that the steps cross the limits of the results.
                units, before = worse, after
    assert ranks == {0, 1, 2}
    assert changed > 0


@pytest.mark.parametrize("missing", ["count_against_candidate", "refuse"])
@pytest.mark.parametrize("question", ["non_regression", "improvement", "harm"])
def test_a_blank_in_the_place_of_an_outcome_never_helps(question: str, missing: str) -> None:
    draw = random.Random(f"blank {question} {missing}")
    locked = lock(question, missing_outcomes=missing)
    accepted = rejected = 0
    for _ in range(400):
        units = draw_units(draw, question, (1,) * 30, 10)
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
        assert first.counts == second.counts


def test_a_case_with_no_record_has_two_blanks_that_have_their_own_name() -> None:
    answer = ask(lock(), [*singles(("pass", "pass", 27), ("fail", "infrastructure", 1)), [], []])
    counts = counts_of(answer)
    assert counts.baseline == ArmSlots({}, {"no_record": 2})
    assert counts.candidate == ArmSlots({}, {"infrastructure": 1, "no_record": 2})


def test_a_missing_case_of_a_group_is_a_blank_of_that_group() -> None:
    units: Units = [[("fail", "pass")] * 2, *[[("pass", "pass")] * 3] * 39]
    answer = ask(lock(sizes=[3] * 40), units)
    assert asdict(counts_of(answer).readings["blanks_for"]) == {"improved": 3, "worsened": 0}
    assert asdict(counts_of(answer).readings["strict"]) == {"improved": 2, "worsened": 1}


def test_one_larger_group_selects_the_rule_for_groups() -> None:
    """20 single cases with no change meet the margin. The rule for groups needs more."""
    assert ask(lock(sizes=[1] * 20), singles(("pass", "pass", 20))).result == "not_worse"
    units: Units = [[("pass", "pass")] * 2, *singles(("pass", "pass", 19))]
    assert ask(lock(sizes=[2] + [1] * 19), units).result == "inconclusive"


def test_the_changes_inside_one_group_are_added() -> None:
    """Each group has one improved and one worsened case, so its net change is zero."""
    mixed: Units = [[("fail", "pass"), ("pass", "fail"), ("pass", "pass")]] * 40
    answer = ask(lock(sizes=[3] * 40), mixed)
    assert asdict(counts_of(answer).readings["strict"]) == {"improved": 40, "worsened": 40}
    assert (answer.result, answer.reason) == ("not_worse", "margin_met")


def test_the_threshold_the_margin_and_the_error_of_the_record_are_used() -> None:
    changed = singles(("pass", "pass", 72), ("fail", "pass", 10))
    groups: Units = [[("pass", "pass")] * 3] * 13 + [[("fail", "pass")] * 3] * 27
    for units, sizes in ((changed, [1] * 82), (groups, [3] * 40)):
        given: dict[str, Any] = {"sizes": sizes, "improvement_threshold": "0"}
        assert ask(lock("improvement", **given), units).result == "better"
        smaller: dict[str, Any] = {"error_per_direction": "0.000001"}
        assert ask(lock("improvement", **given | smaller), units).result == "unchanged"
        larger: dict[str, Any] = {"improvement_threshold": "0.6"}
        assert ask(lock("improvement", **given | larger), units).result == "unchanged"
    # 5 worsened cases of 82 are a decline at 0, and not at 0.05.
    declined = singles(("pass", "pass", 77), ("pass", "fail", 5))
    for threshold, result in (("0", "worse"), ("0.05", "not_worse")):
        locked = lock(sizes=[1] * 82, improvement_threshold=threshold)
        assert ask(locked, declined).result == result
    same: Units = [[("pass", "pass")] * 3] * 40
    assert ask(lock(sizes=[3] * 40), same).result == "not_worse"
    assert ask(lock(sizes=[3] * 40, margin="0.05"), same).result == "inconclusive"


def test_a_refused_blank_comes_after_a_confirmed_decline_and_before_the_other_lines() -> None:
    for question in ("non_regression", "improvement"):
        locked = lock(question, missing_outcomes="refuse")
        for rest, result in (
            (singles(("pass", "fail", 29)), "worse"),
            (singles(("fail", "pass", 29)), "not_available"),
            (singles(("pass", "pass", 29)), "not_available"),
        ):
            for blank in (("pass", "unplanned_image"), ("abstained", "pass")):
                assert ask(locked, [*rest, [blank]]).result == result
        # A stopped slot is not a missing outcome.
        stopped = [*singles(("pass", "pass", 29)), [("agent_timeout", "agent_timeout")]]
        assert ask(locked, stopped).reason != "missing_outcome_refused"


@pytest.mark.parametrize("declared", [False, None])
@pytest.mark.parametrize("question", ["non_regression", "improvement", "harm"])
def test_independence_that_is_not_declared_is_the_first_line(
    question: str, declared: bool | None
) -> None:
    answer = ask(lock(question, independence_declared=declared), singles(("pass", "fail", 30)))
    assert (answer.result, answer.reason) == ("not_available", "independence_not_declared")
    # The counts and the numbers of slots are in the answer also then.
    assert counts_of(answer).readings["strict"].worsened == 30  # noqa: PLR2004


def test_judged_failures_alone_are_before_the_stopped_baselines() -> None:
    """Enough judged failures improve, so the answer does not depend on the stopped slot."""
    units = singles(("fail", "pass", 12), ("agent_timeout", "pass", 1), ("pass", "pass", 17))
    for order in (True, False, None):
        answer = ask(lock("improvement"), units, order)
        assert (answer.result, answer.reason) == ("better", "improvement_met")
        assert "depends_on_stopped_baseline" not in answer.notices


@pytest.mark.parametrize("question", ["non_regression", "harm"])
def test_the_baseline_is_weak_if_a_candidate_without_a_pass_gets_the_same_result(
    question: str,
) -> None:
    draw = random.Random(f"weak {question}")
    # Each stopped baseline is a pass in the reading of this table.
    others = [("fail", "pass"), ("agent_timeout", "fail"), ("fail", "infrastructure")]
    seen: set[bool] = set()
    for _ in range(60):
        units = singles(("fail", "fail", 50))
        for place in draw.sample(range(50), draw.randint(0, 10)):
            units[place] = [draw.choice([("pass", "pass"), ("pass", "fail"), *others])]
        locked = lock(question, sizes=[1] * 50)
        answer = ask(locked, units)
        lost = ask(locked, [[(pair[0], "fail") for pair in unit] for unit in units])
        weak = answer.result == lost.result == "not_worse"
        assert ("weak_baseline" in answer.notices) is weak, units
        seen.add(weak)
    assert seen == {True, False}


# Each source other than goppi can write a stopped slot as a failure.
NO_REASON = "failure_without_reason"


def test_a_weak_baseline_is_named_only_for_not_worse() -> None:
    answer = ask(lock(sizes=[1] * 10), singles(("fail", "fail", 10)))
    assert (answer.result, answer.notices) == ("inconclusive", (NO_REASON,))


def test_a_weak_baseline_is_a_question_about_the_main_stage() -> None:
    weak = singles(("fail", "fail", 50))
    for stages, notices in (((SAME, weak), ("weak_baseline",)), ((weak, SAME), ())):
        answer = in_stages(*stages)
        assert (answer.result, answer.notices) == ("not_worse", notices)


def test_a_blank_that_does_not_decide_the_answer_gives_no_notice() -> None:
    """Without the blank, the margin is also not met."""
    units = singles(("pass", "pass", 24), ("pass", "fail", 5), ("pass", "infrastructure", 1))
    answer = ask(lock(), units)
    assert answer.result == "inconclusive"
    assert answer.notices == (NO_REASON,)


def blocked_units(stopped: int, blank: int, rest: int = 30) -> Units:
    rows = (("agent_build", "fail", stopped), ("pass", "infrastructure", blank))
    return singles(("pass", "pass", rest - stopped - blank), *rows)


STOPS, BLANKS = "blocked_by_stopped_baseline", "blocked_by_blanks"
TOGETHER = "blocked_by_stopped_baseline_and_blanks"


@pytest.mark.parametrize(
    ("stopped", "blank", "notices"),
    [
        (2, 0, (STOPS,)),
        (0, 2, (BLANKS,)),
        (2, 1, (STOPS,)),
        (1, 2, (BLANKS,)),
        (2, 2, (TOGETHER,)),
        # Each of them alone prevents the answer.
        (1, 1, (STOPS, BLANKS)),
        (1, 0, ()),
    ],
)
def test_the_notices_name_what_prevents_the_answer(
    stopped: int, blank: int, notices: tuple[str, ...]
) -> None:
    for question in ("non_regression", "harm"):
        answer = ask(lock(question), blocked_units(stopped, blank))
        assert answer.result == ("inconclusive" if notices else "not_worse")
        assert answer.notices == (*notices, *([NO_REASON] if stopped else []))


def test_a_case_that_has_no_answer_in_the_two_arms_is_the_same_without_the_blanks() -> None:
    """Only the blank of the candidate decides this value of a stopped or blank baseline."""
    names = ("strict_without_blanks", "recorded_without_blanks")
    for pair, worsened in (
        (("infrastructure", "infrastructure"), (0, 0)),
        (("infrastructure", "fail"), (0, 0)),
        (("agent_timeout", "infrastructure"), (0, 0)),
        (("agent_timeout", "fail"), (1, 0)),
        (("pass", "infrastructure"), (0, 0)),
    ):
        counts = counts_of(ask(lock(), [*singles(("pass", "pass", 29)), [pair]])).readings
        assert tuple(counts[name].worsened for name in names) == worsened, pair
        assert all(counts[name].improved == 0 for name in names), pair


def test_a_blocked_answer_can_also_have_a_hidden_decline() -> None:
    """9 of 82 cases are worse. A blank and a stopped slot each hide the tenth."""
    base = singles(("pass", "fail", 9), ("pass", "pass", 71))
    locked = lock(sizes=[1] * 82)
    blank, stopped = [("pass", "infrastructure")], [("agent_timeout", "agent_timeout")]
    same: list[Pair] = [("pass", "pass")]
    for pair, reason, notice in (
        (blank, "decline_with_blanks_counted", BLANKS),
        (stopped, "decline_with_stopped_baseline_as_pass", STOPS),
    ):
        answer = ask(locked, [*base, pair, same])
        assert (answer.reason, answer.notices) == (reason, (notice, NO_REASON))
    both = ask(locked, [*base, blank, stopped])
    assert both.reason == "decline_with_blanks_counted"
    assert both.notices == (TOGETHER, NO_REASON)


def test_a_hidden_decline_has_its_own_reason_for_improvement() -> None:
    base = singles(("pass", "pass", 72), ("pass", "fail", 9))
    locked = lock("improvement", sizes=[1] * 82)
    for last, reason in (
        (("pass", "infrastructure"), "decline_with_blanks_counted"),
        (("agent_timeout", "agent_timeout"), "decline_with_stopped_baseline_as_pass"),
        (("pass", "pass"), "improvement_not_met"),
    ):
        answer = ask(locked, [*base, [last]])
        assert (answer.result, answer.reason) == ("unchanged", reason)


def test_the_stops_of_the_old_version_hide_no_improvement() -> None:
    """With the order kept, the recorded outcomes are used first: 14 stops, all improved."""
    units = singles(("agent_timeout", "pass", 14), ("pass", "fail", 1), ("pass", "pass", 15))
    answer = ask(lock("improvement"), units)
    assert (answer.result, answer.notices) == (
        "better",
        ("depends_on_stopped_baseline", NO_REASON),
    )


@pytest.mark.parametrize("source", ["goppi", "external", "eosa"])
@pytest.mark.parametrize("order", [True, False, None])
def test_the_notices_about_the_source_and_the_order(source: Source, order: bool | None) -> None:
    for pair, failure in (
        (("fail", "pass"), True),
        (("pass", "fail"), True),
        (("pass", "pass"), False),
    ):
        units = [*singles(("pass", "pass", 29)), [pair]]
        answer = (
            in_stages(SAME, units, order=order)
            if source == "goppi"
            else ask(lock(), units, order, source)
        )
        assert ("failure_without_reason" in answer.notices) is (failure and source != "goppi")
        assert ("order_not_kept" in answer.notices) is (order is not True)


@pytest.mark.parametrize(("cases", "notices"), [(14, ("not_worse_not_reachable",)), (15, ())])
def test_the_lock_tells_if_equal_versions_cannot_get_an_answer(
    cases: int, notices: tuple[str, ...]
) -> None:
    assert lock(sizes=[1] * cases).lock_notices() == notices
    # Only `held_out` can give `not_worse`.
    assert lock(sizes=[1] * cases, held_in=[1] * 30).lock_notices() == notices
    assert lock(held_in=[1] * cases).lock_notices() == ()
    # These have no answer `not_worse` of their own.
    assert lock("improvement", sizes=[1] * cases).lock_notices() == ()
    assert lock("harm", sizes=[1] * cases).lock_notices() == ()


SAME, DOWN = singles(("pass", "pass", 30)), singles(("pass", "fail", 30))
UP = singles(("fail", "pass", 12), ("pass", "pass", 18))
ONE_BLANK = [*SAME[1:], [("pass", "infrastructure")]]
SOME_DOWN = singles(("pass", "pass", 25), ("pass", "fail", 5))
SEVEN = singles(("pass", "pass", 23), ("pass", "fail", 6))
HIDDEN_BLANK = [*SEVEN, [("pass", "infrastructure")]]
HIDDEN_STOP = [*SEVEN, [("agent_timeout", "agent_timeout")]]
CLOSED, NOT_RUN = StageRecord((), "closed"), StageRecord((), "not_run")


def in_stages(
    first: Units | StageRecord,
    last: Units | StageRecord,
    question: str = "non_regression",
    order: bool | None = True,
    screen: bool = True,
    **change: Any,
) -> Answer:
    """Ask a test with two stages. A stage that was not evaluated has 30 planned cases.

    `screen` tells if the other claims of the screen passed. The function accepts one of the two
    marks of the screen, and it refuses the opposite one.
    """
    sizes = [
        [1] * (30 if isinstance(stage, StageRecord) else len(stage)) for stage in (first, last)
    ]
    change = {"screen_requires": ["target_improvement"] if question == "improvement" else []} | (
        change
    )
    locked = lock(question, held_in=sizes[0], sizes=sizes[1], **change)
    end = last if isinstance(last, StageRecord) else record(last)
    marks = (None,) if isinstance(first, StageRecord) else (True, False)
    answers: list[Answer] = []
    for mark in marks:
        start = first if isinstance(first, StageRecord) else record(first, screen, mark)
        try:
            answers.append(
                answer_question(locked, [start, end], mixed_order_kept=order, source="goppi")
            )
        except ComparisonRefusal as refusal:
            if refusal.code != "SCREEN_DOES_NOT_AGREE":
                raise
    (answer,) = answers
    return answer


COUNT, REFUSE = "count_against_candidate", "refuse"
TARGET, COMPLETE = ["target_improvement"], ["data_completeness"]


@pytest.mark.parametrize(
    ("first", "last", "missing", "stage", "result"),
    [
        (SAME, SAME, COUNT, "held_out", "not_worse"),
        (SOME_DOWN, SAME, COUNT, "held_out", "not_worse"),
        (ONE_BLANK, SAME, COUNT, "held_out", "not_worse"),
        (SAME, SOME_DOWN, COUNT, "held_out", "inconclusive"),
        (SAME, DOWN, COUNT, "held_out", "worse"),
        (DOWN, SAME, COUNT, "held_in", "worse"),
        (DOWN, DOWN, COUNT, "held_in", "worse"),
        ([*DOWN[1:], ONE_BLANK[-1]], SAME, REFUSE, "held_in", "worse"),
        (ONE_BLANK, SAME, REFUSE, "held_in", "not_available"),
        (ONE_BLANK, ONE_BLANK, REFUSE, "held_in", "not_available"),
        (SAME, ONE_BLANK, REFUSE, "held_out", "not_available"),
        # A confirmed decline comes first, also in the second stage or next to a closed one.
        (ONE_BLANK, DOWN, REFUSE, "held_out", "worse"),
        (CLOSED, DOWN, COUNT, "held_out", "worse"),
        (NOT_RUN, DOWN, COUNT, "held_out", "worse"),
        (DOWN, CLOSED, COUNT, "held_in", "worse"),
        (NOT_RUN, SAME, COUNT, "held_in", "not_available"),
        (ONE_BLANK, CLOSED, REFUSE, "held_out", "not_available"),
        # A closed stage comes before a stage that did not run.
        (NOT_RUN, CLOSED, COUNT, "held_out", "not_available"),
        (SOME_DOWN, NOT_RUN, COUNT, "held_out", "not_available"),
        # `held_in` already prevents `not_worse`, so it gives the reason.
        (ONE_BLANK, NOT_RUN, REFUSE, "held_in", "not_available"),
        (HIDDEN_BLANK, NOT_RUN, COUNT, "held_in", "inconclusive"),
        (HIDDEN_STOP, NOT_RUN, COUNT, "held_in", "inconclusive"),
        (HIDDEN_BLANK, CLOSED, COUNT, "held_out", "not_available"),
        (CLOSED, NOT_RUN, COUNT, "held_in", "not_available"),
        # The first stage can be too small to be `worse`.
        (SAME[:2], SAME, REFUSE, "held_out", "not_worse"),
    ],
)
def test_the_answer_of_two_stages_names_its_stage(
    first: Any, last: Any, missing: str, stage: str, result: str
) -> None:
    answer = in_stages(first, last, missing_outcomes=missing)
    assert (answer.stage, answer.result) == (stage, result)
    # Without `held_out`, no change of the outcomes of `held_in` gives `not_worse`.
    assert last is not NOT_RUN or answer.notices == ()


@pytest.mark.parametrize(
    ("first", "last", "missing", "stage", "result", "reason"),
    [
        (SAME, SAME, COUNT, "held_in", "not_available", "held_in_screen_not_passed"),
        (SAME, SOME_DOWN, COUNT, "held_in", "not_available", "held_in_screen_not_passed"),
        (SAME, NOT_RUN, COUNT, "held_in", "not_available", "held_in_screen_not_passed"),
        # A more exact cause comes first.
        (SAME, DOWN, COUNT, "held_out", "worse", "decline_confirmed"),
        (DOWN, SAME, COUNT, "held_in", "worse", "decline_confirmed"),
        (SAME, CLOSED, COUNT, "held_out", "not_available", "stage_not_evaluated"),
        (NOT_RUN, SAME, COUNT, "held_in", "not_available", "stage_not_evaluated"),
        (ONE_BLANK, SAME, REFUSE, "held_in", "not_available", "missing_outcome_refused"),
        (HIDDEN_BLANK, SAME, COUNT, "held_in", "inconclusive", "decline_with_blanks_counted"),
        (
            HIDDEN_STOP,
            NOT_RUN,
            COUNT,
            "held_in",
            "inconclusive",
            "decline_with_stopped_baseline_as_pass",
        ),
    ],
)
def test_not_worse_needs_the_screen_of_the_first_stage(
    first: Any, last: Any, missing: str, stage: str, result: str, reason: str
) -> None:
    answer = in_stages(first, last, screen=False, missing_outcomes=missing)
    assert (answer.stage, answer.result, answer.reason) == (stage, result, reason)


@pytest.mark.parametrize("question", ["non_regression", "improvement"])
def test_a_line_looks_at_the_two_stages_before_the_next_line(question: str) -> None:
    """A hidden decline by blanks in `held_out` is before one by stops in `held_in`."""
    for first, last, stage, reason in (
        (HIDDEN_STOP, HIDDEN_BLANK, "held_out", "decline_with_blanks_counted"),
        (HIDDEN_BLANK, HIDDEN_BLANK, "held_in", "decline_with_blanks_counted"),
        (HIDDEN_STOP, HIDDEN_STOP, "held_in", "decline_with_stopped_baseline_as_pass"),
        (SAME, HIDDEN_STOP, "held_out", "decline_with_stopped_baseline_as_pass"),
    ):
        answer = in_stages(first, last, question)
        assert (answer.stage, answer.reason) == (stage, reason)


@pytest.mark.parametrize("question", ["non_regression", "improvement"])
def test_independence_that_is_not_declared_is_an_answer_of_the_main_stage(question: str) -> None:
    answer = in_stages(DOWN, DOWN, question, independence_declared=None)
    main = "held_out" if question == "non_regression" else "held_in"
    assert (answer.stage, answer.reason) == (main, "independence_not_declared")
    assert [counts.stage for counts in answer.evaluated] == ["held_in", "held_out"]


ONE_UP = singles(("fail", "pass", 1), ("pass", "pass", 29))
STOP_UP = singles(("agent_timeout", "pass", 1), ("pass", "pass", 29))
# In the reading `strict`, this is a decline.
MANY_STOPS = [*ONE_UP[:20], *singles(("agent_timeout", "agent_timeout", 10))]
STOPS_UP = singles(("agent_timeout", "pass", 12), ("pass", "pass", 18))


@pytest.mark.parametrize(
    ("first", "last", "change", "stage", "reason"),
    [
        (UP, ONE_UP, {}, "held_in", "improvement_met"),
        (UP, NOT_RUN, {}, "held_out", "stage_not_evaluated"),
        (UP, ONE_UP, {"screen": False}, "held_in", "held_in_screen_not_passed"),
        (UP, ONE_UP, {"minimum_pairs": 30}, "held_in", "improvement_met"),
        (UP, ONE_UP, {"minimum_pairs": 31}, "held_in", "minimum_pairs_not_met"),
        (UP, CLOSED, {}, "held_out", "stage_not_evaluated"),
        (NOT_RUN, UP, {}, "held_in", "stage_not_evaluated"),
        # Without its screen, `held_in` is the cause that `held_out` was not run.
        (UP, NOT_RUN, {"screen": False}, "held_in", "held_in_screen_not_passed"),
        (SAME, NOT_RUN, {"screen": False}, "held_in", "improvement_not_met"),
        (UP, CLOSED, {"screen": False}, "held_out", "stage_not_evaluated"),
        (DOWN, NOT_RUN, {}, "held_in", "decline_confirmed"),
        (CLOSED, CLOSED, {}, "held_in", "stage_not_evaluated"),
        (UP, SAME, {}, "held_out", "last_stage_not_positive"),
        # With the mixed order kept, the stops of the old version count as recorded.
        (UP, MANY_STOPS, {}, "held_in", "improvement_met"),
        (UP, MANY_STOPS, {"order": False}, "held_in", "stopped_baseline_without_mixed_order"),
        # The first condition that is not met gives the reason.
        (UP, SAME, {"screen": False, "minimum_pairs": 31}, "held_in", "minimum_pairs_not_met"),
        (UP, SAME, {"screen": False}, "held_in", "held_in_screen_not_passed"),
        (UP, SAME, {"minimum_pairs": 31}, "held_in", "minimum_pairs_not_met"),
        (SAME, SAME, {"screen": False, "minimum_pairs": 31}, "held_in", "improvement_not_met"),
        # The blanks of `held_out` do not count for the smallest number of pairs.
        (UP, [*ONE_UP, *ONE_BLANK[-1:], *UP], {"minimum_pairs": 30}, "held_in", "improvement_met"),
        (UP, ONE_BLANK, {"missing_outcomes": REFUSE}, "held_out", "missing_outcome_refused"),
        (STOPS_UP, ONE_UP, {"order": False}, "held_in", "stopped_baseline_without_mixed_order"),
        (UP, STOP_UP, {"order": False}, "held_in", "stopped_baseline_without_mixed_order"),
    ],
)
def test_better_needs_its_stage_conditions(
    first: Any, last: Any, change: dict[str, Any], stage: str, reason: str
) -> None:
    answer = in_stages(first, last, "improvement", **change)
    assert (answer.stage, answer.reason) == (stage, reason)
    if reason == "last_stage_not_positive":
        assert counts_of(answer).readings["blanks_against"].improved == 0


def test_a_test_with_one_stage_has_no_screen_but_it_has_a_smallest_number_of_pairs() -> None:
    assert ask(lock("improvement"), UP).result == "better"
    assert ask(lock("improvement"), UP).screen_passed is None
    for blank in (("pass", "infrastructure"), ("infrastructure", "pass")):
        answer = ask(lock("improvement", minimum_pairs=30), [*UP[:-1], [blank]])
        assert answer.reason == "minimum_pairs_not_met"
    # A slot that stopped is a complete pair.
    stopped = [*UP[:-1], [("agent_timeout", "agent_timeout")]]
    assert ask(lock("improvement", minimum_pairs=30), stopped).result == "better"


@pytest.mark.parametrize("question", ["non_regression", "improvement"])
@pytest.mark.parametrize("missing", [COUNT, REFUSE])
def test_a_blank_in_one_of_two_stages_never_helps(question: str, missing: str) -> None:
    draw = random.Random(f"stages {question} {missing}")
    accepted = worse = 0
    for _ in range(300):
        stages = [draw_units(draw, question, (1,) * 30, 6) for _ in range(2)]
        change: dict[str, Any] = {"order": draw.choice((True, False, None))}
        if question == "improvement":
            change["minimum_pairs"] = draw.randint(24, 30)
        before = in_stages(stages[0], stages[1], question, missing_outcomes=missing, **change)
        blanked = [[list(unit) for unit in units] for units in stages]
        place, row, arm = draw.randrange(2), draw.randrange(30), draw.randrange(2)
        pair = list(stages[place][row][0])
        pair[arm] = "infrastructure"
        blanked[place][row] = [(pair[0], pair[1])]
        after = in_stages(blanked[0], blanked[1], question, missing_outcomes=missing, **change)
        if RANK[after.result] == 2:  # noqa: PLR2004
            accepted += 1
            assert RANK[before.result] == 2, (stages, place, row, arm)  # noqa: PLR2004
        worse += before.result == "worse"
    assert (accepted > 0) is (missing == COUNT)
    assert worse > 0


def test_more_than_200_single_cases_use_the_rule_for_groups() -> None:
    for cases, rule in ((200, "cases"), (201, "groups")):
        answer = ask(lock("improvement", sizes=[1] * cases), singles(("fail", "pass", cases)))
        counts = counts_of(answer)
        assert (counts.rule, counts.units, counts.planned_cases) == (rule, cases, cases)
        assert answer.result == "better"
    # Each stage chooses its own rule.
    answer = in_stages(singles(("pass", "pass", 201)), SAME)
    assert [counts.rule for counts in answer.evaluated] == ["groups", "cases"]


def test_the_limits_on_the_cases_in_each_stage() -> None:
    lock(held_in=[1] * 2)
    for question, held_in in (("non_regression", [1] * 30), ("non_regression", None)):
        with pytest.raises(ComparisonRefusal) as refusal:
            lock(question, sizes=[1] * 2, held_in=held_in).lock_notices()
        assert refusal.value.code == "DECLINE_NOT_REACHABLE"


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"improvement_threshold": None}, "IMPROVEMENT_THRESHOLD_INVALID"),
        ({"improvement_threshold": "0.050001"}, "IMPROVEMENT_THRESHOLD_INVALID"),
        ({"error_per_direction": None}, "ERROR_INVALID"),
        ({"error_per_direction": "0.049999"}, "ERROR_INVALID"),
        ({"missing_outcomes": None}, "MISSING_OUTCOMES_INVALID"),
        ({"harm_margin": "0.1"}, "HARM_MARGIN_WITH_QUESTION"),
        ({"question": "speed"}, "QUESTION_REQUIRED"),
        ({"one_means_of_the_input": None}, "OUTCOME_MEANING_REQUIRED"),
        ({"one_means_of_the_input": "bad_event"}, "OUTCOME_MEANING_MISMATCH"),
        ({"violation_value": 1}, "OUTCOME_MEANING_MISMATCH"),
        # Two conditions or more apply. The first code of the table is reported.
        ({"one_means": None, "one_means_of_the_input": "pass"}, "OUTCOME_MEANING_REQUIRED"),
        ({"one_means": "bad_event", "violation_value": 0}, "OUTCOME_MEANING_MISMATCH"),
        ({"one_means": "bad_event", "harm_margin": "0.1"}, "COMPARISON_NEEDS_PASS_OUTCOMES"),
        ({"one_means": "bad_event", "question": "speed"}, "COMPARISON_NEEDS_PASS_OUTCOMES"),
        ({"one_means": "bad_event", "question": None}, "QUESTION_REQUIRED"),
        ({"question": "speed", "harm_margin": "0.1"}, "HARM_MARGIN_WITH_QUESTION"),
        ({"question": None, "control_arm": True, "margin": "0.30"}, "QUESTION_REQUIRED"),
        ({"control_arm": True, "one_means": "bad_event"}, "COMPARISON_NEEDS_PASS_OUTCOMES"),
        ({"control_arm": True, "harm_margin": "0.1"}, "HARM_MARGIN_WITH_QUESTION"),
        ({"control_arm": True, "margin": "0.30"}, "CONTROL_ARM_NOT_ALLOWED"),
        ({"error_per_direction": "0.01", "margin": "0.10"}, "DECIMAL_TEXT"),
        ({"error_per_direction": "0.01", "improvement_threshold": "0.5"}, "ERROR_INVALID"),
        ({"improvement_threshold": "0.5", "margin": None}, "IMPROVEMENT_THRESHOLD_INVALID"),
        ({"question": "improvement", "margin": "0.3"}, "MARGIN_NOT_ALLOWED"),
        ({"margin": None, "missing_outcomes": None}, "MARGIN_REQUIRED"),
        ({"margin": "0.3", "missing_outcomes": None}, "MARGIN_TOO_LARGE"),
        ({"missing_outcomes": None, "minimum_pairs": 1}, "MISSING_OUTCOMES_INVALID"),
        ({"minimum_pairs": 1, "screen_requires": TARGET}, "MINIMUM_PAIRS_INVALID"),
        ({"screen_requires": COMPLETE, "sizes": [1] * 2}, "SCREEN_CLAIM_NOT_ALLOWED"),
        ({"screen_requires": TARGET}, "SCREEN_CLAIM_NOT_ALLOWED"),
        ({"maximum_case_drop_rate": "0.10", "margin": None}, "DECIMAL_TEXT"),
    ],
)
def test_a_locked_value_that_the_rule_refuses_gives_its_code(change: Any, code: str) -> None:
    with pytest.raises(ComparisonRefusal) as refusal:
        lock(**change).lock_notices()
    assert refusal.value.code == code


@pytest.mark.parametrize(
    ("question", "change", "code"),
    [
        ("improvement", {"error_per_direction": "0"}, "ERROR_INVALID"),
        ("improvement", {"error_per_direction": "0.050001"}, "ERROR_INVALID"),
        ("improvement", {"improvement_threshold": None}, "IMPROVEMENT_THRESHOLD_INVALID"),
        ("improvement", {"improvement_threshold": "1"}, "IMPROVEMENT_THRESHOLD_INVALID"),
        ("improvement", {"minimum_pairs": 0}, "MINIMUM_PAIRS_INVALID"),
        ("improvement", {"minimum_pairs": True}, "MINIMUM_PAIRS_INVALID"),
        ("improvement", {"minimum_pairs": 0, "screen_requires": COMPLETE}, "MINIMUM_PAIRS_INVALID"),
        ("improvement", {"screen_requires": COMPLETE}, "CASE_DROP_RATE_INVALID"),
        (
            "improvement",
            {"screen_requires": COMPLETE, "maximum_case_drop_rate": "1"},
            "CASE_DROP_RATE_INVALID",
        ),
        ("improvement", {"minimum_pairs": None}, "MINIMUM_PAIRS_INVALID"),
        ("improvement", {"screen_requires": ["critical"]}, "SCREEN_CLAIM_NOT_ALLOWED"),
        ("improvement", {"screen_requires": [["critical"]]}, "SCREEN_CLAIM_NOT_ALLOWED"),
        ("improvement", {"screen_requires": "target_improvement"}, "SCREEN_CLAIM_NOT_ALLOWED"),
        ("harm", {"one_means_of_the_input": None}, "OUTCOME_MEANING_REQUIRED"),
        ("harm", {"error_per_direction": "0.01"}, "ERROR_INVALID"),
        ("harm", {"harm_margin": "0.200001"}, "MARGIN_TOO_LARGE"),
        ("harm", {"missing_outcomes": None}, "MISSING_OUTCOMES_INVALID"),
    ],
)
def test_each_question_has_its_own_limits(question: str, change: Any, code: str) -> None:
    with pytest.raises(ComparisonRefusal) as refusal:
        lock(question, **change).lock_notices()
    assert refusal.value.code == code


def test_the_values_at_the_limits_are_accepted() -> None:
    zero = lock(margin="0", improvement_threshold="0")
    assert ask(zero, DOWN).result == "worse"
    lock(margin="0.2", error_per_direction="0.05", improvement_threshold="0.05")
    lock("improvement", error_per_direction="0.000001", improvement_threshold="0.999999")
    lock("improvement", error_per_direction="0.05", improvement_threshold="0")
    assert ask(lock("harm", harm_margin="0"), DOWN).result == "worse"
    assert lock("improvement", control_arm=True).control_arm is True
    lock(one_means_of_the_input="pass", violation_value=0)


@pytest.mark.parametrize(
    ("question", "change"),
    [
        ("non_regression", {"sizes": []}),
        ("non_regression", {"held_in": []}),
        ("non_regression", {"harm_margins": "0.1"}),
        ("non_regression", {"control_arm": 0}),
        ("non_regression", {"control_arm": None}),
        ("non_regression", {"grouped": None}),
        ("non_regression", {"grouped": 1}),
        ("non_regression", {"sizes": [3] * 40, "grouped": False}),
        ("non_regression", {"independence_declared": "true"}),
        ("non_regression", {"independence_declared": 1}),
        ("non_regression", {"independence_declared": ABSENT}),
        # These values have no effect in the test, so the author possibly wants another test.
        ("non_regression", {"screen_requires": []}),
        ("non_regression", {"held_in": [1] * 30, "screen_requires": None}),
        ("non_regression", {"maximum_case_drop_rate": "0.1"}),
        ("improvement", {"maximum_case_drop_rate": "0.1"}),
        ("harm", {"margin": "0.1"}),
        ("harm", {"margin": "0"}),
        ("harm", {"improvement_threshold": "0.1"}),
        ("harm", {"held_in": [1] * 30, "screen_requires": None}),
    ],
)
def test_a_value_that_is_absent_or_has_no_effect_or_another_type_is_refused(
    question: str, change: Any
) -> None:
    locked = lock(question, **change)
    with pytest.raises(ComparisonRefusal) as refusal:
        locked.lock_notices()
    assert refusal.value.code == "RECORD_FORM_INVALID"


@pytest.mark.parametrize("value", [None, 2, False, "0", 0.0])
def test_a_violation_value_of_another_form_does_not_agree(value: Any) -> None:
    with pytest.raises(ComparisonRefusal) as refusal:
        lock(violation_value=value)
    assert refusal.value.code == "OUTCOME_MEANING_MISMATCH"


def test_a_plan_has_one_stage_or_the_two_stages_in_their_order() -> None:
    first, last = plan([1] * 30, "held_in"), plan([1] * 30, "held_out")
    double = PlannedStage((("a", None), ("a", None)))
    number = PlannedStage(((cast(str, 1), None),))
    group = PlannedStage((("a", cast(str, 1)),))
    two = lock(held_in=[1] * 30)
    for stages in ((), (last, first), (first, first), (first,), (double,), (number,), (group,)):
        for usual in (lock(grouped=True), replace(two, grouped=True)):
            with pytest.raises(ComparisonRefusal) as refusal:
                replace(usual, stages=stages).lock_notices()
            assert refusal.value.code == "RECORD_FORM_INVALID"


@pytest.mark.parametrize("name", ["margin", "improvement_threshold", "error_per_direction"])
@pytest.mark.parametrize(
    ("text", "form"),
    [
        ("0.050", "0.05"),
        (".05", "0.05"),
        ("5e-2", "0.05"),
        (0.05, "0.05"),
        ("0.0", "0"),
        ("0.00000000", "0"),
        ("-0", "0"),
        (0, "0"),
        ("1.0", "1"),
        # There is no such form for these values, so the message has an example.
        ("-0.05", "0.1"),
        ("0.0000001", "0.1"),
        ("0.1234567", "0.1"),
        ("1e999999999", "0.1"),
        ("", "0.1"),
        ("NaN", "0.1"),
        ("Infinity", "0.1"),
    ],
)
def test_each_decimal_value_has_one_form_and_the_message_shows_it(
    name: str, text: object, form: str
) -> None:
    with pytest.raises(ComparisonRefusal, match=re.escape(f'Write "{form}".')) as refusal:
        lock(**cast(Any, {name: text}))
    assert refusal.value.code == "DECIMAL_TEXT"


def test_a_decline_that_the_groups_cannot_reach() -> None:
    with pytest.raises(ComparisonRefusal) as refusal:
        lock(sizes=[3] * 4).lock_notices()
    assert refusal.value.code == "DECLINE_NOT_REACHABLE"
    same: Units = [[("pass", "pass")] * 3] * 4
    assert ask(lock("improvement", sizes=[3] * 4), same).notices == ()
    assert ask(lock("harm", sizes=[3] * 4), same).notices == ("harm_not_reachable",)
    assert ask(lock("harm", sizes=[1] * 2), singles(("pass", "fail", 2))).notices == (
        "harm_not_reachable",
        NO_REASON,
    )


def slot(case: str = "0-0", arm: Any = "baseline", outcome: str = "pass", **more: Any) -> Any:
    return SlotRecord(case, arm, outcome, **cast(Any, {"run": f"{arm} again"} | more))


def ask_slots(locked: LockedValues, *added: SlotRecord) -> Answer:
    """Ask the usual test with 30 equal cases and some more recorded slots."""
    slots = (*record(SAME).slots, *added)
    return answer_question(
        locked, [StageRecord(slots, "evaluated")], mixed_order_kept=True, source="eosa"
    )


def test_only_repeat_0_gives_the_outcome_of_a_case() -> None:
    usual = ask_slots(lock())
    repeats = [slot(f"{case}-0", "candidate", "fail", repeat=1) for case in range(30)]
    answer = ask_slots(lock(), *repeats)
    assert counts_of(answer).other_repeats == 30  # noqa: PLR2004
    assert replace(counts_of(answer), other_repeats=0) == usual.counts
    assert (answer.result, answer.notices) == (usual.result, usual.notices)
    # A case that has only another repeat has no record.
    slots = tuple(
        replace(row, repeat=1) if row.case == "0-0" else row for row in record(SAME).slots
    )
    alone = answer_question(
        lock(), [StageRecord(slots, "evaluated")], mixed_order_kept=True, source="eosa"
    )
    assert counts_of(alone).candidate.blanks == {"no_record": 1}


def test_a_slot_of_one_arm_only_gives_one_blank() -> None:
    slots = tuple(row for row in record(SAME).slots if row.case != "0-0")
    answer = answer_question(
        lock(),
        [StageRecord((*slots, slot(arm="candidate")), "evaluated")],
        mixed_order_kept=True,
        source="eosa",
    )
    assert counts_of(answer).baseline.blanks == {"no_record": 1}
    assert counts_of(answer).candidate.blanks == {}


@pytest.mark.parametrize(
    ("added", "code"),
    [
        ((slot("other"),), "CASE_NOT_PLANNED"),
        ((slot(outcome="fail"),), "SLOT_RECORDED_TWICE"),
        ((slot(),), "SLOT_RECORDED_TWICE"),
        ((slot(repeat=2), slot(repeat=2)), "SLOT_RECORDED_TWICE"),
        ((slot(repeat=1, run="a"), slot(arm="candidate", repeat=2, run="a")), "ONE_RUN"),
        # An empty text is a name too.
        ((slot(repeat=1, run=""), slot(arm="candidate", repeat=1, run="")), "ONE_RUN"),
        # The first code of the table is reported.
        ((slot(), slot("other")), "CASE_NOT_PLANNED"),
        (
            (
                slot(repeat=1, run="a"),
                slot(arm="candidate", repeat=1, run="a"),
                slot(arm="candidate", repeat=1),
            ),
            "SLOT_RECORDED_TWICE",
        ),
    ],
)
def test_a_record_that_does_not_agree_with_the_plan_is_refused(added: Any, code: str) -> None:
    with pytest.raises(ComparisonRefusal) as refusal:
        ask_slots(lock(), *added)
    assert refusal.value.code == code.replace("ONE_RUN", "ONE_RUN_FOR_TWO_ARMS")


def test_a_run_can_be_the_same_in_different_cases_and_in_the_repeats_of_one_arm() -> None:
    ask_slots(
        lock(),
        slot(repeat=1, run="a"),
        slot(repeat=2, run="a"),
        slot("1-0", "candidate", repeat=1, run="a"),
    )


def test_a_case_without_a_group_is_refused_at_the_lock_and_in_the_record() -> None:
    cases = plan([1] * 30).cases
    some = replace(lock(), grouped=True, stages=(PlannedStage((("0-0", "a group"), *cases[1:])),))
    two = replace(lock(held_in=[1] * 30), grouped=True)
    other = replace(two, stages=(plan([3] * 40, "held_in"), two.stages[1]))
    # No case at all has its group.
    for locked in (some, other, two, lock(grouped=True)):
        with pytest.raises(ComparisonRefusal) as refusal:
            locked.lock_notices()
        assert refusal.value.code == "GROUP_REQUIRED"
    for added, code in (
        (replace(slot(), run=cast(str, 7)), "RECORD_FORM_INVALID"),
        (slot("other"), "GROUP_REQUIRED"),
    ):
        with pytest.raises(ComparisonRefusal) as refusal:
            ask_slots(some, added)
        assert refusal.value.code == code


@pytest.mark.parametrize("status", ["closed", "not_run"])
def test_a_stage_that_was_not_evaluated_has_no_outcomes(status: Any) -> None:
    filled = StageRecord((slot("other", run=None),), status)
    for question in ("non_regression", "improvement"):
        for stages in ((DOWN, filled), (filled, DOWN)):
            with pytest.raises(ComparisonRefusal) as refusal:
                in_stages(*stages, question)
            assert refusal.value.code == "OUTCOMES_WITHOUT_EVALUATION"
        empty = in_stages(SAME, StageRecord((), status), question)
        assert [counts.stage for counts in empty.evaluated] == ["held_in"]
        later = in_stages(StageRecord((), status), SAME, question)
        assert (empty.screen_passed, later.screen_passed) == (question == "non_regression", None)
    # The screen of an improvement did not pass, so `held_in` gives the reason.
    assert (empty.stage, empty.reason) == (
        ("held_in", "improvement_not_met")
        if status == "not_run"
        else ("held_out", "stage_not_evaluated")
    )


def ask_marked(
    locked: LockedValues, first: StageRecord, last: Units = SAME, source: Source = "goppi"
) -> Answer:
    return answer_question(locked, [first, record(last)], mixed_order_kept=True, source=source)


@pytest.mark.parametrize("mark", [None, "yes", 1, ABSENT])
def test_a_mark_that_is_not_true_or_false_is_refused(mark: Any) -> None:
    locked = lock(held_in=[1] * 30)
    wrong = [record(SAME, other, mark) for other in (True, False)]
    wrong += [record(SAME, mark, passed) for passed in (True, False)]
    for first in wrong:
        with pytest.raises(ComparisonRefusal) as refusal:
            ask_marked(locked, first)
        assert refusal.value.code == "RECORD_FORM_INVALID"


def test_only_an_evaluated_first_stage_has_marks_of_the_screen() -> None:
    locked = lock(held_in=[1] * 30)
    good, marks = record(SAME, True, True), {"other_claims_passed": True, "screen_passed": True}
    ask_marked(locked, good)
    for name, value in marks.items():
        for stages in (
            [good, replace(record(SAME), **{name: value})],
            [replace(NOT_RUN, **{name: value}), record(SAME)],
        ):
            with pytest.raises(ComparisonRefusal) as refusal:
                answer_question(locked, stages, mixed_order_kept=True, source="goppi")
            assert refusal.value.code == "RECORD_FORM_INVALID"
        with pytest.raises(ComparisonRefusal) as refusal:
            one = replace(record(SAME), **{name: value})
            answer_question(lock(), [one], mixed_order_kept=True, source="eosa")
        assert refusal.value.code == "RECORD_FORM_INVALID"


ONLY = {"screen_requires": COMPLETE}


def blanks(count: int) -> Units:
    return [*UP[: 30 - count], *singles(("infrastructure", "pass", count))]


@pytest.mark.parametrize(
    ("question", "first", "change", "other", "passed"),
    [
        ("improvement", UP, {}, True, True),
        ("improvement", UP, {}, False, False),
        ("improvement", SAME, {}, True, False),
        # Without the claim, the screen does not need an improvement.
        ("improvement", SAME, {"screen_requires": []}, True, True),
        ("improvement", UP, {"minimum_pairs": 30}, True, True),
        ("improvement", blanks(1), {"minimum_pairs": 30}, True, False),
        ("improvement", blanks(1), {"minimum_pairs": 30, "screen_requires": []}, True, True),
        # 3 of 30 cases are exactly the limit. A blank in each arm of one case is one case.
        ("improvement", blanks(3), DROP := {"maximum_case_drop_rate": "0.1"} | ONLY, True, True),
        ("improvement", blanks(4), DROP, True, False),
        ("improvement", blanks(4), {"screen_requires": TARGET}, True, True),
        ("improvement", SAME, DROP | {"screen_requires": [*TARGET, *COMPLETE]}, True, False),
        ("non_regression", SAME, {}, True, True),
        ("non_regression", SAME, {}, False, False),
        ("non_regression", SOME_DOWN, {}, True, True),
        ("non_regression", DOWN, {}, True, False),
        ("non_regression", HIDDEN_BLANK, {}, True, False),
        ("non_regression", HIDDEN_STOP, {}, True, False),
        ("non_regression", ONE_BLANK, {}, True, True),
        ("non_regression", ONE_BLANK, {"missing_outcomes": REFUSE}, True, False),
    ],
)
def test_the_screen_is_calculated_and_the_opposite_mark_is_refused(
    question: str, first: Units, change: dict[str, Any], other: bool, passed: bool
) -> None:
    requires: dict[str, Any] = {"screen_requires": TARGET} if question == "improvement" else {}
    locked = lock(question, held_in=[1] * 30, **(requires | change))
    assert ask_marked(locked, record(first, other, passed)).screen_passed is passed
    with pytest.raises(ComparisonRefusal) as refusal:
        ask_marked(locked, record(first, other, not passed))
    assert refusal.value.code == "SCREEN_DOES_NOT_AGREE"


def test_the_refusals_of_a_record_have_the_order_of_the_contract() -> None:
    """Start with a record that has each problem. Then repair the first one, and ask again."""
    small = replace(lock(held_in=[1] * 30, sizes=[1] * 2), grouped=True, screen_requires=TARGET)
    slots = record(SAME).slots
    same = replace(slots[1], run=slots[0].run)
    first = StageRecord((slots[0], same, same, slot("other"), slot(run=None)), "evaluated", True)
    bad, last = StageRecord((slot("other"),), "closed"), record(SAME[:2])
    single = PlannedStage((*small.stages[0].cases, ("0-0", None)), "held_in")
    locked = replace(small, stages=(single, small.stages[1]))

    def code_of(locked: LockedValues, *records: StageRecord, source: Any = "goppi") -> str:
        with pytest.raises(ComparisonRefusal) as refusal:
            answer_question(locked, records, mixed_order_kept=True, source=source)
        return refusal.value.code

    assert code_of(locked, first) == "STAGES_REQUIRED"
    for source in ("external", "eosa"):
        assert code_of(locked, first, bad, source=source) == "STAGES_NOT_ALLOWED"
    assert code_of(locked, first, bad) == "SCREEN_CLAIM_NOT_ALLOWED"
    locked = replace(locked, screen_requires=())
    assert code_of(locked, first, bad) == "OUTCOMES_WITHOUT_EVALUATION"
    assert code_of(locked, first, last) == "RECORD_FORM_INVALID"
    locked = small = replace(small, screen_requires=())
    assert code_of(locked, first, last) == "RECORD_FORM_INVALID"
    first = replace(first, slots=first.slots[:-1], screen_passed=False)
    assert code_of(locked, first, last) == "GROUP_REQUIRED"
    locked = replace(small, grouped=False)
    assert code_of(locked, first, last) == "CASE_NOT_PLANNED"
    first = replace(first, slots=first.slots[:-1])
    assert code_of(locked, first, last) == "SLOT_RECORDED_TWICE"
    first = replace(first, slots=first.slots[:-1])
    assert code_of(locked, first, last) == "ONE_RUN_FOR_TWO_ARMS"
    first = record(SAME, True, False)
    assert code_of(locked, first, last) == "DECLINE_NOT_REACHABLE"
    assert code_of(lock(held_in=[1] * 30), first, record(SAME)) == "SCREEN_DOES_NOT_AGREE"


@pytest.mark.parametrize(
    "change",
    [
        {"case": cast(str, 7)},
        {"arm": "control"},
        {"outcome": cast(str, None)},
        {"repeat": -1},
        {"repeat": True},
        {"run": cast(str, 7)},
        {"run": ABSENT},
    ],
)
def test_a_slot_with_a_value_of_another_form_is_refused(change: Any) -> None:
    with pytest.raises(ComparisonRefusal) as refusal:
        ask_slots(lock(), replace(slot(repeat=3), **change))
    assert refusal.value.code == "RECORD_FORM_INVALID"


def test_only_a_test_that_goppi_ran_names_each_run() -> None:
    """Without the two runs, nobody can see that they are one run."""
    unknown = tuple(replace(row, run=None) for row in record(SAME).slots)
    for source in ("external", "eosa"):
        given = StageRecord(unknown, "evaluated")
        answer = answer_question(lock(), [given], mixed_order_kept=None, source=source)
        assert answer.result == "not_worse"
    with pytest.raises(ComparisonRefusal) as refusal:
        ask_marked(lock(held_in=[1] * 30), replace(record(SAME, True, True), slots=unknown))
    assert refusal.value.code == "RECORD_FORM_INVALID"


def test_a_record_of_other_stages_or_an_unknown_source_is_refused() -> None:
    usual, running = record(SAME), StageRecord((), cast(Any, "running"))
    for records, source, order in (
        ([], "eosa", True),
        ([running], "eosa", True),
        ([CLOSED], "eosa", True),
        ([NOT_RUN], "external", True),
        ([replace(usual, slots=ABSENT)], "eosa", True),
        ([usual], "other", True),
        ([usual], ABSENT, True),
        ([usual], "eosa", ABSENT),
        ([usual], "eosa", 1),
    ):
        with pytest.raises(ComparisonRefusal) as refusal:
            answer_question(
                lock(), records, mixed_order_kept=cast(Any, order), source=cast(Any, source)
            )
        assert refusal.value.code == "RECORD_FORM_INVALID"
    # Each use of a harm margin is in eosa alone.
    for source, code in (("external", "RECORD_FORM_INVALID"), ("goppi", "STAGES_REQUIRED")):
        with pytest.raises(ComparisonRefusal) as refusal:
            ask(lock("harm"), SAME, source=cast(Source, source))
        assert refusal.value.code == code


def test_the_checks_run_again_for_each_new_object() -> None:
    with pytest.raises(ComparisonRefusal):
        replace(lock(), margin="0.3")
