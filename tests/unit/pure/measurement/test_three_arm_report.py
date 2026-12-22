from __future__ import annotations

import random
from collections.abc import Callable
from copy import deepcopy
from typing import Any, cast

import pytest
from test_three_arm_input import DIGEST, input_document, unattached_control

from eosa.instrument.evidence.three_arm_comparison import (
    COMPARISON_ARMS,
    uses_transcribed_judgment,
)
from eosa.instrument.evidence.three_arm_input import ThreeArmInputError
from eosa.instrument.evidence.three_arm_report import evaluate_three_arm_v2
from eosa.instrument.evidence.three_arm_result import (
    ResultConsistencyError,
    validate_three_arm_result,
)

GRADED, TRANSCRIBED = "goppi_verifier_recomputed", "external_judgment_transcribed"
COPIED_PROFILE = "operator_json_stdio_v1"
ARMS = ("baseline", "candidate", "control")
PARTITION_DIGEST = "b" * 64
INPUT_IDENTITY = "c" * 64


def _bundle() -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any]]:
    source = cast(dict[str, Any], input_document())
    second = deepcopy(source["cases"][0])
    second["case_id"] = "c02"
    for repeat in second["repeats"]:
        for arm in ("baseline", "candidate", "control"):
            repeat[arm]["attempts"][0]["reservation_sequence"] += 6
    source["cases"].append(second)
    partition = {
        "clusters": [
            {"group_id": "g01", "case_ids": ["c01"]},
            {"group_id": "g02", "case_ids": ["c02"]},
        ]
    }
    sidecar = {
        "schema": "goppi_eosa.paired_binary_partition.v2",
        "partition_digest": PARTITION_DIGEST,
        "input_identity": INPUT_IDENTITY,
        "clusters": deepcopy(partition["clusters"]),
    }
    declaration = {
        "schema": "goppi_eosa.paired_binary_common_declaration.v2",
        "planned_arms": ["baseline", "candidate", "control"],
        "primary_repeat_index": 0,
        "cases": [
            {
                "case_id": case_id,
                "expected_action": "reserve",
                "opposite_action": "cancel",
                "answer_digest": "sha256:" + "a" * 64,
                "instruction_digest": "sha256:" + "b" * 64,
                "verifier_digest": "sha256:" + "c" * 64,
            }
            for case_id in ("c01", "c02")
        ],
        "planned_slots": [
            {"case_id": case_id, "repeat_id": repeat, "arm": arm}
            for case_id in ("c01", "c02")
            for repeat in (0, 1)
            for arm in ("baseline", "candidate", "control")
        ],
        "partition_digest": PARTITION_DIGEST,
        "minimum_difference": 0.03,
        "policy": {"invariant_expected": "same-task-information-budget", "max_infra_retries": 1},
        "arm_identities": {
            arm: {"kind": "opaque_label", "value": arm}
            for arm in ("baseline", "candidate", "control")
        },
        "control_rule": {"rule_id": "simple", "version": "1", "rule_source": "fixed"},
        "multiple_comparison": "bonferroni_for_joint_claim",
        "stage": "held_out",
        "split": "confirm",
        "runner": {},
        "verifier_profile": "goppi_exact_match_v1",
        "bootstrap": {
            "seed": 41,
            "resamples": 64,
            "confidence": 0.95,
            "simultaneous_method": "bonferroni",
            "group_order": "utf8_bytewise_ascending",
            "generator": "cpython312_random_mt19937_randrange_v1",
            "independent_clusters": True,
            "fixed_sample": True,
            "pre_outcome_uniform_sampling": True,
            "bootstrap_indices": [[0, 0], [0, 1], [1, 0], [1, 1]] * 16,
        },
    }
    return source, declaration, partition, sidecar


def _evaluate(bundle: tuple[dict[str, Any], ...]) -> dict[str, object]:
    return evaluate_three_arm_v2(
        *bundle,
        input_identity=INPUT_IDENTITY,
        declaration_digest=DIGEST,
        partition_digest=PARTITION_DIGEST,
    )


def test_v2_report_reuses_cluster_partition_for_two_claims() -> None:
    report = _evaluate(_bundle())
    pairs = cast(dict[str, dict[str, object]], report["comparisons"])
    for name in ("candidate_vs_baseline", "candidate_vs_control"):
        assert pairs[name]["effect"] == 1
        assert pairs[name]["statistical_decision"] == "supported"
        assert pairs[name]["decision"] == "withheld"
        assert pairs[name]["decision_reason"] == "cap_absent"
        assert pairs[name]["simultaneous_interval"] is not None
        assert pairs[name]["both_wrong"] == 0
    assert report["simultaneous_method"] == "bonferroni_two_comparisons"
    budget = cast(dict[str, object], report["budget"])
    assert (
        cast(dict[str, dict[str, object]], budget["comparisons"])["candidate_vs_baseline"]["reason"]
        == "cap_absent"
    )
    assert report["population"] == {
        "planned_cases": 2,
        "planned_primary_slots": 6,
        "planned_slots": 12,
        "groups": 2,
    }
    assert report["repeat_agreement"] == {
        arm: {"agree": 2, "observed_pairs": 2} for arm in ("baseline", "candidate", "control")
    }


