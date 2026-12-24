"""Check the paired decision against samples from a separate 50-digit calculation."""

from __future__ import annotations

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
from eosa.instrument.evidence.paired_decision import (
    OUTWARD,
    SMALLEST_ERROR,
    PairedDecision,
    PairedUnit,
    decide_paired_difference,
)
from eosa.instrument.service.rare_violation import exact_upper_limit

ROOT = repo_root(Path(__file__).resolve())
FILE = ROOT / "fixtures/conformance/paired-decision-v1/samples.json"
DOCUMENT = cast(dict[str, Any], json.loads(FILE.read_text()))
SAMPLES = cast(list[dict[str, Any]], DOCUMENT["samples"])
EDGES = [row for row in SAMPLES if row["name"].startswith("edge-")]
CLOSE = cast(list[str], DOCUMENT["tolerance"]["applies_to"])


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
