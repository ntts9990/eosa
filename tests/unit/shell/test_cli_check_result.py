"""Check `eosa check-result` on changed copies of synthetic exchanges with correct hashes."""

from __future__ import annotations

import copy
import json
import os
import re
import subprocess
import sys
from collections.abc import Callable
from importlib.metadata import version
from pathlib import Path
from typing import Any, cast

import _question_exchanges as exchanges
import pytest
from _question_exchanges import EXECUTION, MANIFEST, RESULT, ROWS, SCHEMA, TRAJECTORY
from jsonschema import Draft202012Validator

from eosa.cli.check_result import declared_runner
from eosa.cli.main import main
from eosa.instrument.ingest import goppi_result_exchange as reader

REFERENCE = exchanges.load_reference()
SAMPLES = exchanges.goppi_samples()
TABLES = exchanges.tables()
SCHEMA_BYTES = (exchanges.FIXTURE / "schema.json").read_bytes()
CONCLUSIONS = {"needs_human_review": "human_review_required", "refused": "rejected"}
# Some calculation samples violate the exchange's stage order or claim a mixed order
# without an evaluated comparison stage. Keep the original samples for these negative tests.
IMPOSSIBLE = {
    "stages-not-worse-held-out-not-run",
    "stages-not-worse-held-in-closed",
    "stages-not-worse-held-in-not-run-held-out-closed",
    "stages-better-held-out-not-run",
    "stages-better-held-in-not-run-held-out-closed",
    "stages-not-worse-held-in-not-run",
    "stages-better-held-in-not-run",
    "stages-better-held-in-closed",
}
SAME, BETTER = "stages-not-worse-equal", "stages-better-met"
REFUSED_EXIT = 2

type Documents = dict[str, Any]
type Change = Callable[[Documents], object]


def _documents(name: str = SAME, repeats: int = 1) -> Documents:
    return exchanges.build(REFERENCE, SAMPLES[name]["input"], repeats=repeats, tables=TABLES)


def _write(documents: Documents, root: Path) -> Path:
    return exchanges.write(exchanges.seal(documents, SCHEMA_BYTES), root)


def _error(line: str) -> Documents:
    payload = json.loads(line)
    schema = exchanges.ROOT / "contracts" / f"{payload['schema']}.schema.json"
    validator: Any = Draft202012Validator(json.loads(schema.read_bytes()))
    validator.validate(payload)
    return payload


def _refusal(capsys: pytest.CaptureFixture[str], args: list[str], encoded: str) -> str:
    """Both modes carry the same error. Only a person gets a separate hint."""
    error = _error(encoded)
    assert error["schema"] == "evidence_error.v2"
    assert main(args) == error["exit_code"] == REFUSED_EXIT
    captured = capsys.readouterr()
    assert captured.out == ""
    *hints, line = captured.err.splitlines()
    prefix = "Evidence command could not complete: "
    assert line.startswith(prefix)
    assert _error(line.removeprefix(prefix)) == error
    assert captured.err.endswith(prefix + encoded)
    return "\n".join(hints)


def _run(capsys: pytest.CaptureFixture[str], root: Path, *more: str) -> tuple[int, Any]:
    args = ["check-result", "--exchange", str(root), *more]
    code = main([*args, "--json"])
    captured = capsys.readouterr()
    if code == 0:
        assert captured.err == ""
        assert captured.out.count("\n") == 1
        return code, json.loads(captured.out)
    assert captured.out == ""
    _refusal(capsys, args, captured.err)
    return code, json.loads(captured.err)["reason"]


def _human(capsys: pytest.CaptureFixture[str], root: Path, *more: str) -> list[str]:
    assert main(["check-result", "--exchange", str(root), *more]) == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    return captured.out.splitlines()


def _changed(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, change: Change, name: str = SAME
) -> tuple[int, Any]:
    documents = _documents(name)
    change(documents)
    return _run(capsys, _write(documents, tmp_path / "exchange"))


def _row(documents: Documents, stage: str, arm: str, place: int = 0) -> dict[str, Any]:
    rows = [row for row in documents[ROWS] if (row["stage"], row["arm"]) == (stage, arm)]
    return cast(dict[str, Any], rows[place])


FAIL = {
    "status": "observed",
    "value_kind": "binary",
    "verifier_value": False,
    "scored_value": False,
}


def _stopped(reason: str) -> dict[str, Any]:
    return {
        "status": "endpoint_failure",
        "verifier_value": None,
        "scored_value": False,
        "reason": reason,
    }


@pytest.mark.parametrize("repeats", [1, 2])
@pytest.mark.parametrize("name", SAMPLES)
def test_each_sample_gets_the_same_answer(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, name: str, repeats: int
) -> None:
    code, answer = _run(capsys, _write(_documents(name, repeats), tmp_path / "exchange"))
    expected = SAMPLES[name]["expected"]
    assert code == 0
    if name in IMPOSSIBLE:
        assert answer["reasons"] == ["record_plan_mismatch"]
        assert answer["conclusion"] == "rejected"
        return
    assert (answer["status"], answer["reasons"], answer["differences"]) == ("passed", [], [])
    fields = ("result", "reason", "stage", "notices")
    assert answer["recomputed"] == {field: expected[field] for field in fields}
    assert answer["conclusion"] == CONCLUSIONS[expected["conclusion"]]
    assert answer["merge_authorized"] is False


