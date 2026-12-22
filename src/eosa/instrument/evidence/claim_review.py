"""Flag weak points in one operator-declared claim that compares two agent settings.

Every input value is a declaration. The rules find what a reader cannot conclude from
the declared facts. No flag does not mean that the claim is true.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from typing import Any, Final, NamedTuple, cast

INPUT_SCHEMA: Final = "comparison_claim.v1"
RESULT_SCHEMA: Final = "comparison_claim_review.v1"
NOT_REPORTED: Final = "not_reported"

_RUNS: Final = "claim.single_run.v1"
_DIFFERENCE: Final = "claim.extra_difference.v1"
_SELECTION: Final = "claim.task_selection_bias.v1"
_COST: Final = "claim.missing_cost.v1"
RULES: Final = (_RUNS, _DIFFERENCE, _SELECTION, _COST)

# The first four names are the vocabulary of the controlled-comparison check.
CORE_ATTRIBUTES: Final = ("suite", "prompt_version", "model", "gen_params", "stop_method")
_COUNT_FIELDS: Final = ("independent_runs", "tasks_per_run", "gradings_per_output")
# Other words for an unknown value, as letters and digits only. Two settings with such a
# text would look equal. No list can be complete.
_UNKNOWN_WORDS: Final = frozenset(
    (
        "abstained indeterminate missing na nan nil notavailable notknown notmeasured "
        "notprovided notrecorded notreported notspecified null tbc tbd unavailable undefined "
        "undisclosed unknown unreported unspecified "
        "미상 모름 알수없음 不明 未知 unbekannt inconnu desconocido"
    ).split()
)
LIMITATIONS: Final = (
    "INPUT_DECLARED_BY_OPERATOR_NOT_VERIFIED",
    "NO_FLAG_DOES_NOT_MEAN_CLAIM_IS_TRUE",
    "ONLY_LISTED_VALUES_COMPARED",
    "NO_SCORE_OR_APPROVAL",
)

type Record = Mapping[str, Any]


class ClaimInputError(ValueError):
    """The record meets its schema but contradicts itself or hides an unknown value."""

    def __init__(self, reason: str, location: str) -> None:
        super().__init__(reason)
        self.reason = reason
        self.location = location


@dataclass(frozen=True, slots=True)
class Code:
    rule: str
    statement: str
    next_action: str


CODES: Final[dict[str, Code]] = {
    "SINGLE_RUN": Code(
        _RUNS,
        "The setting ran once. The difference can be chance.",
        "REPEAT_INDEPENDENT_RUNS",
    ),
    "RUN_COUNT_NOT_REPORTED": Code(
        _RUNS,
        "The run count is not reported. "
        "The reader cannot conclude that the setting ran more than once.",
        "REPORT_MISSING_VALUE",
    ),
    "REPEATED_GRADING_IS_NOT_A_RUN": Code(
        _RUNS,
        "Each output was graded more than once. "
        "The reader cannot count repeated grading as a second run.",
        "REPEAT_INDEPENDENT_RUNS",
    ),
    "GRADING_COUNT_NOT_REPORTED": Code(
        _RUNS,
        "The grading count is not reported. "
        "The reader cannot conclude that the run count excludes repeated grading.",
        "REPORT_MISSING_VALUE",
    ),
    "SINGLE_TASK": Code(
        _RUNS,
        "The setting ran on one task. The reader cannot conclude anything about other tasks.",
        "ADD_TASKS",
    ),
    "TASK_COUNT_NOT_REPORTED": Code(
        _RUNS,
        "The task count is not reported. "
        "The reader cannot conclude that the result covers more than one task.",
        "REPORT_MISSING_VALUE",
    ),
    "EXTRA_DIFFERENCE": Code(
        _DIFFERENCE,
        "The settings differ here. "
        "The reader cannot conclude that the claimed attribute alone caused a different result.",
        "MATCH_SETTINGS",
    ),
    "ATTRIBUTE_NOT_REPORTED": Code(
        _DIFFERENCE,
        "This attribute is not reported. "
        "The reader cannot conclude if the settings agree or differ here.",
        "REPORT_MISSING_VALUE",
    ),
    "ATTRIBUTE_LISTED_ONCE": Code(
        _DIFFERENCE,
        "Only this setting lists the attribute, so it is not reported for the other setting. "
        "The reader cannot conclude if the settings agree or differ here.",
        "REPORT_MISSING_VALUE",
    ),
    "CLAIMED_ATTRIBUTE_SAME": Code(
        _DIFFERENCE,
        "The claimed attribute has the same value in both settings, or differs only in form. "
        "The reader cannot conclude that it caused a different result.",
        "CORRECT_CLAIM_ATTRIBUTE",
    ),
    "SELECTED_ON_COMPARED_SETTING": Code(
        _SELECTION,
        "The tasks were selected on results of a compared setting. "
        "A new result can move toward the mean without a real change.",
        "SELECT_TASKS_WITHOUT_RESULTS",
    ),
    "SELECTED_ON_OTHER_SYSTEM": Code(
        _SELECTION,
        "The tasks were selected on results of another system. "
        "The reader cannot conclude that the difference holds for other tasks.",
        "SELECT_TASKS_WITHOUT_RESULTS",
    ),
    "SELECTION_SOURCE_NOT_REPORTED": Code(
        _SELECTION,
        "It is not reported which earlier results, if any, the task selection used. "
        "The reader cannot conclude that the selection is neutral between the settings.",
        "REPORT_MISSING_VALUE",
    ),
    "SELECTION_NOT_REPORTED": Code(
        _SELECTION,
        "The task selection is not reported. "
        "The reader cannot conclude that the tasks were selected without earlier results.",
        "REPORT_MISSING_VALUE",
    ),
    "COST_NOT_REPORTED": Code(
        _COST,
        "The claim gives no cost. The reader cannot conclude that the result is worth its cost.",
        "REPORT_COST_AND_TIME",
    ),
    "COST_FOR_ONE_SETTING_ONLY": Code(
        _COST,
        "The claim gives the cost of one setting only. The reader cannot compare the costs.",
        "REPORT_COST_AND_TIME",
    ),
    "COST_UNITS_DIFFER": Code(
        _COST,
        "The costs have different units. "
        "The reader cannot compare the costs without a conversion.",
        "USE_ONE_COST_UNIT",
    ),
    "TIME_NOT_REPORTED": Code(
        _COST,
        "The claim gives no time. The reader cannot conclude how long each setting takes.",
        "REPORT_COST_AND_TIME",
    ),
    "TIME_FOR_ONE_SETTING_ONLY": Code(
        _COST,
        "The claim gives the time of one setting only. The reader cannot compare the times.",
        "REPORT_COST_AND_TIME",
    ),
}


class Evidence(NamedTuple):
    """One input location and the value that the operator wrote there."""

    pointer: str
    recorded: object


type Finding = tuple[str, tuple[Evidence, ...]]


def _same(left: object, right: object) -> bool:
    """Compare values with their type, because Python treats True and 1 as equal."""
    return (type(left) is bool) == (type(right) is bool) and left == right


def _same_form(left: object, right: object) -> bool:
    """Ignore type, case, width, outer and repeated spaces, and format characters."""

    def form(value: object) -> str:
        text = str(int(value) if type(value) is float and value.is_integer() else value)
        folded = unicodedata.normalize("NFKC", text).casefold()
        return " ".join("".join(c for c in folded if unicodedata.category(c) != "Cf").split())

    return left == right or form(left) == form(right)


def _means_unknown(text: str) -> bool:
    """A text without a letter or digit, or a listed word, does not state a value."""
    folded = unicodedata.normalize("NFKC", text).casefold()
    word = "".join(character for character in folded if character.isalnum())
    return not word or word in _UNKNOWN_WORDS


def _unknown_locations(settings: list[Record]) -> Iterator[str]:
    """Find the places where another text stands for a value that is not known."""
    for index, setting in enumerate(settings):
        for name, value in sorted(setting["attributes"].items()):
            if type(value) is str and value != NOT_REPORTED and _means_unknown(value):
                # The operator chose the other names, so an error does not repeat them.
                suffix = f"/{name}" if name in CORE_ATTRIBUTES else ""
                yield f"/settings/{index}/attributes{suffix}"
        cost = setting["cost_per_run"]
        # "none" can be a stop method, but a cost without a unit is not a cost.
        if cost != NOT_REPORTED and (cost["unit"] == "none" or _means_unknown(cost["unit"])):
            yield f"/settings/{index}/cost_per_run/unit"


def _check(claim: Record, settings: list[Record], selection: Record) -> None:
    """Refuse contradictions and hidden unknown values that the JSON Schema does not state."""
    if all(claim["attribute"] not in setting["attributes"] for setting in settings):
        raise ClaimInputError("CLAIM_ATTRIBUTE_NOT_LISTED", "/claim/attribute")
    for index, setting in enumerate(settings):
        for field in _COUNT_FIELDS:
            # JSON Schema accepts 1.0 as an integer.
            if setting[field] != NOT_REPORTED and type(setting[field]) is not int:
                raise ClaimInputError("INTEGER_REQUIRED", f"/settings/{index}/{field}")
    for location in _unknown_locations(settings):
        raise ClaimInputError("USE_NOT_REPORTED", location)
    method, source = selection["method"], selection["results_from"]
    consistent = {
        NOT_REPORTED: source == NOT_REPORTED,
        "random": source in ("no_results", NOT_REPORTED),
        "fixed_before_any_run": source in ("no_results", NOT_REPORTED),
    }.get(method, source != "no_results")
    if not consistent:
        raise ClaimInputError("TASK_SELECTION_INCONSISTENT", "/task_selection")


def _run_findings(settings: list[Record]) -> Iterator[Finding]:
    for index, setting in enumerate(settings):
        runs, tasks, gradings = (
            Evidence(f"/settings/{index}/{field}", setting[field]) for field in _COUNT_FIELDS
        )
        if runs.recorded == NOT_REPORTED:
            yield "RUN_COUNT_NOT_REPORTED", (runs,)
        elif runs.recorded == 1:
            yield "SINGLE_RUN", (runs,)
        if gradings.recorded == NOT_REPORTED:
            yield "GRADING_COUNT_NOT_REPORTED", (gradings,)
        elif gradings.recorded != 1 and runs.recorded in (1, NOT_REPORTED):
            yield "REPEATED_GRADING_IS_NOT_A_RUN", (gradings,)
        if tasks.recorded == NOT_REPORTED:
            yield "TASK_COUNT_NOT_REPORTED", (tasks,)
        elif tasks.recorded == 1:
            yield "SINGLE_TASK", (tasks,)


def _difference_findings(claimed: str, settings: list[Record]) -> Iterator[Finding]:
    names = sorted({name for setting in settings for name in setting["attributes"]})
    for name in names:
        listed = tuple(
            Evidence(f"/settings/{index}/attributes/{name}", setting["attributes"][name])
            for index, setting in enumerate(settings)
            if name in setting["attributes"]
        )
        unknown = [item for item in listed if item.recorded == NOT_REPORTED]
        if len(listed) == 1:
            yield "ATTRIBUTE_LISTED_ONCE", listed
        elif unknown:
            yield from (("ATTRIBUTE_NOT_REPORTED", (item,)) for item in unknown)
        elif name == claimed:
            if _same_form(listed[0].recorded, listed[1].recorded):
                yield "CLAIMED_ATTRIBUTE_SAME", listed
        elif not _same(listed[0].recorded, listed[1].recorded):
            yield "EXTRA_DIFFERENCE", listed
    # A different run count alone does not change how one run was made.
    for field in ("tasks_per_run", "gradings_per_output"):
        pair = _pair(settings, field)
        values = [item.recorded for item in pair]
        if NOT_REPORTED not in values and values[0] != values[1]:
            yield "EXTRA_DIFFERENCE", pair


def _selection_findings(selection: Record) -> Iterator[Finding]:
    evidence = tuple(
        Evidence(f"/task_selection/{field}", selection[field])
        for field in ("method", "results_from")
    )
    if selection["method"] == NOT_REPORTED:
        yield "SELECTION_NOT_REPORTED", evidence
    elif selection["results_from"] != "no_results":
        yield {
            "compared_setting": "SELECTED_ON_COMPARED_SETTING",
            "other_system": "SELECTED_ON_OTHER_SYSTEM",
            NOT_REPORTED: "SELECTION_SOURCE_NOT_REPORTED",
        }[selection["results_from"]], evidence


def _pair(settings: list[Record], field: str) -> tuple[Evidence, ...]:
    return tuple(
        Evidence(f"/settings/{index}/{field}", setting[field])
        for index, setting in enumerate(settings)
    )


def _cost_findings(settings: list[Record]) -> Iterator[Finding]:
    for field, prefix in (("cost_per_run", "COST"), ("seconds_per_run", "TIME")):
        pair = _pair(settings, field)
        missing = sum(item.recorded == NOT_REPORTED for item in pair)
        if missing == len(pair):
            yield f"{prefix}_NOT_REPORTED", pair
        elif missing:
            yield f"{prefix}_FOR_ONE_SETTING_ONLY", pair
        elif field == "cost_per_run":
            units = {setting[field]["unit"] for setting in settings}
            if len(units) > 1:
                yield "COST_UNITS_DIFFER", pair


def _flag(code: str, evidence: tuple[Evidence, ...]) -> dict[str, object]:
    entry = CODES[code]
    return {
        "rule": entry.rule,
        "code": code,
        "evidence": [item._asdict() for item in evidence],
        "statement": entry.statement,
        "next_action": entry.next_action,
    }


def review_claim(document: Record, input_digest: str) -> dict[str, object]:
    """Apply the four rules to one record that already meets ``comparison_claim.v1``."""
    claim = cast(Record, document["claim"])
    settings = cast(list[Record], document["settings"])
    selection = cast(Record, document["task_selection"])
    _check(claim, settings, selection)
    findings = [
        *_run_findings(settings),
        *_difference_findings(claim["attribute"], settings),
        *_selection_findings(selection),
        *_cost_findings(settings),
    ]
    unconfirmed = any(setting["independent_runs"] in (1, NOT_REPORTED) for setting in settings)
    return {
        "schema": RESULT_SCHEMA,
        "input_digest": input_digest,
        "input_basis": "operator_declared_unverified",
        "claim_state": "unconfirmed" if unconfirmed else "not_assessed",
        "rules_applied": list(RULES),
        "flags": [_flag(code, evidence) for code, evidence in findings],
        "limitations": list(LIMITATIONS),
        "human_review": "required",
        "merge_authorized": False,
    }
