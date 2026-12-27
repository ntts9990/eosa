"""Card: trajectory-consumer | Paper: goppi paired trajectory v3 | Stage: producer-bridge.

Explain on stderr why eosa cannot tell if the two versions had the same conditions.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from typing import Any, cast

DETERMINISTIC_RUNNER = "deterministic_node_conformance"
_OUTCOME_FIELD = "outcome.value_kind"
_CONTEXT_PREFIX = "context."
# goppi exports no run conditions at all for these two capture reasons.
_NO_CONTEXT_REASONS = ("profile_not_supported", "capture_policy_unrecorded")
_FIELDS = "missing_fields"
_MAX_FIELD_NAMES = 5


def _names(fields: Iterable[str]) -> str:
    ordered = sorted(fields)
    shown = ", ".join(ordered[:_MAX_FIELD_NAMES])
    rest = len(ordered) - _MAX_FIELD_NAMES
    return f"{shown}, and {rest} more" if rest > 0 else shown


def _pairs(count: int) -> str:
    return "1 pair" if count == 1 else f"{count} pairs"


def _causes(comparison: Mapping[str, Any]) -> tuple[set[str], set[str]]:
    """Return the causes of one unknown pair and the missing fields that no cause explains."""
    fields = {reason["field"] for reason in comparison["comparability"]["reasons"]}
    captures = {
        comparison[arm]["unavailable_reason"] for arm in ("baseline", "candidate")
    }.intersection(_NO_CONTEXT_REASONS)
    causes: set[str] = set()
    if _OUTCOME_FIELD in fields:
        causes.add(_OUTCOME_FIELD)
        fields.discard(_OUTCOME_FIELD)
    context = {field for field in fields if field.startswith(_CONTEXT_PREFIX)}
    if captures and context:
        causes |= captures
        fields -= context
    if fields:
        causes.add(_FIELDS)
    return causes, fields


def _explain(cause: str, runner: str, fields: set[str]) -> str:
    if cause == "profile_not_supported":
        text = (
            f"for the runner {runner}, goppi does not export the run conditions, "
            f"for example the model and the budget ({cause})."
        )
        if runner == DETERMINISTIC_RUNNER:
            return text + (
                " This runner calls no model. The example of `goppi try` uses it,"
                " so this is normal for the example."
            )
        return text
    if cause == "capture_policy_unrecorded":
        return (
            "the run has no record of its conditions, "
            f"for example the model and the budget ({cause})."
        )
    if cause == _OUTCOME_FIELD:
        return (
            "at least one version has no value from the grader. "
            "Read `status` and `reason` in `outcome`."
        )
    return f"the export does not have these fields for at least one version: {_names(fields)}."


def comparability_notice(report: dict[str, object]) -> str | None:
    """Return the text for a validated trajectory report, or None if no pair is unknown.

    The text has only counts, contract field names, reason codes and the runner profile."""
    comparisons = cast(list[dict[str, Any]], report["comparisons"])
    unknown = [item for item in comparisons if item["comparability"]["state"] == "unknown"]
    if not unknown:
        return None
    runner = cast(dict[str, str], report["runner"])["profile"]
    counts: Counter[str] = Counter()
    missing: set[str] = set()
    for item in unknown:
        causes, fields = _causes(item)
        counts.update(causes)
        missing |= fields
    different = [
        {
            reason["field"]
            for reason in item["comparability"]["reasons"]
            if reason["reason"] == "different_context"
        }
        for item in comparisons
        if item["comparability"]["state"] == "not_comparable"
    ]
    lines = [
        "Note: eosa cannot tell if the two versions had the same conditions in "
        f"{len(unknown)} of {_pairs(len(comparisons))} (`comparability` is `unknown`). "
        "This is not an error.",
        *(
            f"  Cause, {_pairs(count)}: {_explain(cause, runner, missing)}"
            for cause, count in sorted(counts.items(), key=lambda entry: (-entry[1], entry[0]))
        ),
    ]
    if counts.total() > len(unknown):
        lines.append("  A pair can have more than one cause.")
    if different:
        lines.append(
            f"  Different conditions, {_pairs(len(different))} (`not_comparable`): "
            f"{_names(set[str]().union(*different))}."
        )
    if counts.keys() & set(_NO_CONTEXT_REASONS):
        advice = "  A new export of the same run does not add the conditions."
        if runner != DETERMINISTIC_RUNNER:
            advice += " To check them, read the settings of the run in its goppi project."
        lines.append(advice)
    lines.append(
        "  Next: report the outcomes as goppi recorded them. For the `unknown` pairs, do not "
        "say that the conditions were the same, or that they were different."
    )
    return "\n".join(lines)
