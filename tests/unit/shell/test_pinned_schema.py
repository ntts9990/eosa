"""Compare the fast checks of the exchange with a JSON schema library and with a simple reader."""

from __future__ import annotations

import copy
import json
import random
from dataclasses import replace
from typing import Any, cast

import _question_exchanges as exchanges
import pytest
from _hostile_check_result import run
from jsonschema import Draft202012Validator

from eosa.instrument.evidence import goppi_result_check
from eosa.instrument.evidence.goppi_result_check import CheckOutcome
from eosa.instrument.ingest.pinned_schema import SchemaNotSupported, compile_schema

PAIRED = json.loads((exchanges.FIXTURE / "schema.json").read_bytes())["$defs"]
COMPANION = json.loads((exchanges.EXAMPLE / exchanges.TRAJECTORY_SCHEMA).read_bytes())["documents"]
RETAINED = exchanges.EXAMPLE.parent / "retained"
WRONG: tuple[Any, ...] = (
    None, True, False, 0, 1, -1, 2**53, 0.5, "", "x", "sha256:" + "a" * 64, "sha256:" + "A" * 64,
    "held_in", [], ["x"], ["x", "x"], {}, {"x": 1},
)  # fmt: skip


def _documents() -> dict[str, tuple[Any, Any]]:
    root = exchanges.FIXTURE / "examples/stages-better-held-out-closed"
    trajectory = json.loads((RETAINED / exchanges.TRAJECTORY).read_bytes())
    # Few cases keep the test fast, and still have spans and a context.
    for unit in trajectory["units"]:
        unit["cases"] = unit["cases"][:1]
    return {
        "execution": (
            PAIRED["execution"],
            json.loads((root / exchanges.EXECUTION).read_bytes()),
        ),
        "result": (PAIRED["result"], json.loads((root / exchanges.RESULT).read_bytes())),
        "row": (
            PAIRED["row"],
            json.loads((root / exchanges.ROWS).read_bytes().partition(b"\n")[0]),
        ),
        "manifest": (
            PAIRED["manifest"],
            json.loads((root / exchanges.PAIRED_MANIFEST).read_bytes()),
        ),
        "trajectory": (COMPANION["trajectory"], trajectory),
    }


def _places(value: Any) -> list[Any]:
    """Each object and each list of a document."""
    keys = exchanges.keys_of(value)
    return [value] * bool(keys) + [place for key in keys for place in _places(value[key])]


@pytest.mark.parametrize("name", ["execution", "result", "row", "manifest", "trajectory"])
def test_the_fast_check_agrees_with_the_library(name: str) -> None:
    schema, document = _documents()[name]
    fast, library = compile_schema(schema), cast(Any, Draft202012Validator(schema))
    assert fast(document)
    assert library.is_valid(document)
    draw = random.Random(name)
    seen: set[bool] = set()
    for _ in range(400):
        changed = copy.deepcopy(document)
        place = draw.choice(_places(changed))
        key = draw.choice(exchanges.keys_of(place))
        kind = draw.randrange(4)
        if kind == 0:
            del place[key]
        elif kind == 1 and type(place) is dict:
            place["more"] = draw.choice(WRONG)
        else:
            place[key] = copy.deepcopy(draw.choice(WRONG))
        expected = library.is_valid(changed)
        assert fast(changed) is expected, (name, key)
        seen.add(expected)
    assert seen == {True, False} or name == "manifest"


def test_a_pattern_has_no_line_break_and_no_digit_of_another_script() -> None:
    check = compile_schema({"type": "string", "pattern": r"^\d+$"})
    assert check("12")
    assert not check("12\n")
    assert not check("١٢")


@pytest.mark.parametrize(
    "schema",
    [
        {"type": "string", "format": "date"},
        {"type": "object", "properties": {}},
        {"type": "array"},
        {"const": None},
        {"enum": [1]},
        {"type": "other"},
        {"$ref": "#/$defs/row"},
    ],
)
def test_an_unknown_keyword_is_an_error_and_not_a_pass(schema: dict[str, Any]) -> None:
    with pytest.raises(SchemaNotSupported):
        compile_schema(schema)


def test_no_changed_record_gets_a_better_conclusion() -> None:
    """Run a small part of the hostile check. The full one is a program."""
    records = 20
    found = run(seconds=60, seed=7, limit=records)
    assert sum(found.correct.values()) == records
    assert sum(found.changed.values()) > records
    assert found.better == []


def test_the_hostile_check_finds_a_check_that_believes_the_record(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Without the comparison of the result words, the hostile check must find a better one."""
    compare = cast(Any, goppi_result_check)._compare

    def believe(documents: Any, recorded: Any, answer: Any) -> Any:
        found = compare(documents, recorded, answer)
        if set(found.reasons) != {"result_value_mismatch"}:
            return found
        words = {name: recorded[name] for name in ("result", "reason", "stage")}
        return CheckOutcome((), (), recorded, replace(answer, **words))

    monkeypatch.setattr(goppi_result_check, "_compare", believe)
    assert run(seconds=60, seed=7, limit=20).better
