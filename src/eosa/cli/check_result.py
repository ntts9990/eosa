"""Compare the recorded result of a goppi test with a new calculation from its outcomes.

The command reads one exported directory. It does not start goppi, use a model or a network, or
write a file. `docs/contract/GOPPI_PAIRED_RESULT_EXCHANGE_V1.md` has the form of the directory.
"""

from __future__ import annotations

import argparse
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Final, cast

from eosa.cli.evidence import EvidenceError, ReportOutput, display, run_cli
from eosa.cli.installed_code import installed_version
from eosa.cli.statistics_comparison_text import sealed_comparison_statements
from eosa.cli.statistics_input import common_input_error
from eosa.instrument.evidence.comparison_lock import ComparisonRefusal
from eosa.instrument.evidence.comparison_question import RULE, Answer
from eosa.instrument.evidence.goppi_result_check import MAX_PLANNED_CASES, RESULT_SCHEMA, report
from eosa.instrument.ingest.goppi_result_exchange import (
    FORMAT,
    ExchangeCheck,
    ExchangeRefusal,
    check_result_exchange,
)
from eosa.instrument.service.rare_violation import exact_upper_limit

INPUT_SCHEMA: Final = FORMAT
OUTPUT_MAX_BYTES: Final = 1024 * 1024
_SHA256: Final = re.compile(r"[0-9a-f]{64}")
_CODES: Final = {
    "VERSION_NOT_READ": "UNSUPPORTED_FORMAT",
    "RECORD_HAS_NO_RESULT": "UNSUPPORTED_FORMAT",
    "RECORD_NOT_READABLE": "SOURCE_READ_FAILED",
    "RECORD_TOO_LARGE": "INPUT_LIMIT_EXCEEDED",
}
_VERSION_GUIDANCE: Final = {
    "VERSION_NOT_READ": (
        "Use a reader that supports this exchange version or supply a supported exchange."
    ),
    "RECORD_HAS_NO_RESULT": "Supply a paired exchange exported with a sealed comparison result.",
}
_HIDDEN_DECLINES: Final = {
    "decline_with_blanks_counted": (
        "A decline appears with missing outcomes counted against the new version."
    ),
    "decline_with_stopped_baseline_as_pass": (
        "A decline appears with stopped old-version outcomes counted as passes."
    ),
}
_CONCLUSIONS: Final = {
    None: "A person must review the change. The check approves nothing.",
    "check_failed": "Rejected. The record does not pass the check.",
    "result_not_accepted": "Rejected. The two calculations agree, and the result is not accepted.",
    "required_condition_not_met": (
        "Rejected. The two calculations agree, but another required claim did not pass."
    ),
}


def configure(parser: argparse.ArgumentParser) -> None:
    parser.description = (
        "Calculate the result of a finished Goppi test again from its recorded outcomes, and "
        "compare it with the recorded result. Exit code 0 means that the check finished, not that "
        "it passed: read status and conclusion. The check does not show that the run happened, "
        "and it approves no change."
    )
    parser.add_argument(
        "--exchange", required=True, help="Local directory that Goppi exported, with a result."
    )
    parser.add_argument(
        "--expected-manifest-sha256",
        help="SHA-256 of manifest.json, as 64 lower-case hex digits. It names the record.",
    )
    parser.add_argument("--json", action="store_true", help="Emit one JSON line.")


def _check(args: argparse.Namespace) -> ExchangeCheck:
    expected = cast(str | None, args.expected_manifest_sha256)
    if expected is not None and _SHA256.fullmatch(expected) is None:
        raise EvidenceError("USAGE_ERROR", "MANIFEST_SHA256_INVALID", "/expected_manifest_sha256")
    try:
        return check_result_exchange(
            Path(cast(str, args.exchange)),
            expected_manifest_sha256=expected,
            exact_upper=exact_upper_limit,
        )
    except ExchangeRefusal as refusal:
        error = common_input_error(refusal.reason, refusal.location, code=_CODES[refusal.reason])
        error.human_guidance = _VERSION_GUIDANCE.get(refusal.reason)
        if refusal.location == "/paired/execution.json/stages":
            error.human_guidance = (
                f"Each stage's planned_case_count must be at most {MAX_PLANNED_CASES}."
            )
        raise error from None
    except ComparisonRefusal as refusal:
        error = common_input_error(refusal.code, "/paired")
        # The full refusal can contain a case or claim name from the record.
        error.human_guidance = refusal.public_message
        if refusal.code == "RECORD_FORM_INVALID" and not error.human_guidance:
            error.human_guidance = "Check the comparison fields against the exchange format."
        raise error from None


