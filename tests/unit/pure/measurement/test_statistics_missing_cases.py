"""Compare the ledger's missing-case limits with every missing pattern of a small cohort."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterator, Sequence
from itertools import product
from typing import Any

import pytest

from eosa.instrument.evidence.statistics_selection import parse_declaration
from eosa.instrument.evidence.statistics_synthesis import (
    StatisticsLedgerError,
    SuppliedResult,
    build_ledger,
)

type Pattern = Sequence[tuple[int, int]]
type Rate = tuple[str | None, str]

SHA = "sha256:" + "1" * 64
ARMS = ("baseline", "candidate")
# One pair per case: 1 marks a missing baseline slot, then a missing candidate slot.
BOTH, BASELINE, CANDIDATE, NONE = (1, 1), (1, 0), (0, 1), (0, 0)
SLOTS: tuple[tuple[int, int], ...] = (NONE, BASELINE, CANDIDATE, BOTH)
# Each case has a stratum and a cluster. No result shows overlap inside one cluster.
CASES = (("known_good", 0), ("known_good", 0), ("known_bad", 1), ("other", 0), ("rest", 1))
# A declaration that is written before the run states no missing slot.
LOCKED = (len(CASES), 0)
PLANNED = {name: sum(stratum == name for stratum, _ in CASES) for name, _ in CASES}
SHARED: dict[str, Any] = {
    "source": {"identity": SHA},
    "selection": {"stage": "held_out", "split": "confirm", "primary_repeat_index": 0},
}
GROUPS = {
    "file_sha256": SHA,
    "strata": [{"stratum": name, "planned_cases": PLANNED[name]} for name in sorted(PLANNED)],
}
POLICY = {"dependence": "clustered", "file_sha256": SHA, "resampling_file_sha256": None}


def _known_labels(missing: Pattern, *, stated: bool = False) -> dict[str, Any]:
    """Give both arms per stratum and cluster, as `statistics-judge` records them."""
    strata: list[dict[str, Any]] = []
    for name in ("known_good", "known_bad"):
        clusters: list[dict[str, int]] = []
        for index in (0, 1):
            slots = [missing[i] for i, case in enumerate(CASES) if case == (name, index)]
            if slots:
                clusters.append({
                    "cluster_index": index,
                    "planned_cases": len(slots),
                    "baseline_unavailable": sum(slot[0] for slot in slots),
                    "candidate_unavailable": sum(slot[1] for slot in slots),
                })
        arms = {
            arm: {"counts": {"unavailable": sum(row[f"{arm}_unavailable"] for row in clusters)}}
            for arm in ARMS
        }
        strata.append({
            "stratum": name, "planned_cases": PLANNED[name], "cluster_counts": clusters,
            "arms": arms,
        })
    if stated:
        return SHARED | {
            "schema": "judge_validity_known_label.v2",
            "paired_input": _PAIRED_INPUT,
            "policy": POLICY, "case_groups": GROUPS, "strata": strata,
        }
    return SHARED | {
        "schema": "judge_validity_known_label.v1",
        "policy": POLICY, "case_groups": GROUPS, "strata": strata,
    }


_PAIRED_INPUT: dict[str, Any] = {
    "schema": "goppi_eosa.paired_binary_common_input.v2",
    "one_means": "pass",
    "mixed_order_kept": True,
    "source": "eosa",
}


def _arm_split(missing_count: int) -> dict[str, Any]:
    return {
        "observed_failures": 0,
        "endpoint_failures_counted": 0,
        "endpoint_failures_by_reason": [],
        "blanks": missing_count,
        "blanks_by_reason": (
            [{"source_status": "missing", "reason": "infra", "count": missing_count}]
            if missing_count
            else []
        ),
    }


def _rate(missing: Pattern, stratum: str | None, arm: str) -> dict[str, Any]:
    rows = [missing[i] for i, (name, _) in enumerate(CASES) if stratum in (None, name)]
    complete = sum(not (b or c) for b, c in rows)
    arm_missing = sum(row[ARMS.index(arm)] for row in rows)
    counts = {
        "planned_opportunities": len(rows),
        "complete_cases": complete,
        "baseline": _arm_split(sum(b for b, _ in rows)),
        "candidate": _arm_split(sum(c for _, c in rows)),
    }
    return SHARED | {
        "schema": "rare_violation_upper.v6",
        "paired_input": _PAIRED_INPUT,
        "policy": POLICY | {"stratum": stratum, "arm": arm, "violation_value": 0},
        "case_groups": GROUPS,
        "counts": counts,
        "state": "not_measured" if arm_missing else "measured",
        "case_rate": {"estimate": None if arm_missing else 0.0,
                      "upper_without_blanks": None},
        "cluster_prevalence": {"upper_without_blanks": None},
    }


def _results(missing: Pattern, labels: bool, rate: Rate | None) -> list[dict[str, Any]]:
    judged = [_known_labels(missing, stated=rate is not None)] if labels else []
    return judged + ([] if rate is None else [_rate(missing, *rate)])


def _declaration(complete: int, unavailable: int, *, grouped: bool = True) -> dict[str, Any]:
    structure: dict[str, Any] = {
        "arms": 2, "pairing": "paired_by_case", "unit_of_analysis": "case",
        "planned_inventory": True,
    }
    counts: dict[str, Any] = {
        "planned_cases": len(CASES), "complete_cases": complete, "unavailable_slots": unavailable,
        "judges": 1, "dimensions": 1, "agent_configs": 2,
    }
    if grouped:
        structure |= {
            "dependence": "clustered", "cluster_unit": "document", "strata_declared": True,
        }
        counts |= {"repeats": 1, "clusters": 2, "strata": GROUPS["strata"]}
    else:
        structure["independent_units"] = True
        counts["runs"] = 1
    return {
        "schema": f"statistics_selection_input.v{2 if grouped else 1}",
        "goals": ["violation_rate", *(["judge_validity"] if grouped else [])],
        "measurement": {"kind": "binary", "levels": None},
        "structure": structure,
        "counts": counts,
    }


def _accepted(
    results: Sequence[dict[str, Any]], complete: int, unavailable: int, *, grouped: bool = True
) -> bool:
    source = _declaration(complete, unavailable, grouped=grouped)
    supplied = [SuppliedResult(row["schema"], row, SHA) for row in results]
    try:
        build_ledger(source, parse_declaration(source), SHA, supplied)
    except StatisticsLedgerError as exc:
        assert exc.code == "DECLARATION_COUNTS_MISMATCH"
        return False
    return True


def _declarations() -> Iterator[tuple[int, int]]:
    """List each declaration that its own parser accepts for this cohort."""
    for incomplete in range(len(CASES) + 1):
        for unavailable in range(incomplete, 2 * incomplete + 1):
            yield len(CASES) - incomplete, unavailable


def _patterns() -> Iterator[Pattern]:
    return product(SLOTS, repeat=len(CASES))


def _truth(missing: Pattern) -> tuple[int, int]:
    return sum(slot == (0, 0) for slot in missing), sum(map(sum, missing))


RATES: tuple[Rate, ...] = tuple(product((None, "known_good", "other"), ARMS))


@pytest.mark.parametrize(
    "labels, rate",
    [(True, None), *((labels, rate) for labels in (True, False) for rate in RATES)],
)
def test_ledger_accepts_exactly_the_declarations_that_can_occur(
    labels: bool, rate: Rate | None
) -> None:
    possible: dict[str, set[tuple[int, int]]] = defaultdict(set)
    observed: dict[str, list[dict[str, Any]]] = {}
    for missing in _patterns():
        results = _results(missing, labels, rate)
        key = repr(results)
        observed[key] = results
        possible[key].add(_truth(missing))
    for key, results in observed.items():
        accepted = {row for row in _declarations() if _accepted(results, *row)}
        assert accepted == possible[key] | {LOCKED}


@pytest.mark.parametrize("arm", ARMS)
def test_rare_result_accepts_exactly_the_declarations_that_can_occur(arm: str) -> None:
    possible: dict[int, set[tuple[int, int]]] = defaultdict(set)
    for missing in _patterns():
        possible[sum(slot[ARMS.index(arm)] for slot in missing)].add(_truth(missing))
    for unavailable, truths in possible.items():
        result = SHARED | {
            "schema": "rare_violation_upper.v1",
            "policy": {"file_sha256": SHA, "arm": arm},
            "counts": {
                "planned_opportunities": len(CASES), "unavailable_opportunities": unavailable,
            },
        }
        accepted = {row for row in _declarations() if _accepted([result], *row, grouped=False)}
        assert accepted == truths | {LOCKED}


@pytest.mark.parametrize(
    "missing, rate, accepted, refused",
    [
        pytest.param(
            (NONE, NONE, BOTH, NONE, NONE), None, [(4, 2), (3, 3), (2, 4)], [(3, 2), (4, 1)],
            id="known-label-result-alone",
        ),
        pytest.param(
            (BASELINE, BASELINE, NONE, NONE, NONE), (None, "baseline"),
            [(3, 2)], [(4, 2), (3, 3), (2, 4), (2, 3), (1, 4)], id="rate-of-the-baseline",
        ),
        pytest.param(
            (BASELINE, CANDIDATE, NONE, NONE, NONE), None, [(3, 2), (4, 2), (5, 0)], [(4, 1)],
            id="two-cases-of-one-cluster",
        ),
    ],
)
def test_named_missing_patterns(
    missing: Pattern,
    rate: Rate | None,
    accepted: list[tuple[int, int]],
    refused: list[tuple[int, int]],
) -> None:
    results = _results(missing, True, rate)
    assert [row for row in accepted if not _accepted(results, *row)] == []
    assert [row for row in refused if _accepted(results, *row)] == []
