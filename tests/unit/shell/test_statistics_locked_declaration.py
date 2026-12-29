"""A declaration without blanks, as written before the run, and a run that leaves blanks."""

from __future__ import annotations

import argparse
import functools
import hashlib
import json
from collections.abc import Iterator, Mapping, Sequence
from itertools import combinations, product
from pathlib import Path
from typing import Any, cast

import pytest
from _repo_paths import repo_root

from eosa.cli import (
    statistics_bounds,
    statistics_input,
    statistics_judge,
    statistics_paired,
    statistics_rare,
)
from eosa.cli.main import main
from eosa.instrument.evidence.common_paired import ASSUMPTIONS
from eosa.instrument.evidence.harm_margin import ComparisonRule
from eosa.instrument.evidence.statistics_blanks import is_split
from eosa.instrument.evidence.statistics_report_binding import explain_primary_refusals
from eosa.instrument.evidence.statistics_selection import parse_declaration
from eosa.instrument.evidence.statistics_synthesis import (
    RULE_BY_SCHEMA,
    RULE_BY_STATED_SCHEMA,
    StatisticsLedgerError,
    SuppliedResult,
    build_ledger,
    check_ledger,
    parse_policy,
    synthesize,
)
from eosa.instrument.ingest.schema import packaged_validator
from eosa.instrument.service.rare_violation import exact_upper_limit

type Pair = tuple[int | None, int | None]
type Document = dict[str, Any]

SHA = "sha256:" + "1" * 64
NOT_KNOWN: Document = {"counted": None}
# The cohort of `test_statistics_missing_cases.py`: a stratum and a cluster for each case.
CASES = (("known_good", 0), ("known_good", 0), ("known_bad", 1), ("other", 0), ("rest", 1))
OUTCOMES: tuple[tuple[int, int], ...] = ((1, 0), (0, 1), (1, 0), (1, 1), (1, 1))
PLANNED = {name: sum(stratum == name for stratum, _ in CASES) for name, _ in CASES}


def _arm(value: int | None, *, v2: bool = False) -> Document:
    run = {"run": None} if v2 else {}
    if value is None:
        return {"status": "missing", "reason": "infra", **run}
    return {"status": "observed", "value": value, **run}


def _input(pairs: Sequence[Pair], *, v2: bool = False) -> Document:
    extra = {"one_means": "pass", "mixed_order_kept": True, "source": "eosa"} if v2 else {}
    return {
        "schema": (
            "goppi_eosa.paired_binary_common_input.v2"
            if v2
            else "goppi_eosa.paired_binary_common_input.v1"
        ),
        "stage": "held_out",
        "split": "confirm", "primary_repeat_index": 0, "additional_repeat_slots_excluded": 0,
        **extra,
        "cases": [
            {
                "case_id": f"case-{i}",
                "baseline": _arm(before, v2=v2), "candidate": _arm(after, v2=v2),
            }
            for i, (before, after) in enumerate(pairs)
        ],
    }


def _truth(pairs: Sequence[Pair]) -> tuple[int, int]:
    return sum(None not in pair for pair in pairs), sum(v is None for p in pairs for v in p)


def _declaration(design: str, complete: int, unavailable: int, planned: int = 5) -> Document:
    structure: Document = {
        "arms": 2, "pairing": "paired_by_case", "unit_of_analysis": "case",
        "planned_inventory": True,
    }
    counts: Document = {
        "planned_cases": planned, "complete_cases": complete, "unavailable_slots": unavailable,
        "judges": 1, "dimensions": 1, "agent_configs": 2,
    }
    goals = ["compare_versions", "violation_rate"]
    if design == "independent":
        structure["independent_units"], counts["runs"] = True, 1
    else:
        strata = design == "strata"
        structure |= {
            "dependence": "clustered", "cluster_unit": "document", "strata_declared": strata,
        }
        counts |= {"repeats": 1, "clusters": 2}
        if strata:
            goals.append("judge_validity")
            counts["strata"] = [
                {"stratum": name, "planned_cases": PLANNED[name]} for name in sorted(PLANNED)
            ]
    return {
        "schema": f"statistics_selection_input.v{1 if design == 'independent' else 2}",
        "goals": goals, "measurement": {"kind": "binary", "levels": None},
        "structure": structure, "counts": counts,
    }


