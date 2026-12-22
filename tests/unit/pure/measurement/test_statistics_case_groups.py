from __future__ import annotations

from typing import Any

import pytest

from eosa.instrument.evidence.common_paired import parse_common_input
from eosa.instrument.evidence.statistics_case_groups import CaseGroupsError, bind_case_groups

IDENTITY = "sha256:" + "1" * 64


def paired_input() -> dict[str, Any]:
    return {
        "schema": "goppi_eosa.paired_binary_common_input.v1",
        "stage": "held_out",
        "split": "confirm",
        "primary_repeat_index": 0,
        "additional_repeat_slots_excluded": 0,
        "cases": [
            {
                "case_id": case_id,
                "baseline": {"status": "observed", "value": baseline},
                "candidate": {"status": "observed", "value": candidate},
            }
            for case_id, baseline, candidate in (("z", 0, 1), ("a", 0, 1), ("b", 1, 0))
        ],
    }


def groups_document() -> dict[str, Any]:
    return {
        "schema": "statistics_case_groups.v1",
        "input_identity": IDENTITY,
        "cluster_unit": "document",
        "clusters": [
            {"group_id": "β", "case_ids": ["b"]},
            {"group_id": "z", "case_ids": ["z", "a"]},
        ],
        "strata": [
            {"stratum": "known_good", "label_source": "reference_label", "case_ids": ["a", "z"]},
            {"stratum": "known_bad", "label_source": "injected_mutation", "case_ids": ["b"]},
        ],
    }


def test_case_groups_bind_and_canonicalize_both_partitions() -> None:
    groups = bind_case_groups(groups_document(), parse_common_input(paired_input()), IDENTITY)
    assert groups.input_identity == IDENTITY
    assert [(g.group_id, g.case_ids) for g in groups.clusters] == [("z", ("a", "z")), ("β", ("b",))]
    assert [(s.name, s.case_ids) for s in groups.strata] == [
        ("known_bad", ("b",)), ("known_good", ("a", "z")),
    ]


@pytest.mark.parametrize(
    ("partition", "replacement", "reason"),
    [
        ("clusters", ["a", "b"], "CASE_IN_MULTIPLE_CLUSTERS"),
        ("clusters", ["a"], "CASE_WITHOUT_CLUSTER"),
        ("clusters", ["x", "z"], "UNKNOWN_GROUP_CASE"),
        ("strata", ["z", "b"], "CASE_IN_MULTIPLE_STRATA"),
        ("strata", ["a"], "CASE_WITHOUT_STRATUM"),
        ("strata", ["a", "a"], "CASE_IN_MULTIPLE_STRATA"),
    ],
)
def test_partitions_reject_duplicate_missing_and_foreign_cases(
    partition: str, replacement: list[str], reason: str
) -> None:
    document = groups_document()
    index = 0 if partition == "strata" else -1
    document[partition][index]["case_ids"] = replacement
    with pytest.raises(CaseGroupsError, match=reason):
        bind_case_groups(document, parse_common_input(paired_input()), IDENTITY)


def test_different_input_identity_cannot_supply_groups() -> None:
    different_identity = "sha256:" + "0" * 64
    with pytest.raises(CaseGroupsError, match="INPUT_BINDING_MISMATCH"):
        bind_case_groups(groups_document(), parse_common_input(paired_input()), different_identity)
