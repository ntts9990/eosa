"""statistics-ledger: wrap existing statistics results and synthesize one conclusion."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

import pytest
from _gate_option import GATE
from _repo_paths import repo_root
from eosa_core.canonical import content_digest
from jsonschema import Draft202012Validator
from test_cli_statistics_design import report_from_ledger

from eosa.cli.evidence import EvidenceError
from eosa.cli.local_json import validate
from eosa.cli.main import main
from eosa.cli.statistics_summary import REASON_TEXT
from eosa.instrument.evidence.statistics_selection import parse_declaration
from eosa.instrument.evidence.statistics_synthesis import (
    REJECT_REASONS,
    REVIEW_REASONS,
    StatisticsLedgerError,
    SuppliedResult,
    build_ledger,
    check_ledger,
)
from eosa.instrument.ingest.schema import packaged_validator

ROOT = repo_root(Path(__file__).resolve())
FIXTURES = ROOT / "fixtures/conformance/statistics-common-v1"
EXAMPLES = ROOT / "fixtures/examples/statistics"
ERROR_EXIT = 2
# stdout bytes of the existing commands on the example files, produced by origin/main
# before the ledger existed. The ledger wraps these results and must not change them.
EXISTING_OUTPUT_SHA256 = {
    "paired": "5d32eac2b83d81fc636da32f12c320099904af2e388bc4d7538c35a2654d0203",
    "bounds": "6ddb942c3f31bf2bb6c0a1b382778084c0b3c142294280c616125f09d2f65ef5",
    "rare": "0e948f89163167c69c4654e4aa0fb52da52fb73275e902a998c477c52db0e62d",
    "paired-missing": "c5af4a1a7ffdc754219409c51619b961494aead9a33ef9fe2a07b99ede4ac0b3",
}
Runner = Callable[[list[str]], tuple[int, str, str]]


@pytest.fixture
def run(capsys: pytest.CaptureFixture[str]) -> Runner:
    def _run(argv: list[str]) -> tuple[int, str, str]:
        code = main(argv)
        streams = capsys.readouterr()
        return code, streams.out, streams.err

    return _run


def _write(path: Path, document: object) -> Path:
    path.write_text(json.dumps(document))
    return path


def _declaration(tmp_path: Path, **counts: int) -> Path:
    document = json.loads((EXAMPLES / "selection-input.json").read_text())
    document["goals"] = ["compare_versions", "violation_rate"]
    document["counts"].update(counts)
    return _write(tmp_path / "declaration.json", document)


def _regressed_input(tmp_path: Path) -> Path:
    """Twelve complete synthetic cases: the baseline passes and the candidate fails."""
    document = json.loads((FIXTURES / "common-12-v1.json").read_text())["input"]
    for case in document["cases"]:
        case["baseline"] = {"status": "observed", "value": 1}
        case["candidate"] = {"status": "observed", "value": 0}
    return _write(tmp_path / "regressed-input.json", document)


def _results(run: Runner, tmp_path: Path, input_path: Path, name: str) -> list[Path]:
    """Run each existing command on its own and keep its stdout as one result file."""
    policy = _write(
        tmp_path / "paired-policy.json",
        json.loads((FIXTURES / "common-12-v1.json").read_text())["policy"],
    )
    commands = {
        "paired": ["statistics-paired", "--input", str(input_path), "--policy", str(policy)],
        "bounds": ["statistics-bounds", "--input", str(input_path)],
        "rare": [
            "statistics-rare",
            "--input",
            str(input_path),
            "--policy",
            str(EXAMPLES / "rare-violation-policy.json"),
        ],
    }
    paths: list[Path] = []
    for method, argv in commands.items():
        code, out, err = run([*argv, "--json"])
        assert (code, err) == (0, "")
        path = tmp_path / f"{name}-{method}.json"
        path.write_text(out)
        paths.append(path)
    return paths


def _ledger(run: Runner, tmp_path: Path, declaration: Path, results: list[Path]) -> Path:
    argv = ["statistics-ledger", "--declaration", str(declaration)]
    for path in results:
        argv += ["--result", str(path)]
    code, out, err = run([*argv, "--json"])
    assert (code, err) == (0, ""), err
    ledger = cast(dict[str, Any], json.loads(out))
    validate(packaged_validator(ledger["schema"]), ledger, EvidenceError, "INVALID_INPUT")
    path = tmp_path / "ledger.json"
    path.write_text(out)
    return path


def _policy(tmp_path: Path, margin: float | None, limit: int | None) -> Path:
    return _write(
        tmp_path / "synthesis-policy.json",
        {
            "schema": "statistics_synthesis_policy.v1",
            "compare_versions": None if margin is None else {"harm_margin": margin},
            "violation_rate": None if limit is None else {"max_violations": limit},
        },
    )


def _synthesis(run: Runner, ledger: Path, policy: Path | None = None) -> dict[str, Any]:
    argv = ["statistics-ledger", "--ledger", str(ledger), "--json"]
    if policy is not None:
        argv += [*GATE, str(policy)]
    code, out, err = run(argv)
    assert (code, err) == (0, ""), err
    report = cast(dict[str, Any], json.loads(out))
    validate(packaged_validator("statistics_synthesis.v1"), report, EvidenceError, "INVALID_INPUT")
    return report


@pytest.mark.parametrize(
    "name,argv",
    (
        (
            "paired",
            [
                "statistics-paired",
                "--input",
                "common-input.json",
                "--policy",
                "common-policy.json",
            ],
        ),
        ("bounds", ["statistics-bounds", "--input", "common-missing-input.json"]),
        (
            "rare",
            [
                "statistics-rare",
                "--input",
                "common-missing-input.json",
                "--policy",
                "rare-violation-policy.json",
            ],
        ),
        (
            "paired-missing",
            [
                "statistics-paired",
                "--input",
                "common-missing-input.json",
                "--policy",
                "common-policy.json",
            ],
        ),
    ),
)
def test_existing_statistics_commands_keep_their_output_bytes(
    run: Runner, monkeypatch: pytest.MonkeyPatch, name: str, argv: list[str]
) -> None:
    monkeypatch.chdir(EXAMPLES)
    code, out, err = run([*argv, "--json"])
    assert (code, err) == (0, "")
    assert hashlib.sha256(out.encode()).hexdigest() == EXISTING_OUTPUT_SHA256[name]


def test_statistics_human_alias_summary_and_json_are_compatible(
    run: Runner, tmp_path: Path
) -> None:
    source = EXAMPLES / "common-input.json"
    declaration = _declaration(tmp_path, planned_cases=12, complete_cases=12, unavailable_slots=0)
    results = _results(run, tmp_path, source, "summary")
    recorded = _ledger(run, tmp_path, declaration, results)
    commands = (
        (
            [
                "statistics-paired",
                "--input",
                str(source),
                "--policy",
                str(EXAMPLES / "common-policy.json"),
            ],
            "Sign-flip p =",
        ),
        (["statistics-bounds", "--input", str(source)], "Missingness identification bounds"),
        (
            [
                "statistics-rare",
                "--input",
                str(source),
                "--policy",
                str(EXAMPLES / "rare-violation-policy.json"),
            ],
            "Observed violations",
        ),
        (["statistics-select", "--input", str(declaration)], "Method selection"),
        (["statistics-ledger", "--declaration", str(declaration)], "Statistics ledger"),
        (["statistics-ledger", "--ledger", str(recorded)], "HUMAN_DECISION_REQUIRED"),
        (
            ["statistics-ledger", "--case-repeat", str(EXAMPLES / "case-repeat-input.json")],
            "Decision repeats",
        ),
    )
    for command, heading in commands:
        full = run(command)
        assert full[0] == 0 and full[2] == ""
        assert run([*command, "--human"]) == full
        status, out, err = run([*command, "--human", "--view", "summary"])
        assert (status, err) == (0, "")
        assert heading in out and out != full[1] and str(tmp_path) not in out
        assert run([*command, "--json", "--view", "summary"]) == run([*command, "--json"])
        status, out, err = run([*command, "--human", "--json"])
        assert (status, out) == (ERROR_EXIT, "")
        assert json.loads(err)["code"] == "USAGE_ERROR"


def test_synthesis_reason_dictionary_covers_the_actual_conclusion_rules() -> None:
    assert REASON_TEXT.keys() == set(REVIEW_REASONS) | set(REJECT_REASONS)
    assert all(REASON_TEXT.values())


@pytest.mark.parametrize(
    "destination_name",
    (
        "closed_pipe",
        pytest.param(
            "dev_full",
            marks=pytest.mark.skipif(sys.platform != "linux", reason="/dev/full is a Linux device"),
        ),
    ),
)
def test_statistics_summaries_report_destination_failure_without_shutdown_error(
    destination_name: str,
) -> None:
    source = str(EXAMPLES / "common-input.json")
    commands = (
        ["statistics-paired", "--input", source, "--policy", str(EXAMPLES / "common-policy.json")],
        ["statistics-bounds", "--input", source],
        [
            "statistics-rare",
            "--input",
            source,
            "--policy",
            str(EXAMPLES / "rare-violation-policy.json"),
        ],
        ["statistics-select", "--input", str(EXAMPLES / "selection-input.json")],
        ["statistics-ledger", "--case-repeat", str(EXAMPLES / "case-repeat-input.json")],
    )
    for command in commands:
        if destination_name == "closed_pipe":
            reader, writer = os.pipe()
            os.close(reader)
            destination = os.fdopen(writer, "wb")
        else:
            destination = Path("/dev/full").open("wb")
        with destination:
            refused = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "eosa.cli.main",
                    *command,
                    "--view",
                    "summary",
                    "--human",
                ],
                stdout=destination,
                stderr=subprocess.PIPE,
                text=True,
                check=False,
            )
        assert refused.returncode == ERROR_EXIT
        (line,) = refused.stderr.splitlines()
        assert (
            json.loads(line.removeprefix("Evidence command could not complete: "))["reason"]
            == "OUTPUT_WRITE_FAILED"
        )


def test_ledger_checks_optional_resolution_and_preserves_result_digest(
    run: Runner, tmp_path: Path
) -> None:
    fixture = json.loads((FIXTURES / "common-13-v1.json").read_text())
    source = _write(tmp_path / "source.json", fixture["input"])
    policy = _write(tmp_path / "paired-policy.json", fixture["policy"])
    declaration = _declaration(tmp_path, planned_cases=13, complete_cases=13, unavailable_slots=0)
    code, out, err = run(
        [
            "statistics-paired",
            "--input",
            str(source),
            "--policy",
            str(policy),
            "--include-mc-resolution",
            "--json",
        ]
    )
    assert (code, err) == (0, "")
    document = json.loads(out)
    assert document["schema"] == "goppi_eosa.paired_binary_common_report.v2"
    assert document["result"]["schema"] == "goppi_eosa.paired_binary_common_result.v2"
    with pytest.raises(EvidenceError, match="SCHEMA_VALIDATION_FAILED"):
        validate(
            packaged_validator("goppi_eosa.paired_binary_common_report.v1"),
            document,
            EvidenceError,
            "INVALID_INPUT",
        )
    result_path = tmp_path / "paired.json"
    result_path.write_text(out)
    recorded = _ledger(run, tmp_path, declaration, [result_path])
    ledger = json.loads(recorded.read_text())
    assert ledger["schema"] == "statistics_ledger.v2"
    with pytest.raises(EvidenceError, match="SCHEMA_VALIDATION_FAILED"):
        validate(packaged_validator("statistics_ledger.v1"), ledger, EvidenceError, "INVALID_INPUT")
    entry = ledger["entries"][0]
    assert entry["result_schema"] == document["schema"]
    assert entry["result"] == document
    assert entry["result_digest"] == content_digest(document)
    assert entry["result_file_sha256"] == "sha256:" + hashlib.sha256(out.encode()).hexdigest()
    _synthesis(run, recorded)
    status, summary, stderr = run(
        ["statistics-ledger", "--ledger", str(recorded), "--view", "summary"]
    )
    assert (status, stderr) == (0, "")
    assert "gives no upper bound on the underlying p-value" in summary

    document["result"]["test"]["smallest_reachable_p"] = 0.9
    _write(result_path, document)
    status, out, err = run(
        [
            "statistics-ledger",
            "--declaration",
            str(declaration),
            "--result",
            str(result_path),
            "--json",
        ]
    )
    assert (status, out) == (ERROR_EXIT, "")
    assert json.loads(err)["reason"] == "MONTE_CARLO_RESOLUTION_MISMATCH"


def test_ledger_wraps_each_existing_result_with_identity_and_version(
    run: Runner, tmp_path: Path
) -> None:
    input_path = FIXTURES / "common-12-v1.json"
    source = _write(tmp_path / "input.json", json.loads(input_path.read_text())["input"])
    results = _results(run, tmp_path, source, "complete")
    ledger_path = _ledger(
        run, tmp_path, _declaration(tmp_path, complete_cases=12, unavailable_slots=0), results
    )
    ledger = json.loads(ledger_path.read_text())
    input_identity = "sha256:" + hashlib.sha256(source.read_bytes()).hexdigest()
    assert ledger["input_identity"] == input_identity
    assert [entry["command"] for entry in ledger["entries"]] == [
        "statistics-paired",
        "statistics-bounds",
        "statistics-rare",
    ]
    for entry, path in zip(ledger["entries"], results, strict=True):
        assert entry["state"] == "recorded"
        assert entry["input_identity"] == input_identity
        assert entry["result"] == json.loads(path.read_text())
        assert entry["result_file_sha256"] == (
            "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()
        )
        assert entry["method"].endswith(".v1") and entry["randomness"]["seed"] is None
    assert ledger["entries"][0]["randomness"]["kind"] == "caller_supplied_resampling_indices"
    assert ledger["entries"][0]["policy_sha256"] is not None


def test_same_ledger_gives_the_same_report_bytes(run: Runner, tmp_path: Path) -> None:
    results = _results(run, tmp_path, _regressed_input(tmp_path), "regressed")
    declaration = _declaration(tmp_path, complete_cases=12, unavailable_slots=0)
    first_ledger = _ledger(run, tmp_path, declaration, results).read_bytes()
    second_ledger = _ledger(run, tmp_path, declaration, results).read_bytes()
    assert first_ledger == second_ledger
    policy = _policy(tmp_path, 0.1, 0)
    argv = [
        "statistics-ledger",
        "--ledger",
        str(tmp_path / "ledger.json"),
        *GATE,
        str(policy),
        "--json",
    ]
    assert run(argv) == run(argv)


def test_robust_harm_rejects(run: Runner, tmp_path: Path) -> None:
    results = _results(run, tmp_path, _regressed_input(tmp_path), "regressed")
    ledger = _ledger(
        run, tmp_path, _declaration(tmp_path, complete_cases=12, unavailable_slots=0), results
    )
    report = _synthesis(run, ledger, _policy(tmp_path, 0.1, 0))
    assert report["conclusion"] == "reject"
    assert report["reasons"] == [
        "HARM_PAIRED_DIFFERENCE_BELOW_MARGIN",
        "VIOLATIONS_ABOVE_LIMIT",
    ]
    assert [goal["finding"] for goal in report["goals"]] == [
        "harm_established",
        "limit_exceeded",
    ]
    assert report["evidence_state"] == "criteria_not_met"
    assert report["human_review"] == "required" and report["merge_authorized"] is False


def test_good_results_still_need_a_human_decision(run: Runner, tmp_path: Path) -> None:
    source = _write(
        tmp_path / "input.json",
        json.loads((FIXTURES / "common-12-v1.json").read_text())["input"],
    )
    results = _results(run, tmp_path, source, "complete")
    ledger = _ledger(
        run, tmp_path, _declaration(tmp_path, complete_cases=12, unavailable_slots=0), results
    )
    # Three improved and one regressed of twelve cases give a decision interval of
    # [-0.385, 0.610]. A margin of 0.4 keeps it above the harm line.
    report = _synthesis(run, ledger, _policy(tmp_path, 0.4, 11))
    assert report["conclusion"] == "needs_human_review"
    assert report["reasons"] == ["HUMAN_DECISION_REQUIRED"]
    assert [goal["finding"] for goal in report["goals"]] == [
        "no_harm_found", "limit_not_exceeded",
    ]
    assert report["evidence_state"] == "criteria_met"
    crossing = _synthesis(run, ledger, _policy(tmp_path, 0.05, None))
    assert crossing["reasons"] == [
        "INTERVAL_CROSSES_MARGIN",
        "NO_CRITERION_REGISTERED",
        "HUMAN_DECISION_REQUIRED",
    ]
    no_policy = _synthesis(run, ledger)
    assert no_policy["policy"] is None
    assert no_policy["reasons"] == ["NO_CRITERION_REGISTERED", "HUMAN_DECISION_REQUIRED"]
    assert (crossing["evidence_state"], no_policy["evidence_state"]) == (
        "evidence_insufficient", "no_criterion_registered",
    )


def test_missing_outcomes_route_to_human_review(run: Runner, tmp_path: Path) -> None:
    source = _write(
        tmp_path / "input.json",
        json.loads((FIXTURES / "common-missing-v1.json").read_text())["input"],
    )
    results = _results(run, tmp_path, source, "missing")
    ledger = _ledger(run, tmp_path, _declaration(tmp_path), results)
    report = _synthesis(run, ledger, _policy(tmp_path, 0.1, 0))
    assert report["conclusion"] == "needs_human_review"
    assert report["goals"][0]["codes"] == ["METHOD_NOT_MEASURED"]
    assert report["goals"][1] == {
        "goal": "violation_rate",
        "criterion": "max_violations",
        "finding": "undetermined",
        "codes": ["MISSINGNESS_CAN_FLIP"],
        "decision_interval": None,
        # The baseline fails its eleven observed cases. Each arm has one missing outcome.
        "limit_counts": {
            "limit": 0, "violation_value": 0, "planned_opportunities": 12,
            "candidate": {"observed_violations": 0, "unavailable_opportunities": 1},
            "baseline": {"observed_violations": 11, "unavailable_opportunities": 1},
            "baseline_source": "paired_result",
            "rate_upper_limit": None, "rate_confidence": 0.95,
        },
    }
    assert report["evidence_state"] == "evidence_insufficient"


def test_unsupplied_and_refused_methods_stay_visible(run: Runner, tmp_path: Path) -> None:
    document = json.loads(_declaration(tmp_path).read_text())
    document["structure"]["independent_units"] = False
    declaration = _write(tmp_path / "dependent.json", document)
    ledger_path = _ledger(run, tmp_path, declaration, [])
    ledger = json.loads(ledger_path.read_text())
    assert [(entry["rule"], entry["state"], entry["reason"]) for entry in ledger["entries"]] == [
        ("compare_versions.missingness_bounds.v1", "not_measured", "result_not_supplied")
    ]
    report = _synthesis(run, ledger_path, _policy(tmp_path, 0.1, 0))
    assert report["refused_methods"] == [
        {"rule": "compare_versions.paired_common.v1", "codes": ["NOT_INDEPENDENT_UNITS"]},
        {"rule": "violation_rate.rare_upper.v1", "codes": ["NOT_INDEPENDENT_UNITS"]},
    ]
    assert report["goals"][0]["codes"] == ["PRECONDITION_FAILED", "METHOD_NOT_MEASURED"]
    assert report["reasons"] == [
        "NO_METHOD_SELECTED",
        "PRECONDITION_FAILED",
        "METHOD_NOT_MEASURED",
        "HUMAN_DECISION_REQUIRED",
    ]


@pytest.mark.parametrize(
    "case,reason,code",
    (
        ("other-input", "RESULT_INPUT_IDENTITY_MISMATCH", "INPUT_BINDING_MISMATCH"),
        ("duplicate", "DUPLICATE_METHOD_RESULT", "INPUT_BINDING_MISMATCH"),
        ("not-selected", "METHOD_NOT_SELECTED", "INPUT_BINDING_MISMATCH"),
        ("counts", "DECLARATION_COUNTS_MISMATCH", "INPUT_BINDING_MISMATCH"),
        ("unsupported", "UNSUPPORTED_RESULT_SCHEMA", "INVALID_INPUT"),
    ),
)
def test_results_that_do_not_bind_are_refused(
    run: Runner, tmp_path: Path, case: str, reason: str, code: str
) -> None:
    complete = _write(
        tmp_path / "input.json",
        json.loads((FIXTURES / "common-12-v1.json").read_text())["input"],
    )
    results = _results(run, tmp_path, complete, "complete")
    declaration = _declaration(tmp_path, complete_cases=12, unavailable_slots=0)
    if case == "other-input":
        results[1] = _results(run, tmp_path, _regressed_input(tmp_path), "other")[1]
    elif case == "duplicate":
        results.append(results[0])
    elif case == "not-selected":
        document = json.loads(declaration.read_text())
        document["counts"].update(complete_cases=1, unavailable_slots=11)
        declaration = _write(tmp_path / "small.json", document)
    elif case == "counts":
        declaration = _declaration(tmp_path)
    else:
        results.append(EXAMPLES / "selection-input.json")
    argv = ["statistics-ledger", "--declaration", str(declaration)]
    for path in results:
        argv += ["--result", str(path)]
    status, out, err = run([*argv, "--json"])
    assert (status, out) == (ERROR_EXIT, "")
    error = json.loads(err)
    assert (error["reason"], error["code"]) == (reason, code)


def test_rare_result_binds_missing_slots_of_one_arm_to_separate_cases(
    run: Runner, tmp_path: Path
) -> None:
    source = json.loads((EXAMPLES / "common-input.json").read_text())
    for case in source["cases"][:2]:
        case["candidate"] = {"status": "missing", "reason": "infra"}
    rare = _results(run, tmp_path, _write(tmp_path / "two-missing.json", source), "two")[2]
    command = ["statistics-ledger", "--declaration"]
    matching = _declaration(tmp_path, complete_cases=10, unavailable_slots=2)
    assert run([*command, str(matching), "--result", str(rare), "--json"])[0] == 0
    conflicting = _declaration(tmp_path, complete_cases=11, unavailable_slots=2)
    code, out, err = run([*command, str(conflicting), "--result", str(rare), "--json"])
    assert (code, out) == (ERROR_EXIT, "")
    assert json.loads(err)["reason"] == "DECLARATION_COUNTS_MISMATCH"


def test_rare_result_limits_the_missing_slots_of_the_other_arm(
    run: Runner, tmp_path: Path
) -> None:
    """The measured arm is complete, so two slots of the other arm need two cases."""
    source = json.loads((EXAMPLES / "common-input.json").read_text())
    for case in source["cases"]:
        for arm in ("baseline", "candidate"):
            case[arm] = {"status": "observed", "value": 1}
    rare = _results(run, tmp_path, _write(tmp_path / "complete.json", source), "full")[2]
    command = ["statistics-ledger", "--declaration"]
    conflicting = _declaration(tmp_path, complete_cases=11, unavailable_slots=2)
    code, out, err = run([*command, str(conflicting), "--result", str(rare), "--json"])
    assert (code, out) == (ERROR_EXIT, "")
    assert json.loads(err)["reason"] == "DECLARATION_COUNTS_MISMATCH"


@pytest.mark.parametrize("schema", ([], {}, 1, None))
def test_result_with_a_non_string_schema_is_refused(
    run: Runner, tmp_path: Path, schema: object
) -> None:
    result = _write(tmp_path / "result.json", {"schema": schema})
    status, out, err = run(
        [
            "statistics-ledger",
            "--declaration",
            str(_declaration(tmp_path)),
            "--result",
            str(result),
            "--json",
        ]
    )
    assert (status, out) == (ERROR_EXIT, "")
    assert json.loads(err)["reason"] == "UNSUPPORTED_RESULT_SCHEMA"


def test_edited_ledger_result_is_refused(run: Runner, tmp_path: Path) -> None:
    results = _results(run, tmp_path, _regressed_input(tmp_path), "regressed")
    ledger_path = _ledger(
        run, tmp_path, _declaration(tmp_path, complete_cases=12, unavailable_slots=0), results
    )
    ledger = json.loads(ledger_path.read_text())
    ledger["entries"][0]["result"]["result"]["interval"]["high"] = 0.0
    status, out, err = run(
        ["statistics-ledger", "--ledger", str(_write(tmp_path / "edited.json", ledger)), "--json"]
    )
    assert (status, out) == (ERROR_EXIT, "")
    assert json.loads(err)["reason"] == "LEDGER_ENTRY_DIGEST_MISMATCH"


@pytest.mark.parametrize("entry,kind", ((0, "none"), (1, "caller_supplied_resampling_indices")))
def test_ledger_randomness_that_differs_from_the_rule_is_refused(
    run: Runner, tmp_path: Path, entry: int, kind: str
) -> None:
    results = _results(run, tmp_path, _regressed_input(tmp_path), "regressed")
    ledger_path = _ledger(
        run, tmp_path, _declaration(tmp_path, complete_cases=12, unavailable_slots=0), results
    )
    ledger = json.loads(ledger_path.read_text())
    ledger["entries"][entry]["randomness"]["kind"] = kind
    status, out, err = run(
        ["statistics-ledger", "--ledger", str(_write(tmp_path / "edited.json", ledger)), "--json"]
    )
    assert (status, out) == (ERROR_EXIT, "")
    assert json.loads(err)["reason"] == "LEDGER_ENTRIES_MISMATCH"


def test_result_and_policy_options_belong_to_one_mode(run: Runner, tmp_path: Path) -> None:
    declaration = _declaration(tmp_path)
    status, _, err = run(
        [
            "statistics-ledger",
            "--declaration",
            str(declaration),
            "--policy",
            str(_policy(tmp_path, 0.1, 0)),
            "--json",
        ]
    )
    assert status == ERROR_EXIT and json.loads(err)["code"] == "USAGE_ERROR"


def _valid(validator: Draft202012Validator, instance: object) -> bool:
    return bool(validator.is_valid(cast(Any, instance)))  # pyright: ignore[reportUnknownMemberType]


def _synthesis_schema() -> dict[str, Any]:
    path = ROOT / "contracts/statistics_synthesis.v1.schema.json"
    return cast(dict[str, Any], json.loads(path.read_text()))


def test_schema_conclusion_enum_has_no_approve() -> None:
    schema = _synthesis_schema()
    assert schema["properties"]["conclusion"] == {"enum": ["reject", "needs_human_review"]}
    validator = Draft202012Validator(schema["properties"]["conclusion"])
    assert not _valid(validator, "approve")
    assert not _valid(validator, "approved")
    assert all(_valid(validator, value) for value in ("reject", "needs_human_review"))


def test_schema_refuses_a_report_that_claims_approve(run: Runner, tmp_path: Path) -> None:
    results = _results(run, tmp_path, _regressed_input(tmp_path), "regressed")
    ledger = _ledger(
        run, tmp_path, _declaration(tmp_path, complete_cases=12, unavailable_slots=0), results
    )
    report = _synthesis(run, ledger, _policy(tmp_path, 0.1, 0))
    validator = Draft202012Validator(_synthesis_schema())
    assert _valid(validator, report)
    for conclusion in ("approve", "accept", "pass"):
        assert not _valid(validator, report | {"conclusion": conclusion})
    review = report | {"conclusion": "needs_human_review"}
    assert not _valid(validator, review)
    # A review cannot keep the state or the findings of a failed criterion.
    assert not _valid(validator, review | {"reasons": ["HUMAN_DECISION_REQUIRED"]})
    met = [goal | {"finding": "no_criterion", "criterion": None} for goal in report["goals"]]
    for goal in met:
        goal["decision_interval"] = goal["limit_counts"] = None
    assert _valid(validator, review | {
        "reasons": ["HUMAN_DECISION_REQUIRED"], "goals": met,
        "evidence_state": "no_criterion_registered",
    })
    assert not _valid(validator, report | {"reasons": ["HUMAN_DECISION_REQUIRED"]})


def _reason_enum(name: str) -> list[object]:
    schema = json.loads((ROOT / "contracts" / name).read_text())
    return cast(list[object], schema["properties"]["reason"]["enum"])


def test_schema_method_reason_is_a_result_reason_or_result_not_supplied() -> None:
    schema = _synthesis_schema()
    reason = schema["$defs"]["method_report"]["properties"]["result_reason"]
    expected = {
        *_reason_enum("goppi_eosa.paired_binary_common_result.v1.schema.json"),
        *_reason_enum("rare_violation_upper.v1.schema.json"),
        "result_not_supplied",
    }
    assert set(reason["enum"]) == expected
    validator = Draft202012Validator(reason)
    assert all(_valid(validator, value) for value in expected)
    for value in ("approved_for_merge", "approve", "ok", ""):
        assert not _valid(validator, value)


CASE_REPEAT_EXAMPLE = EXAMPLES / "case-repeat-input.json"
RELIABILITY = "judge_reliability.case_repeat_gtheory.v1"
PAIRED = "compare_versions.paired_common.v1"
EXAMPLE_REPEATS = 3
RELIABILITY_RESULT_SCHEMA = "statistics_case_repeat_reliability.v1"


def _reliability_result(run: Runner, tmp_path: Path, source: Path = CASE_REPEAT_EXAMPLE) -> Path:
    code, out, err = run(["statistics-ledger", "--case-repeat", str(source), "--json"])
    assert (code, err) == (0, ""), err
    report = cast(dict[str, Any], json.loads(out))
    validate(
        packaged_validator("statistics_case_repeat_reliability.v1"),
        report,
        EvidenceError,
        "INVALID_INPUT",
    )
    path = tmp_path / "reliability.json"
    path.write_text(out)
    return path


def _reliability_declaration(tmp_path: Path, runs: int = 3) -> Path:
    document = json.loads(
        _declaration(tmp_path, complete_cases=12, unavailable_slots=0).read_text()
    )
    document["goals"] = ["compare_versions", "violation_rate", "judge_reliability"]
    document["counts"]["runs"] = runs
    return _write(tmp_path / "reliability-declaration.json", document)


def test_case_repeat_profile_writes_the_reliability_result(run: Runner, tmp_path: Path) -> None:
    result = json.loads(_reliability_result(run, tmp_path).read_text())
    raw = CASE_REPEAT_EXAMPLE.read_bytes()
    assert result["source"]["identity"] == "sha256:" + hashlib.sha256(raw).hexdigest()
    assert result["counts"] == {"cases": 12, "repeats": 3, "scores": 36}
    assert result["design"] == "case_x_repeat"
    assert [item["source"] for item in result["components"]] == ["case", "repeat", "residual"]
    assert result["reliability"]["decision_repeats"] == EXAMPLE_REPEATS
    assert run(["statistics-ledger", "--case-repeat", str(CASE_REPEAT_EXAMPLE), "--json"]) == run(
        ["statistics-ledger", "--case-repeat", str(CASE_REPEAT_EXAMPLE), "--json"]
    )


@pytest.mark.parametrize(
    "change,reason,code",
    (
        (
            {"cases": [{"case_id": "a", "scores": [1, 0]}, {"case_id": "b", "scores": [1, 0, 1]}]},
            "UNBALANCED_DESIGN",
            "INVALID_INPUT",
        ),
        (
            {"cases": [{"case_id": "a", "scores": [1, 0]}, {"case_id": "a", "scores": [1, 1]}]},
            "DUPLICATE_CASE_ID",
            "INVALID_INPUT",
        ),
        (
            {"cases": [{"case_id": "a", "scores": [1, 0]}, {"case_id": "b", "scores": [1, "1"]}]},
            "SCHEMA_VALIDATION_FAILED",
            "INVALID_INPUT",
        ),
        ({"rows": []}, "SCHEMA_VALIDATION_FAILED", "INVALID_INPUT"),
    ),
)
def test_invalid_case_repeat_input_is_refused(
    run: Runner, tmp_path: Path, change: dict[str, Any], reason: str, code: str
) -> None:
    document = json.loads(CASE_REPEAT_EXAMPLE.read_text()) | change
    source = _write(tmp_path / "scores.json", document)
    status, out, err = run(["statistics-ledger", "--case-repeat", str(source), "--json"])
    assert (status, out) == (ERROR_EXIT, "")
    error = json.loads(err)
    assert (error["reason"], error["code"]) == (reason, code)


@pytest.mark.parametrize("extra", (["--result", "x.json"], ["--policy", "x.json"]))
def test_case_repeat_mode_takes_no_result_or_policy(run: Runner, extra: list[str]) -> None:
    status, _, err = run(
        ["statistics-ledger", "--case-repeat", str(CASE_REPEAT_EXAMPLE), *extra, "--json"]
    )
    assert status == ERROR_EXIT and json.loads(err)["code"] == "USAGE_ERROR"


def test_ledger_records_reliability_next_to_paired_results(run: Runner, tmp_path: Path) -> None:
    results = _results(run, tmp_path, _regressed_input(tmp_path), "regressed")
    reliability = _reliability_result(run, tmp_path)
    ledger_path = _ledger(
        run, tmp_path, _reliability_declaration(tmp_path), [*results, reliability]
    )
    ledger = json.loads(ledger_path.read_text())
    rules = [entry["rule"] for entry in ledger["entries"]]
    assert rules == [
        PAIRED,
        "compare_versions.missingness_bounds.v1",
        "violation_rate.rare_upper.v1",
        RELIABILITY,
    ]
    entry = ledger["entries"][-1]
    assert entry["command"] == "statistics-ledger"
    assert entry["randomness"] == {"kind": "none", "seed": None}
    assert entry["input_identity"] == json.loads(reliability.read_text())["source"]["identity"]
    assert entry["input_identity"] != ledger["input_identity"]
    assert ledger["input_identity"] == ledger["entries"][0]["input_identity"]

    report = _synthesis(run, ledger_path, _policy(tmp_path, 0.1, 0))
    assert report["conclusion"] == "reject"
    assert report["goals"][-1] == {
        "goal": "judge_reliability",
        "criterion": None,
        "finding": "no_criterion",
        "codes": ["NO_CRITERION_REGISTERED"],
        "decision_interval": None,
        "limit_counts": None,
    }
    row = report["methods"][-1]
    assert (row["rule"], row["estimand"], row["result_state"]) == (
        RELIABILITY,
        "case_repeat_variance_components",
        "measured",
    )
    assert row["values"]["repeats"] == EXAMPLE_REPEATS
    assert row["values"]["negative_components"] == []


def test_report_shows_recorded_reliability(
    run: Runner, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    reliability = _reliability_result(run, tmp_path)
    ledger_path = _ledger(run, tmp_path, _reliability_declaration(tmp_path), [reliability])
    synthesis, text = report_from_ledger(ledger_path, capsys)
    values = next(row for row in synthesis["methods"] if row["rule"] == RELIABILITY)["values"]
    line = next(line for line in text.splitlines() if RELIABILITY + ": relative" in line)
    assert f"relative reliability {values['relative']}, " in line
    assert f"absolute reliability {values['absolute']} " in line
    assert "for 3 decision repeats" in line
    assert "12 cases with 3 repeats per case" in line
    assert "input_is_operator_claim" in text


def test_reliability_without_a_result_stays_not_measured(run: Runner, tmp_path: Path) -> None:
    results = _results(run, tmp_path, _regressed_input(tmp_path), "regressed")
    ledger_path = _ledger(run, tmp_path, _reliability_declaration(tmp_path), results)
    report = _synthesis(run, ledger_path, _policy(tmp_path, 0.1, 0))
    assert report["methods"][-1]["ledger_state"] == "not_measured"
    assert report["methods"][-1]["result_reason"] == "result_not_supplied"


def test_reliability_with_other_repeat_counts_is_refused(run: Runner, tmp_path: Path) -> None:
    reliability = _reliability_result(run, tmp_path)
    status, out, err = run(
        [
            "statistics-ledger",
            "--declaration",
            str(_reliability_declaration(tmp_path, runs=4)),
            "--result",
            str(reliability),
            "--json",
        ]
    )
    assert (status, out) == (ERROR_EXIT, "")
    assert json.loads(err)["reason"] == "DECLARATION_COUNTS_MISMATCH"


def _choice_ledger(run: Runner, tmp_path: Path, name: str, source: Path) -> Path:
    folder = tmp_path / name
    folder.mkdir()
    results = _results(run, folder, source, name)
    declaration = _declaration(folder, complete_cases=12, unavailable_slots=0)
    return _ledger(run, folder, declaration, results)


def _good_input(tmp_path: Path) -> Path:
    return _write(
        tmp_path / "good-input.json",
        json.loads((FIXTURES / "common-12-v1.json").read_text())["input"],
    )


def _multiverse_policy(
    tmp_path: Path,
    choices: list[str],
    family: list[dict[str, str]] | None = None,
    limit: int | None = None,
    margin: float = 0.1,
) -> Path:
    document = json.loads(_policy(tmp_path, margin, limit).read_text())
    document["multiverse"] = {"primary": choices[0], "choices": choices}
    document["test_family"] = family
    return _write(tmp_path / "multiverse-policy.json", document)


def _multiverse(run: Runner, ledgers: list[Path], policy: Path) -> tuple[int, str, str]:
    argv = ["statistics-ledger"]
    for ledger in ledgers:
        argv += ["--ledger", str(ledger)]
    return run([*argv, *GATE, str(policy), "--json"])


def test_harm_in_every_choice_rejects(run: Runner, tmp_path: Path) -> None:
    regressed = _regressed_input(tmp_path)
    ledgers = [_choice_ledger(run, tmp_path, name, regressed) for name in ("first", "second")]
    policy = _multiverse_policy(tmp_path, ["complete_case", "infra_as_failure"], limit=0)
    code, out, err = _multiverse(run, ledgers, policy)
    assert (code, err) == (0, ""), err
    report = json.loads(out)
    validate(packaged_validator("statistics_synthesis.v1"), report, EvidenceError, "INVALID_INPUT")
    assert report["conclusion"] == "reject"
    assert report["multiverse"]["stable"] is True
    assert [row["choice"] for row in report["multiverse"]["choices"]] == [
        "complete_case",
        "infra_as_failure",
    ]
    assert report["policy"]["multiverse"] == {
        "primary": "complete_case",
        "choices": ["complete_case", "infra_as_failure"],
    }


def test_a_conclusion_that_changes_with_the_choice_needs_review(
    run: Runner, tmp_path: Path
) -> None:
    ledgers = [
        _choice_ledger(run, tmp_path, "regressed", _regressed_input(tmp_path)),
        _choice_ledger(run, tmp_path, "good", _good_input(tmp_path)),
    ]
    # Both decision intervals clear this margin, on different sides.
    policy = _multiverse_policy(tmp_path, ["complete_case", "held_out"], margin=0.385)
    code, out, err = _multiverse(run, ledgers, policy)
    assert (code, err) == (0, ""), err
    report = json.loads(out)
    validate(packaged_validator("statistics_synthesis.v1"), report, EvidenceError, "INVALID_INPUT")
    assert report["conclusion"] == "needs_human_review"
    assert "MULTIVERSE_UNSTABLE" in report["reasons"]
    assert report["reasons"][-1] == "HUMAN_DECISION_REQUIRED"
    assert not set(report["reasons"]) & {
        "HARM_PAIRED_DIFFERENCE_BELOW_MARGIN",
        "VIOLATIONS_ABOVE_LIMIT",
    }
    assert report["evidence_state"] == "evidence_insufficient"
    assert report["goals"][0]["finding"] == "undetermined"
    assert report["goals"][0]["codes"][-1] == "MULTIVERSE_UNSTABLE"
    assert report["multiverse"]["stable"] is False
    findings = [row["goals"][0]["finding"] for row in report["multiverse"]["choices"]]
    assert findings == ["harm_established", "no_harm_found"]
    swapped = _multiverse(run, list(reversed(ledgers)), policy)
    assert json.loads(swapped[1])["conclusion"] == "needs_human_review"


def test_holm_family_reports_adjusted_p_values(run: Runner, tmp_path: Path) -> None:
    ledgers = [
        _choice_ledger(run, tmp_path, "regressed", _regressed_input(tmp_path)),
        _choice_ledger(run, tmp_path, "good", _good_input(tmp_path)),
    ]
    family = [
        {"choice": "complete_case", "rule": PAIRED},
        {"choice": "held_out", "rule": PAIRED},
    ]
    policy = _multiverse_policy(tmp_path, ["complete_case", "held_out"], family)
    code, out, err = _multiverse(run, ledgers, policy)
    assert (code, err) == (0, ""), err
    report = json.loads(out)
    raw = [
        json.loads(path.read_text())["entries"][0]["result"]["result"]["test"]["p_value"]
        for path in ledgers
    ]
    multiplicity = report["multiplicity"]
    assert multiplicity["method"] == "holm_step_down"
    assert multiplicity["family_size"] == len(raw)
    assert [member["p_value"] for member in multiplicity["members"]] == raw
    expected = sorted(raw)
    adjusted = [min(1.0, 2 * expected[0]), min(1.0, max(2 * expected[0], expected[1]))]
    by_raw = dict(zip(expected, adjusted, strict=True))
    assert [member["adjusted_p_value"] for member in multiplicity["members"]] == [
        by_raw[value] for value in raw
    ]
    assert report["conclusion"] == "needs_human_review"


def test_a_family_test_without_a_p_value_counts_as_one(run: Runner, tmp_path: Path) -> None:
    regressed = _regressed_input(tmp_path)
    first = _choice_ledger(run, tmp_path, "first", regressed)
    folder = tmp_path / "empty"
    folder.mkdir()
    second = _ledger(run, folder, _declaration(folder, complete_cases=12, unavailable_slots=0), [])
    family = [
        {"choice": "complete_case", "rule": PAIRED},
        {"choice": "held_out", "rule": PAIRED},
    ]
    code, out, err = _multiverse(
        run, [first, second], _multiverse_policy(tmp_path, ["complete_case", "held_out"], family)
    )
    assert (code, err) == (0, ""), err
    members = json.loads(out)["multiplicity"]["members"]
    assert members[1]["p_value"] is None
    assert members[1]["counted_p_value"] == 1.0
    assert members[1]["adjusted_p_value"] == 1.0


def test_single_ledger_report_has_no_multiverse_or_family(run: Runner, tmp_path: Path) -> None:
    ledger = _choice_ledger(run, tmp_path, "only", _regressed_input(tmp_path))
    report = _synthesis(run, ledger, _policy(tmp_path, 0.1, 0))
    assert report["multiverse"] is None and report["multiplicity"] is None
    assert report["policy"]["multiverse"] is None and report["policy"]["test_family"] is None


@pytest.mark.parametrize(
    "case,reason",
    (
        ("fewer-ledgers", "MULTIVERSE_CHOICES_MISMATCH"),
        ("no-multiverse", "MULTIVERSE_CHOICES_MISMATCH"),
        ("other-goals", "MULTIVERSE_GOALS_MISMATCH"),
    ),
)
def test_ledgers_that_do_not_match_the_choices_are_refused(
    run: Runner, tmp_path: Path, case: str, reason: str
) -> None:
    regressed = _regressed_input(tmp_path)
    first = _choice_ledger(run, tmp_path, "first", regressed)
    ledgers = [first, _choice_ledger(run, tmp_path, "second", regressed)]
    policy = _multiverse_policy(tmp_path, ["complete_case", "held_out"])
    if case == "fewer-ledgers":
        ledgers = [first]
    elif case == "no-multiverse":
        policy = _policy(tmp_path, 0.1, 0)
    else:
        folder = tmp_path / "other"
        folder.mkdir()
        document = json.loads(
            _declaration(folder, complete_cases=12, unavailable_slots=0).read_text()
        )
        document["goals"] = ["compare_versions"]
        declaration = _write(folder / "declaration.json", document)
        ledgers[1] = _ledger(run, folder, declaration, _results(run, folder, regressed, "o")[:2])
    status, out, err = _multiverse(run, ledgers, policy)
    assert (status, out) == (ERROR_EXIT, "")
    error = json.loads(err)
    assert (error["reason"], error["code"]) == (reason, "INPUT_BINDING_MISMATCH")


@pytest.mark.parametrize(
    "change",
    (
        {"multiverse": {"primary": "other", "choices": ["a", "b"]}},
        {"multiverse": {"primary": "a", "choices": ["a"]}},
        {"multiverse": {"primary": "a", "choices": ["a", "a"]}},
        {"test_family": [{"choice": "missing", "rule": PAIRED}]},
        {"test_family": []},
    ),
)
def test_invalid_multiverse_policy_is_refused(
    run: Runner, tmp_path: Path, change: dict[str, Any]
) -> None:
    ledger = _choice_ledger(run, tmp_path, "only", _regressed_input(tmp_path))
    document = json.loads(_policy(tmp_path, 0.1, 0).read_text()) | change
    status, out, err = run(
        [
            "statistics-ledger",
            "--ledger",
            str(ledger),
            *GATE,
            str(_write(tmp_path / "bad-policy.json", document)),
            "--json",
        ]
    )
    assert (status, out) == (ERROR_EXIT, "")
    assert json.loads(err)["reason"] in {"SCHEMA_VALIDATION_FAILED", "INVALID_SYNTHESIS_POLICY"}


# Results whose sources are repeated, missing, or out of design order. Before the
# contract fixed the sources, the ledger accepted these and the synthesis failed
# with an internal error or read the last repeated value.
MISORDERED_SOURCES = (
    ("case_x_repeat", "components", ["repeat", "repeat", "residual"]),
    ("repeat_within_case", "components", ["case", "repeat"]),
    ("case_x_repeat", "components", ["case", "case", "residual"]),
    ("case_x_repeat", "mean_squares", ["case", "residual", "repeat"]),
)


def _misordered_result(
    run: Runner, tmp_path: Path, design: str, field: str, sources: list[str]
) -> dict[str, Any]:
    document = json.loads(CASE_REPEAT_EXAMPLE.read_text()) | {"design": design}
    result = json.loads(
        _reliability_result(run, tmp_path, _write(tmp_path / "scores.json", document)).read_text()
    )
    assert len(result[field]) == len(sources)
    for row, source in zip(result[field], sources, strict=True):
        row["source"] = source
    return cast(dict[str, Any], result)


@pytest.mark.parametrize("design,field,sources", MISORDERED_SOURCES)
def test_schema_refuses_reliability_sources_out_of_design_order(
    run: Runner, tmp_path: Path, design: str, field: str, sources: list[str]
) -> None:
    result = _misordered_result(run, tmp_path, design, field, sources)
    validator = Draft202012Validator(
        json.loads(
            (ROOT / "contracts/statistics_case_repeat_reliability.v1.schema.json").read_text()
        )
    )
    assert not _valid(validator, result)


@pytest.mark.parametrize("design,field,sources", MISORDERED_SOURCES)
def test_ledger_refuses_reliability_sources_out_of_design_order(
    run: Runner, tmp_path: Path, design: str, field: str, sources: list[str]
) -> None:
    result = _misordered_result(run, tmp_path, design, field, sources)
    status, out, err = run(
        [
            "statistics-ledger",
            "--declaration",
            str(_reliability_declaration(tmp_path)),
            "--result",
            str(_write(tmp_path / "misordered.json", result)),
            "--json",
        ]
    )
    assert (status, out) == (ERROR_EXIT, "")
    error = json.loads(err)
    assert (error["code"], error["reason"]) == ("INVALID_INPUT", "SCHEMA_VALIDATION_FAILED")

    # The pure ledger function refuses the same result with a fixed reason.
    document = json.loads(_reliability_declaration(tmp_path).read_text())
    with pytest.raises(StatisticsLedgerError) as caught:
        build_ledger(
            document,
            parse_declaration(document),
            "sha256:" + "0" * 64,
            [SuppliedResult(RELIABILITY_RESULT_SCHEMA, result, "sha256:" + "1" * 64)],
        )
    assert caught.value.code == "CASE_REPEAT_SOURCES_MISMATCH"


@pytest.mark.parametrize("design,field,sources", MISORDERED_SOURCES)
def test_synthesis_refuses_an_edited_reliability_entry(
    run: Runner, tmp_path: Path, design: str, field: str, sources: list[str]
) -> None:
    document = json.loads(CASE_REPEAT_EXAMPLE.read_text()) | {"design": design}
    reliability = _reliability_result(run, tmp_path, _write(tmp_path / "scores.json", document))
    ledger_path = _ledger(run, tmp_path, _reliability_declaration(tmp_path), [reliability])
    ledger = json.loads(ledger_path.read_text())
    entry = ledger["entries"][-1]
    for row, source in zip(entry["result"][field], sources, strict=True):
        row["source"] = source
    # The digest matches the edited result, so only the source check can refuse it.
    entry["result_digest"] = content_digest(entry["result"])
    status, out, err = run(
        ["statistics-ledger", "--ledger", str(_write(tmp_path / "edited.json", ledger)), "--json"]
    )
    assert (status, out) == (ERROR_EXIT, "")
    assert json.loads(err)["code"] == "INVALID_INPUT"

    with pytest.raises(StatisticsLedgerError) as caught:
        check_ledger(ledger, parse_declaration(ledger["declaration"]["document"]))
    assert caught.value.code == "CASE_REPEAT_SOURCES_MISMATCH"
