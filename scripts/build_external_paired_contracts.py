"""Compose the advisory external paired report and its single-report ledger."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

if __package__:
    from ._schema_compose import embed_contracts, object_schema, reference, tagged
else:
    from _schema_compose import embed_contracts, object_schema, reference, tagged

from eosa.instrument.evidence.statistics_external_paired import (
    LEDGER_SCHEMA,
    LIMITATIONS,
    MAX_CASES,
    MAX_INFRA_RETRIES,
    MAX_ROWS,
    NOT_EVALUATED,
    ORIGINS,
    REPORT_SCHEMA,
    SCOPE,
    TERMINAL_STATES,
    TRACE_CLAIMS,
    TRANSCRIPTION_SCOPES,
    VERIFIER_ORIGINS,
)

ROOT = Path(__file__).resolve().parents[1]
COMMON = "goppi_eosa.paired_binary_common_result"
SHA = {"type": "string", "pattern": "^sha256:[0-9a-f]{64}$"}


def _contract(name: str, properties: dict[str, Any], definitions: dict[str, Any]) -> dict[str, Any]:
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": f"urn:eosa:contract:{name}",
        "title": name,
        **object_schema({"schema": {"const": name}, **properties}),
        "$defs": definitions,
    }


def build_report() -> dict[str, Any]:
    # A result with two or more reasons has version 3; the versions differ only in `reasons`.
    definitions: dict[str, Any] = {}
    versions = {"v1": "result", "v3": "result_with_reasons"}
    for version, name in versions.items():
        embedded, _ = embed_contracts(
            ROOT, (COMMON,), versions={COMMON: version}, namespaces={COMMON: name}
        )
        definitions |= embedded
    sources: dict[str, Any] = {
        "kind": {"const": "verified_goppi_external_exchange"},
        "verifier_response_schema": {"const": "goppi.external_paired_verification.v1"},
        "verified": {"const": True},
        "format_scope": {"const": SCOPE},
        "row_count": {"type": "integer", "minimum": 2, "maximum": MAX_ROWS},
        "unsupported_units": {"type": "integer", "minimum": 2, "maximum": MAX_ROWS},
        "declared_outcome_origin": {"enum": list(ORIGINS)},
        "verifier_profile": {"enum": list(VERIFIER_ORIGINS)},
        "external_judgment_transcribed": {"type": "boolean"},
        "max_infra_retries": {"type": "integer", "minimum": 0, "maximum": MAX_INFRA_RETRIES},
        "paired_manifest_digest": SHA,
        "trajectory_manifest_digest": SHA,
        "file_sha256": object_schema(
            {
                "paired": object_schema(
                    dict.fromkeys(
                        ("rows.jsonl", "execution.json", "schema.json", "manifest.json"),
                        SHA,
                    )
                ),
                "trajectory": object_schema(
                    dict.fromkeys(
                        ("trajectory.json", "schema.json", "manifest.json"),
                        SHA,
                    )
                ),
            }
        ),
        "integrity_scope": {"const": "self_consistent_content_closure"},
        "authenticity": {"const": "content_digest_only"},
        **{name: {"const": value} for name, value in TRACE_CLAIMS.items()},
        "declaration_precedes_external_execution": {"const": "unverified"},
        "independent_provenance_established": {"const": False},
    }
    counts = {"type": "integer", "minimum": 0, "maximum": MAX_CASES}
    return _contract(
        REPORT_SCHEMA,
        {
            "source": object_schema(sources),
            "policy": object_schema({"file_sha256": SHA}),
            "grading": object_schema(
                {
                    "planned_slots": {"type": "integer", "minimum": 2, "maximum": MAX_ROWS},
                    **dict.fromkeys(
                        ("transcribed_slots", "recomputed_slots", "not_evaluated_slots"),
                        {"type": "integer", "minimum": 0, "maximum": MAX_ROWS},
                    ),
                    "transcription_scope": {"enum": list(TRANSCRIPTION_SCOPES)},
                }
            ),
            "slot_history": {
                "type": "array",
                "minItems": 2,
                "maxItems": MAX_ROWS,
                "items": object_schema(
                    {
                        "reserved": {"type": "boolean"},
                        "reservation_count": {
                            "type": "integer",
                            "minimum": 0,
                            "maximum": MAX_INFRA_RETRIES + 1,
                        },
                        "max_infra_retries": {
                            "type": "integer",
                            "minimum": 0,
                            "maximum": MAX_INFRA_RETRIES,
                        },
                        "terminal_state": {"enum": list(TERMINAL_STATES)},
                        "outcome_origin": {"enum": [*ORIGINS, NOT_EVALUATED]},
                        "result_status": {"enum": ["observed", "missing"]},
                    }
                ),
            },
            "conditions": object_schema(
                {
                    "source_mismatch_policy": {"enum": ["exclude", "record"]},
                    **dict.fromkeys(
                        (
                            "reported_mismatch_cases",
                            "excluded_mismatch_cases",
                            "unassessed_cases",
                            "both_wrong_with_reported_mismatch",
                        ),
                        counts,
                    ),
                }
            ),
            # The difference, `direction` and `test_decision` say nothing about the comparison.
            "comparison_result": {"const": "not_given_description_only"},
            "confirmation": {"const": "not_established"},
            "preregistration": {"const": "unverified"},
            "limitations": {"const": list(LIMITATIONS)},
            "result": tagged([definitions.pop(name) for name in versions.values()], field="schema"),
        },
        definitions,
    )


def build_ledger() -> dict[str, Any]:
    definitions, _ = embed_contracts(
        ROOT,
        (REPORT_SCHEMA.removesuffix(".v1"),),
        namespaces={REPORT_SCHEMA.removesuffix(".v1"): "report"},
    )
    return _contract(
        LEDGER_SCHEMA,
        {
            "record_state": {"const": "recorded_source_claim"},
            "report_file_sha256": SHA,
            "report": reference("report"),
        },
        definitions,
    )


if __name__ == "__main__":
    for name, build in ((REPORT_SCHEMA, build_report), (LEDGER_SCHEMA, build_ledger)):
        (ROOT / f"contracts/{name}.schema.json").write_text(
            json.dumps(build(), indent=2) + "\n",
            encoding="utf-8",
        )
