"""The exchange check reads only the exchange bytes and refuses each changed copy."""

from __future__ import annotations

import json
import socket
import subprocess
from pathlib import Path
from typing import Any

import pytest
from _goppi_exchanges import (
    ACCEPTED,
    CASES,
    CONTRACT,
    EXAMPLES,
    LARGE_INTEGERS,
    MEMBERS,
    OLDER_V1,
    ROWS,
    SCHEMA,
    VECTOR_SOURCE,
    VECTORS,
    Case,
    parse,
    read,
    retired_schemas,
    seal,
    sha256,
    with_unknown_field,
    write,
)

from eosa.instrument.evidence.goppi_identity import goppi_canonical_bytes
from eosa.instrument.ingest import goppi_exchange_integrity as app
from eosa.instrument.ingest import goppi_result_exchange as result_reader
from eosa.instrument.ingest import local_capture
from eosa.instrument.ingest.goppi_trajectory import MAX_FAMILY_BYTES, trajectory_member_limits


@pytest.fixture(autouse=True)
def no_process_or_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("the exchange check must not start a process or open a socket")

    monkeypatch.setattr(subprocess, "Popen", refuse)
    monkeypatch.setattr(socket, "socket", refuse)


def _reason(result: app.ExchangeIntegrity) -> str | None:
    return None if result.refusal is None else result.refusal.reason


@pytest.mark.parametrize("name", EXAMPLES)
def test_contract_example_gives_the_facts_that_goppi_reported(name: str) -> None:
    facts = app.check_goppi_exchange(EXAMPLES[name]).facts
    recorded = json.loads(EXAMPLES[name].with_suffix(".verify-result.json").read_bytes())["data"]
    companion = recorded["trajectory"]
    assert facts is not None
    assert (facts.format, facts.format) == (recorded["format"], companion["format"])
    assert facts.cycle_status == recorded["cycle_status"]
    assert facts.row_count == recorded["row_count"]
    assert facts.paired_manifest_digest == recorded["manifest_digest"]
    assert facts.trajectory_manifest_digest == companion["manifest_digest"]
    assert dict(facts.availability_counts) == companion["availability_counts"]
    assert facts.capture_profile == companion["capture_profile"]


@pytest.mark.parametrize("name", ACCEPTED)
def test_unchanged_exchange_is_consistent_and_stays_unchanged(name: str, tmp_path: Path) -> None:
    root = tmp_path / "exchange"
    write(read(ACCEPTED[name]), root)
    before = {path: path.stat().st_mtime_ns for path in root.rglob("*")}
    result = app.check_goppi_exchange(root)
    assert result.consistent
    assert (result.scope, result.source_authentication) == (
        "self_consistent_content_closure",
        "not_checked",
    )
    assert read(root) == read(ACCEPTED[name])
    assert {path: path.stat().st_mtime_ns for path in root.rglob("*")} == before


@pytest.mark.parametrize("name", OLDER_V1)
def test_older_v1_schema_bytes_are_still_read(name: str) -> None:
    data = read(OLDER_V1[name])
    assert sha256(data[SCHEMA]) != sha256(read(EXAMPLES["v1/retained"])[SCHEMA])
    facts = app.check_goppi_exchange(OLDER_V1[name]).facts
    assert facts is not None
    assert facts.format == "v1"


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.name)
def test_changed_copy(case: Case, tmp_path: Path) -> None:
    root = tmp_path / "exchange"
    case.build(root)
    assert _reason(app.check_goppi_exchange(root)) == case.reason


def test_each_recorded_rejection_has_a_case() -> None:
    recorded = {path.parent.parent.name for path in VECTOR_SOURCE.glob("*-rejections/*/*/*.json")}
    assert recorded == set(VECTORS)


@pytest.mark.parametrize("member", MEMBERS)
@pytest.mark.parametrize("literal", LARGE_INTEGERS, ids=lambda value: value[:22].decode())
def test_large_integer_in_any_file_is_refused(member: str, literal: bytes) -> None:
    """The result is always a refusal, and never an exception."""
    assert _reason(app.check_goppi_exchange_bytes(with_unknown_field(member, literal))) in {
        "EXCHANGE_SHAPE_INVALID",
        "EXCHANGE_JSON_NOT_CANONICAL",
        "EXCHANGE_MANIFEST_DIGEST_MISMATCH",
        "EXCHANGE_SCHEMA_NOT_IN_CONTRACT",
    }


@pytest.mark.parametrize(
    ("value", "text"),
    [
        (9007199254740991, b"9007199254740991"),
        (9007199254740992, b"9007199254740992"),
        (9007199254740993, b"9007199254740992"),
        (9007199254740994, b"9007199254740994"),
        (-9007199254740994, b"-9007199254740994"),
        (9999999999999998, b"9999999999999998"),
        (10000000000000000, b"10000000000000000"),
        (123456789012345678901, b"123456789012345680000"),
        (999999999999999900000, b"999999999999999900000"),
        (1000000000000000000000, b"1e+21"),
    ],
)
def test_large_integer_has_the_ecmascript_text(value: int, text: bytes) -> None:
    assert goppi_canonical_bytes(value, large_integers=True) == text


def test_an_exchange_rewritten_as_a_whole_is_consistent() -> None:
    """The check cannot tell a rewritten record from the original. A pass does not say it can."""
    documents = parse(read(EXAMPLES["v2/complete"]))
    for row in documents[ROWS]:
        row["result"].update(verifier_value=True, scored_value=True)
    result = app.check_goppi_exchange_bytes(seal(documents))
    assert result.consistent
    assert result.source_authentication == "not_checked"


