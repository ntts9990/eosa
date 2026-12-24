"""The commands of the statistics snapshot, and the record that the base commit made.

Each scenario runs the public commands in its own directory, with relative paths, so that no
path of a computer is in an output. All outcomes are synthetic. The files
are the output of the base commit that `SOURCE.md` names. Do not make them again.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from eosa.cli.main import main
from eosa.instrument.evidence.common_paired import EXACT_MAX_CASES

type Cell = int | str
type Pair = tuple[Cell, Cell]
type Document = dict[str, Any]
type Record = dict[str, Any]

SEED = "11" * 32
ENDPOINT = ("agent_timeout", "agent_budget", "agent_answer")
PAIRED_FLAGS = (
    "--independent-units", "--sign-flip-invariance", "--fixed-sample",
    "--pre-outcome-uniform-sampling",
)
GROUPED_FLAGS = (
    "--independent-clusters", "--cluster-sign-flip-invariance", "--fixed-sample",
    "--pre-outcome-uniform-sampling",
)
ROWS = ("--replicates", "64")
VIEWS = ("--json", "--human", "--view=summary")


def _arm(cell: Cell) -> Document:
    if isinstance(cell, int):
        return {"status": "observed", "value": cell}
    status = "endpoint_failure" if cell in ENDPOINT else "missing"
    return {"status": status, "reason": cell}


def _gate_option(argv: Sequence[str]) -> list[str]:
    """Say what version 1 of the policy needs now. The saved commands did not need it."""
    if argv[0] != "statistics-ledger" or "--policy" not in argv:
        return []
    policy = json.loads(Path(argv[argv.index("--policy") + 1]).read_text(encoding="utf-8"))
    old = policy["schema"] == "statistics_synthesis_policy.v1"
    return ["--for-self-improvement-gate"] if old else []


class Scenario:
    """One directory with input files, and the output of each command in it."""

    def __init__(self) -> None:
        self.steps: list[Record] = []

    def write(self, name: str, document: object) -> str:
        Path(name).write_text(json.dumps(document), encoding="utf-8")
        return name

    def run(self, *argv: str, save: str | None = None) -> str:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = main([
                *(part for item in argv for part in item.split("=", 1)), *_gate_option(argv)
            ])
        self.steps.append({
            "argv": list(argv), "exit": status, "stdout": out.getvalue(), "stderr": err.getvalue(),
        })
        if save is not None:
            assert status == 0, err.getvalue()
            Path(save).write_text(out.getvalue(), encoding="utf-8")
        return save or ""

    def views(self, *argv: str) -> None:
        for view in VIEWS:
            self.run(*argv, view)

    def pairs(self, pairs: Sequence[Pair], *, repeats: int = 0) -> str:
        return self.write("input.json", {
            "schema": "goppi_eosa.paired_binary_common_input.v1",
            "stage": "held_out", "split": "confirm", "primary_repeat_index": 0,
            "additional_repeat_slots_excluded": repeats,
            "cases": [
                {"case_id": f"case-{i:03d}", "baseline": _arm(old), "candidate": _arm(new)}
                for i, (old, new) in enumerate(pairs)
            ],
        })

    def declaration(
        self, planned: int, goals: Sequence[str], *, dependence: str | None = None,
        clusters: int | None = None, blanks: tuple[int, int] = (0, 0),
        strata: Mapping[str, int] | None = None,
    ) -> str:
        """Declare a cohort. `blanks` has the incomplete cases and the unavailable slots."""
        structure: Document = {
            "arms": 2, "pairing": "paired_by_case", "unit_of_analysis": "case",
            "planned_inventory": True,
        }
        counts: Document = {
            "planned_cases": planned, "complete_cases": planned - blanks[0],
            "unavailable_slots": blanks[1], "judges": 1, "dimensions": 1, "agent_configs": 2,
        }
        if dependence is None:
            structure["independent_units"], counts["runs"] = True, 1
        else:
            structure |= {
                "dependence": dependence, "strata_declared": strata is not None,
                "cluster_unit": "conversation" if clusters else None,
            }
            counts |= {"repeats": 1, "clusters": clusters}
            if strata is not None:
                counts["strata"] = [
                    {"stratum": name, "planned_cases": size} for name, size in strata.items()
                ]
        return self.write("declaration.json", {
            "schema": f"statistics_selection_input.v{1 if dependence is None else 2}",
            "goals": list(goals), "measurement": {"kind": "binary", "levels": None},
            "structure": structure, "counts": counts,
        })

    def groups(
        self, source: str, clusters: Sequence[Sequence[int]],
        strata: Mapping[str, Sequence[int]] | None = None,
    ) -> str:
        def names(cases: Sequence[int]) -> list[str]:
            return [f"case-{i:03d}" for i in cases]

        document: Document = {
            "schema": "statistics_case_groups.v1", "cluster_unit": "conversation",
            "input_identity": "sha256:" + hashlib.sha256(Path(source).read_bytes()).hexdigest(),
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

    def paired(self, source: str, *options: str, flags: Sequence[str] = PAIRED_FLAGS) -> str:
        read = ("statistics-paired", "--input", source)
        made = io.StringIO()
        large = len(self._units(source, options)) > EXACT_MAX_CASES
        with contextlib.redirect_stdout(made):
            grouped = [part for part in options if part != "--include-mc-resolution"]
            assert main([
                *read, *grouped, "--make-policy", "--seed-hex", SEED, *ROWS,
                *(("--sign-iterations", "64") if large else ()),
                *flags, "--json",
            ]) == 0
        Path("paired-policy.json").write_text(made.getvalue(), encoding="utf-8")
        run = (*read, "--policy", "paired-policy.json", *options)
        self.views(*run)
        return self.run(*run, "--json", save="paired.json")

    @staticmethod
    def _units(source: str, options: Sequence[str]) -> list[object]:
        if "--groups" in options:
            return json.loads(Path("groups.json").read_text(encoding="utf-8"))["clusters"]
        return json.loads(Path(source).read_text(encoding="utf-8"))["cases"]

    def bounds(self, source: str) -> str:
        self.views("statistics-bounds", "--input", source)
        return self.run("statistics-bounds", "--input", source, "--json", save="bounds.json")

    def rare(self, source: str, *options: str, **changes: object) -> str:
        """Count violations. Groups need version 2 of the policy."""
        grouped = "--groups" in options
        document: Document = {
            "schema": f"rare_violation_policy.v{2 if grouped else 1}", "arm": "candidate",
            "violation_value": 0, "confidence": 0.95,
        }
        document |= {
            "dependence": "clustered", "independent_clusters": True, "stratum": None,
        } if grouped else {"independent_units": True}
        policy = self.write("rare-policy.json", document | changes)
        run = ("statistics-rare", "--input", source, "--policy", policy, *options)
        self.views(*run)
        return self.run(*run, "--json", save="rare.json")

    def ledger(self, declaration: str, *results: str, extra: Sequence[str] = ()) -> str:
        supplied = [part for path in results for part in ("--result", path)]
        run = ("statistics-ledger", "--declaration", declaration, *supplied, *extra)
        self.views(*run)
        return self.run(*run, "--json", save="ledger.json")

    def policy(
        self, margin: float | None = None, limit: int | None = None, *, version: int = 1,
        blanks: str | None = None, **more: object,
    ) -> str:
        rate: Document | None = None if limit is None else {"max_violations": limit}
        if rate is not None and blanks is not None:
            rate["blanks"] = blanks
        return self.write("policy.json", {
            "schema": f"statistics_synthesis_policy.v{version}",
            "compare_versions": None if margin is None else {"harm_margin": margin},
            "violation_rate": rate,
        } | more)

    def answer(self, ledger: str, policy: str | None, *extra: str) -> None:
        """Synthesize one ledger in each view, and write its report in each format."""
        read = ("statistics-ledger", "--ledger", ledger, *extra)
        if policy is not None:
            read = (*read, "--policy", policy)
        self.views(*read)
        self.run(*read, "--report-ready", "--json", save="synthesis.json")
        selection = json.loads(Path(ledger).read_text(encoding="utf-8"))["selection"]
        self.write("selection.json", selection)
        for form in ("md", "html"):
            self.run(
                "render-report", "--selection", "selection.json", "--synthesis", "synthesis.json",
                "--ledger", ledger, "--format", form,
            )


def _worse(planned: int, worse: int) -> list[Pair]:
    pairs: list[Pair] = [(1, 0)] * worse
    return [*pairs, *[(1, 1)] * (planned - worse)]


BOTH = ("compare_versions", "violation_rate")
CLUSTERS = [range(0, 3), range(3, 6), range(6, 9), range(9, 12)]


def independent(run: Scenario) -> None:
    source = run.pairs([*_worse(29, 14), (0, 1)], repeats=2)
    results = [run.paired(source), run.bounds(source), run.rare(source)]
    ledger = run.ledger(run.declaration(30, BOTH), *results)
    run.answer(ledger, None)
    for margin, limit in ((0.1, 3), (0.1, None), (0.5, 20), (None, None)):
        run.answer(ledger, run.policy(margin, limit))
    run.answer(ledger, run.policy(0.1, None, test_family=[
        {"choice": "primary", "rule": "compare_versions.paired_common.v1"},
    ]))


def resolution(run: Scenario) -> None:
    source = run.pairs(_worse(30, 13))
    results = [run.paired(source, "--include-mc-resolution"), run.bounds(source)]
    ledger = run.ledger(run.declaration(30, ["compare_versions"]), *results)
    run.answer(ledger, run.policy(0.1))


def second_declaration(run: Scenario) -> None:
    source = run.pairs(_worse(12, 2))
    results = [run.paired(source), run.bounds(source), run.rare(source)]
    ledger = run.ledger(run.declaration(12, BOTH, dependence="independent"), *results)
    run.answer(ledger, run.policy(0.1, 1))


def locked_with_blanks(run: Scenario) -> None:
    source = run.pairs([*_worse(8, 2), ("infra", 1), ("agent_timeout", "agent_budget"),
                        (1, "abstained"), ("agent_answer", 0)])
    results = [run.paired(source, flags=PAIRED_FLAGS[:2]), run.bounds(source), run.rare(source)]
    ledger = run.ledger(run.declaration(12, BOTH), *results)
    for margin, limit in ((0.1, 3), (0.1, 1), (None, 7)):
        run.answer(ledger, run.policy(margin, limit))


def split_blanks(run: Scenario) -> None:
    source = run.pairs([*_worse(8, 2), ("infra", 1), ("agent_timeout", "agent_budget"),
                        (1, "abstained"), ("agent_answer", 0)])
    results = [run.paired(source), run.bounds(source), run.rare(source, "--split-blanks")]
    ledger = run.ledger(run.declaration(12, BOTH), *results)
    for rule in ("count_as_failures", "person_decides"):
        run.answer(ledger, run.policy(0.1, 4, version=3, blanks=rule))
    run.run("statistics-ledger", "--ledger", ledger, "--policy", run.policy(0.1, 4), "--json")


def groups(run: Scenario) -> None:
    source = run.pairs(_worse(12, 3))
    file = run.groups(source, CLUSTERS)
    results = [
        run.paired(source, "--groups", file, flags=GROUPED_FLAGS), run.bounds(source),
        run.rare(source, "--groups", file),
    ]
    ledger = run.ledger(
        run.declaration(12, BOTH, dependence="clustered", clusters=4), *results
    )
    run.answer(ledger, run.policy(0.1, 1))


def groups_with_blanks(run: Scenario) -> None:
    source = run.pairs([*_worse(10, 3), ("infra", 1), (1, "agent_timeout")])
    file = run.groups(source, CLUSTERS)
    results = [
        run.paired(source, "--groups", file, flags=GROUPED_FLAGS[1:]), run.bounds(source),
        run.rare(source, "--groups", file, "--split-blanks"),
    ]
    ledger = run.ledger(
        run.declaration(12, BOTH, dependence="clustered", clusters=4), *results
    )
    run.answer(ledger, run.policy(0.1, 3, version=3, blanks="person_decides"))


def strata(run: Scenario) -> None:
    source = run.pairs([*_worse(8, 2), (0, 0), (0, 1), (1, 0), (0, 0)])
    file = run.groups(source, CLUSTERS, {"known_good": range(8), "known_bad": range(8, 12)})
    judge = run.write("judge-policy.json", {
        "schema": "judge_validity_policy.v1", "confidence": 0.95, "dependence": "clustered",
        "independent_clusters": True,
        "known_good_expected": 1, "known_bad_expected": 0,
    })
    read = ("statistics-judge", "--input", source, "--groups", file, "--policy", judge)
    result = run.run(*read, "--json", save="judge.json")
    ledger = run.ledger(run.declaration(
        12, ["judge_validity"], dependence="clustered", clusters=4,
        strata={"known_bad": 4, "known_good": 8},
    ), result)
    run.answer(ledger, None)


def _cost_run(case: int, arm: str, state: str, elapsed: int | None) -> Document:
    endpoint = {"state": state, "elapsed_ms": elapsed}
    return {
        "run_id": f"{arm}-{case}", "case_id": f"case-{case}", "arm": arm, "cluster_id": None,
        "clock_scope": "start_to_endpoint", "measurement_grade": state == "reached",
        "completion": endpoint, "acceptance": endpoint, "human_touches": 1,
        "tokens_total": 10, "cost_amount": 5, "run_elapsed_ms": 25,
    }


def _cost(run: Scenario, *, broken: bool) -> str:
    runs = [_cost_run(case, "candidate", "reached", 20 + case) for case in range(6)]
    if broken:
        runs[-1] = _cost_run(5, "candidate", "missing", None)
    source = run.write("cost.json", {
        "schema": "statistics_cost_time_input.v1", "dependence": "independent",
        "cluster_unit": None, "pairing": "unpaired", "clock_scope": "start_to_endpoint",
        "currency": "USD", "confidence": 0.95, "fixed_sample": not broken,
        "sign_flip_invariance": False, "additional_repeat_slots_excluded": 0, "runs": runs,
    })
    result = run.run("statistics-cost", "--input", source, "--json", save="cost-result.json")
    declaration = run.write("declaration.json", {
        "schema": "statistics_selection_input.v3", "goals": ["compare_versions"],
        "measurement": {"kind": "cost_time", "levels": None, "clock_scope": "start_to_endpoint"},
        "structure": {
            "arms": 1, "pairing": "unpaired", "unit_of_analysis": "case",
            "planned_inventory": True, "dependence": "independent", "cluster_unit": None,
            "strata_declared": False,
        },
        "counts": {
            "planned_cases": 6, "complete_cases": 6, "unavailable_slots": 0, "judges": 1,
            "dimensions": 1, "agent_configs": 1, "repeats": 1, "clusters": None,
        },
    })
    return run.ledger(declaration, result)


def _cost_answers(run: Scenario, ledger: str) -> None:
    for elapsed, touches in ((10, None), (50, 2), (22, None)):
        run.answer(ledger, run.write("policy.json", {
            "schema": "statistics_synthesis_policy.v2", "cost_time": {
                "arm": "candidate", "endpoint": "completion", "clock_scope": "start_to_endpoint",
                "max_median_elapsed_ms": elapsed, "max_human_touches": touches,
            },
        }))


def cost(run: Scenario) -> None:
    _cost_answers(run, _cost(run, broken=False))


def cost_with_blanks(run: Scenario) -> None:
    _cost_answers(run, _cost(run, broken=True))


def checklist(run: Scenario) -> None:
    def cell(value: int) -> Document:
        return {"item_id": "item", "value": bool(value), "null_reason": None}

    table = run.write("table.json", {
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
                "cluster_id": f"group-{i // 3:02d}", "items": [cell(value)],
            }
            for i, pair in enumerate([(1, 1)] * 9 + [(1, 0)] * 3)
            for arm, value in zip(("baseline", "candidate"), pair, strict=True)
        ],
    })
    for view in ("projection", "paired", "groups"):
        run.run("project-checklist", "--input", table, "--view", view, "--json",
                save=f"{view}.json")
    results = [
        run.paired("paired.json", "--groups", "groups.json", flags=GROUPED_FLAGS),
    ]
    run.run("project-checklist", "--input", table, "--view", "paired", "--json",
            save="paired-input.json")
    results.append(run.bounds("paired-input.json"))
    extra = ("--checklist", table)
    ledger = run.ledger(
        run.declaration(12, ["compare_versions"], dependence="clustered", clusters=4),
        *results, extra=extra,
    )
    run.answer(ledger, run.policy(0.1), *extra)


def multiverse(run: Scenario) -> None:
    ledgers: list[str] = []
    for name, worse in (("first", 14), ("second", 6)):
        source = run.pairs(_worse(30, worse))
        run.ledger(run.declaration(30, ["compare_versions"]), run.paired(source),
                   run.bounds(source))
        ledgers.append(str(Path("ledger.json").rename(f"ledger-{name}.json")))
    policy = run.policy(0.1, multiverse={"primary": "first", "choices": ["first", "second"]})
    read = ("--ledger", ledgers[0], "--ledger", ledgers[1], "--policy", policy)
    run.views("statistics-ledger", *read)


def refusals(run: Scenario) -> None:
    source = run.pairs(_worse(12, 2))
    results = [run.paired(source), run.bounds(source), run.rare(source)]
    declaration = run.declaration(12, BOTH)
    ledger = run.ledger(declaration, *results)
    base = json.loads(Path(source).read_text(encoding="utf-8"))
    changes: dict[str, Document] = {
        "reason": {"cases": [base["cases"][0] | {
            "candidate": {"status": "endpoint_failure", "reason": "agent_build"}}]},
        "image": {"cases": [base["cases"][0] | {
            "candidate": {"status": "missing", "reason": "unplanned_image"}}]},
        "meaning": {"one_means": "pass"},
        "twice": {"cases": [base["cases"][0]] * 2},
        "none": {"cases": []},
    }
    for name, change in changes.items():
        path = run.write(f"input-{name}.json", base | change)
        run.run("statistics-bounds", "--input", path, "--json")
        run.run("statistics-paired", "--input", path, "--policy", "paired-policy.json", "--human")
    for name, document in {
        "margin": {"harm_margin": 1}, "text": {"harm_margin": "0.1"}, "none": {},
    }.items():
        path = run.write(f"policy-{name}.json", {
            "schema": "statistics_synthesis_policy.v1", "compare_versions": document,
            "violation_rate": None,
        })
        run.run("statistics-ledger", "--ledger", ledger, "--policy", path, "--json")
    run.run("statistics-ledger", "--declaration", declaration, "--result", "paired.json",
            "--result", "paired.json", "--json")
    other = run.pairs(_worse(12, 3))
    run.bounds(other)
    run.run("statistics-ledger", "--declaration", declaration, "--result", "paired.json",
            "--result", "bounds.json", "--json")
    edited = json.loads(Path(ledger).read_text(encoding="utf-8"))
    edited["entries"][0]["result"]["result"]["transitions"]["pass_fail"] += 1
    run.run("statistics-ledger", "--ledger", run.write("edited.json", edited), "--json")
    run.write("paired.json", {"schema": "unknown.v1"})
    run.run("statistics-ledger", "--declaration", declaration, "--result", "paired.json", "--json")


SCENARIOS: dict[str, Callable[[Scenario], None]] = {
    "independent": independent,
    "resolution": resolution,
    "second-declaration": second_declaration,
    "locked-with-blanks": locked_with_blanks,
    "split-blanks": split_blanks,
    "groups": groups,
    "groups-with-blanks": groups_with_blanks,
    "strata": strata,
    "cost": cost,
    "cost-with-blanks": cost_with_blanks,
    "checklist": checklist,
    "multiverse": multiverse,
    "refusals": refusals,
}


def record(name: str, folder: Path) -> list[Record]:
    """Run one scenario in an empty directory and return each command with its output."""
    folder.mkdir(parents=True, exist_ok=True)
    scenario = Scenario()
    with contextlib.chdir(folder):
        SCENARIOS[name](scenario)
    return scenario.steps


def versions(steps: Sequence[Record]) -> set[str]:
    """List the version of each JSON output and of each policy file in the scenarios."""
    found: set[str] = set()
    for step in steps:
        if step["exit"] == 0 and "--json" in step["argv"]:
            found.add(json.loads(step["stdout"])["schema"])
    return found
