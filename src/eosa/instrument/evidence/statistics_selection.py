"""Select registered statistics methods from a shape-only declaration.

The decision table reads design shape and sample counts only. It never reads
outcome values, effects, intervals, or test results, so a selection cannot be
tuned toward a wanted conclusion. Only methods that eosa implements are
registered. A refused method keeps its refusal codes in the result.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from typing import Final, cast

from eosa_core.canonical import content_digest

from eosa.instrument.evidence.statistics_case_groups import CLUSTER_UNITS
from eosa.instrument.evidence.statistics_cluster_paired import METHOD as CLUSTER_METHOD
from eosa.instrument.evidence.statistics_cost import METHOD as COST_METHOD
from eosa.instrument.evidence.statistics_cost import RESULT_SCHEMA as COST_REPORT_SCHEMA
from eosa.instrument.evidence.statistics_cost import RULE as COST_RULE

INPUT_SCHEMA: Final = "statistics_selection_input.v1"
INPUT_SCHEMA_V2: Final = "statistics_selection_input.v2"
COST_INPUT_SCHEMA: Final = "statistics_selection_input.v3"
RESULT_SCHEMA: Final = "statistics_selection.v1"
RESULT_SCHEMA_V2: Final = "statistics_selection.v2"
COST_SELECTION_SCHEMA: Final = "statistics_selection.v3"
DECISION_TABLE_ID: Final = "eosa.statistics_decision_table.v1"
DECISION_TABLE_ID_V2: Final = "eosa.statistics_decision_table.v2"
COST_TABLE_ID: Final = "eosa.statistics_decision_table.v3"
CLUSTER_RULE: Final = "compare_versions.paired_cluster.v1"
CLUSTER_REPORT_SCHEMA: Final = "paired_binary_cluster_report.v1"
STRATUM_RATE_RULE: Final = "violation_rate.rare_stratum.v2"
JUDGE_VALIDITY_RULE: Final = "judge_validity.known_label_confusion.v1"
DEPENDENCE: Final = ("independent", "clustered", "unknown")

GOALS: Final = (
    "compare_versions",
    "violation_rate",
    "judge_reliability",
    "dimension_structure",
    "case_difficulty",
    "adjusted_effect",
    "judge_validity",
    "review_routing",
)
MEASUREMENT_KINDS: Final = ("binary", "ordinal", "continuous", "cost_time")
PAIRINGS: Final = ("paired_by_case", "unpaired")
UNITS: Final = ("case", "repeat")
MAX_ARMS: Final = 64
MAX_COUNT: Final = 10_000
MIN_LEVELS: Final = 2
MAX_LEVELS: Final = 100
MIN_COMPLETE_PAIRS: Final = 2
MIN_RELIABILITY_CASES: Final = 12
MIN_RUNS: Final = 2

# Keys that carry outcomes or computed statistics in eosa inputs and results.
# The declaration schema is closed, so any other key is also refused; these keys
# get a specific reason because they show that result values were supplied.
RESULT_VALUE_KEYS: Final = frozenset(
    {
        "bounds",
        "case_id",
        "cases",
        "direction",
        "effect",
        "estimate",
        "estimates",
        "interval",
        "outcome",
        "outcomes",
        "p_value",
        "pvalue",
        "result",
        "results",
        "rows",
        "score",
        "scores",
        "statistic",
        "test",
        "transitions",
        "value",
        "values",
        "verdict",
    }
)
MAX_SCAN_NODES: Final = 4096


class SelectionInputError(ValueError):
    """The declaration is not a consistent shape-only selection input."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True, slots=True)
class Declaration:
    goals: tuple[str, ...]
    measurement: str
    levels: int | None
    arms: int
    pairing: str
    unit_of_analysis: str
    independent_units: bool
    planned_inventory: bool
    planned_cases: int
    complete_cases: int
    unavailable_slots: int
    runs: int
    judges: int
    dimensions: int
    agent_configs: int
    dependence: str | None = None
    cluster_unit: str | None = None
    clusters: int | None = None
    strata_declared: bool = False
    strata: tuple[tuple[str, int], ...] = ()
    clock_scope: str | None = None


@dataclass(frozen=True, slots=True)
class Check:
    name: str
    code: str
    holds: Callable[[Declaration], bool]


