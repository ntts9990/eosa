"""The function of the comparison question gives each answer of the contract."""

from __future__ import annotations

import json
import random
import re
from collections.abc import Sequence
from dataclasses import asdict, replace
from decimal import Decimal
from itertools import product
from pathlib import Path
from typing import Any, cast, get_args

import pytest
from _repo_paths import repo_root
from test_paired_decision import exact_upper

from eosa.instrument.evidence import comparison_lock, document_versions
from eosa.instrument.evidence import comparison_question as module
from eosa.instrument.evidence.comparison_lock import (
    ABSENT,
    Absent,
    ComparisonRefusal,
    LockedValues,
    LockNotice,
    PlannedStage,
    RequiredClaims,
    Stage,
    check_outcome_meaning,
    is_number,
    refuse,
)
from eosa.instrument.evidence.comparison_question import (
    HARM_TABLE,
    Answer,
    ArmSlots,
    HarmFinding,
    SlotRecord,
    Source,
    StageCounts,
    StageRecord,
    answer_question,
    conclusion,
    harm_finding,
    join_harm_findings,
)
from eosa.instrument.evidence.document_versions import VersionRefusal, check_version
from eosa.instrument.evidence.harm_margin import parse_comparison
from eosa.instrument.evidence.outcome_classes import OUTCOME_TABLE, slot_class
from eosa.instrument.evidence.paired_case_decision import paired_case_table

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


# The start of the name of each case of `held_out`.
LAST = "last "


def plan(
    sizes: Sequence[int], name: Stage | None = None, grouped: bool | None = None
) -> PlannedStage:
    """Name the cases. A plan with one larger unit has a group for each unit.

    The cases of `held_out` have other names than the cases of `held_in`.
    """
    first = LAST if name == "held_out" else ""
    single = all(size == 1 for size in sizes) if grouped is None else not grouped
    return PlannedStage(
        tuple(
            (f"{first}{unit}-{case}", None if single else f"group {unit}")
            for unit, size in enumerate(sizes)
            for case in range(size)
        ),
        name,
    )


