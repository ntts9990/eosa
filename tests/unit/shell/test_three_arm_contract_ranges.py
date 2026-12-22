"""Check that the packaged schemas and the three-arm reader admit the same field values.

Each row changes one field of a valid exchange. The JSON Schemas and
`evaluate_three_arm_v2` judge the changed exchange separately. A range that only one
of them enforces therefore fails here.

Two kinds of value are not listed. Rules that compare fields, positions, or files belong
to the reader alone. A whole number written as `1.0` cannot reach either check, because
canonical JSON writes it as `1`.

The range vectors at the end are the list that the producer and both verifiers share.
The complete command reads each one from files.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator, Sequence
from copy import deepcopy
from functools import cache
from pathlib import Path
from typing import Any, cast

import pytest
from _repo_paths import repo_root
from eosa_core.canonical import canonical_bytes

from eosa.cli.statistics_three_arm import main
from eosa.instrument.evidence.common_paired import ENDPOINT_REASONS, MISSING_REASONS
from eosa.instrument.evidence.three_arm_budget import MAX_SAFE_INT
from eosa.instrument.evidence.three_arm_input import (
    MAX_CASES,
    MAX_REPEAT_ID,
    MAX_SLOTS,
    ThreeArmInputError,
)
from eosa.instrument.evidence.three_arm_report import evaluate_three_arm_v2
from eosa.instrument.evidence.three_arm_result import (
    ResultConsistencyError,
    validate_three_arm_result,
)
from eosa.instrument.ingest.schema import packaged_validator

Exchange = dict[str, Any]
CONFORMANCE = repo_root(Path(__file__).resolve()) / "fixtures/conformance"
SAMPLE = CONFORMANCE / "three-arm-missing-condition-v1"
VECTOR_BYTES = (CONFORMANCE / "three-arm-range-vectors-v1/range-vectors.json").read_bytes()
VECTORS: dict[str, Any] = json.loads(VECTOR_BYTES)
VECTORS_SHA256 = "adb45015b9ccd6e17eb88ef31b4a2940fddf0343aad25ee341cc2c4216f07f4d"
SCHEMAS = {
    "input": "goppi_eosa.paired_binary_common_input.v2",
    "declaration": "goppi_eosa.paired_binary_common_declaration.v2",
    "sidecar": "goppi_eosa.paired_binary_partition.v2",
}
RESULT_SCHEMA = "goppi_eosa.three_arm_comparison.v1"
ARMS = ("baseline", "candidate", "control")
REPORTED, UNREPORTED = "operator_declared_unverified", "unavailable"
SMALLEST = 5e-324
RULE = {"rule_id": "simple", "version": "1", "rule_source": "fixed"}
IDENTITY = {"kind": "opaque_label", "value": "x"}
SLOT = "cases.0.repeats.0.control"
ATTEMPT = f"{SLOT}.attempts.0"


class _Absent:
    def __repr__(self) -> str:
        return "absent"


Values = tuple[Any, ...]
Field = tuple[str, Values, Values]
ABSENT = _Absent()
NOT_TEXT: Values = (5, True, [], ABSENT)
NAME: tuple[Values, Values] = ("x", "n" * 128), ("", "n" * 129, None, *NOT_TEXT)
OPTIONAL_NAME: tuple[Values, Values] = (None, "x", "n" * 128), ("", "n" * 129, 5, True, [])
AMOUNT: Values = (0, SMALLEST, 0.5, 1, MAX_SAFE_INT)
NOT_AMOUNT: Values = (
    *(-1, -SMALLEST, MAX_SAFE_INT + 1, float(MAX_SAFE_INT + 1), 1e21),
    *(True, "1", [], ABSENT),
)
FLAG: tuple[Values, Values] = (True, False), (0, 1, "true", None, ABSENT)
NO_DRAW: list[list[int]] = [[]]
LABEL_LENGTH = 40
REJECTED = 2
TOKEN_MARK = "value-token"
TOKEN_PLACE = f'"{TOKEN_MARK}"'.encode()

DECLARATION: tuple[Field, ...] = (
    ("schema", (), ("x", None, ABSENT)),
    ("primary_repeat_index", (0,), (1, -1, False, None, ABSENT)),
    ("planned_arms", (), (["baseline"], ["candidate", "baseline"], [], None, ABSENT)),
    ("arm_identities.control", (IDENTITY,), (None, {}, {"kind": "x"}, {"value": "x"})),
    ("arm_identities.control.kind", ("x",), (5, None, ABSENT)),
    ("arm_identities.control.value", ("x",), (5, None, ABSENT)),
    ("arm_identities.other", (), (IDENTITY,)),
    ("control_rule", (RULE,), (None, {}, [], "x", {**RULE, "extra": "x"}, ABSENT)),
    *((f"control_rule.{key}", ("x",), ("", 5, None, ABSENT)) for key in RULE),
    ("policy", (), (None, {}, [], ABSENT)),
    ("policy.invariant_expected", (None, *NAME[0]), ("", "n" * 129, *NOT_TEXT)),
    ("policy.max_infra_retries", (0, 1, 3), (-1, 4, 1.5, True, "1", None, ABSENT)),
    ("policy.invariant_mismatch", ("record", "exclude", ABSENT), ("", "ignore", True, None)),
    (
        "minimum_difference",
        (0, SMALLEST, 0.5, 0.9999999999999999),
        (1, -1, -SMALLEST, True, False, "0", None, ABSENT),
    ),
    ("bootstrap", (), (None, {}, [], ABSENT)),
    (
        "bootstrap.seed",
        (0, 1, MAX_SAFE_INT),
        (-1, -MAX_SAFE_INT, MAX_SAFE_INT + 1, 10**400, 1.5, True, "1", None, ABSENT),
    ),
    ("bootstrap.resamples", (64,), (63, 10_001, True, None, ABSENT)),
    ("bootstrap.bootstrap_indices", (), ([[0]] * 63, NO_DRAW * 64, [[-1]] * 64, [[True]] * 64)),
    ("bootstrap.confidence", (0.95,), (0.9, "0.95", None, ABSENT)),
    ("bootstrap.simultaneous_method", (), ("x", None, ABSENT)),
    ("bootstrap.group_order", (), ("x", None, ABSENT)),
    ("bootstrap.generator", ("x", "n" * 5000), ("", None, *NOT_TEXT)),
    ("bootstrap.independent_clusters", *FLAG),
    ("bootstrap.fixed_sample", *FLAG),
    ("bootstrap.pre_outcome_uniform_sampling", *FLAG),
    ("bootstrap.extra", (), (1,)),
    ("budget_cap", (ABSENT,), (None, {}, [])),
    ("budget_cap.scope", (), ("x", None, ABSENT)),
    (
        "budget_cap.duration_ms",
        (0, 1, MAX_SAFE_INT),
        (-1, MAX_SAFE_INT + 1, 1e21, 1.5, True, "1", None, ABSENT),
    ),
    ("budget_cap.cost_usd", AMOUNT, (*NOT_AMOUNT, None)),
    ("budget_cap.extra", (), (1,)),
    ("stage", ("held_out",), ("same_batch", "held_in", "x", None, ABSENT)),
    ("split", ("confirm",), ("explore", "x", None, ABSENT)),
    (
        "verifier_profile",
        ("operator_json_stdio_v1", "goppi_exact_match_v1"),
        ("", "x", "other_profile_v1", "operator_json_stdio_v1x", None, *NOT_TEXT),
    ),
    ("multiple_comparison", (), ("x", None, ABSENT)),
    ("runner", ({}, {"profile": "x"}), (None, [], "x", ABSENT)),
    ("cases", (), ([], None, ABSENT)),
    ("cases.0.expected_action", ("x",), ("", None, *NOT_TEXT)),
    ("cases.0.opposite_action", (None, "x"), ("", *NOT_TEXT)),
    *(
        (f"cases.0.{name}_digest", ("sha256:" + "0" * 64,), ("", "0" * 64, None, ABSENT))
        for name in ("answer", "instruction", "verifier")
    ),
    ("planned_slots", (), ([], None, ABSENT)),
    ("planned_slots.0.repeat_id", (0,), (-1, MAX_REPEAT_ID + 1, True, "0", None, ABSENT)),
    ("planned_slots.0.case_id", (), ("", "n" * 129, None, *NOT_TEXT)),
    ("planned_slots.0.arm", (), ("x", None, ABSENT)),
    ("planned_slots.0.extra", (), (1,)),
)
INPUT: tuple[Field, ...] = (
    ("schema", (), ("x", None, ABSENT)),
    ("extra", (), (1,)),
    ("cases", (), ([], None, ABSENT)),
    ("cases.0.case_id", (), ("", "n" * 129, None, *NOT_TEXT)),
    ("cases.0.repeats", ([{"repeat_id": 0}],), ([], None, ABSENT)),
    ("cases.0.repeats.0.repeat_id", (0, MAX_REPEAT_ID), (-1, MAX_REPEAT_ID + 1, True, None)),
    (f"{SLOT}.extra", (), (1,)),
    (f"{SLOT}.condition_digest", ("0" * 64,), ("", "A" * 64, None, ABSENT)),
    (f"{SLOT}.observed_condition", ("x", "n" * 128), ("", "n" * 129, 5, True, [])),
    (f"{SLOT}.observed_action", *OPTIONAL_NAME),
    (
        f"{SLOT}.outcome",
        ({"status": "observed", "value": 0}, {"status": "observed", "value": 1}),
        (
            {"status": "observed", "value": 2},
            {"status": "observed", "value": True},
            {"status": "observed"},
            {"status": "x"},
            None,
            ABSENT,
        ),
    ),
    (f"{SLOT}.outcome_origin", (), ("", "x", None, ABSENT)),
    (f"{SLOT}.budget_state", ("cap_absent", ABSENT), ("", "x")),
    (f"{SLOT}.actual_compliance", (), ("x", None)),
    (f"{SLOT}.unreported_attempts", (), (None, {}, {"duration_ms": 5, "cost_usd": 0})),
    (f"{SLOT}.history.reserved", (True,), (1, "true", None, ABSENT)),
    (f"{SLOT}.history.reservation_count", (1,), (-1, 5, True, None, ABSENT)),
    (f"{SLOT}.history.max_infra_retries", (1,), (-1, 4, True, None, ABSENT)),
    (f"{SLOT}.history.terminal_state", ("graded_observed",), ("", "x", None, ABSENT)),
    (f"{SLOT}.history.extra", (), (1,)),
    (f"{ATTEMPT}.attempt_index", (0,), (-1, 4, True, None, ABSENT)),
    (
        f"{ATTEMPT}.reservation_sequence",
        (1, MAX_SAFE_INT),
        (0, -1, MAX_SAFE_INT + 1, 1.5, True, None, ABSENT),
    ),
    (f"{ATTEMPT}.retry_reason", (None,), ("", 5, True, ABSENT)),
    (f"{ATTEMPT}.attachment_sha256", ("sha256:" + "0" * 64,), ("", "0" * 64, 5, ABSENT)),
    (f"{ATTEMPT}.duration_ms", (None, *AMOUNT), NOT_AMOUNT),
    (f"{ATTEMPT}.cost_usd", (None, *AMOUNT), NOT_AMOUNT),
    (f"{ATTEMPT}.duration_source", (REPORTED,), ("", "x", None, ABSENT)),
    (f"{ATTEMPT}.cost_source", (REPORTED,), ("", "x", None, ABSENT)),
    (f"{ATTEMPT}.extra", (), (1,)),
)
SIDECAR: tuple[Field, ...] = (
    ("schema", (), ("x", None, ABSENT)),
    ("clusters", (), ([], None, ABSENT)),
    ("extra", (), (1,)),
)


def _slots(exchange: Exchange) -> Iterator[dict[str, Any]]:
    for case in exchange["input"]["cases"]:
        for repeat in case["repeats"]:
            yield from (repeat[arm] for arm in ARMS if arm in repeat)


def _exchange() -> Exchange:
    """Turn the pinned sample into three graded arms without a budget cap."""
    exchange = {
        name: json.loads((SAMPLE / f"{name}.json").read_bytes())
        for name in ("input", "declaration", "partition", "sidecar")
    }
    del exchange["declaration"]["budget_cap"]
    for slot in _slots(exchange):
        slot.update(observed_condition="same-budget", outcome={"status": "observed", "value": 1})
        for name in ("budget_state", "actual_compliance", "unreported_attempts"):
            del slot[name]
    return exchange


def _cap(exchange: Exchange) -> None:
    """Declare a limit that attempts without any usage keep at every accepted value."""
    exchange["declaration"]["budget_cap"] = {
        "scope": "per_case_repeat_arm_cumulative_attempts",
        "duration_ms": 1,
        "cost_usd": 1,
    }
    for slot in _slots(exchange):
        slot["attempts"][0].update(duration_ms=0, cost_usd=0)
        slot.update(
            budget_state="reported_within_cap",
            actual_compliance="not_authenticated",
            unreported_attempts={"duration_ms": 0, "cost_usd": 0},
        )


def _places(document: Any, parts: Sequence[str]) -> Iterator[tuple[Any, Any]]:
    """Find each container and key that a path names. A star names every item or arm."""
    head, *rest = parts
    if type(document) is list:
        size = len(cast(list[object], document))
        keys: Sequence[Any] = range(size) if head == "*" else [int(head)]
    else:
        keys = [arm for arm in ARMS if arm in document] if head == "*" else [head]
    for key in keys:
        if rest:
            yield from _places(document[key], rest)
        else:
            yield document, key


def _put(document: Any, path: str, value: object) -> None:
    for container, key in list(_places(document, path.split("."))):
        if value is ABSENT:
            container.pop(key, None)
        else:
            container[key] = deepcopy(value)


def _restate(exchange: Exchange, path: str, value: object) -> None:
    """Change the claims that must follow a declared value, so only one field is new."""
    for slot in _slots(exchange):
        if path == "policy.invariant_expected" and value is None:
            slot["observed_condition"] = None
        elif path == "policy.max_infra_retries":
            slot["history"]["max_infra_retries"] = value
        elif path == "verifier_profile":
            copied = value != "goppi_exact_match_v1"
            origin = "external_judgment_transcribed" if copied else "goppi_verifier_recomputed"
            slot["outcome_origin"] = slot["history"]["outcome_origin"] = origin


@cache
def _validator(schema: str) -> Any:
    return packaged_validator(schema)


def _verdicts(exchange: Exchange) -> tuple[bool, bool]:
    admitted = all(_validator(schema).is_valid(exchange[name]) for name, schema in SCHEMAS.items())
    try:
        _evaluate(exchange)
    except ThreeArmInputError:
        return admitted, False
    return admitted, True


def _evaluate(exchange: Exchange) -> dict[str, Any]:
    source, sidecar = exchange["input"], exchange["sidecar"]
    return evaluate_three_arm_v2(
        source,
        exchange["declaration"],
        exchange["partition"],
        sidecar,
        input_identity=sidecar["input_identity"],
        declaration_digest=source["condition_digest"],
        partition_digest=sidecar["partition_digest"],
    )


def _rows(name: str, fields: tuple[Field, ...]) -> Iterator[Any]:
    for path, accepted, rejected in fields:
        for valid, values in ((True, accepted), (False, rejected)):
            for value in values:
                label = repr(value)
                text = label if len(label) <= LABEL_LENGTH else f"{label[:20]}...{len(label)}"
                yield pytest.param(name, path, value, valid, id=f"{name}:{path}={text}")


@pytest.mark.parametrize(
    ("name", "path", "value", "valid"),
    [
        *_rows("declaration", DECLARATION),
        *_rows("input", INPUT),
        *_rows("sidecar", SIDECAR),
    ],
)
def test_schema_and_reader_agree_on_each_field_value(
    name: str, path: str, value: object, valid: bool
) -> None:
    exchange = _exchange()
    if path.startswith("budget_cap."):
        _cap(exchange)
    _put(exchange[name], path, value)
    if name == "declaration":
        _restate(exchange, path, value)
    if value is None and path in (f"{ATTEMPT}.duration_ms", f"{ATTEMPT}.cost_usd"):
        source = path.removesuffix("_ms").removesuffix("_usd") + "_source"
        _put(exchange[name], source, UNREPORTED)
    assert _verdicts(exchange) == (valid, valid)


@pytest.mark.parametrize(
    ("status", "reason", "valid"),
    [
        *(("missing", reason, True) for reason in sorted(MISSING_REASONS - {"not_started"})),
        *(("endpoint_failure", reason, True) for reason in sorted(ENDPOINT_REASONS)),
        ("missing", "agent_timeout", False),
        ("missing", "x", False),
        ("missing", "", False),
        ("missing", None, False),
        ("endpoint_failure", "unknown", False),
        ("endpoint_failure", "x", False),
    ],
)
def test_schema_and_reader_agree_on_each_missing_reason(
    status: str, reason: str | None, valid: bool
) -> None:
    exchange = _exchange()
    slot = exchange["input"]["cases"][0]["repeats"][0]["control"]
    slot["outcome"] = {"status": status, "reason": reason}
    slot["outcome_origin"] = slot["history"]["outcome_origin"] = "not_evaluated"
    verdictless = (status, reason) == ("missing", "verifier")
    slot["history"]["terminal_state"] = "graded_missing" if verdictless else status
    assert _verdicts(exchange) == (valid, valid)


@pytest.mark.parametrize(
    ("stage", "split", "valid"),
    [
        ("held_out", "confirm", True),
        ("held_out", "explore", False),
        ("held_in", "explore", True),
        ("held_in", "confirm", False),
        ("same_batch", "explore", True),
        ("same_batch", "confirm", False),
    ],
)
def test_schema_and_reader_agree_on_each_stage_and_split(
    stage: str, split: str, valid: bool
) -> None:
    exchange = _exchange()
    exchange["declaration"].update(stage=stage, split=split)
    assert _verdicts(exchange) == (valid, valid)


def _without_control(exchange: Exchange) -> None:
    declaration = exchange["declaration"]
    declaration.update(planned_arms=["baseline", "candidate"], control_rule=None)
    declaration["planned_slots"] = [
        slot for slot in declaration["planned_slots"] if slot["arm"] != "control"
    ]
    del declaration["arm_identities"]["control"]
    del exchange["input"]["cases"][0]["repeats"][0]["control"]


@pytest.mark.parametrize(
    ("path", "value", "valid"),
    [
        ("control_rule", None, True),
        ("control_rule", RULE, False),
        ("control_rule", {}, False),
        ("control_rule", False, False),
        ("control_rule", ABSENT, False),
        ("arm_identities.control", IDENTITY, False),
        ("arm_identities.candidate", ABSENT, False),
    ],
)
def test_schema_and_reader_agree_on_a_declaration_without_a_control(
    path: str, value: object, valid: bool
) -> None:
    exchange = _exchange()
    _without_control(exchange)
    _put(exchange["declaration"], path, value)
    assert _verdicts(exchange) == (valid, valid)


def test_schema_and_reader_share_the_list_limits() -> None:
    source = _validator(SCHEMAS["input"]).schema
    declaration = _validator(SCHEMAS["declaration"]).schema
    cases = source["properties"]["cases"]
    assert (cases["minItems"], cases["maxItems"]) == (1, MAX_CASES)
    repeats = cases["items"]["properties"]["repeats"]
    assert (repeats["minItems"], repeats["maxItems"]) == (1, MAX_REPEAT_ID + 1)
    assert declaration["properties"]["planned_slots"]["maxItems"] == MAX_SLOTS
    assert declaration["properties"]["cases"]["maxItems"] == MAX_CASES


@pytest.mark.parametrize("field", ["duration_ms", "cost_usd"])
@pytest.mark.parametrize("place", ["cap", "attempt"])
def test_result_schema_and_verifier_share_the_amount_limit(place: str, field: str) -> None:
    exchange = _exchange()
    _cap(exchange)
    exchange["declaration"]["budget_cap"][field] = MAX_SAFE_INT
    if place == "attempt":
        slot = exchange["input"]["cases"][0]["repeats"][0]["control"]
        slot["attempts"][0][field] = MAX_SAFE_INT
    report = _evaluate(exchange)
    validator = _validator(RESULT_SCHEMA)
    assert validator.is_valid(report)
    validate_three_arm_result(report)

    budget = report["budget"]
    row = next(slot for slot in budget["slots"] if slot["arm"] == "control")
    amounts = budget["cap"] if place == "cap" else row["attempts"][0]
    assert amounts[field] == MAX_SAFE_INT
    amounts[field] += 1
    assert not validator.is_valid(report)
    with pytest.raises(ResultConsistencyError, match="INVALID_BUDGET_REPORT"):
        validate_three_arm_result(report)


def _vector_base(name: str) -> Exchange:
    """Build one base exchange with the properties that the vector file states."""
    exchange = _exchange()
    _cap(exchange)
    for slot in _slots(exchange):
        slot["attempts"][0].update(duration_ms=10, cost_usd=0.01)
    if name == "two_arm":
        _without_control(exchange)
    for base in dict.fromkeys(("three_arm", name)):
        for path, value in VECTORS["bases"][base]["declaration"].items():
            _put(exchange["declaration"], path, value)
    if name == "no_condition_rule":
        for slot in _slots(exchange):
            slot["observed_condition"] = None
    return exchange


def _text(value: dict[str, Any]) -> str:
    codes = value["repeat"] * value["count"] if "repeat" in value else value["code_points"]
    return "".join(chr(int(code, 16)) for code in codes)


def _write(directory: Path, exchange: Exchange, token: bytes = b"") -> list[str]:
    """Write the exchange with consistent digests and one literal token for the value."""

    def encode(document: object) -> bytes:
        return canonical_bytes(document).replace(TOKEN_PLACE, token) + b"\n"

    files = {"partition": (SAMPLE / "partition.json").read_bytes()}
    files["declaration"] = encode(exchange["declaration"])
    digest = hashlib.sha256(files["declaration"]).hexdigest()
    for holder in (exchange["input"], *_slots(exchange)):
        holder["condition_digest"] = digest
    files["input"] = encode(exchange["input"])
    exchange["sidecar"]["input_identity"] = hashlib.sha256(files["input"]).hexdigest()
    files["sidecar"] = encode(exchange["sidecar"])
    args = ["--json"]
    for name, raw in files.items():
        path = directory / f"{name}.json"
        path.write_bytes(raw)
        args.extend((f"--{name}", str(path)))
    return args


def _vector_rows() -> Iterator[Any]:
    for field in VECTORS["fields"]:
        for vector in field["vectors"]:
            label = f"{field['id']}:{vector['name']}"
            value = vector["value"]
            if "json" in value:
                token = value["json"]
            elif "absent" in value:
                token = None
            else:
                token = json.dumps(_text(value), ensure_ascii=False)
            yield pytest.param(field, vector, token, id=label)
    for place in VECTORS["string_rule"]["locations"]:
        for vector in VECTORS["string_rule"]["vectors"]:
            token = json.dumps(place["prefix"] + _text(vector["value"]), ensure_ascii=False)
            if place.get("as_single_item_array"):
                token = f"[{token}]"
            yield pytest.param(place, vector, token, id=f"{place['pointer']}:{vector['name']}")


def test_range_vectors_keep_the_shared_bytes() -> None:
    assert hashlib.sha256(VECTOR_BYTES).hexdigest() == VECTORS_SHA256


@pytest.mark.parametrize("name", list(VECTORS["bases"]))
def test_command_accepts_each_range_vector_base(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], name: str
) -> None:
    assert main(_write(tmp_path, _vector_base(name))) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["slot_issues"] == {}
    states = {slot["state"] for slot in report["budget"]["slots"]}
    assert states == {"reported_within_cap"}


@pytest.mark.parametrize(("place", "vector", "token"), list(_vector_rows()))
def test_command_gives_the_decided_answer_for_each_range_vector(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    place: dict[str, Any],
    vector: dict[str, Any],
    token: str | None,
) -> None:
    exchange = _vector_base(vector["base"])
    name = place["file"].removesuffix(".json")
    marker = ABSENT if token is None else TOKEN_MARK
    _put(exchange[name], place["pointer"].strip("/").replace("/", "."), marker)
    for extra in vector.get("also_set", []):
        document = exchange[extra["file"].removesuffix(".json")]
        _put(document, extra["pointer"].strip("/").replace("/", "."), _text(extra["value"]))
    # A lone surrogate has no UTF-8 form, so this error handler writes its `\u` escape.
    raw = (token or "").encode("utf-8", "backslashreplace")
    status = main(_write(tmp_path, exchange, raw))
    captured = capsys.readouterr()
    if vector["expect"] == "accept":
        assert (status, captured.err) == (0, "")
    else:
        assert (status, captured.out) == (REJECTED, "")
        assert json.loads(captured.err)["location"] == f"/{name}"


@pytest.mark.parametrize(
    ("name", "path"),
    [
        ("declaration", "bootstrap.seed"),
        ("declaration", "minimum_difference"),
        ("declaration", "budget_cap.duration_ms"),
        ("declaration", "budget_cap.cost_usd"),
        ("input", f"{ATTEMPT}.duration_ms"),
        ("input", f"{ATTEMPT}.cost_usd"),
    ],
)
def test_command_rejects_a_negative_zero_token(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], name: str, path: str
) -> None:
    exchange = _vector_base("three_arm")
    _put(exchange[name], path, TOKEN_MARK)
    assert main(_write(tmp_path, exchange, b"-0")) == REJECTED
    error = json.loads(capsys.readouterr().err)
    assert (error["reason"], error["location"]) == ("NONCANONICAL_JSON_INPUT", f"/{name}")
