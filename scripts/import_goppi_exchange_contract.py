"""Import the Goppi and eosa exchange contract by its pinned digest, or check the imported copy."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import shutil
import stat
import sys
from pathlib import Path, PurePosixPath
from typing import Any, NamedTuple, TypeGuard, cast

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "fixtures/conformance/goppi-exchange-contract"
CONTRACT = "exchange-contract/contract.json"
CONTRACT_SCHEMA = "goppi_eosa.exchange_contract.v1"
PINS_SCHEMA = "eosa.goppi_exchange_contract_pins.v1"
RELEASE_PINS_SCHEMA = "eosa.goppi_execution_v2_fixture_pins.v1"
DEFAULT_RELEASE_CONTRACT_FILE = "goppi-exchange-contract.json"
MAX_CONTRACT_BYTES = 1_048_576
MAX_JSON_DEPTH = 128
MAX_SAFE_INTEGER = (1 << 53) - 1
SURROGATE = re.compile(r"[\ud800-\udfff]")
OWN_FILES = frozenset({"pins.json", "SOURCE.md"})
COMMIT = re.compile(r"[0-9a-f]{40}\Z")
DIGEST = re.compile(r"sha256:[0-9a-f]{64}\Z")
SOURCE_LINE = re.compile(r"^Source commit: `[0-9a-f]{40}`$", re.MULTILINE)


class ContractError(Exception):
    """The contract cannot be imported."""


class PinnedContainment(NamedTuple):
    """Containment result with evidence from the same reads that were checked."""

    problems: list[str]
    goppi_version: str | None = None
    contract_path: str | None = None
    expected_digest: str | None = None
    actual_digest: str | None = None
    goppi_contract_version: str | None = None
    eosa_contract_version: str | None = None


def sha256(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def is_safe_relative_path(name: object) -> TypeGuard[str]:
    """Return True only for a clean relative POSIX path that cannot escape a root directory."""
    if not isinstance(name, str) or not name:
        return False
    if "\\" in name or "\0" in name or name.startswith("/") or name.endswith("/"):
        return False
    try:
        name.encode("utf-8")
    except UnicodeEncodeError:
        return False
    parts = name.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        return False
    path = PurePosixPath(name)
    return not path.is_absolute() and bool(path.parts) and str(path) == name


def _member(root: Path, name: str) -> Path:
    if not is_safe_relative_path(name):
        raise ContractError(f"{name}: not a relative contract path")
    return root / PurePosixPath(name)


def _lstat_entry(path: Path, rel_path: str, *, missing_reason: str) -> os.stat_result:
    try:
        entry_stat = path.lstat()
    except OSError as error:
        raise ContractError(f"{rel_path}: {missing_reason}") from error
    if stat.S_ISLNK(entry_stat.st_mode):
        raise ContractError(f"{rel_path}: symbolic link is not allowed")
    return entry_stat


def _read_contract_file(path: Path, rel_path: str, size: int, max_bytes: int | None) -> bytes:
    if max_bytes is None:
        return path.read_bytes()
    with path.open("rb") as stream:
        data = stream.read(size + 1)
    if len(data) > max_bytes:
        raise ContractError(f"{rel_path}: exceeds {max_bytes} bytes")
    if len(data) > size:
        raise ContractError(f"{rel_path}: file grew while being read")
    return data


def read_safe_regular_file(root: Path, rel_path: str, *, max_bytes: int | None = None) -> bytes:
    """Read a regular file inside ``root`` without following any symlink at or below ``root``."""
    if not is_safe_relative_path(rel_path):
        raise ContractError(f"{rel_path}: not a relative contract path")
    root_stat = _lstat_entry(root, rel_path, missing_reason="contract directory is missing")
    if not stat.S_ISDIR(root_stat.st_mode):
        raise ContractError(f"{rel_path}: contract directory is missing")
    parts = rel_path.split("/")
    current = root
    for part in parts[:-1]:
        current = current / part
        if not stat.S_ISDIR(_lstat_entry(current, rel_path, missing_reason="missing").st_mode):
            raise ContractError(f"{rel_path}: missing")
    current = current / parts[-1]
    entry_stat = _lstat_entry(current, rel_path, missing_reason="missing")
    if not stat.S_ISREG(entry_stat.st_mode):
        raise ContractError(f"{rel_path}: not a regular file")
    if max_bytes is not None and entry_stat.st_size > max_bytes:
        raise ContractError(f"{rel_path}: exceeds {max_bytes} bytes")
    try:
        if not current.resolve().is_relative_to(root.resolve()):
            raise ContractError(f"{rel_path}: escapes the contract directory")
        return _read_contract_file(current, rel_path, entry_stat.st_size, max_bytes)
    except (OSError, ValueError, RuntimeError) as error:
        raise ContractError(f"{rel_path}: cannot be read: {error}") from error


def _json_equal(left: object, right: object) -> bool:
    """Compare two JSON values with strict JSON types (booleans never equal ints)."""
    result = False
    if left is None or right is None:
        result = left is None and right is None
    elif isinstance(left, bool) or isinstance(right, bool):
        result = type(left) is type(right) and left == right
    elif isinstance(left, int | float) and isinstance(right, int | float):
        result = left == right
    elif isinstance(left, str) and isinstance(right, str):
        result = left == right
    elif isinstance(left, list) and isinstance(right, list):
        left_list = cast(list[object], left)
        right_list = cast(list[object], right)
        result = len(left_list) == len(right_list) and all(
            _json_equal(a, b) for a, b in zip(left_list, right_list, strict=True)
        )
    elif isinstance(left, dict) and isinstance(right, dict):
        left_dict = cast(dict[str, object], left)
        right_dict = cast(dict[str, object], right)
        result = set(left_dict) == set(right_dict) and all(
            _json_equal(left_dict[key], right_dict[key]) for key in left_dict
        )
    return result


def facts_contained(goppi_value: object, eosa_value: object) -> bool:
    """Return True if every fact value in ``goppi_value`` is present and equal in ``eosa_value``."""
    if isinstance(goppi_value, dict):
        if not isinstance(eosa_value, dict):
            return False
        g_dict = cast(dict[str, object], goppi_value)
        e_dict = cast(dict[str, object], eosa_value)
        return all(
            key in e_dict and facts_contained(val, e_dict[key]) for key, val in g_dict.items()
        )
    if isinstance(goppi_value, list):
        if not isinstance(eosa_value, list):
            return False
        g_list = cast(list[object], goppi_value)
        e_list = cast(list[object], eosa_value)
        return len(g_list) == len(e_list) and all(
            facts_contained(a, b) for a, b in zip(g_list, e_list, strict=True)
        )
    return _json_equal(goppi_value, eosa_value)


def _strip_keys(mapping: dict[str, Any], omitted: frozenset[str]) -> dict[str, Any]:
    return {key: value for key, value in mapping.items() if key not in omitted}


def _member_contained(goppi_rule: dict[str, Any], eosa_rule: dict[str, Any]) -> bool:
    if goppi_rule.get("optional") is True and eosa_rule.get("optional") is not True:
        return False
    return _json_equal(
        _strip_keys(goppi_rule, frozenset({"optional"})),
        _strip_keys(eosa_rule, frozenset({"optional"})),
    )


def _example_contained(goppi_example: dict[str, Any], eosa_example: dict[str, Any]) -> bool:
    if not _json_equal(
        _strip_keys(goppi_example, frozenset({"facts"})),
        _strip_keys(eosa_example, frozenset({"facts"})),
    ):
        return False
    if "facts" in goppi_example:
        if "facts" not in eosa_example:
            return False
        return facts_contained(goppi_example["facts"], eosa_example["facts"])
    return True


def _validate_format_members(
    fmt: dict[str, Any], fmt_id: str, label: str, problems: list[str]
) -> None:
    members = fmt.get("members")
    if not isinstance(members, dict) or not members:
        problems.append(f"{label}: format {fmt_id}: members must be a non-empty JSON object")
        return
    for member_name, rule in cast(dict[str, object], members).items():
        if not isinstance(rule, dict):
            problems.append(f"{label}: format {fmt_id}: member {member_name} must be a JSON object")
        elif "optional" in rule and not isinstance(rule["optional"], bool):
            problems.append(
                f"{label}: format {fmt_id}: member {member_name}.optional must be a boolean"
            )


def _validate_format_examples(
    fmt: dict[str, Any], fmt_id: str, label: str, problems: list[str]
) -> None:
    examples = fmt.get("examples")
    if not isinstance(examples, list):
        problems.append(f"{label}: format {fmt_id}: examples must be an array")
        return
    seen_examples: set[str] = set()
    for ex_entry in cast(list[object], examples):
        if not isinstance(ex_entry, dict):
            problems.append(f"{label}: format {fmt_id}: example entry must have a non-empty name")
            continue
        example = cast(dict[str, Any], ex_entry)
        ex_name = example.get("name")
        if not isinstance(ex_name, str) or not ex_name:
            problems.append(f"{label}: format {fmt_id}: example entry must have a non-empty name")
            continue
        if ex_name in seen_examples:
            problems.append(f"{label}: format {fmt_id}: duplicate example {ex_name}")
        seen_examples.add(ex_name)
        path = example.get("path")
        if not is_safe_relative_path(path):
            detail = f"{path}: " if isinstance(path, str) else ""
            problems.append(
                f"{label}: format {fmt_id}/{ex_name}: {detail}not a relative contract path"
            )


def _validate_contract_formats(formats: list[object], label: str, problems: list[str]) -> None:
    seen_formats: set[str] = set()
    for entry in formats:
        if not isinstance(entry, dict):
            problems.append(f"{label}: format entry must be a JSON object with a non-empty id")
            continue
        fmt = cast(dict[str, Any], entry)
        fmt_id = fmt.get("id")
        if not isinstance(fmt_id, str) or not fmt_id:
            problems.append(f"{label}: format entry must be a JSON object with a non-empty id")
            continue
        if fmt_id in seen_formats:
            problems.append(f"{label}: duplicate format {fmt_id}")
        seen_formats.add(fmt_id)
        _validate_format_members(fmt, fmt_id, label, problems)
        _validate_format_examples(fmt, fmt_id, label, problems)


def _validate_contract_files_and_schemas(
    files_map: dict[str, object],
    schemas_map: dict[str, object],
    label: str,
    problems: list[str],
) -> None:
    for rel_path, claim in files_map.items():
        if not is_safe_relative_path(rel_path):
            problems.append(f"{label}: {rel_path}: not a relative contract path")
        elif not isinstance(claim, dict):
            problems.append(f"{label}: {rel_path}: invalid file digest or byte count")
        else:
            claim_map = cast(dict[str, object], claim)
            claim_sha = claim_map.get("sha256")
            claim_bytes = claim_map.get("bytes")
            if (
                not isinstance(claim_sha, str)
                or not DIGEST.fullmatch(claim_sha)
                or isinstance(claim_bytes, bool)
                or not isinstance(claim_bytes, int)
                or claim_bytes < 0
            ):
                problems.append(f"{label}: {rel_path}: invalid file digest or byte count")
    for rel_path, meta in schemas_map.items():
        if not is_safe_relative_path(rel_path):
            problems.append(f"{label}: {rel_path}: not a relative contract path")
        elif not isinstance(meta, dict):
            problems.append(f"{label}: schema {rel_path}: must be a JSON object")
        elif rel_path not in files_map:
            problems.append(f"{label}: schema {rel_path}: not in the file list")


def _reject_json_constant(token: str) -> Any:
    raise json.JSONDecodeError(f"non-standard JSON constant {token}", token, 0)


def _decimal_value(token: str) -> tuple[str, str, int]:
    """Compare decimal values independently of notation and insignificant zeros."""
    sign = "-" if token.startswith("-") else ""
    significand, _, exponent = token.removeprefix("-").lower().partition("e")
    whole, _, fraction = significand.partition(".")
    digits = (whole + fraction).lstrip("0")
    if not digits:
        return "", "0", 0
    coefficient = digits.rstrip("0")
    # A nonzero finite binary64 number has an exponent bounded by the input size.
    power = int(exponent.lstrip("+-0") or "0")
    if exponent.startswith("-"):
        power = -power
    return sign, coefficient, power - len(fraction) + len(digits) - len(coefficient)


def _parse_json_number(token: str) -> int | float:
    value = float(token)
    if not math.isfinite(value):
        raise ValueError("non-finite JSON number")
    if value == 0:
        significand = token.lower().partition("e")[0]
        if any(digit in significand for digit in "123456789"):
            raise ValueError("JSON number changes value when read as binary64")
        if token.startswith("-"):
            raise ValueError("negative zero JSON number")
        return 0
    if value.is_integer() and abs(value) > MAX_SAFE_INTEGER:
        raise ValueError("JSON integer outside the safe range")
    if _decimal_value(token) != _decimal_value(repr(value)):
        raise ValueError("JSON number changes value when read as binary64")
    return int(value) if value.is_integer() else value


def _json_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    value: dict[str, object] = {}
    for key, member in pairs:
        if SURROGATE.search(key):
            raise ValueError("unpaired surrogate in JSON string")
        if key in value:
            raise ValueError("duplicate JSON object key")
        value[key] = member
    return value


def _check_json_strings(value: object, depth: int = 0) -> None:
    if isinstance(value, str) and SURROGATE.search(value):
        raise ValueError("unpaired surrogate in JSON string")
    if isinstance(value, (dict, list)):
        if depth >= MAX_JSON_DEPTH:
            raise ValueError("JSON values are nested too deeply")
        members = (
            cast(dict[str, object], value).values()
            if isinstance(value, dict)
            else cast(list[object], value)
        )
        for member in members:
            _check_json_strings(member, depth + 1)


def load_contract_json(raw: bytes) -> Any:
    """Read the JSON profile shared by both exchange-contract release checks."""
    if len(raw) > MAX_CONTRACT_BYTES:
        raise ValueError(f"JSON exceeds {MAX_CONTRACT_BYTES} bytes")
    try:
        value = json.loads(
            raw.decode("utf-8"),
            parse_constant=_reject_json_constant,
            parse_int=_parse_json_number,
            parse_float=_parse_json_number,
            object_pairs_hook=_json_object,
        )
    except RecursionError as error:
        raise ValueError("JSON values are nested too deeply") from error
    _check_json_strings(value)
    return value


def parse_contract_index(raw: bytes, label: str) -> tuple[dict[str, Any] | None, list[str]]:
    """Parse and validate an exchange contract index JSON payload."""
    if len(raw) > MAX_CONTRACT_BYTES:
        return None, [f"{label}: exceeds {MAX_CONTRACT_BYTES} bytes"]
    try:
        parsed = load_contract_json(raw)
    except (ValueError, RecursionError) as error:
        return None, [f"{label} is not JSON: {error}"]
    if not isinstance(parsed, dict):
        return None, [f"{label} is not a JSON object"]
    value = cast(dict[str, Any], parsed)
    problems: list[str] = []
    schema = value.get("schema")
    if schema != CONTRACT_SCHEMA:
        detail = f" {schema}" if isinstance(schema, str) else ""
        problems.append(f"{label}: unknown schema{detail}")
    version = value.get("contract_version")
    if not isinstance(version, str) or not version:
        problems.append(f"{label}: missing contract_version")
    schemas = value.get("schemas")
    formats = value.get("formats")
    files = value.get("files")
    if not isinstance(schemas, dict):
        problems.append(f"{label}: schemas must be a JSON object")
    if not isinstance(formats, list) or not formats:
        problems.append(f"{label}: formats must be a non-empty array")
    if not isinstance(files, dict) or not files:
        problems.append(f"{label}: files must be a non-empty JSON object")
    if problems:
        return None, problems
    _validate_contract_files_and_schemas(
        cast(dict[str, object], files), cast(dict[str, object], schemas), label, problems
    )
    _validate_contract_formats(cast(list[object], formats), label, problems)
    return (None, problems) if problems else (value, [])


def _load_verified_eosa_copy(eosa_copy: Path) -> tuple[dict[str, Any] | None, list[str]]:
    try:
        pins_raw = read_safe_regular_file(eosa_copy, "pins.json", max_bytes=MAX_CONTRACT_BYTES)
        pins_obj = load_contract_json(pins_raw)
    except ContractError as error:
        return None, [f"eosa {error}"]
    except (ValueError, RecursionError) as error:
        return None, [f"eosa pins.json is not JSON: {error}"]
    if not isinstance(pins_obj, dict):
        return None, ["eosa pins.json is invalid or missing contract_version/contract_sha256"]
    pins = cast(dict[str, Any], pins_obj)
    pins_version = pins.get("contract_version")
    pins_digest = pins.get("contract_sha256")
    if (
        pins.get("schema") != PINS_SCHEMA
        or not isinstance(pins_version, str)
        or not pins_version
        or not isinstance(pins_digest, str)
        or not DIGEST.fullmatch(pins_digest)
    ):
        return None, ["eosa pins.json is invalid or missing contract_version/contract_sha256"]
    return _load_eosa_contract_index(eosa_copy, pins_version, pins_digest)


def _load_eosa_contract_index(
    eosa_copy: Path, pins_version: str, pins_digest: str
) -> tuple[dict[str, Any] | None, list[str]]:
    try:
        eosa_raw = read_safe_regular_file(eosa_copy, CONTRACT, max_bytes=MAX_CONTRACT_BYTES)
    except ContractError as error:
        return None, [f"eosa {error}"]
    actual_eosa_digest = sha256(eosa_raw)
    if actual_eosa_digest != pins_digest:
        return None, [f"eosa {CONTRACT} has {actual_eosa_digest}, not pins.json's {pins_digest}"]
    eosa_contract, eosa_problems = parse_contract_index(eosa_raw, f"eosa {CONTRACT}")
    if eosa_contract is None:
        return None, eosa_problems
    if eosa_contract["contract_version"] != pins_version:
        return None, [
            f"eosa {CONTRACT} version is {eosa_contract['contract_version']}, "
            f"not pins.json's {pins_version}"
        ]
    return eosa_contract, []


def _verify_copy_files_on_disk(
    eosa_copy: Path, eosa_files: dict[str, dict[str, Any]], problems: list[str]
) -> None:
    for rel_path, claim in eosa_files.items():
        try:
            data = read_safe_regular_file(eosa_copy, rel_path, max_bytes=cast(int, claim["bytes"]))
        except ContractError as error:
            problems.append(f"eosa {error}")
            continue
        if sha256(data) != claim["sha256"] or len(data) != claim["bytes"]:
            problems.append(f"eosa {rel_path}: bytes differ from eosa's contract.json")


def _check_files_and_schemas_containment(
    goppi_contract: dict[str, Any], eosa_contract: dict[str, Any], problems: list[str]
) -> None:
    eosa_files = cast(dict[str, dict[str, Any]], eosa_contract["files"])
    for rel_path, g_claim in cast(dict[str, dict[str, Any]], goppi_contract["files"]).items():
        e_claim = eosa_files.get(rel_path)
        if e_claim is None:
            problems.append(f"file {rel_path}: missing from eosa's exchange contract")
        elif e_claim["sha256"] != g_claim["sha256"] or e_claim["bytes"] != g_claim["bytes"]:
            problems.append(f"file {rel_path}: differs in eosa's exchange contract")

    eosa_schemas = cast(dict[str, dict[str, Any]], eosa_contract["schemas"])
    for rel_path, g_schema in cast(dict[str, dict[str, Any]], goppi_contract["schemas"]).items():
        if rel_path not in eosa_schemas:
            problems.append(f"schema {rel_path}: missing from eosa's exchange contract")
        elif not _json_equal(eosa_schemas[rel_path], g_schema):
            problems.append(f"schema {rel_path}: differs in eosa's exchange contract")


def _check_format_containment(
    g_fmt: dict[str, Any], e_fmt: dict[str, Any], problems: list[str]
) -> None:
    fmt_id = cast(str, g_fmt["id"])
    omitted = frozenset({"members", "examples"})
    if not _json_equal(_strip_keys(g_fmt, omitted), _strip_keys(e_fmt, omitted)):
        problems.append(f"format {fmt_id}: metadata differs in eosa's exchange contract")
    g_members = cast(dict[str, dict[str, Any]], g_fmt["members"])
    e_members = cast(dict[str, dict[str, Any]], e_fmt["members"])
    for member_name, g_rule in g_members.items():
        e_rule = e_members.get(member_name)
        if e_rule is None:
            problems.append(
                f"format {fmt_id}: member {member_name} is missing from eosa's exchange contract"
            )
        elif not _member_contained(g_rule, e_rule):
            problems.append(
                f"format {fmt_id}: member {member_name} differs in eosa's exchange contract"
            )
    for member_name, e_rule in e_members.items():
        if member_name not in g_members and e_rule.get("optional") is not True:
            problems.append(f"format {fmt_id}: eosa requires extra member {member_name}")
    e_examples = {cast(str, ex["name"]): ex for ex in cast(list[dict[str, Any]], e_fmt["examples"])}
    for g_ex in cast(list[dict[str, Any]], g_fmt["examples"]):
        ex_name = cast(str, g_ex["name"])
        e_ex = e_examples.get(ex_name)
        if e_ex is None:
            problems.append(
                f"format {fmt_id}: example {ex_name} is missing from eosa's exchange contract"
            )
        elif not _example_contained(g_ex, e_ex):
            problems.append(
                f"format {fmt_id}: example {ex_name} differs in eosa's exchange contract"
            )


def containment_problems(goppi_contract_bytes: bytes, eosa_copy: Path = TARGET) -> list[str]:
    """Verify ``eosa_copy`` matches its own ``pins.json`` and contains Goppi's exchange contract."""
    goppi_contract, goppi_problems = parse_contract_index(
        goppi_contract_bytes, "goppi contract.json"
    )
    if goppi_contract is None:
        return goppi_problems
    eosa_contract, copy_load_problems = _load_verified_eosa_copy(eosa_copy)
    if eosa_contract is None:
        return copy_load_problems
    return _compare_contracts(goppi_contract, eosa_contract, eosa_copy)