def record(
    units: Units, other: bool | Absent = ABSENT, mark: bool | Absent = ABSENT, first: str = ""
) -> StageRecord:
    """Record the outcomes. A case at the end of a unit can have no record.

    `other` tells if the other claims of the screen passed, and `mark` is the recorded screen.
    """
    return StageRecord(
        tuple(
            SlotRecord(f"{first}{unit}-{case}", arm, outcome, f"{first}{unit}-{case} {arm}")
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
    "violation_value",
}


def slots_of(record: StageRecord) -> tuple[SlotRecord, ...]:
    assert record.slots is not ABSENT
    return record.slots


def unknown_fields(given: dict[str, Any]) -> tuple[str, ...]:
    """Give the names that this reader does not know at their place, also inside the stages."""
    cases = {"planned_cases", "outcomes", "groups"}
    found = set(given) - READ_INPUTS
    if "stages" in given:
        found |= set(given) & cases
    for place in (given, *stages_of(given).values()):
        # With groups, the cases are inside each group.
        if "groups" in place and not without_stages(given):
            found |= set(place) & {"planned_cases", "outcomes"}
        for unit in place.get("groups", []):
            found |= set(unit) - {"count", "planned_cases", "outcomes"}
        for row in (row for unit in (place, *place.get("groups", [])) for row in outcomes_of(unit)):
            found |= set(row) - {"baseline", "candidate", "cases", "without_run"}
    for name, stage in stages_of(given).items():
        claims = "screen" if name == "held_in" else "other_claims_passed"
        if type(stage.get("screen", {})) is not dict:
            refuse("RECORD_FORM_INVALID", "`screen` is not an object")
        found |= set(stage) - {"status", claims, *cases}
        found |= set(stage.get("screen", {})) - {"other_claims_passed", "passed"}
    return tuple(sorted(found))


def stages_of(given: dict[str, Any]) -> dict[Stage, dict[str, Any]]:
    """Give the two known stages. Nobody looks at the content of another one."""
    stages = given.get("stages", {})
    if not isinstance(stages, dict):
        refuse("RECORD_FORM_INVALID", "`stages` is not an object")
    known: dict[Stage, dict[str, Any]] = {name: stages[name] for name in STAGES if name in stages}
    require_type(list(known.values()), dict)
    return known


def locked_values(given: dict[str, Any], stages: Sequence[PlannedStage]) -> LockedValues:
    """Give the values of a record. A field that is not there is `ABSENT` and not null."""
    values: dict[str, Any] = {name: given.get(name, ABSENT) for name in NAMES}
    values["input_meanings"] = tuple(
        given[name] for name in ("one_means_of_the_input",) if name in given
    )
    values["unknown_fields"] = unknown_fields(given)
    required = given.get("screen_requires", ABSENT)
    values["screen_requires"] = (
        tuple(cast(list[Any], required)) if isinstance(required, list) else required
    )
    return LockedValues(stages=tuple(stages), exact_upper=exact_upper, **values)


def without_stages(given: dict[str, Any]) -> bool:
    """Tell if a record of goppi has no stages. Then only the types of its cases count."""
    return given.get("source") == "goppi" and "stages" not in given


def require_type(values: Any, kind: type) -> None:
    if type(values) is not list or any(type(value) is not kind for value in cast(Any, values)):
        refuse("RECORD_FORM_INVALID", f"not a list of {kind.__name__}")


def outcomes_of(unit: dict[str, Any]) -> list[dict[str, Any]]:
    require_type(unit.get("outcomes", []), dict)
    return unit.get("outcomes", [])


def with_whole_numbers(place: dict[str, Any], *, only_types: bool) -> dict[str, Any]:
    """Refuse the types that only this short form of the cases has, and make the numbers whole.

    The function gets the cases and the slots one by one, so it cannot see these fields.
    """

    def number(holder: dict[str, Any], name: str) -> int:
        value = holder.get(name, 0)
        right = is_number(value) and (only_types or (value >= 1 and value == int(value)))
        if not right:
            refuse("RECORD_FORM_INVALID", f"`{name}` is not a whole number from 1")
        return max(int(value), 0)

    def unit(given: dict[str, Any]) -> dict[str, Any]:
        rows = outcomes_of(given)
        for row in rows:
            arms = [row[arm] for arm in ("baseline", "candidate") if arm in row]
            require_type(arms, str)
            require_type(row.get("without_run", []), str)
            if not {"baseline", "candidate"} <= set(row) and not only_types:
                refuse("RECORD_FORM_INVALID", "a row has no outcome for an arm")
        made = given | {"planned_cases": number(given, "planned_cases")}
        full = [row | {"cases": number(row, "cases")} for row in rows]
        full = [row for row in full if {"baseline", "candidate"} <= set(row)]
        return made | ({"outcomes": full} if "outcomes" in given else {})

    if "groups" not in place:
        return unit(place)
    require_type(place["groups"], dict)
    groups = [unit(group) | {"count": number(group, "count")} for group in place["groups"]]
    return place | {"groups": groups}


def sample_stage(
    given: dict[str, Any], name: Stage | None, *, only_types: bool = False
) -> tuple[PlannedStage, StageRecord]:
    """Read the planned cases and the record of one stage of a sample."""
    given = with_whole_numbers(given, only_types=only_types)
    if "groups" in given:
        units = [
            pairs(row.get("outcomes", [])) for row in given["groups"] for _ in range(row["count"])
        ]
        sizes = [row["planned_cases"] for row in given["groups"] for _ in range(row["count"])]
    else:
        units = [[pair] for pair in pairs(given.get("outcomes", []))]
        sizes = [1] * given.get("planned_cases", 0)
    screen = given.get("screen", {})
    recorded = record(
        units,
        given.get("other_claims_passed", screen.get("other_claims_passed", ABSENT)),
        screen.get("passed", ABSENT),
        LAST if name == "held_out" else "",
    )
    parts = [part for row in given.get("groups", [given]) for part in [row] * row.get("count", 1)]
    unnamed = [
        row.get("without_run", [])
        for part in parts
        for row in part.get("outcomes", [])
        for _ in range(row["cases"])
    ]
    recorded = replace(
        recorded,
        slots=tuple(
            replace(slot, run=None) if slot.arm in arms else slot
            for slot, arms in zip(
                slots_of(recorded), (arms for arms in unnamed for _ in range(2)), strict=True
            )
        ),
    )
    told = ["outcomes" in unit for unit in given.get("groups", [given])]
    if any(told) and not all(told) and not only_types:
        refuse("RECORD_FORM_INVALID", "a group has no outcomes")
    if not any(told):
        recorded = replace(recorded, slots=ABSENT)
    status = given.get("status", ABSENT) if name else "evaluated"
    return plan(sizes, name, "groups" in given), replace(recorded, status=status)


def with_problem(
    planned: PlannedStage, recorded: StageRecord, problem: str | None
) -> tuple[PlannedStage, StageRecord]:
    """Put the problem that a sample names into the plan or the record."""
    if problem is None:
        return planned, recorded
    first, *others = slots_of(recorded)
    slot_change: dict[str, dict[str, Any]] = {
        "slot_without_a_run": {"run": ABSENT},
        "repeat_below_0": {"repeat": -1},
        "repeat_with_a_fraction": {"repeat": cast(int, 0.5)},
        "unknown_arm": {"arm": cast(Any, "control")},
    }
    if problem in slot_change:
        first = replace(first, **slot_change[problem])
    elif problem == "case_that_is_not_planned":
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
    elif problem == "case_name_two_times_in_one_stage":
        planned = replace(planned, cases=(*planned.cases, planned.cases[0]))
    else:
        raise AssertionError(problem)
    return planned, replace(recorded, slots=(first, *others))


READ_INPUTS = NAMES | {
    "one_means_of_the_input",
    "screen_requires",
    "stages",
    "groups",
    "planned_cases",
    "outcomes",
    "mixed_order_kept",
    "source",
    "record_problem",
    "violation_rate",
}


def answer_sample(given: dict[str, Any]) -> Answer:
    problem = given.get("record_problem")
    if "stages" in given:
        known = stages_of(given)
        read = [sample_stage(stage, name) for name, stage in known.items()]
        # Give another stage with its name only.
        other = [PlannedStage((), name) for name in given["stages"] if name not in known]
        read += [(planned, StageRecord(ABSENT, ABSENT)) for planned in other]
        if problem is not None:
            assert problem == "case_name_in_two_stages"
            (first, _), (last, recorded) = read
            read[1] = replace(last, cases=(*last.cases, first.cases[0])), recorded
    else:
        read = [sample_stage(given, None, only_types=without_stages(given))]
        if problem is not None:
            read = [with_problem(*read[0], problem)]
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
    if answer.locked.harm_margin is not ABSENT:
        found |= asdict(harm_finding(answer))
    claims = [stage.other_claims_passed for stage in answer.evaluated]
    if answer.locked.screen_requires is not ABSENT:
        end = conclusion(
            answer.locked.table,
            answer.result,
            other_claims_passed=[claim for claim in claims if claim is not None],
            eosa_check="passed",
        )
        found |= {"conclusion": end.conclusion, "conclusion_reason": end.reason}
    return found


@pytest.mark.parametrize("sample", SAMPLES, ids=name_of)
def test_each_shared_sample_gives_its_expected_answer(sample: dict[str, Any]) -> None:
    """The two sides must have the same fields, so a new field of `expected` is a failure."""
    assert shown(answer_sample(sample["input"])) == sample["expected"]


# The tests of this file read each of these kinds, and each field of its entries.
KINDS = {
    "samples": {"name", "text", "input", "expected"},
    "harm_samples": {"name", "text", "input", "expected"},
    "multiverse": {"name", "input", "expected"},
    "planning": {"name", "units", "margin", "improvement_threshold", "notices"},
    "refused": {"name", "input", "code", "eosa_check"},
    "required_claims": {"name", "input", "code"},
    "plans": {"name", "input", "code"},
    "policies": {"name", "input", "code"},
    "versions": {"input", "code"},
    "conclusions": {
        "question",
        "result",
        "stages",
        "eosa_check",
        "conclusion",
        "conclusion_reason",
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
        answer_sample(given)
    assert refusal.value.code == sample["code"]
    # Only this refusal is also an answer of the check of eosa.
    check = "failed" if refusal.value.code == "SCREEN_DOES_NOT_AGREE" else None
    assert sample.get("eosa_check") == check


def test_each_refusal_code_has_a_sample_and_the_order_of_the_contract() -> None:
    known = get_args(comparison_lock.RefusalCode.__value__)
    claims = {row["code"] for row in DOCUMENT["required_claims"]} - {None}
    assert {row["code"] for row in DOCUMENT["refused"]} | claims == set(known)
    written = [
        row[0].strip("`") for row in table_after("Check the conditions in the order of this table")
    ]
    assert written == list(known)


CLAIM_MESSAGE = r": remove `\w+` from the claims of `held_\w+`: .+\. This question permits .+"


@pytest.mark.parametrize("row", DOCUMENT["required_claims"], ids=name_of)
def test_the_claims_that_a_plan_requires_give_their_code(row: dict[str, Any]) -> None:
    given = row["input"]
    screen = [name for name in given["held_in"] if name in (*TARGET, *COMPLETE)]
    rate = {"maximum_case_drop_rate": "0.1"} if "data_completeness" in screen else {}
    change: Any = {"screen_requires": screen} | rate
    locked = lock(given["question"], held_in=[1] * 30, **change)
    required = {stage: tuple(given[stage]) for stage in ("held_in", "held_out")}
    if row["code"] is None:
        assert check_lock(locked, **required) == ()
        return
    # The message names the stage, the claim to remove, the reason and the permitted claims.
    with pytest.raises(ComparisonRefusal, match=CLAIM_MESSAGE) as refusal:
        check_lock(locked, **required)
    assert refusal.value.code == row["code"]


@pytest.mark.parametrize("row", DOCUMENT["plans"], ids=name_of)
def test_the_stages_of_a_plan_give_their_code(row: dict[str, Any]) -> None:
    """The samples have only the question and the claims. The other values are the usual ones."""
    given = row["input"]
    usual = replace(lock(given["question"], held_in=[1] * 30), screen_requires=ABSENT)
    named = {stage.name: stage for stage in usual.stages}
    unknown = set(given) - {"question", "stages", "maximum_case_drop_rate"}
    rate = given.get("maximum_case_drop_rate", ABSENT)

    def code() -> None:
        raw_stages = given.get("stages", {})
        if type(raw_stages) is not dict:
            refuse("RECORD_FORM_INVALID", "`stages` is not an object")
        stages = cast(dict[Any, Any], raw_stages)
        lists: dict[Stage, Any] = {}
        stage_unknown = set(unknown)
        for name in STAGES:
            if name not in stages:
                continue
            held = stages[name]
            if type(held) is not dict:
                refuse("RECORD_FORM_INVALID", "a stage is not an object")
            held_map = cast(dict[str, Any], held)
            stage_unknown |= set(held_map) - {"required_claims"}
            if "required_claims" in held_map:
                require_type(held_map["required_claims"], str)
                lists[name] = held_map["required_claims"]
        plans = tuple(named.get(name, PlannedStage((), name)) for name in stages)
        locked = replace(
            usual,
            stages=plans,
            maximum_case_drop_rate=rate,
            unknown_fields=tuple(sorted(stage_unknown)),
        )
        locked.check_lock(cast(RequiredClaims, lists))

    if row["code"] is None:
        code()
        return
    with pytest.raises(ComparisonRefusal) as refusal:
        code()
    assert refusal.value.code == row["code"]


@pytest.mark.parametrize("row", DOCUMENT["multiverse"], ids=name_of)
def test_each_multiverse_sample_gives_its_joined_finding(row: dict[str, Any]) -> None:
    choices = [
        HarmFinding(choice["finding"], choice["code"], choice["conclusion"])
        for choice in row["input"]
    ]
    found = join_harm_findings(choices)
    assert {
        "finding": found.finding,
        "codes": list(found.codes),
        "conclusion": found.conclusion,
    } == row["expected"]


def test_all_392_multiverse_combinations_match_the_contract_table() -> None:
    entries = list(HARM_TABLE.values())
    checked = 0
    for count in (2, 3):
        for combo in product(entries, repeat=count):
            checked += 1
            found = join_harm_findings(combo)
            findings = {choice.finding for choice in combo}
            conclusions = {choice.conclusion for choice in combo}
            all_codes = tuple(dict.fromkeys(c.code for c in combo if c.code is not None))
            if conclusions == {"reject"}:
                assert found.conclusion == "reject"
                assert found.codes == all_codes
                if len(findings) == 1:
                    assert found.finding == combo[0].finding
                elif findings <= {"harm_established", "harm_with_blanks"}:
                    assert found.finding == "harm_with_blanks"
                else:
                    assert found.finding == "undetermined"
            elif len(findings) == 1 and len(conclusions) == 1:
                assert (found.finding, found.codes, found.conclusion) == (
                    combo[0].finding,
                    all_codes,
                    "needs_human_review",
                )
            else:
                rejected = {
                    c.code for c in combo if c.conclusion == "reject" and c.code is not None
                }
                expected_codes = (
                    *[code for code in all_codes if code not in rejected],
                    "MULTIVERSE_UNSTABLE",
                )
                assert (found.finding, found.codes, found.conclusion) == (
                    "undetermined",
                    expected_codes,
                    "needs_human_review",
                )
    assert checked == len(entries) ** 2 + len(entries) ** 3
    with pytest.raises(ValueError, match="at least one choice"):
        join_harm_findings(())


@pytest.mark.parametrize("row", DOCUMENT["policies"], ids=name_of)
def test_a_policy_of_eosa_gives_its_code(row: dict[str, Any]) -> None:
    if row["code"] is None:
        parse_comparison(row["input"], exact_upper)
        return
    with pytest.raises(ComparisonRefusal) as refusal:
        parse_comparison(row["input"], exact_upper)
    assert refusal.value.code == row["code"]


@pytest.mark.parametrize("row", DOCUMENT["planning"], ids=name_of)
def test_each_planned_sample_gives_its_notices_at_the_lock(row: dict[str, Any]) -> None:
    sizes = [unit["cases"] for unit in row["units"] for _ in range(unit["count"])]
    locked = lock(
        sizes=sizes, margin=row["margin"], improvement_threshold=row["improvement_threshold"]
    )
    assert list(check_lock(locked)) == row["notices"]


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
    retired_all = {**document_versions.NOT_READ, **document_versions.REMOVED_UNRELEASED}
    for retired, advice in retired_all.items():
        with pytest.raises(VersionRefusal, match=re.escape(advice)):
            document_versions.check_removed_version(retired)
        with pytest.raises(VersionRefusal, match=re.escape(advice)):
            document_versions.known_version(retired, ("statistics_synthesis_policy.v4",))


def test_the_policies_of_the_gate_need_its_statement_except_to_show_a_result() -> None:
    for policy, advice in (
        ("goppi.measurement_policy.v2", "`improvement_threshold`"),
        ("statistics_synthesis_policy.v1", "`statistics_synthesis_policy.v4`"),
    ):
        for action in get_args(document_versions.Action.__value__):
            source = document_versions.INPUT_OF_POLICY.get(policy)
            needs_lock = policy == "goppi.measurement_policy.v2" and action in ("start", "continue")
            check_version(
                policy,
                action=action,
                stated_for_the_gate=True,
                lock_stated_for_the_gate=needs_lock,
                input_of_the_ledger=source,
            )
            if action == "show":
                check_version(policy, action=action)
                continue
            with pytest.raises(VersionRefusal, match=advice) as refusal:
                check_version(
                    policy,
                    action=action,
                    lock_stated_for_the_gate=True,
                    input_of_the_ledger=source,
                )
            assert refusal.value.code == "VERSION_ONLY_FOR_THE_GATE"
            if needs_lock:
                for lock_flag in (False,):
                    with pytest.raises(
                        VersionRefusal, match="Finish it with the version that started it"
                    ) as lock_refusal:
                        check_version(
                            policy,
                            action=action,
                            stated_for_the_gate=True,
                            lock_stated_for_the_gate=lock_flag,
                        )
                    assert lock_refusal.value.code == "VERSION_ONLY_FOR_THE_GATE"


@pytest.mark.parametrize(
    "row",
    DOCUMENT["conclusions"],
    ids=lambda row: "-".join(str(value) for value in list(row.values())[:4]),
)
def test_each_combination_gives_its_conclusion(row: dict[str, Any]) -> None:
    held_in, held_out = (row["stages"][name] for name in STAGES)
    found = conclusion(
        row["question"],
        row["result"],
        other_claims_passed=(
            held_in["screen"]["other_claims_passed"],
            held_out["other_claims_passed"],
        ),
        eosa_check=row["eosa_check"],
    )
    assert (found.conclusion, found.reason) == (row["conclusion"], row["conclusion_reason"])


@pytest.mark.parametrize(
    "row", DOCUMENT["tables"], ids=lambda row: f"{row['planned_cases']}-{row['threshold']}"
)
def test_each_shared_table_is_the_table_of_the_calculation(row: dict[str, Any]) -> None:
    table = paired_case_table(
        row["planned_cases"], threshold=row["threshold"], error_per_direction=row["error"]
    )
    assert list(table.required_improved) == row["required_improved"]


def test_the_first_line_of_the_conclusion_that_applies_gives_the_reason() -> None:
    good: dict[str, Any] = {"other_claims_passed": (True, True), "eosa_check": "passed"}
    bad: dict[str, Any] = {"other_claims_passed": (False, True)}
    for question, result, change, reason in (
        ("improvement", "better", {}, None),
        ("non_regression", "not_worse", {}, None),
        ("improvement", "not_worse", {}, "result_not_accepted"),
        ("non_regression", "better", {}, "result_not_accepted"),
        ("improvement", "worse", {"eosa_check": None} | bad, "check_failed"),
        ("improvement", "worse", bad, "result_not_accepted"),
        ("improvement", "better", bad, "required_condition_not_met"),
        (
            "improvement",
            "better",
            {"other_claims_passed": (True, False)},
            "required_condition_not_met",
        ),
        # A mark that is missing did not pass.
        ("improvement", "better", {"other_claims_passed": ()}, "required_condition_not_met"),
        ("improvement", "better", {"other_claims_passed": (True,)}, "required_condition_not_met"),
        (
            "improvement",
            "better",
            {"other_claims_passed": (True, None)},
            "required_condition_not_met",
        ),
    ):
        found = conclusion(cast(Any, question), cast(Any, result), **cast(Any, good | change))
        wanted = "refused" if reason else "needs_human_review"
        assert (found.conclusion, found.reason) == (wanted, reason)
    table = table_after("Goppi and eosa use this table when goppi has a sealed result.")
    written = [row[3].strip("`") for row in table[:3]]
    assert written == list(get_args(module.ConclusionReason.__value__))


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
    removed = [name for name, value in change.items() if value is ABSENT and name in given]
    change = {name: value for name, value in change.items() if value is not ABSENT}
    given["grouped"] = any(group is not None for stage in stages for _, group in stage.cases)
    for name in removed:
        del given[name]
    return locked_values(given | change, stages)


def check_lock(locked: LockedValues, **required: Sequence[str]) -> tuple[LockNotice, ...]:
    """Lock a plan. A stage without `required` requires no claim."""
    if locked.screen_requires is ABSENT:
        return locked.check_lock()
    claims: dict[str, Sequence[str]] = {"held_in": locked.screen_requires, "held_out": ()}
    given = cast(RequiredClaims, claims | required)
    return replace(locked, screen_requires=ABSENT).check_lock(given)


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
    assert check_lock(lock(sizes=[1] * cases)) == notices
    # Only `held_out` can give `not_worse`.
    assert check_lock(lock(sizes=[1] * cases, held_in=[1] * 30)) == notices
    assert check_lock(lock(held_in=[1] * cases)) == ()
    # These have no answer `not_worse` of their own.
    assert check_lock(lock("improvement", sizes=[1] * cases)) == ()
    assert check_lock(lock("harm", sizes=[1] * cases)) == ()


SAME, DOWN = singles(("pass", "pass", 30)), singles(("pass", "fail", 30))
UP = singles(("fail", "pass", 12), ("pass", "pass", 18))
ONE_BLANK = [*SAME[1:], [("pass", "infrastructure")]]
SOME_DOWN = singles(("pass", "pass", 25), ("pass", "fail", 5))
SEVEN = singles(("pass", "pass", 23), ("pass", "fail", 6))
HIDDEN_BLANK = [*SEVEN, [("pass", "infrastructure")]]
HIDDEN_STOP = [*SEVEN, [("agent_timeout", "agent_timeout")]]
CLOSED, NOT_RUN = StageRecord(ABSENT, "closed"), StageRecord(ABSENT, "not_run")


def in_stages(
    first: Units | StageRecord,
    last: Units | StageRecord,
    question: str = "non_regression",
    order: bool | None = True,
    screen: bool = True,
    later: bool = True,
    **change: Any,
) -> Answer:
    """Ask a test with two stages. A stage that was not evaluated has 30 planned cases.

    `screen` tells if the other claims of `held_in` passed, and `later` the same for `held_out`.
    The function accepts one of the two marks of the screen, and it refuses the opposite one.
    """
    sizes = [
        [1] * (30 if isinstance(stage, StageRecord) else len(stage)) for stage in (first, last)
    ]
    change = {"screen_requires": ["target_improvement"] if question == "improvement" else []} | (
        change
    )
    locked = lock(question, held_in=sizes[0], sizes=sizes[1], **change)
    end = last if isinstance(last, StageRecord) else record(last, later, first=LAST)
    marks = (True,) if isinstance(first, StageRecord) else (True, False)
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
        (UP, MANY_STOPS, {"order": False}, "held_out", "stopped_baseline_without_mixed_order"),
        # The first condition that is not met gives the reason.
        (UP, SAME, {"screen": False, "minimum_pairs": 31}, "held_in", "minimum_pairs_not_met"),
        (UP, SAME, {"screen": False}, "held_in", "held_in_screen_not_passed"),
        (UP, SAME, {"minimum_pairs": 31}, "held_in", "minimum_pairs_not_met"),
        (SAME, SAME, {"screen": False, "minimum_pairs": 31}, "held_in", "improvement_not_met"),
        # The blanks of `held_out` do not count for the smallest number of pairs.
        (UP, [*ONE_UP, *ONE_BLANK[-1:], *UP], {"minimum_pairs": 30}, "held_in", "improvement_met"),
        (UP, ONE_BLANK, {"missing_outcomes": REFUSE}, "held_out", "missing_outcome_refused"),
        (STOPS_UP, ONE_UP, {"order": False}, "held_in", "stopped_baseline_without_mixed_order"),
        (UP, STOP_UP, {"order": False}, "held_out", "stopped_baseline_without_mixed_order"),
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
    assert counts_of(ask(lock("improvement"), UP)).other_claims_passed is None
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
            check_lock(lock(question, sizes=[1] * 2, held_in=held_in))
        assert refusal.value.code == "DECLINE_NOT_REACHABLE"


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"improvement_threshold": ABSENT}, "IMPROVEMENT_THRESHOLD_INVALID"),
        ({"improvement_threshold": "0.050001"}, "IMPROVEMENT_THRESHOLD_INVALID"),
        ({"error_per_direction": ABSENT}, "ERROR_INVALID"),
        ({"error_per_direction": "0.049999"}, "ERROR_INVALID"),
        ({"missing_outcomes": ABSENT}, "MISSING_OUTCOMES_INVALID"),
        ({"harm_margin": "0.1"}, "HARM_MARGIN_WITH_QUESTION"),
        ({"question": "speed"}, "QUESTION_REQUIRED"),
        ({"one_means_of_the_input": "good"}, "OUTCOME_MEANING_REQUIRED"),
        ({"one_means_of_the_input": "bad_event"}, "OUTCOME_MEANING_MISMATCH"),
        ({"violation_value": 1}, "OUTCOME_MEANING_MISMATCH"),
        # Two conditions or more apply. The first code of the table is reported.
        ({"one_means": ABSENT, "one_means_of_the_input": "pass"}, "OUTCOME_MEANING_REQUIRED"),
        ({"one_means": "bad_event", "violation_value": 0}, "OUTCOME_MEANING_MISMATCH"),
        ({"one_means": "bad_event", "harm_margin": "0.1"}, "COMPARISON_NEEDS_PASS_OUTCOMES"),
        ({"one_means": "bad_event", "question": "speed"}, "COMPARISON_NEEDS_PASS_OUTCOMES"),
        ({"one_means": "bad_event", "question": ABSENT}, "QUESTION_REQUIRED"),
        ({"question": "speed", "harm_margin": "0.1"}, "HARM_MARGIN_WITH_QUESTION"),
        ({"question": ABSENT, "control_arm": True, "margin": "0.30"}, "QUESTION_REQUIRED"),
        ({"control_arm": True, "one_means": "bad_event"}, "COMPARISON_NEEDS_PASS_OUTCOMES"),
        ({"control_arm": True, "harm_margin": "0.1"}, "HARM_MARGIN_WITH_QUESTION"),
        ({"control_arm": True, "margin": "0.30"}, "CONTROL_ARM_NOT_ALLOWED"),
        ({"error_per_direction": "0.01", "margin": "0.10"}, "DECIMAL_TEXT"),
        ({"error_per_direction": "0.01", "improvement_threshold": "0.5"}, "ERROR_INVALID"),
        ({"improvement_threshold": "0.5", "margin": ABSENT}, "IMPROVEMENT_THRESHOLD_INVALID"),
        ({"question": "improvement", "margin": "0.3"}, "MARGIN_NOT_ALLOWED"),
        ({"margin": ABSENT, "missing_outcomes": ABSENT}, "MARGIN_REQUIRED"),
        ({"margin": "0.3", "missing_outcomes": ABSENT}, "MARGIN_TOO_LARGE"),
        ({"missing_outcomes": ABSENT, "minimum_pairs": 1}, "MISSING_OUTCOMES_INVALID"),
        ({"minimum_pairs": 1, "screen_requires": TARGET}, "MINIMUM_PAIRS_INVALID"),
        ({"screen_requires": COMPLETE, "sizes": [1] * 2}, "SCREEN_CLAIM_NOT_ALLOWED"),
        ({"screen_requires": TARGET}, "SCREEN_CLAIM_NOT_ALLOWED"),
        (
            {"screen_requires": COMPLETE, "maximum_case_drop_rate": "0.10", "margin": ABSENT},
            "DECIMAL_TEXT",
        ),
    ],
)
def test_a_locked_value_that_the_rule_refuses_gives_its_code(change: Any, code: str) -> None:
    stages = {"held_in": [1] * 30} if "screen_requires" in change else {}
    with pytest.raises(ComparisonRefusal) as refusal:
        check_lock(lock(**stages | change))
    assert refusal.value.code == code


