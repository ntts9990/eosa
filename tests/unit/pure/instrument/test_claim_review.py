"""Rules for claims that compare two agent settings. All input is synthetic."""

from __future__ import annotations

import ast
import copy
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

import pytest
from _repo_paths import repo_root

from eosa.instrument.evidence.claim_review import (
    CODES,
    CORE_ATTRIBUTES,
    RULES,
    ClaimInputError,
    review_claim,
)

ROOT = repo_root(Path(__file__).resolve())
EXAMPLES = ROOT / "fixtures/examples/claims"
SINGLE_RUN, EXTRA_DIFFERENCE, SELECTION_BIAS, MISSING_COST, NO_SIMPLEST, READ_AS_EQUAL = RULES
DIGEST = "sha256:" + "0" * 64

type Document = dict[str, Any]


def _example(name: str) -> Document:
    return cast(Document, json.loads((EXAMPLES / f"{name}.json").read_text()))


@pytest.fixture
def clean() -> Document:
    """A record that triggers no rule."""
    return _example("controlled-claim")


def _flags(document: Document) -> list[dict[str, Any]]:
    return cast(list[dict[str, Any]], review_claim(document, DIGEST)["flags"])


def _found(document: Document) -> list[tuple[str, str, tuple[str, ...]]]:
    return [
        (flag["rule"], flag["code"], tuple(item["pointer"] for item in flag["evidence"]))
        for flag in _flags(document)
    ]


def _resolve(document: object, pointer: str) -> object:
    node = document
    for part in pointer.split("/")[1:]:
        node = (
            cast(list[object], node)[int(part)]
            if isinstance(node, list)
            else cast(dict[str, object], node)[part]
        )
    return node


def test_weak_claim_breaks_the_first_five_rules() -> None:
    document = _example("weak-claim")
    report = review_claim(document, DIGEST)
    assert _found(document) == [
        (SINGLE_RUN, "SINGLE_RUN", ("/settings/0/independent_runs",)),
        (SINGLE_RUN, "SINGLE_RUN", ("/settings/1/independent_runs",)),
        (
            EXTRA_DIFFERENCE,
            "EXTRA_DIFFERENCE",
            ("/settings/0/attributes/stop_method", "/settings/1/attributes/stop_method"),
        ),
        (
            SELECTION_BIAS,
            "SELECTED_ON_COMPARED_SETTING",
            ("/task_selection/method", "/task_selection/results_from"),
        ),
        (
            MISSING_COST,
            "COST_NOT_REPORTED",
            ("/settings/0/cost_per_run", "/settings/1/cost_per_run"),
        ),
        (NO_SIMPLEST, "SIMPLEST_METHOD_NOT_COMPARED", ("/claim/simplest_method",)),
    ]
    assert report["claim_state"] == "unconfirmed"
    assert _flags(document)[0]["statement"] == (
        "The setting ran once. The difference can be chance."
    )


def test_controlled_claim_has_no_flag_and_is_still_not_confirmed(clean: Document) -> None:
    report = review_claim(clean, DIGEST)
    assert report["flags"] == []
    assert report["claim_state"] == "not_assessed"
    assert report["rules_applied"] == list(RULES)
    assert report["input_basis"] == "operator_declared_unverified"
    assert "NO_FLAG_DOES_NOT_MEAN_CLAIM_IS_TRUE" in cast(list[str], report["limitations"])
    assert report["human_review"] == "required" and report["merge_authorized"] is False


# Rule 1: independent runs.


def test_one_run_in_one_setting_flags_that_setting(clean: Document) -> None:
    clean["settings"][1]["independent_runs"] = 1
    assert _found(clean) == [(SINGLE_RUN, "SINGLE_RUN", ("/settings/1/independent_runs",))]


def test_two_runs_do_not_trigger_the_single_run_rule(clean: Document) -> None:
    for setting in clean["settings"]:
        setting["independent_runs"] = 2
    assert _found(clean) == []


