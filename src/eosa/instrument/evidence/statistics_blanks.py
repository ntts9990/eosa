"""Count observed failures and blanks separately for one registered violation limit.

A blank is a planned outcome that is not available. A timeout, a cost overrun, a build
failure, or no acceptable answer (`endpoint_failure`) has the outcome value 0. So it is an
observed failure if the violation policy counts the value 0. If the policy counts the
value 1, it stays a blank: eosa must not read it as a good outcome or as the event 1.

Version 2 of the paired input has two more reasons. `agent_build` is an endpoint failure.
`unplanned_image` is the reason of a wrong answer, and the input does not give the value. In a
test of right answers it is an observed failure too, and in a test of bad events it is a blank.

The paired comparison and the missingness bounds keep their own rule: an endpoint failure
has no outcome there. `value_counts` gives the counts of a violation result in that form.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Final, cast

from eosa.instrument.evidence.common_paired import (
    ENDPOINT_REASONS,
    MISSING_REASONS,
    ArmValue,
    Case,
)
from eosa.instrument.evidence.paired_input import ENDPOINT_REASONS_V2, MISSING_REASONS_V2
from eosa.instrument.evidence.statistics_stratum import CaseSlice

ARMS: Final = ("baseline", "candidate")
SPLIT_RESULT_SCHEMA: Final = "rare_violation_upper.v3"
SPLIT_GROUPED_RESULT_SCHEMA: Final = "rare_violation_upper.v4"
# The results of version 2 of the paired input always have the separate counts.
STATED_RESULT_SCHEMA: Final = "rare_violation_upper.v5"
STATED_GROUPED_RESULT_SCHEMA: Final = "rare_violation_upper.v6"
SPLIT_SCHEMAS: Final = (SPLIT_RESULT_SCHEMA, SPLIT_GROUPED_RESULT_SCHEMA)
STATED_SCHEMAS: Final = (STATED_RESULT_SCHEMA, STATED_GROUPED_RESULT_SCHEMA)
COUNT_AS_FAILURES: Final = "count_as_failures"
PERSON_DECIDES: Final = "person_decides"
# The user must choose one of these values. eosa has no default and recommends none.
BLANK_RULES: Final = {
    COUNT_AS_FAILURES: (
        "Observed failures plus blanks above max_violations give the conclusion reject."
    ),
    PERSON_DECIDES: (
        "Only observed failures above max_violations give the conclusion reject. If the blanks "
        "would take the count above the limit, a person decides, and the output says so."
    ),
}
# Each number that counts an endpoint failure as a failure has another name than before.
RATE_NAMES: Final = {
    "exact_upper_complete": "upper_without_blanks",
    "exact_upper": "upper_without_blanks",
    "upper_missing_as_violation": "upper_blanks_as_violations",
    "clusters_with_events": "clusters_with_failures",
    "clusters_with_unavailable": "clusters_with_blanks",
    "clusters_with_possible_events": "clusters_with_failures_or_blanks",
}
ENDPOINT: Final = "endpoint_failure"
ENDPOINT_VALUE: Final = 0
# The reasons that the input format permits, in the order in which a result lists them.
REASON_ROWS: Final = tuple(
    (status, reason)
    for status, reasons in ((ENDPOINT, ENDPOINT_REASONS), ("missing", MISSING_REASONS))
    for reason in sorted(reasons)
)
REASON_ROWS_V2: Final = tuple(
    (status, reason)
    for status, reasons in ((ENDPOINT, ENDPOINT_REASONS_V2), ("missing", MISSING_REASONS_V2))
    for reason in sorted(reasons)
)
# The answer of this slot was wrong. The input has the reason and not the value 0.
_WRONG_ANSWER: Final = "unplanned_image"


def _is_failure(status: str, reason: str | None, violation_value: int) -> bool:
    """Tell if a slot without a value counts as an observed failure against the limit."""
    return violation_value == ENDPOINT_VALUE and (status == ENDPOINT or reason == _WRONG_ANSWER)


@dataclass(frozen=True, slots=True)
class ArmSplit:
    """The outcomes of one arm that count against a limit, and the blanks beside them."""

    recorded_failures: int
    endpoint_failures: tuple[tuple[str, int], ...]
    blanks: tuple[tuple[str, str, int], ...]

    @property
    def endpoint_count(self) -> int:
        return sum(count for _, count in self.endpoint_failures)

    @property
    def observed_failures(self) -> int:
        return self.recorded_failures + self.endpoint_count

    @property
    def blank_count(self) -> int:
        return sum(count for _, _, count in self.blanks)

    @property
    def without_outcome(self) -> int:
        """Count the outcomes that the paired methods call unavailable."""
        return self.endpoint_count + self.blank_count

    def report(self) -> dict[str, object]:
        return {
            "observed_failures": self.observed_failures,
            "endpoint_failures_counted": self.endpoint_count,
            "endpoint_failures_by_reason": [
                {"reason": reason, "count": count} for reason, count in self.endpoint_failures
            ],
            "blanks": self.blank_count,
            "blanks_by_reason": [
                {"source_status": status, "reason": reason, "count": count}
                for status, reason, count in self.blanks
            ],
        }


def split_arm(
    recorded_failures: int, unavailable: Mapping[tuple[str, str], int], violation_value: int
) -> ArmSplit:
    """Divide the outcomes without a value by their recorded status and reason."""
    if unknown := set(unavailable) - set(REASON_ROWS_V2):
        # A blank that nobody counts could make a limit look met.
        raise ValueError(f"reasons outside the input format: {len(unknown)}")
    present = [(*row, unavailable[row]) for row in REASON_ROWS_V2 if unavailable.get(row)]
    return ArmSplit(
        recorded_failures,
        tuple((reason, count) for status, reason, count in present
              if _is_failure(status, reason, violation_value)),
        tuple(row for row in present if not _is_failure(row[0], row[1], violation_value)),
    )


def split_outcomes(outcomes: Sequence[ArmValue], violation_value: int) -> ArmSplit:
    """Count one arm of a planned population from the raw outcomes."""
    unavailable = Counter(
        (outcome.status, cast(str, outcome.reason))
        for outcome in outcomes if outcome.status != "observed"
    )
    recorded = sum(
        outcome.status == "observed" and outcome.value == violation_value for outcome in outcomes
    )
    return split_arm(recorded, unavailable, violation_value)


def counted_outcome(outcome: ArmValue, violation_value: int) -> ArmValue:
    """Give a failure with a reason its value 0 if the violation policy counts this value."""
    if _is_failure(outcome.status, outcome.reason, violation_value):
        return replace(outcome, value=ENDPOINT_VALUE)
    return outcome


def split_slice(slice_: CaseSlice, violation_value: int) -> tuple[dict[str, object], CaseSlice]:
    """Return the counts of the two arms, and the same cases with the counted outcomes.

    `complete_cases` counts the cases in which both arms have an outcome, as the paired
    methods count them. An endpoint failure has none there.
    """
    cases = [case for cluster in slice_.cluster_cases for case in cluster]
    counts: dict[str, object] = {
        "planned_opportunities": len(cases),
        "complete_cases": sum(
            case.baseline.value is not None and case.candidate.value is not None for case in cases
        ),
        "baseline": split_outcomes([case.baseline for case in cases], violation_value).report(),
        "candidate": split_outcomes([case.candidate for case in cases], violation_value).report(),
    }

    def counted(case: Case) -> Case:
        return replace(
            case,
            baseline=counted_outcome(case.baseline, violation_value),
            candidate=counted_outcome(case.candidate, violation_value),
        )

    clusters = tuple(tuple(map(counted, cluster)) for cluster in slice_.cluster_cases)
    return counts, replace(slice_, cluster_cases=clusters)


def _object(value: object) -> Mapping[str, object]:
    return cast(Mapping[str, object], value)


def _rows(value: object) -> Sequence[Mapping[str, object]]:
    return cast(Sequence[Mapping[str, object]], value)


def is_split(result: Mapping[str, object]) -> bool:
    """Tell if a violation result has the two arms with their failures, blanks and reasons."""
    return result.get("schema") in (*SPLIT_SCHEMAS, *STATED_SCHEMAS)


def read_split(result: Mapping[str, object], arm: str) -> ArmSplit:
    """Read one arm of a checked result that has the separate counts."""
    row = _object(_object(result["counts"])[arm])
    return ArmSplit(
        cast(int, row["observed_failures"]) - cast(int, row["endpoint_failures_counted"]),
        tuple(
            (cast(str, item["reason"]), cast(int, item["count"]))
            for item in _rows(row["endpoint_failures_by_reason"])
        ),
        tuple(
            (cast(str, item["source_status"]), cast(str, item["reason"]), cast(int, item["count"]))
            for item in _rows(row["blanks_by_reason"])
        ),
    )


def value_counts(result: Mapping[str, object], *, other: bool = False) -> tuple[int, int]:
    """Count the recorded violations and the outcomes without a value of the counted arm.

    These are the counts of the paired methods, so all results of one input can be compared.
    `other` gives the arm that the violation policy does not name. Only a result with the
    separate counts has it.
    """
    if is_split(result):
        arm = cast(str, _object(result["policy"])["arm"])
        split = read_split(result, ARMS[ARMS.index(arm) ^ 1] if other else arm)
        return split.recorded_failures, split.without_outcome
    counts = _object(result["counts"])
    return cast(int, counts["observed_violations"]), cast(int, counts["unavailable_opportunities"])


def unavailable_count(result: Mapping[str, object], *, other: bool = False) -> int:
    """Count the outcomes without a value, as `value_counts` does."""
    if is_split(result):
        return value_counts(result, other=other)[1]
    return cast(int, _object(result["counts"])["unavailable_opportunities"])


def reason_counts(rows: object) -> Counter[tuple[str, str]]:
    """Read `unavailable_by_reason` of a paired result."""
    return Counter({
        (cast(str, row["source_status"]), cast(str, row["reason"])): cast(int, row["count"])
        for row in _rows(rows)
    })


def _failure_reasons(split: ArmSplit) -> dict[tuple[str, str], int]:
    """Give each counted failure with a reason the status that it has in the input."""
    return {
        ("missing" if reason == _WRONG_ANSWER else ENDPOINT, reason): count
        for reason, count in split.endpoint_failures
    }


def result_reason_counts(result: Mapping[str, object]) -> Counter[tuple[str, str]]:
    """Count the outcomes without a value of the two arms, as a paired result lists them."""
    total: Counter[tuple[str, str]] = Counter()
    for arm in ARMS:
        split = read_split(result, arm)
        total.update(_failure_reasons(split))
        total.update({(status, reason): count for status, reason, count in split.blanks})
    return total


def _has_limit_without_blanks(result: Mapping[str, object]) -> bool:
    """Tell if a limit has a value that needs a counted arm without a blank."""
    grouped = [result[name] for name in ("case_rate", "cluster_prevalence") if name in result]
    return any(
        _object(block)["upper_without_blanks"] is not None for block in grouped or [result]
    )


def split_counts_hold(result: Mapping[str, object]) -> bool:
    """Check that the numbers of a result with separate counts agree with each other."""
    counts, policy = _object(result["counts"]), _object(result["policy"])
    planned, complete = (
        cast(int, counts[name]) for name in ("planned_opportunities", "complete_cases")
    )
    value = cast(int, policy["violation_value"])
    missing: list[int] = []
    for arm in ARMS:
        split = read_split(result, arm)
        unavailable = Counter(_failure_reasons(split))
        unavailable.update({(status, reason): count for status, reason, count in split.blanks})
        if (
            split.recorded_failures < 0
            or split.recorded_failures + split.without_outcome > planned
            or split != split_arm(split.recorded_failures, unavailable, value)
            or split.report() != counts[arm]
        ):
            return False
        missing.append(split.without_outcome)
    own = read_split(result, cast(str, policy["arm"]))
    rate = _object(result["case_rate"]) if "case_rate" in result else None
    estimate = None if own.blank_count else own.observed_failures / planned
    return (
        max(missing) <= planned - complete <= sum(missing)
        and (result["state"] != "measured" or not own.blank_count)
        and (rate is None or rate["estimate"] == estimate)
        and not (own.blank_count and _has_limit_without_blanks(result))
    )
