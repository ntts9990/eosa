"""eosa reads each example of the Goppi and eosa exchange contract as the contract says.

The copy in fixtures/conformance/goppi-exchange-contract is pinned by one digest. A format change
on either side makes this gate fail until both sides use the same contract.
"""

from __future__ import annotations

import json
import shlex
import shutil
import sys
from collections import Counter
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, cast

import pytest
from _repo_paths import repo_root
from _script_loader import load_module_from_path
from eosa_core.canonical import canonical_bytes
from jsonschema import Draft202012Validator

from eosa.cli.main import main
from eosa.instrument.evidence import goppi_baseline, goppi_trajectory
from eosa.instrument.evidence.common_paired import ASSUMPTIONS, generate_common_policy
from eosa.instrument.evidence.goppi_identity import length_prefixed_digest

ROOT = repo_root(Path(__file__).resolve())
COPY = ROOT / "fixtures/conformance/goppi-exchange-contract"
STUB = ROOT / "tests/drivers/goppi_contract_verifier_stub.py"
ERROR_EXIT = 2
ARMS = ("baseline", "candidate")

importer = load_module_from_path(
    "import_goppi_exchange_contract", ROOT / "scripts/import_goppi_exchange_contract.py"
)

type Json = dict[str, Any]
type Read = Callable[[list[str]], Json]

CONTRACT = cast(Json, json.loads((COPY / "exchange-contract/contract.json").read_bytes()))
EXAMPLES = [
    pytest.param(entry, example, id=f"{entry['id']}/{example['name']}")
    for entry in CONTRACT["formats"]
    for example in entry["examples"]
]


def _load(path: Path) -> Any:
    return json.loads(path.read_bytes())


def _pointer(document: Any, pointer: str) -> Any:
    for token in pointer.split("/")[1:]:
        document = document[token]
    return document


def _documents(member: str, example: Path) -> Iterator[Any]:
    if member.startswith("#"):
        yield _pointer(_load(example), member[1:])
        return
    path = example / member
    if path.suffix == ".jsonl":
        yield from map(json.loads, path.read_bytes().splitlines())
    else:
        yield _load(path)


def schema_problems(entry: Json, example: Json, copy: Path = COPY) -> list[str]:
    """List each missing member and each document that its contract schema refuses.

    An example with a new value names the extended schema that replaces the base schema.
    """
    problems: list[str] = []
    overrides = cast(Json, example.get("schema_overrides", {}))
    root = copy / example["path"]
    for member, rule in entry["members"].items():
        if not member.startswith("#") and not (root / member).is_file():
            if not rule.get("optional"):
                problems.append(f"{member}: missing")
            continue
        if "copy_of" in rule:
            name = overrides.get(rule["copy_of"], rule["copy_of"])
            if (root / member).read_bytes() != (copy / name).read_bytes():
                problems.append(f"{member}: schema bytes differ")
            continue
        # The value at the pointer is a stand-alone schema document.
        name = overrides.get(rule["schema"], rule["schema"])
        validator = Draft202012Validator(_pointer(_load(copy / name), rule["pointer"]))
        for document in _documents(member, root):
            if not validator.is_valid(document):  # pyright: ignore[reportUnknownMemberType]
                problems.append(f"{member}: refused by {name}#{rule['pointer']}")
    return problems


def eosa_schema_problems(contracts: Path) -> list[str]:
    """List each eosa schema that differs from its copy in the contract."""
    return [
        f"{schema['eosa_path']}: differs from the contract"
        for name, schema in CONTRACT["schemas"].items()
        if schema["owner"] == "eosa"
        and (contracts / schema["eosa_path"]).read_bytes() != (COPY / name).read_bytes()
    ]


@pytest.fixture
def verifier(tmp_path: Path) -> Path:
    executable = tmp_path / "goppi"
    command = shlex.join([sys.executable, str(STUB), str(COPY)])
    executable.write_text(f'#!/bin/sh\nexec {command} "$@"\n', encoding="utf-8")
    executable.chmod(0o700)
    return executable


@pytest.fixture
def read(capsys: pytest.CaptureFixture[str]) -> Read:
    def run(argv: list[str]) -> Json:
        code = main([*argv, "--json"])
        output = capsys.readouterr()
        assert code == 0, output.err
        return cast(Json, json.loads(output.out))

    return run


