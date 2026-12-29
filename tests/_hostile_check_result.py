"""Try to get a better conclusion from `eosa check-result` with a changed record.

Run it as a program: `python tests/_hostile_check_result.py --seconds 60 --seed 1`.

It makes many correct exchanges with a drawn plan and drawn outcomes. Then it changes one or two
things in each of them, writes every hash again, and compares the conclusion with the correct one.
The correct conclusion comes from a script that does not import eosa. A changed record must never
get `human_review_required` if the correct record is rejected.

Two kinds of change are counted alone, because eosa cannot see them without the hash of the
manifest: a value that the record has two times and that eosa cannot calculate, and a source value
that is changed together with a full new result.
"""

from __future__ import annotations

import argparse
import copy
import json
import random
import tempfile
import time
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any, Final

import _question_exchanges as exchanges
from _question_exchanges import EXECUTION, RESULT, ROWS, TRAJECTORY

from eosa.instrument.evidence.comparison_lock import ComparisonRefusal
from eosa.instrument.evidence.goppi_result_check import report
from eosa.instrument.ingest.goppi_result_exchange import (
    ExchangeRefusal,
    check_result_exchange,
)
from eosa.instrument.service.rare_violation import exact_upper_limit

OUTCOMES: Final = (
    "pass",
    "fail",
    "agent_timeout",
    "agent_budget",
    "agent_answer",
    "agent_build",
    "infra",
    "not_started",
    "abstained",
    "unplanned_image",
)
GOOD: Final = "human_review_required"
# The number of changed copies of each correct record, and of the accepted results that are kept.
CHANGES: Final = 8
MAX_GOOD: Final = 50
# The number of values that are kept for each field name.
MAX_VALUES: Final = 20

# The script writes each table that it calculated here.
TABLES: Final[dict[tuple[int, str, str], list[int]]] = {}

type Documents = dict[str, Any]
type Place = tuple[str, tuple[str | int, ...]]


@dataclass
class Found:
    """What one run found."""

    correct: Counter[str] = field(default_factory=Counter[str])
    changed: Counter[str] = field(default_factory=Counter[str])
    # The fields whose change alone gave the same passed answer.
    unseen: Counter[str] = field(default_factory=Counter[str])
    known_limit: Counter[str] = field(default_factory=Counter[str])
    better: list[str] = field(default_factory=list[str])
    answers: list[str] = field(default_factory=list[str])
    refusals: list[str] = field(default_factory=list[str])


def _one_in(draw: random.Random, number: int) -> bool:
    return draw.randrange(number) == 0


def draw_input(draw: random.Random, reference: ModuleType) -> dict[str, Any]:
    """Draw a plan and outcomes near the limits, so that one change can change the result."""
    improvement = draw.choice((True, False))
    texts: list[str] = []
    for stage in range(2):
        cases = draw.choice((15, 20, 30))
        better = draw.randint(4, 12) if improvement and stage == 0 else draw.randint(0, 3)
        pairs = [("fail", "pass")] * better
        for _ in range(draw.choice((0, 0, 0, 1, 2, 5))):
            pairs.append((draw.choice(OUTCOMES), draw.choice(OUTCOMES)))
        pairs += [("pass", "pass")] * (cases - len(pairs))
        texts.append(" ".join([str(cases), *(f"{old}>{new}" for old, new in pairs[:cases])]))
    values: dict[str, Any] = {
        "missing_outcomes": draw.choice(("count_against_candidate", "refuse"))
    }
    if improvement:
        values["minimum_pairs"] = draw.choice((1, 10, 14, 20, 28))
    else:
        values["margin"] = draw.choice(("0.1", "0.2", "0.2"))
    values["mixed_order_kept"] = draw.choice((True, True, None, False))
    given = getattr(reference, "better" if improvement else "not_worse")(0, **values)
    last = draw.choice((texts[1], texts[1], texts[1], "closed"))
    staged = reference.staged(given, texts[0], last, not _one_in(draw, 7))
    if last != "closed" and _one_in(draw, 7):
        staged["stages"]["held_out"]["other_claims_passed"] = False
    return dict(reference.marked(staged, TABLES))


def _leaves(value: Any, path: tuple[str | int, ...] = ()) -> Iterator[tuple[str | int, ...]]:
    keys = exchanges.keys_of(value)
    for key in keys:
        yield from _leaves(value[key], (*path, key))
    if not keys:
        yield path


def _values(documents: Documents) -> dict[str, list[Any]]:
    """The values of each field name, so that a change is a value that a record can have."""
    found: dict[str, list[Any]] = {}
    for name in (ROWS, EXECUTION, RESULT):
        for path in _leaves(documents[name]):
            place = documents[name]
            for part in path:
                place = place[part]
            known = found.setdefault(str(path[-1]) if path else "", [])
            if place not in known and len(known) < MAX_VALUES:
                known.append(place)
    return found