def test_one_run_on_many_tasks_is_still_one_run(clean: Document) -> None:
    clean["settings"][0] |= {"independent_runs": 1, "tasks_per_run": 100}
    assert [code for _, code, _ in _found(clean)] == ["SINGLE_RUN"]


def test_many_runs_on_one_task_do_not_support_a_claim_about_other_tasks(clean: Document) -> None:
    for setting in clean["settings"]:
        setting |= {"independent_runs": 100, "tasks_per_run": 1}
    assert _found(clean) == [
        (SINGLE_RUN, "SINGLE_TASK", (f"/settings/{index}/tasks_per_run",)) for index in (0, 1)
    ]
    assert review_claim(clean, DIGEST)["claim_state"] == "not_assessed"


@pytest.mark.parametrize(
    "runs,state",
    ((1, "unconfirmed"), ("not_reported", "unconfirmed"), (2, "not_assessed")),
)
def test_claim_state_depends_on_the_run_count_only(
    clean: Document, runs: object, state: str
) -> None:
    clean["settings"][1]["independent_runs"] = runs
    assert review_claim(clean, DIGEST)["claim_state"] == state
    clean["settings"][1]["gradings_per_output"] = "not_reported"
    assert review_claim(clean, DIGEST)["claim_state"] == state


@pytest.mark.parametrize("runs", (1, "not_reported"))
def test_repeated_grading_is_not_a_second_run(clean: Document, runs: object) -> None:
    for setting in clean["settings"]:
        setting |= {"independent_runs": runs, "gradings_per_output": 10}
    run_code = "SINGLE_RUN" if runs == 1 else "RUN_COUNT_NOT_REPORTED"
    assert [code for _, code, _ in _found(clean)] == [
        run_code,
        "REPEATED_GRADING_IS_NOT_A_RUN",
    ] * 2


def test_repeated_grading_of_repeated_runs_is_not_flagged(clean: Document) -> None:
    for setting in clean["settings"]:
        setting["gradings_per_output"] = 10
    assert _found(clean) == []


# Rule 2: extra differences.


def test_each_extra_difference_has_its_own_flag(clean: Document) -> None:
    clean["settings"][1]["attributes"] |= {"stop_method": "idle_detector", "model": "model-b"}
    assert _found(clean) == [
        (
            EXTRA_DIFFERENCE,
            "EXTRA_DIFFERENCE",
            (f"/settings/0/attributes/{name}", f"/settings/1/attributes/{name}"),
        )
        for name in ("model", "stop_method")
    ]


@pytest.mark.parametrize("field", ("tasks_per_run", "gradings_per_output"))
def test_a_different_task_or_grading_count_is_an_extra_difference(
    clean: Document, field: str
) -> None:
    clean["settings"][1][field] = 50
    assert _found(clean) == [
        (EXTRA_DIFFERENCE, "EXTRA_DIFFERENCE", (f"/settings/0/{field}", f"/settings/1/{field}"))
    ]


def test_an_operator_defined_attribute_is_compared(clean: Document) -> None:
    clean["settings"][0]["attributes"]["tool_access"] = True
    clean["settings"][1]["attributes"]["tool_access"] = False
    assert [code for _, code, _ in _found(clean)] == ["EXTRA_DIFFERENCE"]


@pytest.mark.parametrize(
    "left,right,differs",
    ((1, 1.0, False), (1, True, True), (0, False, True), (1, "1", True), ("A", "a", True)),
)
def test_values_are_compared_with_their_type(
    clean: Document, left: object, right: object, differs: bool
) -> None:
    clean["settings"][0]["attributes"]["extra"] = left
    clean["settings"][1]["attributes"]["extra"] = right
    assert [code for _, code, _ in _found(clean)] == ["EXTRA_DIFFERENCE"] * differs


