# Statistics method selection v1

Status: implemented in `eosa statistics-select`.
Contracts: `statistics_selection_input.v1` (input) and `statistics_selection.v1` (result).

The selection step chooses statistics methods before any result exists.
It reads the shape of the data and the analysis goals. It does not read outcome values.
A method that eosa does not select stays in the result with its refusal codes.

## Why the selection reads no result values

If a person or an agent sees the results first, they can choose the method that gives the wanted conclusion.
The declaration therefore holds shape information only.
eosa refuses a declaration that contains result values.

## Run the selection

```sh
eosa statistics-select \
  --input fixtures/examples/statistics/selection-input.json --json
```

The result names the methods to run and the command for each method.
Run each selected command on its own input.
The selection result is not a statistical result. It gives no approval.

## Input declaration

The schema is closed. eosa refuses an unknown field.

| Field | Keys | Meaning |
| --- | --- | --- |
| `goals` | one or more goal names, no duplicates | The analysis questions. |
| `measurement` | `kind`, `levels` | `kind` is `binary`, `ordinal`, `continuous`, or `cost_time`. `levels` is an integer from 2 to 100 for `ordinal`, else `null`. |
| `structure` | `arms`, `pairing`, `unit_of_analysis`, `independent_units`, `planned_inventory` | Number of arms (1 to 64). `paired_by_case` or `unpaired`. `case` (repeat 0 of each case) or `repeat`. The independence declaration. Whether a planned case list exists. |
| `counts` | `planned_cases`, `complete_cases`, `unavailable_slots`, `runs`, `judges`, `dimensions`, `agent_configs` | Sample counts. A complete case has all arms observed. Before the run, state `complete_cases` equal to `planned_cases` and `unavailable_slots` 0. |

The goal names are `compare_versions`, `violation_rate`, `judge_reliability`, `dimension_structure`,
`case_difficulty`, `adjusted_effect`, `judge_validity`, and `review_routing`.

eosa does these checks before the selection. Each failed check is an input error (exit 2).
The error code is `INVALID_INPUT`, except where the table gives a different code.

| Reason | Condition |
| --- | --- |
| `DECLARATION_TOO_LARGE` | The document has more than 4096 JSON values. The error code is `INPUT_LIMIT_EXCEEDED`. |
| `RESULT_VALUES_NOT_ALLOWED` | A key at any depth names a result value, for example `cases`, `rows`, `outcome`, `value`, `score`, `effect`, `interval`, or `p_value`. eosa does this check before the schema check. |
| `SCHEMA_VALIDATION_FAILED` | The document does not meet `statistics_selection_input.v1`. |
| `INVALID_DECLARATION` | A value meets the schema but does not have the exact type. For example, JSON Schema accepts `1.0` as an integer, but eosa requires an integer without a fraction part. |
| `COMPLETE_CASES_EXCEED_PLANNED` | `complete_cases` is more than `planned_cases`. |
| `UNAVAILABLE_SLOTS_INCONSISTENT` | `unavailable_slots` is less than the incomplete cases, or more than the incomplete cases times `arms`. |
| `ORDINAL_LEVELS_INCONSISTENT` | `levels` is missing for `ordinal`, or present for another kind. |
| `PAIRING_REQUIRES_TWO_ARMS` | `pairing` is `paired_by_case` and `arms` is 1. |

eosa does not compare the declaration with the data in this step.
The result lists this limit as `declaration_not_verified_against_data`.

## Decision table

The table registers only methods that eosa has now.
The table identity is `eosa.statistics_decision_table.v1`.
The result also gives the table digest. A change to a rule, check, code, or next action changes the digest.

| Rule | Goal | Command | Checks |
| --- | --- | --- | --- |
| `compare_versions.paired_common.v1` | `compare_versions` | `statistics-paired` | binary, two paired arms, planned inventory, case unit, independent units, two or more complete pairs |
| `compare_versions.missingness_bounds.v1` | `compare_versions` | `statistics-bounds` | binary, two paired arms, planned inventory, case unit |
| `violation_rate.rare_upper.v1` | `violation_rate` | `statistics-rare` | binary, two paired arms, planned inventory, case unit, independent units |
| `judge_reliability.case_repeat_gtheory.v1` | `judge_reliability` | `statistics-ledger` (option `--case-repeat`) | binary or continuous score, planned inventory, independent units, two or more runs, 12 or more planned cases |

