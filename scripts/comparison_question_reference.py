"""Write the shared samples of the comparison question.

This is a separate calculation from `docs/contract/COMPARISON_QUESTION_V1.md`. It uses the
Python standard library and the two reference scripts of the calculation rules. It does not
import eosa. Run it from the repository root:

    python scripts/comparison_question_reference.py > samples.json

A run takes about one minute. The tables that the samples of the paired case rule already
have come from that file, which is also the output of a reference script.
The committed file is `fixtures/conformance/comparison-question-v1/samples.json`.
"""

from __future__ import annotations

import json
import re
import sys
from collections.abc import Callable, Iterator
from decimal import Decimal, localcontext
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import paired_case_decision_reference as case_rule
import paired_decision_reference as group_rule

ROOT = Path(__file__).resolve().parent.parent
CASE_SAMPLES = ROOT / "fixtures/conformance/paired-case-decision-v1/samples.json"
ERROR = "0.05"
SMALLEST_ERROR = Decimal("0.000001")
LARGEST_ERROR = LARGEST_WORSE_THRESHOLD = Decimal("0.05")
LARGEST_MARGIN = Decimal("0.2")
SHORTEST = re.compile(r"(0|[1-9][0-9]*)(\.[0-9]{0,5}[1-9])?")
STAGES = ("held_in", "held_out")
LOCKED_TEXTS = ("error_per_direction", "improvement_threshold", "margin", "harm_margin")
ARMS = ("baseline", "candidate")
CASES = {"planned_cases", "outcomes"}
CALCULATED_CLAIMS = ("target_improvement", "data_completeness")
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
    # The grader ran and gave no judgment. It is not the same as an answer that is missing.
    "abstained": {"baseline": ("blank", "blank"), "candidate": ("blank", "blank")},
}
OTHER = "blank"
NO_RECORD = "no_record"
STOPS = ("agent_timeout", "agent_budget", "agent_build", "agent_answer")

# Each reading: a stopped baseline passes, and who gets the value that helps for a blank.
READINGS = {
    "blanks_for": (False, "candidate"),
    "blanks_against": (False, "baseline"),
    "strict": (True, "baseline"),
    "strict_without_blanks": (True, "nobody"),
    "recorded_without_blanks": (False, "nobody"),
}

type Slots = list[tuple[str, str, int]]
type Tables = dict[tuple[int, str, str], list[int]]
type Answer = tuple[str, str, str | None]


def slot_class(outcome: str, arm: str, question: str) -> str:
    row = CLASSES.get(outcome)
    return OTHER if row is None else row[arm][question == "non_regression"]


def values(baseline: str, candidate: str, reading: str) -> tuple[bool, bool]:
    """Follow the table of the readings for the classes of one case."""
    stop_passes, helped = READINGS[reading]
    if helped == "nobody" and candidate == "blank" and baseline in ("blank", "stopped"):
        return True, True
    before = {"pass": True, "fail": False, "stopped": stop_passes, "blank": helped == "baseline"}
    after = {"pass": True, "fail": False, "blank": helped != "baseline"}
    return before[baseline], after[candidate]


def parse(text: str) -> tuple[str, str, int]:
    """Read `baseline>candidate*count`."""
    pair, _, count = text.partition("*")
    baseline, _, candidate = pair.partition(">")
    return baseline, candidate, int(count or 1)


class Evidence:
    """The outcomes of the planned units of one stage, with the rule that they need."""

    def __init__(self, stage: dict[str, Any], given: dict[str, Any], tables: Tables) -> None:
        self.tables, self.question = tables, given.get("question", "non_regression")
        self.error = str(given.get("error_per_direction", ERROR))
        # Each entry: the number of equal units or 1, the planned cases, and the outcomes.
        self.groups: list[tuple[int, int, Slots]] = []
        for group in stage.get("groups", [stage | {"count": 1}]):
            rows = [(r["baseline"], r["candidate"], r["cases"]) for r in group["outcomes"]]
            silent = group["planned_cases"] - sum(row[2] for row in rows)
            if silent:
                rows.append((NO_RECORD, NO_RECORD, silent))
            self.groups.append((group["count"], group["planned_cases"], rows))
        self.cases = sum(count * size for count, size, _ in self.groups)
        grouped = "groups" in stage and any(size > 1 for _, size, _ in self.groups)
        self.units = sum(count for count, _, _ in self.groups) if grouped else self.cases
        self.rule = "groups" if grouped or self.cases > case_rule.MAX_CASES else "cases"
        self.grouped = grouped

    def with_outcomes(self, change: Callable[[str, str], tuple[str, str]]) -> Evidence:
        """Copy the evidence with other outcomes for the two slots of each case."""
        other = object.__new__(Evidence)
        other.__dict__.update(self.__dict__)
        other.groups = [
            (count, size, [(*change(old, new), cases) for old, new, cases in rows])
            for count, size, rows in self.groups
        ]
        return other

    def slots(self) -> Iterator[tuple[str, str, int]]:
        for count, _, rows in self.groups:
            for baseline, candidate, cases in rows:
                yield "baseline", baseline, count * cases
                yield "candidate", candidate, count * cases

    def reasons(self, arm: str, blank: bool) -> dict[str, int]:
        """Count the slots without a normal outcome, for each reason."""
        found: dict[str, int] = {}
        for side, outcome, cases in self.slots():
            is_blank = slot_class(outcome, arm, self.question) == "blank"
            if side == arm and is_blank is blank and (blank or outcome in STOPS):
                found[outcome] = found.get(outcome, 0) + cases
        return dict(sorted(found.items()))

    def has_blank(self) -> bool:
        return any(self.reasons(arm, True) for arm in ARMS)

    def complete_pairs(self) -> int:
        return sum(
            count * cases
            for count, _, rows in self.groups
            for old, new, cases in rows
            if "blank" not in (
                slot_class(old, "baseline", self.question),
                slot_class(new, "candidate", self.question),
            )
        )

    def changes(self, rows: Slots, reading: str) -> tuple[int, int]:
        improved = worsened = 0
        for baseline, candidate, cases in rows:
            before, after = values(
                slot_class(baseline, "baseline", self.question),
                slot_class(candidate, "candidate", self.question),
                reading,
            )
            improved += cases * (after and not before)
            worsened += cases * (before and not after)
        return improved, worsened

    def counts(self, reading: str) -> tuple[int, int]:
        found = [(count, self.changes(rows, reading)) for count, _, rows in self.groups]
        return sum(n * c[0] for n, c in found), sum(n * c[1] for n, c in found)

    def unit_rows(self, reading: str, exchanged: bool) -> list[group_rule.Row]:
        """Give the units of the rule for groups: count, cases, and two times the net change."""
        sign = -1 if exchanged else 1
        if not self.grouped:
            improved, worsened = self.counts(reading)
            same = self.cases - improved - worsened
            nets = ((improved, sign), (worsened, -sign), (same, 0))
            return [(count, 1, net, net) for count, net in nets if count]
        rows: list[group_rule.Row] = []
        for count, size, slots in self.groups:
            improved, worsened = self.changes(slots, reading)
            net = sign * (improved - worsened)
            rows.append((count, size, net, net))
        return rows

    def exceeds(self, reading: str, threshold: str, exchanged: bool = False) -> bool:
        if self.rule == "groups":
            rows = self.unit_rows(reading, exchanged)
            rule = group_rule.Rule(rows, float(self.error))
            return rule.bounds(rows)[0] >= Decimal(float(threshold))
        improved, worsened = self.counts(reading)
        if exchanged:
            improved, worsened = worsened, improved
        needed = self.table(threshold)
        return worsened < len(needed) and improved >= needed[worsened]

    def declines(self, reading: str, threshold: str) -> bool:
        return self.exceeds(reading, threshold, exchanged=True)

    def table(self, threshold: str) -> list[int]:
        key = (self.cases, threshold, self.error)
        if key not in self.tables:
            with localcontext() as context:
                context.prec = case_rule.DIGITS
                limit, error = Decimal(threshold), Decimal(self.error)
                found = case_rule.smallest_improved(self.cases, limit, error)
            self.tables[key] = case_rule.required_improved(found)
        return self.tables[key]


