"""Check identities used by a statistics report without applying verdict rules."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import cast

from eosa_core.canonical import content_digest

from eosa.instrument.evidence.paired_decision import ExactUpper
from eosa.instrument.evidence.paired_outcomes import PAIRED_INPUT
from eosa.instrument.evidence.statistics_ledger_values import StatisticsLedgerError, ledger_integer
from eosa.instrument.evidence.statistics_numbers import checked_integer
from eosa.instrument.evidence.statistics_preview import with_previews
from eosa.instrument.evidence.statistics_refusals import refusal_details
from eosa.instrument.evidence.statistics_run_statement import ROWS, statement_rows
from eosa.instrument.evidence.statistics_selection import parse_declaration, select_methods
from eosa.instrument.evidence.statistics_synthesis import (
    OUTCOME_COUNTS,
    OUTCOME_LEDGER_SCHEMAS,
    PAIRED_RULE,
    STATED_LEDGER_SCHEMA,
    ledger_profile,
    outcomes_possible,
    synthesis_schema,
)

type Document = Mapping[str, object]

PAIR_ARM_COUNT = 2


@dataclass(frozen=True, slots=True)
class Artifact:
    """A schema-checked document and the digest of its selected file bytes."""

    document: Document
    identity: str


def object_at(value: object) -> Document:
    return cast(Document, value)


def rows_at(value: object) -> Sequence[Document]:
    return cast(Sequence[Document], value)


def require(condition: bool, code: str) -> None:
    if not condition:
        raise StatisticsLedgerError(code, binding=True)


def _ledger_references(ledgers: Sequence[Artifact]) -> list[dict[str, object]]:
    return [
        {
            "ledger_identity": ledger.identity,
            "declaration_identity": object_at(ledger.document["declaration"])["identity"],
            "declaration_digest": content_digest(
                object_at(ledger.document["declaration"])["document"]
            ),
            "input_identity": ledger.document["input_identity"],
            "selection_digest": content_digest(ledger.document["selection"]),
        }
        for ledger in ledgers
    ]


def primary_index(synthesis: Document, ledgers: Sequence[Artifact]) -> int:
    """Check the exact choice, declaration, input and decision-table references."""
    multiverse = synthesis["multiverse"]
    primary = object_at(synthesis["ledger"])
    if multiverse is None:
        require(len(ledgers) == 1, "REPORT_LEDGER_COUNT_MISMATCH")
        index = 0
    else:
        require(synthesis["policy"] is not None, "REPORT_LEDGER_CHOICE_MISMATCH")
        block = object_at(multiverse)
        choices = rows_at(block["choices"])
        require(len(choices) == len(ledgers), "REPORT_LEDGER_COUNT_MISMATCH")
        for choice, ledger in zip(choices, ledgers, strict=True):
            require(
                choice["ledger_identity"] == ledger.identity
                and choice["input_identity"] == ledger.document["input_identity"]
                and choice["declaration_identity"]
                == object_at(ledger.document["declaration"])["identity"],
                "REPORT_LEDGER_CHOICE_MISMATCH",
            )
        policy = object_at(synthesis["policy"])
        require(policy.get("multiverse") is not None, "REPORT_LEDGER_CHOICE_MISMATCH")
        policy_choices = object_at(policy["multiverse"])
        names = [choice["choice"] for choice in choices]
        require(
            names == policy_choices["choices"]
            and len(set(names)) == len(names)
            and block["primary"] == policy_choices["primary"]
            and block["primary"] in names,
            "REPORT_LEDGER_CHOICE_MISMATCH",
        )
        index = names.index(block["primary"])
    selected = ledgers[index]
    views = [synthesis] if multiverse is None else rows_at(object_at(multiverse)["choices"])
    extended = any(item.document["schema"] in OUTCOME_LEDGER_SCHEMAS for item in ledgers) or any(
        "result_reasons" in method for view in views for method in rows_at(view["methods"])
    )
    expected_schema = synthesis_schema(
        ledger_profile(selected.document), extended=extended,
        stated=selected.document["schema"] == STATED_LEDGER_SCHEMA,
    )
    require(
        primary["identity"] == selected.identity
        and primary["input_identity"] == selected.document["input_identity"]
        and synthesis["schema"] == expected_schema,
        "REPORT_PRIMARY_LEDGER_MISMATCH",
    )
    require(
        synthesis.get(OUTCOME_COUNTS) == selected.document.get(OUTCOME_COUNTS)
        and all(
            view.get(OUTCOME_COUNTS) == item.document.get(OUTCOME_COUNTS)
            for view, item in zip(views, ledgers, strict=True)
        ),
        "REPORT_OUTCOME_COUNTS_MISMATCH",
    )
    require(
        synthesis.get(PAIRED_INPUT) == selected.document.get(PAIRED_INPUT),
        "REPORT_PRIMARY_LEDGER_MISMATCH",
    )
    require(
        all(
            synthesis["decision_table"] == object_at(item.document["selection"])["decision_table"]
            for item in ledgers
        ),
        "REPORT_DECISION_TABLE_MISMATCH",
    )
    return index


def _pair_reference(pair: Artifact | None, ledger: Artifact) -> dict[str, object] | None:
    if pair is None:
        return None
    declared = object_at(object_at(ledger.document["declaration"])["document"])
    counts = object_at(declared["counts"])
    structure = object_at(declared["structure"])
    accounting = object_at(pair.document["accounting"])
    transitions = accounting.get("primary_transitions")
    mismatch = "REPORT_PAIR_POPULATION_MISMATCH"
    require(
        pair.document["schema"] == "paired_binary_evidence.v1"
        and object_at(declared["measurement"])["kind"] == "binary"
        and structure["pairing"] == "paired_by_case"
        and structure["arms"] == PAIR_ARM_COUNT
        and structure["planned_inventory"] is True
        and accounting["primary_case_count"] is not None
        and accounting["primary_case_count"] == counts.get("planned_cases")
        and object_at(accounting["primary_repeat_zero"])["planned"] is not None
        and transitions is not None,
        mismatch,
    )
    primary_slots = object_at(accounting["primary_repeat_zero"])
    try:
        planned, observed_one, observed_zero = (
            checked_integer(primary_slots[key], 0)
            for key in ("planned", "observed_one", "observed_zero")
        )
    except ValueError as exc:
        raise StatisticsLedgerError(mismatch, binding=True) from exc
    declaration = parse_declaration(declared)
    require(
        planned == PAIR_ARM_COUNT * declaration.planned_cases
        and outcomes_possible(
            ledger.document, declaration,
            object_at(transitions)["complete_pair_count"], planned - observed_one - observed_zero,
        ),
        mismatch,
    )
    _check_primary_transitions(ledger.document, object_at(transitions))
    return {
        "identity": pair.identity,
        "input_digest": pair.document["input_digest"],
        "policy_digest": pair.document["policy_digest"],
    }


def _check_primary_transitions(ledger: Document, transitions: Document) -> None:
    for entry in rows_at(ledger["entries"]):
        if entry["rule"] == PAIRED_RULE and entry["state"] == "recorded":
            result = object_at(object_at(entry["result"])["result"])
            measured = object_at(result["transitions"])
            names = ("fail_fail", "fail_pass", "pass_fail", "pass_pass")
            standalone = ("zero_to_zero", "zero_to_one", "one_to_zero", "one_to_one")
            require(
                all(
                    measured[left] == transitions[right]
                    for left, right in zip(names, standalone, strict=True)
                ),
                "REPORT_PAIR_TRANSITIONS_MISMATCH",
            )


def explain_primary_refusals(ledger: Document) -> list[dict[str, object]]:
    """Explain each refused method, also one that only the counted outcomes do not permit."""
    declaration = parse_declaration(object_at(ledger["declaration"])["document"])
    selection = object_at(ledger["selection"])
    outcomes = object_at(ledger.get(OUTCOME_COUNTS, {"refused_methods": []}))
    if not outcomes["refused_methods"]:
        return refusal_details(declaration, selection)
    counted = object_at(outcomes["counted"] or {
        "complete_cases": 0, "unavailable_slots": declaration.arms * declaration.planned_cases,
    })
    declaration = replace(
        declaration, complete_cases=ledger_integer(counted["complete_cases"], 0),
        unavailable_slots=ledger_integer(counted["unavailable_slots"], 0),
    )
    identity = cast(str, object_at(selection["input"])["identity"])
    details = refusal_details(declaration, select_methods(declaration, identity))
    if outcomes["counted"] is None:
        # The results show that the pairs are too few, but they do not show the number.
        for row in details:
            for condition in cast(list[dict[str, object]], row["conditions"]):
                if condition["check"] == "two_complete_pairs":
                    condition["current"] = None
    return details


def bind_report(
    synthesis: Document, ledgers: Sequence[Artifact], pair: Artifact | None
) -> dict[str, object]:
    """Commit the projected synthesis and selected input references at generation."""
    main = ledgers[primary_index(synthesis, ledgers)]
    binding = {
        "ledgers": _ledger_references(ledgers),
        "pair_binary": _pair_reference(pair, main),
    }
    payload = dict(synthesis) | {"report_binding": binding}
    return dict(synthesis) | {
        "report_binding": binding | {"content_digest": content_digest(payload)}
    }


def verify_report(
    synthesis: Document,
    ledgers: Sequence[Artifact],
    selection: Document,
    pair: Artifact | None,
    exact_upper: ExactUpper,
    *,
    pinned: bool,
) -> int:
    """Verify a projection commitment and joins. The recorded findings stay opaque.

    The ledger keeps the selection without its previews. A selection file can have none,
    or exactly the previews of the recorded declaration.
    """
    index = primary_index(synthesis, ledgers)
    main = ledgers[index]
    recorded = object_at(main.document["selection"])
    declaration = parse_declaration(object_at(main.document["declaration"])["document"])
    require(
        selection in (recorded, with_previews(recorded, declaration, exact_upper)),
        "REPORT_SELECTION_MISMATCH",
    )
    if "refusal_details" in synthesis:
        require(
            synthesis["refusal_details"] == explain_primary_refusals(main.document),
            "REPORT_REFUSAL_DETAILS_MISMATCH",
        )
    require(
        synthesis.get(ROWS, []) == statement_rows(synthesis, [item.document for item in ledgers]),
        "REPORT_RUN_STATEMENT_MISMATCH",
    )
    seal = synthesis.get("report_binding")
    if seal is None:
        require(pinned and pair is None, "REPORT_SYNTHESIS_BINDING_REQUIRED")
        return index
    binding = object_at(seal)
    bare = {key: value for key, value in binding.items() if key != "content_digest"}
    payload = dict(synthesis) | {"report_binding": bare}
    require(
        content_digest(payload) == binding["content_digest"],
        "REPORT_SYNTHESIS_DIGEST_MISMATCH",
    )
    require(binding["ledgers"] == _ledger_references(ledgers), "REPORT_LEDGER_DIGEST_MISMATCH")
    if pair is not None:
        require(
            binding["pair_binary"] == _pair_reference(pair, main),
            "REPORT_PAIR_IDENTITY_MISMATCH",
        )
    return index