def _baseline(read: Read, example: Json, verifier: Path) -> None:
    exchange = ["audit-baseline", "--exchange", str(COPY / example["path"])]
    result = read(exchange)
    usage = read([*exchange, "--view", "usage"])
    producer_total = usage["producer_cost_total"]
    outcomes = Counter((item["availability"], item["value"]) for item in result["items"])
    assert example["facts"] == {
        "planned": result["population"]["planned_count"],
        "observed_true": outcomes["observed", True],
        "observed_false": outcomes["observed", False],
        "missing": outcomes["missing", None],
        "usage": usage["usage_counts"],
        "cost_total": {
            "status": producer_total["status"],
            "value": producer_total["value_usd"],
            "source": producer_total["source"],
        },
    }


def _outcome(outcome: Json) -> str:
    if outcome["status"] == "observed":
        return "observed_true" if outcome["verifier_value"] else "observed_false"
    return cast(str, outcome["status"])


def _paired(read: Read, example: Json, verifier: Path) -> None:
    exchange = str(COPY / example["path"])
    result = read(
        ["audit-trajectory", "--exchange", exchange, "--goppi-executable", str(verifier)]
    )
    outcomes = Counter(
        (pair["key"]["stage"], arm, _outcome(pair[arm]["outcome"]))
        for pair in result["comparisons"]
        for arm in ARMS
    )
    names = ("observed_true", "observed_false", "endpoint_failure", "missing")
    # Only execution v2 declares the thinking level.
    declared = result.get("producer_declarations", {}).get("runner")
    thinking_level = (
        {}
        if declared is None
        else {
            "thinking_level": {
                "value": declared["thinking_level"],
                "source": declared["thinking_level_source"],
            }
        }
    )
    assert example["facts"] == {
        **thinking_level,
        "row_count": result["populations"]["paired_rows"],
        "cycle_status": result["cycle"]["status"],
        "capture_counts": result["capture_counts"],
        "stages": [
            {
                "stage": stage["stage"],
                "execution_status": stage["execution_status"],
                "rows": stage["paired_rows"],
                "outcomes": {
                    arm: {name: outcomes[stage["stage"], arm, name] for name in names}
                    for arm in ARMS
                },
            }
            for stage in result["stages"]
        ],
    }


def _authoring(read: Read, example: Json, verifier: Path) -> None:
    exchange = str(COPY / example["path"])
    result = read(["audit-authoring", "--exchange", exchange, "--goppi-executable", str(verifier)])
    assert example["facts"] == {
        "state": result["state"],
        "approval_recorded": result["approval"] is not None,
        "generation_recorded": result["generation"] is not None,
    }


def _operator_answer(read: Read, example: Json, verifier: Path) -> None:
    result = read(["inspect-result", str(COPY / example["path"] / "evidence-result.json")])
    counts = dict(result["availability_counts"])
    assert example["facts"] == {"planned": counts.pop("total"), **counts}
    assert result["checks"]["item_invariants"] == "valid"


def _common_statistics(read: Read, example: Json, verifier: Path) -> None:
    fixture = _load(COPY / example["path"])
    names = ("input", "policy")
    for name in names:
        (verifier.parent / f"{name}.json").write_text(json.dumps(fixture[name]), encoding="utf-8")
    options = [value for name in names for value in (f"--{name}", f"{verifier.parent}/{name}.json")]
    assert read(["statistics-paired", *options])["result"] == fixture["expected"]


def _common_report(read: Read, example: Json, verifier: Path) -> None:
    inputs = example["inputs"]
    options = {
        "--exchange": COPY / inputs["exchange"],
        "--stage": inputs["stage"],
        "--split": inputs["split"],
        "--policy": COPY / inputs["policy"],
        "--goppi-executable": verifier,
    }
    argv = [str(value) for option in options.items() for value in option]
    assert read(["statistics-paired", *argv]) == _load(COPY / example["path"])