def test_missing_control_withholds_only_control_claim() -> None:
    bundle = _bundle()
    _with_budget(bundle)
    del bundle[0]["cases"][0]["repeats"][0]["control"]
    report = _evaluate(bundle)
    pairs = cast(dict[str, dict[str, object]], report["comparisons"])
    assert pairs["candidate_vs_baseline"]["decision"] == "supported"
    assert pairs["candidate_vs_control"]["reason"] == "missing_planned_slot"
    assert pairs["candidate_vs_control"]["decision"] == "withheld"


def test_unasserted_independence_and_bad_binding_withhold_or_reject() -> None:
    bundle = _bundle()
    bundle[1]["bootstrap"]["independent_clusters"] = False
    report = _evaluate(bundle)
    assert (
        cast(dict[str, dict[str, object]], report["comparisons"])["candidate_vs_baseline"]["reason"]
        == "independent_clusters_unasserted"
    )
    bundle = _bundle()
    bundle[3]["partition_digest"] = "d" * 64
    with pytest.raises(ThreeArmInputError, match="SIDECAR_BINDING_MISMATCH"):
        _evaluate(bundle)


def test_bad_bootstrap_width_and_count_are_rejected() -> None:
    bundle = _bundle()
    bundle[1]["bootstrap"]["bootstrap_indices"][0] = [0]
    with pytest.raises(ThreeArmInputError, match="BOOTSTRAP_ROW_LENGTH"):
        _evaluate(bundle)
    bundle = _bundle()
    bundle[1]["bootstrap"]["resamples"] = 65
    with pytest.raises(ThreeArmInputError, match="POLICY_MATRIX_ROW_COUNT_MISMATCH"):
        _evaluate(bundle)


def test_action_rates_keep_no_change_and_missing_action_separate() -> None:
    bundle = _bundle()
    bundle[1]["cases"][1]["expected_action"] = "none"
    bundle[1]["cases"][1]["opposite_action"] = None
    second = bundle[0]["cases"][1]["repeats"][0]
    second["baseline"]["observed_action"] = "none"
    second["candidate"]["observed_action"] = "reserve"
    second["control"]["observed_action"] = "none"
    report = _evaluate(bundle)
    no_change = cast(dict[str, dict[str, object]], report["unnecessary_action_rate"])
    assert no_change["candidate"] == {
        "state": "measured",
        "reason": None,
        "numerator": 1,
        "denominator": 1,
        "missing": 0,
        "rate": 1.0,
    }
    assert no_change["baseline"]["numerator"] == 0
    assert no_change["control"]["numerator"] == 0
    del second["candidate"]["observed_action"]
    missing = _evaluate(bundle)
    metric = cast(dict[str, dict[str, object]], missing["unnecessary_action_rate"])["candidate"]
    assert metric["state"] == "not_measured"
    assert metric["denominator"] == 0 and metric["missing"] == 1


def test_held_out_reversal_is_reported_without_explore_generalization() -> None:
    explore = _bundle()
    explore[1]["stage"] = "held_in"
    explore[1]["split"] = "explore"
    explore_report = _evaluate(explore)
    assert (
        cast(dict[str, dict[str, object]], explore_report["comparisons"])["candidate_vs_control"][
            "decision"
        ]
        == "exploratory"
    )

    held_out = _bundle()
    _with_budget(held_out)
    for case in held_out[0]["cases"]:
        for repeat in case["repeats"]:
            repeat["candidate"]["outcome"]["value"] = 0
            repeat["control"]["outcome"]["value"] = 1
    report = _evaluate(held_out)
    control = cast(dict[str, dict[str, object]], report["comparisons"])["candidate_vs_control"]
    assert control["effect"] == -1
    assert control["decision"] == "not_supported"
    assert report["scope"] == {
        "stage": "held_out",
        "split": "confirm",
        "generalization": "limited_to_declared_partition",
    }


def _with_budget(bundle: tuple[dict[str, Any], ...]) -> None:
    bundle[1]["budget_cap"] = {
        "scope": "per_case_repeat_arm_cumulative_attempts",
        "duration_ms": 100,
        "cost_usd": 0,
    }
    for case in bundle[0]["cases"]:
        for repeat in case["repeats"]:
            for arm in ("baseline", "candidate", "control"):
                repeat[arm]["budget_state"] = "reported_within_cap"
                repeat[arm]["actual_compliance"] = "not_authenticated"
                repeat[arm]["unreported_attempts"] = {"duration_ms": 0, "cost_usd": 0}


def _budget_claim(report: dict[str, object], name: str) -> dict[str, object]:
    budget = cast(dict[str, object], report["budget"])
    return cast(dict[str, dict[str, object]], budget["comparisons"])[name]


