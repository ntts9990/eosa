"""Record selected statistics results in a ledger, or synthesize one ledger."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import cast

from eosa.cli.evidence import EvidenceError, ReportOutput, run_cli, usage_error
from eosa.cli.local_json import validate
from eosa.cli.statistics_paired import common_input_error, decoded_object
from eosa.cli.statistics_select import read_declaration
from eosa.instrument.evidence.statistics_selection import (
    INPUT_SCHEMA,
    SelectionInputError,
    parse_declaration,
)
from eosa.instrument.evidence.statistics_selection import (
    RESULT_SCHEMA as SELECTION_SCHEMA,
)
from eosa.instrument.evidence.statistics_synthesis import (
    LEDGER_SCHEMA,
    POLICY_SCHEMA,
    RULE_BY_ID,
    RULE_BY_SCHEMA,
    SYNTHESIS_SCHEMA,
    StatisticsLedgerError,
    SuppliedResult,
    build_ledger,
    check_ledger,
    parse_policy,
    synthesize,
)
from eosa.instrument.ingest.schema import packaged_validator

RESULT_MAX_BYTES = 1_048_576
LEDGER_MAX_BYTES = 4_194_304
POLICY_MAX_BYTES = 16 * 1024
MAX_RESULTS = 8


def configure(parser: argparse.ArgumentParser) -> None:
    parser.description = (
        "With --declaration and --result, record selected statistics results in one ledger. "
        "With --ledger, write the deterministic synthesis of that ledger. "
        "The conclusion is reject or needs_human_review; nothing is approved."
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--declaration", type=Path, metavar="FILE")
    source.add_argument("--ledger", type=Path, metavar="FILE")
    parser.add_argument("--result", type=Path, action="append", default=[], metavar="FILE")
    parser.add_argument("--policy", type=Path, metavar="FILE")
    parser.add_argument("--json", action="store_true")


def _ledger_error(exc: StatisticsLedgerError, location: str) -> EvidenceError:
    code = "INPUT_BINDING_MISMATCH" if exc.binding else "INVALID_INPUT"
    return common_input_error(exc.code, location, code=code)


def _results(paths: list[Path]) -> list[SuppliedResult]:
    results: list[SuppliedResult] = []
    for index, path in enumerate(paths):
        location = f"/result/{index}"
        document, identity = decoded_object(path, location=location, maximum=RESULT_MAX_BYTES)
        schema = document.get("schema")
        rule = RULE_BY_SCHEMA.get(schema) if type(schema) is str else None
        if rule is None:
            raise common_input_error("UNSUPPORTED_RESULT_SCHEMA", location)
        validate(
            packaged_validator(rule.result_schema),
            document,
            EvidenceError,
            "INVALID_INPUT",
            location,
        )
        results.append(SuppliedResult(rule.result_schema, document, identity))
    return results


def _assemble(args: argparse.Namespace) -> dict[str, object]:
    paths = cast(list[Path], args.result)
    if args.policy is not None or len(paths) > MAX_RESULTS:
        raise usage_error()
    document, identity = read_declaration(cast(Path, args.declaration))
    try:
        declaration = parse_declaration(document)
    except SelectionInputError as exc:
        raise common_input_error(exc.code, "/input") from exc
    try:
        return build_ledger(document, declaration, identity, _results(paths))
    except StatisticsLedgerError as exc:
        raise _ledger_error(exc, "/result") from exc


def _synthesis(args: argparse.Namespace) -> dict[str, object]:
    if cast(list[Path], args.result):
        raise usage_error()
    ledger, identity = decoded_object(
        cast(Path, args.ledger), location="/ledger", maximum=LEDGER_MAX_BYTES
    )
    validate(packaged_validator(LEDGER_SCHEMA), ledger, EvidenceError, "INVALID_INPUT", "/ledger")
    declared = cast(dict[str, object], ledger["declaration"])
    validate(
        packaged_validator(INPUT_SCHEMA),
        declared["document"],
        EvidenceError,
        "INVALID_INPUT",
        "/ledger",
    )
    validate(
        packaged_validator(SELECTION_SCHEMA),
        ledger["selection"],
        EvidenceError,
        "INVALID_INPUT",
        "/ledger",
    )
    for entry in cast(list[dict[str, object]], ledger["entries"]):
        if entry["state"] == "recorded":
            rule = RULE_BY_ID[cast(str, entry["rule"])]
            validate(
                packaged_validator(rule.result_schema),
                entry["result"],
                EvidenceError,
                "INVALID_INPUT",
                "/ledger",
            )
    try:
        declaration = parse_declaration(declared["document"])
    except SelectionInputError as exc:
        raise common_input_error(exc.code, "/ledger") from exc
    try:
        check_ledger(ledger, declaration)
    except StatisticsLedgerError as exc:
        raise _ledger_error(exc, "/ledger") from exc
    policy = None
    if args.policy is not None:
        document, policy_sha = decoded_object(
            cast(Path, args.policy), location="/policy", maximum=POLICY_MAX_BYTES
        )
        validate(
            packaged_validator(POLICY_SCHEMA), document, EvidenceError, "INVALID_INPUT", "/policy"
        )
        try:
            policy = parse_policy(document, policy_sha)
        except StatisticsLedgerError as exc:
            raise _ledger_error(exc, "/policy") from exc
    return synthesize(ledger, identity, policy)


def produce(args: argparse.Namespace) -> dict[str, object]:
    return _assemble(args) if args.declaration is not None else _synthesis(args)


def main(argv: list[str]) -> int:
    return run_cli(
        "statistics-ledger",
        argv,
        configure,
        produce,
        ReportOutput(
            lambda args: LEDGER_SCHEMA if args.declaration is not None else SYNTHESIS_SCHEMA,
            LEDGER_MAX_BYTES,
        ),
    )