def _compare_contracts(
    goppi_contract: dict[str, Any], eosa_contract: dict[str, Any], eosa_copy: Path
) -> list[str]:
    problems: list[str] = []
    _verify_copy_files_on_disk(
        eosa_copy, cast(dict[str, dict[str, Any]], eosa_contract["files"]), problems
    )
    try:
        _check_files_and_schemas_containment(goppi_contract, eosa_contract, problems)
    except RecursionError:
        problems.append("exchange contract values are nested too deeply")
    eosa_formats = {
        cast(str, fmt["id"]): fmt for fmt in cast(list[dict[str, Any]], eosa_contract["formats"])
    }
    for g_fmt in cast(list[dict[str, Any]], goppi_contract["formats"]):
        e_fmt = eosa_formats.get(cast(str, g_fmt["id"]))
        if e_fmt is None:
            problems.append(f"format {g_fmt['id']}: missing from eosa's exchange contract")
        else:
            try:
                _check_format_containment(g_fmt, e_fmt, problems)
            except RecursionError:
                problems.append(f"format {g_fmt['id']}: contract values are nested too deeply")
    return list(dict.fromkeys(problems))


def _parse_release_contract_pin(pins_path: Path) -> tuple[str, str, str]:
    try:
        pins_raw = read_safe_regular_file(
            pins_path.parent, pins_path.name, max_bytes=MAX_CONTRACT_BYTES
        )
        pins_obj = load_contract_json(pins_raw)
    except ContractError as error:
        raise ContractError(f"release pins {error}") from error
    except (ValueError, RecursionError) as error:
        raise ContractError(f"release pins {pins_path.name} is not JSON: {error}") from error
    if not isinstance(pins_obj, dict):
        raise ContractError(f"release pins {pins_path.name} is not a JSON object")
    pins_map = cast(dict[str, Any], pins_obj)
    if pins_map.get("schema") != RELEASE_PINS_SCHEMA:
        raise ContractError(f"release pins {pins_path.name} has unknown schema")
    release = pins_map.get("release")
    if not isinstance(release, dict):
        raise ContractError("release pin is missing from pins.json")
    release_map = cast(dict[str, Any], release)
    contract_rel = release_map.get("exchange_contract_path")
    expected_sha = release_map.get("exchange_contract_sha256")
    if (
        "exchange_contract_path" not in release_map
        and "exchange_contract_sha256" not in release_map
    ):
        raise ContractError(
            "release.exchange_contract_path and release.exchange_contract_sha256 are missing. "
            "Use scripts/goppi_release_pin.py refresh --contract with the original candidate "
            "inputs as described in docs/release/GOPPI_PIN.md"
        )
    if not is_safe_relative_path(contract_rel):
        raise ContractError(
            "release.exchange_contract_path is missing or not a relative contract path. "
            "Restore the contract fields from the reviewed release pin"
        )
    if not isinstance(expected_sha, str) or not DIGEST.fullmatch(expected_sha):
        raise ContractError(
            "release.exchange_contract_sha256 is missing or invalid. "
            "Restore the contract fields from the reviewed release pin"
        )
    version = release_map.get("goppi_version")
    if not isinstance(version, str) or not version:
        raise ContractError("release.goppi_version is invalid")
    return contract_rel, expected_sha, version


