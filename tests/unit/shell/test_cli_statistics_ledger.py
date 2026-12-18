"""statistics-ledger: wrap existing statistics results and synthesize one conclusion."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

import pytest
from _repo_paths import repo_root
from jsonschema import Draft202012Validator

from eosa.cli.evidence import EvidenceError
from eosa.cli.local_json import validate
from eosa.cli.main import main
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
    validate(packaged_validator("statistics_ledger.v1"), ledger, EvidenceError, "INVALID_INPUT")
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
        argv += ["--policy", str(policy)]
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
        "--policy",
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
        "HARM_VIOLATIONS_ABOVE_LIMIT",
    ]
    assert [goal["finding"] for goal in report["goals"]] == [
        "harm_established",
        "harm_established",
    ]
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
    # The interval is [-1/12, 1/2]. A margin of 0.25 keeps it above the harm line.
    report = _synthesis(run, ledger, _policy(tmp_path, 0.25, 12))
    assert report["conclusion"] == "needs_human_review"
    assert report["reasons"] == ["HUMAN_DECISION_REQUIRED"]
    assert [goal["finding"] for goal in report["goals"]] == ["no_harm_found", "no_harm_found"]
    crossing = _synthesis(run, ledger, _policy(tmp_path, 0.05, None))
    assert crossing["reasons"] == [
        "INTERVAL_CROSSES_MARGIN",
        "NO_HARM_CRITERION",
        "HUMAN_DECISION_REQUIRED",
    ]
    no_policy = _synthesis(run, ledger)
    assert no_policy["policy"] is None
    assert no_policy["reasons"] == ["NO_HARM_CRITERION", "HUMAN_DECISION_REQUIRED"]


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
    }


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
    assert _valid(validator, review | {"reasons": ["HUMAN_DECISION_REQUIRED"]})
    assert not _valid(validator, report | {"reasons": ["HUMAN_DECISION_REQUIRED"]})


def _reason_enum(name: str) -> list[object]:
    schema = json.loads((ROOT / "contracts" / name).read_text())
    return cast(list[object], schema["properties"]["reason"]["enum"])


def test_schema_method_reason_is_a_result_reason_or_result_not_supplied() -> None:
    schema = _synthesis_schema()
    reason = schema["properties"]["methods"]["items"]["properties"]["result_reason"]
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
