"""Generate the closed Goppi baseline usage view from the pure reader vocabulary."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from _schema_compose import nullable, object_schema

from eosa.instrument.evidence.goppi_baseline import (
    AGGREGATE_COST_SOURCES,
    AGGREGATE_COST_STATUSES,
    CASE_COST_SOURCES,
    COST_KNOWN_STATUSES,
    COST_TOTAL_REASONS,
    COST_UNKNOWN,
    MAX_CASES,
    REQUIRED_TOKEN_FIELDS,
    SOURCE_FORMAT,
    TOKEN_FIELDS,
    UNKNOWN_COST_SOURCE,
    USAGE_LIMITATIONS,
    USAGE_SCHEMA,
    USAGE_SOURCES,
    USAGE_STATUSES,
)

JSON = dict[str, Any]
ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / f"contracts/{USAGE_SCHEMA}.schema.json"
NULL: JSON = {"type": "null"}
BOOLEAN: JSON = {"type": "boolean"}
COST: JSON = {"type": "number", "minimum": 0}


def _count(minimum: int, maximum: int) -> JSON:
    return {"type": "integer", "minimum": minimum, "maximum": maximum}


def _when(field: str, values: tuple[str, ...], then: JSON, other: JSON) -> JSON:
    return {
        "if": {"properties": {field: {"enum": list(values)}}},
        "then": {"properties": then},
        "else": {"properties": other},
    }


def _case() -> JSON:
    tokens = _count(0, 2**53 - 1)
    case = object_schema(
        {
            "index": _count(0, MAX_CASES - 1),
            "status": {"enum": list(USAGE_STATUSES)},
            **{field: nullable(tokens) for field in TOKEN_FIELDS},
            "cost_usd": nullable(COST),
            "source": {"enum": list(USAGE_SOURCES)},
            "lower_bound": BOOLEAN,
        }
    )
    case["allOf"] = [
        _when(
            "status",
            (*COST_KNOWN_STATUSES, COST_UNKNOWN),
            {field: tokens for field in REQUIRED_TOKEN_FIELDS},
            {field: NULL for field in REQUIRED_TOKEN_FIELDS},
        ),
        _when("status", COST_KNOWN_STATUSES, {"cost_usd": COST}, {"cost_usd": NULL}),
        _when("status", (COST_UNKNOWN,), {"source": {"const": UNKNOWN_COST_SOURCE}}, {}),
    ]
    return case


def _cost_total() -> JSON:
    reasons: JSON = {
        "type": "array",
        "items": {"enum": list(COST_TOTAL_REASONS)},
        "maxItems": len(COST_TOTAL_REASONS),
        "uniqueItems": True,
    }
    total = object_schema(
        {
            "status": {"enum": ["available", "withheld"]},
            "value_usd": nullable(COST),
            "source": nullable({"enum": list(CASE_COST_SOURCES)}),
            "reasons": reasons,
        }
    )
    total["allOf"] = [
        _when(
            "status",
            ("available",),
            {"value_usd": COST, "source": {"type": "string"}, "reasons": {"maxItems": 0}},
            {"value_usd": NULL, "source": NULL, "reasons": {"minItems": 1}},
        )
    ]
    return total


def build_schema() -> JSON:
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": f"urn:eosa:contract:{USAGE_SCHEMA}",
        "title": USAGE_SCHEMA,
        "description": (
            "Tokens and costs of one Goppi baseline exchange v2, as producer claims. "
            "eosa adds the case costs only if each cost is known, complete and from one source."
        ),
        **object_schema(
            {
                "schema": {"const": USAGE_SCHEMA},
                "view": {"const": "usage"},
                "source": object_schema(
                    {
                        "format": {"const": SOURCE_FORMAT},
                        "manifest_raw_hash": {
                            "type": "string",
                            "pattern": "^sha256:[0-9a-f]{64}$",
                        },
                        "runner_profile": {"type": "string", "minLength": 1, "maxLength": 128},
                    }
                ),
                "planned_count": _count(1, MAX_CASES),
                "usage_counts": object_schema(
                    {status: _count(0, MAX_CASES) for status in USAGE_STATUSES}
                ),
                "cases": {
                    "type": "array",
                    "items": _case(),
                    "minItems": 1,
                    "maxItems": MAX_CASES,
                },
                "cost_total": _cost_total(),
                "producer_cost_total": object_schema(
                    {
                        "status": {"enum": list(AGGREGATE_COST_STATUSES)},
                        "value_usd": nullable(COST),
                        "source": {"enum": list(AGGREGATE_COST_SOURCES)},
                        "lower_bound": BOOLEAN,
                    }
                ),
                "limitations": {"const": list(USAGE_LIMITATIONS)},
            }
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    raw = (json.dumps(build_schema(), ensure_ascii=False, indent=2) + "\n").encode()
    if args.check:
        if not TARGET.exists() or TARGET.read_bytes() != raw:
            print(f"{TARGET.name} is stale")
            return 1
    else:
        TARGET.write_bytes(raw)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
