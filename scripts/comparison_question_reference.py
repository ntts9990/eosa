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
CONTRACT = ROOT / "docs/contract/COMPARISON_QUESTION_V1.md"
CASE_SAMPLES = ROOT / "fixtures/conformance/paired-case-decision-v1/samples.json"
ERROR = "0.05"
SMALLEST_ERROR = Decimal("0.000001")
LARGEST_ERROR = LARGEST_WORSE_THRESHOLD = Decimal("0.05")
LARGEST_NUMBER = 9007199254740991  # The programs read larger numbers differently.
LARGEST_MARGIN = Decimal("0.2")
SHORTEST = re.compile(r"(0|[1-9][0-9]*)(\.[0-9]{0,5}[1-9])?")
STAGES = ("held_in", "held_out")
LOCKED_TEXTS = ("error_per_direction", "improvement_threshold", "margin", "harm_margin")
ARMS = ("baseline", "candidate")
CALCULATED_CLAIMS = ("target_improvement", "data_completeness")
ACCEPTED = {("improvement", "better"), ("non_regression", "not_worse")}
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
            rows = [(r["baseline"], r["candidate"], int(r["cases"])) for r in group["outcomes"]]
            size = int(group["planned_cases"])
            silent = size - sum(row[2] for row in rows)
            if silent:
                rows.append((NO_RECORD, NO_RECORD, silent))
            self.groups.append((int(group["count"]), size, rows))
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
            {name: given["stages"][name] for name in STAGES}
            if self.staged
            else {None: given | {"status": "evaluated"}}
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
        if self.given["independence_declared"] is not True:
            return False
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
    main = test.seen[test.main]
    last_name: str | None = "held_out" if test.staged else None
    last = test.seen.get(last_name)
    enough = test.enough(main)

    def positive(reading: str) -> bool:
        if last is None:
            return False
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
        stop_stage = test.main if not main.exceeds("strict", test.decline) else last_name
        return ("not_available", "stopped_baseline_without_mixed_order", stop_stage), False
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


def conclusion(given: dict[str, Any], result: str, check: str) -> tuple[str, str | None]:
    """Follow the table of the conclusion for a record of goppi. The first line applies."""
    if check != "passed":
        return "refused", "check_failed"
    if (given["question"], result) not in ACCEPTED:
        return "refused", "result_not_accepted"
    first, last = given["stages"]["held_in"], given["stages"]["held_out"]
    claims = [stage for stage in (first.get("screen", {}), last) if "other_claims_passed" in stage]
    if not all(stage["other_claims_passed"] for stage in claims):
        return "refused", "required_condition_not_met"
    return "needs_human_review", None


def _blocked(test: Test) -> list[str]:
    """Find what could prevent `not_worse`: the stops, the blanks, or only the two together."""

    def clear(reading: str) -> bool:
        if test.staged and not test.given["stages"]["held_in"]["screen"]["other_claims_passed"]:
            return False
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


def _answer(test: Test) -> tuple[Answer, list[str]]:
    """Give the answer, and the notices that depend on the question."""
    if test.question == "improvement":
        found, depends = improvement(test)
        return found, ["depends_on_stopped_baseline"] if depends else []
    found = non_regression(test)
    notices = _blocked(test) if found[0] == "inconclusive" else []
    if found[0] == "not_worse" and _weak_baseline(test):
        notices.append("weak_baseline")
    if test.harm and not _reachable(test.seen[None], test.harm):
        notices.append("harm_not_reachable")
    return found, notices


def expected(given: dict[str, Any], tables: Tables) -> dict[str, Any]:
    test = Test(given, tables)
    (result, reason, stage), notices = _answer(test)
    seen = test.seen.get(stage)
    if given["source"] != "goppi" and seen and any(what == "fail" for _, what, _ in seen.slots()):
        notices.append("failure_without_reason")
    if given["mixed_order_kept"] is not True:
        notices.append("order_not_kept")
    answer: dict[str, Any] = {"result": result, "reason": reason, "stage": stage}
    answer["notices"] = notices
    if given["source"] == "goppi":
        found, why = conclusion(given, result, "passed")
        answer |= {"conclusion": found, "conclusion_reason": why}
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


ANY_NAME = "*"  # As a name: each other name. As a form: nobody looks into the value.
TEXT, NUMBER, FLAG, MARK = (str,), (int, float), (bool,), (bool, type(None))
ROW = {"baseline": TEXT, "candidate": TEXT, "cases": NUMBER}
SHOWN_ROW = ROW | {"without_run": [TEXT]}
GROUP = {"count": NUMBER, "planned_cases": NUMBER, "outcomes": [SHOWN_ROW]}
UNITS = {"planned_cases": NUMBER, "outcomes": [SHOWN_ROW], "groups": [GROUP]}
STAGE = {"status": TEXT, **UNITS}
SCREEN = {"passed": FLAG, "other_claims_passed": FLAG}
FORM: dict[str, Any] = {
    **dict.fromkeys(("one_means", "one_means_of_the_input", "question", "missing_outcomes"), TEXT),
    **dict.fromkeys((*LOCKED_TEXTS, "maximum_case_drop_rate", "source", "record_problem"), TEXT),
    **dict.fromkeys(("minimum_pairs", "violation_value"), NUMBER),
    **dict.fromkeys(("independence_declared", "mixed_order_kept"), MARK),
    **dict.fromkeys(("control_arm", "grouped"), FLAG),
    "violation_rate": (dict,),
    "screen_requires": [TEXT],
    "stages": {
        "held_in": STAGE | {"screen": SCREEN},
        "held_out": STAGE | {"other_claims_passed": FLAG},
        ANY_NAME: ANY_NAME,
    },
    **UNITS,
}


def _fits(value: Any, form: Any) -> bool:
    """Check the names and the types of the fields."""
    if form == ANY_NAME:
        return True
    if type(value) in NUMBER and abs(value) > LARGEST_NUMBER:
        return False
    if type(form) is tuple:
        return type(value) in form
    if type(value) is not type(form):
        return False
    if type(form) is list:
        return all(_fits(item, form[0]) for item in value)
    other = form.get(ANY_NAME, ())  # An unknown name has no permitted type.
    return all(_fits(held, form.get(name, other)) for name, held in value.items())


def refusal(given: dict[str, Any], tables: Tables) -> str | None:
    """Give the one code of the text, or nothing: the form first, then the table in its order."""
    if not _fits(given, FORM) or not _has_form(given):
        return "RECORD_FORM_INVALID"
    if code := next(_value_refusals(given), None):
        return code
    return _stage_refusal(given) or _record_refusal(given, tables)


def _codes_of(place: str) -> set[str]:
    """Read the column "Where" of the table of refusals: the codes that apply at this place."""
    table = CONTRACT.read_text().split("\n### Refused before the calculation\n")[1]
    rows = [line.split(" | ") for line in table.split("\n### ")[0].splitlines()]
    return {
        row[0].strip("| `") for row in rows if row[0][:3] == "| `" and place in row[-1].lower()
    }


COMPARE: dict[str, Any] = {
    **dict.fromkeys(("harm_margin", "missing_outcomes", "question"), TEXT),
    "minimum_pairs": NUMBER,
}
POLICY_FORM: dict[str, Any] = {
    "schema": TEXT,
    "one_means": TEXT,
    "compare_versions": COMPARE,
    # The contracts of these blocks check their content, with their own codes.
    **dict.fromkeys(("violation_rate", "multiverse", "test_family"), ANY_NAME),
}