def below(margin: str) -> str:
    """Give the threshold of "not worse". A margin of zero gives zero."""
    return "0" if margin == "0" else f"-{margin}"


class Test:
    """The locked values and the evaluated stages of one test."""

    def __init__(self, given: dict[str, Any], tables: Tables) -> None:
        self.given = given
        self.harm = given.get("harm_margin")
        self.question = given.get("question", "non_regression")
        self.decline = self.harm or given["improvement_threshold"]
        self.margin = self.harm or given.get("margin")
        self.staged = "stages" in given
        stages: dict[str | None, dict[str, Any]] = (
            dict(given["stages"]) if self.staged else {None: given | {"status": "evaluated"}}
        )
        self.status = {name: stage["status"] for name, stage in stages.items()}
        self.seen = {
            name: Evidence(stage, given, tables)
            for name, stage in stages.items()
            if stage["status"] == "evaluated"
        }
        first = "held_in" if self.question == "improvement" else "held_out"
        self.main: str | None = first if self.staged else None
        self.screen = not self.staged or self._screen()

    def _screen(self) -> bool:
        """Calculate the screen of held_in. The mark of the record is never an input."""
        seen = self.seen.get("held_in")
        if seen is None or not self.given["stages"]["held_in"]["screen"]["other_claims_passed"]:
            return False
        if self.question == "non_regression":
            return self.held_in_permits(seen)
        required = self.given["screen_requires"]
        if "data_completeness" in required:
            rate = Decimal(self.given["maximum_case_drop_rate"])
            if seen.cases - seen.complete_pairs() > rate * seen.cases:
                return False
        return "target_improvement" not in required or (
            self.enough(seen) and seen.exceeds("blanks_against", self.decline)
        )

    def held_in_permits(self, seen: Evidence) -> bool:
        if self.given["missing_outcomes"] == "refuse" and seen.has_blank():
            return False
        readings = ("blanks_for", "blanks_against", "strict")
        return not any(seen.declines(reading, self.decline) for reading in readings)

    def enough(self, seen: Evidence) -> bool:
        return seen.complete_pairs() >= self.given["minimum_pairs"]

    def first_stage(self, holds: Callable[[Evidence], bool]) -> list[str | None]:
        """Give the first evaluated stage for which the condition holds, or no stage."""
        return [name for name, seen in self.seen.items() if holds(seen)][:1]

    def without_answer(self) -> list[str | None]:
        """Give the first stage whose state prevents an answer before the other lines."""
        closed = [name for name, status in self.status.items() if status == "closed"]
        if closed or not self.staged:
            return closed[:1]
        if self.status["held_in"] == "not_run":
            return ["held_in"]
        paused = self.question == "improvement" and self.screen
        return ["held_out"] if paused and self.status["held_out"] == "not_run" else []


def _common(test: Test) -> Answer | None:
    """Follow the lines that the two questions share."""
    if test.given["independence_declared"] is not True:
        return "not_available", "independence_not_declared", test.main
    for name in test.first_stage(lambda seen: seen.declines("blanks_for", test.decline)):
        return "worse", "decline_confirmed", name
    for name in test.without_answer():
        return "not_available", "stage_not_evaluated", name
    if test.given["missing_outcomes"] == "refuse":
        for name in test.first_stage(Evidence.has_blank):
            return "not_available", "missing_outcome_refused", name
    return None


def _hidden_decline(test: Test, result: str) -> Answer | None:
    for reading, reason in (
        ("blanks_against", "decline_with_blanks_counted"),
        ("strict", "decline_with_stopped_baseline_as_pass"),
    ):
        for name in test.first_stage(
            lambda seen, reading=reading: seen.declines(reading, test.decline)
        ):
            return result, reason, name
    return None


def non_regression(test: Test) -> Answer:
    known = _common(test) or _hidden_decline(test, "inconclusive")
    if known:
        return known
    if not test.screen:
        return "not_available", "held_in_screen_not_passed", "held_in"
    if test.main not in test.seen:
        return "not_available", "stage_not_evaluated", test.main
    if test.seen[test.main].exceeds("strict", below(str(test.margin))):
        return "not_worse", "margin_met", test.main
    return "inconclusive", "margin_not_met", test.main


def improvement(test: Test) -> tuple[Answer, bool]:  # noqa: C901
    """Give the answer, and say if it depends on a stopped baseline."""
    known = _common(test)
    if known:
        return known, False
    main, last_name = test.seen[test.main], list(test.seen)[-1]
    last = test.seen[last_name]
    enough = test.enough(main)

    def positive(reading: str) -> bool:
        improved, worsened = last.counts(reading)
        return improved > worsened

    def met(reading: str) -> bool:
        ready = test.screen and enough and positive(reading)
        return ready and main.exceeds(reading, test.decline)

    if met("strict"):
        return ("better", "improvement_met", test.main), False
    if met("blanks_against"):
        if test.given["mixed_order_kept"] is True:
            return ("better", "improvement_met", test.main), True
        return ("not_available", "stopped_baseline_without_mixed_order", test.main), False
    hidden = _hidden_decline(test, "unchanged")
    if hidden:
        return hidden, False
    reason, stage = "improvement_not_met", test.main
    if main.exceeds("blanks_against", test.decline):
        if not enough:
            reason = "minimum_pairs_not_met"
        elif not test.screen:
            reason = "held_in_screen_not_passed"
        else:
            reason, stage = "last_stage_not_positive", last_name
    return ("unchanged", reason, stage), False


def _blocked(test: Test) -> list[str]:
    """Find what could prevent `not_worse`: the stops, the blanks, or only the two together."""

    def clear(reading: str) -> bool:
        if test.first_stage(lambda seen: seen.declines(reading, test.decline)):
            return False
        seen = test.seen.get(test.main)
        return seen is not None and seen.exceeds(reading, below(str(test.margin)))

    alone = [
        notice
        for reading, notice in (
            ("blanks_against", "blocked_by_stopped_baseline"),
            ("strict_without_blanks", "blocked_by_blanks"),
        )
        if clear(reading)
    ]
    if not alone and clear("recorded_without_blanks"):
        return ["blocked_by_stopped_baseline_and_blanks"]
    return alone


def _weak_baseline(test: Test) -> bool:
    """Say if the answer stays the same when the candidate fails each case."""
    failed = test.seen[test.main].with_outcomes(lambda old, _: (old, "fail"))
    lines = (failed.declines(reading, test.decline) for reading in ("blanks_for", "strict"))
    return not any(lines) and failed.exceeds("strict", below(str(test.margin)))


def _reachable(seen: Evidence, threshold: str) -> bool:
    """Say if a result with only worsened cases can be a confirmed decline."""
    return seen.with_outcomes(lambda _old, _new: ("pass", "fail")).declines("strict", threshold)


