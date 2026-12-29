"""The paired case decision against shared samples, the written rule, and wrong inputs."""

from __future__ import annotations

import itertools
import json
import math
import os
import random
from decimal import Decimal
from functools import cache
from pathlib import Path
from typing import Any, cast

import pytest
from _repo_paths import repo_root

from eosa.instrument.evidence import paired_case_decision
from eosa.instrument.evidence.paired_case_decision import (
    FAILED_SLOT_REASONS,
    MAX_CASES,
    METHOD,
    OUTWARD,
    TABLE_SCHEMA,
    TIE,
    PairedCaseCounts,
    PairedCaseDecision,
    PairedCaseDecisionError,
    PairedCaseTable,
    count_paired_cases,
    decide_paired_case_difference,
    paired_case_lower_limit,
    paired_case_planning,
    paired_case_probability,
    paired_case_statistic,
    paired_case_table,
)

ROOT = repo_root(Path(__file__).resolve())
FILE = ROOT / "fixtures/conformance/paired-case-decision-v1/samples.json"
DOCUMENT = cast(dict[str, Any], json.loads(FILE.read_text()))
TABLES = cast(list[dict[str, Any]], DOCUMENT["tables"])
SAMPLES = cast(list[dict[str, Any]], DOCUMENT["samples"])
OUTCOME_SAMPLES = cast(list[dict[str, Any]], DOCUMENT["outcome_samples"])
PLANNING = cast(list[dict[str, Any]], DOCUMENT["planning"])
REFUSED = cast(list[dict[str, Any]], DOCUMENT["refused"])
CLOSE = DOCUMENT["tolerance"]["absolute"]
# The complete comparison needs some minutes. It runs only if this variable has a value.
COMPLETE = bool(os.environ.get("EOSA_PAIRED_CASE_COMPLETE"))
QUICK_CASES = 60
OUTCOMES = ("pass", "fail", *FAILED_SLOT_REASONS, "missing")
ERROR = "0.05"
LEVEL = 0.05
NEGLIGIBLE = 1e-12
# The largest value on a grid of 60 steps is at most this much below the largest value.
GRID_GAP = 0.01


def names(rows: list[dict[str, Any]]) -> list[str]:
    return [row["name"] for row in rows]


@cache
def table(cases: int, threshold: str = "0.05", error: str = ERROR) -> PairedCaseTable:
    return paired_case_table(cases, threshold=threshold, error_per_direction=error)


def decide(
    counts: PairedCaseCounts,
    threshold: str = "0.05",
    error: str = ERROR,
    *,
    independent: bool | None = True,
) -> PairedCaseDecision:
    return decide_paired_case_difference(
        counts, threshold=threshold, error_per_direction=error, cases_independent=independent
    )


def given_counts(sample: dict[str, Any]) -> PairedCaseCounts:
    given = sample["input"]
    return PairedCaseCounts(given["cases"], given["improved"], given["worsened"])


def is_quick(cases: int) -> bool:
    return COMPLETE or cases <= QUICK_CASES or cases == MAX_CASES


# --- The shared samples ---


def test_the_sample_file_is_complete() -> None:
    assert "draft" not in DOCUMENT
    assert DOCUMENT["method"] == METHOD
    by_threshold = {
        threshold: sorted(row["planned_cases"] for row in TABLES if row["threshold"] == threshold)
        for threshold in ("0.05", "0.1", "0", "-0.05")
    }
    assert by_threshold["0.05"] == by_threshold["0.1"] == list(range(1, MAX_CASES + 1))
    assert by_threshold["0"] == by_threshold["-0.05"] == list(range(1, QUICK_CASES + 1))


@pytest.mark.parametrize("threshold", ("0.05", "0.1", "0", "-0.05"))
def test_the_function_gives_each_reference_table(threshold: str) -> None:
    rows = [row for row in TABLES if row["threshold"] == threshold]
    checked = 0
    for row in rows:
        if not is_quick(row["planned_cases"]) or (
            threshold == "0.1" and not COMPLETE and row["planned_cases"] == MAX_CASES
        ):
            continue
        result = table(row["planned_cases"], threshold, row["alpha"])
        record = {key: value for key, value in row.items() if key != "digest"}
        assert result.record(row["stage"]) == record, row["planned_cases"]
        assert result.digest(row["stage"]) == row["digest"], row["planned_cases"]
        checked += 1
    assert checked >= QUICK_CASES


