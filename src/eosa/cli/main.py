"""Wire one command registration source to help, dispatch, and capability discovery."""

from __future__ import annotations

import argparse
import contextlib
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from eosa.acceptance import claims as acceptance_claims
from eosa.acceptance import decision as acceptance_decision
from eosa.cli import (
    accept,
    audit_authoring,
    audit_baseline,
    audit_counts,
    audit_deepeval,
    audit_langfuse,
    audit_promptfoo,
    audit_run,
    audit_trajectory,
    boundary,
    capabilities,
    commands,
    compare_declarations,
    compare_results,
    inspect_result,
    inspection,
    installed_code,
    instrument,
    measure,
    pair_binary,
    prepare_event_policy,
    project_baseline,
    project_checklist,
    record_baseline,
    record_cross_artifact,
    record_deepeval,
    record_deepeval_bound,
    record_langfuse,
    record_promptfoo,
    record_trajectory,
    records,
    release,
    render,
    review_artifacts,
    review_claim,
    review_pair,
    statistics_bounds,
    statistics_cost,
    statistics_judge,
    statistics_ledger,
    statistics_paired,
    statistics_rare,
    statistics_report,
    statistics_select,
)
from eosa.cli.capabilities import CommandDescriptor, Handler, profile
from eosa.cli.evidence import EvidenceArgumentParser, EvidenceError, emit_error
from eosa.instrument.evidence.deepeval_compat import (
    ACCOUNTING_SCHEMA as DEEPEVAL_AUTO_ACCOUNTING_SCHEMA,
)
from eosa.instrument.evidence.deepeval_compat import SOURCE_FORMAT as DEEPEVAL_SOURCE_FORMAT
from eosa.instrument.evidence.deepeval_compat import (
    TRACE_SCHEMA as DEEPEVAL_AUTO_TRACE_SCHEMA,
)
from eosa.instrument.evidence.document_versions import PAIRED_INPUT_V2
from eosa.instrument.evidence.harm_margin import POLICY_SCHEMA_V4
from eosa.instrument.evidence.langfuse_compat import (
    ACCOUNTING_SCHEMA as LANGFUSE_ACCOUNTING_SCHEMA,
)
from eosa.instrument.evidence.langfuse_compat import AUTO_PROFILE as LANGFUSE_AUTO_PROFILE
from eosa.instrument.evidence.langfuse_compat import ROW_INDEX_SCHEMA as LANGFUSE_ROW_SCHEMA
from eosa.instrument.evidence.langfuse_compat import (
    SCORE_SOURCE_SCHEMA as LANGFUSE_SCORE_SOURCE_SCHEMA,
)
from eosa.instrument.evidence.paired_outcomes import (
    BOUNDS_RESULT,
    GROUPED_REPORT,
    JUDGE_RESULT,
    PAIRED_REPORT,
)
from eosa.instrument.evidence.promptfoo_compat import (
    ACCOUNTING_SCHEMA as PROMPTFOO_AUTO_ACCOUNTING_SCHEMA,
)
from eosa.instrument.evidence.promptfoo_compat import (
    ACTIONS_SCHEMA as PROMPTFOO_AUTO_ACTIONS_SCHEMA,
)
from eosa.instrument.evidence.promptfoo_compat import (
    ROW_INDEX_SCHEMA as PROMPTFOO_AUTO_ROW_INDEX_SCHEMA,
)
from eosa.instrument.evidence.statistics_blanks import STATED_SCHEMAS as RARE_RESULTS
from eosa.instrument.evidence.statistics_synthesis import (
    BLANKS_LEDGER_SCHEMA,
    OUTCOME_LEDGER_SCHEMAS,
    RULE_BY_STATED_SCHEMA,
    STATED_LEDGER_SCHEMA,
    STATED_SYNTHESIS_SCHEMA,
)
from eosa.instrument.ingest.codecs.promptfoo import SUPPORTED_VERSIONS as PROMPTFOO_VERSIONS

Standalone = Callable[[list[str]], int]


def _standalone(handler: Standalone) -> Handler:
    def invoke(command: str, argv: list[str]) -> int:
        del command
        return handler(argv)

    return invoke


def _instrument(command: str, argv: list[str]) -> int:
    return instrument.main(command, argv)