def expected(given: dict[str, Any], tables: Tables) -> dict[str, Any]:
    test = Test(given, tables)
    notices: list[str] = []
    if test.question == "improvement":
        (result, reason, stage), depends = improvement(test)
        if depends:
            notices.append("depends_on_stopped_baseline")
    else:
        result, reason, stage = non_regression(test)
        if result == "inconclusive":
            notices += _blocked(test)
        if result == "not_worse" and _weak_baseline(test):
            notices.append("weak_baseline")
        if test.harm and not _reachable(test.seen[None], test.harm):
            notices.append("harm_not_reachable")
    seen = test.seen.get(stage)
    if given["source"] != "goppi" and seen and any(what == "fail" for _, what, _ in seen.slots()):
        notices.append("failure_without_reason")
    if given["mixed_order_kept"] is not True:
        notices.append("order_not_kept")
    answer = {"result": result, "reason": reason, "stage": stage, "notices": notices}
    if seen is None:
        return answer | {"rule": None, "units": None, "readings": None, "slots": None}
    readings: dict[str, dict[str, int]] = {}
    for reading in READINGS:
        improved, worsened = seen.counts(reading)
        readings[reading] = {"improved": improved, "worsened": worsened}
    slots = {
        arm: {
            "agent_timeout": seen.reasons(arm, False).get("agent_timeout", 0),
            "stopped_or_failed": seen.reasons(arm, False),
            "blanks": seen.reasons(arm, True),
        }
        for arm in ARMS
    }
    return answer | {
        "rule": seen.rule,
        "units": seen.units,
        "readings": readings,
        "slots": slots,
    }


def refusal(  # noqa: C901, PLR0911, PLR0912 - one branch for each line of the contract table
    given: dict[str, Any], tables: Tables
) -> str | None:
    """Give the first code of the table of refusals, or nothing."""
    harm, question = given.get("harm_margin"), given.get("question")
    means, counted = given.get("one_means"), given.get("violation_value")
    stated = given.get("one_means_of_the_input", None if question is None and harm else means)
    if means not in ("pass", "bad_event"):
        return "OUTCOME_MEANING_REQUIRED"
    if stated not in ("pass", "bad_event"):
        return "OUTCOME_MEANING_REQUIRED"
    if stated != means:
        return "OUTCOME_MEANING_MISMATCH"
    if "violation_value" in given and (
        type(counted) is not int or counted != (means == "bad_event")
    ):
        return "OUTCOME_MEANING_MISMATCH"
    if means == "bad_event" and (question is not None or harm is not None):
        return "COMPARISON_NEEDS_PASS_OUTCOMES"
    if harm is not None and question is not None:
        return "HARM_MARGIN_WITH_QUESTION"
    if harm is None and question not in tuple(RESULTS):
        return "QUESTION_REQUIRED"
    if given.get("control_arm") and question == "non_regression":
        return "CONTROL_ARM_NOT_ALLOWED"
    texts = (*LOCKED_TEXTS, "maximum_case_drop_rate")
    for name in texts:
        value = given.get(name)
        if value is not None and not (isinstance(value, str) and SHORTEST.fullmatch(value)):
            return "DECIMAL_TEXT"
    number = {name: Decimal(given[name]) for name in texts if given.get(name) is not None}
    strict = question != "improvement"
    error, limit = number.get("error_per_direction"), number.get("improvement_threshold")
    lowest = LARGEST_ERROR if strict else SMALLEST_ERROR
    if error is None or not lowest <= error <= LARGEST_ERROR:
        return "ERROR_INVALID"
    if harm is None and (limit is None or limit >= 1 or strict and limit > LARGEST_WORSE_THRESHOLD):
        return "IMPROVEMENT_THRESHOLD_INVALID"
    margin = number.get("harm_margin", number.get("margin"))
    if question == "non_regression" and margin is None:
        return "MARGIN_REQUIRED"
    if question == "improvement" and margin is not None:
        return "MARGIN_NOT_ALLOWED"
    if margin is not None and margin > LARGEST_MARGIN:
        return "MARGIN_TOO_LARGE"
    if given.get("missing_outcomes") not in ("count_against_candidate", "refuse"):
        return "MISSING_OUTCOMES_INVALID"
    pairs = given.get("minimum_pairs")
    if (question == "improvement") != _is_count(pairs):
        return "MINIMUM_PAIRS_INVALID"
    return _stage_refusal(given, number.get("maximum_case_drop_rate")) or _record_refusal(
        given, tables
    )


def _is_a(value: object, kind: type) -> bool:
    return isinstance(value, kind)


def _is_count(value: object) -> bool:
    return type(value) is int and value > 0


def _stage_refusal(given: dict[str, Any], rate: Decimal | None) -> str | None:
    stages: Any = given.get("stages")
    source = given.get("source")
    if source == "goppi" and (not _is_a(stages, dict) or set(stages) != set(STAGES)):
        return "STAGES_REQUIRED"
    if source in ("external", "eosa") and "stages" in given:
        return "STAGES_NOT_ALLOWED"
    required = given.get("screen_requires", [])
    allowed = CALCULATED_CLAIMS if given.get("question") == "improvement" else ()
    if not _is_a(required, list) or any(name not in allowed for name in required):
        return "SCREEN_CLAIM_NOT_ALLOWED"
    if "data_completeness" in required and (rate is None or rate >= 1):
        return "CASE_DROP_RATE_INVALID"
    if source == "goppi" and any(
        _is_a(stage, dict)
        and stage.get("status") in ("not_run", "closed")
        and set(stage) & {"outcomes", "groups"}
        for stage in given["stages"].values()
    ):
        return "OUTCOMES_WITHOUT_EVALUATION"
    return None


def _record_refusal(given: dict[str, Any], tables: Tables) -> str | None:
    if not _has_form(given):
        return "RECORD_FORM_INVALID"
    evaluated = [s for s in given.get("stages", {"": given}).values() if "outcomes" in s]
    if given["grouped"] and evaluated:
        return "GROUP_REQUIRED"
    cases = [group for stage in evaluated for group in stage.get("groups", [stage])]
    if any(sum(row["cases"] for row in c["outcomes"]) > c["planned_cases"] for c in cases):
        return "CASE_NOT_PLANNED"
    problem = PROBLEMS[given["record_problem"]] if "record_problem" in given else None
    if problem:
        return problem
    test = Test(given, tables)
    held_out = test.seen.get(test.main)
    if (
        given.get("question") == "non_regression"
        and held_out
        and not _reachable(held_out, test.decline)
    ):
        return "DECLINE_NOT_REACHABLE"
    return "SCREEN_DOES_NOT_AGREE" if marked(given, tables) != given else None


PROBLEMS = {
    "slot_without_a_run": "RECORD_FORM_INVALID",
    "case_that_is_not_planned": "CASE_NOT_PLANNED",
    "two_records_for_one_slot": "SLOT_RECORDED_TWICE",
    "case_without_group_in_a_plan_with_groups": "GROUP_REQUIRED",
    "one_run_for_two_arms": "ONE_RUN_FOR_TWO_ARMS",
}


def _has_form(given: dict[str, Any]) -> bool:
    """Check that a record has each field of its kind, no other field, and only known values."""
    fields = {
        "one_means",
        "error_per_direction",
        "missing_outcomes",
        "independence_declared",
        "mixed_order_kept",
        "source",
        "control_arm",
        "grouped",
    }
    question = given.get("question")
    if question is None:
        fields |= {"harm_margin", "one_means_of_the_input"}
    else:
        fields |= {"question", "improvement_threshold"}
        fields |= {"margin"} if question == "non_regression" else {"minimum_pairs"}
    shown = given
    if given.get("source") == "goppi":
        fields |= {"stages", "screen_requires"}
        if "data_completeness" in given.get("screen_requires", []):
            fields.add("maximum_case_drop_rate")
    else:
        fields |= CASES if "groups" not in given else {"groups"}
        shown = {name: given[name] for name in ("groups", *CASES) if name in given}
    return (
        set(given) - {"violation_value", "violation_rate", "record_problem"} == fields
        and given["source"] in (("eosa",) if question is None else ("goppi", "external", "eosa"))
        and all(_is_mark(given[name]) for name in ("independence_declared", "mixed_order_kept"))
        and all(type(given[name]) is bool for name in ("control_arm", "grouped"))
        and ("groups" not in given or given["grouped"])
        and (
            all(_stage_has_form(name, stage, given) for name, stage in given["stages"].items())
            if given["source"] == "goppi"
            else _cases_have_form(shown)
        )
    )