def test_declared_budget_withholds_only_the_exceeded_comparison() -> None:
    bundle = _bundle()
    _with_budget(bundle)
    accepted = _evaluate(bundle)
    assert _budget_claim(accepted, "candidate_vs_baseline")["state"] == "reported_within_cap"
    assert _budget_claim(accepted, "candidate_vs_control")["state"] == "reported_within_cap"
    control = bundle[0]["cases"][0]["repeats"][0]["control"]
    control["attempts"][0]["duration_ms"] = 101
    control["budget_state"] = "reported_over_cap"
    exceeded = _evaluate(bundle)
    assert _budget_claim(exceeded, "candidate_vs_baseline")["state"] == "reported_within_cap"
    assert _budget_claim(exceeded, "candidate_vs_control")["reason"] == "reported_over_cap"
    comparisons = cast(dict[str, dict[str, object]], exceeded["comparisons"])
    assert comparisons["candidate_vs_baseline"]["decision"] == "supported"
    assert comparisons["candidate_vs_control"]["decision"] == "withheld"
    assert comparisons["candidate_vs_control"]["statistical_decision"] == "supported"
    assert comparisons["candidate_vs_control"]["simultaneous_interval"] is not None
    assert (
        cast(dict[str, dict[str, object]], exceeded["comparisons"])["candidate_vs_control"][
            "effect"
        ]
        == 1
    )


def test_unreported_candidate_cost_withholds_both_budget_claims() -> None:
    bundle = _bundle()
    _with_budget(bundle)
    candidate = bundle[0]["cases"][0]["repeats"][0]["candidate"]
    attempt = candidate["attempts"][0]
    attempt["cost_usd"] = None
    attempt["cost_source"] = "unavailable"
    candidate["budget_state"] = "usage_unreported"
    candidate["unreported_attempts"]["cost_usd"] = 1
    report = _evaluate(bundle)
    assert _budget_claim(report, "candidate_vs_baseline")["reason"] == "usage_unreported"
    assert _budget_claim(report, "candidate_vs_control")["reason"] == "usage_unreported"
    comparisons = cast(dict[str, dict[str, object]], report["comparisons"])
    assert comparisons["candidate_vs_baseline"]["decision"] == "withheld"
    assert comparisons["candidate_vs_control"]["decision"] == "withheld"


def test_budget_state_missing_or_contradictory_is_rejected() -> None:
    bundle = _bundle()
    _with_budget(bundle)
    control = bundle[0]["cases"][0]["repeats"][0]["control"]
    del control["budget_state"]
    with pytest.raises(ThreeArmInputError, match="BUDGET_STATE_REQUIRED"):
        _evaluate(bundle)
    control["budget_state"] = "reported_within_cap"
    control["attempts"][0]["duration_ms"] = 101
    with pytest.raises(ThreeArmInputError, match="BUDGET_STATE_MISMATCH"):
        _evaluate(bundle)


def test_budget_compliance_spoof_and_unreported_count_mismatch_are_rejected() -> None:
    bundle = _bundle()
    _with_budget(bundle)
    control = bundle[0]["cases"][0]["repeats"][0]["control"]
    control["actual_compliance"] = "authenticated"
    with pytest.raises(ThreeArmInputError, match="INVALID_ACTUAL_COMPLIANCE"):
        _evaluate(bundle)
    control["actual_compliance"] = "not_authenticated"
    control["unreported_attempts"]["cost_usd"] = 1
    with pytest.raises(ThreeArmInputError, match="UNREPORTED_ATTEMPT_COUNT_MISMATCH"):
        _evaluate(bundle)


def test_ten_independent_groups_support_gain_under_reported_cap() -> None:
    bundle = _bundle()
    template = bundle[0]["cases"][1]
    declared = bundle[1]["cases"][1]
    for index in range(3, 11):
        case_id = f"c{index:02}"
        case = deepcopy(template)
        case["case_id"] = case_id
        for repeat in case["repeats"]:
            for arm in ("baseline", "candidate", "control"):
                repeat[arm]["attempts"][0]["reservation_sequence"] += 6 * (index - 2)
        bundle[0]["cases"].append(case)
        label = deepcopy(declared)
        label["case_id"] = case_id
        bundle[1]["cases"].append(label)
        bundle[1]["planned_slots"].extend(
            {"case_id": case_id, "repeat_id": repeat, "arm": arm}
            for repeat in (0, 1)
            for arm in ("baseline", "candidate", "control")
        )
        group = {"group_id": f"g{index:02}", "case_ids": [case_id]}
        bundle[2]["clusters"].append(group)
        bundle[3]["clusters"].append(deepcopy(group))
    rng = random.Random(41)
    bundle[1]["bootstrap"]["bootstrap_indices"] = [
        [rng.randrange(10) for _ in range(10)] for _ in range(64)
    ]
    _with_budget(bundle)
    report = _evaluate(bundle)
    claim = cast(dict[str, dict[str, object]], report["comparisons"])["candidate_vs_control"]
    assert claim["effect"] == 1
    assert claim["decision"] == "supported"
    assert _budget_claim(report, "candidate_vs_control")["state"] == "reported_within_cap"
    assert cast(dict[str, object], report["budget"])["actual_compliance"] == "not_authenticated"