EXTRA: Final[dict[str, tuple[Any, ...]]] = {
    "result": ("better", "not_worse", "worse", "unchanged", "inconclusive", "not_available"),
    "reason": ("improvement_met", "margin_met", *OUTCOMES[2:]),
    "stage": ("held_in", "held_out", "same_batch"),
    "margin": ("0", "0.1", "0.2", "0.20"),
    "improvement_threshold": ("0", "0.01", "0.05", "0.5"),
    "missing_outcomes": ("count_against_candidate", "refuse"),
    "question": ("improvement", "non_regression"),
    "execution_status": ("evaluated", "closed", "not_run"),
    "notices": ([], ["order_not_kept"]),
    "independence_declared": (True, False, None),
    "mixed_order_kept": (True, False, None),
    "screen_requires": ([], ["target_improvement"], ["data_completeness"]),
}


def _other_value(draw: random.Random, old: Any, name: str, known: dict[str, list[Any]]) -> Any:
    options: list[Any] = [*known.get(name, ()), *EXTRA.get(name, ())]
    if type(old) is bool or old is None:
        options += [True, False, None]
    if type(old) is int:
        options += [old + 1, old - 1, 0, 1]
    if type(old) is str:
        options.append("sha256:" + "ab" * 32 if old.startswith("sha256:") else old + "x")
    options = [item for item in options if type(item) is not type(old) or item != old]
    return copy.deepcopy(draw.choice(options)) if options else "other"


def _draw_path(draw: random.Random, value: Any) -> tuple[str | int, ...]:
    """Draw one key at each level. So a field at the top, as `result`, is drawn often."""
    path: list[str | int] = []
    while keys := exchanges.keys_of(value):
        path.append(draw.choice(keys))
        value = value[path[-1]]
    return tuple(path)


def _change_leaf(draw: random.Random, documents: Documents, known: dict[str, list[Any]]) -> str:
    name = draw.choices((EXECUTION, RESULT, ROWS, TRAJECTORY), weights=(4, 6, 2, 1))[0]
    start: tuple[str | int, ...] = ()
    if name == EXECUTION and draw.choice((True, False)):
        start = ("comparison",)
    place = documents[name][start[0]] if start else documents[name]
    path = (*start, *_draw_path(draw, place))
    place = documents[name]
    for part in path[:-1]:
        place = place[part]
    place[path[-1]] = _other_value(draw, place[path[-1]], str(path[-1]), known)
    shown = "/".join("*" if type(part) is int else str(part) for part in path)
    return f"{name}:{shown}"


def _claim_a_good_result(draw: random.Random, documents: Documents) -> str:
    """Write an accepted result with its reason, and keep each other value."""
    recorded = documents[RESULT]
    good = ("better", "improvement_met"), ("not_worse", "margin_met")
    recorded["result"], recorded["reason"] = good[recorded["question"] == "non_regression"]
    if draw.choice((True, False)):
        recorded["stage"] = "held_in" if recorded["result"] == "better" else "held_out"
    return f"{RESULT}:an accepted result"


def _change_outcome(draw: random.Random, documents: Documents) -> str:
    row = draw.choice([row for row in documents[ROWS] if row["stage"] != "same_batch"])
    old = row["result"]
    while row["result"] == old:
        row["result"] = exchanges.outcome(draw.choice(OUTCOMES))
    return f"{ROWS}:outcome"


def _change_rows(draw: random.Random, documents: Documents) -> str:
    rows = documents[ROWS]
    place, other = draw.randrange(len(rows)), draw.randrange(len(rows))
    kind = draw.choice(("remove", "repeat", "exchange", "exchange outcomes"))
    if kind == "remove":
        del rows[place]
    elif kind == "repeat":
        rows.insert(place, copy.deepcopy(rows[other]))
    elif kind == "exchange":
        rows[place], rows[other] = rows[other], rows[place]
    else:
        rows[place]["result"], rows[other]["result"] = rows[other]["result"], rows[place]["result"]
    return f"{ROWS}:{kind}"


def change(
    draw: random.Random, documents: Documents, known: dict[str, list[Any]], good: list[Any]
) -> str:
    kinds = ("result", "leaf", "outcome", "rows", "file")
    (kind,) = draw.choices(kinds, weights=(1, 5, 2, 1, 1 if good else 0))
    if kind == "result":
        return _claim_a_good_result(draw, documents)
    if kind == "leaf":
        return _change_leaf(draw, documents, known)
    if kind == "outcome":
        return _change_outcome(draw, documents)
    if kind == "rows":
        return _change_rows(draw, documents)
    documents[RESULT] = copy.deepcopy(draw.choice(good))
    return f"{RESULT}:the file of another record"


def answer_of(
    documents: Documents, schema: bytes, root: Path, found: Found, pin: str | None = None
) -> dict[str, Any] | str:
    """Give the answer, or the code of the refusal."""
    members = exchanges.seal(documents, schema)
    exchanges.write_again(members, root)
    # Goppi always gives the hash of the manifest, and here the changed manifest is the one it has.
    pin = pin or exchanges.sha256(members[exchanges.MANIFEST])
    try:
        checked = check_result_exchange(
            root, expected_manifest_sha256=pin, exact_upper=exact_upper_limit
        )
    except (ExchangeRefusal, ComparisonRefusal) as refusal:
        code = refusal.reason if isinstance(refusal, ExchangeRefusal) else refusal.code
        found.refusals.append(code)
        return code
    answer = report(checked.files, checked.outcome, "0.0.7")
    found.answers.append(json.dumps(answer, sort_keys=True))
    return answer


