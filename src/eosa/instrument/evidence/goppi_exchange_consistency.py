"""Card: exchange-integrity | Paper: goppi paired exchange v1/v2 | Stage: producer-bridge.

Cross-document rules for one decoded Goppi paired exchange.

The caller has already bound each document to its bytes and to its contract schema. These
rules find missing, duplicated or altered records. They cannot find an exchange that was
rewritten as a whole with every record, count and digest made to agree again.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from eosa.instrument.evidence.goppi_identity import length_prefixed_digest
from eosa.instrument.evidence.goppi_trajectory import (
    AVAILABILITIES,
    CAPTURE_PROFILE_BY_RUNNER,
    EXTENDED_PAIRED_SCHEMA_DIGEST,
    MAX_SPANS_PER_UNIT,
    STAGES,
    THINKING_LEVEL_NOT_SENT,
)

type Json = dict[str, Any]
type UnitKey = tuple[str, int, str]

ARMS = ("baseline", "candidate")
SPLITS = {"same_batch": "explore", "held_in": "explore", "held_out": "confirm"}
ROSTER_DOMAIN = "goppi:paired-trajectory-roster:v1"
REPEAT_RUN_DOMAIN = "goppi:local-stage-repeat-run:v1"
# The stop reason or the verdict of the stage that ended the cycle.
_NOT_RUN_REASONS = {
    "partial": "earlier_stage_partial_stop",
    "budget": "earlier_stage_budget_stop",
    "hard_failure": "earlier_stage_hard_failure",
    "rejected": "earlier_stage_rejected",
    "indeterminate": "earlier_stage_indeterminate",
}
_CLOSED_REASON_CODES = {
    "partial": "partial_stage",
    "budget": "budget_stop",
    "hard_failure": "hard_failure",
}
_SALT_LIMITATIONS = {
    "csprng_generated": [],
    "synthetic_fixture_fixed": ["split_salt_guessable"],
    "human_supplied": ["split_salt_guessable"],
}
# Each capture reason has one availability. Only these two leave a unit without a context.
_AVAILABILITY_BY_REASON = {
    None: "retained",
    "capture_policy_unrecorded": "not_retained",
    "capture_limit_exceeded": "not_retained",
    "recovered_bundle_not_retained": "not_retained",
    "receipt_derived_trace": "not_retained",
    "no_evaluated_outcomes": "not_retained",
    "profile_not_supported": "unsupported",
    "capture_completion_missing": "interrupted",
    "pi_lifecycle_interrupted": "interrupted",
    "pi_lifecycle_malformed": "malformed",
    "source_storage_write_failed": "storage_failure",
}
_REASONS_WITHOUT_CONTEXT = frozenset({"capture_policy_unrecorded", "profile_not_supported"})
_LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/+-]*\Z")
_SECRET_SHAPED = re.compile(
    r"\A(?:sk|ghp|github_pat|npm|xox)[-_]"
    r"|api[-_]?key|private[-_]?key|secret|token|password|credential",
    re.IGNORECASE,
)
_ATTESTED_REPEAT_MINIMUM = 2
_HARNESS_BINDINGS = {
    None: "not_applicable_no_evaluated_stages",
    "v1_primary_only": "v1_not_reverified",
    "v2_attested_repeat": "v2_verified_against_patch_manifest",
}


class ExchangeInconsistency(ValueError):
    """One reason and location. Only closed enums and flags may expose differing values."""

    def __init__(
        self, reason: str, location: str, *, values: tuple[str | bool, str | None] | None = None
    ) -> None:
        self.reason, self.location = reason, location
        self.values = values
        super().__init__(reason)


@dataclass(frozen=True)
class ExchangeDocuments:
    """Schema-valid documents and the raw hash of the paired manifest."""

    execution: Json
    rows: Sequence[Json]
    paired_manifest: Json
    paired_manifest_sha256: str
    trajectory: Json
    trajectory_manifest: Json


def _require(condition: bool, reason: str, location: str) -> None:
    if not condition:
        raise ExchangeInconsistency(reason, location)


def _bind(actual: Mapping[str, Any], expected: Mapping[str, Any], reason: str, where: str) -> None:
    for name, value in expected.items():
        _require(actual[name] == value, reason, f"{where}/{name}")


def check_v1(documents: ExchangeDocuments) -> None:
    """Raise ExchangeInconsistency at the first rule that a v1 exchange breaks."""
    stages, source = documents.execution["stages"], documents.execution["source"]
    _check_shared_rules(documents)
    finished = len(stages) == len(STAGES) and stages[-1]["execution_status"] == "evaluated"
    _require(
        finished or source["cycle_status"] == "stopped",
        "EXCHANGE_CYCLE_STATUS_INVALID",
        "/execution/source/cycle_status",
    )


def check_v2(documents: ExchangeDocuments) -> None:
    """Raise ExchangeInconsistency at the first rule that a v2 exchange breaks."""
    execution = documents.execution
    _check_schema_selection(documents)
    _check_shared_rules(documents)
    _check_verdicts(execution)
    _check_builds(execution)
    _check_source_declarations(execution["source"])
    _check_runner_model(documents)


def check_v4(documents: ExchangeDocuments) -> None:
    """Raise ExchangeInconsistency at the first rule that a v4 execution breaks.

    Version 4 states no verdict. The marks of its block `comparison` say how each stage ended.
    """
    execution = documents.execution
    _check_stages_v4(execution)
    _check_counts(documents)
    _check_paired_links(documents)
    _check_rows(execution, documents.rows)
    _check_trajectory(documents)
    _check_builds(execution)
    _check_source_declarations(execution["source"])
    _check_runner_model(documents)


def _check_stages_v4(execution: Json) -> None:
    """Bind stop codes, later stages and the mixed order to the recorded stage states."""
    stages: list[Json] = execution["stages"]
    _require(
        tuple(stage["stage"] for stage in stages) == STAGES,
        "EXCHANGE_STAGE_ORDER_INVALID",
        "/execution/stages",
    )
    reason: str | None = None
    ended = False
    for index, stage in enumerate(stages):
        where = f"/execution/stages/{index}"
        status = stage["execution_status"]
        _require(stage["split"] == SPLITS[stage["stage"]], "EXCHANGE_STAGE_INVALID", where)
        if status == "not_run":
            _require(
                stage["not_run_reason"] == reason,
                "EXCHANGE_STAGE_INVALID",
                f"{where}/not_run_reason",
            )
            ended = True
            continue
        _require(not ended, "EXCHANGE_STAGE_ORDER_INVALID", where)
        _require(
            stage["stage_run_id"] == execution["source"]["cycle_run_id"],
            "EXCHANGE_STAGE_INVALID",
            f"{where}/stage_run_id",
        )
        if status == "evaluated":
            _require(
                stage["primary_inference_repeat_index"] == 0,
                "EXCHANGE_REPEAT_POLICY_INVALID",
                f"{where}/primary_inference_repeat_index",
            )
        ended = status == "closed"
        marks = execution["comparison"]["stages"].get(stage["stage"], {})
        reason = "earlier_stage_not_passed"
        if ended:
            expected = _CLOSED_REASON_CODES[stage["stop_reason"]]
            if stage["reason_code"] != expected:
                raise ExchangeInconsistency(
                    "EXCHANGE_STAGE_INVALID",
                    f"{where}/reason_code",
                    values=(stage["reason_code"], expected),
                )
            reason = _NOT_RUN_REASONS[stage["stop_reason"]]
        elif marks.get("screen_passed") is True:
            reason = None

    # Only held_in and held_out contribute sessions. The record has no start times.
    order = execution["comparison"]["mixed_order_kept"]
    if order is not None and not any(s["execution_status"] == "evaluated" for s in stages[1:]):
        raise ExchangeInconsistency(
            "EXCHANGE_STAGE_INVALID", "/execution/comparison/mixed_order_kept", values=(order, None)
        )


def _check_runner_model(documents: ExchangeDocuments) -> None:
    declared = documents.execution["source"]["runner_declaration"]["model"]
    for index, unit in enumerate(documents.trajectory["units"]):
        _require(
            unit["context"] is None or unit["context"]["runner_model"] == declared,
            "EXCHANGE_TRAJECTORY_BINDING_MISMATCH",
            f"/trajectory/units/{index}/context/runner_model",
        )


def _check_schema_selection(documents: ExchangeDocuments) -> None:
    """An exchange has the second v2 schema if, and only if, Goppi sent no thinking level."""
    files = {item["path"]: item["sha256"] for item in documents.paired_manifest["files"]}
    declaration = documents.execution["source"]["runner_declaration"]
    _require(
        (files["schema.json"] == EXTENDED_PAIRED_SCHEMA_DIGEST)
        == (declaration["thinking_level_source"] == THINKING_LEVEL_NOT_SENT),
        "EXCHANGE_SCHEMA_CONTENT_MISMATCH",
        "/paired_manifest/files",
    )


def _check_shared_rules(documents: ExchangeDocuments) -> None:
    _check_stages(documents.execution)
    _check_counts(documents)
    _check_paired_links(documents)
    _check_rows(documents.execution, documents.rows)
    _check_trajectory(documents)


def _evaluated(execution: Json) -> list[Json]:
    return [stage for stage in execution["stages"] if stage["execution_status"] == "evaluated"]


def _check_stages(execution: Json) -> None:
    """The stages are an ordered prefix, and only the last executed stage can be closed."""
    stages: list[Json] = execution["stages"]
    names = tuple(stage["stage"] for stage in stages)
    _require(names == STAGES[: len(names)], "EXCHANGE_STAGE_ORDER_INVALID", "/execution/stages")
    ended = False
    for index, stage in enumerate(stages):
        where = f"/execution/stages/{index}"
        status = stage["execution_status"]
        _require(stage["split"] == SPLITS[stage["stage"]], "EXCHANGE_STAGE_INVALID", where)
        _require(ended == (status == "not_run"), "EXCHANGE_STAGE_ORDER_INVALID", where)
        _require(
            status == "not_run" or stage["stage_run_id"] == execution["source"]["cycle_run_id"],
            "EXCHANGE_STAGE_INVALID",
            f"{where}/stage_run_id",
        )
        ended = ended or status == "closed" or _verdict_ends_cycle(stage)


def _verdict_ends_cycle(stage: Json) -> bool:
    """Only v2 records the verdict of an evaluated stage."""
    return stage.get("classification", "screened") in ("rejected", "indeterminate")


def _check_verdicts(execution: Json) -> None:
    """Only a completed cycle is confirmed, and later stages name what ended the cycle."""
    stages: list[Json] = execution["stages"]
    executed = [stage for stage in stages if stage["execution_status"] != "not_run"]
    last = executed[-1]
    verdict = last["classification"]
    completed = execution["source"]["cycle_status"] == "completed"
    _require(
        all(stage["classification"] == "screened" for stage in executed[:-1])
        and verdict != "screened"
        and (verdict == "confirmed") == completed
        and (not completed or last["stage"] == STAGES[-1]),
        "EXCHANGE_CYCLE_STATUS_INVALID",
        "/execution/stages",
    )
    ending = last["stop_reason"] if last["execution_status"] == "closed" else verdict
    for index in range(len(executed), len(stages)):
        _require(
            stages[index]["not_run_reason"] == _NOT_RUN_REASONS[ending],
            "EXCHANGE_STAGE_INVALID",
            f"/execution/stages/{index}/not_run_reason",
        )


def _check_builds(execution: Json) -> None:
    """A recorded build has a digest or the reason why it has none."""
    builds = [stage["stage_build"] for stage in execution["stages"]] + [execution["export_build"]]
    for build in builds:
        _require(
            build is None
            or build["record_state"] == "not_recorded"
            or (build["build_digest"] is None)
            != (build["build_digest_unavailable_reason"] is None),
            "EXCHANGE_BUILD_RECORD_INVALID",
            "/execution",
        )


def _check_source_declarations(source: Json) -> None:
    salt, declaration = source["split_salt"], source["runner_declaration"]
    _require(
        salt["limitations"] == _SALT_LIMITATIONS[salt["origin"]],
        "EXCHANGE_SOURCE_DECLARATION_INVALID",
        "/execution/source/split_salt",
    )
    labels = (declaration[name] for name in ("provider", "model", "thinking_level"))
    _require(
        declaration["profile"] == source["runner"]["profile"]
        and all(label is None or _is_safe_label(label) for label in labels)
        and (
            declaration["thinking_level_source"] != "runner_default"
            or declaration["thinking_level"] == "max"
        ),
        "EXCHANGE_SOURCE_DECLARATION_INVALID",
        "/execution/source/runner_declaration",
    )


def _is_safe_label(value: str) -> bool:
    return _LABEL.match(value) is not None and _SECRET_SHAPED.search(value) is None


def _check_counts(documents: ExchangeDocuments) -> None:
    execution = documents.execution
    stages: list[Json] = execution["stages"]
    statuses = Counter(stage["execution_status"] for stage in stages)
    for index, stage in enumerate(stages):
        planned = stage["planned_case_count"] * len(ARMS) * stage["authenticated_repeat_count"]
        _require(
            stage["exported_row_count"] == planned,
            "EXCHANGE_COUNT_MISMATCH",
            f"/execution/stages/{index}/exported_row_count",
        )
    expected = {
        "stage_artifact_count": statuses["evaluated"] + statuses["closed"],
        "evaluated_stage_count": statuses["evaluated"],
        "closed_stage_count": statuses["closed"],
        "planned_stage_case_count_total": sum(stage["planned_case_count"] for stage in stages),
        "authenticated_repeat_count_total": sum(
            stage["authenticated_repeat_count"] for stage in stages
        ),
        "row_count": len(documents.rows),
    }
    if "not_run_stage_count" in execution["counts"]:
        expected["not_run_stage_count"] = statuses["not_run"]
    _bind(execution["counts"], expected, "EXCHANGE_COUNT_MISMATCH", "/execution/counts")
    _require(
        sum(stage["exported_row_count"] for stage in stages) == len(documents.rows),
        "EXCHANGE_COUNT_MISMATCH",
        "/rows",
    )
    _require(
        documents.paired_manifest["row_count"] == len(documents.rows),
        "EXCHANGE_COUNT_MISMATCH",
        "/paired_manifest/row_count",
    )


def _check_paired_links(documents: ExchangeDocuments) -> None:
    source = documents.execution["source"]
    _bind(
        documents.paired_manifest,
        {
            "source_plan_digest": source["plan_digest"],
            "source_result_authentication_tag": source["result_authentication_tag"],
        },
        "EXCHANGE_SOURCE_LINK_MISMATCH",
        "/paired_manifest",
    )


def _check_rows(execution: Json, rows: Sequence[Json]) -> None:
    evaluated = _evaluated(execution)
    proofs = {row["repeat_proof"] for row in rows}
    policies = {
        (stage["authenticated_repeat_count"], stage["primary_inference_repeat_index"])
        for stage in evaluated
    }
    _require(
        len(proofs) == len(policies) == min(len(evaluated), 1),
        "EXCHANGE_REPEAT_POLICY_INVALID",
        "/rows",
    )
    proof = next(iter(proofs), None)
    _require(
        execution["claims"]["outcome_harness_binding"] == _HARNESS_BINDINGS[proof],
        "EXCHANGE_REPEAT_POLICY_INVALID",
        "/execution/claims/outcome_harness_binding",
    )
    _require(
        proof is None or _repeat_policy_is_valid(proof, *next(iter(policies))),
        "EXCHANGE_REPEAT_POLICY_INVALID",
        "/execution/stages",
    )
    _check_results(rows)
    start = 0
    for stage in evaluated:
        end = start + stage["exported_row_count"]
        _check_stage_rows(execution["source"], stage, rows[start:end], start)
        start = end


def _repeat_policy_is_valid(proof: str, repeats: int, primary: int) -> bool:
    if proof == "v1_primary_only":
        return (repeats, primary) == (1, 0)
    return repeats >= _ATTESTED_REPEAT_MINIMUM and primary < repeats


def _check_results(rows: Sequence[Json]) -> None:
    """An observed value was not rescored, and one case always has the same verifier."""
    verifiers: Json = {}
    for index, row in enumerate(rows):
        result = row["result"]
        _require(
            result["status"] != "observed" or result["verifier_value"] == result["scored_value"],
            "EXCHANGE_ROW_RESULT_INVALID",
            f"/rows/{index}/result",
        )
        _require(
            verifiers.setdefault(row["case_id"], row["verifier"]) == row["verifier"],
            "EXCHANGE_ROW_BINDING_MISMATCH",
            f"/rows/{index}/verifier",
        )


def _check_stage_rows(source: Json, stage: Json, rows: Sequence[Json], start: int) -> None:
    keys = [(row["repeat_index"], row["arm"], row["case_id"]) for row in rows]
    where = f"/rows/{start}"
    for offset, row in enumerate(rows):
        _bind(
            row,
            _row_bindings(source, stage, row),
            "EXCHANGE_ROW_BINDING_MISMATCH",
            f"/rows/{start + offset}",
        )
    _require(len(set(keys)) == len(keys), "EXCHANGE_ROW_DUPLICATE", where)
    cases = list(dict.fromkeys(case for _, _, case in keys))
    planned = [
        (repeat, arm, case)
        for repeat in range(stage["authenticated_repeat_count"])
        for arm in ARMS
        for case in cases
    ]
    _require(
        len(cases) == stage["planned_case_count"] and set(keys) == set(planned),
        "EXCHANGE_ROW_COVERAGE_MISMATCH",
        where,
    )
    _require(keys == planned, "EXCHANGE_ROW_ORDER_INVALID", where)


def _row_bindings(source: Json, stage: Json, row: Json) -> Json:
    repeat = row["repeat_index"]
    return {
        "stage": stage["stage"],
        "split": stage["split"],
        "cycle_run_id": source["cycle_run_id"],
        "stage_run_id": stage["stage_run_id"],
        "repeat_run_id": _repeat_run_id(stage, row),
        "evalset_digest": source["evalset_digest"],
        "split_policy_digest": source["split_policy_digest"],
        "assignment_digest": source["assignment_digest"],
        "config_digest": source["project_config_digest"],
        "primary_inference": repeat == stage["primary_inference_repeat_index"],
    }


def _repeat_run_id(stage: Json, row: Json) -> str:
    if row["repeat_proof"] == "v1_primary_only":
        return stage["stage_run_id"]
    parts = (stage["stage_run_id"], stage["stage"], stage["stage_input_digest"])
    return length_prefixed_digest((REPEAT_RUN_DOMAIN, *parts, str(row["repeat_index"])))


def _check_trajectory(documents: ExchangeDocuments) -> None:
    execution, trajectory = documents.execution, documents.trajectory
    source = execution["source"]
    link = {
        "paired_manifest_digest": documents.paired_manifest["content_digest"],
        "paired_manifest_sha256": documents.paired_manifest_sha256,
    }
    for name, document in (
        ("trajectory_manifest", documents.trajectory_manifest),
        ("trajectory", trajectory),
    ):
        _bind(document, link, "EXCHANGE_PAIRED_LINK_MISMATCH", f"/{name}")
    _bind(
        trajectory["source"],
        {name: source[name] for name in trajectory["source"]},
        "EXCHANGE_SOURCE_LINK_MISMATCH",
        "/trajectory/source",
    )
    closed = [s["stage"] for s in execution["stages"] if s["execution_status"] == "closed"]
    _bind(
        trajectory,
        {
            "closed_stages": closed,
            "profile": CAPTURE_PROFILE_BY_RUNNER[source["runner"]["profile"]],
        },
        "EXCHANGE_TRAJECTORY_BINDING_MISMATCH",
        "/trajectory",
    )
    counts = _check_units(documents)
    _bind(
        trajectory["availability_counts"],
        {**{name: counts[name] for name in AVAILABILITIES}, "total": len(documents.rows)},
        "EXCHANGE_COUNT_MISMATCH",
        "/trajectory/availability_counts",
    )


def _unit_rows(documents: ExchangeDocuments) -> Iterator[tuple[UnitKey, tuple[Json, list[Json]]]]:
    """Each evaluated stage, repeat and arm has one block of rows and one unit."""
    start = 0
    for stage in _evaluated(documents.execution):
        for _ in range(stage["authenticated_repeat_count"] * len(ARMS)):
            end = start + stage["planned_case_count"]
            block = documents.rows[start:end]
            yield _unit_key(block[0]), (stage, list(block))
            start = end


def _unit_key(value: Json) -> UnitKey:
    return value["stage"], value["repeat_index"], value["arm"]


def _check_units(documents: ExchangeDocuments) -> Counter[str]:
    units: list[Json] = documents.trajectory["units"]
    expected = dict(_unit_rows(documents))
    keys = [_unit_key(unit["unit"]) for unit in units]
    _require(
        len(keys) == len(expected) and set(keys) == set(expected),
        "EXCHANGE_TRAJECTORY_COVERAGE_MISMATCH",
        "/trajectory/units",
    )
    counts: Counter[str] = Counter()
    for index, (unit, key) in enumerate(zip(units, keys, strict=True)):
        stage, rows = expected[key]
        where = f"/trajectory/units/{index}"
        _check_unit(unit, stage, rows, where)
        _check_availability(unit, documents.trajectory["profile"], where)
        _check_spans(unit, where)
        if unit["context"] is not None:
            _bind(
                unit["context"],
                _context_bindings(documents.execution["source"], stage, unit),
                "EXCHANGE_TRAJECTORY_BINDING_MISMATCH",
                f"{where}/context",
            )
        counts[unit["source_availability"]] += len(rows)
    return counts


def _check_unit(unit: Json, stage: Json, rows: list[Json], where: str) -> None:
    first, cases = rows[0], unit["cases"]
    identity = {name: first[name] for name in unit["unit"] if name != "stage_input_digest"}
    identity["stage_input_digest"] = stage["stage_input_digest"]
    _bind(unit["unit"], identity, "EXCHANGE_TRAJECTORY_BINDING_MISMATCH", f"{where}/unit")
    # The cases can be in another order than the rows. The roster digest follows the unit.
    by_case = {row["case_id"]: row for row in rows}
    roster = [case["row_key"]["case_id"] for case in cases]
    _require(
        len(roster) == len(rows) and set(roster) == set(by_case),
        "EXCHANGE_TRAJECTORY_COVERAGE_MISMATCH",
        f"{where}/cases",
    )
    _bind(
        unit,
        {
            "roster_count": len(roster),
            "roster_digest": length_prefixed_digest((ROSTER_DOMAIN, *roster)),
            "bundle_digest": first["evidence_digest"],
        },
        "EXCHANGE_TRAJECTORY_BINDING_MISMATCH",
        where,
    )
    for index, case in enumerate(cases):
        row = by_case[roster[index]]
        expected = {
            "row_key": {name: row[name] for name in case["row_key"]},
            "evidence_digest": first["evidence_digest"],
            "trace_digest": first["trace_digest"],
            "verifier": row["verifier"],
        }
        spot = f"{where}/cases/{index}"
        _bind(case, expected, "EXCHANGE_TRAJECTORY_BINDING_MISMATCH", spot)
        # One evidence bundle and one aggregate trace cover the whole unit.
        shared = {name: first[name] for name in ("evidence_digest", "trace_digest")}
        _bind(row, shared, "EXCHANGE_ROW_BINDING_MISMATCH", spot)


def _check_availability(unit: Json, profile: str, where: str) -> None:
    reason = unit["unavailable_reason"]
    has_context = reason not in _REASONS_WITHOUT_CONTEXT
    expected = {
        "source_availability": _AVAILABILITY_BY_REASON[reason],
        "capture_completeness": "complete" if reason is None else "incomplete",
        "capture_profile": profile if has_context else None,
    }
    _bind(unit, expected, "EXCHANGE_TRAJECTORY_AVAILABILITY_INVALID", where)
    _require(
        (unit["context"] is not None) == has_context,
        "EXCHANGE_TRAJECTORY_AVAILABILITY_INVALID",
        f"{where}/context",
    )
    _require(
        unit["context"] is None or _is_safe_label(unit["context"]["runner_model"]),
        "EXCHANGE_LABEL_INVALID",
        f"{where}/context/runner_model",
    )


def _check_spans(unit: Json, where: str) -> None:
    """Each case of a retained unit has spans and an observation. Other units have none."""
    retained = unit["source_availability"] == "retained"
    seen: set[str] = set()
    for index, case in enumerate(unit["cases"]):
        spot, observation = f"{where}/cases/{index}", case["verifier_observation"]
        _require(
            retained == bool(case["spans"]) == (observation is not None),
            "EXCHANGE_TRAJECTORY_AVAILABILITY_INVALID",
            spot,
        )
        _require(
            observation is None or observation["case_id"] == case["row_key"]["case_id"],
            "EXCHANGE_TRAJECTORY_BINDING_MISMATCH",
            f"{spot}/verifier_observation",
        )
        identifiers = {span["span_id"] for span in case["spans"]}
        _require(
            len(identifiers) == len(case["spans"]) and seen.isdisjoint(identifiers),
            "EXCHANGE_SPAN_DUPLICATE",
            f"{spot}/spans",
        )
        seen |= identifiers
        _require(len(seen) <= MAX_SPANS_PER_UNIT, "EXCHANGE_SPAN_LIMIT", where)
        _require(
            all(
                span["kind"] == "llm" or _is_safe_label(span["tool_name"]) for span in case["spans"]
            ),
            "EXCHANGE_LABEL_INVALID",
            f"{spot}/spans",
        )


def _context_bindings(source: Json, stage: Json, unit: Json) -> Json:
    return {
        **{
            name: source[name]
            for name in (
                "plan_digest",
                "execution_identity_digest",
                "evalset_digest",
                "split_policy_digest",
                "assignment_digest",
                "baseline_snapshot_digest",
                "candidate_snapshot_digest",
            )
        },
        "config_digest": source["project_config_digest"],
        "runner_profile": source["runner"]["profile"],
        "runner_base_identity_digest": source["runner"]["profile_identity_digest"],
        "verifier_profile_identity_digest": source["verifier"]["profile_identity_digest"],
        "declared_repeats": stage["authenticated_repeat_count"],
        "roster_count": unit["roster_count"],
        "roster_digest": unit["roster_digest"],
    }