@dataclass(frozen=True, slots=True)
class Rule:
    rule: str
    goal: str
    method: str
    command: str
    result_schema: str
    checks: tuple[str, ...]


CHECKS: Final = (
    Check("binary_measurement", "MEASUREMENT_TYPE_MISMATCH", lambda d: d.measurement == "binary"),
    Check(
        "two_paired_arms",
        "DESIGN_MISMATCH",
        lambda d: d.arms == 2 and d.pairing == "paired_by_case",  # noqa: PLR2004
    ),
    Check("planned_inventory", "NO_PLANNED_INVENTORY", lambda d: d.planned_inventory),
    Check("case_unit", "UNIT_OF_ANALYSIS_MISMATCH", lambda d: d.unit_of_analysis == "case"),
    Check("independent_units", "NOT_INDEPENDENT_UNITS", lambda d: d.independent_units),
    Check(
        "two_complete_pairs",
        "INSUFFICIENT_PAIRS",
        lambda d: d.complete_cases >= MIN_COMPLETE_PAIRS,
    ),
    Check(
        "score_measurement",
        "MEASUREMENT_TYPE_MISMATCH",
        lambda d: d.measurement in ("binary", "continuous"),
    ),
    Check("two_runs", "INSUFFICIENT_RUNS", lambda d: d.runs >= MIN_RUNS),
    Check(
        "twelve_planned_cases",
        "INSUFFICIENT_CASES",
        lambda d: d.planned_cases >= MIN_RELIABILITY_CASES,
    ),
)
_CHECK_BY_NAME: Final = {check.name: check for check in CHECKS}

RULES: Final = (
    Rule(
        "compare_versions.paired_common.v1",
        "compare_versions",
        "paired_case_mean_percentile_sign_flip.v1",
        "statistics-paired",
        "goppi_eosa.paired_binary_common_report.v1",
        (
            "binary_measurement",
            "two_paired_arms",
            "planned_inventory",
            "case_unit",
            "independent_units",
            "two_complete_pairs",
        ),
    ),
    Rule(
        "compare_versions.missingness_bounds.v1",
        "compare_versions",
        "planned_paired_binary_identification_bounds.v1",
        "statistics-bounds",
        "paired_missingness_bounds.v1",
        ("binary_measurement", "two_paired_arms", "planned_inventory", "case_unit"),
    ),
    Rule(
        "violation_rate.rare_upper.v1",
        "violation_rate",
        "clopper_pearson_one_sided_upper.v1",
        "statistics-rare",
        "rare_violation_upper.v1",
        (
            "binary_measurement",
            "two_paired_arms",
            "planned_inventory",
            "case_unit",
            "independent_units",
        ),
    ),
    Rule(
        "judge_reliability.case_repeat_gtheory.v1",
        "judge_reliability",
        "balanced_case_repeat_expected_mean_squares.v1",
        "statistics-ledger",
        "statistics_case_repeat_reliability.v1",
        (
            "score_measurement",
            "planned_inventory",
            "independent_units",
            "two_runs",
            "twelve_planned_cases",
        ),
    ),
)

