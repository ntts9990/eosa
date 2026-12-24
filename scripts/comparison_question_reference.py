"""Write the shared samples of the comparison question.

This is a separate calculation from `docs/contract/COMPARISON_QUESTION_V1.md`. It uses the
Python standard library and the two reference scripts of the calculation rules. It does not
import eosa. Run it from the repository root:

    python scripts/comparison_question_reference.py > samples.json

A run takes less than one minute. The tables for thresholds that the samples of the paired
case rule already have come from that file, which is also the output of a reference script.
The committed file is `fixtures/conformance/comparison-question-v1/samples.json`.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Iterator
from decimal import Decimal, localcontext
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import paired_case_decision_reference as case_rule
import paired_decision_reference as group_rule

ROOT = Path(__file__).resolve().parent.parent
CASE_SAMPLES = ROOT / "fixtures/conformance/paired-case-decision-v1/samples.json"
ERROR = "0.05"
LARGEST_MARGIN = Decimal("0.2")
READINGS = ("blanks_for", "blanks_against", "strict")
RESULTS = {
    "improvement": ("better", "worse", "unchanged", "not_available"),
    "non_regression": ("not_worse", "worse", "inconclusive", "not_available"),
}

# The outcome table: (improvement, non_regression) for the baseline and for the candidate.
# One line for each outcome, so that a new decision changes one line.
CLASSES = {
    "pass": {"baseline": ("pass", "pass"), "candidate": ("pass", "pass")},
    "fail": {"baseline": ("fail", "fail"), "candidate": ("fail", "fail")},
    "agent_timeout": {"baseline": ("stopped", "stopped"), "candidate": ("fail", "fail")},
    "agent_budget": {"baseline": ("stopped", "stopped"), "candidate": ("fail", "fail")},
    "agent_build": {"baseline": ("stopped", "stopped"), "candidate": ("fail", "fail")},
    "agent_answer": {"baseline": ("stopped", "stopped"), "candidate": ("fail", "fail")},
    "unplanned_image": {"baseline": ("blank", "blank"), "candidate": ("blank", "blank")},
}
OTHER = "blank"
UNDECIDED = "asked"
ONLY_FAILED = ("agent_timeout", "agent_budget", "agent_build", "agent_answer")

type Slots = list[tuple[str, str, int]]
type Tables = dict[tuple[int, str], list[int]]


def slot_class(outcome: str, arm: str, question: str) -> str:
    row = CLASSES.get(outcome)
    return OTHER if row is None else row[arm][question == "non_regression"]


def slot_passes(kind: str, arm: str, reading: str) -> bool:
    """Follow the table of the readings."""
    if kind == "blank":
        return (arm == "candidate") == (reading == "blanks_for")
    if kind == "stopped":
        return reading == "strict"
    return kind == "pass"


def parse(text: str) -> tuple[str, str, int]:
    """Read `baseline>candidate*count`."""
    pair, _, count = text.partition("*")
    baseline, _, candidate = pair.partition(">")
    return baseline, candidate, int(count or 1)


class Evidence:
    """The outcomes of the planned units, with the calculation rule that they need."""

    def __init__(self, given: dict[str, Any], tables: Tables) -> None:
        self.tables, self.question = tables, given.get("question", "non_regression")
        self.error = given["error_per_direction"]
        # Each group: the number of equal groups, the planned cases, and the outcomes.
        self.groups: list[tuple[int, int, Slots]] = []
        for group in given.get("groups", [given | {"count": 1}]):
            rows = [(r["baseline"], r["candidate"], r["cases"]) for r in group["outcomes"]]
            silent = group["planned_cases"] - sum(row[2] for row in rows)
            if silent:
                rows.append(("no_record", "no_record", silent))
            self.groups.append((group["count"], group["planned_cases"], rows))
        self.grouped = any(size > 1 for _, size, _ in self.groups) and "groups" in given
        self.cases = sum(count * size for count, size, _ in self.groups)

    def slots(self) -> Iterator[tuple[str, str, int]]:
        for count, _, rows in self.groups:
            for baseline, candidate, cases in rows:
                yield "baseline", baseline, count * cases
                yield "candidate", candidate, count * cases

    def kinds(self, arm: str) -> dict[str, int]:
        found: dict[str, int] = {}
        for side, outcome, cases in self.slots():
            if side == arm:
                kind = slot_class(outcome, arm, self.question)
                found[kind] = found.get(kind, 0) + cases
        return found

    def changes(self, rows: Slots, reading: str, blanks: str | None) -> tuple[int, int]:
        def value(outcome: str, arm: str) -> bool:
            kind = slot_class(outcome, arm, self.question)
            return slot_passes(kind, arm, blanks if blanks and kind == "blank" else reading)

        improved = worsened = 0
        for baseline, candidate, cases in rows:
            before, after = value(baseline, "baseline"), value(candidate, "candidate")
            improved += cases * (after and not before)
            worsened += cases * (before and not after)
        return improved, worsened

    def counts(self, reading: str, blanks: str | None = None) -> tuple[int, int]:
        found = [(count, self.changes(rows, reading, blanks)) for count, _, rows in self.groups]
        return sum(n * c[0] for n, c in found), sum(n * c[1] for n, c in found)

    def exceeds(
        self, reading: str, threshold: str, blanks: str | None = None, exchanged: bool = False
    ) -> bool:
        if self.grouped:
            sign = -1 if exchanged else 1
            rows: list[group_rule.Row] = []
            for count, size, slots in self.groups:
                improved, worsened = self.changes(slots, reading, blanks)
                net = sign * (improved - worsened)
                rows.append((count, size, net, net))
            rule = group_rule.Rule(rows, float(self.error))
            return rule.bounds(rows)[0] >= Decimal(float(threshold))
        improved, worsened = self.counts(reading, blanks)
        if exchanged:
            improved, worsened = worsened, improved
        needed = self.table(threshold)
        return worsened < len(needed) and improved >= needed[worsened]

    def declines(self, reading: str, threshold: str) -> bool:
        return self.exceeds(reading, threshold, exchanged=True)

    def table(self, threshold: str) -> list[int]:
        key = (self.cases, threshold)
        if key not in self.tables:
            found = case_rule.smallest_improved(self.cases, Decimal(threshold), Decimal(ERROR))
            self.tables[key] = case_rule.required_improved(found)
        return self.tables[key]


def below(margin: str) -> str:
    """Give the threshold of "not worse". A margin of zero gives zero."""
    return "0" if margin == "0" else f"-{margin}"


def non_regression(given: dict[str, Any], seen: Evidence) -> tuple[str, str]:
    harm = given.get("harm_margin")
    decline = harm or given["improvement_threshold"]
    margin = harm or given["margin"]
    blanks = any(seen.kinds(arm).get("blank") for arm in ("baseline", "candidate"))
    if given["independence_declared"] is not True:
        return "not_available", "independence_not_declared"
    if seen.declines("blanks_for", decline):
        return "worse", "decline_confirmed"
    if blanks and given["missing_outcomes"] == "refuse":
        return "not_available", "missing_outcome_refused"
    return _without_decline(seen, decline, margin, "strict", None)


def _without_decline(
    seen: Evidence, decline: str, margin: str, strict: str, blanks: str | None
) -> tuple[str, str]:
    """Follow the lines 4 to 7. The last two values are different only for a notice."""

    def declines(reading: str) -> bool:
        return seen.exceeds(reading, decline, blanks, exchanged=True)

    if declines("blanks_against"):
        return "inconclusive", "decline_with_blanks_counted"
    if declines(strict):
        return "inconclusive", "decline_with_stopped_baseline_as_pass"
    if seen.exceeds(strict, below(margin), blanks):
        return "not_worse", "margin_met"
    return "inconclusive", "margin_not_met"


def improvement(  # noqa: PLR0911 - one return for each line of the contract table
    given: dict[str, Any], seen: Evidence
) -> tuple[str, str, bool]:
    limit = given["improvement_threshold"]
    blanks = any(seen.kinds(arm).get("blank") for arm in ("baseline", "candidate"))
    if given["independence_declared"] is not True:
        return "not_available", "independence_not_declared", False
    if seen.declines("blanks_for", limit):
        return "worse", "decline_confirmed", False
    if blanks and given["missing_outcomes"] == "refuse":
        return "not_available", "missing_outcome_refused", False
    if seen.exceeds("strict", limit):
        return "better", "improvement_met", False
    if not seen.exceeds("blanks_against", limit):
        return "unchanged", "improvement_not_met", False
    if given["mixed_order_kept"] is not True:
        return "not_available", "stopped_baseline_without_mixed_order", False
    return "better", "improvement_met", True


def expected(given: dict[str, Any], tables: Tables) -> dict[str, Any]:
    seen = Evidence(given, tables)
    notices: list[str] = []
    if seen.question == "improvement":
        result, reason, depends = improvement(given, seen)
        if depends:
            notices.append("depends_on_stopped_baseline")
    else:
        result, reason = non_regression(given, seen)
        decline = given.get("harm_margin") or given["improvement_threshold"]
        margin = given.get("harm_margin") or given["margin"]
        if result == "inconclusive":
            again = _without_decline(seen, decline, margin, "blanks_against", None)
            if again[0] == "not_worse":
                notices.append("blocked_by_stopped_baseline")
            filled = _without_decline(seen, decline, margin, "strict", "blanks_for")
            blanks = [seen.kinds(arm).get("blank", 0) for arm in ("baseline", "candidate")]
            if sum(blanks) and filled[0] == "not_worse":
                notices.append("blocked_by_blanks")
        passed = sum(n for arm, what, n in seen.slots() if (arm, what) == ("baseline", "pass"))
        if result == "not_worse" and passed <= Decimal(margin) * seen.cases:
            notices.append("weak_baseline")
    if given["source"] != "goppi" and any(what == "fail" for _, what, _ in seen.slots()):
        notices.append("failure_without_reason")
    if given["mixed_order_kept"] is not True:
        notices.append("order_not_kept")
    readings: dict[str, dict[str, int]] = {}
    for reading in READINGS:
        improved, worsened = seen.counts(reading)
        readings[reading] = {"improved": improved, "worsened": worsened}
    slots = {
        arm: {
            "agent_timeout": sum(
                n for side, what, n in seen.slots() if (side, what) == (arm, "agent_timeout")
            ),
            "other_failed_slots": sum(
                n for side, what, n in seen.slots() if side == arm and what in ONLY_FAILED[1:]
            ),
            "blanks": seen.kinds(arm).get("blank", 0),
        }
        for arm in ("baseline", "candidate")
    }
    return {
        "readings": readings,
        "slots": slots,
        "result": result,
        "reason": reason,
        "notices": notices,
    }


HARM = {
    "decline_confirmed": ("harm_established", "HARM_PAIRED_DIFFERENCE_BELOW_MARGIN", "reject"),
    "decline_with_blanks_counted": ("harm_with_blanks", "HARM_WITH_BLANKS_BELOW_MARGIN", "reject"),
    "missing_outcome_refused": ("undetermined", "MISSING_OUTCOME_REFUSED", "reject"),
    "margin_met": ("no_harm_found", None, "needs_human_review"),
    "decline_with_stopped_baseline_as_pass": (
        "undetermined",
        "STOPPED_BASELINE_CAN_HIDE_HARM",
        "needs_human_review",
    ),
    "margin_not_met": ("undetermined", "MARGIN_NOT_MET", "needs_human_review"),
    "independence_not_declared": ("undetermined", "PRECONDITION_FAILED", "needs_human_review"),
}


def _planned(cases: int, rows: tuple[str, ...]) -> dict[str, Any]:
    slots = [parse(row) for row in rows]
    return {
        "planned_cases": cases,
        "outcomes": [{"baseline": b, "candidate": c, "cases": n} for b, c, n in slots],
    }


def _base(source: str) -> dict[str, Any]:
    return {
        "one_means": "pass",
        "error_per_direction": ERROR,
        "missing_outcomes": "count_against_candidate",
        "independence_declared": True,
        "mixed_order_kept": True if source == "goppi" else None,
        "source": source,
    }


def not_worse(cases: int, *rows: str, **changes: Any) -> dict[str, Any]:
    locked = {"question": "non_regression", "improvement_threshold": "0.05", "margin": "0.2"}
    return _base("goppi") | locked | _planned(cases, rows) | changes


def better(cases: int, *rows: str, **changes: Any) -> dict[str, Any]:
    locked = {"question": "improvement", "improvement_threshold": "0.05"}
    return _base("goppi") | locked | _planned(cases, rows) | changes


def harm(cases: int, *rows: str, **changes: Any) -> dict[str, Any]:
    return _base("eosa") | {"harm_margin": "0.1"} | _planned(cases, rows) | changes


def grouped(given: dict[str, Any], *groups: tuple[int, int, str]) -> dict[str, Any]:
    """Replace the single cases by groups: a count, a size, and the outcomes."""
    rest = {k: v for k, v in given.items() if k not in ("planned_cases", "outcomes")}
    rows = [{"count": n} | _planned(size, tuple(text.split())) for n, size, text in groups]
    return rest | {"groups": rows}


type Named = tuple[str, str, dict[str, Any]]


def _sizes() -> Iterator[Named]:
    for cases in (6, 12, 14, 15, 30):
        text = f"No case changes in {cases} cases. The margin is 20 points."
        yield f"equal-{cases}", text, not_worse(cases, f"pass>pass*{cases}")
    yield (
        "equal-100-margin-0",
        "No case changes. A margin of zero needs an improvement.",
        not_worse(100, "pass>pass*100", margin="0"),
    )
    yield (
        "case-limit-200",
        "200 single cases are accepted.",
        better(200, "fail>pass*30", "pass>pass*170"),
    )


def _order_of_checks() -> Iterator[Named]:
    for worse in (9, 10):
        yield (
            f"decline-82-{worse}",
            "82 cases. A confirmed decline inside the margin is worse, not not_worse.",
            not_worse(82, "pass>pass*" + str(82 - worse), f"pass>fail*{worse}"),
        )
    yield (
        "decline-82-9-and-1-blank",
        "As decline-82-10, but one failure is a blank. The blank does not give not_worse.",
        not_worse(82, "pass>pass*72", "pass>fail*9", "pass>infrastructure"),
    )
    yield (
        "decline-82-9-and-1-stopped-baseline",
        "As decline-82-10, but on one of the cases the two versions stopped.",
        not_worse(82, "pass>pass*72", "pass>fail*9", "agent_timeout>agent_timeout"),
    )
    yield (
        "decline-100-20",
        "The recorded loss is the margin.",
        not_worse(100, "pass>pass*80", "pass>fail*20"),
    )
    yield (
        "weak-baseline",
        "The old version passes 4 of 50 cases and the new version passes none.",
        not_worse(50, "fail>fail*46", "pass>fail*4"),
    )
    yield (
        "not-independent",
        "The independence is not declared.",
        not_worse(30, "pass>pass*30", independence_declared=False),
    )
    yield (
        "refuse-blank",
        "The plan refuses missing outcomes.",
        not_worse(30, "pass>pass*29", "pass>infrastructure", missing_outcomes="refuse"),
    )
    yield (
        "refuse-blank-worse",
        "A confirmed decline comes before the refusal of missing outcomes.",
        not_worse(30, "pass>fail*20", "pass>pass*9", "pass>infra", missing_outcomes="refuse"),
    )
    yield (
        "external-order-unknown",
        "An external test. The order has no effect on this question.",
        not_worse(30, "pass>pass*29", "fail>fail", source="external", mixed_order_kept=None),
    )


def _joint() -> Iterator[Named]:
    for reason in (*ONLY_FAILED, "unplanned_image"):
        yield (
            f"joint-{reason}-30-2",
            "30 cases. The two versions fail together on two cases, and the others are equal.",
            not_worse(30, "pass>pass*28", f"{reason}>{reason}*2"),
        )
    yield (
        "joint-timeout-30-1",
        "One joint time limit in 30 cases does not prevent the answer.",
        not_worse(30, "pass>pass*29", "agent_timeout>agent_timeout"),
    )
    yield (
        "joint-timeout-20-3",
        "Three joint time limits in 20 cases.",
        not_worse(20, "pass>pass*17", "agent_timeout>agent_timeout*3"),
    )
    yield (
        "joint-timeout-100-11",
        "Eleven joint time limits in 100 cases.",
        not_worse(100, "pass>pass*89", "agent_timeout>agent_timeout*11"),
    )
    yield (
        "joint-fail-30-2",
        "The same two cases are judged wrong answers. Then there is no change.",
        not_worse(30, "pass>pass*28", "fail>fail*2"),
    )


def _outcome_rows() -> Iterator[Named]:
    """Show the class of each outcome in the counts of the three readings."""
    for make, question in ((better, "improvement"), (not_worse, "non-regression")):
        for outcome in (*CLASSES, "infrastructure"):
            name = f"row-{question}-{outcome}"
            yield (
                f"{name}-baseline",
                f"The old version has the outcome {outcome} on two cases.",
                make(30, "pass>pass*28", f"{outcome}>fail*2"),
            )
            yield (
                f"{name}-candidate",
                f"The new version has the outcome {outcome} on two cases.",
                make(30, "pass>pass*28", f"pass>{outcome}*2"),
            )
        yield (
            f"row-{question}-no-record",
            "Two planned cases have no record.",
            make(30, "pass>pass*28"),
        )


def _improvement() -> Iterator[Named]:
    yield "better", "A clear improvement.", better(30, "fail>pass*12", "pass>pass*18")
    yield "worse", "A clear decline.", better(30, "pass>fail*12", "pass>pass*18")
    yield "unchanged", "Two improved cases.", better(30, "fail>pass*2", "pass>pass*28")
    for name, kept in (("kept", True), ("not-kept", False), ("unknown", None)):
        yield (
            f"better-by-timeouts-order-{name}",
            "The old version stopped on each improved case.",
            better(30, "agent_timeout>pass*12", "pass>pass*18", mixed_order_kept=kept),
        )
    yield (
        "better-without-timeouts-order-not-kept",
        "The improvement does not depend on stopped cases.",
        better(30, "fail>pass*12", "pass>pass*18", mixed_order_kept=False),
    )
    yield (
        "better-refuse-blank",
        "The plan refuses missing outcomes.",
        better(30, "fail>pass*12", "pass>pass*17", "pass>infra", missing_outcomes="refuse"),
    )


def _groups() -> Iterator[Named]:
    base = not_worse(0)
    yield (
        "groups-equal-small",
        "Ten groups of three equal cases are too few.",
        grouped(base, (10, 3, "pass>pass*3")),
    )
    yield (
        "groups-equal",
        "Forty groups of three equal cases.",
        grouped(base, (40, 3, "pass>pass*3")),
    )
    yield (
        "groups-worse",
        "Many groups get worse.",
        grouped(base, (20, 3, "pass>pass*3"), (20, 3, "pass>fail*3")),
    )
    yield (
        "groups-stopped",
        "Forty groups. In twelve of them the two versions stopped on each case.",
        grouped(base, (28, 3, "pass>pass*3"), (12, 3, "agent_timeout>agent_timeout*3")),
    )
    yield (
        "groups-better",
        "Many groups get better.",
        grouped(better(0), (10, 3, "pass>pass*3"), (30, 3, "fail>pass*3")),
    )


def _harm() -> Iterator[Named]:
    for worse in (7, 8):
        yield (
            f"harm-30-{worse}",
            f"30 cases with a harm margin of 10 points and {worse} worsened cases.",
            harm(30, f"pass>pass*{30 - worse}", f"pass>fail*{worse}"),
        )
    yield (
        "harm-30-7-and-1-blank",
        "A blank does not remove the rejection of harm-30-8.",
        harm(30, "pass>pass*22", "pass>fail*7", "pass>infrastructure"),
    )
    yield (
        "harm-30-8-blanks",
        "Only blanks.",
        harm(30, "pass>pass*22", "pass>infrastructure*8"),
    )
    yield (
        "harm-30-8-joint-timeouts",
        "An outage stopped the two versions on eight cases. A person must decide.",
        harm(30, "pass>pass*22", "agent_timeout>agent_timeout*8"),
    )
    yield (
        "harm-30-equal",
        "No case changes. 30 cases are not enough for a margin of 10 points.",
        harm(30, "pass>pass*30"),
    )
    yield (
        "harm-50-equal",
        "No case changes, and there are enough cases for this margin.",
        harm(50, "pass>pass*50"),
    )
    yield (
        "harm-20-equal",
        "No case changes, but there are too few cases for this margin.",
        harm(20, "pass>pass*20"),
    )
    yield (
        "harm-30-refuse",
        "The policy refuses missing outcomes.",
        harm(30, "pass>pass*29", "pass>infrastructure", missing_outcomes="refuse"),
    )
    yield (
        "harm-30-not-independent",
        "The independence is not declared.",
        harm(30, "pass>fail*30", independence_declared=None),
    )
    yield (
        "harm-groups",
        "Many groups get worse.",
        grouped(harm(0), (10, 3, "pass>pass*3"), (30, 3, "pass>fail*3")),
    )


def _refused() -> list[dict[str, Any]]:
    def case(name: str, code: str, given: dict[str, Any], *without: str) -> dict[str, Any]:
        shown = {key: value for key, value in given.items() if key not in without}
        return {"name": name, "input": shown, "code": code}

    equal = "pass>pass*30"
    one, large = not_worse(30, equal), "MARGIN_TOO_LARGE"
    bad = {"one_means": "bad_event"}
    limited = {"violation_rate": {"max_violations": 1, "blanks": "count_as_failures"}}
    needs = "COMPARISON_NEEDS_PASS_OUTCOMES"
    mismatch = "OUTCOME_MEANING_MISMATCH"
    rows = [
        case("meaning-absent", "OUTCOME_MEANING_REQUIRED", one, "one_means"),
        case("meaning-unknown", "OUTCOME_MEANING_REQUIRED", one | {"one_means": "good"}),
        case("meaning-pass-violation-1", mismatch, one | {"violation_value": 1}),
        case("meaning-bad-event-violation-0", mismatch, bad | limited | {"violation_value": 0}),
        case("bad-event-non-regression", needs, one | bad),
        case("bad-event-improvement", needs, better(30, equal) | bad),
        case("bad-event-harm-margin", needs, harm(30, equal) | bad),
        case("question-absent", "QUESTION_REQUIRED", one, "question"),
        case("margin-0.200001", large, one | {"margin": "0.200001"}),
        case("harm-margin-0.200001", large, harm(30, equal, harm_margin="0.200001")),
        case("margin-absent", "MARGIN_REQUIRED", one, "margin"),
        case("margin-for-improvement", "MARGIN_NOT_ALLOWED", better(30, equal, margin="0.1")),
        case("cases-201", "TOO_MANY_CASES", not_worse(201, "pass>pass*201")),
        case("decline-not-reachable", "DECLINE_NOT_REACHABLE", not_worse(2, "pass>pass*2")),
        case("three-arms", "CONTROL_ARM_NOT_ALLOWED", one | {"control_arm": True}),
        case("asked", "OUTCOME_NOT_DECIDED", not_worse(30, "pass>pass*29", "pass>asked")),
        case("one-run", "ONE_RUN_FOR_TWO_ARMS", one | {"cases_with_one_run_for_two_arms": 1}),
    ]
    for text in ("-0", "0.10", "1e-1", "-0.1", 0.1):
        rows.append(case(f"margin-form-{text!r}", "DECIMAL_TEXT", one | {"margin": text}))
    return rows


def _conclusions() -> Iterator[dict[str, Any]]:
    accepted = {
        ("improvement", "better"): ("passed", "worsening_not_assessed"),
        ("non_regression", "not_worse"): ("passed",),
    }
    for question, results in RESULTS.items():
        for result in results:
            for met in (True, False):
                for check in ("passed", "worsening_not_assessed", "failed"):
                    person = met and check in accepted.get((question, result), ())
                    yield {
                        "question": question,
                        "result": result,
                        "required_conditions_met": met,
                        "eosa_check": check,
                        "conclusion": "needs_human_review" if person else "refused",
                        "self_improvement_gate_can_accept": person and result == "better",
                    }


def _known_tables() -> Tables:
    rows = json.loads(CASE_SAMPLES.read_text())["tables"]
    return {
        (row["planned_cases"], row["threshold"]): row["required_improved"]
        for row in rows
        if row["alpha"] == ERROR
    }


class _Used(dict[tuple[int, str], list[int]]):
    """Keep the tables that the samples use."""

    def __init__(self, known: Tables) -> None:
        super().__init__(known)
        self.used: set[tuple[int, str]] = set()

    def __getitem__(self, key: tuple[int, str]) -> list[int]:
        self.used.add(key)
        return super().__getitem__(key)


def document() -> dict[str, Any]:
    tables = _Used(_known_tables())
    named = [
        *_sizes(),
        *_order_of_checks(),
        *_joint(),
        *_outcome_rows(),
        *_improvement(),
        *_groups(),
    ]
    samples: list[dict[str, Any]] = [
        {"name": n, "text": text, "input": given, "expected": expected(given, tables)}
        for n, text, given in named
    ]
    harms: list[dict[str, Any]] = []
    for name, text, given in _harm():
        found = expected(given, tables)
        finding, code, conclusion = HARM[found["reason"]]
        found |= {"finding": finding, "code": code, "conclusion": conclusion}
        harms.append({"name": name, "text": text, "input": given, "expected": found})
    # A decline must be possible in each accepted case sample for this question.
    for sample in samples:
        cases = sample["input"].get("planned_cases")
        if cases and sample["input"]["question"] == "non_regression":
            needed = tables[cases, sample["input"]["improvement_threshold"]]
            if not needed or needed[0] > cases:
                raise ValueError(f"{sample['name']}: no result can be worse")
    if tables.get((2, "0.05")):
        raise ValueError("a decline is possible in two cases")
    return {
        "schema": "goppi_eosa.comparison_question_samples.v1",
        "rule": "docs/contract/COMPARISON_QUESTION_V1.md",
        "rule_id": "goppi_eosa.comparison_question.v1",
        "reference": {
            "script": "scripts/comparison_question_reference.py",
            "calculation": [
                "scripts/paired_case_decision_reference.py",
                "scripts/paired_decision_reference.py",
            ],
        },
        "data": "Synthetic outcomes.",
        "tables": [
            {"planned_cases": n, "threshold": t, "error": ERROR, "required_improved": tables[n, t]}
            for n, t in sorted(tables.used, key=lambda key: (key[0], Decimal(key[1])))
        ],
        "samples": samples,
        "harm_samples": harms,
        "refused": _refused(),
        "conclusions": list(_conclusions()),
    }


def render() -> str:
    with localcontext() as context:
        context.prec = case_rule.DIGITS
        return json.dumps(document(), indent=1, ensure_ascii=False) + "\n"


if __name__ == "__main__":
    sys.stdout.write(render())
