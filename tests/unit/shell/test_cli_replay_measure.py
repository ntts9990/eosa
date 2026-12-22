"""Replay uses retained bytes, one manifest, and complete current outcome agreement."""

from __future__ import annotations

import copy
import functools
import json
import math
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

import pytest
from _repo_paths import repo_root
from eosa_core.canonical import canonical_bytes

from eosa._number_agreement import RELATIVE_TOLERANCE, numbers_agree
from eosa.cli import measure, measurement_flow, record_measure, replay_measure
from eosa.cli.evidence import EvidenceError
from eosa.cli.main import main
from eosa.instrument.ingest.schema import SchemaConfigurationError
from eosa.measurement import eprocess
from eosa.measurement_contract.semantics import DECISION_REASONS, STATUS_VERDICTS, THRESHOLD
from eosa.service import records

REFUSAL_EXIT = 2

FIXTURES = repo_root(Path(__file__).resolve()) / "fixtures/examples/event-measurement"


def capture(tmp_path: Path, raw: bytes | None = None) -> Path:
    observation, policy = tmp_path / "observation", tmp_path / "policy"
    observation.write_bytes(raw if raw is not None else (FIXTURES / "read-input.json").read_bytes())
    policy.write_bytes((FIXTURES / "policy.json").read_bytes())
    store = tmp_path / "store"
    record_measure.run_record_measure(observation, policy, store, "sample")
    observation.unlink()
    policy.unlink()
    return store


def invoke(store: Path, capsys: pytest.CaptureFixture[str]) -> tuple[int, dict[str, Any]]:
    code = main(["records", "replay-measure", "--root", str(store), "--id", "sample", "--json"])
    output = capsys.readouterr()
    assert not (output.out and output.err)
    assert bool(output.err) == (code == REFUSAL_EXIT)
    return code, json.loads(output.out or output.err)


def tree(store: Path) -> dict[str, bytes]:
    return {str(p.relative_to(store)): p.read_bytes() for p in store.rglob("*") if p.is_file()}


def copy_record(
    store: Path, target: Path, changes: dict[str, bytes | None], *, kind: str = "measurement.event"
) -> None:
    manifest = records.read_record(store, "sample").manifest
    files: list[records.CapturedRecordFile] = []
    for entry in cast(list[dict[str, Any]], manifest["files"]):
        name = entry["name"]
        raw = changes.get(
            name,
            records.read_record_file(
                store, "sample", name, max_bytes=measure.OBSERVATION_MAX_BYTES
            ).data,
        )
        if raw is not None:
            files.append(records.CapturedRecordFile(name, entry["role"], raw, entry["media_type"]))
    for name, raw in changes.items():
        if raw is not None and not any(f.name == name for f in files):
            files.append(records.CapturedRecordFile(name, "log", raw, "application/json"))
    records.save_captured_record(
        target,
        records.CapturedRecordSpec(
            record_id="sample",
            kind=kind,
            label="Replay fixture",
            metadata={},
            links=(),
            selection_excluded=None,
            rerun_verification={"status": "not_performed", "reference": None},
            provenance={"verified": False, "attestation_ref": None},
            files=tuple(files),
        ),
    )


@pytest.mark.parametrize(
    "raw",
    [None, b"broken", b" " * (1024 * 1024) + (FIXTURES / "read-input.json").read_bytes()],
    ids=["read", "diagnostic", "above_one_mib"],
)
def test_recovery_match_without_originals_is_read_only(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], raw: bytes | None
) -> None:
    store = capture(tmp_path, raw)
    before = tree(store)
    code, report = invoke(store, capsys)
    assert code == 0
    assert report["comparison"]["state"] == "match"
    assert report["stored"]["outcome"] == report["recomputed"]["outcome"]
    assert report["stored"]["canonical_digest"] == report["recomputed"]["canonical_digest"]
    assert tree(store) == before


