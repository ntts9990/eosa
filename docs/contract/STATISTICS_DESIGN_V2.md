# Statistics design declarations v2

`statistics-select --input FILE --json` accepts either declaration version.
The v2 structure names the declared dependence (`independent`, `clustered` or
`unknown`). A clustered design supplies its grouping unit and positive cluster
count. `repeats` counts repeated readings of a case, and `clusters` counts
groups of cases. Optional `counts.strata` rows name the planned sizes of a
complete partition. The result identifies its versioned decision table and reads
no outcomes. Declaration timing and the assumptions in the declaration are
unverified.

## Preview for groups

The selection has the
[previews of the v1 result](STATISTICS_SELECTION_V1.md#what-the-declared-number-of-cases-can-show).
For a clustered design, the unit of `no_change_preview` is the group, not the pair.
The `state` is `rule_only`, not `available`, because the synthesis gives no finding.

- `group_sizes_assumed_as_equal_as_possible`: the declaration gives the number of
  cases and groups, but not the size of each group. The calculation uses sizes that
  differ by one case at most. If a real group is larger than `largest_unit_cases`,
  the limit can be larger and a margin needs more groups. A single group, or groups
  of one case, need no assumption. `minimum_unchanged_units` keeps the same ratio
  between the largest and the mean size.
- `grouped_result_gives_no_finding`: the numbers show what the decision rule can give
  for groups. The synthesis does not apply the rule to a grouped result, because the
  result does not record the change of each group.

If the dependence is `unknown`, the preview has no number. A v3 declaration (cost and
time) has no preview.

## Grouped measurement

Run `statistics-paired --input INPUT --groups GROUPS --policy POLICY --json`
for the grouped paired report. The groups file binds to the selected input
identity. Its raw byte identity and the policy's raw byte identity are recorded
alongside the result. An exchange selection can also supply the common input,
with its normal exchange identity scope.

Generate reproducible cluster-wide rows with
`statistics-paired --input INPUT --groups GROUPS --make-policy --seed-hex HEX --json`.
`--seed-from-declaration FILE` uses the bytes of a clustered v2 declaration
whose group shape matches the supplied input and sidecar. Policy assumptions
default to unasserted. State them explicitly where the design supports them.
The seed and declaration binding do not establish registration timing.

Grouped comparison and grouped violation-rate commands require version 2 of the
paired input (`goppi_eosa.paired_binary_common_input.v2`) and write
`paired_binary_cluster_report.v3` and `rare_violation_upper.v6`. Earlier grouped
version 1 inputs and results (`paired_binary_cluster_report.v1`/`.v2`,
`rare_violation_upper.v2`) are not read any more (`VERSION_NOT_READ`).

Select a declared v2 design, record its v2-input results through
`statistics-ledger` to get `statistics_ledger.v9`, and pass that ledger with
`statistics_synthesis_policy.v4` for synthesis (`statistics_synthesis.v7`).
See [the comparison question](COMPARISON_QUESTION_V1.md#versions) and
[blanks and the limit](STATISTICS_BLANKS_V1.md). A v2 declaration with only
known-label judge or missingness-bounds results from version 1 input still uses
`statistics_ledger.v3` (or `v5` with `--checklist`). A v1 declaration keeps the
v1 decision table and ledger route. The capability profiles for the v2 routes
are listed by `eosa capabilities --schema-version v2 --json`.
