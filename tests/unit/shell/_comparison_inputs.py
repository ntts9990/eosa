"""Make version 2 of the paired input and run the statistics commands on it."""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from eosa.cli import (
    statistics_bounds,
    statistics_judge,
    statistics_ledger,
    statistics_paired,
    statistics_rare,
)
from eosa.instrument.evidence.common_paired import EXACT_MAX_CASES
from eosa.instrument.evidence.paired_input import (
    ENDPOINT_REASONS_V2,
    INPUT_SCHEMA_V2,
    VALUE_NAMES,
)

type Document = dict[str, Any]
SEED = "07" * 32
COMMANDS: dict[str, Callable[[list[str]], int]] = {
    "paired": statistics_paired.main,
    "bounds": statistics_bounds.main,
    "rare": statistics_rare.main,
    "judge": statistics_judge.main,
    "ledger": statistics_ledger.main,
}


def slot(outcome: str, one_means: str = "pass", run: str | None = None) -> Document:
    names = VALUE_NAMES[one_means]
    if outcome in names:
        return {"status": "observed", "value": names.index(outcome), "run": run}
    status = "endpoint_failure" if outcome in ENDPOINT_REASONS_V2 else "missing"
    return {"status": status, "reason": outcome, "run": run}


def paired_input(
    pairs: Sequence[tuple[str, str]], one_means: str = "pass", **more: Any
) -> Document:
    return {
        "schema": INPUT_SCHEMA_V2, "stage": "held_out", "split": "confirm",
        "primary_repeat_index": 0, "additional_repeat_slots_excluded": 0,
        "one_means": one_means, "mixed_order_kept": True, "source": "eosa",
        "cases": [
            {
                "case_id": f"case-{index:05d}",
                "baseline": slot(old, one_means), "candidate": slot(new, one_means),
            }
            for index, (old, new) in enumerate(pairs, 1)
        ],
    } | more


def run(command: str, *arguments: object) -> tuple[int, str, str]:
    """Run one command in this process. Return its exit code and its two outputs."""
    output, errors = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
        code = COMMANDS[command]([str(value) for value in arguments])
    return code, output.getvalue(), errors.getvalue()


def result(command: str, *arguments: object) -> Document:
    code, output, errors = run(command, *arguments, "--json")
    assert code == 0, errors
    return json.loads(output)


def refusal(command: str, *arguments: object) -> Document:
    code, output, errors = run(command, *arguments, "--json")
    assert (code, output) == (2, "")
    return json.loads(errors)


def write(path: Path, document: Mapping[str, object]) -> Path:
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def _read(path: Path) -> Document:
    return json.loads(path.read_text(encoding="utf-8"))


def groups_of(document: Document, source: Path, sizes: Sequence[int], **more: Any) -> Document:
    """Put the cases into groups in their order. The sizes are the sizes of the groups."""
    names = [case["case_id"] for case in document["cases"]]
    assert sum(sizes) == len(names)
    clusters: list[Document] = []
    for number, size in enumerate(sizes, 1):
        clusters.append({"group_id": f"group-{number:05d}", "case_ids": names[:size]})
        names = names[size:]
    identity = "sha256:" + hashlib.sha256(source.read_bytes()).hexdigest()
    return {
        "schema": "statistics_case_groups.v1", "input_identity": identity,
        "cluster_unit": "operator_declared", "clusters": clusters,
    } | more


def declaration(
    document: Document, *, groups: int | None = None, independent: bool = True,
    counted: bool = False, goals: Sequence[str] = ("compare_versions", "violation_rate"),
) -> Document:
    """Declare the test before the run, or with the counted outcomes after it."""
    arms = [(case["baseline"], case["candidate"]) for case in document["cases"]]
    missing = [sum(slot["status"] != "observed" for slot in pair) for pair in arms]
    counts: Document = {
        "planned_cases": len(arms),
        "complete_cases": sum(not number for number in missing) if counted else len(arms),
        "unavailable_slots": sum(missing) if counted else 0,
        "judges": 1, "dimensions": 1, "agent_configs": 2,
    }
    structure: Document = {
        "arms": 2, "pairing": "paired_by_case", "unit_of_analysis": "case",
        "planned_inventory": True,
    }
    if groups is None:
        counts["runs"], structure["independent_units"] = 1, independent
    else:
        counts |= {"repeats": 1, "clusters": groups}
        structure |= {
            "dependence": "clustered", "cluster_unit": "operator_declared",
            "strata_declared": False,
        }
    return {
        "schema": f"statistics_selection_input.v{1 if groups is None else 2}",
        "goals": list(goals), "measurement": {"kind": "binary", "levels": None},
        "structure": structure, "counts": counts,
    }


def resampling_policy(
    folder: Path, source: Path, groups: Path | None = None, *, independent: bool = True
) -> Path:
    units = _read(source)["cases"] if groups is None else _read(groups)["clusters"]
    named = [] if groups is None else ["--groups", groups]
    flags = ["--sign-flip-invariance", *(["--independent-units"] if independent else [])]
    if groups is not None:
        flags = [
            "--cluster-sign-flip-invariance", *(["--independent-clusters"] if independent else [])
        ]
    return write(folder / "policy.json", result(
        "paired", "--input", source, "--make-policy", "--seed-hex", SEED, "--replicates", 64,
        *(["--sign-iterations", 64] if len(units) > EXACT_MAX_CASES else []),
        *flags, "--fixed-sample", "--pre-outcome-uniform-sampling", *named,
    ))


def make_results(
    folder: Path, document: Document, sizes: Sequence[int] | None = None, *,
    arm: str = "candidate", independent: bool = True,
) -> dict[str, Path]:
    """Run each method for one input, and return the path of each result."""
    source = write(folder / "input.json", document)
    groups = None if sizes is None else write(
        folder / "groups.json", groups_of(document, source, sizes)
    )
    named = [] if groups is None else ["--groups", groups]
    policy = resampling_policy(folder, source, groups, independent=independent)
    rate: Document = {
        "schema": f"rare_violation_policy.v{1 if groups is None else 2}", "arm": arm,
        "violation_value": 0 if document["one_means"] == "pass" else 1, "confidence": 0.95,
    } | (
        {"independent_units": independent} if groups is None
        else {"dependence": "clustered", "independent_clusters": independent, "stratum": None}
    )
    rare = write(folder / "rare-policy.json", rate)
    results = {
        "paired": result("paired", "--input", source, *named, "--policy", policy),
        "bounds": result("bounds", "--input", source),
        "rare": result("rare", "--input", source, *named, "--policy", rare),
    }
    return {name: write(folder / f"{name}.json", value) for name, value in results.items()}


def ledger_arguments(declared: Path, results: Mapping[str, Path]) -> list[object]:
    return [
        "--declaration", declared,
        *(item for path in results.values() for item in ("--result", path)),
    ]


def make_ledger(
    folder: Path, document: Document, sizes: Sequence[int] | None = None, *,
    leave_out: Sequence[str] = (), arm: str = "candidate", independent: bool = True, **more: Any,
) -> Path:
    results = make_results(folder, document, sizes, arm=arm, independent=independent)
    declared = write(folder / "declaration.json", declaration(
        document, groups=None if sizes is None else len(sizes), **more
    ))
    kept = {name: path for name, path in results.items() if name not in leave_out}
    return write(folder / "ledger.json", result("ledger", *ledger_arguments(declared, kept)))
