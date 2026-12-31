# Checklist table projection

`eosa project-checklist --input TABLE.json --json` reads one
`checklist_table.v1` run-by-item matrix. Declare `planned_items` in advance,
in metric-index order. Each execution unit has a unique `unit_id` and each
item can appear once per unit. The caller supplies the producer format,
format version and claimed source hash. See the [synthetic example](../../fixtures/examples/statistics/checklist-table.json).

A missing planned cell becomes missing. An explicit null must name
`missing`, `error`, `abstained` or `not_applicable`. An observed Boolean
must have a null reason field set to null. The evidence projection preserves
false values and distinguishes unavailable states, with applicability carried
separately. Metrics remain unbound until their definitions are supplied. The
projector uses source claims and makes no verification or approval assertion.

Single-arm tables use null `pair_id`, `stage` and `split`. Two-arm tables
declare an existing stage/split combination and include exactly one unit per
arm per `pair_id`. Use an empty item list for a planned arm that did not report
any cells. Each paired case is one pair-by-item coordinate, with a stable
`pair_id:item_id` case ID. Multiple checklist items from the same pair belong
to one group. A declared `cluster_unit` and `cluster_id` can join multiple
pairs into a larger dependency group. Both arms must agree on the group.
Optional `stratum` and `label_source` fields on planned items declare a
complete partition when present. Known-good and known-bad source decisions
can be consumed by `statistics-judge` with an explicit label policy.

Select a standalone artifact with `--view paired`, `--view groups`,
`--view inventory`, or `--view evidence --unit-id ID`. When saving the paired
and groups files, redirect the `--json` output directly so the groups file
binds the exact paired input bytes including the newline. For example:

```sh
eosa project-checklist --input TABLE.json --view paired --json > PAIRED.json
eosa project-checklist --input TABLE.json --view groups --json > GROUPS.json
eosa statistics-bounds --input PAIRED.json --json > BOUNDS.json
```

The run inventory reports one all-items-true outcome per execution unit. Any
recorded false resolves that predicate to false. A unit with no false values
and at least one unavailable cell has an unavailable outcome. This uses the
planned raw checklist values, including for negative controls. The known-label
method interprets those controls separately under the declared label policy.

To bind the projection to statistics, use a
`statistics_selection_input.v2` binary declaration with paired case units,
clustered dependence, the projected cluster unit and counts, and the planned
stratum counts when applicable. Record the original checklist alongside
the result. Supply the same checklist when synthesizing the ledger:

```sh
eosa statistics-ledger --declaration DECLARATION.json --checklist TABLE.json \
  --result BOUNDS.json --json > LEDGER.json
eosa statistics-ledger --ledger LEDGER.json --checklist TABLE.json --json
```

The ledger verifies the raw checklist byte identity when replayed. It also
checks the projected paired input, selection and groups file identities against
the recorded results that consume those artifacts (`statistics-bounds` and
`statistics-judge`). Grouped `statistics-paired` and `statistics-rare` refuse
version 1 of the paired input with `VERSION_NOT_READ`; use version 2 of the
paired input (`goppi_eosa.paired_binary_common_input.v2`) for grouped
comparison or violation-rate measurements. The producer and its
reported decisions remain source claims. Python callers can use
`project_checklist` and `checklist_binding` in
`eosa.instrument.evidence.checklist_table`.