def _paired_result(read: Read, example: Json, verifier: Path) -> None:
    root = COPY / example["path"]
    recorded = _load(root / "paired/result.json")
    execution = _load(root / "paired/execution.json")
    manifest_sha256 = importer.sha256((root / "manifest.json").read_bytes()).removeprefix(
        "sha256:"
    )
    result = read(
        [
            "check-result",
            "--exchange",
            str(root),
            "--expected-manifest-sha256",
            manifest_sha256,
        ]
    )
    assert result["schema"] == "eosa.result_check.v1"
    assert (result["status"], result["reasons"], result["differences"]) == ("passed", [], [])
    assert result["manifest"] == {"sha256": manifest_sha256, "reference": "matched"}
    assert result["goppi"] == {
        "version": execution["export_build"]["package_version"],
        "result": recorded["result"],
        "reason": recorded["reason"],
        "stage": recorded["stage"],
    }
    assert result["recomputed"] == {
        "result": recorded["result"],
        "reason": recorded["reason"],
        "stage": recorded["stage"],
        "notices": recorded["notices"],
    }
    accepted = recorded["result"] in ("better", "not_worse") and all(
        mark is not False for mark in recorded["other_claims_passed"].values()
    )
    assert result["conclusion"] == ("human_review_required" if accepted else "rejected")
    assert result["merge_authorized"] is False


def _common_input_v2(read: Read, example: Json, verifier: Path) -> None:
    path = COPY / example["path"] / "common-input.json"
    document = _load(path)
    policy = verifier.parent / f"policy-{example['name']}.json"
    generated = read(
        [
            "statistics-paired",
            "--input",
            str(path),
            "--make-policy",
            "--seed-hex",
            "00" * 32,
            "--replicates",
            "64",
            "--independent-units",
            "--sign-flip-invariance",
        ]
    )
    policy.write_text(json.dumps(generated), encoding="utf-8")
    report = read(["statistics-paired", "--input", str(path), "--policy", str(policy)])
    assert report["schema"] == "goppi_eosa.paired_binary_common_report.v4"
    assert report["result"]["schema"] == "goppi_eosa.paired_binary_common_result.v4"
    assert report["paired_input"] == {
        "schema": document["schema"],
        "one_means": document["one_means"],
        "source": document["source"],
        "mixed_order_kept": document["mixed_order_kept"],
    }
    assert report["selection"] == {
        "stage": document["stage"],
        "split": document["split"],
        "primary_repeat_index": document["primary_repeat_index"],
    }
    slots = [case[arm] for case in document["cases"] for arm in ARMS]
    statuses = Counter(slot["status"] for slot in slots)
    complete = sum(
        all(case[arm]["status"] == "observed" for arm in ARMS) for case in document["cases"]
    )
    assert report["result"]["counts"] == {
        "planned_cases": len(document["cases"]),
        "planned_slots": len(slots),
        "complete_cases": complete,
        "missing_cases": len(document["cases"]) - complete,
        "observed_one_slots": sum(
            slot["status"] == "observed" and slot["value"] == 1 for slot in slots
        ),
        "observed_zero_slots": sum(
            slot["status"] == "observed" and slot["value"] == 0 for slot in slots
        ),
        "endpoint_failure_slots": statuses["endpoint_failure"],
        "missing_slots": statuses["missing"],
        "additional_repeat_slots_excluded": document["additional_repeat_slots_excluded"],
    }


def _external_paired(read: Read, example: Json, verifier: Path) -> None:
    root = COPY / example["path"]
    execution = _load(root / "paired/execution.json")
    verified = _load(COPY / example["verifier"]["result"])["data"]
    policy = verifier.parent / f"external-policy-{example['name']}.json"
    policy.write_text(
        json.dumps(
            generate_common_policy(
                len(execution["case_ids"]),
                bytes(32),
                replicates=64,
                asserted_assumptions=frozenset(ASSUMPTIONS),
            )
        ),
        encoding="utf-8",
    )
    report = read(
        [
            "statistics-paired",
            "--external",
            "--exchange",
            str(root),
            "--stage",
            execution["stage"],
            "--split",
            execution["split"],
            "--policy",
            str(policy),
            "--goppi-executable",
            str(verifier),
        ]
    )
    assert report["schema"] == "eosa.statistics_paired_external_report.v1"
    assert report["comparison_result"] == "not_given_description_only"
    assert report["source"]["verified"] is True
    assert report["source"]["paired_manifest_digest"] == verified["paired_manifest_digest"]
    assert (
        report["source"]["trajectory_manifest_digest"] == verified["trajectory_manifest_digest"]
    )
    assert report["source"]["row_count"] == verified["row_count"]
    origin = verified["origin_counts"]
    assert report["grading"] == {
        "planned_slots": verified["row_count"],
        "transcribed_slots": origin["transcribed"],
        "recomputed_slots": origin["recomputed"],
        "not_evaluated_slots": origin["not_evaluated"],
        "transcription_scope": origin["transcription_coverage"],
    }
    rows = list(_documents("paired/rows.jsonl", root))
    by_case: dict[str, dict[str, Json]] = {}
    for row in rows:
        by_case.setdefault(row["case_id"], {})[row["arm"]] = row["result"]
    complete = sum(
        all(by_case[case_id][arm]["status"] == "observed" for arm in ARMS)
        for case_id in execution["case_ids"]
    )
    statuses = Counter(row["result"]["status"] for row in rows)
    assert report["result"]["counts"] == {
        "planned_cases": len(execution["case_ids"]),
        "planned_slots": len(rows),
        "complete_cases": complete,
        "missing_cases": len(execution["case_ids"]) - complete,
        "observed_one_slots": sum(
            row["result"]["status"] == "observed" and row["result"]["scored_value"] is True
            for row in rows
        ),
        "observed_zero_slots": sum(
            row["result"]["status"] == "observed" and row["result"]["scored_value"] is False
            for row in rows
        ),
        "endpoint_failure_slots": statuses["endpoint_failure"],
        "missing_slots": statuses["missing"],
        "additional_repeat_slots_excluded": 0,
    }
    assert report["result"]["state"] == (
        "measured" if complete == len(execution["case_ids"]) else "not_measured"
    )


