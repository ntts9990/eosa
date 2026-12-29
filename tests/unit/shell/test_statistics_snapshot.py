"""Old records give the same bytes as before the comparison question had a command."""

from __future__ import annotations

import functools
import hashlib
import json
import platform
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
from _repo_paths import repo_root
from _statistics_snapshot import SCENARIOS, record, versions
from jsonschema import Draft202012Validator

from eosa.cli.statistics_comparison_text import GATE_SENTENCE
from eosa.instrument.evidence.statistics_synthesis import RULE_BY_STATED_SCHEMA

ROOT = repo_root(Path(__file__).resolve())
FOLDER = ROOT / "tests/fixtures/statistics-before-comparison-question"
# Each version that a present command can write for the old records.
VERSIONS = {
    *(f"goppi_eosa.paired_binary_common_report.v{n}" for n in (1, 2, 3)),
    "rare_violation_upper.v1",
    *(f"statistics_ledger.v{n}" for n in (1, 2, 3, 4, 6, 7)),
    *(f"statistics_synthesis.v{n}" for n in range(1, 6)),
    "paired_missingness_bounds.v1", "judge_validity_known_label.v1",
}
POLICIES = {f"statistics_synthesis_policy.v{n}" for n in (1, 2)}
# Retired grouped v1 contracts removed under COMPARISON_QUESTION_V1.md; v2/v4 syntheses and v6
# ledger dropped their retired grouped-v1 codes/enums.
RETIRED_CONTRACTS = {
    "paired_binary_cluster_result.v1",
    "paired_binary_cluster_result.v2",
    "paired_binary_cluster_report.v1",
    "paired_binary_cluster_report.v2",
    "rare_violation_upper.v2",
    "statistics_ledger.v6",
    "statistics_synthesis.v2",
    "statistics_synthesis.v4",
}


# The computer that made the files. On another one, the last digit of a calculated limit can be
# different, and then each digest of a file with this limit is different too.
SAME_COMPUTER = (platform.system(), platform.machine()) == ("Darwin", "arm64")


# The refusal of an unknown result lists the results that are read. The new ones are at the end.
NEW_RESULTS = "".join(f',"{name}"' for name in RULE_BY_STATED_SCHEMA)
# These were in the accepted-result list before grouped v1 and unreleased drafts were retired.
REMOVED_RESULTS = (
    ',"paired_binary_cluster_report.v1","rare_violation_upper.v2"',
    ',"paired_binary_cluster_report.v2","rare_violation_upper.v3","rare_violation_upper.v4"',
)


# Each view of version 1 of the policy names its rule. The snapshot is from before this line.
GATE_LINE = re.compile(rf"(?m)^.*{re.escape(GATE_SENTENCE)}.*\n")


def _comparable(text: str) -> str:
    if SAME_COMPUTER:
        return text
    text = re.sub(r"[0-9a-f]{64}", "digest", text)
    return re.sub(r"\d+\.\d{12,}", lambda found: f"{float(found[0]):.10g}", text)


def _saved(name: str) -> list[dict[str, Any]]:
    return json.loads((FOLDER / f"{name}.json").read_text(encoding="utf-8"))


@pytest.fixture(name="quick_contracts", autouse=True)
def _quick_contracts(  # pyright: ignore[reportUnusedFunction]
    monkeypatch: pytest.MonkeyPatch
) -> None:
    """The commands check their own contracts again at each start. Once is enough here."""
    check = Draft202012Validator.check_schema

    @functools.cache
    def checked(text: str) -> None:
        check(json.loads(text))

    def once(schema: Mapping[str, Any], *_: object, **__: object) -> None:
        checked(json.dumps(schema, sort_keys=True))

    monkeypatch.setattr(Draft202012Validator, "check_schema", once)


@pytest.mark.parametrize("name", SCENARIOS)
def test_each_command_gives_the_saved_bytes(name: str, tmp_path: Path) -> None:
    saved = _saved(name)
    made = record(name, tmp_path / name)
    assert [step["argv"] for step in made] == [step["argv"] for step in saved]
    for new, old in zip(made, saved, strict=True):
        name_of_step = " ".join(old["argv"])
        assert new["exit"] == old["exit"], name_of_step
        for stream in ("stdout", "stderr"):
            shown = GATE_LINE.sub("", new[stream].replace(NEW_RESULTS, ""))
            expected = old[stream]
            for removed in REMOVED_RESULTS:
                expected = expected.replace(removed, "")
            assert _comparable(shown) == _comparable(expected), name_of_step


def test_the_snapshot_has_each_version_and_no_other_file() -> None:
    found = set[str]().union(*(versions(_saved(name)) for name in SCENARIOS))
    assert found >= VERSIONS
    assert {path.stem for path in FOLDER.glob("*.json")} == {*SCENARIOS, "contracts"}


def test_no_old_contract_changed() -> None:
    listed = json.loads((FOLDER / "contracts.json").read_text(encoding="utf-8"))
    assert listed.keys() >= VERSIONS | POLICIES
    for name, digest in listed.items():
        if name in RETIRED_CONTRACTS:
            continue
        for folder in ("contracts", "src/eosa/_contracts"):
            raw = (ROOT / folder / f"{name}.schema.json").read_bytes()
            assert hashlib.sha256(raw).hexdigest() == digest, f"{folder}: {name}"