@pytest.mark.parametrize(
    ("question", "change", "code"),
    [
        ("improvement", {"error_per_direction": "0"}, "ERROR_INVALID"),
        ("improvement", {"error_per_direction": "0.050001"}, "ERROR_INVALID"),
        ("improvement", {"improvement_threshold": ABSENT}, "IMPROVEMENT_THRESHOLD_INVALID"),
        ("improvement", {"improvement_threshold": "1"}, "IMPROVEMENT_THRESHOLD_INVALID"),
        ("improvement", {"minimum_pairs": 0}, "MINIMUM_PAIRS_INVALID"),
        ("improvement", {"minimum_pairs": 0, "screen_requires": COMPLETE}, "MINIMUM_PAIRS_INVALID"),
        ("improvement", {"screen_requires": COMPLETE}, "CASE_DROP_RATE_INVALID"),
        (
            "improvement",
            {"screen_requires": COMPLETE, "maximum_case_drop_rate": "1"},
            "CASE_DROP_RATE_INVALID",
        ),
        ("improvement", {"minimum_pairs": ABSENT}, "MINIMUM_PAIRS_INVALID"),
        ("improvement", {"screen_requires": ["critical"]}, "REQUIRED_CLAIM_NOT_ALLOWED"),
        ("harm", {"one_means_of_the_input": ABSENT}, "OUTCOME_MEANING_REQUIRED"),
        ("harm", {"error_per_direction": "0.01"}, "ERROR_INVALID"),
        ("harm", {"harm_margin": "0.200001"}, "MARGIN_TOO_LARGE"),
        ("harm", {"missing_outcomes": ABSENT}, "MISSING_OUTCOMES_INVALID"),
    ],
)
def test_each_question_has_its_own_limits(question: str, change: Any, code: str) -> None:
    stages = {"held_in": [1] * 30} if "screen_requires" in change else {}
    with pytest.raises(ComparisonRefusal) as refusal:
        check_lock(lock(question, **stages | change))
    assert refusal.value.code == code