def check_pinned_containment(pins_path: Path, eosa_copy: Path = TARGET) -> PinnedContainment:
    """Read and verify the release pins and both indexes before comparing their contents."""
    try:
        contract_rel, expected_sha, goppi_version = _parse_release_contract_pin(pins_path)
    except ContractError as error:
        return PinnedContainment([str(error)])
    actual_sha = None
    goppi_contract = eosa_contract = None
    try:
        goppi_raw = read_safe_regular_file(
            pins_path.parent, contract_rel, max_bytes=MAX_CONTRACT_BYTES
        )
    except ContractError as error:
        problems = [f"pinned Goppi contract {error}"]
    else:
        actual_sha = sha256(goppi_raw)
        if actual_sha != expected_sha:
            problems = [
                f"pinned Goppi contract {contract_rel} has {actual_sha}, "
                f"not release.exchange_contract_sha256 {expected_sha}"
            ]
        else:
            goppi_contract, problems = parse_contract_index(goppi_raw, "goppi contract.json")
    if goppi_contract is not None:
        eosa_contract, problems = _load_verified_eosa_copy(eosa_copy)
        if eosa_contract is not None:
            problems = _compare_contracts(goppi_contract, eosa_contract, eosa_copy)
    return PinnedContainment(
        problems,
        goppi_version,
        contract_rel,
        expected_sha,
        actual_sha,
        goppi_contract["contract_version"] if goppi_contract is not None else None,
        eosa_contract["contract_version"] if eosa_contract is not None else None,
    )


