"""Offline exchange contract containment checks for Goppi release pins."""

from __future__ import annotations

import copy
import hashlib
import io
import json
import re
import shutil
import tarfile
from pathlib import Path
from typing import IO, Any, cast

import pytest
from _repo_paths import repo_root
from _script_loader import load_module_from_path

from scripts import goppi_release_pin as pin

ROOT = repo_root(Path(__file__).resolve())
COPY = ROOT / "fixtures/conformance/goppi-exchange-contract"
PINS = ROOT / "fixtures/conformance/goppi-execution-v2/pins.json"

importer = load_module_from_path(
    "import_goppi_exchange_contract", ROOT / "scripts/import_goppi_exchange_contract.py"
)

type Json = dict[str, Any]

CURRENT_CONTRACT_BYTES = (COPY / "exchange-contract/contract.json").read_bytes()
CURRENT_CONTRACT = cast(Json, json.loads(CURRENT_CONTRACT_BYTES))
COMMIT = "a" * 40


def _sha256(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _tarball(version: str = "0.0.6", *, payload: bytes = b"first") -> bytes:
    target = io.BytesIO()
    with tarfile.open(fileobj=target, mode="w:gz") as archive:
        for name, data in (
            (
                "package/package.json",
                json.dumps({"name": pin.PACKAGE, "version": version}).encode(),
            ),
            ("package/payload", payload),
        ):
            member = tarfile.TarInfo(name)
            member.size = len(data)
            archive.addfile(member, io.BytesIO(data))
    return target.getvalue()


def _build_eosa_copy(
    tmp_path: Path,
    contract: Json,
    *,
    name: str = "copy",
    pins_override: Json | None = None,
) -> tuple[Path, bytes]:
    target = tmp_path / name
    target.mkdir(parents=True, exist_ok=True)
    for rel_path in contract["files"]:
        dest = target / rel_path
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(COPY / rel_path, dest)
    raw = (json.dumps(contract, indent=2) + "\n").encode("utf-8")
    index_path = target / "exchange-contract/contract.json"
    index_path.parent.mkdir(parents=True, exist_ok=True)
    index_path.write_bytes(raw)
    pins: Json = {
        "schema": "eosa.goppi_exchange_contract_pins.v1",
        "source_commit": COMMIT,
        "contract_version": contract["contract_version"],
        "contract_sha256": _sha256(raw),
        **(pins_override or {}),
    }
    (target / "pins.json").write_text(json.dumps(pins, indent=2) + "\n", encoding="utf-8")
    return target, raw


def _strip_1_3_additions(clone: Json) -> None:
    added = {
        "paired-run-exchange.v4",
        "paired-binary-common-input.v2",
        "external-paired-exchange.v1",
    }
    clone["formats"] = [fmt for fmt in clone["formats"] if fmt["id"] not in added]
    for schema in (
        "goppi.paired_run_exchange.v4",
        "goppi.paired_run_exchange.manifest.v2",
        "goppi_eosa.paired_binary_common_input.v2",
        "goppi.external_paired_exchange.v1",
        "goppi.external_trajectory_exchange.v1",
    ):
        del clone["schemas"][f"exchange-contract/schemas/{schema}.schema.json"]
        del clone["files"][f"exchange-contract/schemas/{schema}.schema.json"]
    for key in list(clone["files"]):
        if any(key.startswith(f"exchange-contract/examples/{name}") for name in added):
            del clone["files"][key]


def _strip_v3_additions(clone: Json) -> None:
    clone["formats"] = [
        fmt
        for fmt in clone["formats"]
        if fmt["id"] not in {"paired-binary-common.v3", "paired-binary-common-report.v3"}
    ]
    clone["schemas"].pop(
        "exchange-contract/schemas/goppi_eosa.paired_binary_common_result.v3.schema.json", None
    )
    clone["schemas"].pop(
        "exchange-contract/schemas/goppi_eosa.paired_binary_common_report.v3.schema.json", None
    )
    for fmt in clone["formats"]:
        if fmt["id"] == "paired-binary-common.v1":
            fmt["examples"] = [ex for ex in fmt["examples"] if ex["name"] != "common-one-rule"]
    for key in list(clone["files"]):
        if ".v3" in key or "-v3" in key or key.endswith("/common-one-rule-v1.json"):
            del clone["files"][key]


def _strip_v1_1_additions(clone: Json, *, with_optional: bool) -> None:
    clone["schemas"].pop(
        "exchange-contract/schemas/goppi.baseline_case_exchange.v2.extended.schema.json", None
    )
    clone["schemas"].pop(
        "exchange-contract/schemas/goppi.paired_run_exchange.v2.extended.schema.json", None
    )
    for fmt in clone["formats"]:
        if fmt["id"] == "baseline-case-exchange.v2":
            fmt["examples"] = [ex for ex in fmt["examples"] if ex["name"] == "mixed"]
            fmt["examples"][0]["facts"].pop("usage", None)
            fmt["examples"][0]["facts"].pop("cost_total", None)
        elif fmt["id"] == "paired-run-exchange.v2":
            fmt["examples"] = [ex for ex in fmt["examples"] if ex["name"] != "not-sent"]
            for ex in fmt["examples"]:
                ex["facts"].pop("thinking_level", None)
        elif fmt["id"] == "evalset-authoring-exchange.v1" and not with_optional:
            fmt["members"]["generation.json"].pop("optional", None)
            fmt["members"]["evalset-approval.json"].pop("optional", None)
    for key in list(clone["files"]):
        if any(
            part in key for part in (".extended.", "/cost-unknown/", "/declared-cost/", "/not-sent")
        ):
            del clone["files"][key]


def _derive_historical_contract(version: str, *, with_optional: bool = True) -> Json:
    clone = copy.deepcopy(CURRENT_CONTRACT)
    clone["contract_version"] = version
    _strip_1_3_additions(clone)
    if version in {"1.1.0", "1.0.0"}:
        _strip_v3_additions(clone)
    if version == "1.0.0":
        _strip_v1_1_additions(clone, with_optional=with_optional)
    return clone


def test_committed_release_pin_contract_is_contained_in_eosa_copy() -> None:
    assert importer.pinned_containment_problems(PINS, COPY) == []


def test_unchanged_copy_passes_containment(tmp_path: Path) -> None:
    target, _ = _build_eosa_copy(tmp_path, CURRENT_CONTRACT)
    assert importer.containment_problems(CURRENT_CONTRACT_BYTES, target) == []


def test_deleted_folder_or_deleted_contract_json_stops(tmp_path: Path) -> None:
    target, _ = _build_eosa_copy(tmp_path, CURRENT_CONTRACT)
    (target / "exchange-contract/contract.json").unlink()
    assert importer.containment_problems(CURRENT_CONTRACT_BYTES, target)
    shutil.rmtree(target)
    assert importer.containment_problems(CURRENT_CONTRACT_BYTES, target)


def test_removed_format_example_or_one_byte_change_stops(tmp_path: Path) -> None:
    dropped_format = copy.deepcopy(CURRENT_CONTRACT)
    dropped_format["formats"] = dropped_format["formats"][1:]
    target_no_fmt, _ = _build_eosa_copy(tmp_path, dropped_format, name="no-fmt")
    problems = importer.containment_problems(CURRENT_CONTRACT_BYTES, target_no_fmt)
    assert any("baseline-case-exchange.v2" in problem for problem in problems)

    dropped_example = copy.deepcopy(CURRENT_CONTRACT)
    dropped_example["formats"][0]["examples"] = dropped_example["formats"][0]["examples"][1:]
    target_no_ex, _ = _build_eosa_copy(tmp_path, dropped_example, name="no-ex")
    problems = importer.containment_problems(CURRENT_CONTRACT_BYTES, target_no_ex)
    assert any("mixed" in problem for problem in problems)

    target_disk, _ = _build_eosa_copy(tmp_path, CURRENT_CONTRACT, name="disk-byte")
    schema_rel = "exchange-contract/schemas/goppi.paired_run_exchange.v2.schema.json"
    schema_file = target_disk / schema_rel
    schema_file.write_bytes(schema_file.read_bytes() + b" ")
    problems = importer.containment_problems(CURRENT_CONTRACT_BYTES, target_disk)
    assert any(schema_rel in problem for problem in problems)

    repinned = copy.deepcopy(CURRENT_CONTRACT)
    modified = (COPY / schema_rel).read_bytes() + b" "
    repinned["files"][schema_rel] = {"sha256": _sha256(modified), "bytes": len(modified)}
    target_repinned, _ = _build_eosa_copy(tmp_path, repinned, name="repinned")
    (target_repinned / schema_rel).write_bytes(modified)
    problems = importer.containment_problems(CURRENT_CONTRACT_BYTES, target_repinned)
    assert any(schema_rel in problem for problem in problems)


def test_new_format_only_in_goppi_stops(tmp_path: Path) -> None:
    goppi_extra = copy.deepcopy(CURRENT_CONTRACT)
    extra_fmt = copy.deepcopy(CURRENT_CONTRACT["formats"][0])
    extra_fmt["id"] = "future-only-in-goppi.v1"
    goppi_extra["formats"].append(extra_fmt)
    target, _ = _build_eosa_copy(tmp_path, CURRENT_CONTRACT)
    problems = importer.containment_problems(
        (json.dumps(goppi_extra, indent=2) + "\n").encode("utf-8"), target
    )
    assert any("future-only-in-goppi.v1" in problem for problem in problems)


def test_version_bumped_without_pins_hash_update_stops(tmp_path: Path) -> None:
    target, _ = _build_eosa_copy(tmp_path, CURRENT_CONTRACT, name="bumped-only")
    bumped = copy.deepcopy(CURRENT_CONTRACT)
    bumped["contract_version"] = "2.0.0"
    (target / "exchange-contract/contract.json").write_text(
        json.dumps(bumped, indent=2) + "\n", encoding="utf-8"
    )
    problems = importer.containment_problems(CURRENT_CONTRACT_BYTES, target)
    assert any("not pins.json's" in problem for problem in problems)

    # Same contract_version, only trailing newline added -> only the pins.json hash check catches it
    ws_target, raw = _build_eosa_copy(tmp_path, CURRENT_CONTRACT, name="whitespace-only")
    (ws_target / "exchange-contract/contract.json").write_bytes(raw + b"\n")
    ws_problems = importer.containment_problems(CURRENT_CONTRACT_BYTES, ws_target)
    assert any("not pins.json's" in problem for problem in ws_problems)


def test_version_bumped_with_matching_pins_and_contained_contract_passes(tmp_path: Path) -> None:
    bumped = copy.deepcopy(CURRENT_CONTRACT)
    bumped["contract_version"] = "2.0.0"
    bumped["formats"][0]["examples"][0]["facts"]["extra_eosa_fact"] = {"checked": True}
    target, _ = _build_eosa_copy(tmp_path, bumped)
    assert importer.containment_problems(CURRENT_CONTRACT_BYTES, target) == []


# SHA-256 of the sorted JSON of each index that Goppi published: 1.0.0 without and with the
# optional members, 1.1.0, and 1.2.0. A new contract must extend the helpers above.
HISTORICAL_CONTRACTS = {
    ("1.0.0", False): "8035e8e19c349a5999fe0bcdf62d913edbc75d5775fc78a69f062320a87d7961",
    ("1.0.0", True): "db860bebf418cbe415f394acb98908428f82e9f669921d0d979bc45e307ec0c7",
    ("1.1.0", True): "0514c1ad9c6c3352feb2bf00b840da10bc8deae97922d6f81b7f670339bf32a3",
    ("1.2.0", True): "2d3d8184f8cdbf06f77c8b66f214f289591d5c5fb8871a866e7cc65ee9dff9ea",
}


def test_newer_copies_contain_each_real_historical_contract(tmp_path: Path) -> None:
    indexes: list[bytes] = []
    copies: list[Path] = []
    for (version, with_optional), digest in HISTORICAL_CONTRACTS.items():
        contract = _derive_historical_contract(version, with_optional=with_optional)
        assert _sha256(json.dumps(contract, sort_keys=True).encode()) == f"sha256:{digest}"
        copy_path, raw = _build_eosa_copy(tmp_path, contract, name=f"{version}-{with_optional}")
        indexes.append(raw)
        copies.append(copy_path)
    current, _ = _build_eosa_copy(tmp_path, CURRENT_CONTRACT, name="current")
    copies.append(current)

    for index, raw in enumerate(indexes):
        for newer in copies[index:]:
            assert importer.containment_problems(raw, newer) == [], (index, newer.name)
        # The other direction misses what the newer contract added.
        assert importer.containment_problems(CURRENT_CONTRACT_BYTES, copies[index])


def test_copy_without_a_1_3_format_or_example_stops_with_matching_pins(tmp_path: Path) -> None:
    for name in ("paired-run-exchange.v4", "paired-binary-common-input.v2"):
        no_format = copy.deepcopy(CURRENT_CONTRACT)
        no_format["formats"] = [fmt for fmt in no_format["formats"] if fmt["id"] != name]
        target, _ = _build_eosa_copy(tmp_path, no_format, name=f"no-{name}")
        problems = importer.containment_problems(CURRENT_CONTRACT_BYTES, target)
        assert problems == [f"format {name}: missing from eosa's exchange contract"]

        no_example = copy.deepcopy(CURRENT_CONTRACT)
        fmt = next(fmt for fmt in no_example["formats"] if fmt["id"] == name)
        example = fmt["examples"].pop()["name"]
        target, _ = _build_eosa_copy(tmp_path, no_example, name=f"no-example-{name}")
        problems = importer.containment_problems(CURRENT_CONTRACT_BYTES, target)
        assert problems == [
            f"format {name}: example {example} is missing from eosa's exchange contract"
        ]


@pytest.mark.parametrize(
    ("left", "right"),
    [(b"9007199254740992", b"9007199254740993"), (b"1e400", b"1e401")],
)
def test_containment_refuses_differing_json_numbers_that_collapse(
    tmp_path: Path, left: bytes, right: bytes
) -> None:
    target, raw = _build_eosa_copy(tmp_path, CURRENT_CONTRACT)
    opening = b'"facts": {'
    copy_index = raw.replace(opening, opening + b'"number": ' + right + b",", 1)
    (target / "exchange-contract/contract.json").write_bytes(copy_index)
    path = target / "pins.json"
    pins = cast(Json, json.loads(path.read_bytes()))
    pins["contract_sha256"] = _sha256(copy_index)
    path.write_text(json.dumps(pins))
    assert importer.containment_problems(
        raw.replace(opening, opening + b'"number": ' + left + b",", 1), target
    )


def test_facts_contained_keeps_bool_and_int_distinct() -> None:
    assert importer.facts_contained({"a": 1, "b": {"c": 0}}, {"a": 1, "b": {"c": 0, "x": True}})
    assert not importer.facts_contained({"a": 1}, {"a": True})
    assert not importer.facts_contained({"a": 0}, {"a": False})
    assert not importer.facts_contained({"a": 1, "b": 2}, {"a": 1})
    assert not importer.facts_contained({"a": [1, 2]}, {"a": [1, 2, 3]})


def test_exchange_json_preserves_value_across_numeric_spellings_and_unicode_escapes() -> None:
    read = importer.load_contract_json
    for left, right in (
        (b"1", b"1.0"),
        (b"1", b"1e0"),
        (b"0", b"0e400"),
        (b"0.000005600000000000001", b"5600000000000001e-21"),
        ('"😀"'.encode(), rb'"\ud83d\ude00"'),
    ):
        assert importer.facts_contained(read(left), read(right))
    for left, right in (
        (b"false", b"0"),
        (b"true", b"1"),
        ('"é"'.encode(), rb'"e\u0301"'),
        (b"9007199254740991", b"9007199254740990"),
    ):
        assert not importer.facts_contained(read(left), read(right))
    assert read(b"-9007199254740991") == -((1 << 53) - 1)
    assert read(b"5e-324") == float.fromhex("0x0.0000000000001p-1022")
    assert read(rb'[{"a":1},{"a":2},"{\"a\":3}"]') == [{"a": 1}, {"a": 2}, '{"a":3}']
    assert read('{"é":1,"e\\u0301":2}'.encode()) == {"é": 1, "e\u0301": 2}
    read(b"[" * 128 + b"0" + b"]" * 128)


@pytest.mark.parametrize(
    ("raw", "reason"),
    [
        (b"9007199254740992", "safe range"),
        (b"-9007199254740992", "safe range"),
        (b"1e400", "non-finite"),
        (b"-1e400", "non-finite"),
        (b"1e-400", "changes value"),
        (b"-1e-400", "changes value"),
        pytest.param(b"1e-" + b"1" * 4301, "changes value", id="very-long-underflow-exponent"),
        (b"9007199254740991.5", "safe range"),
        (b"0.10000000000000001", "changes value"),
        (b"4e-324", "changes value"),
        (b"-0", "negative zero"),
        (b"-0.0e4", "negative zero"),
        (rb'{"a":1,"\u0061":2}', "duplicate"),
        (rb'{"\ud800":1}', "surrogate"),
        (rb'"\udc00"', "surrogate"),
        ("\ufeff{}".encode(), "BOM"),
        (b"[" * 129 + b"0" + b"]" * 129, "nested too deeply"),
        pytest.param(b"[" * 20_000 + b"0" + b"]" * 20_000, "nested too deeply", id="very-deep"),
    ],
)
def test_exchange_json_rejects_ambiguous_data_before_schema_checks(raw: bytes, reason: str) -> None:
    with pytest.raises(ValueError, match=reason):
        importer.load_contract_json(raw)


def test_path_traversal_and_symlinks_are_refused(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    secret = outside / "secret.json"
    secret.write_bytes(b'{"secret":true}\n')

    escape = copy.deepcopy(CURRENT_CONTRACT)
    escape["files"]["../outside/secret.json"] = {
        "sha256": _sha256(secret.read_bytes()),
        "bytes": len(secret.read_bytes()),
    }
    target, _ = _build_eosa_copy(tmp_path, CURRENT_CONTRACT, name="escape-base")
    problems = importer.containment_problems(
        (json.dumps(escape, indent=2) + "\n").encode("utf-8"), target
    )
    assert any("relative contract path" in problem for problem in problems)

    schema_rel = "exchange-contract/schemas/goppi.paired_run_exchange.v2.schema.json"
    sym_file, _ = _build_eosa_copy(tmp_path, CURRENT_CONTRACT, name="sym-file")
    (sym_file / schema_rel).unlink()
    (sym_file / schema_rel).symlink_to(COPY / schema_rel)
    problems = importer.containment_problems(CURRENT_CONTRACT_BYTES, sym_file)
    assert any("symbolic link" in problem for problem in problems)

    sym_dir, _ = _build_eosa_copy(tmp_path, CURRENT_CONTRACT, name="sym-dir")
    shutil.rmtree(sym_dir / "exchange-contract/schemas")
    (sym_dir / "exchange-contract/schemas").symlink_to(COPY / "exchange-contract/schemas")
    problems = importer.containment_problems(CURRENT_CONTRACT_BYTES, sym_dir)
    assert any("symbolic link" in problem for problem in problems)

    sym_index, _ = _build_eosa_copy(tmp_path, CURRENT_CONTRACT, name="sym-index")
    (sym_index / "exchange-contract/contract.json").unlink()
    (sym_index / "exchange-contract/contract.json").symlink_to(
        COPY / "exchange-contract/contract.json"
    )
    problems = importer.containment_problems(CURRENT_CONTRACT_BYTES, sym_index)
    assert any("symbolic link" in problem for problem in problems)

    sym_pins, _ = _build_eosa_copy(tmp_path, CURRENT_CONTRACT, name="sym-pins")
    real_pins = outside / "pins.json"
    shutil.copyfile(sym_pins / "pins.json", real_pins)
    (sym_pins / "pins.json").unlink()
    (sym_pins / "pins.json").symlink_to(real_pins)
    problems = importer.containment_problems(CURRENT_CONTRACT_BYTES, sym_pins)
    assert any("symbolic link" in problem for problem in problems)


def test_pinned_contract_missing_broken_mismatch_or_symlink_stops(tmp_path: Path) -> None:
    pin_dir = tmp_path / "pins-dir"
    pin_dir.mkdir()
    eosa_copy, _ = _build_eosa_copy(tmp_path, CURRENT_CONTRACT, name="eosa-copy")
    contract_file = pin_dir / "goppi-exchange-contract.json"
    contract_file.write_bytes(CURRENT_CONTRACT_BYTES)
    digest = _sha256(CURRENT_CONTRACT_BYTES)
    pins_path = pin_dir / "pins.json"

    def write_pins(release: Json) -> None:
        pins_path.write_text(
            json.dumps(
                {
                    "schema": pin.SCHEMA,
                    "members": {},
                    "release": {"goppi_version": "0.0.6", **release},
                }
            ),
            encoding="utf-8",
        )

    write_pins(
        {
            "goppi_version": "0.0.6",
            "source_commit": COMMIT,
            "tarball_sha256": "b" * 64,
            "exchange_contract_path": "goppi-exchange-contract.json",
            "exchange_contract_sha256": digest,
        }
    )
    assert importer.pinned_containment_problems(pins_path, eosa_copy) == []

    # Missing hash
    write_pins({"exchange_contract_path": "goppi-exchange-contract.json"})
    assert importer.pinned_containment_problems(pins_path, eosa_copy)

    # Missing path
    write_pins({"exchange_contract_sha256": digest})
    assert importer.pinned_containment_problems(pins_path, eosa_copy)

    # Hash mismatch
    write_pins(
        {
            "exchange_contract_path": "goppi-exchange-contract.json",
            "exchange_contract_sha256": "sha256:" + "0" * 64,
        }
    )
    assert importer.pinned_containment_problems(pins_path, eosa_copy)

    # Path escaping folder
    write_pins(
        {
            "exchange_contract_path": "../eosa-copy/exchange-contract/contract.json",
            "exchange_contract_sha256": digest,
        }
    )
    assert importer.pinned_containment_problems(pins_path, eosa_copy)

    # Broken JSON and non-standard NaN/Infinity constants in pinned index
    for bad_payload in (b"{not json", b'{"schema": "goppi_eosa.exchange_contract.v1", "v": NaN}'):
        contract_file.write_bytes(bad_payload)
        write_pins(
            {
                "exchange_contract_path": "goppi-exchange-contract.json",
                "exchange_contract_sha256": _sha256(bad_payload),
            }
        )
        assert importer.pinned_containment_problems(pins_path, eosa_copy)

    # Wrong schema in pins.json
    contract_file.write_bytes(CURRENT_CONTRACT_BYTES)
    pins_path.write_text(
        json.dumps(
            {
                "schema": "wrong.schema.v1",
                "members": {},
                "release": {
                    "exchange_contract_path": "goppi-exchange-contract.json",
                    "exchange_contract_sha256": digest,
                },
            }
        ),
        encoding="utf-8",
    )
    assert any(
        "unknown schema" in problem
        for problem in importer.pinned_containment_problems(pins_path, eosa_copy)
    )

    # Symlink for pinned index file
    contract_file.unlink()
    contract_file.symlink_to(COPY / "exchange-contract/contract.json")
    write_pins(
        {
            "exchange_contract_path": "goppi-exchange-contract.json",
            "exchange_contract_sha256": digest,
        }
    )
    problems = importer.pinned_containment_problems(pins_path, eosa_copy)
    assert any("symbolic link" in problem for problem in problems)


@pytest.mark.parametrize("target", ["release pins", "pinned index", "copy pins", "copy index"])
@pytest.mark.parametrize(
    ("raw", "reason"),
    [
        (None, "missing"),
        (b"{", "is not JSON"),
        (b"[]", "JSON object|invalid"),
        (b'{"release": [], "contract_version": [], "files": []}', "schema|invalid"),
        (b"[" * 20_000 + b"]" * 20_000, "is not JSON"),
        (b"1" * 5_000, "is not JSON"),
        (b'{"extra":"\xff"}', "is not JSON"),
        (rb'{"x":0,"\u0078":1}', "duplicate JSON object key"),
        (b'{"extra":9007199254740993}', "outside the safe range"),
        (b" " * 1_048_577, "exceeds 1048576 bytes"),
    ],
    ids=[
        "missing",
        "syntax",
        "array",
        "shape",
        "depth",
        "large-number",
        "utf8",
        "duplicate",
        "unsafe-integer",
        "oversized",
    ],
)
def test_exchange_contract_cli_rejects_invalid_json_inputs(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], target: str, raw: bytes | None, reason: str
) -> None:
    eosa_copy, _ = _build_eosa_copy(tmp_path, CURRENT_CONTRACT)
    pins_path = tmp_path / "pins.json"
    index = tmp_path / "goppi-exchange-contract.json"
    index.write_bytes(CURRENT_CONTRACT_BYTES)
    release_pins = cast(Json, json.loads(PINS.read_bytes()))
    release_pins["release"]["exchange_contract_sha256"] = _sha256(CURRENT_CONTRACT_BYTES)
    pins_path.write_text(json.dumps(release_pins))
    copy_pins = eosa_copy / "pins.json"
    file = {
        "release pins": pins_path,
        "pinned index": index,
        "copy pins": copy_pins,
        "copy index": eosa_copy / "exchange-contract/contract.json",
    }[target]
    if raw is None:
        file.unlink()
    else:
        file.write_bytes(raw)
        if target == "pinned index":
            release_pins["release"]["exchange_contract_sha256"] = _sha256(raw)
            pins_path.write_text(json.dumps(release_pins))
        if target == "copy index":
            copy_pin = cast(Json, json.loads(copy_pins.read_bytes()))
            copy_pin["contract_sha256"] = _sha256(raw)
            copy_pins.write_text(json.dumps(copy_pin))

    assert (
        pin.main(
            [
                "check",
                "--mode",
                "exchange-contract",
                "--pins",
                str(pins_path),
                "--exchange-contract-copy",
                str(eosa_copy),
            ]
        )
        == 1
    )
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "mismatch"
    assert re.search(reason, result["reason"]), result
    assert result["problems"]


@pytest.mark.parametrize(
    "invalid", [None, "symlink", "escape", "nul", "surrogate", "oversized", "pin shape", "version"]
)
def test_exchange_contract_cli_reads_each_input_once(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    invalid: str | None,
) -> None:
    eosa_copy, _ = _build_eosa_copy(tmp_path, CURRENT_CONTRACT)
    pins_path = tmp_path / "pins.json"
    index = tmp_path / "goppi-exchange-contract.json"
    index.write_bytes(CURRENT_CONTRACT_BYTES)
    pins = cast(Json, json.loads(PINS.read_bytes()))
    pins["release"]["exchange_contract_sha256"] = _sha256(CURRENT_CONTRACT_BYTES)
    if invalid == "symlink":
        pins_path.symlink_to(PINS)
    else:
        overrides = {
            "escape": {"exchange_contract_path": "../goppi-exchange-contract.json"},
            "nul": {"exchange_contract_path": "index\x00.json"},
            "surrogate": {"exchange_contract_path": "index\ud800.json"},
            "pin shape": {"exchange_contract_path": ["goppi-exchange-contract.json"]},
            "version": {"goppi_version": None},
        }
        pins["release"].update(overrides.get(invalid or "", {}))
        pins_path.write_text(json.dumps(pins))
    if invalid == "oversized":
        index.write_bytes(b" " * 1_048_577)

    tracked = dict.fromkeys(
        (pins_path, index, eosa_copy / "pins.json", eosa_copy / "exchange-contract/contract.json"),
        0,
    )
    original = Path.open

    def count_open(path: Path, mode: str = "r", *args: Any, **kwargs: Any) -> IO[Any]:
        if path in tracked:
            tracked[path] += 1
        return original(path, mode, *args, **kwargs)

    monkeypatch.setattr(Path, "open", count_open)
    assert pin.main(
        [
            "check",
            "--mode",
            "exchange-contract",
            "--pins",
            str(pins_path),
            "--exchange-contract-copy",
            str(eosa_copy),
        ]
    ) == (0 if invalid is None else 1)
    result = json.loads(capsys.readouterr().out)
    assert tracked[pins_path] == (0 if invalid == "symlink" else 1), tracked
    assert tracked[index] == (1 if invalid is None else 0), tracked
    assert all(count <= 1 for count in tracked.values()), tracked
    if invalid is None:
        assert result["goppi_contract_version"] == CURRENT_CONTRACT["contract_version"]
        assert result["eosa_contract_version"] == CURRENT_CONTRACT["contract_version"]
    else:
        assert result["goppi_contract_version"] is None
        assert result["reason"]
    if invalid in {"escape", "nul", "pin shape"}:
        assert "not a relative contract path" in result["reason"]
        assert "refresh --contract" not in result["reason"]
    if invalid == "surrogate":
        assert "unpaired surrogate" in result["reason"]


def test_containment_refuses_contract_values_nested_too_deeply(tmp_path: Path) -> None:
    target, raw = _build_eosa_copy(tmp_path, CURRENT_CONTRACT)
    deep = b'{"n":' * 20_000 + b"0" + b"}" * 20_000
    raw = raw.replace(b'"facts": {', b'"facts": {"deep":' + deep + b",", 1)
    (target / "exchange-contract/contract.json").write_bytes(raw)
    path = target / "pins.json"
    pins = cast(Json, json.loads(path.read_bytes()))
    pins["contract_sha256"] = _sha256(raw)
    path.write_text(json.dumps(pins))
    assert importer.containment_problems(raw, target)


@pytest.mark.parametrize(
    ("pinned_extra", "copy_extra", "problem"),
    [
        (0, 0, None),
        (1, 0, "pinned Goppi contract goppi-exchange-contract.json: exceeds 1048576 bytes"),
        (0, 1, "eosa exchange-contract/contract.json: exceeds 1048576 bytes"),
    ],
)
def test_offline_containment_accepts_both_contract_indexes_at_the_limit(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    pinned_extra: int,
    copy_extra: int,
    problem: str | None,
) -> None:
    target, raw = _build_eosa_copy(tmp_path, CURRENT_CONTRACT)
    copy_index = target / "exchange-contract/contract.json"
    copy_pins = target / "pins.json"
    copied_bytes = raw.ljust(1_048_576 + copy_extra, b" ")
    copy_index.write_bytes(copied_bytes)
    pins = cast(Json, json.loads(copy_pins.read_bytes()))
    pins["contract_sha256"] = _sha256(copied_bytes)
    copy_pins.write_text(json.dumps(pins))
    pinned_bytes = raw.ljust(1_048_576 + pinned_extra, b" ")
    pinned_index = tmp_path / "goppi-exchange-contract.json"
    pinned_index.write_bytes(pinned_bytes)
    path = tmp_path / "pins.json"
    pins = cast(Json, json.loads(PINS.read_bytes()))
    pins["release"]["exchange_contract_sha256"] = _sha256(pinned_bytes)
    path.write_text(json.dumps(pins))
    assert pin.main(
        [
            "check",
            "--mode",
            "exchange-contract",
            "--pins",
            str(path),
            "--exchange-contract-copy",
            str(target),
        ]
    ) == (0 if problem is None else 1)
    assert json.loads(capsys.readouterr().out)["problems"] == ([] if problem is None else [problem])


def test_release_pin_refresh_and_exchange_contract_cli(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    body = _tarball("0.0.6")
    pin_dir = tmp_path / "pin"
    pin_dir.mkdir()
    pins_path = pin_dir / "pins.json"
    pins_path.write_text(
        json.dumps(
            {
                "schema": pin.SCHEMA,
                "members": {"fixture": {"bytes": 1, "sha256": "sha256:" + "0" * 64}},
                "goppi_tarball_sha256": "fixture-hash-unchanged",
                "release": {
                    "goppi_version": "0.0.5",
                    "source_commit": COMMIT,
                    "tarball_sha256": hashlib.sha256(_tarball("0.0.5")).hexdigest(),
                },
                "release_history": {},
            }
        ),
        encoding="utf-8",
    )
    project = tmp_path / "pyproject.toml"
    project.write_text('[project]\nversion = "0.0.6"\n', encoding="utf-8")
    tarball = tmp_path / "candidate.tgz"
    tarball.write_bytes(body)
    goppi_contract = tmp_path / "goppi-contract.json"
    goppi_contract.write_bytes(CURRENT_CONTRACT_BYTES)
    eosa_copy, _ = _build_eosa_copy(tmp_path, CURRENT_CONTRACT, name="eosa-copy")

    rc = pin.main(
        [
            "refresh",
            "--mode",
            "candidate",
            "--pins",
            str(pins_path),
            "--project",
            str(project),
            "--tarball",
            str(tarball),
            "--version",
            "0.0.6",
            "--source-commit",
            COMMIT,
            "--contract",
            str(goppi_contract),
        ]
    )
    assert rc == 0
    _ = capsys.readouterr()
    updated = json.loads(pins_path.read_bytes())
    assert updated["release"]["exchange_contract_path"] == "goppi-exchange-contract.json"
    assert updated["release"]["exchange_contract_sha256"] == _sha256(CURRENT_CONTRACT_BYTES)
    assert (pin_dir / "goppi-exchange-contract.json").read_bytes() == CURRENT_CONTRACT_BYTES

    # Upgrading to a newer version keeps the old sha256 in release_history without a stale path.
    next_project = tmp_path / "pyproject-next.toml"
    next_project.write_text('[project]\nversion = "0.0.7"\n', encoding="utf-8")
    next_tarball = tmp_path / "candidate-next.tgz"
    next_tarball.write_bytes(_tarball("0.0.7"))
    next_contract = copy.deepcopy(CURRENT_CONTRACT)
    next_contract["contract_version"] = "9.0.0"
    next_contract_bytes = (json.dumps(next_contract, indent=2) + "\n").encode("utf-8")
    next_contract_path = tmp_path / "goppi-contract-next.json"
    next_contract_path.write_bytes(next_contract_bytes)
    rc_next = pin.main(
        [
            "refresh",
            "--mode",
            "candidate",
            "--pins",
            str(pins_path),
            "--project",
            str(next_project),
            "--tarball",
            str(next_tarball),
            "--version",
            "0.0.7",
            "--source-commit",
            COMMIT,
            "--contract",
            str(next_contract_path),
        ]
    )
    assert rc_next == 0
    _ = capsys.readouterr()
    upgraded = json.loads(pins_path.read_bytes())
    assert "exchange_contract_path" not in upgraded["release_history"]["0.0.6"]
    assert upgraded["release_history"]["0.0.6"]["exchange_contract_sha256"] == _sha256(
        CURRENT_CONTRACT_BYTES
    )
    assert upgraded["release"]["exchange_contract_sha256"] == _sha256(next_contract_bytes)
    assert (pin_dir / "goppi-exchange-contract.json").read_bytes() == next_contract_bytes

    # Restore 0.0.6 pins/contract for the exchange-contract check assertions below.
    pins_path.write_text(json.dumps(updated, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (pin_dir / "goppi-exchange-contract.json").write_bytes(CURRENT_CONTRACT_BYTES)

    check_rc = pin.main(
        [
            "check",
            "--mode",
            "exchange-contract",
            "--pins",
            str(pins_path),
            "--project",
            str(project),
            "--exchange-contract-copy",
            str(eosa_copy),
        ]
    )
    assert check_rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "match"
    assert out["problems"] == []

    # Delete contract.json in eosa_copy -> check must stop with clear reason
    (eosa_copy / "exchange-contract/contract.json").unlink()
    fail_rc = pin.main(
        [
            "check",
            "--mode",
            "exchange-contract",
            "--pins",
            str(pins_path),
            "--project",
            str(project),
            "--exchange-contract-copy",
            str(eosa_copy),
        ]
    )
    assert fail_rc == 1
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "mismatch"
    assert out["problems"]
    assert out["reason"]
