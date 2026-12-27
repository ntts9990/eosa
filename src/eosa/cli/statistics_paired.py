"""Optional common paired statistic over explicit input or verified Goppi exchanges."""

from __future__ import annotations

import argparse
import re
from pathlib import Path
from typing import Final, cast

from eosa.cli.audit_trajectory import trajectory_cli_error
from eosa.cli.evidence import (
    EvidenceError,
    OutputSchemas,
    ReportOutput,
    plain_report,
    run_cli,
    usage_error,
)
from eosa.cli.local_json import validate
from eosa.cli.statistics_comparison_text import external_statement
from eosa.cli.statistics_groups import group_binding, read_groups
from eosa.cli.statistics_input import (
    common_input_error,
    decoded_object,
    paired_input_v1,
    read_declaration,
    read_paired_input,
)
from eosa.cli.statistics_summary import configure_output, render_paired
from eosa.instrument.evidence.common_paired import (
    ASSUMPTIONS,
    DEFAULT_REPLICATES,
    INPUT_SCHEMA,
    MC_REPORT_SCHEMA,
    MC_RESULT_SCHEMA,
    POLICY_SCHEMA,
    REASONS_REPORT_SCHEMA,
    REASONS_RESULT_SCHEMA,
    REPORT_SCHEMA,
    SEED_BYTES,
    CommonInput,
    CommonPairedError,
    compute_common_paired,
    generate_common_policy,
    parse_common_policy,
)
from eosa.instrument.evidence.paired_outcomes import (
    GROUPED_REPORT,
    PAIRED_INPUT,
    PAIRED_REPORT,
    grouped_result,
    input_facts,
    paired_result,
)
from eosa.instrument.evidence.statistics_case_groups import CaseGroups
from eosa.instrument.evidence.statistics_cluster_paired import METHOD as CLUSTER_METHOD
from eosa.instrument.evidence.statistics_cluster_paired import (
    POLICY_SCHEMA as CLUSTER_POLICY_SCHEMA,
)
from eosa.instrument.evidence.statistics_cluster_paired import (
    REASONS_REPORT_SCHEMA as CLUSTER_REASONS_REPORT_SCHEMA,
)
from eosa.instrument.evidence.statistics_cluster_paired import (
    compute_cluster_paired,
    parse_cluster_policy,
)
from eosa.instrument.evidence.statistics_external_paired import LIMITATIONS as EXTERNAL_LIMITATIONS
from eosa.instrument.evidence.statistics_external_paired import (
    REPORT_SCHEMA as EXTERNAL_REPORT_SCHEMA,
)
from eosa.instrument.evidence.statistics_selection import (
    CLUSTER_REPORT_SCHEMA,
    SelectionInputError,
    parse_declaration,
)
from eosa.instrument.ingest.goppi_common_statistics import project_goppi_common_input
from eosa.instrument.ingest.goppi_external_paired import read_external_paired
from eosa.instrument.ingest.goppi_trajectory import TrajectoryInputError
from eosa.instrument.ingest.goppi_verifier import VerifierError
from eosa.instrument.ingest.local_capture import CaptureError
from eosa.instrument.ingest.schema import packaged_validator

INPUT_MAX_BYTES = 8_388_608
POLICY_MAX_BYTES = 33_554_432
LIMITATIONS = [
    "source_authentication_not_independently_verified",
    "independence_not_verified",
    "resampling_declaration_not_verified",
    "statistical_result_advisory",
]


# The external profile needs Goppi, and the released versions of Goppi cannot check it.
EXTERNAL_REASONS: Final = {
    "GOPPI_VERIFIER_UNAVAILABLE": "EXTERNAL_PAIRED_NEEDS_GOPPI_EXECUTABLE_SEE_HELP",
    "GOPPI_VERIFIER_REFUSED": "EXTERNAL_PAIRED_GOPPI_REFUSED_OR_TOO_OLD_SEE_HELP",
}