def _difference(row: dict[str, Any]) -> str:
    field = row["field"]
    recorded, expected = display(row["recorded"]), display(row["calculated"])
    if field == "execution/comparison/mixed_order_kept":
        return (
            f"  {field} must be null because neither held_in nor held_out was evaluated. "
            f"Recorded {recorded}."
        )
    if field.startswith("execution/stages/") and field.endswith("/reason_code"):
        return f"  {field} must match stop_reason. Expected {expected}, recorded {recorded}."
    return f"  {display(field)}: recorded {recorded}, calculated {expected}"


def _thinking_level(runner: Mapping[str, Any]) -> str:
    """A missing level does not say that the model did no reasoning. `none` is a level."""
    source, level = runner["thinking_level_source"], runner["thinking_level"]
    if source == "not_sent":
        return "Goppi sent no level, and the model can still reason by default"
    if level is None:
        return "not recorded"
    if source == "runner_default":
        return f"{display(level)}, the default of Goppi because the plan has no level"
    return f"{display(level)}, from the plan"


def declared_runner(runner: Mapping[str, Any]) -> list[str]:
    if runner["model"] is None:
        return ["The runner that Goppi declared for both versions calls no model."]
    return [
        "Goppi declared one runner for both versions. "
        f"Provider: {display(runner['provider'])}. Model: {display(runner['model'])}. "
        f"Thinking level: {_thinking_level(runner)}.",
        "The record does not show which model answered or which settings it used. So eosa cannot "
        "tell if they were the same for both versions.",
    ]


def _human(
    result: dict[str, object], answer: Answer | None, runner: Mapping[str, Any] | None
) -> str:
    found = cast(Any, result)
    recorded, calculated = found["goppi"], found["recomputed"]
    details = (
        sealed_comparison_statements(answer) if answer is not None
        else ["Comparison details are unavailable."]
    )
    lines = [
        _CONCLUSIONS[found["conclusion_reason"]],
        *details,
        f"Check: {found['status']}",
        f"Recorded by Goppi: {_result(recorded)}",
        f"Calculated by eosa: {_result(calculated)}",
    ]
    if answer is not None:
        if answer.result == "inconclusive":
            lines.append("The test does not answer the question.")
        if (decline := _HIDDEN_DECLINES.get(answer.reason)) is not None:
            lines.append(decline)
        lines.append(f"Comparison rule: {RULE}.")
    if found["reasons"]:
        lines.append("Why the check failed: " + ", ".join(found["reasons"]))
    lines.extend(_difference(row) for row in found["differences"])
    manifest = found["manifest"]
    lines.append(f"Manifest: {manifest['sha256']} ({manifest['reference']})")
    if manifest["reference"] == "not_given":
        lines.extend([
            "Without a reference hash, another consistent exchange can still pass if it replaces "
            "the entire record.",
            "Pass the separately kept SHA-256 of the outer manifest.json with "
            "--expected-manifest-sha256.",
        ])
    lines += [
        "Goppi recorded if the mixed order was kept and if the other required claims passed. "
        "eosa did not calculate these values.",
        *(declared_runner(runner) if runner and found["status"] == "passed" else ()),
        "The check does not show that the run happened.",
    ]
    return "\n".join(lines)


def _result(value: Any) -> str:
    if value is None:
        return "not available"
    return f"{value['result']} ({value['reason']}, {value['stage']})"


def main(argv: list[str]) -> int:
    answer: Answer | None = None
    runner: Mapping[str, Any] | None = None

    def produce(args: argparse.Namespace) -> dict[str, object]:
        nonlocal answer, runner
        checked = _check(args)
        answer, runner = checked.outcome.answer, checked.runner
        return report(checked.files, checked.outcome, installed_version())

    return run_cli(
        "check-result",
        argv,
        configure,
        produce,
        ReportOutput(
            RESULT_SCHEMA, OUTPUT_MAX_BYTES, human=lambda result: _human(result, answer, runner)
        ),
    )