def pinned_containment_problems(pins_path: Path, eosa_copy: Path = TARGET) -> list[str]:
    """Read the pinned Goppi contract index named in ``pins_path`` and check containment."""
    return check_pinned_containment(pins_path, eosa_copy).problems


def contract_files(root: Path, contract_sha256: str) -> dict[str, bytes]:
    """Read the contract and each file it lists. Refuse any byte that the digest does not pin."""
    raw = read_safe_regular_file(root, CONTRACT, max_bytes=MAX_CONTRACT_BYTES)
    if sha256(raw) != contract_sha256:
        raise ContractError(f"{CONTRACT}: {sha256(raw)}, not {contract_sha256}")
    contract = cast(dict[str, Any], json.loads(raw))
    if contract.get("schema") != CONTRACT_SCHEMA:
        raise ContractError(f"{CONTRACT}: unknown schema {contract.get('schema')}")
    files = {CONTRACT: raw}
    for name, claim in cast(dict[str, dict[str, object]], contract["files"]).items():
        data = read_safe_regular_file(root, name)
        if sha256(data) != claim["sha256"] or len(data) != claim["bytes"]:
            raise ContractError(f"{name}: bytes differ from the contract")
        files[name] = data
    return files


def copy_problems(target: Path) -> list[str]:
    """List each difference between the imported copy and its pin."""
    pins = cast(dict[str, str], json.loads((target / "pins.json").read_bytes()))
    try:
        files = contract_files(target, pins["contract_sha256"])
    except ContractError as error:
        return [str(error)]
    version = json.loads(files[CONTRACT])["contract_version"]
    problems = [] if version == pins["contract_version"] else [f"contract version is {version}"]
    present = {path.relative_to(target).as_posix() for path in target.rglob("*") if path.is_file()}
    extra = sorted(present - files.keys() - OWN_FILES)
    return problems + [f"{name}: not in the contract" for name in extra]


