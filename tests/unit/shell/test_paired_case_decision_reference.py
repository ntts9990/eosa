"""Run the reference script of the paired case rule on a part of the committed samples.

The complete run of the script needs about 20 minutes of processor time. So this file
calculates the small tables, the small samples, and all outcome samples again, and
compares them with the committed file. The script does not import eosa.
"""

from __future__ import annotations

import importlib.util
import json
from decimal import Decimal
from pathlib import Path
from types import ModuleType
from typing import Any, cast

import pytest
from _repo_paths import repo_root

ROOT = repo_root(Path(__file__).resolve())
FILE = ROOT / "fixtures/conformance/paired-case-decision-v1/samples.json"
DOCUMENT = cast(dict[str, Any], json.loads(FILE.read_text()))
TABLES = {
    (row["planned_cases"], row["threshold"]): row
    for row in cast(list[dict[str, Any]], DOCUMENT["tables"])
}
THRESHOLDS = ("0.05", "0.1", "0", "-0.05")
# Each table up to this size, and some larger ones.
EACH_SIZE = 24
LARGER = ((30, "0.05"), (40, "0.1"), (50, "0.05"), (60, "0"), (60, "-0.05"))
SAMPLE_SIZE = 12
PLANNING_SIZES = (5, 12, 20)
KEYS = [(cases, text) for text in THRESHOLDS for cases in range(1, EACH_SIZE + 1)] + list(LARGER)


def _load() -> ModuleType:
    path = ROOT / DOCUMENT["reference"]["script"]
    spec = importlib.util.spec_from_file_location("paired_case_decision_reference", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def reference() -> ModuleType:
    return _load()


def _named(member: str) -> dict[str, dict[str, Any]]:
    return {row["name"]: row for row in cast(list[dict[str, Any]], DOCUMENT[member])}


def test_the_reference_does_not_import_eosa() -> None:
    text = (ROOT / DOCUMENT["reference"]["script"]).read_text()
    assert "eosa" not in [
        word
        for line in text.splitlines()
        if line.startswith(("import ", "from "))
        for word in line.replace(".", " ").split()
    ]


def test_the_reference_names_the_rule_of_the_committed_file(reference: ModuleType) -> None:
    assert DOCUMENT["method"] == reference.METHOD
    assert DOCUMENT["tolerance"]["absolute"] == reference.TOLERANCE
    assert {row["schema"] for row in TABLES.values()} == {reference.TABLE_SCHEMA}
    assert {row["stage"] for row in TABLES.values()} == {reference.STAGE}
    assert {row["alpha"] for row in TABLES.values()} == {reference.ERROR}
    assert DOCUMENT["refused"] == reference._refused()
    assert DOCUMENT["reference"]["method"] == reference._method()
    assert "draft" not in DOCUMENT


@pytest.mark.parametrize("key", KEYS, ids=[f"{cases}-at-{text}" for cases, text in KEYS])
def test_the_reference_gives_the_committed_table(
    reference: ModuleType, key: tuple[int, str]
) -> None:
    cases, text = key
    table = reference._table_entry(key)["smallest_improved"]
    record = reference.table_record(cases, Decimal(text), Decimal(reference.ERROR), table)
    assert record == TABLES[key]


def test_the_reference_gives_the_committed_small_samples(reference: ModuleType) -> None:
    committed = _named("samples")
    sources = [*reference._special(), *reference._levels(), *reference._limits()]
    small = [sample for sample in sources if sample[2]["cases"] <= SAMPLE_SIZE]
    assert len(small) >= 2 * SAMPLE_SIZE
    assert {sample[0] for sample in sources} <= set(committed)
    for sample in small:
        assert reference._sample_entry(sample) == committed[sample[0]], sample[0]


def test_the_reference_gives_the_committed_outcome_samples(reference: ModuleType) -> None:
    committed = _named("outcome_samples")
    outcomes = list(reference._outcomes())
    assert [sample[0] for sample in outcomes] == list(committed)
    for sample in outcomes:
        assert reference._outcome_entry(sample) == committed[sample[0]], sample[0]


def test_the_reference_gives_the_committed_planning_numbers(
    reference: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    committed = _named("planning")
    monkeypatch.setattr(reference, "PLANNING_SIZES", PLANNING_SIZES)
    tables = {
        (cases, "0.05"): reference._table_entry((cases, "0.05"))["smallest_improved"]
        for cases in PLANNING_SIZES
    }
    entries = reference._planning(tables)
    assert len(entries) == len(PLANNING_SIZES) * 3
    for entry in entries:
        assert entry == committed[entry["name"]], entry["name"]