def test_the_values_at_the_limits_are_accepted() -> None:
    zero = lock(margin="0", improvement_threshold="0")
    assert ask(zero, DOWN).result == "worse"
    lock(margin="0.2", error_per_direction="0.05", improvement_threshold="0.05")
    lock("improvement", error_per_direction="0.000001", improvement_threshold="0.999999")
    lock("improvement", error_per_direction="0.05", improvement_threshold="0")
    assert ask(lock("harm", harm_margin="0"), DOWN).result == "worse"
    assert check_lock(lock("improvement", control_arm=True)) == ()
    lock(one_means_of_the_input="pass", violation_value=0)


@pytest.mark.parametrize(
    ("question", "change"),
    [
        ("non_regression", {"sizes": []}),
        ("non_regression", {"held_in": []}),
        ("non_regression", {"harm_margins": "0.1"}),
        ("non_regression", {"one_means": None}),
        ("non_regression", {"one_means_of_the_input": None}),
        ("non_regression", {"missing_outcomes": None}),
        ("non_regression", {"margin": None}),
        ("non_regression", {"harm_margin": None}),
        ("improvement", {"screen_requires": [["critical"]]}),
        ("improvement", {"screen_requires": "target_improvement"}),
        ("improvement", {"screen_requires": None}),
        ("improvement", {"screen_requires": [*TARGET, *TARGET]}),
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
        ("non_regression", {"held_in": [1] * 30, "screen_requires": ABSENT}),
        ("non_regression", {"maximum_case_drop_rate": "0.1"}),
        ("improvement", {"maximum_case_drop_rate": "0.1"}),
        ("harm", {"margin": "0.1"}),
        ("harm", {"margin": "0"}),
        ("harm", {"improvement_threshold": "0.1"}),
        ("harm", {"held_in": [1] * 30, "screen_requires": ABSENT}),
    ],
)
def test_a_value_that_is_absent_or_has_no_effect_or_another_type_is_refused(
    question: str, change: Any
) -> None:
    with pytest.raises(ComparisonRefusal) as refusal:
        locked = lock(question, **change)
        if "held_in" in change:
            ask_marked(locked, record(SAME, True, True))
        ask(locked, SAME)
    assert refusal.value.code == "RECORD_FORM_INVALID"


@pytest.mark.parametrize("name", ["violation_value", "minimum_pairs"])
def test_a_number_is_not_true_and_not_a_text(name: str) -> None:
    question = "improvement" if name == "minimum_pairs" else "non_regression"
    good, wrong, code = (
        ((1, 1.0, 30), (0, -1, 1.5), "MINIMUM_PAIRS_INVALID")
        if name == "minimum_pairs"
        else ((0, 0.0), (1, 2, 0.5), "OUTCOME_MEANING_MISMATCH")
    )
    for value in good:
        check_lock(lock(question, **cast(Any, {name: value})))
    for value in wrong:
        with pytest.raises(ComparisonRefusal) as refusal:
            check_lock(lock(question, **cast(Any, {name: value})))
        assert refusal.value.code == code
    for value in (None, True, False, "0", "1", [1]):
        with pytest.raises(ComparisonRefusal) as refusal:
            lock(question, **cast(Any, {name: value}))
        assert refusal.value.code == "RECORD_FORM_INVALID"


