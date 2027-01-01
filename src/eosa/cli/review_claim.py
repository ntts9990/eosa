"""Review one operator-declared claim that compares two agent settings."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any, Final, cast

from eosa_core.canonical import canonical_bytes

from eosa.cli.evidence import (
    REPORT_MAX_BYTES,
    EvidenceError,
    ReportOutput,
    display,
    output_limit_error,
    output_line_size,
    read_validated,
    run_cli,
)
from eosa.cli.local_json import validate
from eosa.cli.statistics_input import common_input_error
from eosa.instrument.evidence import claim_review
from eosa.instrument.evidence.claim_review import INPUT_SCHEMA, RESULT_SCHEMA, ClaimInputError
from eosa.instrument.ingest.schema import packaged_validator

SUMMARY_SCHEMA: Final = "comparison_claim_review_summary.v1"
SUMMARY_OUTPUT_MAX_BYTES: Final = 16 * 1024
MAX_BYTES: Final = 64 * 1024
MAX_DEPTH: Final = 16
NOTICES: Final = (
    "The operator declared every input value. eosa did not verify them.",
    "No flag does not mean that the claim is true.",
    "eosa compared only the values that the input lists.",
    "Human review required. This report grants no approval.",
)


def configure(parser: argparse.ArgumentParser) -> None:
    parser.description = (
        "Flag weak points in one declared claim that compares two agent settings. "
        "The input is an operator declaration that eosa does not verify. "
        "Exit 0 means that a report was made, with or without flags. "
        "No flag does not mean that the claim is true. "
        "The report repeats flagged values, the closed claim values, "
        "and the run count, the task count, and the cost of each setting. "
        "Do not put private names in attribute values, attribute names, or cost units."
    )
    parser.add_argument(
        "--input", type=Path, required=True, metavar="FILE", help=f"Local {INPUT_SCHEMA} JSON."
    )
    parser.add_argument(
        "--view",
        choices=("full", "summary"),
        default="full",
        help="Select the complete report or a bounded summary without operator text.",
    )
    parser.add_argument("--json", action="store_true", help="Canonical report on stdout.")


def _summary_setting(setting: dict[str, Any]) -> dict[str, object]:
    cost = setting["cost_per_run"]
    return {
        "independent_runs": setting["independent_runs"],
        "tasks_per_run": setting["tasks_per_run"],
        "cost_per_run": (
            {"amount": cast(dict[str, object], cost)["amount"]}
            if isinstance(cost, dict)
            else cost
        ),
    }


def summarize(report: dict[str, object]) -> dict[str, object]:
    """Project closed review findings and counts without operator-supplied strings."""
    validate(packaged_validator(RESULT_SCHEMA), report, EvidenceError, "INTERNAL_ERROR")
    declared = cast(dict[str, Any], report["declared_not_checked"])
    settings = [
        _summary_setting(setting)
        for setting in cast(list[dict[str, Any]], declared["settings"])
    ]
    flags = cast(list[dict[str, Any]], report["flags"])
    grouped: dict[str, dict[str, object]] = {}
    for flag in flags:
        code = cast(str, flag["code"])
        entry = grouped.get(code)
        if entry is None:
            grouped[code] = {
                "rule": flag["rule"],
                "code": code,
                "count": 1,
                "statement": flag["statement"],
                "next_action": flag["next_action"],
            }
        else:
            entry["count"] = cast(int, entry["count"]) + 1
    next_actions = list(dict.fromkeys(cast(str, flag["next_action"]) for flag in flags))
    has_cost = any(isinstance(setting["cost_per_run"], dict) for setting in settings)
    summary: dict[str, object] = {
        "schema": SUMMARY_SCHEMA,
        "view": "summary",
        "input_digest": report["input_digest"],
        "input_basis": report["input_basis"],
        "claim_state": report["claim_state"],
        "declared_not_checked": {
            **{field: declared[field] for field in claim_review.DECLARED_FIELDS},
            "settings": settings,
        },
        "better_basis_statement": report["better_basis_statement"],
        "rules_applied": report["rules_applied"],
        "flag_total": len(flags),
        "flag_counts": list(grouped.values()),
        "next_actions": next_actions,
        "detail_state": {
            "flagged_evidence": "intentionally_omitted" if flags else "not_applicable",
            "cost_units": "intentionally_omitted" if has_cost else "not_applicable",
            "full_view": "review-claim --view full",
        },
        "limitations": report["limitations"],
        "human_review": report["human_review"],
        "merge_authorized": report["merge_authorized"],
    }
    validate(packaged_validator(SUMMARY_SCHEMA), summary, EvidenceError, "INTERNAL_ERROR")
    if output_line_size(canonical_bytes(summary)) > SUMMARY_OUTPUT_MAX_BYTES:
        raise output_limit_error()
    return summary


def produce(args: argparse.Namespace) -> dict[str, object]:
    document, digest = read_validated(
        cast(Path, args.input), INPUT_SCHEMA, "/input", MAX_BYTES, MAX_DEPTH
    )
    try:
        report = claim_review.review_claim(document, digest)
    except ClaimInputError as exc:
        raise common_input_error(exc.reason, f"/input{exc.location}") from exc
    return summarize(report) if getattr(args, "view", "full") == "summary" else report


def render(report: dict[str, object]) -> str:
    flags = cast(list[dict[str, Any]], report["flags"])
    declared = cast(dict[str, Any], report["declared_not_checked"])
    statement = cast(str | None, report["better_basis_statement"])
    lines = [
        f"Claim state: {report['claim_state']}",
        "Declared values that eosa did not check:",
        *(f"  {name}: {display(declared[name])}" for name in claim_review.DECLARED_FIELDS),
        *(
            f"  settings/{index}/{name}: {display(value)}"
            for index, setting in enumerate(declared["settings"])
            for name, value in setting.items()
        ),
        *([statement] if statement else []),
        f"Flags: {len(flags) or 'none'}",
    ]
    for flag in flags:
        lines.append(f"{flag['rule']} {flag['code']}")
        lines.extend(
            f"  {item['pointer']}: {display(item['recorded'])}" for item in flag["evidence"]
        )
        lines.append(f"  {flag['statement']}")
        lines.append(f"  Next: {flag['next_action']}")
    return "\n".join([*lines, *NOTICES])


def render_summary(summary: dict[str, object]) -> str:
    flag_counts = cast(list[dict[str, Any]], summary["flag_counts"])
    declared = cast(dict[str, Any], summary["declared_not_checked"])
    statement = cast(str | None, summary["better_basis_statement"])
    total = cast(int, summary["flag_total"])
    lines = [
        f"Claim state: {summary['claim_state']}",
        "Declared values that eosa did not check (cost units omitted):",
        *(f"  {name}: {display(declared[name])}" for name in claim_review.DECLARED_FIELDS),
        *(
            f"  settings/{index}/{name}: {display(value)}"
            for index, setting in enumerate(declared["settings"])
            for name, value in setting.items()
        ),
        *([statement] if statement else []),
        f"Flags: {total or 'none'}",
    ]
    for flag in flag_counts:
        lines.append(f"{flag['rule']} {flag['code']} (count={flag['count']})")
        lines.append(f"  {flag['statement']}")
        lines.append(f"  Next: {flag['next_action']}")
    return "\n".join([*lines, *NOTICES])


def main(argv: list[str]) -> int:
    return run_cli(
        "review-claim",
        argv,
        configure,
        produce,
        ReportOutput(
            lambda args: SUMMARY_SCHEMA if args.view == "summary" else RESULT_SCHEMA,
            REPORT_MAX_BYTES,
            human=render,
            summary=render_summary,
        ),
    )