def _is_mark(value: object) -> bool:
    return value is None or type(value) is bool


def _stage_has_form(name: str, stage: Any, given: dict[str, Any]) -> bool:
    if not _is_a(stage, dict) or stage.get("status") not in ("evaluated", "not_run", "closed"):
        return False
    rest = {key: value for key, value in stage.items() if key != "status"}
    if stage["status"] != "evaluated":
        return not rest
    if name == "held_in":
        screen: Any = rest.pop("screen", None)
        if not _is_a(screen, dict) or set(screen) != {"passed", "other_claims_passed"}:
            return False
        if any(type(value) is not bool for value in screen.values()):
            return False
    return ("groups" not in rest or given["grouped"]) and _cases_have_form(rest)


def _cases_have_form(shown: dict[str, Any]) -> bool:
    if set(shown) == {"groups"}:
        groups = shown["groups"]
        return (
            _is_a(groups, list)
            and bool(groups)
            and all(
                _is_a(group, dict)
                and _is_count(group.get("count"))
                and _cases_have_form({k: v for k, v in group.items() if k != "count"})
                for group in groups
            )
        )
    return (
        set(shown) == CASES
        and _is_count(shown["planned_cases"])
        and _is_a(shown["outcomes"], list)
        and all(
            _is_a(row, dict)
            and set(row) == {*ARMS, "cases"}
            and _is_count(row["cases"])
            and all(type(row[arm]) is str for arm in ARMS)
            for row in shown["outcomes"]
        )
    )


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
        "mixed_order_kept": True if source == "external" else None,
        "source": source,
        "control_arm": False,
        "grouped": False,
    }


def not_worse(cases: int, *rows: str, **changes: Any) -> dict[str, Any]:
    locked = {"question": "non_regression", "improvement_threshold": "0.05", "margin": "0.2"}
    return _base("external") | locked | _planned(cases, rows) | changes


def better(cases: int, *rows: str, **changes: Any) -> dict[str, Any]:
    locked = {"question": "improvement", "improvement_threshold": "0.05", "minimum_pairs": 1}
    return _base("external") | locked | _planned(cases, rows) | changes


def harm(cases: int, *rows: str, **changes: Any) -> dict[str, Any]:
    return (
        _base("eosa")
        | {"harm_margin": "0.1", "one_means_of_the_input": "pass"}
        | _planned(cases, rows)
        | changes
    )


def _without_cases(given: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in given.items() if k not in ("planned_cases", "outcomes")}


def _group_rows(groups: tuple[tuple[int, int, str], ...]) -> list[dict[str, Any]]:
    return [{"count": n} | _planned(size, tuple(text.split())) for n, size, text in groups]


def grouped(given: dict[str, Any], *groups: tuple[int, int, str]) -> dict[str, Any]:
    """Replace the single cases by groups: a count, a size, and the outcomes."""
    return _without_cases(given) | {"grouped": True, "groups": _group_rows(groups)}


def staged(given: dict[str, Any], held_in: str, held_out: str, other: bool = True) -> Any:
    """Replace the cases by two stages. Each stage is a state, or a size and the outcomes.

    `other` says if the required claims that the outcomes do not give have passed.
    """

    def stage(text: str) -> dict[str, Any]:
        first, *rows = text.split()
        if first in ("closed", "not_run"):
            return {"status": first}
        return {"status": "evaluated"} | _planned(int(first), tuple(rows))

    first = stage(held_in)
    if first["status"] == "evaluated":
        first["screen"] = {"other_claims_passed": other}
    requires = ["target_improvement"] if given["question"] == "improvement" else []
    stages = {"held_in": first, "held_out": stage(held_out)}
    record = _without_cases(given) | {"source": "goppi", "stages": stages}
    return {"screen_requires": requires} | record


def marked(given: dict[str, Any], tables: Tables, wrong: bool = False) -> dict[str, Any]:
    """Write the mark of the screen that the producer records, or a changed mark."""
    held_in = given.get("stages", {}).get("held_in", {})
    if "screen" not in held_in:
        return given
    mark = Test(given, tables).screen != wrong
    screen = held_in["screen"] | {"passed": mark}
    return given | {"stages": given["stages"] | {"held_in": held_in | {"screen": screen}}}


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
    for cases, improved in ((200, 16), (201, 16), (201, 22)):
        rule = "cases" if cases == case_rule.MAX_CASES else "groups with one case in each unit"
        yield (
            f"size-{cases}-{improved}-improved",
            f"{cases} single cases use the rule for {rule}.",
            better(cases, f"fail>pass*{improved}", f"pass>pass*{cases - improved}"),
        )
    yield (
        "size-300-equal",
        "300 single cases, and no case changes.",
        not_worse(300, "pass>pass*300"),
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
        not_worse(82, "pass>pass*72", "pass>fail*9", "pass>infra"),
    )
    yield (
        "decline-82-9-and-1-stopped-baseline",
        "As decline-82-10, but on one of the cases the two versions stopped.",
        not_worse(82, "pass>pass*72", "pass>fail*9", "agent_timeout>agent_timeout"),
    )
    yield (
        "decline-82-threshold-0",
        "With a threshold of zero, a smaller decline is worse.",
        not_worse(82, "pass>pass*76", "pass>fail*6", improvement_threshold="0"),
    )
    yield (
        "decline-100-20",
        "The recorded loss is the margin.",
        not_worse(100, "pass>pass*80", "pass>fail*20"),
    )
    yield (
        "not-independent",
        "The independence is not declared.",
        not_worse(30, "pass>pass*30", independence_declared=False),
    )
    yield (
        "refuse-blank",
        "The plan refuses missing outcomes.",
        not_worse(30, "pass>pass*29", "pass>infra", missing_outcomes="refuse"),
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


def _notices() -> Iterator[Named]:
    for passes in (4, 5):
        yield (
            f"weak-baseline-50-{passes}",
            f"The old version passes {passes} of 50 cases, and the new version passes the same.",
            not_worse(50, f"fail>fail*{50 - passes}", f"pass>pass*{passes}"),
        )
    yield (
        "weak-baseline-50-4-lost",
        "The old version passes 4 of 50 cases, and the new version passes none.",
        not_worse(50, "fail>fail*46", "pass>fail*4"),
    )
    yield (
        "not-weak-margin-0",
        "With a margin of zero, the new version passes all cases that the old version failed.",
        not_worse(30, "fail>pass*30", margin="0"),
    )
    yield (
        "blocked-by-failures-and-a-joint-blank",
        "Two real failures already prevent the answer. The notice does not blame the blank.",
        not_worse(30, "pass>pass*27", "pass>fail*2", "infra>infra"),
    )
    yield (
        "blocked-by-stops-and-blanks",
        "It is not enough to remove only the stops or only the blanks. The two must be removed.",
        not_worse(30, "pass>pass*24", "agent_timeout>agent_timeout*4", "infra>infra*2"),
    )
    yield (
        "blocked-by-a-stop-or-a-blank",
        "It is enough to remove the stop, and it is also enough to remove the blank. Two notices.",
        not_worse(30, "pass>pass*28", "agent_timeout>agent_timeout", "infra>infra"),
    )


def _blocked_samples() -> Iterator[Named]:
    yield (
        "blocked-by-stops-alone",
        "It is enough to remove the two stops of the old version. There is no blank.",
        not_worse(30, "pass>pass*28", "agent_timeout>agent_timeout*2"),
    )
    yield (
        "blocked-by-blanks-alone",
        "It is enough to remove the two blanks. No version stopped.",
        not_worse(30, "pass>pass*28", "infra>infra*2"),
    )
    yield (
        "blocked-in-two-stages",
        "The stops prevent the answer in held_in, and the blanks prevent it in held_out.",
        staged(
            not_worse(0),
            "30 pass>pass*22 agent_timeout>agent_timeout*8",
            "30 pass>pass*28 infra>infra*2",
        ),
    )


def _joint() -> Iterator[Named]:
    for reason in (*STOPS, "unplanned_image"):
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
    """Show the class of each outcome in the counts of the readings."""
    for make, question in ((better, "improvement"), (not_worse, "non-regression")):
        for outcome in (*CLASSES, "infra", NO_RECORD):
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
            f"row-{question}-no-record-of-the-case",
            "Two planned cases have no record.",
            make(30, "pass>pass*28"),
        )