def test_every_paired_schema_of_the_contract_is_accepted() -> None:
    """The next schema that Goppi adds to the contract fails here until eosa reads it."""
    read_versions: set[str] = set()
    result_schemas = {
        "goppi.paired_run_exchange.v4.schema.json": f"sha256:{result_reader.PAIRED_SCHEMA_SHA256}",
        "goppi.paired_run_exchange.manifest.v2.schema.json": sha256(
            (CONTRACT.parents[1] / "goppi-paired-result-exchange-v1/manifest.schema.json")
            .read_bytes()
        ),
    }
    seen_result_schemas: set[str] = set()
    for family, field in (("run", "paired_schemas"), ("trajectory", "trajectory_schemas")):
        for path in (CONTRACT / "schemas").glob(f"goppi.paired_{family}_exchange.*.schema.json"):
            if path.name in result_schemas:
                assert sha256(path.read_bytes()) == result_schemas[path.name], path.name
                seen_result_schemas.add(path.name)
                continue
            version = path.name.split(".")[2]
            contract = app.FORMATS[f"goppi.paired_run_exchange.execution.{version}"]
            assert sha256(path.read_bytes()) in getattr(contract, field), path.name
            read_versions.add(version)
    assert read_versions == {contract.name for contract in app.FORMATS.values()}
    assert seen_result_schemas == set(result_schemas)


def test_retired_schemas_are_the_published_ones() -> None:
    published = {sha256(schema): name for name, (_, _, schema) in retired_schemas().items()}
    assert app.RETIRED_SCHEMAS == published
    accepted = {
        digest
        for item in app.FORMATS.values()
        for digest in item.paired_schemas | item.trajectory_schemas
    }
    assert accepted.isdisjoint(app.RETIRED_SCHEMAS)


def test_limits_equal_the_limits_of_the_existing_reader() -> None:
    assert dict(app.MEMBER_LIMITS) == trajectory_member_limits()
    assert app.FAMILY_MAX_BYTES == MAX_FAMILY_BYTES


@pytest.mark.parametrize("change", ["rewrite", "add", "replace"])
def test_directory_that_changes_during_the_read_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    root = tmp_path / "exchange"
    write(read(EXAMPLES["v2/retained"]), root)
    original = local_capture.read_at
    names: list[str] = []

    def read_then_change(parent: int, parts: list[str], *args: Any) -> bytes:
        data = original(parent, parts, *args)
        names.append("/".join(parts))
        if len(names) == 1:
            path = root / names[0]
            if change == "add":
                (root / "paired/late.txt").write_text("late")
            else:
                other = path if change == "rewrite" else path.with_name("other")
                other.write_bytes(data)
                other.replace(path)
        return data

    monkeypatch.setattr(local_capture, "read_at", read_then_change)
    result = app.check_goppi_exchange(root)
    assert _reason(result) in {"CAPTURE_TOPOLOGY_CHANGED", "CAPTURE_TOPOLOGY_INVALID"}


def test_each_file_is_read_once(monkeypatch: pytest.MonkeyPatch) -> None:
    original = local_capture.read_at
    names: list[str] = []

    def record(parent: int, parts: list[str], *args: Any) -> bytes:
        names.append("/".join(parts))
        return original(parent, parts, *args)

    monkeypatch.setattr(local_capture, "read_at", record)
    assert app.check_goppi_exchange(EXAMPLES["v2/retained"]).consistent
    assert sorted(names) == sorted(MEMBERS)


def test_missing_or_linked_root_is_refused(tmp_path: Path) -> None:
    assert _reason(app.check_goppi_exchange(tmp_path / "none")) == "CAPTURE_ROOT_READ_FAILED"
    link = tmp_path / "link"
    link.symlink_to(EXAMPLES["v2/retained"], target_is_directory=True)
    assert _reason(app.check_goppi_exchange(link)) == "CAPTURE_ROOT_SYMLINK_REJECTED"


def test_bare_paired_directory_is_refused() -> None:
    result = app.check_goppi_exchange(EXAMPLES["v1/retained"] / "paired")
    assert _reason(result) == "CAPTURE_TOPOLOGY_INVALID"


def test_bytes_must_be_the_seven_members_within_their_limits() -> None:
    members = read(EXAMPLES["v2/retained"])
    assert _reason(app.check_goppi_exchange_bytes({**members, "x": b""})) == (
        "EXCHANGE_MEMBERS_INVALID"
    )
    oversized = {**members, SCHEMA: b" " * (app.DOCUMENT_MAX_BYTES + 1)}
    assert _reason(app.check_goppi_exchange_bytes(oversized)) == "EXCHANGE_BYTE_LIMIT"


def test_refusal_names_a_class_and_a_place_without_source_text() -> None:
    members = read(EXAMPLES["v2/retained"])
    changed = {**members, ROWS: members[ROWS].replace(b"synthetic", b"PRIVATE!!", 1)}
    refusal = app.check_goppi_exchange_bytes(changed).refusal
    assert refusal == app.ExchangeRefusal(
        "INVALID_INPUT", "EXCHANGE_FILE_HASH_MISMATCH", "/paired/manifest.json/files"
    )


def test_result_has_exactly_one_outcome() -> None:
    with pytest.raises(ValueError, match="EXCHANGE_INTEGRITY_REQUIRES_ONE_OUTCOME"):
        app.ExchangeIntegrity(None, None)
