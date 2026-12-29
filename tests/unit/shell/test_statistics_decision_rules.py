"""Findings that recorded evidence must not support, through the public commands.

Each test uses synthetic outcomes for which an earlier rule stated harm or no harm.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from html import unescape
from pathlib import Path
from typing import Any, cast

import pytest
from _gate_option import GATE
from _repo_paths import repo_root
from eosa_core.canonical import content_digest
from test_cli_statistics_cost import cost_declaration, cost_inventory
from test_cli_statistics_design import report_from_ledger

from eosa.cli.main import main
from eosa.cli.statistics_comparison_text import GATE_SENTENCE
from eosa.instrument.evidence.statistics_selection import MAX_COUNT

ROOT = repo_root(Path(__file__).resolve())
ERROR_EXIT = 2
SEED = "11" * 32
ASSERTED = (
    "--independent-units", "--sign-flip-invariance", "--fixed-sample",
    "--pre-outcome-uniform-sampling",
)
type Pair = tuple[int | None, int | None]


REVIEW = "needs_human_review"
UNDECIDED = (
    "The evidence does not decide if the candidate is worse by more than the registered margin."
)


class Bench:
    """Run public commands in one directory and keep each JSON output as a file."""

    def __init__(self, root: Path, capsys: pytest.CaptureFixture[str]) -> None:
        self.root = root
        self.capsys = capsys

    def write(self, name: str, document: object) -> str:
        path = self.root / name
        path.write_text(json.dumps(document))
        return str(path)

    def load(self, path: str) -> dict[str, Any]:
        return cast(dict[str, Any], json.loads(Path(path).read_text()))

    def run(self, name: str, *argv: str) -> str:
        status = main([*argv, "--json"])
        streams = self.capsys.readouterr()
        assert status == 0, f"{argv[0]}: {streams.err}"
        assert not streams.err
        path = self.root / name
        path.write_text(streams.out)
        return str(path)

    def pairs(self, pairs: Sequence[Pair]) -> str:
        def arm(value: int | None) -> dict[str, object]:
            if value is None:
                return {"status": "missing", "reason": "infra"}
            return {"status": "observed", "value": value}

        return self.write("input.json", {
            "schema": "goppi_eosa.paired_binary_common_input.v1",
            "stage": "held_out", "split": "confirm",
            "primary_repeat_index": 0, "additional_repeat_slots_excluded": 0,
            "cases": [
                {"case_id": f"case-{i:03d}", "baseline": arm(before), "candidate": arm(after)}
                for i, (before, after) in enumerate(pairs)
            ],
        })

    def pairs_v2(self, pairs: Sequence[Pair]) -> str:
        def arm(value: int | None) -> dict[str, object]:
            if value is None:
                return {"status": "missing", "reason": "infra", "run": None}
            return {"status": "observed", "value": value, "run": None}

        return self.write("input.json", {
            "schema": "goppi_eosa.paired_binary_common_input.v2",
            "stage": "held_out", "split": "confirm",
            "primary_repeat_index": 0, "additional_repeat_slots_excluded": 0,
            "one_means": "pass", "mixed_order_kept": True, "source": "eosa",
            "cases": [
                {"case_id": f"case-{i:03d}", "baseline": arm(before), "candidate": arm(after)}
                for i, (before, after) in enumerate(pairs)
            ],
        })

    def declaration(
        self, pairs: Sequence[Pair], goal: str, *, dependence: str | None = None,
        clusters: int | None = None, strata: dict[str, int] | None = None,
    ) -> str:
        counts: dict[str, object] = {
            "planned_cases": len(pairs),
            "complete_cases": sum(None not in pair for pair in pairs),
            "unavailable_slots": sum(value is None for pair in pairs for value in pair),
            "judges": 1, "dimensions": 1, "agent_configs": 2,
        }
        structure: dict[str, object] = {
            "arms": 2, "pairing": "paired_by_case", "unit_of_analysis": "case",
            "planned_inventory": True,
        }
        if dependence is None:
            schema = "statistics_selection_input.v1"
            counts["runs"] = 1
            structure["independent_units"] = True
        else:
            schema = "statistics_selection_input.v2"
            counts |= {"repeats": 1, "clusters": clusters}
            structure |= {
                "dependence": dependence, "strata_declared": strata is not None,
                "cluster_unit": "conversation" if dependence == "clustered" else None,
            }
            if strata is not None:
                counts["strata"] = [
                    {"stratum": name, "planned_cases": size} for name, size in strata.items()
                ]
        return self.write("declaration.json", {
            "schema": schema, "goals": [goal],
            "measurement": {"kind": "binary", "levels": None},
            "structure": structure, "counts": counts,
        })

    def groups(self, input_file: str, clusters: Sequence[Sequence[int]],
               strata: Mapping[str, Sequence[int]] | None = None) -> str:
        def names(cases: Sequence[int]) -> list[str]:
            return [f"case-{i:03d}" for i in cases]

        document: dict[str, object] = {
            "schema": "statistics_case_groups.v1",
            "input_identity": "sha256:"
            + hashlib.sha256(Path(input_file).read_bytes()).hexdigest(),
            "cluster_unit": "conversation",
            "clusters": [
                {"group_id": f"group-{i:02d}", "case_ids": names(cases)}
                for i, cases in enumerate(clusters)
            ],
        }
        if strata is not None:
            document["strata"] = [
                {"stratum": name, "label_source": "reference_label", "case_ids": names(cases)}
                for name, cases in strata.items()
            ]
        return self.write("groups.json", document)

    def ledger(self, declaration: str, *results: str, extra: Sequence[str] = ()) -> str:
        supplied = [part for path in results for part in ("--result", path)]
        return self.run(
            "ledger.json", "statistics-ledger", "--declaration", declaration, *supplied, *extra
        )

    def synthesis(
        self, ledger: str, *, margin: float | None = None, limit: int | None = None,
        extra: Sequence[str] = (),
    ) -> tuple[dict[str, Any], str, str]:
        """Return the synthesis, its human summary, and its rendered report."""
        if self.load(ledger)["schema"] == "statistics_ledger.v9":
            policy = self.write("synthesis-policy.json", {
                "schema": "statistics_synthesis_policy.v4",
                "one_means": "pass",
                "compare_versions": None if margin is None else {
                    "harm_margin": f"{margin:g}", "missing_outcomes": "count_against_candidate",
                },
                "violation_rate": None if limit is None else {
                    "max_violations": limit, "blanks": "person_decides",
                },
            })
            report, text = report_from_ledger(ledger, self.capsys, "--policy", policy, *extra)
            options = ["--ledger", ledger, "--policy", policy, *extra, "--view", "summary"]
            assert main(["statistics-ledger", *options]) == 0
            return report, self.capsys.readouterr().out, text
        policy = self.write("synthesis-policy.json", {
            "schema": "statistics_synthesis_policy.v1",
            "compare_versions": None if margin is None else {"harm_margin": margin},
            "violation_rate": None if limit is None else {"max_violations": limit},
        })
        return self.views(ledger, policy, *extra)

    def views(self, ledger: str, policy: str, *extra: str) -> tuple[dict[str, Any], str, str]:
        report, text = report_from_ledger(ledger, self.capsys, *GATE, policy, *extra)
        options = ["--ledger", ledger, *GATE, policy, *extra, "--view", "summary"]
        assert main(["statistics-ledger", *options]) == 0
        return report, self.capsys.readouterr().out, text

    def checklist(self, pairs: Sequence[Pair], size: int) -> tuple[str, str, str]:
        """Write one table with one item for each pair, and its paired and groups files."""
        def cell(value: int | None) -> dict[str, object]:
            return {
                "item_id": "item", "value": None if value is None else bool(value),
                "null_reason": "missing" if value is None else None,
            }

        table = self.write("table.json", {
            "schema": "checklist_table.v1",
            "source": {
                "format": "synthetic.checklist", "format_version": "1",
                "raw_hash": "sha256:" + "a" * 64,
            },
            "stage": "held_out", "split": "confirm", "cluster_unit": "conversation",
            "planned_items": [{"item_id": "item", "stratum": None, "label_source": None}],
            "units": [
                {
                    "unit_id": f"{arm}-{i:03d}", "arm": arm, "pair_id": f"pair-{i:03d}",
                    "cluster_id": f"group-{i // size:02d}", "items": [cell(value)],
                }
                for i, pair in enumerate(pairs)
                for arm, value in zip(("baseline", "candidate"), pair, strict=True)
            ],
        })
        paired, groups = (
            self.run(f"{view}.json", "project-checklist", "--input", table, "--view", view)
            for view in ("paired", "groups")
        )
        return table, paired, groups

    def paired_policy(self, input_file: str, *options: str) -> dict[str, Any]:
        return self.load(self.run(
            "paired-policy.json", "statistics-paired", "--input", input_file,
            "--make-policy", "--seed-hex", SEED, "--replicates", "200", *ASSERTED, *options,
        ))

    def compare(
        self, pairs: Sequence[Pair], margin: float, policy: dict[str, Any] | None = None
    ) -> tuple[dict[str, Any], str, str]:
        source = self.pairs(pairs)
        resampling = self.write("policy.json", policy or self.paired_policy(source))
        paired = self.run(
            "paired.json", "statistics-paired", "--input", source, "--policy", resampling
        )
        bounds = self.run("bounds.json", "statistics-bounds", "--input", source)
        declaration = self.declaration(pairs, "compare_versions")
        return self.synthesis(self.ledger(declaration, paired, bounds), margin=margin)


@pytest.fixture
def bench(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> Bench:
    return Bench(tmp_path, capsys)


def _outcome(report: dict[str, Any]) -> tuple[str, str, list[str]]:
    goal = report["goals"][0]
    return report["conclusion"], goal["finding"], goal["codes"]


@pytest.mark.parametrize("pairs", ([(1, 0)] * 2, [(1, 1)] * 6))
def test_a_few_pairs_establish_neither_harm_nor_no_harm(
    bench: Bench, pairs: Sequence[Pair]
) -> None:
    report, summary, text = bench.compare(pairs, 0.1)
    assert _outcome(report) == (REVIEW, "undetermined", ["INSUFFICIENT_INDEPENDENT_UNITS"])
    interval = report["goals"][0]["decision_interval"]
    assert interval["independent_units"] == len(pairs)
    assert (interval["minimum_units_no_harm"], interval["minimum_units_harm"]) == (6, 8)
    values = report["methods"][0]["values"]
    assert values["interval_coverage"] == "not_established_for_small_samples"
    for shown in (summary, text):
        assert f"from {len(pairs)} independent units" in shown
        assert UNDECIDED in shown
        assert "Coverage at this level is not established for small samples." in shown


@pytest.mark.parametrize("cases", (6, 20, 41, 42))
def test_unchanged_cases_see_the_number_that_applies_to_them(bench: Bench, cases: int) -> None:
    """Six units are enough only if every case changes to pass. Unchanged cases need 42."""
    report, summary, text = bench.compare([(1, 1)] * cases, 0.1)
    goal = report["goals"][0]
    interval = goal["decision_interval"]
    needed = interval["minimum_units_no_harm_unchanged"]
    assert (interval["minimum_units_no_harm"], needed, interval["minimum_units_harm"]) == (6, 42, 8)
    assert (goal["finding"] == "no_harm_found") == (cases >= needed)
    for shown in (summary, text):
        assert (
            "No harm found needs at least 6 units if every case changes from fail to pass, "
            "and needs at least 42 units if no case changes. "
            "Harm established needs at least 8 units if every case changes from pass to fail."
        ) in shown


@pytest.mark.parametrize(
    "margin, statement",
    (
        (0.0, "With a margin of 0, pairs that do not change can never show this."),
        (0.0001, "needs more than the 10000 units that eosa accepts if no case changes"),
    ),
)
def test_a_number_of_units_out_of_the_limits_is_stated(
    bench: Bench, margin: float, statement: str
) -> None:
    report, summary, text = bench.compare([(1, 1)] * 6, margin)
    needed = report["goals"][0]["decision_interval"]["minimum_units_no_harm_unchanged"]
    assert needed is None if margin == 0 else needed > MAX_COUNT
    for shown in (summary, text):
        assert statement in shown


def test_seven_worse_cases_leave_only_the_margin_undecided(bench: Bench) -> None:
    """The interval is below zero, so the text must not deny every evidence of harm."""
    margin = 0.1
    report, summary, text = bench.compare([(1, 0)] * 7, margin)
    assert _outcome(report) == (REVIEW, "undetermined", ["INSUFFICIENT_INDEPENDENT_UNITS"])
    interval = report["goals"][0]["decision_interval"]
    assert interval["low"] == -1 and -margin < interval["high"] < 0
    for shown in (summary, text):
        assert UNDECIDED in shown
        assert "neither evidence" not in shown


@pytest.mark.parametrize(
    "pairs, margin, finding",
    (
        # Twenty unchanged pairs: the bootstrap interval was [0, 0] at any margin.
        ([(1, 1)] * 20, 0.0, "undetermined"),
        ([(1, 1)] * 41, 0.1, "undetermined"),
        ([(1, 1)] * 42, 0.1, "no_harm_found"),
        ([(1, 0)] * 8, 0.1, "harm_established"),
    ),
)
def test_a_finding_starts_where_the_exact_bounds_reach_the_margin(
    bench: Bench, pairs: Sequence[Pair], margin: float, finding: str
) -> None:
    report, _, _ = bench.compare(pairs, margin)
    assert report["goals"][0]["finding"] == finding


@pytest.mark.parametrize(
    "pairs, conclusion, finding, codes, sentence",
    (
        ([(1, 0)] * 8, "reject", "harm_established", ["HARM_PAIRED_DIFFERENCE_BELOW_MARGIN"],
         "The paired decision interval falls below the allowed difference."),
        ([(1, 0)] * 2 + [(1, 1)] * 18, REVIEW, "undetermined", ["INTERVAL_CROSSES_MARGIN"],
         "The decision interval does not resolve the harm threshold."),
        ([(0, 1)] * 5, REVIEW, "undetermined", ["INSUFFICIENT_INDEPENDENT_UNITS"],
         "at least one of the two findings is out of reach."),
        ([(0, 1)] * 20, REVIEW, "no_harm_found", [],
         "The paired decision interval stays at or above the registered harm baseline."),
    ),
)
def test_each_result_is_distinct_and_none_declares_an_improvement(  # noqa: PLR0913
    bench: Bench, pairs: Sequence[Pair], conclusion: str, finding: str, codes: list[str],
    sentence: str,
) -> None:
    report, summary, text = bench.compare(pairs, 0.1)
    assert _outcome(report) == (conclusion, finding, codes)
    assert sentence in text
    # The report has one fixed sentence about "better", and it says that no finding means it.
    denial = "No finding of eosa says that the candidate is better."
    assert text.count(denial) == 1
    for shown in (json.dumps(report), summary, text.replace(denial, "")):
        assert not [word for word in ("improve", "better", "superior") if word in shown.replace(
            GATE_SENTENCE, "").lower()]


def test_a_favourable_resampling_matrix_cannot_hide_a_regression(bench: Bench) -> None:
    pairs: Sequence[Pair] = [(1, 0)] * 6 + [(1, 1)] * 4
    honest = bench.paired_policy(bench.pairs(pairs))
    chosen = honest | {
        "bootstrap_indices": [[6, 7, 8, 9, 6, 7, 8, 9, 6, 7]] * honest["bootstrap_replicates"]
    }
    first, _, _ = bench.compare(pairs, 0.1, honest)
    second, _, _ = bench.compare(pairs, 0.1, chosen)
    assert second["methods"][0]["values"]["interval_high"] == 0
    assert second["goals"][0]["finding"] == "undetermined"
    assert first["goals"] == second["goals"]


def test_the_resampling_level_cannot_change_a_finding(bench: Bench) -> None:
    pairs: Sequence[Pair] = [(1, 0)] * 9 + [(0, 1)] * 6 + [(1, 1)] * 15
    source = bench.pairs(pairs)
    reports = [
        bench.compare(
            pairs, 0.3, bench.paired_policy(source, "--sign-iterations", "64", "--alpha", alpha)
        )[0]
        for alpha in ("0.05", "0.49")
    ]
    assert _outcome(reports[1]) == (REVIEW, "undetermined", ["INTERVAL_CROSSES_MARGIN"])
    assert reports[0]["goals"] == reports[1]["goals"]


def test_a_missing_outcome_does_not_hide_an_unasserted_assumption(bench: Bench) -> None:
    """Two runs have the same blank. Only one has a broken rule, and it names both reasons."""
    pairs: Sequence[Pair] = [(1, 0)] * 40 + [(1, None)]
    policy = bench.paired_policy(bench.pairs(pairs), "--sign-iterations", "64")
    kept, kept_summary, kept_text = bench.compare(pairs, 0.1, policy)
    report, summary, text = bench.compare(pairs, 0.1, policy | {"fixed_sample": False})
    assert "result_reasons" not in kept["methods"][0]
    assert _outcome(kept) == (REVIEW, "undetermined", ["METHOD_NOT_MEASURED"])
    assert report["methods"][0]["result_reason"] == "primary_unavailable"
    assert report["methods"][0]["result_reasons"] == [
        "primary_unavailable", "fixed_sample_unasserted"
    ]
    assert _outcome(report) == (
        REVIEW, "undetermined", ["PRECONDITION_FAILED", "METHOD_NOT_MEASURED"]
    )
    assert report["evidence_state"] == kept["evidence_state"]
    assert "(primary_unavailable, fixed_sample_unasserted)" in summary
    assert "Reasons: primary_unavailable, fixed_sample_unasserted." in text
    for shown in (kept_summary, kept_text):
        assert "primary_unavailable" in shown and "unasserted" not in shown


def test_undeclared_dependence_gives_no_finding(bench: Bench) -> None:
    pairs: Sequence[Pair] = [(1, 0)] * 40
    source = bench.pairs(pairs)
    bounds = bench.run("bounds.json", "statistics-bounds", "--input", source)
    declaration = bench.declaration(pairs, "compare_versions", dependence="unknown")
    report, _, _ = bench.synthesis(bench.ledger(declaration, bounds), margin=0.1)
    assert _outcome(report) == (REVIEW, "undetermined", ["PRECONDITION_FAILED"])


@pytest.mark.parametrize("sizes", ([10, 10], [16, 2, 2]))
def test_tied_groups_give_no_finding_from_their_pair_count(bench: Bench, sizes: list[int]) -> None:
    """Grouped v1 paired input is retired and refused with VERSION_NOT_READ."""
    pairs: Sequence[Pair] = [(1, 0)] * 20
    source = bench.pairs(pairs)
    starts = [sum(sizes[:index]) for index in range(len(sizes))]
    groups = bench.groups(
        source, [range(start, start + size) for start, size in zip(starts, sizes, strict=True)]
    )
    assert main([
        "statistics-paired", "--input", source, "--groups", groups,
        "--make-policy", "--seed-hex", SEED, "--json",
    ]) == ERROR_EXIT
    err = json.loads(bench.capsys.readouterr().err)
    assert (err["schema"], err["reason"], err["location"]) == (
        "evidence_error.v4", "VERSION_NOT_READ", "/input"
    )


@pytest.mark.parametrize("cases, needed", ((6, 7), (7, 7), (60, 7)))
def test_a_margin_of_zero_says_that_unchanged_pairs_can_never_show_no_harm(
    bench: Bench, cases: int, needed: int
) -> None:
    """The smallest number is for pairs that change, so one more unchanged pair cannot help."""
    report, summary, text = bench.compare([(1, 1)] * cases, 0.0)
    goal = report["goals"][0]
    assert goal["finding"] == "undetermined"
    assert goal["decision_interval"]["minimum_units_no_harm"] == needed
    assert goal["decision_interval"]["minimum_units_no_harm_unchanged"] is None
    for shown in (summary, text):
        assert "With a margin of 0, pairs that do not change can never show this." in shown
        assert "Paired decision interval, coverage at least 95%:" in shown


@pytest.mark.parametrize(
    "result, block, field, value",
    (
        ("paired", "transitions", "fail_pass", 1),
        # The sum of the transitions must be the number of complete cases.
        ("paired", "transitions", "pass_pass", 9),
        ("paired", None, "effect", 0.25),
        ("paired", None, "direction", "positive"),
        ("bounds", "bounds", "lower_numerator", -7),
        ("bounds", "bounds", "lower", -0.5),
        ("bounds", "bounds", "upper", -0.5),
    ),
)
def test_paired_counts_that_disagree_are_refused(
    bench: Bench, result: str, block: str | None, field: str, value: object
) -> None:
    pairs: Sequence[Pair] = [(1, 0)] * 6 + [(1, 1)] * 4
    bench.compare(pairs, 0.1)
    ledger = bench.load(str(bench.root / "ledger.json"))
    paired, bounds = ledger["entries"]
    document = paired["result"]["result"] if result == "paired" else bounds["result"]
    target = document if block is None else document[block]
    assert target[field] != value
    target[field] = value
    for entry in (paired, bounds):
        entry["result_digest"] = content_digest(entry["result"])
    edited = bench.write("edited.json", ledger)
    assert main(["statistics-ledger", "--ledger", edited, "--json"]) == ERROR_EXIT
    assert json.loads(bench.capsys.readouterr().err)["reason"] == "PAIRED_COUNTS_MISMATCH"


@pytest.mark.parametrize("name", ("reached_median_interval_ms", "human_touches_median_interval"))
@pytest.mark.parametrize("coverage", (0.99, 0.98818206787109375))
def test_a_coverage_that_the_runs_cannot_give_is_refused(
    bench: Bench, name: str, coverage: float
) -> None:
    """Twenty runs at confidence 0.95 give 0.9586. The second value belongs to 0.975."""
    _cost_report(bench, cost_inventory(20), 1)
    ledger = bench.load(str(bench.root / "ledger.json"))
    (entry,) = ledger["entries"]
    arm = entry["result"]["arms"]["candidate"]
    interval = (arm if name in arm else arm["endpoints"]["completion"])[name]
    assert interval["coverage"] == pytest.approx(0.9586, abs=1e-4)
    interval["coverage"] = coverage
    entry["result_digest"] = content_digest(entry["result"])
    edited = bench.write("edited.json", ledger)
    assert main(["statistics-ledger", "--ledger", edited, "--json"]) == ERROR_EXIT
    assert json.loads(bench.capsys.readouterr().err)["reason"] == "COST_COVERAGE_MISMATCH"


def cost_views(
    bench: Bench, inventory: dict[str, Any], *, arm: str = "candidate",
    elapsed_limit: int | None = 1000, touch_limit: int | None = None,
) -> tuple[dict[str, Any], str, str]:
    """Decide one arm of the runs. Return the synthesis, its summary, and its report."""
    result = bench.run(
        "cost.json", "statistics-cost", "--input", bench.write("runs.json", inventory)
    )
    declaration = cost_declaration()
    runs = inventory["runs"]
    cases = {run["case_id"] for run in runs}
    missing = [run["case_id"] for run in runs if run["acceptance"]["state"] == "missing"]
    declaration["structure"] |= {
        "arms": len({run["arm"] for run in runs}), "pairing": inventory["pairing"],
    }
    declaration["counts"] |= {
        "planned_cases": len(cases), "complete_cases": len(cases - set(missing)),
        "unavailable_slots": len(missing), "agent_configs": declaration["structure"]["arms"],
    }
    ledger = bench.ledger(bench.write("declaration.json", declaration), result)
    policy = bench.write("cost-policy.json", {
        "schema": "statistics_synthesis_policy.v2",
        "cost_time": {
            "arm": arm, "endpoint": "completion", "clock_scope": "start_to_endpoint",
            "max_median_elapsed_ms": elapsed_limit, "max_human_touches": touch_limit,
        },
    })
    return bench.views(ledger, policy)


def _cost_report(
    bench: Bench, inventory: dict[str, Any], touch_limit: int | None
) -> tuple[dict[str, Any], str]:
    """Decide the candidate runs against one second and an optional limit on touches."""
    report, _, text = cost_views(bench, inventory, touch_limit=touch_limit)
    return report, text


@pytest.mark.parametrize(
    "confidence, times, finding, codes",
    (
        (0.3, (100, 200, 900, 950, 6000, 7000), "undetermined",
         ["INTERVAL_LEVEL_BELOW_DECISION_LEVEL"]),
        (0.3, (100, 200, 1100, 1200, 6000, 7000), "undetermined",
         ["INTERVAL_LEVEL_BELOW_DECISION_LEVEL"]),
        (0.95, (100, 200, 900, 950, 6000, 7000), "undetermined", ["INTERVAL_CROSSES_LIMIT"]),
        (0.95, (100, 200, 300, 400, 500, 600), "limit_not_exceeded", []),
        # The achieved coverage of this interval is 0.96875, the same as at 0.95.
        (0.9, (100, 200, 300, 400, 500, 600), "limit_not_exceeded", []),
    ),
)
def test_a_cost_finding_needs_an_interval_at_the_decision_level(
    bench: Bench, confidence: float, times: tuple[int, ...], finding: str, codes: list[str]
) -> None:
    inventory = cost_inventory()
    inventory["confidence"] = confidence
    for run, elapsed in zip(inventory["runs"], times, strict=True):
        reached = {"state": "reached", "elapsed_ms": elapsed}
        run.update(completion=reached, acceptance=reached, run_elapsed_ms=elapsed)
    report, _ = _cost_report(bench, inventory, None)
    assert _outcome(report) == (REVIEW, finding, codes)


@pytest.mark.parametrize("touches, decided", ((0, "limit_not_exceeded"), (10, "limit_exceeded")))
def test_two_cost_limits_share_the_error_of_one_decision(
    bench: Bench, touches: int, decided: str
) -> None:
    """Twenty runs cover 0.9586 at confidence 0.95, and 0.9882 at confidence 0.975."""
    inventory = cost_inventory(20)
    for run in inventory["runs"]:
        run["human_touches"] = touches
    found = {}
    for confidence in (0.95, 0.975):
        inventory["confidence"] = confidence
        report, text = _cost_report(bench, inventory, 1)
        found[confidence] = _outcome(report)[1:]
        assert ("0.975 if the policy has two limits" in text) == (confidence < 0.975)  # noqa: PLR2004
    assert found[0.95] == ("undetermined", ["INTERVAL_LEVEL_BELOW_DECISION_LEVEL"])
    assert found[0.975][0] == decided
    # One registered limit has the whole error, so 95% is enough.
    inventory["confidence"] = 0.95
    alone, _ = _cost_report(bench, inventory, None)
    assert _outcome(alone)[1] == "limit_not_exceeded"


WRONG_ARM = "VIOLATION_ARM_NOT_CANDIDATE"
EXCEEDED = ("reject", "limit_exceeded", ["VIOLATIONS_ABOVE_LIMIT"])
RATE_ROUTES = ("cases", "stratified", "grouped")
GROUP_SIZE = 4
type Views = tuple[dict[str, Any], str, str]


def _violations(  # noqa: PLR0913
    bench: Bench, route: str, pairs: Sequence[Pair], limit: int, *,
    arm: str = "candidate", asserted: bool = True, stratum: str | None = None,
) -> Views:
    """Count the failures of one arm on one route. `asserted` is the independence of its units."""
    clustered = route in ("grouped", "checklist")
    policy: dict[str, object] = {"arm": arm, "violation_value": 0, "confidence": 0.95}
    options: tuple[str, ...] = ()
    extra: tuple[str, ...] = ()
    if route == "cases":
        source = bench.pairs(pairs)
        declaration = bench.declaration(pairs, "violation_rate")
        policy |= {"schema": "rare_violation_policy.v1", "independent_units": asserted}
    else:
        size = GROUP_SIZE if clustered else 1
        clusters = [range(start, start + size) for start in range(0, len(pairs), size)]
        half = len(pairs) // 2
        strata = {"known_bad": range(half, len(pairs)), "known_good": range(half)}
        source = bench.pairs_v2(pairs)
        groups = bench.groups(source, clusters, strata)
        options = ("--groups", groups)
        declaration = bench.declaration(
            pairs, "violation_rate", dependence="clustered" if clustered else "independent",
            clusters=len(clusters) if clustered else None,
            strata={name: len(cases) for name, cases in strata.items()},
        )
        policy |= {
            "schema": "rare_violation_policy.v2", "stratum": stratum,
            "dependence": "clustered" if clustered else "independent",
            "independent_clusters": clustered and asserted,
        }
    rare = bench.run(
        "rare.json", "statistics-rare", "--input", source, *options,
        "--policy", bench.write("rare-policy.json", policy),
    )
    return bench.synthesis(
        bench.ledger(declaration, rare, extra=extra), limit=limit, extra=extra
    )


@pytest.mark.parametrize("route", RATE_ROUTES)
@pytest.mark.parametrize("arm", ("baseline", "candidate"))
def test_only_the_candidate_arm_can_give_a_violation_finding(
    bench: Bench, route: str, arm: str
) -> None:
    """The candidate fails ten of twenty cases, and the baseline fails none."""
    pairs: Sequence[Pair] = [(1, 0)] * 10 + [(1, 1)] * 10
    report, summary, text = _violations(bench, route, pairs, 0, arm=arm)
    wrong = (REVIEW, "undetermined", [WRONG_ARM])
    assert _outcome(report) == (EXCEEDED if arm == "candidate" else wrong)
    values = report["methods"][-1]["values"]
    assert (values["arm"], values["violation_value"]) == (arm, 0)
    for shown in (summary, text):
        assert f"Violation arm: {arm}. Violation value: 0." in shown
    if route in ("stratified", "grouped"):
        report, _, _ = _violations(bench, route, pairs, 0, arm=arm, stratum="known_bad")
        other_arm = [WRONG_ARM] if arm == "baseline" else []
        assert _outcome(report) == (REVIEW, "undetermined", ["PRECONDITION_FAILED", *other_arm])


def _two_arms(baseline: int, candidate: int) -> dict[str, Any]:
    """Twenty pairs of runs. The value of an arm is its time in ms and its human touches."""
    inventory = cost_inventory(20, paired=True)
    for run in inventory["runs"]:
        value = baseline if run["arm"] == "baseline" else candidate
        reached = {"state": "reached", "elapsed_ms": value}
        run.update(
            completion=reached, acceptance=reached, run_elapsed_ms=value, human_touches=value
        )
    return inventory


@pytest.mark.parametrize("route", (*RATE_ROUTES, "elapsed", "touches"))
@pytest.mark.parametrize("worse", ("baseline", "candidate"))
def test_no_finding_about_the_candidate_comes_from_the_baseline_arm(
    bench: Bench, route: str, worse: str
) -> None:
    """One arm is far above its limit, and the other arm is far below it."""
    found = {}
    for arm in ("baseline", "candidate"):
        if route in RATE_ROUTES:
            pair: Pair = (0, 1) if worse == "baseline" else (1, 0)
            report, _, _ = _violations(bench, route, [pair] * 20, 2, arm=arm)
        else:
            times = {"baseline": 100, "candidate": 100} | {worse: 5000}
            limits = {"elapsed": (1000, None), "touches": (None, 1000)}[route]
            report, _, _ = cost_views(
                bench, _two_arms(**times), arm=arm,
                elapsed_limit=limits[0], touch_limit=limits[1],
            )
        found[arm] = _outcome(report)
    code = WRONG_ARM if route in RATE_ROUTES else "COST_ARM_NOT_CANDIDATE"
    assert found["baseline"] == (REVIEW, "undetermined", [code])
    assert found["candidate"][1] == (
        "limit_exceeded" if worse == "candidate" else "limit_not_exceeded"
    )


@pytest.mark.parametrize("limit", (0, 1, 2, 3))
@pytest.mark.parametrize(
    "route, asserted",
    # The dependence "independent" of the stratified route is itself the assertion.
    [(route, True) for route in RATE_ROUTES]
    + [(route, False) for route in RATE_ROUTES if route != "stratified"],
)
def test_a_removed_outcome_never_leads_to_a_met_limit(
    bench: Bench, route: str, asserted: bool, limit: int
) -> None:
    """The candidate fails two of eight cases. Each removal is one failure or one success."""
    complete: Sequence[Pair] = [(1, 0)] * 2 + [(1, 1)] * 6
    whole, _, _ = _violations(bench, route, complete, limit, asserted=asserted)
    for index in (0, 7):
        fewer: list[Pair] = [*complete]
        fewer[index] = (1, None)
        report, _, _ = _violations(bench, route, fewer, limit, asserted=asserted)
        finding, codes = _outcome(report)[1:]
        assert finding != "limit_not_exceeded" or _outcome(whole)[1] == "limit_not_exceeded"
        if not asserted:
            assert _outcome(whole)[1:] == ("undetermined", ["PRECONDITION_FAILED"])
            # The candidate fails one or two observed cases, and the blank can be one more.
            failed = 1 if index == 0 else 2
            blank = (
                [
                    "MISSINGNESS_CAN_FLIP",
                    *(["BLANKS_WOULD_EXCEED_LIMIT"] if route == "grouped" else []),
                ]
                if failed <= limit < failed + 1
                else []
            )
            assert (finding, codes) == ("undetermined", ["PRECONDITION_FAILED", *blank])


@pytest.mark.parametrize("asserted", (True, False))
@pytest.mark.parametrize("change", (-1, 0))
def test_a_removed_pair_outcome_never_leads_to_no_harm(
    bench: Bench, change: int, asserted: bool
) -> None:
    """Without an outcome there is no paired finding, so the direction cannot matter."""
    complete: Sequence[Pair] = [(1, 0)] * 8 + [(1, 1)] * 42 if change else [(1, 1)] * 42
    options = {} if asserted else {"independent_units": False}
    for index in (0, len(complete) - 1):
        for missing in ((None, 1), (1, None)):
            fewer: list[Pair] = [*complete]
            fewer[index] = missing
            policy = bench.paired_policy(bench.pairs(fewer), "--sign-iterations", "64")
            report, _, _ = bench.compare(fewer, 0.1, policy | options)
            assert _outcome(report)[1] == "undetermined"


@pytest.mark.parametrize("fixed_sample", (True, False))
@pytest.mark.parametrize("field", ("completion", "human_touches"))
@pytest.mark.parametrize("value", (100, 5000))
def test_a_removed_run_outcome_never_leads_to_a_met_limit(
    bench: Bench, value: int, field: str, fixed_sample: bool
) -> None:
    inventory = _two_arms(100, value)
    inventory["fixed_sample"] = fixed_sample
    limits = {"completion": (1000, None), "human_touches": (None, 1000)}[field]
    whole, _, _ = cost_views(
        bench, inventory, elapsed_limit=limits[0], touch_limit=limits[1]
    )
    missing = {"state": "missing", "elapsed_ms": None}
    inventory["runs"][-1].update(
        {field: None} if field == "human_touches"
        else {"completion": missing, "acceptance": missing}
    )
    report, _, _ = cost_views(bench, inventory, elapsed_limit=limits[0], touch_limit=limits[1])
    assert _outcome(report) == (REVIEW, "undetermined", ["METHOD_NOT_MEASURED"])
    if not fixed_sample:
        assert _outcome(whole) == _outcome(report)
        method = report["methods"][0]
        assert method["result_reason"] == "inference_assumptions_unasserted"


@pytest.mark.parametrize("dependence", ("unknown", "clustered"))
def test_a_missing_outcome_does_not_hide_the_assumption(bench: Bench, dependence: str) -> None:
    """The ledger refuses an unknown dependence, so this reads the result of the command."""
    reasons: list[object] = []
    for last in (1, None):
        source = bench.pairs_v2([(1, 1)] * 7 + [(1, last)])
        groups = bench.groups(source, [range(4), range(4, 8)])
        rare = bench.run(
            "rare.json", "statistics-rare", "--input", source, "--groups", groups,
            "--policy", bench.write("rare-policy.json", {
                "schema": "rare_violation_policy.v2", "arm": "candidate", "violation_value": 0,
                "confidence": 0.95, "stratum": None, "dependence": dependence,
                "independent_clusters": False,
            }),
        )
        reasons.append(bench.load(rare)["reason"])
    assert reasons == ["independence_unasserted"] * 2


@pytest.mark.parametrize("failures", (0, 4))
def test_a_missing_outcome_without_the_assumption_gives_no_finding(
    bench: Bench, failures: int
) -> None:
    """Earlier results named the missing outcome in place of the assumption.

    With a limit of 2, no failure then met the limit, and four failures gave a rejection.
    """
    pairs: Sequence[Pair] = [(1, None)] + [(1, 0)] * failures + [(1, 1)] * (19 - failures)
    current, _, _ = _violations(bench, "grouped", pairs, 2, asserted=False)
    assert _outcome(current) == (REVIEW, "undetermined", ["PRECONDITION_FAILED"])
    ledger = bench.load(str(bench.root / "ledger.json"))
    (entry,) = (entry for entry in ledger["entries"] if entry["state"] == "recorded")
    entry["result"]["reason"] = "unavailable_opportunities"
    entry["result_digest"] = content_digest(entry["result"])
    report, _, _ = bench.synthesis(bench.write("older.json", ledger), limit=2)
    assert _outcome(report) == (REVIEW, "undetermined", ["PRECONDITION_FAILED"])
    (method,) = (row for row in report["methods"] if row["ledger_state"] == "recorded")
    assert method["result_reason"] == "independence_unasserted"


@pytest.mark.parametrize("arm", ("baseline", "candidate"))
def test_a_cost_finding_shows_the_values_that_decided_it(bench: Bench, arm: str) -> None:
    inventory = _two_arms(5000, 100)
    inventory["confidence"] = 0.975
    _, summary, text = cost_views(bench, inventory, arm=arm, touch_limit=3)
    value = 5000 if arm == "baseline" else 100
    # The Markdown report escapes the brackets of an interval.
    for shown in (summary, unescape(text)):
        assert (
            f"Cost and time criterion for the {arm} arm. Median time to completion: "
            f"limit 1000 ms, interval [{value}, {value}] ms, coverage 98.8182%. "
            "Runs that reached completion: 20 of 20 planned."
        ) in shown
        assert (
            f"Cost and time criterion for the {arm} arm. Median human touches: "
            f"limit 3, interval [{value}, {value}], coverage 98.8182%."
        ) in shown
    main_result = text.split("## 4 ")[1].split("## 5 ")[0]
    assert "Not measured." not in main_result


def test_a_cost_limit_without_an_interval_says_so(bench: Bench) -> None:
    inventory = _two_arms(100, 100)
    missing = {"state": "missing", "elapsed_ms": None}
    inventory["runs"][-1].update(completion=missing, acceptance=missing)
    _, summary, text = cost_views(bench, inventory)
    for shown in (summary, text):
        assert (
            "Median time to completion: limit 1000 ms, no interval for all planned runs. "
            "Runs that reached completion: 19 of 20 planned."
        ) in shown
        assert "Median human touches: limit" not in shown


@pytest.mark.parametrize(
    "change, sentence",
    (
        ({"arm": "baseline"}, "The result has no runs of this arm."),
        ({"clock_scope": "queue_to_endpoint"}, "The result has a different clock scope."),
    ),
)
def test_a_cost_criterion_that_the_result_cannot_answer_says_so(
    bench: Bench, change: dict[str, str], sentence: str
) -> None:
    cost_views(bench, cost_inventory(6))
    policy = bench.load(str(bench.root / "cost-policy.json"))
    policy["cost_time"] |= change
    report, summary, text = bench.views(
        str(bench.root / "ledger.json"), bench.write("other-policy.json", policy)
    )
    assert _outcome(report)[:2] == (REVIEW, "undetermined")
    for shown in (summary, text):
        assert sentence in shown
        assert "queue_to_endpoint" not in shown


def test_the_report_guide_sample_states_no_finding_from_six_cases(bench: Bench) -> None:
    sample = ROOT / "fixtures/examples/statistics"
    cases = json.loads((sample / "report-paired-input.json").read_text())["cases"]
    pairs = [(case["baseline"]["value"], case["candidate"]["value"]) for case in cases]
    policy = json.loads((sample / "report-synthesis-policy.json").read_text())
    report, _, _ = bench.compare(pairs, policy["compare_versions"]["harm_margin"])
    assert _outcome(report) == (REVIEW, "undetermined", ["INSUFFICIENT_INDEPENDENT_UNITS"])