def test_unknown_stop_method_in_both_settings_is_not_treated_as_equal(clean: Document) -> None:
    for setting in clean["settings"]:
        setting["attributes"]["stop_method"] = "not_reported"
    assert _found(clean) == [
        (EXTRA_DIFFERENCE, "ATTRIBUTE_NOT_REPORTED", (f"/settings/{index}/attributes/stop_method",))
        for index in (0, 1)
    ]


@pytest.mark.parametrize(
    "left,right",
    (
        ("GPT", "gpt"),
        ("a", "a "),
        ("a b", "a  b"),
        ("a b", "a\u00a0b"),
        ("a", "\uff41"),
        ("ab", "a\u200db"),
        ("\u30ac", "\uff76\uff9e"),
        ("10\u2076", "\uff11\uff10\u2076"),
        (1, "1"),
        (1.0, "1"),
        (1, True),
        (True, "true"),
    ),
)
def test_a_claimed_attribute_that_differs_only_in_form_is_flagged(
    clean: Document, left: object, right: object
) -> None:
    for setting, value in zip(clean["settings"], (left, right), strict=True):
        setting["attributes"]["agent_count"] = value
    assert [code for _, code, _ in _found(clean)] == ["CLAIMED_ATTRIBUTE_SAME"]


@pytest.mark.parametrize(
    "left,right",
    (
        *(("v4.1", "v4.10"), ("1", "1.0"), ("a-b", "ab"), ("-1", "1"), ("a b", "ab")),
        *(("10\u2076", "106"), ("10\u2076", 106), ("x\u2082", "x2"), ("\u2460", "1")),
    ),
)
def test_a_claimed_attribute_with_different_content_is_not_flagged(
    clean: Document, left: object, right: object
) -> None:
    for setting, value in zip(clean["settings"], (left, right), strict=True):
        setting["attributes"]["agent_count"] = value
    assert _found(clean) == []


def test_claimed_attribute_must_differ(clean: Document) -> None:
    """A record that contradicts its own claim gets a flag of its own."""
    clean["settings"][1]["attributes"]["agent_count"] = 1
    assert _found(clean) == [
        (
            EXTRA_DIFFERENCE,
            "CLAIMED_ATTRIBUTE_SAME",
            ("/settings/0/attributes/agent_count", "/settings/1/attributes/agent_count"),
        )
    ]


@pytest.mark.parametrize("index", (0, 1))
@pytest.mark.parametrize("value", ("web_search", "not_reported"))
def test_an_attribute_that_one_setting_omits_is_flagged(
    clean: Document, index: int, value: str
) -> None:
    clean["settings"][index]["attributes"]["tool_access"] = value
    assert _flags(clean) == [
        {
            "rule": EXTRA_DIFFERENCE,
            "code": "ATTRIBUTE_LISTED_ONCE",
            "evidence": [
                {"pointer": f"/settings/{index}/attributes/tool_access", "recorded": value}
            ],
            "statement": CODES["ATTRIBUTE_LISTED_ONCE"].statement,
            "next_action": "REPORT_MISSING_VALUE",
        }
    ]


def test_a_claimed_attribute_that_one_setting_omits_is_flagged(clean: Document) -> None:
    del clean["settings"][0]["attributes"]["agent_count"]
    assert _found(clean) == [
        (EXTRA_DIFFERENCE, "ATTRIBUTE_LISTED_ONCE", ("/settings/1/attributes/agent_count",))
    ]


# Rule 3: task selection.


@pytest.mark.parametrize("method", ("hardest_by_results", "other_by_results"))
@pytest.mark.parametrize(
    "source,code",
    (
        ("compared_setting", "SELECTED_ON_COMPARED_SETTING"),
        ("other_system", "SELECTED_ON_OTHER_SYSTEM"),
        ("not_reported", "SELECTION_SOURCE_NOT_REPORTED"),
    ),
)
def test_selection_on_results_is_flagged_by_source(
    clean: Document, method: str, source: str, code: str
) -> None:
    clean["task_selection"] = {"method": method, "results_from": source}
    assert _found(clean) == [
        (SELECTION_BIAS, code, ("/task_selection/method", "/task_selection/results_from"))
    ]


