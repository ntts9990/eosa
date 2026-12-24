"""Make version 2 of the paired input and run the statistics commands on it."""

from __future__ import annotations

import contextlib
import io
import json
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from eosa.cli import statistics_bounds, statistics_judge, statistics_paired, statistics_rare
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


def groups_of(document: Document, source: Path, sizes: Sequence[int], **more: Any) -> Document:
    """Put the cases into groups in their order. The sizes are the sizes of the groups."""
    import hashlib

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