def test_a_plan_has_one_stage_or_the_two_stages() -> None:
    first, last = plan([1] * 30, "held_in"), plan([1] * 30, "held_out")
    double = PlannedStage((("a", None), ("a", None)))
    double_named = PlannedStage((("a", None), ("a", None)), "held_in")
    empty_named = PlannedStage((), "held_out")
    number = PlannedStage(((cast(str, 1), None),))
    group = PlannedStage((("a", cast(str, 1)),))
    two = lock(held_in=[1] * 30)
    # Reversed stage order is accepted for a two-stage plan and refused for a single-stage plan.
    assert check_lock(replace(two, stages=(last, first))) == ()
    with pytest.raises(ComparisonRefusal) as reversed_single:
        check_lock(replace(lock(grouped=True), stages=(last, first)))
    assert reversed_single.value.code == "RECORD_FORM_INVALID"
    for stages in (
        (),
        (first, first),
        (first,),
        (last,),
        (double,),
        (double_named,),
        (empty_named,),
        (number,),
        (group,),
    ):
        for usual in (lock(grouped=True), replace(two, grouped=True)):
            with pytest.raises(ComparisonRefusal) as refusal:
                check_lock(replace(usual, stages=stages))
            # A plan of eosa has no stages, so there it is a wrong call of the lock.
            # A goppi plan without `stages` defers Condition 4 on top-level cases to
            # `STAGES_REQUIRED`, while named stages and Conditions 1-3 stay `RECORD_FORM_INVALID`.
            goppi = usual.screen_requires is not ABSENT
            wrong_names = goppi and not {double_named, empty_named, number, group} & set(stages)
            assert refusal.value.code == (
                "STAGES_REQUIRED" if wrong_names else "RECORD_FORM_INVALID"
            )


@pytest.mark.parametrize("name", ["margin", "improvement_threshold", "error_per_direction",
                                  "harm_margin"])
@pytest.mark.parametrize(
    ("text", "form"),
    [
        ("0.050", "0.05"),
        (".05", "0.05"),
        ("5e-2", "0.05"),
        ("5%", "0.05"),
        (0.05, "0.05"),
        ("0.0", "0"),
        ("0.00000000", "0"),
        ("-0", "0"),
        (0, "0"),
        (0.000001, "0.000001"),
        ("1e-2", "0.01"),
        ("1.0", None),
        ("99%", None),
        ("-0.1", None),
        ("-0.05", None),
        ("0.0000001", None),
        ("0.1234567", None),
        ("0.0500000000000000000000000000001", None),
        ("1e999999999", None),
        ("", None),
        ("abc", None),
        ("NaN", None),
        ("Infinity", None),
    ],
)
def test_each_decimal_value_has_one_form_and_the_message_shows_it(
    name: str, text: object, form: str | None
) -> None:
    question = "harm" if name == "harm_margin" else "non_regression"
    with pytest.raises(ComparisonRefusal) as refusal:
        check_lock(lock(question, **cast(Any, {name: text})))
    assert refusal.value.code == ("DECIMAL_TEXT" if type(text) is str else "RECORD_FORM_INVALID")
    hint = refusal.value.public_message
    assert hint is not None
    if form is None or (name == "error_per_direction" and form != "0.05"):
        assert 'Write "' not in hint and "locked" in hint
        match = re.search(r'for example "([^"]+)"', hint)
        assert match
        form = match[1]
    else:
        assert f'Write "{form}".' in hint
    check_lock(lock(question, **cast(Any, {name: form})))


@pytest.mark.parametrize("question", ["improvement", "non_regression", "harm"])
@pytest.mark.parametrize("claims", [None, [], COMPLETE], ids=["one-stage", "no-claim", "complete"])
@pytest.mark.parametrize("name", [
    "error_per_direction", "improvement_threshold", "margin", "harm_margin",
    "maximum_case_drop_rate",
])
@pytest.mark.parametrize("value", ["5%", "0.050", 0.05])
def test_decimal_instructions_apply_to_the_lock(
    question: str, claims: list[str] | None, name: str, value: object
) -> None:
    rate = "maximum_case_drop_rate"
    fields: dict[str, Any] = {}
    if claims is not None:
        fields.update(held_in=[1] * 30, screen_requires=claims)
    if claims:
        fields[rate] = "0.05"
    fields[name] = value

    def check() -> None:
        check_lock(lock(question, **fields))

    with pytest.raises(ComparisonRefusal) as refusal:
        check()
    hint = refusal.value.public_message or ""
    if not isinstance(value, str):
        assert refusal.value.code == "RECORD_FORM_INVALID"
    if claims and question != "improvement":
        # These plans cannot require data completeness, regardless of the decimal.
        assert "remove" in hint and 'Write "' not in hint
        return
    permitted = {
        "improvement": {"error_per_direction", "improvement_threshold"},
        "non_regression": {"error_per_direction", "improvement_threshold", "margin"},
        "harm": {"error_per_direction", "harm_margin"},
    }[question]
    if claims:
        permitted.add(rate)
    if name in permitted:
        match = re.search(r'Write "([^"]+)"\.', hint)
        assert match and match[1] == "0.05"
        fields[name] = match[1]
    else:
        assert 'Write "' not in hint
        assert "remove" in hint and name in hint
        del fields[name]
    check()


@pytest.mark.parametrize("question", ["improvement", "non_regression"])
@pytest.mark.parametrize("stage", STAGES)
def test_remove_an_unknown_required_claim(question: str, stage: Stage) -> None:
    plan_values = lock(question, held_in=[1] * 30)
    with pytest.raises(ComparisonRefusal) as refusal:
        check_lock(plan_values, **{stage: ("private-claim",)})
    assert refusal.value.code == "REQUIRED_CLAIM_NOT_ALLOWED"
    message = refusal.value.public_message
    assert message and f"remove the unrecognized claim from the claims of `{stage}`" in message
    assert "private-claim" not in message
    assert check_lock(plan_values, **{stage: ()}) == ()


def test_a_decline_that_the_groups_cannot_reach() -> None:
    with pytest.raises(ComparisonRefusal) as refusal:
        check_lock(lock(sizes=[3] * 4))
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
    slots = (*slots_of(record(SAME)), *added)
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
        replace(row, repeat=1) if row.case == "0-0" else row for row in slots_of(record(SAME))
    )
    alone = answer_question(
        lock(), [StageRecord(slots, "evaluated")], mixed_order_kept=True, source="eosa"
    )
    assert counts_of(alone).candidate.blanks == {"no_record": 1}


def test_a_slot_of_one_arm_only_gives_one_blank() -> None:
    slots = tuple(row for row in slots_of(record(SAME)) if row.case != "0-0")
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


@pytest.mark.parametrize("question", ["improvement", "non_regression"])
@pytest.mark.parametrize("stage", ["held_in", "held_out"])
def test_a_plan_requires_only_claims_that_count_there(question: str, stage: Stage) -> None:
    plan_values = lock(question, held_in=[1] * 30)
    calculated = question == "improvement" and stage == "held_in"
    if calculated:
        plan_values = replace(plan_values, maximum_case_drop_rate="0.1")
        assert check_lock(plan_values, held_in=(*TARGET, *COMPLETE)) == ()
        plan_values = replace(plan_values, maximum_case_drop_rate=ABSENT)
        assert check_lock(plan_values, held_in=TARGET) == check_lock(plan_values) == ()
    for claim, code in (
        # The screen has its own code before this one, but only for its two claims.
        ("target_improvement", "SCREEN_CLAIM_NOT_ALLOWED"),
        ("data_completeness", "SCREEN_CLAIM_NOT_ALLOWED"),
        ("non_regression", "REQUIRED_CLAIM_NOT_ALLOWED"),
        ("confirmation_readiness", "REQUIRED_CLAIM_NOT_ALLOWED"),
        ("evaluation_reliability", "REQUIRED_CLAIM_NOT_ALLOWED"),
        ("catastrophe_absence", "REQUIRED_CLAIM_NOT_ALLOWED"),
        ("selection_validity", "REQUIRED_CLAIM_NOT_ALLOWED"),
        ("a claim of the author", "REQUIRED_CLAIM_NOT_ALLOWED"),
    ):
        if code == "SCREEN_CLAIM_NOT_ALLOWED" and stage == "held_out":
            code = "REQUIRED_CLAIM_NOT_ALLOWED"
        elif code == "SCREEN_CLAIM_NOT_ALLOWED" and calculated:
            continue
        with pytest.raises(ComparisonRefusal, match=f"`{claim}` .* `{stage}`") as refusal:
            check_lock(plan_values, **{stage: (claim,)})
        assert refusal.value.code == code


