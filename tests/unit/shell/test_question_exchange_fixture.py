"""Check the schemas and the samples of the paired exchange with a result."""

from __future__ import annotations

import json
from typing import Any, cast

import _question_exchanges as exchanges
import pytest
from jsonschema import Draft202012Validator

FILES = exchanges.fixture()
PAIRED = cast(dict[str, Any], json.loads(FILES["schema.json"]))["$defs"]
OUTER = json.loads(FILES["manifest.schema.json"])
TRAJECTORY = json.loads((exchanges.EXAMPLE / exchanges.TRAJECTORY_SCHEMA).read_bytes())["documents"]
SAMPLES = exchanges.goppi_samples()
# Each paired example of the exchange contract that goppi published.
PUBLISHED = sorted(
    exchanges.EXAMPLE.parent.parent.glob("paired-run-exchange.*/*/paired/rows.jsonl")
)


def _fits(schema: Any, document: Any) -> bool:
    return cast(bool, cast(Any, Draft202012Validator(schema)).is_valid(document))


def test_the_committed_files_are_the_files_that_the_builder_makes() -> None:
    root = exchanges.FIXTURE
    found = {path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file()}
    assert found == set(FILES)
    assert all((root / name).read_bytes() == data for name, data in FILES.items())


@pytest.mark.parametrize("name", SAMPLES)
def test_each_sample_fits_the_schemas(name: str) -> None:
    documents = exchanges.build(
        exchanges.load_reference(), SAMPLES[name]["input"], tables=exchanges.tables()
    )
    members = exchanges.seal(documents, FILES["schema.json"])
    checked = [
        (PAIRED["execution"], documents[exchanges.EXECUTION]),
        (PAIRED["result"], documents[exchanges.RESULT]),
        (PAIRED["manifest"], json.loads(members[exchanges.PAIRED_MANIFEST])),
        (OUTER, json.loads(members[exchanges.MANIFEST])),
        (TRAJECTORY["trajectory"], json.loads(members[exchanges.TRAJECTORY])),
        (TRAJECTORY["manifest"], json.loads(members[exchanges.TRAJECTORY_MANIFEST])),
    ]
    for schema, document in checked:
        assert _fits(schema, document)
    assert all(_fits(PAIRED["row"], value) for value in documents[exchanges.ROWS])


@pytest.mark.parametrize("path", PUBLISHED, ids=lambda path: "/".join(path.parts[-4:-2]))
def test_the_two_arms_of_a_case_have_different_evidence(path: Any) -> None:
    """The digest is the `run` of a slot, also for a slot without an outcome."""
    rows = [json.loads(line) for line in path.read_bytes().splitlines()]
    arms: dict[tuple[str, int, str], dict[str, str]] = {}
    for row in rows:
        key = (row["stage"], row["repeat_index"], row["case_id"])
        arms.setdefault(key, {})[row["arm"]] = row["evidence_digest"]
    assert arms
    for found in arms.values():
        assert found["baseline"] != found["candidate"]
        assert all(value.startswith("sha256:") for value in found.values())


def test_a_published_example_has_a_slot_without_an_outcome() -> None:
    """No published example has the reason `not_started`, so `infra` is the nearest case."""
    reasons = {
        json.loads(line)["result"].get("reason")
        for path in PUBLISHED
        for line in path.read_bytes().splitlines()
    }
    assert "infra" in reasons


def test_the_contract_of_the_manifest_is_the_schema_of_the_samples() -> None:
    name = "goppi.paired_run_exchange.manifest.v2"
    contract = json.loads((exchanges.ROOT / f"contracts/{name}.schema.json").read_bytes())
    assert {key: contract[key] for key in OUTER} == OUTER
    assert set(contract) - set(OUTER) == {"$id", "title", "description"}