def test_semantic_result_verifier_rejects_slot_arm_disagreement_both_ways() -> None:
    bundle = _bundle()
    _with_budget(bundle)
    report = _evaluate(bundle)
    validate_three_arm_result(report)

    slot_over = deepcopy(report)
    budget = cast(dict[str, Any], slot_over["budget"])
    slot = next(row for row in budget["slots"] if row["arm"] == "control")
    slot["attempts"][0]["duration_ms"] = 101
    slot["known_duration_ms"] = slot["duration_ms_total"] = "101"
    slot["state"] = "reported_over_cap"
    with pytest.raises(ResultConsistencyError, match="BUDGET_REPORT_MISMATCH"):
        validate_three_arm_result(slot_over)

    arm_over = deepcopy(report)
    budget = cast(dict[str, Any], arm_over["budget"])
    budget["arms"]["control"]["state"] = "reported_over_cap"
    budget["arms"]["control"]["states"] = {"reported_over_cap": 4}
    budget["comparisons"]["candidate_vs_control"] = {
        "state": "withheld",
        "reason": "reported_over_cap",
    }
    comparison = cast(dict[str, Any], arm_over["comparisons"])["candidate_vs_control"]
    comparison["decision"] = "withheld"
    comparison["decision_reason"] = "reported_over_cap"
    with pytest.raises(ResultConsistencyError, match="BUDGET_REPORT_MISMATCH"):
        validate_three_arm_result(arm_over)


@pytest.mark.parametrize(
    "decision,reason",
    [
        ("exploratory", "exploratory_split"),
        ("withheld", "usage_unreported"),
    ],
)
def test_semantic_result_verifier_keeps_confirm_decision(decision: str, reason: str) -> None:
    bundle = _bundle()
    _with_budget(bundle)
    report = _evaluate(bundle)
    comparison = cast(dict[str, Any], report["comparisons"])["candidate_vs_baseline"]
    comparison["decision"] = decision
    comparison["decision_reason"] = reason
    with pytest.raises(ResultConsistencyError, match="DECISION_REPORT_MISMATCH"):
        validate_three_arm_result(report)


def test_semantic_result_verifier_preserves_valid_budget_and_split_paths() -> None:
    reports = [_evaluate(_bundle())]

    capped = _bundle()
    _with_budget(capped)
    reports.append(_evaluate(capped))

    missing_control = deepcopy(capped)
    del missing_control[0]["cases"][0]["repeats"][0]["control"]
    reports.append(_evaluate(missing_control))

    exploratory = deepcopy(capped)
    exploratory[1]["stage"] = "held_in"
    exploratory[1]["split"] = "explore"
    reports.append(_evaluate(exploratory))

    control_over = deepcopy(capped)
    control = control_over[0]["cases"][0]["repeats"][0]["control"]
    control["attempts"][0]["duration_ms"] = 101
    control["budget_state"] = "reported_over_cap"
    reports.append(_evaluate(control_over))

    control_unknown = deepcopy(capped)
    control = control_unknown[0]["cases"][0]["repeats"][0]["control"]
    control["attempts"][0]["cost_usd"] = None
    control["attempts"][0]["cost_source"] = "unavailable"
    control["budget_state"] = "usage_unreported"
    control["unreported_attempts"]["cost_usd"] = 1
    reports.append(_evaluate(control_unknown))

    not_supported = deepcopy(capped)
    for case in not_supported[0]["cases"]:
        for repeat in case["repeats"]:
            repeat["candidate"]["outcome"]["value"] = 0
    reports.append(_evaluate(not_supported))

    no_control = deepcopy(capped)
    no_control[1]["planned_arms"] = ["baseline", "candidate"]
    no_control[1]["planned_slots"] = [
        item for item in no_control[1]["planned_slots"] if item["arm"] != "control"
    ]
    no_control[1]["control_rule"] = None
    del no_control[1]["arm_identities"]["control"]
    reports.append(_evaluate(no_control))

    for report in reports:
        validate_three_arm_result(report)


def test_semantic_result_verifier_recomputes_numeric_fields() -> None:
    bundle = _bundle()
    _with_budget(bundle)
    original = _evaluate(bundle)

    bad_rate = deepcopy(original)
    rate = cast(dict[str, dict[str, Any]], bad_rate["opposite_direction_error_rate"])["baseline"]
    rate["numerator"] = rate["denominator"] + 1
    with pytest.raises(ResultConsistencyError, match="RESULT_INVARIANT_MISMATCH"):
        validate_three_arm_result(bad_rate)

    bad_interval = deepcopy(original)
    comparison = cast(dict[str, dict[str, Any]], bad_interval["comparisons"])[
        "candidate_vs_baseline"
    ]
    comparison["interval_95"]["low"] = 0.8
    comparison["interval_95"]["high"] = 0.7
    with pytest.raises(ResultConsistencyError, match="RESULT_INVARIANT_MISMATCH"):
        validate_three_arm_result(bad_interval)

    bad_statistic = deepcopy(original)
    comparison = cast(dict[str, dict[str, Any]], bad_statistic["comparisons"])[
        "candidate_vs_baseline"
    ]
    comparison["statistical_decision"] = "not_supported"
    with pytest.raises(ResultConsistencyError, match="DECISION_REPORT_MISMATCH"):
        validate_three_arm_result(bad_statistic)


