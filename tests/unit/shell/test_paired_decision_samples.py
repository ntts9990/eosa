"""Check the paired decision against samples from a separate 50-digit calculation."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any, cast

import pytest
from _repo_paths import repo_root

from eosa.instrument.evidence import paired_decision
from eosa.instrument.evidence.paired_decision import (
    OUTWARD,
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


def test_the_reference_script_gives_the_committed_file() -> None:
    script = ROOT / DOCUMENT["reference"]["script"]
    run = subprocess.run(  # noqa: S603
        [sys.executable, "-I", str(script)], capture_output=True, text=True, check=True
    )
    assert run.stdout == FILE.read_text()