def import_contract(
    source: Path, contract_sha256: str, source_commit: str, target: Path = TARGET
) -> None:
    """Replace the imported copy with the pinned contract files of a Goppi checkout."""
    if not DIGEST.match(contract_sha256) or not COMMIT.match(source_commit):
        raise ContractError("give a sha256:<64 hex> digest and a 40 hex character commit")
    # Every source byte is checked before the current copy changes.
    files = contract_files(source / "fixtures", contract_sha256)
    record = target / "SOURCE.md"
    text, count = SOURCE_LINE.subn(f"Source commit: `{source_commit}`", record.read_text("utf-8"))
    if count != 1:
        raise ContractError("SOURCE.md must have one source commit line")
    for child in target.iterdir():
        if child.is_dir():
            shutil.rmtree(child)
    for name, data in files.items():
        path = _member(target, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    pins = {
        "schema": PINS_SCHEMA,
        "source_commit": source_commit,
        "contract_version": json.loads(files[CONTRACT])["contract_version"],
        "contract_sha256": contract_sha256,
    }
    (target / "pins.json").write_text(json.dumps(pins, indent=2) + "\n", encoding="utf-8")
    record.write_text(text, encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, help="Goppi checkout at the source commit")
    parser.add_argument("--contract-sha256", help="digest that Goppi reports, sha256:<64 hex>")
    parser.add_argument("--source-commit", help="full Goppi commit that contains the contract")
    parser.add_argument("--check", action="store_true", help="only check the imported copy")
    args = parser.parse_args(argv)
    values = (args.source, args.contract_sha256, args.source_commit)
    if args.check == any(value is not None for value in values):
        parser.error("give --check, or give --source, --contract-sha256 and --source-commit")
    try:
        if not args.check:
            if any(value is None for value in values):
                parser.error("--source, --contract-sha256 and --source-commit go together")
            import_contract(args.source, args.contract_sha256, args.source_commit)
        problems = copy_problems(TARGET)
    except (ContractError, OSError) as error:
        problems = [str(error)]
    for problem in problems:
        print(f"exchange contract: {problem}", file=sys.stderr)
    if not problems:
        print(f"exchange contract: {sha256((TARGET / CONTRACT).read_bytes())} matches its pin")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
