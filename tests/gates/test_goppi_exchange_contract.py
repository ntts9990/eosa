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
from jsonschema import Draft202012Validator

from eosa.cli.main import main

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


def schema_problems(entry: Json, example: Path, copy: Path = COPY) -> list[str]:
    """List each missing member and each document that its contract schema refuses."""
    problems: list[str] = []
    for member, rule in entry["members"].items():
        if not member.startswith("#") and not (example / member).is_file():
            if not rule.get("optional"):
                problems.append(f"{member}: missing")
            continue
        if "copy_of" in rule:
            if (example / member).read_bytes() != (copy / rule["copy_of"]).read_bytes():
                problems.append(f"{member}: schema bytes differ")
            continue
        # The value at the pointer is a stand-alone schema document.
        validator = Draft202012Validator(_pointer(_load(copy / rule["schema"]), rule["pointer"]))
        for document in _documents(member, example):
            if not validator.is_valid(document):  # pyright: ignore[reportUnknownMemberType]
                problems.append(f"{member}: refused by {rule['schema']}#{rule['pointer']}")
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
    result = read(["audit-baseline", "--exchange", str(COPY / example["path"])])
    outcomes = Counter((item["availability"], item["value"]) for item in result["items"])
    assert example["facts"] == {
        "planned": result["population"]["planned_count"],
        "observed_true": outcomes["observed", True],
        "observed_false": outcomes["observed", False],
        "missing": outcomes["missing", None],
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
    assert example["facts"] == {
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


READERS: dict[str, Callable[[Read, Json, Path], None]] = {
    "baseline-case-exchange.v2": _baseline,
    "paired-run-exchange.v1": _paired,
    "paired-run-exchange.v2": _paired,
    "evalset-authoring-exchange.v1": _authoring,
    "operator-answer-exchange.v1": _operator_answer,
    "paired-binary-common.v1": _common_statistics,
    "paired-binary-common-report.v1": _common_report,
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
        assert schema_problems(entry, COPY / example["path"]) == []
        READERS[entry["id"]](read, example, verifier)
        return
    # eosa finds the fault itself. It does not need the Goppi verifier to refuse the example.
    exchange = str(COPY / example["path"])
    argv = ["audit-authoring", "--exchange", exchange, "--goppi-executable", str(verifier)]
    assert main([*argv, "--json"]) == ERROR_EXIT
    assert json.loads(capsys.readouterr().err)["code"] == "INPUT_BINDING_MISMATCH"


# The cases below change one side. Each change must make the gate or the import fail.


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
    assert schema_problems(entry, example, target) == [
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
