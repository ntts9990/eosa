"""Make synthetic sealed exchanges with a result from the inputs of the comparison samples.

The result comes from `scripts/comparison_question_reference.py`, which does not import eosa. So a
test that passes compares two calculations, and not eosa with itself. Every identity is made up.
"""

from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Any, Final, cast

from _question_exchange_schema import outer_manifest_schema, paired_schema
from _repo_paths import repo_root

from eosa.instrument.evidence.goppi_identity import goppi_canonical_bytes, length_prefixed_digest

ROOT: Final = repo_root(Path(__file__).resolve())
SAMPLES: Final = ROOT / "fixtures/conformance/comparison-question-v1/samples.json"
SCRIPT: Final = ROOT / "scripts/comparison_question_reference.py"
EXAMPLE: Final = (
    ROOT / "fixtures/conformance/goppi-exchange-contract/exchange-contract/examples"
    "/paired-run-exchange.v2/complete"
)
FIXTURE: Final = ROOT / "fixtures/conformance/goppi-paired-result-exchange-v1"
MANIFEST, ROWS, EXECUTION, SCHEMA, RESULT, PAIRED_MANIFEST = (
    "manifest.json",
    "paired/rows.jsonl",
    "paired/execution.json",
    "paired/schema.json",
    "paired/result.json",
    "paired/manifest.json",
)
TRAJECTORY, TRAJECTORY_SCHEMA, TRAJECTORY_MANIFEST = (
    "trajectory/trajectory.json",
    "trajectory/schema.json",
    "trajectory/manifest.json",
)
# The files in the order of the outer manifest.
FILES: Final = (
    ROWS,
    EXECUTION,
    SCHEMA,
    RESULT,
    PAIRED_MANIFEST,
    TRAJECTORY,
    TRAJECTORY_SCHEMA,
    TRAJECTORY_MANIFEST,
)
ARMS: Final = ("baseline", "candidate")
STAGES: Final = ("same_batch", "held_in", "held_out")
SPLITS: Final = {"same_batch": "explore", "held_in": "explore", "held_out": "confirm"}
ENDPOINT_REASONS: Final = ("agent_timeout", "agent_budget", "agent_answer", "agent_build")
STOP_REASONS: Final = ("agent_timeout", "agent_budget", "agent_build", "agent_answer")
VERSION: Final = "0.0.7"

type Documents = dict[str, Any]
type Members = dict[str, bytes]