def policy_refusal(policy: dict[str, Any]) -> str | None:
    """Give the code when eosa reads a policy. Only the lines for a policy apply."""
    compare = policy.get("compare_versions")
    known: dict[str, Any] = policy if compare is not None else policy | {"compare_versions": {}}
    if (
        not _fits(known, POLICY_FORM)
        or any(name not in policy for name in ("compare_versions", "violation_rate"))
        or compare is not None and "harm_margin" not in compare
    ):
        return "RECORD_FORM_INVALID"
    means = known.get("one_means")
    given: dict[str, Any] = {"one_means": means, "one_means_of_the_input": means}
    given.update(compare or {})
    applies = _codes_of("policy")
    return next((code for code in _value_refusals(given) if code in applies), None)


def _value_refusals(given: dict[str, Any]) -> Iterator[str]:  # noqa: C901, PLR0912
    harm, question = given.get("harm_margin"), given.get("question")
    means, counted = given.get("one_means"), given.get("violation_value")
    stated = given.get("one_means_of_the_input", None if _is_policy(given) else means)
    if means not in ("pass", "bad_event") or stated not in ("pass", "bad_event"):
        yield "OUTCOME_MEANING_REQUIRED"
    if stated != means or counted is not None and counted != (means == "bad_event"):
        yield "OUTCOME_MEANING_MISMATCH"
    if means == "bad_event" and (question is not None or harm is not None):
        yield "COMPARISON_NEEDS_PASS_OUTCOMES"
    if harm is not None and question is not None:
        yield "HARM_MARGIN_WITH_QUESTION"
    if harm is None and question not in RESULTS:
        yield "QUESTION_REQUIRED"
    if given.get("control_arm") and question == "non_regression":
        yield "CONTROL_ARM_NOT_ALLOWED"
    texts = [name for name in (*LOCKED_TEXTS, "maximum_case_drop_rate") if name in given]
    if not all(SHORTEST.fullmatch(given[name]) for name in texts):
        yield "DECIMAL_TEXT"
        return  # The lines below read the numbers.
    number = {name: Decimal(given[name]) for name in texts}
    strict = question != "improvement"
    error, limit = number.get("error_per_direction"), number.get("improvement_threshold")
    lowest = LARGEST_ERROR if strict else SMALLEST_ERROR
    if error is None or not lowest <= error <= LARGEST_ERROR:
        yield "ERROR_INVALID"
    highest = LARGEST_WORSE_THRESHOLD if strict else Decimal(1) - Decimal("0.000001")
    if question is not None and limit is None or limit is not None and limit > highest:
        yield "IMPROVEMENT_THRESHOLD_INVALID"
    if question == "non_regression" and "margin" not in given:
        yield "MARGIN_REQUIRED"
    if question == "improvement" and "margin" in given:
        yield "MARGIN_NOT_ALLOWED"
    if number.get("harm_margin", number.get("margin", Decimal(0))) > LARGEST_MARGIN:
        yield "MARGIN_TOO_LARGE"
    missing = given.get("missing_outcomes", None if harm or question else "refuse")
    if missing not in ("count_against_candidate", "refuse"):
        yield "MISSING_OUTCOMES_INVALID"
    pairs = given.get("minimum_pairs")
    if (pairs is None) == (question == "improvement") or pairs is not None and not _whole(pairs):
        yield "MINIMUM_PAIRS_INVALID"


def _whole(value: float) -> bool:
    """Say if a number is 1 or more, without a fraction. 1.0 and 1 are the same number."""
    return value >= 1 and value == int(value)


def _stage_refusal(given: dict[str, Any]) -> str | None:
    stages: dict[str, Any] | None = given.get("stages")
    source = given.get("source")
    if source == "goppi" and set(stages or {}) != set(STAGES):
        return "STAGES_REQUIRED"
    if source in ("external", "eosa") and stages is not None:
        return "STAGES_NOT_ALLOWED"
    required = given.get("screen_requires", [])
    allowed = CALCULATED_CLAIMS if given.get("question") == "improvement" else ()
    if any(name not in allowed for name in required):
        return "SCREEN_CLAIM_NOT_ALLOWED"
    rate = given.get("maximum_case_drop_rate")
    if "data_completeness" in required and (rate is None or Decimal(rate) >= 1):
        return "CASE_DROP_RATE_INVALID"
    found: list[dict[str, Any]] = [stages[name] for name in STAGES] if stages is not None else []
    for stage in found:
        shown: list[dict[str, Any]] = [stage, *stage.get("groups", [])]
        if stage.get("status") in ("not_run", "closed") and any("outcomes" in s for s in shown):
            return "OUTCOMES_WITHOUT_EVALUATION"
    return None


def _record_refusal(  # noqa: PLR0911
    given: dict[str, Any], tables: Tables
) -> str | None:
    stages = [given["stages"][name] for name in STAGES] if "stages" in given else [given]
    units = [unit for stage in stages for unit in stage.get("groups", [stage])]
    found = {PROBLEMS[given["record_problem"]]} if "record_problem" in given else set[str]()
    if given["grouped"] and any("groups" not in stage for stage in stages):
        found.add("GROUP_REQUIRED")
    if any(sum(row["cases"] for row in u.get("outcomes", [])) > u["planned_cases"] for u in units):
        found.add("CASE_NOT_PLANNED")
    for code in PROBLEM_ORDER:
        if code in found:
            return code
    main = given["stages"]["held_out"] if "stages" in given else given
    if given.get("question") == "non_regression" and not _reachable(
        _planned_only(main, given, tables), given["improvement_threshold"]
    ):
        return "DECLINE_NOT_REACHABLE"
    return "SCREEN_DOES_NOT_AGREE" if marked(given, tables) != given else None


def _planned_only(stage: dict[str, Any], given: dict[str, Any], tables: Tables) -> Evidence:
    """Give the planned units of a stage without an outcome."""
    empty: dict[str, Any] = {"outcomes": []}
    if "groups" in stage:
        return Evidence({"groups": [group | empty for group in stage["groups"]]}, given, tables)
    return Evidence({"planned_cases": stage["planned_cases"]} | empty, given, tables)


PROBLEM_ORDER = (
    "GROUP_REQUIRED",
    "CASE_IN_TWO_STAGES",
    "CASE_NOT_PLANNED",
    "SLOT_RECORDED_TWICE",
    "ONE_RUN_FOR_TWO_ARMS",
)
FORM_PROBLEMS = (
    "slot_without_a_run",
    "case_name_two_times_in_one_stage",
    "repeat_below_0",
    "repeat_with_a_fraction",
    "unknown_arm",
)
PROBLEMS = {
    "case_name_in_two_stages": "CASE_IN_TWO_STAGES",
    "case_that_is_not_planned": "CASE_NOT_PLANNED",
    "two_records_for_one_slot": "SLOT_RECORDED_TWICE",
    "case_without_group_in_a_plan_with_groups": "GROUP_REQUIRED",
    "one_run_for_two_arms": "ONE_RUN_FOR_TWO_ARMS",
}


def _is_policy(given: dict[str, Any]) -> bool:
    return "harm_margin" in given and "question" not in given


def _has_form(given: dict[str, Any]) -> bool:
    """Say if each field is there that must be there, and no field that is not permitted.

    A field whose condition is in another line of the table is not looked at here.
    """
    goppi, policy = given.get("source") == "goppi", _is_policy(given)
    marks = ("independence_declared", "mixed_order_kept", "control_arm", "grouped")
    required = given.get("screen_requires", [])
    if (
        given.get("source") not in (("eosa",) if policy else ("goppi", "external", "eosa"))
        or any(name not in given for name in marks)
        or ("screen_requires" in given) != goppi
        or len(set(required)) < len(required)
        or "maximum_case_drop_rate" in given and "data_completeness" not in required
        or policy and set(given) & {"improvement_threshold", "margin"}
    ):
        return False
    if goppi and "stages" not in given:  # Then the fourth condition does not look at the cases.
        return True
    if given.get("record_problem") in FORM_PROBLEMS:
        return False
    if "stages" not in given:
        return _units_have_form(given, given["grouped"], evaluated=True)
    known = [name for name in STAGES if name in given["stages"]]
    if set(given) & set(UNITS) or not all(_stage_has_form(name, given) for name in known):
        return False
    return not goppi or all(_runs_have_form(given["stages"][name], given) for name in known)


