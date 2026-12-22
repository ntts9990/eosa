"""CLI wiring uses a declared verifier stub; native acceptance stays separate."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any, cast

import pytest
from _repo_paths import repo_root
from drivers.goppi_trajectory_verifier_stub import verifier_response

from eosa.cli import audit_trajectory
from eosa.cli import evidence as cli_evidence
from eosa.cli.main import main
from eosa.instrument.evidence.goppi_trajectory import TrajectoryError
from eosa.instrument.ingest import goppi_trajectory as ingest
from eosa.instrument.ingest.goppi_common_statistics import project_goppi_common_input
from eosa.instrument.ingest.goppi_trajectory import audit_goppi_trajectory
from eosa.instrument.ingest.goppi_verifier import VerifierError
from eosa.instrument.ingest.schema import SchemaConfigurationError

EXCHANGE = repo_root(Path(__file__).resolve()) / "fixtures/conformance/goppi-trajectory/exchange"
V2_FIXTURE = (
    repo_root(Path(__file__).resolve())
    / "fixtures/conformance/goppi-execution-v2/paired-exchange-v2"
)
ERROR_EXIT = 2


def _v2_exchange(tmp_path: Path) -> Path:
    target = tmp_path / "exchange-v2"
    target.mkdir()
    for family in ("paired", "trajectory"):
        shutil.copytree(V2_FIXTURE / family, target / family)
    return target


class StubVerifier:
    def __init__(self) -> None:
        self.snapshots: list[Path] = []

    def verify(self, snapshot: Path) -> bytes:
        self.snapshots.append(snapshot)
        assert snapshot != EXCHANGE
        return json.dumps(verifier_response(snapshot)).encode()


def test_outcome_actions_cli_matches_python_except_verifier_source_and_keeps_default_v3(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def factory(_: Path | None) -> StubVerifier:
        return StubVerifier()

    monkeypatch.setattr(ingest, "GoppiCliVerifier", factory)
    assert (
        main(
            ["audit-trajectory", "--exchange", str(EXCHANGE), "--view", "outcome-actions", "--json"]
        )
        == 0
    )
    streams = capsys.readouterr()
    assert streams.err == ""
    cli = json.loads(streams.out)
    api = cast(
        dict[str, Any],
        audit_goppi_trajectory(EXCHANGE, verifier=StubVerifier(), view="outcome-actions"),
    )
    assert cli["trust_scope"]["verifier_source"] == "operator_configured_executable"
    assert api["trust_scope"]["verifier_source"] == "caller_supplied_python_port"
    api["trust_scope"]["verifier_source"] = "operator_configured_executable"
    assert cli == api
    assert cli["schema"] == "goppi_trajectory_outcome_actions.v3"
    assert cli["authority"]["execution_authorized"] is False
    assert cli["trust_scope"]["authenticity"] == "verifier_reported_content_digest_only"
    assert main(["audit-trajectory", "--exchange", str(EXCHANGE), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["schema"] == "goppi_trajectory_review.v3"


def test_execution_v2_cli_emits_v4_report_with_source_limits(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def factory(_: Path | None) -> StubVerifier:
        return StubVerifier()

    monkeypatch.setattr(ingest, "GoppiCliVerifier", factory)
    exchange = _v2_exchange(tmp_path)
    assert main(["audit-trajectory", "--exchange", str(exchange), "--json"]) == 0
    streams = capsys.readouterr()
    assert streams.err == ""
    result = json.loads(streams.out)
    assert result["schema"] == "goppi_trajectory_review.v4"
    assert result["trust_scope"]["verifier_report_state"] == "report_accepted"
    assert result["producer_declarations"]["builds"]["identity_assurance"] == "self_reported"
    assert result["producer_declarations"]["builds"]["independently_verified"] is False
    assert result["producer_declarations"]["split"]["commitment_recomputed"] is False
    held_out = next(stage for stage in result["stages"] if stage["stage"] == "held_out")
    assert held_out["execution_status"] == "not_run"
    assert held_out["classification"] == "not_evaluated"
    assert held_out["not_run_reason"] == "earlier_stage_partial_stop"
    assert (
        main(
            [
                "audit-trajectory",
                "--exchange",
                str(exchange),
                "--view",
                "outcome-actions",
                "--json",
            ]
        )
        == 0
    )
    action_result = json.loads(capsys.readouterr().out)
    assert action_result["schema"] == "goppi_trajectory_outcome_actions.v4"
    assert main(["capabilities", "--json"]) == 0
    commands = json.loads(capsys.readouterr().out)["commands"]
    descriptor = next(item for item in commands if item["command"] == "audit-trajectory")
    assert descriptor["profiles"][0]["output_schemas"] == ["goppi_trajectory_review.v3"]
    assert descriptor["profiles"][2]["output_schemas"] == ["goppi_trajectory_review.v3"]
    assert descriptor["profiles"][3]["output_schemas"] == ["goppi_trajectory_outcome_actions.v3"]
    assert descriptor["profiles"][4]["output_schemas"] == ["goppi_trajectory_review.v4"]
    assert descriptor["profiles"][5]["output_schemas"] == ["goppi_trajectory_outcome_actions.v4"]


def test_default_cli_does_not_require_optional_outcome_actions_contract(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    original_cli_validator = cli_evidence.packaged_validator
    original_ingest_validator = ingest.packaged_validator
    loaded: list[str] = []
    verifier = StubVerifier()

    def validator(name: str) -> Any:
        loaded.append(name)
        if name == "goppi_trajectory_outcome_actions.v3":
            raise SchemaConfigurationError("MISSING_OUTCOME_ACTIONS_CONTRACT")
        return original_cli_validator(name)

    def ingest_validator(name: str) -> Any:
        loaded.append(name)
        if name == "goppi_trajectory_outcome_actions.v3":
            raise SchemaConfigurationError("MISSING_OUTCOME_ACTIONS_CONTRACT")
        return original_ingest_validator(name)

    def factory(_: Path | None) -> StubVerifier:
        return verifier

    monkeypatch.setattr(cli_evidence, "packaged_validator", validator)
    monkeypatch.setattr(ingest, "packaged_validator", ingest_validator)
    monkeypatch.setattr(ingest, "GoppiCliVerifier", factory)
    assert main(["audit-trajectory", "--exchange", str(EXCHANGE), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["schema"] == "goppi_trajectory_review.v3"
    assert "goppi_trajectory_outcome_actions.v3" not in loaded
    assert len(verifier.snapshots) == 1

    assert (
        main(
            ["audit-trajectory", "--exchange", str(EXCHANGE), "--view", "outcome-actions", "--json"]
        )
        == ERROR_EXIT
    )
    streams = capsys.readouterr()
    assert streams.out == ""
    assert json.loads(streams.err)["code"] == "SCHEMA_CONFIGURATION_ERROR"
    assert "goppi_trajectory_outcome_actions.v3" in loaded
    assert len(verifier.snapshots) == 1


def test_entry_point_discovers_and_invokes_selected_verifier(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    stub = StubVerifier()
    choices: list[Path | None] = []

    def factory(path: Path | None) -> StubVerifier:
        choices.append(path)
        return stub

    monkeypatch.setattr(ingest, "GoppiCliVerifier", factory)
    assert main(["audit-trajectory", "--exchange", str(EXCHANGE), "--json"]) == 0
    streams = capsys.readouterr()
    assert streams.err == ""
    result: dict[str, Any] = json.loads(streams.out)
    assert result["schema"] == audit_trajectory.RESULT_SCHEMA
    assert result["trust_scope"]["verifier_report_state"] == "report_accepted"
    assert result["trust_scope"]["verifier_source"] == "operator_configured_executable"
    assert result["trust_scope"]["verifier_identity_verified"] is False
    assert result["authority"]["execution_authorized"] is False
    assert choices == [None] and len(stub.snapshots) == 1
    assert not stub.snapshots[0].exists()
    assert main(["capabilities", "--json"]) == 0
    commands = json.loads(capsys.readouterr().out)["commands"]
    descriptor = next(item for item in commands if item["command"] == "audit-trajectory")
    assert descriptor["profiles"][0]["output_schemas"] == [audit_trajectory.RESULT_SCHEMA]


def test_explicit_executable_and_refusal_do_not_become_success(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    selected = tmp_path / "trusted verifier"

    def refusal(path: Path | None) -> StubVerifier:
        assert path == selected
        raise VerifierError("INVALID_INPUT", "GOPPI_VERIFIER_REFUSED")

    monkeypatch.setattr(ingest, "GoppiCliVerifier", refusal)
    assert (
        main(
            [
                "audit-trajectory",
                "--exchange",
                str(EXCHANGE),
                "--goppi-executable",
                str(selected),
                "--json",
            ]
        )
        == ERROR_EXIT
    )
    streams = capsys.readouterr()
    assert streams.out == "" and str(tmp_path) not in streams.err
    assert json.loads(streams.err)["reason"] == "GOPPI_VERIFIER_REFUSED"


def test_unknown_version_option_is_not_silently_accepted(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def forbidden(path: Path | None) -> StubVerifier:
        pytest.fail("invalid invocation must not construct a verifier")

    monkeypatch.setattr(ingest, "GoppiCliVerifier", forbidden)
    assert (
        main(
            [
                "audit-trajectory",
                "--exchange",
                str(EXCHANGE),
                "--version",
                "999",
                "--json",
            ]
        )
        == ERROR_EXIT
    )
    streams = capsys.readouterr()
    assert streams.out == ""
    assert json.loads(streams.err)["code"] == "USAGE_ERROR"


@pytest.mark.parametrize("layout", ["bare_paired", "missing_companion", "extra_entry"])
def test_incomplete_handoff_has_actionable_error_without_verification(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], layout: str
) -> None:
    import shutil

    exchange = Path(shutil.copytree(EXCHANGE, tmp_path / "exchange"))
    selected = exchange
    if layout == "bare_paired":
        selected = exchange / "paired"
    elif layout == "missing_companion":
        shutil.rmtree(exchange / "trajectory")
    else:
        (exchange / "extra").write_text("private")
    stub = StubVerifier()

    def selected_verifier(path: Path | None) -> StubVerifier:
        return stub

    monkeypatch.setattr(ingest, "GoppiCliVerifier", selected_verifier)
    assert main(["audit-trajectory", "--exchange", str(selected), "--json"]) == ERROR_EXIT
    streams = capsys.readouterr()
    assert streams.out == ""
    error = json.loads(streams.err)
    assert error["code"] == "INVALID_INPUT"
    assert error["reason"] == "TRAJECTORY_COMPLETE_HANDOFF_REQUIRED"
    assert error["location"] == "/exchange"
    assert error["next_action"] == "CORRECT_INPUT"
    assert str(tmp_path) not in streams.err
    assert stub.snapshots == []


def test_execution_v2_cli_projects_neutral_provider_and_model_without_claiming_auth(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def factory(_: Path | None) -> StubVerifier:
        return StubVerifier()

    monkeypatch.setattr(ingest, "GoppiCliVerifier", factory)
    exchange = _v2_exchange(tmp_path)
    execution_path = exchange / "paired/execution.json"
    execution = json.loads(execution_path.read_bytes())
    execution["source"]["runner_declaration"].update(
        provider="example-provider",
        model="example-model-1",
    )
    execution_path.write_text(json.dumps(execution), encoding="utf-8")
    trajectory_path = exchange / "trajectory/trajectory.json"
    trajectory = json.loads(trajectory_path.read_bytes())
    for unit in trajectory["units"]:
        if unit["context"] is not None:
            unit["context"]["runner_model"] = "example-model-1"
    trajectory_path.write_text(json.dumps(trajectory), encoding="utf-8")

    for extra_args, expected_schema in (
        ([], "goppi_trajectory_review.v4"),
        (["--view", "outcome-actions"], "goppi_trajectory_outcome_actions.v4"),
    ):
        assert (
            main(["audit-trajectory", "--exchange", str(exchange), *extra_args, "--json"]) == 0
        )
        streams = capsys.readouterr()
        assert streams.err == ""
        result = json.loads(streams.out)
        assert result["schema"] == expected_schema
        assert result["runner"]["models"] == [
            {"runner_model": "example-model-1", "paired_rows": 48}
        ]
        assert result["producer_declarations"]["runner"]["provider"] == "example-provider"
        assert result["producer_declarations"]["runner"]["model"] == "example-model-1"
        assert result["producer_declarations"]["runner"]["identity_assurance"] == "declared"
        assert result["producer_declarations"]["runner"]["independently_verified"] is False
        assert result["authority"]["execution_authorized"] is False
        assert result["authority"]["merge_authorized"] is False
        assert result["trust_scope"]["source_authentication_independently_verified"] is False


@pytest.mark.parametrize("guessable", [True, False])
@pytest.mark.parametrize(
    "origin", ["csprng_generated", "synthetic_fixture_fixed", "human_supplied"]
)
def test_v2_readers_agree_on_the_split_salt_limitation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    origin: str,
    guessable: bool,
) -> None:
    def factory(_: Path | None) -> StubVerifier:
        return StubVerifier()

    monkeypatch.setattr(ingest, "GoppiCliVerifier", factory)
    exchange = _v2_exchange(tmp_path)
    path = exchange / "paired/execution.json"
    execution = json.loads(path.read_bytes())
    limitations = ["split_salt_guessable"] if guessable else []
    execution["source"]["split_salt"] = {"origin": origin, "limitations": limitations}
    path.write_text(json.dumps(execution), encoding="utf-8")
    accepted = guessable != (origin == "csprng_generated")

    audit = ["audit-trajectory", "--exchange", str(exchange)]
    for view in ("review", "outcome-actions"):
        for output in ([], ["--json"]):
            assert main([*audit, "--view", view, *output]) == (0 if accepted else ERROR_EXIT)
            streams = capsys.readouterr()
            if accepted:
                # The default output is one heading line and then the same report.
                split = json.loads(streams.out[streams.out.index("{") :])[
                    "producer_declarations"
                ]["split"]
                assert (split["salt_origin"], split["limitations"]) == (origin, limitations)
            else:
                assert streams.out == ""
                assert "TRAJECTORY_BINDING_MISMATCH" in streams.err

    root = tmp_path / "records"
    root.mkdir(mode=0o700)
    record = ["--root", str(root), "--id", "salt", "--json"]
    assert main(["records", "audit-trajectory", "--exchange", str(exchange), *record]) == (
        0 if accepted else ERROR_EXIT
    )
    capsys.readouterr()
    assert main(["records", "read-trajectory", *record]) == 0
    analysis = json.loads(capsys.readouterr().out)["analysis"]
    assert analysis["state"] == ("result" if accepted else "error")
    if accepted:
        split = analysis["report"]["producer_declarations"]["split"]
        assert (split["salt_origin"], split["limitations"]) == (origin, limitations)

    def project() -> dict[str, object]:
        return project_goppi_common_input(
            exchange, stage="same_batch", split="explore", goppi_executable=None
        )[0]

    if accepted:
        assert project()["schema"] == "goppi_eosa.paired_binary_common_input.v1"
    else:
        with pytest.raises(TrajectoryError, match="TRAJECTORY_BINDING_MISMATCH"):
            project()