CHECKS_V2: Final = (
    *CHECKS,
    Check("clustered_design", "NOT_CLUSTERED_DESIGN", lambda d: d.dependence == "clustered"),
    Check("without_strata", "STRATUM_METHOD_REQUIRED", lambda d: not d.strata_declared),
    Check(
        "cluster_or_stratum", "NO_CLUSTER_OR_STRATUM",
        lambda d: d.dependence == "clustered" or d.strata_declared,
    ),
    Check(
        "declared_dependence", "DEPENDENCE_UNKNOWN",
        lambda d: d.dependence in ("independent", "clustered"),
    ),
    Check(
        "known_label_strata", "NO_DECLARED_STRATA",
        lambda d: d.strata_declared and {"known_good", "known_bad"} <= dict(d.strata).keys(),
    ),
)
_CHECK_BY_NAME_V2: Final = {check.name: check for check in CHECKS_V2}
RULES_V2: Final = (
    *(
        replace(rule, checks=(*rule.checks, "without_strata"))
        if rule.rule == "violation_rate.rare_upper.v1" else rule
        for rule in RULES
    ),
    Rule(
        CLUSTER_RULE,
        "compare_versions",
        CLUSTER_METHOD,
        "statistics-paired",
        CLUSTER_REPORT_SCHEMA,
        ("binary_measurement", "two_paired_arms", "planned_inventory", "case_unit",
         "clustered_design"),
    ),
    Rule(
        STRATUM_RATE_RULE,
        "violation_rate",
        "rare_violation_case_and_cluster_rates.v1",
        "statistics-rare",
        "rare_violation_upper.v2",
        ("binary_measurement", "two_paired_arms", "planned_inventory", "case_unit",
         "cluster_or_stratum", "declared_dependence"),
    ),
    Rule(
        JUDGE_VALIDITY_RULE,
        "judge_validity",
        "known_label_confusion.v1",
        "statistics-judge",
        "judge_validity_known_label.v1",
        ("binary_measurement", "two_paired_arms", "planned_inventory", "case_unit",
         "known_label_strata"),
    ),
)
COST_RULES: Final = (
    Rule(
        COST_RULE, "compare_versions", COST_METHOD, "statistics-cost", COST_REPORT_SCHEMA,
        ("planned_inventory", "case_unit"),
    ),
)
COST_CHECKS: Final = tuple(check for check in CHECKS if check.name in COST_RULES[0].checks)
_COST_CHECK_BY_NAME: Final = {check.name: check for check in COST_CHECKS}

# One fixed next action per refusal code. Order follows NEXT_ACTIONS.
_NEXT_ACTION_BY_CODE: Final = {
    "MEASUREMENT_TYPE_MISMATCH": "REVIEW_WITHOUT_REGISTERED_METHOD",
    "DESIGN_MISMATCH": "REVIEW_WITHOUT_REGISTERED_METHOD",
    "NO_PLANNED_INVENTORY": "DECLARE_PLANNED_CASE_INVENTORY",
    "UNIT_OF_ANALYSIS_MISMATCH": "USE_CASE_PRIMARY_REPEAT_UNIT",
    "NOT_INDEPENDENT_UNITS": "REVIEW_UNIT_INDEPENDENCE",
    "INSUFFICIENT_PAIRS": "COLLECT_MORE_COMPLETE_PAIRS",
    "INSUFFICIENT_RUNS": "COLLECT_MORE_RUNS",
    "INSUFFICIENT_CASES": "COLLECT_MORE_CASES",
    "NO_REGISTERED_METHOD": "REVIEW_WITHOUT_REGISTERED_METHOD",
}
_V2_ACTIONS_BY_CODE: Final = _NEXT_ACTION_BY_CODE | {
    "NOT_CLUSTERED_DESIGN": "REVIEW_UNIT_INDEPENDENCE",
    "STRATUM_METHOD_REQUIRED": "RUN_SELECTED_METHODS",
    "NO_CLUSTER_OR_STRATUM": "REVIEW_UNIT_INDEPENDENCE",
    "DEPENDENCE_UNKNOWN": "REVIEW_UNIT_INDEPENDENCE",
    "NO_DECLARED_STRATA": "DECLARE_KNOWN_LABEL_STRATA",
}

def refusal_next_action(code: str, *, grouped: bool) -> str:
    """Project the registered action for one refusal code."""
    return (_V2_ACTIONS_BY_CODE if grouped else _NEXT_ACTION_BY_CODE)[code]


NEXT_ACTIONS: Final = (
    "RUN_SELECTED_METHODS",
    "DECLARE_PLANNED_CASE_INVENTORY",
    "USE_CASE_PRIMARY_REPEAT_UNIT",
    "REVIEW_UNIT_INDEPENDENCE",
    "COLLECT_MORE_COMPLETE_PAIRS",
    "COLLECT_MORE_CASES",
    "COLLECT_MORE_RUNS",
    "REVIEW_WITHOUT_REGISTERED_METHOD",
)
LIMITATIONS: Final = (
    "declaration_not_verified_against_data",
    "selection_reads_no_result_values",
    "registered_methods_only",
    "no_approval_authority",
)