def _groups(input_file: Path, *, strata: bool) -> Document:
    def names(picked: Iterator[int]) -> list[str]:
        return [f"case-{i}" for i in picked]

    return {
        "schema": "statistics_case_groups.v1", "cluster_unit": "document",
        "input_identity": "sha256:" + hashlib.sha256(input_file.read_bytes()).hexdigest(),
        "clusters": [
            {"group_id": f"g{index}",
             "case_ids": names(i for i, case in enumerate(CASES) if case[1] == index)}
            for index in (0, 1)
        ],
    } | ({"strata": [
        {"stratum": name, "label_source": "reference_label",
         "case_ids": names(i for i, case in enumerate(CASES) if case[0] == name)}
        for name in PLANNED
    ]} if strata else {})


class Methods:
    """Produce the real result documents of one small cohort in one directory."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.pairs(OUTCOMES, strata=False)
        rules = [f"--{name.replace('_', '-')}" for name in ASSUMPTIONS]
        plan = ("--make-policy", "--seed-hex", "ab" * 32, "--replicates", "64")
        grouped = ("--independent-clusters", "--cluster-sign-flip-invariance", *rules[2:])
        for broken in (False, True):
            # The broken plan does not assert `fixed_sample`.
            self.pairs(OUTCOMES, strata=False, v2=False)
            self.save(f"paired-{broken}", self.result(
                statistics_paired, *plan, *(r for r in rules if not broken or "fixed" not in r)
            ))
            self.pairs(OUTCOMES, strata=False, v2=True)
            self.save(f"cluster-{broken}", self.result(
                statistics_paired, "--groups", self.path("groups"), *plan,
                *(r for r in grouped if not broken or "fixed" not in r),
            ))
            for arm in ("candidate", "baseline"):
                rate = {"arm": arm, "violation_value": 0, "confidence": 0.95}
                self.save(f"rare-{arm}-{broken}", rate | {
                    "schema": "rare_violation_policy.v1", "independent_units": not broken,
                })
                for stratum in (None, "other"):
                    self.save(f"rate-{arm}-{broken}-{stratum}", rate | {
                        "schema": "rare_violation_policy.v2", "dependence": "clustered",
                        "independent_clusters": not broken, "stratum": stratum,
                    })
            self.save(f"judge-{broken}", {
                "schema": "judge_validity_policy.v1", "known_good_expected": 1,
                "known_bad_expected": 0, "confidence": 0.95, "dependence": "clustered",
                "independent_clusters": not broken,
            })

    def path(self, name: str) -> str:
        return str(self.root / f"{name}.json")

    def save(self, name: str, document: object) -> str:
        Path(self.path(name)).write_text(json.dumps(document))
        return self.path(name)

    def pairs(self, pairs: Sequence[Pair], *, strata: bool, v2: bool = False) -> None:
        source = Path(self.save("input", _input(pairs, v2=v2)))
        self.save("groups", _groups(source, strata=strata))

    def result(self, module: Any, *argv: str) -> Document:
        parser = argparse.ArgumentParser()
        module.configure(parser)
        return module.produce(parser.parse_args(["--input", self.path("input"), *argv]))

    def options(self, design: str, *, broken: bool) -> dict[str, list[Document]]:
        """List the possible results of each method that a declaration of the design selects."""
        rule = "--policy"
        groups = ("--groups", self.path("groups"))
        bounds = {"bounds": [self.result(statistics_bounds)]}
        if design == "independent":
            return bounds | {
                "paired": [
                    self.result(statistics_paired, rule, self.path(f"paired-{broken}"))
                ],
                "rate": [
                    self.result(statistics_rare, rule, self.path(f"rare-{arm}-{broken}"))
                    for arm in ("candidate", "baseline")
                ],
            }
        rates = [
            self.result(
                statistics_rare, *groups, rule, self.path(f"rate-{arm}-{broken}-{stratum}")
            )
            for arm, stratum in (("candidate", None), ("baseline", None), ("candidate", "other"))
            if stratum is None or design == "strata"
        ]
        if design == "strata":
            judged = self.result(statistics_judge, *groups, rule, self.path(f"judge-{broken}"))
            return bounds | {"rate": rates, "judge": [judged]}
        paired = self.result(
            statistics_paired, *groups, rule, self.path(f"cluster-{broken}")
        )
        return bounds | {"rate": rates, "paired": [paired]}


@pytest.fixture
def methods(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Methods:
    # Each contract stays the same during the test, so one check of its own schema is enough.
    cached = functools.cache(packaged_validator)
    for module in (
        statistics_input, statistics_bounds, statistics_judge, statistics_paired, statistics_rare
    ):
        if hasattr(module, "packaged_validator"):
            monkeypatch.setattr(module, "packaged_validator", cached)
    return Methods(tmp_path)


def _combinations(options: Mapping[str, list[Document]]) -> Iterator[list[Document]]:
    """List each combination of results: every subset, with one result of each method."""
    for size in range(len(options) + 1):
        for names in combinations(options, size):
            yield from map(list, product(*(options[name] for name in names)))


POLICIES = [
    parse_policy({
        "schema": "statistics_synthesis_policy.v1", "compare_versions": {"harm_margin": 0.1},
        "violation_rate": {"max_violations": limit},
    }, SHA)
    for limit in (0, 2)
]


POLICIES_V4 = [
    parse_policy(
        {
            "schema": "statistics_synthesis_policy.v4", "one_means": "pass",
            "compare_versions": {
                "harm_margin": "0.1", "missing_outcomes": "count_against_candidate",
            },
            "violation_rate": {"max_violations": limit, "blanks": "person_decides"},
        },
        SHA,
        comparison=ComparisonRule("pass", "0.1", "count_against_candidate"),
    )
    for limit in (0, 2)
]


def _ledger(source: Document, results: Sequence[Document]) -> Document:
    supplied = [SuppliedResult(row["schema"], row, SHA) for row in results]
    ledger = build_ledger(source, parse_declaration(source), SHA, supplied)
    check_ledger(ledger, parse_declaration(source))
    return ledger


def _codes(report: Document) -> list[set[str]]:
    return [set(report["reasons"]), *(set(goal["codes"]) for goal in report["goals"])]


def _has_all_codes(report: Document, other: Document) -> bool:
    return all(
        mine >= theirs for mine, theirs in zip(_codes(report), _codes(other), strict=True)
    )


def _check_locked_answer(
    design: str, pairs: Sequence[Pair], results: list[Document]
) -> tuple[Document, bool]:
    """Compare the locked declaration with one that states the counted numbers."""
    complete, unavailable = _truth(pairs)
    locked = _ledger(_declaration(design, len(CASES), 0), results)
    source = _declaration(design, complete, unavailable)
    selected = {row["rule"] for row in _ledger(source, [])["entries"]}
    all_rules = RULE_BY_SCHEMA | RULE_BY_STATED_SCHEMA
    permitted = [row for row in results if all_rules[row["schema"]].rule in selected]
    counted = _ledger(source, permitted)
    assert "outcome_counts" not in counted
    policies = POLICIES_V4 if locked["schema"] == "statistics_ledger.v9" else POLICIES
    for policy in policies:
        if counted["schema"] != locked["schema"]:
            continue
        first, second = (
            cast(Document, synthesize(ledger, SHA, policy, exact_upper_limit))
            for ledger in (locked, counted)
        )
        assert (first["conclusion"], first["evidence_state"]) == (
            second["conclusion"], second["evidence_state"]
        )
        assert [row["finding"] for row in first["goals"]] == [
            row["finding"] for row in second["goals"]
        ]
        # If the results count the cohort, no reason that the counted numbers give is hidden.
        if locked.get("outcome_counts", NOT_KNOWN)["counted"] is not None:
            assert _has_all_codes(first, second)
    return locked, len(permitted) != len(results)


PATTERNS = [tuple(bool(mask >> slot & 1) for slot in range(10)) for mask in range(4**5)]


@pytest.mark.parametrize("part", range(4))
@pytest.mark.parametrize("design", ("independent", "clustered", "strata"))
def test_a_locked_declaration_never_gives_a_better_answer_than_the_counted_one(
    methods: Methods, design: str, part: int
) -> None:
    """Test every missing pattern of the small cohort with each combination of results."""
    refused = 0
    for index, missing in enumerate(PATTERNS):
        if index % 4 != part:
            continue
        slots = [None if gone else v for gone, v in zip(missing, sum(OUTCOMES, ()), strict=True)]
        pairs: list[Pair] = list(zip(slots[::2], slots[1::2], strict=True))
        methods.pairs(pairs, strata=design == "strata", v2=design != "independent")
        complete, unavailable = _truth(pairs)
        for results in _combinations(methods.options(design, broken=index % 8 > 3)):  # noqa: PLR2004
            ledger, dropped = _check_locked_answer(design, pairs, results)
            refused += dropped
            shown = ledger.get("outcome_counts")
            counts_cohort = any(
                "bounds" in row or "transitions" in row.get("result", row)
                or "cluster_sizes" in row.get("result", {})
                or (is_split(row) and row["policy"].get("stratum") is None)
                for row in results
            )
            if shown is None:
                assert not counts_cohort or not unavailable
                continue
            assert shown["declared"] == {"complete_cases": len(CASES), "unavailable_slots": 0}
            assert shown["counted"] == ({
                "complete_cases": complete, "unavailable_slots": unavailable,
            } if counts_cohort else None)
    # The locked declaration selected the paired method, but too few complete pairs remained.
    assert bool(refused) == (design == "independent")


def _refusal(source: Document, results: Sequence[Document]) -> str:
    with pytest.raises(StatisticsLedgerError) as caught:
        _ledger(source, results)
    return caught.value.code


BLANK: list[Pair] = [(1, 0), (0, None), (1, 0), (None, 1), (1, 1)]
OVERSIZED = (2**53, float(2**53), 1e16)


@pytest.mark.parametrize("v2", [False, True])
def test_ledger_rejects_oversized_counts_without_schema_validation(
    methods: Methods, v2: bool
) -> None:
    data = _input(BLANK, v2=v2)
    if v2:
        data["cases"][3]["baseline"].update(status="endpoint_failure", reason="agent_build")
    methods.save("input", data)
    options = methods.options("independent", broken=False)
    paired, rate = options["paired"][0], options["rate"][0]
    source = _declaration("independent", 5, 0)
    _ledger(source, [paired, rate])
    counts = rate["counts"]
    edits = [
        (paired["result"]["unavailable_by_reason"][0], "count", "INVALID_LEDGER"),
        (counts, "planned_opportunities", "RESULT_BLANKS_MISMATCH"),
        (counts, "complete_cases", "RESULT_BLANKS_MISMATCH"),
        (rate["policy"], "violation_value", "RESULT_BLANKS_MISMATCH"),
        (counts["candidate"], "observed_failures", "RESULT_BLANKS_MISMATCH"),
        (counts["baseline"], "endpoint_failures_counted", "RESULT_BLANKS_MISMATCH"),
        (counts["baseline"]["endpoint_failures_by_reason"][0], "count", "RESULT_BLANKS_MISMATCH"),
        (counts["candidate"]["blanks_by_reason"][0], "count", "RESULT_BLANKS_MISMATCH"),
    ] if v2 else [
        (counts, "observed_violations", "INVALID_LEDGER"),
        (counts, "unavailable_opportunities", "INVALID_LEDGER"),
    ]
    for row, field, reason in edits:
        original = row[field]
        for value in OVERSIZED:
            row[field] = value
            assert _refusal(source, [paired, rate]) == reason
        row[field] = original


def test_refusal_details_reject_oversized_outcome_counts(methods: Methods) -> None:
    methods.pairs([(1, 0), *[(None, None)] * 4], strata=False)
    bounds = methods.options("independent", broken=False)["bounds"]
    ledger = _ledger(_declaration("independent", 5, 0), bounds)
    counted = ledger["outcome_counts"]["counted"]
    for field in ("complete_cases", "unavailable_slots"):
        for value in OVERSIZED:
            ledger["outcome_counts"]["counted"] = counted | {field: value}
            with pytest.raises(StatisticsLedgerError, match="INVALID_LEDGER"):
                explain_primary_refusals(ledger)


def test_a_locked_declaration_must_still_match_the_plan(methods: Methods) -> None:
    for design in ("independent", "strata"):
        methods.pairs(BLANK, strata=True, v2=design != "independent")
        options = methods.options(design, broken=False)
        for name, (result, *_) in options.items():
            wrong = _declaration(design, 6, 0, planned=6)
            if design == "strata":
                wrong["counts"]["strata"][0]["planned_cases"] += 1
            assert _refusal(wrong, [result]) == "DECLARATION_COUNTS_MISMATCH", name
            if design == "strata" and name != "bounds":
                other = _declaration(design, 5, 0)
                rows = other["counts"]["strata"]
                rows[0]["planned_cases"], rows[1]["planned_cases"] = 2, 1
                assert _refusal(other, [result]) == "DECLARATION_COUNTS_MISMATCH"
    grouped = _declaration("clustered", 5, 0)
    methods.pairs(BLANK, strata=False, v2=True)
    result = methods.options("clustered", broken=False)["paired"]
    assert _ledger(grouped, result)["outcome_counts"]["counted"]["unavailable_slots"] == 2  # noqa: PLR2004
    grouped["counts"]["clusters"] = 3
    assert _refusal(grouped, result) == "DECLARATION_COUNTS_MISMATCH"


def test_results_of_one_ledger_must_agree_with_a_locked_declaration(methods: Methods) -> None:
    """The results count one cohort. No declaration can hide that they disagree."""
    methods.pairs(BLANK, strata=False)
    results = {name: row[0] for name, row in methods.options("independent", broken=False).items()}
    locked = _declaration("independent", 5, 0)
    other = json.loads(json.dumps(results["bounds"]))
    other["counts"] |= {"complete_cases": 4, "unavailable_slots": 1}
    assert _refusal(locked, [results["paired"], other]) == "RESULT_COUNTS_MISMATCH"
    rate = json.loads(json.dumps(results["rate"]))
    rate["counts"]["unavailable_opportunities"] = 3
    assert _refusal(locked, [results["bounds"], rate]) == "DECLARATION_COUNTS_MISMATCH"
    moved = json.loads(json.dumps(results["bounds"]))
    moved["bounds"]["lower_numerator"] += 1
    assert _refusal(locked, [results["paired"], moved]) == "PAIRED_COUNTS_MISMATCH"


@pytest.mark.parametrize("stated", ((4, 1), (3, 3), (2, 3)))
def test_a_declaration_that_states_blanks_must_match_exactly(
    methods: Methods, stated: tuple[int, int]
) -> None:
    methods.pairs(BLANK, strata=False)
    bounds = methods.options("independent", broken=False)["bounds"]
    assert "outcome_counts" not in _ledger(_declaration("independent", 3, 2), bounds)
    assert _refusal(_declaration("independent", *stated), bounds) == "DECLARATION_COUNTS_MISMATCH"


def test_an_edited_count_in_a_ledger_is_refused(methods: Methods) -> None:
    methods.pairs(BLANK, strata=False)
    source = _declaration("independent", 5, 0)
    parsed = parse_declaration(source)
    ledger = _ledger(source, methods.options("independent", broken=False)["bounds"])
    changed = [json.loads(json.dumps(ledger)) for _ in range(3)]
    changed[0]["outcome_counts"]["counted"]["complete_cases"] = 4
    del changed[1]["outcome_counts"]
    changed[2]["schema"] = "statistics_ledger.v1"
    for edited in changed:
        with pytest.raises(StatisticsLedgerError, match="LEDGER_OUTCOME_COUNTS_MISMATCH"):
            check_ledger(edited, parsed)


class Commands:
    """Run public commands and keep each JSON output as a file."""

    def __init__(self, root: Path, capsys: pytest.CaptureFixture[str]) -> None:
        self.root, self.capsys = root, capsys

    def text(self, *argv: str) -> str:
        status = main([*argv])
        streams = self.capsys.readouterr()
        assert status == 0, streams.err
        return streams.out

    def save(self, name: str, *argv: str) -> str:
        path = self.root / name
        path.write_text(self.text(*argv))
        return str(path)


@pytest.fixture
def commands(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> Commands:
    return Commands(tmp_path, capsys)


def _views(commands: Commands, methods: Methods, results: Sequence[Document]) -> list[str]:
    """Return the ledger, the synthesis, their other view, and the report as text."""
    declaration = methods.save("declaration", _declaration("independent", 5, 0))
    files = [methods.save(f"result-{i}", row) for i, row in enumerate(results)]
    record = ["statistics-ledger", "--declaration", declaration,
              *(part for path in files for part in ("--result", path))]
    ledger = commands.save("ledger.json", *record, "--json")
    policy = methods.save("policy", {
        "schema": "statistics_synthesis_policy.v1", "compare_versions": {"harm_margin": 0.1},
        "violation_rate": None,
    })
    read = [
        "statistics-ledger", "--ledger", ledger, "--for-self-improvement-gate", "--policy", policy,
    ]
    synthesis = commands.save("synthesis.json", *read, "--report-ready", "--json")
    selection = commands.save("selection.json", "statistics-select", "--input", declaration,
                              "--json")
    report = ["render-report", "--selection", selection, "--synthesis", synthesis,
              "--ledger", ledger, "--format", "html"]
    return [
        commands.text(*record, "--view", "summary"), commands.text(*record),
        commands.text(*read, "--view", "summary"), commands.text(*read), commands.text(*report),
    ]


def test_each_text_shows_the_declared_and_the_counted_numbers(
    methods: Methods, commands: Commands
) -> None:
    methods.pairs(BLANK, strata=False)
    options = methods.options("independent", broken=False)
    sentence = (
        "Complete cases: 5 declared, 3 counted. Unavailable outcomes: 0 declared, 2 counted. "
        "All findings use the counted numbers."
    )
    for text in _views(commands, methods, [*options["bounds"], *options["paired"]]):
        assert sentence in text


def test_each_text_says_that_the_counted_numbers_are_not_known(
    methods: Methods, commands: Commands
) -> None:
    methods.pairs(BLANK, strata=False)
    sentence = "Complete cases: 5 declared, not known after the run."
    for text in _views(commands, methods, methods.options("independent", broken=False)["rate"][:1]):
        assert sentence in text


def test_each_text_names_a_method_that_the_counted_pairs_do_not_permit(
    methods: Methods, commands: Commands
) -> None:
    methods.pairs([(1, 0), (0, None), (None, 0), (None, 1), (1, None)], strata=False)
    options = methods.options("independent", broken=False)
    for text in _views(commands, methods, [*options["bounds"], *options["paired"]]):
        assert (
            "The counted numbers do not permit: compare_versions.paired_common.v1 "
            "(INSUFFICIENT_PAIRS)." in text
        )


@pytest.mark.parametrize("method", ("bounds", "rate"))
def test_refusal_details_explain_a_method_that_the_counted_pairs_do_not_permit(
    methods: Methods, commands: Commands, method: str
) -> None:
    """A violation result counts one arm, so it shows that a pair is missing, not how many."""
    methods.pairs([(1, 0), *[(None, None)] * 4], strata=False)
    options = methods.options("independent", broken=False)
    report = _views(commands, methods, options[method][:1])[-1]
    synthesis = json.loads((commands.root / "synthesis.json").read_text())
    condition = next(
        condition for row in synthesis["refusal_details"] for condition in row["conditions"]
        if row["rule"] == "compare_versions.paired_common.v1"
    )
    assert condition == {
        "code": "INSUFFICIENT_PAIRS", "check": "two_complete_pairs",
        "current": 1 if method == "bounds" else None, "required": {"minimum": 2},
        "next_action": "COLLECT_MORE_COMPLETE_PAIRS",
    }
    assert "COLLECT_MORE_COMPLETE_PAIRS" in report


def test_a_known_label_result_names_a_broken_rule_next_to_a_blank(methods: Methods) -> None:
    source = _declaration("strata", 5, 0)
    named: list[Any] = []
    for pairs in (OUTCOMES, BLANK):
        for broken in (False, True):
            methods.pairs(pairs, strata=True, v2=True)
            judged = methods.options("strata", broken=broken)["judge"]
            report: Document = synthesize(
                _ledger(source, judged), SHA, POLICIES_V4[0], exact_upper_limit
            )
            row = next(row for row in report["methods"] if row["command"] == "statistics-judge")
            named.append(row.get("result_reasons", row["result_reason"]))
    assert named == [
        None, None, "unavailable_opportunities",
        ["unavailable_opportunities", "independence_unasserted"],
    ]


INVENTED = "no_between_cluster_resampling"
BOTH_REASONS = ["primary_unavailable", "fixed_sample_unasserted"]


@pytest.mark.parametrize("design,edited", (
    ("independent", {"reasons": [*BOTH_REASONS, "insufficient_cases"]}),
    ("independent", {"reasons": BOTH_REASONS[::-1]}),
    ("independent", {"reasons": BOTH_REASONS[::-1], "reason": BOTH_REASONS[1]}),
    ("clustered", {"reasons": BOTH_REASONS[::-1], "test_reasons": BOTH_REASONS[::-1],
                   "reason": BOTH_REASONS[1], "test_reason": BOTH_REASONS[1]}),
    ("clustered", {"reasons": [BOTH_REASONS[0], INVENTED, BOTH_REASONS[1]],
                   "test_reasons": [BOTH_REASONS[0], INVENTED, BOTH_REASONS[1]]}),
    ("clustered", {"reasons": BOTH_REASONS[:1]}),
    ("clustered", {"test_reason": BOTH_REASONS[1]}),
))
def test_a_paired_result_with_edited_reasons_is_refused(
    methods: Methods, design: str, edited: Document
) -> None:
    """The order is fixed, and the counts show some reasons, so an edit can contradict them."""
    methods.pairs(BLANK, strata=False, v2=design == "clustered")
    result = methods.options(design, broken=True)["paired"][0]
    _ledger(_declaration(design, 5, 0), [result])
    result["result"] |= edited
    with pytest.raises(StatisticsLedgerError, match="RESULT_REASONS_MISMATCH"):
        _ledger(_declaration(design, 5, 0), [result])


@pytest.mark.parametrize("pairs", (OUTCOMES, BLANK))
@pytest.mark.parametrize("design", ("independent", "clustered"))
def test_each_list_of_reasons_that_eosa_writes_is_accepted(
    methods: Methods, design: str, pairs: Sequence[Pair]
) -> None:
    methods.pairs(pairs, strata=False, v2=design == "clustered")
    name, groups = "paired-False", ()
    if design == "clustered":
        name, groups = "cluster-False", ("--groups", methods.path("groups"))
    policy = json.loads(Path(methods.path(name)).read_text())
    rules = [key for key, value in policy.items() if isinstance(value, bool)]
    assert len(rules) == len(ASSUMPTIONS)
    for holds in product((False, True), repeat=len(rules)):
        changed = methods.save("changed", policy | dict(zip(rules, holds, strict=True)))
        result = methods.result(statistics_paired, *groups, "--policy", changed)
        _ledger(_declaration(design, 5, 0), [result])


def test_a_report_refuses_a_synthesis_with_other_outcome_counts(
    methods: Methods, commands: Commands
) -> None:
    """The digest of an edited synthesis can be correct, so the counts are compared too."""
    methods.pairs(BLANK, strata=False)
    _views(commands, methods, methods.options("independent", broken=False)["bounds"])
    synthesis = json.loads((commands.root / "synthesis.json").read_text())
    synthesis["outcome_counts"]["counted"]["complete_cases"] = 4
    edited = methods.save("edited", synthesis)
    pin = "sha256:" + hashlib.sha256(Path(edited).read_bytes()).hexdigest()
    status = main([
        "render-report", "--selection", methods.path("selection"), "--synthesis", edited,
        "--ledger", methods.path("ledger"), "--format", "md", "--synthesis-sha256", pin,
    ])
    assert status != 0
    assert "REPORT_OUTCOME_COUNTS_MISMATCH" in commands.capsys.readouterr().err


def test_analysis_choices_can_mix_a_locked_and_a_complete_ledger(
    methods: Methods, commands: Commands
) -> None:
    declaration = methods.save("declaration", _declaration("independent", 5, 0))
    ledgers: list[str] = []
    for name, pairs in (("complete", OUTCOMES), ("blank", BLANK)):
        methods.pairs(pairs, strata=False)
        result = methods.save(
            f"bounds-{name}", methods.options("independent", broken=False)["bounds"][0]
        )
        ledgers += ["--ledger", commands.save(
            f"ledger-{name}.json", "statistics-ledger", "--declaration", declaration,
            "--result", result, "--json",
        )]
    policy = methods.save("policy", {
        "schema": "statistics_synthesis_policy.v1", "compare_versions": {"harm_margin": 0.1},
        "violation_rate": None,
        "multiverse": {"primary": "complete", "choices": ["complete", "blank"]},
    })
    read = ["statistics-ledger", *ledgers, "--for-self-improvement-gate", "--policy", policy]
    ready = commands.save("ready.json", *read, "--report-ready", "--json")
    report = json.loads(Path(ready).read_text())
    assert report["schema"] == "statistics_synthesis.v4" and "outcome_counts" not in report
    first, second = report["multiverse"]["choices"]
    assert "outcome_counts" not in first
    assert second["outcome_counts"]["counted"]["complete_cases"] == 3  # noqa: PLR2004
    assert "Analysis choice blank. Complete cases: 5 declared, 3" in commands.text(
        *read, "--view", "summary"
    )
    selection = commands.save(
        "selection.json", "statistics-select", "--input", declaration, "--json"
    )
    assert "Analysis choice 2. Complete cases: 5 declared, 3 counted." in commands.text(
        "render-report", "--selection", selection, "--synthesis", ready, *ledgers, "--format", "md"
    )


EARLIER = repo_root(Path(__file__).resolve()) / "tests/fixtures/statistics-eosa-0.0.6"
# The reasons that a 0.0.6 file already shows. Its paired results name one reason only.
EARLIER_REASONS: dict[str, dict[str, list[str]]] = {
    "complete": {},
    "blank": {},
    "blank-and-broken-rule": {
        "statistics-rare": ["independent_units_unasserted", "unavailable_opportunities"],
    },
    "cost-blank-and-broken-rule": {
        "statistics-cost": ["runs_not_measurement_grade", "inference_assumptions_unasserted"],
    },
}


def test_earlier_grouped_v1_ledger_is_refused_with_version_not_read(
    capsys: pytest.CaptureFixture[str],
) -> None:
    folder = EARLIER / "grouped-blank-and-broken-rule"
    assert main([
        "statistics-ledger", "--ledger", str(folder / "ledger.json"), "--json",
    ]) == 2  # noqa: PLR2004
    err = json.loads(capsys.readouterr().err)
    assert (err["schema"], err["reason"], err["location"]) == (
        "evidence_error.v4", "VERSION_NOT_READ", "/ledger"
    )
REASON_MEMBERS = {"schema", "reasons", "codes", "result_reasons", "report_binding"}


def _without_reasons(value: object) -> object:
    if isinstance(value, dict):
        members = cast(Document, value)
        return {
            key: _without_reasons(item)
            for key, item in members.items() if key not in REASON_MEMBERS
        }
    if isinstance(value, list):
        return [_without_reasons(item) for item in cast(list[object], value)]
    return value


@pytest.mark.parametrize("name", EARLIER_REASONS)
def test_files_of_eosa_0_0_6_keep_their_answer(commands: Commands, name: str) -> None:
    folder = EARLIER / name
    ledger = str(folder / "ledger.json")
    stored = json.loads((folder / "synthesis.json").read_text())
    read = [
        "statistics-ledger", "--ledger", ledger, "--for-self-improvement-gate",
        "--policy", str(folder / "policy.json"),
    ]
    text = commands.text(*read, "--report-ready", "--json")
    report = json.loads(text)
    if not EARLIER_REASONS[name]:
        assert text == (folder / "synthesis.json").read_text()
    assert _without_reasons(report) == _without_reasons(stored)
    assert _has_all_codes(report, stored)
    assert {
        row["command"]: row["result_reasons"]
        for row in report["methods"] if "result_reasons" in row
    } == EARLIER_REASONS[name]
    made_again = commands.save("again.json", *read, "--report-ready", "--json")
    for synthesis in (str(folder / "synthesis.json"), made_again):
        assert "needs_human_review" in commands.text(
            "render-report", "--selection", str(folder / "selection.json"),
            "--synthesis", synthesis, "--ledger", ledger, "--format", "md",
        )
