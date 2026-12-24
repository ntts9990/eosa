"""Record selected statistics results in a ledger and synthesize one conclusion.

The ledger keeps one entry per selected method. Each entry holds the result that
the method's own command produced, with its input identity and method version.
The synthesis reads only the ledger. Its conclusion is `reject` or
`needs_human_review`; no rule in this module can approve a change.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Final, cast

from eosa_core.canonical import content_digest

from eosa.instrument.evidence.common_paired import (
    ASSUMPTIONS,
    MC_REPORT_SCHEMA,
    REASONS_REPORT_SCHEMA,
    monte_carlo_resolution,
)
from eosa.instrument.evidence.comparison_lock import refuse
from eosa.instrument.evidence.document_versions import (
    PAIRED_INPUT_V1,
    PAIRED_INPUT_V2,
    check_version,
)
from eosa.instrument.evidence.harm_margin import (
    POLICY_SCHEMA_V4,
    ComparisonRule,
    Evidence,
    compare,
    join_findings,
    parse_comparison,
)
from eosa.instrument.evidence.multiplicity import holm_adjust
from eosa.instrument.evidence.paired_decision import (
    DECISION_ERROR,
    DECISION_LEVEL,
    ExactUpper,
    PairedUnit,
    decide_paired_difference,
)
from eosa.instrument.evidence.paired_outcomes import (
    BOUNDS_RESULT,
    GROUPED_REPORT,
    JUDGE_RESULT,
    PAIRED_INPUT,
    PAIRED_REPORT,
    OutcomesError,
    known_result_facts,
    result_units,
)
from eosa.instrument.evidence.stated_results import (
    StatedResults,
    check_stated_results,
    shared_input,
)
from eosa.instrument.evidence.statistics_blanks import (
    BLANK_RULES,
    COUNT_AS_FAILURES,
    SPLIT_GROUPED_RESULT_SCHEMA,
    SPLIT_RESULT_SCHEMA,
    SPLIT_SCHEMAS,
    STATED_GROUPED_RESULT_SCHEMA,
    STATED_RESULT_SCHEMA,
    ArmSplit,
    is_split,
    read_split,
    reason_counts,
    result_reason_counts,
    split_arm,
    split_counts_hold,
    unavailable_count,
    value_counts,
)
from eosa.instrument.evidence.statistics_cluster_paired import (
    REASONS_REPORT_SCHEMA as CLUSTER_REASONS_REPORT_SCHEMA,
)
from eosa.instrument.evidence.statistics_cost import (
    ARMS,
    ENDPOINTS,
    LIMIT,
    descriptive_reasons,
    median_interval,
)
from eosa.instrument.evidence.statistics_cost import RULE as COST_RULE
from eosa.instrument.evidence.statistics_selection import (
    CLUSTER_RULE,
    COST_RULES,
    JUDGE_VALIDITY_RULE,
    RESULT_SCHEMA_V2,
    RULES_V2,
    STRATUM_RATE_RULE,
    Declaration,
    Rule,
    select_methods,
    table_identity,
)
from eosa.instrument.evidence.statistics_stratum import independence_asserted

LEDGER_SCHEMA: Final = "statistics_ledger.v1"
MC_LEDGER_SCHEMA: Final = "statistics_ledger.v2"
DESIGN_LEDGER_SCHEMA: Final = "statistics_ledger.v3"
COST_LEDGER_SCHEMA: Final = "statistics_ledger.v4"
CHECKLIST_LEDGER_SCHEMA: Final = "statistics_ledger.v5"
# Only a ledger with counted outcomes that the locked declaration does not have, or with a
# result that has two or more reasons, has one of these versions.
OUTCOME_LEDGER_SCHEMA: Final = "statistics_ledger.v6"
OUTCOME_COST_LEDGER_SCHEMA: Final = "statistics_ledger.v7"
OUTCOME_LEDGER_SCHEMAS: Final = (OUTCOME_LEDGER_SCHEMA, OUTCOME_COST_LEDGER_SCHEMA)
# Only a ledger with a violation result that counts failures and blanks separately has it.
BLANKS_LEDGER_SCHEMA: Final = "statistics_ledger.v8"
# Only a ledger from version 2 of the paired input has it.
STATED_LEDGER_SCHEMA: Final = "statistics_ledger.v9"
EXTENDED_LEDGER_SCHEMAS: Final = (*OUTCOME_LEDGER_SCHEMAS, BLANKS_LEDGER_SCHEMA)
SYNTHESIS_SCHEMA: Final = "statistics_synthesis.v1"
SYNTHESIS_SCHEMA_V2: Final = "statistics_synthesis.v2"
COST_SYNTHESIS_SCHEMA: Final = "statistics_synthesis.v3"
OUTCOME_SYNTHESIS_SCHEMA: Final = "statistics_synthesis.v4"
OUTCOME_COST_SYNTHESIS_SCHEMA: Final = "statistics_synthesis.v5"
BLANKS_SYNTHESIS_SCHEMA: Final = "statistics_synthesis.v6"
# Only a synthesis of a ledger of version 9 has it.
STATED_SYNTHESIS_SCHEMA: Final = "statistics_synthesis.v7"
OUTCOME_COUNTS: Final = "outcome_counts"
POLICY_SCHEMA: Final = "statistics_synthesis_policy.v1"
COST_POLICY_SCHEMA: Final = "statistics_synthesis_policy.v2"
BLANKS_POLICY_SCHEMA: Final = "statistics_synthesis_policy.v3"

PAIRED_RULE: Final = "compare_versions.paired_common.v1"
BOUNDS_RULE: Final = "compare_versions.missingness_bounds.v1"
RARE_RULE: Final = "violation_rate.rare_upper.v1"
RELIABILITY_RULE: Final = "judge_reliability.case_repeat_gtheory.v1"
# These rules read the same paired input file and must share its identity.
GROUP_BOUND_RULES: Final = frozenset({CLUSTER_RULE, STRATUM_RATE_RULE, JUDGE_VALIDITY_RULE})
PAIRED_INPUT_RULES: Final = GROUP_BOUND_RULES | {PAIRED_RULE, BOUNDS_RULE, RARE_RULE}
RULE_BY_ID: Final = {rule.rule: rule for rule in (*RULES_V2, *COST_RULES)}
RULE_BY_SCHEMA: Final = {rule.result_schema: rule for rule in RULE_BY_ID.values()} | {
    MC_REPORT_SCHEMA: RULE_BY_ID[PAIRED_RULE],
    REASONS_REPORT_SCHEMA: RULE_BY_ID[PAIRED_RULE],
    CLUSTER_REASONS_REPORT_SCHEMA: RULE_BY_ID[CLUSTER_RULE],
    SPLIT_RESULT_SCHEMA: RULE_BY_ID[RARE_RULE],
    SPLIT_GROUPED_RESULT_SCHEMA: RULE_BY_ID[STRATUM_RATE_RULE],
}
# The results of version 2 of the paired input. The decision table names the first version of a
# result, and its digest binds the present ledgers, so it does not have these names.
RULE_BY_STATED_SCHEMA: Final = {
    PAIRED_REPORT: RULE_BY_ID[PAIRED_RULE],
    GROUPED_REPORT: RULE_BY_ID[CLUSTER_RULE],
    BOUNDS_RESULT: RULE_BY_ID[BOUNDS_RULE],
    STATED_RESULT_SCHEMA: RULE_BY_ID[RARE_RULE],
    STATED_GROUPED_RESULT_SCHEMA: RULE_BY_ID[STRATUM_RATE_RULE],
    JUDGE_RESULT: RULE_BY_ID[JUDGE_VALIDITY_RULE],
}
STATED_COMPARISONS: Final = frozenset({PAIRED_REPORT, GROUPED_REPORT})
REASONS_SCHEMAS: Final = frozenset({REASONS_REPORT_SCHEMA, CLUSTER_REASONS_REPORT_SCHEMA})
# The fixed order in which each paired method lists its reasons.
PAIRED_REASONS: Final = (
    "insufficient_cases", "primary_unavailable", *(f"{name}_unasserted" for name in ASSUMPTIONS),
)
CLUSTER_REASONS: Final = (
    "primary_unavailable", "no_between_cluster_resampling", "independent_clusters_unasserted",
    "fixed_sample_unasserted", "pre_outcome_uniform_sampling_unasserted",
    "cluster_sign_flip_invariance_unasserted",
)
RANDOMNESS: Final = {
    PAIRED_RULE: "caller_supplied_resampling_indices",
    CLUSTER_RULE: "caller_supplied_resampling_indices",
    BOUNDS_RULE: "none",
    RARE_RULE: "none",
    STRATUM_RATE_RULE: "none",
    JUDGE_VALIDITY_RULE: "none",
    RELIABILITY_RULE: "none",
    COST_RULE: "none",
}
ESTIMANDS: Final = {
    PAIRED_RULE: "paired_difference_complete_cases",
    CLUSTER_RULE: "paired_difference_grouped_cohort",
    BOUNDS_RULE: "paired_difference_planned_cohort_identification",
    RARE_RULE: "violation_rate_planned_opportunities",
    STRATUM_RATE_RULE: "case_violation_and_any_violation_cluster_prevalence",
    JUDGE_VALIDITY_RULE: "known_label_sensitivity_and_specificity",
    RELIABILITY_RULE: "case_repeat_variance_components",
    COST_RULE: "run_cost_and_endpoint_time",
}
# The case-by-repeat result lists each source once, in this order, for its design.
CASE_REPEAT_SOURCES: Final = {
    "case_x_repeat": ("case", "repeat", "residual"),
    "repeat_within_case": ("case", "residual"),
}
PRECONDITION_REASONS: Final = frozenset(
    {
        "independent_units_unasserted",
        "independent_clusters_unasserted",
        "independence_unasserted",
        "sign_flip_invariance_unasserted",
        "fixed_sample_unasserted",
        "pre_outcome_uniform_sampling_unasserted",
    }
)
# The one place that maps a goal finding to the conclusion `reject`: a finding on the failed
# side of a registered criterion, with the codes that state it. REJECTING_CODES are the codes that
# reject without such a finding. All other findings leave
# the decision to a person. "Harm" is the word for the comparison of the two versions only.
# A limit compares one count or interval with a number that was registered before the test.
FAILED_FINDINGS: Final = {
    "harm_established": ("HARM_PAIRED_DIFFERENCE_BELOW_MARGIN",),
    "harm_with_blanks": ("HARM_WITH_BLANKS_BELOW_MARGIN",),
    "limit_exceeded": (
        "VIOLATIONS_ABOVE_LIMIT", "VIOLATIONS_AND_BLANKS_ABOVE_LIMIT", "COST_TIME_ABOVE_LIMIT",
    ),
}
MET_FINDINGS: Final = frozenset({"no_harm_found", "limit_not_exceeded"})
# The policy refuses a missing outcome. Nobody knows if there is harm, and the change is refused.
REJECTING_CODES: Final = ("MISSING_OUTCOME_REFUSED",)
REJECT_REASONS: Final = (
    *(code for codes in FAILED_FINDINGS.values() for code in codes), *REJECTING_CODES,
)
REVIEW_REASONS: Final = (
    "NO_METHOD_SELECTED",
    "PRECONDITION_FAILED",
    "VIOLATION_ARM_NOT_CANDIDATE",
    "COST_ARM_NOT_CANDIDATE",
    "GROUP_OUTCOMES_NOT_RECORDED",
    "METHOD_NOT_MEASURED",
    "INSUFFICIENT_INDEPENDENT_UNITS",
    "INTERVAL_LEVEL_BELOW_DECISION_LEVEL",
    "INTERVAL_CROSSES_MARGIN",
    "INTERVAL_CROSSES_LIMIT",
    "STOPPED_BASELINE_CAN_HIDE_HARM",
    "MARGIN_NOT_MET",
    "LIMIT_CANNOT_BE_EXCEEDED",
    "MISSINGNESS_CAN_FLIP",
    "BLANKS_WOULD_EXCEED_LIMIT",
    "MULTIVERSE_UNSTABLE",
    "NO_CRITERION_REGISTERED",
    "CRITERION_WITHOUT_GOAL",
    "HUMAN_DECISION_REQUIRED",
)
# The criteria describe the candidate. Counts from another arm cannot meet or clear them.
DECISION_ARM: Final = "candidate"
# The percentile bootstrap interval describes the sample. No finding reads it.
BOOTSTRAP_COVERAGE: Final = "not_established_for_small_samples"
PRIMARY_CHOICE: Final = "primary"
HOLM_METHOD: Final = "holm_step_down"
LEDGER_LIMITATIONS: Final = (
    "results_are_source_claims",
    "independent_execution_not_verified",
    "ledger_not_authenticated",
    "no_approval_authority",
)
# For a test that ran outside goppi. The report of such a test describes the difference.
EXTERNAL_LIMITATION: Final = "external_test_not_a_comparison_result"
SYNTHESIS_LIMITATIONS: Final = (
    "deterministic_rules_only",
    "criteria_registration_time_not_verified",
    "ledger_not_authenticated",
    "no_approval_authority",
)


class StatisticsLedgerError(ValueError):
    """Results or a ledger do not bind to one declaration, selection, and input."""

    def __init__(self, code: str, *, binding: bool = False) -> None:
        super().__init__(code)
        self.code = code
        self.binding = binding


@dataclass(frozen=True, slots=True)
class SuppliedResult:
    schema: str
    document: Mapping[str, object]
    file_sha256: str


@dataclass(frozen=True, slots=True)
class CostCriterion:
    arm: str
    endpoint: str
    clock_scope: str
    max_median_elapsed_ms: int | None
    max_human_touches: int | None


@dataclass(frozen=True, slots=True)
class SynthesisPolicy:
    file_sha256: str
    harm_margin: float | None
    max_violations: int | None
    primary: str = PRIMARY_CHOICE
    choices: tuple[str, ...] = (PRIMARY_CHOICE,)
    multiverse_declared: bool = False
    test_family: tuple[tuple[str, str], ...] | None = None
    cost_time: CostCriterion | None = None
    # True for the policy version in which the user says how blanks count against the limit.
    states_blanks: bool = False
    # One of BLANK_RULES. None if the policy has no limit, or is of an earlier version.
    blanks: str | None = None
    schema: str = POLICY_SCHEMA
    # Only version 4 has it. It says what 1 means, also if the policy has no harm margin.
    comparison: ComparisonRule | None = None

    @property
    def registered_margin(self) -> object:
        """Return the harm margin: text in version 4, and a number in the versions before."""
        return self.harm_margin if self.comparison is None else self.comparison.harm_margin


def parse_policy(document: Mapping[str, object], file_sha256: str) -> SynthesisPolicy:
    """Read the schema-checked criteria; a null block registers no criterion."""
    if document.get("schema") == COST_POLICY_SCHEMA:
        return _parse_cost_policy(document, file_sha256)
    schema = cast(str, document.get("schema"))
    if schema not in (POLICY_SCHEMA, BLANKS_POLICY_SCHEMA, POLICY_SCHEMA_V4):
        raise StatisticsLedgerError("INVALID_SYNTHESIS_POLICY")
    states_blanks = schema != POLICY_SCHEMA
    # The comparison of version 4 is text, and `parse_comparison` reads it.
    criterion = None if schema == POLICY_SCHEMA_V4 else document.get("compare_versions")
    rate = document.get("violation_rate")
    margin = None if criterion is None else _number(_mapping(criterion)["harm_margin"])
    limit = None if rate is None else _int(_mapping(rate)["max_violations"])
    if (margin is not None and not 0 <= margin < 1) or (limit is not None and limit < 0):
        raise StatisticsLedgerError("INVALID_SYNTHESIS_POLICY")
    blanks = None
    if states_blanks and rate is not None:
        if blanks_choice_missing(document):
            raise StatisticsLedgerError("BLANKS_RULE_REQUIRED")
        blanks = cast(str, _mapping(rate)["blanks"])
    primary, choices = PRIMARY_CHOICE, (PRIMARY_CHOICE,)
    multiverse = document.get("multiverse")
    if multiverse is not None:
        block = _policy_mapping(multiverse)
        choices = tuple(_policy_text(item) for item in _policy_list(block.get("choices")))
        primary = _policy_text(block.get("primary"))
        if len(set(choices)) != len(choices) or primary not in choices:
            raise StatisticsLedgerError("INVALID_SYNTHESIS_POLICY")
    family = document.get("test_family")
    members: tuple[tuple[str, str], ...] | None = None
    if family is not None:
        members = tuple(
            (
                _policy_text(_policy_mapping(item).get("choice")),
                _policy_text(_policy_mapping(item).get("rule")),
            )
            for item in _policy_list(family)
        )
        if (
            not members
            or len(set(members)) != len(members)
            or any(choice not in choices or rule != PAIRED_RULE for choice, rule in members)
        ):
            raise StatisticsLedgerError("INVALID_SYNTHESIS_POLICY")
    return SynthesisPolicy(
        file_sha256, margin, limit, primary, choices, multiverse is not None, members,
        states_blanks=states_blanks, blanks=blanks, schema=schema,
    )


def parse_policy_v4(
    document: Mapping[str, object], file_sha256: str, exact_upper: ExactUpper
) -> SynthesisPolicy:
    """Read the comparison with its own refusals first, and then the other criteria."""
    comparison = parse_comparison(document, exact_upper)
    return replace(parse_policy(document, file_sha256), comparison=comparison)


def blanks_choice_missing(document: Mapping[str, object]) -> bool:
    """Tell if a policy has a limit, but does not say with a known value how blanks count."""
    rate = document.get("violation_rate")
    if document.get("schema") not in (BLANKS_POLICY_SCHEMA, POLICY_SCHEMA_V4) or not (
        isinstance(rate, dict)
    ):
        return False
    value = cast(Mapping[str, object], rate).get("blanks")
    return type(value) is not str or value not in BLANK_RULES


def _cost_limit(value: object) -> int | None:
    if value is not None and (type(value) is not int or not 0 <= value <= LIMIT):
        raise StatisticsLedgerError("INVALID_SYNTHESIS_POLICY")
    return value


def _parse_cost_policy(document: Mapping[str, object], file_sha256: str) -> SynthesisPolicy:
    if set(document) != {"schema", "cost_time"}:
        raise StatisticsLedgerError("INVALID_SYNTHESIS_POLICY")
    row = _policy_mapping(document["cost_time"])
    if set(row) != {
        "arm", "endpoint", "clock_scope", "max_median_elapsed_ms", "max_human_touches"
    }:
        raise StatisticsLedgerError("INVALID_SYNTHESIS_POLICY")
    arm, endpoint = _policy_text(row["arm"]), _policy_text(row["endpoint"])
    clock = _policy_text(row["clock_scope"])
    elapsed = _cost_limit(row["max_median_elapsed_ms"])
    touches = _cost_limit(row["max_human_touches"])
    if arm not in ARMS or endpoint not in ENDPOINTS or (elapsed is None and touches is None):
        raise StatisticsLedgerError("INVALID_SYNTHESIS_POLICY")
    cost = CostCriterion(arm, endpoint, clock, elapsed, touches)
    return SynthesisPolicy(file_sha256, None, None, cost_time=cost, schema=COST_POLICY_SCHEMA)


def _policy_mapping(value: object) -> Mapping[str, object]:
    if not isinstance(value, dict):
        raise StatisticsLedgerError("INVALID_SYNTHESIS_POLICY")
    return cast(Mapping[str, object], value)


def _policy_list(value: object) -> Sequence[object]:
    if not isinstance(value, list):
        raise StatisticsLedgerError("INVALID_SYNTHESIS_POLICY")
    return cast(Sequence[object], value)


def _policy_text(value: object) -> str:
    if type(value) is not str:
        raise StatisticsLedgerError("INVALID_SYNTHESIS_POLICY")
    return value


def _mapping(value: object) -> Mapping[str, object]:
    if not isinstance(value, dict):
        raise StatisticsLedgerError("INVALID_LEDGER")
    return cast(Mapping[str, object], value)


def _sequence(value: object) -> Sequence[object]:
    if not isinstance(value, list):
        raise StatisticsLedgerError("INVALID_LEDGER")
    return cast(Sequence[object], value)


def _int(value: object) -> int:
    if type(value) is not int:
        raise StatisticsLedgerError("INVALID_LEDGER")
    return value


def _number(value: object) -> float:
    if type(value) not in (int, float):
        raise StatisticsLedgerError("INVALID_LEDGER")
    return float(cast(float, value))


def _selected_rules(selection: Mapping[str, object]) -> list[Rule]:
    rules: list[Rule] = []
    for goal in _sequence(selection["goals"]):
        for method in _sequence(_mapping(goal)["selected"]):
            rules.append(RULE_BY_ID[cast(str, _mapping(method)["rule"])])
    return rules


def _result_binding(rule: Rule, document: Mapping[str, object]) -> tuple[str, object, object]:
    """Return the source identity, the stage and split selection, and the policy hash."""
    source = _mapping(document["source"])
    if rule.rule in (RELIABILITY_RULE, COST_RULE):
        return cast(str, source["identity"]), None, None
    policy = document.get("policy")
    policy_sha = None if policy is None else _mapping(policy)["file_sha256"]
    return cast(str, source["identity"]), document["selection"], policy_sha


def _declared_groups_hold(document: Mapping[str, object], declaration: Declaration) -> bool:
    actual = tuple(
        (row["stratum"], row["planned_cases"])
        for row in map(_mapping, _sequence(_mapping(document["case_groups"])["strata"]))
    )
    return bool(actual) == declaration.strata_declared and (
        not declaration.strata or declaration.strata == actual
    )


def _known_label_counts_hold(document: Mapping[str, object], declaration: Declaration) -> bool:
    """Bind both labelled strata; any other declared slot must fit in the remaining cases."""
    strata = [_mapping(row) for row in _sequence(document["strata"])]
    if any(
        dict(declaration.strata).get(cast(str, row["stratum"])) != row["planned_cases"]
        for row in strata
    ):
        return False
    unavailable = sum(
        _int(_mapping(_mapping(arm)["counts"])["unavailable"])
        for row in strata
        for arm in _mapping(row["arms"]).values()
    )
    outside = declaration.planned_cases - sum(_int(row["planned_cases"]) for row in strata)
    return 0 <= declaration.unavailable_slots - unavailable <= outside * declaration.arms


def _declared_stratum_counts_hold(
    rule_id: str, document: Mapping[str, object], declaration: Declaration
) -> bool:
    if _mapping(document["policy"])["dependence"] != declaration.dependence:
        return False
    if not _declared_groups_hold(document, declaration):
        return False
    if rule_id == JUDGE_VALIDITY_RULE:
        return _known_label_counts_hold(document, declaration)
    policy = _mapping(document["policy"])
    counts = _mapping(document["counts"])
    stratum = cast(str | None, policy["stratum"])
    expected = (
        declaration.planned_cases if stratum is None else dict(declaration.strata).get(stratum)
    )
    return (
        counts["planned_opportunities"] == expected
        and unavailable_count(document) <= declaration.unavailable_slots
        and (
            not _counts_cohort(document)
            or _cohort_outcomes(rule_id, document)
            == (declaration.complete_cases, declaration.unavailable_slots)
        )
    )


def _counts_cohort(document: Mapping[str, object]) -> bool:
    """Tell if a violation result counts the two arms of all planned cases."""
    return is_split(document) and _mapping(document["policy"]).get("stratum") is None


def _cohort_outcomes(rule_id: str, document: Mapping[str, object]) -> tuple[int, int] | None:
    """Return the complete cases and the unavailable slots of the planned cohort.

    A violation result without separate blanks counts one arm, a known-label result counts
    two strata, and a violation result can count one stratum. So they do not give these
    numbers.
    """
    if _counts_cohort(document):
        missing = sum(unavailable_count(document, other=other) for other in (False, True))
        return _int(_mapping(document["counts"])["complete_cases"]), missing
    if rule_id not in (PAIRED_RULE, CLUSTER_RULE, BOUNDS_RULE, COST_RULE):
        return None
    inner = document["result"] if rule_id in (PAIRED_RULE, CLUSTER_RULE) else document
    counts = _mapping(_mapping(inner)["counts"])
    if rule_id != PAIRED_RULE:
        return _int(counts["complete_cases"]), _int(counts["unavailable_slots"])
    observed = _int(counts["observed_zero_slots"]) + _int(counts["observed_one_slots"])
    return _int(counts["complete_cases"]), _int(counts["planned_slots"]) - observed


def _declared_counts_hold(
    rule: Rule, document: Mapping[str, object], declaration: Declaration
) -> bool:
    """Compare the shape declaration with the counts that the method observed."""
    outcomes = (declaration.complete_cases, declaration.unavailable_slots)
    if rule.rule == RELIABILITY_RULE:
        counts = _mapping(document["counts"])
        return (
            _int(counts["cases"]) == declaration.planned_cases
            and _int(counts["repeats"]) == declaration.runs
        )
    if rule.rule == CLUSTER_RULE:
        inner = _mapping(document["result"])
        counts = _mapping(inner["counts"])
        return (
            _int(counts["planned_cases"]) == declaration.planned_cases
            and _cohort_outcomes(rule.rule, document) == outcomes
            and counts["clusters"] == declaration.clusters
            and inner["cluster_unit"] == declaration.cluster_unit
            and _declared_groups_hold(document, declaration)
        )
    if rule.rule in (JUDGE_VALIDITY_RULE, STRATUM_RATE_RULE):
        return _declared_stratum_counts_hold(rule.rule, document, declaration)
    if rule.rule == PAIRED_RULE:
        counts = _mapping(_mapping(document["result"])["counts"])
        return (
            _int(counts["planned_cases"]) == declaration.planned_cases
            and _cohort_outcomes(rule.rule, document) == outcomes
        )
    counts = _mapping(document["counts"])
    if rule.rule == BOUNDS_RULE:
        return (
            _int(counts["planned_cases"]) == declaration.planned_cases
            and _cohort_outcomes(rule.rule, document) == outcomes
        )
    # Each arm has at most one slot per case, so each arm limits the incomplete cases.
    missing = unavailable_count(document)
    return (
        _int(counts["planned_opportunities"]) == declaration.planned_cases
        and _cohort_outcomes(rule.rule, document) in (None, outcomes)
        and max(missing, declaration.unavailable_slots - missing)
        <= declaration.planned_cases - declaration.complete_cases
    )


def _declared_cost_design_holds(document: Mapping[str, object], declaration: Declaration) -> bool:
    counts, design, arms = map(_mapping, (document["counts"], document["design"], document["arms"]))
    planned = declaration.planned_cases
    slots = planned * declaration.arms if declaration.pairing == "paired_by_case" else planned
    return (
        design["clock_scope"] == declaration.clock_scope
        and design["dependence"] == declaration.dependence
        and design["cluster_unit"] == declaration.cluster_unit
        and design["pairing"] == declaration.pairing
        and len(arms) == declaration.arms
        and counts["planned_cases"] == planned
        and counts["planned_runs"] == slots
        and counts["complete_cases"] == declaration.complete_cases
        and counts["unavailable_slots"] == declaration.unavailable_slots
        and counts["clusters"] == declaration.clusters
    )


def _case_repeat_sources_hold(document: Mapping[str, object]) -> bool:
    """Require one row per source, in design order, in the squares and the components."""
    design = document.get("design")
    expected = CASE_REPEAT_SOURCES.get(design) if isinstance(design, str) else None
    if expected is None:
        return False
    for field in ("mean_squares", "components"):
        rows = document.get(field)
        if not isinstance(rows, list | tuple):
            return False
        sources = tuple(
            cast(Mapping[str, object], row).get("source") if isinstance(row, Mapping) else None
            for row in cast(Sequence[object], rows)
        )
        if sources != expected:
            return False
    return True


def _reasons_hold(rule_id: str, result: Mapping[str, object]) -> bool:
    """Check the fixed order of the listed reasons and each reason that the counts show.

    The result does not record its policy assumptions, so the others stay unchecked.
    """
    counts, reasons = _mapping(result["counts"]), list(_sequence(result["reasons"]))
    listed, order = reasons, PAIRED_REASONS
    shown = {"primary_unavailable": counts["complete_cases"] != counts["planned_cases"]}
    if rule_id == CLUSTER_RULE:
        listed, order = list(_sequence(result["test_reasons"])), CLUSTER_REASONS
        shown["no_between_cluster_resampling"] = counts["clusters"] == 1
        # Each reason of the interval blocks the test too. Only the last one is for the test.
        if (
            result["test_reason"] != next(iter(listed), None)
            or reasons != [reason for reason in listed if reason != order[-1]]
        ):
            return False
    else:
        shown["insufficient_cases"] = counts["planned_cases"] == 1
    return (
        listed == [reason for reason in order if reason in listed]
        and result["reason"] == next(iter(reasons), None)
        and (result["state"] == "measured") == (not reasons)
        and all((reason in listed) == applies for reason, applies in shown.items())
    )


def _check_result_shape(rule: Rule, document: Mapping[str, object]) -> None:
    if rule.rule == CLUSTER_RULE:
        inner = _mapping(document["result"])
        if (
            _mapping(inner["source"])["identity"] != _mapping(document["source"])["identity"]
            or inner["selection"] != document["selection"]
        ):
            raise StatisticsLedgerError("RESULT_INPUT_IDENTITY_MISMATCH", binding=True)
    if rule.rule == RELIABILITY_RULE and not _case_repeat_sources_hold(document):
        raise StatisticsLedgerError("CASE_REPEAT_SOURCES_MISMATCH")
    if is_split(document) and not split_counts_hold(document):
        raise StatisticsLedgerError("RESULT_BLANKS_MISMATCH", binding=True)
    if document.get("schema") in REASONS_SCHEMAS | STATED_COMPARISONS:
        if not _reasons_hold(rule.rule, _mapping(document["result"])):
            raise StatisticsLedgerError("RESULT_REASONS_MISMATCH", binding=True)
    _check_resolution(document)


def _check_resolution(document: Mapping[str, object]) -> None:
    """Refuse a test that names another smallest p than its number of rows gives."""
    if document.get("schema") == PAIRED_REPORT:
        stated = _mapping(document["result"])["test"]
        if stated is not None and not _resolution_holds(_mapping(stated)):
            raise StatisticsLedgerError("MONTE_CARLO_RESOLUTION_MISMATCH")
    if document.get("schema") == MC_REPORT_SCHEMA:
        raw_test = _mapping(document["result"]).get("test")
        test: Mapping[str, object] = (
            cast(Mapping[str, object], raw_test) if isinstance(raw_test, Mapping) else {}
        )
        total = test.get("total")
        if (
            test.get("mode") != "supplied_monte_carlo"
            or type(total) is not int
            or total <= 0
            or test.get("smallest_reachable_p") != monte_carlo_resolution(total)
        ):
            raise StatisticsLedgerError("MONTE_CARLO_RESOLUTION_MISMATCH")


def _resolution_holds(test: Mapping[str, object]) -> bool:
    """Tell if the smallest reachable p follows from the number of the rows."""
    expected = None if test["mode"] == "exact" else monte_carlo_resolution(_int(test["total"]))
    return test["smallest_reachable_p"] == expected


def rule_of(schema: object) -> Rule | None:
    """Return the rule of a result version, or null if the ledger does not have the version."""
    if type(schema) is not str:
        return None
    return RULE_BY_SCHEMA.get(schema) or RULE_BY_STATED_SCHEMA.get(schema)


def _entry_rules(selection: Mapping[str, object], recorded: Sequence[object]) -> list[Rule]:
    """List the rules of the entries: each selected rule, and one rule that can also be there.

    A comparison counts a stopped candidate as a failure. So a test in which each candidate
    stopped has an answer, but the decision table refuses the method for its complete pairs. The
    ledger keeps such a result if version 2 of the input gave it.
    """
    rules = _selected_rules(selection)
    if PAIRED_REPORT in recorded and any(
        row == {"rule": PAIRED_RULE, "codes": ["INSUFFICIENT_PAIRS"]}
        for row in _refused_methods(selection)
    ):
        rules.append(RULE_BY_ID[PAIRED_RULE])
    return rules


def _stated_input(by_rule: Mapping[str, SuppliedResult]) -> Mapping[str, object] | None:
    """Return what version 2 of the input says, after a check of the results against it."""
    documents = {
        rule_id: supplied.document for rule_id, supplied in by_rule.items()
        if rule_id in PAIRED_INPUT_RULES
    }
    try:
        stated = shared_input(list(documents.values()))
        if stated is not None:
            check_stated_results(StatedResults(
                documents.get(PAIRED_RULE) or documents.get(CLUSTER_RULE),
                documents.get(BOUNDS_RULE),
                [documents[rule] for rule in (RARE_RULE, STRATUM_RATE_RULE) if rule in documents],
            ))
    except OutcomesError as exc:
        raise StatisticsLedgerError(str(exc), binding=True) from exc
    return stated


def _results_by_rule(
    selected: Sequence[Rule], results: Sequence[SuppliedResult]
) -> dict[str, SuppliedResult]:
    by_rule: dict[str, SuppliedResult] = {}
    for supplied in results:
        rule = rule_of(supplied.schema)
        if rule is None:
            raise StatisticsLedgerError("UNSUPPORTED_RESULT_SCHEMA")
        if supplied.schema != supplied.document.get("schema"):
            raise StatisticsLedgerError("RESULT_SCHEMA_MISMATCH", binding=True)
        if rule not in selected:
            raise StatisticsLedgerError("METHOD_NOT_SELECTED", binding=True)
        if rule.rule in by_rule:
            raise StatisticsLedgerError("DUPLICATE_METHOD_RESULT", binding=True)
        _check_result_shape(rule, supplied.document)
        by_rule[rule.rule] = supplied
    return by_rule


def _paired_counts_hold(paired: Mapping[str, object], bounds: Mapping[str, object]) -> bool:
    """Tell if the paired transitions, the missingness numerators, and their rates agree.

    A decision reads the transitions. Each unavailable slot moves one numerator by one case.
    """
    inner, limits = _mapping(paired["result"]), _mapping(bounds["bounds"])
    counts, transitions = _mapping(inner["counts"]), _mapping(inner["transitions"])
    planned, complete = _int(counts["planned_cases"]), _int(counts["complete_cases"])
    net = _int(transitions["fail_pass"]) - _int(transitions["pass_fail"])
    lower, upper = _int(limits["lower_numerator"]), _int(limits["upper_numerator"])
    direction = "positive" if net > 0 else "negative" if net < 0 else "zero"
    shown = (net / planned, direction) if inner["state"] == "measured" else (None, None)
    return not (
        sum(map(_int, transitions.values())) != complete
        or (inner["state"] == "measured" and complete != planned)
        or _int(limits["denominator"]) != planned
        or upper - lower != _int(_mapping(bounds["counts"])["unavailable_slots"])
        or not lower <= net <= upper
        or (limits["lower"], limits["upper"]) != (lower / planned, upper / planned)
        or (inner["effect"], inner["direction"]) != shown
    )


def _other_arm_counts(
    paired: Mapping[str, object], rate: Mapping[str, object]
) -> tuple[int, int]:
    """Count the violations and the unavailable outcomes of the arm that `rate` does not count.

    The paired result counts the observed slots of the two arms with each value. The
    violation result counts one arm of the same input with the same violation value.
    The difference is the other arm.
    """
    policy, (violations, unavailable) = _mapping(rate["policy"]), value_counts(rate)
    slots = _mapping(_mapping(paired["result"])["counts"])
    observed = [_int(slots[name]) for name in ("observed_zero_slots", "observed_one_slots")]
    return (
        observed[_int(policy["violation_value"])] - violations,
        _int(slots["planned_slots"]) - sum(observed) - unavailable,
    )


def _arm_counts_hold(
    paired: Mapping[str, object],
    rate: Mapping[str, object],
    bounds: Mapping[str, object] | None = None,
) -> bool:
    """Tell if the violation counts of each arm can occur with the paired transitions.

    The paired result alone gives a range for each arm, because it does not say which arm an
    incomplete case lacks. The missingness bounds leave one count for each number of gaps.
    """
    policy, inner = _mapping(rate["policy"]), _mapping(paired["result"])
    slots, cells = _mapping(inner["counts"]), _mapping(inner["transitions"])
    incomplete = _int(slots["planned_cases"]) - _int(slots["complete_cases"])
    counted = ARMS.index(cast(str, policy["arm"]))
    word = ("fail", "pass")[_int(policy["violation_value"])]
    arms = (
        (counted, *value_counts(rate)),
        (counted ^ 1, *_other_arm_counts(paired, rate)),
    )
    for arm, seen, missing in arms:
        complete = sum(_int(cells[name]) for name in cells if name.split("_")[arm] == word)
        # An arm adds violations only in an incomplete case in which it has an outcome.
        if not (0 <= missing <= incomplete and complete <= seen <= complete + incomplete - missing):
            return False
    if is_split(rate) and (
        value_counts(rate, other=True) != _other_arm_counts(paired, rate)
        or result_reason_counts(rate) != reason_counts(inner["unavailable_by_reason"])
    ):
        return False
    if bounds is None:
        return True
    # The lower numerator counts a gap as 0 for the candidate and as 1 for the baseline.
    planned, ones = _int(slots["planned_cases"]), word == "pass"
    baseline, candidate = sorted(arms)
    lowest = candidate[1] if ones else planned - candidate[2] - candidate[1]
    highest = baseline[1] + baseline[2] if ones else planned - baseline[1]
    return _int(_mapping(bounds["bounds"])["lower_numerator"]) == lowest - highest


def _whole_cohort_rates(by_rule: Mapping[str, SuppliedResult]) -> list[Mapping[str, object]]:
    """List the violation results that count the planned cohort, not one stratum."""
    return [
        by_rule[rule].document
        for rule in (STRATUM_RATE_RULE, RARE_RULE)
        if rule in by_rule and _mapping(by_rule[rule].document["policy"]).get("stratum") is None
    ]


def _check_cost_coverage(cost: Mapping[str, object]) -> None:
    """Recalculate each recorded coverage. The run count and the confidence set both ranks."""
    confidence = _number(_mapping(cost["design"])["confidence"])
    for arm in map(_mapping, _mapping(cost["arms"]).values()):
        intervals = [(arm["human_touches_median_interval"], arm["planned_runs"])]
        for endpoint in map(_mapping, _mapping(arm["endpoints"]).values()):
            reached = _mapping(endpoint["counts"])["reached"]
            intervals.append((endpoint["reached_median_interval_ms"], reached))
        for recorded, runs in intervals:
            if recorded is None:
                continue
            expected = median_interval(range(_int(runs)), confidence)
            if expected is None or _mapping(recorded)["coverage"] != expected["coverage"]:
                raise StatisticsLedgerError("COST_COVERAGE_MISMATCH", binding=True)


@dataclass(frozen=True, slots=True)
class _KnownMissing:
    """The missing outcomes that the judge and the rate results count together."""

    judged_cases: int
    # Limits of the incomplete cases, and the missing slots, in the judged strata.
    fewest: int
    most: int
    slots: int
    # Cases, and missing outcomes of one arm, that only the rate result counts.
    rate_cases: int
    rate_missing: int
    # The same for the other arm. It is 0 if the rate result does not count that arm.
    rate_other_missing: int


def _known_missing(by_rule: Mapping[str, SuppliedResult]) -> _KnownMissing:
    """Count the missing outcomes that the judge and rate results together show.

    The judge gives both arms per stratum and cluster. The rate gives one arm, so it adds
    only the cases that the judge did not measure. Overlap of two missing arms inside one
    cluster is unknown, so incomplete cases have a lower and an upper limit.
    """
    judge, rate = by_rule.get(JUDGE_VALIDITY_RULE), by_rule.get(STRATUM_RATE_RULE)
    judged = [] if judge is None else [_mapping(r) for r in _sequence(judge.document["strata"])]
    fewest = most = slots = 0
    for cluster in (_mapping(c) for row in judged for c in _sequence(row["cluster_counts"])):
        pair = [_int(cluster[f"{arm}_unavailable"]) for arm in ARMS]
        fewest += max(pair)
        most += min(sum(pair), _int(cluster["planned_cases"]))
        slots += sum(pair)
    cases = missing = other_missing = 0
    if rate is not None:
        policy, counts = _mapping(rate.document["policy"]), _mapping(rate.document["counts"])
        shared = [r for r in judged if policy["stratum"] in (None, r["stratum"])]
        cases = _int(counts["planned_opportunities"]) - sum(
            _int(r["planned_cases"]) for r in shared
        )

        def outside(arm: str, unavailable: int) -> int:
            return unavailable - sum(
                _int(cluster[f"{arm}_unavailable"])
                for cluster in (_mapping(c) for r in shared for c in _sequence(r["cluster_counts"]))
            )

        arm = cast(str, policy["arm"])
        missing = outside(arm, unavailable_count(rate.document))
        if is_split(rate.document):
            other = ARMS[ARMS.index(arm) ^ 1]
            other_missing = outside(other, unavailable_count(rate.document, other=True))
    judged_cases = sum(_int(row["planned_cases"]) for row in judged)
    return _KnownMissing(judged_cases, fewest, most, slots, cases, missing, other_missing)


def _missing_cases_hold(
    by_rule: Mapping[str, SuppliedResult], declaration: Declaration
) -> bool:
    """Refuse missing counts that the judge and rate results together rule out."""
    known = _known_missing(by_rule)
    outside = declaration.planned_cases - known.judged_cases
    other_slots = declaration.unavailable_slots - known.slots
    # The fewest incomplete cases outside the judged strata put both missing arms in one case.
    unmatched = other_slots - known.rate_missing
    paired = min(unmatched, known.rate_missing)
    paired += min((unmatched - paired) // 2, outside - known.rate_cases)
    incomplete = declaration.planned_cases - declaration.complete_cases
    return (
        0 <= known.rate_missing <= known.rate_cases
        and 0 <= known.rate_other_missing <= known.rate_cases
        and known.rate_other_missing <= unmatched <= 2 * outside - known.rate_cases
        and known.fewest + other_slots - paired
        <= incomplete
        <= known.most + min(outside, other_slots)
    )


@dataclass(frozen=True, slots=True)
class _Counted:
    """The declaration with the counted outcomes. All checks use it as the reference."""

    declaration: Declaration
    # False if no result counts both arms of all planned cases. The numbers are then the
    # smallest ones that the results permit, and no output shows them.
    known: bool


def _counted(
    by_rule: Mapping[str, SuppliedResult],
    declaration: Declaration,
    checklist: Mapping[str, object] | None,
) -> _Counted:
    """Put the counted outcomes into a declaration that states no unavailable outcome.

    eosa cannot know when a declaration was written. One without unavailable outcomes is
    treated as written before the run, when nobody knows which outcomes stay blank. One that
    states unavailable outcomes is treated as written after the run, so it must match exactly.
    """
    if declaration.unavailable_slots:
        return _Counted(declaration, known=True)
    cohorts = {
        outcomes for rule_id, supplied in by_rule.items()
        if (outcomes := _cohort_outcomes(rule_id, supplied.document)) is not None
    }
    if len(cohorts) > 1:
        raise StatisticsLedgerError("RESULT_COUNTS_MISMATCH", binding=True)
    if not cohorts and checklist is not None:
        counts = _mapping(checklist["counts"])
        cohorts = {(_int(counts["complete_cases"]), _int(counts["unavailable_slots"]))}
    known = bool(cohorts)
    if cohorts:
        (complete, unavailable), = cohorts
    elif RARE_RULE in by_rule:
        unavailable = unavailable_count(by_rule[RARE_RULE].document)
        complete = declaration.planned_cases - unavailable
    else:
        missing = _known_missing(by_rule)
        unavailable = missing.slots + missing.rate_missing + missing.rate_other_missing
        complete = declaration.planned_cases - missing.fewest - max(
            missing.rate_missing, missing.rate_other_missing
        )
    incomplete = declaration.planned_cases - complete
    if complete < 0 or not incomplete <= unavailable <= incomplete * declaration.arms:
        # No declaration can state these numbers, so the checks refuse the results.
        return _Counted(declaration, known)
    return _Counted(
        replace(declaration, complete_cases=complete, unavailable_slots=unavailable), known
    )


def _refused_methods(selection: Mapping[str, object]) -> list[dict[str, object]]:
    return [
        {"rule": _mapping(method)["rule"], "codes": _mapping(method)["codes"]}
        for goal in _sequence(selection["goals"])
        for method in _sequence(_mapping(goal)["refused"])
    ]


def _outcome_counts(
    declaration: Declaration, counted: _Counted, selection: Mapping[str, object]
) -> dict[str, object] | None:
    """Put the declared and the counted outcomes side by side if they are not the same.

    A locked declaration can select a method that the counted outcomes do not permit. The
    block names each of these methods, so that the synthesis gives no better answer.
    """
    if counted.declaration == declaration:
        return None
    identity = cast(str, _mapping(selection["input"])["identity"])
    before = {row["rule"] for row in _refused_methods(selection)}

    def numbers(source: Declaration) -> dict[str, object]:
        return {
            "complete_cases": source.complete_cases,
            "unavailable_slots": source.unavailable_slots,
        }

    return {
        "declared": numbers(declaration),
        "counted": numbers(counted.declaration) if counted.known else None,
        "refused_methods": [
            row for row in _refused_methods(select_methods(counted.declaration, identity))
            if row["rule"] not in before
        ],
    }


def _check_bindings(
    by_rule: Mapping[str, SuppliedResult],
    declared: Declaration,
    checklist: Mapping[str, object] | None = None,
) -> tuple[set[str], _Counted]:
    """Require one paired input identity, one stage and split, and the declared counts.

    The case-by-repeat rule reads its own score table, so only its counts bind.
    """
    bindings = [
        _result_binding(RULE_BY_ID[rule_id], supplied.document)
        for rule_id, supplied in by_rule.items()
        if rule_id in PAIRED_INPUT_RULES or rule_id == COST_RULE
    ]
    identities = {binding[0] for binding in bindings}
    if len(identities) > 1:
        raise StatisticsLedgerError("RESULT_INPUT_IDENTITY_MISMATCH", binding=True)
    if len({content_digest(binding[1]) for binding in bindings}) > 1:
        raise StatisticsLedgerError("RESULT_SELECTION_MISMATCH", binding=True)
    groups_digests = {
        _mapping(supplied.document["case_groups"])["file_sha256"]
        for rule_id, supplied in by_rule.items()
        if rule_id in GROUP_BOUND_RULES
    }
    if len(groups_digests) > 1:
        raise StatisticsLedgerError("RESULT_GROUPS_IDENTITY_MISMATCH", binding=True)
    counted = _counted(by_rule, declared, checklist)
    declaration = counted.declaration
    for rule_id, supplied in by_rule.items():
        counts_hold = (
            _declared_cost_design_holds(supplied.document, declaration) if rule_id == COST_RULE
            else _declared_counts_hold(RULE_BY_ID[rule_id], supplied.document, declaration)
        )
        if not counts_hold:
            raise StatisticsLedgerError("DECLARATION_COUNTS_MISMATCH", binding=True)
    if COST_RULE in by_rule:
        _check_cost_coverage(by_rule[COST_RULE].document)
    paired, bounds = by_rule.get(PAIRED_RULE), by_rule.get(BOUNDS_RULE)
    if paired is not None and not (
        (bounds is None or _paired_counts_hold(paired.document, bounds.document))
        and all(
            _arm_counts_hold(paired.document, rate, None if bounds is None else bounds.document)
            for rate in _whole_cohort_rates(by_rule)
        )
    ):
        raise StatisticsLedgerError("PAIRED_COUNTS_MISMATCH", binding=True)
    if by_rule.keys() & {JUDGE_VALIDITY_RULE, STRATUM_RATE_RULE} and not _missing_cases_hold(
        by_rule, declaration
    ):
        raise StatisticsLedgerError("DECLARATION_COUNTS_MISMATCH", binding=True)
    if checklist is not None:
        identities = {_check_checklist_binding(checklist, declaration, by_rule)}
    return identities, counted


def _check_checklist_binding(
    binding: Mapping[str, object],
    declaration: Declaration,
    supplied: Mapping[str, SuppliedResult],
) -> str:
    counts = _mapping(binding["counts"])
    strata = tuple(
        (row["stratum"], row["planned_cases"])
        for row in map(_mapping, _sequence(counts["strata"]))
    )
    if (
        declaration.measurement != "binary"
        or not declaration.planned_inventory
        or declaration.unit_of_analysis != "case"
        or declaration.dependence != "clustered"
        or declaration.pairing != "paired_by_case"
        or declaration.arms != 2  # noqa: PLR2004
        or declaration.cluster_unit != binding["cluster_unit"]
        or declaration.clusters != counts["clusters"]
        or declaration.planned_cases != counts["planned_cases"]
        or declaration.complete_cases != counts["complete_cases"]
        or declaration.unavailable_slots != counts["unavailable_slots"]
        or declaration.strata_declared != bool(strata)
        or (declaration.strata and declaration.strata != strata)
    ):
        raise StatisticsLedgerError("CHECKLIST_DECLARATION_MISMATCH", binding=True)
    identity = cast(str, binding["paired_input_identity"])
    for rule_id, result in supplied.items():
        if rule_id not in PAIRED_INPUT_RULES:
            raise StatisticsLedgerError("CHECKLIST_RESULT_SOURCE_MISMATCH", binding=True)
        document = result.document
        source = _mapping(document["source"])
        actual_identity, selection, _ = _result_binding(RULE_BY_ID[rule_id], document)
        if (
            source["identity_scope"] != "input_file_bytes"
            or actual_identity != identity
            or selection != binding["selection"]
        ):
            raise StatisticsLedgerError("CHECKLIST_RESULT_SOURCE_MISMATCH", binding=True)
        if rule_id in GROUP_BOUND_RULES and (
            _mapping(document["case_groups"])["file_sha256"] != binding["groups_file_sha256"]
        ):
            raise StatisticsLedgerError("CHECKLIST_GROUPS_IDENTITY_MISMATCH", binding=True)
    return identity


def _randomness(rule: Rule, document: Mapping[str, object] | None) -> dict[str, object]:
    kind = RANDOMNESS[rule.rule]
    if (
        document is not None
        and rule.rule in (STRATUM_RATE_RULE, JUDGE_VALIDITY_RULE)
        and _mapping(document["policy"])["resampling_file_sha256"] is not None
    ):
        kind = "caller_supplied_resampling_indices"
    return {"kind": kind, "seed": None}


def _entry(rule: Rule, supplied: SuppliedResult | None) -> dict[str, object]:
    entry: dict[str, object] = {
        "rule": rule.rule,
        "goal": rule.goal,
        "method": rule.method,
        "command": rule.command,
        "result_schema": rule.result_schema if supplied is None else supplied.schema,
        "randomness": _randomness(rule, None if supplied is None else supplied.document),
    }
    if supplied is None:
        return entry | {
            "state": "not_measured",
            "reason": "result_not_supplied",
            "input_identity": None,
            "policy_sha256": None,
            "result_file_sha256": None,
            "result_digest": None,
            "result": None,
        }
    identity, _, policy_sha = _result_binding(rule, supplied.document)
    return entry | {
        "state": "recorded",
        "reason": None,
        "input_identity": identity,
        "policy_sha256": policy_sha,
        "result_file_sha256": supplied.file_sha256,
        "result_digest": content_digest(dict(supplied.document)),
        "result": dict(supplied.document),
    }


def _ledger_schema(
    declaration: Declaration, by_rule: Mapping[str, SuppliedResult], *, checklist: bool,
    stated: bool, outcomes: Mapping[str, object] | None,
) -> str:
    """Name the ledger version that can have these results."""
    ledger_schema = LEDGER_SCHEMA
    if checklist:
        ledger_schema = CHECKLIST_LEDGER_SCHEMA
    elif declaration.clock_scope is not None:
        ledger_schema = COST_LEDGER_SCHEMA
    elif declaration.dependence is not None:
        ledger_schema = DESIGN_LEDGER_SCHEMA
    elif any(row.schema == MC_REPORT_SCHEMA for row in by_rule.values()):
        ledger_schema = MC_LEDGER_SCHEMA
    if stated:
        ledger_schema = STATED_LEDGER_SCHEMA
    elif _has_split_blanks(by_rule):
        ledger_schema = BLANKS_LEDGER_SCHEMA
    elif _has_outcome_content(outcomes, by_rule):
        ledger_schema = (
            OUTCOME_COST_LEDGER_SCHEMA if ledger_schema == COST_LEDGER_SCHEMA
            else OUTCOME_LEDGER_SCHEMA
        )
    return ledger_schema


def build_ledger(
    declaration_document: Mapping[str, object],
    declaration: Declaration,
    declaration_identity: str,
    results: Sequence[SuppliedResult],
    *,
    checklist: Mapping[str, object] | None = None,
) -> dict[str, object]:
    """Bind each supplied result to one selected rule and one shared input."""
    selection = select_methods(declaration, declaration_identity)
    selected = _entry_rules(selection, [supplied.schema for supplied in results])
    by_rule = _results_by_rule(selected, results)
    identities, counted = _check_bindings(by_rule, declaration, checklist)
    stated = _stated_input(by_rule)
    outcomes = _outcome_counts(declaration, counted, selection)
    entries = [_entry(rule, by_rule.get(rule.rule)) for rule in selected]
    ledger_schema = _ledger_schema(
        declaration, by_rule, checklist=checklist is not None, stated=stated is not None,
        outcomes=outcomes,
    )
    ledger: dict[str, object] = {
        "schema": ledger_schema,
        "declaration": {"identity": declaration_identity, "document": dict(declaration_document)},
        "selection": selection,
        "input_identity": next(iter(identities)) if identities else None,
        "entries": entries,
        "human_review": "required",
        "merge_authorized": False,
        "execution_authorized": False,
        "limitations": list(LEDGER_LIMITATIONS) if declaration.dependence is None
        else [*LEDGER_LIMITATIONS, "registration_time_not_verified"],
    }
    if checklist is not None:
        ledger["checklist_binding"] = dict(checklist)
    if outcomes is not None:
        ledger[OUTCOME_COUNTS] = outcomes
    if stated is not None:
        ledger[PAIRED_INPUT] = dict(stated)
    return ledger


def _has_outcome_content(
    outcomes: Mapping[str, object] | None, by_rule: Mapping[str, SuppliedResult]
) -> bool:
    return outcomes is not None or any(
        supplied.schema in REASONS_SCHEMAS for supplied in by_rule.values()
    )


def _has_split_blanks(by_rule: Mapping[str, SuppliedResult]) -> bool:
    return any(supplied.schema in SPLIT_SCHEMAS for supplied in by_rule.values())


def ledger_profile(ledger: Mapping[str, object]) -> str:
    """Name the ledger version that has the same declaration and selection contracts."""
    schema = cast(str, ledger["schema"])
    if schema == OUTCOME_COST_LEDGER_SCHEMA:
        return COST_LEDGER_SCHEMA
    if schema not in (OUTCOME_LEDGER_SCHEMA, BLANKS_LEDGER_SCHEMA, STATED_LEDGER_SCHEMA):
        return schema
    if "checklist_binding" in ledger:
        return CHECKLIST_LEDGER_SCHEMA
    grouped = _mapping(ledger["selection"])["schema"] == RESULT_SCHEMA_V2
    return DESIGN_LEDGER_SCHEMA if grouped else LEDGER_SCHEMA


def _checked_entry(
    entry: Mapping[str, object], rule: Rule
) -> SuppliedResult | None:
    """Check one entry against its rule and digest; return any supplied result."""
    result = _mapping(entry["result"]) if entry["state"] == "recorded" else None
    if (
        entry["method"] != rule.method
        or entry["command"] != rule.command
        or entry["goal"] != rule.goal
        or entry["randomness"] != _randomness(rule, result)
    ):
        raise StatisticsLedgerError("LEDGER_ENTRIES_MISMATCH", binding=True)
    if result is None:
        if entry["result_schema"] != rule.result_schema:
            raise StatisticsLedgerError("LEDGER_ENTRIES_MISMATCH", binding=True)
        return None
    schema = entry["result_schema"]
    if (
        type(schema) is not str
        or rule_of(schema) != rule
        or result.get("schema") != schema
    ):
        raise StatisticsLedgerError("LEDGER_ENTRIES_MISMATCH", binding=True)
    if content_digest(dict(result)) != entry["result_digest"]:
        raise StatisticsLedgerError("LEDGER_ENTRY_DIGEST_MISMATCH", binding=True)
    _check_result_shape(rule, result)
    identity, _, policy_sha = _result_binding(rule, result)
    if identity != entry["input_identity"] or policy_sha != entry["policy_sha256"]:
        raise StatisticsLedgerError("LEDGER_ENTRIES_MISMATCH", binding=True)
    return SuppliedResult(schema, result, cast(str, entry["result_file_sha256"]))


def check_ledger(ledger: Mapping[str, object], declaration: Declaration) -> None:
    """Recompute the selection and entry digests that the synthesis relies on."""
    declared = _mapping(ledger["declaration"])
    selection = _mapping(ledger["selection"])
    table = _mapping(selection["decision_table"])
    if table != table_identity(declaration):
        raise StatisticsLedgerError("DECISION_TABLE_MISMATCH", binding=True)
    if select_methods(declaration, cast(str, declared["identity"])) != selection:
        raise StatisticsLedgerError("LEDGER_SELECTION_MISMATCH", binding=True)
    entries = [_mapping(entry) for entry in _sequence(ledger["entries"])]
    selected = _entry_rules(selection, [
        entry["result_schema"] for entry in entries if entry["state"] == "recorded"
    ])
    if [entry["rule"] for entry in entries] != [rule.rule for rule in selected]:
        raise StatisticsLedgerError("LEDGER_ENTRIES_MISMATCH", binding=True)
    supplied = {
        rule.rule: result for entry, rule in zip(entries, selected, strict=True)
        if (result := _checked_entry(entry, rule)) is not None
    }
    checklist = (
        _mapping(ledger["checklist_binding"])
        if ledger_profile(ledger) == CHECKLIST_LEDGER_SCHEMA else None
    )
    identities, counted = _check_bindings(supplied, declaration, checklist)
    outcomes = _outcome_counts(declaration, counted, selection)
    stated, split = _stated_input(supplied), _has_split_blanks(supplied)
    if ledger.get(PAIRED_INPUT) != stated or (
        (ledger["schema"] == STATED_LEDGER_SCHEMA) != (stated is not None)
    ):
        raise StatisticsLedgerError("LEDGER_PAIRED_INPUT_MISMATCH", binding=True)
    if ledger.get(OUTCOME_COUNTS) != outcomes or (
        (ledger["schema"] == BLANKS_LEDGER_SCHEMA) != split
        or (ledger["schema"] in OUTCOME_LEDGER_SCHEMAS)
        != (stated is None and not split and _has_outcome_content(outcomes, supplied))
    ):
        raise StatisticsLedgerError("LEDGER_OUTCOME_COUNTS_MISMATCH", binding=True)
    expected_identity = next(iter(identities)) if len(identities) == 1 else None
    if len(identities) > 1 or ledger["input_identity"] != expected_identity:
        raise StatisticsLedgerError("RESULT_INPUT_IDENTITY_MISMATCH", binding=True)


def _stratum_summary(
    rule_id: str, result: Mapping[str, object]
) -> tuple[str, object, dict[str, object]]:
    if rule_id == JUDGE_VALIDITY_RULE:
        values: list[dict[str, object]] = []
        for row in map(_mapping, _sequence(result["strata"])):
            arms = _mapping(row["arms"])
            values.append({
                "stratum": row["stratum"],
                "estimand": row["estimand"],
                "planned_cases": row["planned_cases"],
                "both_wrong": row["both_wrong"],
                "baseline": _mapping(arms["baseline"])["estimate"],
                "candidate": _mapping(arms["candidate"])["estimate"],
            })
        return cast(str, result["state"]), result["reason"], {"strata": values}
    counts, policy = _mapping(result["counts"]), _mapping(result["policy"])
    # An earlier result can name a missing outcome in place of the unasserted assumption.
    asserted = independence_asserted(policy["dependence"], policy["independent_clusters"])
    return (
        cast(str, result["state"]),
        result["reason"] if asserted else "independence_unasserted",
        {
            **dict(counts),
            "arm": policy["arm"],
            "violation_value": policy["violation_value"],
            "stratum": policy["stratum"],
            "case_rate": result["case_rate"],
            "cluster_prevalence": result["cluster_prevalence"],
        },
    )


def _split_summary(result: Mapping[str, object]) -> tuple[str, object, dict[str, object]]:
    counts, policy = _mapping(result["counts"]), _mapping(result["policy"])
    names = ("upper_without_blanks", "upper_blanks_as_violations")
    return cast(str, result["state"]), result["reason"], {
        **dict(counts), "arm": policy["arm"], "violation_value": policy["violation_value"],
        **{name: result[name] for name in names},
    }


def _summary(rule_id: str, result: Mapping[str, object]) -> tuple[str, object, dict[str, object]]:
    """Return the inner state, the inner reason, and the fixed per-method values."""
    if rule_id in (JUDGE_VALIDITY_RULE, STRATUM_RATE_RULE):
        return _stratum_summary(rule_id, result)
    if rule_id == CLUSTER_RULE:
        inner = _mapping(result["result"])
        interval = inner["interval"]
        test = inner["test"]
        return (
            cast(str, inner["state"]),
            inner["reason"],
            {
                "effect": inner["effect"],
                "clusters": _mapping(inner["counts"])["clusters"],
                "interval_low": None if interval is None else _mapping(interval)["low"],
                "interval_high": None if interval is None else _mapping(interval)["high"],
                "interval_level": None if interval is None else _mapping(interval)["nominal_level"],
                "p_value": None if test is None else _mapping(test)["p_value"],
            },
        )
    if rule_id == PAIRED_RULE:
        inner = _mapping(result["result"])
        interval = inner["interval"]
        test = inner["test"]
        return (
            cast(str, inner["state"]),
            inner["reason"],
            {
                "effect": inner["effect"],
                "direction": inner["direction"],
                "planned_cases": _mapping(inner["counts"])["planned_cases"],
                "fail_pass_cases": _mapping(inner["transitions"])["fail_pass"],
                "pass_fail_cases": _mapping(inner["transitions"])["pass_fail"],
                "fail_fail_cases": _mapping(inner["transitions"])["fail_fail"],
                "pass_pass_cases": _mapping(inner["transitions"])["pass_pass"],
                "unavailable_by_reason": [
                    dict(_mapping(row)) for row in _sequence(inner["unavailable_by_reason"])
                ],
                "interval_low": None if interval is None else _mapping(interval)["low"],
                "interval_high": None if interval is None else _mapping(interval)["high"],
                "interval_level": None if interval is None else _mapping(interval)["level"],
                "interval_coverage": None if interval is None else BOOTSTRAP_COVERAGE,
                "p_value": None if test is None else _mapping(test)["p_value"],
            },
        )
    if rule_id == RELIABILITY_RULE:
        counts = _mapping(result["counts"])
        components = {
            cast(str, _mapping(item)["source"]): _mapping(item)["estimate"]
            for item in _sequence(result["components"])
        }
        coefficients = _mapping(result["reliability"])
        return (
            cast(str, result["state"]),
            None,
            {
                "design": result["design"],
                "cases": counts["cases"],
                "repeats": counts["repeats"],
                "case_variance": components["case"],
                "repeat_variance": components.get("repeat"),
                "residual_variance": components["residual"],
                "negative_components": list(_sequence(result["negative_components"])),
                "decision_repeats": coefficients["decision_repeats"],
                "relative": coefficients["relative"],
                "absolute": coefficients["absolute"],
            },
        )
    if rule_id == BOUNDS_RULE:
        bounds = _mapping(result["bounds"])
        return (
            cast(str, result["state"]),
            None,
            {"lower": bounds["lower"], "upper": bounds["upper"]},
        )
    return _split_summary(result) if is_split(result) else _rare_summary(result)


def _rare_summary(result: Mapping[str, object]) -> tuple[str, object, dict[str, object]]:
    counts, policy = _mapping(result["counts"]), _mapping(result["policy"])
    return (
        cast(str, result["state"]),
        result["reason"],
        {
            "arm": policy["arm"],
            "violation_value": policy["violation_value"],
            "observed_violations": counts["observed_violations"],
            "worst_case_violations": counts["worst_case_violations"],
            "planned_opportunities": counts["planned_opportunities"],
            "exact_upper_complete": result["exact_upper_complete"],
            "upper_missing_as_violation": result["upper_missing_as_violation"],
        },
    )


@dataclass(frozen=True, slots=True)
class MethodView:
    ledger_state: str
    result_state: str | None
    result_reason: object
    values: dict[str, object] | None
    # The recorded result, for counts that the fixed method values do not show.
    result: Mapping[str, object] | None = None
    # Every reason of the recorded result. `result_reason` is the first one.
    result_reasons: tuple[str, ...] = ()
    # The locked declaration selects this method, but the counted outcomes do not permit it.
    refused_by_counts: bool = False


def result_reasons(rule_id: str, result: Mapping[str, object]) -> tuple[str, ...]:
    """List every reason that a recorded result shows for a state that is not `measured`.

    A violation, known-label or cost result names one reason, but its policy or design and
    its counts show each one. A paired result that names one reason has only that one, or
    it was made before eosa recorded the others.
    """
    if rule_id in (PAIRED_RULE, CLUSTER_RULE):
        inner = _mapping(result["result"])
        named = inner.get("test_reasons", inner.get("reasons"))
        if named is None:
            named = [] if inner["reason"] is None else [inner["reason"]]
        return tuple(cast(list[str], named))
    if rule_id == COST_RULE:
        return tuple(descriptive_reasons(result))
    if rule_id == JUDGE_VALIDITY_RULE and result["state"] != "measured":
        policy = _mapping(result["policy"])
        asserted = independence_asserted(policy["dependence"], policy["independent_clusters"])
        return ("unavailable_opportunities", *(() if asserted else ("independence_unasserted",)))
    if rule_id not in (RARE_RULE, STRATUM_RATE_RULE) or result["state"] == "measured":
        return ()
    policy, reasons = _mapping(result["policy"]), list[str]()
    if rule_id == RARE_RULE and policy["independent_units"] is not True:
        reasons.append("independent_units_unasserted")
    if rule_id == STRATUM_RATE_RULE and not independence_asserted(
        policy["dependence"], policy["independent_clusters"]
    ):
        reasons.append("independence_unasserted")
    if is_split(result):
        blank = read_split(result, cast(str, policy["arm"])).blank_count
    else:
        blank = _int(_mapping(result["counts"])["unavailable_opportunities"])
    if blank:
        reasons.append("unavailable_opportunities")
    return tuple(reasons)


def _problems(method: MethodView | None, *, measured: bool = False) -> list[str]:
    """List why a method cannot support a conclusion. The list is empty when it can.

    `measured` asks for a measured result too. A broken rule is the whole problem of a
    complete cohort. With another reason, for example a blank, the list has both codes.
    """
    if method is None:
        return ["METHOD_NOT_MEASURED"]
    if method.ledger_state == "refused":
        return ["PRECONDITION_FAILED"]
    reasons = method.result_reasons or (method.result_reason,)
    failed = method.refused_by_counts or not PRECONDITION_REASONS.isdisjoint(reasons)
    other = any(reason is None or not str(reason).endswith("_unasserted") for reason in reasons)
    unmeasured = method.ledger_state != "recorded" or (
        measured and method.result_state != "measured" and other
    )
    return [
        *(["PRECONDITION_FAILED"] if failed else []),
        *(["METHOD_NOT_MEASURED"] if unmeasured else []),
    ]


def compare_versions_finding(
    margin: float | None,
    paired: MethodView | None,
    bounds: MethodView | None,
    exact_upper: ExactUpper,
) -> tuple[str, list[str], dict[str, object] | None]:
    """Decide the recorded paired counts against -margin at the fixed error rate.

    Both methods are needed. An incomplete cohort gives no finding: its paired result
    states the missing outcomes and each assumption that was left unasserted.
    """
    if margin is None:
        return "no_criterion", ["NO_CRITERION_REGISTERED"], None
    codes = list(dict.fromkeys([*_problems(paired, measured=True), *_problems(bounds)]))
    if (
        codes
        and bounds is not None
        and bounds.values is not None
        and _number(bounds.values["lower"]) < -margin <= _number(bounds.values["upper"])
    ):
        codes.append("MISSINGNESS_CAN_FLIP")
    if codes or paired is None or paired.values is None:
        return "undetermined", codes or ["METHOD_NOT_MEASURED"], None
    improved, regressed, planned = (
        _int(paired.values[name])
        for name in ("fail_pass_cases", "pass_fail_cases", "planned_cases")
    )
    # The rule for this method is selected only when the declaration states independent
    # cases, and a measured result has the assertion too. So each case is one unit.
    changes = [1] * improved + [-1] * regressed + [0] * (planned - improved - regressed)
    decision = decide_paired_difference(
        [PairedUnit(1, change, change) for change in changes],
        independence_declared=True,
        threshold=-margin,
        error_per_direction=DECISION_ERROR,
        exact_upper=exact_upper,
    )
    interval: dict[str, object] = {
        "method": decision.method,
        "level": DECISION_LEVEL,
        "low": decision.lower,
        "high": decision.upper,
        "independent_units": decision.independent_units,
        "minimum_units_no_harm": decision.minimum_units_at_or_above,
        "minimum_units_harm": decision.minimum_units_below,
        "minimum_units_no_harm_unchanged": decision.minimum_units_no_change,
    }
    if decision.state == "below":
        return "harm_established", ["HARM_PAIRED_DIFFERENCE_BELOW_MARGIN"], interval
    if decision.state == "at_or_above":
        return "no_harm_found", [], interval
    few = decision.reason == "too_few_independent_units"
    return (
        "undetermined",
        ["INSUFFICIENT_INDEPENDENT_UNITS" if few else "INTERVAL_CROSSES_MARGIN"],
        interval,
    )


_NOT_INDEPENDENT: Final = frozenset(
    {"independent_units_unasserted", "independent_clusters_unasserted"}
)


def _stated_comparison(
    policy: SynthesisPolicy | None, methods: Mapping[str, MethodView], exact_upper: ExactUpper
) -> tuple[str, list[str], dict[str, object] | None]:
    """Answer the harm margin of version 4 from the outcomes of the comparison result.

    The interval and the test of the result describe the difference. They decide nothing here,
    so their other assumptions do not matter.
    """
    rule = None if policy is None else policy.comparison
    if rule is None or rule.harm_margin is None:
        return "no_criterion", ["NO_CRITERION_REGISTERED"], None
    recorded = [
        view for name in (PAIRED_RULE, CLUSTER_RULE)
        if (view := methods.get(name)) is not None and view.result is not None
    ]
    if not recorded:
        refused = all(
            methods[name].ledger_state == "refused"
            for name in (PAIRED_RULE, CLUSTER_RULE) if name in methods
        )
        return "undetermined", ["PRECONDITION_FAILED" if refused else "METHOD_NOT_MEASURED"], None
    report = cast(Mapping[str, object], recorded[0].result)
    units = result_units(report)
    if units is None:
        raise StatisticsLedgerError("INVALID_LEDGER")
    result = _mapping(report["result"])
    evidence = Evidence(
        units,
        grouped=report["schema"] == GROUPED_REPORT,
        independent=_NOT_INDEPENDENT.isdisjoint(cast(list[str], result["reasons"])),
        facts=known_result_facts(report),
        other_repeats=_int(_mapping(result["counts"])["additional_repeat_slots_excluded"]),
    )
    finding, shown = compare(rule, evidence, exact_upper)
    return finding.finding, [] if finding.code is None else [finding.code], shown


def _limit_numbers(rate: MethodView) -> tuple[int, int]:
    """Count the observed failures of the counted arm, without and with its blanks."""
    values = cast(Mapping[str, object], rate.values)
    if "observed_violations" in values:
        return _int(values["observed_violations"]), _int(values["worst_case_violations"])
    arm = _mapping(values[cast(str, values["arm"])])
    observed = _int(arm["observed_failures"])
    return observed, observed + _int(arm["blanks"])


def violation_rate_finding(
    limit: int | None, rare: MethodView | None, blanks: str | None = None
) -> tuple[str, list[str]]:
    """Compare the candidate count with the limit. The finding makes no claim about the rate.

    Missing outcomes only add violations. So an observed count above the limit stays above
    it, and a count is within the limit only if the worst case is. If no count of the planned
    cases can be above the limit, the criterion tests nothing, so it is not met.

    `blanks` is the rule of the policy. If blanks count as failures, the worst case is the
    count. In each other case a person decides between the two.
    """
    if limit is None:
        return "no_criterion", ["NO_CRITERION_REGISTERED"]
    codes = _problems(rare)
    if rare is None or rare.values is None:
        return "undetermined", codes or ["METHOD_NOT_MEASURED"]
    candidate = rare.values["arm"] == DECISION_ARM
    if not candidate:
        codes.insert(0, "VIOLATION_ARM_NOT_CANDIDATE")
    observed, with_blanks = _limit_numbers(rare)
    if not codes and observed > limit:
        return "limit_exceeded", ["VIOLATIONS_ABOVE_LIMIT"]
    if not codes and blanks == COUNT_AS_FAILURES and with_blanks > limit:
        return "limit_exceeded", ["VIOLATIONS_AND_BLANKS_ABOVE_LIMIT"]
    if limit >= _int(rare.values["planned_opportunities"]):
        codes.append("LIMIT_CANNOT_BE_EXCEEDED")
    elif candidate and observed <= limit < with_blanks:
        if blanks != COUNT_AS_FAILURES:
            codes.append("MISSINGNESS_CAN_FLIP")
        if blanks is not None:
            codes.append("BLANKS_WOULD_EXCEED_LIMIT")
    return ("undetermined" if codes else "limit_not_exceeded"), codes


@dataclass(frozen=True, slots=True)
class ChoiceView:
    goals: list[dict[str, object]]
    methods: list[dict[str, object]]
    refused: list[dict[str, object]]


def _rate_finding(
    limit: int | None, blanks: str | None, methods: Mapping[str, MethodView]
) -> tuple[str, list[str], dict[str, object] | None]:
    grouped = methods.get(STRATUM_RATE_RULE)
    if grouped is None or grouped.ledger_state == "refused":
        rare = methods.get(RARE_RULE)
        return (
            *violation_rate_finding(limit, rare, blanks),
            _limit_counts(limit, blanks, rare, methods),
        )
    finding, codes = violation_rate_finding(limit, grouped, blanks)
    if limit is not None and grouped.values is not None and grouped.values["stratum"] is not None:
        # One stratum cannot answer for the planned cohort, whichever arm it counts.
        other_arm = [code for code in codes if code == "VIOLATION_ARM_NOT_CANDIDATE"]
        return "undetermined", ["PRECONDITION_FAILED", *other_arm], None
    return finding, codes, _limit_counts(limit, blanks, grouped, methods)


def _limit_counts(
    limit: int | None, blanks: str | None, rate: MethodView | None,
    methods: Mapping[str, MethodView],
) -> dict[str, object] | None:
    """Put the recorded count of each arm next to the registered limit.

    The candidate count comes only from a violation result that counts the candidate, as
    the finding does. The baseline count is context: eosa does not test the difference.
    """
    if limit is None or rate is None or rate.result is None:
        return None
    if blanks is not None:
        return _blank_limit_counts(limit, blanks, rate.result, methods.get(PAIRED_RULE))
    policy, counts = _mapping(rate.result["policy"]), _mapping(rate.result["counts"])
    own: dict[str, object] = {
        name: counts[name] for name in ("observed_violations", "unavailable_opportunities")
    }
    paired = methods.get(PAIRED_RULE)
    if policy["arm"] != DECISION_ARM:
        candidate, baseline, source = None, own, "violation_result"
    elif paired is None or paired.result is None:
        candidate, baseline, source = own, None, None
    else:
        other = _other_arm_counts(paired.result, rate.result)
        candidate, baseline, source = own, dict(zip(own, other, strict=True)), "paired_result"
    upper = (
        _mapping(rate.result["case_rate"])["exact_upper"] if "case_rate" in rate.result
        else rate.result["exact_upper_complete"]
    )
    return {
        "limit": limit,
        "violation_value": policy["violation_value"],
        "planned_opportunities": counts["planned_opportunities"],
        "candidate": candidate,
        "baseline": baseline,
        "baseline_source": source,
        "rate_upper_limit": upper if candidate is not None else None,
        "rate_confidence": policy["confidence"],
    }


def _recorded_arms(
    rate: Mapping[str, object], paired: MethodView | None
) -> tuple[dict[str, ArmSplit], str | None]:
    """Return the separate counts of each arm that the ledger has, and the baseline source.

    A result without the separate counts is only here if its own arm has every outcome. Then
    all unavailable outcomes of the paired result, with their reasons, are of the other arm.
    """
    if is_split(rate):
        return {arm: read_split(rate, arm) for arm in ARMS}, "violation_result"
    policy = _mapping(rate["policy"])
    value, own = _int(policy["violation_value"]), cast(str, policy["arm"])
    arms = {own: split_arm(value_counts(rate)[0], {}, value)}
    if paired is None or paired.result is None:
        return arms, "violation_result" if own != DECISION_ARM else None
    reasons = reason_counts(_mapping(paired.result["result"])["unavailable_by_reason"])
    other = ARMS[ARMS.index(own) ^ 1]
    arms[other] = split_arm(_other_arm_counts(paired.result, rate)[0], reasons, value)
    return arms, "paired_result" if own == DECISION_ARM else "violation_result"


def _blank_limit_counts(
    limit: int, blanks: str, rate: Mapping[str, object], paired: MethodView | None
) -> dict[str, object]:
    """Show the observed failures and the blanks of each arm, and what counts against the limit.

    The upper limit of the rate is for the same count as the finding. So it is null if a
    person decides about blanks and the candidate has some.
    """
    policy = _mapping(rate["policy"])
    arms, source = _recorded_arms(rate, paired)
    baseline = arms.get("baseline")
    candidate = arms[DECISION_ARM] if policy["arm"] == DECISION_ARM else None
    counted = exceeded = upper = None
    if candidate is not None:
        with_blanks = candidate.observed_failures + candidate.blank_count
        counted = with_blanks if blanks == COUNT_AS_FAILURES else candidate.observed_failures
        exceeded = with_blanks > limit
        rates = _mapping(rate["case_rate"]) if "case_rate" in rate else rate
        if is_split(rate):
            # Without a blank, the two limits are for the same count.
            upper = rates[
                "upper_blanks_as_violations" if blanks == COUNT_AS_FAILURES
                else "upper_without_blanks"
            ]
        else:
            upper = rates["exact_upper" if "case_rate" in rate else "exact_upper_complete"]
    return {
        "limit": limit,
        "violation_value": policy["violation_value"],
        "planned_opportunities": _mapping(rate["counts"])["planned_opportunities"],
        "blanks_rule": blanks,
        "candidate": None if candidate is None else candidate.report(),
        "baseline": None if baseline is None else baseline.report(),
        "baseline_source": source,
        "counted_against_limit": counted,
        "limit_exceeded_with_blanks": exceeded,
        "rate_upper_limit": upper,
        "rate_confidence": policy["confidence"],
    }


def _check_blank_reasons(
    ledger: Mapping[str, object], policy: SynthesisPolicy | None
) -> None:
    """Refuse a limit and a violation result that count endpoint failures in different ways."""
    if policy is None or policy.max_violations is None:
        return
    for entry in map(_mapping, _sequence(ledger["entries"])):
        if entry["rule"] not in (RARE_RULE, STRATUM_RATE_RULE) or entry["state"] != "recorded":
            continue
        result = _mapping(entry["result"])
        if policy.blanks is None and is_split(result):
            raise StatisticsLedgerError("SPLIT_BLANKS_NEED_SYNTHESIS_POLICY_V3", binding=True)
        if policy.blanks is not None and not is_split(result) and unavailable_count(result):
            raise StatisticsLedgerError(
                "VIOLATION_RESULT_MUST_BE_MADE_AGAIN_WITH_SPLIT_BLANKS", binding=True
            )


def _goal_finding(
    goal: Mapping[str, object],
    policy: SynthesisPolicy | None,
    methods: Mapping[str, MethodView],
    exact_upper: ExactUpper,
    *,
    stated: bool,
) -> dict[str, object]:
    """Return one goal row. A binary goal also gives the numbers that decided it.

    `stated` is true for a ledger from version 2 of the paired input.
    """
    name, state = cast(str, goal["goal"]), goal["state"]
    if COST_RULE in methods:
        cost = None if policy is None else policy.cost_time
        criterion, finding, codes = _cost_finding(state, methods[COST_RULE], cost)
        return {"goal": name, "criterion": criterion, "finding": finding, "codes": codes}
    margin = None if policy is None else policy.harm_margin
    registered = None if policy is None else policy.registered_margin
    limit = None if policy is None else policy.max_violations
    interval: dict[str, object] | None = None
    counts: dict[str, object] | None = None
    criterion = None
    if name == "compare_versions" and registered is not None:
        criterion = "harm_margin"
    elif name == "violation_rate" and limit is not None:
        criterion = "max_violations"
    grouped = methods.get(CLUSTER_RULE)
    if state == "no_method_selected":
        finding, codes = "no_method_selected", ["NO_METHOD_SELECTED"]
    elif name == "compare_versions" and stated:
        finding, codes, interval = _stated_comparison(policy, methods, exact_upper)
    elif name == "compare_versions":
        if margin is not None and grouped is not None and grouped.ledger_state != "refused":
            # A decision needs the net change of each group. The grouped result records only
            # their total, and its percentile interval has no established coverage.
            finding = "undetermined"
            codes = [*_problems(grouped, measured=True), "GROUP_OUTCOMES_NOT_RECORDED"]
        else:
            finding, codes, interval = compare_versions_finding(
                margin, methods.get(PAIRED_RULE), methods.get(BOUNDS_RULE), exact_upper
            )
    elif name == "violation_rate":
        blanks = None if policy is None else policy.blanks
        finding, codes, counts = _rate_finding(limit, blanks, methods)
    else:
        # A reliability result describes the measurement. No criterion exists for it.
        finding, codes = "no_criterion", ["NO_CRITERION_REGISTERED"]
    return {
        "goal": name, "criterion": criterion, "finding": finding, "codes": codes,
        "comparison" if stated else "decision_interval": interval, "limit_counts": counts,
    }


def _cost_finding(
    state: object, method: MethodView, criterion: CostCriterion | None,
) -> tuple[str | None, str, list[str]]:
    name = None if criterion is None else "cost_time"
    if state == "no_method_selected":
        return name, "no_method_selected", ["NO_METHOD_SELECTED"]
    if criterion is None:
        return name, "no_criterion", ["NO_CRITERION_REGISTERED"]
    codes = [] if criterion.arm == DECISION_ARM else ["COST_ARM_NOT_CANDIDATE"]
    # A not_measured result lacks endpoint outcomes only. Each cap checks its own interval below.
    if method.values is None or method.result_state == "descriptive_only":
        codes.append("METHOD_NOT_MEASURED")
    if method.values is None:
        return name, "undetermined", codes
    design, arms = map(_mapping, (method.values["design"], method.values["arms"]))
    if design["clock_scope"] != criterion.clock_scope or criterion.arm not in arms:
        codes.append("PRECONDITION_FAILED")
    if codes:
        return name, "undetermined", codes
    arm = _mapping(arms[criterion.arm])
    endpoint = _mapping(_mapping(arm["endpoints"])[criterion.endpoint])
    # The reached-only median cannot resolve a claim about the full run cohort.
    full_cohort = _mapping(endpoint["counts"])["reached"] == arm["planned_runs"]
    elapsed_interval = endpoint["reached_median_interval_ms"] if full_cohort else None
    limits = (
        (criterion.max_median_elapsed_ms, elapsed_interval),
        (criterion.max_human_touches, arm["human_touches_median_interval"]),
    )
    finding, reasons = _compare_cost_limits(limits)
    return name, finding, reasons


def _compare_cost_limits(limits: Sequence[tuple[int | None, object]]) -> tuple[str, list[str]]:
    # One interval above its cap exceeds the limit, so the registered caps share the error.
    caps = sum(limit is not None for limit, _ in limits)
    required = 1 - 2 * DECISION_ERROR / max(caps, 1)
    unresolved: list[str] = []
    for limit, interval in limits:
        if limit is None:
            continue
        if interval is None:
            unresolved.append("METHOD_NOT_MEASURED")
        elif _number(_mapping(interval)["coverage"]) < required:
            unresolved.append("INTERVAL_LEVEL_BELOW_DECISION_LEVEL")
        elif _number(_mapping(interval)["low"]) > limit:
            return "limit_exceeded", ["COST_TIME_ABOVE_LIMIT"]
        elif _number(_mapping(interval)["high"]) > limit:
            unresolved.append("INTERVAL_CROSSES_LIMIT")
    if unresolved:
        return "undetermined", list(dict.fromkeys(unresolved))
    return "limit_not_exceeded", []


def _cost_summary(result: Mapping[str, object]) -> tuple[str, object, dict[str, object]]:
    return cast(str, result["state"]), result["reason"], {
        key: result[key] for key in ("design", "counts", "arms", "paired", "next_actions")
    }


def _choice_view(
    ledger: Mapping[str, object], policy: SynthesisPolicy | None, exact_upper: ExactUpper
) -> ChoiceView:
    """Apply the fixed goal rules to one checked ledger."""
    selection = _mapping(ledger["selection"])
    methods: dict[str, MethodView] = {}
    outcomes = _mapping(ledger.get(OUTCOME_COUNTS, {"refused_methods": []}))
    not_permitted = {_mapping(row)["rule"] for row in _sequence(outcomes["refused_methods"])}
    method_reports: list[dict[str, object]] = []
    for raw in _sequence(ledger["entries"]):
        entry = _mapping(raw)
        rule_id = cast(str, entry["rule"])
        if entry["state"] == "recorded":
            result = _mapping(entry["result"])
            state, reason, values = _cost_summary(result) if rule_id == COST_RULE else (
                _summary(rule_id, result)
            )
            method = MethodView(
                "recorded", state, reason, values, result, result_reasons(rule_id, result),
                rule_id in not_permitted,
            )
        else:
            method = MethodView(
                cast(str, entry["state"]), None, entry["reason"], None,
                refused_by_counts=rule_id in not_permitted,
            )
        methods[rule_id] = method
        method_reports.append(
            {
                "rule": rule_id,
                "command": entry["command"],
                "estimand": ESTIMANDS[rule_id],
                "ledger_state": method.ledger_state,
                "result_state": method.result_state,
                "result_reason": method.result_reason
                if method.ledger_state == "recorded"
                else entry["reason"],
                "values": method.values,
            }
            | ({"result_reasons": list(method.result_reasons)}
               if len(method.result_reasons) > 1 else {})
        )
    refused = _refused_methods(selection)
    for item in refused:
        # A ledger can have the result of a method that the table refuses: see `_entry_rules`.
        methods.setdefault(cast(str, item["rule"]), MethodView("refused", None, None, None))
    stated = ledger["schema"] == STATED_LEDGER_SCHEMA
    goal_reports = [
        _goal_finding(_mapping(goal), policy, methods, exact_upper, stated=stated)
        for goal in _sequence(selection["goals"])
    ]
    return ChoiceView(goal_reports, method_reports, refused)


def _rejects(goal: Mapping[str, object]) -> bool:
    """Tell if one goal row gives the conclusion `reject`."""
    return goal["finding"] in FAILED_FINDINGS or not set(REJECTING_CODES).isdisjoint(
        cast(list[str], goal["codes"])
    )


def _combined_goals(
    views: Sequence[ChoiceView], primary: int, *, join_conclusions: bool = False
) -> list[dict[str, object]]:
    """Keep a goal finding only when every choice gives the same finding.

    Version 4 of the policy joins the conclusions of a comparison, and not the names of its
    findings. So a blank in one choice never removes a rejection that each choice gives.
    """
    combined: list[dict[str, object]] = []
    for index, goal in enumerate(views[primary].goals):
        per_choice = [view.goals[index] for view in views]
        codes: list[str] = []
        for item in per_choice:
            codes.extend(code for code in cast(list[str], item["codes"]) if code not in codes)
        finding = goal["finding"]
        rejected = {_rejects(item) for item in per_choice}
        joined = join_conclusions and goal["goal"] == "compare_versions"
        if joined and rejected == {True}:
            finding = join_findings([cast(str, item["finding"]) for item in per_choice])
        elif len({item["finding"] for item in per_choice}) > 1 or (joined and len(rejected) > 1):
            finding = "undetermined"
            codes = [code for code in codes if code not in REJECT_REASONS]
            codes.append("MULTIVERSE_UNSTABLE")
        combined.append({**goal, "finding": finding, "codes": codes})
    return combined


def _paired_p_value(view: ChoiceView) -> float | None:
    for method in view.methods:
        if (
            method["rule"] == PAIRED_RULE
            and method["ledger_state"] == "recorded"
            and method["result_state"] == "measured"
            and method["values"] is not None
        ):
            value = _mapping(method["values"])["p_value"]
            return None if value is None else _number(value)
    return None


def _multiplicity(
    policy: SynthesisPolicy | None, views: Mapping[str, ChoiceView]
) -> dict[str, object] | None:
    """Holm over the declared family. A test without a p-value counts as p = 1."""
    if policy is None or policy.test_family is None:
        return None
    raw = [_paired_p_value(views[choice]) for choice, _ in policy.test_family]
    counted = [1.0 if value is None else value for value in raw]
    adjusted = holm_adjust(counted)
    return {
        "method": HOLM_METHOD,
        "family_size": len(counted),
        "members": [
            {
                "choice": choice,
                "rule": rule,
                "p_value": value,
                "counted_p_value": used,
                "adjusted_p_value": result,
            }
            for (choice, rule), value, used, result in zip(
                policy.test_family, raw, counted, adjusted, strict=True
            )
        ],
    }


def _check_choices(ledgers: Sequence[tuple[Mapping[str, object], str]], choices: int) -> None:
    grouped = (DESIGN_LEDGER_SCHEMA, COST_LEDGER_SCHEMA, CHECKLIST_LEDGER_SCHEMA)
    profiles = [ledger_profile(item) for item, _ in ledgers]
    design_ledgers = {profile if profile in grouped else None for profile in profiles}
    if len(ledgers) != choices or len(design_ledgers) != 1:
        raise StatisticsLedgerError("MULTIVERSE_CHOICES_MISMATCH", binding=True)
    goals = {
        tuple(_mapping(goal)["goal"] for goal in _sequence(_mapping(ledger["selection"])["goals"]))
        for ledger, _ in ledgers
    }
    if len(goals) != 1:
        raise StatisticsLedgerError("MULTIVERSE_GOALS_MISMATCH", binding=True)


def has_criterion_without_goal(
    harm_margin: object, max_violations: object, goals: Sequence[Mapping[str, object]]
) -> bool:
    """Tell if a criterion is registered for a goal that the declaration does not have.

    A policy has a cost and time criterion only with a ledger that has its goal.
    """
    names = {goal["goal"] for goal in goals}
    return (harm_margin is not None and "compare_versions" not in names) or (
        max_violations is not None and "violation_rate" not in names
    )


def conclude(
    goals: Sequence[Mapping[str, object]], *, criterion_without_goal: bool = False
) -> tuple[str, list[str], str]:
    """Give the conclusion, its reasons, and the state of the evidence for the goal rows.

    A goal without a criterion decides nothing. So the state names only the goals that
    have one: a failed criterion first, then an open criterion, then all of them met.
    A criterion of the policy that applies to no goal is open: no evidence decides it.
    """
    def codes(rows: Sequence[Mapping[str, object]]) -> set[str]:
        return {code for row in rows for code in cast(list[str], row["codes"])}

    failed = codes([goal for goal in goals if _rejects(goal)])
    if failed:
        return "reject", [code for code in REJECT_REASONS if code in failed], "criteria_not_met"
    registered = [goal for goal in goals if goal["criterion"] is not None]
    found = codes(goals) | {"HUMAN_DECISION_REQUIRED"}
    if criterion_without_goal:
        state = "evidence_insufficient"
        found.add("CRITERION_WITHOUT_GOAL")
    elif not registered:
        state = "no_criterion_registered"
    elif all(goal["finding"] in MET_FINDINGS for goal in registered):
        state = "criteria_met"
    else:
        state = "evidence_insufficient"
    return "needs_human_review", [code for code in REVIEW_REASONS if code in found], state


def _policy_report(policy: SynthesisPolicy | None) -> dict[str, object] | None:
    if policy is None:
        return None
    if policy.cost_time is not None:
        cost = policy.cost_time
        return {"file_sha256": policy.file_sha256, "cost_time": {
            "arm": cost.arm, "endpoint": cost.endpoint, "clock_scope": cost.clock_scope,
            "max_median_elapsed_ms": cost.max_median_elapsed_ms,
            "max_human_touches": cost.max_human_touches,
        }}
    rule = policy.comparison
    return {
        "file_sha256": policy.file_sha256,
        **({} if rule is None else {
            "one_means": rule.one_means, "missing_outcomes": rule.missing_outcomes,
        }),
        "harm_margin": policy.registered_margin,
        "max_violations": policy.max_violations,
        **({"blanks": policy.blanks} if policy.states_blanks else {}),
        "multiverse": {"primary": policy.primary, "choices": list(policy.choices)}
        if policy.multiverse_declared
        else None,
        "test_family": None
        if policy.test_family is None
        else [{"choice": choice, "rule": rule} for choice, rule in policy.test_family],
    }


def outcomes_possible(
    ledger: Mapping[str, object], declaration: Declaration, complete: object, unavailable: object
) -> bool:
    """Tell if another count of the same cohort agrees with a checked ledger.

    With a locked declaration and no result that counts the cohort, the numbers only have
    to be possible for the recorded results. In each other case they must be the same.
    """
    supplied = {
        cast(str, entry["rule"]): SuppliedResult(
            cast(str, entry["result_schema"]), _mapping(entry["result"]),
            cast(str, entry["result_file_sha256"]),
        )
        for entry in map(_mapping, _sequence(ledger["entries"])) if entry["state"] == "recorded"
    }
    checklist = ledger.get("checklist_binding")
    counted = _counted(supplied, declaration, None if checklist is None else _mapping(checklist))
    reference = counted.declaration
    if type(complete) is not int or type(unavailable) is not int:
        return False
    if counted.known:
        return (complete, unavailable) == (
            reference.complete_cases, reference.unavailable_slots
        )
    incomplete = declaration.planned_cases - complete
    if complete < 0 or not incomplete <= unavailable <= incomplete * declaration.arms:
        return False
    stated = replace(declaration, complete_cases=complete, unavailable_slots=unavailable)
    try:
        return _check_bindings(supplied, stated)[1].declaration == stated
    except StatisticsLedgerError:
        return False


def _outcome_member(ledger: Mapping[str, object]) -> dict[str, object]:
    return {OUTCOME_COUNTS: ledger[OUTCOME_COUNTS]} if OUTCOME_COUNTS in ledger else {}


def _check_versions(
    ledgers: Sequence[tuple[Mapping[str, object], str]], policy: SynthesisPolicy | None
) -> bool:
    """Tell if the ledgers are from version 2 of the paired input. A policy reads one version."""
    stated = [ledger["schema"] == STATED_LEDGER_SCHEMA for ledger, _ in ledgers]
    if policy is not None and (any(stated) or policy.comparison is not None):
        for from_version_2 in stated:
            check_version(
                policy.schema, action="calculate", stated_for_the_gate=True,
                input_of_the_ledger=PAIRED_INPUT_V2 if from_version_2 else PAIRED_INPUT_V1,
            )
    if len(set(stated)) > 1:
        raise StatisticsLedgerError("MULTIVERSE_CHOICES_MISMATCH", binding=True)
    rule = None if policy is None else policy.comparison
    if rule is not None and any(
        _mapping(ledger[PAIRED_INPUT])["one_means"] != rule.one_means for ledger, _ in ledgers
    ):
        refuse(
            "OUTCOME_MEANING_MISMATCH", "the policy and the input have different `one_means`"
        )
    return stated[0]


def _limitations(ledgers: Sequence[tuple[Mapping[str, object], str]]) -> list[str]:
    external = any(
        _mapping(ledger.get(PAIRED_INPUT, {})).get("source") == "external" for ledger, _ in ledgers
    )
    return [*SYNTHESIS_LIMITATIONS, *([EXTERNAL_LIMITATION] if external else [])]


def synthesis_schema(
    profile: str, *, extended: bool, blanks: bool = False, stated: bool = False
) -> str:
    """Name the synthesis version of a ledger profile.

    The extended version shows the counted outcomes of a locked declaration, or every
    reason of a result that has two or more. The version for blanks has these too. It is
    for a policy that states how blanks count, or a result that counts them separately.
    `stated` is for ledgers from version 2 of the paired input. Their version has all of these.
    """
    if stated:
        return STATED_SYNTHESIS_SCHEMA
    if blanks:
        return BLANKS_SYNTHESIS_SCHEMA
    if profile == COST_LEDGER_SCHEMA:
        return OUTCOME_COST_SYNTHESIS_SCHEMA if extended else COST_SYNTHESIS_SCHEMA
    if extended:
        return OUTCOME_SYNTHESIS_SCHEMA
    grouped = profile in (DESIGN_LEDGER_SCHEMA, CHECKLIST_LEDGER_SCHEMA)
    return SYNTHESIS_SCHEMA_V2 if grouped else SYNTHESIS_SCHEMA


def synthesize_choices(
    ledgers: Sequence[tuple[Mapping[str, object], str]],
    policy: SynthesisPolicy | None,
    exact_upper: ExactUpper,
) -> dict[str, object]:
    """Apply the fixed conclusion rules to checked ledgers, one for each declared choice.

    The ledgers bind to the policy choices in order. Without a multiverse block,
    the one ledger is the choice `primary`.
    """
    choices = (PRIMARY_CHOICE,) if policy is None else policy.choices
    primary_choice = PRIMARY_CHOICE if policy is None else policy.primary
    stated = _check_versions(ledgers, policy)
    _check_choices(ledgers, len(choices))
    ledger_schema = ledger_profile(ledgers[0][0])
    cost_ledger = ledger_schema == COST_LEDGER_SCHEMA
    if policy is not None and (policy.cost_time is not None) != cost_ledger:
        raise StatisticsLedgerError("SYNTHESIS_POLICY_LEDGER_MISMATCH", binding=True)
    for ledger, _ in ledgers:
        _check_blank_reasons(ledger, policy)
    views = [_choice_view(ledger, policy, exact_upper) for ledger, _ in ledgers]
    primary = choices.index(primary_choice)
    primary_ledger, primary_identity = ledgers[primary]
    goal_reports = views[primary].goals if len(views) == 1 else _combined_goals(
        views, primary, join_conclusions=policy is not None and policy.comparison is not None
    )
    conclusion, reasons, evidence_state = conclude(
        goal_reports,
        criterion_without_goal=policy is not None and has_criterion_without_goal(
            policy.registered_margin, policy.max_violations, goal_reports
        ),
    )
    multiverse = None
    if policy is not None and policy.multiverse_declared:
        multiverse = {
            "primary": primary_choice,
            "stable": not any(
                "MULTIVERSE_UNSTABLE" in cast(list[str], goal["codes"]) for goal in goal_reports
            ),
            "choices": [
                {
                    "choice": choice,
                    "ledger_identity": identity,
                    "declaration_identity": _mapping(ledger["declaration"])["identity"],
                    "input_identity": ledger["input_identity"],
                    "goals": view.goals,
                    "methods": view.methods,
                    **_outcome_member(ledger),
                }
                for choice, (ledger, identity), view in zip(choices, ledgers, views, strict=True)
            ],
        }
    extended = any(ledger["schema"] in OUTCOME_LEDGER_SCHEMAS for ledger, _ in ledgers) or any(
        "result_reasons" in method for view in views for method in view.methods
    )
    return {
        "schema": synthesis_schema(ledger_schema, extended=extended, stated=stated, blanks=(
            policy is not None and policy.states_blanks
            or any(ledger["schema"] == BLANKS_LEDGER_SCHEMA for ledger, _ in ledgers)
        )),
        "ledger": {
            "identity": primary_identity,
            "input_identity": primary_ledger["input_identity"],
        },
        "decision_table": _mapping(primary_ledger["selection"])["decision_table"],
        "policy": _policy_report(policy),
        "conclusion": conclusion,
        "reasons": reasons,
        "evidence_state": evidence_state,
        "goals": goal_reports,
        "methods": views[primary].methods,
        "refused_methods": views[primary].refused,
        "multiverse": multiverse,
        "multiplicity": _multiplicity(policy, dict(zip(choices, views, strict=True))),
        "human_review": "required",
        "merge_authorized": False,
        "execution_authorized": False,
        "limitations": _limitations(ledgers),
        **_outcome_member(primary_ledger),
        **({PAIRED_INPUT: primary_ledger[PAIRED_INPUT]} if stated else {}),
    }


def synthesize(
    ledger: Mapping[str, object],
    ledger_identity: str,
    policy: SynthesisPolicy | None,
    exact_upper: ExactUpper,
) -> dict[str, object]:
    """Apply the fixed conclusion rules to one checked ledger."""
    return synthesize_choices([(ledger, ledger_identity)], policy, exact_upper)
