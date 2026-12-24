"""Read the comparison of a policy of version 4, and answer it from the recorded outcomes.

The rule is `docs/contract/COMPARISON_QUESTION_V1.md`, section "Harm margin in eosa alone". This
module calls `answer_question` and has no rule of its own for a result.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final, cast

from eosa.instrument.evidence.common_paired import Case, InputFacts
from eosa.instrument.evidence.comparison_lock import (
    ABSENT,
    Absent,
    ExactUpper,
    LockedValues,
    PlannedStage,
    check_outcome_meaning,
    require_form,
)
from eosa.instrument.evidence.comparison_question import (
    RULE,
    Answer,
    ArmSlots,
    HarmFinding,
    SlotRecord,
    StageRecord,
    answer_question,
    harm_finding,
)
from eosa.instrument.evidence.paired_input import outcome_name

POLICY_SCHEMA_V4: Final = "statistics_synthesis_policy.v4"
# The error of eosa alone. It is not a field of a policy.
ERROR_PER_DIRECTION: Final = "0.05"
_NEEDED: Final = frozenset({"schema", "compare_versions", "violation_rate"})
# `one_means` has its own refusal if it is not there.
_FIELDS: Final = _NEEDED | {"one_means", "multiverse", "test_family"}
# The two last names are known, so each of them has its own refusal.
_COMPARISON_FIELDS: Final = frozenset(
    {"harm_margin", "missing_outcomes", "question", "minimum_pairs"}
)
_ONE_CASE: Final = (PlannedStage((("case", None),)),)


@dataclass(frozen=True, slots=True)
class ComparisonRule:
    """What a policy of version 4 says about the test. Without a margin there is no comparison."""

    one_means: str
    harm_margin: str | None = None
    missing_outcomes: str | None = None


def _locked(  # noqa: PLR0913 - the locked values of one calculation
    comparison: Mapping[str, object],
    one_means: str | Absent,
    exact_upper: ExactUpper,
    *,
    stages: tuple[PlannedStage, ...] = _ONE_CASE,
    grouped: bool = False,
    independent: bool = True,
    input_meanings: tuple[str, ...] = (),
) -> LockedValues:
    return LockedValues(
        one_means=one_means,
        question=cast(str | Absent, comparison.get("question", ABSENT)),
        stages=stages,
        error_per_direction=ERROR_PER_DIRECTION,
        missing_outcomes=cast(str | Absent, comparison.get("missing_outcomes", ABSENT)),
        independence_declared=independent,
        grouped=grouped,
        control_arm=False,
        input_meanings=input_meanings,
        unknown_fields=(),
        exact_upper=exact_upper,
        harm_margin=cast(str | Absent, comparison.get("harm_margin", ABSENT)),
        minimum_pairs=cast(float | Absent, comparison.get("minimum_pairs", ABSENT)),
    )


def parse_comparison(document: Mapping[str, object], exact_upper: ExactUpper) -> ComparisonRule:
    """Check the form of the policy, and then the table of refusals of the contract.

    The other criteria have their own contracts. A caller checks them after this.
    """
    require_form(document.keys() <= _FIELDS, "the policy has a field with an unknown name")
    require_form(document.keys() >= _NEEDED, "write `compare_versions` and `violation_rate`. "
                 "Each of them can be null")
    one_means = cast(str | Absent, document.get("one_means", ABSENT))
    raw = document["compare_versions"]
    if raw is None:
        check_outcome_meaning(one_means, ABSENT, ())
        return ComparisonRule(cast(str, one_means))
    require_form(type(raw) is dict, "`compare_versions` is not an object or null")
    comparison = cast(dict[str, object], raw)
    require_form(
        comparison.keys() <= _COMPARISON_FIELDS, "`compare_versions` has an unknown field"
    )
    require_form(
        "harm_margin" in comparison, "`compare_versions` has no `harm_margin`. Write it as text"
    )
    # The table refuses a policy without an input. The meaning of the input comes later.
    _locked(
        comparison, one_means, exact_upper, input_meanings=cast(tuple[str, ...], (one_means,))
    ).check_values()
    return ComparisonRule(
        cast(str, one_means),
        cast(str, comparison["harm_margin"]),
        cast(str, comparison["missing_outcomes"]),
    )


@dataclass(frozen=True, slots=True)
class Evidence:
    """The recorded test: the outcomes of its units, and what is known about the run."""

    units: tuple[tuple[Case, ...], ...]
    grouped: bool
    independent: bool
    facts: InputFacts
    other_repeats: int


def _rows(found: Mapping[str, int], leave_out: str | None = None) -> list[dict[str, object]]:
    return [
        {"reason": reason, "count": count}
        for reason, count in sorted(found.items()) if reason != leave_out
    ]


def _slots(arm: ArmSlots) -> dict[str, object]:
    """Show the time limits always, also if there is none."""
    return {
        "agent_timeout": arm.stopped_or_failed.get("agent_timeout", 0),
        "stopped_or_failed": _rows(arm.stopped_or_failed, "agent_timeout"),
        "blanks": _rows(arm.blanks),
    }


def _report(answer: Answer, rule: ComparisonRule, evidence: Evidence) -> dict[str, object]:
    counts = answer.counts
    assert counts is not None  # The one stage of eosa alone is always evaluated.
    return {
        "rule": RULE,
        "result": answer.result,
        "reason": answer.reason,
        "calculation": counts.rule,
        "units": counts.units,
        "planned_cases": counts.planned_cases,
        "notices": list(answer.notices),
        "readings": {
            name: {"improved": reading.improved, "worsened": reading.worsened}
            for name, reading in counts.readings.items()
        },
        "slots": {"baseline": _slots(counts.baseline), "candidate": _slots(counts.candidate)},
        "other_repeats": evidence.other_repeats,
        "locked": {
            "one_means": rule.one_means,
            "harm_margin": rule.harm_margin,
            "error_per_direction": ERROR_PER_DIRECTION,
            "missing_outcomes": rule.missing_outcomes,
            "independence_declared": evidence.independent,
        },
    }


def compare(
    rule: ComparisonRule, evidence: Evidence, exact_upper: ExactUpper
) -> tuple[HarmFinding, dict[str, object]]:
    """Give the finding of the harm margin, and what the output shows about it."""
    planned: list[tuple[str, str | None]] = []
    slots: list[SlotRecord] = []
    one_means = evidence.facts.one_means
    for number, unit in enumerate(evidence.units, 1):
        for case in unit:
            planned.append((case.case_id, f"group-{number}" if evidence.grouped else None))
            # The ledger has no name of a run. The reader of the input checked the runs.
            slots += [
                SlotRecord(case.case_id, "baseline", outcome_name(case.baseline, one_means), None),
                SlotRecord(
                    case.case_id, "candidate", outcome_name(case.candidate, one_means), None
                ),
            ]
    locked = _locked(
        {"harm_margin": rule.harm_margin, "missing_outcomes": rule.missing_outcomes},
        rule.one_means,
        exact_upper,
        stages=(PlannedStage(tuple(planned)),),
        grouped=evidence.grouped,
        independent=evidence.independent,
        input_meanings=(one_means,),
    )
    # A policy of eosa has no result for a test that ran outside goppi. The output says so, and
    # the calculation is the same as for a file that only eosa reads.
    answer = answer_question(
        locked, [StageRecord(tuple(slots), "evaluated")],
        mixed_order_kept=evidence.facts.mixed_order_kept, source="eosa",
    )
    return harm_finding(answer), _report(answer, rule, evidence)


HARM_FINDINGS: Final = frozenset({"harm_established", "harm_with_blanks"})


def join_findings(findings: Sequence[str]) -> str:
    """Name what choices that each reject have in common."""
    if len(set(findings)) == 1:
        return findings[0]
    return "harm_with_blanks" if set(findings) <= HARM_FINDINGS else "undetermined"
