"""Schema refusals expose contract facts without source content."""

from __future__ import annotations

import json

import pytest
from jsonschema import Draft202012Validator

from eosa.cli.evidence import EvidenceError
from eosa.cli.local_json import validate
from eosa.instrument.ingest.schema import packaged_validator


def _refusal(schema: dict[str, object], document: object) -> dict[str, object]:
    with pytest.raises(EvidenceError) as caught:
        validate(Draft202012Validator(schema), document, EvidenceError, "INVALID_INPUT", "/input")
    payload = caught.value.payload
    packaged_validator("evidence_error.v1").validate(payload)  # pyright: ignore[reportUnknownMemberType]
    return payload


def test_dynamic_member_name_and_bad_value_stop_at_declared_parent() -> None:
    payload = _refusal(
        {
            "type": "object",
            "properties": {
                "records": {
                    "type": "object",
                    "patternProperties": {".*": {"type": "string"}},
                }
            },
        },
        {"records": {"PRIVATE_INPUT_KEY": ["PRIVATE_INPUT_VALUE"]}},
    )
    assert payload["schema_failure"] == {
        "path": "/records", "keyword": "type", "expected": "string"
    }
    encoded = json.dumps(payload)
    assert "PRIVATE_INPUT_KEY" not in encoded and "PRIVATE_INPUT_VALUE" not in encoded


@pytest.mark.parametrize(
    "schema,document,keyword",
    [
        ({"enum": ["allowed"] * 65}, 42, "enum"),
        ({"pattern": "A" * 257}, "B", "pattern"),
        ({"oneOf": [{"type": "string"}] * 9}, 42, "oneOf"),
    ],
)
def test_oversized_contract_expectation_is_omitted(
    schema: dict[str, object], document: object, keyword: str
) -> None:
    payload = _refusal(schema, document)
    assert payload["schema_failure"] == {"path": "", "keyword": keyword}


def test_total_expectation_size_is_bounded() -> None:
    payload = _refusal({"enum": ["A" * 200] * 64}, "B")
    assert payload["schema_failure"] == {"path": "", "keyword": "enum"}


def test_null_constant_is_a_reportable_contract_value() -> None:
    payload = _refusal({"const": None}, "PRIVATE_INPUT_VALUE")
    assert payload["schema_failure"] == {"path": "", "keyword": "const", "expected": None}
    assert "PRIVATE_INPUT_VALUE" not in json.dumps(payload)


def test_contract_rejects_details_attached_to_other_reasons() -> None:
    validator = packaged_validator("evidence_error.v1")
    schema_error = _refusal({"type": "string"}, [])
    schema_error["reason"] = "INVALID_JSON_INPUT"
    assert not validator.is_valid(schema_error)  # pyright: ignore[reportArgumentType,reportUnknownMemberType]
    count_error = EvidenceError(
        "INVALID_INPUT",
        "RESULT_ITEM_COUNT_MISMATCH",
        "/items",
        count_mismatch={
            "declared_at": "/population/observed_count",
            "declared": 6,
            "counted": 7,
        },
    ).payload
    validator.validate(count_error)  # pyright: ignore[reportUnknownMemberType]
    count_error["reason"] = "RESULT_COORDINATE_INVALID"
    assert not validator.is_valid(count_error)  # pyright: ignore[reportArgumentType,reportUnknownMemberType]