def test_a_plan_with_stages_does_not_forget_its_required_claims() -> None:
    for locked, required in (
        (lock(held_in=[1] * 30), {}),
        (lock(held_in=[1] * 30), {"held_in": ()}),
    ):
        with pytest.raises(ComparisonRefusal) as refusal:
            # The form comes before each value.
            replace(locked, one_means="good").check_lock(cast(RequiredClaims, required))
        assert refusal.value.code == "RECORD_FORM_INVALID"


def test_the_first_line_of_the_table_gives_the_code_at_the_lock() -> None:
    """Each plan has also the error of the next one."""
    few = [1] * 2
    alone = replace(lock(sizes=few), grouped=True)
    claim = replace(lock(sizes=few, held_in=few, screen_requires=TARGET), grouped=True)
    one_stage = replace(claim, stages=(plan(few, "held_in"),))
    rate = lock("improvement", held_in=few, screen_requires=COMPLETE)
    for locked, code in (
        (replace(one_stage, minimum_pairs=1), "MINIMUM_PAIRS_INVALID"),
        (one_stage, "STAGES_REQUIRED"),
        (claim, "SCREEN_CLAIM_NOT_ALLOWED"),
        (replace(rate, grouped=True), "CASE_DROP_RATE_INVALID"),
        (alone, "GROUP_REQUIRED"),
        (lock(sizes=few), "DECLINE_NOT_REACHABLE"),
        (
            lock("improvement", error_per_direction="0", improvement_threshold="1"),
            "ERROR_INVALID",
        ),
    ):
        with pytest.raises(ComparisonRefusal) as refusal:
            check_lock(locked)
        assert refusal.value.code == code
    for locked, code in (
        (claim, "SCREEN_CLAIM_NOT_ALLOWED"),
        (rate, "REQUIRED_CLAIM_NOT_ALLOWED"),
    ):
        with pytest.raises(ComparisonRefusal) as refusal:
            check_lock(locked, held_out=COMPLETE)
        assert refusal.value.code == code


def test_a_case_without_a_group_is_refused_at_the_lock_and_in_the_record() -> None:
    cases = plan([1] * 30).cases
    some = replace(lock(), grouped=True, stages=(PlannedStage((("0-0", "a group"), *cases[1:])),))
    two = replace(lock(held_in=[1] * 30), grouped=True)
    other = replace(two, stages=(plan([3] * 40, "held_in"), two.stages[1]))
    # No case at all has its group.
    for locked in (some, other, two, lock(grouped=True)):
        with pytest.raises(ComparisonRefusal) as refusal:
            check_lock(locked)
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
    filled = StageRecord((slot("other"),), status)
    for question in ("non_regression", "improvement"):
        for stages in ((DOWN, filled), (filled, DOWN)):
            with pytest.raises(ComparisonRefusal) as refusal:
                in_stages(*stages, question)
            assert refusal.value.code == "OUTCOMES_WITHOUT_EVALUATION"
        empty = in_stages(SAME, StageRecord(ABSENT, status), question)
        assert [counts.stage for counts in empty.evaluated] == ["held_in"]
        later = in_stages(StageRecord(ABSENT, status), SAME, question)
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
    return answer_question(
        locked, [first, record(last, True, first=LAST)], mixed_order_kept=True, source=source
    )


@pytest.mark.parametrize("mark", [None, "yes", 1, ABSENT])
def test_a_mark_that_is_not_true_or_false_is_refused(mark: Any) -> None:
    locked = lock(held_in=[1] * 30)
    wrong = [record(SAME, other, mark) for other in (True, False)]
    wrong += [record(SAME, mark, passed) for passed in (True, False)]
    for first in wrong:
        with pytest.raises(ComparisonRefusal) as refusal:
            ask_marked(locked, first)
        assert refusal.value.code == "RECORD_FORM_INVALID"


def test_each_evaluated_stage_has_the_marks_of_its_claims() -> None:
    locked = lock(held_in=[1] * 30)
    good, marks = record(SAME, True, True), {"other_claims_passed": True, "screen_passed": True}
    ask_marked(locked, good)
    for name, value in marks.items():
        for stages in (
            [replace(good, **{name: ABSENT}), record(SAME, True, first=LAST)],
            [good, record(SAME)] if name == "other_claims_passed" else [good, good],
            [replace(NOT_RUN, **cast(Any, {name: value})), record(SAME, True, first=LAST)],
        ):
            with pytest.raises(ComparisonRefusal) as refusal:
                answer_question(locked, stages, mixed_order_kept=True, source="goppi")
            assert refusal.value.code == "RECORD_FORM_INVALID"
        with pytest.raises(ComparisonRefusal) as refusal:
            one = replace(record(SAME), **cast(Any, {name: value}))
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
    small = replace(lock(held_in=[1] * 30, sizes=[1] * 2), grouped=True)
    third = replace(small.stages[1], name=cast(Stage, "same_batch"))
    slots = slots_of(record(SAME))
    same = replace(slots[1], run=slots[0].run)
    all_slots = (slots[0], same, same, slot("other"))
    first = StageRecord((*all_slots, slot(run=None)), "evaluated", True, screen_passed=False)
    closed, last = StageRecord((slot("other"),), "closed"), record(SAME[:2], True, first=LAST)

    def code_of(locked: LockedValues, *records: StageRecord, source: Any = "goppi") -> str:
        with pytest.raises(ComparisonRefusal) as refusal:
            answer_question(locked, records, mixed_order_kept=True, source=source)
        return refusal.value.code

    locked = replace(small, screen_requires=("target_improvement",))
    three = replace(locked, stages=(*locked.stages, third))
    no_meaning = replace(three, one_means="good")
    assert code_of(no_meaning, first, closed, closed) == "RECORD_FORM_INVALID"
    first = replace(first, slots=all_slots)
    assert code_of(no_meaning, first, closed, closed) == "OUTCOME_MEANING_REQUIRED"
    assert code_of(three, first, closed, closed) == "STAGES_REQUIRED"
    assert code_of(locked, first, closed) == "SCREEN_CLAIM_NOT_ALLOWED"
    other_claim = replace(lock("improvement", held_in=[1] * 30), screen_requires=("critical",))
    assert code_of(other_claim, record(SAME, True, True), CLOSED) == "SCREEN_CLAIM_NOT_ALLOWED"
    for source in ("external", "eosa"):
        assert code_of(locked, first, closed, source=source) == "RECORD_FORM_INVALID"
        outside = replace(locked, screen_requires=ABSENT)
        assert code_of(outside, first, closed, source=source) == "STAGES_NOT_ALLOWED"
    assert code_of(small, first, closed) == "OUTCOMES_WITHOUT_EVALUATION"
    assert code_of(small, first, last) == "GROUP_REQUIRED"
    locked = replace(small, grouped=False)
    for count, code in (
        (4, "CASE_NOT_PLANNED"),
        (3, "SLOT_RECORDED_TWICE"),
        (2, "ONE_RUN_FOR_TWO_ARMS"),
        (1, "DECLINE_NOT_REACHABLE"),
    ):
        assert code_of(locked, replace(first, slots=all_slots[:count]), last) == code
    wrong = record(SAME, True, False)
    assert (
        code_of(lock(held_in=[1] * 30), wrong, record(SAME, True, first=LAST))
        == "SCREEN_DOES_NOT_AGREE"
    )


def test_the_stages_of_goppi_are_exactly_the_two_stages() -> None:
    usual = lock(held_in=[1] * 30)
    third = replace(usual.stages[1], name=cast(Stage, "same_batch"))
    records = {"held_in": record(SAME, True, True), "held_out": record(SAME, True, first=LAST)}
    # Nobody looks at the content of another stage.
    empty = PlannedStage((), cast(Stage, "same_batch"))
    for stages in (
        (),
        usual.stages[:1],
        usual.stages[1:],
        (*usual.stages, third),
        (*usual.stages, empty),
        (third,),
    ):
        given = [records.get(cast(str, stage.name), NOT_RUN) for stage in stages]
        with pytest.raises(ComparisonRefusal) as refusal:
            answer_question(
                replace(usual, stages=stages), given, mixed_order_kept=True, source="goppi"
            )
        assert refusal.value.code == "STAGES_REQUIRED"


@pytest.mark.parametrize("question", ["non_regression", "improvement"])
@pytest.mark.parametrize("declared", [False, None])
def test_the_screen_does_not_pass_without_the_declared_independence(
    question: str, declared: bool | None
) -> None:
    """No answer is possible then, so `held_out` has no use."""
    for last in (NOT_RUN, SAME):
        answer = in_stages(UP, last, question, independence_declared=declared)
        assert (answer.result, answer.reason) == ("not_available", "independence_not_declared")
        assert answer.screen_passed is False


