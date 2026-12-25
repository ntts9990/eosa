"""eosa reads each pinned sample of the Goppi external paired exchange as recorded here."""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any, cast

import pytest
from _repo_paths import repo_root
from jsonschema import Draft202012Validator

from eosa.cli.main import main
from eosa.instrument.evidence.common_paired import ASSUMPTIONS, generate_common_policy

SAMPLES = repo_root(Path(__file__).resolve()) / "fixtures/conformance/goppi-external-paired"
PINS = cast(dict[str, Any], json.loads((SAMPLES / "pins.json").read_bytes()))
# The values that the producer recorded for its format and its three samples.
SCHEMAS = {
    "paired/schema.json": "5ee0e96f5568e2196d729b828311c1eb60111fc6a7e70a0da0d885f5ec921609",
    "trajectory/schema.json": "0396e13adaa6510eb4eb3fe543f581f2bfc747f0538390d8515a69afd6341d92",
}
PRODUCER_LISTS = {
    "complete": "b6d4179bcf1e8a944653d8c0e4400160fef4c888e3d88ebb1227bc065c7f5438",
    "missing": "516254c9708521298d0c77cf5d14c5341e7c4dc4ab84b084345563e00132c6ce",
    "unjudged": "ec1437f13ace63de26dbd9fa3ae3b0afd76d05e21acbf071f13bba87d5abaa19",
}
# Counted by hand: complete cases, missing slots, mismatches, excluded cases, unassessed cases.
FACTS = {
    "complete": (2, 0, 0, 0, 0),
    "missing": (0, 3, 0, 0, 2),
    "unjudged": (0, 4, 0, 0, 2),
    "one-arm-candidate-exclude": (1, 2, 1, 1, 0),
    "one-arm-baseline-exclude": (1, 2, 1, 1, 0),
    "one-arm-candidate-record": (1, 1, 1, 0, 0),
    "one-arm-baseline-record": (1, 1, 1, 0, 0),
}
MEMBERS = {
    "paired/rows.jsonl": ("paired/schema.json", "row"),
    "paired/execution.json": ("paired/schema.json", "execution"),
    "paired/manifest.json": ("paired/schema.json", "manifest"),
    "trajectory/trajectory.json": ("trajectory/schema.json", "document"),
    "trajectory/manifest.json": ("trajectory/schema.json", "manifest"),
}


def _sha(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _files(root: Path) -> dict[str, str]:
    return {
        path.relative_to(root).as_posix(): _sha(path.read_bytes())
        for path in sorted(root.rglob("*")) if path.is_file()
    }


def pin_problems(root: Path) -> list[str]:
    """List each added, missing or changed file."""
    expected = {
        f"exchanges/{name}/{member}": digest
        for name, pin in PINS["exchanges"].items() for member, digest in pin["files"].items()
    } | {
        f"verify-results/{name}.json": pin["verify_result_sha256"]
        for name, pin in PINS["exchanges"].items()
    }
    actual = _files(root)
    for name in ("pins.json", "SOURCE.md"):
        actual.pop(name)
    return sorted(
        name for name in expected.keys() | actual.keys() if expected.get(name) != actual.get(name)
    )


def test_the_samples_have_exactly_the_pinned_bytes() -> None:
    assert pin_problems(SAMPLES) == []
    assert PINS["exchanges"].keys() == FACTS.keys()
    assert PINS["schemas"] == {name: "sha256:" + digest for name, digest in SCHEMAS.items()}
    for name, pin in PINS["exchanges"].items():
        listed = "".join(
            f"{digest.removeprefix('sha256:')}  {pin['list_root']}/{member}\n"
            for member, digest in sorted(pin["files"].items())
        )
        assert pin["list_sha256"] == _sha(listed.encode())
        assert {member: pin["files"][member] for member in SCHEMAS} == PINS["schemas"]
        if name in PRODUCER_LISTS:
            assert pin["list_sha256"] == "sha256:" + PRODUCER_LISTS[name]


@pytest.mark.parametrize("member", sorted(PINS["exchanges"]["complete"]["files"]))
def test_one_changed_or_added_file_breaks_the_pins(tmp_path: Path, member: str) -> None:
    copy = tmp_path / "copy"
    shutil.copytree(SAMPLES, copy)
    path = copy / "exchanges/complete" / member
    path.write_bytes(path.read_bytes() + b" ")
    (copy / "added.json").write_text("{}")
    assert pin_problems(copy) == ["added.json", f"exchanges/complete/{member}"]


@pytest.mark.parametrize("name", FACTS)
def test_each_document_matches_the_producer_schema(name: str) -> None:
    root = SAMPLES / "exchanges" / name
    for member, (schema, key) in MEMBERS.items():
        validator = Draft202012Validator(json.loads((root / schema).read_bytes())[key])
        for line in (root / member).read_bytes().splitlines():
            validator.validate(json.loads(line))  # pyright: ignore[reportUnknownMemberType]


@pytest.mark.parametrize("name", FACTS)
def test_eosa_reads_the_sample_as_recorded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], name: str,
) -> None:
    recorded = (SAMPLES / "verify-results" / f"{name}.json").read_bytes()

    def verify(_verifier: object, _snapshot: Path) -> bytes:
        return recorded

    monkeypatch.setattr("eosa.instrument.ingest.goppi_verifier.GoppiCliVerifier.verify", verify)
    policy = tmp_path / "policy.json"
    policy.write_text(json.dumps(generate_common_policy(
        2, bytes(32), replicates=64, asserted_assumptions=frozenset(ASSUMPTIONS),
    )))
    argv = [
        "statistics-paired", "--external", "--exchange", str(SAMPLES / "exchanges" / name),
        "--stage", "held_out", "--split", "confirm", "--policy", str(policy), "--json",
    ]
    assert main(argv) == 0
    out = capsys.readouterr().out
    report = json.loads(out)
    counts, conditions = report["result"]["counts"], report["conditions"]
    assert FACTS[name] == (
        counts["complete_cases"], counts["missing_slots"], conditions["reported_mismatch_cases"],
        conditions["excluded_mismatch_cases"], conditions["unassessed_cases"],
    )
    assert report["result"]["state"] == ("measured" if name == "complete" else "not_measured")
    path = tmp_path / "report.json"
    path.write_text(out)
    assert main(["statistics-ledger", "--external-report", str(path), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["report"] == report
