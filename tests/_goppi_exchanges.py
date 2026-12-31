"""Changed copies of the Goppi paired exchange examples, with the refusal that each must get.

`seal` recomputes every file hash and manifest digest. A changed copy that `seal` wrote is
therefore refused for its contents, not for a stale hash.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from _repo_paths import repo_root

from eosa.instrument.evidence.goppi_identity import goppi_canonical_bytes, length_prefixed_digest

CONFORMANCE = repo_root(Path(__file__).resolve()) / "fixtures/conformance"
CONTRACT = CONFORMANCE / "goppi-exchange-contract/exchange-contract"
# Every v1/v2 paired example of the contract checked by goppi_exchange_integrity.
EXAMPLES = {
    f"{version}/{root.name}": root
    for version in ("v1", "v2")
    for root in sorted((CONTRACT / f"examples/paired-run-exchange.{version}").glob("*"))
    if root.is_dir()
}
# Exports with the older v1 schema bytes. The Goppi 0.0.5 and 0.0.6 verifiers accepted them.
OLDER_V1 = {
    "older-v1/original": CONFORMANCE / "goppi-trajectory/exchange",
    "older-v1/neutral": CONFORMANCE / "goppi-trajectory-neutral/exchange",
}
ACCEPTED = {
    **EXAMPLES,
    **OLDER_V1,
    "v2/candidate-005": CONFORMANCE / "goppi-execution-v2-candidate-005/paired-exchange-v2",
}
EXECUTION, ROWS, SCHEMA, MANIFEST = (
    f"paired/{name}" for name in ("execution.json", "rows.jsonl", "schema.json", "manifest.json")
)
TRAJECTORY, TRAJECTORY_SCHEMA, TRAJECTORY_MANIFEST = (
    f"trajectory/{name}" for name in ("trajectory.json", "schema.json", "manifest.json")
)
MEMBERS = (EXECUTION, ROWS, SCHEMA, MANIFEST, TRAJECTORY, TRAJECTORY_SCHEMA, TRAJECTORY_MANIFEST)
DIGEST = "sha256:" + "ab" * 32
ROSTER_DOMAIN = "goppi:paired-trajectory-roster:v1"
ROW_LIMIT = 10_000
MAX_SPANS_PER_UNIT = 10_000
FAMILY_LIMIT = 64 * 1024 * 1024

type Documents = dict[str, Any]
type Members = dict[str, bytes]
type Change = Callable[[Documents], object]


def read(root: Path) -> Members:
    return {name: (root / name).read_bytes() for name in MEMBERS}


def parse(members: Members) -> Documents:
    documents: Documents = {
        name: data if name.endswith("schema.json") else None for name, data in members.items()
    }
    documents[ROWS] = [json.loads(line) for line in members[ROWS].splitlines()]
    for name in (EXECUTION, MANIFEST, TRAJECTORY, TRAJECTORY_MANIFEST):
        documents[name] = json.loads(members[name])
    return documents


def sha256(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def encode(document: object) -> bytes:
    return goppi_canonical_bytes(document, large_integers=True) + b"\n"


def rebind(members: Members) -> Members:
    """Recompute every hash, link and manifest digest around the given file bytes."""
    result = dict(members)
    _rebind_manifest(result, "paired", "goppi:paired-run-exchange-manifest:v1")
    link = {
        "paired_manifest_digest": json.loads(result[MANIFEST])["content_digest"],
        "paired_manifest_sha256": sha256(result[MANIFEST]),
    }
    for name in (TRAJECTORY, TRAJECTORY_MANIFEST):
        old = json.loads(result[name])
        for field, value in link.items():
            result[name] = result[name].replace(old[field].encode(), value.encode())
    _rebind_manifest(result, "trajectory", "goppi:paired-trajectory-exchange-manifest:v1")
    return result


def _rebind_manifest(members: Members, family: str, domain: str) -> None:
    manifest = json.loads(members[f"{family}/manifest.json"])
    for entry in manifest["files"]:
        data = members[f"{family}/{entry['path']}"]
        entry.update(sha256=sha256(data), bytes=len(data))
    del manifest["content_digest"]
    payload = goppi_canonical_bytes(manifest, large_integers=True).decode()
    manifest["content_digest"] = length_prefixed_digest((domain, payload))
    members[f"{family}/manifest.json"] = encode(manifest)


def seal(documents: Documents) -> Members:
    members = {
        name: value if isinstance(value, bytes) else encode(value)
        for name, value in documents.items()
    }
    members[ROWS] = b"".join(encode(row) for row in documents[ROWS])
    return rebind(members)


def write(members: Members, root: Path) -> None:
    root.mkdir(mode=0o700)
    for name, data in members.items():
        path = root / name
        path.parent.mkdir(mode=0o700, exist_ok=True)
        path.write_bytes(data)
        path.chmod(0o600)


@dataclass(frozen=True)
class Case:
    """One changed copy. `reason` is None if the copy must stay accepted."""

    name: str
    reason: str | None
    build: Callable[[Path], None]


def _sealed(name: str, reason: str | None, change: Change, base: str = "v2/complete") -> Case:
    def build(root: Path) -> None:
        documents = parse(read(ACCEPTED[base]))
        change(documents)
        write(seal(documents), root)

    return Case(f"{base}: {name}", reason, build)


def _raw(
    name: str, reason: str | None, change: Callable[[Members], Members], base: str = "v2/retained"
) -> Case:
    return Case(f"{base}: {name}", reason, lambda root: write(change(read(ACCEPTED[base])), root))


def _tree(name: str, reason: str, change: Callable[[Path], object]) -> Case:
    def build(root: Path) -> None:
        write(read(EXAMPLES["v2/retained"]), root)
        change(root)

    return Case(name, reason, build)


# One changed byte in each file, without any new hash.


def _flipped(member: str) -> Callable[[Members], Members]:
    def change(members: Members) -> Members:
        data = bytearray(members[member])
        # The last hexadecimal digest of the file, or its last digit.
        index = max(i for i, byte in enumerate(data) if byte in b"0123456789abcdef")
        data[index] = ord("0") if data[index] != ord("0") else ord("1")
        return {**members, member: bytes(data)}

    return change


def _byte_cases() -> Iterator[Case]:
    for base in ("v1/retained", "v2/retained"):
        for member in MEMBERS:
            manifest = member.endswith("manifest.json")
            part = "MANIFEST_DIGEST" if manifest else "FILE_HASH"
            reason = f"EXCHANGE_{part}_MISMATCH"
            yield _raw(f"one byte of {member}", reason, _flipped(member), base)


# Rows, stages and counts that no longer agree, with every hash recomputed.


def stage(documents: Documents, index: int) -> Any:
    return documents[EXECUTION]["stages"][index]


def source(documents: Documents) -> Any:
    return documents[EXECUTION]["source"]


def counts(documents: Documents) -> Any:
    return documents[EXECUTION]["counts"]


def unit(documents: Documents, index: int = 0) -> Any:
    return documents[TRAJECTORY]["units"][index]


def _recount(documents: Documents) -> None:
    """Make the recorded totals agree with the rows and stages that are left."""
    rows = len(documents[ROWS])
    counts(documents)["row_count"] = documents[MANIFEST]["row_count"] = rows
    availability = documents[TRAJECTORY]["availability_counts"]
    availability.update(dict.fromkeys(availability, 0), total=rows)
    for item in documents[TRAJECTORY]["units"]:
        availability[item["source_availability"]] += len(item["cases"])


def _drop_row(documents: Documents) -> None:
    documents[ROWS].pop(3)


def _drop_row_and_recount(documents: Documents) -> None:
    documents[ROWS].pop(3)
    unit(documents)["cases"].pop(3)
    stage(documents, 0)["exported_row_count"] -= 1
    _recount(documents)


def _drop_row_from_the_totals(documents: Documents) -> None:
    documents[ROWS].pop(3)
    unit(documents)["cases"].pop(3)
    _recount(documents)


def _repeat_row(documents: Documents) -> None:
    documents[ROWS][3] = copy.deepcopy(documents[ROWS][2])


def _change_case(documents: Documents) -> None:
    documents[ROWS][3]["case_id"] = "synthetic-arithmetic-999"


def _set_row(index: int, **values: object) -> Change:
    return lambda documents: documents[ROWS][index].update(values)


def _scalar_text(literal: bytes) -> Callable[[Members], Members]:
    """Write a scalar outcome as literal text, without the encoder of this module."""

    def change(members: Members) -> Members:
        documents = parse(members)
        result = {"status": "observed", "value_kind": "scalar"}
        documents[ROWS][0]["result"] = {**result, "verifier_value": 0.5, "scored_value": 0.5}
        sealed = seal(documents)
        assert sealed[ROWS].count(b":0.5") == len(("verifier_value", "scored_value"))
        return rebind({**sealed, ROWS: sealed[ROWS].replace(b":0.5", b":" + literal)})

    return change


def _set_all_rows(**values: object) -> Change:
    return lambda documents: [row.update(values) for row in documents[ROWS]]


def _swap_rows(documents: Documents) -> None:
    rows = documents[ROWS]
    rows[0], rows[1] = rows[1], rows[0]


def _move_row_between_stages(documents: Documents) -> None:
    """Totals still agree, but one stage has a row too many and the next one too few."""
    stage(documents, 0)["exported_row_count"] += 1
    stage(documents, 1)["exported_row_count"] -= 1


def _count(name: str) -> Change:
    return lambda documents: counts(documents).update({name: counts(documents)[name] + 1})


def _set_stage(index: int, **values: object) -> Change:
    return lambda documents: stage(documents, index).update(values)


def _swap_stages(documents: Documents) -> None:
    stages = documents[EXECUTION]["stages"]
    stages[0], stages[1] = stages[1], stages[0]


def _set_source(**values: object) -> Change:
    return lambda documents: source(documents).update(values)


def _declare(**values: object) -> Change:
    return lambda documents: source(documents)["runner_declaration"].update(values)


def _result(**values: object) -> Change:
    return _set_row(0, result=values)


def _confirm(status: str) -> Change:
    def change(documents: Documents) -> None:
        stage(documents, 2)["classification"] = "confirmed"
        source(documents)["cycle_status"] = status

    return change


def _change_verifier_of_one_arm(documents: Documents) -> None:
    documents[ROWS][0]["verifier"]["verifier_digest"] = DIGEST
    unit(documents)["cases"][0]["verifier"]["verifier_digest"] = DIGEST


def _change_bundle_of_one_row(documents: Documents) -> None:
    documents[ROWS][0]["evidence_digest"] = DIGEST


def _remove_last_stage(documents: Documents) -> None:
    documents[EXECUTION]["stages"].pop()


def _two_repeats_declared_as_primary_only(documents: Documents) -> None:
    documents[EXECUTION]["claims"]["outcome_harness_binding"] = "v1_not_reverified"
    for row in documents[ROWS]:
        row["repeat_proof"] = "v1_primary_only"


COUNT = "EXCHANGE_COUNT_MISMATCH"
ROW_BINDING = "EXCHANGE_ROW_BINDING_MISMATCH"
CYCLE = "EXCHANGE_CYCLE_STATUS_INVALID"
POLICY = "EXCHANGE_REPEAT_POLICY_INVALID"
DECLARATION = "EXCHANGE_SOURCE_DECLARATION_INVALID"
SCHEMA_CONTENT = "EXCHANGE_SCHEMA_CONTENT_MISMATCH"
SHAPE = "EXCHANGE_SHAPE_INVALID"
STAGE = "EXCHANGE_STAGE_INVALID"
STAGE_ORDER = "EXCHANGE_STAGE_ORDER_INVALID"


def _row_cases() -> Iterator[Case]:
    yield _sealed("a row is missing", COUNT, _drop_row)
    yield _sealed("a row is missing and the totals follow", COUNT, _drop_row_and_recount)
    yield _sealed("a row is missing and the stage count stays", COUNT, _drop_row_from_the_totals)
    yield _sealed("a row repeats another row", "EXCHANGE_ROW_DUPLICATE", _repeat_row)
    yield _sealed("a planned case is replaced", "EXCHANGE_ROW_COVERAGE_MISMATCH", _change_case)
    yield _sealed("a row changes its arm", "EXCHANGE_ROW_DUPLICATE", _set_row(0, arm="candidate"))
    yield _sealed(
        "a row changes its repeat",
        ROW_BINDING,
        _set_row(0, repeat_index=1),
        "v2/retained",
    )
    yield _sealed("two rows change places", "EXCHANGE_ROW_ORDER_INVALID", _swap_rows)
    yield _sealed("a row changes its stage", ROW_BINDING, _set_row(0, stage="held_in"))
    yield _sealed("a row changes its split", ROW_BINDING, _set_row(0, split="confirm"))
    yield _sealed("a row is not primary", ROW_BINDING, _set_row(0, primary_inference=False))
    for name in ("cycle_run_id", "stage_run_id", "repeat_run_id", "evalset_digest"):
        yield _sealed(f"all rows change {name}", ROW_BINDING, _set_all_rows(**{name: DIGEST}))
    for name in ("assignment_digest", "split_policy_digest", "config_digest"):
        yield _sealed(f"a row changes {name}", ROW_BINDING, _set_row(0, **{name: DIGEST}))
    yield _sealed(
        "an attested repeat has another run id",
        ROW_BINDING,
        _set_row(0, repeat_run_id=DIGEST),
        "v2/retained",
    )
    yield _sealed(
        "a row leaves the evidence bundle of its arm",
        "EXCHANGE_TRAJECTORY_BINDING_MISMATCH",
        _change_bundle_of_one_row,
    )
    yield _sealed("one arm has another verifier", ROW_BINDING, _change_verifier_of_one_arm)
    yield _sealed(
        "the scored value differs from the observed value",
        "EXCHANGE_ROW_RESULT_INVALID",
        _result(status="observed", value_kind="binary", verifier_value=True, scored_value=False),
    )
    yield _sealed(
        "a row from the other format", SHAPE, _set_row(0, schema="goppi.paired_run_exchange.row.v1")
    )
    # A changed outcome with new hashes agrees with itself. Neither program can refuse it.
    yield _sealed(
        "an outcome changes and every hash follows",
        None,
        _result(status="observed", value_kind="binary", verifier_value=True, scored_value=True),
    )
    for value in (0.5, 1e-7, 1e300, 5e-324, 10**20):
        yield _sealed(
            f"a scalar outcome {value}",
            None,
            _result(
                status="observed", value_kind="scalar", verifier_value=value, scored_value=value
            ),
        )


def _large_integer_cases() -> Iterator[Case]:
    form, base = "EXCHANGE_JSON_NOT_CANONICAL", "v2/complete"
    for literal, reason in (
        (b"9007199254740992", None),
        (b"9007199254740994", None),
        (b"-9007199254740994", None),
        (b"9999999999999998", None),
        (b"10000000000000000", None),
        (b"100000000000000000000", None),
        (b"9007199254740993", form),
        (b"9007199254740994.0", form),
        (b"1000000000000000000000", form),
    ):
        yield _raw(f"a scalar written {literal.decode()}", reason, _scalar_text(literal), base)


def _stage_cases() -> Iterator[Case]:
    for name in (
        "stage_artifact_count",
        "evaluated_stage_count",
        "not_run_stage_count",
        "closed_stage_count",
        "planned_stage_case_count_total",
        "authenticated_repeat_count_total",
        "row_count",
    ):
        base = "v2/incomplete" if name in ("evaluated_stage_count",) else "v2/complete"
        reason = SHAPE if name == "stage_artifact_count" else COUNT
        yield _sealed(f"counts.{name} is one too high", reason, _count(name), base)
    yield _sealed(
        "the manifest counts another number of rows",
        COUNT,
        lambda documents: documents[MANIFEST].update(row_count=71),
    )
    yield _sealed("a row moves between stage counts", COUNT, _move_row_between_stages)
    yield _sealed("a stage plans one more case", COUNT, _set_stage(0, planned_case_count=13))
    yield _sealed("stages change places", STAGE_ORDER, _swap_stages)
    yield _sealed("a v2 stage is missing", SHAPE, _remove_last_stage)
    yield _sealed("a stage has the other split", STAGE, _set_stage(0, split="confirm"))
    yield _sealed("a stage belongs to another run", STAGE, _set_stage(0, stage_run_id=DIGEST))
    yield _sealed(
        "a stage follows a rejected stage", STAGE_ORDER, _set_stage(0, classification="rejected")
    )
    yield _sealed("an early stage is confirmed", CYCLE, _set_stage(0, classification="confirmed"))
    yield _sealed(
        "the last stage is only screened", CYCLE, _set_stage(2, classification="screened")
    )
    yield _sealed("a stopped cycle is confirmed", CYCLE, _confirm("stopped"))
    yield _sealed("a completed cycle is confirmed", None, _confirm("completed"))
    yield _sealed(
        "a completed cycle is not confirmed", CYCLE, _set_source(cycle_status="completed")
    )
    yield _sealed(
        "a completed v1 cycle lacks stages",
        CYCLE,
        _set_source(cycle_status="completed"),
        "v1/retained",
    )
    yield _sealed(
        "a stage did not run for another reason",
        STAGE,
        _set_stage(2, not_run_reason="earlier_stage_rejected"),
        "v2/retained",
    )
    yield _sealed(
        "a not-run stage has an unknown reason",
        SHAPE,
        _set_stage(2, not_run_reason="operator_paused"),
        "v2/retained",
    )
    yield _sealed(
        "attested repeats are declared as primary only",
        POLICY,
        _two_repeats_declared_as_primary_only,
        "v2/retained",
    )
    yield _sealed(
        "one row has another repeat proof",
        POLICY,
        _set_row(0, repeat_proof="v1_primary_only"),
        "v2/retained",
    )
    yield _sealed(
        "the harness binding claims more than the repeats",
        POLICY,
        lambda documents: documents[EXECUTION]["claims"].update(
            outcome_harness_binding="v2_verified_against_patch_manifest"
        ),
    )


def _source_cases() -> Iterator[Case]:
    for name in ("plan_digest", "result_authentication_tag"):
        yield _sealed(
            f"the manifest names another {name}",
            "EXCHANGE_SOURCE_LINK_MISMATCH",
            _set_source(**{name: DIGEST}),
        )
    yield _sealed(
        "a split salt lacks its limitation",
        DECLARATION,
        lambda documents: source(documents)["split_salt"].update(limitations=[]),
    )
    yield _sealed(
        "a default level is not max", DECLARATION, _declare(thinking_level="low"), "v2/retained"
    )
    yield _sealed(
        "the declared profile is not the runner",
        DECLARATION,
        _declare(profile="pi_1_3_0"),
        "v2/retained",
    )
    for value in ("a b", "sk-example", "my-token"):
        yield _sealed(
            f"an unsafe provider {value!r}", DECLARATION, _declare(provider=value), "v2/retained"
        )
    for value in REFUSED_LABELS:
        yield _sealed(f"a model {value}", DECLARATION, _declare(model=value), "v2/retained")
    yield _sealed(
        "a build has a digest and a reason for none",
        "EXCHANGE_BUILD_RECORD_INVALID",
        lambda documents: documents[EXECUTION]["export_build"].update(
            build_digest_unavailable_reason="source_checkout"
        ),
    )
    yield _sealed(
        "an assignment commitment with a trailing newline",
        SHAPE,
        _set_source(assignment_digest=DIGEST + "\n"),
    )


# The trajectory companion.


# The Goppi 0.0.5 and 0.0.6 verifiers refused each of these labels, and accepted each of the labels
# in ACCEPTED_LABELS.
REFUSED_LABELS = [
    f"{prefix}{separator}example"
    for prefix in ("sk", "ghp", "github_pat", "npm", "xox")
    for separator in "-_"
] + ["GHP-example", "a-api-key", "apikey", "private_key", "tokens", "my-secret", "credential-1"]
ACCEPTED_LABELS = [
    f"{prefix}{separator}example"
    for prefix in ("xoxb", "xoxp", "gho", "ghs", "glpat", "AKIA")
    for separator in ("-", "_", "")
] + ["skexample", "ghpexample", "github_patexample", "npmexample", "xoxexample", "a-sk-example"]


def _set_unit(**values: object) -> Change:
    return lambda documents: unit(documents).update(values)


def _reverse_unit_cases(documents: Documents) -> None:
    unit(documents)["cases"].reverse()


def _reverse_unit_cases_and_roster(documents: Documents) -> None:
    """Use another case order in one unit, with the roster digest of that order."""
    _reverse_unit_cases(documents)
    cases = [case["row_key"]["case_id"] for case in unit(documents)["cases"]]
    digest = length_prefixed_digest((ROSTER_DOMAIN, *cases))
    unit(documents)["roster_digest"] = unit(documents)["context"]["roster_digest"] = digest


def _repeat_unit_case(documents: Documents) -> None:
    cases = unit(documents)["cases"]
    cases[1] = copy.deepcopy(cases[0])


def _set_unit_identity(**values: object) -> Change:
    return lambda documents: unit(documents)["unit"].update(values)


def _set_context(**values: object) -> Change:
    return lambda documents: unit(documents)["context"].update(values)


def _name_tool(name: str) -> Change:
    def change(documents: Documents) -> None:
        cases = [case for item in documents[TRAJECTORY]["units"] for case in item["cases"]]
        spans = [span for case in cases for span in case["spans"] if span["kind"] == "tool"]
        spans[0]["tool_name"] = name

    return change


def _too_many_spans(documents: Documents) -> None:
    """Each case stays within the schema limit, but the unit does not."""
    for number, case in enumerate(unit(documents)["cases"][:2]):
        first = case["spans"][0]
        extra = range(MAX_SPANS_PER_UNIT // 2)
        case["spans"] += [{**first, "span_id": f"extra-{number}-{index}"} for index in extra]


def _observe_another_case(documents: Documents) -> None:
    unit(documents)["cases"][0]["verifier_observation"]["case_id"] = "other"


def _set_case(**values: object) -> Change:
    return lambda documents: unit(documents)["cases"][0].update(values)


def _repeat_span(documents: Documents) -> None:
    cases = unit(documents)["cases"]
    cases[1]["spans"].append(copy.deepcopy(cases[0]["spans"][0]))


def _drop_unit(documents: Documents) -> None:
    documents[TRAJECTORY]["units"].pop()


def _repeat_unit(documents: Documents) -> None:
    units = documents[TRAJECTORY]["units"]
    units[1] = copy.deepcopy(units[0])


def _drop_unit_case(documents: Documents) -> None:
    unit(documents)["cases"].pop()


def _trajectory_cases() -> Iterator[Case]:
    binding = "EXCHANGE_TRAJECTORY_BINDING_MISMATCH"
    coverage = "EXCHANGE_TRAJECTORY_COVERAGE_MISMATCH"
    availability = "EXCHANGE_TRAJECTORY_AVAILABILITY_INVALID"
    base = "v2/retained"
    for member in (TRAJECTORY, TRAJECTORY_MANIFEST):
        yield _raw(
            f"{member} names another paired manifest",
            "EXCHANGE_PAIRED_LINK_MISMATCH",
            _other_link(member),
        )
    yield _sealed("a unit is missing", coverage, _drop_unit, base)
    yield _sealed("a unit repeats another unit", coverage, _repeat_unit, base)
    yield _sealed("a unit lacks a case", coverage, _drop_unit_case, base)
    yield _sealed("a unit repeats a case", coverage, _repeat_unit_case, base)
    yield _sealed(
        "the cases of a unit are in another order", None, _reverse_unit_cases_and_roster, base
    )
    yield _sealed(
        "a unit has the roster digest of another order", binding, _reverse_unit_cases, base
    )
    for name in ("stage_run_id", "stage_input_digest"):
        change = _set_unit_identity(**{name: DIGEST})
        yield _sealed(f"a unit names another {name}", binding, change, base)
    for name in ("trace_digest", "evidence_digest"):
        yield _sealed(
            f"the second row has another {name}", ROW_BINDING, _set_row(1, **{name: DIGEST})
        )
    yield _sealed(
        "units are in another order",
        None,
        lambda documents: documents[TRAJECTORY]["units"].reverse(),
        base,
    )
    yield _sealed("a unit has another bundle", binding, _set_unit(bundle_digest=DIGEST), base)
    yield _sealed("a unit has another roster", binding, _set_unit(roster_digest=DIGEST), base)
    yield _sealed("a case has another trace", binding, _set_case(trace_digest=DIGEST), base)
    for name in ("plan_digest", "assignment_digest", "baseline_snapshot_digest", "config_digest"):
        yield _sealed(f"a context changes {name}", binding, _set_context(**{name: DIGEST}), base)
    yield _sealed("a context has another model", binding, _set_context(runner_model="m-2"), base)
    yield _sealed("a context has other repeats", binding, _set_context(declared_repeats=3), base)
    yield _sealed(
        "the companion names another plan",
        "EXCHANGE_SOURCE_LINK_MISMATCH",
        lambda documents: documents[TRAJECTORY]["source"].update(plan_digest=DIGEST),
        base,
    )
    yield _sealed(
        "the companion omits a closed stage",
        binding,
        lambda documents: documents[TRAJECTORY].update(closed_stages=[]),
        base,
    )
    yield _sealed(
        "availability counts change",
        COUNT,
        lambda documents: documents[TRAJECTORY]["availability_counts"].update(
            retained=47, unsupported=1
        ),
        base,
    )
    yield _sealed(
        "a retained unit has a reason",
        availability,
        _set_unit(unavailable_reason="pi_lifecycle_malformed"),
        base,
    )
    yield _sealed("a retained case has no span", availability, _set_case(spans=[]), base)
    yield _sealed(
        "a retained case has no observation",
        availability,
        _set_case(verifier_observation=None),
        base,
    )
    yield _sealed(
        "an unsupported case has a span",
        availability,
        _set_case(spans=[{"kind": "llm", "span_id": "x"}]),
        "v2/incomplete",
    )
    yield _sealed("a retained unit has no context", availability, _set_unit(context=None), base)
    yield _sealed("an observation of another case", binding, _observe_another_case, base)
    yield _sealed("too many spans", "EXCHANGE_SPAN_LIMIT", _too_many_spans, base)
    yield _sealed(
        "an unsafe v1 model",
        "EXCHANGE_LABEL_INVALID",
        _set_context(runner_model="a b"),
        "v1/retained",
    )
    yield _sealed("a span repeats", "EXCHANGE_SPAN_DUPLICATE", _repeat_span, base)
    for label in REFUSED_LABELS:
        yield _sealed(f"a tool named {label}", "EXCHANGE_LABEL_INVALID", _name_tool(label), base)
        yield _sealed(
            f"a v1 model {label}",
            "EXCHANGE_LABEL_INVALID",
            _set_context(runner_model=label),
            "v1/retained",
        )
    for label in ACCEPTED_LABELS:
        yield _sealed(f"a tool named {label}", None, _name_tool(label), base)
    yield _sealed("an unsafe tool name", "EXCHANGE_LABEL_INVALID", _name_tool("my-token"), base)


def _other_link(member: str) -> Callable[[Members], Members]:
    """Point one companion file at another paired manifest and recompute its own hashes."""

    def change(members: Members) -> Members:
        document = json.loads(members[member])
        document["paired_manifest_digest"] = DIGEST
        result = {**members, member: encode(document)}
        _rebind_manifest(result, "trajectory", "goppi:paired-trajectory-exchange-manifest:v1")
        return result

    return change


# Formats and schema bytes.


def _swap_schema(member: str, other: str) -> Callable[[Members], Members]:
    return lambda members: rebind({**members, member: read(ACCEPTED[other])[member]})


def _swap_companion(other: str) -> Callable[[Members], Members]:
    def change(members: Members) -> Members:
        companion = read(ACCEPTED[other])
        names = (TRAJECTORY, TRAJECTORY_SCHEMA, TRAJECTORY_MANIFEST)
        return rebind({**members, **{name: companion[name] for name in names}})

    return change


def retired_schemas() -> dict[str, tuple[str, str, bytes]]:
    """The schema bytes of each retired format, with an example of its version and its member.

    Published exports have these bytes. They differ from recorded schemas only in the runner names.
    """

    def older(schema: bytes) -> bytes:
        return schema.replace(b"pi_1_8", b"pi_1_5")

    v1, v2 = read(EXAMPLES["v1/retained"]), read(EXAMPLES["v2/retained"])
    paired_v1 = v1[SCHEMA].replace(b',"claude_code_2_1_341_native"', b"")
    paired_v2 = (CONFORMANCE / "goppi-execution-v2/paired-exchange-v2" / SCHEMA).read_bytes()
    return {
        "0.0.2 paired v1": ("v1/retained", SCHEMA, older(paired_v1)),
        "0.0.2 trajectory v1": (
            "v1/retained",
            TRAJECTORY_SCHEMA,
            older(v1[TRAJECTORY_SCHEMA]),
        ),
        "0.0.2 paired v2": ("v2/retained", SCHEMA, older(paired_v2)),
        "0.0.2 trajectory v2": (
            "v2/retained",
            TRAJECTORY_SCHEMA,
            older(v2[TRAJECTORY_SCHEMA]),
        ),
        "0.0.3 and 0.0.4 paired v1": ("v1/retained", SCHEMA, paired_v1),
        "0.0.3 and 0.0.4 paired v2": ("v2/retained", SCHEMA, paired_v2),
    }


def _add_eighth_file(manifest: Any) -> None:
    manifest["files"].append({"path": "notes.json", "sha256": DIGEST, "bytes": 1})


def _name_file_fields_differently(manifest: Any) -> None:
    for entry in manifest["files"]:
        entry["digest"] = entry.pop("sha256")


def _use_another_digest(manifest: Any) -> None:
    manifest["content_digest"] = DIGEST


def _future_format(change: Callable[[Any], None]) -> Callable[[Members], Members]:
    """Name an unknown format, and give both manifests a form that this module does not know."""

    def build(members: Members) -> Members:
        documents = parse(members)
        documents[EXECUTION]["schema"] = "goppi.paired_run_exchange.execution.v3"
        result = seal(documents)
        for name in (MANIFEST, TRAJECTORY_MANIFEST):
            manifest = json.loads(result[name])
            change(manifest)
            result[name] = encode(manifest)
        return result

    return build


FUTURE_MANIFESTS: dict[str, Callable[[Any], None]] = {
    "one more file claim": _add_eighth_file,
    "other claim fields": _name_file_fields_differently,
    "another digest rule": _use_another_digest,
}


def _format_cases() -> Iterator[Case]:
    mixed, unknown = "EXCHANGE_FORMATS_MIXED", "EXCHANGE_SCHEMA_NOT_IN_CONTRACT"
    v1, v2, not_sent = "v1/retained", "v2/retained", "v2/not-sent"
    for base, other in ((v1, v2), (v2, v1)):
        yield _raw(f"the paired schema of {other}", mixed, _swap_schema(SCHEMA, other), base)
        yield _raw(f"the companion of {other}", mixed, _swap_companion(other), base)
    for member in (SCHEMA, TRAJECTORY_SCHEMA):
        yield _raw(
            f"{member} has another byte",
            unknown,
            lambda members, member=member: rebind({**members, member: members[member] + b" "}),
        )
    # Goppi uses the second v2 schema only for an execution document with "not_sent".
    yield _raw("not_sent with the base schema", SHAPE, _swap_schema(SCHEMA, v2), not_sent)
    for base in (v2, "v2/complete"):
        yield _raw(
            "the second schema without not_sent",
            SCHEMA_CONTENT,
            _swap_schema(SCHEMA, not_sent),
            base,
        )
    yield _sealed("not_sent has a level", SHAPE, _declare(thinking_level="max"), not_sent)
    yield _sealed(
        "no level has another source", SHAPE, _declare(thinking_level_source="plan"), not_sent
    )
    yield _sealed(
        "a sent level keeps the second schema",
        SCHEMA_CONTENT,
        _declare(thinking_level="max", thinking_level_source="plan"),
        not_sent,
    )
    for name, (base, member, schema) in retired_schemas().items():
        yield _raw(
            f"the {name} schema",
            "EXCHANGE_FORMAT_RETIRED",
            lambda members, member=member, schema=schema: rebind({**members, member: schema}),
            base,
        )
    yield Case(
        "the v2 export of 0.0.3 and 0.0.4",
        "EXCHANGE_FORMAT_RETIRED",
        lambda root: write(
            read(CONFORMANCE / "goppi-execution-v2/paired-exchange-v2"),
            root,
        ),
    )
    unsupported = "EXCHANGE_FORMAT_UNSUPPORTED"
    for value in (["goppi.paired_run_exchange.execution.v2"], {"version": 2}, None):
        yield _sealed(
            f"a format that is {value!r}",
            unsupported,
            lambda documents, value=value: documents[EXECUTION].update(schema=value),
        )
    for name, change in FUTURE_MANIFESTS.items():
        yield _raw(f"an unknown format with {name}", unsupported, _future_format(change))
    yield _sealed(
        "an unknown format",
        "EXCHANGE_FORMAT_UNSUPPORTED",
        lambda documents: documents[EXECUTION].update(
            schema="goppi.paired_run_exchange.execution.v3"
        ),
    )


# JSON text that a lenient reader would accept.


def _text(member: str, old: bytes, new: bytes) -> Callable[[Members], Members]:
    def change(members: Members) -> Members:
        assert old in members[member]
        return rebind({**members, member: members[member].replace(old, new, 1)})

    return change


def _append(member: str, data: bytes) -> Callable[[Members], Members]:
    return lambda members: rebind({**members, member: members[member] + data})


# Recorded rejection vectors. Their base export has a retired format, so each test makes the same
# change in a current example.
VECTORS = {
    "malformed-assignment-commitment": SHAPE,
    "malformed-export-build": SHAPE,
    "missing-execution-binding": SHAPE,
    "missing-export-build": SHAPE,
    "missing-trajectory-binding": SHAPE,
    "not-run-stage-build": SHAPE,
    "not-run-stage-rows": COUNT,
    "runner-default-level-mismatch": DECLARATION,
    "runner-model-mismatch": "EXCHANGE_TRAJECTORY_BINDING_MISMATCH",
    "split-salt-limit-mismatch": DECLARATION,
    "trajectory-assignment-mismatch": "EXCHANGE_TRAJECTORY_BINDING_MISMATCH",
    "unknown-classification": SHAPE,
    "unknown-not-run-reason": SHAPE,
}
VECTOR_SOURCE = CONFORMANCE / "goppi-execution-v2"
CORRUPT_SCHEMA = (
    CONFORMANCE
    / "goppi-execution-v2-candidate-005/paired-exchange-v2-rejections/refused-v2-schema-corrupt"
)


def _carry(old: Any, new: Any, current: Any) -> Any:
    """Make the change from `old` to `new` in `current`, and keep its other values."""
    if old == new:
        return current
    if all(isinstance(value, dict) for value in (old, new, current)):
        fields: Documents = new
        return {
            name: _carry(old[name], value, current[name]) if name in old else value
            for name, value in fields.items()
        }
    if all(isinstance(value, list) for value in (old, new, current)):
        items: list[Any] = new
        count = min(len(old), len(items))
        shared = [_carry(old[at], items[at], current[at]) for at in range(count)]
        return shared + items[count:]
    return new


def _vector(name: str) -> Change:
    def change(documents: Documents) -> None:
        old = read(VECTOR_SOURCE / "paired-exchange-v2")
        root = VECTOR_SOURCE / "paired-exchange-v2-rejections" / name
        new = {m: (root / m).read_bytes() if (root / m).exists() else old[m] for m in MEMBERS}
        assert new != old
        before, after = parse(old), parse(new)
        for member in (EXECUTION, ROWS, MANIFEST, TRAJECTORY, TRAJECTORY_MANIFEST):
            documents[member] = _carry(before[member], after[member], documents[member])

    return change


def _vector_cases() -> Iterator[Case]:
    for name, reason in VECTORS.items():
        yield _sealed(f"recorded change {name}", reason, _vector(name), "v2/retained")
    yield _raw(
        "recorded corrupt schema",
        "EXCHANGE_SCHEMA_NOT_IN_CONTRACT",
        lambda members: rebind({**members, SCHEMA: (CORRUPT_SCHEMA / SCHEMA).read_bytes()}),
        "v2/candidate-005",
    )


LARGE_INTEGERS = (b"9007199254740992", b"-9007199254740994", b"1" + b"0" * 20, b"9" * 400)


def with_unknown_field(member: str, literal: bytes) -> Members:
    """Add a field with literal text as the last key. Only the hashes of the other files follow."""
    members = read(EXAMPLES["v2/retained"])
    end = members[member].rindex(b"}")
    text = members[member][:end] + b',"~":' + literal + members[member][end:]
    changed = {**members, member: text}
    return changed if member in (MANIFEST, TRAJECTORY_MANIFEST) else rebind(changed)


def _json_cases() -> Iterator[Case]:
    yield _sealed(
        "a manifest with a large row count",
        SHAPE,
        lambda documents: documents[MANIFEST].update(row_count=10**20),
    )
    form = "EXCHANGE_JSON_NOT_CANONICAL"
    yield _raw(
        "a repeated key in execution.json",
        "EXCHANGE_JSON_DUPLICATE_KEY",
        _text(EXECUTION, b'"status":"complete"}', b'"status":"complete","status":"complete"}'),
    )
    yield _raw(
        "a repeated key in a row",
        "EXCHANGE_JSON_DUPLICATE_KEY",
        _text(ROWS, b'{"arm":"baseline"', b'{"arm":"candidate","arm":"baseline"'),
    )
    yield _raw(
        "a space in execution.json", form, _text(EXECUTION, b'{"authority":', b'{"authority": ')
    )
    yield _raw("an escaped letter in a row", form, _text(ROWS, b"baseline", b"\\u0062aseline"))
    yield _raw(
        "a number with a fraction", form, _text(EXECUTION, b'"row_count":48', b'"row_count":48.0')
    )
    huge = b'"row_count":' + b"9" * 400
    yield _raw("a number above every double", form, _text(EXECUTION, b'"row_count":48', huge))
    yield _raw("an empty line after the rows", "EXCHANGE_JSON_INVALID", _append(ROWS, b"\n"))
    yield _raw("a second newline in trajectory.json", form, _append(TRAJECTORY, b"\n"))
    yield _raw(
        "rows without a last newline",
        form,
        lambda members: rebind({**members, ROWS: members[ROWS][:-1]}),
    )
    yield _raw("a carriage return after a row", form, _text(ROWS, b"}}\n", b"}}\r\n"))
    yield _raw(
        "a byte that is not UTF-8",
        "EXCHANGE_JSON_INVALID",
        _text(ROWS, b"synthetic", b"synth\xfftic"),
    )
    yield _raw(
        "an execution document that is a list",
        SHAPE,
        lambda members: rebind({**members, EXECUTION: b"[]\n"}),
    )
    nested = b'{"a":' * 40 + b"0" + b"}" * 40 + b"\n"
    yield _raw(
        "deep nesting",
        "EXCHANGE_JSON_DEPTH",
        lambda members: rebind({**members, EXECUTION: nested}),
    )


# Files, links and limits.


def _replace(root: Path, member: str, create: Callable[[Path, Path], object]) -> None:
    """Move one member out of the exchange and create another entry in its place."""
    moved = root.with_name(root.name + "-moved")
    (root / member).rename(moved)
    create(moved, root / member)


def _directory_link(root: Path) -> None:
    moved = root.with_name(root.name + "-moved")
    (root / "trajectory").rename(moved)
    (root / "trajectory").symlink_to(moved, target_is_directory=True)


def _grow(root: Path, member: str, size: int) -> None:
    os.truncate(root / member, size)


def _tree_cases() -> Iterator[Case]:
    invalid, limit = "CAPTURE_TOPOLOGY_INVALID", "CAPTURE_FILE_LIMIT_EXCEEDED"
    for member in MEMBERS:
        yield _tree(f"{member} is missing", invalid, lambda root, m=member: (root / m).unlink())
    yield _tree(
        "an extra file in paired", invalid, lambda root: (root / "paired/note.txt").write_text("x")
    )
    yield _tree(
        "an extra file in the root", invalid, lambda root: (root / ".DS_Store").write_text("x")
    )
    yield _tree("an extra directory", invalid, lambda root: (root / "extra").mkdir())
    yield _tree(
        "a symbolic link to a member",
        invalid,
        lambda root: _replace(root, ROWS, lambda moved, path: path.symlink_to(moved)),
    )
    yield _tree("a symbolic link to a directory", invalid, _directory_link)
    yield _tree(
        "a hard link",
        invalid,
        lambda root: _replace(root, ROWS, lambda moved, path: os.link(moved, path)),
    )
    yield _tree(
        "a named pipe", invalid, lambda root: _replace(root, ROWS, lambda _, path: os.mkfifo(path))
    )
    yield _tree(
        "a directory in place of a file",
        invalid,
        lambda root: _replace(root, ROWS, lambda _, path: path.mkdir()),
    )
    yield _tree("a large manifest", limit, lambda root: _grow(root, MANIFEST, 64 * 1024 + 1))
    yield _tree(
        "a large execution document", limit, lambda root: _grow(root, EXECUTION, 1024 * 1024 + 1)
    )
    yield _tree(
        "a large schema", limit, lambda root: _grow(root, TRAJECTORY_SCHEMA, 1024 * 1024 + 1)
    )
    yield _tree("large rows", limit, lambda root: _grow(root, ROWS, FAMILY_LIMIT + 1))
    yield _tree(
        "a large paired directory",
        "EXCHANGE_BYTE_LIMIT",
        lambda root: _grow(root, ROWS, FAMILY_LIMIT),
    )
    yield _raw("too many rows", "EXCHANGE_ROW_LIMIT", _too_many_rows)


def _too_many_rows(members: Members) -> Members:
    line = members[ROWS].splitlines(keepends=True)[0]
    return rebind({**members, ROWS: line * (ROW_LIMIT + 1)})


CASES = [
    *_byte_cases(),
    *_row_cases(),
    *_large_integer_cases(),
    *_stage_cases(),
    *_source_cases(),
    *_trajectory_cases(),
    *_format_cases(),
    *_vector_cases(),
    *_json_cases(),
    *_tree_cases(),
]
