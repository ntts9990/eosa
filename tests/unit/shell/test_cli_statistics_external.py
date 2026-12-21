"""Independent synthetic external exchanges and verifier responses."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, cast

import pytest

from eosa.cli.main import main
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
) -> list[dict[str, object]]:
    return [
        {
            "schema": "goppi.external_paired_exchange.row.v1",
            "import_id": import_id,
            "slot_key": f"{case}:{arm}:0",
            "attachment_set_digest": _sha(f"attachment-{case}-{arm}".encode()),
            "grade_digest": _sha(f"grade-{case}-{arm}".encode()),
            "stage": "held_out",
            "split": "confirm",
            "case_id": case,
            "arm": arm,
            "repeat_index": 0,
            "repeat_proof": "external_reserved",
            "primary_inference": True,
            "planned": True,
            "slot_history": _history(1, "graded_observed", origin),
            "verifier": {"verifier_id": case, "verifier_digest": digest, "outcome_origin": origin},
            "result": {
                "status": "observed",
                "value_kind": "binary",
                "verifier_value": index > 0 and arm == "candidate",
                "scored_value": index > 0 and arm == "candidate",
            },
        }
        for index, case in enumerate(cases)
        for arm in ("baseline", "candidate")
    ]


def _execution(
    cases: list[str],
    digest: str,
    identity: dict[str, str],
    origin: str,
) -> dict[str, object]:
    row_count = 2 * len(cases)
    return {
        **identity,
        "schema": "goppi.external_paired_exchange.execution.v1",
        "status": "complete",
        "declaration_digest": digest,
        "stage": "held_out",
        "split": "confirm",
        "case_ids": cases,
        "repeats": 1,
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
        "condition_findings": [
            {
                "case_id": case,
                "expected": "synthetic",
                "attached": [True, True],
                "observed": ["synthetic", "other" if index else "synthetic"],
                "mismatch": bool(index),
            }
            for index, case in enumerate(cases)
        ],
        "verifier": {"outcome_origin": origin, "profile": PROFILES[origin]},
        "claims": dict(CLAIMS),
        "counts": {
            "planned_slots": row_count,
            "row_count": row_count,
            "observed": row_count,
            "missing": 0,
        },
    }


def _exchange(
    root: Path,
    n: int,
    mutation: str = "",
    *,
    origin: str = ORIGIN,
    execution_origin_edits: dict[str, object] | None = None,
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
    cases = [f"example-{index}" for index in range(n)]
    identity = {"format_scope": SCOPE, "import_id": "example-import"}
    digest = _sha(
        b"goppi:exact-match:v1"
        if origin == RECOMPUTED and mutation != "wrong-exact-digest"
        else b"synthetic independent verifier"
    )
    rows = _synthetic_rows(cases, identity["import_id"], digest, origin)
    execution = _execution(cases, digest, identity, origin)
    if mutation == "native-runner":
        cast(dict[str, object], execution["runner"])["profile"] = "native"
    elif mutation == "mixed-origin":
        cast(dict[str, object], rows[-1]["verifier"])["outcome_origin"] = RECOMPUTED
    elif mutation == "exclude-condition":
        _missing_primary(execution, rows)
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
    origin_counts = _origin_counts(rows)
    claims = {**CLAIMS, "external_judgment_transcribed": origin_counts["transcribed"] != 0}
    execution["claims"] = claims.copy()
    cast(dict[str, object], execution["counts"])["origin_counts"] = {
        **origin_counts,
        **(execution_origin_edits or {}),
    }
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
    (paired / "rows.jsonl").write_bytes(b"".join(_json(row) for row in rows))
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


def _missing() -> dict[str, object]:
    return {"status": "missing", "reason": "unknown", "scored_value": None, "verifier_value": None}


def _missing_primary(execution: dict[str, object], rows: list[dict[str, object]]) -> None:
    cast(dict[str, object], execution["conditions"])["invariant_mismatch"] = "exclude"
    cast(dict[str, object], execution["counts"]).update(observed=2, missing=2)
    for row in rows[2:]:
        row["result"] = _missing()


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
    "mutation",
    (
        "order",
        "duplicate",
        "missing",
        "digest",
        "import",
        "spans",
        "capture",
        "retained",
        "native-runner",
        "stale-hashes",
        "snapshot",
        "wrong-scope",
        "boolean-count",
        "unexpected-file",
    ),
)
def test_external_refuses_unbound_or_nonexternal_evidence(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    mutation: str,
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
    assert str(tmp_path) not in captured.err
    assert "example-import" not in captured.err


@pytest.mark.parametrize(
    "mutation",
    (
        "mixed-origin",
        "wrong-origin",
        "missing-claim",
        "invalid-row-history",
        "history-count",
        "history-order",
        "history-origin",
        "history-result",
        "missing-transcribed",
        "wrong-exact-digest",
    ),
)
def test_external_result_and_summary_refuse_origin_or_claim_disagreement(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    mutation: str,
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
    assert json.loads(captured.err)["code"] in ("INVALID_INPUT", "INPUT_BINDING_MISMATCH")
    assert main([*argv, "--view", "summary"]) == ERROR
    assert not capsys.readouterr().out


@pytest.mark.parametrize(
    "field",
    (
        "limitations",
        "execution_observed_by_goppi",
        "unsupported_units",
        "declared_outcome_origin",
        "history-origin",
        "history-count",
        "history-limit",
        "history-status",
        "transcribed",
        "transcribed-count",
        "recomputed-count",
        "not-evaluated-count",
        "transcription-scope",
    ),
)
def test_external_ledger_and_summary_refuse_dropped_limits_and_inconsistent_population(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    field: str,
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
    assert not capsys.readouterr().out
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
        execution_origin_edits=edits if location in {"execution", "both"} else None,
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
    ("variant", "response_claim"),
    [
        ("all-missing", True),
        ("", False),
        ("execution-claim-true", None),
        ("execution-claim-false", None),
        ("execution-count-under", None),
        ("execution-count-over", None),
    ],
)
def test_external_refuses_claim_or_execution_count_conflicts_in_either_direction(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    variant: str,
    response_claim: bool | None,
) -> None:
    exchange, verification = _exchange(tmp_path, 2, variant)
    if response_claim is not None:
        verification["data"]["claims"]["external_judgment_transcribed"] = response_claim
    _stub(monkeypatch, verification)
    args = _argv(exchange, tmp_path, 2, True)
    assert main([*args, "--json"]) == ERROR
    error = json.loads(capsys.readouterr().err)
    assert error["reason"] in (
        "GOPPI_EXTERNAL_VERIFIER_BINDING_MISMATCH",
        "EXTERNAL_PAIRED_EXECUTION_CLAIMS_MISMATCH",
        "EXTERNAL_PAIRED_COUNT_MISMATCH",
    )
    assert main([*args, "--view", "summary"]) == ERROR
    assert not capsys.readouterr().out
