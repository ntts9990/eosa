from __future__ import annotations

from itertools import product
from typing import Any, cast

import pytest
from test_statistics_case_groups import IDENTITY, groups_document, paired_input

from eosa.instrument.evidence.common_paired import (
    CommonPairedError,
    evaluate_common_paired,
    parse_common_input,
)
from eosa.instrument.evidence.statistics_case_groups import bind_case_groups
from eosa.instrument.evidence.statistics_cluster_paired import (
    compute_cluster_paired,
    parse_cluster_policy,
)


def policy_document() -> dict[str, Any]:
    return {
        "schema": "paired_binary_cluster_policy.v1",
        "method": "paired_cluster_ratio_percentile_sign_flip.v1",
        "alpha": 0.05,
        "cluster_order": "utf8_bytewise_ascending",
        "independent_clusters": True,
        "cluster_sign_flip_invariance": True,
        "fixed_sample": True,
        "pre_outcome_uniform_sampling": True,
        "bootstrap_replicates": 64,
        "bootstrap_indices": [[0, 0], [0, 1], [1, 0], [1, 1]] * 16,
        "max_work": 1000,
    }


def _evaluate(
    input_doc: dict[str, Any], sidecar: dict[str, Any], policy: dict[str, Any]
) -> dict[str, object]:
    data = parse_common_input(input_doc)
    groups = bind_case_groups(sidecar, data, IDENTITY)
    return compute_cluster_paired(groups, parse_cluster_policy(policy, len(groups.clusters)))


def test_unbalanced_clusters_resample_totals_and_flip_group_sums() -> None:
    report = _evaluate(paired_input(), groups_document(), policy_document())
    assert report["effect"] == pytest.approx(1 / 3)
    assert report["cluster_sizes"] == {"min": 1, "max": 2}
    assert report["interval"] == {"nominal_level": 0.95, "low": -1.0, "high": 1.0, "replicates": 64}
    assert report["test"] == {
        "mode": "exact", "total": 4, "extreme": 4, "p_value": 1.0, "smallest_reachable_p": 0.5,
        "monte_carlo_resolution_floor": None,
    }
    assert "registration_time_not_verified" in cast(list[str], report["limitations"])


def test_independence_and_sign_flip_invariance_are_distinct() -> None:
    policy = policy_document()
    policy["cluster_sign_flip_invariance"] = False
    result = _evaluate(paired_input(), groups_document(), policy)
    assert result["interval"] is not None
    assert result["test"] is None
    assert result["test_reason"] == "cluster_sign_flip_invariance_unasserted"
    policy["independent_clusters"] = False
    result = _evaluate(paired_input(), groups_document(), policy)
    assert result["effect"] == pytest.approx(1 / 3)
    assert result["interval"] is None and result["reason"] == "independent_clusters_unasserted"


def test_missing_pair_preserves_denominator_and_withholds_inference() -> None:
    document = paired_input()
    document["cases"][1]["candidate"] = {"status": "missing", "reason": "abstained"}
    report = _evaluate(document, groups_document(), policy_document())
    assert report["counts"] == {
        "planned_cases": 3, "complete_cases": 2, "unavailable_slots": 1,
        "clusters": 2, "additional_repeat_slots_excluded": 0,
    }
    assert report["state"] == "not_measured" and report["reason"] == "primary_unavailable"
    assert report["effect"] is report["interval"] is report["test"] is None


def test_case_width_matrix_refused_for_two_clusters() -> None:
    policy = policy_document()
    policy["bootstrap_indices"] = [[0, 1, 1]] * 64
    with pytest.raises(CommonPairedError, match="BOOTSTRAP_ROW_LENGTH_NOT_CLUSTER_COUNT"):
        _evaluate(paired_input(), groups_document(), policy)


def test_single_cluster_retains_effect_without_inference() -> None:
    groups = groups_document()
    groups["clusters"] = [{"group_id": "single", "case_ids": ["a", "b", "z"]}]
    policy = policy_document()
    policy["bootstrap_indices"] = [[0]] * 64
    report = _evaluate(paired_input(), groups, policy)
    assert report["effect"] == pytest.approx(1 / 3)
    assert report["interval"] is report["test"] is None
    assert report["reason"] == "no_between_cluster_resampling"



