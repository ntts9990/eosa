"""Record selected statistics results in a ledger, or synthesize one ledger."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import cast

from eosa.cli.evidence import (
    EvidenceError,
    OutputSchemas,
    ReportOutput,
    plain_report,
    run_cli,
    usage_error,
    with_choice,
)
from eosa.cli.local_json import validate
from eosa.cli.project_checklist import read_checklist
from eosa.cli.statistics_comparison_text import (
    comparison_statements,
    external_statement,
    gate_statement,
)
from eosa.cli.statistics_input import (
    common_input_error,
    decoded_object,
    read_declaration,
    read_report_pair,
    refusal_error,
    validated_file,
    with_form_detail,
)
from eosa.cli.statistics_run_statement_text import ledger_statement, synthesis_statements
from eosa.cli.statistics_summary import (
    blank_statements,
    conclusion_statement,
    configure_output,
    outcome_statements,
    render_ledger,
)
from eosa.instrument.evidence.case_repeat_reliability import (
    INPUT_SCHEMA as CASE_REPEAT_INPUT_SCHEMA,
)
from eosa.instrument.evidence.case_repeat_reliability import (
    RESULT_SCHEMA as CASE_REPEAT_RESULT_SCHEMA,
)
from eosa.instrument.evidence.case_repeat_reliability import (
    CaseRepeatInputError,
    evaluate_case_repeat,
)
from eosa.instrument.evidence.checklist_table import ChecklistError, checklist_binding
from eosa.instrument.evidence.comparison_lock import ComparisonRefusal
from eosa.instrument.evidence.document_versions import (
    PAIRED_INPUT_V1,
    VersionRefusal,
    check_version,
)
from eosa.instrument.evidence.harm_margin import POLICY_SCHEMA_V4, parse_comparison
from eosa.instrument.evidence.statistics_blanks import BLANK_RULES
from eosa.instrument.evidence.statistics_external_paired import (
    LEDGER_SCHEMA as EXTERNAL_LEDGER_SCHEMA,
)
from eosa.instrument.evidence.statistics_external_paired import (
    REPORT_SCHEMA as EXTERNAL_REPORT_SCHEMA,
)
from eosa.instrument.evidence.statistics_external_paired import (
    ExternalPairedError,
    check_external_report,
)
from eosa.instrument.evidence.statistics_report_binding import (
    Artifact,
    bind_report,
    explain_primary_refusals,
    primary_index,
)
from eosa.instrument.evidence.statistics_run_statement import MEMBER as RUN_STATEMENT
from eosa.instrument.evidence.statistics_run_statement import SCHEMA as RUN_STATEMENT_SCHEMA
from eosa.instrument.evidence.statistics_run_statement import (
    check_run_statement,
    with_run_statement,
    with_run_statements,
)
from eosa.instrument.evidence.statistics_selection import (
    COST_INPUT_SCHEMA,
    COST_SELECTION_SCHEMA,
    INPUT_SCHEMA,
    INPUT_SCHEMA_V2,
    SelectionInputError,
    parse_declaration,
)
from eosa.instrument.evidence.statistics_selection import (
    RESULT_SCHEMA as SELECTION_SCHEMA,
)
from eosa.instrument.evidence.statistics_selection import RESULT_SCHEMA_V2 as SELECTION_SCHEMA_V2
from eosa.instrument.evidence.statistics_synthesis import (
    BLANKS_POLICY_SCHEMA,
    BLANKS_SYNTHESIS_SCHEMA,
    CHECKLIST_LEDGER_SCHEMA,
    COST_LEDGER_SCHEMA,
    COST_POLICY_SCHEMA,
    COST_SYNTHESIS_SCHEMA,
    DESIGN_LEDGER_SCHEMA,
    EXTENDED_LEDGER_SCHEMAS,
    LEDGER_SCHEMA,
    MC_LEDGER_SCHEMA,
    OUTCOME_COST_SYNTHESIS_SCHEMA,
    OUTCOME_SYNTHESIS_SCHEMA,
    POLICY_SCHEMA,
    RULE_BY_SCHEMA,
    RULE_BY_STATED_SCHEMA,
    STATED_LEDGER_SCHEMA,
    STATED_SYNTHESIS_SCHEMA,
    SYNTHESIS_SCHEMA,
    SYNTHESIS_SCHEMA_V2,
    StatisticsLedgerError,
    SuppliedResult,
    SynthesisPolicy,
    blanks_choice_missing,
    build_ledger,
    check_ledger,
    ledger_profile,
    parse_policy,
    parse_policy_v4,
    synthesize_choices,
)
from eosa.instrument.ingest.schema import packaged_validator
from eosa.instrument.service.rare_violation import exact_upper_limit

RESULT_MAX_BYTES = 1_048_576
LEDGER_MAX_BYTES = 4_194_304
POLICY_MAX_BYTES = 16 * 1024
# Far above the largest valid statement, so the contract can name the limit that failed.
RUN_STATEMENT_MAX_BYTES = 1_048_576
MAX_RESULTS = 8
MAX_LEDGERS = 8
CASE_REPEAT_MAX_BYTES = 16 * 1_048_576


def configure(parser: argparse.ArgumentParser) -> None:
    parser.description = (
        "With --declaration and --result, record selected statistics results in one ledger. "
        "With --ledger, write the deterministic synthesis of that ledger; repeat --ledger "
        "once for each multiverse choice in the policy, in policy order. "
        "With --case-repeat, compute the case-by-repeat reliability result. "
        "With --external-report, record one advisory external paired report; "
        "that ledger has no conclusion. "
        "The conclusion of a synthesis is reject or needs_human_review; nothing is approved."
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--declaration", type=Path, metavar="FILE")
    source.add_argument("--ledger", type=Path, action="append", metavar="FILE")
    source.add_argument("--case-repeat", type=Path, metavar="FILE")
    source.add_argument(
        "--external-report", type=Path, metavar="FILE",
        help="Record one advisory external paired report as a source claim.",
    )
    parser.add_argument("--result", type=Path, action="append", default=[], metavar="FILE")
    parser.add_argument("--policy", type=Path, metavar="FILE")
    parser.add_argument("--for-self-improvement-gate", action="store_true", help=(
        "Say that the test is for the gate of an agent that improves itself. Version 1 of the "
        "policy needs it. For each other test, use version 4."))
    parser.add_argument("--checklist", type=Path, metavar="FILE", help=(
        "Bind or recheck a paired checklist table with a versioned statistics ledger."
    ))
    parser.add_argument("--run-statement", type=Path, metavar="FILE", help=(
        "With --declaration, record what the operator states about the run "
        "(statistics_run_statement.v1). eosa does not check it."
    ))
    parser.add_argument("--report-ready", action="store_true",
                        help="Bind the synthesis and selected artifacts for render-report.")
    parser.add_argument("--pair-binary", type=Path, metavar="FILE",
                        help="Commit separate paired accounting with --report-ready.")
    parser.add_argument("--explain-refusals", action="store_true",
                        help="Include goal-local refusal details in the synthesis JSON.")
    configure_output(parser)


def _ledger_error(exc: StatisticsLedgerError, location: str) -> EvidenceError:
    code = "INPUT_BINDING_MISMATCH" if exc.binding else "INVALID_INPUT"
    return common_input_error(exc.code, location, code=code)


def _results(paths: list[Path]) -> list[SuppliedResult]:
    results: list[SuppliedResult] = []
    for index, path in enumerate(paths):
        location = f"/result/{index}"
        document, identity = decoded_object(path, location=location, maximum=RESULT_MAX_BYTES)
        schema = document.get("schema")
        accepted = (*RULE_BY_SCHEMA, *RULE_BY_STATED_SCHEMA)
        if schema not in accepted:
            raise common_input_error(
                "UNSUPPORTED_RESULT_SCHEMA", location, accepted_formats=accepted
            )
        validate(
            packaged_validator(cast(str, schema)),
            document,
            EvidenceError,
            "INVALID_INPUT",
            location,
        )
        results.append(SuppliedResult(cast(str, schema), document, identity))
    return results


def _checklist(path: Path | None) -> dict[str, object] | None:
    if path is None:
        return None
    document, identity = read_checklist(path, location="/checklist")
    try:
        return checklist_binding(document, identity)
    except ChecklistError as exc:
        raise common_input_error(str(exc), "/checklist") from exc


def _assemble(args: argparse.Namespace) -> dict[str, object]:
    paths = cast(list[Path], args.result)
    if args.policy is not None or len(paths) > MAX_RESULTS:
        raise usage_error()
    document, identity = read_declaration(cast(Path, args.declaration))
    try:
        declaration = parse_declaration(document)
    except SelectionInputError as exc:
        raise common_input_error(exc.code, "/input") from exc
    location = "/result"
    try:
        ledger = build_ledger(
            document, declaration, identity, _results(paths),
            checklist=_checklist(cast(Path | None, args.checklist)),
        )
        location = "/run_statement"
        if args.run_statement is None:
            return ledger
        return with_run_statement(ledger, *validated_file(
            cast(Path, args.run_statement), schema=RUN_STATEMENT_SCHEMA, location=location,
            maximum=RUN_STATEMENT_MAX_BYTES,
        ))
    except StatisticsLedgerError as exc:
        raise _ledger_error(exc, location) from exc


def checked_ledger(
    path: Path, location: str, checklist: dict[str, object] | None,
    *, require_checklist: bool = True,
) -> tuple[dict[str, object], str]:
    ledger, identity = decoded_object(path, location=location, maximum=LEDGER_MAX_BYTES)
    delivered_schema = ledger.get("schema")
    if delivered_schema == EXTERNAL_LEDGER_SCHEMA:
        raise common_input_error(
            "EXTERNAL_PAIRED_LEDGER_UNSUPPORTED_HERE", location, code="UNSUPPORTED_FORMAT",
        )
    known_schemas = (
        DESIGN_LEDGER_SCHEMA, MC_LEDGER_SCHEMA, COST_LEDGER_SCHEMA, CHECKLIST_LEDGER_SCHEMA,
        *EXTENDED_LEDGER_SCHEMAS,
        STATED_LEDGER_SCHEMA,
    )
    schema = cast(str, delivered_schema) if delivered_schema in known_schemas else LEDGER_SCHEMA
    validate(packaged_validator(schema), ledger, EvidenceError, "INVALID_INPUT", location)
    profile = ledger_profile(ledger)
    if profile == CHECKLIST_LEDGER_SCHEMA and checklist is None and require_checklist:
        raise common_input_error("CHECKLIST_REQUIRED_FOR_LEDGER_REPLAY", "/checklist")
    if (require_checklist or checklist is not None) and (
        checklist != ledger.get("checklist_binding")
    ):
        raise common_input_error(
            "CHECKLIST_LEDGER_IDENTITY_MISMATCH", "/checklist", code="INPUT_BINDING_MISMATCH",
        )
    declared = cast(dict[str, object], ledger["declaration"])
    declaration_schema, selection_schema = {
        COST_LEDGER_SCHEMA: (COST_INPUT_SCHEMA, COST_SELECTION_SCHEMA),
        DESIGN_LEDGER_SCHEMA: (INPUT_SCHEMA_V2, SELECTION_SCHEMA_V2),
        CHECKLIST_LEDGER_SCHEMA: (INPUT_SCHEMA_V2, SELECTION_SCHEMA_V2),
    }.get(profile, (INPUT_SCHEMA, SELECTION_SCHEMA))
    validate(
        packaged_validator(declaration_schema),
        declared["document"],
        EvidenceError,
        "INVALID_INPUT",
        location,
    )
    validate(
        packaged_validator(selection_schema),
        ledger["selection"],
        EvidenceError,
        "INVALID_INPUT",
        location,
    )
    for entry in cast(list[dict[str, object]], ledger["entries"]):
        if entry["state"] == "recorded":
            validate(
                packaged_validator(cast(str, entry["result_schema"])),
                entry["result"],
                EvidenceError,
                "INVALID_INPUT",
                location,
            )
    try:
        declaration = parse_declaration(declared["document"])
    except SelectionInputError as exc:
        raise common_input_error(exc.code, location) from exc
    if RUN_STATEMENT in ledger:
        validate(
            packaged_validator(RUN_STATEMENT_SCHEMA),
            cast(dict[str, object], ledger[RUN_STATEMENT])["statement"],
            EvidenceError,
            "INVALID_INPUT",
            location,
        )
    try:
        check_ledger(ledger, declaration)
        check_run_statement(ledger)
    except StatisticsLedgerError as exc:
        raise _ledger_error(exc, location) from exc
    return ledger, identity


def _synthesis(args: argparse.Namespace) -> dict[str, object]:
    paths = cast(list[Path], args.ledger)
    if cast(list[Path], args.result) or len(paths) > MAX_LEDGERS:
        raise usage_error()
    checklist = _checklist(cast(Path | None, args.checklist))
    ledgers = [
        checked_ledger(path, "/ledger" if len(paths) == 1 else f"/ledger/{index}", checklist)
        for index, path in enumerate(paths)
    ]
    policy = _policy(args)
    try:
        result = synthesize_choices(ledgers, policy, exact_upper_limit)
        result = with_run_statements(result, [document for document, _ in ledgers])
        artifacts = [Artifact(*item) for item in ledgers]
        if args.explain_refusals or args.report_ready:
            primary = artifacts[primary_index(result, artifacts)]
            result["refusal_details"] = explain_primary_refusals(primary.document)
        if not args.report_ready:
            return result
        pair = read_report_pair(cast(Path | None, args.pair_binary))
        return bind_report(result, artifacts, pair)
    except (ComparisonRefusal, VersionRefusal) as exc:
        raise refusal_error(exc, "/policy") from None
    except StatisticsLedgerError as exc:
        raise _ledger_error(exc, "/ledger") from exc


def _policy(args: argparse.Namespace) -> SynthesisPolicy | None:
    policy = None
    if args.policy is not None:
        document, policy_sha = decoded_object(
            cast(Path, args.policy), location="/policy", maximum=POLICY_MAX_BYTES
        )
        delivered = document.get("schema")
        if delivered == POLICY_SCHEMA:
            try:
                check_version(
                    delivered, action="calculate", input_of_the_ledger=PAIRED_INPUT_V1,
                    stated_for_the_gate=cast(bool, args.for_self_improvement_gate),
                )
            except VersionRefusal as exc:
                raise refusal_error(exc, "/policy") from None
        stated = delivered == POLICY_SCHEMA_V4
        schema = (
            cast(str, delivered)
            if stated or delivered in (COST_POLICY_SCHEMA, BLANKS_POLICY_SCHEMA)
            else POLICY_SCHEMA
        )
        if stated:
            try:
                parse_comparison(document, exact_upper_limit)
            except ComparisonRefusal as exc:
                raise with_form_detail(
                    refusal_error(exc, "/policy"), POLICY_SCHEMA_V4, document
                ) from None
        if blanks_choice_missing(document):
            raise with_choice(
                EvidenceError("INVALID_INPUT", "BLANKS_RULE_REQUIRED", "/policy"),
                "/violation_rate/blanks", BLANK_RULES,
            )
        validate(packaged_validator(schema), document, EvidenceError, "INVALID_INPUT", "/policy")
        try:
            policy = (
                parse_policy_v4(document, policy_sha, exact_upper_limit) if stated
                else parse_policy(document, policy_sha)
            )
        except StatisticsLedgerError as exc:
            raise _ledger_error(exc, "/policy") from exc
    return policy


def _case_repeat(args: argparse.Namespace) -> dict[str, object]:
    if cast(list[Path], args.result) or args.policy is not None or args.checklist is not None:
        raise usage_error()
    document, identity = decoded_object(
        cast(Path, args.case_repeat), location="/input", maximum=CASE_REPEAT_MAX_BYTES
    )
    validate(
        packaged_validator(CASE_REPEAT_INPUT_SCHEMA),
        document,
        EvidenceError,
        "INVALID_INPUT",
        "/input",
    )
    try:
        return evaluate_case_repeat(document, identity)
    except CaseRepeatInputError as exc:
        code = "INPUT_LIMIT_EXCEEDED" if exc.code == "TOO_MANY_SCORES" else "INVALID_INPUT"
        raise common_input_error(exc.code, "/input", code=code) from exc


def _record_external(args: argparse.Namespace) -> dict[str, object]:
    if args.result or args.policy is not None or args.checklist is not None:
        raise usage_error()
    location = "/external_report"
    report, identity = decoded_object(
        cast(Path, args.external_report), location=location, maximum=RESULT_MAX_BYTES,
    )
    validate(
        packaged_validator(EXTERNAL_REPORT_SCHEMA),
        report, EvidenceError, "INVALID_INPUT", location,
    )
    try:
        check_external_report(report)
    except ExternalPairedError as exc:
        raise common_input_error(str(exc), location, code="INPUT_BINDING_MISMATCH") from exc
    return {
        "schema": EXTERNAL_LEDGER_SCHEMA,
        "record_state": "recorded_source_claim",
        "report_file_sha256": identity,
        "report": report,
    }


def produce(args: argparse.Namespace) -> dict[str, object]:
    if ((args.report_ready or args.explain_refusals or args.pair_binary is not None)
         and args.ledger is None
            or args.pair_binary is not None and not args.report_ready
            or args.run_statement is not None and args.declaration is None):
        raise usage_error()
    if args.declaration is not None:
        return _assemble(args)
    if args.case_repeat is not None:
        return _case_repeat(args)
    if args.external_report is not None:
        return _record_external(args)
    return _synthesis(args)


def _output_schema(args: argparse.Namespace) -> OutputSchemas:
    if args.declaration is not None:
        return (
            LEDGER_SCHEMA, MC_LEDGER_SCHEMA, DESIGN_LEDGER_SCHEMA, COST_LEDGER_SCHEMA,
            CHECKLIST_LEDGER_SCHEMA, *EXTENDED_LEDGER_SCHEMAS, STATED_LEDGER_SCHEMA,
        )
    if args.case_repeat is not None:
        return CASE_REPEAT_RESULT_SCHEMA
    if args.external_report is not None:
        return EXTERNAL_LEDGER_SCHEMA
    return (
        SYNTHESIS_SCHEMA, SYNTHESIS_SCHEMA_V2, COST_SYNTHESIS_SCHEMA,
        OUTCOME_SYNTHESIS_SCHEMA, OUTCOME_COST_SYNTHESIS_SCHEMA, BLANKS_SYNTHESIS_SCHEMA,
        STATED_SYNTHESIS_SCHEMA,
    )


def _human(report: dict[str, object]) -> str:
    """Put the conclusion, the counted outcomes, and the operator statement before the JSON."""
    if "conclusion" in report:
        stated = [
            f"Synthesis: {conclusion_statement(report)}", *gate_statement(report),
            *comparison_statements(report), *blank_statements(report),
            *outcome_statements(report), *synthesis_statements(report),
        ]
    elif "entries" in report:
        stated = [
            *external_statement(report), *outcome_statements(report), *ledger_statement(report),
        ]
    else:
        stated = []
    head, body = plain_report(report).split("\n", 1)
    return "\n".join([head, *stated, body])


def main(argv: list[str]) -> int:
    return run_cli(
        "statistics-ledger",
        argv,
        configure,
        produce,
        ReportOutput(
            _output_schema,
            LEDGER_MAX_BYTES,
            human=_human,
            summary=render_ledger,
        ),
    )