def test_the_table_record_has_the_six_members_and_the_stage_changes_the_digest() -> None:
    result = table(20)
    assert result.record("held_out") == {
        "schema": TABLE_SCHEMA,
        "stage": "held_out",
        "planned_cases": 20,
        "alpha": "0.05",
        "threshold": "0.05",
        "required_improved": [6, 8, 10, 12, 14, 15],
    }
    assert result.canonical("held_out") == (
        '{"alpha":"0.05","planned_cases":20,"required_improved":[6,8,10,12,14,15],'
        '"schema":"goppi_eosa.paired_case_decision_table.v1","stage":"held_out",'
        '"threshold":"0.05"}'
    )
    assert result.digest("held_in") != result.digest("held_out")
    assert table(20, "0.050", "0.0500").digest("held_out") == result.digest("held_out")


@pytest.mark.parametrize(
    "row", TABLES, ids=lambda row: f"{row['threshold']}-{row['planned_cases']}"
)
def test_each_reference_table_has_the_short_form(row: dict[str, Any]) -> None:
    """The short form has one meaning only if the needed count never falls."""
    required = row["required_improved"]
    assert required == sorted(required)
    assert all(
        needed + worsened <= row["planned_cases"] for worsened, needed in enumerate(required)
    )
    assert all(needed >= 0 for needed in required)


@pytest.mark.parametrize("sample", SAMPLES, ids=names(SAMPLES))
def test_the_function_gives_the_shared_sample(sample: dict[str, Any]) -> None:
    given, expected = sample["input"], sample["expected"]
    if not is_quick(given["cases"]):
        pytest.skip("only in the complete comparison")
    counts = given_counts(sample)
    result = decide(
        counts,
        given["threshold"],
        given["error_per_direction"],
        independent=given["cases_independent"],
    )
    assert (result.state, result.reason, METHOD) == (
        expected["state"],
        expected["reason"],
        expected["method"],
    )
    statistic = paired_case_statistic(counts, given["threshold"])
    assert statistic == pytest.approx(expected["statistic"], rel=0, abs=CLOSE)
    if expected["probability"] is None or (given["cases"] == MAX_CASES and not COMPLETE):
        return
    probability = paired_case_probability(counts, threshold=given["threshold"])
    assert probability == pytest.approx(expected["probability"], rel=0, abs=CLOSE)
    assert (probability <= float(given["error_per_direction"])) == (result.state == "above")
    if "lower_limit" in expected:
        limit = paired_case_lower_limit(
            counts, threshold=given["threshold"], error_per_direction=given["error_per_direction"]
        )
        assert limit == expected["lower_limit"]


def outcome_pairs(sample: dict[str, Any]) -> list[tuple[str, str]]:
    return [
        (row["baseline"], row["candidate"])
        for row in sample["input"]["outcomes"]
        for _ in range(row["count"])
    ]


@pytest.mark.parametrize("sample", OUTCOME_SAMPLES, ids=names(OUTCOME_SAMPLES))
def test_the_function_gives_the_shared_outcome_sample(sample: dict[str, Any]) -> None:
    given = sample["input"]
    counts = count_paired_cases(given["cases"], outcome_pairs(sample))
    result = decide(
        counts,
        given["threshold"],
        given["error_per_direction"],
        independent=given["cases_independent"],
    )
    second = counts.with_failed_baseline_missing()
    assert {
        "method": METHOD,
        "improved": counts.improved,
        "worsened": counts.worsened,
        "failed_baseline_slots": counts.failed_baseline_slots,
        "failed_baseline_slots_by_reason": counts.failed_baseline_slots_by_reason(),
        "improved_with_failed_baseline_missing": second.improved,
        "worsened_with_failed_baseline_missing": second.worsened,
        "state": result.state,
        "reason": result.reason,
        "state_with_failed_baseline_missing": result.state_with_failed_baseline_missing,
        "baseline_failure_notice": result.baseline_failure_notice,
    } == sample["expected"]


def test_the_outcome_samples_have_each_reason_with_a_notice_and_without_one() -> None:
    notices: dict[str, set[bool]] = {reason: set() for reason in FAILED_SLOT_REASONS}
    for sample in OUTCOME_SAMPLES:
        expected = sample["expected"]
        if expected["state_with_failed_baseline_missing"] is None:
            continue
        for reason, count in expected["failed_baseline_slots_by_reason"].items():
            if count:
                notices[reason].add(expected["baseline_failure_notice"])
    assert notices == {reason: {True, False} for reason in FAILED_SLOT_REASONS}


@pytest.mark.parametrize("sample", PLANNING, ids=names(PLANNING))
def test_the_function_gives_the_shared_planning_numbers(sample: dict[str, Any]) -> None:
    given, expected = sample["input"], sample["expected"]
    result = paired_case_planning(
        given["cases"],
        threshold=given["threshold"],
        error_per_direction=given["error_per_direction"],
        improve=given["improve"],
        worsen=given["worsen"],
    )
    assert (
        result.required_improved_without_worsened == expected["required_improved_without_worsened"]
    )
    assert result.chance_of_above == pytest.approx(expected["chance_of_above"], rel=0, abs=CLOSE)