@pytest.mark.parametrize("retries,reservations", [(0, 1), (1, 1), (1, 2), (3, 3), (3, 4)])
def test_unattached_control_preserves_ab_and_withholds_bc(retries: int, reservations: int) -> None:
    bundle = _bundle()
    _with_budget(bundle)
    if retries != 1:
        bundle[1]["policy"]["max_infra_retries"] = retries
        for case in bundle[0]["cases"]:
            for repeat in case["repeats"]:
                for arm in ("baseline", "candidate", "control"):
                    repeat[arm]["history"]["max_infra_retries"] = retries
    slot = unattached_control(
        bundle[0], retries=retries, reservations=reservations, second_sequence=13
    )
    slot["budget_state"] = "usage_unreported"
    slot["unreported_attempts"] = {
        "duration_ms": reservations,
        "cost_usd": reservations,
    }
    report = _evaluate(bundle)
    comparisons = cast(dict[str, dict[str, object]], report["comparisons"])
    assert comparisons["candidate_vs_baseline"]["decision"] == "supported"
    assert comparisons["candidate_vs_control"]["state"] == "not_measured"
    assert comparisons["candidate_vs_control"]["reason"] == "primary_unavailable"
    assert comparisons["candidate_vs_control"]["effect"] is None
    budget = cast(dict[str, Any], report["budget"])
    assert budget["comparisons"]["candidate_vs_baseline"]["state"] == "reported_within_cap"
    assert budget["comparisons"]["candidate_vs_control"]["reason"] == "usage_unreported"
    control = next(
        row
        for row in budget["slots"]
        if row["case_id"] == "c01" and row["repeat_id"] == 0 and row["arm"] == "control"
    )
    assert control["state"] == "usage_unreported"
    assert control["missing_duration_attempts"] == reservations
    assert control["missing_cost_attempts"] == reservations


@pytest.mark.parametrize("excluded", [False, True])
def test_attached_unavailable_control_preserves_ab_and_withholds_bc(excluded: bool) -> None:
    bundle = _bundle()
    _with_budget(bundle)
    slot = bundle[0]["cases"][0]["repeats"][0]["control"]
    if excluded:
        bundle[1]["policy"]["invariant_mismatch"] = "exclude"
        slot["outcome"] = {"status": "missing", "reason": "unknown"}
        slot["observed_condition"] = "another-budget"
    else:
        slot["outcome"] = {"status": "missing", "reason": "verifier"}
        slot["outcome_origin"] = slot["history"]["outcome_origin"] = "not_evaluated"
        slot["history"]["terminal_state"] = "graded_missing"
    report = _evaluate(bundle)
    comparisons = cast(dict[str, dict[str, object]], report["comparisons"])
    assert comparisons["candidate_vs_baseline"]["decision"] == "supported"
    control = comparisons["candidate_vs_control"]
    assert (control["state"], control["decision"]) == ("not_measured", "withheld")
    assert control["reason"] == ("condition_mismatch" if excluded else "primary_unavailable")
    assert report["slot_issues"] == ({"control:condition_mismatch": 1} if excluded else {})
    budget = cast(dict[str, Any], report["budget"])
    assert budget["comparisons"]["candidate_vs_baseline"]["state"] == "reported_within_cap"


@pytest.mark.parametrize("retries", [-1, 4, 16])
def test_declared_retry_limit_above_three_is_rejected_without_slots(retries: int) -> None:
    bundle = _bundle()
    bundle[0]["cases"] = [{"case_id": "c01", "repeats": [{"repeat_id": 0}]}]
    assert _evaluate(bundle)["state"] == "not_measured"
    bundle[1]["policy"]["max_infra_retries"] = retries
    with pytest.raises(ThreeArmInputError, match="INVALID_RETRY_LIMIT"):
        _evaluate(bundle)


def _comparisons(report: dict[str, object]) -> dict[str, dict[str, object]]:
    return cast(dict[str, dict[str, object]], report["comparisons"])


def _rows(report: dict[str, object], arm: str) -> list[dict[str, object]]:
    slots = cast(list[dict[str, object]], cast(dict[str, object], report["budget"])["slots"])
    return [row for row in slots if row["arm"] == arm]


@pytest.mark.parametrize("arm", ARMS)
@pytest.mark.parametrize(
    ("terminal", "origin"),
    [
        ("graded_observed", GRADED),
        ("graded_missing", "not_evaluated"),
    ],
)
def test_excluded_slot_without_a_condition_keeps_the_other_comparison(
    arm: str, terminal: str, origin: str
) -> None:
    bundle = _bundle()
    _with_budget(bundle)
    bundle[1]["policy"]["invariant_mismatch"] = "exclude"
    reference = _evaluate(bundle)
    slot = bundle[0]["cases"][0]["repeats"][0][arm]
    slot["outcome"] = {"status": "missing", "reason": "unknown"}
    slot["observed_condition"] = None
    slot["history"]["terminal_state"] = terminal
    slot["outcome_origin"] = slot["history"]["outcome_origin"] = origin
    report = _evaluate(bundle)
    validate_three_arm_result(report)
    assert report["slot_issues"] == {f"{arm}:condition_unreported": 1}
    for name, pair in (
        ("candidate_vs_baseline", ("baseline", "candidate")),
        ("candidate_vs_control", ("control", "candidate")),
    ):
        comparison = _comparisons(report)[name]
        if arm not in pair:
            assert comparison == _comparisons(reference)[name]
            assert _budget_claim(report, name) == _budget_claim(reference, name)
            continue
        assert (comparison["state"], comparison["decision"]) == ("not_measured", "withheld")
        assert comparison["reason"] == comparison["decision_reason"] == "condition_unreported"
        counts = cast(dict[str, int], comparison["counts"])
        assert (counts["planned_cases"], counts["complete_cases"]) == (2, 1)
    for other in ARMS:
        if other != arm:
            assert _rows(report, other) == _rows(reference, other)
            for metric in (
                "unnecessary_action_rate",
                "opposite_direction_error_rate",
                "repeat_agreement",
            ):
                rates = cast(dict[str, object], report[metric])
                assert rates[other] == cast(dict[str, object], reference[metric])[other]


