"""Pin the shared method bytes and validate installed-resource source contracts."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path
from typing import Any, cast

import pytest
from _repo_paths import repo_root

from eosa.cli.evidence import EvidenceError
from eosa.cli.local_json import validate
from eosa.instrument.evidence.common_paired import evaluate_common_paired
from eosa.instrument.ingest.schema import packaged_validator
from scripts.build_common_statistics_report_contract import (
    build,
    build_grouped_report,
    build_mc_ledger,
    build_mc_result,
    build_outcome_contracts,
)
from scripts.build_external_paired_contracts import build_ledger as build_external_ledger
from scripts.build_external_paired_contracts import build_report as build_external_report
from scripts.build_statistics_blanks_contracts import build_contracts as build_blanks_contracts

ROOT = repo_root(Path(__file__).resolve())
FIXTURES = ROOT / "fixtures/conformance/statistics-common-v1"
PINNED_DOC_SHA = "3f175be1a20fe893b38ef4440b081544d347e819ea6ccb35231d85e82e462a9e"
PINNED_REASONS_DOC_SHA = "6825d4e8b05a60d8bec18cd4095f288264e8a40cc4ce8658f829fb0858cc5f54"
PINNED_FIXTURES = {
    "12": "b6339b80629d8aa98432aa1e8db3c7393a337d2a401624ddae237cc2f8daf88b",
    "13": "7418a8ddee829616007a14520bb17f05a58b869bacb7248591df3d2fa2be8c94",
    "missing": "789ee98da45bf4323aacad0a4fd7e73eb77c9dc414650eed46009a2b1b8ac813",
    "endpoint": "26fd206dcd45865508caa3cca51d3e1120b3fba2b1037aa527f7b81515bd5939",
    "zeros": "5230fbd14969111627435364158a525dd043670b6b43df8bafd4291677cbbcff",
    "one-case": "f758bcb5dd65cfb8363ba45e82a7430a9a090eb0220e403f7561029b3673de46",
    "threshold-equal": "fe9b5b4c4281f6ad43307e97ca6c81175fdc99ec54b32994bf98ebe3313fa5c9",
    "threshold-below": "a439110bc2604dbb7f67580866decf5e348cdf6c03a76d46a34bcfbecd67d51d",
    "negative": "1824e4c8811fb6f43fae3a0dcb9b6d30a9f30ddf6a749811100602e5b10d43a1",
    "mc-threshold": "83fb618617f455ac260f59fb27bad26193af88b65af17411464a8df57be0e345",
    "invalid": "f342b8630288350a80e94d7b9bead1a935442510073a6e2bd0a91d151783485a",
    "unasserted": "c4cdb40c6804b62c96f84f04551a8925006f4df867dec1560c09b4babd314441",
}


def test_shared_spec_bytes_are_pinned() -> None:
    path = ROOT / "docs/contract/STATISTICS_COMMON_POLICY_V1.md"
    assert hashlib.sha256(path.read_bytes()).hexdigest() == PINNED_DOC_SHA


def test_shared_reasons_supplement_bytes_are_pinned() -> None:
    path = ROOT / "docs/contract/STATISTICS_COMMON_REASONS_V3.md"
    assert hashlib.sha256(path.read_bytes()).hexdigest() == PINNED_REASONS_DOC_SHA


@pytest.mark.parametrize("name,expected", PINNED_FIXTURES.items())
def test_shared_fixture_bytes_are_pinned(name: str, expected: str) -> None:
    path = FIXTURES / f"common-{name}-v1.json"
    assert hashlib.sha256(path.read_bytes()).hexdigest() == expected


def test_report_contract_embeds_the_authored_result_contract() -> None:
    path = ROOT / "contracts/goppi_eosa.paired_binary_common_report.v1.schema.json"
    assert json.loads(path.read_text()) == build()


def test_resolution_contracts_match_composed_documents() -> None:
    for stem, document in (
        ("goppi_eosa.paired_binary_common_report.v2", build(mc=True)),
        ("goppi_eosa.paired_binary_common_result.v2", build_mc_result()),
        ("statistics_ledger.v2", build_mc_ledger()),
    ):
        path = ROOT / "contracts" / f"{stem}.schema.json"
        assert json.loads(path.read_text()) == document


def test_outcome_contracts_match_composed_documents() -> None:
    for stem, document in build_outcome_contracts().items():
        path = ROOT / "contracts" / f"{stem}.schema.json"
        assert json.loads(path.read_text()) == document


def test_blanks_contracts_match_composed_documents() -> None:
    documents = build_blanks_contracts()
    assert list(documents) == ["evidence_error.v3"]
    for stem, document in documents.items():
        path = ROOT / "contracts" / f"{stem}.schema.json"
        assert json.loads(path.read_text()) == document


def test_v1_contract_bytes_are_pinned() -> None:
    for stem, digest in (
        (
            "goppi_eosa.paired_binary_common_result.v1",
            "a5dc696454b729a1cea46ccd2eb859227db5a9663c6ce34f67ad747656d8df86",
        ),
        (
            "goppi_eosa.paired_binary_common_report.v1",
            "c60206995cd9e6cc27aab4aa08c6d2d057c853bbf662d5e335e71d48ca444cfa",
        ),
        (
            "statistics_ledger.v1",
            "8907dbbe0c21971c4aaa9d26d668d02eef76965f34b180f0595478c13e6c5064",
        ),
    ):
        path = ROOT / "contracts" / f"{stem}.schema.json"
        assert hashlib.sha256(path.read_bytes()).hexdigest() == digest


def test_grouped_report_embeds_the_authored_result_contract() -> None:
    path = ROOT / "contracts/paired_binary_cluster_report.v1.schema.json"
    assert json.loads(path.read_text()) == build_grouped_report()


def test_external_paired_contracts_embed_the_owned_report_and_statistic() -> None:
    for kind, document in (
        ("report", build_external_report()), ("ledger", build_external_ledger()),
    ):
        path = ROOT / "contracts" / f"eosa.statistics_paired_external_{kind}.v1.schema.json"
        assert json.loads(path.read_text()) == document


def test_documented_matrix_replay_runs_from_this_repository() -> None:
    completed = subprocess.run(
        [sys.executable, "scripts/verify-statistics-fixture-matrices.py"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    assert "common-13-v1.json: matrix verified" in completed.stdout
    assert (ROOT / "scripts/statistics-r-reference.R").is_file()


@pytest.mark.parametrize(
    "name",
    (
        "12",
        "13",
        "missing",
        "endpoint",
        "zeros",
        "one-case",
        "threshold-equal",
        "threshold-below",
        "negative",
    ),
)
def test_shared_fixture_documents_and_result_meet_packaged_schemas(name: str) -> None:
    fixture = cast(dict[str, Any], json.loads((FIXTURES / f"common-{name}-v1.json").read_text()))
    validate(
        packaged_validator("goppi_eosa.paired_binary_common_input.v1"),
        fixture["input"],
        EvidenceError,
        "INVALID_INPUT",
    )
    validate(
        packaged_validator("goppi_eosa.paired_binary_common_policy.v1"),
        fixture["policy"],
        EvidenceError,
        "INVALID_INPUT",
    )
    result = evaluate_common_paired(fixture["input"], fixture["policy"])
    validate(
        packaged_validator("goppi_eosa.paired_binary_common_result.v1"),
        result,
        EvidenceError,
        "INVALID_INPUT",
    )
    assert result == fixture["expected"]