@pytest.mark.parametrize("sample", REFUSED, ids=names(REFUSED))
def test_the_function_refuses_the_shared_refused_input(sample: dict[str, Any]) -> None:
    given = sample["input"]
    with pytest.raises(PairedCaseDecisionError):
        decide(given_counts(sample), given["threshold"], given["error_per_direction"])
    with pytest.raises(ValueError, match="."):
        paired_case_table(
            given["cases"],
            threshold=given["threshold"],
            error_per_direction=given["error_per_direction"],
        )


# --- The written rule, calculated in a second way ---


type Result = tuple[int, int]


def family(cases: int, mean: float, steps: int) -> list[dict[Result, float]]:
    """Give the probability of each result at grid points of the family of truths.

    This follows step 5 of the written rule with sums over single results.
    """
    truths: list[dict[Result, float]] = []
    for varying, sign in itertools.product(range(cases + 1), (1, -1)):
        others = cases - varying
        if varying == 0:
            low = high = sign * mean
        elif others == 0:
            low = high = 0.0
        else:
            low = max(0.0, (sign * cases * mean - varying) / others)
            high = min(1.0, (sign * cases * mean + varying) / others)
        if not 0 <= low <= high <= 1:
            continue
        for step in range(steps + 1 if high > low else 1):
            chance = low + (high - low) * step / steps
            rate = 0.5
            if varying:
                rate = 0.5 + (cases * mean - sign * others * chance) / (2 * varying)
            rate = min(1.0, max(0.0, rate))
            truth: dict[Result, float] = {}
            for first, second in itertools.product(range(varying + 1), range(others + 1)):
                result = (first + second, varying - first)
                if sign < 0:
                    result = (first, varying - first + second)
                truth[result] = truth.get(result, 0.0) + (
                    math.comb(varying, first)
                    * rate**first
                    * (1 - rate) ** (varying - first)
                    * math.comb(others, second)
                    * chance**second
                    * (1 - chance) ** (others - second)
                )
            truths.append(truth)
    return truths


def largest_on_grid(truths: list[dict[Result, float]], results: set[Result]) -> float:
    return max(
        math.fsum(chance for result, chance in truth.items() if result in results)
        for truth in truths
    )


def results_of(cases: int) -> list[Result]:
    return [
        (improved, worsened)
        for improved in range(cases + 1)
        for worsened in range(cases + 1 - improved)
    ]


def at_least_as_favorable(cases: int, result: Result, threshold: str) -> set[Result]:
    scores = {
        other: paired_case_statistic(PairedCaseCounts(cases, *other), threshold)
        for other in results_of(cases)
    }
    return {other for other, score in scores.items() if score >= scores[result] - TIE}


@pytest.mark.parametrize(
    ("cases", "threshold"),
    [(1, "0.05"), (3, "-0.3"), (5, "0.05"), (6, "0"), (7, "-0.05"), (8, "0.1"), (8, "0.33")],
)
def test_the_probability_is_an_upper_limit_that_is_near_the_largest_grid_value(
    cases: int, threshold: str
) -> None:
    truths = family(cases, float(threshold), steps=60)
    for result in results_of(cases):
        largest = largest_on_grid(truths, at_least_as_favorable(cases, result, threshold))
        probability = paired_case_probability(PairedCaseCounts(cases, *result), threshold=threshold)
        assert probability >= min(1.0, largest + OUTWARD) - NEGLIGIBLE
        assert probability <= largest + GRID_GAP


@pytest.mark.parametrize(
    ("cases", "threshold", "error"),
    [
        (5, "0.05", "0.05"),
        (8, "0", "0.05"),
        (9, "-0.05", "0.05"),
        (11, "0.1", "0.025"),
        (12, "-0.9", "0.05"),
        (12, "0.6", "0.01"),
    ],
)
def test_the_table_is_the_smallest_improved_count_of_each_worsened_count(
    cases: int, threshold: str, error: str
) -> None:
    """Steps 6 to 8 for each result, without the quick search of the table."""
    level = float(error)
    above = {
        (improved, worsened)
        for improved in range(cases + 1)
        for worsened in range(cases + 1 - improved)
        if paired_case_probability(PairedCaseCounts(cases, improved, worsened), threshold=threshold)
        <= level
    }
    expected: list[int] = []
    for worsened in range(cases + 1):
        counts = [improved for improved, other in above if other == worsened]
        if not counts:
            # No place with a result comes after a place without one.
            assert all(other < worsened for _, other in above)
            break
        # Each count from the smallest one is above.
        assert sorted(counts) == list(range(min(counts), cases - worsened + 1))
        expected.append(min(counts))
    assert expected == sorted(expected)
    assert list(table(cases, threshold, error).required_improved) == expected