def test_selection_that_is_not_reported_has_its_own_flag(clean: Document) -> None:
    clean["task_selection"] = {"method": "not_reported", "results_from": "not_reported"}
    assert [code for _, code, _ in _found(clean)] == ["SELECTION_NOT_REPORTED"]


@pytest.mark.parametrize("method", ("random", "fixed_before_any_run"))
def test_a_known_method_with_an_unknown_source_is_accepted_and_flagged(
    clean: Document, method: str
) -> None:
    clean["task_selection"] = {"method": method, "results_from": "not_reported"}
    assert _found(clean) == [
        (
            SELECTION_BIAS,
            "SELECTION_SOURCE_NOT_REPORTED",
            ("/task_selection/method", "/task_selection/results_from"),
        )
    ]
    assert "if any" in _flags(clean)[0]["statement"]


@pytest.mark.parametrize("method", ("random", "fixed_before_any_run"))
def test_selection_without_results_is_not_flagged(clean: Document, method: str) -> None:
    clean["task_selection"] = {"method": method, "results_from": "no_results"}
    assert _found(clean) == []


# Rule 4: cost and time.


@pytest.mark.parametrize(
    "field,one,none",
    (
        ("cost_per_run", "COST_FOR_ONE_SETTING_ONLY", "COST_NOT_REPORTED"),
        ("seconds_per_run", "TIME_FOR_ONE_SETTING_ONLY", "TIME_NOT_REPORTED"),
    ),
)
def test_missing_cost_or_time_is_flagged(clean: Document, field: str, one: str, none: str) -> None:
    pointers = (f"/settings/0/{field}", f"/settings/1/{field}")
    clean["settings"][0][field] = "not_reported"
    assert _found(clean) == [(MISSING_COST, one, pointers)]
    clean["settings"][1][field] = "not_reported"
    assert _found(clean) == [(MISSING_COST, none, pointers)]


def test_zero_cost_and_zero_time_are_values(clean: Document) -> None:
    for setting in clean["settings"]:
        setting |= {"cost_per_run": {"amount": 0, "unit": "usd"}, "seconds_per_run": 0}
    assert _found(clean) == []


def test_costs_in_different_units_cannot_be_compared(clean: Document) -> None:
    clean["settings"][1]["cost_per_run"]["unit"] = "tokens"
    assert [code for _, code, _ in _found(clean)] == ["COST_UNITS_DIFFER"]


# Rule 5: the simplest method.

LABELS = ("agent without team tool", "no-tool agent", "notebook agent", "agent, not a team")


@pytest.mark.parametrize(
    "value,code",
    (
        ("not_compared", "SIMPLEST_METHOD_NOT_COMPARED"),
        ("not_reported", "SIMPLEST_METHOD_NOT_REPORTED"),
    ),
)
def test_a_simplest_method_that_is_missing_or_unknown_is_flagged(
    clean: Document, value: str, code: str
) -> None:
    clean["claim"]["simplest_method"] = value
    assert _flags(clean) == [
        {
            "rule": NO_SIMPLEST,
            "code": code,
            "evidence": [{"pointer": "/claim/simplest_method", "recorded": value}],
            "statement": CODES[code].statement,
            "next_action": CODES[code].next_action,
        }
    ]


@pytest.mark.parametrize("value", ("compared_setting", *({"label": x} for x in LABELS)))
def test_a_simplest_method_that_was_compared_is_not_flagged(
    clean: Document, value: object
) -> None:
    clean["claim"]["simplest_method"] = value
    assert _found(clean) == []


