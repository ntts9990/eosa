"""Independent synthetic external exchanges and verifier responses."""

from __future__ import annotations

import hashlib
import json
import random
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from itertools import product
from pathlib import Path
from typing import Any, cast

import pytest

from eosa.cli.evidence import EvidenceError
from eosa.cli.main import main
from eosa.cli.statistics_ledger import checked_ledger
from eosa.instrument.evidence.common_paired import ASSUMPTIONS, generate_common_policy

SCOPE = "external_declared_paired_run"
ORIGIN = "external_judgment_transcribed"
RECOMPUTED = "goppi_verifier_recomputed"
NOT_EVALUATED = "not_evaluated"
PROFILES = {ORIGIN: "operator_json_stdio_v1", RECOMPUTED: "goppi_exact_match_v1"}
CLAIMS = {
    "execution_observed_by_goppi": False,
    "declaration_precedes_attachment": True,
    "declaration_precedes_external_execution": "unverified",
    "reviewer_identity_authenticated": False,
    "source_local_authentication_checked": True,
    "independent_provenance_established": False,
    "human_review": "required",
    "merge_authorized": False,
    "revert_authorized": False,
}
TRACE_CLAIMS = {
    "native_capture": False,
    "span_observed": False,
    "retained_trace_observed": False,
    "execution_observed_by_goppi": False,
}
REPORT = "eosa.statistics_paired_external_report.v1"
LEDGER = "eosa.statistics_paired_external_ledger.v1"
ERROR = 2
UNAVAILABLE_PRIMARY_SLOTS = 2
# One letter per slot: the reservation count and the terminal state.
SLOTS = {
    "0": (1, "graded_observed"),
    "1": (1, "graded_observed"),
    "m": (1, "graded_missing"),
    "a": (1, "abandoned"),
    "l": (2, "abandoned_retry_limit"),
    "n": (0, "not_started"),
}


