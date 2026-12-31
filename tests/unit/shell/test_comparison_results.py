"""The results of version 2 of the paired input: what they say, and that they agree."""

from __future__ import annotations

import copy
import json
import random
from pathlib import Path
from typing import Any

import pytest
from _comparison_inputs import (
    SEED,
    Document,
    groups_of,
    paired_input,
    refusal,
    result,
    write,
)
from _repo_paths import repo_root

from eosa.instrument.evidence.common_paired import INPUT_SCHEMA, MAX_CASES
from eosa.instrument.evidence.paired_input import INPUT_SCHEMA_V2, REASONS_V2, VALUE_NAMES
from eosa.instrument.evidence.paired_outcomes import (
    GROUPED_REPORT,
    GROUPED_RESULT,
    PAIRED_REPORT,
    PAIRED_RESULT,
    OutcomesError,
    outcome_rows,
    outcomes_agree,
    read_units,
    result_units,
)
from eosa.instrument.evidence.statistics_blanks import result_reason_counts, split_counts_hold
from scripts.build_comparison_question_contracts import build_contracts

ROOT = repo_root(Path(__file__).resolve())
REASONS = [reason for reasons in REASONS_V2.values() for reason in sorted(reasons)]
MIXED = [
    ("pass", "pass"), ("pass", "fail"), ("fail", "pass"), ("fail", "fail"), ("pass", "pass"),
    ("agent_build", "unplanned_image"), ("agent_timeout", "infra"), ("pass", "agent_timeout"),
]


def _policy(folder: Path, source: Path, *more: object) -> Path:
    grouped = "--groups" in more
    flags = ("--independent-clusters", "--cluster-sign-flip-invariance") if grouped else (
        "--independent-units", "--sign-flip-invariance"
    )
    return write(folder / "policy.json", result(
        "paired", "--input", source, "--make-policy", "--seed-hex", SEED, "--replicates", 64,
        *flags, "--fixed-sample", "--pre-outcome-uniform-sampling", *more,
    ))


def _paired(folder: Path, document: Document) -> Document:
    source = write(folder / "input.json", document)
    return result("paired", "--input", source, "--policy", _policy(folder, source))


def _grouped(folder: Path, document: Document, sizes: list[int]) -> Document:
    source = write(folder / "input.json", document)
    groups = write(folder / "groups.json", groups_of(document, source, sizes))
    policy = _policy(folder, source, "--groups", groups)
    return result("paired", "--input", source, "--groups", groups, "--policy", policy)


def _rare(folder: Path, document: Document, arm: str, value: int) -> Document:
    source = write(folder / "input.json", document)
    policy = write(folder / "rare.json", {
        "schema": "rare_violation_policy.v1", "arm": arm, "violation_value": value,
        "confidence": 0.95, "independent_units": True,
    })
    return result("rare", "--input", source, "--policy", policy)


def test_the_script_makes_each_contract() -> None:
    for name, document in build_contracts().items():
        path = ROOT / f"contracts/{name}.schema.json"
        assert json.loads(path.read_text(encoding="utf-8")) == document, name


def test_a_paired_result_has_the_facts_and_the_outcomes(tmp_path: Path) -> None:
    report = _paired(tmp_path, paired_input(MIXED, mixed_order_kept=None, source="external"))
    assert (report["schema"], report["result"]["schema"]) == (PAIRED_REPORT, PAIRED_RESULT)
    assert report["paired_input"] == {
        "schema": INPUT_SCHEMA_V2, "one_means": "pass", "mixed_order_kept": None,
        "source": "external",
    }
    assert report["result"]["reasons"] == ["primary_unavailable"]
    rows = report["result"]["outcomes"]["units"]
    assert {"count": 2, "planned_cases": 1, "outcomes": [
        {"baseline": "pass", "candidate": "pass", "cases": 1}
    ]} in rows
    assert sum(row["count"] for row in rows) == len(MIXED)
    assert "case-0" not in json.dumps(report)
    assert outcomes_agree(report)