def decision_table(*, grouped: bool = False, cost: bool = False) -> dict[str, object]:
    """Return the table as data so its digest names the exact selection rules."""
    checks = CHECKS_V2 if grouped else CHECKS
    rules = RULES_V2 if grouped else RULES
    actions = _V2_ACTIONS_BY_CODE if grouped else _NEXT_ACTION_BY_CODE
    table_id = DECISION_TABLE_ID_V2 if grouped else DECISION_TABLE_ID
    if cost:
        checks, rules, table_id = COST_CHECKS, COST_RULES, COST_TABLE_ID
    return {
        "id": table_id,
        "goals": list(GOALS),
        "checks": [{"name": check.name, "code": check.code} for check in checks],
        "rules": [
            {
                "rule": rule.rule,
                "goal": rule.goal,
                "method": rule.method,
                "command": rule.command,
                "result_schema": rule.result_schema,
                "checks": list(rule.checks),
            }
            for rule in rules
        ],
        "next_actions": [
            {"code": code, "next_action": action}
            for code, action in sorted(actions.items())
        ],
    }


DECISION_TABLE_DIGEST: Final = content_digest(decision_table())
DECISION_TABLE_DIGEST_V2: Final = content_digest(decision_table(grouped=True))
COST_TABLE_DIGEST: Final = content_digest(decision_table(cost=True))


def result_value_keys_present(document: object) -> bool:
    """Report whether any object key at any depth names a result value."""
    pending: list[object] = [document]
    for node in pending:
        if len(pending) > MAX_SCAN_NODES:
            raise SelectionInputError("DECLARATION_TOO_LARGE")
        if isinstance(node, dict):
            mapping = cast(dict[object, object], node)
            if any(type(key) is str and key in RESULT_VALUE_KEYS for key in mapping):
                return True
            pending.extend(mapping.values())
        elif isinstance(node, list):
            pending.extend(cast(list[object], node))
    return False


def _object(
    value: object, keys: set[str], optional: frozenset[str] = frozenset()
) -> Mapping[str, object]:
    if not isinstance(value, dict):
        raise SelectionInputError("INVALID_DECLARATION")
    mapping = cast(dict[object, object], value)
    if not keys <= mapping.keys() <= keys | optional:
        raise SelectionInputError("INVALID_DECLARATION")
    return cast(Mapping[str, object], mapping)


def _integer(value: object, minimum: int, maximum: int) -> int:
    if type(value) is not int or not minimum <= value <= maximum:
        raise SelectionInputError("INVALID_DECLARATION")
    return value


def _choice(value: object, choices: tuple[str, ...]) -> str:
    if type(value) is not str or value not in choices:
        raise SelectionInputError("INVALID_DECLARATION")
    return value


def _boolean(value: object) -> bool:
    if type(value) is not bool:
        raise SelectionInputError("INVALID_DECLARATION")
    return value


def parse_declaration(document: object) -> Declaration:
    """Check types and cross-field consistency that the JSON Schema cannot state."""
    if result_value_keys_present(document):
        raise SelectionInputError("RESULT_VALUES_NOT_ALLOWED")
    data = _object(document, {"schema", "goals", "measurement", "structure", "counts"})
    if data["schema"] == COST_INPUT_SCHEMA:
        return _parse_cost_declaration(data)
    if data["schema"] == INPUT_SCHEMA_V2:
        return _parse_v2(data)
    return _parse_v1(data)


def _parse_cost_declaration(data: Mapping[str, object]) -> Declaration:
    measurement = dict(_object(data["measurement"], {"kind", "levels", "clock_scope"}))
    clock = measurement.pop("clock_scope")
    if type(clock) is not str or not 1 <= len(clock) <= 128:  # noqa: PLR2004
        raise SelectionInputError("INVALID_DECLARATION")
    declaration = _parse_v2(dict(data) | {"measurement": measurement})
    if (
        declaration.measurement != "cost_time" or declaration.goals != ("compare_versions",)
        or declaration.runs != 1 or declaration.strata_declared or declaration.arms > 2  # noqa: PLR2004
    ):
        raise SelectionInputError("INVALID_COST_TIME_DECLARATION")
    return replace(declaration, clock_scope=clock)