def test_each_draw_weights_sampled_cases_and_matches_singleton_case_method() -> None:
    policy = policy_document()
    policy["bootstrap_indices"] = [[0, 1]] * 64
    grouped = _evaluate(paired_input(), groups_document(), policy)
    interval = cast(dict[str, object], grouped["interval"])
    assert interval["low"] == interval["high"] == pytest.approx(1 / 3)

    document = paired_input()
    groups = groups_document()
    groups["clusters"] = [
        {"group_id": row["case_id"], "case_ids": [row["case_id"]]} for row in document["cases"]
    ]
    policy["bootstrap_indices"] = [[0, 1, 2], [0, 0, 1], [2, 2, 2], [0, 2, 2]] * 16
    reference_policy = {
        "schema": "goppi_eosa.paired_binary_common_policy.v1",
        "method": "paired_case_mean_percentile_sign_flip.v1",
        "alpha": 0.05,
        "case_order": "utf8_bytewise_ascending",
        "independent_units": True,
        "sign_flip_invariance": True,
        "fixed_sample": True,
        "pre_outcome_uniform_sampling": True,
        "bootstrap_replicates": 64,
        "bootstrap_indices": policy["bootstrap_indices"],
        "max_work": 1000,
    }
    reference = evaluate_common_paired(document, reference_policy)
    grouped = _evaluate(document, groups, policy)
    assert grouped["effect"] == reference["effect"]
    for key, fields in (("interval", ("low", "high")), ("test", ("p_value", "extreme", "total"))):
        grouped_block = cast(dict[str, object], grouped[key])
        reference_block = cast(dict[str, object], reference[key])
        assert [grouped_block[field] for field in fields] == [
            reference_block[field] for field in fields
        ]



def test_degenerate_monte_carlo_test_reports_resolution_separately() -> None:
    document = paired_input()
    cluster_count = 13
    document["cases"] = [
        {
            "case_id": f"case-{i:02}",
            "baseline": {"status": "observed", "value": 0},
            "candidate": {"status": "observed", "value": int(i == 0)},
        }
        for i in range(cluster_count)
    ]
    groups = groups_document()
    del groups["strata"]
    groups["clusters"] = [
        {"group_id": row["case_id"], "case_ids": [row["case_id"]]} for row in document["cases"]
    ]
    policy = policy_document()
    policy["bootstrap_indices"] = [list(range(cluster_count))] * 64
    policy["sign_flip_iterations"] = 64
    policy["sign_vectors"] = [[1] * cluster_count] * 64
    policy["max_work"] = 4096
    report = _evaluate(document, groups, policy)
    result = cast(dict[str, object], report["test"])
    assert result["p_value"] == 1
    assert result["smallest_reachable_p"] is None
    assert result["monte_carlo_resolution_floor"] == pytest.approx(1 / 65)


def test_a_grouped_result_lists_every_reason_of_the_interval_and_the_test() -> None:
    names = (
        ("independent_clusters", "independent_clusters_unasserted"),
        ("fixed_sample", "fixed_sample_unasserted"),
        ("pre_outcome_uniform_sampling", "pre_outcome_uniform_sampling_unasserted"),
    )
    for blank, flip, broken in product(
        (False, True), (False, True), product((False, True), repeat=len(names))
    ):
        document, policy = paired_input(), policy_document()
        if blank:
            document["cases"][1]["candidate"] = {"status": "missing", "reason": "abstained"}
        policy["cluster_sign_flip_invariance"] = not flip
        policy |= {name: not gone for (name, _), gone in zip(names, broken, strict=True)}
        interval = [
            *(["primary_unavailable"] if blank else []),
            *(reason for (_, reason), gone in zip(names, broken, strict=True) if gone),
        ]
        test = [*interval, *(["cluster_sign_flip_invariance_unasserted"] if flip else [])]
        result = _evaluate(document, groups_document(), policy)
        assert (result["reason"], result["test_reason"]) == (
            interval[0] if interval else None, test[0] if test else None
        )
        assert (result["interval"] is None, result["test"] is None) == (
            bool(interval), bool(test)
        )
        if len(test) > 1:
            assert result["schema"] == "paired_binary_cluster_result.v2"
            assert (result["reasons"], result["test_reasons"]) == (interval, test)
        else:
            assert result["schema"] == "paired_binary_cluster_result.v1"
            assert not result.keys() & {"reasons", "test_reasons"}