The rare-violation command reads the same paired input as the other two commands.
Thus its rule also needs two paired arms.
The case-by-repeat rule reads a separate score table for one arm. Thus it does not need two paired arms or the case unit.
It needs a balanced table. The declaration cannot state this, so the command refuses an unbalanced table with `UNBALANCED_DESIGN`.

| Check | Refusal code | Next action |
| --- | --- | --- |
| binary | `MEASUREMENT_TYPE_MISMATCH` | `REVIEW_WITHOUT_REGISTERED_METHOD` |
| two paired arms (`arms` is 2 and `pairing` is `paired_by_case`) | `DESIGN_MISMATCH` | `REVIEW_WITHOUT_REGISTERED_METHOD` |
| planned inventory | `NO_PLANNED_INVENTORY` | `DECLARE_PLANNED_CASE_INVENTORY` |
| case unit | `UNIT_OF_ANALYSIS_MISMATCH` | `USE_CASE_PRIMARY_REPEAT_UNIT` |
| independent units | `NOT_INDEPENDENT_UNITS` | `REVIEW_UNIT_INDEPENDENCE` |
| two or more complete pairs | `INSUFFICIENT_PAIRS` | `COLLECT_MORE_COMPLETE_PAIRS` |
| binary or continuous score | `MEASUREMENT_TYPE_MISMATCH` | `REVIEW_WITHOUT_REGISTERED_METHOD` |
| two or more runs (`runs` is 2 or more) | `INSUFFICIENT_RUNS` | `COLLECT_MORE_RUNS` |
| 12 or more planned cases | `INSUFFICIENT_CASES` | `COLLECT_MORE_CASES` |

A refused method lists every failed check in table order.
A goal with no registered rule gets `goal_refusal: NO_REGISTERED_METHOD` and next action `REVIEW_WITHOUT_REGISTERED_METHOD`.
If one or more methods are selected, the first next action is `RUN_SELECTED_METHODS`.

## Result

The result keeps goals in table order, not in input order.
The same input bytes give the same output bytes.
The result always has `result_values_read: false`, `human_review: required`,
`merge_authorized: false`, and `execution_authorized: false`.

## What the declared number of cases can show

The output of `statistics-select` has a preview for two goals. The preview reads the declaration only.
It is information. It does not change the selected methods, it does not refuse a small test, and it does not say that a test is large enough.

### `no_change_preview` in the goal `compare_versions`

The preview runs the [paired decision rule](PAIRED_DECISION_V1.md) of the synthesis for the declared units, with no change in any unit.

