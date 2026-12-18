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
| `counts` | `planned_cases`, `complete_cases`, `unavailable_slots`, `runs`, `judges`, `dimensions`, `agent_configs` | Sample counts. A complete case has all arms observed. |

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

The result has these limits:

- `declaration_not_verified_against_data`: eosa did not compare the counts with the data.
- `selection_reads_no_result_values`: the selection used shape information only.
- `registered_methods_only`: methods that eosa does not have are not candidates.
- `no_approval_authority`: the selection does not approve a change.
