"""Make the schemas of the paired exchange with a result from those of exchange v2.

`docs/contract/GOPPI_PAIRED_RESULT_EXCHANGE_V1.md` says what is new and why.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Final

from eosa.instrument.evidence.goppi_identity import goppi_canonical_bytes

SAFE: Final = 2**53 - 1
FILE_MAX_BYTES: Final = 64 * 1024 * 1024
READINGS: Final = (
    "blanks_for",
    "blanks_against",
    "strict",
    "strict_without_blanks",
    "recorded_without_blanks",
)
STOP_REASONS: Final = ("agent_timeout", "agent_budget", "agent_build", "agent_answer")
MISSING_REASONS: Final = (
    "infra",
    "verifier_infra",
    "exhausted_retries",
    "not_started",
    "unplanned_image",
    "abstained",
)
NOT_RUN_REASONS: Final = (
    "earlier_stage_not_passed",
    "earlier_stage_partial_stop",
    "earlier_stage_budget_stop",
    "earlier_stage_hard_failure",
)

type Schema = dict[str, Any]

TEXT: Final[Schema] = {"type": "string"}
FLAG: Final[Schema] = {"type": "boolean"}
FLAG_OR_NULL: Final[Schema] = {"type": ["boolean", "null"]}
NAME: Final[Schema] = {"type": "string", "pattern": "^[a-z][a-z0-9_]{0,127}$"}
STAGE: Final[Schema] = {"enum": ["held_in", "held_out"]}


def _object(properties: Schema, optional: tuple[str, ...] = ()) -> Schema:
    return {
        "type": "object",
        "properties": properties,
        "required": [name for name in properties if name not in optional],
        "additionalProperties": False,
    }


def _count(minimum: int = 0) -> Schema:
    return {"type": "integer", "minimum": minimum, "maximum": 10_000}


def _or_null(schema: Schema) -> Schema:
    return {"anyOf": [schema, {"type": "null"}]}


def _comparison() -> Schema:
    """The types only. The table of refusals of the comparison question has the values."""
    marks = {"screen_passed": FLAG, "other_claims_passed": FLAG}
    return _object(
        {
            "one_means": TEXT,
            "question": TEXT,
            "error_per_direction": TEXT,
            "improvement_threshold": TEXT,
            "margin": TEXT,
            "missing_outcomes": TEXT,
            "minimum_pairs": {"type": "number", "minimum": -SAFE, "maximum": SAFE},
            "screen_requires": {"type": "array", "items": TEXT, "uniqueItems": True},
            "maximum_case_drop_rate": TEXT,
            "independence_declared": FLAG_OR_NULL,
            "third_arm": FLAG,
            "has_groups": FLAG,
            "mixed_order_kept": FLAG_OR_NULL,
            "stages": _object(
                {
                    "held_in": {"anyOf": [_object(marks), _object({})]},
                    "held_out": {"anyOf": [_object({"other_claims_passed": FLAG}), _object({})]},
                }
            ),
        },
        optional=(
            "one_means",
            "question",
            "error_per_direction",
            "improvement_threshold",
            "margin",
            "missing_outcomes",
            "minimum_pairs",
            "maximum_case_drop_rate",
        ),
    )


def _result() -> Schema:
    arm = _object(
        {
            "failed": _count(),
            "stopped": _object({reason: _count() for reason in STOP_REASONS}),
            "blanks": _object({reason: _count(1) for reason in MISSING_REASONS}, MISSING_REASONS),
        }
    )
    changes = _object({"improved": _count(), "worsened": _count()})
    counts = _object(
        {
            "stage": STAGE,
            "planned_cases": _count(1),
            "rule": {"enum": ["cases", "groups"]},
            "units": _count(1),
            "readings": _object({reading: changes for reading in READINGS}),
            "slots": _object({"baseline": arm, "candidate": arm}),
            "other_repeat_outcomes": _count(),
        }
    )
    version = {"type": "string", "pattern": r"^\d{1,9}\.\d{1,9}\.\d{1,9}[0-9a-z.+-]{0,64}$"}
    return _object(
        {
            "schema": {"const": "goppi.comparison_result.v1"},
            "producer": _object({"name": {"const": "goppi"}, "version": version}),
            "comparison_rule": {"const": "goppi_eosa.comparison_question.v1"},
            "question": {"enum": ["improvement", "non_regression"]},
            "result": NAME,
            "reason": NAME,
            "stage": STAGE,
            "screen_passed": FLAG_OR_NULL,
            "other_claims_passed": _object({"held_in": FLAG_OR_NULL, "held_out": FLAG_OR_NULL}),
            "notices": {"type": "array", "items": NAME, "uniqueItems": True, "maxItems": 16},
            "counts": _or_null(counts),
            "other_stage_counts": _or_null(counts),
        }
    )


def _remove(schema: Schema, name: str) -> None:
    del schema["properties"][name]
    schema["required"].remove(name)


def paired_schema(v2: Path) -> bytes:
    """Give the bytes of `paired/schema.json`, from the wider of the two schemas of v2."""
    document = json.loads(v2.read_bytes())
    row, execution = document["$defs"]["row"], document["$defs"]["execution"]
    row["properties"]["schema"]["const"] = "goppi.paired_run_exchange.row.v3"
    observed, _scalar, failure, missing = row["properties"]["result"]["anyOf"]
    failure["properties"]["reason"]["enum"] = list(STOP_REASONS)
    missing["properties"]["reason"]["enum"] = list(MISSING_REASONS)
    row["properties"]["result"]["anyOf"] = [observed, failure, missing]
    execution["properties"]["schema"]["const"] = "goppi.paired_run_exchange.execution.v4"
    # The result is only in result.json, so no other field states a conclusion.
    _remove(execution["properties"]["source"], "cycle_status")
    for stage in execution["properties"]["stages"]["items"]["oneOf"]:
        _remove(stage, "classification")
        _remove(stage, "decision_digest")
        if stage["properties"]["execution_status"]["const"] == "not_run":
            stage["properties"]["not_run_reason"]["enum"] = list(NOT_RUN_REASONS)
    execution["properties"]["comparison"] = _comparison()
    execution["required"].append("comparison")
    document["$defs"]["result"] = _result()
    document["files"]["result.json"] = {"$ref": "#/$defs/result"}
    return goppi_canonical_bytes(document) + b"\n"


def outer_manifest_schema(files: tuple[str, ...]) -> Schema:
    digest = {"type": "string", "pattern": "^sha256:[a-f0-9]{64}$"}
    size = {"type": "integer", "minimum": 0, "maximum": FILE_MAX_BYTES}
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        **_object(
            {
                "schema": {"const": "goppi.paired_run_exchange.manifest.v2"},
                "status": {"const": "complete"},
                "files": {
                    "type": "array",
                    "minItems": len(files),
                    "maxItems": len(files),
                    "prefixItems": [
                        _object({"path": {"const": name}, "sha256": digest, "bytes": size})
                        for name in files
                    ],
                },
            }
        ),
    }