@pytest.mark.parametrize("value", [0, 1])
def test_result_without_a_condition_is_rejected_under_exclusion(value: int) -> None:
    bundle = _bundle()
    slot = bundle[0]["cases"][0]["repeats"][0]["control"]
    slot["outcome"]["value"] = value
    slot["observed_condition"] = None
    for rule in (None, "record"):
        if rule is not None:
            bundle[1]["policy"]["invariant_mismatch"] = rule
        assert _evaluate(bundle)["slot_issues"] == {"control:condition_unreported": 1}
    bundle[1]["policy"]["invariant_mismatch"] = "exclude"
    with pytest.raises(ThreeArmInputError, match="OUTCOME_HISTORY_INCONSISTENT"):
        _evaluate(bundle)


@pytest.mark.parametrize("rule", [None, "", "ignore", True, ["exclude"]])
def test_unknown_mismatch_rule_is_rejected(rule: object) -> None:
    bundle = _bundle()
    bundle[1]["policy"]["invariant_mismatch"] = rule
    with pytest.raises(ThreeArmInputError, match="INVALID_DECLARED_MISMATCH_RULE"):
        _evaluate(bundle)


def _other_condition(slot: dict[str, Any]) -> None:
    slot["observed_condition"] = "other-budget"


def _no_condition(slot: dict[str, Any]) -> None:
    slot["observed_condition"] = None


def _other_declaration(slot: dict[str, Any]) -> None:
    slot["condition_digest"] = "d" * 64


CONDITION_PROBLEMS: tuple[tuple[Callable[[dict[str, Any]], None], str], ...] = (
    (_other_condition, "condition_mismatch"),
    (_no_condition, "condition_unreported"),
    (_other_declaration, "condition_mismatch"),
)


@pytest.mark.parametrize("arm", ARMS)
@pytest.mark.parametrize("repeat", [0, 1])
@pytest.mark.parametrize(("change", "issue"), CONDITION_PROBLEMS)
def test_condition_problem_drops_the_outcome_and_keeps_the_usage(
    arm: str, repeat: int, change: Callable[[dict[str, Any]], None], issue: str
) -> None:
    bundle = _bundle()
    _with_budget(bundle)
    reference = _evaluate(bundle)
    change(bundle[0]["cases"][0]["repeats"][repeat][arm])
    report = _evaluate(bundle)
    validate_three_arm_result(report)
    assert report["budget"] == reference["budget"]
    assert report["slot_issues"] == {f"{arm}:{issue}": 1}
    agreement = cast(dict[str, dict[str, int]], report["repeat_agreement"])
    assert agreement[arm] == {"agree": 1, "observed_pairs": 1}
    for name, comparison in _comparisons(report).items():
        if repeat == 0 and arm in COMPARISON_ARMS[name]:
            assert comparison["state"] == "not_measured"
            assert (comparison["decision"], comparison["decision_reason"]) == ("withheld", issue)
        else:
            assert comparison == _comparisons(reference)[name]
            assert (comparison["decision"], comparison["decision_reason"]) == ("supported", None)


@pytest.mark.parametrize("repeat", [0, 1])
@pytest.mark.parametrize(("change", "issue"), CONDITION_PROBLEMS)
def test_condition_problem_keeps_the_excess_and_checks_the_claimed_state(
    repeat: int, change: Callable[[dict[str, Any]], None], issue: str
) -> None:
    bundle = _bundle()
    _with_budget(bundle)
    slot = bundle[0]["cases"][0]["repeats"][repeat]["control"]
    change(slot)
    slot["attempts"][0]["duration_ms"] = 101
    with pytest.raises(ThreeArmInputError, match="BUDGET_STATE_MISMATCH"):
        _evaluate(bundle)
    slot["budget_state"] = "reported_over_cap"
    report = _evaluate(bundle)
    validate_three_arm_result(report)
    assert report["slot_issues"] == {f"control:{issue}": 1}
    budget = cast(dict[str, dict[str, dict[str, object]]], report["budget"])
    assert budget["arms"]["control"]["states"] == {"reported_over_cap": 1, "reported_within_cap": 3}
    assert _budget_claim(report, "candidate_vs_control")["reason"] == "reported_over_cap"
    assert _comparisons(report)["candidate_vs_control"]["decision_reason"] == (
        issue if repeat == 0 else "reported_over_cap"
    )
    for name, code in (
        ("unreported_attempts", "BUDGET_METADATA_INCOMPLETE"),
        ("actual_compliance", "BUDGET_METADATA_REQUIRED"),
        ("budget_state", "BUDGET_STATE_REQUIRED"),
    ):
        del slot[name]
        with pytest.raises(ThreeArmInputError, match=code):
            _evaluate(bundle)


def _transcribe(bundle: tuple[dict[str, Any], ...]) -> None:
    """Declare copied judgments and give each graded slot the matching origin."""
    bundle[1]["verifier_profile"] = COPIED_PROFILE
    for case in bundle[0]["cases"]:
        for repeat in case["repeats"]:
            for arm in ARMS:
                slot = repeat[arm]
                slot["outcome_origin"] = slot["history"]["outcome_origin"] = TRANSCRIBED