@pytest.mark.parametrize("cases", (12, 20, 50, 100))
def test_one_improved_case_fewer_than_the_table_has_a_truth_above_the_error(cases: int) -> None:
    """If `k` cases always change and the others never change, all `k` improve too often."""
    fewer = table(cases).required_improved[0] - 1
    chance = ((1 + 0.05 * cases / fewer) / 2) ** fewer
    assert chance > LEVEL
    assert chance == pytest.approx(
        {12: 0.0551, 20: 0.0778, 50: 0.0662, 100: 0.0563}[cases], abs=5e-5
    )
    assert paired_case_probability(PairedCaseCounts(cases, fewer, 0), threshold="0.05") >= chance


def test_a_family_without_one_direction_cases_is_too_permissive_for_this_result() -> None:
    sample = next(row for row in SAMPLES if row["name"] == "one-direction-cases-16-3-0")
    assert sample["expected"]["state"] == "withheld"
    assert abs(sample["expected"]["worst_truth"]["other_cases_change"]) == pytest.approx(LEVEL)
    results = at_least_as_favorable(16, (3, 0), "-0.05")
    # With the other cases at the two ends of their range only, the value is below the error.
    assert largest_on_grid(family(16, -0.05, steps=1), results) + OUTWARD <= LEVEL
    assert largest_on_grid(family(16, -0.05, steps=40), results) > LEVEL
    assert paired_case_probability(given_counts(sample), threshold="-0.05") > LEVEL


# --- Special results: each line of the table in the written rule ---

GRID_CASES = (1, 2, 3, 5, 8, 13)
GRID_THRESHOLDS = (
    "-0.999999",
    "-0.96",
    "-0.95",
    "-0.900001",
    "-0.9",
    "-0.5",
    "-0.05",
    "-0.000001",
    "0",
    "0.000001",
    "0.05",
    "0.5",
    "0.95",
    "0.999999",
)
GRID_ERRORS = ("0.000001", "0.01", "0.05")
GRID = list(itertools.product(GRID_CASES, GRID_THRESHOLDS, GRID_ERRORS))


def probability(cases: int, improved: int, worsened: int, threshold: str) -> float:
    return paired_case_probability(PairedCaseCounts(cases, improved, worsened), threshold=threshold)


@pytest.mark.parametrize(("cases", "threshold", "error"), GRID)
def test_special_results_agree_with_the_written_table(
    cases: int, threshold: str, error: str
) -> None:
    mean, level = float(threshold), float(error)
    nothing = decide(PairedCaseCounts(cases, 0, 0), threshold, error)
    if mean >= 0:
        # No case changes: the truth in which no case gets worse has only results of the set.
        assert probability(cases, 0, 0, threshold) == 1.0
        assert nothing.state == "withheld"
    else:
        # No case changes, below zero: one or more truths have no worsened case too often.
        assert (
            probability(cases, 0, 0, threshold) >= min(1.0, (1 + mean) ** cases + OUTWARD) - 1e-12
        )
    # Each case improves: the set has this one result.
    best = paired_case_statistic(PairedCaseCounts(cases, cases, 0), threshold)
    others = [
        paired_case_statistic(PairedCaseCounts(cases, improved, worsened), threshold)
        for improved in range(cases + 1)
        for worsened in range(cases + 1 - improved)
        if improved < cases
    ]
    assert max(others) < best - 1e-6
    all_improved = decide(PairedCaseCounts(cases, cases, 0), threshold, error)
    assert (all_improved.state == "above") == (probability(cases, cases, 0, threshold) <= level)
    assert all_improved.reason in (None, "too_few_cases")
    # Each case gets worse: the set has all results.
    worst = paired_case_statistic(PairedCaseCounts(cases, 0, cases), threshold)
    assert all(score >= worst for score in others)
    assert probability(cases, 0, cases, threshold) == 1.0
    all_worse = decide(PairedCaseCounts(cases, 0, cases), threshold, error)
    assert all_worse.state == "withheld"
    assert (
        paired_case_lower_limit(
            PairedCaseCounts(cases, 0, cases), threshold=threshold, error_per_direction=error
        )
        == "-1"
    )
    # The reason tells if a result of this plan can be above.
    assert (all_improved.state == "above") == bool(table(cases, threshold, error).required_improved)
    if all_improved.state == "withheld":
        assert nothing.reason == all_worse.reason == "too_few_cases"
    else:
        assert all_worse.reason == "not_enough_improved_cases"


