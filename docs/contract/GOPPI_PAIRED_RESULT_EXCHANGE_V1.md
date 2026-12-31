# Paired exchange of goppi with a result

This is the form of the record that goppi writes for a finished test of two versions, and that `eosa check-result` reads. The record has the outcome of each slot, the locked values, and the result that goppi calculated. Eosa calculates the result again from the outcomes and compares.

The rule for the result is in [Comparison question](COMPARISON_QUESTION_V1.md). This document says only where each value is written.

This form is for tests that goppi ran. An exchange of an external run has no result, and so has each earlier paired exchange.

## Files

The directory has these nine files and no other file:

| File | Schema name | Difference from paired exchange v2 |
| --- | --- | --- |
| `manifest.json` | `goppi.paired_run_exchange.manifest.v2` | New. This name is the name of the format. |
| `paired/rows.jsonl` | `goppi.paired_run_exchange.row.v3` | New reasons, and no scalar result |
| `paired/execution.json` | `goppi.paired_run_exchange.execution.v4` | New block `comparison`. No other field states a result. |
| `paired/schema.json` | None | New bytes |
| `paired/result.json` | `goppi.comparison_result.v1` | New |
| `paired/manifest.json` | `goppi.paired_run_exchange.manifest.v1` | None. It names the rows, the execution and the schema. |
| `trajectory/trajectory.json` | `goppi.paired_trajectory_exchange.document.v2` | None |
| `trajectory/schema.json` | `goppi.paired_trajectory_exchange.schema.v2` | None |
| `trajectory/manifest.json` | `goppi.paired_trajectory_exchange.manifest.v1` | None |

- Each JSON document is canonical JSON and one newline, as in the earlier exchanges.
- `paired/schema.json` has one form of bytes. It always permits the value `not_sent` for `thinking_level_source`.
- The execution has no `analysis_plan`.
- `trajectory/schema.json` describes the two directories in `topology.root`. The outer `manifest.json` is not in that list.

### The outer manifest

```json
{"files": [{"bytes": 230370, "path": "paired/rows.jsonl", "sha256": "sha256:..."}],
 "schema": "goppi.paired_run_exchange.manifest.v2",
 "status": "complete"}
```

- `files` always has the eight other files, in this order: `paired/rows.jsonl`, `paired/execution.json`, `paired/schema.json`, `paired/result.json`, `paired/manifest.json`, `trajectory/trajectory.json`, `trajectory/schema.json`, `trajectory/manifest.json`.
- Goppi writes this file last. A directory without it is not complete: export it again to a new place.
- Its SHA-256 is the one value that a caller keeps to name the full record.
- A later form with other files gets another `schema`. Eosa reads this name before it looks at the set of files.

## The rows

There is one row for each planned case of an evaluated stage, for each repeat and each arm. The order is stage, repeat, arm, case. The cases of a stage have the same order in each block.

| Value of the comparison question | From |
| --- | --- |
| Cases of an evaluated stage | `case_id` of the rows of the stage |
| Cases of a `closed` or `not_run` stage | Only their number: `planned_case_count` |
| Outcome of a slot, `observed` | `pass` if the value is `true`, `fail` if it is `false` |
| Outcome of a slot, `endpoint_failure` or `missing` | The `reason`, without a change |
| Repeat | `repeat_index` |
| `run` of a slot | `evidence_digest` |

- New reasons: `agent_build` for `endpoint_failure`. `unplanned_image` and `abstained` for `missing`.
- `evidence_digest` has one value for each stage, repeat and arm. All cases of that arm have the same value. So it is compared only between the two arms of one case.
- `repeat_run_id` is the same for the two arms, so it is not the `run`.
- The cases of `same_batch` can be the cases of `held_in`. `CASE_IN_TWO_STAGES` is only about `held_in` and `held_out`.
- A case that did not start has a row with the reason `not_started`. A row that is not there is an error of the record, and not a missing outcome.

## The block `comparison` of the execution

```json
{"error_per_direction": "0.05",
 "has_groups": false,
 "improvement_threshold": "0.05",
 "independence_declared": true,
 "margin": "0.2",
 "missing_outcomes": "count_against_candidate",
 "mixed_order_kept": true,
 "one_means": "pass",
 "question": "non_regression",
 "screen_requires": [],
 "stages": {"held_in": {"other_claims_passed": true, "screen_passed": true},
            "held_out": {"other_claims_passed": true}},
 "third_arm": false}
```