def _configure_absence(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--root", type=Path, required=True, help="Population directory.")
    parser.add_argument("--glob", required=True, help="Glob pattern relative to --root.")
    parser.add_argument("--min", type=int, required=True, help="Minimum population size.")
    parser.add_argument("--exemptions", type=Path, default=None, help="exemptions.v1 JSON path.")
    parser.add_argument("--exemption-key", default=None, help="Key into --exemptions.")
    parser.add_argument("--now", default=None, help="ISO8601 date vs. exemption expiry.")
    parser.add_argument("--json", action="store_true", help="Print cli_result.v1 JSON.")
    parser.set_defaults(handler=commands.cmd_absence)


def _configure_drift(parser: argparse.ArgumentParser) -> None:
    drift_sub = parser.add_subparsers(dest="drift_command", required=True)
    check = drift_sub.add_parser("check", help="Verify pins and fold in the population rule.")
    check.add_argument("--pins-root", type=Path, default=None)
    check.add_argument("--siblings-root", type=Path, default=None)
    check.add_argument("--exemptions", type=Path, default=None, help="exemptions.v1 JSON path.")
    check.add_argument("--now", default=None, help="ISO8601 date vs. exemption expiry.")
    check.add_argument("--json", action="store_true", help="Print cli_result.v1 JSON.")
    check.set_defaults(handler=commands.cmd_drift_check)


def _configure_pins(parser: argparse.ArgumentParser) -> None:
    pins_sub = parser.add_subparsers(dest="pins_command", required=True)
    refresh = pins_sub.add_parser("refresh", help="Re-pin a repo from its sibling checkout.")
    refresh.add_argument("--repo", required=True, help="Repo name under --pins-root/active/.")
    refresh.add_argument("--pins-root", type=Path, default=None)
    refresh.add_argument("--siblings-root", type=Path, default=None)
    refresh.add_argument("--json", action="store_true", help="Print cli_result.v1 JSON.")
    refresh.set_defaults(handler=commands.cmd_pins_refresh)


def _configure_boundary(parser: argparse.ArgumentParser) -> None:
    boundary_sub = parser.add_subparsers(dest="boundary_command", required=True)
    scan = boundary_sub.add_parser(
        "scan", help="Scan JSON/JSONL files for adjudication-vocabulary leaks."
    )
    scan.add_argument("paths", type=Path, nargs="+", metavar="PATH")
    scan.add_argument("--allowlist", type=Path, default=None, help="boundary_allowlist.v1 JSON.")
    scan.add_argument("--now", default=None, help="ISO8601 date vs. allowlist expiry.")
    scan.add_argument("--json", action="store_true", help="Print cli_result.v1 JSON.")
    scan.set_defaults(handler=boundary.cmd_boundary_scan)


COMMAND_DESCRIPTORS: tuple[CommandDescriptor, ...] = (
    CommandDescriptor(
        "ingest",
        "Project an artifact (project is an explicit alias).",
        instrument.configure,
        (
            profile(
                "registered-codecs",
                instrument.CAPABILITY_REQUIRED_INPUTS,
                (),
                ("observation.v1",),
            ),
        ),
        _instrument,
        ("project",),
    ),
    CommandDescriptor(
        "audit-authoring",
        "Check a public Goppi evalset authoring exchange with its offline verifier.",
        audit_authoring.configure,
        (
            profile(
                "goppi-evalset-authoring-exchange-v1",
                ("exchange",),
                (),
                (audit_authoring.RESULT_SCHEMA,),
            ),
        ),
        _standalone(audit_authoring.main),
    ),
    CommandDescriptor(
        "audit-baseline",
        "Audit exact goppi baseline exchange v2 as descriptive common evidence.",
        audit_baseline.configure,
        (
            profile(
                "goppi-baseline-exchange-v2",
                ("exchange",),
                (),
                (audit_baseline.RESULT_SCHEMA,),
            ),
            profile(
                "goppi-baseline-exchange-v2|usage",
                ("exchange", "view"),
                (),
                (audit_baseline.USAGE_SCHEMA,),
            ),
        ),
        _standalone(audit_baseline.main),
    ),
    CommandDescriptor(
        "audit-trajectory",
        "Compare a Goppi paired trajectory using its installed offline verifier.",
        audit_trajectory.configure,
        (
            profile(
                "goppi-paired-trajectory-v1",
                ("exchange",),
                (),
                (audit_trajectory.RESULT_SCHEMA,),
            ),
            profile(
                "goppi-paired-trajectory-v1|outcome-actions",
                ("exchange", "view"),
                (),
                (audit_trajectory.OUTCOME_ACTIONS_SCHEMA,),
            ),
            profile(
                "goppi-paired-trajectory-v2",
                ("exchange",),
                (),
                (audit_trajectory.RESULT_SCHEMA_V3,),
            ),
            profile(
                "goppi-paired-trajectory-v2|outcome-actions",
                ("exchange", "view"),
                (),
                (audit_trajectory.OUTCOME_ACTIONS_SCHEMA_V3,),
            ),
            profile(
                "goppi-paired-trajectory-execution-v2",
                ("exchange",),
                (),
                (audit_trajectory.RESULT_SCHEMA_V4,),
            ),
            profile(
                "goppi-paired-trajectory-execution-v2|outcome-actions",
                ("exchange", "view"),
                (),
                (audit_trajectory.OUTCOME_ACTIONS_SCHEMA_V4,),
            ),
        ),
        _standalone(audit_trajectory.main),
    ),
    CommandDescriptor(
        "inspect-result",
        "Screen one external common-result file with content-minimized output.",
        inspect_result.configure,
        tuple(
            profile(
                source if view == "summary" else f"{source}|{view}",
                ("file",) if view == "summary" else ("file", "view"),
                (source,),
                (output,),
            )
            for source in inspect_result.INPUT_SCHEMAS
            for view, output in inspect_result.OUTPUT_SCHEMAS.items()
        ),
        _standalone(inspect_result.main),
    ),
    CommandDescriptor(
        "compare-results",
        "Compare declared marginal counts from two common-result files without item linkage.",
        compare_results.configure,
        tuple(
            profile(
                f"{baseline}|{candidate}",
                ("baseline", "candidate"),
                tuple(dict.fromkeys((baseline, candidate))),
                (compare_results.RESULT_SCHEMA,),
            )
            for baseline in inspect_result.INPUT_SCHEMAS
            for candidate in inspect_result.INPUT_SCHEMAS
        ),
        _standalone(compare_results.main),
    ),
    CommandDescriptor(
        "review-artifacts",
        "Align Goppi exchange and Promptfoo source claims under an optional owner case map.",
        review_artifacts.configure,
        (
            profile(
                "goppi-operator-answer|promptfoo-summary-v3",
                ("goppi_assessment", "goppi_result", "promptfoo"),
                ("evidence_result.v1",),
                (review_artifacts.RESULT_SCHEMA,),
            ),
            profile(
                "goppi-operator-answer|promptfoo-summary-v3|readiness",
                ("goppi_assessment", "goppi_result", "promptfoo", "view"),
                ("evidence_result.v1",),
                (review_artifacts.READINESS_SCHEMA,),
            ),
            profile(
                "goppi-operator-answer|promptfoo-summary-v3|summary",
                ("goppi_assessment", "goppi_result", "promptfoo", "view"),
                ("evidence_result.v1",),
                (review_artifacts.SUMMARY_SCHEMA,),
            ),
            profile(
                "goppi-operator-answer|promptfoo-summary-v3|readiness-summary",
                ("goppi_assessment", "goppi_result", "promptfoo", "view"),
                ("evidence_result.v1",),
                (review_artifacts.READINESS_SUMMARY_SCHEMA,),
            ),
        ),
        _standalone(review_artifacts.main),
    ),
    CommandDescriptor(
        "project-baseline",
        "Project exact goppi baseline exchange v2 source claims.",
        project_baseline.configure,
        (
            profile(
                "goppi-baseline-exchange-v2",
                ("exchange", "direction"),
                (),
                ("observation.v1",),
            ),
        ),
        _standalone(project_baseline.main),
    ),
    CommandDescriptor(
        "prepare-event-policy",
        "Prepare a draft event policy with explicit choices and unknown assumptions.",
        prepare_event_policy.configure,
        (
            profile(
                "goppi-baseline-exchange-v2",
                ("observation", "subject_id", "p0", "ece_bins", "min_bin_n", "all_k"),
                ("observation.v1",),
                ("measurement_policy.v3",),
            ),
        ),
        _standalone(prepare_event_policy.main),
    ),
    CommandDescriptor(
        "records",
        "Store and verify private result bundles.",
        records.configure,
        (
            profile("save", ("root", "spec"), ("record_spec.v1",), ("record_view.v1",)),
            profile(
                "audit-promptfoo",
                ("file", "root", "id"),
                (),
                (record_promptfoo.AUTO_RECORD_SCHEMA,),
            ),
            profile(
                "audit-deepeval",
                ("file", "root", "id"),
                (),
                (record_deepeval.AUTO_RECORD_SCHEMA,),
            ),
            profile(
                "audit-deepeval|owner-asserted-metric-bindings",
                ("file", "bindings", "root", "id"),
                ("deepeval_metric_bindings.v2",),
                (record_deepeval_bound.AUTO_SCHEMA,),
            ),
            profile(
                "audit-deepeval|trace-index",
                ("file", "view", "root", "id"),
                (),
                (record_deepeval.AUTO_TRACE_RECORD_SCHEMA,),
            ),
            profile(
                "audit-langfuse",
                ("observations", "scores", "root", "id"),
                (),
                (record_langfuse.AUTO_RECORD_SCHEMA,),
            ),
            profile(
                "audit-langfuse|row-index",
                ("observations", "scores", "view", "root", "id"),
                (),
                (record_langfuse.ROW_RECORD_SCHEMA,),
            ),
            profile(
                "audit-langfuse|score-source",
                ("observations", "scores", "view", "root", "id"),
                (),
                (record_langfuse.SCORE_SOURCE_RECORD_SCHEMA,),
            ),
            profile(
                "measure",
                ("observation", "policy", "root", "id"),
                ("observation.v1", "measurement_policy.v3"),
                ("measurement_record.v1",),
            ),
            profile(
                "audit-baseline",
                ("exchange", "root", "id"),
                (),
                (record_baseline.SCHEMA,),
            ),
            profile("replay-measure", ("root", "id"), (), ("measurement_replay.v2",)),
            profile(
                "audit-trajectory",
                ("exchange", "root", "id"),
                (),
                (record_trajectory.SCHEMA_V3,),
            ),
            profile(
                "audit-trajectory|execution-v2",
                ("exchange", "root", "id"),
                (),
                (record_trajectory.SCHEMA_V4,),
            ),
            profile(
                "read-trajectory",
                ("root", "id"),
                (),
                (record_trajectory.READ_SCHEMA_V3, record_trajectory.READ_SCHEMA_V4),
            ),
            profile(
                "read-trajectory|summary",
                ("root", "id", "view"),
                (),
                (record_trajectory.SUMMARY_SCHEMA_V2,),
            ),
            profile(
                "review-artifacts",
                ("goppi_assessment", "goppi_result", "promptfoo", "correspondence", "root", "id"),
                ("cross_artifact_correspondence.v1",),
                (record_cross_artifact.SCHEMA,),
            ),
            profile("list", ("root",), (), ("record_catalog.v1",)),
            profile(
                "list|page",
                ("root", "view"),
                (),
                (records.CATALOG_PAGE_SCHEMA,),
            ),
            profile("show", ("root", "id"), (), ("record_view.v1",)),
            profile(
                "show|summary",
                ("root", "id", "view"),
                (),
                (records.RECORD_VIEW_SUMMARY_SCHEMA,),
            ),
            profile("read-json", ("root", "id", "name"), (), ("record_document.v1",)),
            profile(
                "read-json|bounded",
                ("root", "id", "name", "view"),
                (),
                ("record_document.v1",),
            ),
            profile("verify", ("root", "id"), (), ("record_verification.v1",)),
            profile(
                "verify|summary",
                ("root", "id", "view"),
                (),
                (records.RECORD_VERIFICATION_SUMMARY_SCHEMA,),
            ),
        ),
        _standalone(records.main),
    ),
    CommandDescriptor(
        "audit-run",
        "Audit producer execution units.",
        audit_run.configure,
        (
            profile(
                "neutral-inventory",
                ("input",),
                ("binary_run_inventory.v1",),
                ("binary_run_audit.v1",),
            ),
            profile(
                "goppi-grounded-pilot-exchange",
                ("goppi_grounded_pilot_exchange",),
                (),
                ("binary_run_audit.v1",),
            ),
        ),
        _standalone(audit_run.main),
    ),
    CommandDescriptor(
        "audit-langfuse",
        "Account for supplied Langfuse score kinds and associations.",
        audit_langfuse.configure,
        (
            profile(
                LANGFUSE_AUTO_PROFILE,
                ("observations", "scores"),
                (),
                (LANGFUSE_ACCOUNTING_SCHEMA,),
            ),
            profile(
                f"{LANGFUSE_AUTO_PROFILE}|row-index",
                ("observations", "scores", "view"),
                (),
                (LANGFUSE_ROW_SCHEMA,),
            ),
            profile(
                f"{LANGFUSE_AUTO_PROFILE}|score-source",
                ("observations", "scores", "view"),
                (),
                (LANGFUSE_SCORE_SOURCE_SCHEMA,),
            ),
            profile(
                f"{LANGFUSE_AUTO_PROFILE}|summary",
                ("observations", "scores", "view"),
                (),
                (audit_langfuse.SUMMARY_SCHEMA,),
            ),
        ),
        _standalone(audit_langfuse.main),
    ),
    CommandDescriptor(
        "audit-deepeval",
        "Distinguish scores, evaluator errors, and unscored DeepEval metrics.",
        audit_deepeval.configure,
        (
            profile(
                f"{DEEPEVAL_SOURCE_FORMAT}|auto",
                ("file",),
                (),
                (DEEPEVAL_AUTO_ACCOUNTING_SCHEMA,),
            ),
            profile(
                f"{DEEPEVAL_SOURCE_FORMAT}|auto|trace-index",
                ("file", "view"),
                (),
                (DEEPEVAL_AUTO_TRACE_SCHEMA,),
            ),
            profile(
                f"{DEEPEVAL_SOURCE_FORMAT}|auto|summary",
                ("file", "view"),
                (),
                (audit_deepeval.SUMMARY_SCHEMA,),
            ),
            profile(
                f"{DEEPEVAL_SOURCE_FORMAT}|auto|trace-summary",
                ("file", "view"),
                (),
                (audit_deepeval.TRACE_SUMMARY_SCHEMA,),
            ),
            profile(
                "deepeval.test-run|auto|owner-asserted-metric-bindings",
                ("file", "bindings"),
                ("deepeval_metric_bindings.v2",),
                ("evidence_result.v2",),
            ),
            profile(
                "deepeval.test-run|auto|owner-asserted-metric-bindings|summary",
                ("file", "bindings", "view"),
                ("deepeval_metric_bindings.v2",),
                (audit_deepeval.BOUND_SUMMARY_SCHEMA,),
            ),
        ),
        _standalone(audit_deepeval.main),
    ),
    CommandDescriptor(
        "audit-promptfoo",
        "Audit Promptfoo counts directly from a local export.",
        audit_promptfoo.configure,
        (
            profile(
                "promptfoo.eval-output|auto",
                ("file",),
                (),
                (PROMPTFOO_AUTO_ACCOUNTING_SCHEMA,),
            ),
            profile(
                "promptfoo.eval-output|auto|row-index",
                ("file", "view"),
                (),
                (PROMPTFOO_AUTO_ROW_INDEX_SCHEMA,),
            ),
            profile(
                "promptfoo.eval-output|auto|actions",
                ("file", "view"),
                (),
                (PROMPTFOO_AUTO_ACTIONS_SCHEMA,),
            ),
            profile(
                "promptfoo.eval-output|auto|summary",
                ("file", "view"),
                (),
                (audit_promptfoo.SUMMARY_SCHEMA,),
            ),
        ),
        _standalone(audit_promptfoo.main),
    ),
    CommandDescriptor(
        "audit-counts",
        "Audit declared counts in one supported artifact.",
        audit_counts.configure,
        tuple(
            profile(
                f"promptfoo-{version}",
                ("case",),
                ("artifact_case.v1",),
                (PROMPTFOO_AUTO_ACCOUNTING_SCHEMA,),
            )
            for version in PROMPTFOO_VERSIONS
        )
        + tuple(
            profile(
                f"promptfoo-{version}|summary",
                ("case", "view"),
                ("artifact_case.v1",),
                (audit_promptfoo.SUMMARY_SCHEMA,),
            )
            for version in PROMPTFOO_VERSIONS
        ),
        _standalone(audit_counts.main),
    ),
    CommandDescriptor(
        "compare-declarations",
        "Compare supplied condition and metric declarations.",
        compare_declarations.configure,
        (
            profile(
                "promptfoo-accounting",
                ("baseline", "candidate", "manifest"),
                (PROMPTFOO_AUTO_ACCOUNTING_SCHEMA, "declared_comparison_case.v1"),
                ("declared_comparison.v1",),
            ),
        ),
        _standalone(compare_declarations.main),
    ),
    CommandDescriptor(
        "pair-binary",
        "Compute bounded paired binary evidence.",
        pair_binary.configure,
        (
            profile(
                "binary",
                ("input", "policy"),
                ("paired_binary_input.v1", "paired_binary_policy.v1"),
                ("paired_binary_evidence.v1",),
            ),
        ),
        _standalone(pair_binary.main),
    ),
    CommandDescriptor(
        "statistics-paired",
        "Compute optional common paired statistics from explicit or verified Goppi input.",
        statistics_paired.configure,
        (
            profile(
                "common-input",
                ("input", "policy"),
                (
                    "goppi_eosa.paired_binary_common_input.v1",
                    "goppi_eosa.paired_binary_common_policy.v1",
                ),
                ("goppi_eosa.paired_binary_common_report.v1",),
            ),
            profile(
                "goppi-external-declared-paired-v1",
                ("external", "exchange", "stage", "split", "policy", "goppi_executable"),
                ("goppi_eosa.paired_binary_common_policy.v1",),
                (statistics_paired.EXTERNAL_REPORT_SCHEMA,),
                v2_only=True,
            ),
            profile(
                "goppi-paired-trajectory-execution-v2",
                ("exchange", "stage", "split", "policy", "goppi_executable"),
                ("goppi_eosa.paired_binary_common_policy.v1",),
                ("goppi_eosa.paired_binary_common_report.v1",),
            ),
            profile(
                "common-input-with-mc-resolution",
                ("input", "policy", "include_mc_resolution"),
                (
                    "goppi_eosa.paired_binary_common_input.v1",
                    "goppi_eosa.paired_binary_common_policy.v1",
                ),
                (statistics_paired.REPORT_SCHEMA, statistics_paired.MC_REPORT_SCHEMA),
            ),
            profile(
                "goppi-exchange-with-mc-resolution",
                (
                    "exchange", "stage", "split", "policy", "goppi_executable",
                    "include_mc_resolution",
                ),
                ("goppi_eosa.paired_binary_common_policy.v1",),
                (statistics_paired.REPORT_SCHEMA, statistics_paired.MC_REPORT_SCHEMA),
            ),
            profile(
                "policy-generate",
                ("make_policy", "input", "seed_hex"),
                ("goppi_eosa.paired_binary_common_input.v1",),
                ("goppi_eosa.paired_binary_common_policy.v1",),
            ),
            profile(
                "policy-generate-from-declaration",
                ("make_policy", "input", "seed_from_declaration"),
                ("goppi_eosa.paired_binary_common_input.v1", "statistics_selection_input.v1"),
                ("goppi_eosa.paired_binary_common_policy.v1",),
            ),
            profile(
                "common-paired-with-all-reasons",
                ("input|exchange", "policy"),
                (
                    "goppi_eosa.paired_binary_common_input.v1",
                    "goppi_eosa.paired_binary_common_policy.v1",
                ),
                (statistics_paired.REASONS_REPORT_SCHEMA,),
                v2_only=True,
            ),
            profile(
                "common-input-clustered",
                ("input", "groups", "policy"),
                (
                    "goppi_eosa.paired_binary_common_input.v1",
                    "statistics_case_groups.v1",
                    "paired_binary_cluster_policy.v1",
                ),
                ("paired_binary_cluster_report.v1",
                 statistics_paired.CLUSTER_REASONS_REPORT_SCHEMA),
                v2_only=True,
            ),
            profile(
                "exchange-clustered",
                ("exchange", "stage", "split", "groups", "policy"),
                ("statistics_case_groups.v1", "paired_binary_cluster_policy.v1"),
                ("paired_binary_cluster_report.v1",
                 statistics_paired.CLUSTER_REASONS_REPORT_SCHEMA),
                v2_only=True,
            ),
            profile(
                "policy-generate-clustered",
                ("make_policy", "input", "groups", "seed_hex|seed_from_declaration"),
                (
                    "goppi_eosa.paired_binary_common_input.v1",
                    "statistics_case_groups.v1",
                    "statistics_selection_input.v2",
                ),
                ("paired_binary_cluster_policy.v1",),
                v2_only=True,
            ),
            profile(
                "common-input-v2",
                ("input", "policy"),
                (
                    PAIRED_INPUT_V2,
                    "goppi_eosa.paired_binary_common_policy.v1",
                ),
                (PAIRED_REPORT,),
                v2_only=True,
            ),
            profile(
                "common-input-v2-clustered",
                ("input", "groups", "policy"),
                (
                    PAIRED_INPUT_V2,
                    "statistics_case_groups.v1",
                    "paired_binary_cluster_policy.v1",
                ),
                (GROUPED_REPORT,),
                v2_only=True,
            ),
            profile(
                "policy-generate-for-input-v2",
                ("make_policy", "input", "seed_hex|seed_from_declaration"),
                (
                    PAIRED_INPUT_V2,
                    "statistics_case_groups.v1",
                    "statistics_selection_input.v1",
                    "statistics_selection_input.v2",
                ),
                (
                    "goppi_eosa.paired_binary_common_policy.v1",
                    "paired_binary_cluster_policy.v1",
                ),
                v2_only=True,
            ),
        ),
        _standalone(statistics_paired.main),
    ),
    CommandDescriptor(
        "statistics-bounds",
        "Bound missing planned paired outcomes while preserving observed values.",
        statistics_bounds.configure,
        (
            profile(
                "common-input",
                ("input",),
                ("goppi_eosa.paired_binary_common_input.v1",),
                ("paired_missingness_bounds.v1",),
            ),
            profile(
                "goppi-paired-trajectory-execution-v2",
                ("exchange", "stage", "split", "goppi_executable"),
                (),
                ("paired_missingness_bounds.v1",),
            ),
            profile(
                "common-input-v2",
                ("input",),
                (PAIRED_INPUT_V2,),
                (BOUNDS_RESULT,),
                v2_only=True,
            ),
        ),
        _standalone(statistics_bounds.main),
    ),
    CommandDescriptor(
        "statistics-rare",
        "Compute a declared rare-violation exact upper limit.",
        statistics_rare.configure,
        (
            profile(
                "common-input",
                ("input", "policy"),
                ("goppi_eosa.paired_binary_common_input.v1", "rare_violation_policy.v1"),
                ("rare_violation_upper.v1",),
            ),
            profile(
                "goppi-paired-trajectory-execution-v2",
                ("exchange", "stage", "split", "policy", "goppi_executable"),
                ("rare_violation_policy.v1",),
                ("rare_violation_upper.v1",),
            ),
            profile(
                "stratum-v2",
                ("input", "groups", "policy"),
                (
                    "goppi_eosa.paired_binary_common_input.v1",
                    "statistics_case_groups.v1",
                    "rare_violation_policy.v2",
                ),
                ("rare_violation_upper.v2",),
                v2_only=True,
            ),
            profile(
                "exchange-stratum-v2",
                ("exchange", "stage", "split", "groups", "policy"),
                ("statistics_case_groups.v1", "rare_violation_policy.v2"),
                ("rare_violation_upper.v2",),
                v2_only=True,
            ),
            profile(
                "split-blanks",
                ("input|exchange", "policy", "split_blanks"),
                (
                    "goppi_eosa.paired_binary_common_input.v1",
                    "statistics_case_groups.v1",
                    "rare_violation_policy.v1",
                    "rare_violation_policy.v2",
                ),
                (statistics_rare.SPLIT_RESULT_SCHEMA, statistics_rare.SPLIT_GROUPED_RESULT_SCHEMA),
                v2_only=True,
            ),
            profile(
                "common-input-v2",
                ("input", "policy"),
                (
                    PAIRED_INPUT_V2,
                    "statistics_case_groups.v1",
                    "rare_violation_policy.v1",
                    "rare_violation_policy.v2",
                ),
                RARE_RESULTS,
                v2_only=True,
            ),
        ),
        _standalone(statistics_rare.main),
    ),
    CommandDescriptor(
        "statistics-judge",
        "Measure decisions against declared known-label strata.",
        statistics_judge.configure,
        (
            profile(
                "known-label-confusion",
                ("input", "groups", "policy"),
                (
                    "goppi_eosa.paired_binary_common_input.v1",
                    "statistics_case_groups.v1",
                    "judge_validity_policy.v1",
                ),
                ("judge_validity_known_label.v1",),
            ),
            profile(
                "exchange-known-label-confusion",
                ("exchange", "stage", "split", "groups", "policy"),
                ("statistics_case_groups.v1", "judge_validity_policy.v1"),
                ("judge_validity_known_label.v1",),
                v2_only=True,
            ),
            profile(
                "common-input-v2",
                ("input", "groups", "policy"),
                (
                    PAIRED_INPUT_V2,
                    "statistics_case_groups.v1",
                    "judge_validity_policy.v1",
                ),
                (JUDGE_RESULT,),
                v2_only=True,
            ),
        ),
        _standalone(statistics_judge.main),
        v2_only=True,
    ),
    CommandDescriptor(
        "project-checklist",
        "Project a declared run-by-item checklist table.",
        project_checklist.configure,
        (
            profile(
                "projection", ("input",), ("checklist_table.v1",), ("checklist_projection.v1",)
            ),
            profile("paired", ("input", "view"), ("checklist_table.v1",),
                    ("goppi_eosa.paired_binary_common_input.v1",)),
            profile("groups", ("input", "view"), ("checklist_table.v1",),
                    ("statistics_case_groups.v1",)),
            profile("inventory", ("input", "view"), ("checklist_table.v1",),
                    ("binary_run_inventory.v1",)),
            profile("evidence", ("input", "view", "unit_id"), ("checklist_table.v1",),
                    ("evidence_result.v1",)),
        ),
        _standalone(project_checklist.main),
        v2_only=True,
    ),
    CommandDescriptor(
        "statistics-cost",
        "Summarize run cost and completion and acceptance timing.",
        statistics_cost.configure,
        (
            profile(
                "cost-time-summary", ("input",),
                (statistics_cost.INPUT_SCHEMA,), (statistics_cost.RESULT_SCHEMA,),
            ),
        ),
        _standalone(statistics_cost.main),
        v2_only=True,
    ),
    CommandDescriptor(
        "statistics-select",
        "Select registered statistics methods from a shape-only declaration.",
        statistics_select.configure,
        (
            profile(
                "declaration",
                ("input",),
                ("statistics_selection_input.v1",),
                ("statistics_selection.v1",),
            ),
            profile(
                "declaration-v2",
                ("input",),
                ("statistics_selection_input.v2",),
                ("statistics_selection.v2",),
                v2_only=True,
            ),
            profile(
                "cost-time-declaration", ("input",), ("statistics_selection_input.v3",),
                ("statistics_selection.v3",), v2_only=True,
            ),
        ),
        _standalone(statistics_select.main),
    ),
    CommandDescriptor(
        "statistics-ledger",
        "Record statistics results, synthesize ledgers, or compute case-repeat reliability.",
        statistics_ledger.configure,
        (
            profile(
                "assemble",
                ("declaration", "result"),
                (
                    "statistics_selection_input.v1",
                    "goppi_eosa.paired_binary_common_report.v1",
                    statistics_paired.MC_REPORT_SCHEMA,
                    "paired_missingness_bounds.v1",
                    "rare_violation_upper.v1",
                    "statistics_case_repeat_reliability.v1",
                ),
                (statistics_ledger.LEDGER_SCHEMA, statistics_ledger.MC_LEDGER_SCHEMA),
            ),
            profile(
                "record-external-paired", ("external_report",),
                (statistics_ledger.EXTERNAL_REPORT_SCHEMA,),
                (statistics_ledger.EXTERNAL_LEDGER_SCHEMA,), v2_only=True,
            ),
            profile(
                "synthesis",
                ("ledger",),
                (statistics_ledger.LEDGER_SCHEMA, statistics_ledger.MC_LEDGER_SCHEMA,
                 "statistics_synthesis_policy.v1"),
                ("statistics_synthesis.v1",),
            ),
            profile(
                "multiverse-synthesis",
                ("ledger", "policy"),
                (statistics_ledger.LEDGER_SCHEMA, statistics_ledger.MC_LEDGER_SCHEMA,
                 "statistics_synthesis_policy.v1"),
                ("statistics_synthesis.v1",),
            ),
            profile(
                "case-repeat-reliability",
                ("case_repeat",),
                ("statistics_case_repeat_input.v1",),
                ("statistics_case_repeat_reliability.v1",),
            ),
            profile(
                "assemble-with-outcome-counts-or-all-reasons",
                ("declaration", "result|checklist"),
                (
                    "statistics_selection_input.v1", "statistics_selection_input.v2",
                    "statistics_selection_input.v3", statistics_paired.REASONS_REPORT_SCHEMA,
                    statistics_paired.CLUSTER_REASONS_REPORT_SCHEMA,
                ),
                OUTCOME_LEDGER_SCHEMAS,
                v2_only=True,
            ),
            profile(
                "synthesis-with-outcome-counts-or-all-reasons",
                ("ledger",),
                (*OUTCOME_LEDGER_SCHEMAS, "statistics_synthesis_policy.v1",
                 "statistics_synthesis_policy.v2"),
                (statistics_ledger.OUTCOME_SYNTHESIS_SCHEMA,
                 statistics_ledger.OUTCOME_COST_SYNTHESIS_SCHEMA),
                v2_only=True,
            ),
            profile(
                "assemble-with-split-blanks",
                ("declaration", "result"),
                (
                    "statistics_selection_input.v1", "statistics_selection_input.v2",
                    statistics_rare.SPLIT_RESULT_SCHEMA,
                    statistics_rare.SPLIT_GROUPED_RESULT_SCHEMA,
                ),
                (BLANKS_LEDGER_SCHEMA,),
                v2_only=True,
            ),
            profile(
                "synthesis-with-blanks-rule",
                ("ledger",),
                (
                    "statistics_ledger.v1", "statistics_ledger.v2", "statistics_ledger.v3",
                    "statistics_ledger.v5", "statistics_ledger.v6",
                    BLANKS_LEDGER_SCHEMA,
                    statistics_ledger.BLANKS_POLICY_SCHEMA, "statistics_synthesis_policy.v1",
                ),
                (statistics_ledger.BLANKS_SYNTHESIS_SCHEMA,),
                v2_only=True,
            ),
            profile(
                "assemble-v2",
                ("declaration",),
                (
                    "statistics_selection_input.v2",
                    "paired_binary_cluster_report.v1",
                    "paired_missingness_bounds.v1",
                    "rare_violation_upper.v2",
                    "judge_validity_known_label.v1",
                ),
                ("statistics_ledger.v3",),
                v2_only=True,
            ),
            profile(
                "synthesis-v2",
                ("ledger",),
                ("statistics_ledger.v3", "statistics_synthesis_policy.v1"),
                ("statistics_synthesis.v2",),
                v2_only=True,
            ),
            profile(
                "assemble-cost-time", ("declaration", "result"),
                ("statistics_selection_input.v3", statistics_cost.RESULT_SCHEMA),
                ("statistics_ledger.v4",), v2_only=True,
            ),
            profile(
                "assemble-checklist", ("declaration", "checklist"),
                ("statistics_selection_input.v2", "checklist_table.v1"),
                ("statistics_ledger.v5",), v2_only=True,
            ),
            profile(
                "assemble-with-run-statement", ("declaration", "run_statement"),
                ("statistics_selection_input.v1", "statistics_selection_input.v2",
                 "statistics_selection_input.v3", "statistics_run_statement.v1"),
                ("statistics_ledger.v1", "statistics_ledger.v2", "statistics_ledger.v3",
                 "statistics_ledger.v4", "statistics_ledger.v5",
                 *statistics_ledger.EXTENDED_LEDGER_SCHEMAS), v2_only=True,
            ),
            profile(
                "synthesize-checklist", ("ledger", "checklist"),
                ("statistics_ledger.v5", "checklist_table.v1", "statistics_synthesis_policy.v1"),
                ("statistics_synthesis.v2",), v2_only=True,
            ),
            profile(
                "synthesize-cost-time", ("ledger", "policy"),
                ("statistics_ledger.v4", "statistics_synthesis_policy.v2"),
                ("statistics_synthesis.v3",), v2_only=True,
            ),
            profile(
                "synthesis-with-refusal-details",
                ("ledger", "explain_refusals"),
                ("statistics_ledger.v1", "statistics_ledger.v2", "statistics_ledger.v3",
                 "statistics_ledger.v4", "statistics_ledger.v5",
                 *statistics_ledger.EXTENDED_LEDGER_SCHEMAS),
                statistics_report.SYNTHESIS_SCHEMAS,
                v2_only=True,
            ),
            profile(
                "report-ready-synthesis",
                ("ledger", "report_ready"),
                ("statistics_ledger.v1", "statistics_ledger.v2", "statistics_ledger.v3",
                 "statistics_ledger.v4", "statistics_ledger.v5",
                 *statistics_ledger.EXTENDED_LEDGER_SCHEMAS, "paired_binary_evidence.v1"),
                statistics_report.SYNTHESIS_SCHEMAS,
                v2_only=True,
            ),
            profile(
                "assemble-from-input-v2",
                ("declaration", "result"),
                (
                    "statistics_selection_input.v1",
                    "statistics_selection_input.v2",
                    *RULE_BY_STATED_SCHEMA,
                ),
                (STATED_LEDGER_SCHEMA,),
                v2_only=True,
            ),
            profile(
                "synthesis-of-the-comparison-question",
                ("ledger",),
                (
                    STATED_LEDGER_SCHEMA,
                    POLICY_SCHEMA_V4,
                ),
                (STATED_SYNTHESIS_SCHEMA,),
                v2_only=True,
            ),
        ),
        _standalone(statistics_ledger.main),
    ),
    CommandDescriptor(
        "render-report",
        "Render a verified statistics projection in Markdown or HTML.",
        statistics_report.configure,
        (
            profile(
                "statistics-report",
                ("selection", "synthesis", "ledger", "format"),
                (*statistics_report.SELECTION_SCHEMAS,
                 *(name for name in statistics_report.SYNTHESIS_SCHEMAS
                   if name != statistics_ledger.BLANKS_SYNTHESIS_SCHEMA),
                 "statistics_ledger.v1", "statistics_ledger.v2", "statistics_ledger.v3",
                 "statistics_ledger.v4", "statistics_ledger.v5",
                 *OUTCOME_LEDGER_SCHEMAS, "paired_binary_evidence.v1"),
                (),
            ),
            # The capability contract permits 16 schemas in one profile.
            profile(
                "statistics-report-with-blanks-rule",
                ("selection", "synthesis", "ledger", "format"),
                ("statistics_selection.v1", "statistics_selection.v2",
                 statistics_ledger.BLANKS_SYNTHESIS_SCHEMA,
                 "statistics_ledger.v1", "statistics_ledger.v2", "statistics_ledger.v3",
                 "statistics_ledger.v5", "statistics_ledger.v6", BLANKS_LEDGER_SCHEMA,
                 "paired_binary_evidence.v1"),
                (),
            ),
            profile(
                "statistics-report-of-the-comparison-question",
                ("selection", "synthesis", "ledger", "format"),
                (
                    "statistics_selection.v1",
                    "statistics_selection.v2",
                    STATED_SYNTHESIS_SCHEMA,
                    STATED_LEDGER_SCHEMA,
                    "paired_binary_evidence.v1",
                ),
                (),
                v2_only=True,
            ),
        ),
        _standalone(statistics_report.main),
        v2_only=True,
    ),
    CommandDescriptor(
        "review-pair",
        "Review declared paired comparison context.",
        review_pair.configure,
        (
            profile(
                "binary-review",
                ("input", "policy", "context"),
                (
                    "paired_binary_input.v1",
                    "paired_binary_policy.v1",
                    "paired_review_context.v1",
                ),
                ("paired_review.v1",),
            ),
            profile(
                "binary-review|summary",
                ("input", "policy", "context", "view"),
                (
                    "paired_binary_input.v1",
                    "paired_binary_policy.v1",
                    "paired_review_context.v1",
                ),
                ("paired_review_summary.v1",),
            ),
        ),
        _standalone(review_pair.main),
    ),
    CommandDescriptor(
        "review-claim",
        "Flag weak points in one declared claim that compares two agent settings.",
        review_claim.configure,
        (
            profile(
                "comparison-claim",
                ("input",),
                ("comparison_claim.v1",),
                ("comparison_claim_review.v1",),
            ),
        ),
        _standalone(review_claim.main),
        v2_only=True,
    ),
    CommandDescriptor(
        "inspect",
        "Inspect one local artifact case.",
        inspection.configure,
        (
            profile(
                "artifact-case",
                ("case",),
                ("artifact_case.v1",),
                ("artifact_inspection.v1",),
            ),
        ),
        _standalone(inspection.main),
    ),
    CommandDescriptor(
        "check",
        "Check declared release linkage.",
        release.configure,
        (
            profile(
                "release-case",
                ("release",),
                ("release_case.v1",),
                ("release_inspection.v1",),
            ),
        ),
        _standalone(release.main),
    ),
    CommandDescriptor(
        "measure",
        "Compute one local measurement read.",
        measure.configure,
        (
            profile(
                "binary-event-directional.v1",
                ("observation", "policy"),
                ("observation.v1", "measurement_policy.v3"),
                ("read.v2",),
            ),
        ),
        _standalone(measure.main),
    ),
    CommandDescriptor(
        "accept",
        "Classify one change candidate's declared evidence.",
        accept.configure,
        (
            profile(
                "declared-claims",
                ("candidate", "claims", "read"),
                (acceptance_decision.CANDIDATE_SCHEMA, acceptance_claims.SCHEMA, "read.v2"),
                (acceptance_decision.SCHEMA,),
            ),
        ),
        _standalone(accept.main),
    ),
    CommandDescriptor(
        "absence",
        "Population-absence gate.",
        _configure_absence,
        (
            profile(
                "population",
                ("root", "glob", "min"),
                ("exemptions.v1",),
                ("cli_result.v1",),
            ),
        ),
    ),
    CommandDescriptor(
        "drift",
        "Contract pin drift guard.",
        _configure_drift,
        (
            profile(
                "check",
                ("pins_root", "siblings_root"),
                ("exemptions.v1",),
                ("cli_result.v1",),
            ),
        ),
    ),
    CommandDescriptor(
        "pins",
        "Contract pin registry.",
        _configure_pins,
        (profile("refresh", ("repo", "pins_root", "siblings_root"), (), ("cli_result.v1",)),),
    ),
    CommandDescriptor(
        "boundary",
        "Vocabulary-boundary scanner.",
        _configure_boundary,
        (
            profile(
                "scan",
                ("paths",),
                ("boundary_allowlist.v1",),
                ("cli_result.v1",),
            ),
        ),
    ),
    CommandDescriptor(
        "capabilities",
        "List installed command and codec capabilities.",
        capabilities.configure,
        (
            profile("default", (), (), ("capabilities.v1",)),
            profile("v2", ("schema_version",), (), ("capabilities.v2",), v2_only=True),
        ),
        _standalone(capabilities.main),
    ),
)


def _dispatch() -> dict[str, CommandDescriptor]:
    result: dict[str, CommandDescriptor] = {}
    for descriptor in COMMAND_DESCRIPTORS:
        for name in (descriptor.command, *descriptor.aliases):
            if name in result:
                raise ValueError("DUPLICATE_COMMAND_REGISTRATION")
            result[name] = descriptor
    return result


COMMANDS = _dispatch()


class _VersionAction(argparse.Action):
    """Read the installation records only when the caller asks for the version."""

    def __call__(self, parser: argparse.ArgumentParser, *_: Any, **__: Any) -> None:
        line = installed_code.version_line()
        # Like the version action of argparse: a closed standard output is None, and an
        # output that nobody reads is not an error of this command.
        with contextlib.suppress(OSError):
            print(line, file=sys.stdout or sys.stderr)
        parser.exit()


def build_parser() -> argparse.ArgumentParser:
    parser = EvidenceArgumentParser(
        prog="eosa",
        description=(
            "Review supported local eval files: what they establish, what is missing, "
            "and what to check next."
        ),
    )
    parser.add_argument(
        "--version",
        action=_VersionAction,
        nargs=0,
        dest=argparse.SUPPRESS,
        default=argparse.SUPPRESS,
        help="show the version and the number of the installed code, then exit",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    for descriptor in COMMAND_DESCRIPTORS:
        child = subparsers.add_parser(
            descriptor.command,
            aliases=list(descriptor.aliases),
            help=descriptor.help,
        )
        descriptor.configure(child)
    return parser


def main(argv: list[str] | None = None) -> int:
    args_list = sys.argv[1:] if argv is None else argv
    if args_list and (descriptor := COMMANDS.get(args_list[0])) is not None:
        if descriptor.handler is not None:
            return descriptor.handler(args_list[0], args_list[1:])
    try:
        args = build_parser().parse_args(args_list)
    except EvidenceError as exc:
        return emit_error(exc, as_json="--json" in args_list)
    exit_code, payload = args.handler(args)
    bounded = payload["command"] in {"boundary scan", "drift check"}
    rendered_exit = render.render(
        payload,
        as_json=bool(getattr(args, "json", False)),
        bounded=bounded,
    )
    return rendered_exit if bounded else exit_code


if __name__ == "__main__":
    raise SystemExit(main())
