"""Say before a run what the declared number of independent units can show.

The preview reads the shape declaration only. It takes every number from the function
that decides or measures the goal after the run, so the two cannot differ. It informs.
It does not select, refuse, or approve a method, and the ledger does not record it.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from decimal import ROUND_CEILING, Decimal
from typing import Final, cast

from eosa.instrument.evidence.common_paired import MAX_MEASURED_CASES
from eosa.instrument.evidence.paired_decision import (
    DECISION_ERROR,
    DECISION_LEVEL,
    ExactUpper,
    PairedDecision,
    PairedUnit,
    decide_paired_difference,
)
from eosa.instrument.evidence.statistics_selection import CLUSTER_RULE, Declaration
from eosa.instrument.evidence.statistics_synthesis import PAIRED_RULE, RARE_RULE

NO_CHANGE: Final = "no_change_preview"
ZERO_COUNT: Final = "zero_count_preview"
# No number of unchanged units gives the first margin.
PREVIEW_MARGINS: Final = (0.0, 0.05, 0.1, 0.2, 0.3)
SIZES_ASSUMED: Final = "group_sizes_assumed_as_equal_as_possible"
NO_GROUPED_FINDING: Final = "grouped_result_gives_no_finding"
_SIGNIFICANT_DIGITS: Final = 2


def round_up(value: float) -> float:
    """Keep two significant digits of a positive limit and never give a smaller number."""
    exact = Decimal(value)
    step = Decimal(1).scaleb(exact.adjusted() + 1 - _SIGNIFICANT_DIGITS)
    return float(exact.quantize(step, ROUND_CEILING))


def equal_sizes(cases: int, groups: int) -> list[int]:
    """Give the group sizes that differ by one case at most."""
    size, larger = divmod(cases, groups)
    return [size + 1] * larger + [size] * (groups - larger)


def unchanged_decision(
    sizes: Sequence[int], margin: float, exact_upper: ExactUpper
) -> PairedDecision:
    """Run the decision rule of the synthesis for planned units without any change."""
    return decide_paired_difference(
        [PairedUnit(size, 0, 0) for size in sizes],
        independence_declared=True,
        threshold=-margin,
        error_per_direction=DECISION_ERROR,
        exact_upper=exact_upper,
    )


def _refusal_codes(goal: Mapping[str, object], rule: str) -> set[str] | None:
    """Return the refusal codes of one rule, or None when the selection has the rule."""
    for method in cast(Sequence[Mapping[str, object]], goal["refused"]):
        if method["rule"] == rule:
            return set(cast(Sequence[str], method["codes"]))
    return None


def _dependence_reason(declaration: Declaration) -> str:
    return (
        "independence_not_declared" if declaration.dependence is None else "dependence_unknown"
    )


def _no_finding_reason(declaration: Declaration, codes: set[str], *, grouped: bool) -> str | None:
    """Name the design property for which the paired method gives no measured result."""
    if declaration.complete_cases < declaration.planned_cases:
        return "incomplete_cases_declared"
    if "INSUFFICIENT_PAIRS" in codes:
        return "too_few_complete_pairs"
    if not grouped and declaration.planned_cases > MAX_MEASURED_CASES:
        return "too_many_pairs"
    return None


def no_change_preview(
    goal: Mapping[str, object], declaration: Declaration, exact_upper: ExactUpper
) -> dict[str, object]:
    """Give the smallest margin that the decision rule can support when no pair changes.

    Without declared independence there is no unit to count, so there is no number. If the
    paired method cannot give a measured result, only the numbers of units for each margin
    stay. For groups, the numbers show the rule only: the synthesis does not apply it yet.
    """
    grouped = declaration.dependence == "clustered"
    codes = _refusal_codes(goal, CLUSTER_RULE if grouped else PAIRED_RULE) or set()
    row: dict[str, object] = {
        "state": "unavailable",
        "reason": None,
        "unit": None,
        "independent_units": None,
        "smallest_unit_cases": None,
        "largest_unit_cases": None,
        "error_per_direction": DECISION_ERROR,
        "largest_possible_regression": None,
        "minimum_unchanged_units": None,
        "limitations": [],
    }
    if codes - {"INSUFFICIENT_PAIRS", "NOT_INDEPENDENT_UNITS"}:
        return row | {"reason": "method_not_selected"}
    if "NOT_INDEPENDENT_UNITS" in codes:
        return row | {"reason": _dependence_reason(declaration)}
    cases = declaration.planned_cases
    sizes = equal_sizes(cases, cast(int, declaration.clusters) if grouped else cases)
    decisions = [
        (margin, unchanged_decision(sizes, margin, exact_upper)) for margin in PREVIEW_MARGINS
    ]
    reason = _no_finding_reason(declaration, codes, grouped=grouped)
    state = "unavailable" if reason else "rule_only" if grouped else "available"
    # One group, or one case in each group, leaves only one possible size.
    assumed = grouped and 1 < len(sizes) < cases
    return row | {
        "state": state,
        "reason": reason,
        "unit": "group" if grouped else "case",
        "independent_units": len(sizes),
        "smallest_unit_cases": min(sizes),
        "largest_unit_cases": max(sizes),
        "largest_possible_regression": round_up(-cast(float, decisions[0][1].lower))
        if reason is None
        else None,
        "minimum_unchanged_units": [
            {"harm_margin": margin, "minimum_units": decision.minimum_units_no_change}
            for margin, decision in decisions
        ],
        "limitations": [SIZES_ASSUMED] * assumed + [NO_GROUPED_FINDING] * grouped,
    }


def zero_count_preview(
    goal: Mapping[str, object], declaration: Declaration, exact_upper: ExactUpper
) -> dict[str, object]:
    """Give the violation rate that a count of zero leaves possible in one complete arm.

    A registered limit from the number of planned cases on tests nothing, also for groups:
    the finding after the run counts all planned cases.
    """
    codes = _refusal_codes(goal, RARE_RULE)
    row: dict[str, object] = {
        "state": "unavailable",
        "reason": None,
        "independent_units": None,
        "confidence": DECISION_LEVEL,
        "largest_possible_rate": None,
        "limit_cannot_be_exceeded_from": None,
    }
    if codes:
        if codes - {"NOT_INDEPENDENT_UNITS", "STRATUM_METHOD_REQUIRED"}:
            reason = "method_not_selected"
        elif "NOT_INDEPENDENT_UNITS" in codes and declaration.dependence != "clustered":
            reason = _dependence_reason(declaration)
        else:
            reason = "groups_or_strata_declared"
            row |= {"limit_cannot_be_exceeded_from": declaration.planned_cases}
        return row | {"reason": reason}
    planned = declaration.planned_cases
    row |= {"independent_units": planned, "limit_cannot_be_exceeded_from": planned}
    if declaration.complete_cases < planned:
        return row | {"reason": "incomplete_cases_declared"}
    limit = exact_upper(0, planned, confidence=DECISION_LEVEL)
    return row | {"state": "available", "largest_possible_rate": round_up(limit)}


def with_previews(
    selection: Mapping[str, object], declaration: Declaration, exact_upper: ExactUpper
) -> dict[str, object]:
    """Add the preview of each paired binary goal to a selection. Change nothing else."""
    if declaration.clock_scope is not None:
        return dict(selection)
    goals: list[dict[str, object]] = []
    for goal in cast(Sequence[Mapping[str, object]], selection["goals"]):
        row = dict(goal)
        if goal["goal"] == "compare_versions":
            row[NO_CHANGE] = no_change_preview(goal, declaration, exact_upper)
        elif goal["goal"] == "violation_rate":
            row[ZERO_COUNT] = zero_count_preview(goal, declaration, exact_upper)
        goals.append(row)
    return dict(selection) | {"goals": goals}
