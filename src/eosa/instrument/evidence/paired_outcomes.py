"""Record the outcomes of the planned cases in a result, and count them again.

Each result of version 2 of the paired input has `paired_input`: what the input said about the
test. A comparison result also has `outcomes`: the outcome of each planned slot, without a name of
a case. Equal units are one row. So a reader makes the same cases again, and each count of a
result can be compared with them.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from itertools import count
from typing import Final, Literal, cast

from eosa.instrument.evidence.common_paired import (
    MAX_CASES,
    Case,
    CommonInput,
    CommonPolicy,
    InputFacts,
    compute_common_paired,
    direction,
    paired_counts,
)
from eosa.instrument.evidence.paired_input import (
    INPUT_SCHEMA_V2,
    named_slot,
    outcome_name,
)
from eosa.instrument.evidence.statistics_blanks import (
    STATED_GROUPED_RESULT_SCHEMA,
    STATED_RESULT_SCHEMA,
)
from eosa.instrument.evidence.statistics_case_groups import CaseGroups
from eosa.instrument.evidence.statistics_cluster_paired import (
    ClusterPolicy,
    cluster_counts,
    compute_cluster_paired,
)
from eosa.instrument.evidence.statistics_numbers import MAX_SAFE_INTEGER, checked_integer

PAIRED_INPUT: Final = "paired_input"
OUTCOMES: Final = "outcomes"
PAIRED_RESULT: Final = "goppi_eosa.paired_binary_common_result.v4"
PAIRED_REPORT: Final = "goppi_eosa.paired_binary_common_report.v4"
GROUPED_RESULT: Final = "paired_binary_cluster_result.v3"
GROUPED_REPORT: Final = "paired_binary_cluster_report.v3"
BOUNDS_RESULT: Final = "paired_missingness_bounds.v2"
JUDGE_RESULT: Final = "judge_validity_known_label.v2"
# The version that a result has if its input has version 2.
STATED_VERSIONS: Final = {
    "paired_missingness_bounds.v1": BOUNDS_RESULT,
    "judge_validity_known_label.v1": JUDGE_RESULT,
    "rare_violation_upper.v1": STATED_RESULT_SCHEMA,
    "rare_violation_upper.v2": STATED_GROUPED_RESULT_SCHEMA,
}

type Units = tuple[tuple[Case, ...], ...]
type _Row = tuple[tuple[str, str], int]


class OutcomesError(ValueError):
    """The recorded outcomes are not in the one form that a result has."""


def input_facts(facts: InputFacts) -> dict[str, object]:
    return {
        "schema": INPUT_SCHEMA_V2,
        "one_means": facts.one_means,
        "mixed_order_kept": facts.mixed_order_kept,
        "source": facts.source,
    }


def read_facts(document: Mapping[str, object]) -> InputFacts | None:
    """Return what a checked result says about its input. A result of version 1 says nothing."""
    member = document.get(PAIRED_INPUT)
    if member is None:
        return None
    facts = cast(Mapping[str, object], member)
    return InputFacts(
        cast(Literal["pass", "bad_event"], facts["one_means"]),
        cast(bool | None, facts["mixed_order_kept"]),
        cast(Literal["external", "eosa"], facts["source"]),
    )


def stated(result: dict[str, object], data: CommonInput) -> dict[str, object]:
    """Add what the input says about the test. A result of version 1 does not change."""
    if data.facts is None:
        return result
    version = STATED_VERSIONS[cast(str, result["schema"])]
    return result | {"schema": version, PAIRED_INPUT: input_facts(data.facts)}


def known_result_facts(document: Mapping[str, object]) -> InputFacts:
    facts = read_facts(document)
    if facts is None:
        raise ValueError("a result of version 1 has no facts of the run")
    return facts


def known_facts(data: CommonInput) -> InputFacts:
    if data.facts is None:
        raise ValueError("version 1 of the input has no facts of the run")
    return data.facts


def _units(data: CommonInput, groups: CaseGroups | None) -> Units:
    if groups is None:
        return tuple((case,) for case in data.cases)
    by_id = {case.case_id: case for case in data.cases}
    return tuple(tuple(by_id[name] for name in group.case_ids) for group in groups.clusters)


def outcome_rows(units: Iterable[Sequence[Case]], one_means: str) -> list[dict[str, object]]:
    """Count equal units. The order of the rows depends only on the names of the outcomes."""
    found: Counter[tuple[_Row, ...]] = Counter()
    for unit in units:
        pairs = Counter(
            (outcome_name(case.baseline, one_means), outcome_name(case.candidate, one_means))
            for case in unit
        )
        found[tuple(sorted(pairs.items()))] += 1
    return [
        {
            "count": number,
            "planned_cases": sum(cases for _, cases in rows),
            "outcomes": [
                {"baseline": old, "candidate": new, "cases": cases} for (old, new), cases in rows
            ],
        }
        for rows, number in sorted(found.items())
    ]


def _whole(value: object, minimum: int = 1, maximum: int = MAX_CASES) -> int:
    try:
        return checked_integer(value, minimum, maximum)
    except ValueError as exc:
        raise OutcomesError("OUTCOMES_NOT_THE_PLANNED_CASES") from exc


def read_units(rows: object, one_means: str) -> Units:
    """Make the units of the recorded rows again. The names of the cases are new."""
    recorded = cast(Sequence[Mapping[str, object]], rows)
    if sum(_whole(row["count"]) * _whole(row["planned_cases"]) for row in recorded) > (
        MAX_CASES
    ):
        raise OutcomesError("OUTCOMES_NOT_THE_PLANNED_CASES")
    number = count(1)
    units: list[tuple[Case, ...]] = []
    try:
        for row in recorded:
            cells_of = cast(Sequence[Mapping[str, object]], row["outcomes"])
            if sum(_whole(cell["cases"]) for cell in cells_of) != _whole(row["planned_cases"]):
                raise OutcomesError("OUTCOMES_NOT_THE_PLANNED_CASES")
            cells = [
                (named_slot(cast(str, cell["baseline"]), one_means),
                 named_slot(cast(str, cell["candidate"]), one_means))
                for cell in cells_of
                for _ in range(_whole(cell["cases"]))
            ]
            for _ in range(_whole(row["count"])):
                units.append(tuple(Case(f"case-{next(number)}", *cell) for cell in cells))
    except OutcomesError:
        raise
    except ValueError as exc:
        raise OutcomesError("OUTCOME_NAME_NOT_KNOWN") from exc
    if outcome_rows(units, one_means) != list(recorded):
        raise OutcomesError("OUTCOMES_NOT_IN_THEIR_ORDER")
    return tuple(units)


def paired_result(data: CommonInput, policy: CommonPolicy) -> dict[str, object]:
    """Give the result with its outcomes. They are there also if there is no interval."""
    result = compute_common_paired(data, policy, include_mc_resolution=True)
    if result["test"] is not None:
        test = cast(dict[str, object], result["test"])
        result["test"] = {"smallest_reachable_p": None} | test
    first = result["reason"]
    return result | {
        "schema": PAIRED_RESULT,
        "reasons": result.get("reasons", [] if first is None else [first]),
        OUTCOMES: {"units": outcome_rows(_units(data, None), known_facts(data).one_means)},
    }


def grouped_result(groups: CaseGroups, policy: ClusterPolicy) -> dict[str, object]:
    """Give the grouped result with the outcomes of each group."""
    result = compute_cluster_paired(groups, policy)
    for name, first in (("reasons", "reason"), ("test_reasons", "test_reason")):
        result.setdefault(name, [] if result[first] is None else [result[first]])
    one_means = known_facts(groups.data).one_means
    return result | {
        "schema": GROUPED_RESULT,
        OUTCOMES: {"units": outcome_rows(_units(groups.data, groups), one_means)},
    }


def result_units(report: Mapping[str, object]) -> Units | None:
    """Return the units of a checked comparison report, or null if it has no outcomes."""
    result = report.get("result")
    facts = read_facts(report)
    if facts is None or type(result) is not dict or OUTCOMES not in result:
        return None
    outcomes = cast(Mapping[str, object], cast(Mapping[str, object], result)[OUTCOMES])
    return read_units(outcomes["units"], facts.one_means)


def outcomes_agree(report: Mapping[str, object]) -> bool:
    """Count the outcomes of a comparison report again, and compare each count of its result."""
    units = result_units(report)
    if units is None:
        return False
    result = cast(Mapping[str, object], report["result"])
    counts = cast(Mapping[str, object], result["counts"])
    excluded = _whole(counts["additional_repeat_slots_excluded"], 0, MAX_SAFE_INTEGER)
    cases = tuple(case for unit in units for case in unit)
    data = CommonInput("", "", excluded, cases, read_facts(report))
    if report["schema"] == PAIRED_REPORT:
        if any(len(unit) != 1 for unit in units):
            return False
        counted = paired_counts(data)
        net = sum(counted.differences)
        shown = (net / counted.planned, direction(net))
        expected = counted.report() | dict(zip(
            ("effect", "direction"), shown if result["state"] == "measured" else (None, None),
            strict=True,
        ))
    else:
        expected = cluster_counts(units, excluded)
    return all(result[name] == value for name, value in expected.items())
