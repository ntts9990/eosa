# Statistics design declarations v2

`statistics-select --input FILE --json` accepts either declaration version.
The v2 structure names the declared dependence (`independent`, `clustered` or
`unknown`). A clustered design supplies its grouping unit and positive cluster
count. `repeats` counts repeated readings of a case, and `clusters` counts
groups of cases. Optional `counts.strata` rows name the planned sizes of a
complete partition. The result identifies its versioned decision table and reads
no outcomes. Declaration timing and the assumptions in the declaration are
unverified.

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

Select a declared v2 design, record its results through `statistics-ledger`,
and pass the resulting `statistics_ledger.v3` back to the command for synthesis.
The grouped method is descriptive in that synthesis. Its percentile interval has
no established coverage for the design, and its result does not record the
change of each group. The finding is `undetermined` with
`GROUP_OUTCOMES_NOT_RECORDED`. A v1 declaration keeps the v1 decision
table and ledger route. The capability profiles for the v2 routes are listed by
`eosa capabilities --schema-version v2 --json`.