def load_reference() -> ModuleType:
    spec = importlib.util.spec_from_file_location("comparison_question_reference", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def digest(*parts: object) -> str:
    """Give a made-up identity that depends on its parts only."""
    return "sha256:" + hashlib.sha256(json.dumps(parts).encode()).hexdigest()


def encode(value: object) -> bytes:
    return goppi_canonical_bytes(value, large_integers=True) + b"\n"


def keys_of(value: Any) -> list[Any]:
    """The keys of an object, or the places of a list. Another value has none."""
    if type(value) is dict:
        return list(cast(dict[Any, Any], value))
    return list(range(len(cast(list[Any], value)))) if type(value) is list else []


def _encode_large(value: object) -> bytes:
    """Give the same bytes as `encode`, and faster, for a document with only text and integers."""
    text = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return text.encode() + b"\n"


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def outcome(name: str) -> dict[str, Any]:
    if name in ("pass", "fail"):
        value = name == "pass"
        return {
            "status": "observed",
            "value_kind": "binary",
            "verifier_value": value,
            "scored_value": value,
        }
    if name in ENDPOINT_REASONS:
        return {
            "status": "endpoint_failure",
            "verifier_value": None,
            "scored_value": False,
            "reason": name,
        }
    return {"status": "missing", "verifier_value": None, "scored_value": None, "reason": name}


def _pairs(stage: dict[str, Any]) -> list[tuple[str, str]]:
    found = [
        (row["baseline"], row["candidate"])
        for row in stage.get("outcomes", ())
        for _ in range(row["cases"])
    ]
    # Goppi writes a row for each planned case. A case that did not start has this reason.
    return found + [("not_started", "not_started")] * (stage["planned_cases"] - len(found))


def _case(stage: str, index: int) -> str:
    return f"case-{'confirm' if stage == 'held_out' else 'explore'}-{index:05d}"


def _rows(source: dict[str, Any], stages: list[dict[str, Any]], given: dict[str, Any], repeats: int,
          ) -> Iterator[dict[str, Any]]:  # fmt: skip
    for stage in stages:
        if stage["execution_status"] != "evaluated":
            continue
        name = stage["stage"]
        planned = stage["planned_case_count"]
        pairs = (
            [("pass", "pass")] * planned if name == "same_batch" else _pairs(given["stages"][name])
        )
        for repeat in range(repeats):
            for side, arm in enumerate(ARMS):
                yield from (
                    {
                        "arm": arm,
                        "assignment_digest": source["assignment_digest"],
                        "case_id": _case(name, index),
                        "config_digest": source["project_config_digest"],
                        "cycle_run_id": source["cycle_run_id"],
                        "evalset_digest": source["evalset_digest"],
                        "evidence_digest": digest("evidence", name, repeat, arm),
                        "planned": True,
                        "primary_inference": repeat == 0,
                        "repeat_index": repeat,
                        "repeat_proof": "v1_primary_only" if repeats == 1 else "v2_attested_repeat",
                        "repeat_run_id": repeat_run(stage, repeat, repeats),
                        "result": outcome(pair[side] if repeat == 0 else "pass"),
                        "schema": "goppi.paired_run_exchange.row.v3",
                        "split": SPLITS[name],
                        "split_policy_digest": source["split_policy_digest"],
                        "stage": name,
                        "stage_run_id": source["cycle_run_id"],
                        "trace_digest": digest("trace", name, repeat, arm),
                        "verifier": {
                            "verifier_digest": digest("verifier", _case(name, index)),
                            "verifier_id": "synthetic-verifier-v1",
                        },
                    }
                    for index, pair in enumerate(pairs)
                )


def repeat_run(stage: dict[str, Any], repeat: int, repeats: int) -> str:
    if repeats == 1:
        return cast(str, stage["stage_run_id"])
    parts = (stage["stage_run_id"], stage["stage"], stage["stage_input_digest"], str(repeat))
    return length_prefixed_digest(("goppi:local-stage-repeat-run:v1", *parts))


def _statuses(given: dict[str, Any]) -> list[str]:
    held_in, held_out = (given["stages"][name]["status"] for name in STAGES[1:])
    return ["evaluated", held_in, held_out]


def _stages(given: dict[str, Any], run: str, repeats: int) -> list[dict[str, Any]]:
    example = json.loads((EXAMPLE / "paired/execution.json").read_bytes())
    sizes = [given["stages"][name]["planned_cases"] for name in ("held_in", "held_in", "held_out")]
    statuses = _statuses(given)
    built: list[dict[str, Any]] = []
    for index, (name, size, status) in enumerate(zip(STAGES, sizes, statuses, strict=True)):
        base = {"stage": name, "split": SPLITS[name], "planned": True, "planned_case_count": size}
        if status == "evaluated":
            stage = copy.deepcopy(example["stages"][index]) | base
            del stage["classification"], stage["decision_digest"]
            stage |= {
                "authenticated_repeat_count": repeats,
                "exported_row_count": size * 2 * repeats,
            }
        elif status == "closed":
            stage = base | {
                "execution_status": "closed",
                "stop_reason": "budget",
                "reason_code": "budget_stop",
                "not_run_reason": None,
                "stop_receipt_digest": digest("stop", name),
                "stage_artifact_digest": digest("artifact", name),
                "stage_build": example["stages"][0]["stage_build"],
                "authenticated_repeat_count": 0,
                "exported_row_count": 0,
            }
        else:
            stage = base | {
                "execution_status": "not_run",
                "not_run_reason": "earlier_stage_budget_stop"
                if "closed" in statuses[:index]
                else "earlier_stage_not_passed",
                "stage_build": None,
                "authenticated_repeat_count": 0,
                "exported_row_count": 0,
            }
        if status != "not_run":
            stage |= {"stage_run_id": run, "stage_input_digest": digest("input", name)}
        built.append(stage)
    return built


def _comparison(given: dict[str, Any]) -> dict[str, Any]:
    """Give the locked values and the facts of the run, as goppi gives them to its function."""
    names = (
        "one_means",
        "question",
        "error_per_direction",
        "improvement_threshold",
        "margin",
        "missing_outcomes",
        "minimum_pairs",
        "screen_requires",
        "maximum_case_drop_rate",
        "independence_declared",
        "mixed_order_kept",
    )
    found = {name: given[name] for name in names if name in given}
    stages: dict[str, dict[str, Any]] = {}
    for name in STAGES[1:]:
        stage = given["stages"][name]
        stages[name] = {}
        if "screen" in stage:
            stages[name] = {
                "screen_passed": stage["screen"]["passed"],
                "other_claims_passed": stage["screen"]["other_claims_passed"],
            }
        elif "other_claims_passed" in stage:
            stages[name] = {"other_claims_passed": stage["other_claims_passed"]}
    return found | {
        "third_arm": given["control_arm"],
        "has_groups": given["grouped"],
        "stages": stages,
    }


def _execution(given: dict[str, Any], repeats: int) -> dict[str, Any]:
    execution = json.loads((EXAMPLE / "paired/execution.json").read_bytes())
    source = execution["source"]
    del source["cycle_status"]
    execution["schema"] = "goppi.paired_run_exchange.execution.v4"
    execution["export_build"]["package_version"] = VERSION
    execution["stages"] = stages = _stages(given, source["cycle_run_id"], repeats)
    execution["comparison"] = _comparison(given)
    execution["claims"]["outcome_harness_binding"] = (
        "v1_not_reverified" if repeats == 1 else "v2_verified_against_patch_manifest"
    )
    recount(execution, stages)
    return cast(dict[str, Any], execution)


def recount(execution: dict[str, Any], stages: list[dict[str, Any]]) -> None:
    states = [stage["execution_status"] for stage in stages]
    execution["counts"] = {
        "stage_artifact_count": len(states) - states.count("not_run"),
        "evaluated_stage_count": states.count("evaluated"),
        "closed_stage_count": states.count("closed"),
        "not_run_stage_count": states.count("not_run"),
        "planned_stage_case_count_total": sum(stage["planned_case_count"] for stage in stages),
        "authenticated_repeat_count_total": sum(
            stage["authenticated_repeat_count"] for stage in stages
        ),
        "row_count": sum(stage["exported_row_count"] for stage in stages),
    }


def _trajectory(execution: dict[str, Any], rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Give one unit without a capture for each stage, repeat and arm."""
    document = json.loads((EXAMPLE / "trajectory/trajectory.json").read_bytes())
    unit_names, key_names = (
        set(document["units"][0]["unit"]),
        set(document["units"][0]["cases"][0]["row_key"]),
    )
    inputs = {stage["stage"]: stage.get("stage_input_digest") for stage in execution["stages"]}
    blocks: dict[tuple[str, int, str], list[dict[str, Any]]] = {}
    for row in rows:
        blocks.setdefault((row["stage"], row["repeat_index"], row["arm"]), []).append(row)
    document["units"] = []
    for block in blocks.values():
        first, roster = block[0], [row["case_id"] for row in block]
        document["units"].append(
            {
                "schema": "goppi.paired_trajectory_resolved_unit.v1",
                "bundle_digest": first["evidence_digest"],
                "capture_completeness": "incomplete",
                "capture_profile": None,
                "cases": [
                    {
                        "evidence_digest": row["evidence_digest"],
                        "row_key": {name: row[name] for name in key_names},
                        "spans": [],
                        "trace_digest": row["trace_digest"],
                        "verifier": row["verifier"],
                        "verifier_observation": None,
                    }
                    for row in block
                ],
                "context": None,
                "roster_count": len(roster),
                "roster_digest": length_prefixed_digest(
                    ("goppi:paired-trajectory-roster:v1", *roster)
                ),
                "source_availability": "unsupported",
                "unavailable_reason": "profile_not_supported",
                "unit": {
                    name: inputs[first["stage"]] if name == "stage_input_digest" else first[name]
                    for name in unit_names
                },
            }
        )
    document["closed_stages"] = [
        stage["stage"] for stage in execution["stages"] if stage["execution_status"] == "closed"
    ]
    counts = document["availability_counts"]
    counts.update(dict.fromkeys(counts, 0), unsupported=len(rows), total=len(rows))
    return cast(dict[str, Any], document)


def _stage_counts(reference: ModuleType, seen: Any, name: str, repeats: int) -> dict[str, Any]:
    slots = {}
    for arm in ARMS:
        stopped = seen.reasons(arm, False)
        slots[arm] = {
            "failed": sum(
                n for side, outcome, n in seen.slots() if (side, outcome) == (arm, "fail")
            ),
            "stopped": {reason: stopped.get(reason, 0) for reason in STOP_REASONS},
            "blanks": seen.reasons(arm, True),
        }
    readings = {}
    for reading in reference.READINGS:
        improved, worsened = seen.counts(reading)
        readings[reading] = {"improved": improved, "worsened": worsened}
    return {
        "stage": name,
        "planned_cases": seen.cases,
        "rule": seen.rule,
        "units": seen.units,
        "readings": readings,
        "slots": slots,
        "other_repeat_outcomes": seen.cases * 2 * (repeats - 1),
    }


def _result(reference: ModuleType, given: dict[str, Any], repeats: int, tables: Any) -> Any:
    expected = reference.expected(given, tables)
    test = reference.Test(given, tables)
    counts = {
        name: _stage_counts(reference, seen, name, repeats) for name, seen in test.seen.items()
    }
    marks = {
        name: (stage.get("screen") or stage).get("other_claims_passed")
        for name, stage in given["stages"].items()
    }
    others = [counts[name] for name in counts if name != expected["stage"]]
    return {
        "schema": "goppi.comparison_result.v1",
        "producer": {"name": "goppi", "version": VERSION},
        "comparison_rule": "goppi_eosa.comparison_question.v1",
        "question": given["question"],
        "result": expected["result"],
        "reason": expected["reason"],
        "stage": expected["stage"],
        "screen_passed": test.screen if "held_in" in test.seen else None,
        "other_claims_passed": marks,
        "notices": expected["notices"],
        "counts": counts.get(expected["stage"]),
        "other_stage_counts": others[0] if others else None,
    }


def with_goppi_reasons(given: dict[str, Any]) -> dict[str, Any]:
    """Write each planned case without a record as goppi does: with a reason."""
    given = copy.deepcopy(given)
    for stage in given["stages"].values():
        if stage["status"] == "evaluated":
            missing = stage["planned_cases"] - sum(row["cases"] for row in stage["outcomes"])
            if missing:
                row = {"baseline": "not_started", "candidate": "not_started", "cases": missing}
                stage["outcomes"].append(row)
    return given


def build(
    reference: ModuleType, given: dict[str, Any], *, repeats: int = 1, tables: Any = None
) -> Documents:
    """Make the documents of one exchange. `seal` writes the hashes."""
    given = with_goppi_reasons(given)
    execution = _execution(given, repeats)
    rows = list(_rows(execution["source"], execution["stages"], given, repeats))
    return {
        ROWS: rows,
        EXECUTION: execution,
        RESULT: _result(reference, given, repeats, {} if tables is None else tables),
        TRAJECTORY: _trajectory(execution, rows),
    }


def seal(documents: Documents, schema: bytes) -> Members:
    """Write the bytes and every hash. A changed document keeps a correct set of hashes."""
    members = {
        ROWS: b"".join(_encode_large(row) for row in documents[ROWS]),
        EXECUTION: encode(documents[EXECUTION]),
        SCHEMA: schema,
        RESULT: encode(documents[RESULT]),
    }
    source = documents[EXECUTION]["source"]
    paired = {
        "schema": "goppi.paired_run_exchange.manifest.v1",
        "format_scope": "terminal_native_paired_run",
        "status": "complete",
        "source_result_authentication_tag": source["result_authentication_tag"],
        "source_plan_digest": source["plan_digest"],
        "row_count": len(documents[ROWS]),
        "files": _claims(members, (ROWS, EXECUTION, SCHEMA), "paired/"),
    }
    members[PAIRED_MANIFEST], content = sealed_manifest(
        "goppi:paired-run-exchange-manifest:v1", paired
    )
    link = {
        "paired_manifest_digest": content,
        "paired_manifest_sha256": f"sha256:{sha256(members[PAIRED_MANIFEST])}",
    }
    members[TRAJECTORY] = _encode_large(documents[TRAJECTORY] | link)
    members[TRAJECTORY_SCHEMA] = (EXAMPLE / TRAJECTORY_SCHEMA).read_bytes()
    companion = {
        "schema": "goppi.paired_trajectory_exchange.manifest.v1",
        "status": "complete",
        "files": _claims(members, (TRAJECTORY, TRAJECTORY_SCHEMA), "trajectory/"),
        **link,
    }
    members[TRAJECTORY_MANIFEST], _ = sealed_manifest(
        "goppi:paired-trajectory-exchange-manifest:v1", companion
    )
    members[MANIFEST] = outer_manifest(members)
    return members


def _claims(members: Members, names: tuple[str, ...], prefix: str) -> list[dict[str, Any]]:
    return [
        {
            "path": name.removeprefix(prefix),
            "sha256": f"sha256:{sha256(members[name])}",
            "bytes": len(members[name]),
        }
        for name in names
    ]


def sealed_manifest(domain: str, payload: dict[str, Any]) -> tuple[bytes, str]:
    content = length_prefixed_digest((domain, goppi_canonical_bytes(payload).decode()))
    return encode(payload | {"content_digest": content}), content


def outer_manifest(members: Members) -> bytes:
    return encode(
        {
            "schema": "goppi.paired_run_exchange.manifest.v2",
            "status": "complete",
            "files": _claims(members, FILES, ""),
        }
    )


def write(members: Members, root: Path) -> Path:
    root.mkdir(mode=0o700, parents=True)
    for name, data in members.items():
        path = root / name
        path.parent.mkdir(mode=0o700, exist_ok=True)
        path.write_bytes(data)
        path.chmod(0o600)
    return root


def write_again(members: Members, root: Path) -> Path:
    """Write the same set of files over an earlier exchange."""
    if not root.exists():
        return write(members, root)
    for name, data in members.items():
        (root / name).write_bytes(data)
    return root


# The committed samples: the two results that a person can accept, a stage that was closed after
# a passed screen, and a stage that did not run after a screen that was not passed.
COMMITTED: Final = (
    "stages-not-worse-equal",
    "stages-better-met",
    "stages-better-held-out-closed",
    "stages-not-worse-held-in-worse-held-out-not-run",
)


def goppi_samples() -> dict[str, dict[str, Any]]:
    """The inputs that the exchange can have. The evaluation set of goppi has no groups."""
    document = json.loads(SAMPLES.read_bytes())
    return {
        sample["name"]: sample
        for sample in document["samples"]
        if sample["input"]["source"] == "goppi" and not sample["input"]["grouped"]
    }


def tables() -> dict[tuple[int, str, str], list[int]]:
    return {
        (row["planned_cases"], row["threshold"], row["error"]): row["required_improved"]
        for row in json.loads(SAMPLES.read_bytes())["tables"]
    }


def fixture() -> Members:
    """Give each committed file. Run this file to write them."""
    schema = paired_schema(EXAMPLE.parent / "not-sent" / SCHEMA)
    outer = json.dumps(outer_manifest_schema(FILES), indent=2) + "\n"
    found = {"schema.json": schema, "manifest.schema.json": outer.encode()}
    reference, samples, known = load_reference(), goppi_samples(), tables()
    for name in COMMITTED:
        members = seal(build(reference, samples[name]["input"], tables=known), schema)
        found |= {f"examples/{name}/{path}": data for path, data in members.items()}
    return found


def main() -> None:
    for name, data in fixture().items():
        path = FIXTURE / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


if __name__ == "__main__":
    main()
