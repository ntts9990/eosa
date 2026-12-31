"""Version 9 of the ledger: one input for each result, and each count follows from the outcomes."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, cast

import pytest
from _comparison_inputs import (
    Document,
    declaration,
    groups_of,
    ledger_arguments,
    make_ledger,
    make_results,
    paired_input,
    refusal,
    result,
    write,
)
from eosa_core.canonical import content_digest
from jsonschema.exceptions import ValidationError

from eosa.cli.local_json import Validator
from eosa.instrument.evidence.statistics_selection import parse_declaration
from eosa.instrument.evidence.statistics_synthesis import StatisticsLedgerError, check_ledger
from eosa.instrument.ingest.schema import packaged_validator

MIXED = [
    ("pass", "pass"), ("pass", "fail"), ("fail", "pass"), ("fail", "fail"), ("pass", "pass"),
    ("agent_build", "unplanned_image"), ("agent_timeout", "infra"), ("pass", "agent_timeout"),
]
SIZES = [3, 3, 2]
FORMS = pytest.mark.parametrize("sizes", [None, SIZES], ids=["cases", "groups"])
SAFE_MAX = 9007199254740991


def _rate_input(one_means: str) -> Document:
    names = {"pass": "no_bad_event", "fail": "bad_event"} if one_means == "bad_event" else {}
    pairs = [(names.get(old, old), names.get(new, new)) for old, new in MIXED]
    return paired_input(pairs, one_means)


def _policy(path: Path, one_means: str = "pass") -> Path:
    return write(path, {
        "schema": "statistics_synthesis_policy.v4", "one_means": one_means,
        "compare_versions": None if one_means == "bad_event" else {
            "harm_margin": "0.1", "missing_outcomes": "count_against_candidate",
        },
        "violation_rate": {"max_violations": 2, "blanks": "person_decides"},
    })


def _read(path: Path) -> Document:
    return json.loads(path.read_text(encoding="utf-8"))


def _integral_floats(value: object) -> Any:
    if type(value) is int:
        return float(value)
    if isinstance(value, list):
        return [_integral_floats(item) for item in cast(list[object], value)]
    if isinstance(value, dict):
        mapping = cast(dict[str, object], value)
        return {name: _integral_floats(item) for name, item in mapping.items()}
    return value


def _code(ledger: Document) -> str | None:
    try:
        check_ledger(ledger, parse_declaration(ledger["declaration"]["document"]))
    except StatisticsLedgerError as exc:
        return exc.code
    return None


@FORMS
def test_the_ledger_says_what_the_input_said(tmp_path: Path, sizes: list[int] | None) -> None:
    ledger = _read(make_ledger(tmp_path, paired_input(MIXED), sizes))
    assert ledger["schema"] == "statistics_ledger.v9"
    assert ledger["paired_input"]["one_means"] == "pass"
    assert [entry["state"] for entry in ledger["entries"]] == ["recorded"] * 3
    assert _code(ledger) is None


@pytest.mark.parametrize("left", ["paired", "bounds", "rare"])
def test_each_result_alone_gives_version_9(tmp_path: Path, left: str) -> None:
    others = [name for name in ("paired", "bounds", "rare") if name != left]
    ledger = _read(make_ledger(tmp_path, paired_input(MIXED), leave_out=others))
    assert ledger["schema"] == "statistics_ledger.v9"
    assert _code(ledger) is None


def _set(document: Document, path: str, value: object) -> None:
    *parts, last = path.split("/")
    holder: Any = document
    for part in parts:
        holder = holder[int(part) if part.isdigit() else part]
    assert holder[last] != value
    holder[last] = value


EDITS: dict[str, tuple[str, str, object]] = {
    "paired: a transition": ("paired", "result/transitions/pass_fail", 2),
    "paired: a reason": ("paired", "result/unavailable_by_reason/0/count", 2),
    "paired: an outcome": ("paired", "result/outcomes/units/0/outcomes/0/candidate", "infra"),
    "bounds: the smallest difference": ("bounds", "bounds/lower_numerator", -4),
    "limit: a time limit is a blank": ("rare", "counts/baseline/blanks", 1),
}
# An older check can see the edit before the check of the outcomes.
MISMATCHES = {
    "RESULT_OUTCOMES_MISMATCH", "RESULT_BLANKS_MISMATCH", "PAIRED_COUNTS_MISMATCH",
    "DECLARATION_COUNTS_MISMATCH", "RESULT_COUNTS_MISMATCH",
}


@FORMS
@pytest.mark.parametrize("name", EDITS)
def test_an_edited_count_is_refused(
    tmp_path: Path, name: str, sizes: list[int] | None
) -> None:
    """Edit one result in a finished ledger, and give the entry its new digest."""
    which, path, value = EDITS[name]
    if sizes is not None and path.split("/")[1] in ("transitions", "unavailable_by_reason"):
        path, value = "result/counts/complete_cases", 4
    ledger = _read(make_ledger(tmp_path, paired_input(MIXED), sizes))
    edited = copy.deepcopy(ledger)
    index = ["paired", "bounds", "rare"].index(which)
    order = {entry["command"]: entry for entry in edited["entries"]}
    entry = order[["statistics-paired", "statistics-bounds", "statistics-rare"][index]]
    _set(entry["result"], path, value)
    entry["result_digest"] = content_digest(entry["result"])
    assert _code(edited) in MISMATCHES


def test_a_moved_failure_that_agrees_with_itself_is_refused(tmp_path: Path) -> None:
    """The limit alone is consistent. Only the outcomes show that a failure is not there."""
    ledger = _read(make_ledger(tmp_path, paired_input([("pass", "fail"), ("pass", "pass")] * 4)))
    other = _read(make_ledger(tmp_path, paired_input([("pass", "pass"), ("pass", "pass")] * 4)))
    index = [entry["command"] for entry in ledger["entries"]].index("statistics-rare")
    entry = copy.deepcopy(other["entries"][index])
    entry["result"]["source"] = ledger["entries"][index]["result"]["source"]
    entry["input_identity"] = ledger["entries"][index]["input_identity"]
    entry["result_digest"] = content_digest(entry["result"])
    ledger["entries"][index] = entry
    assert _code(ledger) in MISMATCHES


def test_the_stated_facts_cannot_change(tmp_path: Path) -> None:
    ledger = _read(make_ledger(tmp_path, paired_input(MIXED)))
    for name, value in (("one_means", "bad_event"), ("source", "external")):
        edited = copy.deepcopy(ledger)
        edited["paired_input"][name] = value
        assert _code(edited) == "LEDGER_PAIRED_INPUT_MISMATCH"
        for entry in edited["entries"]:
            entry["result"]["paired_input"][name] = value
            entry["result_digest"] = content_digest(entry["result"])
            if entry is not edited["entries"][-1]:
                assert _code(edited) == "RESULT_PAIRED_INPUTS_MISMATCH"
        # Only the change of the source of each result can stay without a contradiction.
        assert (_code(edited) is None) is (name == "source")
    old = copy.deepcopy(ledger)
    del old["paired_input"]
    old["schema"] = "statistics_ledger.v6"
    assert _code(old) == "LEDGER_PAIRED_INPUT_MISMATCH"


def test_results_of_the_two_versions_do_not_mix(tmp_path: Path) -> None:
    document = paired_input([("pass", "pass"), ("pass", "fail")] * 4)
    results = make_results(tmp_path, document)
    old = document | {"schema": "goppi_eosa.paired_binary_common_input.v1"}
    for name in ("one_means", "mixed_order_kept", "source"):
        del old[name]
    old["cases"] = [
        {"case_id": case["case_id"]} | {
            arm: {key: value for key, value in case[arm].items() if key != "run"}
            for arm in ("baseline", "candidate")
        }
        for case in document["cases"]
    ]
    bounds = result("bounds", "--input", write(tmp_path / "old.json", old))
    bounds["source"]["identity"] = _read(results["bounds"])["source"]["identity"]
    write(results["bounds"], bounds)
    declared = write(tmp_path / "declaration.json", declaration(document))
    error = refusal("ledger", *ledger_arguments(declared, results))
    assert error["reason"] == "RESULT_PAIRED_INPUTS_MISMATCH"


def test_a_test_in_which_each_candidate_stopped_has_an_entry(tmp_path: Path) -> None:
    """The decision table refuses the method. The comparison still needs the outcomes."""
    document = paired_input([("pass", "agent_timeout")] * 20)
    ledger = _read(make_ledger(tmp_path, document, counted=True))
    rules = {entry["rule"]: entry["state"] for entry in ledger["entries"]}
    assert rules["compare_versions.paired_common.v1"] == "recorded"
    assert _code(ledger) is None
    goals: list[Document] = ledger["selection"]["goals"]
    assert [row["codes"] for goal in goals for row in goal["refused"]] == [["INSUFFICIENT_PAIRS"]]


def test_only_the_outcomes_show_groups_that_were_mixed(tmp_path: Path) -> None:
    """Each count of the cases stays the same, but the failures are in other groups."""
    ledger = _read(make_ledger(tmp_path, paired_input([("pass", "fail"), ("pass", "pass")] * 4),
                               [2, 2, 2, 2]))
    edited = copy.deepcopy(ledger)
    entry = next(row for row in edited["entries"] if row["command"] == "statistics-paired")
    entry["result"]["result"]["outcomes"]["units"] = [
        {"count": 2, "planned_cases": 2, "outcomes": [
            {"baseline": "pass", "candidate": outcome, "cases": 2}
        ]}
        for outcome in ("fail", "pass")
    ]
    entry["result_digest"] = content_digest(entry["result"])
    assert _code(edited) == "RESULT_OUTCOMES_MISMATCH"


@FORMS
def test_integral_float_fields_compute_assemble_and_synthesize(
    tmp_path: Path, sizes: list[int] | None
) -> None:
    """JSON Schema accepts 1.0 as an integer; assembling and reading a ledger must too."""
    document = _integral_floats(paired_input(MIXED))
    results = make_results(tmp_path, document, sizes)
    paired_policy = tmp_path / "policy.json"
    paired_args = ["--input", str(tmp_path / "input.json")]
    if sizes is not None:
        paired_args += ["--groups", str(tmp_path / "groups.json")]
    paired = result("paired", *paired_args, "--policy", write(
        paired_policy, _integral_floats(_read(paired_policy)),
    ))
    write(results["paired"], paired)
    for path in results.values():
        write(path, _integral_floats(_read(path)))
    declared = write(
        tmp_path / "declaration.json",
        declaration(document, groups=None if sizes is None else len(sizes)),
    )
    ledger_doc = result("ledger", *ledger_arguments(declared, results))
    assert ledger_doc["schema"] == "statistics_ledger.v9"
    saved = _integral_floats(ledger_doc)
    saved["declaration"] = ledger_doc["declaration"]
    ledger_path = write(tmp_path / "saved-float-ledger.json", saved)
    policy = _policy(tmp_path / "synthesis-policy.json")
    write(policy, _integral_floats(_read(policy)))
    synthesis = result("ledger", "--ledger", ledger_path, "--policy", policy)
    assert synthesis["schema"] == "statistics_synthesis.v7"


@FORMS
def test_saved_repeat_exclusion_accepts_integral_float(
    tmp_path: Path, sizes: list[int] | None
) -> None:
    ledger_path = make_ledger(tmp_path, paired_input(MIXED), sizes)
    ledger = _read(ledger_path)
    paired = next(row for row in ledger["entries"] if row["command"] == "statistics-paired")
    paired["result"]["result"]["counts"]["additional_repeat_slots_excluded"] = 0.0
    assert content_digest(paired["result"]) == paired["result_digest"]
    policy = _policy(tmp_path / "policy.json")
    before = result("ledger", "--ledger", ledger_path, "--policy", policy)
    after = result("ledger", "--ledger", write(ledger_path, ledger), "--policy", policy)
    assert before["goals"] == after["goals"]


@pytest.mark.parametrize("numeric", (int, float), ids=("integer", "integral-float"))
def test_grouped_repeat_exclusion_obeys_safe_integer_limit(
    tmp_path: Path, numeric: type[int] | type[float]
) -> None:
    document = paired_input(MIXED)
    results = make_results(tmp_path, document, SIZES)
    declared = write(tmp_path / "declared.json", declaration(document, groups=len(SIZES)))
    policy = _policy(tmp_path / "policy.json")
    args = ledger_arguments(declared, results)
    paired = _read(results["paired"])
    counts = paired["result"]["counts"]
    counts["additional_repeat_slots_excluded"] = numeric(SAFE_MAX)
    write(results["paired"], paired)
    ledger_path = write(tmp_path / "ledger.json", result("ledger", *args))
    synthesis = result("ledger", "--ledger", ledger_path, "--policy", policy)
    assert synthesis["goals"][0]["comparison"]["other_repeats"] == SAFE_MAX

    counts["additional_repeat_slots_excluded"] = numeric(SAFE_MAX + 1)
    write(results["paired"], paired)
    error = refusal("ledger", *args)
    assert (error["code"], error["reason"], error["location"]) == (
        "INVALID_INPUT", "SCHEMA_VALIDATION_FAILED", "/result/0",
    )
    validator = cast(Validator, packaged_validator(paired["result"]["schema"]))
    with pytest.raises(ValidationError, match="maximum"):
        validator.validate(paired["result"])

    ledger = _read(ledger_path)
    entry = next(row for row in ledger["entries"] if row["command"] == "statistics-paired")
    entry["result"] = paired
    entry["result_digest"] = content_digest(paired)
    assert _code(ledger) in {"OUTCOMES_NOT_THE_PLANNED_CASES", "RESULT_OUTCOMES_MISMATCH"}
    error = refusal("ledger", "--ledger", write(ledger_path, ledger), "--policy", policy)
    assert (error["code"], error["reason"], error["location"]) == (
        "INVALID_INPUT", "SCHEMA_VALIDATION_FAILED", "/ledger",
    )


@FORMS
@pytest.mark.parametrize("one_means,polarity", (("pass", 0.0), ("bad_event", 1.0)))
def test_ledger_accepts_integral_float_rate_result_policy(
    tmp_path: Path, sizes: list[int] | None, one_means: str, polarity: float
) -> None:
    document = _rate_input(one_means)
    results = make_results(tmp_path, document, sizes)
    declared = write(tmp_path / "declared.json", declaration(
        document, groups=None if sizes is None else len(sizes)
    ))
    rare = _read(results["rare"])
    rare["policy"]["violation_value"] = polarity
    write(results["rare"], rare)
    assembled = result("ledger", *ledger_arguments(declared, results))
    policy = _policy(tmp_path / "policy.json", one_means)
    ledger_path = write(tmp_path / "ledger.json", assembled)
    synthesis = result("ledger", "--ledger", ledger_path, "--policy", policy)
    assert synthesis["schema"] == "statistics_synthesis.v7"
    entry = next(row for row in assembled["entries"] if row["command"] == "statistics-rare")
    for invalid in (True, False, 0.5):
        rare["policy"]["violation_value"] = invalid
        write(results["rare"], rare)
        error = refusal("ledger", *ledger_arguments(declared, results))
        assert (error["reason"], error["location"]) == ("SCHEMA_VALIDATION_FAILED", "/result/2")
        entry["result"] = rare
        entry["result_digest"] = content_digest(rare)
        error = refusal("ledger", "--ledger", write(ledger_path, assembled), "--policy", policy)
        assert (error["reason"], error["location"]) == ("SCHEMA_VALIDATION_FAILED", "/ledger")


@FORMS
@pytest.mark.parametrize("one_means,polarity", (("pass", 0.0), ("bad_event", 1.0)))
def test_rare_accepts_integral_float_policy_polarity(
    tmp_path: Path, sizes: list[int] | None, one_means: str, polarity: float
) -> None:
    document = _rate_input(one_means)
    source = write(tmp_path / "input.json", document)
    args: list[object] = ["--input", source]
    if sizes is not None:
        args += ["--groups", write(tmp_path / "groups.json", groups_of(document, source, sizes))]
    policy = {
        "schema": f"rare_violation_policy.v{1 if sizes is None else 2}",
        "arm": "candidate", "confidence": 0.95, "violation_value": polarity,
    } | (
        {"independent_units": True} if sizes is None else {
            "dependence": "clustered", "independent_clusters": True, "stratum": None,
        }
    )
    policy_path = tmp_path / "rare-policy.json"
    accepted = result("rare", *args, "--policy", write(policy_path, policy))
    assert type(accepted["policy"]["violation_value"]) is int
    assert accepted["policy"]["violation_value"] == polarity
    for invalid in (
        True, False, 0.5, -1, 2, SAFE_MAX + 1, float(SAFE_MAX + 1), float("nan"), float("inf"),
    ):
        error = refusal("rare", *args, "--policy", write(policy_path, policy | {
            "violation_value": invalid,
        }))
        assert error["reason"] in {"SCHEMA_VALIDATION_FAILED", "INVALID_JSON_INPUT"}