def test_missing_and_altered_record_preserve_record_errors(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = capture(tmp_path)
    source = next(p for p in store.rglob("observation.bin"))
    source.write_bytes(b"broken")
    code, error = invoke(store, capsys)
    assert code == REFUSAL_EXIT and error["schema"] == "record_error.v1"
    code, error = invoke(tmp_path / "missing", capsys)
    assert code == REFUSAL_EXIT and error["schema"] == "record_error.v1"
    assert str(tmp_path) not in json.dumps(error)


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"source/policy.bin": None}, "INCOMPLETE_MEASUREMENT_RECORD"),
        (
            {
                "analysis/error.json": canonical_bytes(
                    measure.MeasurementError("INVALID_POLICY", "OBJECT_REQUIRED", "/policy").payload
                )
            },
            "AMBIGUOUS_MEASUREMENT_OUTCOME",
        ),
        ({"analysis/read.json": b"{}"}, "INVALID_STORED_MEASUREMENT_OUTCOME"),
    ],
)
def test_refusal_shapes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], change: dict[str, bytes | None], reason: str
) -> None:
    store = capture(tmp_path)
    copy_record(store, tmp_path / "copy", change)
    code, error = invoke(tmp_path / "copy", capsys)
    assert code == REFUSAL_EXIT and error["reason"] == reason


