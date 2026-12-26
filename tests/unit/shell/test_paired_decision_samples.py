"""Check the paired decision against samples from a separate 50-digit calculation."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import subprocess
import sys
from decimal import localcontext
from pathlib import Path
from types import ModuleType
from typing import Any, cast

import pytest
from _repo_paths import repo_root

from eosa.instrument.evidence import paired_decision
from eosa.instrument.evidence.paired_case_decision import FAILED_SLOT_REASONS
from eosa.instrument.evidence.paired_decision import (
    DECISION_ERROR,
    LARGEST_ERROR,
    OUTWARD,
    SMALLEST_ERROR,
    PairedDecision,
    PairedUnit,
    decide_paired_difference,
)
from eosa.instrument.evidence.paired_outcome_decision import (
    PairedOutcomeDecision,
    decide_paired_outcomes,
)
from eosa.instrument.service.rare_violation import exact_upper_limit

ROOT = repo_root(Path(__file__).resolve())
FILE = ROOT / "fixtures/conformance/paired-decision-v1/samples.json"
DOCUMENT = cast(dict[str, Any], json.loads(FILE.read_text()))
SAMPLES = cast(list[dict[str, Any]], DOCUMENT["samples"])
OUTCOME_SAMPLES = cast(list[dict[str, Any]], DOCUMENT["outcome_samples"])
EDGES = [row for row in SAMPLES if row["name"].startswith("edge-")]
CLOSE = cast(list[str], DOCUMENT["tolerance"]["applies_to"])
# The samples of the earlier version of the file. Their error is 0.025 or less.
FIRST_SAMPLES = 59
FIRST_DIGEST = "10403e33da851792585b372b54671549344c4ce3576b4786b8382a37713118bb"


def _decide(sample: dict[str, Any]) -> PairedDecision:
    given = sample["input"]
    units = [
        PairedUnit(row["cases"], row["lowest"], row["highest"])
        for row in given["units"]
        for _ in range(row["count"])
    ]
    return decide_paired_difference(
        units,
        independence_declared=given["independence_declared"],
        threshold=given["threshold"],
        error_per_direction=given["error_per_direction"],
        exact_upper=exact_upper_limit,
    )


@pytest.mark.parametrize("sample", SAMPLES, ids=[row["name"] for row in SAMPLES])
def test_the_function_gives_the_shared_sample(sample: dict[str, Any]) -> None:
    result = _decide(sample)
    for name, expected in sample["expected"].items():
        actual = getattr(result, name)
        if name in CLOSE and expected is not None:
            assert actual == pytest.approx(expected, rel=0, abs=DOCUMENT["tolerance"]["absolute"])
        else:
            assert actual == expected, name


def test_the_samples_of_the_earlier_version_do_not_change() -> None:
    """A result that an older eosa gave with an error of 0.025 or less stays the same."""
    first = SAMPLES[:FIRST_SAMPLES]
    text = json.dumps(first, sort_keys=True, separators=(",", ":"))
    assert hashlib.sha256(text.encode()).hexdigest() == FIRST_DIGEST
    assert max(row["input"]["error_per_direction"] for row in first) == DECISION_ERROR
    later = {row["input"]["error_per_direction"] for row in SAMPLES[FIRST_SAMPLES:]}
    assert later == {DECISION_ERROR, 0.03, LARGEST_ERROR}


def test_each_pair_of_error_samples_differs_only_in_the_error_and_the_state() -> None:
    wide = {row["name"]: row for row in SAMPLES if row["name"].startswith("error-wide-")}
    assert len(wide) == len(("cases", "cases-below", "groups", "family"))
    for name, row in wide.items():
        narrow = next(
            other for other in SAMPLES if other["name"] == name.replace("-wide-", "-narrow-")
        )
        assert row["input"] == narrow["input"] | {"error_per_direction": LARGEST_ERROR}
        assert narrow["input"]["error_per_direction"] == DECISION_ERROR
        assert row["expected"]["state"] in ("at_or_above", "below")
        assert narrow["expected"]["state"] == "withheld"


def _decide_outcomes(sample: dict[str, Any]) -> PairedOutcomeDecision:
    given = sample["input"]
    units = [
        (row["cases"], [
            (slot["baseline"], slot["candidate"])
            for slot in row["outcomes"]
            for _ in range(slot["count"])
        ])
        for row in given["units"]
        for _ in range(row["count"])
    ]
    return decide_paired_outcomes(
        units,
        independence_declared=given["independence_declared"],
        threshold=given["threshold"],
        error_per_direction=given["error_per_direction"],
        exact_upper=exact_upper_limit,
    )


def _rows(sample: dict[str, Any], name: str) -> list[PairedUnit]:
    return [
        PairedUnit(row["cases"], row["lowest"], row["highest"])
        for row in sample["expected"][name]
        for _ in range(row["count"])
    ]


@pytest.mark.parametrize("sample", OUTCOME_SAMPLES, ids=[row["name"] for row in OUTCOME_SAMPLES])
def test_the_function_gives_the_shared_outcome_sample(sample: dict[str, Any]) -> None:
    result, expected = _decide_outcomes(sample), sample["expected"]
    # A newer pytest refuses `approx(None)` in a comparison.
    close = None if expected["lower"] is None else pytest.approx(
        expected["lower"], rel=0, abs=DOCUMENT["tolerance"]["absolute"]
    )
    first, second = result.decision, result.decision_with_failed_baseline_missing
    assert list(result.units) == _rows(sample, "units")
    assert (first.state, first.reason, first.method) == (
        expected["state"], expected["reason"], expected["method"]
    )
    assert first.lower == close
    assert first.upper == (None if expected["upper"] is None else pytest.approx(
        expected["upper"], rel=0, abs=DOCUMENT["tolerance"]["absolute"]
    ))
    assert result.failed_baseline_slots == expected["failed_baseline_slots"]
    assert result.failed_baseline_slots_by_reason() == expected["failed_baseline_slots_by_reason"]
    assert list(expected["failed_baseline_slots_by_reason"]) == list(FAILED_SLOT_REASONS)
    assert result.state_with_failed_baseline_missing == (
        expected["state_with_failed_baseline_missing"]
    )
    assert result.baseline_failure_notice is expected["baseline_failure_notice"]
    if second is None:
        assert expected["lower_with_failed_baseline_missing"] is None
    else:
        assert second.lower == pytest.approx(
            expected["lower_with_failed_baseline_missing"],
            rel=0, abs=DOCUMENT["tolerance"]["absolute"],
        )
        # The second calculation is the plain rule on the second units of the sample.
        given = sample["input"]
        assert second == decide_paired_difference(
            _rows(sample, "units_with_failed_baseline_missing"),
            independence_declared=given["independence_declared"],
            threshold=given["threshold"],
            error_per_direction=given["error_per_direction"],
            exact_upper=exact_upper_limit,
        )


def test_the_outcome_samples_cover_each_reason_with_and_without_a_notice() -> None:
    seen: set[tuple[str, bool]] = set()
    for sample in OUTCOME_SAMPLES:
        expected = sample["expected"]
        if expected["state_with_failed_baseline_missing"] is None:
            assert expected["baseline_failure_notice"] is False
            continue
        assert expected["state"] == "at_or_above" and expected["failed_baseline_slots"] > 0
        assert expected["baseline_failure_notice"] is (
            expected["state_with_failed_baseline_missing"] != "at_or_above"
        )
        for reason, count in expected["failed_baseline_slots_by_reason"].items():
            if count:
                seen.add((reason, expected["baseline_failure_notice"]))
    assert seen == {(reason, notice) for reason in FAILED_SLOT_REASONS for notice in (True, False)}
    methods = {
        (row["expected"]["method"], row["expected"]["baseline_failure_notice"])
        for row in OUTCOME_SAMPLES if row["expected"]["state_with_failed_baseline_missing"]
    }
    assert len(methods) == len(("case", "group")) * len((True, False))
    errors = {row["input"]["error_per_direction"] for row in OUTCOME_SAMPLES}
    assert errors == {DECISION_ERROR, LARGEST_ERROR}


def test_no_outcome_sample_threshold_is_within_the_tolerance_of_a_bound() -> None:
    for sample in OUTCOME_SAMPLES:
        expected, threshold = sample["expected"], sample["input"]["threshold"]
        for name in ("lower", "upper", "lower_with_failed_baseline_missing"):
            if expected[name] is not None:
                assert abs(expected[name] - threshold) > OUTWARD


def _changed() -> set[str]:
    """Name the edge profiles for which the state differs from the sample."""
    return {
        sample["name"].rsplit("-", 2)[0]
        for sample in EDGES
        if _decide(sample).state != sample["expected"]["state"]
    }


@pytest.mark.parametrize("step", (0.0, OUTWARD * 2))
def test_a_missing_or_double_rounding_changes_the_state_of_each_edge_profile(
    step: float, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _changed() == set()
    monkeypatch.setattr(paired_decision, "OUTWARD", step)
    assert _changed() == {sample["name"].rsplit("-", 2)[0] for sample in EDGES}


def test_rounding_after_the_scale_changes_an_edge_state(monkeypatch: pytest.MonkeyPatch) -> None:
    """The size ratio of this profile is 2.4, so the order of the two steps matters."""
    sample = next(row for row in EDGES if row["name"] == "edge-sizes-differ-more-lower-above")
    assert sample["expected"]["state"] == "withheld"
    monkeypatch.setattr(paired_decision, "OUTWARD", 0.0)
    unrounded = _decide(sample).lower
    assert unrounded is not None
    assert unrounded - 2 * OUTWARD >= sample["input"]["threshold"]


def _reference() -> ModuleType:
    path = ROOT / DOCUMENT["reference"]["script"]
    spec = importlib.util.spec_from_file_location("paired_decision_reference", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


SMALL_ERROR_ROWS: dict[str, list[tuple[int, int, int, int]]] = {
    "two-cases": [(1, 1, 1, 1), (1, 1, 0, 0)],
    "few-cases": [(1, 1, 1, 1), (1, 1, -1, -1), (15, 1, 0, 0)],
    "many-cases": [(150, 1, 1, 1), (70, 1, -1, -1), (780, 1, 0, 0)],
    "few-groups": [(2, 3, 2, 2), (1, 3, -1, -1), (3, 3, 0, 1)],
    "many-groups": [(300, 10, 4, 4), (100, 10, -7, -7), (600, 10, 0, 0)],
    "sizes-differ": [(400, 1, 1, 1), (20, 50, -10, 5), (5, 200, 60, 60)],
}


@pytest.mark.parametrize("error", (SMALLEST_ERROR, 1.0416871084040815e-06, 2e-6, 1e-4))
@pytest.mark.parametrize("name", SMALL_ERROR_ROWS)
def test_small_errors_keep_the_bounds_within_the_tolerance(name: str, error: float) -> None:
    """The rounding of `1 - error` has its largest effect at the smallest permitted error."""
    reference, rows = _reference(), SMALL_ERROR_ROWS[name]
    with localcontext() as context:
        context.prec = reference.DIGITS
        expected = [float(bound) for bound in reference.Rule(rows, error).bounds(rows)]
    result = decide_paired_difference(
        [PairedUnit(*row[1:]) for row in rows for _ in range(row[0])],
        independence_declared=True, threshold=0.0, error_per_direction=error,
        exact_upper=exact_upper_limit,
    )
    assert [result.lower, result.upper] == pytest.approx(
        expected, rel=0, abs=DOCUMENT["tolerance"]["absolute"]
    )


@pytest.mark.parametrize("row", ((1, 5, 4, 4), (1, 40, 39, 39), (2, 10, 9, 9), (3, 40, 39, 39)))
def test_few_groups_and_a_small_error_do_not_need_a_context(row: tuple[int, ...]) -> None:
    """With the 28 digits of Python, a limit near 1 was 1, and the script divided by zero."""
    reference = _reference()
    found = [float(bound) for bound in reference.Rule([row], SMALLEST_ERROR).bounds([row])]
    result = decide_paired_difference(
        [PairedUnit(*row[1:])] * row[0],
        independence_declared=True, threshold=0.0, error_per_direction=SMALLEST_ERROR,
        exact_upper=exact_upper_limit,
    )
    assert [result.lower, result.upper] == pytest.approx(
        found, rel=0, abs=DOCUMENT["tolerance"]["absolute"]
    )


@pytest.mark.parametrize("threshold", (-0.05, -0.1, -0.2))
@pytest.mark.parametrize("error", (0.025, 0.0125))
@pytest.mark.parametrize("sizes", ((1,), (1, 3), (1, 1, 1, 20)))
def test_the_minimum_without_a_change_agrees_with_the_reference(
    sizes: tuple[int, ...], error: float, threshold: float
) -> None:
    reference = _reference()
    result = decide_paired_difference(
        [PairedUnit(size, 0, 0) for size in sizes],
        independence_declared=True, threshold=threshold, error_per_direction=error,
        exact_upper=exact_upper_limit,
    )
    found = result.minimum_units_no_change
    assert found is not None
    with localcontext() as context:
        context.prec = reference.DIGITS
        rule = reference.Rule([(1, size, 0, 0) for size in sizes], error)
        # The size ratio stays the same, and only the number of units changes.
        bounds: list[bool] = []
        for units in (found - 1, found):
            none = 1 - (rule.error.ln() / units).exp()
            bounds.append(-min(1, rule.ratio * (none + reference.OUTWARD)) >= threshold)
    assert bounds == [False, True]


def test_no_sample_threshold_is_within_the_tolerance_of_a_bound() -> None:
    """Two correct implementations can differ there, so such a sample would prove nothing."""
    closest = 1.0
    for sample in SAMPLES:
        given, threshold = sample["input"], sample["input"]["threshold"]
        rows = given["units"]
        for ends in (None, 1, -1):
            changed = rows if ends is None else [
                row | {"lowest": ends * row["cases"], "highest": ends * row["cases"]}
                for row in rows
            ]
            result = _decide({"input": given | {"units": changed, "independence_declared": True}})
            assert result.lower is not None and result.upper is not None
            closest = min(closest, abs(result.lower - threshold), abs(result.upper - threshold))
    assert closest > DOCUMENT["tolerance"]["absolute"]
    assert closest == pytest.approx(OUTWARD, rel=1e-3)


def test_the_reference_script_gives_the_committed_file() -> None:
    script = ROOT / DOCUMENT["reference"]["script"]
    run = subprocess.run(  # noqa: S603
        [sys.executable, "-I", str(script)], capture_output=True, text=True, check=True
    )
    assert run.stdout == FILE.read_text()
