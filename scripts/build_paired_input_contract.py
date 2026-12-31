"""Compose version 2 of the paired input, and the samples that two programs share.

Each sample has the code that a reader must give, written by hand from the contract, or null if
the file is accepted. Goppi copies the schema and the samples with the same bytes.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from eosa.instrument.evidence.paired_input import INPUT_SCHEMA_V2, ONE_MEANS, SOURCES
from scripts.build_common_statistics_report_contract import ROOT, contract, renamed

SAMPLES = ROOT / "fixtures/conformance/paired-input-v2/samples.json"
type Document = dict[str, Any]


def build_input() -> Document:
    document = renamed(contract("goppi_eosa.paired_binary_common_input.v1"), INPUT_SCHEMA_V2, (
        "The planned cases of a test with two versions, with one slot for each version. It says "
        "what the value 1 is, who ran the test, and the run of each slot. "
        "docs/contract/COMPARISON_QUESTION_V1.md has the rules."
    ))
    added: Document = {
        "one_means": {
            "description": "What the value 1 is. `pass`: the task was done. `bad_event`: a bad "
            "event occurred. There is no default.",
            "enum": list(ONE_MEANS),
        },
        "mixed_order_kept": {
            "description": "If the test kept the registered mixed order of the two versions. "
            "Null if this is not known.",
            "type": ["boolean", "null"],
        },
        "source": {
            "description": "`external`: a test that ran outside goppi. `eosa`: a file that only "
            "eosa reads. A sealed record of goppi does not have this format.",
            "enum": list(SOURCES),
        },
    }
    document["properties"] |= added
    document["required"] += list(added)
    run: Document = {
        "description": "The run, the attempt, or the receipt of this slot. Null if there is none "
        "or if it is not known. The two slots of a case cannot name the same run.",
        "type": ["string", "null"], "minLength": 1,
    }
    for arm in document["$defs"]["arm"]["oneOf"]:
        arm["required"].append("run")
        arm["properties"]["run"] = run
        reason = arm["properties"].get("reason")
        if reason is not None:
            failed = arm["properties"]["status"]["const"] == "endpoint_failure"
            reason["enum"].append("agent_build" if failed else "unplanned_image")
    return document


def _slot(outcome: str, run: str | None) -> Document:
    if outcome in ("pass", "bad_event"):
        return {"status": "observed", "value": 1, "run": run}
    if outcome in ("fail", "no_bad_event"):
        return {"status": "observed", "value": 0, "run": run}
    failed = outcome in ("agent_timeout", "agent_budget", "agent_answer", "agent_build")
    status = "endpoint_failure" if failed else "missing"
    return {"status": status, "reason": outcome, "run": run}


def _input(pairs: list[tuple[str, str]], **more: Any) -> Document:
    return {
        "schema": INPUT_SCHEMA_V2, "stage": "held_out", "split": "confirm",
        "primary_repeat_index": 0, "additional_repeat_slots_excluded": 0,
        "one_means": "pass", "mixed_order_kept": True, "source": "external",
        "cases": [
            {
                "case_id": f"case-{index}",
                "baseline": _slot(old, f"run-{index}-baseline"),
                "candidate": _slot(new, f"run-{index}-candidate"),
            }
            for index, (old, new) in enumerate(pairs, 1)
        ],
    } | more


def _without(document: Document, name: str) -> Document:
    return {key: value for key, value in document.items() if key != name}


def _changed(slot: Document) -> Document:
    """Change the candidate of the first case."""
    document = _input([("pass", "pass"), ("pass", "fail")])
    document["cases"][0]["candidate"] = slot
    return document


def _accepted() -> dict[str, tuple[str, Document]]:
    two: list[tuple[str, str]] = [("pass", "pass"), ("pass", "fail")]
    without_run = _input(two, mixed_order_kept=None)
    for case in without_run["cases"]:
        case["baseline"]["run"] = case["candidate"]["run"] = None
    shared = _input(two)
    shared["cases"][1]["baseline"]["run"] = shared["cases"][0]["baseline"]["run"]
    number = _input(two)
    number["cases"][0]["baseline"]["value"] = 1.0
    return {
        "right-answers": ("Two cases of a test that ran outside goppi.", _input(two)),
        "each-reason": ("Each reason of a slot without a judged answer.", _input([
            ("agent_timeout", "agent_budget"), ("agent_answer", "agent_build"),
            ("infra", "verifier_infra"), ("exhausted_retries", "not_started"),
            ("verifier", "unknown"), ("abstained", "unplanned_image"),
        ])),
        "bad-events": ("1 is a bad event.", _input(
            [("no_bad_event", "bad_event"), ("no_bad_event", "agent_build")],
            one_means="bad_event",
        )),
        "only-eosa": ("A file that only eosa reads. The order is not known.", _input(
            two, source="eosa", mixed_order_kept=None,
        )),
        "order-not-kept": ("The test did not keep the order.", _input(
            two, mixed_order_kept=False,
        )),
        "runs-not-known": ("No slot names its run.", without_run),
        "one-run-for-two-cases": (
            "One run answered two cases of one version. This is no refusal.", shared,
        ),
        "number-with-a-fraction-of-zero": ("`1.0` and `1` are the same number.", number),
        "other-repeats": ("The slots of other repeats are only counted.", _input(
            two, additional_repeat_slots_excluded=4,
        )),
    }


def _form_errors() -> dict[str, tuple[str, Document]]:
    two: list[tuple[str, str]] = [("pass", "pass"), ("pass", "fail")]
    base = _input(two)
    return {
        "new-name": ("A field with another name.", base | {"harm_margin": "0.1"}),
        "meaning-is-null": ("`one_means` cannot be null.", base | {"one_means": None}),
        "order-absent": ("Write null if it is not known.", _without(base, "mixed_order_kept")),
        "order-is-text": ("`mixed_order_kept` is not text.", base | {"mixed_order_kept": "yes"}),
        "source-absent": ("There is no default.", _without(base, "source")),
        "source-goppi": ("A sealed record has another format.", base | {"source": "goppi"}),
        "no-cases": ("A test has one case or more.", base | {"cases": []}),
        "case-two-times": ("Each case has its own name.", base | {
            "cases": [base["cases"][0], base["cases"][0]]
        }),
        "run-absent": ("Write null if it is not known.", _changed(
            {"status": "observed", "value": 1}
        )),
        "run-is-empty": ("A run has one character or more.", _changed(_slot("pass", ""))),
        "value-is-true": ("`true` is not a number.", _changed(
            {"status": "observed", "value": True, "run": None}
        )),
        "build-failure-as-missing": ("A build failure is an endpoint failure.", _changed(
            {"status": "missing", "reason": "agent_build", "run": None}
        )),
        "image-as-failure": ("An image without a declaration is a missing outcome.", _changed(
            {"status": "endpoint_failure", "reason": "unplanned_image", "run": None}
        )),
        "too-many-repeats": ("The number is above 2^53 - 1.", base | {
            "additional_repeat_slots_excluded": 2**53
        }),
        "first-code-form": ("The form comes before the meaning of 1.", _without(
            base | {"source": "goppi"}, "one_means"
        )),
    }


def _refused() -> dict[str, tuple[str, str, Document]]:
    base = _input([("pass", "pass"), ("pass", "fail")])
    one_run = _input([("pass", "pass"), ("pass", "fail")])
    one_run["cases"][1]["candidate"]["run"] = one_run["cases"][1]["baseline"]["run"]
    forms = {
        name: ("RECORD_FORM_INVALID", text, document)
        for name, (text, document) in _form_errors().items()
    }
    return forms | {
        "meaning-absent": (
            "OUTCOME_MEANING_REQUIRED", "The author writes what 1 is.", _without(base, "one_means"),
        ),
        "meaning-unknown": (
            "OUTCOME_MEANING_REQUIRED", "`good` is not a value.", base | {"one_means": "good"},
        ),
        "one-run-for-two-versions": (
            "ONE_RUN_FOR_TWO_ARMS", "The two slots of a case name one run.", one_run,
        ),
        "first-code-meaning": (
            "OUTCOME_MEANING_REQUIRED", "The meaning of 1 comes before the runs.",
            _without(one_run, "one_means"),
        ),
    }


def build_samples() -> Document:
    accepted = [
        {"name": name, "text": text, "code": None, "input": document}
        for name, (text, document) in _accepted().items()
    ]
    refused = [
        {"name": name, "text": text, "code": code, "input": document}
        for name, (code, text, document) in _refused().items()
    ]
    return {
        "schema": "paired_input_samples.v1",
        "contract": INPUT_SCHEMA_V2,
        "data": "All outcomes are synthetic.",
        "samples": [*accepted, *refused],
    }


def _write(path: Path, document: Document) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def main() -> None:
    _write(ROOT / f"contracts/{INPUT_SCHEMA_V2}.schema.json", build_input())
    _write(SAMPLES, build_samples())


if __name__ == "__main__":
    main()