@pytest.mark.parametrize("threshold", GRID_THRESHOLDS)
@pytest.mark.parametrize("error", GRID_ERRORS)
def test_one_case_has_the_written_probabilities(threshold: str, error: str) -> None:
    mean, level = float(threshold), float(error)
    improved = min(1.0, (1 + mean) / 2 + OUTWARD)
    same = min(1.0, (1 + mean if mean < 0 else 1.0) + OUTWARD)
    assert probability(1, 1, 0, threshold) == pytest.approx(improved, rel=0, abs=1e-12)
    assert probability(1, 0, 0, threshold) == pytest.approx(same, rel=0, abs=1e-12)
    assert probability(1, 0, 1, threshold) == 1.0
    # The grid has no value nearer than 4e-7 to a limit, so the comparison is safe.
    states = [
        decide(PairedCaseCounts(1, 1, 0), threshold, error).state,
        decide(PairedCaseCounts(1, 0, 0), threshold, error).state,
    ]
    assert states == [
        "above" if improved <= level else "withheld",
        "above" if same <= level else "withheld",
    ]


def test_one_improved_case_is_above_only_for_a_threshold_below_two_errors_minus_one() -> None:
    assert decide(PairedCaseCounts(1, 1, 0), "-0.95").state == "above"
    assert decide(PairedCaseCounts(1, 1, 0), "-0.900001").state == "above"
    # At -0.9 the largest probability is equal to the error. The outward step refuses it.
    assert decide(PairedCaseCounts(1, 1, 0), "-0.9").reason == "too_few_cases"
    assert decide(PairedCaseCounts(1, 1, 0), "-0.899999").reason == "too_few_cases"
    assert decide(PairedCaseCounts(1, 0, 0), "-0.95").reason == "not_enough_improved_cases"


def test_the_written_examples_of_the_special_results_are_true() -> None:
    assert decide(PairedCaseCounts(63, 0, 0), "-0.05").state == "above"
    assert decide(PairedCaseCounts(62, 0, 0), "-0.05").state == "withheld"
    assert decide(PairedCaseCounts(5, 5, 0)).state == "above"
    assert decide(PairedCaseCounts(4, 4, 0)).reason == "too_few_cases"
    for counts in (PairedCaseCounts(1, 1, 0), PairedCaseCounts(1, 0, 0), PairedCaseCounts(1, 0, 1)):
        assert decide(counts).reason == "too_few_cases"
    # At the threshold 0 the statistic is (b - c) / sqrt(b + c).
    assert paired_case_statistic(PairedCaseCounts(20, 9, 2), "0") == pytest.approx(
        7 / math.sqrt(11)
    )
    assert paired_case_statistic(PairedCaseCounts(20, 0, 0), "0") == 0.0
    # 13 improved and 4 worsened of 20: above at 0.055, and not at the smaller 0.05.
    assert decide(PairedCaseCounts(20, 13, 4), "0.055").state == "above"
    assert decide(PairedCaseCounts(20, 13, 4), "0.05").state == "withheld"


# --- Results with equal statistics ---


# At the threshold 0 the statistic is (b - c) / sqrt(b + c). The two results of a pair
# have equal statistics, and binary arithmetic gives two different numbers.
EQUAL_PAIRS = (((15, 3), (8, 0)), ((12, 6), (2, 0)))


@pytest.mark.parametrize(("one", "two"), EQUAL_PAIRS)
def test_results_with_equal_statistics_have_one_probability(one: Result, two: Result) -> None:
    scores = [paired_case_statistic(PairedCaseCounts(20, *result), "0") for result in (one, two)]
    assert scores[0] != scores[1]
    assert scores[0] == pytest.approx(scores[1], rel=0, abs=NEGLIGIBLE)
    first, second = (probability(20, *result, "0") for result in (one, two))
    assert first == second