@pytest.mark.parametrize(
    "label",
    (
        *("unknown", "not_reported", "N/A", "-", "none", " None ", "없음"),
        *("not_compared", "not compared", "Not run", "not stated", "not_applicable"),
        *("compared_setting", "no simpler method", "do not know", "don't know"),
    ),
)
def test_an_unknown_third_method_cannot_avoid_the_flag(clean: Document, label: str) -> None:
    clean["claim"]["simplest_method"] = {"label": label}
    with pytest.raises(ClaimInputError) as caught:
        review_claim(clean, DIGEST)
    assert caught.value.reason == "USE_NOT_REPORTED"
    assert caught.value.location == "/claim/simplest_method/label"


@pytest.mark.parametrize("label", ("one-agent", "Agent-Team", " one-agent"))
def test_a_compared_setting_is_not_a_third_method(clean: Document, label: str) -> None:
    clean["claim"]["simplest_method"] = {"label": label}
    with pytest.raises(ClaimInputError) as caught:
        review_claim(clean, DIGEST)
    assert caught.value.reason == "SIMPLEST_METHOD_IS_COMPARED_SETTING"
    assert caught.value.location == "/claim/simplest_method"


# Rule 6: no difference found, read as equal.


MARGIN = {"percentage_points": 5, "fixed": "before_any_run"}


def _not_worse(
    document: Document,
    decline: object,
    conclusion: str = "not_worse",
    basis: str = "bound_within_decline",
) -> None:
    document["claim"] |= {
        "conclusion": conclusion,
        "permitted_decline": decline,
        "not_worse_basis": basis,
    }


DECLINE_POINTERS = (
    "/claim/permitted_decline/percentage_points",
    "/claim/permitted_decline/fixed",
)


def test_not_worse_without_a_permitted_decline_is_flagged(clean: Document) -> None:
    _not_worse(clean, "not_reported")
    assert _found(clean) == [
        (
            READ_AS_EQUAL,
            "PERMITTED_DECLINE_NOT_REPORTED",
            ("/claim/conclusion", "/claim/permitted_decline"),
        )
    ]


@pytest.mark.parametrize("points", (0, 5, 99.9))
@pytest.mark.parametrize(
    "fixed,code",
    (
        ("before_any_run", None),
        ("after_a_run", "PERMITTED_DECLINE_FIXED_AFTER_A_RUN"),
        ("not_reported", "PERMITTED_DECLINE_TIME_NOT_REPORTED"),
    ),
)
def test_only_a_decline_that_was_fixed_before_the_runs_gives_no_flag(
    clean: Document, points: float, fixed: str, code: str | None
) -> None:
    _not_worse(clean, {"percentage_points": points, "fixed": fixed})
    assert _found(clean) == ([(READ_AS_EQUAL, code, DECLINE_POINTERS)] if code else [])


def test_an_unknown_conclusion_is_flagged_with_and_without_a_decline(clean: Document) -> None:
    unknown = (READ_AS_EQUAL, "CONCLUSION_NOT_REPORTED", ("/claim/conclusion",))
    _not_worse(clean, {"percentage_points": 5, "fixed": "before_any_run"}, "not_reported")
    assert _found(clean) == [unknown]
    _not_worse(clean, "not_reported", "not_reported")
    assert [code for _, code, _ in _found(clean)] == [
        "CONCLUSION_NOT_REPORTED",
        "PERMITTED_DECLINE_NOT_REPORTED",
    ]


@pytest.mark.parametrize(
    "conclusion,decline",
    (
        ("better", "not_reported"),
        ("better", {"percentage_points": 5, "fixed": "before_any_run"}),
        ("not_worse", "not_applicable"),
        ("not_reported", "not_applicable"),
    ),
)
def test_a_decline_that_contradicts_the_conclusion_is_refused(
    clean: Document, conclusion: str, decline: object
) -> None:
    _not_worse(
        clean,
        decline,
        conclusion,
        "not_applicable" if conclusion == "better" else "bound_within_decline",
    )
    with pytest.raises(ClaimInputError) as caught:
        review_claim(clean, DIGEST)
    assert caught.value.reason == "PERMITTED_DECLINE_INCONSISTENT"
    assert caught.value.location == "/claim/permitted_decline"