READERS: dict[str, Callable[[Read, Json, Path], None]] = {
    "baseline-case-exchange.v2": _baseline,
    "paired-run-exchange.v1": _paired,
    "paired-run-exchange.v2": _paired,
    "evalset-authoring-exchange.v1": _authoring,
    "operator-answer-exchange.v1": _operator_answer,
    "paired-binary-common.v1": _common_statistics,
    "paired-binary-common-report.v1": _common_report,
    "paired-binary-common.v3": _common_statistics,
    "paired-binary-common-report.v3": _common_report,
    "paired-run-exchange.v4": _paired_result,
    "paired-binary-common-input.v2": _common_input_v2,
    "external-paired-exchange.v1": _external_paired,
}


def test_the_copy_has_exactly_the_pinned_bytes() -> None:
    assert importer.copy_problems(COPY) == []


def test_every_contract_format_has_a_reader() -> None:
    assert [entry["id"] for entry in CONTRACT["formats"]] == list(READERS)


def test_eosa_schemas_equal_the_contract_copies() -> None:
    assert eosa_schema_problems(ROOT) == []


@pytest.mark.parametrize("entry,example", EXAMPLES)
def test_eosa_reads_the_example_as_recorded(
    entry: Json,
    example: Json,
    verifier: Path,
    read: Read,
    capsys: pytest.CaptureFixture[str],
) -> None:
    if example["verdict"] == "accepted":
        assert schema_problems(entry, example) == []
        READERS[entry["id"]](read, example, verifier)
        return
    # eosa finds the fault itself. It does not need the Goppi verifier to refuse the example.
    exchange = str(COPY / example["path"])
    argv = ["audit-authoring", "--exchange", exchange, "--goppi-executable", str(verifier)]
    assert main([*argv, "--json"]) == ERROR_EXIT
    assert json.loads(capsys.readouterr().err)["code"] == "INPUT_BINDING_MISMATCH"


# The cases below change one side. Each change must make the gate or the import fail.


BASELINE_SCHEMA = "exchange-contract/schemas/goppi.baseline_case_exchange.v2"
PAIRED_SCHEMA = "exchange-contract/schemas/goppi.paired_run_exchange.v2"


def test_eosa_pins_the_extended_schemas_of_the_contract() -> None:
    claims = CONTRACT["schemas"]
    assert {
        BASELINE_SCHEMA: goppi_baseline.EXTENDED_SCHEMA_DIGEST,
        PAIRED_SCHEMA: goppi_trajectory.EXTENDED_PAIRED_SCHEMA_DIGEST,
    } == {
        name: importer.sha256((COPY / f"{name}.extended.schema.json").read_bytes())
        for name in (BASELINE_SCHEMA, PAIRED_SCHEMA)
        if f"{name}.extended.schema.json" in claims
    }


def _example(format_id: str, name: str) -> tuple[Json, Json]:
    entry = next(item for item in CONTRACT["formats"] if item["id"] == format_id)
    return entry, next(item for item in entry["examples"] if item["name"] == name)