def _improvement() -> Iterator[Named]:
    yield "better", "A clear improvement.", better(30, "fail>pass*12", "pass>pass*18")
    yield (
        "better-not-independent",
        "The independence is not declared.",
        better(30, "fail>pass*12", "pass>pass*18", independence_declared=None),
    )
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
        "better-by-no-answer",
        "The old version gave no usable answer on each improved case.",
        better(30, "agent_answer>pass*8", "pass>pass*22"),
    )
    yield (
        "better-refuse-blank",
        "The plan refuses missing outcomes.",
        better(30, "fail>pass*12", "pass>pass*17", "pass>infra", missing_outcomes="refuse"),
    )
    yield (
        "unchanged-decline-by-blanks",
        "Twelve blanks of the new version. The reason names the decline.",
        better(30, "pass>infra*12", "pass>pass*18"),
    )
    yield (
        "unchanged-decline-by-stops",
        "The two versions stopped together on twelve cases.",
        better(30, "agent_timeout>agent_timeout*12", "pass>pass*18"),
    )


def _values() -> Iterator[Named]:
    """Use other errors and thresholds, at the limit and beside it."""
    for error, threshold, needed in (
        ("0.05", "0", 5),
        ("0.05", "0.1", 8),
        ("0.025", "0.05", 8),
        ("0.025", "0", 6),
        ("0.01", "0.05", 9),
    ):
        locked = {"error_per_direction": error, "improvement_threshold": threshold}
        for improved in (needed - 1, needed):
            yield (
                f"value-error-{error}-threshold-{threshold}-{improved}",
                f"30 cases, {improved} of them improved.",
                better(30, f"fail>pass*{improved}", f"pass>pass*{30 - improved}", **locked),
            )
    for error, needed in (("0.05", 13), ("0.025", 14), ("0.01", 16)):
        for improved in (needed - 1, needed):
            yield (
                f"value-groups-error-{error}-{improved}",
                f"40 groups of three cases, {improved} of them improved.",
                grouped(
                    better(0, error_per_direction=error),
                    (40 - improved, 3, "pass>pass*3"),
                    (improved, 3, "fail>pass*3"),
                ),
            )


