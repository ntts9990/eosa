"""The versions of documents that goppi and eosa do not read, or read only for one use.

The rule is `docs/contract/COMPARISON_QUESTION_V1.md`, section "Versions". No command uses this
module yet: the present readers keep their versions until the new documents are ready.
"""

from __future__ import annotations

from typing import Final, Literal

type VersionCode = Literal[
    "VERSION_NOT_READ", "VERSION_ONLY_FOR_THE_GATE", "VERSIONS_NOT_FOR_EACH_OTHER"
]
type Action = Literal["read", "lock", "start", "continue", "calculate", "show"]

_POLICY_V1: Final = "Read the run with goppi 0.0.6. For a new test, write the new policy."
_RUN: Final = "Read the run with goppi 0.0.6."
_VIEW: Final = "Make the view again from the run."
_DECLARATION: Final = (
    "Read the test with the version that made it. For a new test, declare it with the new version."
)
_INPUT: Final = "Write the new version of the paired input."
# What to do with a document that no program reads any more.
NOT_READ: Final[dict[str, str]] = {
    "goppi.measurement_policy.v1": _POLICY_V1,
    "goppi.local_docker_cycle_plan.v1": _POLICY_V1,
    "goppi.local_docker_cycle_plan.v2": _POLICY_V1,
    "goppi.local_run_result.v1": _RUN,
    "goppi.local_run_result.v2": _RUN,
    "goppi.local_run_result.v3": _RUN,
    **{f"goppi.local_run_view.v{number}": _VIEW for number in range(1, 6)},
    "goppi.external_paired_plan.v1": _DECLARATION,
    "goppi.external_paired_plan.v2": _DECLARATION,
    "goppi.external_paired_submission.v1": _DECLARATION,
    "goppi.external_paired_submission.v2": _DECLARATION,
    "statistics_synthesis_policy.v3": "Write version 4.",
    "rare_violation_upper.v2": (
        "Make the input again with the new version, and run the command again."
    ),
    "paired_binary_cluster_result.v1": _INPUT,
    "paired_binary_cluster_result.v2": _INPUT,
    "paired_binary_cluster_report.v1": _INPUT,
    "paired_binary_cluster_report.v2": _INPUT,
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
        "`harm_margin` as decimal text and `missing_outcomes`."
    ),
}
# The version of the paired input that each policy of eosa with a comparison reads.
INPUT_OF_POLICY: Final[dict[str, str]] = {
    "statistics_synthesis_policy.v1": PAIRED_INPUT_V1,
    "statistics_synthesis_policy.v4": PAIRED_INPUT_V2,
}


class VersionRefusal(ValueError):
    """The contract refuses a document because of its version. The message says what to do."""

    def __init__(self, code: VersionCode, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code: VersionCode = code


def check_version(
    version: str,
    *,
    action: Action = "read",
    stated_for_the_gate: bool = False,
    input_of_the_ledger: str | None = None,
    groups: bool = False,
) -> None:
    """Refuse a document of another version. Call this before all other conditions.

    `stated_for_the_gate` is what the person says who locks a plan or starts a calculation. A
    saved result can be shown without it. `input_of_the_ledger` is for a policy of eosa, and
    `groups` is for a paired input.
    """
    if version in NOT_READ or (version == PAIRED_INPUT_V1 and groups):
        advice = NOT_READ.get(version, _INPUT)
        raise VersionRefusal("VERSION_NOT_READ", f"`{version}` is not read any more. {advice}")
    if version in FOR_THE_GATE and action != "show" and stated_for_the_gate is not True:
        raise VersionRefusal(
            "VERSION_ONLY_FOR_THE_GATE",
            f"`{version}` is the old rule. It is only for the gate of an agent that improves "
            f"itself. For each other test, {FOR_THE_GATE[version]}",
        )
    expected = INPUT_OF_POLICY.get(version)
    if input_of_the_ledger is not None and expected not in (None, input_of_the_ledger):
        raise VersionRefusal(
            "VERSIONS_NOT_FOR_EACH_OTHER",
            f"`{version}` reads only ledgers from `{expected}`, and this ledger is from "
            f"`{input_of_the_ledger}`.",
        )
