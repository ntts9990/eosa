"""The versions of documents that goppi and eosa do not read, or read only for one use.

The rule is `docs/contract/COMPARISON_QUESTION_V1.md`, section "Versions".
"""

from __future__ import annotations

from collections.abc import Collection
from typing import Final, Literal

type VersionCode = Literal[
    "VERSION_NOT_READ", "VERSION_ONLY_FOR_THE_GATE", "VERSIONS_NOT_FOR_EACH_OTHER"
]
type Action = Literal["read", "lock", "start", "continue", "calculate", "show"]

_POLICY_V1: Final = "Read the run with goppi 0.0.6. For a new test, write the new policy."
_RUN: Final = "Read the run with goppi 0.0.6."
_VIEW: Final = "Make the view again from the run."
_INPUT: Final = "Write the new version of the paired input."
_REMAKE_FROM_V2: Final = "Write the paired input with version 2, and run the command again."
# Retired versions from `COMPARISON_QUESTION_V1.md` that are actively refused now.
NOT_READ_ENFORCED: Final[dict[str, str]] = {
    "goppi.measurement_policy.v1": _POLICY_V1,
    "goppi.local_docker_cycle_plan.v1": _POLICY_V1,
    "goppi.local_docker_cycle_plan.v2": _POLICY_V1,
    "goppi.local_run_result.v1": _RUN,
    "goppi.local_run_result.v2": _RUN,
    "goppi.local_run_result.v3": _RUN,
    **{f"goppi.local_run_view.v{number}": _VIEW for number in range(1, 6)},
    "statistics_synthesis_policy.v3": "Write version 4.",
}
# Grouped v1 versions listed as retired in `COMPARISON_QUESTION_V1.md`, but still emitted and
# read by eosa CLI because `project-checklist` (`checklist_table.v1`) still projects to
# `goppi_eosa.paired_binary_common_input.v1` with `statistics_case_groups.v1`.
DEFERRED_NOT_READ: Final[dict[str, str]] = {
    "rare_violation_upper.v2": (
        "Make the input again with the new version, and run the command again."
    ),
    "paired_binary_cluster_result.v1": _INPUT,
    "paired_binary_cluster_result.v2": _INPUT,
    "paired_binary_cluster_report.v1": _INPUT,
    "paired_binary_cluster_report.v2": _INPUT,
}
# Full retired-version table of `COMPARISON_QUESTION_V1.md`.
NOT_READ: Final[dict[str, str]] = {**NOT_READ_ENFORCED, **DEFERRED_NOT_READ}
# Unreleased draft versions removed before any release; every CLI reader refuses them with
# `VERSION_NOT_READ`.
REMOVED_UNRELEASED: Final[dict[str, str]] = {
    "rare_violation_upper.v3": _REMAKE_FROM_V2,
    "rare_violation_upper.v4": _REMAKE_FROM_V2,
    "statistics_ledger.v8": (
        "Write the paired input with version 2, run the commands again, and make the ledger again."
    ),
    "statistics_synthesis.v6": (
        "Make the synthesis again from a version 9 ledger with version 4 of the policy."
    ),
}
PAIRED_INPUT_V1: Final = "goppi_eosa.paired_binary_common_input.v1"
PAIRED_INPUT_V2: Final = "goppi_eosa.paired_binary_common_input.v2"
# The two policies that are only for the gate of an agent that improves itself, and what to
# write for each other test.
FOR_THE_GATE: Final[dict[str, str]] = {
    "goppi.measurement_policy.v2": (
        "write the new policy version, and add `one_means`, `question` and "
        '`improvement_threshold`. For "did it not get worse?" also add `margin`.'
    ),
    "statistics_synthesis_policy.v1": (
        "write `statistics_synthesis_policy.v4` with `one_means` and, for a comparison, "
        "`harm_margin` as decimal text and `missing_outcomes`. Make the paired input and the "
        "ledger again too, because version 4 refuses a ledger from version 1 of the paired input."
    ),
}
# The version of the paired input that each policy of eosa with a comparison reads.
INPUT_OF_POLICY: Final[dict[str, str]] = {
    "statistics_synthesis_policy.v1": PAIRED_INPUT_V1,
    "statistics_synthesis_policy.v4": PAIRED_INPUT_V2,
}
# These documents are read. Goppi shows only counts for the tests of the first four, and eosa
# only describes the difference in the next two.
READ: Final = frozenset(
    {
        "goppi.external_paired_plan.v1",
        "goppi.external_paired_plan.v2",
        "goppi.external_paired_submission.v1",
        "goppi.external_paired_submission.v2",
        "eosa.statistics_paired_external_report.v1",
        "eosa.statistics_paired_external_ledger.v1",
        "statistics_synthesis_policy.v2",
        *FOR_THE_GATE,
        *INPUT_OF_POLICY,
        *INPUT_OF_POLICY.values(),
    }
)