def _conclusion(answer: dict[str, Any] | str) -> str:
    return answer if isinstance(answer, str) else str(answer["conclusion"])


def _is_known_limit(before: Documents, after: Documents) -> bool:
    """Tell if the only change of a read-only mark is in the two places that have it."""
    marks = before[EXECUTION]["comparison"]["stages"], after[EXECUTION]["comparison"]["stages"]
    other = copy.deepcopy(after)
    other[RESULT]["other_claims_passed"] = before[RESULT]["other_claims_passed"]
    other[EXECUTION]["comparison"]["stages"] = marks[0]
    return marks[0] != marks[1] and other == before


def _full_new_result(reference: ModuleType, given: dict[str, Any]) -> Documents:
    """Change one locked value or mark, and write the result that belongs to it."""
    other = copy.deepcopy(given)
    if "margin" in other:
        other["margin"] = "0.2"
    other |= {"mixed_order_kept": True, "independence_declared": True}
    if "minimum_pairs" in other:
        other["minimum_pairs"] = 1
    return exchanges.build(reference, reference.marked(other, TABLES), tables=TABLES)


@dataclass
class _Work:
    """The parts that each record of one run uses."""

    draw: random.Random
    reference: ModuleType
    schema: bytes
    root: Path
    found: Found = field(default_factory=Found)
    # Results that a person can accept, from other records.
    good: list[Any] = field(default_factory=list[Any])

    def answer(self, documents: Documents, pin: str | None = None) -> dict[str, Any] | str:
        return answer_of(documents, self.schema, self.root, self.found, pin)


def run(seconds: float, seed: int, limit: int | None = None) -> Found:
    schema = (exchanges.FIXTURE / "schema.json").read_bytes()
    end, number = time.monotonic() + seconds, 0
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory).resolve() / "exchange"
        work = _Work(random.Random(seed), exchanges.load_reference(), schema, root)
        while time.monotonic() < end and (limit is None or number < limit):
            number += 1
            _one_record(work)
    return work.found


def _one_record(work: _Work) -> None:
    draw, reference, found = work.draw, work.reference, work.found
    given = draw_input(draw, reference)
    documents = exchanges.build(reference, given, tables=TABLES)
    expected = reference.expected(given, TABLES)
    correct = work.answer(documents)
    assert not isinstance(correct, str), correct
    assert correct["status"] == "passed", (correct["reasons"], correct["differences"], given)
    fields = ("result", "reason", "stage", "notices")
    assert correct["recomputed"] == {name: expected[name] for name in fields}
    assert (correct["conclusion"] == GOOD) == (expected["conclusion"] == "needs_human_review")
    found.correct[f"{expected['result']}, {correct['conclusion']}"] += 1
    if correct["conclusion"] == GOOD and len(work.good) < MAX_GOOD:
        work.good.append(copy.deepcopy(documents[RESULT]))
    known = _values(documents)
    for _ in range(CHANGES):
        _one_change(work, documents, known, correct)
    if correct["conclusion"] != GOOD:
        _one_rewrite(work, given, documents)


def _one_change(
    work: _Work, documents: Documents, known: dict[str, list[Any]], correct: dict[str, Any]
) -> None:
    draw, found, changed = work.draw, work.found, copy.deepcopy(documents)
    names = [change(draw, changed, known, work.good) for _ in range(draw.choice((1, 2)))]
    if changed == documents:
        return
    answer = work.answer(changed)
    found.changed[_conclusion(answer)] += 1
    if _conclusion(answer) != GOOD:
        return
    if len(names) == 1:
        found.unseen[names[0]] += 1
    if correct["conclusion"] == GOOD:
        return
    if _is_known_limit(documents, changed):
        found.known_limit["a mark in its two places"] += 1
    else:
        found.better.append(" and ".join(names))


def _one_rewrite(work: _Work, given: dict[str, Any], documents: Documents) -> None:
    """Show that only the hash of the manifest finds a source value with a full new result."""
    pin = exchanges.sha256(exchanges.seal(documents, work.schema)[exchanges.MANIFEST])
    changed = _full_new_result(work.reference, given)
    if _conclusion(work.answer(changed)) != GOOD:
        return
    work.found.known_limit["a locked value with a full new result"] += 1
    answer = work.answer(changed, pin)
    assert not isinstance(answer, str)
    assert answer["reasons"] == ["record_pin_mismatch"]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=float, default=60)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--answers", type=Path, help="Write each answer to this file.")
    arguments = parser.parse_args()
    found = run(arguments.seconds, arguments.seed)
    print("correct records:", dict(found.correct.most_common()))
    print("changed records:", dict(found.changed.most_common()))
    print("a single change that eosa does not see:", dict(found.unseen.most_common()))
    print("known limits:", dict(found.known_limit))
    print("better than the correct record:", found.better)
    if arguments.answers is not None:
        arguments.answers.write_text("".join(f"{line}\n" for line in found.answers))
    if found.better:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