| Field | Meaning |
| --- | --- |
| `state`, `reason` | `available` with the reason `null`, or `unavailable` with a reason. `rule_only` is for [groups](STATISTICS_DESIGN_V2.md#preview-for-groups). |
| `unit`, `independent_units` | `case` or `group`, and the number of independent units. |
| `smallest_unit_cases`, `largest_unit_cases` | The number of cases in the smallest and in the largest unit of the calculation. |
| `error_per_direction` | The error of the decision rule. The value is always `0.025`. |
| `largest_possible_regression` | The largest regression that stays possible if no pair changes (only when outcome value 1 means correct, `one_means` is `"pass"`). It is a share: `0.52` is 52 percentage points. If you register this value as `harm_margin` and no pair changes, the rule gives `at_or_above`. |
| `minimum_unchanged_units` | The smallest number of units for the margins 0, 0.05, 0.1, 0.2, and 0.3 if no pair changes. For a margin of 0 the number is `null`, because no number of unchanged pairs is enough. |
| `limitations` | Limits for a declaration with groups. See [design declarations v2](STATISTICS_DESIGN_V2.md#preview-for-groups). |

`largest_possible_regression` has two significant digits and is always rounded up. Thus it is never smaller than the limit of the rule.
For example, the limit for 12 pairs is 30.63 percentage points, and the preview shows 31.
The statement needs all outcomes. If one outcome is missing after the run, the synthesis gives no finding. Do not change the declaration then: the ledger shows the declared and the [counted outcomes](STATISTICS_LEDGER_V1.md#counted-outcomes).
If pairs change from pass to fail, the limit is larger and a margin needs more pairs. For example, a margin of 0.05 needs 86 unchanged pairs, but 126 pairs if one pair changes from pass to fail and no pair changes from fail to pass.
The value 1 means that a regression of each possible size stays possible.
The limit is not a recommended margin. The margin is the loss that you accept, and you choose it before the run without this number.

| Reason | Condition |
| --- | --- |
| `method_not_selected` | The measurement, the arms, the inventory, or the unit of analysis does not fit the paired method. |
| `independence_not_declared` | `independent_units` is false. The number of independent units is then unknown. |
| `dependence_unknown` | A v2 declaration has the dependence `unknown`. |
| `incomplete_cases_declared` | `complete_cases` is less than `planned_cases`. The synthesis gives no finding for an incomplete comparison. |
| `too_few_complete_pairs` | The declaration has one pair. The paired method needs two. |
| `too_many_pairs` | The declaration has more than 7812 pairs. The [common policy](STATISTICS_COMMON_POLICY_V1.md) limits the work of the paired method, so the method cannot calculate them and the synthesis gives no finding. |

For the last three reasons, `minimum_unchanged_units` keeps its numbers. For the first three reasons, the preview has no number.

This command does not read a margin or `one_means`. For a new test where outcome value 1 means correct (`one_means` is `"pass"`), register the margin before the run as `compare_versions.harm_margin` (decimal text) in `statistics_synthesis_policy.v4` with version 2 of the paired input. If 1 means a bad event (`one_means` is `"bad_event"`), eosa refuses `harm_margin`; use `violation_rate.max_violations` with `"violation_value": 1` in `statistics-rare` instead. `statistics_synthesis_policy.v1` is refused unless `--for-self-improvement-gate` is passed for the self-improvement gate. `statistics-ledger --policy` reads that policy file.

### `zero_count_preview` in the goal `violation_rate`

If one version has no violation in all its cases, `largest_possible_rate` is the violation rate that stays possible.
It is the one-sided exact upper limit that `statistics-rare` calculates, at the confidence `0.95`, also rounded up to two significant digits.
`statistics-rare` uses the confidence of its own policy. If that confidence is different, its limit is different.
The preview needs independent cases, complete cases, and no strata. If not, `reason` says why there is no number.
The value `groups_or_strata_declared` means that the policy of `statistics-rare` selects the population.
The synthesis compares the number of violations with `max_violations`. It does not use this rate.

`limit_cannot_be_exceeded_from` is the number of planned cases. A `max_violations` of this number or more tests nothing, because the planned cases cannot have more violations.
The finding after the run is then `undetermined` with `LIMIT_CANNOT_BE_EXCEEDED`. For one planned case, only the limit 0 can be exceeded.
The number is also there for incomplete cases and for groups or strata, because the synthesis counts all planned cases. If the policy of `statistics-rare` selects one stratum, the synthesis gives no finding for the limit.
The number is `null` if the method is not selected or the cases are not declared as independent. This command does not read `max_violations`, so compare the two numbers before the run.

### The ledger does not record a preview

A ledger keeps the selection without the previews. Thus, a ledger or a selection file without previews stays valid.
`render-report` accepts a selection file without previews, or with the previews of the recorded declaration. It refuses other preview values with `REPORT_SELECTION_MISMATCH`.

## Limits of the result

The result has these limits:

- `declaration_not_verified_against_data`: eosa did not compare the counts with the data.
- `selection_reads_no_result_values`: the selection used shape information only.
- `registered_methods_only`: methods that eosa does not have are not candidates.
- `no_approval_authority`: the selection does not approve a change.