def _runs_have_form(stage: dict[str, Any], given: dict[str, Any]) -> bool:
    """Say if goppi names the run of each slot that is not a blank."""
    question = given.get("question", "non_regression")
    return all(
        slot_class(row[arm], arm, question) == "blank"
        for unit in stage.get("groups", [stage])
        for row in unit.get("outcomes", [])
        for arm in row.get("without_run", [])
    )


def _stage_has_form(name: str, given: dict[str, Any]) -> bool:
    stage = given["stages"][name]
    evaluated = stage.get("status") == "evaluated"
    claims = "screen" if name == "held_in" else "other_claims_passed"
    return (
        stage.get("status") in ("evaluated", "not_run", "closed")
        and (claims in stage) == evaluated
        and set(stage.get("screen", SCREEN)) == set(SCREEN)
        and _units_have_form(stage, given["grouped"], evaluated)
    )


def _units_have_form(shown: dict[str, Any], grouped: bool, evaluated: bool) -> bool:
    units = shown.get("groups", [shown])
    if "groups" in shown:
        if not grouped or not units or set(shown) & {"planned_cases", "outcomes"}:
            return False
        if not all("count" in unit and _whole(unit["count"]) for unit in units):
            return False
    return all(
        "planned_cases" in unit
        and _whole(unit["planned_cases"])
        and ("outcomes" in unit or not evaluated)
        and all(set(ROW) <= set(row) and _whole(row["cases"]) for row in unit.get("outcomes", []))
        for unit in units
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


def staged(  # noqa: PLR0913
    given: dict[str, Any], held_in: str, held_out: str, other: bool = True, last: bool = True
) -> Any:
    """Replace the cases by two stages. Each stage is a state, or a size and the outcomes.

    A state can have a size: `closed 20`. `other` and `last` are `other_claims_passed`
    of held_in and of held_out: false after a critical failure.
    """

    def stage(text: str) -> dict[str, Any]:
        first, *rows = text.split()
        if first in ("closed", "not_run"):
            return {"status": first, "planned_cases": int(rows[0]) if rows else 30}
        return {"status": "evaluated"} | _planned(int(first), tuple(rows))

    first = stage(held_in)
    if first["status"] == "evaluated":
        first["screen"] = {"passed": other, "other_claims_passed": other}
    requires = ["target_improvement"] if given["question"] == "improvement" else []
    second = stage(held_out)
    if second["status"] == "evaluated":
        second["other_claims_passed"] = last
    stages = {"held_in": first, "held_out": second}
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
        "minimum-pairs-largest-number",
        "The largest number of a document is accepted. The test has too few pairs for it.",
        better(30, "fail>pass*12", "pass>pass*18", minimum_pairs=LARGEST_NUMBER),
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

    def case(  # noqa: PLR0913
        name: str,
        text: str,
        held_in: str,
        held_out: str,
        other: bool = True,
        last: bool = True,
        **changes: Any,
    ) -> Named:
        given = staged(base | changes, held_in, held_out, other, last)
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
    yield case(
        "critical-failure-in-held-out",
        "The result stays not_worse. The critical failure of held_out refuses the change.",
        equal,
        equal,
        last=False,
    )
    yield case(
        "not-independent",
        "Without a declared independence the screen does not pass, and the reason stays that one.",
        equal,
        "not_run",
        independence_declared=None,
    )
    for name, state in (("evaluated", equal), ("not-run", "not_run")):
        yield case(
            f"screen-not-passed-held-out-{name}",
            "held_in is equal, but it had a critical failure.",
            equal,
            state,
            other=False,
        )
    yield case(
        "screen-not-passed-and-hidden-decline",
        "A critical failure, and the blanks of held_in prevent not_worse. The blanks are named.",
        "30 pass>pass*23 pass>fail*6 pass>infra",
        "not_run",
        other=False,
    )
    for name, ran in (("groups", True), ("groups-held-out-not-run", False)):
        yield (
            f"stages-not-worse-{name}",
            "Each stage has 15 groups of two equal cases. A stage that was not run has them too.",
            _groups_in_both(base, ran, outcomes=False),
        )
    for source, reason in (("goppi", "infra"), ("goppi", "abstained"), ("external", "fail")):
        rows = ("pass>pass*29", f"pass>{reason}")
        given = not_worse(30, *rows)
        if source == "goppi":
            given = staged(base, f"30 {' '.join(rows)}", equal)
        yield (
            f"no-run-for-{reason}-{source}",
            "The run of one candidate slot is null. This is no refusal.",
            _without_run(given, reason),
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
        name: str,
        text: str,
        held_in: str,
        held_out: str,
        other: bool = True,
        last: bool = True,
        **changes: Any,
    ) -> Named:
        given = staged(better(0, **changes), held_in, held_out, other, last)
        return f"stages-better-{name}", text, given

    yield case("met", "held_in meets the rule, and held_out is positive.", met, up)
    yield case(
        "critical-failure-in-held-out",
        "The result stays better. The critical failure of held_out refuses the change.",
        met,
        up,
        last=False,
    )
    yield case(
        "not-independent",
        "Without a declared independence the screen does not pass, and the reason stays that one.",
        met,
        "not_run",
        independence_declared=None,
    )
    yield case("minimum-pairs-1.0", "1.0 and 1 are the same number.", met, up, minimum_pairs=1.0)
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
    yield case("screen-not-passed", "held_in had a critical failure.", met, up, other=False)
    yield case(
        "screen-not-passed-held-out-not-run",
        "held_in had a critical failure, so held_out was not run.",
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
        "harm-30-with-a-limit",
        "The policy also has a limit on violations, and its violation_value agrees.",
        harm(30, "pass>pass*30", violation_value=0),
    )
    yield (
        "harm-30-three-arms",
        "The input comes from a test with a third arm.",
        harm(30, "pass>pass*30", control_arm=True),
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


def _single_rules() -> Iterator[Named]:
    """Give a sample for each rule that a program could change without another sample."""
    yield (
        "decline-only-by-stops-and-blanks-together",
        "Five stops and five blanks. Only the two together hide a decline.",
        not_worse(82, "pass>pass*72", "agent_timeout>fail*5", "pass>infra*5"),
    )
    yield (
        "weak-baseline-refuse",
        "The two versions fail each case, and no outcome is missing. A failure is not a blank.",
        not_worse(30, "fail>fail*30", missing_outcomes="refuse"),
    )
    yield (
        "not-weak-decline-by-stops-and-blanks",
        "If the new version failed each case, the stops and the blanks would hide a decline.",
        not_worse(82, "fail>fail*72", "agent_timeout>pass*5", "infra>pass*5"),
    )
    yield (
        "not-weak-margin-by-stops-and-blanks",
        "If the new version failed each case, a stop and a blank would prevent the answer.",
        not_worse(30, "fail>fail*28", "agent_timeout>pass", "infra>pass"),
    )
    for kind, make in (("not-worse", not_worse), ("better", better)):
        yield (
            f"{kind}-joint-blanks-before-a-decline",
            "Seven failures, and three cases with two blanks. The blanks can hide improved cases.",
            make(30, "pass>pass*20", "pass>fail*7", "infra>infra*3"),
        )
    yield (
        "stop-and-blank-in-one-case",
        "The old version stopped, and the outcome of the new version is missing.",
        not_worse(30, "pass>pass*29", "agent_timeout>infra"),
    )
    yield (
        "groups-of-one-case",
        "Each group has one case, so the rule for cases applies.",
        grouped(not_worse(0), (30, 1, "pass>pass")),
    )
    yield (
        "error-0.000001",
        "The smallest error is accepted.",
        better(300, "fail>pass*200", "pass>pass*100", error_per_direction="0.000001"),
    )
    yield (
        "three-arms-improvement",
        "A plan for improvement can have a third arm.",
        better(30, "fail>pass*12", "pass>pass*18", control_arm=True),
    )
    given = not_worse(30, "pass>pass*30")
    given["outcomes"][0]["without_run"] = ["baseline", "candidate"]
    yield "run-unknown-external", "The runs of an external test can be unknown.", given


def _reversed_stages(record: dict[str, Any]) -> dict[str, Any]:
    """Put held_out before held_in in the JSON object; stage order must not depend on key order."""
    stages = record["stages"]
    return record | {"stages": {"held_out": stages["held_out"], "held_in": stages["held_in"]}}


def _single_rules_of_stages() -> Iterator[Named]:
    equal, up = "30 pass>pass*30", "30 fail>pass pass>pass*29"
    stop, blank = "30 agent_timeout>pass*10 pass>pass*20", "30 fail>infra*10 pass>pass*20"
    lost, worse = "30 fail>pass*12 pass>pass*17 pass>infra", "30 pass>fail*12 pass>pass*18"
    none: dict[str, Any] = {"screen_requires": []}
    for name, text, held_in in (
        ("stops", "The old version stopped on ten cases. The recorded values improve.", stop),
        ("blanks", "Ten outcomes are missing. No recorded value improves.", blank),
    ):
        yield f"stages-better-screen-by-{name}", text, staged(better(0), held_in, up)
        plan = staged(better(0, **none), held_in, equal)
        yield f"stages-better-nothing-required-{name}", f"{text} Nothing is required.", plan
    yield (
        "stages-better-minimum-pairs-at-the-limit",
        "held_in has 30 complete pairs, and the plan needs 30.",
        staged(better(0, minimum_pairs=30), "30 fail>pass*12 pass>pass*18", up),
    )
    yield (
        "stages-better-minimum-pairs-blank-of-the-old-version",
        "Two outcomes of the old version are missing, so held_in has 28 complete pairs.",
        staged(better(0, minimum_pairs=29), "30 fail>pass*12 pass>pass*16 infra>pass*2", up),
    )
    yield (
        "stages-not-worse-screen-by-stops-and-blanks-together",
        "held_in has four stops and four blanks. Only the two together hide a decline.",
        staged(not_worse(0), "30 agent_timeout>fail*4 pass>infra*4 pass>pass*22", equal),
    )
    yield (
        "stages-not-worse-refuse-without-a-blank",
        "The plan refuses missing outcomes, and there is none.",
        staged(not_worse(0, missing_outcomes="refuse"), equal, equal),
    )
    yield (
        "stages-better-held-out-equal-reversed-keys",
        "held_out comes before held_in in JSON keys. Stage order still gives unchanged.",
        _reversed_stages(staged(better(0), "30 fail>pass*12 pass>pass*18", equal)),
    )
    yield (
        "stages-not-worse-held-in-small-reversed-keys",
        "held_out comes before held_in in JSON keys. Only held_out checks reachability.",
        _reversed_stages(staged(not_worse(0), "3 pass>pass*3", equal)),
    )
    yield (
        "stages-not-worse-held-out-worse-with-a-stop",
        "Only held_out has stops of the old version. Removing them makes not_worse possible.",
        staged(not_worse(0), equal, "30 pass>pass*22 agent_timeout>agent_timeout*8"),
    )
    yield (
        "stages-not-worse-screen-not-passed-held-out-blanks",
        "held_in had a critical failure. Removing held_out blanks still blocks not_worse.",
        staged(not_worse(0), equal, "30 pass>pass*22 pass>infra*8", other=False),
    )
    yield (
        "stages-not-worse-screen-not-passed-held-out-stops",
        "held_in had a critical failure. Removing held_out stops still blocks not_worse.",
        staged(not_worse(0), equal, "30 pass>pass*22 agent_timeout>agent_timeout*8", other=False),
    )
    both_ho = "30 pass>pass*22 agent_timeout>fail*4 pass>infra*4"
    yield (
        "stages-not-worse-screen-not-passed-held-out-stops-and-blanks",
        "held_in had a critical failure. Removing stops and blanks still blocks not_worse.",
        staged(not_worse(0), equal, both_ho, other=False),
    )
    yield (
        "stages-better-held-in-by-a-stop-order-unknown",
        "Only held_in depends on stopped baselines, and order is unknown. Stage is held_in.",
        staged(better(0, mixed_order_kept=None), stop, up),
    )
    for name, order in (("kept", True), ("unknown", None)):
        yield (
            f"stages-better-decline-by-stops-order-{name}",
            "held_out is positive only with the stops, and a decline without them. Line 6 or 7.",
            staged(
                better(0, mixed_order_kept=order),
                "30 fail>pass*12 pass>pass*18",
                "30 agent_timeout>pass*9 pass>fail*7 pass>pass*14",
            ),
        )
    for kind, make in (("not-worse", not_worse), ("better", better)):
        refuse = make(0, missing_outcomes="refuse")
        for name, text, given in (
            (
                "held-in-not-run",
                "same_batch did not pass, so no stage was run.",
                staged(make(0), "not_run", "not_run"),
            ),
            (
                "held-in-not-run-held-out-closed",
                "The closed stage comes first.",
                staged(make(0), "not_run", "closed"),
            ),
            (
                "decline-before-a-closed-stage",
                "held_in confirms a decline, and held_out was closed.",
                staged(make(0), worse, "closed"),
            ),
            (
                "closed-stage-before-a-refused-blank",
                "held_in has a refused blank, and held_out was closed.",
                staged(refuse, lost, "closed"),
            ),
        ):
            yield f"stages-{kind}-{name}", text, given


def _not_evaluated(given: dict[str, Any], stage: str, status: str) -> dict[str, Any]:
    """Give a record with a status that does not agree with its outcomes."""
    record = staged(given, "30 fail>pass*12 pass>pass*18", "30 pass>fail*10 pass>pass*20")
    record["stages"][stage]["status"] = status
    del record["stages"][stage]["screen" if stage == "held_in" else "other_claims_passed"]
    return record


def _without_run(record: dict[str, Any], reason: str = "") -> dict[str, Any]:
    """Say that no run is known for the candidate slots with this outcome."""
    parts = record["stages"].values() if "stages" in record else [record]
    for row in (row for part in parts for row in part.get("outcomes", [])):
        if row["candidate"] == reason:
            row["without_run"] = ["candidate"]
    return record


def _groups_in(given: dict[str, Any], stage: str) -> dict[str, Any]:
    """Give a record in which only one stage has groups."""
    record = staged(given, "30 pass>pass*30", "30 pass>pass*30")
    groups = _group_rows(((15, 2, "pass>pass*2"),))
    rest = _without_cases(record["stages"][stage])
    record["stages"][stage] = rest | {"groups": groups}
    return record | {"grouped": True}


def _groups_not_run(given: dict[str, Any]) -> dict[str, Any]:
    """Give a record in which held_out was not run, and only held_in has groups."""
    record = _groups_in(given, "held_in")
    held_out = {"status": "not_run", "planned_cases": 30}
    return record | {"stages": record["stages"] | {"held_out": held_out}}


def _groups_in_both(given: dict[str, Any], ran: bool, outcomes: bool = True) -> dict[str, Any]:
    """Give a record with groups in the two stages. held_out can be without a run."""
    first, second = (_groups_in(given, stage)["stages"][stage] for stage in STAGES)
    if not ran:
        groups = [
            group if outcomes else {k: v for k, v in group.items() if k != "outcomes"}
            for group in second["groups"]
        ]
        second = {"status": "not_run", "groups": groups}
    record = _groups_in(given, "held_in")
    return record | {"stages": {"held_in": first, "held_out": second}}


def _without_stage(record: dict[str, Any]) -> dict[str, Any]:
    return record | {"stages": {"held_in": record["stages"]["held_in"]}}


def _wrong_places(
    one: dict[str, Any], two: dict[str, Any], paused: dict[str, Any]
) -> Iterator[tuple[str, dict[str, Any], tuple[str, ...]]]:
    """Give fields at a wrong place, and stages and groups with a wrong form."""
    held_in, held_out = two["stages"]["held_in"], two["stages"]["held_out"]
    outer = two | {"stages": two["stages"] | {"held_in": held_in | {"margin": "0.1"}}}
    yield "form-margin-in-a-stage", outer, ()
    outer = two | {"stages": two["stages"] | {"held_out": held_out | {"question": "improvement"}}}
    yield "form-question-in-a-stage", outer, ()
    silent_stage = {"status": "paused", "planned_cases": 30}
    outer = paused | {"stages": paused["stages"] | {"held_out": silent_stage}}
    yield "form-status-unknown-without-outcomes", outer, ()
    in_groups = grouped(one, (15, 2, "pass>pass*2"))
    yield "form-planned-cases-next-to-groups", in_groups | {"planned_cases": 30}, ()
    yield "form-outcomes-next-to-groups", in_groups | {"outcomes": one["outcomes"]}, ()
    yield "form-groups-is-an-empty-list", in_groups | {"groups": []}, ()
    for problem in ("repeat_below_0", "repeat_with_a_fraction", "unknown_arm"):
        yield f"form-{problem.replace('_', '-')}", one | {"record_problem": problem}, ()
    yield "form-planned-cases-a-fraction", one | {"planned_cases": 30.5}, ()


def _wrong_forms(
    one: dict[str, Any], up: dict[str, Any], two: dict[str, Any]
) -> Iterator[tuple[str, dict[str, Any], tuple[str, ...]]]:
    """Give one record for each way to hide a condition: no field, another type, a new name."""
    held_in, held_out = two["stages"]["held_in"], two["stages"]["held_out"]
    bad_and_wrong = one | {"one_means": "good", "margin": "0.3", "grouped": None}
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
    not_run = staged(one, "30 pass>pass*30", "not_run")
    nulls: tuple[tuple[str, dict[str, Any]], ...] = (
        ("screen_requires", two),
        ("margin", up),
        ("minimum_pairs", one),
        ("control_arm", one),
        ("question", one),
        ("one_means", one),
        ("stages", two),
        ("stages", one),
    )
    for name, given in nulls:
        kind = f"{given['source']}-{given['question']}".replace("_", "-")
        yield f"form-null-{name.replace('_', '-')}-{kind}", given | {name: None}, ()
    yield "form-third-arm-is-text", one | {"control_arm": "no"}, ()
    yield "form-third-arm-is-text-improvement", up | {"control_arm": "no"}, ()
    large = LARGEST_NUMBER + 1
    yield "form-minimum-pairs-too-large-a-number", up | {"minimum_pairs": large}, ()
    yield "form-planned-cases-too-large-a-number", one | {"planned_cases": large}, ()
    yield "form-violation-value-too-small-a-number", one | {"violation_value": -large}, ()
    yield "form-minimum-pairs-is-true", up | {"minimum_pairs": True}, ()
    yield "form-claim-two-times", two | {"screen_requires": ["target_improvement"] * 2}, ()
    yield "form-screen-requires-external", up | {"screen_requires": []}, ()
    yield "first-code-form-before-the-table", bad_and_wrong, ()
    yield "form-drop-rate-without-its-claim", two | {"maximum_case_drop_rate": "0.1"}, ()
    yield "form-drop-rate-external", up | {"maximum_case_drop_rate": "0.1"}, ()
    policy = harm(30, "pass>pass*30")
    for name, change in (
        ("threshold", {"improvement_threshold": "0.05"}),
        ("margin", {"margin": "0.1"}),
        ("goppi", {"source": "goppi"}),
        ("external", {"source": "external"}),
    ):
        yield f"form-harm-margin-with-{name}", policy | change, ()
    yield "stages-with-same-batch", two | {"stages": two["stages"] | {"same_batch": {}}}, ()
    more = two["stages"] | {"held_back": {"planned_cases": LARGEST_NUMBER + 1}}
    yield "first-code-stages-before-the-content-of-an-additional-stage", two | {"stages": more}, ()
    yield "form-stages-is-a-list", two | {"stages": [held_in, held_out]}, ()
    yield "form-minimum-pairs-is-text", up | {"minimum_pairs": "5"}, ()
    yield "form-case-name-two-times", one | {"record_problem": FORM_PROBLEMS[1]}, ()
    yield "form-planned-cases-0", one | {"planned_cases": 0, "outcomes": []}, ()
    yield "form-cases-next-to-stages", two | {"planned_cases": 30}, ()
    for name, change in (("no-planned-cases", {}), ("planned-cases-0", {"planned_cases": 0})):
        stages = not_run["stages"] | {"held_out": {"status": "not_run"} | change}
        yield f"form-stage-not-run-{name}", not_run | {"stages": stages}, ()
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
    silent = {key: value for key, value in held_out.items() if key != "other_claims_passed"}
    ends: dict[str, dict[str, Any]] = {
        "no-other-claims": silent,
        "other-claims-is-null": held_out | {"other_claims_passed": None},
        "with-a-screen": held_out | {"screen": held_in["screen"]},
    }
    for name, changed in ends.items():
        stages = {"held_in": held_in, "held_out": changed}
        yield f"form-held-out-{name}", two | {"stages": stages}, ()


def _goppi_without_stages(
    one: dict[str, Any],
) -> Iterator[tuple[str, dict[str, Any], tuple[str, ...]]]:
    """Only the names, the types and `null` of the cases come before the absent stages."""
    record: dict[str, Any] = {**one, "source": "goppi", "screen_requires": []}
    row: dict[str, Any] = record["outcomes"][0]
    unknown = record | {"outcomes": [row | {"without_run": ["candidate"]}]}
    yield "goppi-without-stages-run-is-null", unknown, ()
    for problem in ("slot_without_a_run", "repeat_below_0", "unknown_arm"):
        name = f"first-code-stages-before-{problem.replace('_', '-')}"
        yield name, record | {"record_problem": problem}, ()
    yield "first-code-stages-before-no-planned-cases", record, ("planned_cases",)
    groups = {"groups": _group_rows(((15, 2, "pass>pass*2"),)), "grouped": True}
    yield "first-code-stages-before-cases-next-to-groups", record | groups, ()
    changes: dict[str, dict[str, Any]] = {
        "null": {"candidate": None},
        "a-wrong-type": {"candidate": 1},
        "a-new-name": {"verdict": "pass"},
    }
    for name, change in changes.items():
        wrong = record | {"outcomes": [row | change]}
        yield f"first-code-{name}-in-an-outcome-before-stages", wrong, ()


def _orders(
    one: dict[str, Any], up: dict[str, Any], two: dict[str, Any], bad: dict[str, Any]
) -> Iterator[tuple[str, dict[str, Any], tuple[str, ...]]]:
    """Give inputs with two errors, for lines whose order no other sample shows."""
    yield "first-code-kind-before-question", one | bad | {"harm_margin": "0.1"}, ()
    yield "first-code-threshold-before-margin", one, ("improvement_threshold", "margin")
    yield "first-code-margin-not-allowed-before-its-limit", up | {"margin": "0.3"}, ()
    few = not_worse(2, "pass>pass*2") | {"record_problem": "two_records_for_one_slot"}
    yield "first-code-record-before-decline-not-reachable", few, ()
    small = staged(one, "30 pass>pass*30", "3 pass>pass*3")
    small["stages"]["held_in"]["screen"]["passed"] = False
    yield "first-code-decline-not-reachable-before-the-screen", small, ()
    claims = {"screen_requires": list(CALCULATED_CLAIMS), "maximum_case_drop_rate": "0.10"}
    yield "form-maximum_case_drop_rate", two | claims, ()


def _refused(tables: Tables) -> list[dict[str, Any]]:
    equal = "pass>pass*30"
    equal_30, bad_loss = f"30 {equal}", "pass>pass*22 pass>infra*8"
    complete = {"screen_requires": ["data_completeness"]}
    one, up = not_worse(30, equal), better(30, equal)
    two = marked(staged(up, equal_30, equal_30), tables)
    paused = marked(staged(one, equal_30, "not_run"), tables)
    bad, bad_input = {"one_means": "bad_event"}, {"one_means_of_the_input": "bad_event"}
    limited: dict[str, Any] = {"violation_value": 0, "violation_rate": {"max_violations": 1}}
    cases: list[tuple[str, dict[str, Any], tuple[str, ...]]] = [
        ("meaning-absent", one, ("one_means",)),
        ("meaning-unknown", one | {"one_means": "good"}, ()),
        ("meaning-pass-violation-1", one | {"violation_value": 1}, ()),
        ("meaning-violation-value-below-0", one | {"violation_value": -1}, ()),
        ("meaning-violation-value-smallest", one | {"violation_value": -LARGEST_NUMBER}, ()),
        ("meaning-violation-value-null", one | {"violation_value": None}, ()),
        ("meaning-bad-event-violation-0", harm(30, equal) | bad | bad_input | limited, ()),
        ("meaning-of-the-input-absent", harm(30, equal), ("one_means_of_the_input",)),
        ("meaning-unknown-harm-margin", harm(30, equal) | {"one_means": "good"}, ()),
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
        (
            "decline-not-reachable-in-held-out-not-run",
            marked(staged(one, equal_30, "not_run 3"), tables),
            (),
        ),
        (
            "decline-not-reachable-in-held-out-closed",
            marked(staged(one, equal_30, "closed 3"), tables),
            (),
        ),
        ("minimum-pairs-0", up | {"minimum_pairs": 0}, ()),
        ("minimum-pairs-below-0", up | {"minimum_pairs": -1}, ()),
        ("minimum-pairs-1.5", up | {"minimum_pairs": 1.5}, ()),
        ("minimum-pairs-for-non-regression", one | {"minimum_pairs": 20}, ()),
        ("minimum-pairs-0-for-non-regression", one | {"minimum_pairs": 0}, ()),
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
        ("goppi-without-stages", one | {"source": "goppi", "screen_requires": []}, ()),
        ("goppi-without-stages-improvement", up | {"source": "goppi", "screen_requires": []}, ()),
        ("goppi-without-stages-and-cases", two, ("stages",)),
        *_goppi_without_stages(one),
        ("goppi-without-held-out", _without_stage(two), ()),
        ("screen-claim-unknown", two | {"screen_requires": ["critical"]}, ()),
        ("minimum-pairs-absent", up, ("minimum_pairs",)),
        *_wrong_forms(one, up, two),
        *_wrong_places(one, two, staged(one, equal_30, "not_run")),
        (
            "two-stages-external",
            marked(staged(one, equal_30, equal_30), tables) | {"source": "external"},
            ("screen_requires",),
        ),
        (
            "two-stages-eosa",
            marked(staged(up, equal_30, equal_30), tables) | {"source": "eosa"},
            ("screen_requires",),
        ),
        ("case-in-two-stages", two | {"record_problem": "case_name_in_two_stages"}, ()),
        ("case-in-two-stages-not-run", paused | {"record_problem": "case_name_in_two_stages"}, ()),
        ("groups-only-in-held-in", marked(_groups_in(one, "held_in"), tables), ()),
        ("groups-only-in-held-out", marked(_groups_in(up, "held_out"), tables), ()),
        ("groups-not-in-a-stage-not-run", marked(_groups_not_run(one), tables), ()),
        (
            "outcomes-in-groups-of-a-stage-not-run",
            marked(_groups_in_both(one, ran=False), tables),
            (),
        ),
        ("outcomes-of-a-stage-not-run", _not_evaluated(up, "held_out", "not_run"), ()),
        ("outcomes-of-a-closed-stage", _not_evaluated(up, "held_out", "closed"), ()),
        ("outcomes-of-a-closed-held-in", _not_evaluated(one, "held_in", "closed"), ()),
        *_orders(one, up, two, bad),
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
        "one_run_for_two_arms",
    ):
        cases.append((f"record-{problem}", one | {"record_problem": problem}, ()))
    problem = "case_without_group_in_a_plan_with_groups"
    in_groups = grouped(one, (15, 2, "pass>pass*2"))
    cases.append((f"record-{problem}", in_groups | {"record_problem": problem}, ()))
    many = _without_run(staged(one, equal_30, "29 pass>pass*30"))
    problem = "case_name_in_two_stages"
    both = marked(many | {"record_problem": problem}, tables)
    cases.append(("first-code-two-stages-before-too-many-outcomes", both, ()))
    for reason in ("fail", "agent_timeout"):
        given = staged(one, f"30 pass>pass*29 pass>{reason}", equal_30)
        shown = marked(_without_run(given, reason), tables)
        cases.append((f"form-no-run-for-{reason.replace('_', '-')}", shown, ()))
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


def claim_refusal(given: dict[str, Any]) -> str | None:
    """Give the code for the claims that a plan requires, at the lock."""
    asked = given["question"] == "improvement"
    screen = [name for name in given["held_in"] if name in CALCULATED_CLAIMS]
    if screen and not asked:
        return "SCREEN_CLAIM_NOT_ALLOWED"
    rest = [name for name in given["held_in"] if name not in screen] + given["held_out"]
    return "REQUIRED_CLAIM_NOT_ALLOWED" if rest else None


PLAN_STAGE = {"required_claims": [TEXT]}
PLAN_FORM: dict[str, Any] = {
    "question": TEXT,
    "stages": {**dict.fromkeys(STAGES, PLAN_STAGE), ANY_NAME: ANY_NAME},
    "maximum_case_drop_rate": TEXT,
}


def plan_refusal(plan: dict[str, Any]) -> str | None:
    """Give the code for the stages of a plan and their required claims, at the lock."""
    if not _fits(plan, PLAN_FORM):
        return "RECORD_FORM_INVALID"
    stages = plan.get("stages", {})
    lists = {name: stages[name].get("required_claims") for name in STAGES if name in stages}
    if any(names is None or len(set(names)) < len(names) for names in lists.values()):
        return "RECORD_FORM_INVALID"
    complete = "data_completeness" in (lists.get("held_in") or [])
    stated = "maximum_case_drop_rate" in plan
    if stated and not complete and "held_in" in stages:
        return "RECORD_FORM_INVALID"
    if "stages" not in plan or set(stages) - {"same_batch"} != set(STAGES):
        return "STAGES_REQUIRED"
    code = claim_refusal({"question": plan["question"]} | lists)
    return code or ("CASE_DROP_RATE_INVALID" if complete and not stated else None)


def _plans() -> Iterator[dict[str, Any]]:
    empty: dict[str, Any] = {"required_claims": []}
    first = {"required_claims": ["target_improvement"]}
    twice, silent = {"required_claims": ["target_improvement"] * 2}, dict[str, Any]()
    cases: dict[str, dict[str, Any]] = {
        "two-stages": {"held_in": first, "held_out": empty},
        "two-empty-lists": {"held_in": empty, "held_out": empty},
        "two-stages-and-same-batch": {"same_batch": {}, "held_in": first, "held_out": empty},
        "same-batch-is-null": {"same_batch": None, "held_in": first, "held_out": empty},
        "no-held-in": {"held_out": empty},
        "no-held-out": {"held_in": first},
        "no-stage": {},
        "additional-stage": {"held_in": first, "held_out": empty, "held_back": {}},
        "held-in-without-a-list": {"held_in": silent, "held_out": empty},
        "held-out-without-a-list": {"held_in": first, "held_out": silent},
        "list-is-null": {"held_in": first, "held_out": {"required_claims": None}},
        "list-is-text": {"held_in": {"required_claims": "target_improvement"}, "held_out": empty},
        "new-field-in-a-stage": {"held_in": first | {"margin": "0.1"}, "held_out": empty},
        "claim-two-times": {"held_in": twice, "held_out": empty},
        "claim-not-allowed": {"held_in": empty, "held_out": first},
        "first-code-form-before-stages": {"held_in": silent},
        "same-batch-with-a-large-number": {
            "same_batch": {"cases": LARGEST_NUMBER + 1},
            "held_in": first,
            "held_out": empty,
        },
        "first-code-stages-before-the-content-of-an-additional-stage": {
            "held_in": first,
            "held_out": empty,
            "held_back": {"cases": LARGEST_NUMBER + 1},
        },
    }
    plans: dict[str, dict[str, Any]] = {
        name: {"question": "improvement", "stages": held} for name, held in cases.items()
    }
    plans["screen-requires-in-a-plan"] = plans["two-stages"] | {"screen_requires": []}
    rate = {"maximum_case_drop_rate": "0.1"}
    complete = {"held_in": {"required_claims": ["data_completeness"]}, "held_out": empty}
    plans["case-drop-rate"] = {"question": "improvement", "stages": complete} | rate
    plans["case-drop-rate-absent"] = {"question": "improvement", "stages": complete}
    plans["case-drop-rate-without-its-claim"] = plans["two-stages"] | rate
    plans["first-code-stages-before-case-drop-rate"] = plans["no-held-in"] | rate
    plans["first-code-form-before-stages-case-drop-rate-is-a-number"] = plans["no-held-in"] | {
        "maximum_case_drop_rate": 0.1
    }
    plans["first-code-form-before-stages-case-drop-rate-is-null"] = plans["no-held-in"] | {
        "maximum_case_drop_rate": None
    }
    plans["first-code-form-before-stages-case-drop-rate-too-large"] = plans["no-held-in"] | {
        "maximum_case_drop_rate": LARGEST_NUMBER + 1
    }
    plans["no-stages"] = {"question": "improvement"}
    plans["no-stages-with-case-drop-rate"] = {"question": "improvement"} | rate
    plans["first-code-form-before-no-stages-case-drop-rate-is-null"] = {
        "question": "improvement",
        "maximum_case_drop_rate": None,
    }
    plans["first-code-form-before-no-stages-case-drop-rate-is-a-number"] = {
        "question": "improvement",
        "maximum_case_drop_rate": 0.1,
    }
    plans["first-code-form-before-no-stages-case-drop-rate-too-large"] = {
        "question": "improvement",
        "maximum_case_drop_rate": LARGEST_NUMBER + 1,
    }
    plans["stages-is-null"] = {"question": "improvement", "stages": None}
    plans["first-code-case-drop-rate-before-stages"] = plans["no-held-out"] | rate
    for name, given in plans.items():
        yield {"name": name, "input": given, "code": plan_refusal(given)}


def _claims() -> Iterator[dict[str, Any]]:
    names = (
        *CALCULATED_CLAIMS,
        "non_regression",
        "confirmation_readiness",
        "evaluation_reliability",
        "catastrophe_absence",
        "selection_validity",
        "catastrophe_absense",  # An unknown name: a wrong spelling.
    )
    plans: list[tuple[str, dict[str, Any]]] = []
    for question in RESULTS:
        kind = question.replace("_", "-")
        plans.append((f"{kind}-nothing", {"question": question, "held_in": [], "held_out": []}))
        for name in names:
            for stage in STAGES:
                lists: dict[str, list[str]] = {"held_in": [], "held_out": []} | {stage: [name]}
                label = f"{kind}-{name}-{stage}".replace("_", "-")
                plans.append((label, {"question": question} | lists))
    every, wrong = ["data_completeness", "target_improvement"], ["confirmation_readiness"]
    better_plan = {"question": "improvement", "held_in": every}
    plans += [
        ("improvement-full-plan", better_plan | {"held_out": []}),
        ("improvement-one-wrong-claim", better_plan | {"held_out": wrong}),
        (
            "improvement-second-claim-wrong",
            {
                "question": "improvement",
                "held_in": ["target_improvement", "non_regression"],
                "held_out": [],
            },
        ),
        (
            "first-code-screen-before-required",
            {"question": "non_regression", "held_in": every, "held_out": wrong},
        ),
    ]
    for name, given in plans:
        yield {"name": name, "input": given, "code": claim_refusal(given)}


def joined(choices: list[dict[str, Any]]) -> dict[str, Any]:
    """Join the choices of a multiverse for the comparison: the conclusions, not the names."""
    findings = {choice["finding"] for choice in choices}
    conclusions = {choice["conclusion"] for choice in choices}
    every = list(dict.fromkeys(row["code"] for row in choices if row["code"]))
    if len(findings) == 1 and len(conclusions) == 1:
        return {"finding": choices[0]["finding"], "codes": every} | {
            "conclusion": choices[0]["conclusion"]
        }
    if conclusions == {"reject"}:
        harm = findings == {"harm_established", "harm_with_blanks"}
        finding = "harm_with_blanks" if harm else "undetermined"
        return {"finding": finding, "codes": every, "conclusion": "reject"}
    failed = {row["code"] for row in choices if row["conclusion"] == "reject"}
    codes = [code for code in every if code not in failed] + ["MULTIVERSE_UNSTABLE"]
    return {"finding": "undetermined", "codes": codes, "conclusion": "needs_human_review"}


def _multiverse() -> Iterator[dict[str, Any]]:
    harm_, blanks = "decline_confirmed", "decline_with_blanks_counted"
    refused, open_ = "missing_outcome_refused", "margin_not_met"
    stops = "decline_with_stopped_baseline_as_pass"
    cases: dict[str, tuple[str, ...]] = {
        "blank-in-one-choice-failure-in-the-other": (blanks, harm_),
        "refused-blank-and-margin-not-met": (refused, open_),
        "two-refused-blanks": (refused, refused),
        "two-equal-harms": (harm_, harm_),
        "two-equal-answers": ("margin_met", "margin_met"),
        "two-codes-of-one-finding": (open_, stops),
        "harm-and-refused-blank": (harm_, refused),
        "harm-in-one-choice-only": (harm_, "margin_met"),
        "no-harm-and-margin-not-met": ("margin_met", open_),
        "three-choices-reject": (blanks, harm_, refused),
        "three-choices-one-without-reject": (harm_, blanks, open_),
    }
    for name, reasons in cases.items():
        named = ("finding", "code", "conclusion")
        rows: list[dict[str, Any]] = [dict(zip(named, HARM[r], strict=True)) for r in reasons]
        yield {"name": name, "input": rows, "expected": joined(rows)}


def _policies() -> Iterator[dict[str, Any]]:
    limit: dict[str, Any] = {"max_violations": 1, "blanks": "count_as_failures"}
    family = {"choice": "primary", "rule": "compare_versions.paired_common.v1"}
    compare: dict[str, Any] = {"harm_margin": "0.1", "missing_outcomes": "count_against_candidate"}
    only: dict[str, Any] = {"schema": "statistics_synthesis_policy.v4", "one_means": "pass"}
    only |= {"compare_versions": None, "violation_rate": limit}
    both = only | {"compare_versions": compare}
    no_kind = {name: held for name, held in only.items() if name != "one_means"}
    cases: list[tuple[str, dict[str, Any]]] = [
        ("only-violation-rate-pass", only),
        ("only-violation-rate-bad-event", only | {"one_means": "bad_event"}),
        ("harm-margin-and-violation-rate", both),
        ("only-harm-margin", both | {"violation_rate": None}),
        ("only-violation-rate-meaning-absent", no_kind),
        ("only-violation-rate-meaning-unknown", only | {"one_means": "good"}),
        ("harm-margin-bad-event", both | {"one_means": "bad_event"}),
        ("missing-outcomes-absent", both | {"compare_versions": {"harm_margin": "0.1"}}),
        (
            "missing-outcomes-without-harm-margin",
            only | {"compare_versions": {"missing_outcomes": "refuse"}},
        ),
        ("new-field", only | {"source": "eosa"}),
        ("new-field-null", only | {"source": None}),
        ("violation-rate-absent", {k: v for k, v in both.items() if k != "violation_rate"}),
        ("compare-versions-absent", {k: v for k, v in only.items() if k != "compare_versions"}),
        ("compare-versions-is-text", both | {"compare_versions": "0.1"}),
        ("multiverse", both | {"multiverse": {"primary": "a", "choices": ["a", "b"]}}),
        ("multiverse-null", both | {"multiverse": None}),
        ("test-family", both | {"test_family": [family]}),
        ("test-family-null", both | {"test_family": None}),
        ("violation-rate-blanks-null", only | {"violation_rate": limit | {"blanks": None}}),
        (
            "violation-rate-large-number",
            only | {"violation_rate": limit | {"max_violations": LARGEST_NUMBER + 1}},
        ),
        (
            "multiverse-large-number",
            both | {"multiverse": {"primary": "a", "choices": ["a"], "limit": LARGEST_NUMBER + 1}},
        ),
        (
            "test-family-large-number",
            both | {"test_family": [family | {"rank": LARGEST_NUMBER + 1}]},
        ),
    ]
    changes: dict[str, dict[str, Any]] = {
        "missing-outcomes-unknown": {"missing_outcomes": "ignore"},
        "missing-outcomes-null": {"missing_outcomes": None},
        "question": {"question": "non_regression"},
        "minimum-pairs": {"minimum_pairs": 20},
        "margin": {"margin": "0.1"},
        "harm-margin-0.10": {"harm_margin": "0.10"},
        "harm-margin-is-a-number": {"harm_margin": 0.1},
        "harm-margin-0.200001": {"harm_margin": "0.200001"},
        "minimum-pairs-too-large-a-number": {"minimum_pairs": LARGEST_NUMBER + 1},
    }
    for name, change in changes.items():
        cases.append((name, both | {"compare_versions": compare | change}))
    for name, given in cases:
        yield {"name": name, "input": given, "code": policy_refusal(given)}


def _conclusions() -> Iterator[dict[str, Any]]:
    for question, results in RESULTS.items():
        for result in results:
            for last in (True, False):
                for check in ("passed", "failed"):
                    stages = {
                        "held_in": {"status": "evaluated", "screen": {"other_claims_passed": True}},
                        "held_out": {"status": "evaluated", "other_claims_passed": last},
                    }
                    given = {"question": question, "stages": stages}
                    found, reason = conclusion(given, result, check)
                    shown = given | {"result": result, "eosa_check": check}
                    yield shown | {"conclusion": found, "conclusion_reason": reason}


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
EXTERNAL_EOSA = {
    "eosa.statistics_paired_external_report.v1",
    "eosa.statistics_paired_external_ledger.v1",
}
READ = {
    *FOR_THE_GATE,
    *PAIRS,
    *PAIRS.values(),
    *COUNTS_ONLY,
    *EXTERNAL_EOSA,
    "statistics_synthesis_policy.v2",
}
STATED, LOCK_STATED, LEDGER = (
    "stated_for_the_gate",
    "lock_stated_for_the_gate",
    "input_of_the_ledger",
)


def version_refusal(given: dict[str, Any]) -> str | None:
    """Give the code of the table of versions, or nothing if the document is read."""
    version = given.get("version")
    if version not in READ or version == INPUT_V1 and given.get("groups") is not False:
        return "VERSION_NOT_READ"
    if version in FOR_THE_GATE and given["action"] != "show":
        if given.get(STATED) is not True:
            return "VERSION_ONLY_FOR_THE_GATE"
        if (
            version == "goppi.measurement_policy.v2"
            and given["action"] in ("start", "continue")
            and given.get(LOCK_STATED) is not True
        ):
            return "VERSION_ONLY_FOR_THE_GATE"
    if version in PAIRS and given["action"] == "calculate" and PAIRS[version] != given.get(LEDGER):
        return "VERSIONS_NOT_FOR_EACH_OTHER"
    return None


def _gate_version_cases() -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = [{"version": "goppi.measurement_policy.v2", "action": "lock"}]
    for action in ("lock", "show"):
        for stated in (True, False):
            gate = {"version": "goppi.measurement_policy.v2", "action": action}
            cases.append(gate | {"stated_for_the_gate": stated})
    for stated in (True, False):
        gate = {"version": "goppi.measurement_policy.v2", "action": "continue"}
        cases.append(gate | {"stated_for_the_gate": stated})
        for lock_stated in (True, False):
            cases.append(
                gate | {"stated_for_the_gate": stated, "lock_stated_for_the_gate": lock_stated}
            )
    return cases


def _versions() -> Iterator[dict[str, Any]]:
    cases: list[dict[str, Any]] = [
        {"version": version, "action": "read"}
        for version in (*sorted(NOT_READ), "statistics_synthesis_policy.v99", None)
    ]
    for version in (*sorted(COUNTS_ONLY), *sorted(EXTERNAL_EOSA), "statistics_synthesis_policy.v2"):
        cases.append({"version": version, "action": "read"})
    cases.extend(_gate_version_cases())
    cases.append({"version": "statistics_synthesis_policy.v4", "action": "calculate"})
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
        *_single_rules(),
        *_single_rules_of_stages(),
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
        "multiverse": list(_multiverse()),
        "planning": planning,
        "refused": refused,
        "required_claims": list(_claims()),
        "plans": list(_plans()),
        "policies": list(_policies()),
        "conclusions": list(_conclusions()),
        "versions": list(_versions()),
    }


def render() -> str:
    with localcontext() as context:
        context.prec = case_rule.DIGITS
        return json.dumps(document(), indent=1, ensure_ascii=False) + "\n"


if __name__ == "__main__":
    sys.stdout.write(render())
