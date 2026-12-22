from __future__ import annotations

from typing import cast

import pytest

from eosa.instrument.evidence.common_paired import (
    ArmValue,
    generate_common_policy,
    parse_common_input,
)
from eosa.instrument.evidence.statistics_case_groups import bind_case_groups
from eosa.instrument.evidence.statistics_cluster_paired import parse_cluster_policy
from eosa.instrument.evidence.three_arm_comparison import compare_three_arms

IDENTITY = "sha256:" + "a" * 64
BASELINE_SUCCESSES = 72
CANDIDATE_SUCCESSES = 85
CONTROL_SUCCESSES = 84
CASE_COUNT = 100


def _family(
    baseline: list[int],
    candidate: list[int],
    control: list[int] | None,
    *,
    missing_control: int | None = None,
    minimum: float = 0.03,
) -> dict[str, object]:
    count = len(baseline)
    assert count == len(candidate) and (control is None or count == len(control))
    cases = [
        {
            "case_id": f"case-{i:03}",
            "baseline": {"status": "observed", "value": baseline[i]},
            "candidate": {"status": "observed", "value": candidate[i]},
        }
        for i in range(count)
    ]
    data = parse_common_input(
        {
            "schema": "goppi_eosa.paired_binary_common_input.v1",
            "stage": "held_out",
            "split": "confirm",
            "primary_repeat_index": 0,
            "additional_repeat_slots_excluded": 0,
            "cases": cases,
        }
    )
    groups = bind_case_groups(
        {
            "schema": "statistics_case_groups.v1",
            "input_identity": IDENTITY,
            "cluster_unit": "operator_declared",
            "clusters": [
                {
                    "group_id": f"group-{group:02}",
                    "case_ids": [f"case-{i:03}" for i in range(group, count, 10)],
                }
                for group in range(10)
            ],
        },
        data,
        IDENTITY,
    )
    generated = generate_common_policy(
        10,
        bytes.fromhex("01" * 32),
        replicates=100,
        asserted_assumptions=frozenset(
            {"independent_units", "fixed_sample", "pre_outcome_uniform_sampling"}
        ),
    )
    generated["schema"] = "paired_binary_cluster_policy.v1"
    generated["method"] = "paired_cluster_ratio_percentile_sign_flip.v1"
    generated["cluster_order"] = generated.pop("case_order")
    generated["independent_clusters"] = generated.pop("independent_units")
    generated["cluster_sign_flip_invariance"] = generated.pop("sign_flip_invariance")
    policy = parse_cluster_policy(generated, 10)
    controls = (
        None
        if control is None
        else {
            f"case-{i:03}": (
                ArmValue("missing", None, "unknown")
                if i == missing_control
                else ArmValue("observed", value, None)
            )
            for i, value in enumerate(control)
        }
    )
    return compare_three_arms(groups, policy, controls, minimum_difference=minimum)


def _comparison(result: dict[str, object], name: str) -> dict[str, object]:
    return cast(dict[str, object], cast(dict[str, object], result["comparisons"])[name])


def test_synthetic_72_85_84_reports_effects_without_control_superiority() -> None:
    report = _family(
        [int(i < BASELINE_SUCCESSES) for i in range(100)],
        [int(i < CANDIDATE_SUCCESSES) for i in range(100)],
        [int(i < CONTROL_SUCCESSES) for i in range(100)],
    )
    ba = _comparison(report, "candidate_vs_baseline")
    bc = _comparison(report, "candidate_vs_control")
    assert ba["effect"] == pytest.approx(0.13)
    assert bc["effect"] == pytest.approx(0.01)
    assert bc["decision"] == "not_supported"
    assert bc["equivalent"] is False
    assert report["multiplicity"] == "bonferroni_two_comparisons"


def test_real_gain_and_control_regression_have_distinct_decisions() -> None:
    gain = _family([0] * 100, [1] * 100, [0] * 100)
    assert _comparison(gain, "candidate_vs_control")["decision"] == "supported"
    regression = _family([0] * 100, [0] * 100, [1] * 100)
    assert _comparison(regression, "candidate_vs_control")["effect"] == -1
    assert _comparison(regression, "candidate_vs_control")["decision"] == "not_supported"


def test_aa_cannot_claim_improvement_and_missing_control_preserves_ab() -> None:
    aa = _family([int(i % 2 == 0) for i in range(100)], [int(i % 2 == 0) for i in range(100)], None)
    assert _comparison(aa, "candidate_vs_baseline")["decision"] == "not_supported"
    assert _comparison(aa, "candidate_vs_control")["state"] == "not_planned"
    missing = _family([0] * 100, [1] * 100, [0] * 100, missing_control=0)
    assert _comparison(missing, "candidate_vs_baseline")["decision"] == "supported"
    assert _comparison(missing, "candidate_vs_control")["state"] == "not_measured"
    assert _comparison(missing, "candidate_vs_control")["reason"] == "primary_unavailable"


def test_repeatedly_wrong_population_is_not_an_improvement() -> None:
    report = _family([0] * 100, [0] * 100, [0] * 100)
    for name in ("candidate_vs_baseline", "candidate_vs_control"):
        comparison = _comparison(report, name)
        assert comparison["both_wrong"] == CASE_COUNT
        assert comparison["effect"] == 0
        assert comparison["decision"] == "not_supported"


@pytest.mark.parametrize("minimum", [0, 0.0])
def test_minimum_difference_accepts_a_whole_zero(minimum: float) -> None:
    gain = _family([0] * 100, [1] * 100, [0] * 100, minimum=minimum)
    same = _family([0] * 100, [0] * 100, [0] * 100, minimum=minimum)
    for name in ("candidate_vs_baseline", "candidate_vs_control"):
        assert _comparison(gain, name)["decision"] == "supported"
        assert _comparison(same, name)["decision"] == "not_supported"


@pytest.mark.parametrize("minimum", [True, False, 1, -1, 1.0, float("nan"), "0", None])
def test_minimum_difference_rejects_other_values(minimum: object) -> None:
    with pytest.raises(ValueError, match="INVALID_MINIMUM_DIFFERENCE"):
        _family([0] * 100, [1] * 100, None, minimum=cast(float, minimum))
