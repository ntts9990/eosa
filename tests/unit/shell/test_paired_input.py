"""Version 2 of the paired input: the shared samples, the parser, and the contract file."""

from __future__ import annotations

import copy
import json
import random
from collections.abc import Iterator
from pathlib import Path
from typing import Any, cast

import pytest
from _repo_paths import repo_root
from jsonschema import Draft202012Validator

from eosa.instrument.evidence.common_paired import MAX_CASES
from eosa.instrument.evidence.comparison_lock import ComparisonRefusal
from eosa.instrument.evidence.outcome_classes import slot_class
from eosa.instrument.evidence.paired_input import (
    INPUT_SCHEMA_V2,
    REASONS_V2,
    VALUE_NAMES,
    named_slot,
    outcome_name,
    parse_input_v2,
)
from eosa.instrument.ingest.schema import packaged_validator
from scripts.build_paired_input_contract import SAMPLES, build_input, build_samples

ROOT = repo_root(Path(__file__).resolve())
type Document = dict[str, Any]
DOCUMENT = cast(Document, json.loads(SAMPLES.read_text(encoding="utf-8")))
ROWS = cast(list[Document], DOCUMENT["samples"])
# The contract file cannot say this. Only a reader of two slots can see it.
ONLY_THE_READER = {"case-two-times", "one-run-for-two-versions"}


@pytest.fixture(scope="module")
def schema() -> Draft202012Validator:
    return packaged_validator(INPUT_SCHEMA_V2)


def _is_valid(schema: Draft202012Validator, document: Document) -> bool:
    return bool(cast(Any, schema).is_valid(document))


def _code(document: object) -> str | None:
    try:
        parse_input_v2(document)
    except ComparisonRefusal as refusal:
        return refusal.code
    return None


def test_the_script_makes_the_contract_and_the_samples() -> None:
    assert build_samples() == DOCUMENT
    path = ROOT / f"contracts/{INPUT_SCHEMA_V2}.schema.json"
    assert build_input() == json.loads(path.read_text(encoding="utf-8"))


@pytest.mark.parametrize("row", ROWS, ids=lambda row: row["name"])
def test_each_sample_has_its_code(row: Document, schema: Draft202012Validator) -> None:
    assert _code(row["input"]) == row["code"]
    refused = row["code"] is not None and row["name"] not in ONLY_THE_READER
    assert _is_valid(schema, row["input"]) is not refused


def _places(value: object, path: tuple[Any, ...] = ()) -> Iterator[tuple[Any, ...]]:
    yield path
    items = (
        cast(Document, value).items() if isinstance(value, dict)
        else enumerate(cast(list[object], value)) if isinstance(value, list) else ()
    )
    for key, item in items:
        yield from _places(item, (*path, key))


def _edited(document: Document, path: tuple[Any, ...], value: object) -> Document:
    changed = copy.deepcopy(document)
    holder: Any = changed
    for key in path[:-1]:
        holder = holder[key]
    if value is ...:
        del holder[path[-1]]
    else:
        holder[path[-1]] = value
    return changed


def test_the_parser_and_the_contract_refuse_the_same_files(schema: Draft202012Validator) -> None:
    """Change each place of each accepted sample to values of each type, and remove it."""
    values: tuple[Any, ...] = (
        ..., None, True, 0, 1, 1.0, 1.5, 2, -1, 2**53, "", "pass", "missing", "observed", "infra",
        "agent_build", [], {}, "held_in", "explore",
    )
    draw, checked = random.Random(5), 0
    for row in ROWS:
        if row["code"] is not None:
            continue
        for path in list(_places(row["input"]))[1:]:
            for value in draw.sample(values, 7):
                changed = _edited(row["input"], path, value)
                code = _code(changed)
                accepted = _is_valid(schema, changed)
                assert accepted == (code in (None, "ONE_RUN_FOR_TWO_ARMS")), (path, value, code)
                checked += 1
    assert checked > 1000  # noqa: PLR2004


@pytest.mark.parametrize("one_means", VALUE_NAMES)
def test_each_outcome_has_one_name_and_keeps_its_reason(one_means: str) -> None:
    names = [*VALUE_NAMES[one_means], *(name for names in REASONS_V2.values() for name in names)]
    assert len(set(names)) == len(names)
    for name in names:
        assert outcome_name(named_slot(name, one_means), one_means) == name
    with pytest.raises(ValueError, match="no name"):
        named_slot("asked", one_means)


def test_the_status_of_a_reason_agrees_with_the_outcome_table() -> None:
    for status, reasons in REASONS_V2.items():
        for reason in reasons:
            kind = slot_class(reason, "non_regression", "baseline")
            assert kind == ("stopped" if status == "endpoint_failure" else "blank"), reason


def test_the_largest_input_is_accepted_and_one_more_case_is_not() -> None:
    slot = {"status": "observed", "value": 1, "run": None}
    document = ROWS[0]["input"] | {"cases": [
        {"case_id": f"case-{i}", "baseline": slot, "candidate": slot} for i in range(MAX_CASES)
    ]}
    assert _code(document) is None
    document["cases"].append({"case_id": "one-more", "baseline": slot, "candidate": slot})
    assert _code(document) == "RECORD_FORM_INVALID"