| Field | Meaning | When it is there |
| --- | --- | --- |
| `one_means`, `question`, `error_per_direction`, `improvement_threshold`, `missing_outcomes`, `independence_declared` | The locked values | Always |
| `margin` | The locked value | Only for `non_regression` |
| `minimum_pairs` | The locked value | Only for `improvement` |
| `screen_requires` | The calculated claims that the plan requires for `held_in` | Always, also if it is empty |
| `maximum_case_drop_rate` | The locked value | Only if `screen_requires` has `data_completeness` |
| `third_arm`, `has_groups` | If the plan has a third arm, or groups | Always. Goppi has no groups, so `has_groups` is `false`. |
| `mixed_order_kept` | See [below](#the-mixed-order) | Always. `null` if it is not known. |
| `stages.held_in.screen_passed` | The mark that decided if `held_out` starts | Only if the stage is `evaluated` |
| `stages.held_in.other_claims_passed`, `stages.held_out.other_claims_passed` | `false` after a critical failure in the stage | Only if the stage is `evaluated` |

- A field that is not needed is absent. Only `independence_declared` and `mixed_order_kept` can be `null`.
- A stage that was not evaluated has the value `{}` here. Its state is `execution_status` in `stages`.
- The schema checks only the types in this block. The refusals of the comparison question check the values.

### The stages

`stages` has `same_batch`, `held_in` and `held_out`, in this order. `classification`, `cycle_status` and `decision_digest` of the earlier exchanges are not there: they come from another rule, and the result is only in `paired/result.json`.

- After a stage that is `closed`, each later stage is `not_run`.
- Each `evaluated` stage has `primary_inference_repeat_index` `0`.
- In a `closed` stage, `stop_reason` determines `reason_code`. The pairs are
  `partial` → `partial_stage`, `budget` → `budget_stop`, and `hard_failure` → `hard_failure`.
- After a stage that is `not_run`, each later stage is `not_run`.
- If `held_in` is `evaluated` and its `screen_passed` is `true`, `held_out` is `evaluated` or `closed`. A `held_out` that went above its budget, or whose preparation failed, is `closed`, and `stop_reason` has the cause.

| `not_run_reason` | When |
| --- | --- |
| `earlier_stage_not_passed` | An earlier stage was evaluated and did not pass, and no stage was closed |
| `earlier_stage_partial_stop`, `earlier_stage_budget_stop`, `earlier_stage_hard_failure` | An earlier stage was closed with the `stop_reason` `partial`, `budget` or `hard_failure` |

### The mixed order

Goppi calculates `mixed_order_kept` from repeat 0 of the evaluated `held_in` and `held_out`. It puts the sessions in the sealed order and reads their start times.

| Value | When |
| --- | --- |
| `true` | Each start time is later than the one before it |
| `false` | A start time is earlier than the one before it |
| `null` | Two times are equal, no stage was evaluated, or a slot has no start time and its outcome is not a blank |

A slot without a start time is skipped if its outcome is a blank.

- If neither `held_in` nor `held_out` was evaluated, eosa checks that the value is `null`, even if `same_batch` was evaluated.
- **Eosa cannot calculate the order of sessions.** The record has no start times. Eosa reads the value that goppi recorded, and its text for a person says so.
- A run that was continued keeps its first times. The value is `true` also if there are hours between the two sessions of a pair.

## `paired/result.json`

It has the values that the function of goppi gives, with a schema name and the version of goppi.

| Field | Value |
| --- | --- |
| `schema` | `goppi.comparison_result.v1` |
| `producer` | `{"name": "goppi", "version": "<export version>"}`; `version` is the exporting goppi version and must equal `paired/execution.json` `export_build.package_version` |
| `comparison_rule` | `goppi_eosa.comparison_question.v1` |
| `question` | The question of `comparison` |
| `result`, `reason`, `stage` | As in the result table of the question |
| `screen_passed` | The screen of `held_in`, or `null` if the stage was not evaluated |
| `other_claims_passed` | `held_in` and `held_out`, each `null` if the stage was not evaluated |
| `notices` | The names of the notices, in the order of the contract |
| `counts` | The counts of the stage of the result, or `null` if it was not evaluated |
| `other_stage_counts` | The counts of the other stage, or `null` if it was not evaluated |

The counts of a stage have these fields:

- `stage`, `planned_cases`, `rule` and `units`.
- `readings`: for each of the five readings, the number of `improved` and of `worsened` cases.
- `slots`: for each arm, the number of `failed` slots, the number of slots for each reason in `stopped`, also if it is zero, and the number for each reason in `blanks`, only if it is not zero.
- `other_repeat_outcomes`: the number of rows of the other repeats. They have no effect on the result.

The conclusion is not in this file. It depends on the check of eosa.

The text from `eosa check-result` follows the comparison question's
[order below the conclusion](COMPARISON_QUESTION_V1.md#text-below-the-conclusion).
It shows what was required, the stops and blanks of each evaluated comparison stage,
the locked settings, and any notices. A stage with outcomes beyond repeat 0 also shows
how many of those outcomes were excluded from the calculation. If the reference hash was
omitted, the text says how to supply it from a separately kept SHA-256 of the outer manifest.
If the check passed, the text also gives the one runner of `source.runner_declaration`, which goppi
declared for both versions, and it says that the record does not show which model answered or which
settings it used. If that runner calls no model, the text says only this.

## Limits

| Limit | Value |
| --- | --- |
| Rows | 10,000 |
| `paired/rows.jsonl`, and the files of `paired/` together | 64 MiB |
| `trajectory/trajectory.json`, and the files of `trajectory/` together | 64 MiB |
| Each `execution.json`, `result.json` and `schema.json` | 1 MiB |
| Each `manifest.json` | 64 KiB |
| One text value in `paired/rows.jsonl` or `trajectory/trajectory.json` | 4 KiB |
| Planned cases of one stage | 10,000 |

## What eosa cannot see in this record

- If `mixed_order_kept` is true.
- If `other_claims_passed` agrees with the run.
- If the locked values are those of the plan.
- The names of the cases of a stage that did not run. So eosa cannot see if one of them is also a case of `held_in`.
- If the run happened. A record that was written again as a whole, with outcomes, counts and hashes that agree, has no difference. The caller must keep the SHA-256 of the outer manifest.

## Schemas and samples

[`goppi-paired-result-exchange-v1`](../../fixtures/conformance/goppi-paired-result-exchange-v1) has synthetic data:

| Path | Content |
| --- | --- |
| `schema.json` | The bytes of `paired/schema.json` |
| `manifest.schema.json` | The schema of the outer manifest |
| `examples/stages-not-worse-equal` | `not_worse` |
| `examples/stages-better-met` | `better` |
| `examples/stages-better-held-out-closed` | `held_in` passed its screen, and `held_out` was closed by its budget |
| `examples/stages-not-worse-held-in-worse-held-out-not-run` | `worse` in `held_in`, so `held_out` did not run |

`tests/_question_exchanges.py` writes these files from the samples of the comparison question with the same names. The results come from a script that does not import eosa.