@pytest.mark.parametrize("question", ["non_regression", "improvement"])
def test_the_other_claims_of_the_last_stage_change_no_result(question: str) -> None:
    for first, last in ((UP, ONE_UP), (SAME, SAME), (UP, DOWN), (DOWN, NOT_RUN)):
        good, bad = (in_stages(first, last, question, later=later) for later in (True, False))
        shown = tuple(
            replace(stage, other_claims_passed=True) if stage.stage == "held_out" else stage
            for stage in bad.evaluated
        )
        assert good == replace(bad, evaluated=shown)
        marks = [stage.other_claims_passed for stage in bad.evaluated]
        assert marks == ([True] if last is NOT_RUN else [True, False])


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
        {"run": ""},
        {"repeat": 0.5},
    ],
)
def test_a_slot_with_a_value_of_another_form_is_refused(change: Any) -> None:
    with pytest.raises(ComparisonRefusal) as refusal:
        ask_slots(lock(), replace(slot(repeat=3), **change))
    assert refusal.value.code == "RECORD_FORM_INVALID"


def test_only_a_test_that_goppi_ran_names_each_run() -> None:
    """Without the two runs, nobody can see that they are one run."""
    unknown = tuple(replace(row, run=None) for row in slots_of(record(SAME)))
    for source in ("external", "eosa"):
        given = StageRecord(unknown, "evaluated")
        answer = answer_question(lock(), [given], mixed_order_kept=None, source=source)
        assert answer.result == "not_worse"
    with pytest.raises(ComparisonRefusal) as refusal:
        ask_marked(lock(held_in=[1] * 30), replace(record(SAME, True, True), slots=unknown))
    assert refusal.value.code == "RECORD_FORM_INVALID"


@pytest.mark.parametrize("outcome", [*OUTCOME_TABLE, "infrastructure", "a new reason"])
def test_a_slot_of_goppi_without_a_run_is_a_blank(outcome: str) -> None:
    """A slot that never started has no run. Each slot that ran has one."""
    first, *others = slots_of(record(SAME))
    for run in (None, "", "a run"):
        slots = (replace(first, outcome=outcome, run=run), *others)
        given = replace(record(SAME, True, True), slots=slots)
        ran = outcome not in ("unplanned_image", "abstained", "infrastructure", "a new reason")
        if run == "a run" or (run is None and not ran):
            ask_marked(lock(held_in=[1] * 30), given)
            continue
        with pytest.raises(ComparisonRefusal) as refusal:
            ask_marked(lock(held_in=[1] * 30), given)
        assert refusal.value.code == "RECORD_FORM_INVALID"


@pytest.mark.parametrize("status", ["paused", ABSENT])
def test_the_state_of_each_stage_is_known(status: Any) -> None:
    two = lock(held_in=[1] * 30)
    unknown, first = StageRecord(ABSENT, status), record(SAME, True, True)
    for records in ([first, unknown], [unknown, record(SAME, True, first=LAST)]):
        with pytest.raises(ComparisonRefusal) as refusal:
            answer_question(two, records, mixed_order_kept=True, source="goppi")
        assert refusal.value.code == "RECORD_FORM_INVALID"


