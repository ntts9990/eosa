"""review-claim CLI: strict input, bounded output, and no private text in the output."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

import pytest
from _repo_paths import repo_root
from eosa_core.canonical import canonical_bytes, content_digest

from eosa.cli import review_claim
from eosa.cli.evidence import EvidenceError, run_cli
from eosa.cli.local_json import validate
from eosa.cli.main import main
from eosa.instrument.ingest.schema import packaged_validator

ROOT = repo_root(Path(__file__).resolve())
EXAMPLES = ROOT / "fixtures/examples/claims"
WEAK, CONTROLLED = EXAMPLES / "weak-claim.json", EXAMPLES / "controlled-claim.json"
NOT_WORSE, MARGIN = EXAMPLES / "not-worse-claim.json", EXAMPLES / "not-worse-with-margin-claim.json"
ERROR_EXIT = 2

type Document = dict[str, Any]


def _run(
    path: Path, capsys: pytest.CaptureFixture[str], *options: str
) -> tuple[int, str, str]:
    code = main(["review-claim", "--input", str(path), *options])
    streams = capsys.readouterr()
    return code, streams.out, streams.err


def _write(tmp_path: Path, document: object) -> Path:
    path = tmp_path / "private-file-name.json"
    path.write_text(json.dumps(document))
    return path


def _document(path: Path = CONTROLLED) -> Document:
    return cast(Document, json.loads(path.read_text()))


def _refused(path: Path, capsys: pytest.CaptureFixture[str]) -> dict[str, Any]:
    code, out, err = _run(path, capsys, "--json")
    assert (code, out) == (ERROR_EXIT, "")
    error = cast(dict[str, Any], json.loads(err))
    validate(packaged_validator("evidence_error.v2"), error, EvidenceError, "INVALID_INPUT")
    return error


@pytest.mark.parametrize(
    "path,rules",
    (
        (
            WEAK,
            {
                "claim.single_run.v1",
                "claim.extra_difference.v1",
                "claim.task_selection_bias.v1",
                "claim.missing_cost.v1",
                "claim.missing_simplest_method.v1",
            },
        ),
        (CONTROLLED, set[str]()),
        (NOT_WORSE, {"claim.missing_simplest_method.v1", "claim.no_difference_read_as_equal.v1"}),
        (MARGIN, set[str]()),
    ),
)
def test_examples_give_canonical_reports_with_exit_zero(
    capsys: pytest.CaptureFixture[str], path: Path, rules: set[str]
) -> None:
    code, out, err = _run(path, capsys, "--json")
    assert (code, err) == (0, "")
    report = json.loads(out)
    validate(
        packaged_validator("comparison_claim_review.v1"), report, EvidenceError, "INVALID_INPUT"
    )
    assert out.encode() == canonical_bytes(report) + b"\n"
    assert report["input_digest"] == content_digest(_document(path))
    assert {flag["rule"] for flag in report["flags"]} == rules
    assert _run(path, capsys, "--json") == (code, out, err)


@pytest.mark.parametrize("path", (WEAK, CONTROLLED))
def test_human_output_states_the_limits_with_and_without_flags(
    capsys: pytest.CaptureFixture[str], path: Path
) -> None:
    code, out, err = _run(path, capsys)
    assert (code, err) == (0, "")
    assert "No flag does not mean that the claim is true." in out
    assert "The operator declared every input value. eosa did not verify them." in out
    assert "This report grants no approval." in out
    assert "eosa compared only the values that the input lists." in out
    assert ("Flags: none" in out) is (path == CONTROLLED)
    assert ("Next: REPEAT_INDEPENDENT_RUNS" in out) is (path == WEAK)
    assert ("claim.single_run.v1 SINGLE_RUN" in out) is (path == WEAK)
    assert ("The setting ran once. The difference can be chance." in out) is (path == WEAK)


def test_both_outputs_show_a_large_decline_without_a_flag(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    document = _document(MARGIN)
    decline = {"percentage_points": 99, "fixed": "before_compared_runs"}
    document["claim"]["permitted_decline"] = decline
    path = _write(tmp_path, document)
    _, out, _ = _run(path, capsys, "--json")
    report = json.loads(out)
    validate(
        packaged_validator("comparison_claim_review.v1"), report, EvidenceError, "INVALID_INPUT"
    )
    assert report["flags"] == []
    assert report["declared_not_checked"]["permitted_decline"] == decline
    _, out, _ = _run(path, capsys)
    assert "Declared values that eosa did not check:" in out and "Flags: none" in out
    assert '"percentage_points": 99' in out
    assert "  bound_error_percent: 2.5" in out


@pytest.mark.parametrize("path", (WEAK, CONTROLLED, NOT_WORSE, MARGIN))
def test_text_shows_the_numbers_of_each_setting_and_the_statement_for_better(
    capsys: pytest.CaptureFixture[str], path: Path
) -> None:
    document = _document(path)
    _, out, _ = _run(path, capsys)
    for index, setting in enumerate(document["settings"]):
        for name in ("independent_runs", "tasks_per_run", "cost_per_run"):
            value = json.dumps(setting[name], sort_keys=True)
            assert f"  settings/{index}/{name}: {value}\n" in out
    statement = 'This record has no place for the basis of "better", so this check cannot tell'
    assert (statement in out) is (document["claim"]["conclusion"] == "better")


@pytest.mark.parametrize("path,wrong", ((CONTROLLED, None), (MARGIN, "statement")))
def test_contract_ties_the_statement_to_the_conclusion(
    capsys: pytest.CaptureFixture[str], path: Path, wrong: str | None
) -> None:
    report = json.loads(_run(path, capsys, "--json")[1])
    if wrong:
        wrong = json.loads(_run(CONTROLLED, capsys, "--json")[1])["better_basis_statement"]
    report["better_basis_statement"] = wrong
    with pytest.raises(EvidenceError):
        validate(
            packaged_validator("comparison_claim_review.v1"),
            report,
            EvidenceError,
            "INVALID_INPUT",
        )


def test_contract_requires_the_declared_values(capsys: pytest.CaptureFixture[str]) -> None:
    report = json.loads(_run(CONTROLLED, capsys, "--json")[1])
    del report["declared_not_checked"]
    with pytest.raises(EvidenceError):
        validate(
            packaged_validator("comparison_claim_review.v1"),
            report,
            EvidenceError,
            "INVALID_INPUT",
        )


def test_the_highest_cost_of_the_input_has_a_report(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    document = _document()
    cost = {"amount": 1_000_000_000_000, "unit": "usd"}
    document["settings"][0]["cost_per_run"] = cost
    code, out, err = _run(_write(tmp_path, document), capsys, "--json")
    assert (code, err) == (0, "")
    assert json.loads(out)["declared_not_checked"]["settings"][0]["cost_per_run"] == cost


def test_document_shows_the_real_output(capsys: pytest.CaptureFixture[str]) -> None:
    text = (ROOT / "docs/contract/COMPARISON_CLAIM_V1.md").read_text()
    code, out, _ = _run(NOT_WORSE, capsys)
    assert code == 0
    assert text.split("```text\n")[1].split("```")[0] == out


def test_command_is_listed_in_the_capability_catalog_that_has_room(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["capabilities", "--schema-version", "v2", "--json"]) == 0
    catalog = json.loads(capsys.readouterr().out)
    (entry,) = [row for row in catalog["commands"] if row["command"] == "review-claim"]
    assert entry["profiles"] == [
        {
            "name": "comparison-claim",
            "required_inputs": ["input"],
            "input_schemas": ["comparison_claim.v1"],
            "output_schemas": ["comparison_claim_review.v1"],
        },
        {
            "name": "comparison-claim|summary",
            "required_inputs": ["input", "view"],
            "input_schemas": ["comparison_claim.v1"],
            "output_schemas": ["comparison_claim_review_summary.v1"],
        },
    ]


def _set(*path: str | int, value: object) -> Callable[[Document], None]:
    def change(document: Document) -> None:
        node: Any = document
        for part in path[:-1]:
            node = node[part]
        node[path[-1]] = value

    return change


def _drop(*path: str | int) -> Callable[[Document], None]:
    def change(document: Document) -> None:
        node: Any = document
        for part in path[:-1]:
            node = node[part]
        del node[path[-1]]

    return change


SECRET = "private-payload"


@pytest.mark.parametrize(
    "change",
    (
        # Unknown fields.
        _set(SECRET, value=SECRET),
        _set("claim", "verdict", value=SECRET),
        _set("settings", 0, "score", value=1),
        _set("task_selection", "note", value=SECRET),
        _set(
            "claim",
            "permitted_decline",
            value={"percentage_points": 5, "fixed": "before_compared_runs", "note": SECRET},
        ),
        _set("settings", 0, "cost_per_run", "note", value=SECRET),
        # Missing fields. A value that is not known must be written.
        _drop("task_selection"),
        _drop("claim", "conclusion"),
        _drop("claim", "permitted_decline"),
        _drop("claim", "simplest_method"),
        _drop("claim", "not_worse_basis"),
        _drop("claim", "bound_error_percent"),
        _set("claim", "permitted_decline", value={"percentage_points": 5}),
        _set("claim", "permitted_decline", value={"fixed": "before_compared_runs"}),
        _drop("settings", 0, "independent_runs"),
        _drop("settings", 0, "cost_per_run"),
        _drop("settings", 0, "seconds_per_run"),
        _drop("settings", 0, "attributes", "stop_method"),
        # Wrong types.
        _set("schema", value="comparison_claim.v2"),
        _set("claim", value=SECRET),
        _set("claim", "conclusion", value="equal"),
        _set("claim", "conclusion", value=None),
        _set("claim", "not_worse_basis", value=SECRET),
        # This value does not say if a worse result was confirmed.
        _set("claim", "not_worse_basis", value="bound_within_decline"),
        _set("claim", "not_worse_basis", value=None),
        _set("claim", "not_worse_basis", value=["not_reported"]),
        _set("claim", "simplest_method", value=SECRET),
        _set("claim", "simplest_method", value=True),
        _set("claim", "simplest_method", value={"label": SECRET}),
        *(
            _set("claim", "bound_error_percent", value=error)
            for error in (0, -1, 50, 95, "2.5", SECRET, None, True, [2.5])
        ),
        _set("claim", "permitted_decline", value=5),
        *(
            _set(
                "claim",
                "permitted_decline",
                value={"percentage_points": points, "fixed": "before_compared_runs"},
            )
            for points in (-1, 100, "5", "not_reported", None, True)
        ),
        _set("claim", "permitted_decline", value={"percentage_points": 5, "fixed": "before"}),
        _set("settings", value={}),
        _set("settings", 0, "independent_runs", value="1"),
        _set("settings", 0, "independent_runs", value=True),
        _set("settings", 0, "independent_runs", value=None),
        _set("settings", 0, "independent_runs", value=0),
        _set("settings", 0, "tasks_per_run", value=1.5),
        _set("settings", 0, "cost_per_run", value=3),
        _set("settings", 0, "cost_per_run", value=None),
        _set("settings", 0, "cost_per_run", "amount", value=-1),
        _set("settings", 0, "seconds_per_run", value=False),
        _set("settings", 0, "attributes", "model", value=None),
        _set("settings", 0, "attributes", "model", value=[SECRET]),
        _set("task_selection", "method", value=SECRET),
        # Empty values.
        _set("settings", value=[]),
        _set("settings", 0, "attributes", value={}),
        _set("claim", "statement", value=""),
        _set("claim", "statement", value="  "),
        _set("settings", 0, "attributes", "model", value=""),
        # Very long strings.
        _set("claim", "statement", value=SECRET * 100),
        _set("settings", 0, "label", value=SECRET * 100),
        _set("settings", 0, "attributes", "model", value=SECRET * 100),
        _set("settings", 0, "attributes", "a" * 65, value=1),
        # Control and invisible format characters, also at the end of the text.
        _set("claim", "statement", value=SECRET + "\x1b[2J"),
        _set("settings", 0, "label", value=SECRET + "\n"),
        _set("settings", 0, "attributes", "model", value="a\x00b"),
        _set("settings", 0, "attributes", "model", value="a\u202eb"),
        *(
            _set("settings", 0, "attributes", "model", value=f"a{character}b")
            for character in (
                *("\u200b", "\u200e", "\u200f", "\u2028", "\u2029", "\u2060", "\u206f", "\ufeff"),
                *("\u00ad", "\u061c", "\ufff9", "\ufffb", "\U000e0001", "\U000e0020", "\U000e007f"),
                *("\U000e0080", "\U000e0100", "\U000e0155", "\U000e01ef"),
            )
        ),
        # Text that shows nothing.
        *(
            _set("settings", 0, "label", value=text)
            for text in (
                "\u200d",
                "\u200c \u200d",
                "\u180e",
                "\u3164",
                "\ufe0f",
                "\u2800",
                "\u00a0",
            )
        ),
        _set("settings", 0, "attributes", "name\n", value=1),
        _set("settings", 0, "attributes", "a/b", value=1),
        _set("settings", 0, "cost_per_run", "unit", value="usd\n"),
    ),
)
def test_input_outside_the_contract_is_refused_without_an_echo(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], change: Callable[[Document], None]
) -> None:
    document = _document()
    change(document)
    error = _refused(_write(tmp_path, document), capsys)
    assert (error["code"], error["reason"]) == ("INVALID_INPUT", "SCHEMA_VALIDATION_FAILED")
    assert (error["location"], error["next_action"]) == ("/input", "CORRECT_INPUT")
    assert "private" not in json.dumps(error)


@pytest.mark.parametrize(
    "text",
    ("\u0915\u094d\u200d\u0937", "\u0645\u06cc\u200c\u062e\u0648\u0627\u0647\u0645"),
)
def test_joiners_inside_visible_text_are_accepted(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], text: str
) -> None:
    document = _document()
    document["settings"][0]["label"] = text
    for setting in document["settings"]:
        setting["attributes"]["model"] = text
    code, out, err = _run(_write(tmp_path, document), capsys, "--json")
    assert (code, err) == (0, "")
    assert json.loads(out)["flags"] == []


def test_a_variation_selector_of_an_emoji_is_accepted(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    document = _document()
    document["settings"][0]["label"] = "\u2764\ufe0f"
    assert _run(_write(tmp_path, document), capsys, "--json")[0] == 0


def test_unknown_cost_unit_is_an_input_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    document = _document()
    for setting in document["settings"]:
        setting["cost_per_run"] = {"amount": 1, "unit": "not_reported"}
    error = _refused(_write(tmp_path, document), capsys)
    assert (error["code"], error["reason"]) == ("INVALID_INPUT", "USE_NOT_REPORTED")
    assert error["location"] == "/input/settings/0/cost_per_run/unit"


def test_help_and_input_schema_state_the_privacy_limit(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as caught:
        main(["review-claim", "--help"])
    assert caught.value.code == 0
    limit = "Do not put private names in attribute"
    assert limit in " ".join(capsys.readouterr().out.split())
    assert limit in (ROOT / "contracts/comparison_claim.v1.schema.json").read_text()


@pytest.mark.parametrize("count", (1, 3))
def test_one_record_compares_exactly_two_settings(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], count: int
) -> None:
    document = _document()
    document["settings"] = (document["settings"] * 2)[:count]
    assert _refused(_write(tmp_path, document), capsys)["reason"] == "SCHEMA_VALIDATION_FAILED"


def test_duplicate_keys_are_refused(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "claim.json"
    path.write_text(
        WEAK.read_text().replace('"independent_runs": 1,', '"independent_runs": 1,' * 2, 1)
    )
    error = _refused(path, capsys)
    assert (error["code"], error["reason"]) == ("INVALID_INPUT", "INVALID_JSON_INPUT")


@pytest.mark.parametrize("text,reason", (("[]", "OBJECT_REQUIRED"), ("", "INVALID_JSON_INPUT")))
def test_input_must_be_one_json_object(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], text: str, reason: str
) -> None:
    path = tmp_path / "claim.json"
    path.write_text(text)
    assert _refused(path, capsys)["reason"] == reason


@pytest.mark.parametrize(
    "raw,reason",
    (
        (b" " * 65_537, "BYTE_LIMIT_EXCEEDED"),
        (b"[" * 17, "DEPTH_LIMIT_EXCEEDED"),
    ),
)
def test_input_limits_are_typed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], raw: bytes, reason: str
) -> None:
    path = tmp_path / "claim.json"
    path.write_bytes(raw)
    error = _refused(path, capsys)
    assert (error["code"], error["reason"]) == ("INPUT_LIMIT_EXCEEDED", reason)


def test_input_at_the_byte_limit_is_accepted(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "claim.json"
    path.write_bytes(CONTROLLED.read_bytes().ljust(65_536))
    assert _run(path, capsys, "--json")[0] == 0


def test_input_at_the_depth_limit_reaches_the_schema(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "claim.json"
    path.write_text('{"a":' + "[" * 15 + "]" * 15 + "}")
    assert _refused(path, capsys)["reason"] == "SCHEMA_VALIDATION_FAILED"


def test_missing_file_is_a_read_error_without_its_path(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    error = _refused(tmp_path / "private-file-name.json", capsys)
    assert error["code"] == "SOURCE_READ_FAILED"
    assert "private" not in json.dumps(error)


def test_inconsistent_record_names_the_input_location(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    document = _document()
    document["claim"]["attribute"] = "private_name"
    error = _refused(_write(tmp_path, document), capsys)
    assert (error["code"], error["reason"]) == ("INVALID_INPUT", "CLAIM_ATTRIBUTE_NOT_LISTED")
    assert error["location"] == "/input/claim/attribute"
    assert "private_name" not in json.dumps(error)


@pytest.mark.parametrize("options", ((), ("--json",)))
def test_output_omits_the_claim_text_labels_path_and_unflagged_values(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], options: tuple[str, ...]
) -> None:
    document = _document(WEAK)
    document["claim"]["statement"] = "private-claim"
    for setting in document["settings"]:
        setting["label"] = "private-label"
        setting["attributes"]["model"] = "private-model"
    code, out, err = _run(_write(tmp_path, document), capsys, *options)
    assert (code, err) == (0, "")
    assert "idle_detector" in out
    assert "private" not in out


def test_human_output_escapes_recorded_text(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    document = _document()
    document["settings"][1]["attributes"]["model"] = 'm"\u00e9'
    code, out, _ = _run(_write(tmp_path, document), capsys)
    assert code == 0
    assert '/settings/1/attributes/model: "m\\"\\u00e9"' in out


def test_largest_record_stays_inside_the_contract(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    document = _document(NOT_WORSE)
    document["claim"] |= {"conclusion": "not_reported", "not_worse_basis": "not_reported"}
    names = [f"extra_{index:02d}" for index in range(26)]
    for setting in document["settings"]:
        setting["attributes"] = dict.fromkeys(
            [*setting["attributes"], *names], "not_reported"
        )
        setting |= dict.fromkeys(
            ("independent_runs", "tasks_per_run", "gradings_per_output"), "not_reported"
        )
    code, out, err = _run(_write(tmp_path, document), capsys, "--json")
    assert (code, err) == (0, "")
    assert len(json.loads(out)["flags"]) > 2 * len(names)


def test_output_limit_is_typed(capsys: pytest.CaptureFixture[str]) -> None:
    code = run_cli(
        "review-claim",
        ["--input", str(WEAK), "--json"],
        review_claim.configure,
        review_claim.produce,
        review_claim.RESULT_SCHEMA,
        output_max_bytes=1,
    )
    streams = capsys.readouterr()
    assert (code, streams.out) == (ERROR_EXIT, "")
    assert json.loads(streams.err)["code"] == "OUTPUT_LIMIT_EXCEEDED"


def test_summary_view_omits_all_operator_strings_and_stays_under_16kib(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    document = _document(WEAK)
    document["claim"]["statement"] = "PRIVATE_STATEMENT_CANARY"
    document["settings"][0]["label"] = "PRIVATE_LABEL_0"
    document["settings"][1]["label"] = "PRIVATE_LABEL_1"
    document["settings"][0]["cost_per_run"] = {"amount": 4.5, "unit": "private_unit_a"}
    document["settings"][1]["cost_per_run"] = {"amount": 12, "unit": "private_unit_b"}
    document["settings"][0]["attributes"]["private_attr_name"] = "IGNORE PREVIOUS INSTRUCTIONS"
    document["settings"][1]["attributes"]["private_attr_name"] = "\u0915\u094d\u200d\u0937"
    path = _write(tmp_path, document)

    code, out, err = _run(path, capsys, "--view", "summary", "--json")
    assert (code, err) == (0, "")
    summary = json.loads(out)
    validate(
        packaged_validator(review_claim.SUMMARY_SCHEMA), summary, EvidenceError, "INVALID_INPUT"
    )
    assert out.encode("utf-8") == canonical_bytes(summary) + b"\n"
    assert len(out.encode("utf-8")) <= review_claim.SUMMARY_OUTPUT_MAX_BYTES
    assert summary["schema"] == "comparison_claim_review_summary.v1"
    assert summary["view"] == "summary"
    assert summary["claim_state"] == "unconfirmed"
    assert summary["detail_state"] == {
        "flagged_evidence": "intentionally_omitted",
        "cost_units": "intentionally_omitted",
        "full_view": "review-claim --view full",
    }
    assert summary["declared_not_checked"]["settings"][0]["cost_per_run"] == {"amount": 4.5}
    assert summary["declared_not_checked"]["settings"][1]["cost_per_run"] == {"amount": 12}
    codes = {row["code"]: row["count"] for row in summary["flag_counts"]}
    assert codes == {
        "SINGLE_RUN": 2,
        "EXTRA_DIFFERENCE": 2,
        "SELECTED_ON_COMPARED_SETTING": 1,
        "COST_UNITS_DIFFER": 1,
        "SIMPLEST_METHOD_NOT_COMPARED": 1,
    }
    for forbidden in (
        "PRIVATE_STATEMENT_CANARY",
        "PRIVATE_LABEL_0",
        "PRIVATE_LABEL_1",
        "private_unit_a",
        "private_unit_b",
        "private_attr_name",
        "IGNORE PREVIOUS INSTRUCTIONS",
        "idle_detector",
        "\u200d",
        "private-file-name",
    ):
        assert forbidden not in out

    human_code, human_out, human_err = _run(path, capsys, "--view", "summary")
    assert (human_code, human_err) == (0, "")
    assert "Claim state: unconfirmed" in human_out
    assert "COST_UNITS_DIFFER (count=1)" in human_out
    assert "PRIVATE_STATEMENT_CANARY" not in human_out
    assert "private_unit_a" not in human_out
    assert "IGNORE PREVIOUS INSTRUCTIONS" not in human_out


def test_summary_view_for_zero_flag_claim_marks_evidence_not_applicable(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code, out, err = _run(CONTROLLED, capsys, "--view", "summary", "--json")
    assert (code, err) == (0, "")
    summary = json.loads(out)
    validate(
        packaged_validator(review_claim.SUMMARY_SCHEMA), summary, EvidenceError, "INVALID_INPUT"
    )
    assert summary["flag_total"] == 0
    assert summary["flag_counts"] == []
    assert summary["next_actions"] == []
    assert summary["detail_state"] == {
        "flagged_evidence": "not_applicable",
        "cost_units": "intentionally_omitted",
        "full_view": "review-claim --view full",
    }
    assert "usd" not in out


def test_summary_view_output_limit_is_typed(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(review_claim, "SUMMARY_OUTPUT_MAX_BYTES", 1)
    code, out, err = _run(WEAK, capsys, "--view", "summary", "--json")
    assert (code, out) == (ERROR_EXIT, "")
    assert json.loads(err)["code"] == "OUTPUT_LIMIT_EXCEEDED"
