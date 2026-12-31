"""What statistics-select says before a run agrees with the decision after the run."""

from __future__ import annotations

import json
import math
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any, cast

import pytest
from _repo_paths import repo_root
from test_statistics_decision_rules import (
    SEED,
    Bench,
    _violations,  # pyright: ignore[reportPrivateUsage]
)

from eosa.cli.evidence import EvidenceError
from eosa.cli.local_json import validate
from eosa.cli.main import main
from eosa.instrument.evidence.common_paired import (
    MAX_DEFAULT_POLICY_CASES,
    MAX_MEASURED_CASES,
    MIN_REPLICATES,
    CommonPairedError,
    generate_common_policy,
)
from eosa.instrument.evidence.paired_decision import (
    DECISION_ERROR,
    PairedDecision,
    PairedUnit,
    decide_paired_difference,
)
from eosa.instrument.ingest.schema import packaged_validator
from eosa.instrument.service.rare_violation import exact_upper_limit

GOALS = ("compare_versions", "violation_rate")
ERROR_EXIT = 2
SIX_PAIR_LIMIT = 0.52
CONFIDENCE = 0.95
MARGINS = {0.05: 86, 0.1: 42, 0.2: 20, 0.3: 13}


@pytest.fixture
def bench(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> Bench:
    return Bench(tmp_path, capsys)


def _declare(
    bench: Bench,
    cases: int,
    *,
    complete: int | None = None,
    dependence: str | None = None,
    clusters: int | None = None,
    strata: dict[str, int] | None = None,
) -> str:
    missing = 0 if complete is None else cases - complete
    pairs = [(1, 1)] * (cases - missing) + [(1, None)] * missing
    path = bench.declaration(
        pairs, "compare_versions", dependence=dependence, clusters=clusters, strata=strata
    )
    return bench.write("declaration.json", bench.load(path) | {"goals": list(GOALS)})


def _select(bench: Bench, declaration: str) -> tuple[dict[str, Any], dict[str, Any], str]:
    """Return both previews and the human summary of one declaration."""
    report = bench.load(
        bench.run("selection.json", "statistics-select", "--input", declaration)
    )
    texts: list[str] = []
    for view in ("full", "summary"):
        assert main(["statistics-select", "--input", declaration, "--view", view]) == 0
        texts.append(bench.capsys.readouterr().out)
    summary = texts[1]
    assert summary[summary.index("Before the run,"):] in texts[0]
    goals = {goal["goal"]: goal for goal in report["goals"]}
    return (
        goals["compare_versions"]["no_change_preview"],
        goals["violation_rate"]["zero_count_preview"],
        summary,
    )


def _unchanged(sizes: Sequence[int], margin: float) -> PairedDecision:
    return decide_paired_difference(
        [PairedUnit(size, 0, 0) for size in sizes],
        independence_declared=True,
        threshold=-margin,
        error_per_direction=DECISION_ERROR,
        exact_upper=exact_upper_limit,
    )


def _shown_points(summary: str) -> str:
    match = re.search(r"not worse by more than (\S+) percentage points\.", summary)
    assert match is not None
    return match.group(1)


def _check_limit(sizes: Sequence[int], shown: str, limit: float) -> None:
    """The shown margin gives a finding, and one step of its second digit below does not."""
    assert float(shown) / 100 == pytest.approx(limit, rel=1e-12)
    lower = _unchanged(sizes, limit).lower
    assert lower is not None and limit >= -lower
    # A limit such as 0.1 comes from a smaller number, so its step is the smaller one.
    step = 10.0 ** (math.floor(math.log10(limit * (1 - 1e-9))) - 1)
    assert _unchanged(sizes, limit).state == "at_or_above"
    assert _unchanged(sizes, limit - step).state == "withheld"


@pytest.mark.parametrize(
    "cases, shown",
    ((2, "89"), (6, "52"), (12, "31"), (20, "20"), (42, "10"), (86, "5"), (7_812, "0.057")),
)
def test_the_shown_limit_is_the_smallest_margin_that_the_rule_supports(
    bench: Bench, cases: int, shown: str
) -> None:
    preview, _, summary = _select(bench, _declare(bench, cases))
    assert (preview["state"], preview["reason"], preview["unit"]) == ("available", None, "case")
    assert preview["independent_units"] == cases
    assert _shown_points(summary) == shown
    sentence = f"eosa can say at most: not worse by more than {shown} percentage points."
    assert f"If no pair changes and no outcome is missing, {sentence}" in summary
    assert "Do not take it from this limit." in summary
    assert ("--make-policy" in summary) == (cases > MAX_DEFAULT_POLICY_CASES)
    _check_limit([1] * cases, shown, preview["largest_possible_regression"])


def test_the_shown_number_is_never_smaller_than_the_limit_of_the_rule() -> None:
    from eosa.cli.statistics_preview_text import points
    from eosa.instrument.evidence.statistics_preview import round_up

    for cases in (*range(1, 130), 999, 1_000, 5_000, 9_999):
        lower = _unchanged([1] * cases, 0.5).lower
        assert lower is not None
        limit = round_up(-lower)
        assert -lower <= limit <= -lower * 1.1
        _check_limit([1] * cases, points(limit), limit)
    assert (round_up(1.0), points(round_up(0.991))) == (1.0, "100")


def test_each_shown_number_of_pairs_is_the_first_with_the_finding(bench: Bench) -> None:
    preview, _, summary = _select(bench, _declare(bench, 6))
    rows = {row["harm_margin"]: row["minimum_units"] for row in preview["minimum_unchanged_units"]}
    assert rows == {0: None} | MARGINS
    assert (
        "Smallest number of pairs that the rule of eosa needs for a margin in percentage points, "
        "if no pair changes: 86 for 5, 42 for 10, 20 for 20, 13 for 30."
    ) in summary
    for margin, needed in MARGINS.items():
        assert _unchanged([1] * needed, margin).state == "at_or_above"
        assert _unchanged([1] * (needed - 1), margin).state == "withheld"


@pytest.mark.parametrize("guide", ("docs/GUIDE.md", "docs/GUIDE.ko.md"))
def test_the_guide_shows_the_real_output(bench: Bench, guide: str) -> None:
    text = (repo_root(Path(__file__).resolve()) / guide).read_text()
    document = re.search(
        r"declaration\.json\" <<'JSON'\n(\{\"schema\": \"statistics_selection_input.*?)\nJSON\n",
        text,
        re.DOTALL,
    )
    assert document is not None
    declaration = bench.write("declaration.json", json.loads(document.group(1)))
    assert main(["statistics-select", "--input", declaration, "--human"]) == 0
    output = bench.capsys.readouterr().out
    assert f"```text\n{output[output.index('Before the run,'):]}```\n" in text


def test_the_shown_number_for_one_worse_pair_comes_from_the_rule(bench: Bench) -> None:
    def state(pairs: int) -> str:
        return decide_paired_difference(
            [PairedUnit(1, -1, -1), *[PairedUnit(1, 0, 0)] * (pairs - 1)],
            independence_declared=True, threshold=-0.05, error_per_direction=DECISION_ERROR,
            exact_upper=exact_upper_limit,
        ).state

    _, _, summary = _select(bench, _declare(bench, 6))
    shown = re.search(r"you need more pairs, for example (\d+) for 5 with one such pair", summary)
    assert shown is not None
    needed = int(shown.group(1))
    assert (state(needed - 1), state(needed)) == ("withheld", "at_or_above")


def test_the_pair_bound_does_not_apply_to_groups(bench: Bench) -> None:
    declaration = _declare(bench, 10_000, dependence="clustered", clusters=100)
    preview, _, summary = _select(bench, declaration)
    assert (preview["state"], preview["reason"]) == ("rule_only", None)
    _check_limit([100] * 100, _shown_points(summary), preview["largest_possible_regression"])
    assert "If a group has more than 100 cases, the limit can be larger" in summary
    assert "you need more groups." in summary and "126" not in summary


def test_no_number_of_unchanged_pairs_gives_a_margin_of_zero(bench: Bench) -> None:
    _, _, summary = _select(bench, _declare(bench, MAX_MEASURED_CASES))
    assert "For a margin of 0, no number of unchanged pairs is enough." in summary
    assert _unchanged([1] * 10_000, 0.0).state == "withheld"


@pytest.mark.parametrize("margin, finding", ((0.52, "no_harm_found"), (0.51, "undetermined")))
def test_six_unchanged_pairs_get_the_finding_that_the_preview_states(
    bench: Bench, margin: float, finding: str
) -> None:
    """Run the full command path, so the preview is compared with the synthesis itself."""
    preview, _, _ = _select(bench, _declare(bench, 6))
    assert preview["largest_possible_regression"] == SIX_PAIR_LIMIT
    report, _, _ = bench.compare([(1, 1)] * 6, margin)
    assert report["goals"][0]["finding"] == finding


@pytest.mark.parametrize(
    "cases, clusters, sizes, shown",
    (
        (12, 6, [2] * 6, "52"),
        (20, 6, [4, 4, 3, 3, 3, 3], "63"),
        (12, 12, [1] * 12, "31"),
        (20, 1, [20], "99"),
        (86, 43, [2] * 43, "9.8"),
    ),
)
def test_groups_count_as_units_and_their_sizes_change_the_limit(
    bench: Bench, cases: int, clusters: int, sizes: list[int], shown: str
) -> None:
    declaration = _declare(bench, cases, dependence="clustered", clusters=clusters)
    preview, zero, summary = _select(bench, declaration)
    assert (preview["state"], preview["unit"]) == ("rule_only", "group")
    assert preview["independent_units"] == clusters
    assumed = 1 < clusters < cases
    assert ("group_sizes_assumed_as_equal_as_possible" in preview["limitations"]) == assumed
    assert ("The declaration does not give the group sizes." in summary) == assumed
    assert "harm_margin" not in summary
    assert (preview["smallest_unit_cases"], preview["largest_unit_cases"]) == (
        min(sizes), max(sizes)
    )
    assert _shown_points(summary) == shown
    _check_limit(sizes, shown, preview["largest_possible_regression"])
    for row in preview["minimum_unchanged_units"]:
        expected = _unchanged(sizes, float(row["harm_margin"])).minimum_units_no_change
        assert row["minimum_units"] == expected
    assert zero["reason"] == "groups_or_strata_declared"


def test_two_groups_that_can_show_nothing_say_so(bench: Bench) -> None:
    declaration = _declare(bench, 3, dependence="clustered", clusters=2)
    preview, _, summary = _select(bench, declaration)
    assert preview["largest_possible_regression"] == 1
    assert "a regression of up to 100 percentage points stays possible." in summary
    assert "makes it larger" not in summary and "not worse by more than" not in summary


def test_a_larger_group_makes_the_limit_larger_as_the_text_says() -> None:
    # The largest group alone changes the limit for the same numbers of cases and groups.
    assert _unchanged([4, 4, 3, 3, 3, 3], 0.5).lower == _unchanged([4, 4, 4, 4, 3, 1], 0.5).lower
    limits = [
        _unchanged(sizes, 0.5).lower
        for sizes in ([6] * 6, [7, 7, 7, 5, 5, 5], [16, 16, 1, 1, 1, 1], [31, 1, 1, 1, 1, 1])
    ]
    assert None not in limits
    assert limits == sorted(cast(list[float], limits), reverse=True)
    # The last design can say nothing, and the limit is the full scale.
    assert limits[-1] == -1


def test_a_grouped_result_gets_no_finding_as_the_preview_says(bench: Bench) -> None:
    """Grouped v1 paired input is retired and refused with VERSION_NOT_READ."""
    pairs = [(1, 1)] * 100
    declaration = _declare(bench, 100, dependence="clustered", clusters=50)
    preview, _, summary = _select(bench, declaration)
    assert "grouped_result_gives_no_finding" in preview["limitations"]
    assert "eosa can say at most" not in summary and "The finding stays undetermined." in summary
    source = bench.pairs(pairs)
    groups = bench.groups(source, [range(i, i + 2) for i in range(0, 100, 2)])
    assert main([
        "statistics-paired", "--input", source, "--groups", groups,
        "--make-policy", "--seed-hex", SEED, "--json",
    ]) == 2  # noqa: PLR2004
    err = json.loads(bench.capsys.readouterr().err)
    assert (err["schema"], err["reason"], err["location"]) == (
        "evidence_error.v4", "VERSION_NOT_READ", "/input"
    )


def _set(document: dict[str, Any], section: str, **values: object) -> dict[str, Any]:
    return document | {section: document[section] | values}


def test_a_declaration_without_independent_units_gives_no_number(bench: Bench) -> None:
    document = bench.load(_declare(bench, 12))
    dependent = bench.write("d.json", _set(document, "structure", independent_units=False))
    unknown = _declare(bench, 12, dependence="unknown")
    for declaration, reason, words in (
        (dependent, "independence_not_declared", "the cases are not independent"),
        (unknown, "dependence_unknown", "the dependence between the cases is unknown"),
    ):
        preview, zero, summary = _select(bench, declaration)
        assert (preview["state"], preview["reason"]) == ("unavailable", reason)
        assert (zero["state"], zero["reason"]) == ("unavailable", reason)
        assert preview["independent_units"] is preview["minimum_unchanged_units"] is None
        assert preview["largest_possible_regression"] is zero["largest_possible_rate"] is None
        assert words in summary
        assert "percentage points" not in summary and "percent " not in summary
        assert "harm_margin" not in summary and "max_violations" not in summary
        assert zero["limit_cannot_be_exceeded_from"] is None


def test_a_design_without_the_paired_method_gives_no_number(bench: Bench) -> None:
    document = bench.load(_declare(bench, 12))
    for changed in (
        _set(document, "structure", pairing="unpaired"),
        _set(document, "structure", planned_inventory=False, independent_units=False),
        _set(document, "measurement", kind="continuous"),
    ):
        preview, zero, _ = _select(bench, bench.write("d.json", changed))
        assert preview["reason"] == zero["reason"] == "method_not_selected"
        assert zero["limit_cannot_be_exceeded_from"] is None
        assert preview["minimum_unchanged_units"] is None


@pytest.mark.parametrize(
    "cases, complete, reason",
    ((1, 1, "too_few_complete_pairs"), (12, 11, "incomplete_cases_declared"),
     (12, 0, "incomplete_cases_declared"), (1, 0, "incomplete_cases_declared"),
     (MAX_MEASURED_CASES + 1, MAX_MEASURED_CASES + 1, "too_many_pairs"),
     (10_000, 10_000, "too_many_pairs")),
)
def test_a_cohort_without_a_finding_gets_no_limit_but_the_needed_numbers(
    bench: Bench, cases: int, complete: int, reason: str
) -> None:
    preview, zero, summary = _select(bench, _declare(bench, cases, complete=complete))
    assert (preview["state"], preview["reason"]) == ("unavailable", reason)
    assert preview["largest_possible_regression"] is None
    assert "The margin is the loss that you accept. Register it" in summary
    assert "from this limit" not in summary and "--make-policy" not in summary
    assert "No limit is given." in summary and "not worse by more than" not in summary
    assert "86 for 5, 42 for 10, 20 for 20, 13 for 30." in summary
    assert (zero["state"] == "available") == (complete == cases)
    # The synthesis counts all planned cases, also those without an outcome.
    assert zero["limit_cannot_be_exceeded_from"] == cases


def test_the_paired_method_measures_the_largest_previewed_size_and_no_larger_one() -> None:
    def policy(cases: int) -> dict[str, object]:
        return generate_common_policy(
            cases, bytes(32), replicates=MIN_REPLICATES, sign_iterations=MIN_REPLICATES
        )

    assert policy(MAX_MEASURED_CASES)["case_order"]
    assert generate_common_policy(MAX_DEFAULT_POLICY_CASES, bytes(32))["case_order"]
    with pytest.raises(CommonPairedError, match="COMPUTATION_LIMIT_EXCEEDED"):
        generate_common_policy(MAX_DEFAULT_POLICY_CASES + 1, bytes(32))
    with pytest.raises(CommonPairedError, match="COMPUTATION_LIMIT_EXCEEDED"):
        policy(MAX_MEASURED_CASES + 1)


@pytest.mark.parametrize("change", (
    {"unit": None}, {"minimum_unchanged_units": None}, {"reason": "too_many_pairs"},
    {"largest_possible_regression": None}, {"state": "unavailable"}, {"state": "rule_only"},
    {"minimum_unchanged_units": [{"harm_margin": 0, "minimum_units": 1}]},
))
def test_the_contract_refuses_a_preview_that_contradicts_itself(
    bench: Bench, change: dict[str, object]
) -> None:
    for dependence in (None, "independent"):
        declaration = _declare(bench, 6, dependence=dependence)
        path = bench.run("selection.json", "statistics-select", "--input", declaration)
        report = bench.load(path)
        validator = packaged_validator(report["schema"])
        validate(validator, report, EvidenceError, "INVALID_INPUT")
        report["goals"][0]["no_change_preview"].update(change)
        with pytest.raises(EvidenceError):
            validate(validator, report, EvidenceError, "INVALID_INPUT")


def test_missing_outcomes_get_no_finding_as_the_preview_says(bench: Bench) -> None:
    report, _, _ = bench.compare([(1, 1)] * 99 + [(1, None)], 0.5)
    assert report["goals"][0]["finding"] == "undetermined"


@pytest.mark.parametrize("cases, shown", ((1, "95"), (6, "40"), (28, "11"), (10_000, "0.03")))
def test_a_count_of_zero_uses_the_released_upper_limit(
    bench: Bench, cases: int, shown: str
) -> None:
    _, zero, summary = _select(bench, _declare(bench, cases))
    exact = exact_upper_limit(0, cases, confidence=CONFIDENCE)
    assert zero["state"] == "available" and zero["confidence"] == CONFIDENCE
    assert exact <= zero["largest_possible_rate"] <= exact * 1.1
    assert f"its violation rate can still be up to {shown} percent " in summary


def _limit_preview(bench: Bench) -> tuple[int, str]:
    """Return the first limit that tests nothing for the last declaration, and the human view."""
    declaration = str(bench.root / "declaration.json")
    report = bench.load(bench.run("s.json", "statistics-select", "--input", declaration))
    assert main(["statistics-select", "--input", declaration, "--view", "summary"]) == 0
    preview = report["goals"][0]["zero_count_preview"]
    return preview["limit_cannot_be_exceeded_from"], bench.capsys.readouterr().out


@pytest.mark.parametrize("route, cases", (
    ("cases", 1), ("cases", 6), ("stratified", 8), ("grouped", 8),
))
def test_the_first_limit_that_tests_nothing_agrees_with_the_finding(
    bench: Bench, route: str, cases: int
) -> None:
    for limit, finding, code in (
        (cases - 1, "limit_not_exceeded", None),
        (cases, "undetermined", "LIMIT_CANNOT_BE_EXCEEDED"),
    ):
        goal = _violations(bench, route, [(1, 1)] * cases, limit)[0]["goals"][0]
        assert goal["finding"] == finding
        assert goal["codes"] == ([] if code is None else [code])
    first, summary = _limit_preview(bench)
    assert first == cases
    assert f"A limit on violations (max_violations) of {cases} or more tests nothing" in summary
    assert "The finding is then undetermined (LIMIT_CANNOT_BE_EXCEEDED)." in summary


@pytest.mark.parametrize("route", ("stratified", "grouped"))
def test_one_stratum_gets_no_finding_as_the_preview_says(bench: Bench, route: str) -> None:
    for limit in (0, 7, 8):
        report = _violations(bench, route, [(1, 1)] * 8, limit, stratum="known_good")[0]
        goal = report["goals"][0]
        assert (goal["finding"], goal["codes"]) == ("undetermined", ["PRECONDITION_FAILED"])
    _, summary = _limit_preview(bench)
    assert "If it selects one stratum, eosa gives no finding for the limit" in summary


def test_strata_of_independent_cases_give_no_single_rate(bench: Bench) -> None:
    declaration = _declare(bench, 6, dependence="independent", strata={"a": 2, "b": 4})
    preview, zero, _ = _select(bench, declaration)
    assert preview["largest_possible_regression"] == SIX_PAIR_LIMIT
    assert zero["reason"] == "groups_or_strata_declared"


def test_the_preview_changes_no_selection_and_gives_no_approval(bench: Bench) -> None:
    """The ledger builds the same selection without the previews, so it shows the difference."""
    for cases in (1, 6, 86):
        declaration = _declare(bench, cases)
        _, _, summary = _select(bench, declaration)
        report = bench.load(str(bench.root / "selection.json"))
        for goal in report["goals"]:
            goal.pop("no_change_preview", None)
            goal.pop("zero_count_preview", None)
        assert bench.load(bench.ledger(declaration))["selection"] == report
        text = summary[summary.index("Before the run,"):].lower()
        assert re.search(r"\b(verified|proved|sufficient|too small|approved)\b", text) is None
        assert text.count("enough") == text.count("is enough") == 1


def test_a_cost_declaration_has_no_preview(bench: Bench) -> None:
    from test_cli_statistics_cost import cost_declaration

    declaration = bench.write("cost.json", cost_declaration())
    report = bench.load(bench.run("s.json", "statistics-select", "--input", declaration))
    assert all("preview" not in key for goal in report["goals"] for key in goal)


def test_a_report_accepts_old_and_new_selections_and_refuses_a_changed_preview(
    bench: Bench,
) -> None:
    declaration = _declare(bench, 6)
    selection = bench.load(bench.run("new.json", "statistics-select", "--input", declaration))
    ledger = bench.ledger(declaration)
    old = bench.write("old.json", bench.load(ledger)["selection"])
    synthesis = bench.run(
        "synthesis.json", "statistics-ledger", "--ledger", ledger, "--report-ready"
    )

    def render(path: str) -> tuple[int, str, str]:
        code = main([
            "render-report", "--selection", path, "--synthesis", synthesis,
            "--ledger", ledger, "--format", "md",
        ])
        streams = bench.capsys.readouterr()
        return code, streams.out, streams.err

    assert "no_change_preview" not in json.dumps(bench.load(old))
    assert render(old)[0] == render(str(bench.root / "new.json"))[0] == 0
    selection["goals"][0]["no_change_preview"]["largest_possible_regression"] = 0.01
    code, out, err = render(bench.write("changed.json", selection))
    assert (code, out) == (ERROR_EXIT, "") and "REPORT_SELECTION_MISMATCH" in err


@pytest.mark.parametrize(
    "cases, complete, dependence",
    ((6, None, None), (12, 11, None), (6, None, "independent")),
)
def test_preview_warns_harm_margin_is_only_for_pass_outcomes(
    bench: Bench, cases: int, complete: int | None, dependence: str | None
) -> None:
    declaration = _declare(bench, cases, complete=complete, dependence=dependence)
    _, _, summary = _select(bench, declaration)
    expected = (
        'Use harm_margin only if outcome value 1 means correct (one_means "pass"); '
        'if 1 means a bad event (one_means "bad_event"), use '
        "violation_rate.max_violations instead."
    )
    assert expected in summary
    report = bench.load(str(bench.root / "selection.json"))
    validate(packaged_validator(report["schema"]), report, EvidenceError, "INVALID_INPUT")


def test_selection_declaration_has_no_one_means_field(bench: Bench) -> None:
    document = bench.load(_declare(bench, 6)) | {"one_means": "bad_event"}
    declaration = bench.write("with-one-means.json", document)
    assert main(["statistics-select", "--input", declaration, "--json"]) == ERROR_EXIT
    streams = bench.capsys.readouterr()
    assert streams.out == ""
    error = json.loads(streams.err)
    assert (error["reason"], error["schema_failure"]["keyword"]) == (
        "SCHEMA_VALIDATION_FAILED", "additionalProperties",
    )