def _ungrade(slot: dict[str, Any]) -> None:
    slot["outcome"] = {"status": "missing", "reason": "verifier"}
    slot["outcome_origin"] = slot["history"]["outcome_origin"] = "not_evaluated"
    slot["history"]["terminal_state"] = "graded_missing"


def test_transcribed_judgment_withholds_only_the_conclusion() -> None:
    bundle = _bundle()
    _with_budget(bundle)
    reference = _evaluate(bundle)
    _transcribe(bundle)
    report = _evaluate(bundle)
    validate_three_arm_result(report)
    assert report["slot_issues"] == {f"{arm}:{TRANSCRIBED}": 4 for arm in ARMS}
    for name, comparison in _comparisons(report).items():
        expected = dict(_comparisons(reference)[name])
        assert expected["decision"] == expected["statistical_decision"] == "supported"
        expected.update(decision="withheld", decision_reason=TRANSCRIBED)
        assert comparison == expected
    unchanged = report.keys() - {"slot_issues", "comparisons"}
    assert {key: report[key] for key in unchanged} == {key: reference[key] for key in unchanged}


def test_transcribed_judgments_in_two_arms_leave_an_ungraded_control_unmeasured() -> None:
    bundle = _bundle()
    _with_budget(bundle)
    _transcribe(bundle)
    for case in bundle[0]["cases"]:
        for repeat in case["repeats"]:
            _ungrade(repeat["control"])
    report = _evaluate(bundle)
    validate_three_arm_result(report)
    assert report["slot_issues"] == {
        f"baseline:{TRANSCRIBED}": 4,
        f"candidate:{TRANSCRIBED}": 4,
    }
    comparisons = _comparisons(report)
    assert comparisons["candidate_vs_baseline"]["effect"] == 1
    assert comparisons["candidate_vs_baseline"]["decision_reason"] == TRANSCRIBED
    assert comparisons["candidate_vs_control"]["decision_reason"] == "primary_unavailable"


def test_excluded_transcribed_slot_keeps_both_reasons() -> None:
    bundle = _bundle()
    _with_budget(bundle)
    _transcribe(bundle)
    bundle[1]["policy"]["invariant_mismatch"] = "exclude"
    slot = bundle[0]["cases"][0]["repeats"][0]["control"]
    slot["outcome"] = {"status": "missing", "reason": "unknown"}
    slot["observed_condition"] = None
    report = _evaluate(bundle)
    validate_three_arm_result(report)
    assert report["slot_issues"] == {
        f"baseline:{TRANSCRIBED}": 4,
        f"candidate:{TRANSCRIBED}": 4,
        "control:condition_unreported": 1,
        f"control:{TRANSCRIBED}": 4,
    }
    comparisons = _comparisons(report)
    assert comparisons["candidate_vs_baseline"]["decision_reason"] == TRANSCRIBED
    assert comparisons["candidate_vs_control"]["decision_reason"] == "condition_unreported"


@pytest.mark.parametrize("arm", ARMS)
@pytest.mark.parametrize("copied", [False, True])
def test_graded_origin_outside_the_declared_profile_rejects_the_exchange(
    arm: str, copied: bool
) -> None:
    bundle = _bundle()
    _with_budget(bundle)
    if copied:
        _transcribe(bundle)
    _evaluate(bundle)
    slot = bundle[0]["cases"][1]["repeats"][0][arm]
    slot["outcome_origin"] = slot["history"]["outcome_origin"] = GRADED if copied else TRANSCRIBED
    with pytest.raises(ThreeArmInputError, match="VERIFIER_PROFILE_MISMATCH"):
        _evaluate(bundle)


def test_copied_profile_cannot_claim_recomputed_judgments() -> None:
    bundle = _bundle()
    _with_budget(bundle)
    for comparison in _comparisons(_evaluate(bundle)).values():
        assert comparison["decision"] == "supported"
    bundle[1]["verifier_profile"] = COPIED_PROFILE
    with pytest.raises(ThreeArmInputError, match="VERIFIER_PROFILE_MISMATCH"):
        _evaluate(bundle)


@pytest.mark.parametrize(
    ("arm", "affected"),
    [
        ("baseline", {"candidate_vs_baseline"}),
        ("control", {"candidate_vs_control"}),
        ("candidate", {"candidate_vs_baseline", "candidate_vs_control"}),
    ],
)
def test_transcribed_arm_affects_only_its_own_comparisons(arm: str, affected: set[str]) -> None:
    for count, expected in ((0, set[str]()), (1, affected)):
        issues = {f"{arm}:{TRANSCRIBED}": count}
        names = ("candidate_vs_baseline", "candidate_vs_control")
        assert {name for name in names if uses_transcribed_judgment(name, issues)} == expected


