"""Read version 2 of the paired input, and name the outcome of each slot.

Version 2 says what the recorded value 1 is, who ran the test, if the registered order was kept,
and the run of each slot. The rule is `docs/contract/COMPARISON_QUESTION_V1.md`, sections "Form
of a record" and "Refused before the calculation". A name of an outcome never says its class: only
`outcome_classes` does. Version 1 stays in `common_paired`, and nothing gives it these facts.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Final, Literal, cast

from eosa.instrument.evidence.common_paired import (
    ENDPOINT_REASONS,
    MAX_CASES,
    MAX_SAFE_INTEGER,
    MISSING_REASONS,
    STAGE_SPLIT,
    ArmValue,
    Case,
    CommonInput,
    InputFacts,
)
from eosa.instrument.evidence.comparison_lock import (
    ABSENT,
    check_outcome_meaning,
    is_flag,
    refuse,
    require_form,
)
from eosa.instrument.evidence.statistics_numbers import checked_integer

INPUT_SCHEMA_V2: Final = "goppi_eosa.paired_binary_common_input.v2"
ONE_MEANS: Final = ("pass", "bad_event")
# A sealed record of goppi does not come through this file.
SOURCES: Final = ("external", "eosa")
# The reasons of version 1 and one more for each state.
ENDPOINT_REASONS_V2: Final = ENDPOINT_REASONS | {"agent_build"}
MISSING_REASONS_V2: Final = MISSING_REASONS | {"unplanned_image"}
REASONS_V2: Final = {"endpoint_failure": ENDPOINT_REASONS_V2, "missing": MISSING_REASONS_V2}
# The name of each recorded value. A bad event is not a wrong answer, so it has its own names.
VALUE_NAMES: Final[Mapping[str, tuple[str, str]]] = {
    "pass": ("fail", "pass"),
    "bad_event": ("no_bad_event", "bad_event"),
}
_ARMS: Final = ("baseline", "candidate")
_FACTS: Final = ("one_means", "mixed_order_kept", "source")
_FIELDS: Final = frozenset(
    {
        "schema", "stage", "split", "primary_repeat_index", "additional_repeat_slots_excluded",
        "cases", *_FACTS,
    }
)


def _fields(value: object, names: frozenset[str] | set[str]) -> Mapping[str, object]:
    """Return an object that has exactly these fields. `one_means` has its own refusal."""
    require_form(type(value) is dict, "a value is not an object")
    found = cast(dict[str, object], value)
    require_form(found.keys() <= names, "a field has a name that this version does not have")
    require_form(names - found.keys() <= {"one_means"}, "a field is absent")
    return found


def _whole(value: object, maximum: int) -> int:
    """Read a whole number from 0. `1.0` and `1` are the same number."""
    try:
        return checked_integer(value, 0, maximum)
    except ValueError:
        refuse("RECORD_FORM_INVALID", "a number is not permitted")


def _choice(value: object, choices: Sequence[str] | frozenset[str]) -> str:
    require_form(type(value) is str and value in choices, "a text is not one of its values")
    return cast(str, value)


def _slot(raw: object) -> tuple[ArmValue, str | None]:
    """Return the outcome of one slot and its run."""
    require_form(type(raw) is dict, "a slot is not an object")
    status = _choice(cast(dict[str, object], raw).get("status"), ("observed", *REASONS_V2))
    content = "value" if status == "observed" else "reason"
    slot = _fields(raw, {"status", content, "run"})
    run = slot["run"]
    require_form(run is None or (type(run) is str and run != ""), "a slot has no name of its run")
    if status == "observed":
        value = ArmValue(status, _whole(slot["value"], 1), None)
    else:
        value = ArmValue(status, None, _choice(slot["reason"], REASONS_V2[status]))
    return value, cast(str | None, run)


def _case_name(value: object) -> str:
    require_form(type(value) is str and value != "", "a case has no name")
    name = cast(str, value)
    try:
        name.encode("utf-8")
    except UnicodeError:
        refuse("RECORD_FORM_INVALID", "a case has no name")
    return name


def _cases(value: object) -> tuple[list[Case], bool]:
    """Return the cases, and tell if the two slots of a case name the same run."""
    require_form(type(value) is list, "`cases` is not a list")
    rows = cast(list[object], value)
    require_form(1 <= len(rows) <= MAX_CASES, "the number of the cases is not permitted")
    cases: list[Case] = []
    one_run = False
    for raw in rows:
        row = _fields(raw, {"case_id", *_ARMS})
        (baseline, old), (candidate, new) = (_slot(row[arm]) for arm in _ARMS)
        one_run = one_run or (old is not None and old == new)
        cases.append(Case(_case_name(row["case_id"]), baseline, candidate))
    require_form(len({case.case_id for case in cases}) == len(cases), "two cases have one name")
    return cases, one_run


def parse_input_v2(document: object) -> CommonInput:
    """Check the full form first, then the meaning of 1, and then the runs."""
    data = _fields(document, _FIELDS)
    _choice(data["schema"], (INPUT_SCHEMA_V2,))
    stage = _choice(data["stage"], tuple(STAGE_SPLIT))
    split = _choice(data["split"], (STAGE_SPLIT[stage],))
    _whole(data["primary_repeat_index"], 0)
    excluded = _whole(data["additional_repeat_slots_excluded"], MAX_SAFE_INTEGER)
    order, source = data["mixed_order_kept"], _choice(data["source"], SOURCES)
    require_form(is_flag(order, null=True), "`mixed_order_kept` is not true, false or null")
    cases, one_run = _cases(data["cases"])
    meaning = data.get("one_means", ABSENT)
    check_outcome_meaning(cast(str, meaning), ABSENT, ())
    if one_run:
        refuse("ONE_RUN_FOR_TWO_ARMS", "the two slots of a case name the same run")
    cases.sort(key=lambda case: case.case_id.encode("utf-8"))
    facts = InputFacts(
        cast(Literal["pass", "bad_event"], meaning),
        cast(bool | None, order),
        cast(Literal["external", "eosa"], source),
    )
    return CommonInput(stage, split, excluded, tuple(cases), facts)


def outcome_name(slot: ArmValue, one_means: str) -> str:
    """Name the outcome of a slot: the name of its value, or its reason without a change."""
    if slot.value is not None:
        return VALUE_NAMES[one_means][slot.value]
    return cast(str, slot.reason)


def named_slot(outcome: str, one_means: str) -> ArmValue:
    """Give the slot of an outcome name. This is the opposite of `outcome_name`."""
    names = VALUE_NAMES[one_means]
    if outcome in names:
        return ArmValue("observed", names.index(outcome), None)
    for status, reasons in REASONS_V2.items():
        if outcome in reasons:
            return ArmValue(status, None, outcome)
    raise ValueError("the outcome has no name of this version")