class VersionRefusal(ValueError):
    """The contract refuses a document because of its version. The message says what to do."""

    def __init__(self, code: VersionCode, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code: VersionCode = code


def _require_version(
    version: object, accepted: Collection[str], retired: dict[str, str]
) -> str:
    if not isinstance(version, str) or version not in accepted:
        advice = retired.get(version) if isinstance(version, str) else None
        raise VersionRefusal(
            "VERSION_NOT_READ",
            f"`{version}` is not read any more. {advice}"
            if advice
            else "`schema` is not a known version. Use the program that wrote the document.",
        )
    return version


def check_removed_version(version: object) -> None:
    """Refuse an unreleased draft version with `VERSION_NOT_READ` before format checks."""
    if isinstance(version, str) and version in REMOVED_UNRELEASED:
        raise VersionRefusal(
            "VERSION_NOT_READ",
            f"`{version}` is not read any more. {REMOVED_UNRELEASED[version]}",
        )


def known_version(version: object, accepted: Collection[str]) -> str:
    """Require a version from the document family expected by a CLI reader.

    Only actively retired versions (`NOT_READ_ENFORCED` and `REMOVED_UNRELEASED`) are described
    as no longer read; deferred grouped v1 versions stay active while `checklist_table.v1` uses
    them.
    """
    return _require_version(version, accepted, {**NOT_READ_ENFORCED, **REMOVED_UNRELEASED})


def check_version(
    version: object,
    *,
    action: Action = "read",
    stated_for_the_gate: bool = False,
    lock_stated_for_the_gate: bool = False,
    input_of_the_ledger: object = None,
    groups: bool | None = None,
) -> None:
    """Refuse a document of another version. Call this before all other conditions.

    A value that the document does not have is null. `stated_for_the_gate` is what the person
    says who locks a plan or starts a calculation. `lock_stated_for_the_gate` says if an existing
    lock of `goppi.measurement_policy.v2` records that the test is for the gate; starting or
    continuing without it is refused even when the command names the gate. A saved result can be
    shown without it. `input_of_the_ledger` is for a calculation with a policy of eosa. `groups`
    is for version 1 of the paired input, which is read only if it says that it has no groups.
    """
    version = _require_version(version, READ, {**NOT_READ, **REMOVED_UNRELEASED})
    if version == PAIRED_INPUT_V1 and groups is not False:
        raise VersionRefusal(
            "VERSION_NOT_READ", f"`{version}` with groups is not read any more. {_INPUT}"
        )
    if version in FOR_THE_GATE and action != "show":
        if stated_for_the_gate is not True:
            raise VersionRefusal(
                "VERSION_ONLY_FOR_THE_GATE",
                f"`{version}` is the old rule. It is only for the gate of an agent that improves "
                f"itself. For each other test, {FOR_THE_GATE[version]}",
            )
        if (
            version == "goppi.measurement_policy.v2"
            and action in ("start", "continue")
            and lock_stated_for_the_gate is not True
        ):
            raise VersionRefusal(
                "VERSION_ONLY_FOR_THE_GATE",
                f"`{version}` cannot be started or continued because its lock does not say what "
                "the test is for. Finish it with the version that started it, or start a new test.",
            )
    if action == "calculate":
        check_policy_input(version, input_of_the_ledger)


def check_policy_input(version: str, input_of_the_ledger: object) -> None:
    """Match a policy already admitted for its purpose to one ledger."""
    expected = INPUT_OF_POLICY.get(version)
    if expected is not None and input_of_the_ledger != expected:
        # Unknown values are from an untrusted file and must not appear in a CLI diagnostic.
        given = input_of_the_ledger if input_of_the_ledger in INPUT_OF_POLICY.values() else None
        detail = (
            f"and this ledger is from `{given}`."
            if given is not None
            else "and this ledger does not record that paired input."
        )
        raise VersionRefusal(
            "VERSIONS_NOT_FOR_EACH_OTHER",
            f"`{version}` reads only ledgers from `{expected}`, {detail}",
        )