def test_transcribed_reason_precedes_budget_and_follows_unmeasured_and_exploratory() -> None:
    uncapped = _bundle()
    _transcribe(uncapped)
    report = _evaluate(uncapped)
    validate_three_arm_result(report)
    for name, comparison in _comparisons(report).items():
        assert comparison["decision_reason"] == TRANSCRIBED
        assert _budget_claim(report, name)["reason"] == "cap_absent"

    exploratory = _bundle()
    _transcribe(exploratory)
    exploratory[1].update(stage="held_in", split="explore")
    report = _evaluate(exploratory)
    validate_three_arm_result(report)
    for comparison in _comparisons(report).values():
        assert (comparison["decision"], comparison["decision_reason"]) == (
            "exploratory",
            "exploratory_split",
        )
    assert report["slot_issues"] == {f"{arm}:{TRANSCRIBED}": 4 for arm in ARMS}

    unmeasured = _bundle()
    _transcribe(unmeasured)
    del unmeasured[0]["cases"][0]["repeats"][0]["control"]
    report = _evaluate(unmeasured)
    validate_three_arm_result(report)
    control = _comparisons(report)["candidate_vs_control"]
    assert control["reason"] == control["decision_reason"] == "missing_planned_slot"


@pytest.mark.parametrize(
    ("decision", "reason"), [("supported", None), ("withheld", "cap_absent"), ("withheld", None)]
)
def test_semantic_result_verifier_keeps_the_transcribed_withholding(
    decision: str, reason: str | None
) -> None:
    bundle = _bundle()
    _with_budget(bundle)
    _transcribe(bundle)
    report = _evaluate(bundle)
    _comparisons(report)["candidate_vs_control"].update(decision=decision, decision_reason=reason)
    with pytest.raises(ResultConsistencyError, match="DECISION_REPORT_MISMATCH"):
        validate_three_arm_result(report)


@pytest.mark.parametrize(
    ("durations", "state", "total"),
    [
        ((10.5,), "reported_within_cap", "10.5"),
        ((0.1, 0.2), "reported_within_cap", "0.3"),
        ((32.1, 32.2, 35.7), "reported_within_cap", "100"),
        ((99.9, 0.10000000000000002), "reported_over_cap", "100.00000000000000002"),
    ],
)
def test_fractional_durations_reach_the_budget_claim(
    durations: tuple[float, ...], state: str, total: str
) -> None:
    bundle = _bundle()
    _with_budget(bundle)
    bundle[1]["policy"]["max_infra_retries"] = 3
    for case in bundle[0]["cases"]:
        for repeat in case["repeats"]:
            for arm in ARMS:
                repeat[arm]["history"]["max_infra_retries"] = 3
    slot = bundle[0]["cases"][0]["repeats"][0]["control"]
    final = slot["attempts"][0]
    slot["attempts"] = [
        {
            **final,
            "attempt_index": index,
            "reservation_sequence": 13 + index,
            "retry_reason": "runner_crashed" if index else None,
            "attachment_sha256": final["attachment_sha256"]
            if index == len(durations) - 1
            else None,
            "duration_ms": duration,
        }
        for index, duration in enumerate(durations)
    ]
    slot["history"]["reservation_count"] = len(durations)
    slot["budget_state"] = state
    report = _evaluate(bundle)
    validate_three_arm_result(report)
    row = next(
        row for row in _rows(report, "control") if (row["case_id"], row["repeat_id"]) == ("c01", 0)
    )
    assert (row["state"], row["duration_ms_total"], row["known_duration_ms"]) == (
        state,
        total,
        total,
    )
    assert _comparisons(report)["candidate_vs_control"]["decision"] == (
        "supported" if state == "reported_within_cap" else "withheld"
    )


@pytest.mark.parametrize("minimum", [0, 0.0])
def test_whole_zero_minimum_difference_reaches_the_report(minimum: float) -> None:
    bundle = _bundle()
    _with_budget(bundle)
    bundle[1]["minimum_difference"] = minimum
    report = _evaluate(bundle)
    validate_three_arm_result(report)
    assert report["minimum_difference"] == 0
    for comparison in _comparisons(report).values():
        assert comparison["decision"] == "supported"


@pytest.mark.parametrize("minimum", [True, False, 1, -1, "0", None, 10**400])
def test_other_minimum_difference_values_are_rejected(minimum: object) -> None:
    bundle = _bundle()
    bundle[1]["minimum_difference"] = minimum
    with pytest.raises(ThreeArmInputError, match="INVALID_MINIMUM_DIFFERENCE"):
        _evaluate(bundle)


@pytest.mark.parametrize(("first", "second"), [ARMS[:2], ARMS[1:], ("baseline", "control")])
@pytest.mark.parametrize("kind", ["opaque_label", "git_commit"])
def test_two_arms_with_one_identity_value_are_rejected(first: str, second: str, kind: str) -> None:
    bundle = _bundle()
    identities = bundle[1]["arm_identities"]
    identities[second] = {"kind": kind, "value": identities[first]["value"]}
    with pytest.raises(ThreeArmInputError, match="INVALID_ARM_IDENTITIES"):
        _evaluate(bundle)
    identities[second]["value"] += "-2"
    _evaluate(bundle)


@pytest.mark.parametrize("name", ["", "x", "other_profile_v1", "operator_json_stdio_v1x", None, []])
def test_unknown_verifier_profile_is_rejected(name: object) -> None:
    bundle = _bundle()
    _transcribe(bundle)
    _evaluate(bundle)
    bundle[1]["verifier_profile"] = name
    with pytest.raises(ThreeArmInputError, match="INVALID_VERIFIER_PROFILE"):
        _evaluate(bundle)