@pytest.mark.parametrize(
    "format_id,name",
    [
        ("baseline-case-exchange.v2", "cost-unknown"),
        ("baseline-case-exchange.v2", "declared-cost"),
        ("paired-run-exchange.v2", "not-sent"),
    ],
)
def test_the_base_schema_refuses_an_example_with_a_new_value(format_id: str, name: str) -> None:
    entry, example = _example(format_id, name)
    without_override = {key: item for key, item in example.items() if key != "schema_overrides"}
    problems = schema_problems(entry, without_override)
    assert any(problem.endswith("schema bytes differ") for problem in problems)
    assert any(": refused by " in problem for problem in problems)


@pytest.mark.parametrize(
    "name,variant", [("cost-unknown", ""), ("declared-cost", ""), ("mixed", ".extended")]
)
def test_a_baseline_with_the_other_schema_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], name: str, variant: str
) -> None:
    """Goppi makes both hashes again here, so only the schema and its content disagree."""
    _, example = _example("baseline-case-exchange.v2", name)
    exchange = tmp_path / "exchange"
    shutil.copytree(COPY / example["path"], exchange)
    schema = (COPY / f"{BASELINE_SCHEMA}{variant}.schema.json").read_bytes()
    (exchange / "schema.json").write_bytes(schema)
    manifest = _load(exchange / "manifest.json")
    claim = next(item for item in manifest["files"] if item["path"] == "schema.json")
    claim.update(sha256=importer.sha256(schema), bytes=len(schema))
    del manifest["content_digest"]
    manifest["content_digest"] = length_prefixed_digest(
        ("goppi:baseline-case-exchange-manifest:v2", canonical_bytes(manifest).decode())
    )
    (exchange / "manifest.json").write_bytes(canonical_bytes(manifest) + b"\n")
    for view in ("outcomes", "usage"):
        argv = ["audit-baseline", "--exchange", str(exchange), "--view", view, "--json"]
        assert main(argv) == ERROR_EXIT
        assert json.loads(capsys.readouterr().err)["reason"] == "BASELINE_SCHEMA_CONTENT_MISMATCH"


def _analyze(root: Path, *, schema: str | None = None, **runner: object) -> Json:
    """Analyze an exchange without its verifier, with other schema bytes or runner values."""
    execution = _load(root / "paired/execution.json")
    execution["source"]["runner_declaration"].update(runner)
    identities = {
        name: (importer.sha256((root / name).read_bytes()), (root / name).stat().st_size)
        for name in goppi_trajectory.MEMBERS
    }
    if schema is not None:
        data = (COPY / schema).read_bytes()
        identities["paired/schema.json"] = (importer.sha256(data), len(data))
    rows = tuple(_documents("paired/rows.jsonl", root))
    trajectory = _load(root / "trajectory/trajectory.json")
    result = goppi_trajectory.analyze_goppi_trajectory(execution, rows, trajectory, identities)
    return cast(Json, result)


@pytest.mark.parametrize("name,variant", [("not-sent", ""), ("retained", ".extended")])
def test_a_paired_run_with_the_other_schema_is_refused(name: str, variant: str) -> None:
    _, example = _example("paired-run-exchange.v2", name)
    root = COPY / example["path"]
    assert _analyze(root)["state"] == "analyzed"
    with pytest.raises(
        goppi_trajectory.TrajectoryError, match="TRAJECTORY_SCHEMA_CONTENT_MISMATCH"
    ):
        _analyze(root, schema=f"{PAIRED_SCHEMA}{variant}.schema.json")


@pytest.mark.parametrize(
    "level,source",
    [("max", "not_sent"), (None, "plan"), (None, "runner_default"), (None, None)],
)
def test_a_mixed_thinking_level_is_refused(level: str | None, source: str | None) -> None:
    entry, example = _example("paired-run-exchange.v2", "not-sent")
    root = COPY / example["path"]
    execution = _load(root / "paired/execution.json")
    execution["source"]["runner_declaration"].update(
        thinking_level=level, thinking_level_source=source
    )
    base = entry["members"]["paired/schema.json"]["copy_of"]
    schema = _load(COPY / example["schema_overrides"][base])
    validator = Draft202012Validator(schema["$defs"]["execution"])
    assert not validator.is_valid(execution)  # pyright: ignore[reportUnknownMemberType]
    with pytest.raises(goppi_trajectory.TrajectoryError):
        _analyze(root, thinking_level=level, thinking_level_source=source)