def configure(parser: argparse.ArgumentParser) -> None:
    parser.description = (
        "Compute the optional common paired statistic from one explicit input or one "
        "verified Goppi stage. Results are advisory and require human review."
    )
    configure_source(parser)
    parser.add_argument(
        "--external", action="store_true",
        help="Read an external paired exchange of Goppi. eosa asks a Goppi executable to check "
        "it. Install Goppi, or give its path with --goppi-executable. Goppi 0.0.6 and earlier "
        "cannot check this exchange and refuse it. The report describes the difference. It is "
        "not a result of the comparison.",
    )
    parser.add_argument("--groups", type=Path, metavar="FILE", help="Use whole-cluster resampling.")
    parser.add_argument("--independent-clusters", action="store_true")
    parser.add_argument("--cluster-sign-flip-invariance", action="store_true")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--policy", type=Path, metavar="FILE")
    mode.add_argument("--make-policy", action="store_true", help="Generate a policy from --input.")
    seeds = parser.add_mutually_exclusive_group()
    seeds.add_argument("--seed-hex", metavar="HEX", help="Seed as 64 hexadecimal digits.")
    seeds.add_argument(
        "--seed-from-declaration",
        type=Path,
        metavar="FILE",
        help="Use the SHA-256 of a shape-only declaration with the same planned case count.",
    )
    parser.add_argument(
        "--replicates", type=int, help=f"Bootstrap rows (default {DEFAULT_REPLICATES})."
    )
    parser.add_argument(
        "--sign-iterations",
        type=int,
        help=f"Monte Carlo sign rows above 12 cases (default {DEFAULT_REPLICATES}).",
    )
    parser.add_argument("--alpha", type=float, help="Policy significance level (default 0.05).")
    for name in ASSUMPTIONS:
        parser.add_argument(
            "--" + name.replace("_", "-"), action="store_true", help="Assert this assumption."
        )
    parser.add_argument(
        "--include-mc-resolution",
        action="store_true",
        help="Include the smallest attainable p-value for measured Monte Carlo tests.",
    )
    configure_output(parser)


def configure_source(parser: argparse.ArgumentParser) -> None:
    """Register the common explicit-file or verified-exchange source choice."""
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--input", type=Path, metavar="FILE")
    source.add_argument("--exchange", type=Path, metavar="DIR")
    parser.add_argument("--stage", choices=("same_batch", "held_in", "held_out"))
    parser.add_argument("--split", choices=("explore", "confirm"))
    parser.add_argument("--goppi-executable", type=Path, metavar="PATH")


def read_common_input(args: argparse.Namespace) -> tuple[CommonInput, dict[str, object]]:
    input_path = cast(Path | None, args.input)
    exchange = cast(Path | None, args.exchange)
    stage = cast(str | None, args.stage)
    split = cast(str | None, args.split)
    executable = cast(Path | None, args.goppi_executable)
    if input_path is not None:
        if stage is not None or split is not None or executable is not None:
            raise usage_error()
        data, identity = read_paired_input(input_path, maximum=INPUT_MAX_BYTES)
        return data, {
            "kind": "operator_supplied",
            "identity": identity,
            "identity_scope": "input_file_bytes",
            "portable_content_verified": False,
            "authentication": "not_independently_verified",
        }
    if exchange is None or stage is None or split is None:
        raise usage_error()
    try:
        document, identity = project_goppi_common_input(
            exchange, stage=stage, split=split, goppi_executable=executable
        )
    except (CaptureError, TrajectoryInputError, VerifierError) as exc:
        raise trajectory_cli_error(exc) from None
    validate(packaged_validator(INPUT_SCHEMA), document, EvidenceError, "INTERNAL_ERROR")
    return paired_input_v1(document), {
        "kind": "verified_goppi_exchange",
        "identity": identity,
        "identity_scope": "paired_manifest_content",
        "portable_content_verified": True,
        "authentication": "not_independently_verified",
    }


def read_grouped_input(
    args: argparse.Namespace,
) -> tuple[CaseGroups, str, dict[str, object]]:
    data, source = read_common_input(args)
    groups, group_hash = read_groups(cast(Path, args.groups), data, cast(str, source["identity"]))
    return groups, group_hash, source


def _policy_error(exc: CommonPairedError) -> EvidenceError:
    code = (
        "COMPUTATION_LIMIT_EXCEEDED"
        if exc.code == "COMPUTATION_LIMIT_EXCEEDED"
        else "INVALID_INPUT"
    )
    return common_input_error(exc.code, "/policy" + exc.path, code=code)


