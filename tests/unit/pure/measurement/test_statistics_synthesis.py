"""Conclusion rule boundaries for the statistics synthesis."""

from __future__ import annotations

import ast
import sys
from pathlib import Path

import pytest
from _repo_paths import repo_root
from test_paired_decision import exact_upper

from eosa.instrument.evidence.statistics_synthesis import (
    REJECT_REASONS,
    REVIEW_REASONS,
    MethodView,
    StatisticsLedgerError,
    compare_versions_finding,
    parse_policy,
    violation_rate_finding,
)

ROOT = repo_root(Path(__file__).resolve())
MARGIN = 0.1
NO_CODES: list[str] = []
HARM = ("harm_established", ["HARM_PAIRED_DIFFERENCE_BELOW_MARGIN"])
CROSSES = ("undetermined", ["INTERVAL_CROSSES_MARGIN"])
FEW = ("undetermined", ["INSUFFICIENT_INDEPENDENT_UNITS"])
NOT_SUPPLIED = MethodView("not_measured", None, "result_not_supplied", None)
REFUSED = MethodView("refused", None, None, None)


def _paired(planned: int, improved: int, regressed: int) -> MethodView:
    # The descriptive interval always contradicts the counts, so a rule that reads it fails.
    end = 1.0 if regressed > improved else -1.0
    return MethodView("recorded", "measured", None, {
        "interval_low": end, "interval_high": end,
        "planned_cases": planned, "fail_pass_cases": improved, "pass_fail_cases": regressed,
    })


def _bounds(lower: float, upper: float) -> MethodView:
    return MethodView("recorded", "bounded", None, {"lower": lower, "upper": upper})


def _rare(
    observed: int, worst: int, *, reason: str | None = None, arm: str = "candidate",
    planned: int = 6,
) -> MethodView:
    values: dict[str, object] = {
        "arm": arm, "observed_violations": observed, "worst_case_violations": worst,
        "planned_opportunities": planned,
    }
    return MethodView("recorded", "measured", reason, values)


def test_no_rule_can_produce_an_approval() -> None:
    codes = REJECT_REASONS + REVIEW_REASONS
    assert not any("APPROV" in code or "ACCEPT" in code or "PASS" in code for code in codes)


@pytest.mark.parametrize(
    "paired,bounds,expected",
    (
        (_paired(12, 0, 12), _bounds(-1, -1), HARM),
        (_paired(42, 0, 0), _bounds(0, 0), ("no_harm_found", NO_CODES)),
        (_paired(41, 0, 0), _bounds(0, 0), CROSSES),
        (_paired(20, 0, 8), _bounds(-0.4, -0.4), CROSSES),
        (_paired(7, 0, 7), _bounds(-1, -1), FEW),
        # One code for one cause, and a needed method that is absent gives no finding.
        (_paired(12, 0, 12), None, ("undetermined", ["METHOD_NOT_MEASURED"])),
        (_paired(42, 0, 0), NOT_SUPPLIED, ("undetermined", ["METHOD_NOT_MEASURED"])),
        (NOT_SUPPLIED, NOT_SUPPLIED, ("undetermined", ["METHOD_NOT_MEASURED"])),
        (_paired(12, 0, 12), REFUSED, ("undetermined", ["PRECONDITION_FAILED"])),
        (
            REFUSED, NOT_SUPPLIED,
            ("undetermined", ["PRECONDITION_FAILED", "METHOD_NOT_MEASURED"]),
        ),
        (
            MethodView("recorded", "not_measured", "fixed_sample_unasserted", None),
            _bounds(-0.4, -0.3),
            ("undetermined", ["PRECONDITION_FAILED"]),
        ),
        (
            MethodView("recorded", "not_measured", "primary_unavailable", None),
            _bounds(0.0, 0.2),
            ("undetermined", ["METHOD_NOT_MEASURED"]),
        ),
        (
            MethodView("recorded", "not_measured", "primary_unavailable", None),
            _bounds(-0.2, 0.2),
            ("undetermined", ["METHOD_NOT_MEASURED", "MISSINGNESS_CAN_FLIP"]),
        ),
    ),
)
def test_compare_versions_rule(
    paired: MethodView, bounds: MethodView | None, expected: tuple[str, list[str]]
) -> None:
    finding, codes, interval = compare_versions_finding(MARGIN, paired, bounds, exact_upper)
    assert (finding, codes) == expected
    usable = bounds is not None and bounds.result_state == "bounded"
    assert (interval is not None) == (usable and paired.result_state == "measured")


def test_compare_versions_without_margin_registers_no_criterion() -> None:
    assert compare_versions_finding(None, _paired(12, 0, 12), _bounds(-1, -1), exact_upper) == (
        "no_criterion",
        ["NO_CRITERION_REGISTERED"],
        None,
    )