def _parse_v1(data: Mapping[str, object]) -> Declaration:
    if data["schema"] != INPUT_SCHEMA:
        raise SelectionInputError("INVALID_DECLARATION")
    raw_goals = data["goals"]
    if not isinstance(raw_goals, list) or not raw_goals:
        raise SelectionInputError("INVALID_DECLARATION")
    goals = tuple(_choice(goal, GOALS) for goal in cast(list[object], raw_goals))
    if len(set(goals)) != len(goals):
        raise SelectionInputError("INVALID_DECLARATION")
    measurement = _object(data["measurement"], {"kind", "levels"})
    kind = _choice(measurement["kind"], MEASUREMENT_KINDS)
    raw_levels = measurement["levels"]
    levels = None if raw_levels is None else _integer(raw_levels, MIN_LEVELS, MAX_LEVELS)
    if (kind == "ordinal") != (levels is not None):
        raise SelectionInputError("ORDINAL_LEVELS_INCONSISTENT")
    structure = _object(
        data["structure"],
        {"arms", "pairing", "unit_of_analysis", "independent_units", "planned_inventory"},
    )
    arms = _integer(structure["arms"], 1, MAX_ARMS)
    pairing = _choice(structure["pairing"], PAIRINGS)
    if pairing == "paired_by_case" and arms < 2:  # noqa: PLR2004
        raise SelectionInputError("PAIRING_REQUIRES_TWO_ARMS")
    counts = _object(
        data["counts"],
        {
            "planned_cases",
            "complete_cases",
            "unavailable_slots",
            "runs",
            "judges",
            "dimensions",
            "agent_configs",
        },
    )
    planned = _integer(counts["planned_cases"], 1, MAX_COUNT)
    complete = _integer(counts["complete_cases"], 0, MAX_COUNT)
    unavailable = _integer(counts["unavailable_slots"], 0, MAX_COUNT * MAX_ARMS)
    if complete > planned:
        raise SelectionInputError("COMPLETE_CASES_EXCEED_PLANNED")
    incomplete = planned - complete
    # Each incomplete case lacks at least one arm, and a complete case lacks none.
    if not incomplete <= unavailable <= incomplete * arms:
        raise SelectionInputError("UNAVAILABLE_SLOTS_INCONSISTENT")
    return Declaration(
        goals=goals,
        measurement=kind,
        levels=levels,
        arms=arms,
        pairing=pairing,
        unit_of_analysis=_choice(structure["unit_of_analysis"], UNITS),
        independent_units=_boolean(structure["independent_units"]),
        planned_inventory=_boolean(structure["planned_inventory"]),
        planned_cases=planned,
        complete_cases=complete,
        unavailable_slots=unavailable,
        runs=_integer(counts["runs"], 1, MAX_COUNT),
        judges=_integer(counts["judges"], 1, MAX_COUNT),
        dimensions=_integer(counts["dimensions"], 1, MAX_COUNT),
        agent_configs=_integer(counts["agent_configs"], 1, MAX_COUNT),
    )


def _stratum_counts(raw: object, declared: bool, planned: int) -> tuple[tuple[str, int], ...]:
    if raw is None:
        return ()
    if not declared or not isinstance(raw, list) or not raw:
        raise SelectionInputError("STRATUM_COUNTS_INCONSISTENT")
    counts: dict[str, int] = {}
    for item in cast(list[object], raw):
        row = _object(item, {"stratum", "planned_cases"})
        name = row["stratum"]
        if type(name) is not str or not 1 <= len(name) <= 128 or name in counts:  # noqa: PLR2004
            raise SelectionInputError("STRATUM_COUNTS_INCONSISTENT")
        counts[name] = _integer(row["planned_cases"], 1, MAX_COUNT)
    if sum(counts.values()) != planned:
        raise SelectionInputError("STRATUM_COUNTS_INCONSISTENT")
    try:
        return tuple(sorted(counts.items(), key=lambda item: item[0].encode("utf-8")))
    except UnicodeError as exc:
        raise SelectionInputError("STRATUM_COUNTS_INCONSISTENT") from exc


