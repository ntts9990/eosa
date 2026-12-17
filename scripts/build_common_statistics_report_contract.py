"""Embed the authored common result contract in its strict CLI report contract."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, cast

ROOT = Path(__file__).resolve().parents[1]
RESULT = ROOT / "contracts/goppi_eosa.paired_binary_common_result.v1.schema.json"
REPORT = ROOT / "contracts/goppi_eosa.paired_binary_common_report.v1.schema.json"
SHA = "^sha256:[0-9a-f]{64}$"
LIMITATIONS = [
    "source_authentication_not_independently_verified",
    "independence_not_verified",
    "resampling_declaration_not_verified",
    "statistical_result_advisory",
]


def build() -> dict[str, Any]:
    result = cast(dict[str, Any], json.loads(RESULT.read_text(encoding="utf-8")))
    nested = {key: value for key, value in result.items() if key not in {"$schema", "$id", "title"}}
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "urn:eosa:contract:goppi_eosa.paired_binary_common_report.v1",
        "title": "goppi_eosa.paired_binary_common_report.v1",
        "type": "object",
        "additionalProperties": False,
        "required": ["schema", "source", "policy", "selection", "limitations", "result"],
        "properties": {
            "schema": {"const": "goppi_eosa.paired_binary_common_report.v1"},
            "source": {
                "type": "object",
                "additionalProperties": False,
                "required": [
                    "kind",
                    "identity",
                    "identity_scope",
                    "portable_content_verified",
                    "authentication",
                ],
                "properties": {
                    "kind": {"enum": ["operator_supplied", "verified_goppi_exchange"]},
                    "identity": {"type": "string", "pattern": SHA},
                    "identity_scope": {"enum": ["input_file_bytes", "paired_manifest_content"]},
                    "portable_content_verified": {"type": "boolean"},
                    "authentication": {"const": "not_independently_verified"},
                },
                "allOf": [
                    {
                        "if": {"properties": {"kind": {"const": "operator_supplied"}}},
                        "then": {
                            "properties": {
                                "identity_scope": {"const": "input_file_bytes"},
                                "portable_content_verified": {"const": False},
                            }
                        },
                    },
                    {
                        "if": {"properties": {"kind": {"const": "verified_goppi_exchange"}}},
                        "then": {
                            "properties": {
                                "identity_scope": {"const": "paired_manifest_content"},
                                "portable_content_verified": {"const": True},
                            }
                        },
                    },
                ],
            },
            "policy": {
                "type": "object",
                "additionalProperties": False,
                "required": ["file_sha256"],
                "properties": {"file_sha256": {"type": "string", "pattern": SHA}},
            },
            "selection": {
                "type": "object",
                "additionalProperties": False,
                "required": ["stage", "split", "primary_repeat_index"],
                "properties": {
                    "stage": {"enum": ["same_batch", "held_in", "held_out"]},
                    "split": {"enum": ["explore", "confirm"]},
                    "primary_repeat_index": {"const": 0},
                },
            },
            "limitations": {"const": LIMITATIONS},
            "result": nested,
        },
    }


def main() -> None:
    REPORT.write_text(json.dumps(build(), indent=2, sort_keys=True) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