@pytest.mark.parametrize("conclusion", ("not_worse", "not_reported"))
@pytest.mark.parametrize(
    "basis,code",
    (
        ("bound_within_decline", None),
        ("no_significant_difference", "NO_SIGNIFICANT_DIFFERENCE_ONLY"),
        ("point_values_only", "POINT_VALUES_ONLY"),
        ("not_reported", "NOT_WORSE_BASIS_NOT_REPORTED"),
    ),
)
def test_a_good_margin_does_not_hide_a_weak_basis(
    clean: Document, conclusion: str, basis: str, code: str | None
) -> None:
    _not_worse(clean, MARGIN, conclusion, basis)
    pointers = ("/claim/conclusion", "/claim/not_worse_basis")
    found = [flag for flag in _found(clean) if flag[1] != "CONCLUSION_NOT_REPORTED"]
    assert found == ([(READ_AS_EQUAL, code, pointers)] if code else [])


@pytest.mark.parametrize(
    "conclusion,basis",
    (
        ("not_worse", "not_applicable"),
        ("not_reported", "not_applicable"),
        ("better", "bound_within_decline"),
        ("better", "no_significant_difference"),
        ("better", "point_values_only"),
        ("better", "not_reported"),
    ),
)
def test_a_basis_that_contradicts_the_conclusion_is_refused(
    clean: Document, conclusion: str, basis: str
) -> None:
    _not_worse(clean, "not_applicable" if conclusion == "better" else MARGIN, conclusion, basis)
    with pytest.raises(ClaimInputError) as caught:
        review_claim(clean, DIGEST)
    assert caught.value.reason == "NOT_WORSE_BASIS_INCONSISTENT"
    assert caught.value.location == "/claim/not_worse_basis"


def test_the_words_of_the_claim_are_not_read(clean: Document) -> None:
    clean["claim"]["statement"] = "The result is not worse, and no simpler method was compared."
    assert _found(clean) == []


def test_a_permitted_decline_does_not_hide_a_small_sample(clean: Document) -> None:
    _not_worse(clean, {"percentage_points": 5, "fixed": "before_any_run"})
    clean["settings"][1] |= {"independent_runs": 1, "tasks_per_run": 1}
    assert [code for _, code, _ in _found(clean)] == [
        "SINGLE_RUN",
        "SINGLE_TASK",
        "EXTRA_DIFFERENCE",
    ]
    assert review_claim(clean, DIGEST)["claim_state"] == "unconfirmed"


@pytest.mark.parametrize("name", ("weak-claim", "controlled-claim"))
def test_the_new_rules_do_not_change_the_other_flags(name: str) -> None:
    document = _example(name)
    before = [flag for flag in _flags(document) if flag["rule"] in RULES[:4]]
    document["claim"]["simplest_method"] = "not_reported"
    _not_worse(document, "not_reported", "not_reported", "not_reported")
    after = _flags(document)
    assert after[: len(before)] == before
    assert {flag["rule"] for flag in after[len(before) :]} == set(RULES[4:])


def test_not_worse_examples(clean: Document) -> None:
    assert [code for _, code, _ in _found(_example("not-worse-claim"))] == [
        "SIMPLEST_METHOD_NOT_REPORTED",
        "PERMITTED_DECLINE_NOT_REPORTED",
        "NO_SIGNIFICANT_DIFFERENCE_ONLY",
    ]
    assert _found(_example("not-worse-with-margin-claim")) == []


# Shared properties.


def _unknown(document: Document, path: tuple[str | int, ...]) -> None:
    node: Any = document
    for part in path[:-1]:
        node = node[part]
    node[path[-1]] = "not_reported"


FIELDS: tuple[tuple[str | int, ...], ...] = tuple(
    ("settings", index, *field)
    for index in (0, 1)
    for field in (
        *(("attributes", name) for name in (*CORE_ATTRIBUTES, "agent_count")),
        ("independent_runs",),
        ("tasks_per_run",),
        ("gradings_per_output",),
        ("cost_per_run",),
        ("seconds_per_run",),
    )
)


