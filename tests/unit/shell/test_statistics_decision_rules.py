"""Findings that recorded evidence must not support, through the public commands.

Each test uses synthetic outcomes for which an earlier rule stated harm or no harm.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, cast

import pytest
from _repo_paths import repo_root
from eosa_core.canonical import content_digest
from test_cli_statistics_cost import cost_declaration, cost_inventory
from test_cli_statistics_design import report_from_ledger

from eosa.cli.main import main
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
        assert (status, streams.err) == (0, "")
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

    def ledger(self, declaration: str, *results: str) -> str:
        supplied = [part for path in results for part in ("--result", path)]
        return self.run("ledger.json", "statistics-ledger", "--declaration", declaration, *supplied)

    def synthesis(
        self, ledger: str, *, margin: float | None = None, limit: int | None = None
    ) -> tuple[dict[str, Any], str, str]:
        """Return the synthesis, its human summary, and its rendered report."""
        policy = self.write("synthesis-policy.json", {
            "schema": "statistics_synthesis_policy.v1",
            "compare_versions": None if margin is None else {"harm_margin": margin},
            "violation_rate": None if limit is None else {"max_violations": limit},
        })
        report, text = report_from_ledger(ledger, self.capsys, "--policy", policy)
        options = ["--ledger", ledger, "--policy", policy, "--view", "summary"]
        assert main(["statistics-ledger", *options]) == 0
        return report, self.capsys.readouterr().out, text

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
    for shown in (json.dumps(report), summary, text):
        assert not [word for word in ("improve", "better", "superior") if word in shown.lower()]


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


def test_missing_outcomes_give_no_finding_when_assumptions_are_masked(bench: Bench) -> None:
    """The paired result names the missing slot, not the assumption that nobody asserted."""
    pairs: Sequence[Pair] = [(1, 0)] * 40 + [(1, None)]
    policy = bench.paired_policy(bench.pairs(pairs), "--sign-iterations", "64")
    report, _, _ = bench.compare(pairs, 0.1, policy | {"fixed_sample": False})
    assert report["methods"][0]["result_reason"] == "primary_unavailable"
    assert _outcome(report) == (REVIEW, "undetermined", ["METHOD_NOT_MEASURED"])


def test_undeclared_dependence_gives_no_finding(bench: Bench) -> None:
    pairs: Sequence[Pair] = [(1, 0)] * 40
    source = bench.pairs(pairs)
    bounds = bench.run("bounds.json", "statistics-bounds", "--input", source)
    declaration = bench.declaration(pairs, "compare_versions", dependence="unknown")
    report, _, _ = bench.synthesis(bench.ledger(declaration, bounds), margin=0.1)
    assert _outcome(report) == (REVIEW, "undetermined", ["PRECONDITION_FAILED"])


@pytest.mark.parametrize("sizes", ([10, 10], [16, 2, 2]))
def test_tied_groups_give_no_finding_from_their_pair_count(bench: Bench, sizes: list[int]) -> None:
    pairs: Sequence[Pair] = [(1, 0)] * 20
    source = bench.pairs(pairs)
    starts = [sum(sizes[:index]) for index in range(len(sizes))]
    groups = bench.groups(
        source, [range(start, start + size) for start, size in zip(starts, sizes, strict=True)]
    )
    grouped = ("statistics-paired", "--input", source, "--groups", groups)
    policy = bench.run(
        "cluster-policy.json", *grouped, "--make-policy", "--seed-hex", SEED,
        "--replicates", "64", "--independent-clusters", "--fixed-sample",
        "--pre-outcome-uniform-sampling",
    )
    paired = bench.run("paired.json", *grouped, "--policy", policy)
    bounds = bench.run("bounds.json", "statistics-bounds", "--input", source)
    declaration = bench.declaration(
        pairs, "compare_versions", dependence="clustered", clusters=len(sizes)
    )
    report, _, _ = bench.synthesis(bench.ledger(declaration, paired, bounds), margin=0.1)
    assert _outcome(report) == (REVIEW, "undetermined", ["GROUP_OUTCOMES_NOT_RECORDED"])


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


def _cost_report(
    bench: Bench, inventory: dict[str, Any], touch_limit: int | None
) -> tuple[dict[str, Any], str]:
    """Decide the candidate runs against one second and an optional limit on touches."""
    result = bench.run(
        "cost.json", "statistics-cost", "--input", bench.write("runs.json", inventory)
    )
    declaration = cost_declaration()
    declaration["counts"] |= dict.fromkeys(
        ("planned_cases", "complete_cases"), len(inventory["runs"])
    )
    ledger = bench.ledger(bench.write("declaration.json", declaration), result)
    policy = bench.write("cost-policy.json", {
        "schema": "statistics_synthesis_policy.v2",
        "cost_time": {
            "arm": "candidate", "endpoint": "completion", "clock_scope": "start_to_endpoint",
            "max_median_elapsed_ms": 1000, "max_human_touches": touch_limit,
        },
    })
    return report_from_ledger(ledger, bench.capsys, "--policy", policy)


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


@pytest.mark.parametrize("path", ("cases", "stratified", "grouped"))
@pytest.mark.parametrize("arm", ("baseline", "candidate"))
def test_only_the_candidate_arm_can_give_a_violation_finding(
    bench: Bench, path: str, arm: str
) -> None:
    """The candidate fails ten of twenty cases, and the baseline fails none."""
    pairs: Sequence[Pair] = [(1, 0)] * 10 + [(1, 1)] * 10
    source = bench.pairs(pairs)
    policy: dict[str, object] = {
        "schema": "rare_violation_policy.v1", "arm": arm, "violation_value": 0,
        "confidence": 0.95, "independent_units": True,
    }
    options: tuple[str, ...] = ()
    if path == "cases":
        declaration = bench.declaration(pairs, "violation_rate")
    else:
        clustered = path == "grouped"
        size = 4 if clustered else 1
        clusters = [range(start, start + size) for start in range(0, len(pairs), size)]
        strata = {"known_bad": range(10, 20), "known_good": range(10)}
        options = ("--groups", bench.groups(source, clusters, strata))
        declaration = bench.declaration(
            pairs, "violation_rate", dependence="clustered" if clustered else "independent",
            clusters=len(clusters) if clustered else None,
            strata={name: len(cases) for name, cases in strata.items()},
        )
        del policy["independent_units"]
        policy |= {
            "schema": "rare_violation_policy.v2", "stratum": None,
            "dependence": "clustered" if clustered else "independent",
            "independent_clusters": clustered,
        }

    def finding() -> tuple[dict[str, Any], str, str]:
        rare = bench.run(
            "rare.json", "statistics-rare", "--input", source, *options,
            "--policy", bench.write("rare-policy.json", policy),
        )
        return bench.synthesis(bench.ledger(declaration, rare), limit=0)

    report, summary, text = finding()
    wrong = (REVIEW, "undetermined", [WRONG_ARM])
    assert _outcome(report) == (EXCEEDED if arm == "candidate" else wrong)
    values = report["methods"][0]["values"]
    assert (values["arm"], values["violation_value"]) == (arm, 0)
    for shown in (summary, text):
        assert f"Violation arm: {arm}. Violation value: 0." in shown
    if path != "cases":
        policy["stratum"] = "known_bad"
        report, _, _ = finding()
        other_arm = [WRONG_ARM] if arm == "baseline" else []
        assert _outcome(report) == (REVIEW, "undetermined", ["PRECONDITION_FAILED", *other_arm])


def test_the_report_guide_sample_states_no_finding_from_six_cases(bench: Bench) -> None:
    sample = ROOT / "fixtures/examples/statistics"
    cases = json.loads((sample / "report-paired-input.json").read_text())["cases"]
    pairs = [(case["baseline"]["value"], case["candidate"]["value"]) for case in cases]
    policy = json.loads((sample / "report-synthesis-policy.json").read_text())
    report, _, _ = bench.compare(pairs, policy["compare_versions"]["harm_margin"])
    assert _outcome(report) == (REVIEW, "undetermined", ["INSUFFICIENT_INDEPENDENT_UNITS"])
