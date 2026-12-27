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
_SIMPLEST: Final = "claim.missing_simplest_method.v1"
_EQUAL: Final = "claim.no_difference_read_as_equal.v1"
RULES: Final = (_RUNS, _DIFFERENCE, _SELECTION, _COST, _SIMPLEST, _EQUAL)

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
# Each value for a bound also says if the comparison confirmed a worse result.
_BOUND_NOT_CONFIRMED: Final = "bound_within_decline_worse_not_confirmed"
_BOUND_CONFIRMED: Final = "bound_within_decline_worse_confirmed"
_BOUND_NOT_REPORTED: Final = "bound_within_decline_worse_not_reported"
_BOUNDS: Final = (_BOUND_NOT_CONFIRMED, _BOUND_CONFIRMED, _BOUND_NOT_REPORTED)
# Closed claim values. The report repeats them also without a flag.
DECLARED_FIELDS: Final = (
    "conclusion",
    "permitted_decline",
    "not_worse_basis",
    "bound_error_percent",
    "simplest_method",
)
DECLARED_SETTING_FIELDS: Final = ("independent_runs", "tasks_per_run", "cost_per_run")
# A statement about the record, not a flag.
BETTER_BASIS_STATEMENT: Final = (
    'This record has no place for the basis of "better", '
    "so this check cannot tell what it rests on."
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
    "SIMPLEST_METHOD_NOT_COMPARED": Code(
        _SIMPLEST,
        "A simpler method exists, but no result of it on the same tasks is reported. "
        "The reader cannot conclude that a compared setting is better than the simpler method.",
        "COMPARE_SIMPLEST_METHOD",
    ),
    "SIMPLEST_METHOD_NOT_REPORTED": Code(
        _SIMPLEST,
        "It is not reported if the simplest method was compared. "
        "The reader cannot conclude that a compared setting is better than a simpler method.",
        "REPORT_MISSING_VALUE",
    ),
    "CONCLUSION_NOT_REPORTED": Code(
        _EQUAL,
        "It is not reported if the claim says better or not worse. "
        "The reader cannot conclude if the claim needs a permitted decline.",
        "REPORT_MISSING_VALUE",
    ),
    "PERMITTED_DECLINE_NOT_REPORTED": Code(
        _EQUAL,
        "The permitted decline is not reported. "
        "The reader cannot conclude from a difference that was not found "
        "that the result is not worse.",
        "FIX_PERMITTED_DECLINE_BEFORE_RUNS",
    ),
    "PERMITTED_DECLINE_NOT_A_PASS_RATE": Code(
        _EQUAL,
        "The permitted decline is for a result that is not a pass rate. "
        "This check cannot read it. A person must check its value and when it was fixed.",
        "CHECK_PERMITTED_DECLINE_BY_HAND",
    ),
    "PERMITTED_DECLINE_FIXED_AFTER_A_RUN": Code(
        _EQUAL,
        "The permitted decline was not fixed before the first run that this comparison uses, "
        "or its results were known. "
        "The reader cannot conclude that it was selected without the results.",
        "FIX_PERMITTED_DECLINE_BEFORE_RUNS",
    ),
    "PERMITTED_DECLINE_TIME_NOT_REPORTED": Code(
        _EQUAL,
        "It is not reported when the permitted decline was fixed. "
        "The reader cannot conclude that it was selected without the results.",
        "REPORT_MISSING_VALUE",
    ),
    "NO_SIGNIFICANT_DIFFERENCE_ONLY": Code(
        _EQUAL,
        "The claim rests only on a difference that is not significant. "
        "The reader cannot conclude that the result is not worse.",
        "TEST_AGAINST_PERMITTED_DECLINE",
    ),
    "POINT_VALUES_ONLY": Code(
        _EQUAL,
        "The claim rests only on the measured values. "
        "The reader cannot conclude that a larger decline is excluded.",
        "TEST_AGAINST_PERMITTED_DECLINE",
    ),
    "NOT_WORSE_BASIS_NOT_REPORTED": Code(
        _EQUAL,
        "It is not reported what the conclusion rests on. "
        "The reader cannot conclude that a larger decline is excluded.",
        "REPORT_MISSING_VALUE",
    ),
    "WORSE_RESULT_CONFIRMED_WITHIN_DECLINE": Code(
        _EQUAL,
        "The claim says that the decline is inside the permitted decline, "
        "but the record says that the comparison confirmed a worse result. "
        "The reader cannot conclude that the result is not worse.",
        "REPORT_WORSE_RESULT",
    ),
    "WORSE_RESULT_CHECK_NOT_REPORTED": Code(
        _EQUAL,
        "The record does not show that the comparison checked for a worse result "
        "inside the permitted decline and did not confirm one. "
        "The reader cannot conclude that the result is not worse.",
        "CHECK_FOR_WORSE_RESULT",
    ),
    "BOUND_ERROR_NOT_REPORTED": Code(
        _EQUAL,
        "The error probability of the bound is not reported. "
        "The reader cannot conclude how often the method says not worse by mistake.",
        "REPORT_MISSING_VALUE",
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


def _one_width(text: str) -> str:
    """Map only full-width and half-width forms. NFKC also reads a superscript as a digit."""
    return "".join(
        unicodedata.normalize("NFKC", character)
        if unicodedata.decomposition(character).startswith(("<wide>", "<narrow>"))
        else character
        for character in text
    )


def _same_form(left: object, right: object) -> bool:
    """Ignore type, case, width, outer and repeated spaces, and format characters."""

    def form(value: object) -> str:
        text = str(int(value) if type(value) is float and value.is_integer() else value)
        folded = unicodedata.normalize("NFC", _one_width(text).casefold())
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
    for field, reason in (
        ("permitted_decline", "PERMITTED_DECLINE_INCONSISTENT"),
        ("not_worse_basis", "NOT_WORSE_BASIS_INCONSISTENT"),
    ):
        if (claim["conclusion"] == "better") != (claim[field] == "not_applicable"):
            raise ClaimInputError(reason, f"/claim/{field}")
    has_bound = claim["not_worse_basis"] in _BOUNDS
    if has_bound == (claim["bound_error_percent"] == "not_applicable"):
        raise ClaimInputError("BOUND_ERROR_INCONSISTENT", "/claim/bound_error_percent")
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


def _simplest_findings(claim: Record) -> Iterator[Finding]:
    evidence = (Evidence("/claim/simplest_method", claim["simplest_method"]),)
    if claim["simplest_method"] == "not_compared":
        yield "SIMPLEST_METHOD_NOT_COMPARED", evidence
    elif claim["simplest_method"] == NOT_REPORTED:
        yield "SIMPLEST_METHOD_NOT_REPORTED", evidence


def _equal_findings(claim: Record) -> Iterator[Finding]:
    conclusion = Evidence("/claim/conclusion", claim["conclusion"])
    decline = claim["permitted_decline"]
    if conclusion.recorded == "better":
        return
    if conclusion.recorded == NOT_REPORTED:
        yield "CONCLUSION_NOT_REPORTED", (conclusion,)
    if decline == NOT_REPORTED:
        yield (
            "PERMITTED_DECLINE_NOT_REPORTED",
            (conclusion, Evidence("/claim/permitted_decline", decline)),
        )
    elif decline == "not_a_pass_rate":
        yield (
            "PERMITTED_DECLINE_NOT_A_PASS_RATE",
            (conclusion, Evidence("/claim/permitted_decline", decline)),
        )
    elif decline["fixed"] != "before_compared_runs":
        code = {
            "after_a_compared_run": "PERMITTED_DECLINE_FIXED_AFTER_A_RUN",
            NOT_REPORTED: "PERMITTED_DECLINE_TIME_NOT_REPORTED",
        }[decline["fixed"]]
        yield (
            code,
            tuple(
                Evidence(f"/claim/permitted_decline/{field}", decline[field])
                for field in ("percentage_points", "fixed")
            ),
        )
    if claim["not_worse_basis"] != _BOUND_NOT_CONFIRMED:
        yield (
            {
                "no_significant_difference": "NO_SIGNIFICANT_DIFFERENCE_ONLY",
                "point_values_only": "POINT_VALUES_ONLY",
                NOT_REPORTED: "NOT_WORSE_BASIS_NOT_REPORTED",
                _BOUND_CONFIRMED: "WORSE_RESULT_CONFIRMED_WITHIN_DECLINE",
                _BOUND_NOT_REPORTED: "WORSE_RESULT_CHECK_NOT_REPORTED",
            }[claim["not_worse_basis"]],
            (conclusion, Evidence("/claim/not_worse_basis", claim["not_worse_basis"])),
        )
    if claim["bound_error_percent"] == NOT_REPORTED:
        yield (
            "BOUND_ERROR_NOT_REPORTED",
            tuple(
                Evidence(f"/claim/{field}", claim[field])
                for field in ("not_worse_basis", "bound_error_percent")
            ),
        )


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
    """Apply the six rules to one record that already meets ``comparison_claim.v1``."""
    claim = cast(Record, document["claim"])
    settings = cast(list[Record], document["settings"])
    selection = cast(Record, document["task_selection"])
    _check(claim, settings, selection)
    findings = [
        *_run_findings(settings),
        *_difference_findings(claim["attribute"], settings),
        *_selection_findings(selection),
        *_cost_findings(settings),
        *_simplest_findings(claim),
        *_equal_findings(claim),
    ]
    unconfirmed = any(setting["independent_runs"] in (1, NOT_REPORTED) for setting in settings)
    return {
        "schema": RESULT_SCHEMA,
        "input_digest": input_digest,
        "input_basis": "operator_declared_unverified",
        "claim_state": "unconfirmed" if unconfirmed else "not_assessed",
        "declared_not_checked": {
            **{field: claim[field] for field in DECLARED_FIELDS},
            "settings": [
                {field: setting[field] for field in DECLARED_SETTING_FIELDS}
                for setting in settings
            ],
        },
        "better_basis_statement": (
            BETTER_BASIS_STATEMENT if claim["conclusion"] == "better" else None
        ),
        "rules_applied": list(RULES),
        "flags": [_flag(code, evidence) for code, evidence in findings],
        "limitations": list(LIMITATIONS),
        "human_review": "required",
        "merge_authorized": False,
    }