@pytest.mark.parametrize(
    "path", (*FIELDS, *(("settings", index, "cost_per_run", "unit") for index in (0, 1)))
)
def test_every_unknown_value_is_flagged_or_refused_at_its_pointer(
    clean: Document, path: tuple[str | int, ...]
) -> None:
    _unknown(clean, path)
    pointer = "".join(f"/{part}" for part in path)
    if path[-1] == "unit":
        # A cost without a known unit is not a cost, so the record is refused.
        with pytest.raises(ClaimInputError) as caught:
            review_claim(clean, DIGEST)
        assert (caught.value.reason, caught.value.location) == ("USE_NOT_REPORTED", pointer)
        return
    (flag,) = _flags(clean)
    assert {"pointer": pointer, "recorded": "not_reported"} in flag["evidence"]


def test_evidence_repeats_the_recorded_value_at_its_pointer(clean: Document) -> None:
    everything_unknown = copy.deepcopy(clean)
    for path in FIELDS:
        _unknown(everything_unknown, path)
    everything_unknown["task_selection"] = {
        "method": "not_reported",
        "results_from": "not_reported",
    }
    everything_unknown["claim"]["simplest_method"] = "not_reported"
    _not_worse(everything_unknown, "not_reported", "not_reported", "not_reported")
    late = copy.deepcopy(clean)
    _not_worse(late, {"percentage_points": 5, "fixed": "after_a_run"})
    units = copy.deepcopy(clean)
    units["settings"][0]["cost_per_run"]["unit"] = "tokens"
    for document in (_example("weak-claim"), everything_unknown, late, units):
        flags = _flags(document)
        assert flags
        for flag in flags:
            for item in flag["evidence"]:
                assert _resolve(document, item["pointer"]) == item["recorded"]


def test_review_does_not_change_its_input(clean: Document) -> None:
    before = copy.deepcopy(clean)
    review_claim(clean, DIGEST)
    assert clean == before


def test_statements_hold_for_every_input_that_gives_them() -> None:
    """The same sentence is used with one task or many, and with a claimed value or none."""
    assert CODES["EXTRA_DIFFERENCE"].statement.startswith("The settings differ here.")
    assert "without a conversion" in CODES["COST_UNITS_DIFFER"].statement
    assert CODES["REPEATED_GRADING_IS_NOT_A_RUN"].statement.startswith("Each output was graded")


def test_code_table_matches_the_output_contract() -> None:
    schema = json.loads((ROOT / "contracts/comparison_claim_review.v1.schema.json").read_text())
    flag = schema["$defs"]["flag"]["properties"]
    assert flag["code"]["enum"] == list(CODES)
    assert flag["rule"]["enum"] == list(RULES)
    assert set(flag["next_action"]["enum"]) == {code.next_action for code in CODES.values()}
    assert {code.rule for code in CODES.values()} == set(RULES)
    claim = json.loads((ROOT / "contracts/comparison_claim.v1.schema.json").read_text())
    attributes = claim["$defs"]["setting"]["properties"]["attributes"]
    assert attributes["required"] == list(CORE_ATTRIBUTES)


def _set(*path: str | int, value: object) -> Callable[[Document], None]:
    def change(document: Document) -> None:
        node: Any = document
        for part in path[:-1]:
            node = node[part]
        node[path[-1]] = value

    return change


