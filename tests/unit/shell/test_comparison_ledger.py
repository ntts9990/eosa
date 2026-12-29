"""Version 9 of the ledger: one input for each result, and each count follows from the outcomes."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest
from _comparison_inputs import (
    Document,
    declaration,
    ledger_arguments,
    make_ledger,
    make_results,
    paired_input,
    refusal,
    result,
    write,
)
from eosa_core.canonical import content_digest

from eosa.instrument.evidence.statistics_selection import parse_declaration
from eosa.instrument.evidence.statistics_synthesis import StatisticsLedgerError, check_ledger

MIXED = [
    ("pass", "pass"), ("pass", "fail"), ("fail", "pass"), ("fail", "fail"), ("pass", "pass"),
    ("agent_build", "unplanned_image"), ("agent_timeout", "infra"), ("pass", "agent_timeout"),
]
SIZES = [3, 3, 2]
FORMS = pytest.mark.parametrize("sizes", [None, SIZES], ids=["cases", "groups"])


def _read(path: Path) -> Document:
    return json.loads(path.read_text(encoding="utf-8"))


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
def test_integral_float_outcome_counts_assemble_and_synthesize(
    tmp_path: Path, sizes: list[int] | None
) -> None:
    """JSON Schema accepts 1.0 as an integer; assembling and reading a ledger must too."""
    document = paired_input(MIXED)
    results = make_results(tmp_path, document, sizes)
    paired = _read(results["paired"])
    for unit in paired["result"]["outcomes"]["units"]:
        unit["count"] = float(unit["count"])
        unit["planned_cases"] = float(unit["planned_cases"])
        for cell in unit["outcomes"]:
            cell["cases"] = float(cell["cases"])
    write(results["paired"], paired)
    if sizes is not None:
        rare = _read(results["rare"])
        rare["policy"]["violation_value"] = float(rare["policy"]["violation_value"])
        write(results["rare"], rare)
    declared = write(
        tmp_path / "declaration.json",
        declaration(document, groups=None if sizes is None else len(sizes)),
    )
    ledger_doc = result("ledger", *ledger_arguments(declared, results))
    assert ledger_doc["schema"] == "statistics_ledger.v9"
    # Also verify reading a saved ledger whose embedded outcome counts are integral floats.
    saved = copy.deepcopy(ledger_doc)
    entry = next(row for row in saved["entries"] if row["command"] == "statistics-paired")
    for unit in entry["result"]["result"]["outcomes"]["units"]:
        unit["count"] = float(unit["count"])
        for cell in unit["outcomes"]:
            cell["cases"] = float(cell["cases"])
    entry["result_digest"] = content_digest(entry["result"])
    ledger_path = write(tmp_path / "saved-float-ledger.json", saved)
    policy = write(tmp_path / "policy.json", {
        "schema": "statistics_synthesis_policy.v4", "one_means": "pass",
        "compare_versions": {
            "harm_margin": "0.1", "missing_outcomes": "count_against_candidate",
        },
        "violation_rate": None,
    })
    synthesis = result("ledger", "--ledger", ledger_path, "--policy", policy)
    assert synthesis["schema"] == "statistics_synthesis.v7"