@pytest.mark.parametrize("cases", [8, 20])
def test_a_measured_result_says_the_smallest_p_only_for_monte_carlo(
    tmp_path: Path, cases: int
) -> None:
    pairs = [("pass", "pass"), ("fail", "pass")] * (cases // 2)
    report = _paired(tmp_path, paired_input(pairs))["result"]
    assert (report["state"], report["reason"], report["reasons"]) == ("measured", None, [])
    exact = report["test"]["mode"] == "exact"
    assert exact is (cases == 8)  # noqa: PLR2004
    assert (report["test"]["smallest_reachable_p"] is None) is exact


def test_a_grouped_result_keeps_the_units(tmp_path: Path) -> None:
    pairs = [("pass", "fail"), ("pass", "pass")] * 3 + [("agent_build", "pass")]
    report = _grouped(tmp_path, paired_input(pairs), [2, 2, 2, 1])
    assert (report["schema"], report["result"]["schema"]) == (GROUPED_REPORT, GROUPED_RESULT)
    assert report["result"]["outcomes"]["units"] == [
        {"count": 1, "planned_cases": 1, "outcomes": [
            {"baseline": "agent_build", "candidate": "pass", "cases": 1},
        ]},
        {"count": 3, "planned_cases": 2, "outcomes": [
            {"baseline": "pass", "candidate": "fail", "cases": 1},
            {"baseline": "pass", "candidate": "pass", "cases": 1},
        ]},
    ]
    assert outcomes_agree(report)


@pytest.mark.parametrize("one_means", VALUE_NAMES)
def test_the_units_come_back_with_each_reason(one_means: str) -> None:
    """Make random groups. Reading the rows gives the same units, without the names."""
    draw = random.Random(11)
    names = [*VALUE_NAMES[one_means], *REASONS]
    from eosa.instrument.evidence.common_paired import Case  # noqa: PLC0415
    from eosa.instrument.evidence.paired_input import named_slot  # noqa: PLC0415

    for _ in range(50):
        units = [
            [
                Case("c", *(named_slot(draw.choice(names), one_means) for _ in range(2)))
                for _ in range(draw.randint(1, 6))
            ]
            for _ in range(draw.randint(1, 30))
        ]
        rows = outcome_rows(units, one_means)
        again = read_units(rows, one_means)
        assert outcome_rows(again, one_means) == rows
        assert sorted(map(len, again)) == sorted(map(len, units))
        assert len({case.case_id for unit in again for case in unit}) == sum(map(len, units))


def _edits(report: Document) -> dict[str, Document]:
    names = (
        "one more pass", "another reason", "more cases", "more in one row", "another order",
        "one row two times", "another meaning",
    )
    documents = {name: copy.deepcopy(report) for name in names}
    result = {name: document["result"] for name, document in documents.items()}
    units: dict[str, list[Document]] = {
        name: value["outcomes"]["units"] for name, value in result.items()
    }
    result["one more pass"]["counts"]["complete_cases"] = 1
    units["another reason"][0]["outcomes"][0]["baseline"] = "infra"
    units["more cases"][0]["count"] = MAX_CASES
    units["more in one row"][0]["outcomes"][0]["cases"] = 9
    units["another order"].reverse()
    units["one row two times"].append(units["one row two times"][0])
    units["another meaning"][0]["outcomes"][0]["candidate"] = "bad_event"
    return documents


def test_an_edited_result_does_not_agree(tmp_path: Path) -> None:
    (tmp_path / "cases").mkdir()
    single = _paired(tmp_path / "cases", paired_input(MIXED))
    grouped = _grouped(tmp_path, paired_input(MIXED), [3, 3, 2])
    for report in (single, grouped):
        for name, document in _edits(report).items():
            try:
                assert not outcomes_agree(document), name
            except OutcomesError:
                continue


def test_a_result_of_version_1_has_no_outcomes(tmp_path: Path) -> None:
    document = paired_input([("pass", "pass"), ("pass", "fail")])
    document["schema"] = INPUT_SCHEMA
    for name in ("one_means", "mixed_order_kept", "source"):
        del document[name]
    cases: list[Document] = document["cases"]
    for case in cases:
        del case["baseline"]["run"], case["candidate"]["run"]
    report = _paired(tmp_path, document)
    assert report["schema"] == "goppi_eosa.paired_binary_common_report.v1"
    assert result_units(report) is None


def test_bounds_say_what_the_input_said(tmp_path: Path) -> None:
    source = write(tmp_path / "input.json", paired_input(MIXED))
    report = result("bounds", "--input", source)
    assert report["schema"] == "paired_missingness_bounds.v2"
    assert report["paired_input"]["one_means"] == "pass"
    assert (report["bounds"]["lower_numerator"], report["bounds"]["upper_numerator"]) == (-3, 2)


@pytest.mark.parametrize("arm", ["baseline", "candidate"])
def test_failures_with_a_reason_count_against_right_answers(tmp_path: Path, arm: str) -> None:
    report = _rare(tmp_path, paired_input(MIXED), arm, 0)
    assert report["schema"] == "rare_violation_upper.v5"
    old, new = report["counts"]["baseline"], report["counts"]["candidate"]
    assert (old["observed_failures"], old["blanks"]) == (4, 0)
    assert (new["observed_failures"], new["blanks"]) == (4, 1)
    assert {"reason": "unplanned_image", "count": 1} in new["endpoint_failures_by_reason"]
    assert result_reason_counts(report)["missing", "unplanned_image"] == 1
    assert split_counts_hold(report)


def test_the_same_reasons_are_blanks_for_bad_events(tmp_path: Path) -> None:
    pairs = [
        ("no_bad_event", "bad_event"), ("no_bad_event", "no_bad_event"),
        ("agent_build", "unplanned_image"), ("agent_timeout", "infra"),
    ]
    report = _rare(tmp_path, paired_input(pairs, "bad_event"), "candidate", 1)
    old, new = report["counts"]["baseline"], report["counts"]["candidate"]
    assert (old["observed_failures"], old["blanks"]) == (0, 2)
    assert (new["observed_failures"], new["blanks"]) == (1, 2)
    assert split_counts_hold(report)


def test_the_grouped_limit_and_the_judge_say_what_the_input_said(tmp_path: Path) -> None:
    document = paired_input(MIXED)
    source = write(tmp_path / "input.json", document)
    cases: list[Document] = document["cases"]
    names = [case["case_id"] for case in cases]
    groups = write(tmp_path / "groups.json", groups_of(document, source, [3, 3, 2], strata=[
        {"stratum": "known_good", "label_source": "reference_label", "case_ids": names[:4]},
        {"stratum": "known_bad", "label_source": "reference_label", "case_ids": names[4:]},
    ]))
    rare = write(tmp_path / "rare.json", {
        "schema": "rare_violation_policy.v2", "arm": "candidate", "violation_value": 0,
        "confidence": 0.95, "dependence": "clustered", "independent_clusters": True,
        "stratum": None,
    })
    limit = result("rare", "--input", source, "--groups", groups, "--policy", rare)
    assert limit["schema"] == "rare_violation_upper.v6"
    assert limit["counts"]["candidate"]["observed_failures"] == 4  # noqa: PLR2004
    assert split_counts_hold(limit)
    judge = write(tmp_path / "judge.json", {
        "schema": "judge_validity_policy.v1", "known_good_expected": 1, "known_bad_expected": 0,
        "confidence": 0.95, "dependence": "clustered", "independent_clusters": True,
    })
    labels = result("judge", "--input", source, "--groups", groups, "--policy", judge)
    assert labels["schema"] == "judge_validity_known_label.v2"
    assert limit["paired_input"] == labels["paired_input"]
    judge_float = write(tmp_path / "judge-float.json", {
        "schema": "judge_validity_policy.v1", "known_good_expected": 1.0, "known_bad_expected": 0.0,
        "confidence": 0.95, "dependence": "clustered", "independent_clusters": True,
    })
    labels_float = result("judge", "--input", source, "--groups", groups, "--policy", judge_float)
    assert labels_float["schema"] == "judge_validity_known_label.v2"


def test_a_limit_on_the_good_outcome_is_refused(tmp_path: Path) -> None:
    source = write(tmp_path / "input.json", paired_input(MIXED))
    policy = write(tmp_path / "rare.json", {
        "schema": "rare_violation_policy.v1", "arm": "candidate", "violation_value": 1,
        "confidence": 0.95, "independent_units": True,
    })
    error = refusal("rare", "--input", source, "--policy", policy)
    assert (error["schema"], error["reason"], error["location"]) == (
        "evidence_error.v4", "OUTCOME_MEANING_MISMATCH", "/policy/violation_value"
    )
    assert error["message"] == "`one_means` does not agree with `violation_value`"


@pytest.mark.parametrize(
    "schema", [None, "private.v99", ["private"], "statistics_synthesis_policy.v4"]
)
def test_unknown_paired_version_precedes_the_form(tmp_path: Path, schema: object) -> None:
    document = {} if schema is None else {"schema": schema}
    source = write(tmp_path / "input.json", document)
    error = refusal("bounds", "--input", source)
    assert (error["reason"], error["location"]) == ("VERSION_NOT_READ", "/input")
    assert "private" not in json.dumps(error)


def test_a_refused_input_says_what_to_write(tmp_path: Path) -> None:
    from eosa.instrument.ingest.schema import packaged_validator  # noqa: PLC0415

    document = paired_input(MIXED)
    source = write(tmp_path / "input.json", document | {"one_means": "good"})
    error = refusal("bounds", "--input", source)
    assert error["reason"] == "OUTCOME_MEANING_REQUIRED"
    assert error["message"] == "write `pass` or `bad_event` in `one_means`"
    write(source, document | {"source": "secret-name"})
    form = refusal("bounds", "--input", source)
    assert form["reason"] == "RECORD_FORM_INVALID"
    assert form["schema_failure"]["path"] == "/source"
    assert "secret-name" not in json.dumps(form)
    validator: Any = packaged_validator("evidence_error.v4")
    for payload in (error, form):
        validator.validate(payload)
