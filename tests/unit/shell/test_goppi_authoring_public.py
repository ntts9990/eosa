"""Public authoring evidence never supplies private draft or approval authority."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any, cast

import pytest
from _repo_paths import repo_root
from eosa_core.canonical import digest_bytes

from eosa.cli.main import main
from eosa.instrument.evidence.goppi_identity import goppi_canonical_bytes, length_prefixed_digest
from eosa.instrument.ingest import goppi_authoring
from eosa.instrument.ingest.goppi_authoring import AuthoringInputError, audit_authoring_exchange

FIXTURE = repo_root(Path(__file__).resolve()) / "fixtures/conformance/goppi-authoring-public-v1"


class StubVerifier:
    def __init__(self, *, wrong_manifest: bool = False) -> None:
        self.calls = 0
        self.wrong_manifest = wrong_manifest

    def verify(self, snapshot: Path) -> bytes:
        self.calls += 1
        manifest = json.loads((snapshot / "manifest.json").read_bytes())
        data = {
            "schema": "goppi.evalset_authoring_exchange_verify_result.v1",
            "action": "evalset_verify_authoring_exchange",
            "state": manifest["state"],
            "draft_digest": manifest["draft_digest"],
            "approval_receipt_digest": manifest["approval_receipt_digest"],
            "generation_digest": manifest["generation_digest"],
            "manifest_digest": (
                "sha256:" + "0" * 64 if self.wrong_manifest else manifest["content_digest"]
            ),
            "integrity_scope": "self_consistent_content_closure",
            "authenticity": "content_digest_only",
            "private_draft_digest_independently_recomputed": False,
            "profile_criteria_sealed": False,
            "independent_provenance_established": False,
            "next_command": None,
        }
        return json.dumps(
            {
                "schema": "goppi.command_result.v1",
                "command": "evalset",
                "status": "success",
                "code": "COMMAND_COMPLETED",
                "exit_code": 0,
                "data": data,
                "human_review": "required",
                "merge_authorized": False,
                "revert_authorized": False,
                "content_digest": "sha256:" + "0" * 64,
            }
        ).encode()


def _stub_factory(executable: Path | None, *, command: tuple[str, str]) -> StubVerifier:
    del executable
    assert command == ("evalset", "verify-authoring-exchange")
    return StubVerifier()


def _tag(document: dict[str, Any], domain: str) -> None:
    payload = {key: value for key, value in document.items() if key != "content_digest"}
    document["content_digest"] = length_prefixed_digest(
        (domain, goppi_canonical_bytes(payload).decode())
    )


def _reseal_with_view(exchange: Path, view: dict[str, Any]) -> None:
    view_raw = goppi_canonical_bytes(view) + b"\n"
    (exchange / "authoring-view.json").write_bytes(view_raw)
    draft_path = exchange / "draft-binding.json"
    draft = json.loads(draft_path.read_bytes())
    draft["authoring_view_sha256"] = digest_bytes(view_raw)
    _tag(draft, "goppi:evalset-authoring-public-draft:v1")
    draft_path.write_bytes(goppi_canonical_bytes(draft) + b"\n")
    _reseal_manifest(exchange)


def _reseal_manifest(exchange: Path) -> None:
    manifest_path = exchange / "manifest.json"
    manifest = json.loads(manifest_path.read_bytes())
    manifest["members"] = {
        path.name: {"sha256": digest_bytes(path.read_bytes()), "byte_length": path.stat().st_size}
        for path in exchange.iterdir()
        if path.name != "manifest.json"
    }
    _tag(manifest, "goppi:evalset-authoring-exchange:v1")
    manifest_path.write_bytes(goppi_canonical_bytes(manifest) + b"\n")


@pytest.mark.parametrize(
    ("case", "state"),
    [("approved", "evalset_approved"), ("pending", "draft_pending_review")],
)
def test_public_exchange_preserves_source_state(case: str, state: str) -> None:
    verifier = StubVerifier()
    report = cast(dict[str, Any], audit_authoring_exchange(FIXTURE / case, verifier=verifier))
    assert report["schema"] == "goppi_authoring_review.v1"
    assert report["state"] == state
    assert (report["approval"] is not None) == (state == "evalset_approved")
    assert report["generation"]["model"]
    assert report["trust_scope"]["private_draft_digest_independently_recomputed"] is False
    assert report["trust_scope"]["profile_criteria_sealed"] is False
    assert verifier.calls == 1


@pytest.mark.parametrize("case", ["missing", "tampered", "cross-mismatch"])
def test_public_refusal_vectors_do_not_reach_verifier(case: str) -> None:
    verifier = StubVerifier()
    with pytest.raises(AuthoringInputError):
        audit_authoring_exchange(FIXTURE / case, verifier=verifier)
    assert verifier.calls == 0


def test_private_raw_draft_file_is_refused_before_verifier(tmp_path: Path) -> None:
    exchange = shutil.copytree(FIXTURE / "approved", tmp_path / "exchange")
    (exchange / "evalset-draft.json").write_text('{"private":"sentinel"}\n')
    verifier = StubVerifier()
    with pytest.raises(AuthoringInputError):
        audit_authoring_exchange(exchange, verifier=verifier)
    assert verifier.calls == 0


def test_public_view_with_split_salt_is_refused_before_verifier(tmp_path: Path) -> None:
    exchange = shutil.copytree(FIXTURE / "approved", tmp_path / "exchange")
    view_path = exchange / "authoring-view.json"
    view = json.loads(view_path.read_bytes())
    view["split_policy"] = {"salt": "private-sentinel"}
    _reseal_with_view(exchange, view)
    verifier = StubVerifier()
    with pytest.raises(AuthoringInputError) as caught:
        audit_authoring_exchange(exchange, verifier=verifier)
    assert caught.value.reason == "AUTHORING_SHAPE_INVALID"
    assert verifier.calls == 0


def test_public_timeout_above_ten_million_remains_valid(tmp_path: Path) -> None:
    exchange = shutil.copytree(FIXTURE / "pending", tmp_path / "exchange")
    view = json.loads((exchange / "authoring-view.json").read_bytes())
    view["cases"][0]["budget"]["timeout_ms"] = 10_000_001
    _reseal_with_view(exchange, view)
    report = cast(dict[str, Any], audit_authoring_exchange(exchange, verifier=StubVerifier()))
    assert report["state"] == "draft_pending_review"


def test_public_case_roster_above_ten_thousand_remains_valid(tmp_path: Path) -> None:
    exchange = shutil.copytree(FIXTURE / "pending", tmp_path / "exchange")
    path = exchange / "draft-binding.json"
    draft = json.loads(path.read_bytes())
    draft["case_ids"].extend(f"extra-{index}" for index in range(10_001))
    expected_count = len(draft["case_ids"])
    _tag(draft, "goppi:evalset-authoring-public-draft:v1")
    path.write_bytes(goppi_canonical_bytes(draft) + b"\n")
    _reseal_manifest(exchange)
    report = cast(dict[str, Any], audit_authoring_exchange(exchange, verifier=StubVerifier()))
    assert len(report["public_draft"]["case_ids"]) == expected_count


def test_non_nfc_public_text_matches_producer_and_survives_cli(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    exchange = shutil.copytree(FIXTURE / "pending", tmp_path / "exchange")
    path = exchange / "draft-binding.json"
    draft = json.loads(path.read_bytes())
    draft["evalset_id"] = "Cafe\u0301"
    _tag(draft, "goppi:evalset-authoring-public-draft:v1")
    path.write_bytes(goppi_canonical_bytes(draft) + b"\n")
    _reseal_manifest(exchange)
    report = cast(dict[str, Any], audit_authoring_exchange(exchange, verifier=StubVerifier()))
    assert report["public_draft"]["evalset_id"] == "Cafe\u0301"
    monkeypatch.setattr(goppi_authoring, "GoppiCliVerifier", _stub_factory)
    assert main(["audit-authoring", "--exchange", str(exchange), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["public_draft"]["evalset_id"] == "Cafe\u0301"


def test_verifier_report_must_bind_manifest() -> None:
    with pytest.raises(AuthoringInputError) as caught:
        audit_authoring_exchange(FIXTURE / "approved", verifier=StubVerifier(wrong_manifest=True))
    assert caught.value.code == "INPUT_BINDING_MISMATCH"


def test_cli_pending_state_and_capability(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(goppi_authoring, "GoppiCliVerifier", _stub_factory)
    assert main(["audit-authoring", "--exchange", str(FIXTURE / "pending"), "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["state"] == "draft_pending_review"
    assert report["approval"] is None
    assert report["next_actions"] == ["obtain_human_evalset_review"]
    assert main(["capabilities", "--json"]) == 0
    commands = json.loads(capsys.readouterr().out)["commands"]
    selected = next(item for item in commands if item["command"] == "audit-authoring")
    assert selected["profiles"][0]["output_schemas"] == ["goppi_authoring_review.v1"]