@pytest.mark.parametrize(
    "rare,expected",
    (
        (_rare(1, 1), ("limit_exceeded", ["VIOLATIONS_ABOVE_LIMIT"])),
        (_rare(0, 0), ("limit_not_exceeded", NO_CODES)),
        (_rare(0, 2), ("undetermined", ["MISSINGNESS_CAN_FLIP"])),
        (
            _rare(3, 3, reason="independent_units_unasserted"),
            ("undetermined", ["PRECONDITION_FAILED"]),
        ),
        (
            _rare(1, 2, reason="unavailable_opportunities"),
            ("limit_exceeded", ["VIOLATIONS_ABOVE_LIMIT"]),
        ),
        (_rare(3, 3, arm="baseline"), ("undetermined", ["VIOLATION_ARM_NOT_CANDIDATE"])),
        (_rare(0, 0, arm="baseline"), ("undetermined", ["VIOLATION_ARM_NOT_CANDIDATE"])),
        (None, ("undetermined", ["METHOD_NOT_MEASURED"])),
    ),
)
def test_violation_rate_rule(rare: MethodView | None, expected: tuple[str, list[str]]) -> None:
    assert violation_rate_finding(0, rare) == expected


def test_a_limit_that_cannot_be_exceeded_changes_no_rejection() -> None:
    """Compare each small cohort and limit with the rule that knows no such limit."""
    empty = ("undetermined", ["LIMIT_CANNOT_BE_EXCEEDED"])
    for planned in range(1, 7):
        for observed in range(planned + 1):
            for worst in range(observed, planned + 1):
                for limit in range(planned + 3):
                    finding = violation_rate_finding(
                        limit, _rare(observed, worst, planned=planned)
                    )
                    assert (finding[0] == "limit_exceeded") == (observed > limit)
                    assert (finding == empty) == (limit >= planned)
                    assert (finding[0] == "limit_not_exceeded") == (worst <= limit < planned)


@pytest.mark.parametrize(
    "document",
    (
        {"schema": "other", "compare_versions": None, "violation_rate": None},
        {
            "schema": "statistics_synthesis_policy.v1",
            "compare_versions": {"harm_margin": 1},
            "violation_rate": None,
        },
        {
            "schema": "statistics_synthesis_policy.v1",
            "compare_versions": None,
            "violation_rate": {"max_violations": -1},
        },
    ),
)
def test_invalid_policy_is_refused(document: dict[str, object]) -> None:
    with pytest.raises(StatisticsLedgerError):
        parse_policy(document, "sha256:" + "0" * 64)


POLICY_BASE: dict[str, object] = {
    "schema": "statistics_synthesis_policy.v1",
    "compare_versions": {"harm_margin": 0.1},
    "violation_rate": None,
}
PAIRED_RULE = "compare_versions.paired_common.v1"


@pytest.mark.parametrize(
    "change",
    (
        {"multiverse": {"primary": "c", "choices": ["a", "b"]}},
        {"multiverse": {"primary": "a", "choices": ["a", "a"]}},
        {"multiverse": {"primary": "a", "choices": "ab"}},
        {"multiverse": {"primary": 1, "choices": ["a", "b"]}},
        {"test_family": []},
        {"test_family": [{"choice": "a", "rule": PAIRED_RULE}]},
        {"test_family": [{"choice": "primary", "rule": "violation_rate.rare_upper.v1"}]},
        {
            "test_family": [
                {"choice": "primary", "rule": PAIRED_RULE},
                {"choice": "primary", "rule": PAIRED_RULE},
            ]
        },
    ),
)
def test_invalid_multiverse_or_family_is_refused(change: dict[str, object]) -> None:
    with pytest.raises(StatisticsLedgerError) as caught:
        parse_policy(POLICY_BASE | change, "sha256:" + "0" * 64)
    assert caught.value.code == "INVALID_SYNTHESIS_POLICY"


def test_policy_without_multiverse_has_the_one_choice_primary() -> None:
    policy = parse_policy(
        POLICY_BASE | {"test_family": [{"choice": "primary", "rule": PAIRED_RULE}]},
        "sha256:" + "0" * 64,
    )
    assert (policy.primary, policy.choices, policy.multiverse_declared) == (
        "primary",
        ("primary",),
        False,
    )
    assert policy.test_family == (("primary", PAIRED_RULE),)


def test_multiverse_unstable_is_a_review_reason_only() -> None:
    assert "MULTIVERSE_UNSTABLE" in REVIEW_REASONS
    assert "MULTIVERSE_UNSTABLE" not in REJECT_REASONS


def test_synthesis_module_imports_no_provider_or_network_package() -> None:
    path = ROOT / "src/eosa/instrument/evidence/statistics_synthesis.py"
    imported: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            imported.add(node.module.split(".")[0])
    assert imported - set(sys.stdlib_module_names) == {"eosa", "eosa_core"}
