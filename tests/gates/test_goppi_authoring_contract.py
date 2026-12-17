"""The installed public authoring contract matches its authored schema."""

from __future__ import annotations

from importlib.resources import files
from pathlib import Path
from typing import Any, cast

from eosa.instrument.ingest.schema import packaged_validator

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = "goppi_authoring_review.v1"


def test_packaged_contract_and_trust_limits() -> None:
    authored = (ROOT / "contracts" / f"{SCHEMA}.schema.json").read_bytes()
    packaged = files("eosa").joinpath("_contracts", f"{SCHEMA}.schema.json").read_bytes()
    assert packaged == authored
    schema = cast(dict[str, Any], packaged_validator(SCHEMA).schema)
    trust = schema["properties"]["trust_scope"]["properties"]
    assert trust["private_draft_digest_independently_recomputed"] == {"const": False}
    assert trust["profile_criteria_sealed"] == {"const": False}
