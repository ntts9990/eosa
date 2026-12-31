"""Version 4 of the policy: the outcomes of the ledger answer the harm margin."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, cast
from unittest.mock import Mock

import pytest
from _comparison_inputs import (
    Document,
    make_ledger,
    paired_input,
    refusal,
    result,
    write,
)
from _statistics_snapshot import record

from eosa.cli.main import main
from eosa.instrument.evidence import comparison_question, harm_margin
from eosa.instrument.evidence.document_versions import PAIRED_INPUT_V2
from eosa.instrument.evidence.harm_margin import POLICY_SCHEMA_V4
from eosa.instrument.evidence.paired_outcomes import (
    BOUNDS_RESULT,
    GROUPED_REPORT,
    JUDGE_RESULT,
    PAIRED_REPORT,
)
from eosa.instrument.evidence.statistics_blanks import STATED_SCHEMAS
from eosa.instrument.evidence.statistics_synthesis import (
    RULE_BY_STATED_SCHEMA,
    STATED_LEDGER_SCHEMA,
    STATED_SYNTHESIS_SCHEMA,
)

SAMPLES = Path(__file__).parents[3] / "fixtures/conformance/comparison-question-v1/samples.json"
DOCUMENT = cast(dict[str, list[dict[str, Any]]], json.loads(SAMPLES.read_text(encoding="utf-8")))
HARMS, POLICIES = DOCUMENT["harm_samples"], DOCUMENT["policies"]
# These blocks are outside the comparison rule. Their own contracts run afterwards.
BLOCK_REFUSALS = {
    "violation-rate-blanks-null": "BLANKS_RULE_REQUIRED",
    "violation-rate-large-number": "SCHEMA_VALIDATION_FAILED",
    "multiverse-large-number": "SCHEMA_VALIDATION_FAILED",
    "test-family-large-number": "SCHEMA_VALIDATION_FAILED",
}


def _policy(margin: str | None = "0.1", missing: str = "count_against_candidate",
            **more: Any) -> Document:
    return {
        "schema": "statistics_synthesis_policy.v4", "one_means": "pass",
        "compare_versions": None if margin is None else {
            "harm_margin": margin, "missing_outcomes": missing,
        },
        "violation_rate": None,
    } | more


def _synthesis(folder: Path, policy: Document, *ledgers: Path) -> Document:
    named = [item for ledger in ledgers for item in ("--ledger", ledger)]
    return result("ledger", *named, "--policy", write(folder / "criteria.json", policy))


def _refused(folder: Path, policy: Document, ledger: Path) -> Document:
    path = write(folder / "criteria.json", policy)
    return refusal("ledger", "--ledger", ledger, "--policy", path)


def _choices(tmp_path: Path, *tests: list[tuple[str, str]]) -> list[Path]:
    ledgers: list[Path] = []
    for index, pairs in enumerate(tests):
        folder = tmp_path / f"choice-{index}"
        folder.mkdir()
        ledgers.append(make_ledger(folder, paired_input(pairs)))
    return ledgers


def _goal(synthesis: Document, name: str = "compare_versions") -> Document:
    return next(goal for goal in synthesis["goals"] if goal["goal"] == name)


def _pairs(rows: list[dict[str, Any]]) -> list[tuple[str, str]]:
    return [
        (row["baseline"], row["candidate"]) for row in rows for _ in range(row["cases"])
    ]


def _test_of(given: dict[str, Any]) -> tuple[list[tuple[str, str]], list[int] | None]:
    if not given["grouped"]:
        return _pairs(given["outcomes"]), None
    groups = [group for group in given["groups"] for _ in range(group["count"])]
    return (
        [pair for group in groups for pair in _pairs(group["outcomes"])],
        [group["planned_cases"] for group in groups],
    )


@pytest.mark.parametrize("sample", HARMS, ids=[sample["name"] for sample in HARMS])
def test_the_command_gives_the_answer_of_the_contract(
    tmp_path: Path, sample: dict[str, Any]
) -> None:
    given, expected = sample["input"], sample["expected"]
    pairs, sizes = _test_of(given)
    document = paired_input(pairs, mixed_order_kept=given["mixed_order_kept"])
    ledger = make_ledger(
        tmp_path, document, sizes, independent=given["independence_declared"] is True
    )
    synthesis = _synthesis(
        tmp_path, _policy(given["harm_margin"], given["missing_outcomes"]), ledger
    )
    assert synthesis["schema"] == "statistics_synthesis.v7"
    goal = _goal(synthesis)
    assert goal["finding"] == expected["finding"]
    assert goal["codes"] == ([] if expected["code"] is None else [expected["code"]])
    assert synthesis["conclusion"] == expected["conclusion"]
    shown = goal["comparison"]
    assert {name: shown[name] for name in ("result", "reason", "units", "readings")} == {
        name: expected[name] for name in ("result", "reason", "units", "readings")
    }
    assert shown["notices"] == expected["notices"]
    assert shown["calculation"] == expected["rule"]
    for arm, slots in shown["slots"].items():
        blanks = {row["reason"]: row["count"] for row in slots["blanks"]}
        assert blanks == expected["slots"][arm]["blanks"]
        assert slots["agent_timeout"] == expected["slots"][arm]["agent_timeout"]


@pytest.mark.parametrize("sample", POLICIES, ids=[sample["name"] for sample in POLICIES])
def test_the_command_reads_or_refuses_the_policy_as_the_contract(
    tmp_path: Path, sample: dict[str, Any]
) -> None:
    policy = sample["input"]
    meaning = "bad_event" if policy.get("one_means") == "bad_event" else "pass"
    good = "no_bad_event" if meaning == "bad_event" else "pass"
    ledger = make_ledger(tmp_path, paired_input([(good, good)] * 3, meaning))
    code = sample["code"] or BLOCK_REFUSALS.get(sample["name"])
    if code is None:
        choices = cast(Document, policy.get("multiverse") or {}).get("choices", ["primary"])
        synthesis = _synthesis(tmp_path, policy, *([ledger] * len(choices)))
        assert synthesis["policy"]["one_means"] == meaning
        return
    error = _refused(tmp_path, policy, ledger)
    assert (error["reason"], error["location"]) == (code, "/policy")
    if sample["code"] is not None:
        assert error["message"]


def test_the_version_is_checked_before_policy_fields(tmp_path: Path) -> None:
    ledger = make_ledger(tmp_path, paired_input([("pass", "pass")] * 3))
    for policy in ({}, {"schema": "statistics_synthesis_policy.v99"}, {"schema": ["private"]}):
        error = _refused(tmp_path, policy, ledger)
        assert (error["reason"], error["location"]) == ("VERSION_NOT_READ", "/policy")
        assert "private" not in json.dumps(error)
    old = write(tmp_path / "old.json", {"schema": "statistics_synthesis_policy.v1"})
    error = refusal("ledger", "--ledger", ledger, "--policy", old, "--for-self-improvement-gate")
    assert error["reason"] == "VERSIONS_NOT_FOR_EACH_OTHER"


def test_each_ledger_must_name_the_input_version(tmp_path: Path) -> None:
    ledger = make_ledger(tmp_path, paired_input([("pass", "pass")] * 3))
    edited = json.loads(ledger.read_text(encoding="utf-8"))
    del edited["paired_input"]["schema"]
    other = write(tmp_path / "other.json", edited)
    policy = _policy(multiverse={"primary": "a", "choices": ["a", "b"]})
    error = refusal("ledger", "--ledger", ledger, "--ledger", other,
                    "--policy", write(tmp_path / "criteria.json", policy))
    assert error["reason"] == "VERSIONS_NOT_FOR_EACH_OTHER"


def test_the_limit_of_version_4_needs_a_rule_for_blanks(tmp_path: Path) -> None:
    ledger = make_ledger(tmp_path, paired_input([("pass", "pass")] * 3))
    policy = _policy(violation_rate={"max_violations": 1, "blanks": None})
    assert _refused(tmp_path, policy, ledger)["reason"] == "BLANKS_RULE_REQUIRED"


def test_a_policy_with_another_meaning_is_refused(tmp_path: Path) -> None:
    ledger = make_ledger(
        tmp_path, paired_input([("no_bad_event", "no_bad_event")] * 3, "bad_event")
    )
    assert _refused(tmp_path, _policy(), ledger)["reason"] == "OUTCOME_MEANING_MISMATCH"
    # The form comes first. Once it is valid, the input meaning precedes decimal text.
    assert _refused(tmp_path, _policy("0.10"), ledger)["reason"] == "OUTCOME_MEANING_MISMATCH"
    bad_form = _policy("0.10", extra=True)
    assert _refused(tmp_path, bad_form, ledger)["reason"] == "RECORD_FORM_INVALID"
    invalid_rate = {"max_violations": 1, "blanks": None}
    policy = _policy(None, violation_rate=invalid_rate)
    assert _refused(tmp_path, policy, ledger)["reason"] == "OUTCOME_MEANING_MISMATCH"


@pytest.mark.parametrize(("version", "code"), [
    ("v1", "VERSION_ONLY_FOR_THE_GATE"), ("v3", "VERSION_NOT_READ"),
])
def test_an_old_policy_does_not_read_version_9(tmp_path: Path, version: str, code: str) -> None:
    ledger = make_ledger(tmp_path, paired_input([("pass", "pass")] * 3))
    policy: Document = {
        "schema": f"statistics_synthesis_policy.{version}",
        "compare_versions": {"harm_margin": 0.1}, "violation_rate": None,
    }
    assert _refused(tmp_path, policy, ledger)["reason"] == code


def test_the_option_does_not_give_the_old_rule_a_new_ledger(tmp_path: Path) -> None:
    ledger = make_ledger(tmp_path, paired_input([("pass", "pass")] * 3))
    policy = write(tmp_path / "criteria.json", {
        "schema": "statistics_synthesis_policy.v1",
        "compare_versions": {"harm_margin": 0.1}, "violation_rate": None,
    })
    error = refusal("ledger", "--ledger", ledger, "--for-self-improvement-gate", "--policy", policy)
    assert error["reason"] == "VERSIONS_NOT_FOR_EACH_OTHER"


def test_the_time_limits_of_the_candidate_reject(tmp_path: Path) -> None:
    """A time limit is not a blank. A candidate that never answers in time is worse."""
    pairs = [("pass", "agent_timeout")] * 30
    ledger = make_ledger(tmp_path, paired_input(pairs))
    synthesis = _synthesis(tmp_path, _policy(), ledger)
    assert (synthesis["conclusion"], synthesis["reasons"]) == (
        "reject", ["HARM_PAIRED_DIFFERENCE_BELOW_MARGIN"]
    )
    assert _goal(synthesis)["comparison"]["slots"]["candidate"]["agent_timeout"] == len(
        pairs
    )


def test_without_a_margin_there_is_no_answer(tmp_path: Path) -> None:
    ledger = make_ledger(tmp_path, paired_input([("pass", "fail")] * 30))
    for synthesis in (
        _synthesis(tmp_path, _policy(None), ledger), result("ledger", "--ledger", ledger),
    ):
        assert synthesis["schema"] == "statistics_synthesis.v7"
        assert _goal(synthesis)["codes"] == ["NO_CRITERION_REGISTERED"]
        assert _goal(synthesis)["comparison"] is None


def test_without_the_comparison_result_there_is_no_answer(tmp_path: Path) -> None:
    ledger = make_ledger(
        tmp_path, paired_input([("pass", "fail")] * 30), leave_out=["paired"]
    )
    goal = _goal(_synthesis(tmp_path, _policy(), ledger))
    assert (goal["finding"], goal["codes"]) == ("undetermined", ["METHOD_NOT_MEASURED"])
    assert goal["comparison"] is None


@pytest.mark.parametrize("sizes", [None, [1, 3]], ids=["cases", "groups"])
def test_few_units_give_an_answer(tmp_path: Path, sizes: list[int] | None) -> None:
    ledger = make_ledger(tmp_path, paired_input([("pass", "fail")] * 4), sizes)
    goal = _goal(_synthesis(tmp_path, _policy(), ledger))
    assert goal["comparison"]["reason"] == "margin_not_met"


@pytest.mark.parametrize("source", ["eosa", "external"])
def test_a_test_that_ran_elsewhere_is_named(tmp_path: Path, source: str) -> None:
    ledger = make_ledger(tmp_path, paired_input([("pass", "pass")] * 3, source=source))
    synthesis = _synthesis(tmp_path, _policy(), ledger)
    named = "external_test_not_a_comparison_result" in synthesis["limitations"]
    assert named is (source == "external")
    assert synthesis["paired_input"]["source"] == source


SURE = [("pass", "fail")] * 8 + [("pass", "pass")] * 22
BLANK = [("pass", "infra")] * 8 + [("pass", "pass")] * 22
EQUAL = [("pass", "pass")] * 30


def test_choices_use_the_same_rule_as_the_shared_samples(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    join = Mock(wraps=comparison_question.join_harm_findings)
    monkeypatch.setattr(comparison_question, "join_harm_findings", join)
    ledgers = _choices(tmp_path, BLANK, SURE)
    policy = _policy(multiverse={"primary": "second", "choices": ["first", "second"]})
    synthesis = _synthesis(tmp_path, policy, *ledgers)
    join.assert_called_once()
    sample = next(row for row in DOCUMENT["multiverse"]
                  if row["name"] == "blank-in-one-choice-failure-in-the-other")
    goal = _goal(synthesis)
    assert {"finding": goal["finding"], "codes": goal["codes"],
            "conclusion": synthesis["conclusion"]} == sample["expected"]


@pytest.mark.parametrize(("tests", "conclusion", "finding", "codes"), [
    ([SURE, SURE[::-1]], "reject", "harm_established",
     ["HARM_PAIRED_DIFFERENCE_BELOW_MARGIN"]),
    ([SURE, BLANK], "reject", "harm_with_blanks",
     ["HARM_PAIRED_DIFFERENCE_BELOW_MARGIN", "HARM_WITH_BLANKS_BELOW_MARGIN"]),
    ([SURE, EQUAL], "needs_human_review", "undetermined",
     ["MARGIN_NOT_MET", "MULTIVERSE_UNSTABLE"]),
], ids=["same", "blanks", "one-does-not-reject"])
def test_choices_join_their_conclusions(
    tmp_path: Path, tests: list[list[tuple[str, str]]], conclusion: str, finding: str,
    codes: list[str],
) -> None:
    ledgers = _choices(tmp_path, *tests)
    policy = _policy(multiverse={"primary": "first", "choices": ["first", "second"]})
    synthesis = _synthesis(tmp_path, policy, *ledgers)
    goal = _goal(synthesis)
    assert (synthesis["conclusion"], goal["finding"], goal["codes"]) == (
        conclusion, finding, codes
    )


def test_a_refused_blank_in_one_choice_does_not_reject(tmp_path: Path) -> None:
    """Both choices are undetermined, but only one of them rejects."""
    ledgers = _choices(tmp_path, EQUAL, [*EQUAL[1:], ("pass", "infra")])
    policy = _policy(
        missing="refuse", multiverse={"primary": "first", "choices": ["first", "second"]}
    )
    synthesis = _synthesis(tmp_path, policy, *ledgers)
    assert synthesis["conclusion"] == "needs_human_review"
    assert _goal(synthesis)["codes"] == ["MARGIN_NOT_MET", "MULTIVERSE_UNSTABLE"]


def test_a_refused_blank_in_each_choice_rejects(tmp_path: Path) -> None:
    ledgers = _choices(tmp_path, [*EQUAL[1:], ("infra", "pass")], [*SURE[1:], ("pass", "infra")])
    policy = _policy(
        missing="refuse", multiverse={"primary": "first", "choices": ["first", "second"]}
    )
    synthesis = _synthesis(tmp_path, policy, *ledgers)
    assert synthesis["conclusion"] == "reject"
    assert "MISSING_OUTCOME_REFUSED" in synthesis["reasons"]


@pytest.mark.parametrize("scenario", ["independent", "multiverse"])
def test_the_old_rule_does_not_use_the_new_function(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scenario: str
) -> None:
    """The gate for self-improvement keeps its own rule."""
    def never(*_: object, **__: object) -> None:
        raise AssertionError("the new function was called")

    ledger = make_ledger(tmp_path, paired_input([("pass", "pass")] * 3))
    monkeypatch.setattr(harm_margin, "answer_question", never)
    assert _refused(tmp_path, _policy(), ledger)["reason"] == "INTERNAL_ERROR"
    steps = record(scenario, tmp_path / "old")
    assert any('"statistics_synthesis.v' in step["stdout"] for step in steps)
    assert not any("INTERNAL_ERROR" in step["stdout"] + step["stderr"] for step in steps)


def test_capabilities_name_each_new_document(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["capabilities", "--json", "--schema-version", "v2"]) == 0
    rows = json.loads(capsys.readouterr().out)["commands"]
    listed = {
        (row["command"], name)
        for row in rows for profile in row["profiles"]
        for name in (*profile["input_schemas"], *profile["output_schemas"])
    }
    made = {
        "statistics-paired": [PAIRED_INPUT_V2, PAIRED_REPORT, GROUPED_REPORT],
        "statistics-bounds": [PAIRED_INPUT_V2, BOUNDS_RESULT],
        "statistics-rare": [PAIRED_INPUT_V2, *STATED_SCHEMAS],
        "statistics-judge": [PAIRED_INPUT_V2, JUDGE_RESULT],
        "statistics-ledger": [
            *RULE_BY_STATED_SCHEMA, STATED_LEDGER_SCHEMA, POLICY_SCHEMA_V4, STATED_SYNTHESIS_SCHEMA,
        ],
        "render-report": [STATED_LEDGER_SCHEMA, STATED_SYNTHESIS_SCHEMA],
    }
    assert {(command, name) for command, names in made.items() for name in names} <= listed
    ledger_profiles = {
        profile["name"]: profile
        for row in rows if row["command"] == "statistics-ledger"
        for profile in row["profiles"]
    }
    assert STATED_LEDGER_SCHEMA in ledger_profiles["assemble-with-run-statement"]["output_schemas"]
    for name in ("synthesis-with-refusal-details", "report-ready-synthesis"):
        assert STATED_LEDGER_SCHEMA in ledger_profiles[name]["input_schemas"], name
        assert STATED_SYNTHESIS_SCHEMA in ledger_profiles[name]["output_schemas"], name
    retired = {
        "paired_binary_cluster_result.v1",
        "paired_binary_cluster_result.v2",
        "paired_binary_cluster_report.v1",
        "paired_binary_cluster_report.v2",
        "rare_violation_upper.v2",
    }
    assert {name for _, name in listed} & retired == set()


def test_retired_grouped_v1_schemas_refused_in_ledger_and_report(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    document = paired_input([("pass", "pass")] * 4)
    valid_ledger = make_ledger(tmp_path, document)
    valid_synthesis = write(
        tmp_path / "valid-synthesis.json", _synthesis(tmp_path, _policy(), valid_ledger)
    )
    valid_selection = write(
        tmp_path / "valid-selection.json",
        json.loads(valid_ledger.read_text(encoding="utf-8"))["selection"],
    )
    declaration = write(tmp_path / "declaration.json", {
        "schema": "statistics_selection_input.v2",
        "goals": ["compare_versions", "violation_rate"],
        "measurement": {"kind": "binary", "levels": None},
        "structure": {
            "arms": 2, "pairing": "paired_by_case", "unit_of_analysis": "case",
            "dependence": "clustered", "cluster_unit": "document",
            "strata_declared": False, "planned_inventory": True,
        },
        "counts": {
            "planned_cases": 4, "complete_cases": 4, "unavailable_slots": 0,
            "repeats": 1, "clusters": 2, "judges": 1, "dimensions": 1, "agent_configs": 2,
        },
    })
    refusal_exit = 2
    prefix = "Evidence command could not complete: "
    for schema in (
        "paired_binary_cluster_result.v1",
        "paired_binary_cluster_result.v2",
        "paired_binary_cluster_report.v1",
        "paired_binary_cluster_report.v2",
        "rare_violation_upper.v2",
    ):
        retired_file = write(tmp_path / f"{schema}.json", {"schema": schema})
        error = refusal("ledger", "--declaration", declaration, "--result", retired_file)
        assert (error["schema"], error["reason"]) == ("evidence_error.v4", "VERSION_NOT_READ")
        assert main([
            "render-report", "--selection", str(valid_selection),
            "--synthesis", str(retired_file), "--ledger", str(valid_ledger), "--format", "md",
        ]) == refusal_exit
        report_err = json.loads(capsys.readouterr().err.removeprefix(prefix))
        assert (report_err["schema"], report_err["reason"]) == (
            "evidence_error.v4", "VERSION_NOT_READ"
        )
    for entry_schema in ("paired_binary_cluster_report.v1", "rare_violation_upper.v2"):
        saved_ledger = write(tmp_path / f"old-{entry_schema}.json", {
            "schema": "statistics_ledger.v3",
            "entries": [{"state": "recorded", "result_schema": entry_schema}],
        })
        assert main([
            "render-report", "--selection", str(valid_selection),
            "--synthesis", str(valid_synthesis), "--ledger", str(saved_ledger), "--format", "md",
        ]) == refusal_exit
        ledger_err = json.loads(capsys.readouterr().err.removeprefix(prefix))
        assert (ledger_err["schema"], ledger_err["reason"]) == (
            "evidence_error.v4", "VERSION_NOT_READ"
        )


def test_cost_ledger_with_policy_v4_does_not_claim_paired_input_v1(tmp_path: Path) -> None:
    record("cost", tmp_path / "cost")
    ledger = tmp_path / "cost/ledger.json"
    error = _refused(tmp_path, _policy(), ledger)
    assert (error["schema"], error["reason"], error["location"]) == (
        "evidence_error.v4", "VERSIONS_NOT_FOR_EACH_OTHER", "/policy"
    )
    assert "paired_binary_common_input.v1" not in error["message"]
    assert "does not record that paired input" in error["message"]