def _groups() -> Iterator[Named]:
    base = not_worse(0)
    yield (
        "groups-equal-small",
        "Ten groups of three equal cases are too few.",
        grouped(base | {"improvement_threshold": "0"}, (10, 3, "pass>pass*3")),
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
    yield (
        "groups-of-different-sizes",
        "Groups of one, two and four cases.",
        grouped(base, (20, 1, "pass>pass"), (30, 2, "pass>pass*2"), (20, 4, "pass>pass*4")),
    )
    yield (
        "groups-with-a-missing-case",
        "One case of a group has no record, and one slot of a different group has none.",
        grouped(
            base,
            (38, 3, "pass>pass*3"),
            (1, 3, "pass>pass*2"),
            (1, 3, "pass>pass*2 pass>no_record"),
        ),
    )
    yield (
        "one-group-of-two",
        "As a decline in single cases, but two equal cases are one group.",
        grouped(base, (20, 1, "pass>pass"), (8, 1, "pass>fail"), (1, 2, "pass>pass*2")),
    )


def _stages_non_regression() -> Iterator[Named]:
    base, equal = not_worse(0), "30 pass>pass*30"

    def case(
        name: str, text: str, held_in: str, held_out: str, other: bool = True, **changes: Any
    ) -> Named:
        given = staged(base | changes, held_in, held_out, other)
        return f"stages-not-worse-{name}", text, given

    yield case("equal", "The two stages are equal.", equal, equal)
    yield case("held-in-worse", "held_in confirms a decline.", "30 pass>pass*23 pass>fail*7", equal)
    yield case(
        "held-in-worse-with-a-blank",
        "As before, but one failure of held_in is a blank. The blank does not give not_worse.",
        "30 pass>pass*23 pass>fail*6 pass>infra",
        equal,
    )
    yield case(
        "held-in-worse-with-a-stop",
        "In held_in, the two versions stopped on one case.",
        "30 pass>pass*23 pass>fail*6 agent_timeout>agent_timeout",
        equal,
    )
    yield case(
        "held-in-small-loss",
        "A loss in held_in that is not confirmed does not prevent the answer.",
        "30 pass>pass*24 pass>fail*6",
        equal,
    )
    yield case(
        "held-in-refuse-blank",
        "The plan refuses missing outcomes, and only held_in has one.",
        "30 pass>pass*29 pass>infra",
        equal,
        missing_outcomes="refuse",
    )
    yield case(
        "held-out-worse",
        "A confirmed decline of held_out comes before the blanks of held_in.",
        "30 pass>pass*22 pass>infra*8",
        "30 pass>pass*22 pass>fail*8",
    )
    yield case(
        "held-out-worse-refuse-blank",
        "The plan refuses missing outcomes. The decline of held_out still comes first.",
        "30 pass>pass*29 pass>infra",
        "30 pass>pass*22 pass>fail*8",
        missing_outcomes="refuse",
    )
    yield case(
        "held-in-worse-with-refused-blank",
        "As before, with the decline and the blank in the same stage.",
        "30 pass>pass*21 pass>fail*8 pass>infra",
        equal,
        missing_outcomes="refuse",
    )
    yield case(
        "held-out-not-run",
        "held_in passed its screen, and held_out was not run.",
        equal,
        "not_run",
    )
    yield case(
        "held-in-blanks-held-out-not-run",
        "The blanks of held_in prevent not_worse, so held_out was not run.",
        "30 pass>pass*23 pass>fail*6 pass>infra",
        "not_run",
    )
    yield case(
        "held-in-stops-held-out-not-run",
        "The stops of the old version in held_in prevent not_worse, so held_out was not run.",
        "30 pass>pass*22 agent_timeout>agent_timeout*8",
        "not_run",
    )
    yield case(
        "held-in-refuse-blank-held-out-not-run",
        "The plan refuses missing outcomes, and held_in has one.",
        "30 pass>pass*29 pass>infra",
        "not_run",
        missing_outcomes="refuse",
    )
    yield case(
        "held-in-hidden-decline-held-out-closed",
        "A closed stage comes before the hidden decline of held_in.",
        "30 pass>pass*23 pass>fail*6 pass>infra",
        "closed",
    )
    yield case("held-in-closed", "held_in was closed before its evaluation.", "closed", equal)
    for name, state in (("evaluated", equal), ("not-run", "not_run")):
        yield case(
            f"screen-not-passed-held-out-{name}",
            "held_in is equal, but another claim failed, such as no critical failure.",
            equal,
            state,
            other=False,
        )
    yield case(
        "screen-not-passed-and-hidden-decline",
        "Another claim failed, and the blanks of held_in prevent not_worse. The blanks are named.",
        "30 pass>pass*23 pass>fail*6 pass>infra",
        "not_run",
        other=False,
    )
    yield case(
        "held-in-not-run-held-out-closed",
        "A closed stage comes first.",
        "not_run",
        "closed",
    )
    yield case(
        "held-in-worse-held-out-not-run",
        "A confirmed decline does not need the other stage.",
        "30 pass>pass*22 pass>fail*8",
        "not_run",
    )
    yield case(
        "held-in-small",
        "held_in is too small for a decline. Only held_out must permit one.",
        "3 pass>pass*3",
        equal,
    )


def _stages_improvement() -> Iterator[Named]:
    met = "30 fail>pass*12 pass>pass*18"
    up, equal, down = "30 fail>pass pass>pass*29", "30 pass>pass*30", "30 pass>fail pass>pass*29"

    def case(  # noqa: PLR0913
        name: str, text: str, held_in: str, held_out: str, other: bool = True, **changes: Any
    ) -> Named:
        given = staged(better(0, **changes), held_in, held_out, other)
        return f"stages-better-{name}", text, given

    yield case("met", "held_in meets the rule, and held_out is positive.", met, up)
    yield case("held-out-equal", "held_out has no difference.", met, equal)
    yield case("held-out-negative", "held_out has one worsened case.", met, down)
    yield case(
        "held-out-not-run",
        "The run was paused after held_in. held_in alone does not give better.",
        met,
        "not_run",
    )
    yield case(
        "held-in-worse-held-out-not-run",
        "A confirmed decline does not need the other stage.",
        "30 pass>fail*12 pass>pass*18",
        "not_run",
    )
    yield case("held-out-closed", "held_out was closed before its evaluation.", met, "closed")
    yield case("held-in-closed", "held_in was closed before its evaluation.", "closed", "not_run")
    yield case("screen-not-passed", "A required claim of held_in failed.", met, up, other=False)
    yield case(
        "screen-not-passed-held-out-not-run",
        "A required claim of held_in failed, so held_out was not run.",
        met,
        "not_run",
        other=False,
    )
    yield case(
        "not-met-held-out-not-run",
        "held_in has no improvement, so its screen did not pass and held_out was not run.",
        "30 fail>pass*3 pass>pass*27",
        "not_run",
    )
    yield case(
        "hidden-decline-held-out-not-run",
        "One failure of held_in is a blank. The reason of held_in is shown.",
        "30 pass>fail*6 pass>infra pass>pass*23",
        "not_run",
    )
    yield case(
        "minimum-pairs-held-out-not-run",
        "held_in has too few complete pairs, so its screen did not pass.",
        "30 fail>pass*12 pass>pass*16 pass>infra*2",
        "not_run",
        minimum_pairs=29,
    )
    yield case(
        "completeness-held-out-not-run",
        "The plan requires complete data, and one of 30 cases is not complete.",
        "30 fail>pass*12 pass>pass*17 pass>infra",
        "not_run",
        screen_requires=["target_improvement", "data_completeness"],
        maximum_case_drop_rate="0.03",
    )
    yield case(
        "completeness-at-the-limit",
        "The plan permits 0.1. Three of 30 cases are not complete.",
        "30 fail>pass*18 pass>pass*9 pass>infra*3",
        up,
        screen_requires=["target_improvement", "data_completeness"],
        maximum_case_drop_rate="0.1",
    )
    yield case(
        "minimum-pairs",
        "held_in has 28 complete pairs, and the plan needs 29.",
        "30 fail>pass*12 pass>pass*16 pass>infra*2",
        up,
        minimum_pairs=29,
    )
    yield case("only-held-out", "Only held_out meets the rule.", up, met)
    yield case("held-out-worse", "held_out confirms a decline.", met, "30 pass>fail*8 pass>pass*22")
    yield case(
        "held-out-worse-refuse-blank",
        "The plan refuses missing outcomes, and held_in has one. The decline comes first.",
        "30 fail>pass*12 pass>pass*17 pass>infra",
        "30 pass>fail*8 pass>pass*22",
        missing_outcomes="refuse",
    )
    yield case(
        "held-out-worse-with-a-blank",
        "As before, but one failure of held_out is a blank.",
        met,
        "30 pass>fail*6 pass>infra pass>pass*23",
    )
    yield case(
        "held-out-blank",
        "A blank in held_out removes the positive difference.",
        met,
        "30 fail>pass pass>infra pass>pass*28",
    )
    yield case(
        "held-out-by-a-stop",
        "The positive difference of held_out depends on a stopped old version.",
        met,
        "30 agent_timeout>pass pass>pass*29",
    )
    yield case(
        "held-out-by-a-stop-order-unknown",
        "As before, but it is not known if the mixed order was kept.",
        met,
        "30 agent_timeout>pass pass>pass*29",
        mixed_order_kept=None,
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
        harm(30, "pass>pass*22", "pass>fail*7", "pass>infra"),
    )
    yield (
        "harm-30-8-blanks",
        "Only blanks.",
        harm(30, "pass>pass*22", "pass>infra*8"),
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
        "harm-50-weak-baseline",
        "The old version passes one case of 50.",
        harm(50, "fail>fail*49", "pass>pass", harm_margin="0.2"),
    )
    yield (
        "harm-50-blocked-by-blanks",
        "Missing outcomes could prevent the answer.",
        harm(50, "pass>pass*48", "pass>infra*2"),
    )
    yield (
        "harm-20-equal",
        "No case changes, but there are too few cases for this margin.",
        harm(20, "pass>pass*20"),
    )
    yield (
        "harm-5-all-worse",
        "With five cases, no result can be a harm finding.",
        harm(5, "pass>fail*5"),
    )
    for cases, worse in ((200, 28), (201, 28), (201, 34), (300, 45), (300, 46)):
        yield (
            f"harm-{cases}-{worse}",
            f"{cases} single cases. The rule changes at more than 200.",
            harm(cases, f"pass>pass*{cases - worse}", f"pass>fail*{worse}"),
        )
    yield (
        "harm-30-refuse",
        "The policy refuses missing outcomes.",
        harm(30, "pass>pass*29", "pass>infra", missing_outcomes="refuse"),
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
    yield (
        "harm-one-group-of-two",
        "As harm-30-8, but two equal cases are one group. The rejection is lost.",
        grouped(harm(0), (20, 1, "pass>pass"), (8, 1, "pass>fail"), (1, 2, "pass>pass*2")),
    )


def _not_evaluated(given: dict[str, Any], stage: str, status: str) -> dict[str, Any]:
    """Give a record with a status that does not agree with its outcomes."""
    record = staged(given, "30 fail>pass*12 pass>pass*18", "30 pass>fail*10 pass>pass*20")
    record["stages"][stage]["status"] = status
    if stage == "held_in":
        del record["stages"][stage]["screen"]
    return record


def _groups_in(given: dict[str, Any], stage: str) -> dict[str, Any]:
    """Give a record in which only one stage has groups."""
    record = staged(given, "30 pass>pass*30", "30 pass>pass*30")
    groups = _group_rows(((15, 2, "pass>pass*2"),))
    rest = _without_cases(record["stages"][stage])
    record["stages"][stage] = rest | {"groups": groups}
    return record | {"grouped": True}


def _without_stage(record: dict[str, Any]) -> dict[str, Any]:
    return record | {"stages": {"held_in": record["stages"]["held_in"]}}


def _wrong_forms(
    one: dict[str, Any], up: dict[str, Any], two: dict[str, Any]
) -> Iterator[tuple[str, dict[str, Any], tuple[str, ...]]]:
    """Give one record for each way to hide a condition: no field, another type, a new name."""
    for name in ("independence_declared", "mixed_order_kept", "source", "control_arm", "grouped"):
        yield f"form-no-{name.replace('_', '-')}", one, (name,)
    yield "form-no-planned-cases", one, ("planned_cases",)
    yield "form-no-outcomes", one, ("outcomes",)
    yield "form-independence-is-text", one | {"independence_declared": "true"}, ()
    yield "form-order-is-1", up | {"mixed_order_kept": 1}, ()
    yield "form-source-unknown", one | {"source": "goppi2"}, ()
    yield "form-new-field", one | {"harm_margins": "0.1"}, ()
    yield (
        "form-groups-in-a-plan-without-groups",
        grouped(one, (15, 2, "pass>pass*2")) | {"grouped": False},
        (),
    )
    yield "form-slot-without-a-run", one | {"record_problem": "slot_without_a_run"}, ()
    yield "groups-left-out", one | {"grouped": True}, ()
    yield "more-outcomes-than-planned", one | {"planned_cases": 29}, ()
    yield "form-no-screen-requires", two, ("screen_requires",)
    held_in, held_out = two["stages"]["held_in"], two["stages"]["held_out"]
    changes: dict[str, dict[str, Any]] = {
        "no-screen": {key: value for key, value in held_in.items() if key != "screen"},
        "no-mark": held_in | {"screen": {"other_claims_passed": True}},
        "no-other-claims": held_in | {"screen": {"passed": False}},
        "other-claims-is-text": held_in
        | {"screen": held_in["screen"] | {"other_claims_passed": "no"}},
        "no-status": {key: value for key, value in held_in.items() if key != "status"},
        "status-unknown": held_in | {"status": "paused"},
    }
    for name, changed in changes.items():
        stages = {"held_in": changed, "held_out": held_out}
        yield f"form-{name}", two | {"stages": stages}, ()


def _refused(tables: Tables) -> list[dict[str, Any]]:
    equal = "pass>pass*30"
    equal_30, bad_loss = f"30 {equal}", "pass>pass*22 pass>infra*8"
    complete = {"screen_requires": ["data_completeness"]}
    one, up = not_worse(30, equal), better(30, equal)
    two = staged(up, equal_30, equal_30)
    bad, bad_input = {"one_means": "bad_event"}, {"one_means_of_the_input": "bad_event"}
    limited = {"violation_rate": {"max_violations": 1, "blanks": "count_as_failures"}}
    cases: list[tuple[str, dict[str, Any], tuple[str, ...]]] = [
        ("meaning-absent", one, ("one_means",)),
        ("meaning-unknown", one | {"one_means": "good"}, ()),
        ("meaning-pass-violation-1", one | {"violation_value": 1}, ()),
        ("meaning-violation-value-null", one | {"violation_value": None}, ()),
        ("meaning-bad-event-violation-0", bad | limited | {"violation_value": 0}, ()),
        ("meaning-of-the-input-absent", harm(30, equal) | {"one_means_of_the_input": None}, ()),
        (
            "meaning-of-the-input-is-different",
            harm(30, equal) | bad_input,
            (),
        ),
        ("bad-event-non-regression", one | bad, ()),
        ("bad-event-improvement", up | bad, ()),
        ("bad-event-harm-margin", harm(30, equal) | bad | bad_input, ()),
        ("harm-margin-with-question", one | {"harm_margin": "0.1"}, ()),
        ("question-absent", one, ("question",)),
        ("three-arms", one | {"control_arm": True}, ()),
        ("error-absent-in-a-record", one, ("error_per_direction",)),
        ("error-zero", up | {"error_per_direction": "0"}, ()),
        ("error-0.051", up | {"error_per_direction": "0.051"}, ()),
        ("error-0.049-non-regression", one | {"error_per_direction": "0.049"}, ()),
        ("error-0.025-non-regression", one | {"error_per_direction": "0.025"}, ()),
        ("error-0.025-harm-margin", harm(30, equal, error_per_direction="0.025"), ()),
        ("threshold-absent", one, ("improvement_threshold",)),
        ("threshold-1", up | {"improvement_threshold": "1"}, ()),
        ("threshold-0.050001-non-regression", one | {"improvement_threshold": "0.050001"}, ()),
        ("threshold-0.1-non-regression", one | {"improvement_threshold": "0.1"}, ()),
        ("margin-absent", one, ("margin",)),
        ("margin-for-improvement", up | {"margin": "0.1"}, ()),
        ("margin-0.200001", one | {"margin": "0.200001"}, ()),
        ("harm-margin-0.200001", harm(30, equal, harm_margin="0.200001"), ()),
        ("missing-outcomes-absent-in-a-record", one, ("missing_outcomes",)),
        ("missing-outcomes-unknown", one | {"missing_outcomes": "ignore"}, ()),
        ("decline-not-reachable", not_worse(2, "pass>pass*2"), ()),
        (
            "decline-not-reachable-in-held-out",
            marked(staged(one, equal_30, "3 pass>pass*3"), tables),
            (),
        ),
        ("minimum-pairs-0", up | {"minimum_pairs": 0}, ()),
        ("minimum-pairs-1.5", up | {"minimum_pairs": 1.5}, ()),
        ("minimum-pairs-for-non-regression", one | {"minimum_pairs": 20}, ()),
        ("minimum-pairs-for-harm-margin", harm(30, equal, minimum_pairs=20), ()),
        (
            "screen-claim-for-non-regression",
            staged(one | {"screen_requires": ["target_improvement"]}, equal_30, equal_30),
            (),
        ),
        ("case-drop-rate-absent", staged(up | complete, equal_30, equal_30), ()),
        (
            "case-drop-rate-1",
            staged(up | complete | {"maximum_case_drop_rate": "1"}, equal_30, equal_30),
            (),
        ),
        ("goppi-without-stages", one | {"source": "goppi"}, ()),
        ("goppi-without-stages-improvement", up | {"source": "goppi"}, ()),
        ("goppi-without-held-out", _without_stage(staged(up, equal_30, equal_30)), ()),
        ("screen-claim-unknown", two | {"screen_requires": ["critical"]}, ()),
        ("minimum-pairs-absent", up, ("minimum_pairs",)),
        *_wrong_forms(one, up, marked(staged(up, equal_30, equal_30), tables)),
        ("two-stages-external", staged(one, equal_30, equal_30) | {"source": "external"}, ()),
        ("two-stages-eosa", staged(up, equal_30, equal_30) | {"source": "eosa"}, ()),
        ("groups-only-in-held-in", marked(_groups_in(one, "held_in"), tables), ()),
        ("groups-only-in-held-out", marked(_groups_in(up, "held_out"), tables), ()),
        ("outcomes-of-a-stage-not-run", _not_evaluated(up, "held_out", "not_run"), ()),
        ("outcomes-of-a-closed-stage", _not_evaluated(up, "held_out", "closed"), ()),
        ("outcomes-of-a-closed-held-in", _not_evaluated(one, "held_in", "closed"), ()),
        ("first-code-kind-before-margin", one | bad | {"margin": "0.3"}, ()),
        ("first-code-form-before-limit", one | {"margin": "0.30"}, ()),
        ("first-code-error-before-margin", one | {"error_per_direction": "0.1", "margin": "1"}, ()),
    ]
    for text in ("-0", "0.10", "0.0", "1e-1", "-0.1", "0.0500001", 0.1):
        cases.append((f"form-margin-{text!r}", one | {"margin": text}, ()))
    for name in ("error_per_direction", "improvement_threshold"):
        cases.append((f"form-{name}", one | {name: "0.050"}, ()))
    cases.append(("form-harm-margin", harm(30, equal, harm_margin="0.10"), ()))
    for problem in (
        "case_that_is_not_planned",
        "two_records_for_one_slot",
        "case_without_group_in_a_plan_with_groups",
        "one_run_for_two_arms",
    ):
        cases.append((f"record-{problem}", one | {"record_problem": problem}, ()))
    for name, given in (
        ("changed-to-passed", staged(up, "30 fail>pass*12 pass>pass*18", equal_30, other=False)),
        ("changed-to-not-passed", staged(up, "30 fail>pass*12 pass>pass*18", "not_run")),
        ("changed-to-passed-non-regression", staged(one, f"30 {bad_loss}", "not_run")),
    ):
        cases.append((f"screen-mark-{name}", marked(given, tables, wrong=True), ()))
    rows: list[dict[str, Any]] = []
    for name, given, without in cases:
        shown = {key: value for key, value in given.items() if key not in without}
        code = refusal(shown, tables)
        if code is None:
            raise ValueError(f"{name}: the input is not refused")
        row = {"name": name, "input": shown, "code": code}
        rows.append(row | ({"eosa_check": "failed"} if code == "SCREEN_DOES_NOT_AGREE" else {}))
    return rows


def _planning(tables: Tables) -> list[dict[str, Any]]:
    """Say at the lock if a test without a changed case can give `not_worse`."""
    base = not_worse(0)
    plans = [
        ("cases-14", not_worse(14, "pass>pass*14")),
        ("cases-15", not_worse(15, "pass>pass*15")),
        ("cases-30-margin-0", not_worse(30, "pass>pass*30", margin="0")),
        ("cases-300", not_worse(300, "pass>pass*300")),
        ("groups-10", grouped(base | {"improvement_threshold": "0"}, (10, 3, "pass>pass*3"))),
        ("groups-40", grouped(base, (40, 3, "pass>pass*3"))),
    ]
    rows: list[dict[str, Any]] = []
    for name, given in plans:
        reached = Test(given, tables).seen[None].exceeds("strict", below(given["margin"]))
        units = [
            {"count": group.get("count", group["planned_cases"]), "cases": group["planned_cases"]}
            for group in given.get("groups", [])
        ] or [{"count": given["planned_cases"], "cases": 1}]
        rows.append(
            {
                "name": name,
                "units": units,
                "margin": given["margin"],
                "improvement_threshold": given["improvement_threshold"],
                "notices": [] if reached else ["not_worse_not_reachable"],
            }
        )
    return rows


def _conclusions() -> Iterator[dict[str, Any]]:
    accepted = {("improvement", "better"), ("non_regression", "not_worse")}
    for question, results in RESULTS.items():
        for result in results:
            for met in (True, False):
                for check in ("passed", "failed"):
                    person = met and check == "passed" and (question, result) in accepted
                    yield {
                        "question": question,
                        "result": result,
                        "required_conditions_met": met,
                        "eosa_check": check,
                        "conclusion": "needs_human_review" if person else "refused",
                    }


NOT_READ = {
    "goppi.measurement_policy.v1",
    "goppi.local_docker_cycle_plan.v1",
    "goppi.local_docker_cycle_plan.v2",
    "goppi.local_run_result.v1",
    "goppi.local_run_result.v2",
    "goppi.local_run_result.v3",
    "goppi.local_run_view.v1",
    "goppi.local_run_view.v2",
    "goppi.local_run_view.v3",
    "goppi.local_run_view.v4",
    "goppi.local_run_view.v5",
    "statistics_synthesis_policy.v3",
    "rare_violation_upper.v2",
    "paired_binary_cluster_result.v1",
    "paired_binary_cluster_result.v2",
    "paired_binary_cluster_report.v1",
    "paired_binary_cluster_report.v2",
}
FOR_THE_GATE = {"goppi.measurement_policy.v2", "statistics_synthesis_policy.v1"}
INPUT_V1 = "goppi_eosa.paired_binary_common_input.v1"
PAIRS = {
    "statistics_synthesis_policy.v1": INPUT_V1,
    "statistics_synthesis_policy.v4": "goppi_eosa.paired_binary_common_input.v2",
}
COUNTS_ONLY = {
    f"goppi.external_paired_{kind}.v{number}"
    for kind in ("plan", "submission")
    for number in (1, 2)
}
READ = {
    *FOR_THE_GATE,
    *PAIRS,
    *PAIRS.values(),
    *COUNTS_ONLY,
    "statistics_synthesis_policy.v2",
}
STATED, LEDGER = "stated_for_the_gate", "input_of_the_ledger"


def version_refusal(given: dict[str, Any]) -> str | None:
    """Give the code of the table of versions, or nothing if the document is read."""
    version = given.get("version")
    if version not in READ or version == INPUT_V1 and given.get("groups") is not False:
        return "VERSION_NOT_READ"
    if version in FOR_THE_GATE and given["action"] != "show" and given.get(STATED) is not True:
        return "VERSION_ONLY_FOR_THE_GATE"
    if version in PAIRS and given["action"] == "calculate" and PAIRS[version] != given.get(LEDGER):
        return "VERSIONS_NOT_FOR_EACH_OTHER"
    return None


def _versions() -> Iterator[dict[str, Any]]:
    cases: list[dict[str, Any]] = [
        {"version": version, "action": "read"}
        for version in (*sorted(NOT_READ), "statistics_synthesis_policy.v99", None)
    ]
    cases.append({"version": "goppi.measurement_policy.v2", "action": "lock"})
    cases.append({"version": "statistics_synthesis_policy.v4", "action": "calculate"})
    for action in ("lock", "continue", "show"):
        for stated in (True, False):
            gate = {"version": "goppi.measurement_policy.v2", "action": action}
            cases.append(gate | {"stated_for_the_gate": stated})
    for action in ("calculate", "show"):
        old = {"version": "statistics_synthesis_policy.v1", "action": action}
        cases.append(old | {"stated_for_the_gate": False})
    for policy in PAIRS:
        for source in PAIRS.values():
            pair: dict[str, Any] = {"version": policy, "action": "calculate"}
            pair["input_of_the_ledger"] = source
            if policy in FOR_THE_GATE:
                pair["stated_for_the_gate"] = True
            cases.append(pair)
    cases += [{"version": INPUT_V1, "action": "read", "groups": g} for g in (True, False)]
    for given in cases:
        yield {"input": given, "code": version_refusal(given)}


def _known_tables() -> Tables:
    rows = json.loads(CASE_SAMPLES.read_text())["tables"]
    return {
        (row["planned_cases"], row["threshold"], row["alpha"]): row["required_improved"]
        for row in rows
    }


class _Used(dict[tuple[int, str, str], list[int]]):
    """Keep the tables that the samples use."""

    def __init__(self, known: Tables) -> None:
        super().__init__(known)
        self.used: set[tuple[int, str, str]] = set()

    def __getitem__(self, key: tuple[int, str, str]) -> list[int]:
        self.used.add(key)
        return super().__getitem__(key)


def document() -> dict[str, Any]:
    tables = _Used(_known_tables())
    named = [
        *_sizes(),
        *_order_of_checks(),
        *_notices(),
        *_blocked_samples(),
        *_joint(),
        *_outcome_rows(),
        *_improvement(),
        *_values(),
        *_groups(),
        *_stages_non_regression(),
        *_stages_improvement(),
    ]
    samples: list[dict[str, Any]] = [
        {
            "name": n,
            "text": text,
            "input": marked(given, tables),
            "expected": expected(given, tables),
        }
        for n, text, given in named
    ]
    harms: list[dict[str, Any]] = []
    for name, text, given in _harm():
        found = expected(given, tables)
        finding, code, conclusion = HARM[found["reason"]]
        found |= {"finding": finding, "code": code, "conclusion": conclusion}
        harms.append({"name": name, "text": text, "input": given, "expected": found})
    for sample in (*samples, *harms):
        if code := refusal(sample["input"], tables):
            raise ValueError(f"{sample['name']}: the input is refused with {code}")
    refused, planning = _refused(tables), _planning(tables)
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
            {"planned_cases": n, "threshold": t, "error": e, "required_improved": tables[n, t, e]}
            for n, t, e in sorted(
                tables.used, key=lambda key: (key[0], Decimal(key[1]), Decimal(key[2]))
            )
        ],
        "samples": samples,
        "harm_samples": harms,
        "planning": planning,
        "refused": refused,
        "conclusions": list(_conclusions()),
        "versions": list(_versions()),
    }


def render() -> str:
    with localcontext() as context:
        context.prec = case_rule.DIGITS
        return json.dumps(document(), indent=1, ensure_ascii=False) + "\n"


if __name__ == "__main__":
    sys.stdout.write(render())