def test_a_record_of_other_stages_or_an_unknown_source_is_refused() -> None:
    usual, running = record(SAME), StageRecord((), cast(Any, "running"))
    for records, source, order in (
        ([], "eosa", True),
        ([usual, usual], "eosa", True),
        ([replace(usual, slots=cast(Any, "pass"))], "eosa", True),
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
    for source in ("external", "goppi"):
        with pytest.raises(ComparisonRefusal) as refusal:
            ask(lock("harm"), SAME, source=source)
        assert refusal.value.code == "RECORD_FORM_INVALID"


def test_the_checks_run_again_for_each_new_object() -> None:
    with pytest.raises(ComparisonRefusal):
        replace(lock(), margin=None)


def test_a_policy_without_a_comparison_has_its_meaning_too() -> None:
    check_outcome_meaning("bad_event", 1, ("bad_event",))
    for meaning, value, code in (
        ("good", 1, "OUTCOME_MEANING_REQUIRED"),
        (ABSENT, 1, "OUTCOME_MEANING_REQUIRED"),
        ("bad_event", 0, "OUTCOME_MEANING_MISMATCH"),
        (None, 1, "RECORD_FORM_INVALID"),
        ("bad_event", True, "RECORD_FORM_INVALID"),
    ):
        with pytest.raises(ComparisonRefusal) as refusal:
            check_outcome_meaning(cast(Any, meaning), value, ())
        assert refusal.value.code == code


def test_a_case_is_only_in_one_of_the_two_stages() -> None:
    """A group can be in the two stages, because each stage is asked alone."""
    locked = lock(held_in=[1] * 30)
    first, last = locked.stages
    same = replace(locked, stages=(first, replace(last, cases=(*last.cases, first.cases[7]))))
    for end in (NOT_RUN, CLOSED, record([*SAME, *SAME[:1]], True, first=LAST)):
        with pytest.raises(ComparisonRefusal) as refusal:
            answer_question(
                same, [record(SAME, True, True), end], mixed_order_kept=True, source="goppi"
            )
        assert refusal.value.code == "CASE_IN_TWO_STAGES"
    with pytest.raises(ComparisonRefusal, match="`0-7`|`7-0`") as refusal:
        check_lock(same)
    assert refusal.value.code == "CASE_IN_TWO_STAGES"
    # A missing group comes before it.
    with pytest.raises(ComparisonRefusal) as refusal:
        check_lock(replace(same, grouped=True))
    assert refusal.value.code == "GROUP_REQUIRED"
    groups = lock(held_in=[3] * 40, sizes=[3] * 40)
    assert {group for _, group in groups.stages[0].cases} == {
        group for _, group in groups.stages[1].cases
    }
    assert check_lock(groups) == ()


def test_an_empty_object_of_stages_is_not_a_record_without_stages() -> None:
    """No stage at all is `stages` without a name in it. Only goppi has stages."""
    empty = replace(lock(), stages=())
    for source, required, code in (
        ("eosa", ABSENT, "STAGES_NOT_ALLOWED"),
        ("external", ABSENT, "STAGES_NOT_ALLOWED"),
        ("goppi", (), "STAGES_REQUIRED"),
    ):
        locked = replace(empty, screen_requires=required)
        with pytest.raises(ComparisonRefusal) as refusal:
            answer_question(locked, [], mixed_order_kept=True, source=cast(Source, source))
        assert refusal.value.code == code


def test_a_record_of_goppi_without_stages_has_the_types_of_its_cases_checked() -> None:
    """The conditions about absent values do not look at these cases. The types do."""

    def code_of(cases: Any, slots: Any) -> str:
        with pytest.raises(ComparisonRefusal) as refusal:
            locked = replace(lock(), screen_requires=(), stages=(PlannedStage(cases),))
            given = StageRecord(slots, "evaluated")
            answer_question(locked, [given], mixed_order_kept=True, source="goppi")
        return refusal.value.code

    cases, row = (("a", None),), SlotRecord("a", "baseline", "pass", "a run")
    for right_cases in (cases, (), (*cases, *cases), (("a", "a group"),), ((ABSENT, None),)):
        assert code_of(right_cases, (row,)) == "STAGES_REQUIRED"
    for right in (
        ABSENT,
        (),
        *((replace(row, run=run),) for run in (ABSENT, None, "")),
        (replace(row, case=ABSENT),),
        (replace(row, arm=ABSENT),),
        (replace(row, outcome=ABSENT),),
        (replace(row, repeat=ABSENT),),
        (SlotRecord(ABSENT, ABSENT, ABSENT, ABSENT, ABSENT),),
        (replace(row, repeat=-1),),
        (replace(row, repeat=cast(int, 0.5)),),
        (replace(row, arm=cast(Any, "control")),),
    ):
        assert code_of(cases, right) == "STAGES_REQUIRED"
    for wrong_cases in (((1, None),), (("a", 1),), ((None, None),)):
        assert code_of(wrong_cases, (row,)) == "RECORD_FORM_INVALID"
    changes: list[Any] = [
        {"run": 1},
        {"outcome": None},
        {"outcome": 1},
        {"case": None},
        {"case": 1},
        {"arm": None},
        {"arm": 1},
        {"repeat": None},
        {"repeat": True},
        {"repeat": "0"},
        {"repeat": LARGEST + 1},
        {"repeat": -(LARGEST + 1)},
        {"repeat": 2**60},
    ]
    for wrong in (None, "", *((replace(row, **change),) for change in changes)):
        assert code_of(cases, wrong) == "RECORD_FORM_INVALID"
    # Non-goppi single-stage records and staged goppi records still refuse omitted case/slot fields.
    for source in ("eosa", "external"):
        with pytest.raises(ComparisonRefusal) as bad_case:
            answer_question(
                replace(lock(), stages=(PlannedStage(((ABSENT, None),)),)),
                [StageRecord((row,), "evaluated")],
                mixed_order_kept=True,
                source=source,
            )
        assert bad_case.value.code == "RECORD_FORM_INVALID"
        for omitted in (
            replace(row, case=ABSENT),
            replace(row, arm=ABSENT),
            replace(row, outcome=ABSENT),
            replace(row, repeat=ABSENT),
            replace(row, run=ABSENT),
        ):
            with pytest.raises(ComparisonRefusal) as bad_slot:
                answer_question(
                    replace(lock(), stages=(PlannedStage(cases),)),
                    [StageRecord((omitted,), "evaluated")],
                    mixed_order_kept=True,
                    source=source,
                )
            assert bad_slot.value.code == "RECORD_FORM_INVALID"


def test_a_plan_of_goppi_without_stages_has_the_types_of_its_cases_checked() -> None:
    """At the lock, a goppi plan without `stages` defers Condition 4 on top-level cases."""
    plan_values = replace(lock("improvement", held_in=[1] * 30), screen_requires=ABSENT)

    def code_of(cases: Any, *, name: Stage | None = None, goppi: bool = True) -> str:
        with pytest.raises(ComparisonRefusal) as refusal:
            base = plan_values if goppi else lock("improvement")
            locked = replace(base, grouped=False, stages=(PlannedStage(cases, name),))
            locked.check_lock(
                cast(RequiredClaims, {name: ()} if name is not None else {}) if goppi else None
            )
        return refusal.value.code

    # Goppi plan without `stages`: Condition 4 issues on top-level cases yield STAGES_REQUIRED.
    for right_cases in (
        (("a", None),),
        (),
        (("a", None), ("a", None)),
        (("a", "g1"),),
        ((ABSENT, None),),
    ):
        assert code_of(right_cases) == "STAGES_REQUIRED"
    # Conditions 1-3 remain RECORD_FORM_INVALID even without `stages`.
    for wrong_cases in (((None, None),), ((123, None),), (("a", 1),)):
        assert code_of(wrong_cases) == "RECORD_FORM_INVALID"
    # Named stages (even with a missing sibling stage) and single-stage non-goppi plans still
    # enforce Condition 4 on cases and groups.
    for bad_cases in ((), (("a", None), ("a", None)), (("a", "g1"),), ((ABSENT, None),)):
        assert code_of(bad_cases, name="held_out", goppi=True) == "RECORD_FORM_INVALID"
        assert code_of(bad_cases, name=None, goppi=False) == "RECORD_FORM_INVALID"


LARGEST = 9007199254740991


@pytest.mark.parametrize("sign", [1, -1])
@pytest.mark.parametrize(
    "number",
    [LARGEST + 1, 10**400, 1e16, float("inf"), float("nan")],
    ids=lambda number: f"{Decimal(number):.3e}",
)
def test_a_number_that_is_not_exact_everywhere_breaks_the_form(number: float, sign: int) -> None:
    given = record(SAME)
    for change in ({"minimum_pairs": number * sign}, {"violation_value": number * sign}):
        with pytest.raises(ComparisonRefusal) as refusal:
            lock("improvement", one_means="good", **cast(Any, change))
        assert refusal.value.code == "RECORD_FORM_INVALID"
    first, *others = slots_of(given)
    slots = (replace(first, repeat=cast(int, number * sign)), *others)
    with pytest.raises(ComparisonRefusal) as refusal:
        answer_question(
            replace(lock(), one_means="good"),
            [replace(given, slots=slots)],
            mixed_order_kept=True,
            source="eosa",
        )
    assert refusal.value.code == "RECORD_FORM_INVALID"


def test_the_largest_number_has_the_right_form() -> None:
    assert lock("improvement", minimum_pairs=LARGEST).check_lock() == ()
    for value in (LARGEST, -LARGEST):
        with pytest.raises(ComparisonRefusal) as refusal:
            lock(violation_value=value).check_lock()
        assert refusal.value.code == "OUTCOME_MEANING_MISMATCH"
    first = slots_of(record(SAME))[0]
    extra = replace(first, repeat=LARGEST, run="another run")
    assert ask_slots(lock(), extra).result == "not_worse"


def test_the_lock_makes_the_claims_of_the_screen() -> None:
    plan_values = replace(lock("improvement", held_in=[1] * 30), screen_requires=ABSENT)
    both: RequiredClaims = {"held_in": (*TARGET, *COMPLETE), "held_out": ()}
    none: RequiredClaims = {"held_in": (), "held_out": ()}
    with_rate = replace(plan_values, maximum_case_drop_rate="0.1")
    assert plan_values.check_lock(none) == with_rate.check_lock(both) == ()

    def code_of(locked: LockedValues, required: Any) -> str:
        with pytest.raises(ComparisonRefusal) as refusal:
            locked.check_lock(required)
        return refusal.value.code

    assert code_of(plan_values, both) == "CASE_DROP_RATE_INVALID"
    assert code_of(replace(with_rate, one_means="good"), none) == "RECORD_FORM_INVALID"
    # The message names what the author can write in this place.
    for claims, permitted in (
        ({"held_in": ("x",), "held_out": ()}, "`target_improvement` and `data_completeness` for"),
        ({"held_in": (), "held_out": ("x",)}, "no claim for"),
    ):
        with pytest.raises(ComparisonRefusal, match=f"This question permits {permitted} this"):
            plan_values.check_lock(cast(RequiredClaims, claims))
    assert code_of(replace(plan_values, screen_requires=()), none) == "RECORD_FORM_INVALID"
    for wrong in ({"held_in": (1,), "held_out": ()}, {**none, "other": ()}, {"held_in": ()}, None):
        assert code_of(plan_values, wrong) == "RECORD_FORM_INVALID"
    first, last = plan_values.stages
    # Without `held_in`, Condition 4 skips `maximum_case_drop_rate`, while Conditions 1-3 and
    # earlier refusal lines (`DECIMAL_TEXT`) still apply.
    for stages, required in (
        ((last,), {"held_out": ()}),
        ((), {}),
    ):
        assert code_of(replace(with_rate, stages=stages), required) == "STAGES_REQUIRED"
        non_shortest = replace(with_rate, stages=stages, maximum_case_drop_rate="0.10")
        assert code_of(non_shortest, required) == "DECIMAL_TEXT"
        for bad_rate in (0.1, None, LARGEST + 1):
            with pytest.raises(ComparisonRefusal) as bad_refusal:
                replace(plan_values, stages=stages, maximum_case_drop_rate=cast(Any, bad_rate))
            assert bad_refusal.value.code == "RECORD_FORM_INVALID"
    # Stage order passed directly to the pure API never changes lock or answer behavior.
    reversed_plan = replace(plan_values, stages=(last, first))
    assert reversed_plan.check_lock({"held_out": (), "held_in": ()}) == ()
    assert (
        replace(with_rate, stages=(last, first)).check_lock(
            {"held_out": (), "held_in": (*TARGET, *COMPLETE)}
        )
        == ()
    )
    third = PlannedStage((), cast(Stage, "third"))
    for stages in ((), (first,), (last,), (first, last, third), lock().stages):
        assert code_of(replace(plan_values, stages=stages), none) == "STAGES_REQUIRED"


def test_direct_reversed_stage_order_matches_canonical_order() -> None:
    """Passing `(held_out, held_in)` directly to `answer_question` gives the same answer."""
    for question, first_units, last_units, order in (
        ("improvement", UP, SAME, True),
        ("improvement", UP, [*SAME[:29], [("agent_timeout", "pass")]], None),
        ("non_regression", SAME[:3], SAME, True),
        ("non_regression", SAME, [*SAME[:22], *singles(("pass", "infrastructure", 8))], True),
    ):
        locked = lock(question, held_in=[1] * len(first_units), sizes=[1] * len(last_units))
        first_rec = record(first_units, True, True)
        last_rec = record(last_units, True, first=LAST)
        canonical = answer_question(
            locked, [first_rec, last_rec], mixed_order_kept=order, source="goppi"
        )
        reversed_locked = replace(locked, stages=(locked.stages[1], locked.stages[0]))
        reversed_answer = answer_question(
            reversed_locked, [last_rec, first_rec], mixed_order_kept=order, source="goppi"
        )
        assert replace(reversed_answer, locked=canonical.locked) == canonical


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({}, "STAGES_REQUIRED"),
        ({"planned_cases": 0}, "STAGES_REQUIRED"),
        ({"outcomes": []}, "STAGES_REQUIRED"),
        ({"outcomes": [{"baseline": "pass"}]}, "STAGES_REQUIRED"),
        ({"groups": []}, "STAGES_REQUIRED"),
        ({"planned_cases": None}, "RECORD_FORM_INVALID"),
        ({"planned_cases": "30"}, "RECORD_FORM_INVALID"),
        ({"outcomes": None}, "RECORD_FORM_INVALID"),
        ({"outcomes": [{"baseline": 1}]}, "RECORD_FORM_INVALID"),
        ({"outcomes": [{"new_field": 1}]}, "RECORD_FORM_INVALID"),
        ({"groups": [{"count": "2"}]}, "RECORD_FORM_INVALID"),
        ({"groups": [{"new_field": 2}]}, "RECORD_FORM_INVALID"),
    ],
)
def test_the_short_form_of_a_record_without_stages_has_right_types(change: Any, code: str) -> None:
    known = next(sample["input"] for sample in SAMPLES if "planned_cases" in sample["input"])
    given = known | {"source": "goppi", "screen_requires": []} | change
    with pytest.raises(ComparisonRefusal) as refusal:
        answer_sample(given)
    assert refusal.value.code == code