def _generation_seed(
    args: argparse.Namespace, planned_cases: int, groups: CaseGroups | None
) -> bytes:
    seed_hex = cast(str | None, args.seed_hex)
    if seed_hex is not None:
        if re.fullmatch(rf"[0-9a-fA-F]{{{2 * SEED_BYTES}}}", seed_hex) is None:
            raise common_input_error("INVALID_RESAMPLING_SEED", "/seed")
        return bytes.fromhex(seed_hex)
    document, identity = read_declaration(
        cast(Path, args.seed_from_declaration), location="/declaration"
    )
    try:
        declaration = parse_declaration(document)
    except SelectionInputError as exc:
        raise common_input_error(exc.code, "/declaration") from exc
    if declaration.planned_cases != planned_cases:
        raise common_input_error(
            "DECLARATION_COUNTS_MISMATCH",
            "/declaration/counts/planned_cases",
            code="INPUT_BINDING_MISMATCH",
        )
    if groups is not None:
        actual_strata = tuple((row.name, len(row.case_ids)) for row in groups.strata)
        if (
            declaration.dependence != "clustered"
            or declaration.clusters != len(groups.clusters)
            or declaration.cluster_unit != groups.cluster_unit
            or declaration.strata_declared != bool(groups.strata)
            or (declaration.strata and declaration.strata != actual_strata)
        ):
            raise common_input_error(
                "DECLARATION_CLUSTER_DESIGN_MISMATCH", "/declaration", code="INPUT_BINDING_MISMATCH"
            )
    elif declaration.dependence is not None and not declaration.independent_units:
        raise common_input_error(
            "DECLARATION_REQUIRES_INDEPENDENT_CASES", "/declaration", code="INPUT_BINDING_MISMATCH"
        )
    return bytes.fromhex(identity.removeprefix("sha256:"))


def _grouped_assumptions(
    args: argparse.Namespace, asserted: frozenset[str]
) -> frozenset[str]:
    grouped = args.groups is not None
    cluster_flags = args.independent_clusters or args.cluster_sign_flip_invariance
    if not grouped:
        if cluster_flags:
            raise usage_error()
        return asserted
    if args.include_mc_resolution or {"independent_units", "sign_flip_invariance"} & asserted:
        raise usage_error()
    names = set(asserted)
    if args.independent_clusters:
        names.add("independent_units")
    if args.cluster_sign_flip_invariance:
        names.add("sign_flip_invariance")
    return frozenset(names)


def _make_policy(
    args: argparse.Namespace, planned: int, groups: CaseGroups | None, asserted: frozenset[str]
) -> dict[str, object]:
    seed = _generation_seed(args, planned, groups)
    count = planned if groups is None else len(groups.clusters)
    replicates = DEFAULT_REPLICATES if args.replicates is None else cast(int, args.replicates)
    try:
        policy = generate_common_policy(
            count,
            seed,
            replicates=replicates,
            sign_iterations=cast(int | None, args.sign_iterations),
            alpha=0.05 if args.alpha is None else cast(float, args.alpha),
            asserted_assumptions=asserted,
        )
    except CommonPairedError as exc:
        raise _policy_error(exc) from exc
    if groups is not None:
        policy["schema"] = CLUSTER_POLICY_SCHEMA
        policy["method"] = CLUSTER_METHOD
        policy["cluster_order"] = policy.pop("case_order")
        policy["independent_clusters"] = policy.pop("independent_units")
        policy["cluster_sign_flip_invariance"] = policy.pop("sign_flip_invariance")
    return policy


def _external(args: argparse.Namespace) -> dict[str, object]:
    if (
        args.exchange is None or args.stage is None or args.split is None
        or args.groups is not None or args.include_mc_resolution
    ):
        raise usage_error()
    try:
        projection, source = read_external_paired(
            cast(Path, args.exchange),
            stage=cast(str, args.stage), split=cast(str, args.split),
            goppi_executable=cast(Path | None, args.goppi_executable),
        )
    except (CaptureError, TrajectoryInputError, VerifierError) as exc:
        raise trajectory_cli_error(exc, EXTERNAL_REASONS) from None
    data = projection.data
    policy_doc, identity = decoded_object(
        cast(Path, args.policy), location="/policy", maximum=POLICY_MAX_BYTES,
    )
    try:
        policy = parse_common_policy(policy_doc, len(data.cases))
    except CommonPairedError as exc:
        raise _policy_error(exc) from exc
    validate(
        packaged_validator(POLICY_SCHEMA), policy_doc, EvidenceError, "INVALID_INPUT", "/policy",
    )
    return {
        "schema": EXTERNAL_REPORT_SCHEMA,
        "source": source,
        "policy": {"file_sha256": identity},
        "conditions": dict(projection.conditions),
        "grading": projection.grading.report(),
        "slot_history": list(projection.slot_history),
        "comparison_result": "not_given_description_only",
        "confirmation": "not_established",
        "preregistration": "unverified",
        "limitations": list(EXTERNAL_LIMITATIONS),
        "result": compute_common_paired(data, policy),
    }