def test_unsupported_diagnostic(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    store = capture(tmp_path, b"broken")
    copy_record(
        store,
        tmp_path / "copy",
        {
            "analysis/error.json": canonical_bytes(
                measure.MeasurementError(
                    "SOURCE_READ_FAILED", "SOURCE_READ_FAILED", "/observation"
                ).payload
            )
        },
    )
    code, error = invoke(tmp_path / "copy", capsys)
    assert code == REFUSAL_EXIT and error["reason"] == "UNSUPPORTED_STORED_MEASUREMENT_DIAGNOSTIC"


def test_valid_changed_source_identity_is_mismatch(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = capture(tmp_path)
    document = json.loads(records.read_record_file(store, "sample", "analysis/read.json").data)
    document["sources"]["observations"] = ["sha256:" + "0" * 64]
    copy_record(store, tmp_path / "copy", {"analysis/read.json": canonical_bytes(document)})
    code, report = invoke(tmp_path / "copy", capsys)
    assert code == 1 and report["comparison"]["state"] == "mismatch"


@pytest.mark.parametrize("malformed", [False, True])
def test_result_error_kind_mismatch(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], malformed: bool
) -> None:
    store = capture(tmp_path, b"broken" if malformed else None)
    raw = (FIXTURES / "read-input.json").read_bytes() if malformed else b"broken"
    copy_record(store, tmp_path / "copy", {"source/observation.bin": raw})
    code, report = invoke(tmp_path / "copy", capsys)
    assert code == 1
    assert report["stored"]["outcome"]["state"] != report["recomputed"]["outcome"]["state"]


def test_manifest_swap_refuses_before_calculation(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    store = capture(tmp_path)
    original = replay_measure.read_record_file

    def changed(*args: Any, **kwargs: Any) -> records.RecordFileSnapshot:
        return replace(original(*args, **kwargs), manifest_digest="sha256:" + "0" * 64)

    monkeypatch.setattr(replay_measure, "read_record_file", changed)

    def forbidden(_: measure.InputReader) -> dict[str, Any]:
        pytest.fail("calculated before identity check")

    monkeypatch.setattr(measurement_flow, "read_measurement", forbidden)
    code, error = invoke(store, capsys)
    assert code == REFUSAL_EXIT and error["reason"] == "RECORD_MANIFEST_IDENTITY_MISMATCH"


def test_invocation_and_unrelated_bytes_are_ignored(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = capture(tmp_path)
    next(store.rglob("invocation.json")).write_bytes(b"execute rm -rf /; read /private/token")
    code, report = invoke(store, capsys)
    assert code == 0 and report["verification_scope"] == replay_measure.VERIFICATION_SCOPE


def test_current_internal_fault_and_configuration_refuse(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    store = capture(tmp_path)

    def fail(_: Any) -> Any:
        raise ValueError("private data")

    monkeypatch.setattr(measurement_flow, "read_measurement", fail)
    code, error = invoke(store, capsys)
    assert code == REFUSAL_EXIT and error["code"] == "INTERNAL_ERROR"

    def broken(_: str) -> Any:
        raise SchemaConfigurationError("private data")

    monkeypatch.setattr(replay_measure, "packaged_validator", broken)
    code, error = invoke(store, capsys)
    assert code == REFUSAL_EXIT and error["code"] == "SCHEMA_CONFIGURATION_ERROR"
    assert "private data" not in json.dumps(error)


def test_output_admission(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    store = capture(tmp_path)
    monkeypatch.setattr(replay_measure, "OUTPUT_MAX_BYTES", 32)
    code, error = invoke(store, capsys)
    assert code == REFUSAL_EXIT and error["code"] == "OUTPUT_LIMIT_EXCEEDED"


def test_withheld_read_matches_without_promoting_measurement(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    payload = json.loads((FIXTURES / "read-input.json").read_bytes())
    selector = payload["payload"]["measurement_semantics"]["outcome"]
    for reading in payload["payload"]["readings"]:
        if all(reading.get(key) == selector[key] for key in ("instrument", "metric_id")):
            reading["rows"].pop()
    store = capture(tmp_path, canonical_bytes(payload))
    code, report = invoke(store, capsys)
    assert code == 0
    assert report["recomputed"]["outcome"]["report"]["verdict"] == "not_measured"


def test_contradictory_stored_read_refuses(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = capture(tmp_path)
    document = json.loads(records.read_record_file(store, "sample", "analysis/read.json").data)
    document["verdict"] = "fail"
    copy_record(store, tmp_path / "copy", {"analysis/read.json": canonical_bytes(document)})
    code, error = invoke(tmp_path / "copy", capsys)
    assert code == REFUSAL_EXIT and error["reason"] == "INVALID_STORED_MEASUREMENT_OUTCOME"


@pytest.mark.parametrize("extra", [0, 1])
def test_role_bound_admission(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], extra: int
) -> None:
    store = capture(tmp_path)
    raw = (FIXTURES / "read-input.json").read_bytes()
    raw += b" " * (measure.OBSERVATION_MAX_BYTES - len(raw) + extra)
    copy_record(store, tmp_path / "copy", {"source/observation.bin": raw})
    code, report = invoke(tmp_path / "copy", capsys)
    assert code == (REFUSAL_EXIT if extra else 0)
    if extra:
        assert report["schema"] == "record_error.v1"
        assert report["code"] == "INPUT_LIMIT_EXCEEDED"


def test_unsupported_kind(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    store = capture(tmp_path)
    copy_record(store, tmp_path / "copy", {}, kind="other.record")
    code, error = invoke(tmp_path / "copy", capsys)
    assert code == REFUSAL_EXIT and error["reason"] == "UNSUPPORTED_MEASUREMENT_RECORD"


@pytest.mark.parametrize(
    "fault", ["INTERNAL_ERROR", "SOURCE_READ_FAILED", "SCHEMA_CONFIGURATION_ERROR"]
)
def test_current_ineligible_diagnostics_refuse(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    store = capture(tmp_path)

    def fail(_: measure.InputReader) -> dict[str, Any]:
        raise measure.MeasurementError(fault, "INTERNAL_ERROR")

    monkeypatch.setattr(measurement_flow, "read_measurement", fail)
    code, report = invoke(store, capsys)
    assert code == REFUSAL_EXIT
    assert report["schema"] == "evidence_error.v2"


def test_all_contracts_preloaded_even_for_malformed_source(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    store = capture(tmp_path, b"broken")
    original = replay_measure.packaged_validator

    def fail(name: str) -> Any:
        if name == "observation.v1":
            raise SchemaConfigurationError("broken installation")
        return original(name)

    monkeypatch.setattr(replay_measure, "packaged_validator", fail)
    code, report = invoke(store, capsys)
    assert code == REFUSAL_EXIT and report["code"] == "SCHEMA_CONFIGURATION_ERROR"


def test_actual_acquisition_capture_is_incomplete(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    policy = tmp_path / "policy"
    policy.write_bytes((FIXTURES / "policy.json").read_bytes())
    store = tmp_path / "store"
    record_measure.run_record_measure(tmp_path / "missing", policy, store, "sample")
    policy.unlink()
    code, report = invoke(store, capsys)
    assert code == REFUSAL_EXIT and report["reason"] == "INCOMPLETE_MEASUREMENT_RECORD"


def test_wrong_fixed_file_role_refuses(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    store = capture(tmp_path)
    snapshot = records.read_record(store, "sample")
    for entry in cast(list[dict[str, Any]], snapshot.manifest["files"]):
        if entry["name"] == "source/policy.bin":
            entry["role"] = "log"

    def wrong_role(_root: Path, _identifier: str) -> records.RecordSnapshot:
        return snapshot

    monkeypatch.setattr(replay_measure, "read_record", wrong_role)
    code, report = invoke(store, capsys)
    assert code == REFUSAL_EXIT and report["reason"] == "UNSUPPORTED_MEASUREMENT_RECORD"


# The same calculation on two systems: Linux x86-64 and macOS arm64. One of them is foreign on
# each computer.
E_UPPER_VALUES = (56.77777777777769, 56.77777777777784)


def stored_read(store: Path) -> dict[str, Any]:
    return json.loads(records.read_record_file(store, "sample", "analysis/read.json").data)


def replay_changed(
    store: Path, target: Path, document: dict[str, Any], name: str = "analysis/read.json"
) -> tuple[int, str]:
    """Replay a copy of the record with another stored outcome: exit code and state or reason."""
    copy_record(store, target, {name: json.dumps(document).encode()})
    try:
        report = replay_measure.run_replay_measure(target, "sample")
    except EvidenceError as error:
        return REFUSAL_EXIT, cast(str, error.payload["reason"])
    comparison = cast(dict[str, str], report["comparison"])
    return cast(int, report["exit_code"]), comparison["state"]


def test_record_from_another_system_matches(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = capture(tmp_path)
    calculated = stored_read(store)["directional"]["e_upper"]
    assert any(value != calculated for value in E_UPPER_VALUES)
    for index, value in enumerate(E_UPPER_VALUES):
        document = stored_read(store)
        document["directional"]["e_upper"] = value
        target = tmp_path / str(index)
        copy_record(store, target, {"analysis/read.json": canonical_bytes(document)})
        code, report = invoke(target, capsys)
        assert (code, report["comparison"]["state"]) == (0, "match")
        # The report still shows the two values and their two identities.
        assert report["stored"]["outcome"]["report"]["directional"]["e_upper"] == value
        assert report["recomputed"]["outcome"]["report"]["directional"]["e_upper"] == calculated
        same = report["stored"]["canonical_digest"] == report["recomputed"]["canonical_digest"]
        assert same == (value == calculated)
        assert report["comparison"] == {
            "state": "match",
            "scope": "canonical_outcome_kind_and_full_document",
            "rule": "tolerant_numbers_agree_within_relative_tolerance_and_all_else_is_equal",
            "tolerant_numbers": [
                "directional.e_upper",
                "directional.e_lower",
                "diagnostics.brier.value",
            ],
            "relative_tolerance": RELATIVE_TOLERANCE,
            "canonical_bytes_equal": same,
        }


@pytest.mark.parametrize("example", ["event-measurement", "event-acceptance"])
def test_committed_older_read_matches(tmp_path: Path, example: str) -> None:
    folder = FIXTURES.parent / example
    source = "read-input.json" if example == "event-measurement" else "observation.json"
    observation, policy = folder / source, folder / "policy.json"
    record_measure.run_record_measure(observation, policy, tmp_path / "store", "sample")
    document = json.loads((folder / "read.json").read_bytes())
    assert replay_changed(tmp_path / "store", tmp_path / "copy", document) == (0, "match")


Location = tuple[str | int, ...]
# Another valid word is harder to find than a broken one: the schema accepts it.
WORDS: tuple[tuple[str, ...], ...] = (
    tuple(STATUS_VERDICTS),
    tuple(STATUS_VERDICTS.values()),
    DECISION_REASONS,
    ("upper_crossing", "lower_crossing", "end_of_population", "budget_observations"),
    ("declared", "unknown"),
    ("higher", "lower"),
    ("before_outcome", "unknown"),
    ("measured", "not_measured"),
    ("INVALID_OBSERVATION", "INVALID_POLICY", "UNSUPPORTED_PROFILE", "INPUT_LIMIT_EXCEEDED"),
    ("INVALID_JSON", "OBJECT_REQUIRED", "INVALID_SEMANTICS"),
    ("/observation", "/policy"),
)


def nodes(value: Any, path: Location = ()) -> Iterator[tuple[Location, Any]]:
    yield path, value
    if isinstance(value, dict):
        for key, item in cast(dict[str, Any], value).items():
            yield from nodes(item, (*path, key))
    elif isinstance(value, list):
        for index, item in enumerate(cast(list[Any], value)):
            yield from nodes(item, (*path, index))


def other_values(value: Any) -> Iterator[Any]:
    if value is None:
        yield from (0, "changed")
    elif isinstance(value, bool):
        yield not value
    elif isinstance(value, (int, float)):
        yield from (value + 1, str(value), None)
        yield from (value * (1 + 1e-6), value * (1 - 1e-6)) if value else (1e-6, 1e-300)
    elif isinstance(value, str):
        yield value + "x"
        if value.startswith("sha256:"):
            yield value[:-1] + ("0" if value[-1] != "0" else "1")
        yield from {word for group in WORDS if value in group for word in group} - {value}
    elif isinstance(value, dict):
        members = cast(dict[str, Any], value)
        yield {**members, "added": None}
        yield from ({k: v for k, v in members.items() if k != key} for key in members)
    else:
        items = cast(list[Any], value)
        yield [*items, "added"]
        if items:
            yield items[:-1]
        if items != items[::-1]:
            yield items[::-1]


def replaced(document: Any, path: Location, value: Any) -> Any:
    if not path:
        return value
    result = copy.deepcopy(document)
    owner = result
    for key in path[:-1]:
        owner = owner[key]
    owner[path[-1]] = value
    return result


@pytest.mark.parametrize("source", ["measured", "diagnostic"])
def test_each_changed_field_is_found(
    tmp_path: Path, source: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Hundreds of replays: keep the installed schemas in memory, and replace only the bytes of the
    # saved outcome. The other tests go through a stored record.
    cached = functools.cache(replay_measure.packaged_validator)
    monkeypatch.setattr(replay_measure, "packaged_validator", cached)
    monkeypatch.setattr(measurement_flow, "packaged_validator", cached)
    store = capture(tmp_path, None if source == "measured" else b"broken")
    name = "analysis/read.json" if source == "measured" else "analysis/error.json"
    document = json.loads(records.read_record_file(store, "sample", name).data)
    original = replay_measure.read_record_file

    def replay(changed: Any) -> str:
        def read(*args: Any, **kwargs: Any) -> records.RecordFileSnapshot:
            selected = original(*args, **kwargs)
            raw = json.dumps(changed).encode()
            return replace(selected, data=raw) if selected.name == name else selected

        monkeypatch.setattr(replay_measure, "read_record_file", read)
        try:
            report = replay_measure.run_replay_measure(store, "sample")
        except EvidenceError as error:
            assert error.payload["reason"] in {
                "INVALID_STORED_MEASUREMENT_OUTCOME",
                "UNSUPPORTED_STORED_MEASUREMENT_DIAGNOSTIC",
            }
            return "refused"
        return cast(dict[str, str], report["comparison"])["state"]

    assert replay(document) == "match"
    states = {
        ("/".join(map(str, path)), repr(value)): replay(replaced(document, path, value))
        for path, old in nodes(document)
        for value in other_values(old)
    }
    assert [change for change, state in states.items() if state == "match"] == []
    assert set(states.values()) == {"mismatch", "refused"}


@pytest.mark.parametrize(
    "path",
    [
        ("directional", "e_upper"),
        ("directional", "e_lower"),
        ("diagnostics", "brier", "value"),
    ],
)
@pytest.mark.parametrize("sign", [-1, 1])
def test_calculated_number_agrees_only_within_the_tolerance(
    tmp_path: Path, path: tuple[str, ...], sign: int
) -> None:
    store = capture(tmp_path)
    document = stored_read(store)
    value = document
    for key in path:
        value = value[key]
    for name, difference, expected in (
        ("below", 0.99e-9, (0, "match")),
        ("above", 1.01e-9, (1, "mismatch")),
        ("large", 1e-6, (1, "mismatch")),
    ):
        changed = replaced(document, path, cast(float, value) * (1 + sign * difference))
        assert replay_changed(store, tmp_path / name, changed) == expected, name


MISMATCH = (1, "mismatch")
# The contract of a stored read fixes these numbers, so it is refused before the comparison.
REFUSED = (REFUSAL_EXIT, "INVALID_STORED_MEASUREMENT_OUTCOME")


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        (("directional", "p0"), MISMATCH),
        (("diagnostics", "ece", "value"), MISMATCH),
        (("diagnostics", "event_rate", "value"), MISMATCH),
        (("diagnostics", "all_k_success", "value"), MISMATCH),
        (("directional", "alpha_total"), REFUSED),
        (("directional", "side_alpha"), REFUSED),
        (("directional", "threshold"), REFUSED),
        (("directional", "prior_a"), REFUSED),
        (("directional", "prior_b"), REFUSED),
    ],
)
def test_every_other_number_is_exact(
    tmp_path: Path, path: tuple[str, ...], expected: tuple[int, str]
) -> None:
    store = capture(tmp_path)
    document = stored_read(store)
    value = document
    for key in path:
        value = value[key]
    # The smallest possible step, in the direction that each range allows.
    changed = replaced(document, path, math.nextafter(cast(float, value), 0.0))
    assert replay_changed(store, tmp_path / "copy", changed) == expected


def test_another_stop_with_the_same_decision_is_a_mismatch(tmp_path: Path) -> None:
    """Next to the threshold, another computer can cross one case earlier."""

    def e_upper(p0: float) -> float:
        policy = eprocess.EProcessPolicy(p0, 1, 1, THRESHOLD, None, None, "test")
        return eprocess.wealths(policy, 7, 0)[0]

    left, right = 0.3, 0.6
    for _ in range(100):
        middle = (left + right) / 2
        inside = e_upper(middle) > THRESHOLD * (1 - 1e-10)
        left, right = (middle, right) if inside else (left, middle)
    policy = json.loads((FIXTURES / "policy.json").read_bytes())
    policy["eprocess"]["p0"] = right
    policy_path = tmp_path / "policy"
    policy_path.write_bytes(canonical_bytes(policy))
    store = tmp_path / "store"
    record_measure.run_record_measure(FIXTURES / "read-input.json", policy_path, store, "sample")
    document = stored_read(store)
    earlier = copy.deepcopy(document)
    earlier["directional"].update(
        e_upper=THRESHOLD * (1 + 1e-10), consumed_count=7, successes=7, unused_observed_count=1
    )
    assert document["directional"]["consumed_count"] == earlier["directional"]["consumed_count"] + 1
    assert document["decision"] == earlier["decision"] == {"status": "favorable"}
    assert replay_changed(store, tmp_path / "copy", earlier) == MISMATCH


@pytest.mark.parametrize(
    ("predictions", "values"),
    [
        ((0.0147,), (0.00021608999999999997, 0.00021609)),
        ((0.0147, 0.0207), (0.00032229, 0.00032229000000000003)),
    ],
)
def test_last_digit_of_brier_can_come_from_another_computer(
    tmp_path: Path, predictions: tuple[float, ...], values: tuple[float, float]
) -> None:
    """`pow` gives other last digits for these squares: first macOS arm64, then Linux x86-64."""
    count = len(predictions)
    observation = json.loads((FIXTURES / "read-input.json").read_bytes())
    policy = json.loads((FIXTURES / "policy.json").read_bytes())
    prediction = observation["payload"]["measurement_semantics"]["prediction"]
    policy["expected_case_ids"] = policy["expected_case_ids"][:count]
    policy["diagnostics"].update(all_k=1, min_bin_n=1)
    for reading in observation["payload"]["readings"]:
        reading["rows"] = reading["rows"][:count]
        is_prediction = reading["metric_id"] == prediction["metric_id"]
        for row, prediction_value in zip(reading["rows"], predictions, strict=True):
            row.update({"score": prediction_value} if is_prediction else {"outcome": 0})
    paths = tmp_path / "observation", tmp_path / "policy"
    for path, content in zip(paths, (observation, policy), strict=True):
        path.write_bytes(canonical_bytes(content))
    store = tmp_path / "store"
    record_measure.run_record_measure(*paths, store, "sample")
    document = stored_read(store)
    place = ("diagnostics", "brier", "value")
    assert document["diagnostics"]["brier"]["value"] in values
    for index, value in enumerate(values):
        changed = replaced(document, place, value)
        assert replay_changed(store, tmp_path / str(index), changed) == (0, "match")
    for sign in (-1, 1):
        changed = replaced(document, place, values[0] * (1 + sign * 1e-6))
        assert replay_changed(store, tmp_path / f"far{sign}", changed) == (1, "mismatch")


@pytest.mark.parametrize("calculated_side", ["below", "above"])
def test_a_difference_below_the_tolerance_cannot_change_a_conclusion(
    tmp_path: Path, calculated_side: str
) -> None:
    """The worst place is a number next to the threshold: the smallest step changes the decision."""
    low, high = THRESHOLD * (1 - 1e-10), THRESHOLD * (1 + 1e-10)

    def e_upper(p0: float) -> float:
        policy = eprocess.EProcessPolicy(p0, 1, 1, THRESHOLD, None, None, "test")
        return eprocess.wealths(policy, 8, 0)[0]

    # A larger p0 gives a smaller e-value. Find the p0 whose value is next to the threshold.
    goal = low if calculated_side == "below" else high
    left, right = 0.4, 0.6
    for _ in range(100):
        middle = (left + right) / 2
        left, right = (middle, right) if e_upper(middle) > goal else (left, middle)
    policy = json.loads((FIXTURES / "policy.json").read_bytes())
    policy["eprocess"]["p0"] = right
    observation, policy_path = tmp_path / "observation", tmp_path / "policy"
    observation.write_bytes((FIXTURES / "read-input.json").read_bytes())
    policy_path.write_bytes(canonical_bytes(policy))
    store = tmp_path / "store"
    record_measure.run_record_measure(observation, policy_path, store, "sample")

    conclusions = {
        "below": (low, "inconclusive", "warn", "threshold_not_reached", "end_of_population"),
        "above": (high, "favorable", "pass", "favorable_threshold_crossed", "upper_crossing"),
    }

    def conclude(document: dict[str, Any], side: str) -> dict[str, Any]:
        value, status, verdict, reason, stop = conclusions[side]
        changed = copy.deepcopy(document)
        changed["directional"].update(e_upper=value, stop_reason=stop)
        changed.update(decision={"status": status}, verdict=verdict, reason_codes=[reason])
        return changed

    document = stored_read(store)
    other_side = "above" if calculated_side == "below" else "below"
    assert document["decision"]["status"] == conclusions[calculated_side][1]
    # The same conclusion with a number from another computer.
    same = conclude(document, calculated_side)
    assert replay_changed(store, tmp_path / "same", same) == (0, "match")
    # The other conclusion, complete and consistent. Each number agrees, the decision does not.
    forged = conclude(document, other_side)
    assert numbers_agree(document["directional"]["e_upper"], forged["directional"]["e_upper"])
    assert replay_changed(store, tmp_path / "forged", forged) == (1, "mismatch")
    # Only the number on the other side: it contradicts its own decision.
    number_only = replaced(document, ("directional", "e_upper"), forged["directional"]["e_upper"])
    refused = (REFUSAL_EXIT, "INVALID_STORED_MEASUREMENT_OUTCOME")
    assert replay_changed(store, tmp_path / "number", number_only) == refused