def test_a_changed_or_added_file_breaks_the_pin(tmp_path: Path) -> None:
    copy = tmp_path / "copy"
    shutil.copytree(COPY, copy)
    note = copy / "exchange-contract/examples/note.txt"
    note.write_text("unlisted\n", encoding="utf-8")
    assert importer.copy_problems(copy) == [
        "exchange-contract/examples/note.txt: not in the contract"
    ]
    name = "exchange-contract/schemas/goppi.paired_run_exchange.v2.schema.json"
    (copy / name).write_bytes((copy / name).read_bytes() + b" ")
    assert importer.copy_problems(copy) == [f"{name}: bytes differ from the contract"]


def _goppi_checkout(tmp_path: Path) -> Path:
    fixtures = tmp_path / "goppi/fixtures"
    shutil.copytree(COPY, fixtures, ignore=shutil.ignore_patterns("pins.json", "SOURCE.md"))
    return fixtures


def _rewrite_contract(fixtures: Path) -> str:
    """Do what the Goppi write command does: record the new hashes in the contract."""
    path = fixtures / "exchange-contract/contract.json"
    contract = _load(path)
    for name, claim in contract["files"].items():
        data = (fixtures / name).read_bytes()
        claim.update(sha256=importer.sha256(data), bytes=len(data))
    path.write_text(json.dumps(contract, indent=2) + "\n", encoding="utf-8")
    return cast(str, importer.sha256(path.read_bytes()))


def test_a_goppi_format_change_needs_a_new_import(tmp_path: Path) -> None:
    target = tmp_path / "target"
    shutil.copytree(COPY, target)
    fixtures = _goppi_checkout(tmp_path)
    entry = next(item for item in CONTRACT["formats"] if item["id"] == "baseline-case-exchange.v2")
    export = fixtures / entry["examples"][0]["path"] / "export.json"
    document = _load(export)
    document["planned_case_total"] = document.pop("counts")
    export.write_text(json.dumps(document), encoding="utf-8")
    digest = _rewrite_contract(fixtures)

    pins = _load(COPY / "pins.json")
    with pytest.raises(importer.ContractError, match="not " + pins["contract_sha256"]):
        importer.import_contract(
            fixtures.parent, pins["contract_sha256"], pins["source_commit"], target
        )
    assert importer.copy_problems(target) == []

    importer.import_contract(fixtures.parent, digest, "0" * 40, target)
    assert importer.copy_problems(target) == []
    example = target / entry["examples"][0]["path"]
    (example / "scope.json").unlink()
    assert schema_problems(entry, entry["examples"][0], target) == [
        "export.json: refused by "
        "exchange-contract/schemas/goppi.baseline_case_exchange.v2.schema.json#/$defs/export",
        "scope.json: missing",
    ]
    assert main(["audit-baseline", "--exchange", str(example), "--json"]) == ERROR_EXIT


def test_an_eosa_schema_change_differs_from_the_contract(tmp_path: Path) -> None:
    shutil.copytree(ROOT / "contracts", tmp_path / "contracts")
    name = "contracts/goppi_eosa.paired_binary_common_report.v1.schema.json"
    schema = _load(tmp_path / name)
    schema["required"].remove("limitations")
    (tmp_path / name).write_text(json.dumps(schema), encoding="utf-8")
    assert eosa_schema_problems(tmp_path) == [f"{name}: differs from the contract"]


def test_a_changed_fact_is_not_read_as_recorded(verifier: Path, read: Read) -> None:
    for entry in CONTRACT["formats"]:
        example = entry["examples"][0]
        if "facts" not in example:
            continue
        changed = {**example, "facts": {**example["facts"], next(iter(example["facts"])): "x"}}
        with pytest.raises(AssertionError):
            READERS[entry["id"]](read, changed, verifier)


@pytest.mark.parametrize("name", ["../outside", "/absolute", "a//b", "./a", ""])
def test_a_contract_path_stays_in_the_copy(tmp_path: Path, name: str) -> None:
    fixtures = _goppi_checkout(tmp_path)
    path = fixtures / "exchange-contract/contract.json"
    contract = _load(path)
    contract["files"][name] = {"sha256": importer.sha256(b""), "bytes": 0}
    path.write_text(json.dumps(contract), encoding="utf-8")
    with pytest.raises(importer.ContractError, match="not a relative contract path"):
        importer.contract_files(fixtures, importer.sha256(path.read_bytes()))
