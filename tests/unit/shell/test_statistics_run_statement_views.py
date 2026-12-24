"""A run statement is shown next to the result, and the result stays the same.

All outcomes and statements are synthetic.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, cast

import pytest
from _comparison_inputs import paired_input
from _repo_paths import repo_root
from eosa_core.canonical import content_digest
from jsonschema import Draft202012Validator
from test_cli_statistics_cost import cost_declaration, cost_inventory
from test_statistics_decision_rules import ERROR_EXIT, Bench, Pair
from test_statistics_run_statement import statement

from eosa.cli.main import main
from eosa.cli.statistics_comparison_text import GATE_SENTENCE
from eosa.cli.statistics_run_statement_text import (
    DEVIATION_TEXT,
    DID_NOT_RUN_TEXT,
    NO_DECLARATION_TEXT,
    SOURCE_TEXT,
)

ROOT = repo_root(Path(__file__).resolve())
CONTRACTS = ROOT / "contracts"
PRIVATE = "Ran *again* <b>after</b> the third failure."
MET = "Every registered criterion is met. A person makes the decision now."
YES = {"plan_followed": "yes"}
NO: dict[str, object] = {"plan_followed": "no", "plan_deviations": [PRIVATE]}
NEVER_RAN = {"changed_code_executions": 0, "changed_code_opportunities": 28}
ALWAYS_RAN = {"changed_code_executions": 28, "changed_code_opportunities": 28}
STATED: dict[str, tuple[Mapping[str, object], list[str]]] = {
    "nothing stated": ({}, []),
    "plan followed": (YES, []),
    "plan broken": (NO, ["PLAN_NOT_FOLLOWED"]),
    "never ran": (NEVER_RAN, ["CHANGED_CODE_DID_NOT_RUN"]),
    "always ran": (ALWAYS_RAN, []),
    "both": (NO | NEVER_RAN, ["PLAN_NOT_FOLLOWED", "CHANGED_CODE_DID_NOT_RUN"]),
}
# Each cohort gives a different state of the evidence with a margin of 0.1 and a limit of 1.
COHORTS: dict[str, Sequence[Pair]] = {
    "criteria_met": [(0, 1)] * 20 + [(0, 0)],
    "criteria_not_met": [(1, 0)] * 2 + [(1, 1)] * 4,
    "evidence_insufficient": [(1, 1)] * 6,
}


@pytest.fixture
def bench(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> Bench:
    return Bench(tmp_path, capsys)


class Run:
    """The results of one cohort. Each ledger of it can have a different statement."""

    def __init__(self, bench: Bench, pairs: Sequence[Pair]) -> None:
        self.bench = bench
        source = bench.pairs(pairs)
        document = bench.load(bench.declaration(pairs, "compare_versions"))
        self.declaration = bench.write(
            "declaration.json", document | {"goals": ["compare_versions", "violation_rate"]}
        )
        policy = bench.write("policy.json", bench.paired_policy(source))
        rare = bench.write("rare-policy.json", {
            "schema": "rare_violation_policy.v1", "arm": "candidate", "violation_value": 0,
            "confidence": 0.95, "independent_units": True,
        })
        self.results = [
            bench.run("paired.json", "statistics-paired", "--input", source, "--policy", policy),
            bench.run("bounds.json", "statistics-bounds", "--input", source),
            bench.run("rare.json", "statistics-rare", "--input", source, "--policy", rare),
        ]
        self.policy = bench.write("synthesis-policy.json", {
            "schema": "statistics_synthesis_policy.v1",
            "compare_versions": {"harm_margin": 0.1}, "violation_rate": {"max_violations": 1},
        })

    def ledger(self, values: Mapping[str, object] | None, name: str = "ledger.json") -> str:
        options = [part for path in self.results for part in ("--result", path)]
        if values is not None:
            source = self.bench.write("statement.json", statement(**values))
            options += ["--run-statement", source]
        return self.bench.run(
            name, "statistics-ledger", "--declaration", self.declaration, *options
        )


def _output(bench: Bench, *argv: str) -> tuple[int, str]:
    status = main(list(argv))
    streams = bench.capsys.readouterr()
    assert streams.err == ""
    return status, streams.out


def _synthesis(bench: Bench, policy: str, *ledgers: str) -> tuple[int, dict[str, Any], str]:
    """Return the exit code, the synthesis for a report, and its human summary."""
    options = [part for path in ledgers for part in ("--ledger", path)]
    command = ["statistics-ledger", *options, "--for-self-improvement-gate", "--policy", policy]
    status, text = _output(bench, *command, "--report-ready", "--json")
    (bench.root / "synthesis.json").write_text(text)
    human, summary = _output(bench, *command, "--view", "summary")
    assert human == status
    return status, json.loads(text), summary


def _report_command(bench: Bench, *ledgers: str, style: str = "md") -> list[str]:
    selection = bench.write("selection.json", bench.load(ledgers[0])["selection"])
    return [
        "render-report", "--selection", selection,
        "--synthesis", str(bench.root / "synthesis.json"),
        *(part for path in ledgers for part in ("--ledger", path)), "--format", style,
    ]


def _without_statement(report: dict[str, Any]) -> dict[str, Any]:
    """Remove the statement and the digests of the files that contain it."""
    kept = {key: value for key, value in report.items() if key != "run_statements"}
    return kept | {"ledger": None, "report_binding": None}


@pytest.mark.parametrize("state", COHORTS)
def test_no_statement_changes_a_result(bench: Bench, state: str) -> None:
    run = Run(bench, COHORTS[state])
    status, plain, summary = _synthesis(bench, run.policy, run.ledger(None))
    assert plain["evidence_state"] == state
    assert "run_statements" not in plain and SOURCE_TEXT not in summary
    for values, codes in STATED.values():
        other, report, text = _synthesis(bench, run.policy, run.ledger(values))
        assert other == status == 0
        assert _without_statement(report) == _without_statement(plain)
        assert not set(codes) & set(report["reasons"])
        assert [row["codes"] for row in report["run_statements"]] == [codes]
        # Every line of the plain summary stays, in the same order.
        shown = text.splitlines()
        assert shown[0] == summary.splitlines()[0]
        added = [line for line in shown if line not in summary.splitlines()]
        assert [line for line in shown if line not in added] == summary.splitlines()


def test_met_criteria_and_a_change_that_never_ran_are_shown_together(bench: Bench) -> None:
    """The statement stands next to the state of the evidence and does not replace it."""
    run = Run(bench, COHORTS["criteria_met"])
    ledger = run.ledger(NEVER_RAN)
    _, report, summary = _synthesis(bench, run.policy, ledger)
    assert (report["conclusion"], report["evidence_state"]) == (
        "needs_human_review", "criteria_met"
    )
    ran = f"Changed code executions: 0 of 28. {DID_NOT_RUN_TEXT}"
    first = (
        f"needs_human_review. {MET} Met: compare_versions (no harm found under the registered "
        "criterion, 21 planned cases), violation_rate (not above the limit, 21 planned cases)."
    )
    assert summary.splitlines()[:5] == [
        f"Synthesis: {first}", f"  {GATE_SENTENCE}", SOURCE_TEXT, f"  {ran}",
        "  Plan followed: not stated.",
    ]
    _, markdown = _output(bench, *_report_command(bench, ledger))
    lines = markdown.splitlines()
    start = lines.index("## 1 결론 〔결론〕")
    assert lines[start + 2:start + 6] == [
        f"- Recorded conclusion: {first}", f"- {GATE_SENTENCE}", f"- {SOURCE_TEXT}",
        f"- Operator statement. {ran}",
    ]
    _, html = _output(bench, *_report_command(bench, ledger, style="html"))
    assert html.index(MET) < html.index(DID_NOT_RUN_TEXT) < html.index("<h2>2 ")


COUNT_LINES: tuple[tuple[int | None, int | None, str], ...] = (
    (None, None, "Changed code executions: not stated."),
    (None, 28, "Changed code executions: not stated. Opportunities: 28."),
    (3, None, "Changed code executions: 3."),
    (0, None, f"Changed code executions: 0. {DID_NOT_RUN_TEXT}"),
    (0, 0, f"Changed code executions: 0 of 0. {DID_NOT_RUN_TEXT}"),
    (1, 28, "Changed code executions: 1 of 28."),
    (28, 28, "Changed code executions: 28 of 28."),
)


def test_only_a_stated_zero_says_that_the_changed_code_did_not_run(bench: Bench) -> None:
    run = Run(bench, COHORTS["evidence_insufficient"])
    for ran, possible, line in COUNT_LINES:
        values = {"changed_code_executions": ran, "changed_code_opportunities": possible}
        ledger = run.ledger(values)
        _, report, summary = _synthesis(bench, run.policy, ledger)
        assert f"  {line}" in summary.splitlines()
        assert (report["run_statements"][0]["codes"] != []) == (ran == 0)
        assert (DID_NOT_RUN_TEXT in summary) == (ran == 0)


def test_a_statement_says_if_it_does_not_name_the_declaration(bench: Bench) -> None:
    run = Run(bench, COHORTS["evidence_insufficient"])
    identity = bench.load(run.ledger(None))["declaration"]["identity"]
    for named in (None, identity):
        ledger = run.ledger({"declaration_identity": named})
        _, report, summary = _synthesis(bench, run.policy, ledger)
        assert report["run_statements"][0]["declaration_identity"] == named
        _, markdown = _output(bench, *_report_command(bench, ledger))
        for text in (summary, markdown):
            assert (NO_DECLARATION_TEXT in text) == (named is None)


def test_the_answer_yes_is_only_a_claim_of_the_operator(bench: Bench) -> None:
    run = Run(bench, COHORTS["criteria_met"])
    ledger = run.ledger(YES)
    _, report, summary = _synthesis(bench, run.policy, ledger)
    lines = summary.splitlines()
    assert lines.index(SOURCE_TEXT) < lines.index("  Plan followed: yes.")
    row = report["run_statements"][0]
    assert (row["claim_scope"], row["codes"]) == ("operator_declared_unverified", [])
    _, markdown = _output(bench, *_report_command(bench, ledger))
    for text in (summary, markdown):
        assert "verified" not in text.split(SOURCE_TEXT)[1].split("compare")[0]


def test_a_report_shows_the_texts_only_on_request(bench: Bench) -> None:
    run = Run(bench, COHORTS["evidence_insufficient"])
    ledger = run.ledger(NO)
    _, report, summary = _synthesis(bench, run.policy, ledger)
    row = report["run_statements"][0]
    assert row["plan_deviations"] == [PRIVATE]
    assert f"  Plan deviation 1: {PRIVATE}" in summary.splitlines()
    counted = f"Plan followed: no. {DEVIATION_TEXT} Plan deviations: 1."
    pointer = f"{counted} The texts are in the statement file {row['file_sha256']}."
    escaped = {
        "md": "Ran &#42;again&#42; &#60;b&#62;after&#60;/b&#62; the third failure.",
        "html": "Ran *again* &lt;b&gt;after&lt;/b&gt; the third failure.",
    }
    for style, text in escaped.items():
        command = _report_command(bench, ledger, style=style)
        _, public = _output(bench, *command)
        assert pointer in public and "third failure" not in public
        _, local = _output(bench, *command, "--local")
        assert counted in local and pointer not in local
        assert f"Plan deviation 1: {text}" in local and "<b>" not in local
        assert f"Run statement file: {row['file_sha256']}" in public


def test_the_ledger_view_shows_the_statement(bench: Bench) -> None:
    run = Run(bench, COHORTS["evidence_insufficient"])
    run.ledger(NO | NEVER_RAN)
    command = [
        "statistics-ledger", "--declaration", run.declaration, "--view", "summary",
        *(part for path in run.results for part in ("--result", path)),
    ]
    _, plain = _output(bench, *command)
    _, stated = _output(bench, *command, "--run-statement", str(bench.root / "statement.json"))
    assert stated.splitlines()[1:6] == [
        SOURCE_TEXT, f"  Changed code executions: 0 of 28. {DID_NOT_RUN_TEXT}",
        f"  Plan followed: no. {DEVIATION_TEXT} Plan deviations: 1.",
        f"  Plan deviation 1: {PRIVATE}", f"  {NO_DECLARATION_TEXT}",
    ]
    assert plain.splitlines() == [stated.splitlines()[0], *stated.splitlines()[6:]]


def test_the_default_view_shows_the_statement_before_the_json(bench: Bench) -> None:
    run = Run(bench, COHORTS["criteria_met"])
    for values in (None, NO | NEVER_RAN):
        ledger = run.ledger(values)
        command = [
            "statistics-ledger", "--ledger", ledger, "--for-self-improvement-gate",
            "--policy", run.policy,
        ]
        _, default = _output(bench, *command)
        _, summary = _output(bench, *command, "--view", "summary")
        _, encoded = _output(bench, *command, "--json")
        head, body = default.split("\n{\n", 1)
        assert json.loads("{" + body) == json.loads(encoded)
        assert '"conclusion"' in body.splitlines()[0]
        # The conclusion comes first, then the statement, as in the summary.
        shown = summary.splitlines()[:2 if values is None else 7]
        assert shown[0].startswith(f"Synthesis: needs_human_review. {MET} Met: compare_versions")
        assert shown.pop(1).strip() == head.splitlines()[2] == GATE_SENTENCE
        assert [head.splitlines()[1], *head.splitlines()[3:]] == shown
        assert (f"  Changed code executions: 0 of 28. {DID_NOT_RUN_TEXT}" in shown) == (
            values is not None
        )


def test_only_the_answer_no_limits_the_stated_error(bench: Bench) -> None:
    run = Run(bench, COHORTS["criteria_met"])
    for values, codes in STATED.values():
        _, _, summary = _synthesis(bench, run.policy, run.ledger(values))
        assert (f"  Plan followed: no. {DEVIATION_TEXT}" in summary) == (
            "PLAN_NOT_FOLLOWED" in codes
        )
        assert (DEVIATION_TEXT in summary) == ("PLAN_NOT_FOLLOWED" in codes)


def _every_ledger_command(bench: Bench) -> dict[str, tuple[list[str], list[str]]]:
    """Give the command for a ledger of each version, and the options that read it again."""
    fixture = json.loads((
        ROOT / "fixtures/conformance/statistics-common-v1/common-13-v1.json"
    ).read_text())
    source = bench.write("source.json", fixture["input"])
    resolution = bench.run(
        "resolution.json", "statistics-paired", "--input", source, "--policy",
        bench.write("policy.json", fixture["policy"]), "--include-mc-resolution",
    )
    pairs: Sequence[Pair] = [(1, 1)] * 13

    def declared(name: str, document: object) -> list[str]:
        return ["statistics-ledger", "--declaration", bench.write(name, document)]

    first = bench.load(bench.declaration(pairs, "compare_versions"))
    design = bench.load(
        bench.declaration(pairs, "compare_versions", dependence="clustered", clusters=3)
    )
    table = ["--checklist", str(ROOT / "fixtures/examples/statistics/checklist-table.json")]
    checklist = json.loads(json.dumps(design))
    checklist["structure"] |= {"cluster_unit": "document", "strata_declared": True}
    checklist["counts"] |= {
        "planned_cases": 6, "complete_cases": 4, "unavailable_slots": 4, "clusters": 1,
        "strata": [{"stratum": "known_bad", "planned_cases": 2},
                   {"stratum": "known_good", "planned_cases": 4}],
    }
    # Each of these two locked declarations states no blank, and the result counts one.
    blank = bench.run("blank.json", "statistics-bounds", "--input", bench.pairs(
        [*pairs[1:], (1, None)]
    ))
    inventory = cost_inventory()
    inventory["runs"][0] |= {
        name: {"state": "missing", "elapsed_ms": None} for name in ("completion", "acceptance")
    }
    late = bench.run("late.json", "statistics-cost", "--input", bench.write("in.json", inventory))
    source = bench.pairs([*pairs[1:], (1, None)])
    split = bench.run(
        "split.json", "statistics-rare", "--input", source, "--split-blanks", "--policy",
        bench.write("rate.json", {
            "schema": "rare_violation_policy.v1", "arm": "candidate", "violation_value": 0,
            "confidence": 0.95, "independent_units": True,
        }),
    )
    limited = first | {"goals": ["violation_rate"]}
    outcomes = bench.run("outcomes.json", "statistics-bounds", "--input", bench.write(
        "outcomes-input.json", paired_input([("pass", "pass")] * len(pairs))
    ))
    return {
        "statistics_ledger.v9": ([*declared("d1.json", first), "--result", outcomes], []),
        "statistics_ledger.v8": ([*declared("d8.json", limited), "--result", split], []),
        "statistics_ledger.v6": ([*declared("d1.json", first), "--result", blank], []),
        "statistics_ledger.v7": ([*declared("d4.json", cost_declaration()), "--result", late], []),
        "statistics_ledger.v1": (declared("d1.json", first), []),
        "statistics_ledger.v2": ([*declared("d2.json", first), "--result", resolution], []),
        "statistics_ledger.v3": (declared("d3.json", design), []),
        "statistics_ledger.v4": (declared("d4.json", cost_declaration()), []),
        "statistics_ledger.v5": ([*declared("d5.json", checklist), *table], table),
    }


def test_every_ledger_version_keeps_and_shows_a_statement(bench: Bench) -> None:
    source = bench.write("statement.json", statement(**NO, **NEVER_RAN))
    commands = _every_ledger_command(bench)
    for version, (command, again) in commands.items():
        plain = bench.run("plain.json", *command)
        ledger = bench.run("ledger.json", *command, "--run-statement", source)
        document = bench.load(ledger)
        assert document["schema"] == version
        assert document.pop("run_statement")["statement"] == bench.load(source)
        assert document == bench.load(plain)
        reports = [
            bench.load(bench.run("out.json", "statistics-ledger", "--ledger", path, *again))
            for path in (plain, ledger)
        ]
        assert [row["codes"] for row in reports[1]["run_statements"]] == [
            ["PLAN_NOT_FOLLOWED", "CHANGED_CODE_DID_NOT_RUN"]
        ]
        assert _without_statement(reports[0]) == _without_statement(reports[1])
    contracts = {path.name.removesuffix(".schema.json")
                 for path in CONTRACTS.glob("statistics_ledger.v*.schema.json")}
    assert set(commands) == contracts


def test_each_statement_names_its_analysis_choice(bench: Bench) -> None:
    """Only a ledger with a statement gets a row. The text also names the other choices."""
    run = Run(bench, COHORTS["evidence_insufficient"])
    policy = bench.write("choices.json", bench.load(run.policy) | {
        "multiverse": {"primary": "first", "choices": ["first", "second", "third"]},
    })
    longest = {"plan_followed": "no", "plan_deviations": ["x" * 200] * 16}
    ledgers = [
        run.ledger(None, "first.json"), run.ledger(longest, "second.json"),
        run.ledger(NEVER_RAN, "third.json"),
    ]
    _, report, summary = _synthesis(bench, policy, *ledgers)
    rows = [(row["choice"], row["codes"]) for row in report["run_statements"]]
    assert rows == [
        ("second", ["PLAN_NOT_FOLLOWED"]), ("third", ["CHANGED_CODE_DID_NOT_RUN"]),
    ]
    # The long texts of one statement do not move the zero of another one away.
    ran = f"Changed code executions: 0 of 28. {DID_NOT_RUN_TEXT}"
    lines = summary.splitlines()
    assert lines[2:4] == [SOURCE_TEXT, "  Analysis choice first. No statement."]
    assert lines[6] == f"  Analysis choice third. {ran}"
    _, markdown = _output(bench, *_report_command(bench, *ledgers))
    assert f"- Operator statement. Analysis choice 3. {ran}" in markdown.splitlines()
    assert "- Operator statement. Analysis choice 1. No statement." in markdown.splitlines()
    assert markdown.count("No statement.") == summary.count("No statement.") == 1
    plain = [run.ledger(None, f"plain-{index}.json") for index in range(3)]
    _, unstated, unstated_summary = _synthesis(bench, policy, *plain)
    assert "No statement." not in unstated_summary
    for name in ("conclusion", "reasons", "evidence_state", "goals", "methods"):
        assert report[name] == unstated[name]


def _remove(report: dict[str, Any]) -> None:
    del report["run_statements"]


def _ran(report: dict[str, Any]) -> None:
    report["run_statements"][0] |= {"changed_code_executions": 28, "codes": []}


def _rename(report: dict[str, Any]) -> None:
    report["run_statements"][0]["choice"] = "other"


def _invent(report: dict[str, Any]) -> None:
    report["run_statements"].append(report["run_statements"][0] | {"choice": "second"})


@pytest.mark.parametrize("edit", (_remove, _ran, _rename, _invent))
def test_a_report_refuses_a_statement_that_is_not_in_the_ledger(
    bench: Bench, edit: Callable[[dict[str, Any]], None]
) -> None:
    """Also with a new digest, the synthesis cannot hide or change the statement."""
    run = Run(bench, COHORTS["evidence_insufficient"])
    ledger = run.ledger(NEVER_RAN)
    _, report, _ = _synthesis(bench, run.policy, ledger)
    edit(report)
    del report["report_binding"]["content_digest"]
    report["report_binding"]["content_digest"] = content_digest(report)
    bench.write("synthesis.json", report)
    assert main(_report_command(bench, ledger)) == ERROR_EXIT
    streams = bench.capsys.readouterr()
    assert streams.out == "" and '"REPORT_RUN_STATEMENT_MISMATCH"' in streams.err


def test_a_cost_ledger_shows_its_statement(bench: Bench) -> None:
    result = bench.run(
        "cost.json", "statistics-cost", "--input", bench.write("runs.json", cost_inventory())
    )
    declaration = bench.write("declaration.json", cost_declaration())
    policy = bench.write("policy.json", {
        "schema": "statistics_synthesis_policy.v2",
        "cost_time": {
            "arm": "candidate", "endpoint": "completion", "clock_scope": "start_to_endpoint",
            "max_median_elapsed_ms": 1000, "max_human_touches": None,
        },
    })
    command = ["statistics-ledger", "--declaration", declaration, "--result", result]
    source = bench.write("statement.json", statement(**NO, **NEVER_RAN))
    _, plain, _ = _synthesis(bench, policy, bench.run("plain.json", *command))
    ledger = bench.run("ledger.json", *command, "--run-statement", source)
    _, report, summary = _synthesis(bench, policy, ledger)
    assert report["schema"] == "statistics_synthesis.v3"
    assert _without_statement(report) == _without_statement(plain)
    assert report["run_statements"][0]["choice"] == "primary"
    assert DID_NOT_RUN_TEXT in summary.splitlines()[2]


@pytest.mark.parametrize("version", ("v1", "v2", "v3"))
def test_the_synthesis_contract_binds_the_codes_to_the_values(version: str) -> None:
    contract = json.loads((CONTRACTS / f"statistics_synthesis.{version}.schema.json").read_text())
    member = contract["properties"]["run_statements"]
    validator = Draft202012Validator(member | {"$defs": contract["$defs"]})

    def accepts(instance: object) -> bool:
        return cast(bool, cast(Any, validator).is_valid(instance))

    def valid(**values: object) -> bool:
        row: dict[str, object] = {
            "choice": "primary", "file_sha256": "sha256:" + "0" * 64,
            "statement_digest": "sha256:" + "1" * 64,
            "claim_scope": "operator_declared_unverified", "codes": [],
        }
        row.update(statement(**values))
        del row["schema"]
        return accepts([row])

    for values, codes in STATED.values():
        assert valid(**values, codes=codes)
        assert not valid(**values, codes=[] if codes else ["PLAN_NOT_FOLLOWED"])
    assert not valid(changed_code_executions=0)
    assert not valid(claim_scope="checked") and not valid(extra=1)
    assert not accepts([])


def test_the_documents_show_the_real_output(bench: Bench) -> None:
    source = bench.pairs([(0, 1)] * 2 + [(0, 0)] * 4)
    policy = bench.write("policy.json", bench.paired_policy(source))
    ledger = bench.run(
        "ledger.json", "statistics-ledger",
        "--declaration", bench.declaration([(0, 1)] * 2 + [(0, 0)] * 4, "compare_versions"),
        "--result",
        bench.run("paired.json", "statistics-paired", "--input", source, "--policy", policy),
        "--result", bench.run("bounds.json", "statistics-bounds", "--input", source),
        "--run-statement", str(ROOT / "fixtures/examples/statistics/run-statement.json"),
    )
    margin = bench.write("margin.json", {
        "schema": "statistics_synthesis_policy.v1",
        "compare_versions": {"harm_margin": 0.1}, "violation_rate": None,
    })
    _, _, summary = _synthesis(bench, margin, ledger)
    first, rest = summary.split("compare_versions:", 1)
    assert rest.startswith(" evidence leaves the finding undetermined")
    names = ("GUIDE.md", "GUIDE.ko.md", "contract/STATISTICS_RUN_STATEMENT_V1.md")
    for name in names:
        assert f"```text\n{first}```\n" in (ROOT / "docs" / name).read_text()
    _, markdown = _output(bench, *_report_command(bench, ledger))
    lines = markdown.splitlines()
    start = lines.index(f"- {SOURCE_TEXT}")
    shown = "\n".join(lines[start:start + 4])
    assert f"~~~text\n{shown}\n~~~\n" in (ROOT / "docs/REPORT_GUIDE.md").read_text()