@pytest.mark.parametrize(("one", "two"), EQUAL_PAIRS)
def test_without_the_tie_value_a_rounding_error_separates_equal_results(
    one: Result, two: Result, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(paired_case_decision, "TIE", 0.0)
    assert probability(20, *one, "0") != probability(20, *two, "0")


# --- A largest probability next to the error ---


def test_the_outward_rounding_decides_the_two_edge_samples() -> None:
    """Without the rounding the second sample is above. With two roundings the first is not."""
    found: dict[str, float] = {}
    for name, state in (("edge-15-under", "above"), ("edge-15-inside", "withheld")):
        given = next(row for row in SAMPLES if row["name"] == name)["input"]
        counts = PairedCaseCounts(given["cases"], given["improved"], given["worsened"])
        error = given["error_per_direction"]
        result = decide(counts, given["threshold"], error)
        found[name] = paired_case_probability(counts, threshold=given["threshold"]) - float(error)
        assert result.state == state == ("above" if found[name] <= 0 else "withheld")
        # Two correct implementations agree on the state of each sample.
        assert abs(found[name]) > CLOSE
        assert abs(found[name] - OUTWARD) > CLOSE
        assert abs(found[name] + OUTWARD) > CLOSE
    assert -OUTWARD < found["edge-15-under"] < 0
    assert 0 < found["edge-15-inside"] < OUTWARD


def test_the_comparison_uses_the_upper_limit_and_not_the_best_value_that_was_found() -> None:
    """A level between the best known truth and the upper limit is not accepted."""
    rule = cast(Any, paired_case_decision)
    cases, mean = 16, -0.05
    score = paired_case_statistic(PairedCaseCounts(cases, 3, 0), "-0.05")
    region = rule._region(cases, rule._ordered(cases, mean), score)
    search = rule._Search(region, mean)
    limit = search.limit()
    level = (search.best + limit) / 2
    assert search.best < level < limit
    assert rule._Search(region, mean).is_at_most(limit)
    assert not rule._Search(region, mean).is_at_most(level)


# --- Inputs that are easy to get wrong ---


def test_the_quick_check_gives_the_answer_of_the_full_calculation() -> None:
    """Ask at levels near the largest probability of random sets of results."""
    rule = cast(Any, paired_case_decision)
    draw = random.Random(31)
    answers: set[bool] = set()
    for _ in range(120):
        cases = draw.randint(1, 26)
        mean = draw.choice((-0.2, 0.0, 0.05, 0.1, round(draw.uniform(-0.99, 0.99), 3)))
        rows = rule._ordered(cases, mean)
        region = rule._region(cases, rows, draw.choice(rows)[0])
        limit = rule._Search(region, mean).limit()
        for step in (-1e-3, -1e-6, -1e-9, 1e-9, 1e-6, 1e-3):
            answer = rule._Search(region, mean).is_at_most(limit + step)
            assert answer is (step > 0), (cases, mean, step)
            answers.add(answer)
    assert answers == {True, False}


def test_the_two_quick_limits_are_above_each_truth_of_their_range() -> None:
    rule = cast(Any, paired_case_decision)
    draw = random.Random(32)
    decided = 0
    for _ in range(300):
        cases = draw.randint(2, 40)
        mean = round(draw.uniform(-0.6, 0.6), 3)
        rows = rule._ordered(cases, mean)
        region = rule._region(cases, rows, draw.choice(rows)[0])
        sign, varying = draw.choice((1, -1)), draw.randint(1, cases - 1)
        view = region.forward if sign > 0 else region.mirror
        family = rule._family(cases, varying, sign * mean, view)
        known = rule._steps(view, sign)
        assert known is not None
        if family is None:
            continue
        steps = [
            min(cases - varying + 1, max(0, known[varying - improved] - improved))
            for improved in range(varying + 1)
        ]
        quick = rule._Quick(cases, varying, sign, sign * mean, steps)
        first, last = sorted(draw.uniform(family.low, family.high) for _ in range(2))
        last = first + (last - first) * draw.choice((1.0, 0.1, 0.01))
        largest = max(family.value(first + (last - first) * place / 40) for place in range(41))
        ends = quick.truth(first), quick.truth(last)
        assert ends[0][3] == pytest.approx(family.value(first), abs=1e-12)
        assert not quick.is_below(*ends, largest - 1e-12)
        decided += quick.is_below(*ends, largest + 0.002)
    assert decided > 50  # noqa: PLR2004


@pytest.mark.parametrize("threshold", ["-0.2", "0", "0.05"])
def test_the_table_does_not_depend_on_the_quick_check(
    monkeypatch: pytest.MonkeyPatch, threshold: str
) -> None:
    rule = cast(Any, paired_case_decision)
    calculate = rule._required_improved.__wrapped__
    error = Decimal("0.05")
    for cases in (1, 7, 24):
        quick = calculate(cases, Decimal(threshold), error)
        with monkeypatch.context() as change:
            # Without a truth to try, each family needs the full calculation.
            change.setattr(rule, "QUICK_TRUTHS", 0)
            assert calculate(cases, Decimal(threshold), error) == quick


def test_a_set_that_is_not_monotone_gets_the_full_calculation() -> None:
    """Only the result 1 to 1 is in the set. One case can always improve and one get worse."""
    rule = cast(Any, paired_case_decision)
    forward = ([0.0, 0.0, 0.0], [0.0, 1.0], [0.0])
    region = rule._Region(2, forward, forward)
    assert rule._steps(([1.0, 0.0],), 1) is None
    assert rule._steps(([0.0, 1.0],), -1) is None
    limit = rule._Search(region, 0.0).limit()
    assert limit == pytest.approx(1.0, abs=1e-9)
    assert rule._Search(region, 0.0).is_at_most(limit)
    assert not rule._Search(region, 0.0).is_at_most(limit - 1e-6)


def test_the_largest_case_count_has_a_table_and_one_more_case_has_a_reason() -> None:
    assert decide(PairedCaseCounts(MAX_CASES, 16, 0)).state == "above"
    assert decide(PairedCaseCounts(MAX_CASES, 15, 0)).reason == "not_enough_improved_cases"
    result = decide(PairedCaseCounts(MAX_CASES + 1, MAX_CASES + 1, 0))
    assert (result.state, result.reason, result.table) == ("withheld", "too_many_cases", None)
    with pytest.raises(PairedCaseDecisionError):
        paired_case_table(MAX_CASES + 1, threshold="0.05", error_per_direction=ERROR)
    with pytest.raises(PairedCaseDecisionError):
        paired_case_probability(PairedCaseCounts(MAX_CASES + 1, 0, 0), threshold="0.05")


@pytest.mark.parametrize("independent", (False, None, 1, "true"))
def test_without_declared_independent_cases_the_result_is_withheld(independent: Any) -> None:
    """Only the value true declares it. A number or a text that looks like true does not."""
    result = decide(PairedCaseCounts(20, 20, 0), independent=independent)
    assert (result.state, result.reason, result.table) == (
        "withheld",
        "independence_not_declared",
        None,
    )


@pytest.mark.parametrize(
    "counts",
    [(0, 0, 0), (20, 21, 0), (20, 11, 10), (20, -1, 0), (20, 0, -1), (20, 1.0, 0), (20, True, 0)],
)
def test_counts_that_do_not_describe_the_planned_cases_are_refused(counts: tuple[Any, ...]) -> None:
    with pytest.raises(PairedCaseDecisionError):
        PairedCaseCounts(*counts)


@pytest.mark.parametrize(
    "failed",
    [(9, 0, (9, 0, 0, 0)), (0, 12, (12, 0, 0, 0)), (1, 0, (0, 0, 0, 0)), (1, 0, (1, 0, 0))],
)
def test_failed_slot_counts_that_do_not_agree_are_refused(failed: tuple[Any, ...]) -> None:
    with pytest.raises(PairedCaseDecisionError):
        PairedCaseCounts(20, 8, 1, *failed)


def test_more_outcomes_than_planned_cases_and_unknown_values_are_refused() -> None:
    with pytest.raises(PairedCaseDecisionError):
        count_paired_cases(2, [("pass", "pass")] * 3)
    with pytest.raises(PairedCaseDecisionError):
        count_paired_cases(2, [("pass", None)])  # type: ignore[list-item]
    with pytest.raises(PairedCaseDecisionError):
        paired_case_planning(
            20, threshold="0.05", error_per_direction=ERROR, improve="0.7", worsen="0.4"
        )


def test_a_reason_outside_the_list_is_a_missing_outcome() -> None:
    assert count_paired_cases(
        3, [("infrastructure", "pass"), ("pass", "verifier"), ("fail", "pass")]
    ) == (count_paired_cases(3, [("missing", "pass"), ("pass", "missing"), ("fail", "pass")]))
    assert count_paired_cases(1, [("PASS", "pass")]) == PairedCaseCounts(1, 0, 0)
    assert count_paired_cases(1, [("fail", "PASS")]) == PairedCaseCounts(1, 0, 0)


@pytest.mark.parametrize(("baseline", "candidate"), list(itertools.product(OUTCOMES, OUTCOMES)))
def test_a_missing_or_failed_outcome_never_helps_the_candidate(
    baseline: str, candidate: str
) -> None:
    """No outcome of one case gives a better result than a judged pair can give."""
    rest = [("fail", "pass")] * 7 + [("pass", "pass")] * 12
    best = count_paired_cases(20, [("fail", "pass"), *rest])
    counts = count_paired_cases(20, [(baseline, candidate), *rest])
    assert counts.improved <= best.improved
    assert counts.worsened >= best.worsened
    # A missing outcome is never better than each judged value in its place.
    if baseline not in ("pass", "fail"):
        as_pass = count_paired_cases(20, [("pass", candidate), *rest])
        missing = baseline == "missing"
        assert not missing or (counts.improved, counts.worsened) == (
            as_pass.improved,
            as_pass.worsened,
        )
    if candidate not in ("pass", "fail"):
        as_fail = count_paired_cases(20, [(baseline, "fail"), *rest])
        assert (counts.improved, counts.worsened) == (as_fail.improved, as_fail.worsened)


def test_one_improved_case_more_or_one_worsened_case_fewer_never_loses_the_state() -> None:
    for cases, threshold in ((9, "0.05"), (14, "0"), (20, "-0.05"), (30, "0.1")):
        states = {
            (improved, worsened): decide(
                PairedCaseCounts(cases, improved, worsened), threshold
            ).state
            for improved in range(cases + 1)
            for worsened in range(cases + 1 - improved)
        }
        for (improved, worsened), state in states.items():
            if state != "above":
                continue
            assert states.get((improved + 1, worsened), "above") == "above"
            assert worsened == 0 or states[improved, worsened - 1] == "above"


def test_a_wrong_answer_after_an_unplanned_image_is_a_missing_outcome() -> None:
    """The sample is withheld. With the same slots as failures it is above."""
    sample = next(row for row in OUTCOME_SAMPLES if row["name"] == "unplanned-image")
    assert sample["expected"]["state"] == "withheld"
    pairs = outcome_pairs(sample)
    assert decide(count_paired_cases(20, pairs)).state == "withheld"
    as_failure = [("fail" if slot == "unplanned_image" else slot, now) for slot, now in pairs]
    assert decide(count_paired_cases(20, as_failure)).state == "above"
    # For the candidate it counts as a failure.
    assert count_paired_cases(1, [("pass", "unplanned_image")]) == PairedCaseCounts(1, 0, 1)


def test_the_second_calculation_treats_each_failed_baseline_slot_as_a_pass() -> None:
    rest = [("fail", "pass")] * 7 + [("pass", "pass")] * 10
    for reason in FAILED_SLOT_REASONS:
        pairs = [(reason, "pass"), (reason, "fail"), (reason, reason)]
        counts = count_paired_cases(20, [*pairs, *rest])
        as_pass = count_paired_cases(
            20, [("pass", "pass"), ("pass", "fail"), ("pass", reason), *rest]
        )
        assert (counts.improved, counts.worsened) == (8, 0)
        assert counts.failed_baseline_slots_by_reason()[reason] == counts.failed_baseline_slots
        assert counts.failed_baseline_improved + counts.failed_baseline_same == len(pairs)
        second = counts.with_failed_baseline_missing()
        assert (second.improved, second.worsened) == (as_pass.improved, as_pass.worsened) == (7, 2)
        assert second.failed_baseline_slots == 0
        result = decide(counts)
        assert (result.state, result.state_with_failed_baseline_missing) == ("above", "withheld")
        assert result.baseline_failure_notice is True


def test_the_opposite_question_exchanges_the_slots_and_has_no_notice() -> None:
    pairs = (
        [("pass", "fail")] * 9 + [("pass", "agent_timeout")] * 2 + [("agent_timeout", "pass")] * 2
    )
    pairs += [("missing", "fail"), ("pass", "missing")]
    counts = count_paired_cases(30, pairs, exchange_arms=True)
    # The candidate is now in the baseline place: its missing outcome counts as a pass.
    # 9 and 2 cases improve, 2 get worse, and 15 planned cases have no record.
    assert counts == PairedCaseCounts(30, 11, 17)
    assert counts.failed_baseline_slots == 0
    worse = count_paired_cases(
        30, [("pass", "fail")] * 14 + [("pass", "pass")] * 16, exchange_arms=True
    )
    result = decide(worse, "0")
    assert (result.state, result.state_with_failed_baseline_missing) == ("above", None)
    assert result.baseline_failure_notice is False


def test_the_probability_of_a_wrong_above_stays_at_or_below_the_error_for_known_truths() -> None:
    """Add the probability of each result that is above, for truths at the threshold."""
    cases, threshold = 12, "0.05"
    required = table(cases, threshold).required_improved
    above = {
        (improved, worsened)
        for improved, worsened in results_of(cases)
        if worsened < len(required) and improved >= required[worsened]
    }
    assert largest_on_grid(family(cases, LEVEL, steps=60), above) <= LEVEL
    for improve, worsen in (("0.05", "0"), ("0.525", "0.475"), ("0.3", "0.25")):
        plan = paired_case_planning(
            cases, threshold=threshold, error_per_direction=ERROR, improve=improve, worsen=worsen
        )
        assert plan.chance_of_above <= LEVEL
