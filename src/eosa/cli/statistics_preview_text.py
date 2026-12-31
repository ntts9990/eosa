"""Human sentences for what a declared number of cases or groups can show."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Final, cast

from eosa.instrument.evidence.common_paired import MAX_DEFAULT_POLICY_CASES, MAX_MEASURED_CASES
from eosa.instrument.evidence.statistics_preview import (
    NO_CHANGE,
    NO_GROUPED_FINDING,
    SIZES_ASSUMED,
    ZERO_COUNT,
)

REASON_TEXT: Final = {
    "method_not_selected": "The declared design has no registered method for this number.",
    "independence_not_declared": (
        "The declaration says that the cases are not independent. "
        "Thus the number of independent units is unknown. "
        "Declare the groups with statistics_selection_input.v2."
    ),
    "dependence_unknown": (
        "The declaration says that the dependence between the cases is unknown. "
        "Thus the number of independent units is unknown."
    ),
    "incomplete_cases_declared": (
        "The declaration has incomplete cases. This limit needs all outcomes."
    ),
    "too_few_complete_pairs": "The paired method needs 2 or more complete pairs.",
    "too_many_pairs": (
        f"The paired method can calculate {MAX_MEASURED_CASES} pairs or less, "
        "so eosa gives no finding for this number of pairs."
    ),
    "groups_or_strata_declared": (
        "The declaration has groups or strata. "
        "The policy of statistics-rare selects the population. "
        "If it selects one stratum, eosa gives no finding for the limit on violations."
    ),
}
_FULL_SCALE: Final = 100


def points(share: float) -> str:
    """Write a share with two significant digits as percentage points."""
    value = _FULL_SCALE * share
    return str(_FULL_SCALE) if share == 1 else format(value, ".2g")


def _limit_text(preview: Mapping[str, object]) -> list[str]:
    limit = cast(float, preview["largest_possible_regression"])
    grouped = preview["unit"] == "group"
    if limit == 1:
        return ["If no pair changes, a regression of up to 100 percentage points stays possible."]
    speaker = "the decision rule" if grouped else "eosa"
    return [
        f"If no pair changes and no outcome is missing, {speaker} can say at most: "
        f"not worse by more than {points(limit)} percentage points.",
        "This limit is rounded up. Each pair that changes from pass to fail makes it larger.",
    ]


def _margin_text(preview: Mapping[str, object]) -> list[str]:
    rows = cast(Sequence[Mapping[str, object]], preview["minimum_unchanged_units"])
    needed = ", ".join(
        f"{row['minimum_units']} for {points(cast(float, row['harm_margin']))}"
        for row in rows
        if row["minimum_units"] is not None
    )
    impossible = [
        points(cast(float, row["harm_margin"])) for row in rows if row["minimum_units"] is None
    ]
    units = "groups" if preview["unit"] == "group" else "pairs"
    lines = [
        f"Smallest number of {units} that the rule of eosa needs for a margin "
        "in percentage points, "
        f"if no pair changes: {needed}."
    ]
    lines.extend(
        f"For a margin of {margin}, no number of unchanged {units} is enough."
        for margin in impossible
    )
    # The tests calculate this number with the decision rule.
    example = ", for example 126 for 5 with one such pair" if units == "pairs" else ""
    lines.append(f"If pairs change from pass to fail, you need more {units}{example}.")
    return lines


def _no_change(preview: Mapping[str, object]) -> list[str]:
    lines: list[str] = []
    limitations = cast(Sequence[str], preview["limitations"])
    if preview["unit"] == "group":
        lines.append(f"Declared independent groups: {preview['independent_units']}.")
    elif preview["unit"] == "case":
        lines.append(f"Declared independent pairs: {preview['independent_units']}.")
    if preview["reason"] is None:
        lines.extend(_limit_text(preview))
    else:
        lines.append(f"No limit is given. {REASON_TEXT[cast(str, preview['reason'])]}")
    if preview["minimum_unchanged_units"] is not None:
        lines.extend(_margin_text(preview))
    if SIZES_ASSUMED in limitations:
        smallest, largest = preview["smallest_unit_cases"], preview["largest_unit_cases"]
        sizes = f"{largest}" if smallest == largest else f"{smallest} or {largest}"
        lines.append(
            f"The declaration does not give the group sizes. These numbers assume {sizes} "
            f"cases in each group. If a group has more than {largest} cases, "
            "the limit can be larger and a margin needs more groups."
        )
    if NO_GROUPED_FINDING in limitations:
        lines.append(
            "eosa does not apply the rule to a grouped result now, because the result does not "
            "record the change of each group. The finding stays undetermined."
        )
    elif preview["minimum_unchanged_units"] is not None:
        warning = "Do not take it from this limit. " if preview["reason"] is None else ""
        lines.append(
            f"The margin is the loss that you accept. {warning}Register it before the run as "
            "compare_versions.harm_margin in the policy for statistics-ledger. "
            'Use harm_margin only if outcome value 1 means correct (one_means "pass"); '
            'if 1 means a bad event (one_means "bad_event"), use '
            "violation_rate.max_violations instead."
        )
        if (
            preview["reason"] is None
            and cast(int, preview["independent_units"]) > MAX_DEFAULT_POLICY_CASES
        ):
            lines.append(
                f"For more than {MAX_DEFAULT_POLICY_CASES} pairs, --make-policy needs smaller "
                "values for --replicates and --sign-iterations."
            )
    return lines


def _untestable_limit(preview: Mapping[str, object]) -> list[str]:
    planned = cast(int | None, preview["limit_cannot_be_exceeded_from"])
    if planned is None:
        return []
    cases = "1 planned case" if planned == 1 else f"{planned} planned cases"
    return [
        f"A limit on violations (max_violations) of {planned} or more tests nothing, because "
        f"{cases} cannot have more violations. "
        "The finding is then undetermined (LIMIT_CANNOT_BE_EXCEEDED)."
    ]


def _zero_count(preview: Mapping[str, object]) -> list[str]:
    if preview["reason"] is not None:
        return [
            f"No upper limit of the rate is given. {REASON_TEXT[cast(str, preview['reason'])]}",
            *_untestable_limit(preview),
        ]
    return [
        f"Declared independent cases in each version: {preview['independent_units']}.",
        "If eosa counts no violation in one version, its violation rate can still be up to "
        f"{points(cast(float, preview['largest_possible_rate']))} percent "
        f"(one-sided upper limit at {points(cast(float, preview['confidence']))} percent "
        "confidence). statistics-rare uses the confidence of its own policy.",
        *_untestable_limit(preview),
    ]


def render_previews(report: Mapping[str, object]) -> list[str]:
    """Write the sentences of each goal that has a preview."""
    lines: list[str] = []
    for goal in cast(Sequence[Mapping[str, object]], report["goals"]):
        for name, write in ((NO_CHANGE, _no_change), (ZERO_COUNT, _zero_count)):
            if name in goal:
                preview = cast(Mapping[str, object], goal[name])
                lines.append(f"Before the run, {goal['goal']} (information only):")
                lines.extend(f"  {line}" for line in write(preview))
    return lines