def produce(args: argparse.Namespace) -> dict[str, object]:
    options = (
        args.seed_hex,
        args.seed_from_declaration,
        args.replicates,
        args.sign_iterations,
        args.alpha,
    )
    asserted = _grouped_assumptions(
        args, frozenset(name for name in ASSUMPTIONS if getattr(args, name))
    )
    if args.make_policy:
        if (
            args.input is None
            or (args.seed_hex is None and args.seed_from_declaration is None)
            or args.include_mc_resolution
        ):
            raise usage_error()
    elif any(option is not None for option in options) or asserted:
        raise usage_error()
    if args.external:
        return _external(args)
    data, source = read_common_input(args)
    stated = {} if data.facts is None else {PAIRED_INPUT: input_facts(data.facts)}
    planned_cases = len(data.cases)
    bound = None if args.groups is None else read_groups(
        cast(Path, args.groups), data, cast(str, source["identity"])
    )
    if args.make_policy:
        return _make_policy(args, planned_cases, None if bound is None else bound[0], asserted)
    policy_doc, policy_sha = decoded_object(
        cast(Path, args.policy), location="/policy", maximum=POLICY_MAX_BYTES
    )
    if bound is not None:
        groups, groups_sha = bound
        validate(
            packaged_validator(CLUSTER_POLICY_SCHEMA),
            policy_doc, EvidenceError, "INVALID_INPUT", "/policy",
        )
        try:
            grouped_policy = parse_cluster_policy(policy_doc, len(groups.clusters))
            grouped = (grouped_result if stated else compute_cluster_paired)(
                groups, grouped_policy
            )
        except CommonPairedError as exc:
            raise _policy_error(exc) from exc
        return {
            "schema": GROUPED_REPORT if stated
            else CLUSTER_REASONS_REPORT_SCHEMA if "reasons" in grouped
            else CLUSTER_REPORT_SCHEMA,
            "source": source,
            **stated,
            "selection": grouped["selection"],
            "case_groups": group_binding(groups, groups_sha),
            "policy": {"file_sha256": policy_sha},
            "result": grouped,
        }
    try:
        policy = parse_common_policy(policy_doc, planned_cases)
    except CommonPairedError as exc:
        raise _policy_error(exc) from exc
    validate(
        packaged_validator(POLICY_SCHEMA), policy_doc, EvidenceError, "INVALID_INPUT", "/policy"
    )
    result = paired_result(data, policy) if stated else compute_common_paired(
        data, policy, include_mc_resolution=cast(bool, args.include_mc_resolution)
    )
    return {
        "schema": PAIRED_REPORT if stated else {
            MC_RESULT_SCHEMA: MC_REPORT_SCHEMA, REASONS_RESULT_SCHEMA: REASONS_REPORT_SCHEMA,
        }.get(cast(str, result["schema"]), REPORT_SCHEMA),
        "source": source,
        **stated,
        "policy": {"file_sha256": policy_sha},
        "selection": {
            "stage": data.stage,
            "split": data.split,
            "primary_repeat_index": 0,
        },
        "limitations": LIMITATIONS,
        "result": result,
    }


def _output_schema(args: argparse.Namespace) -> OutputSchemas:
    if args.external:
        return EXTERNAL_REPORT_SCHEMA
    if args.groups is not None:
        return CLUSTER_POLICY_SCHEMA if args.make_policy else (
            CLUSTER_REPORT_SCHEMA, CLUSTER_REASONS_REPORT_SCHEMA, GROUPED_REPORT
        )
    if args.make_policy:
        return POLICY_SCHEMA
    versions = (REPORT_SCHEMA, REASONS_REPORT_SCHEMA, PAIRED_REPORT)
    return (*versions, MC_REPORT_SCHEMA) if args.include_mc_resolution else versions


def _human(report: dict[str, object]) -> str:
    """Say before the JSON that a test that ran elsewhere has no result of the comparison."""
    head, body = plain_report(report).split("\n", 1)
    return "\n".join([head, *external_statement(report), body])


def main(argv: list[str]) -> int:
    return run_cli(
        "statistics-paired",
        argv,
        configure,
        produce,
        ReportOutput(
            _output_schema,
            max_bytes=POLICY_MAX_BYTES,
            human=_human,
            summary=render_paired,
        ),
    )