def _sha(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _json(data: object) -> bytes:
    return json.dumps(data, separators=(",", ":"), sort_keys=True).encode() + b"\n"


def _framed(domain: str, body: object) -> str:
    parts = (domain.encode(), _json(body)[:-1])
    return _sha(b"".join(str(len(part)).encode() + b":" + part for part in parts))


def _manifest(path: Path, family: str, payload: dict[str, object], files: list[str]) -> str:
    claims = [
        {"path": name, "sha256": _sha(data), "bytes": len(data)}
        for name in files
        for data in [(path / name).read_bytes()]
    ]
    body = {**payload, "files": claims}
    digest = _framed(f"goppi:external-{family}-manifest:v1", body)
    (path / "manifest.json").write_bytes(_json({**body, "content_digest": digest}))
    return digest


def _synthetic_rows(
    cases: list[str],
    import_id: str,
    digest: str,
    origin: str,
    outcomes: list[tuple[str, str]],
) -> list[dict[str, object]]:
    """Give each arm one letter per repeat; see SLOTS for the letters."""
    return [
        {
            "schema": "goppi.external_paired_exchange.row.v1",
            "import_id": import_id,
            "slot_key": f"{case}:{arm}:{repeat}",
            "attachment_set_digest": _sha(f"attachment-{case}-{arm}-{repeat}".encode()),
            "grade_digest": _sha(f"grade-{case}-{arm}-{repeat}".encode()),
            "stage": "held_out",
            "split": "confirm",
            "case_id": case,
            "arm": arm,
            "repeat_index": repeat,
            "repeat_proof": "external_reserved" if count else "external_declared",
            "primary_inference": repeat == 0,
            "planned": True,
            "slot_history": _history(count, state, slot_origin),
            "verifier": {
                "verifier_id": case, "verifier_digest": digest, "outcome_origin": slot_origin,
            },
            "result": _missing("verifier" if state == "graded_missing" else "unknown")
            if state != "graded_observed"
            else {
                "status": "observed",
                "value_kind": "binary",
                "verifier_value": letter == "1",
                "scored_value": letter == "1",
            },
        }
        for case, pair in zip(cases, outcomes, strict=True)
        for arm, letters in zip(("baseline", "candidate"), pair, strict=True)
        for repeat, letter in enumerate(letters)
        for count, state in [SLOTS[letter]]
        for slot_origin in [origin if state == "graded_observed" else NOT_EVALUATED]
    ]


def _execution(
    cases: list[str],
    digest: str,
    identity: dict[str, str],
    origin: str,
    rows: list[dict[str, object]],
) -> dict[str, object]:
    row_count = len(rows)
    observed = sum(cast(dict[str, object], row["result"])["status"] == "observed" for row in rows)
    return {
        **identity,
        "schema": "goppi.external_paired_exchange.execution.v1",
        "status": "complete",
        "declaration_digest": digest,
        "stage": "held_out",
        "split": "confirm",
        "case_ids": cases,
        "repeats": row_count // (2 * len(cases)),
        "case_verifiers": [{"case_id": case, "verifier_digest": digest} for case in cases],
        "runner": {
            "profile": "external_declared_v1",
            "runner_name": "Synthetic runner",
            "model_route": "Synthetic route",
            "human_in_loop": "none",
            "identity_assurance": "declared",
        },
        "arms": {arm: {"kind": "opaque_label", "value": arm} for arm in ("baseline", "candidate")},
        "conditions": {"invariant_expected": "synthetic", "invariant_mismatch": "record"},
        "retry_policy": {"max_infra_retries": 1},
        "condition_findings": [],
        "verifier": {"outcome_origin": origin, "profile": PROFILES[origin]},
        "claims": dict(CLAIMS),
        "counts": {
            "planned_slots": row_count,
            "row_count": row_count,
            "observed": observed,
            "missing": row_count - observed,
        },
    }


type Conditions = Sequence[tuple[str | None, str | None]]
type ExchangeEdit = Callable[[Any, Any, Any], object]


@dataclass(frozen=True)
class Change:
    """Edit the execution, rows and trajectory, or the row bytes, before sealing."""

    edit: ExchangeEdit = lambda execution, rows, trajectory: None
    encode: Callable[[bytes], bytes] = lambda data: data
    conditions: Conditions | None = None


def _exchange(
    root: Path,
    n: int,
    mutation: str = "",
    *,
    origin: str = ORIGIN,
    outcomes: list[tuple[str, str]] | None = None,
    change: Change | None = None,
) -> tuple[Path, dict[str, Any]]:
    exchange = root / "exchange"
    paired, trajectory = (exchange / family for family in ("paired", "trajectory"))
    for directory, section, definitions in (
        (paired, "paired", ("row", "execution", "manifest")),
        (trajectory, "trajectory", ("document", "manifest")),
    ):
        directory.mkdir(parents=True)
        (directory / "schema.json").write_bytes(
            _json(
                {
                    "schema": f"goppi.external_{section}_exchange.schema.v1",
                    "format_scope": SCOPE,
                    **dict.fromkeys(definitions, {"type": "object"}),
                }
            )
        )
    outcomes = outcomes or [("0", "1" if index else "0") for index in range(n)]
    cases = [f"example-{index:02d}" for index in range(n)]
    identity = {"format_scope": SCOPE, "import_id": "example-import"}
    digest = _sha(
        b"goppi:exact-match:v1"
        if origin == RECOMPUTED and mutation != "wrong-exact-digest"
        else b"synthetic independent verifier"
    )
    rows = _synthetic_rows(cases, identity["import_id"], digest, origin, outcomes)
    execution = _execution(cases, digest, identity, origin, rows)
    if mutation == "native-runner":
        cast(dict[str, object], execution["runner"])["profile"] = "native"
    elif mutation == "mixed-origin":
        cast(dict[str, object], rows[-1]["verifier"])["outcome_origin"] = RECOMPUTED
    elif mutation in {
        "reserved-missing",
        "partial",
        "all-missing",
        "execution-claim-true",
        "execution-count-over",
        "row-origins-swapped",
    }:
        _missing_history(
            execution,
            rows,
            {
                "reserved-missing": 3,
                "partial": 1,
                "execution-count-over": 1,
                "row-origins-swapped": 3,
                "all-missing": len(rows),
                "execution-claim-true": len(rows),
            }[mutation],
        )
    elif mutation == "invalid-row-history":
        rows[0]["slot_history"] = _history(0, "abandoned", NOT_EVALUATED)
    if mutation == "row-origins-swapped":
        _swap_origins(
            cast(dict[str, object], rows[0]["verifier"]),
            cast(dict[str, object], rows[-1]["verifier"]),
        )
    change = change or Change()
    execution["condition_findings"] = _findings(cases, rows, change.conditions)
    if mutation == "exclude-condition":
        _exclude_mismatches(execution, rows)
    origin_counts = _origin_counts(rows)
    claims = {**CLAIMS, "external_judgment_transcribed": origin_counts["transcribed"] != 0}
    execution["claims"] = claims.copy()
    cast(dict[str, object], execution["counts"])["origin_counts"] = origin_counts.copy()
    if mutation.startswith("execution-claim-"):
        cast(dict[str, object], execution["claims"])["external_judgment_transcribed"] = (
            mutation == "execution-claim-true"
        )
    observed_override = {"execution-count-under": 1, "execution-count-over": len(rows)}
    if mutation in observed_override:
        observed = observed_override[mutation]
        cast(dict[str, object], execution["counts"]).update(
            observed=observed, missing=len(rows) - observed,
        )
    trajectory_edits: dict[str, object] = {}
    change.edit(execution, rows, trajectory_edits)
    # The verifier answers for the edited rows, so only the edited value is wrong.
    origin_counts = _origin_counts(rows)
    claims = {**CLAIMS, "external_judgment_transcribed": origin_counts["transcribed"] != 0}
    (paired / "rows.jsonl").write_bytes(change.encode(b"".join(_json(row) for row in rows)))
    (paired / "execution.json").write_bytes(_json(execution))
    pair_digest = _manifest(
        paired,
        "paired",
        {
            **identity,
            "schema": "goppi.external_paired_exchange.manifest.v1",
            "status": "complete",
            "row_count": len(rows),
        },
        ["rows.jsonl", "execution.json", "schema.json"],
    )
    crosslink = {
        "paired_manifest_digest": pair_digest,
        "paired_manifest_sha256": _sha((paired / "manifest.json").read_bytes()),
    }
    units = [
        {
            "availability": "unsupported",
            **{
                key: row[key]
                for key in (
                    "import_id",
                    "slot_key",
                    "attachment_set_digest",
                    "grade_digest",
                )
            },
        }
        for row in rows
    ]
    _mutate_units(units, mutation)
    (trajectory / "trajectory.json").write_bytes(
        _json(
            {
                **identity,
                **crosslink,
                "schema": "goppi.external_trajectory_exchange.document.v1",
                "profile": "external_declared_none.v1",
                "units": units,
                "claims": TRACE_CLAIMS,
                "availability_counts": {"unsupported": len(rows), "total": len(rows)},
                **trajectory_edits,
            }
        )
    )
    trace_digest = _manifest(
        trajectory,
        "trajectory",
        {
            **identity,
            **crosslink,
            "schema": "goppi.external_trajectory_exchange.manifest.v1",
        },
        ["trajectory.json", "schema.json"],
    )
    report: dict[str, Any] = {
        "schema": "goppi.command_result.v1",
        "command": "run",
        "status": "success",
        "code": "COMMAND_COMPLETED",
        "exit_code": 0,
        "human_review": "required",
        "merge_authorized": False,
        "revert_authorized": False,
        "data": {
            **identity,
            "schema": "goppi.external_paired_verification.v1",
            "verified": True,
            "row_count": len(rows),
            "unsupported_units": len(rows),
            "outcome_origin": origin,
            "paired_manifest_digest": pair_digest,
            "trajectory_manifest_digest": trace_digest,
            "file_sha256": {
                folder.name: {path.name: _sha(path.read_bytes()) for path in folder.iterdir()}
                for folder in (paired, trajectory)
            },
            "claims": claims,
            "origin_counts": origin_counts,
            "slots": [
                {
                    "slot_key": row["slot_key"],
                    "history": row["slot_history"],
                    "outcome_origin": cast(dict[str, object], row["verifier"])["outcome_origin"],
                    "result_status": cast(dict[str, object], row["result"])["status"],
                }
                for row in rows
            ],
            "integrity_scope": "self_consistent_content_closure",
            "authenticity": "content_digest_only",
        },
    }
    return exchange, report


def _origin_counts(rows: list[dict[str, object]]) -> dict[str, object]:
    origins = [cast(dict[str, object], row["verifier"])["outcome_origin"] for row in rows]
    transcribed = origins.count(ORIGIN)
    return {
        "transcribed": transcribed,
        "recomputed": origins.count(RECOMPUTED),
        "not_evaluated": origins.count(NOT_EVALUATED),
        "transcription_coverage": "none"
        if not transcribed
        else "all"
        if transcribed == len(rows)
        else "partial",
    }


def _swap_origins(left: dict[str, object], right: dict[str, object]) -> None:
    left["outcome_origin"], right["outcome_origin"] = (
        right["outcome_origin"],
        left["outcome_origin"],
    )


def _mutate_units(units: list[dict[str, object]], mutation: str) -> None:
    if mutation == "order":
        units.reverse()
    elif mutation == "duplicate":
        units[1] = units[0].copy()
    elif mutation == "missing":
        units.pop()
    elif mutation == "digest":
        units[0]["grade_digest"] = _sha(b"different receipt")
    elif mutation == "import":
        units[0]["import_id"] = "different-import"
    elif mutation in {"spans", "capture", "retained"}:
        units[0][mutation] = []


def _history(count: int, state: str, origin: str) -> dict[str, object]:
    return {
        "reserved": count > 0,
        "reservation_count": count,
        "max_infra_retries": 1,
        "terminal_state": state,
        "outcome_origin": origin,
    }


def _missing(reason: str = "unknown") -> dict[str, object]:
    return {"status": "missing", "reason": reason, "scored_value": None, "verifier_value": None}


def _findings(
    cases: list[str],
    rows: list[dict[str, Any]],
    conditions: Conditions | None,
) -> list[dict[str, object]]:
    """Give the condition of each attached arm. Only the first case matches by default."""
    conditions = conditions or [
        ("synthetic", "other") if index else ("synthetic", "synthetic")
        for index in range(len(cases))
    ]
    primary = [row["slot_history"]["terminal_state"] for row in rows if row["repeat_index"] == 0]
    findings: list[dict[str, object]] = []
    for index, (case, values) in enumerate(zip(cases, conditions, strict=True)):
        attached = [state.startswith("graded_") for state in primary[2 * index : 2 * index + 2]]
        observed = [
            value if present else None for value, present in zip(values, attached, strict=True)
        ]
        findings.append({
            "case_id": case, "expected": "synthetic", "attached": attached, "observed": observed,
            "mismatch": any(
                present and value != "synthetic"
                for value, present in zip(observed, attached, strict=True)
            ),
        })
    return findings


def _exclude_mismatches(execution: dict[str, Any], rows: list[dict[str, Any]]) -> None:
    """Exclude the primary pair of every mismatched case, as the producer does."""
    execution["conditions"]["invariant_mismatch"] = "exclude"
    excluded = {
        finding["case_id"] for finding in execution["condition_findings"] if finding["mismatch"]
    }
    for row in rows:
        if row["repeat_index"] == 0 and row["case_id"] in excluded:
            row["result"] = _missing()
    observed = sum(cast(dict[str, object], row["result"])["status"] == "observed" for row in rows)
    cast(dict[str, object], execution["counts"]).update(
        observed=observed, missing=len(rows) - observed,
    )


def _missing_history(
    execution: dict[str, object],
    rows: list[dict[str, object]],
    missing: int,
) -> None:
    cast(dict[str, object], execution["counts"]).update(
        observed=len(rows) - missing, missing=missing
    )
    states = ((1, "abandoned"), (0, "not_started"), (2, "abandoned_retry_limit"))
    for index, row in enumerate(rows[:missing]):
        count, state = states[index % len(states)]
        row["result"] = _missing()
        row["slot_history"] = _history(count, state, NOT_EVALUATED)
        cast(dict[str, object], row["verifier"])["outcome_origin"] = NOT_EVALUATED
        row["repeat_proof"] = "external_reserved" if count else "external_declared"


def _argv(exchange: Path, tmp_path: Path, n: int, independent: bool) -> list[str]:
    policy = tmp_path / "policy.json"
    assumptions = frozenset(
        name for name in ASSUMPTIONS if independent or name != "independent_units"
    )
    policy.write_bytes(
        _json(
            generate_common_policy(
                n,
                bytes(32),
                replicates=64,
                asserted_assumptions=assumptions,
            )
        )
    )
    return [
        "statistics-paired",
        "--exchange",
        str(exchange),
        "--external",
        "--stage",
        "held_out",
        "--split",
        "confirm",
        "--policy",
        str(policy),
    ]


def _stub(
    monkeypatch: pytest.MonkeyPatch,
    report: dict[str, Any],
    *,
    mutate: bool = False,
) -> None:
    def verify(_verifier: object, snapshot: Path) -> bytes:
        if mutate:
            (snapshot / "paired/schema.json").write_bytes(b"{}")
        return _json({**report, "content_digest": _framed("goppi:command-result:v1", report)})

    monkeypatch.setattr("eosa.instrument.ingest.goppi_verifier.GoppiCliVerifier.verify", verify)


@pytest.mark.parametrize(
    ("n", "independent", "reason"),
    [
        (1, True, "insufficient_cases"),
        (2, False, "independent_units_unasserted"),
        (2, True, None),
    ],
)
def test_external_result_ledger_and_summary(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    n: int,
    independent: bool,
    reason: str | None,
) -> None:
    exchange, verification = _exchange(tmp_path, n)
    _stub(monkeypatch, verification)
    argv = _argv(exchange, tmp_path, n, independent)
    assert main([*argv, "--json"]) == 0
    out = capsys.readouterr().out
    report = json.loads(out)
    assert report["schema"] == REPORT
    assert report["result"]["reason"] == reason
    assert report["result"]["state"] == ("measured" if reason is None else "not_measured")
    assert report["source"]["declared_outcome_origin"] == ORIGIN
    assert report["source"]["unsupported_units"] == 2 * n
    assert report["source"]["execution_observed_by_goppi"] is False
    assert report["confirmation"] == "not_established"
    assert report["preregistration"] == "unverified"
    assert report["conditions"]["reported_mismatch_cases"] == n - 1
    assert report["result"]["transitions"]["fail_fail"] == 1
    assert report["conditions"]["both_wrong_with_reported_mismatch"] == 0
    assert "example-import" not in out and "example-0" not in out
    report_path = tmp_path / "report.json"
    report_path.write_text(out)
    ledger_args = ["statistics-ledger", "--external-report", str(report_path)]
    assert main([*ledger_args, "--json"]) == 0
    ledger = json.loads(capsys.readouterr().out)
    assert ledger["schema"] == LEDGER
    assert ledger["report"] == report
    assert main([*ledger_args, "--view", "summary"]) == 0
    summary = capsys.readouterr().out
    assert f"Unsupported trajectory units: {2 * n}/{2 * n}." in summary
    assert "Execution unobserved" in summary
    assert f"Transcription: all. Transcribed judgment slots: {2 * n}/{2 * n}." in summary
    assert "Preregistration unverified" in summary


@pytest.mark.parametrize(
    ("mutation", "reason"),
    [
        ("order", "EXTERNAL_PAIRED_SLOT_JOIN_MISMATCH"),
        ("duplicate", "EXTERNAL_PAIRED_SLOT_JOIN_MISMATCH"),
        ("missing", "EXTERNAL_PAIRED_COUNT_MISMATCH"),
        ("digest", "EXTERNAL_PAIRED_SLOT_JOIN_MISMATCH"),
        ("import", "EXTERNAL_PAIRED_SLOT_JOIN_MISMATCH"),
        ("spans", "EXTERNAL_PAIRED_SLOT_JOIN_MISMATCH"),
        ("capture", "EXTERNAL_PAIRED_SLOT_JOIN_MISMATCH"),
        ("retained", "EXTERNAL_PAIRED_SLOT_JOIN_MISMATCH"),
        ("native-runner", "EXTERNAL_PAIRED_PROFILE_REQUIRED"),
        ("stale-hashes", "GOPPI_EXTERNAL_VERIFIER_BINDING_MISMATCH"),
        ("snapshot", "GOPPI_VERIFIER_SNAPSHOT_CHANGED"),
        ("wrong-scope", "GOPPI_EXTERNAL_VERIFIER_BINDING_MISMATCH"),
        ("boolean-count", "GOPPI_EXTERNAL_VERIFIER_BINDING_MISMATCH"),
        ("unexpected-file", "CAPTURE_TOPOLOGY_INVALID"),
    ],
)
def test_external_refuses_unbound_or_nonexternal_evidence(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    mutation: str,
    reason: str,
) -> None:
    exchange, verification = _exchange(tmp_path, 2, mutation)
    if mutation == "stale-hashes":
        verification["data"]["file_sha256"]["paired"]["schema.json"] = _sha(b"stale")
    elif mutation == "wrong-scope":
        verification["data"]["format_scope"] = "native"
    elif mutation == "boolean-count":
        verification["data"]["row_count"] = True
    elif mutation == "unexpected-file":
        (exchange / "trajectory" / "retained").touch()
    _stub(monkeypatch, verification, mutate=mutation == "snapshot")
    assert main([*_argv(exchange, tmp_path, 2, True), "--json"]) == ERROR
    captured = capsys.readouterr()
    assert not captured.out
    assert json.loads(captured.err)["reason"] == reason
    assert str(tmp_path) not in captured.err
    assert "example-import" not in captured.err


@pytest.mark.parametrize(
    ("mutation", "reason"),
    [
        ("mixed-origin", "EXTERNAL_PAIRED_SLOT_JOIN_MISMATCH"),
        ("wrong-origin", "GOPPI_EXTERNAL_VERIFIER_BINDING_MISMATCH"),
        ("missing-claim", "GOPPI_EXTERNAL_VERIFIER_BINDING_MISMATCH"),
        ("invalid-row-history", "EXTERNAL_PAIRED_SLOT_HISTORY_INVALID"),
        ("history-count", "GOPPI_EXTERNAL_VERIFIER_BINDING_MISMATCH"),
        ("history-order", "GOPPI_EXTERNAL_VERIFIER_BINDING_MISMATCH"),
        ("history-origin", "GOPPI_EXTERNAL_VERIFIER_BINDING_MISMATCH"),
        ("history-result", "GOPPI_EXTERNAL_VERIFIER_BINDING_MISMATCH"),
        ("missing-transcribed", "GOPPI_EXTERNAL_VERIFIER_BINDING_MISMATCH"),
        ("wrong-exact-digest", "EXTERNAL_PAIRED_OUTCOME_ORIGIN_INVALID"),
    ],
)
def test_external_result_and_summary_refuse_origin_or_claim_disagreement(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    mutation: str,
    reason: str,
) -> None:
    exchange, verification = _exchange(
        tmp_path,
        2,
        mutation,
        origin=RECOMPUTED if mutation == "wrong-exact-digest" else ORIGIN,
    )
    if mutation == "wrong-origin":
        verification["data"]["outcome_origin"] = RECOMPUTED
    if mutation == "missing-claim":
        verification["data"]["claims"] = dict(verification["data"]["claims"])
        del verification["data"]["claims"]["execution_observed_by_goppi"]
    if mutation == "missing-transcribed":
        verification["data"]["claims"] = dict(verification["data"]["claims"])
        del verification["data"]["claims"]["external_judgment_transcribed"]
    slots = verification["data"]["slots"]
    if mutation == "history-count":
        slots[0]["history"] = {**slots[0]["history"], "reservation_count": 2}
    elif mutation == "history-order":
        slots.reverse()
    elif mutation == "history-origin":
        slots[0]["outcome_origin"] = NOT_EVALUATED
    elif mutation == "history-result":
        slots[0]["result_status"] = "missing"
    _stub(monkeypatch, verification)
    argv = _argv(exchange, tmp_path, 2, True)
    assert main([*argv, "--json"]) == ERROR
    captured = capsys.readouterr()
    assert not captured.out
    assert json.loads(captured.err)["reason"] == reason
    assert main([*argv, "--view", "summary"]) == ERROR
    assert not capsys.readouterr().out


@pytest.mark.parametrize(
    ("field", "reason"),
    [
        ("limitations", "SCHEMA_VALIDATION_FAILED"),
        ("execution_observed_by_goppi", "SCHEMA_VALIDATION_FAILED"),
        ("unsupported_units", "EXTERNAL_PAIRED_REPORT_COUNTS_MISMATCH"),
        ("declared_outcome_origin", "SCHEMA_VALIDATION_FAILED"),
        ("history-origin", "EXTERNAL_PAIRED_SLOT_HISTORY_INVALID"),
        ("history-count", "EXTERNAL_PAIRED_SLOT_HISTORY_INVALID"),
        ("history-limit", "EXTERNAL_PAIRED_SLOT_HISTORY_INVALID"),
        ("history-status", "EXTERNAL_PAIRED_SLOT_HISTORY_INVALID"),
        ("transcribed", "EXTERNAL_PAIRED_GRADING_COUNTS_MISMATCH"),
        ("transcribed-count", "EXTERNAL_PAIRED_GRADING_COUNTS_MISMATCH"),
        ("recomputed-count", "EXTERNAL_PAIRED_GRADING_COUNTS_MISMATCH"),
        ("not-evaluated-count", "EXTERNAL_PAIRED_GRADING_COUNTS_MISMATCH"),
        ("transcription-scope", "EXTERNAL_PAIRED_GRADING_COUNTS_MISMATCH"),
    ],
)
def test_external_ledger_and_summary_refuse_dropped_limits_and_inconsistent_population(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    field: str,
    reason: str,
) -> None:
    exchange, verification = _exchange(tmp_path, 2, origin=RECOMPUTED)
    _stub(monkeypatch, verification)
    argv = _argv(exchange, tmp_path, 2, True)
    assert main([*argv, "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["source"]["declared_outcome_origin"] == RECOMPUTED
    assert report["source"]["execution_observed_by_goppi"] is False
    grading_edits = {
        "transcribed-count": ("transcribed_slots", 1),
        "recomputed-count": ("recomputed_slots", 3),
        "not-evaluated-count": ("not_evaluated_slots", 1),
        "transcription-scope": ("transcription_scope", "partial"),
    }
    if field == "unsupported_units":
        report["source"][field] -= 1
    elif field == "limitations":
        report[field].remove("external_execution_unobserved")
    elif field == "history-origin":
        report["slot_history"][0]["outcome_origin"] = ORIGIN
    elif field == "history-count":
        report["slot_history"][0]["reservation_count"] = 0
    elif field == "history-limit":
        report["slot_history"][0]["max_infra_retries"] = 0
    elif field == "history-status":
        report["slot_history"][0]["result_status"] = "missing"
    elif field == "transcribed":
        report["source"]["external_judgment_transcribed"] = True
    elif field in grading_edits:
        name, value = grading_edits[field]
        report["grading"][name] = value
    else:
        del report["source"][field]
    report_path = tmp_path / "report.json"
    report_path.write_bytes(_json(report))
    ledger = ["statistics-ledger", "--external-report", str(report_path)]
    assert main([*ledger, "--json"]) == ERROR
    captured = capsys.readouterr()
    assert not captured.out
    assert json.loads(captured.err)["reason"] == reason
    assert main([*ledger, "--view", "summary"]) == ERROR
    assert not capsys.readouterr().out


def test_external_condition_exclusion_preserves_unknown_slots_and_both_wrong(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    exchange, verification = _exchange(tmp_path, 2, "exclude-condition")
    _stub(monkeypatch, verification)
    argv = _argv(exchange, tmp_path, 2, True)
    assert main([*argv, "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["conditions"]["excluded_mismatch_cases"] == 1
    assert report["result"]["transitions"]["fail_fail"] == 1
    assert report["result"]["counts"]["missing_slots"] == UNAVAILABLE_PRIMARY_SLOTS
    assert report["result"]["reason"] == "primary_unavailable"


def test_external_reservation_does_not_observe_execution(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    exchange, verification = _exchange(tmp_path, 2, "reserved-missing", origin=RECOMPUTED)
    _stub(monkeypatch, verification)
    assert main([*_argv(exchange, tmp_path, 2, True), "--json"]) == 0
    out = capsys.readouterr().out
    report = json.loads(out)
    assert report["source"]["execution_observed_by_goppi"] is False
    assert report["source"]["external_judgment_transcribed"] is False
    assert report["slot_history"] == [
        {**_history(1, "abandoned", NOT_EVALUATED), "result_status": "missing"},
        {**_history(0, "not_started", NOT_EVALUATED), "result_status": "missing"},
        {**_history(2, "abandoned_retry_limit", NOT_EVALUATED), "result_status": "missing"},
        {**_history(1, "graded_observed", RECOMPUTED), "result_status": "observed"},
    ]
    assert report["result"]["reason"] == "primary_unavailable"
    path = tmp_path / "report.json"
    path.write_text(out)
    assert main(["statistics-ledger", "--external-report", str(path), "--view", "summary"]) == 0
    summary = capsys.readouterr().out
    assert "Execution unobserved by Goppi" in summary
    assert "Unreserved slots: 1" in summary and "reservation limit reached: 1" in summary


@pytest.mark.parametrize(
    ("variant", "origin", "expected"),
    [
        ("all-missing", ORIGIN, (0, 0, 4, "none")),
        ("reserved-missing", ORIGIN, (1, 0, 3, "partial")),
        ("", ORIGIN, (4, 0, 0, "all")),
        ("reserved-missing", RECOMPUTED, (0, 1, 3, "none")),
        ("", RECOMPUTED, (0, 4, 0, "none")),
    ],
)
def test_actual_grading_population_independent_of_verifier_configuration(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    variant: str,
    origin: str,
    expected: tuple[int, int, int, str],
) -> None:
    transcribed, recomputed, ungraded, scope = expected
    exchange, verification = _exchange(tmp_path, 2, variant, origin=origin)
    _stub(monkeypatch, verification)
    assert main([*_argv(exchange, tmp_path, 2, True), "--json"]) == 0
    out = capsys.readouterr().out
    report = json.loads(out)
    assert report["source"]["declared_outcome_origin"] == origin
    assert report["source"]["external_judgment_transcribed"] is (transcribed > 0)
    assert report["source"]["execution_observed_by_goppi"] is False
    assert report["grading"] == {
        "planned_slots": 4,
        "transcribed_slots": transcribed,
        "recomputed_slots": recomputed,
        "not_evaluated_slots": ungraded,
        "transcription_scope": scope,
    }
    report_path = tmp_path / "report.json"
    report_path.write_text(out)
    ledger = ["statistics-ledger", "--external-report", str(report_path)]
    assert main([*ledger, "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["report"] == report
    assert main([*ledger, "--view", "summary"]) == 0
    text = capsys.readouterr().out
    assert "Execution unobserved by Goppi" in text
    assert f"Transcription: {scope}. Transcribed judgment slots: {transcribed}/4." in text


@pytest.mark.parametrize("location", ["execution", "response", "both"])
@pytest.mark.parametrize(
    "edits",
    [
        {"transcribed": 3, "recomputed": 1},
        {"transcribed": 3},
        {"recomputed": 1},
        {"not_evaluated": 1},
        {"transcription_coverage": "partial"},
    ],
)
def test_external_refuses_aggregate_origin_counts_inconsistent_with_rows(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    location: str,
    edits: dict[str, object],
) -> None:
    exchange, verify = _exchange(
        tmp_path,
        2,
        change=Change(lambda execution, _rows, _trajectory: (
            execution["counts"]["origin_counts"].update(edits)
            if location in {"execution", "both"} else None
        )),
    )
    if location in {"response", "both"}:
        verify["data"]["origin_counts"].update(edits)
    _stub(monkeypatch, verify)
    assert main([*_argv(exchange, tmp_path, 2, True), "--json"]) == ERROR
    stdout, stderr = capsys.readouterr()
    assert not stdout
    expected = (
        "EXTERNAL_PAIRED_ORIGIN_COUNTS_MISMATCH"
        if location == "execution"
        else "GOPPI_EXTERNAL_VERIFIER_BINDING_MISMATCH"
    )
    assert json.loads(stderr)["reason"] == expected


@pytest.mark.parametrize("location", ["rows", "response"])
def test_matching_origin_totals_cannot_hide_swapped_slot_origins(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    location: str,
) -> None:
    exchange, verification = _exchange(
        tmp_path,
        2,
        "row-origins-swapped" if location == "rows" else "reserved-missing",
    )
    if location == "response":
        slots = verification["data"]["slots"]
        _swap_origins(slots[0], slots[-1])
    _stub(monkeypatch, verification)
    assert main([*_argv(exchange, tmp_path, 2, True), "--json"]) == ERROR
    stdout, stderr = capsys.readouterr()
    assert not stdout
    expected = (
        "EXTERNAL_PAIRED_SLOT_JOIN_MISMATCH"
        if location == "rows"
        else "GOPPI_EXTERNAL_VERIFIER_BINDING_MISMATCH"
    )
    assert json.loads(stderr)["reason"] == expected


@pytest.mark.parametrize(
    ("variant", "response_claim", "reason"),
    [
        ("all-missing", True, "GOPPI_EXTERNAL_VERIFIER_BINDING_MISMATCH"),
        ("", False, "GOPPI_EXTERNAL_VERIFIER_BINDING_MISMATCH"),
        ("execution-claim-true", None, "EXTERNAL_PAIRED_EXECUTION_CLAIMS_MISMATCH"),
        ("execution-claim-false", None, "EXTERNAL_PAIRED_EXECUTION_CLAIMS_MISMATCH"),
        ("execution-count-under", None, "EXTERNAL_PAIRED_COUNT_MISMATCH"),
        ("execution-count-over", None, "EXTERNAL_PAIRED_COUNT_MISMATCH"),
    ],
)
def test_external_refuses_claim_or_execution_count_conflicts_in_either_direction(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    variant: str,
    response_claim: bool | None,
    reason: str,
) -> None:
    exchange, verification = _exchange(tmp_path, 2, variant)
    if response_claim is not None:
        verification["data"]["claims"]["external_judgment_transcribed"] = response_claim
    _stub(monkeypatch, verification)
    args = _argv(exchange, tmp_path, 2, True)
    assert main([*args, "--json"]) == ERROR
    assert json.loads(capsys.readouterr().err)["reason"] == reason
    assert main([*args, "--view", "summary"]) == ERROR
    assert not capsys.readouterr().out


def _report(
    root: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    outcomes: list[tuple[str, str]],
    mutation: str = "",
    *,
    independent: bool = True,
) -> dict[str, Any]:
    root.mkdir(exist_ok=True)
    exchange, verification = _exchange(root, len(outcomes), mutation, outcomes=outcomes)
    _stub(monkeypatch, verification)
    assert main([*_argv(exchange, root, len(outcomes), independent), "--json"]) == 0
    return json.loads(capsys.readouterr().out)


def _record(
    root: Path, capsys: pytest.CaptureFixture[str], report: dict[str, Any], *view: str,
) -> tuple[int, str, str]:
    path = root / "report.json"
    path.write_bytes(_json(report))
    code = main(["statistics-ledger", "--external-report", str(path), *(view or ("--json",))])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


@pytest.mark.parametrize(
    ("outcomes", "expected"),
    [
        ([("0", "1"), ("1", "0"), ("1", "0"), ("1", "0")], (-0.5, "negative", 1, 3)),
        ([("1", "0"), ("0", "1"), ("0", "1"), ("0", "1")], (0.5, "positive", 3, 1)),
        ([("0", "1"), ("1", "0"), ("1", "1"), ("0", "0")], (0, "zero", 1, 1)),
    ],
)
def test_effect_and_direction_describe_the_candidate_against_the_baseline(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    outcomes: list[tuple[str, str]],
    expected: tuple[float, str, int, int],
) -> None:
    effect, direction, gained, lost = expected
    report = _report(tmp_path, monkeypatch, capsys, outcomes)
    result = report["result"]
    assert (result["effect"], result["direction"]) == (effect, direction)
    transitions = result["transitions"]
    assert (transitions["fail_pass"], transitions["pass_fail"]) == (gained, lost)
    code, summary, _ = _record(tmp_path, capsys, report, "--view", "summary")
    assert code == 0
    assert f"Fail to pass: {gained}. Pass to fail: {lost}." in summary
    assert f"Candidate minus baseline: {effect:.4%}." in summary


@pytest.mark.parametrize("others", ["{0}{0}", "{0}m", "{0}n"])
def test_only_repeat_zero_enters_the_statistic(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    others: str,
) -> None:
    primary = [("0", "1"), ("0", "1"), ("1", "0")]
    opposite = {"0": others.format("1"), "1": others.format("0")}
    outcomes = [
        (baseline + opposite[baseline], candidate + opposite[candidate])
        for baseline, candidate in primary
    ]
    result = _report(tmp_path, monkeypatch, capsys, outcomes)["result"]
    alone = _report(tmp_path / "alone", monkeypatch, capsys, primary)["result"]
    assert result["direction"] == "positive"
    assert result["counts"].pop("additional_repeat_slots_excluded") == 2 * 2 * len(primary)
    assert alone["counts"].pop("additional_repeat_slots_excluded") == 0
    assert result == alone


ALL_STATES = [("0", "1"), ("m", "a"), ("l", "n"), ("m", "1")]
# A different number of slots in each state, so no summary line can show another state's count.
FIVE_STATES = [("0", "1"), ("a", "a"), ("m", "1"), ("l", "n"), ("m", "n"), ("n", "n")]


def test_summaries_count_each_of_the_five_slot_states(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    exchange, verification = _exchange(tmp_path, len(FIVE_STATES), outcomes=FIVE_STATES)
    _stub(monkeypatch, verification)
    argv = _argv(exchange, tmp_path, len(FIVE_STATES), True)
    assert main([*argv, "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["result"]["unavailable_by_reason"] == [
        {"source_status": "missing", "reason": "unknown", "count": 7},
        {"source_status": "missing", "reason": "verifier", "count": 2},
    ]
    assert main([*argv, "--view", "summary"]) == 0
    direct = capsys.readouterr().out
    code, recorded, _ = _record(tmp_path, capsys, report, "--view", "summary")
    assert code == 0
    for summary in (direct, recorded):
        for line in (
            "Complete pairs: 1/6. Fail to pass: 1. Pass to fail: 0.",
            "Graded cases that the comparison can use: baseline 1/6, candidate 2/6.",
            "Transcribed judgment slots: 3/12. Recomputed: 0. Unevaluated: 9.",
            "Recorded reservations: 9 across 8 slots.",
            "Unreserved slots: 4. Reserved without an attachment: 3. "
            "Of those, reservation limit reached: 1.",
            "Attached without a usable grade: 2.",
            "Reviewer and verifier identities are not authenticated.",
            "Reason: primary_unavailable",
            "Next step: ",
        ):
            assert line in summary
    assert "reviewer_identity_unauthenticated" in report["limitations"]


@pytest.mark.parametrize(
    ("outcomes", "independent", "step"),
    [
        ([("0", "1")], True, "at least two cases"),
        ([("0", "1"), ("0", "n")], True, "every planned slot of repeat zero"),
        ([("0", "1"), ("0", "1")], False, "assert it in the policy only if it does"),
        ([("0", "1"), ("0", "1")], True, None),
    ],
)
def test_summary_gives_a_next_step_only_when_the_measurement_is_withheld(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    outcomes: list[tuple[str, str]],
    independent: bool,
    step: str | None,
) -> None:
    report = _report(tmp_path, monkeypatch, capsys, outcomes, independent=independent)
    _, summary, _ = _record(tmp_path, capsys, report, "--view", "summary")
    steps = [line for line in summary.splitlines() if line.startswith("Next step: ")]
    assert steps == [] if step is None else len(steps) == 1 and step in steps[0]


def _result(**values: object) -> Callable[[dict[str, Any]], None]:
    return lambda report: report["result"].update(values)


def _counts(**values: object) -> Callable[[dict[str, Any]], None]:
    return lambda report: report["result"]["counts"].update(values)


def _moves(**values: object) -> Callable[[dict[str, Any]], None]:
    return lambda report: report["result"]["transitions"].update(values)


def _test(**values: object) -> Callable[[dict[str, Any]], None]:
    return lambda report: report["result"]["test"].update(values)


def _conditions(**values: object) -> Callable[[dict[str, Any]], None]:
    return lambda report: report["conditions"].update(values)


def _reasons(*groups: tuple[str, str, int]) -> Callable[[dict[str, Any]], None]:
    return _result(unavailable_by_reason=[
        {"source_status": status, "reason": reason, "count": count}
        for status, reason, count in groups
    ])


def _endpoint_failures(report: dict[str, Any]) -> None:
    """Rename three missing slots; the result still agrees with itself."""
    _counts(missing_slots=2, endpoint_failure_slots=3)(report)
    _reasons(("endpoint_failure", "agent_answer", 3), ("missing", "verifier", 2))(report)


def _measure_incomplete_cases(report: dict[str, Any]) -> None:
    """Claim a measurement that agrees with the transitions but not with the missing cases."""
    _result(
        state="measured", reason=None, effect=0.25, direction="positive",
        interval={
            "method": "percentile_linear_v1", "level": 0.95, "low": 0, "high": 1, "replicates": 64,
        },
        test={
            "method": "sign_flip_abs_sum_v1", "alternative": "two_sided", "mode": "exact",
            "extreme": 16, "total": 16, "p_value": 1, "test_decision": "retain_null",
        },
    )(report)


def _drop_a_transition(report: dict[str, Any]) -> None:
    _moves(fail_pass=0)(report)
    _counts(observed_one_slots=1, observed_zero_slots=0)(report)


RESULT = "EXTERNAL_PAIRED_REPORT_RESULT_MISMATCH"
COUNTS = "EXTERNAL_PAIRED_REPORT_COUNTS_MISMATCH"
CONDITIONS = "EXTERNAL_PAIRED_REPORT_CONDITIONS_MISMATCH"
SELECTION = "EXTERNAL_PAIRED_SELECTION_MISMATCH"
HISTORY = "EXTERNAL_PAIRED_SLOT_HISTORY_INVALID"
MEASURED = [("1", "0"), ("1", "0"), ("0", "1"), ("1", "1")]
MEASUREMENT = ("state", "reason", "effect", "direction", "interval", "test")


@pytest.mark.parametrize(
    ("reason", "outcomes", "edit"),
    [
        (RESULT, MEASURED, _result(effect=1)),
        (RESULT, MEASURED, _result(effect=0.25)),
        (RESULT, MEASURED, _result(effect=-0.2500001)),
        (RESULT, MEASURED, _result(direction="positive")),
        (RESULT, MEASURED, _result(direction="zero")),
        (RESULT, MEASURED, _moves(fail_pass=2, pass_fail=1)),
        (RESULT, MEASURED, _moves(pass_pass=0, fail_fail=1)),
        (RESULT, MEASURED, _moves(pass_pass=2)),
        (RESULT, MEASURED, _counts(planned_cases=5)),
        (RESULT, MEASURED, _counts(complete_cases=3, missing_cases=1)),
        (RESULT, MEASURED, _counts(observed_one_slots=4, observed_zero_slots=4)),
        (RESULT, MEASURED, _counts(observed_one_slots=6)),
        (RESULT, MEASURED, _counts(planned_slots=10)),
        (RESULT, MEASURED, _counts(planned_cases=4.0)),
        (COUNTS, MEASURED, _counts(additional_repeat_slots_excluded=8)),
        (RESULT, MEASURED, _reasons(("missing", "unknown", 1))),
        (RESULT, MEASURED, _test(test_decision="reject_null")),
        (RESULT, MEASURED, _test(p_value=0.01)),
        (RESULT, MEASURED, _test(extreme=1, p_value=1 / 16)),
        (RESULT, MEASURED, _test(total=32)),
        (RESULT, MEASURED, _test(mode="supplied_monte_carlo")),
        (RESULT, MEASURED, _result(
            state="not_measured", reason="primary_unavailable",
            effect=None, direction=None, interval=None, test=None,
        )),
        (RESULT, MEASURED, _result(
            state="not_measured", reason="insufficient_cases",
            effect=None, direction=None, interval=None, test=None,
        )),
        (RESULT, ALL_STATES, _result(reason="insufficient_cases")),
        (RESULT, ALL_STATES, _result(reason="independent_units_unasserted")),
        (RESULT, ALL_STATES, _reasons(("missing", "unknown", 200))),
        (HISTORY, ALL_STATES, _reasons(("missing", "unknown", 5))),
        (HISTORY, ALL_STATES, _reasons(("missing", "unknown", 2), ("missing", "verifier", 3))),
        (HISTORY, ALL_STATES, _reasons(("missing", "infra", 3), ("missing", "verifier", 2))),
        (RESULT, ALL_STATES, _reasons(("missing", "verifier", 2), ("missing", "unknown", 3))),
        (RESULT, ALL_STATES, _reasons(
            ("missing", "unknown", 1), ("missing", "unknown", 2), ("missing", "verifier", 2),
        )),
        (RESULT, ALL_STATES, _reasons(
            ("endpoint_failure", "agent_answer", 3), ("missing", "verifier", 2),
        )),
        (RESULT, ALL_STATES, _reasons()),
        (COUNTS, ALL_STATES, _endpoint_failures),
        (RESULT, ALL_STATES, _measure_incomplete_cases),
        (RESULT, ALL_STATES, _drop_a_transition),
        (RESULT, ALL_STATES, _counts(planned_cases=5, planned_slots=10)),
        (RESULT, ALL_STATES, _counts(observed_one_slots=3)),
        (RESULT, ALL_STATES, _counts(missing_slots=4)),
        (RESULT, ALL_STATES, _counts(missing_cases=2, complete_cases=2)),
        (RESULT, ALL_STATES, _counts(observed_one_slots=3, observed_zero_slots=0)),
        (RESULT, ALL_STATES, _counts(missing_slots=4, endpoint_failure_slots=1)),
        (RESULT, ALL_STATES, _moves(fail_pass=0, fail_fail=1)),
        (RESULT, [("0", "1")], _result(reason="primary_unavailable")),
        (CONDITIONS, MEASURED, _conditions(reported_mismatch_cases=5)),
        (CONDITIONS, MEASURED, _conditions(unassessed_cases=2)),
        (CONDITIONS, MEASURED, _conditions(excluded_mismatch_cases=1)),
        (CONDITIONS, MEASURED, _conditions(source_mismatch_policy="exclude")),
        (CONDITIONS, MEASURED, _conditions(both_wrong_with_reported_mismatch=1)),
        (SELECTION, MEASURED, _result(stage="same_batch")),
        (SELECTION, MEASURED, _result(stage="held_in", split="explore")),
        (SELECTION, MEASURED, _result(split="explore")),
    ],
)
def test_external_ledger_refuses_a_report_that_contradicts_itself(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    reason: str,
    outcomes: list[tuple[str, str]],
    edit: Callable[[dict[str, Any]], None],
) -> None:
    report = _report(tmp_path, monkeypatch, capsys, outcomes)
    assert _record(tmp_path, capsys, report)[0] == 0
    before = json.dumps(report, sort_keys=True)
    edit(report)
    assert json.dumps(report, sort_keys=True) != before
    code, out, err = _record(tmp_path, capsys, report)
    assert (code, out) == (ERROR, "")
    error = json.loads(err)
    assert (error["code"], error["reason"]) == ("INPUT_BINDING_MISMATCH", reason)
    code, out, _ = _record(tmp_path, capsys, report, "--view", "summary")
    assert (code, out) == (ERROR, "")


def test_external_ledger_refuses_a_measurement_borrowed_from_another_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    measured = _report(tmp_path / "measured", monkeypatch, capsys, [("0", "1"), ("0", "1")])
    report = _report(tmp_path / "missing", monkeypatch, capsys, [("a", "n"), ("l", "1")])
    report["result"].update({name: measured["result"][name] for name in MEASUREMENT})
    code, out, err = _record(tmp_path, capsys, report)
    assert (code, out) == (ERROR, "")
    assert json.loads(err)["reason"] == "EXTERNAL_PAIRED_REPORT_RESULT_MISMATCH"


def test_external_ledger_binds_an_exclusion_to_whole_cases(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    report = _report(tmp_path, monkeypatch, capsys, [("0", "1"), ("0", "1")], "exclude-condition")
    slots = report["slot_history"]
    assert [slot["result_status"] for slot in slots] == [*["observed"] * 2, *["missing"] * 2]
    # Hide one graded slot of each case; every total in the report still agrees.
    slots[0]["result_status"], slots[2]["result_status"] = "missing", "observed"
    _counts(complete_cases=0, missing_cases=2)(report)
    _moves(fail_pass=0)(report)
    code, _, err = _record(tmp_path, capsys, report)
    assert code == ERROR
    assert json.loads(err)["reason"] == "EXTERNAL_PAIRED_SLOT_HISTORY_INVALID"


@pytest.mark.parametrize(
    ("outcomes", "accepted"),
    [
        # Case 0 stays, so its ungraded slot must give one `verifier` reason.
        ([("m", "1"), ("0", "1")], {1}),
        # Case 1 is excluded. The report does not say which other case is excluded.
        ([("m", "m"), ("0", "1"), ("m", "a")], {1, 2}),
    ],
)
def test_external_ledger_limits_the_verifier_reasons_by_the_exclusions(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    outcomes: list[tuple[str, str]],
    accepted: set[int],
) -> None:
    conditions = [("synthetic", "synthetic"), *[("other", "synthetic")] * (len(outcomes) - 1)]
    exchange, verification = _exchange(
        tmp_path, len(outcomes), "exclude-condition", outcomes=outcomes,
        change=Change(conditions=conditions),
    )
    _stub(monkeypatch, verification)
    assert main([*_argv(exchange, tmp_path, len(outcomes), True), "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    missing = report["result"]["counts"]["missing_slots"]
    codes: dict[int, int] = {}
    for count in range(missing + 1):
        groups = (("missing", "unknown", missing - count), ("missing", "verifier", count))
        _reasons(*(group for group in groups if group[2]))(report)
        codes[count] = _record(tmp_path, capsys, report)[0]
    assert {count for count, code in codes.items() if code == 0} == accepted


@pytest.mark.parametrize("seed", range(24))
def test_external_ledger_accepts_every_report_that_the_command_writes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    seed: int,
) -> None:
    draw = random.Random(seed)
    cases, repeats = draw.randint(1, 15), draw.randint(1, 2)
    letters = "01" if seed % 3 else "0011mnal"
    outcomes = [
        (
            "".join(draw.choices(letters, k=repeats)),
            "".join(draw.choices(letters, k=repeats)),
        )
        for _ in range(cases)
    ]
    mutation = "exclude-condition" if seed % 4 == 0 else ""
    report = _report(tmp_path, monkeypatch, capsys, outcomes, mutation)
    code, out, err = _record(tmp_path, capsys, report)
    assert code == 0, err
    assert json.loads(out)["report"] == report


def test_other_ledger_commands_name_an_unsupported_external_ledger(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    report = _report(tmp_path, monkeypatch, capsys, MEASURED)
    ledger = tmp_path / "ledger.json"
    ledger.write_text(_record(tmp_path, capsys, report)[1])
    assert main(["statistics-ledger", "--ledger", str(ledger), "--json"]) == ERROR
    error = json.loads(capsys.readouterr().err)
    assert (error["code"], error["reason"], error["location"]) == (
        "UNSUPPORTED_FORMAT", "EXTERNAL_PAIRED_LEDGER_UNSUPPORTED_HERE", "/ledger",
    )
    with pytest.raises(EvidenceError) as raised:
        checked_ledger(ledger, "/ledger/0", None, require_checklist=False)
    assert raised.value.payload["reason"] == "EXTERNAL_PAIRED_LEDGER_UNSUPPORTED_HERE"


@pytest.mark.parametrize("dropped", [("origin_counts",), ("origin_counts", "slot_history")])
def test_an_exchange_in_an_earlier_format_must_be_exported_again(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    dropped: tuple[str, ...],
) -> None:
    exchange, verification = _exchange(tmp_path, 2)
    _stub(monkeypatch, verification)
    execution, rows = (exchange / "paired" / name for name in ("execution.json", "rows.jsonl"))
    document = json.loads(execution.read_bytes())
    del document["counts"]["origin_counts"]
    execution.write_bytes(_json(document))
    if "slot_history" in dropped:
        kept = [json.loads(line) for line in rows.read_bytes().splitlines()]
        rows.write_bytes(b"".join(
            _json({key: value for key, value in row.items() if key not in dropped}) for row in kept
        ))
    assert main([*_argv(exchange, tmp_path, 2, True), "--json"]) == ERROR
    error = json.loads(capsys.readouterr().err)
    assert (error["code"], error["reason"]) == (
        "UNSUPPORTED_FORMAT", "EXTERNAL_PAIRED_EXPORT_AGAIN_REQUIRED",
    )


ARM_SHAPES = [("0", "1"), ("0", "n"), ("a", "1"), ("n", "l"), ("m", "n"), ("n", "m")]
# The letters of the two arms, the condition of each arm, and the producer's answer.
CONDITION_SHAPES = [
    (outcomes, conditions, any(
        letter in "01m" and value != "synthetic"
        for letter, value in zip(outcomes, conditions, strict=True)
    ))
    for outcomes in ARM_SHAPES
    for conditions in product(("synthetic", "other", None), repeat=2)
]


@pytest.mark.parametrize("policy", ["record", "exclude"])
@pytest.mark.parametrize("shape", CONDITION_SHAPES)
def test_one_attached_arm_can_break_the_fixed_condition(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    policy: str,
    shape: tuple[tuple[str, str], tuple[str | None, str | None], bool],
) -> None:
    """Use the producer rule in each of the four arm shapes, and refuse the other answer."""
    outcomes, conditions, mismatch = shape
    pairs = [("1", "1"), outcomes]
    marks = [("synthetic", "synthetic"), conditions]
    mutation = "exclude-condition" if policy == "exclude" else ""
    exchange, verification = _exchange(
        tmp_path, 2, mutation, outcomes=pairs, change=Change(conditions=marks)
    )
    execution = json.loads((exchange / "paired/execution.json").read_bytes())
    assert execution["condition_findings"][1]["mismatch"] is mismatch
    _stub(monkeypatch, verification)
    argv = _argv(exchange, tmp_path, 2, True)
    assert main([*argv, "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    attached = [letter in "01m" for letter in outcomes]
    excluded = mismatch and policy == "exclude"
    assert report["conditions"] == {
        "source_mismatch_policy": policy,
        "reported_mismatch_cases": int(mismatch),
        "excluded_mismatch_cases": int(excluded),
        "unassessed_cases": int(not mismatch and not all(attached)),
        "both_wrong_with_reported_mismatch": 0,
    }
    usable = sum(letter in "01" for letter in outcomes)
    assert report["result"]["counts"]["missing_slots"] == (2 if excluded else 2 - usable)
    assert _record(tmp_path, capsys, report)[0] == 0
    # The verifier agrees with the edited exchange, so only eosa can refuse it.
    exchange, verification = _exchange(
        tmp_path / "hidden", 2, mutation, outcomes=pairs,
        change=Change(
            lambda execution, _rows, _trajectory: (
                execution["condition_findings"][1].update(mismatch=not mismatch)
            ),
            conditions=marks,
        ),
    )
    _stub(monkeypatch, verification)
    assert main([*_argv(exchange, tmp_path, 2, True), "--json"]) == ERROR
    captured = capsys.readouterr()
    assert not captured.out
    assert json.loads(captured.err)["reason"] == "EXTERNAL_PAIRED_CONDITION_MISMATCH"


@pytest.mark.parametrize("slot", list(product((0, 1), (1, 2))))
@pytest.mark.parametrize("expected", ["synthetic", None])
@pytest.mark.parametrize("letter", list(SLOTS))
def test_an_attached_mark_must_agree_with_the_history_of_repeat_zero(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    letter: str,
    expected: str | None,
    slot: tuple[int, int],
) -> None:
    arm, repeats = slot
    # A later repeat has the opposite state. The marks say nothing about it.
    later = "1" if letter in "aln" else "n"
    pair = ["1" * repeats, "1" * repeats]
    pair[arm] = (letter + later)[:repeats]

    def condition(execution: Any, _rows: Any, _trajectory: Any) -> None:
        execution["conditions"]["invariant_expected"] = expected
        for finding in execution["condition_findings"]:
            finding["expected"] = expected

    def turn(execution: Any, rows: Any, trajectory: Any) -> None:
        condition(execution, rows, trajectory)
        finding = execution["condition_findings"][0]
        finding["attached"][arm] = not finding["attached"][arm]
        finding["observed"][arm] = expected if finding["attached"][arm] else None

    outcomes = [(pair[0], pair[1]), ("0" * repeats, "0" * repeats)]
    marks = [("synthetic", "synthetic")] * 2
    exchange, verification = _exchange(
        tmp_path, 2, outcomes=outcomes, change=Change(condition, conditions=marks)
    )
    _stub(monkeypatch, verification)
    argv = _argv(exchange, tmp_path, 2, True)
    assert main([*argv, "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["conditions"]["reported_mismatch_cases"] == 0
    assert _record(tmp_path, capsys, report)[0] == 0

    exchange, verification = _exchange(
        tmp_path / "turned", 2, outcomes=outcomes, change=Change(turn, conditions=marks)
    )
    _stub(monkeypatch, verification)
    assert main([*_argv(exchange, tmp_path, 2, True), "--json"]) == ERROR
    captured = capsys.readouterr()
    assert not captured.out
    error = json.loads(captured.err)
    assert (error["code"], error["reason"], error["next_action"]) == (
        "INPUT_BINDING_MISMATCH", "EXTERNAL_PAIRED_ATTACHMENT_HISTORY_MISMATCH",
        "CORRECT_INPUT_BINDING",
    )


ONE_ARM: list[tuple[str, str]] = [("0", "1"), ("0", "n"), ("0", "0")]


@pytest.mark.parametrize(
    ("values", "accepted"),
    [
        # Case 2 has two attached arms and case 1 has one, so at most one case is unassessed.
        ({"reported_mismatch_cases": 2, "unassessed_cases": 0}, True),
        ({"reported_mismatch_cases": 1, "unassessed_cases": 1}, True),
        ({"reported_mismatch_cases": 0, "unassessed_cases": 3}, True),
        ({"reported_mismatch_cases": 0, "unassessed_cases": 0}, False),
        ({"reported_mismatch_cases": 1, "unassessed_cases": 2}, False),
        ({"reported_mismatch_cases": 3, "unassessed_cases": 0}, True),
        (
            {"reported_mismatch_cases": 1, "unassessed_cases": 0,
             "both_wrong_with_reported_mismatch": 1},
            False,
        ),
    ],
)
def test_external_ledger_ties_the_condition_counts_to_the_attached_arms(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    values: dict[str, int],
    accepted: bool,
) -> None:
    report = _report(tmp_path, monkeypatch, capsys, ONE_ARM)
    report["conditions"]["both_wrong_with_reported_mismatch"] = 0
    _conditions(**values)(report)
    code, _, err = _record(tmp_path, capsys, report)
    if accepted:
        assert code == 0, err
    else:
        assert code == ERROR
        assert json.loads(err)["reason"] == CONDITIONS


def test_external_ledger_refuses_an_exclusion_of_a_case_without_an_attachment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    report = _report(tmp_path, monkeypatch, capsys, [("0", "1"), ("a", "n")])
    assert report["conditions"]["reported_mismatch_cases"] == 0
    report["conditions"].update(
        source_mismatch_policy="exclude", reported_mismatch_cases=1, excluded_mismatch_cases=1,
        unassessed_cases=0,
    )
    code, _, err = _record(tmp_path, capsys, report)
    assert code == ERROR
    assert json.loads(err)["reason"] == HISTORY


def test_external_report_names_every_reason_with_its_next_step(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    reasons = ["insufficient_cases", "primary_unavailable", "independent_units_unasserted"]
    report = _report(tmp_path, monkeypatch, capsys, [("0", "n")], independent=False)
    result = report["result"]
    assert result["schema"] == "goppi_eosa.paired_binary_common_result.v3"
    assert (result["reason"], result["reasons"]) == (reasons[0], reasons)
    code, summary, _ = _record(tmp_path, capsys, report, "--view", "summary")
    assert code == 0
    assert "Reasons: " + ", ".join(reasons) in summary
    assert sum(line.startswith("Next step: ") for line in summary.splitlines()) == len(reasons)
    for wrong in (
        reasons[1:], reasons[::2], [reasons[1], reasons[0], reasons[2]],
        [*reasons, "fixed_sample_unasserted", "sign_flip_invariance_unasserted"],
    ):
        result["reasons"] = wrong
        code, _, err = _record(tmp_path, capsys, report)
        assert code == ERROR
        assert json.loads(err)["reason"] == RESULT


def test_measured_external_summary_uses_the_shared_words_and_makes_no_finding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    report = _report(tmp_path, monkeypatch, capsys, [("0", "1"), ("0", "1"), ("0", "0")])
    code, summary, _ = _record(tmp_path, capsys, report, "--view", "summary")
    assert code == 0
    for text in (
        "Fail to pass: 2. Pass to fail: 0. Both failed: 1. Both passed: 0.",
        "Graded cases that the comparison can use: baseline 3/3, candidate 3/3.",
        "Coverage at this level is not established for small samples.",
        "Significance level of the supplied policy: 5.0000%.",
    ):
        assert text in summary


NOT_A_RESULT = (
    "This report only describes the difference. It is not a result of the comparison: "
    "no number here says better, unchanged or worse."
)
# Words that a reader could take as a result or an approval.
RESULT_WORDS = re.compile(
    r"better|worse|unchanged|improv|regress|superior|equivalen|significant|confirmed|\bproven\b|"
    r"\bwins?\b|accepted|approved|\bready\b|safe|recommend",
    re.IGNORECASE,
)


@pytest.mark.parametrize(
    "outcomes", [[("0", "1")] * 6, [("1", "1")] * 6, [("1", "0")] * 6, [("n", "1")]],
)
def test_every_external_output_says_once_that_it_is_no_result_of_the_comparison(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
    outcomes: list[tuple[str, str]],
) -> None:
    report = _report(tmp_path, monkeypatch, capsys, outcomes)
    argv = _argv(tmp_path / "exchange", tmp_path, len(outcomes), independent=True)
    screens: list[str] = []
    for view in ((), ("--view", "summary")):
        assert main([*argv, *view]) == 0
        screens.append(capsys.readouterr().out)
        code, text, _ = _record(tmp_path, capsys, report, *(view or ("--human",)))
        assert code == 0
        screens.append(text)
    code, ledger, _ = _record(tmp_path, capsys, report)
    assert code == 0
    assert report["comparison_result"] == "not_given_description_only"
    field = '"comparison_result": "not_given_description_only"'
    for screen in screens[:2]:
        assert screen.count(field) == 1
    for screen in screens[2:]:
        assert screen.count(NOT_A_RESULT) == 1
    for screen in (json.dumps(report), ledger, *screens):
        rest = screen.replace(NOT_A_RESULT, "")
        assert RESULT_WORDS.findall(rest) == []
        # The only sentence about approval says that there is none.
        assert "approv" not in rest.replace("This report grants no approval.", "").replace(
            "no approval or independent provenance", ""
        )


def test_an_external_report_with_another_comparison_result_is_not_recorded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    report = _report(tmp_path, monkeypatch, capsys, [("0", "1")] * 2)
    for value in ("better", "unchanged", "worse", None):
        code, _, err = _record(tmp_path, capsys, {**report, "comparison_result": value})
        assert code == ERROR
        assert json.loads(err)["reason"] == "SCHEMA_VALIDATION_FAILED"


def test_a_reader_without_goppi_learns_that_the_external_profile_needs_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    exchange, _ = _exchange(tmp_path, 1)
    monkeypatch.setenv("PATH", str(tmp_path))
    assert main([*_argv(exchange, tmp_path, 1, independent=True), "--json"]) == ERROR
    error = json.loads(capsys.readouterr().err)
    assert error["reason"] == "EXTERNAL_PAIRED_NEEDS_GOPPI_EXECUTABLE_SEE_HELP"
    assert (error["location"], error["next_action"]) == ("/goppi_executable", "CORRECT_ARGUMENTS")
    # A released Goppi does not know this exchange and refuses it.
    released = tmp_path / "goppi"
    released.write_text("#!/bin/sh\nexit 3\n")
    released.chmod(0o700)
    assert main([*_argv(exchange, tmp_path, 1, independent=True), "--json"]) == ERROR
    reason = json.loads(capsys.readouterr().err)["reason"]
    assert reason == "EXTERNAL_PAIRED_GOPPI_REFUSED_OR_TOO_OLD_SEE_HELP"
    with pytest.raises(SystemExit):
        main(["statistics-paired", "--help"])
    text = " ".join(capsys.readouterr().out.split())
    assert "Install Goppi, or give its path with --goppi-executable." in text
    assert "Goppi 0.0.6 and earlier cannot check this exchange" in text


def _slot_edit(result: dict[str, object] | None = None, **history: object) -> ExchangeEdit:
    """Change the first row; a slot state brings its matching origin and result."""

    def edit(execution: Any, rows: Any, _trajectory: Any) -> None:
        row = rows[0]
        if "terminal_state" in history:
            finding = execution["condition_findings"][0]
            finding["attached"][0], finding["observed"][0] = False, None
            row["slot_history"]["outcome_origin"] = NOT_EVALUATED
            row["verifier"]["outcome_origin"] = NOT_EVALUATED
            row["result"] = _missing()
        row["slot_history"].update(history)
        row["result"].update(result or {})

    return edit


def _finding_edit(**values: object) -> ExchangeEdit:
    return lambda execution, _rows, _trajectory: execution["condition_findings"][0].update(values)


def _execution_edit(**values: object) -> ExchangeEdit:
    return lambda execution, _rows, _trajectory: execution.update(values)


def _raise_limit(execution: Any, rows: Any, _trajectory: Any) -> None:
    execution["retry_policy"]["max_infra_retries"] = 4
    for row in rows:
        row["slot_history"]["max_infra_retries"] = 4


def _number_as_condition(execution: Any, _rows: Any, _trajectory: Any) -> None:
    execution["conditions"]["invariant_expected"] = 1
    for finding in execution["condition_findings"]:
        finding.update(expected=1, mismatch=True)


def _reverse_cases(execution: Any, _rows: Any, _trajectory: Any) -> None:
    execution["case_ids"].reverse()
    execution["case_verifiers"].reverse()


WRONG_VALUES: list[tuple[str, ExchangeEdit]] = [
    ("SHAPE_INVALID", _execution_edit(extra=1)),
    ("SHAPE_INVALID", _execution_edit(runner=[])),
    ("SHAPE_INVALID", lambda e, r, t: e["case_ids"].__setitem__(0, 1)),
    ("SHAPE_INVALID", lambda e, r, t: e["case_ids"].__setitem__(0, "")),
    ("DIGEST_INVALID", lambda e, r, t: r[0].update(grade_digest="sha256:0")),
    ("OUTCOME_ORIGIN_INVALID", lambda e, r, t: e["verifier"].update(outcome_origin=RECOMPUTED)),
    ("OUTCOME_ORIGIN_INVALID", lambda e, r, t: r[0]["verifier"].update(outcome_origin="x")),
    ("OUTCOME_ORIGIN_INVALID", lambda e, r, t: r.clear()),
    ("PROFILE_REQUIRED", _execution_edit(status="partial")),
    ("PROFILE_REQUIRED", _execution_edit(import_id="")),
    ("PROFILE_REQUIRED", _execution_edit(import_id=1)),
    ("PROFILE_REQUIRED", lambda e, r, t: e["runner"].update(profile="native")),
    ("PROFILE_REQUIRED", lambda e, r, t: e["runner"].update(identity_assurance="verified")),
    ("SELECTION_MISMATCH", _execution_edit(stage="same_batch", split="explore")),
    ("COUNT_MISMATCH", _execution_edit(case_ids="ab")),
    ("COUNT_MISMATCH", _execution_edit(case_verifiers={"example-00": 1, "example-01": 2})),
    ("COUNT_MISMATCH", lambda e, r, t: e["case_verifiers"].pop()),
    ("COUNT_MISMATCH", _execution_edit(repeats=True)),
    ("COUNT_MISMATCH", lambda e, r, t: r.pop()),
    ("COUNT_MISMATCH", lambda e, r, t: e["counts"].update(observed=3, missing=1)),
    ("CASE_ORDER_INVALID", _reverse_cases),
    ("CASE_ORDER_INVALID", lambda e, r, t: e["case_verifiers"].reverse()),
    ("CONDITION_MISMATCH", lambda e, r, t: e["conditions"].update(invariant_mismatch="x")),
    ("CONDITION_MISMATCH", _number_as_condition),
    ("CONDITION_MISMATCH", _finding_edit(case_id="x")),
    ("CONDITION_MISMATCH", _finding_edit(expected=None)),
    ("CONDITION_MISMATCH", _finding_edit(mismatch=True)),
    ("CONDITION_MISMATCH", _finding_edit(attached=[1, True])),
    ("CONDITION_MISMATCH", _finding_edit(attached=[False, True])),
    (
        "ATTACHMENT_HISTORY_MISMATCH",
        _finding_edit(attached=[False, True], observed=[None, "synthetic"]),
    ),
    ("CONDITION_MISMATCH", _finding_edit(observed=[1, "synthetic"], mismatch=True)),
    ("SLOT_HISTORY_INVALID", lambda e, r, t: e["retry_policy"].update(max_infra_retries=True)),
    ("SLOT_HISTORY_INVALID", _raise_limit),
    ("SLOT_HISTORY_INVALID", _slot_edit(reservation_count=True)),
    ("SLOT_HISTORY_INVALID", _slot_edit(reserved=False)),
    ("SLOT_HISTORY_INVALID", _slot_edit(max_infra_retries=True)),
    ("SLOT_HISTORY_INVALID", _slot_edit(max_infra_retries=2)),
    ("SLOT_HISTORY_INVALID", _slot_edit(outcome_origin=NOT_EVALUATED)),
    ("SLOT_HISTORY_INVALID", _slot_edit(reservation_count=3, terminal_state="abandoned")),
    ("SLOT_HISTORY_INVALID", _slot_edit(terminal_state="not_started")),
    ("OUTCOME_INVALID", _slot_edit({"status": "seen"})),
    ("OUTCOME_INVALID", _slot_edit({"value_kind": "ordinal"})),
    ("OUTCOME_INVALID", _slot_edit({"scored_value": 0, "verifier_value": 0})),
    ("OUTCOME_INVALID", _slot_edit({"verifier_value": True})),
    ("OUTCOME_INVALID", _slot_edit({"status": "lost"}, terminal_state="abandoned")),
    ("OUTCOME_INVALID", _slot_edit({"reason": "verifier"}, terminal_state="abandoned")),
    ("OUTCOME_INVALID", _slot_edit({"scored_value": False}, terminal_state="abandoned")),
    ("OUTCOME_INVALID", _slot_edit({"verifier_value": False}, terminal_state="abandoned")),
    ("SLOT_JOIN_MISMATCH", lambda e, r, t: r[0].update(stage="same_batch")),
    ("SLOT_JOIN_MISMATCH", lambda e, r, t: r[0].update(repeat_proof="external_declared")),
    ("TRAJECTORY_UNSUPPORTED_REQUIRED", lambda e, r, t: t.update(profile="x")),
    ("MANIFEST_MISMATCH", lambda e, r, t: t.update(paired_manifest_digest=_sha(b"x"))),
]


@pytest.mark.parametrize(("reason", "edit"), WRONG_VALUES)
def test_a_sealed_exchange_with_one_wrong_value_is_refused_for_that_value(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    reason: str,
    edit: ExchangeEdit,
) -> None:
    exchange, verification = _exchange(tmp_path, 2, change=Change(edit))
    _stub(monkeypatch, verification)
    assert main([*_argv(exchange, tmp_path, 2, True), "--json"]) == ERROR
    captured = capsys.readouterr()
    assert not captured.out
    assert json.loads(captured.err)["reason"] == f"EXTERNAL_PAIRED_{reason}"


def _without(name: str) -> Callable[[bytes], bytes]:
    def encode(data: bytes) -> bytes:
        first, *others = data.splitlines(keepends=True)
        return b"".join((_json({**json.loads(first), name: None}), *others))

    return encode


WRONG_LINES: list[tuple[str, Callable[[bytes], bytes]]] = [
    ("ROWS_INVALID", lambda data: data[:-1]),
    ("ROWS_INVALID", lambda data: data.replace(b'":', b'": ', 1)),
    ("ROWS_INVALID", lambda data: data + b"1\n"),
    ("COUNT_MISMATCH", lambda data: data + b"{}\n" * 80),
    ("SLOT_HISTORY_INVALID", _without("verifier")),
    ("SLOT_HISTORY_INVALID", _without("result")),
]


@pytest.mark.parametrize(("reason", "encode"), WRONG_LINES)
def test_sealed_rows_must_be_canonical_lines(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    reason: str,
    encode: Callable[[bytes], bytes],
) -> None:
    exchange, verification = _exchange(tmp_path, 2, change=Change(encode=encode))
    _stub(monkeypatch, verification)
    assert main([*_argv(exchange, tmp_path, 2, True), "--json"]) == ERROR
    assert json.loads(capsys.readouterr().err)["reason"] == f"EXTERNAL_PAIRED_{reason}"


@pytest.mark.parametrize(
    ("name", "values", "reason"),
    [
        ("paired/schema.json", {"extra": {}}, "PROFILE_REQUIRED"),
        ("paired/schema.json", {"schema": "x"}, "PROFILE_REQUIRED"),
        ("paired/schema.json", {"format_scope": "x"}, "PROFILE_REQUIRED"),
        ("trajectory/schema.json", {"document": 1}, "PROFILE_REQUIRED"),
        ("paired/execution.json", {"schema": "x"}, "PROFILE_REQUIRED"),
        ("paired/execution.json", {"format_scope": "x"}, "PROFILE_REQUIRED"),
        ("trajectory/trajectory.json", {"schema": "x"}, "PROFILE_REQUIRED"),
        ("trajectory/trajectory.json", {"format_scope": "x"}, "PROFILE_REQUIRED"),
        ("paired/schema.json", {"row": {}}, "MANIFEST_MISMATCH"),
        ("trajectory/manifest.json", {"extra": 1}, "MANIFEST_MISMATCH"),
    ],
)
def test_a_file_changed_after_sealing_is_refused(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    name: str,
    values: dict[str, object],
    reason: str,
) -> None:
    exchange, verification = _exchange(tmp_path, 2)
    _stub(monkeypatch, verification)
    path = exchange / name
    path.write_bytes(_json({**json.loads(path.read_bytes()), **values}))
    assert main([*_argv(exchange, tmp_path, 2, True), "--json"]) == ERROR
    assert json.loads(capsys.readouterr().err)["reason"] == f"EXTERNAL_PAIRED_{reason}"


WRONG_RESPONSES: list[tuple[Callable[[dict[str, Any]], object], str]] = [
    (lambda report: report.update(human_review="done"), "RESPONSE_UNSUPPORTED"),
    (lambda report: report["data"].update(schema="x"), "RESPONSE_UNSUPPORTED"),
    (lambda report: report["data"]["slots"].pop(), "BINDING_MISMATCH"),
]


@pytest.mark.parametrize(("edit", "reason"), WRONG_RESPONSES)
def test_a_verifier_response_with_another_shape_is_refused(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    edit: Callable[[dict[str, Any]], object],
    reason: str,
) -> None:
    exchange, verification = _exchange(tmp_path, 2)
    edit(verification)
    _stub(monkeypatch, verification)
    assert main([*_argv(exchange, tmp_path, 2, True), "--json"]) == ERROR
    assert json.loads(capsys.readouterr().err)["reason"] == f"GOPPI_EXTERNAL_VERIFIER_{reason}"


def test_selection_options_need_a_registered_stage_and_split(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    def explore(execution: Any, rows: Any, _trajectory: Any) -> None:
        for document in (execution, *rows):
            document["split"] = "explore"

    exchange, verification = _exchange(tmp_path, 2, change=Change(explore))
    _stub(monkeypatch, verification)
    argv = _argv(exchange, tmp_path, 2, True)
    argv[argv.index("confirm")] = "explore"
    assert main([*argv, "--json"]) == ERROR
    assert json.loads(capsys.readouterr().err)["reason"] == "EXTERNAL_PAIRED_SELECTION_MISMATCH"


@pytest.mark.parametrize("option", ["--result", "--policy", "--checklist"])
def test_external_report_takes_no_other_ledger_input(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], option: str,
) -> None:
    unread = str(tmp_path / "unread.json")
    argv = ["statistics-ledger", "--external-report", unread, option, unread, "--json"]
    assert main(argv) == ERROR
    assert json.loads(capsys.readouterr().err)["reason"] == "INVALID_ARGUMENTS_SEE_HELP"


@pytest.mark.parametrize(
    ("options", "dropped"),
    [
        (["--groups", "unread.json"], ()),
        (["--include-mc-resolution"], ()),
        (["--make-policy"], ("--policy",)),
        ([], ("--stage",)),
        ([], ("--split",)),
        (["--input", "unread.json"], ("--exchange",)),
    ],
)
def test_external_profile_refuses_options_that_it_does_not_support(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    options: list[str],
    dropped: tuple[str, ...],
) -> None:
    exchange, verification = _exchange(tmp_path, 2)
    _stub(monkeypatch, verification)
    argv = _argv(exchange, tmp_path, 2, True)
    for name in dropped:
        del argv[argv.index(name) : argv.index(name) + 2]
    assert main([*argv, *options, "--json"]) == ERROR
    captured = capsys.readouterr()
    assert not captured.out
    assert json.loads(captured.err)["reason"] == "INVALID_ARGUMENTS_SEE_HELP"


def _eleven_repeats(report: dict[str, Any]) -> None:
    """Add a repeat that no exchange permits, with every total in agreement."""
    slots = report["slot_history"]
    slots.extend(dict(slot) for slot in slots[:2])
    report["source"].update(row_count=len(slots), unsupported_units=len(slots))
    report["result"]["counts"]["additional_repeat_slots_excluded"] += 2
    report["grading"].update(planned_slots=len(slots), transcribed_slots=len(slots))


def _half_a_repeat(report: dict[str, Any]) -> None:
    """Remove one slot, with every total in agreement."""
    slots = report["slot_history"]
    slots.pop()
    report["source"].update(row_count=len(slots), unsupported_units=len(slots))
    report["result"]["counts"]["additional_repeat_slots_excluded"] -= 1
    report["grading"].update(planned_slots=len(slots), transcribed_slots=len(slots))


def _hide_later_repeat(report: dict[str, Any]) -> None:
    report["slot_history"][1]["result_status"] = "missing"


def _float_source(report: dict[str, Any]) -> None:
    total = float(report["source"]["row_count"])
    report["source"].update(row_count=total, unsupported_units=total)


@pytest.mark.parametrize(
    ("edit", "reason"),
    [
        (_eleven_repeats, COUNTS),
        (_half_a_repeat, COUNTS),
        (_hide_later_repeat, HISTORY),
        (_float_source, COUNTS),
    ],
)
def test_external_ledger_refuses_impossible_repeats(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    edit: Callable[[dict[str, Any]], None],
    reason: str,
) -> None:
    report = _report(tmp_path, monkeypatch, capsys, [("0" * 10, "1" * 10)])
    assert _record(tmp_path, capsys, report)[0] == 0
    edit(report)
    code, _, err = _record(tmp_path, capsys, report)
    assert code == ERROR
    assert json.loads(err)["reason"] == reason


def _regrade(report: dict[str, Any], index: int, change: int, **values: object) -> None:
    """Change one slot and keep the grading counts in agreement with it."""
    report["slot_history"][index].update(values)
    report["grading"]["transcribed_slots"] += change
    report["grading"]["not_evaluated_slots"] -= change


def _swap_missing_slot(report: dict[str, Any]) -> None:
    slots = report["slot_history"]
    slots[0], slots[2] = slots[2], slots[0]


def _grade_a_missing_slot(report: dict[str, Any]) -> None:
    _regrade(
        report, 2, 1,
        terminal_state="graded_observed", outcome_origin=ORIGIN, result_status="observed",
    )


def _exclude_an_incomplete_case(report: dict[str, Any]) -> None:
    report["conditions"].update(source_mismatch_policy="exclude", excluded_mismatch_cases=1)


def _forget_the_exclusion(report: dict[str, Any]) -> None:
    report["conditions"].update(reported_mismatch_cases=0, excluded_mismatch_cases=0)


def _exclude_half_a_case(report: dict[str, Any]) -> None:
    report["slot_history"][2]["result_status"] = "observed"
    _counts(missing_slots=1, observed_zero_slots=2)(report)
    _reasons(("missing", "unknown", 1))(report)


def _observe_an_ungraded_repeat(report: dict[str, Any]) -> None:
    report["slot_history"][1]["result_status"] = "observed"


@pytest.mark.parametrize(
    ("outcomes", "mutation", "edit"),
    [
        ([("0", "1"), ("a", "n")], "", _swap_missing_slot),
        ([("0", "1"), ("a", "n")], "", _grade_a_missing_slot),
        ([("0", "1"), ("a", "1")], "", _exclude_an_incomplete_case),
        ([("0", "1"), ("0", "1")], "exclude-condition", _forget_the_exclusion),
        ([("0", "1"), ("0", "1")], "exclude-condition", _exclude_half_a_case),
        ([("0a", "11"), ("00", "11")], "", _observe_an_ungraded_repeat),
    ],
)
def test_external_ledger_refuses_a_slot_history_that_the_counts_contradict(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    outcomes: list[tuple[str, str]],
    mutation: str,
    edit: Callable[[dict[str, Any]], None],
) -> None:
    report = _report(tmp_path, monkeypatch, capsys, outcomes, mutation)
    assert _record(tmp_path, capsys, report)[0] == 0
    edit(report)
    code, _, err = _record(tmp_path, capsys, report)
    assert code == ERROR
    assert json.loads(err)["reason"] == "EXTERNAL_PAIRED_SLOT_HISTORY_INVALID"
