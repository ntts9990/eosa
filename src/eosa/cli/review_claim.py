"""Review one operator-declared claim that compares two agent settings."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any, Final, cast

from eosa.cli.evidence import ReportOutput, display, read_validated, run_cli
from eosa.cli.statistics_input import common_input_error
from eosa.instrument.evidence import claim_review
from eosa.instrument.evidence.claim_review import INPUT_SCHEMA, RESULT_SCHEMA, ClaimInputError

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
    parser.add_argument("--json", action="store_true", help="Canonical report on stdout.")


def produce(args: argparse.Namespace) -> dict[str, object]:
    document, digest = read_validated(
        cast(Path, args.input), INPUT_SCHEMA, "/input", MAX_BYTES, MAX_DEPTH
    )
    try:
        return claim_review.review_claim(document, digest)
    except ClaimInputError as exc:
        raise common_input_error(exc.reason, f"/input{exc.location}") from exc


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


def main(argv: list[str]) -> int:
    return run_cli(
        "review-claim", argv, configure, produce, ReportOutput(RESULT_SCHEMA, human=render)
    )