def _parse_v2(data: Mapping[str, object]) -> Declaration:
    structure = dict(_object(
        data["structure"],
        {"arms", "pairing", "unit_of_analysis", "dependence", "cluster_unit",
         "strata_declared", "planned_inventory"},
    ))
    raw_counts = data["counts"]
    keys = {
        "planned_cases", "complete_cases", "unavailable_slots", "repeats", "clusters",
        "judges", "dimensions", "agent_configs",
    }
    counts = dict(_object(raw_counts, keys, frozenset({"strata"})))
    dependence = _choice(structure.pop("dependence"), DEPENDENCE)
    cluster_unit = structure.pop("cluster_unit")
    clusters = counts.pop("clusters")
    strata_declared = _boolean(structure.pop("strata_declared"))
    raw_strata = counts.pop("strata", None)
    structure["independent_units"] = dependence == "independent"
    counts["runs"] = counts.pop("repeats")
    legacy = _parse_v1(
        dict(data) | {"schema": INPUT_SCHEMA, "structure": structure, "counts": counts}
    )
    if dependence == "clustered":
        if (
            type(cluster_unit) is not str or cluster_unit not in CLUSTER_UNITS
            or type(clusters) is not int or not 1 <= clusters <= legacy.planned_cases
        ):
            raise SelectionInputError("CLUSTER_DESIGN_INCONSISTENT")
    elif cluster_unit is not None or clusters is not None:
        raise SelectionInputError("CLUSTER_DESIGN_INCONSISTENT")
    return replace(
        legacy,
        dependence=dependence,
        cluster_unit=cast(str | None, cluster_unit),
        clusters=clusters,
        strata_declared=strata_declared,
        strata=_stratum_counts(raw_strata, strata_declared, legacy.planned_cases),
    )


def _method(rule: Rule) -> dict[str, object]:
    return {
        "rule": rule.rule,
        "method": rule.method,
        "command": rule.command,
        "result_schema": rule.result_schema,
    }


def select_methods(declaration: Declaration, input_identity: str) -> dict[str, object]:
    """Apply every rule for every declared goal in fixed table order."""
    grouped = declaration.dependence is not None
    cost = declaration.clock_scope is not None
    table_rules = COST_RULES if cost else RULES_V2 if grouped else RULES
    checks = _COST_CHECK_BY_NAME if cost else _CHECK_BY_NAME_V2 if grouped else _CHECK_BY_NAME
    codes_seen: set[str] = set()
    goal_reports: list[dict[str, object]] = []
    any_selected = False
    for goal in GOALS:
        if goal not in declaration.goals:
            continue
        rules = [rule for rule in table_rules if rule.goal == goal]
        selected: list[dict[str, object]] = []
        refused: list[dict[str, object]] = []
        for rule in rules:
            failed = [
                checks[name].code
                for name in rule.checks
                if not checks[name].holds(declaration)
            ]
            if failed:
                refused.append(_method(rule) | {"codes": failed})
                codes_seen.update(failed)
            else:
                selected.append(_method(rule))
        goal_refusal = None if rules else "NO_REGISTERED_METHOD"
        if goal_refusal is not None:
            codes_seen.add(goal_refusal)
        any_selected = any_selected or bool(selected)
        goal_reports.append(
            {
                "goal": goal,
                "state": "methods_selected" if selected else "no_method_selected",
                "goal_refusal": goal_refusal,
                "selected": selected,
                "refused": refused,
            }
        )
    actions = {refusal_next_action(code, grouped=grouped) for code in codes_seen}
    if any_selected:
        actions.add("RUN_SELECTED_METHODS")
    else:
        actions.discard("RUN_SELECTED_METHODS")
    action_order = (*NEXT_ACTIONS, "DECLARE_KNOWN_LABEL_STRATA") if grouped else NEXT_ACTIONS
    return {
        "schema": COST_SELECTION_SCHEMA if cost else RESULT_SCHEMA_V2 if grouped else RESULT_SCHEMA,
        "decision_table": table_identity(declaration),
        "input": {"identity": input_identity, "identity_scope": "input_file_bytes"},
        "result_values_read": False,
        "state": "methods_selected" if any_selected else "no_method_selected",
        "goals": goal_reports,
        "next_actions": [action for action in action_order if action in actions],
        "human_review": "required",
        "merge_authorized": False,
        "execution_authorized": False,
        "limitations": [*LIMITATIONS, "registration_time_not_verified"]
        if grouped else list(LIMITATIONS),
    }


def table_identity(declaration: Declaration) -> dict[str, str]:
    if declaration.clock_scope is not None:
        return {"id": COST_TABLE_ID, "digest": COST_TABLE_DIGEST}
    if declaration.dependence is not None:
        return {"id": DECISION_TABLE_ID_V2, "digest": DECISION_TABLE_DIGEST_V2}
    return {"id": DECISION_TABLE_ID, "digest": DECISION_TABLE_DIGEST}