def test_a_critical_failure_in_the_last_stage_is_a_required_condition(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    name = "stages-not-worse-critical-failure-in-held-out"
    _, answer = _run(capsys, _write(_documents(name), tmp_path / "exchange"))
    assert answer["status"] == "passed"
    assert answer["recomputed"]["result"] == "not_worse"
    assert answer["conclusion_reason"] == "required_condition_not_met"


def _set(name: str, *path: str) -> Callable[[object], Change]:
    def with_value(value: object) -> Change:
        def change(documents: Documents) -> None:
            place = documents[name]
            for part in path[:-1]:
                place = place[part]
            place[path[-1]] = value

        return change

    return with_value


def _in_result(*path: str) -> Callable[[object], Change]:
    return _set(RESULT, *path)


ONLY_THE_RESULT: list[tuple[str, Change, str, str]] = [
    ("result", _in_result("result")("better"), "result_value_mismatch", "result"),
    ("reason", _in_result("reason")("improvement_met"), "result_value_mismatch", "reason"),
    ("stage", _in_result("stage")("held_in"), "result_value_mismatch", "stage"),
    ("question", _in_result("question")("improvement"), "result_value_mismatch", "question"),
    (
        "claims",
        _in_result("other_claims_passed", "held_out")(False),
        "result_value_mismatch",
        "other_claims_passed/held_out",
    ),
    ("screen", _in_result("screen_passed")(False), "result_screen_mismatch", "screen_passed"),
    ("no screen", _in_result("screen_passed")(None), "result_screen_mismatch", "screen_passed"),
    (
        "count",
        _in_result("counts", "readings", "strict", "improved")(1),
        "result_count_mismatch",
        "counts/readings/strict/improved",
    ),
    (
        "blank",
        _in_result("counts", "slots", "candidate", "blanks")({"infra": 1}),
        "result_count_mismatch",
        "counts/slots/candidate/blanks/infra",
    ),
    ("notice", _in_result("notices")(["weak_baseline"]), "result_notice_mismatch", "notices"),
]


@pytest.mark.parametrize(
    ("change", "reason", "field"),
    [row[1:] for row in ONLY_THE_RESULT],
    ids=[row[0] for row in ONLY_THE_RESULT],
)
def test_a_changed_result_alone_is_refused(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, change: Change, reason: str, field: str
) -> None:
    code, answer = _changed(capsys, tmp_path, change)
    assert (code, answer["status"], answer["reasons"]) == (0, "failed", [reason])
    assert field in {row["field"] for row in answer["differences"]}
    assert (answer["conclusion"], answer["conclusion_reason"]) == ("rejected", "check_failed")
    assert (answer["recomputed"] is None) == (reason == "result_screen_mismatch")


def test_more_than_one_difference_has_the_order_of_the_contract(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    def change(documents: Documents) -> None:
        documents[RESULT] |= {"notices": ["weak_baseline"], "result": "worse", "counts": None}

    _, answer = _changed(capsys, tmp_path, change)
    assert answer["reasons"] == [
        "result_value_mismatch",
        "result_count_mismatch",
        "result_notice_mismatch",
    ]


@pytest.mark.parametrize("stage", ["held_in", "held_out"])
@pytest.mark.parametrize("arm", ["baseline", "candidate"])
def test_a_changed_outcome_alone_is_refused(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, stage: str, arm: str
) -> None:
    """No result word changes here, so only the counts can show the change."""

    def change(documents: Documents) -> None:
        _row(documents, stage, arm)["result"] = dict(FAIL)

    code, answer = _changed(capsys, tmp_path, change)
    assert (code, answer["status"]) == (0, "failed")
    assert "result_count_mismatch" in answer["reasons"]
    assert answer["conclusion"] == "rejected"


def test_a_changed_reason_of_one_slot_is_refused(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """The two reasons have the same class, so each reading stays the same."""
    name = "stages-better-held-out-by-a-stop"

    def change(documents: Documents) -> None:
        row = next(row for row in documents[ROWS] if row["result"].get("reason"))
        row["result"] = _stopped("agent_build")

    code, answer = _changed(capsys, tmp_path, change, name)
    assert (code, answer["reasons"]) == (0, ["result_count_mismatch"])
    assert all("/stopped/" in row["field"] for row in answer["differences"])


def test_enough_changed_outcomes_show_the_result_that_eosa_calculates(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    def change(documents: Documents) -> None:
        for place in range(12):
            _row(documents, "held_out", "candidate", place)["result"] = dict(FAIL)

    _, answer = _changed(capsys, tmp_path, change)
    assert answer["goppi"]["result"] == "not_worse"
    assert answer["recomputed"]["result"] == "worse"
    assert answer["reasons"][0] == "result_value_mismatch"


def test_a_wrong_mark_of_the_screen_in_the_execution_is_refused(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    def change(documents: Documents) -> None:
        documents[EXECUTION]["comparison"]["stages"]["held_in"]["screen_passed"] = False
        documents[RESULT]["screen_passed"] = False

    code, answer = _changed(capsys, tmp_path, change)
    assert (code, answer["reasons"]) == (0, ["result_screen_mismatch"])
    assert answer["differences"] == [
        {"field": "screen_passed", "recorded": False, "calculated": True}
    ]


def _locked(name: str, value: object) -> Change:
    return _set(EXECUTION, "comparison", name)(value)


def _without(name: str) -> Change:
    return lambda documents: documents[EXECUTION]["comparison"].pop(name)


def _one_run(documents: Documents) -> None:
    old, new = (_row(documents, "held_out", arm) for arm in exchanges.ARMS)
    new["evidence_digest"] = old["evidence_digest"]


def _shared_case(documents: Documents) -> None:
    name = _row(documents, "held_in", "baseline")["case_id"]
    old = _row(documents, "held_out", "baseline")["case_id"]
    for row in documents[ROWS]:
        if row["case_id"] == old:
            row["case_id"] = name


def _twice(documents: Documents) -> None:
    documents[ROWS].append(copy.deepcopy(documents[ROWS][-1]))


def _not_run_with_rows(documents: Documents) -> None:
    documents[EXECUTION]["stages"][2] = {
        "stage": "held_out",
        "split": "confirm",
        "planned": True,
        "planned_case_count": 30,
        "execution_status": "not_run",
        "not_run_reason": "earlier_stage_not_passed",
        "stage_build": None,
        "authenticated_repeat_count": 0,
        "exported_row_count": 0,
    }
    documents[EXECUTION]["comparison"]["stages"]["held_out"] = {}


def _missing_stage(documents: Documents) -> None:
    stages = documents[EXECUTION]["stages"]
    stages[2] = stages[0]


def _one_case(documents: Documents) -> None:
    case = _row(documents, "held_out", "baseline")["case_id"]
    documents[ROWS] = [
        row for row in documents[ROWS] if row["stage"] != "held_out" or row["case_id"] == case
    ]


REFUSED: list[tuple[str, str, Change]] = [
    ("RECORD_FORM_INVALID", SAME, _locked("mixed_order_kept", "yes")),
    ("RECORD_FORM_INVALID", SAME, _locked("margin", 0.2)),
    ("RECORD_FORM_INVALID", SAME, _locked("other", 1)),
    ("RECORD_FORM_INVALID", BETTER, _locked("minimum_pairs", 2**53)),
    ("RECORD_FORM_INVALID", SAME, _set(EXECUTION, "comparison", "stages", "held_out")({})),
    ("RECORD_FORM_INVALID", SAME, _locked("maximum_case_drop_rate", "0.1")),
    ("OUTCOME_MEANING_REQUIRED", SAME, _without("one_means")),
    ("COMPARISON_NEEDS_PASS_OUTCOMES", SAME, _locked("one_means", "bad_event")),
    ("QUESTION_REQUIRED", SAME, _without("question")),
    ("CONTROL_ARM_NOT_ALLOWED", SAME, _locked("third_arm", True)),
    ("DECIMAL_TEXT", SAME, _locked("margin", "0.20")),
    ("ERROR_INVALID", SAME, _locked("error_per_direction", "0.01")),
    ("IMPROVEMENT_THRESHOLD_INVALID", SAME, _locked("improvement_threshold", "0.06")),
    ("MARGIN_REQUIRED", SAME, _without("margin")),
    ("MARGIN_NOT_ALLOWED", BETTER, _locked("margin", "0.1")),
    ("MARGIN_TOO_LARGE", SAME, _locked("margin", "0.3")),
    ("MISSING_OUTCOMES_INVALID", SAME, _locked("missing_outcomes", "ignore")),
    ("MINIMUM_PAIRS_INVALID", BETTER, _locked("minimum_pairs", 0)),
    ("SCREEN_CLAIM_NOT_ALLOWED", SAME, _locked("screen_requires", ["target_improvement"])),
    ("CASE_DROP_RATE_INVALID", BETTER, _locked("screen_requires", ["data_completeness"])),
    ("GROUP_REQUIRED", SAME, _locked("has_groups", True)),
    ("CASE_IN_TWO_STAGES", SAME, _shared_case),
    ("SLOT_RECORDED_TWICE", SAME, _twice),
    ("ONE_RUN_FOR_TWO_ARMS", SAME, _one_run),
    ("OUTCOMES_WITHOUT_EVALUATION", SAME, _not_run_with_rows),
    ("STAGES_REQUIRED", SAME, _missing_stage),
    ("DECLINE_NOT_REACHABLE", SAME, _one_case),
]


@pytest.mark.parametrize(
    ("code", "name", "change"), REFUSED, ids=[f"{i}-{row[0]}" for i, row in enumerate(REFUSED)]
)
def test_a_refusal_of_the_contract_ends_the_check(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, code: str, name: str, change: Change
) -> None:
    assert _changed(capsys, tmp_path, change, name) == (2, code)


def _hint(capsys: pytest.CaptureFixture[str], root: Path, reason: str) -> str:
    args = ["check-result", "--exchange", str(root)]
    assert main([*args, "--json"]) == REFUSED_EXIT
    captured = capsys.readouterr()
    assert not captured.out
    assert json.loads(captured.err)["reason"] == reason
    return _refusal(capsys, args, captured.err)


def test_missing_argument(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["check-result", "--json"]) == REFUSED_EXIT
    captured = capsys.readouterr()
    assert not captured.out
    assert json.loads(captured.err)["reason"] == "INVALID_ARGUMENTS_SEE_HELP"
    assert not _refusal(capsys, ["check-result"], captured.err)


@pytest.mark.parametrize("name", [SAME, BETTER])
@pytest.mark.parametrize("field", [
    "error_per_direction", "improvement_threshold", "margin", "maximum_case_drop_rate",
    "harm_margin",
])
@pytest.mark.parametrize("value", ["5%", 0.05, ".05", "0.050", "1e-2", "-0.1", "99%", "abc"])
def test_decimal_guidance_can_be_applied(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, name: str, field: str, value: object
) -> None:
    documents = _documents(name)
    locked = documents[EXECUTION]["comparison"]
    rate = "maximum_case_drop_rate"
    if field == rate:
        locked["screen_requires"].append("data_completeness")
    locked[field] = value
    wrong_form = not isinstance(value, str) or field == "harm_margin"
    reason = "RECORD_FORM_INVALID" if wrong_form else "DECIMAL_TEXT"
    hint = _hint(capsys, _write(documents, tmp_path / "refused"), reason)
    if field == "harm_margin" or (field == "margin" and name == BETTER) or (
        field == rate and name == SAME
    ):
        assert 'Write "' not in hint
        assert "remove" in hint and field in hint
        del locked[field]
        if field == rate:
            assert "data_completeness" in hint
            locked["screen_requires"].remove("data_completeness")
    else:
        match = re.search(r'Write "([^"]+)"\.', hint)
        if value in ("5%", ".05", "0.050", 0.05):
            assert match and match[1] == "0.05"
        if value in ("abc", "-0.1"):
            assert not match
        if value == "1e-2" and (name == BETTER or field != "error_per_direction"):
            assert match and match[1] == "0.01"
        if value == "99%" and name == BETTER and field in ("improvement_threshold", rate):
            assert match and match[1] == "0.99"
        if match:
            locked[field] = match[1]
        else:
            assert "locked" in hint
            example = re.search(r'for example "([^"]+)"', hint)
            assert example
            locked[field] = example[1]
    code, answer = _run(capsys, _write(documents, tmp_path / "corrected"))
    assert code == 0, answer


@pytest.mark.parametrize("name", [SAME, BETTER])
@pytest.mark.parametrize("value", ["5%", 0.05])
def test_remove_an_unused_drop_rate(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, name: str, value: object
) -> None:
    documents = _documents(name)
    _locked("maximum_case_drop_rate", value)(documents)
    hint = _hint(capsys, _write(documents, tmp_path / "refused"), "RECORD_FORM_INVALID")
    assert "remove `maximum_case_drop_rate`" in hint
    _without("maximum_case_drop_rate")(documents)
    assert _run(capsys, _write(documents, tmp_path / "corrected"))[0] == 0


@pytest.mark.parametrize("name", [SAME, BETTER])
@pytest.mark.parametrize("claim", [
    "target_improvement", "data_completeness", "confirmation_readiness", "non_regression",
    "evaluation_reliability", "catastrophe_absence", "selection_validity", "private-claim",
])
def test_remove_a_refused_claim(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, name: str, claim: str
) -> None:
    documents = _documents(name)
    locked = documents[EXECUTION]["comparison"]
    if claim == "data_completeness":
        locked["maximum_case_drop_rate"] = "0.05"
    if claim not in locked["screen_requires"]:
        locked["screen_requires"].append(claim)
    if name == SAME or claim not in ("target_improvement", "data_completeness"):
        hint = _hint(capsys, _write(documents, tmp_path / "refused"), "SCREEN_CLAIM_NOT_ALLOWED")
        label = "the unrecognized claim" if claim == "private-claim" else f"`{claim}`"
        assert f"remove {label}" in hint and "private-claim" not in hint
        locked["screen_requires"].remove(claim)
        if claim == "data_completeness":
            assert "maximum_case_drop_rate" in hint
            del locked["maximum_case_drop_rate"]
    assert _run(capsys, _write(documents, tmp_path / "allowed"))[0] == 0


@pytest.mark.parametrize("name", [SAME, BETTER])
def test_comparison_requires_a_pass_exchange(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, name: str
) -> None:
    documents = _documents(name)
    _locked("one_means", "bad_event")(documents)
    hint = _hint(capsys, _write(documents, tmp_path / "bad"), "COMPARISON_NEEDS_PASS_OUTCOMES")
    assert "violation_rate.max_violations" in hint and "pass" in hint
    assert _run(capsys, _write(_documents(name), tmp_path / "pass"))[0] == 0


def test_the_same_case_in_the_first_two_stages_is_correct() -> None:
    rows = _documents()[ROWS]
    first, second = (
        {row["case_id"] for row in rows if row["stage"] == stage}
        for stage in ("same_batch", "held_in")
    )
    assert first == second


def _drop_last_row(documents: Documents) -> None:
    documents[ROWS].pop()


def _swap_rows(documents: Documents) -> None:
    rows = documents[ROWS]
    rows[0], rows[1] = rows[1], rows[0]


CONTRADICTIONS: list[tuple[str, str, Change]] = [
    ("record_plan_mismatch", SAME, _drop_last_row),
    ("record_plan_mismatch", SAME, _set(EXECUTION, "counts", "row_count")(1)),
    ("record_order_mismatch", SAME, _swap_rows),
    (
        "record_binding_mismatch",
        SAME,
        _set(TRAJECTORY, "source", "plan_digest")("sha256:" + "0" * 64),
    ),
    ("record_schema_invalid", SAME, _set(EXECUTION, "source", "cycle_status")("completed")),
    ("record_schema_invalid", SAME, lambda documents: documents[ROWS][0].update(more=1)),
    ("record_schema_invalid", SAME, _set(TRAJECTORY, "redaction")("none")),
    (
        "record_plan_mismatch",
        "stages-better-held-out-closed",
        _set(EXECUTION, "counts", "closed_stage_count")(0),
    ),
]


@pytest.mark.parametrize(
    ("reason", "name", "change"),
    CONTRADICTIONS,
    ids=[f"{i}-{row[0]}" for i, row in enumerate(CONTRADICTIONS)],
)
def test_a_record_that_contradicts_itself_fails(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, reason: str, name: str, change: Change
) -> None:
    code, answer = _changed(capsys, tmp_path, change, name)
    assert (code, answer["reasons"], answer["recomputed"]) == (0, [reason], None)
    assert answer["goppi"] is not None
    assert answer["conclusion"] == "rejected"


@pytest.mark.parametrize("other_version", ["0.0.6", "0.1.0", "1.2.3-rc.1"])
def test_producer_version_accepts_other_matching_export_version(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, other_version: str
) -> None:
    documents = _documents()
    documents[EXECUTION]["export_build"]["package_version"] = other_version
    documents[RESULT]["producer"]["version"] = other_version
    code, answer = _run(capsys, _write(documents, tmp_path / "matching-version"))
    assert (code, answer["status"], answer["reasons"], answer["differences"]) == (
        0,
        "passed",
        [],
        [],
    )
    assert answer["goppi"]["version"] == other_version
    assert answer["conclusion"] == "human_review_required"


@pytest.mark.parametrize(
    ("export_version", "result_version"),
    [("0.0.6", "0.0.7"), ("0.0.7", "0.0.6"), ("0.1.0", "0.0.7")],
)
def test_producer_version_mismatch_fails_as_binding_mismatch(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, export_version: str, result_version: str
) -> None:
    documents = _documents()
    documents[EXECUTION]["export_build"]["package_version"] = export_version
    documents[RESULT]["producer"]["version"] = result_version
    code, answer = _run(capsys, _write(documents, tmp_path / "mismatch-version"))
    assert (code, answer["status"], answer["reasons"], answer["recomputed"]) == (
        0,
        "failed",
        ["record_binding_mismatch"],
        None,
    )
    assert answer["goppi"]["version"] == result_version
    assert (answer["conclusion"], answer["conclusion_reason"]) == ("rejected", "check_failed")


@pytest.mark.parametrize("target", ["all", "same_batch", "held_in", "held_out"])
def test_evaluated_stage_primary_inference_repeat_index_one_is_rejected(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, target: str
) -> None:
    documents = _documents(SAME, repeats=2)
    targets = set(exchanges.STAGES) if target == "all" else {target}
    for stage in documents[EXECUTION]["stages"]:
        if stage["stage"] in targets:
            stage["primary_inference_repeat_index"] = 1
    for row in documents[ROWS]:
        if row["stage"] in targets:
            row["primary_inference"] = row["repeat_index"] == 1
    code, answer = _run(capsys, _write(documents, tmp_path / f"primary-one-{target}"))
    assert (code, answer["status"], answer["reasons"], answer["recomputed"]) == (
        0,
        "failed",
        ["record_plan_mismatch"],
        None,
    )
    assert (answer["conclusion"], answer["conclusion_reason"]) == ("rejected", "check_failed")


@pytest.mark.parametrize("change", [_in_result("more")(1), _in_result("counts", "units")("30")])
def test_a_result_of_another_form_cannot_be_read(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, change: Change
) -> None:
    code, answer = _changed(capsys, tmp_path, change)
    assert (code, answer["reasons"], answer["goppi"]) == (0, ["record_schema_invalid"], None)


def test_text_that_is_not_canonical_fails(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    for number, name in enumerate((RESULT, EXECUTION, ROWS, TRAJECTORY)):
        members = exchanges.seal(_documents(), SCHEMA_BYTES)
        members[name] = members[name].replace(b":", b": ", 1)
        _seal_again(members)
        code, answer = _run(capsys, exchanges.write(members, tmp_path / str(number)))
        expected = "record_schema_invalid" if name == RESULT else "record_not_canonical"
        assert (code, answer["reasons"]) == (0, [expected]), name


def _seal_again(members: dict[str, bytes]) -> None:
    """Write each hash again around the bytes, without a change of the bytes."""
    for name, family in (("paired/manifest.json", "paired"), ("trajectory/manifest.json", "")):
        manifest = json.loads(members[name])
        parent = name.partition("/")[0]
        for item in manifest["files"]:
            data = members[f"{parent}/{item['path']}"]
            item.update(sha256=f"sha256:{exchanges.sha256(data)}", bytes=len(data))
        if not family:
            manifest["paired_manifest_sha256"] = (
                f"sha256:{exchanges.sha256(members['paired/manifest.json'])}"
            )
            manifest["paired_manifest_digest"] = json.loads(members["paired/manifest.json"])[
                "content_digest"
            ]
        del manifest["content_digest"]
        domain = "goppi:paired-run-exchange-manifest:v1"
        if not family:
            domain = "goppi:paired-trajectory-exchange-manifest:v1"
        members[name], _ = exchanges.sealed_manifest(domain, manifest)
    members[MANIFEST] = exchanges.outer_manifest(members)


def _row_of(answer: Any) -> dict[str, Any]:
    (row,) = answer["differences"]
    return cast(dict[str, Any], row)


@pytest.mark.parametrize("name", exchanges.FILES)
def test_a_changed_or_missing_file_is_named(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, name: str
) -> None:
    root = _write(_documents(), tmp_path / "exchange")
    recorded = exchanges.sha256((root / name).read_bytes())
    (root / name).write_bytes((root / name).read_bytes() + b"\n")
    code, answer = _run(capsys, root)
    assert (code, answer["reasons"], answer["recomputed"]) == (0, ["record_digest_mismatch"], None)
    assert _row_of(answer) == {
        "field": f"files/{name}",
        "recorded": recorded,
        "calculated": exchanges.sha256((root / name).read_bytes()),
    }
    assert {row["path"]: row["sha256"] for row in answer["files"]}[name] == recorded
    (root / name).unlink()
    code, answer = _run(capsys, root)
    assert (code, answer["reasons"], answer["recomputed"]) == (0, ["record_file_missing"], None)
    assert _row_of(answer) == {"field": f"files/{name}", "recorded": recorded, "calculated": None}
    assert (answer["goppi"] is None) == (name in (RESULT, SCHEMA))


@pytest.mark.parametrize("name", ["notes.txt", "paired/old.json", "other/deep/file"])
def test_a_file_that_the_manifest_does_not_name_is_refused(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, name: str
) -> None:
    root = _write(_documents(), tmp_path / "exchange")
    (root / name).parent.mkdir(parents=True, exist_ok=True)
    (root / name).write_bytes(b"x")
    code, answer = _run(capsys, root)
    assert (code, answer["reasons"]) == (0, ["record_file_unexpected"])
    digest = exchanges.sha256(b"x")
    assert _row_of(answer) == {"field": f"files/{name}", "recorded": None, "calculated": digest}
    assert name not in {row["path"] for row in answer["files"]}


def test_the_pin_names_one_record(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    root = _write(_documents(), tmp_path / "exchange")
    digest = exchanges.sha256((root / MANIFEST).read_bytes())
    _, answer = _run(capsys, root, "--expected-manifest-sha256", digest)
    assert answer["manifest"] == {"sha256": digest, "reference": "matched"}
    assert [row["path"] for row in answer["files"]] == list(exchanges.FILES)
    code, answer = _run(capsys, root, "--expected-manifest-sha256", "0" * 64)
    assert (code, answer["reasons"], answer["files"]) == (0, ["record_pin_mismatch"], [])
    assert answer["manifest"] == {"sha256": digest, "reference": "different"}
    assert answer["goppi"] is answer["recomputed"] is None
    for wrong in (f"sha256:{digest}", digest.upper(), "0" * 63, digest + "\n"):
        assert _run(capsys, root, "--expected-manifest-sha256", wrong) == (
            2,
            "MANIFEST_SHA256_INVALID",
        )


def test_the_version_comes_before_the_files(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """A newer record is not a changed record, also if it has other files."""
    root = _write(_documents(), tmp_path / "exchange")
    manifest = json.loads((root / MANIFEST).read_bytes())
    manifest["schema"] = "goppi.paired_run_exchange.manifest.v3"
    manifest["more"] = True
    (root / MANIFEST).write_bytes(exchanges.encode(manifest))
    (root / "more.json").write_bytes(b"{}")
    (root / ROWS).unlink()
    for index in range(reader.MAX_FILES_FOUND + 1):
        (root / f"more-{index}").write_bytes(b"")
    assert _run(capsys, root) == (2, "VERSION_NOT_READ")
    (root / MANIFEST).write_text(json.dumps(manifest, indent=2))
    assert _run(capsys, root) == (2, "VERSION_NOT_READ")


@pytest.mark.parametrize("name", [SCHEMA, exchanges.TRAJECTORY_SCHEMA])
def test_a_schema_with_other_bytes_is_another_version(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, name: str
) -> None:
    members = exchanges.seal(_documents(), SCHEMA_BYTES)
    schema = json.loads(members[name])
    schema["more"] = 1
    members[name] = exchanges.encode(schema)
    _seal_again(members)
    assert _run(capsys, exchanges.write(members, tmp_path / "exchange")) == (2, "VERSION_NOT_READ")


EARLIER = sorted(
    root
    for version in ("v1", "v2")
    for root in (exchanges.EXAMPLE.parent.parent / f"paired-run-exchange.{version}").glob("*/")
    if root.is_dir()
)


@pytest.mark.parametrize("root", EARLIER, ids=lambda root: "/".join(root.parts[-2:]))
def test_an_earlier_exchange_has_no_result(capsys: pytest.CaptureFixture[str], root: Path) -> None:
    assert _run(capsys, root) == (2, "RECORD_HAS_NO_RESULT")


def test_an_external_exchange_has_no_result(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    (tmp_path / "paired").mkdir()
    path = tmp_path / "paired/manifest.json"
    path.write_bytes(b'{"schema":"goppi.external_paired_exchange.manifest.v1"}\n')
    assert "sealed comparison result" in _hint(capsys, tmp_path, "RECORD_HAS_NO_RESULT")
    path.write_bytes(b'{"schema":"goppi.other.manifest.v1"}\n')
    assert "Use a reader that supports this exchange version" in _hint(
        capsys, tmp_path, "VERSION_NOT_READ"
    )


def test_a_record_that_cannot_be_read(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    refused = (2, "RECORD_NOT_READABLE")
    assert _run(capsys, tmp_path / "nothing") == refused
    assert _run(capsys, tmp_path) == refused
    root = _write(_documents(), tmp_path / "exchange")
    data = (root / MANIFEST).read_bytes()
    for wrong in (b"", b"[]\n", b"{}\n", data[:-2], data.replace(b"complete", b"started")):
        (root / MANIFEST).write_bytes(wrong)
        assert _run(capsys, root) == refused
    # An export that did not finish has the other files and no outer manifest.
    (root / MANIFEST).unlink()
    assert _run(capsys, root) == refused
    (root / RESULT).unlink()
    assert _run(capsys, root) == refused


def test_a_link_is_not_followed(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    root = _write(_documents(), tmp_path / "exchange")
    (root / ROWS).rename(tmp_path / "rows")
    (root / ROWS).symlink_to(tmp_path / "rows")
    assert _run(capsys, root) == (2, "RECORD_NOT_READABLE")


@pytest.mark.parametrize("name", [MANIFEST, *exchanges.FILES, "more.bin"])
def test_a_file_above_its_limit_is_too_large(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, name: str
) -> None:
    root = _write(_documents(), tmp_path / "exchange")
    limit = reader.MANIFEST_MAX_BYTES if name == MANIFEST else reader.FILES.get(name)
    with (root / name).open("ab") as file:
        file.truncate((limit or reader.FAMILY_MAX_BYTES) + 1)
    assert _run(capsys, root) == (2, "RECORD_TOO_LARGE")


def test_too_many_rows_or_planned_cases_are_too_large(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    documents = _documents("stages-better-held-out-closed")
    documents[EXECUTION]["stages"][2]["planned_case_count"] = 2**53 - 1
    assert _run(capsys, _write(documents, tmp_path / "cases")) == (2, "RECORD_TOO_LARGE")
    members = exchanges.seal(_documents(), SCHEMA_BYTES)
    line = members[ROWS].partition(b"\n")[0] + b"\n"
    members[ROWS] = line * (reader.MAX_ROWS + 1)
    _seal_again(members)
    assert _run(capsys, exchanges.write(members, tmp_path / "rows")) == (2, "RECORD_TOO_LARGE")


def test_an_oversized_text_value_in_rows_or_trajectory_is_too_large(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """Refuse oversized case_id/span_id values before UTF-8 decoding expands memory."""
    text_limit = 4096
    # Exact boundary with non-ASCII bytes and escaped quotes stays readable.
    boundary_id = 'a"b\\' + "x" * (text_limit - 10) + "\U0001f600"
    assert len(json.dumps(boundary_id, ensure_ascii=False).encode("utf-8")) - 2 == text_limit
    documents = _documents()
    old_id = documents[ROWS][0]["case_id"]
    for row in documents[ROWS]:
        if row["case_id"] == old_id:
            row["case_id"] = boundary_id
    for unit in documents[TRAJECTORY]["units"]:
        roster: list[str] = []
        for case in unit["cases"]:
            if case["row_key"]["case_id"] == old_id:
                case["row_key"]["case_id"] = boundary_id
            roster.append(case["row_key"]["case_id"])
        unit["roster_digest"] = exchanges.length_prefixed_digest(
            ("goppi:paired-trajectory-roster:v1", *roster)
        )
    code, answer = _run(capsys, _write(documents, tmp_path / "at-limit"))
    assert (code, answer["status"]) == (0, "passed")

    # One byte over the limit in rows.jsonl is refused as RECORD_TOO_LARGE.
    oversized_id = "a" * (4097 - 4) + "\U0001f600"
    over_row = _documents()
    over_row[ROWS][0]["case_id"] = oversized_id
    assert _run(capsys, _write(over_row, tmp_path / "row-over")) == (2, "RECORD_TOO_LARGE")

    # One byte over the limit in trajectory.json is also refused as RECORD_TOO_LARGE.
    over_traj = _documents()
    over_traj[TRAJECTORY]["units"][0]["cases"][0]["row_key"]["case_id"] = oversized_id
    assert _run(capsys, _write(over_traj, tmp_path / "traj-over")) == (2, "RECORD_TOO_LARGE")

    # An unclosed quote in a long line is rejected as schema invalid without full decoding.
    members = exchanges.seal(_documents(), SCHEMA_BYTES)
    members[ROWS] = b'{"case_id":"' + b"a" * (text_limit + 16) + b"\n"
    _seal_again(members)
    code, answer = _run(capsys, exchanges.write(members, tmp_path / "unclosed"))
    assert (code, answer["reasons"]) == (0, ["record_schema_invalid"])


def _closed(name: str, stage: str, order: bool | None = None) -> Documents:
    """Stop at the given stage and recalculate the result, including its notices."""
    given = copy.deepcopy(SAMPLES[name]["input"])
    given["mixed_order_kept"] = order
    for later in exchanges.STAGES[exchanges.STAGES.index(stage) :]:
        if later != "same_batch":
            given["stages"][later] = {
                "status": "closed" if later == stage else "not_run",
                "planned_cases": given["stages"][later]["planned_cases"],
            }
    documents = exchanges.build(REFERENCE, given, tables=TABLES)
    if stage != "same_batch":
        return documents

    # The comparison samples describe only held_in and held_out.
    execution = documents[EXECUTION]
    run_id = execution["source"]["cycle_run_id"]
    stage_build = execution["stages"][0]["stage_build"]
    execution["stages"][0] = {
        "stage": "same_batch",
        "split": "explore",
        "planned": True,
        "planned_case_count": execution["stages"][0]["planned_case_count"],
        "execution_status": "closed",
        "stop_reason": "budget",
        "reason_code": "budget_stop",
        "not_run_reason": None,
        "stop_receipt_digest": exchanges.digest("stop", "same_batch"),
        "stage_artifact_digest": exchanges.digest("artifact", "same_batch"),
        "stage_build": stage_build,
        "authenticated_repeat_count": 0,
        "exported_row_count": 0,
        "stage_run_id": run_id,
        "stage_input_digest": exchanges.digest("input", "same_batch"),
    }
    for skipped in execution["stages"][1:]:
        skipped["not_run_reason"] = "earlier_stage_budget_stop"
    execution["claims"]["outcome_harness_binding"] = "not_applicable_no_evaluated_stages"
    exchanges.recount(execution, execution["stages"])
    documents[ROWS] = []
    documents[TRAJECTORY]["units"] = []
    documents[TRAJECTORY]["closed_stages"] = ["same_batch"]
    counts = documents[TRAJECTORY]["availability_counts"]
    counts.update(dict.fromkeys(counts, 0))
    return documents


@pytest.mark.parametrize("name", [SAME, BETTER])
@pytest.mark.parametrize("stage", exchanges.STAGES)
@pytest.mark.parametrize(
    "ending",
    [
        ("partial", "partial_stage", "earlier_stage_partial_stop"),
        ("budget", "budget_stop", "earlier_stage_budget_stop"),
        ("hard_failure", "hard_failure", "earlier_stage_hard_failure"),
    ],
)
def test_closed_stage_reason_code(
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    name: str,
    stage: str,
    ending: tuple[str, str, str],
) -> None:
    stop, code, skipped = ending
    documents = _closed(name, stage)
    stages = documents[EXECUTION]["stages"]
    index = exchanges.STAGES.index(stage)
    stages[index].update(stop_reason=stop, reason_code=code)
    for later in stages[index + 1 :]:
        later["not_run_reason"] = skipped
    status, answer = _run(capsys, _write(documents, tmp_path / "valid"))
    assert (status, answer["status"], answer["recomputed"]["notices"]) == (
        0,
        "passed",
        ["order_not_kept"],
    )
    for wrong in sorted({"partial_stage", "budget_stop", "hard_failure"} - {code}):
        stages[index]["reason_code"] = wrong
        root = _write(documents, tmp_path / wrong)
        _stage_mismatch(
            capsys, root, f"execution/stages/{index}/reason_code", wrong, code, "stop_reason"
        )


def _stage_mismatch(
    capsys: pytest.CaptureFixture[str],
    root: Path,
    field: str,
    recorded: object,
    expected: object,
    explanation: str,
) -> None:
    code, answer = _run(capsys, root)
    assert (code, answer["status"], answer["reasons"]) == (0, "failed", ["record_plan_mismatch"])
    assert (answer["conclusion"], answer["conclusion_reason"]) == ("rejected", "check_failed")
    assert answer["recomputed"] is None
    assert _row_of(answer) == {"field": field, "recorded": recorded, "calculated": expected}
    lines = _human(capsys, root)
    assert any(field in line and explanation in line for line in lines)


@pytest.mark.parametrize("name", [SAME, BETTER])
@pytest.mark.parametrize("stage", ["same_batch", "held_in"])
@pytest.mark.parametrize("order", [False, True])
def test_mixed_order_without_evaluation(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, name: str, stage: str, order: bool
) -> None:
    documents = _closed(name, stage, order)
    assert documents[RESULT]["notices"] == ([] if order else ["order_not_kept"])
    _stage_mismatch(
        capsys,
        _write(documents, tmp_path / "exchange"),
        "execution/comparison/mixed_order_kept",
        order,
        None,
        "neither held_in nor held_out was evaluated",
    )


@pytest.mark.parametrize("name", [SAME, BETTER])
@pytest.mark.parametrize("order", [None, False, True])
@pytest.mark.parametrize("both", [False, True])
def test_mixed_order_with_only_blank_outcomes(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, name: str, order: bool | None, both: bool
) -> None:
    given = copy.deepcopy(SAMPLES[name]["input"])
    given["mixed_order_kept"] = order
    for stage in given["stages"].values():
        stage["outcomes"] = []
    if not both:
        given["stages"]["held_out"] = {"status": "not_run", "planned_cases": 30}
    given = REFERENCE.marked(given, TABLES)
    documents = exchanges.build(REFERENCE, given, repeats=2, tables=TABLES)
    code, answer = _run(capsys, _write(documents, tmp_path / "exchange"))
    assert (code, answer["status"]) == (0, "passed")


@pytest.mark.parametrize(
    "name", ["stages-better-held-in-not-run", "stages-not-worse-held-in-not-run"]
)
def test_null_order_when_only_same_batch_was_evaluated(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, name: str
) -> None:
    given = SAMPLES[name]["input"] | {"mixed_order_kept": None}
    documents = exchanges.build(REFERENCE, given, tables=TABLES)
    code, answer = _run(capsys, _write(documents, tmp_path / "exchange"))
    assert (code, answer["status"]) == (0, "passed")
    assert answer["recomputed"]["notices"] == ["order_not_kept"]


@pytest.mark.parametrize(
    ("stage", "status"),
    [
        *((stage, "evaluated") for stage in exchanges.STAGES),
        *((stage, "closed") for stage in exchanges.STAGES),
        ("held_in", "not_run"),
        ("held_out", "not_run"),
    ],
)
def test_planned_case_limit_applies_in_each_stage_state(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, stage: str, status: str
) -> None:
    if status == "evaluated":
        documents = _documents(BETTER)
    else:
        documents = _closed(BETTER, stage if status == "closed" else "same_batch")
    execution = documents[EXECUTION]
    target = execution["stages"][exchanges.STAGES.index(stage)]
    assert target["execution_status"] == status
    limit = 10_000
    # An evaluated stage would need 20,000 rows at the limit, above the exchange row cap.
    counts = (limit + 1,) if status == "evaluated" else (limit, limit + 1)
    for count in counts:
        target["planned_case_count"] = count
        exchanges.recount(execution, execution["stages"])
        code, answer = _run(capsys, _write(documents, tmp_path / str(count)))
        if count == limit:
            assert (code, answer["status"]) == (0, "passed")
        else:
            assert (code, answer) == (2, "RECORD_TOO_LARGE")
            hint = _hint(capsys, tmp_path / str(count), answer)
            assert "planned_case_count" in hint and "10000" in hint


def test_empty_trajectory_units_valid_zero_row_and_tampered(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """Empty trajectory units work for a 0-row closed exchange and fail when tampered."""
    documents = _closed(SAME, "same_batch")
    root = _write(documents, tmp_path / "zero-units")
    code, answer = _run(capsys, root)
    assert (code, answer["status"], answer["reasons"], answer["differences"]) == (
        0,
        "passed",
        [],
        [],
    )
    assert answer["recomputed"] == {
        "result": "not_available",
        "reason": "stage_not_evaluated",
        "stage": "held_in",
        "notices": ["order_not_kept"],
    }
    assert (answer["conclusion"], answer["conclusion_reason"]) == (
        "rejected",
        "result_not_accepted",
    )
    lines = _human(capsys, root)
    assert lines[1] == "No comparison stage was evaluated."
    assert any("Evaluated units: 0." in line for line in lines)
    assert not any("Time limits:" in line for line in lines)

    # (2) Tampered empty trajectory units when evaluated rows exist.
    tampered = _documents()
    tampered[TRAJECTORY]["units"] = []
    root = _write(tampered, tmp_path / "tampered-empty-units")
    code, answer = _run(capsys, root)
    assert (code, answer["status"], answer["reasons"], answer["recomputed"]) == (
        0,
        "failed",
        ["record_plan_mismatch"],
        None,
    )
    assert (answer["conclusion"], answer["conclusion_reason"]) == ("rejected", "check_failed")
    lines = _human(capsys, root)
    assert lines[1] == "Comparison details are unavailable."
    assert "Calculated by eosa: not available" in lines


def test_many_empty_subdirectories_are_too_large(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """Nested empty subdirectories cannot bypass the file-count limit."""
    root = _write(_documents(), tmp_path / "exchange")
    for parent in range(10):
        for child in range(8):
            (root / f"d{parent}" / f"e{child}").mkdir(parents=True)
    assert _run(capsys, root) == (2, "RECORD_TOO_LARGE")


def test_a_mark_that_eosa_only_reads_can_hide_a_change(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """A limit that the document names: only the hash of the manifest finds this change."""

    def change(documents: Documents) -> None:
        documents[EXECUTION]["comparison"]["stages"]["held_out"]["other_claims_passed"] = True
        documents[RESULT]["other_claims_passed"]["held_out"] = True

    name = "stages-not-worse-critical-failure-in-held-out"
    sealed = exchanges.seal(_documents(name), SCHEMA_BYTES)
    _, answer = _changed(capsys, tmp_path, change, name)
    assert answer["conclusion"] == "human_review_required"
    pin = ("--expected-manifest-sha256", exchanges.sha256(sealed[MANIFEST]))
    _, answer = _run(capsys, tmp_path / "exchange", *pin)
    assert (answer["conclusion"], answer["reasons"]) == ("rejected", ["record_pin_mismatch"])


@pytest.mark.parametrize("pinned", [False, True], ids=["not_given", "matched"])
def test_the_text_for_a_tie_shows_the_locked_question_and_manifest_reference(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, pinned: bool
) -> None:
    root = _write(_documents(), tmp_path / "exchange")
    sha256 = exchanges.sha256((root / MANIFEST).read_bytes())
    flag = "--expected-manifest-sha256"
    lines = _human(capsys, root, *((flag, sha256) if pinned else ()))
    assert lines[0].startswith("A person must review the change.")
    assert lines[1:3] == [
        "held_out. Time limits: new version 0, old version 0.",
        "held_in. Time limits: new version 0, old version 0.",
    ]
    assert lines[3] == (
        "Question: did it not get worse? Margin: 20 percentage points. "
        "Worse from: 5 percentage points. Stage: held_out. "
        "Planned cases: 30. Rule: single cases (30 units). One means: pass. "
        "Error per direction: 0.05."
    )
    assert lines[4] == "A missing outcome counts against the new version."
    assert "Comparison rule: goppi_eosa.comparison_question.v1." in lines
    reference = "matched" if pinned else "not_given"
    manifest = lines.index(f"Manifest: {sha256} ({reference})")
    if pinned:
        assert not any(flag in line for line in lines)
    else:
        assert "another consistent exchange can still pass" in lines[manifest + 1]
        assert "separately kept SHA-256 of the outer manifest.json" in lines[manifest + 2]
        assert flag in lines[manifest + 2]


def test_the_text_names_the_stage_of_the_recorded_critical_failure(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    name = "stages-not-worse-critical-failure-in-held-out"
    lines = _human(capsys, _write(_documents(name), tmp_path / "exchange"))
    assert lines[0].startswith("Rejected.")
    assert lines[1] == "held_out. Goppi recorded a critical failure."
    assert lines[2] == "held_out. Time limits: new version 0, old version 0."
    assert not any("held_in. Goppi recorded a critical failure." in line for line in lines)


@pytest.mark.parametrize(
    ("reason", "stops"),
    [
        ("agent_timeout", "Time limits: new version 0, old version 1."),
        (
            "agent_answer",
            "Time limits: new version 0, old version 0. No usable answer: old version 1.",
        ),
    ],
)
def test_the_text_explains_stopped_baseline_dependence(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, reason: str, stops: str
) -> None:
    name = "stages-better-held-out-by-a-stop"
    source = copy.deepcopy(SAMPLES[name]["input"])
    source["stages"]["held_out"]["outcomes"][0]["baseline"] = reason
    documents = exchanges.build(REFERENCE, source, tables=TABLES)
    lines = _human(capsys, _write(documents, tmp_path / "exchange"))
    assert lines[1:3] == [
        "held_in. Time limits: new version 0, old version 0.",
        f"held_out. {stops}",
    ]
    assert lines[3].startswith("Question: did it get better?")
    assert lines[4] == (
        "Required for held_in: 1 complete pair, an improvement, nothing about missing outcomes."
    )
    assert lines[6] == (
        "The result depends on cases on which the old version stopped. Run the test again."
    )


@pytest.mark.parametrize("independence", [True, None], ids=["declared", "undeclared"])
def test_the_text_shows_blanks_and_only_the_claims_that_could_be_evaluated(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, independence: bool | None
) -> None:
    name = "stages-better-completeness-held-out-not-run"
    source = copy.deepcopy(SAMPLES[name]["input"])
    source["minimum_pairs"] = 30
    source["independence_declared"] = independence
    if independence is None:
        source["stages"]["held_in"]["screen"]["other_claims_passed"] = False
    documents = exchanges.build(REFERENCE, source, tables=TABLES)
    lines = _human(capsys, _write(documents, tmp_path / "exchange"))
    failures = (
        ["held_in. Goppi recorded a critical failure."] if independence is None else [
            "held_in. Required screen claim did not pass: target_improvement.",
            "held_in. Required screen claim did not pass: data_completeness.",
        ]
    )
    first_setting = len(failures) + 3
    assert lines[1:first_setting] == [
        *failures,
        "held_in. Time limits: new version 0, old version 0.",
        "held_in. Missing outcomes: new version 1 (infra).",
    ]
    assert lines[first_setting].startswith("Question: did it get better?")
    assert "at most 3 percent of cases with a missing outcome" in lines[first_setting + 1]
    assert not any("held_out. Time limits:" in line for line in lines)


@pytest.mark.parametrize(
    ("name", "stages"),
    [(BETTER, ("held_in", "held_out")), ("stages-better-held-out-closed", ("held_in",))],
)
def test_the_text_only_counts_evaluated_stages(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, name: str, stages: tuple[str, ...]
) -> None:
    lines = _human(capsys, _write(_documents(name), tmp_path / "exchange"))
    assert [line for line in lines if "Time limits:" in line] == [
        f"{stage}. Time limits: new version 0, old version 0." for stage in stages
    ]


def test_the_text_names_each_sealed_stop_and_blank_reason_by_arm(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    source = copy.deepcopy(SAMPLES[BETTER]["input"])
    source["stages"]["held_out"]["outcomes"] = [
        {"candidate": candidate, "baseline": baseline, "cases": cases}
        for candidate, baseline, cases in (
            ("agent_timeout", "agent_timeout", 1),
            ("agent_answer", "agent_build", 1),
            ("agent_budget", "pass", 1),
            ("infra", "verifier_infra", 1),
            ("exhausted_retries", "not_started", 1),
            ("abstained", "unplanned_image", 1),
            ("pass", "pass", 24),
        )
    ]
    documents = exchanges.build(REFERENCE, source, tables=TABLES)
    lines = _human(capsys, _write(documents, tmp_path / "exchange"))
    assert (
        "held_out. Time limits: new version 1, old version 1. "
        "No usable answer: new version 1. "
        "Budget limits: new version 1. Failed builds: old version 1."
    ) in lines
    assert (
        "held_out. Missing outcomes: new version 1 (abstained), 1 (exhausted_retries), 1 (infra); "
        "old version 1 (not_started), 1 (unplanned_image), 1 (verifier_infra)."
    ) in lines


@pytest.mark.parametrize(
    ("name", "repeats", "excluded"),
    [
        (SAME, 1, ()),
        (SAME, 2, ("held_out", "held_in")),
        ("stages-better-held-out-closed", 2, ("held_in",)),
    ],
)
def test_repeat_counts_only_appear_in_the_human_view_for_evaluated_stages(
    capsys: pytest.CaptureFixture[str], tmp_path: Path,
    name: str, repeats: int, excluded: tuple[str, ...],
) -> None:
    documents = _documents(name, repeats)
    members = exchanges.seal(documents, SCHEMA_BYTES)
    root = exchanges.write(members, tmp_path / "exchange")
    lines = _human(capsys, root)
    assert [line for line in lines if "Results of other repeats" in line] == [
        f"{stage}. Results of other repeats that are not used: 60." for stage in excluded
    ]
    recorded = documents[RESULT]
    result = {key: recorded[key] for key in ("result", "reason", "stage")}
    expected = {
        "schema": "eosa.result_check.v1",
        "checker": {"name": "eosa", "version": version("eosa")},
        "status": "passed", "reasons": [], "differences": [],
        "goppi": {**result, "version": recorded["producer"]["version"]},
        "recomputed": {**result, "notices": recorded["notices"]},
        "conclusion": "human_review_required" if name == SAME else "rejected",
        "conclusion_reason": None if name == SAME else "result_not_accepted",
        "manifest": {"sha256": exchanges.sha256(members[MANIFEST]), "reference": "not_given"},
        "files": [
            {"path": path, "sha256": exchanges.sha256(members[path])} for path in exchanges.FILES
        ],
        "human_review": "required", "merge_authorized": False,
    }
    assert main(["check-result", "--exchange", str(root), "--json"]) == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    assert captured.out == json.dumps(expected, sort_keys=True, separators=(",", ":")) + "\n"


@pytest.mark.parametrize(
    ("name", "cause", "inconclusive"),
    [
        ("stages-better-held-out-worse-with-a-blank", "with missing outcomes counted", False),
        ("stages-not-worse-held-in-worse-with-a-blank", "with missing outcomes counted", True),
        ("stages-not-worse-held-out-worse-with-a-stop", "with stopped old-version outcomes", True),
    ],
)
def test_the_text_explains_a_decline_hidden_by_blanks_or_stops(
    capsys: pytest.CaptureFixture[str], tmp_path: Path,
    name: str, cause: str, inconclusive: bool,
) -> None:
    lines = _human(capsys, _write(_documents(name), tmp_path / "exchange"))
    assert any(line.startswith("A decline appears " + cause) for line in lines)
    assert ("The test does not answer the question." in lines) == inconclusive


def test_the_text_for_a_person_says_what_eosa_did_not_calculate(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    root = _write(_documents(), tmp_path / "exchange")
    text = "\n".join(_human(capsys, root))
    assert text.startswith("A person must review the change.")
    assert "Goppi recorded if the mixed order was kept" in text
    assert "eosa did not calculate these values." in text


NOT_KNOWN = (
    "The record does not show which model answered or which settings it used. So eosa cannot "
    "tell if they were the same for both versions."
)
MODEL = {"provider": "example-provider", "model": "example/model-1", "profile": "pi_1_8_0"}


def _with_runner(documents: Documents, **declared: str | None) -> Documents:
    """Declare a runner with a model, and give each unit a capture that names this model."""
    source, trajectory = documents[EXECUTION]["source"], documents[TRAJECTORY]
    runner = source["runner_declaration"]
    runner.update(declared)
    source["runner"]["profile"] = runner["profile"]
    if runner["profile"] != "pi_1_8_0":
        return documents
    trajectory["profile"] = "native_pi_1_8_lifecycle.v1"
    names = (
        "plan_digest", "execution_identity_digest", "evalset_digest", "split_policy_digest",
        "assignment_digest", "baseline_snapshot_digest", "candidate_snapshot_digest",
    )
    others = (
        "approved_draft_digest", "budget_policy_digest", "harness_identity_digest",
        "primary_policy_digest", "verifier_runtime_digest",
    )
    for number, unit in enumerate(trajectory["units"]):
        unit.update(
            source_availability="retained",
            unavailable_reason=None,
            capture_completeness="complete",
            capture_profile=trajectory["profile"],
            context={
                **{name: source[name] for name in names},
                **{name: exchanges.digest(name) for name in others},
                "config_digest": source["project_config_digest"],
                "declared_repeats": 1,
                "roster_count": unit["roster_count"],
                "roster_digest": unit["roster_digest"],
                "runner_base_identity_digest": source["runner"]["profile_identity_digest"],
                "runner_model": runner["model"],
                "runner_profile": runner["profile"],
                "verifier_profile_identity_digest": source["verifier"]["profile_identity_digest"],
            },
        )
        for place, case in enumerate(unit["cases"]):
            name = f"{number}-{place}"
            case["spans"] = [{"kind": "llm", "span_id": exchanges.sha256(name.encode())}]
            case["verifier_observation"] = {
                "attempt_id": exchanges.sha256(f"attempt-{name}".encode()),
                "case_id": case["row_key"]["case_id"],
                "expected_public_identity_digest": exchanges.digest("expected", name),
                "receipt_identity_digest": exchanges.digest("receipt", name),
                "status": "observed",
            }
    counts = trajectory["availability_counts"]
    counts.update(unsupported=0, retained=counts["total"])
    return documents


@pytest.mark.parametrize(
    ("declared", "shown"),
    [
        (
            {**MODEL, "thinking_level": "high", "thinking_level_source": "plan"},
            'Provider: "example-provider". Model: "example/model-1". '
            'Thinking level: "high", from the plan.',
        ),
        (
            {**MODEL, "thinking_level": "none", "thinking_level_source": "plan"},
            'Provider: "example-provider". Model: "example/model-1". '
            'Thinking level: "none", from the plan.',
        ),
        (
            {**MODEL, "thinking_level": "max", "thinking_level_source": "runner_default"},
            'Provider: "example-provider". Model: "example/model-1". '
            'Thinking level: "max", the default of Goppi because the plan has no level.',
        ),
        (
            {**MODEL, "thinking_level": None, "thinking_level_source": "not_sent"},
            'Provider: "example-provider". Model: "example/model-1". '
            "Thinking level: Goppi sent no level, and the model can still reason by default.",
        ),
        (
            {
                "provider": "claude_code",
                "model": "example-model-1",
                "profile": "claude_code_2_1_341_native",
            },
            'Provider: "claude_code". Model: "example-model-1". Thinking level: not recorded.',
        ),
    ],
    ids=["plan", "plan_none", "runner_default", "not_sent", "not_recorded"],
)
def test_the_text_gives_the_declared_runner_and_not_that_the_models_were_the_same(
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    declared: dict[str, str | None],
    shown: str,
) -> None:
    root = _write(_with_runner(_documents(), **declared), tmp_path / "exchange")
    lines = _human(capsys, root)
    assert "Check: passed" in lines
    assert lines[-3:-1] == [f"Goppi declared one runner for both versions. {shown}", NOT_KNOWN]
    code, answer = _run(capsys, root)
    assert (code, answer["conclusion"]) == (0, "human_review_required")
    assert "example" not in json.dumps(answer)


def test_the_text_says_that_a_runner_calls_no_model(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    lines = _human(capsys, _write(_documents(), tmp_path / "exchange"))
    assert lines[-2] == "The runner that Goppi declared for both versions calls no model."
    assert NOT_KNOWN not in lines


@pytest.mark.parametrize("fault", ["result", "newline", "escape", "other_model", "pin"])
def test_the_text_of_a_failed_check_does_not_give_the_declared_runner(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, fault: str
) -> None:
    text = {"newline": "m\nCheck: passed", "escape": "m\x1b[2J"}.get(fault, "example/model-1")
    declared = {**MODEL, "model": text, "thinking_level": "high", "thinking_level_source": "plan"}
    documents = _with_runner(_documents(), **declared)
    if fault == "result":
        documents[RESULT]["result"] = "better"
    if fault == "other_model":
        documents[TRAJECTORY]["units"][-1]["context"]["runner_model"] = "example/model-2"
    root = _write(documents, tmp_path / "exchange")
    pin = ("--expected-manifest-sha256", "0" * 64) if fault == "pin" else ()
    lines = _human(capsys, root, *pin)
    assert "Check: failed" in lines
    assert "Check: passed" not in lines
    assert not any("declared" in line or "\x1b" in line for line in lines)


def test_the_declared_names_are_escaped_as_the_other_values_are() -> None:
    """The check refuses such a name. The text must be safe also without the check."""
    name = "m\nCheck: passed\x1b[2J\u202e"
    line, _ = declared_runner(
        {"provider": name, "model": name, "thinking_level": name, "thinking_level_source": "plan"}
    )
    assert line.isprintable()
    assert line.count(json.dumps(name)) == len(("provider", "model", "thinking_level"))


def test_the_capabilities_name_the_format_and_the_answer(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["capabilities", "--schema-version", "v2", "--json"]) == 0
    commands = json.loads(capsys.readouterr().out)["commands"]
    (row,) = [item for item in commands if item["command"] == "check-result"]
    assert [(item["input_schemas"], item["output_schemas"]) for item in row["profiles"]] == [
        (["goppi.paired_run_exchange.manifest.v2"], ["eosa.result_check.v1"])
    ]


def test_the_check_needs_no_goppi(tmp_path: Path) -> None:
    """Run it as a process that can find no other program, and compare the version."""
    root = _write(_documents(), tmp_path / "exchange")
    empty = tmp_path / "empty"
    empty.mkdir()
    environment = {"PATH": str(empty), "HOME": str(empty)}
    if "SYSTEMROOT" in os.environ:
        environment["SYSTEMROOT"] = os.environ["SYSTEMROOT"]
    before = {path: path.read_bytes() for path in root.rglob("*") if path.is_file()}

    def run(*arguments: str) -> str:
        done = subprocess.run(
            [sys.executable, "-I", "-m", "eosa.cli.main", *arguments],
            cwd=empty,
            env=environment,
            capture_output=True,
            text=True,
            check=True,
            timeout=60,
        )
        return done.stdout

    answer = json.loads(run("check-result", "--exchange", str(root), "--json"))
    assert answer["conclusion"] == "human_review_required"
    assert run("--version").split()[1] == answer["checker"]["version"]
    assert not list(empty.iterdir())
    assert {path: path.read_bytes() for path in root.rglob("*") if path.is_file()} == before