@pytest.mark.parametrize(
    "change,reason,location",
    (
        (
            _set("claim", "attribute", value="not_listed"),
            "CLAIM_ATTRIBUTE_NOT_LISTED",
            "/claim/attribute",
        ),
        (
            _set("settings", 1, "independent_runs", value=2.0),
            "INTEGER_REQUIRED",
            "/settings/1/independent_runs",
        ),
        (
            _set("task_selection", "results_from", value="other_system"),
            "TASK_SELECTION_INCONSISTENT",
            "/task_selection",
        ),
        (
            _set("task_selection", value={"method": "random", "results_from": "other_system"}),
            "TASK_SELECTION_INCONSISTENT",
            "/task_selection",
        ),
        (
            _set("task_selection", "method", value="hardest_by_results"),
            "TASK_SELECTION_INCONSISTENT",
            "/task_selection",
        ),
        (
            _set("task_selection", "method", value="not_reported"),
            "TASK_SELECTION_INCONSISTENT",
            "/task_selection",
        ),
    ),
)
def test_inconsistent_records_are_refused(
    clean: Document, change: Callable[[Document], None], reason: str, location: str
) -> None:
    change(clean)
    with pytest.raises(ClaimInputError) as caught:
        review_claim(clean, DIGEST)
    assert (caught.value.reason, caught.value.location) == (reason, location)


UNKNOWN_TEXTS = (
    *("unknown", "Unknown", "unknown?", "(unknown)", "unknown\u200d"),
    *("NOT_REPORTED", "not reported"),
    *("unreported", "not known", "not specified", "unspecified", "not available", "unavailable"),
    *("not measured", "not recorded", "not provided", "undefined", "undisclosed", "missing"),
    *("N/A", "N/A*", "\uff2e/\uff21", " null ", "nil", "NaN", "tbd", "TBC"),
    *("indeterminate", "abstained", "미상", "모름", "알 수 없음", "不明", "未知"),
    *("unbekannt", "inconnu", "desconocido"),
    # No letter and no digit.
    *("-", "--", "_", ".", "...", "/", "\u2014", "?", "??", "\uff1f", "\u200d"),
)


@pytest.mark.parametrize("index", (0, 1))
@pytest.mark.parametrize("value", UNKNOWN_TEXTS)
def test_other_words_for_unknown_are_refused(clean: Document, value: str, index: int) -> None:
    """Two settings with the text "unknown" would otherwise look equal."""
    clean["settings"][index]["attributes"]["stop_method"] = value
    with pytest.raises(ClaimInputError) as caught:
        review_claim(clean, DIGEST)
    assert caught.value.reason == "USE_NOT_REPORTED"
    assert caught.value.location == f"/settings/{index}/attributes/stop_method"


@pytest.mark.parametrize("index", (0, 1))
@pytest.mark.parametrize(
    "unit", ("not_reported", "unknown", "na", "n_a", "none", "tbd", "unreported")
)
def test_a_cost_unit_that_means_unknown_is_refused(
    clean: Document, unit: str, index: int
) -> None:
    clean["settings"][index]["cost_per_run"]["unit"] = unit
    with pytest.raises(ClaimInputError) as caught:
        review_claim(clean, DIGEST)
    assert caught.value.reason == "USE_NOT_REPORTED"
    assert caught.value.location == f"/settings/{index}/cost_per_run/unit"


def test_refusal_location_does_not_repeat_an_operator_defined_name(clean: Document) -> None:
    for setting in clean["settings"]:
        setting["attributes"]["private_name"] = "unknown"
    with pytest.raises(ClaimInputError) as caught:
        review_claim(clean, DIGEST)
    assert caught.value.location == "/settings/0/attributes"


@pytest.mark.parametrize(
    "value", ("none", "default", "0", "없음", "未知のモデル", "\u0915\u094d\u200d\u0937")
)
def test_real_values_are_not_read_as_unknown(clean: Document, value: str) -> None:
    for setting in clean["settings"]:
        setting["attributes"]["stop_method"] = value
    assert _found(clean) == []


def test_module_uses_the_standard_library_only() -> None:
    tree = ast.parse((ROOT / "src/eosa/instrument/evidence/claim_review.py").read_text())
    modules = {
        node.module if isinstance(node, ast.ImportFrom) else alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import | ast.ImportFrom)
        for alias in node.names
    }
    assert modules <= {"__future__", "collections.abc", "dataclasses", "typing", "unicodedata"}
