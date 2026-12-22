# Comparison claim review v1

Status: implemented in `eosa review-claim`.
Contracts: `comparison_claim.v1` (input) and `comparison_claim_review.v1` (result).

This command reviews one claim that compares two agent settings, for example "a team of agents is better than one agent".
A person writes down how the comparison was made. eosa reads that record and flags each weak point.
The command reads one local file. It uses no model, no network, and no credentials.

## What the result means

- The operator declares every input value. eosa does not verify them.
- No flag does not mean that the claim is true.
- The report has no score and no pass. It does not approve a change. A person makes the decision.
- `claim_state` is `unconfirmed` when a setting ran once or its run count is not reported. Otherwise it is `not_assessed`. No value says that a claim is confirmed.

## Run the review

```sh
eosa review-claim --input fixtures/examples/claims/weak-claim.json --json
```

[weak-claim.json](../../fixtures/examples/claims/weak-claim.json) breaks all four rules.
[controlled-claim.json](../../fixtures/examples/claims/controlled-claim.json) breaks none. Both files are synthetic.

Exit 0 means that eosa made a report, with or without flags.
Exit 2 is a refusal. eosa then writes one `evidence_error.v2` object to stderr and no report.

`capabilities.v1` has no room for more commands. Use `eosa capabilities --schema-version v2 --json` to find this command.

## Input

The input states facts, not judgments. The schema is closed, and eosa refuses an unknown field.
Each field is required. If a value is not known, write `"not_reported"`.
Each `not_reported` attribute, count, cost, time, and task selection field gives a flag or is part of one. eosa never reads it as good.

eosa refuses an attribute value that has no letter and no digit, for example `-`. It also refuses common words for an unknown value, for example `unknown`, `n/a`, and `not measured`, and a few words in Korean, Japanese, Chinese, German, French, and Spanish.
eosa refuses the same words as a cost unit, and also the units `not_reported` and `none`.
This word list is limited. eosa reads any other word as a real value, so two equal texts that mean "unknown" in other words can pass without a flag.
The rules do not read `claim.statement` or `settings[].label`. eosa does not check if they are useful or different.

One record compares two settings. For more settings, write one record for each pair.

| Field | Value |
| --- | --- |
| `claim.statement` | The claim, text of 1 to 1024 characters. The report does not repeat it. |
| `claim.attribute` | The name of the attribute that the claim is about. |
| `settings[].label` | A name for the reader of the input, text of 1 to 128 characters. The report does not repeat it. |
| `settings[].attributes` | How the setting ran. Each value is text of 1 to 256 characters, a number, or a Boolean. |
| `settings[].independent_runs` | The number of complete, separate executions of the setting. Repeated grading of one output is not a run. |
| `settings[].tasks_per_run` | The number of tasks in one run. |
| `settings[].gradings_per_output` | How many times each output was graded. |
| `settings[].cost_per_run` | `{"amount": 4.5, "unit": "usd"}`. Zero is a value. A unit has 1 to 32 characters: a lowercase letter, then lowercase letters, digits, or `_`. |
| `settings[].seconds_per_run` | The time of one run. Zero is a value. |
| `task_selection.method` | `hardest_by_results`, `other_by_results`, `random`, `fixed_before_any_run`, or `not_reported`. |
| `task_selection.results_from` | `compared_setting`, `other_system`, `no_results`, or `not_reported`. |

These attributes are required in both settings: `suite`, `prompt_version`, `model`, `gen_params`, and `stop_method`.
eosa refuses a record that omits one of them. The first four names are the vocabulary of the controlled-comparison check. That check does not see a stop method.
Add other attributes that can change the result, for example `agent_count`, `tool_access`, or `evaluator`. A setting has at most 32 attributes.
An attribute name has 1 to 64 characters: a lowercase letter, then lowercase letters, digits, `_`, or `.`.

If you know the method but not if earlier results limited the selection, write the method and `"results_from": "not_reported"`.
If a random sample comes from a set that was selected on results, write the selection on results.
If the results come from a compared setting and from another system, write `compared_setting`.

The report repeats a recorded value when a flag is about it. Do not put private names in attribute values, attribute names, or cost units.

Each text needs one or more visible characters. eosa refuses these characters in a text: control characters, line separators, soft hyphens (U+00AD), zero-width spaces (U+200B, U+FEFF), bidirectional format characters (U+061C, U+200E, U+200F, U+202A to U+202E), U+2060 to U+206F, U+FFF9 to U+FFFB, and tag characters (U+E0000 to U+E007F).
eosa accepts U+200C and U+200D in visible text, because some languages need them.

## Rules

| Rule | Code | Condition |
| --- | --- | --- |
| `claim.single_run.v1` | `SINGLE_RUN` | A setting has one independent run. |
| | `RUN_COUNT_NOT_REPORTED` | The run count is not reported. |
| | `REPEATED_GRADING_IS_NOT_A_RUN` | Each output was graded more than once, and the setting has one run or a run count that is not reported. |
| | `GRADING_COUNT_NOT_REPORTED` | The grading count is not reported. |
| | `SINGLE_TASK` | A setting ran on one task. |
| | `TASK_COUNT_NOT_REPORTED` | The task count is not reported. |
| `claim.extra_difference.v1` | `EXTRA_DIFFERENCE` | An attribute that the claim is not about differs, or the task count or the grading count differs. Each difference has its own flag. |
| | `ATTRIBUTE_NOT_REPORTED` | An attribute is not reported for a setting. Two settings that do not report a value are not equal. |
| | `ATTRIBUTE_LISTED_ONCE` | Only one setting lists the attribute. It counts as not reported for the other setting. |
| | `CLAIMED_ATTRIBUTE_SAME` | The claimed attribute has the same value in both settings, or the values differ only in form. |
| `claim.task_selection_bias.v1` | `SELECTED_ON_COMPARED_SETTING` | Results of a compared setting selected the tasks. |
| | `SELECTED_ON_OTHER_SYSTEM` | Results of another system selected the tasks. |
| | `SELECTION_SOURCE_NOT_REPORTED` | The method is known, but `results_from` is not reported. |
| | `SELECTION_NOT_REPORTED` | The selection method is not reported. |
| `claim.missing_cost.v1` | `COST_NOT_REPORTED`, `TIME_NOT_REPORTED` | The value is not reported for both settings. |
| | `COST_FOR_ONE_SETTING_ONLY`, `TIME_FOR_ONE_SETTING_ONLY` | The value is reported for one setting only. A comparison is not possible. |
| | `COST_UNITS_DIFFER` | The two costs have different units, for example money and tokens. A comparison is not possible without a conversion. |

eosa compares attribute values exactly, with upper and lower case. The number `1` and the number `1.0` are equal. The number `1` and the text `"1"` are different.
The claimed attribute has a wider rule, because a difference in form is not the difference that the claim is about. eosa reads two claimed values as the same if they differ only in type, case, character width, outer or repeated spaces, or invisible format characters. Thus `1` and `"1"`, and `GPT` and `gpt`, give `CLAIMED_ATTRIBUTE_SAME`. The texts `"1"` and `"1.0"` stay different, because they can be versions.
A different run count is not an extra difference, because it does not change how one run was made.

`CLAIMED_ATTRIBUTE_SAME` is a flag and not a refusal. The record is readable, and the contradiction is a weak point of the claim.
A refusal would hide that contradiction and all other flags from the reader.

### What runs and tasks can support

One run on 100 tasks shows how the result varies across those tasks in that run. It does not show if a second run gives the same result, so a small difference between two settings can be chance.
100 runs on one task show how the result varies from run to run on that task. They say nothing about other tasks.
A claim about tasks in general needs more than one run and more than one task.
Repeated grading of one output shows how the grader varies. It is not a run of the setting.

### Why selection on results is a problem

A task that a setting failed in one run can be hard, or the run can be unlucky. If you select the failed tasks and run that setting again, its result moves toward its mean without a real change.
Selection on another system does not use the results of a compared setting. But those tasks are hard for that system, and the difference can be smaller or larger on other tasks. The first problem also occurs if the other system is similar to a compared setting.

## Flags

Each flag has the rule, a code, the evidence, one statement, and a next action.
The evidence has one or two JSON pointers into the input, each with the recorded value.
The statement says what the reader cannot conclude, or it states the risk. The flags have a fixed order. The same input gives the same report bytes.

`input_digest` is the canonical content digest of the input. It identifies the input. It does not show who wrote it.

## Refusals

| Error code | Reason | Condition |
| --- | --- | --- |
| `INVALID_INPUT` | `SCHEMA_VALIDATION_FAILED` | The input does not meet `comparison_claim.v1`: an unknown or missing field, a wrong type, an empty or too long text, or a character that eosa refuses. |
| `INVALID_INPUT` | `INVALID_JSON_INPUT`, `OBJECT_REQUIRED`, `NONCANONICAL_INPUT` | The input is not one strict JSON object, has a duplicate key, or has text that is not in Unicode NFC. |
| `INVALID_INPUT` | `CLAIM_ATTRIBUTE_NOT_LISTED` | No setting lists the claimed attribute. |
| `INVALID_INPUT` | `USE_NOT_REPORTED` | An attribute has another text for an unknown value, for example `unknown`, `n/a`, or `-`, or a cost unit means unknown. Two such texts would look equal. |
| `INVALID_INPUT` | `INTEGER_REQUIRED` | A count is written with a fraction part, for example `1.0`. |
| `INVALID_INPUT` | `TASK_SELECTION_INCONSISTENT` | `method` and `results_from` contradict each other. |
| `INPUT_LIMIT_EXCEEDED` | `BYTE_LIMIT_EXCEEDED`, `DEPTH_LIMIT_EXCEEDED` | The input is larger than 64 KiB or deeper than 16 levels. |
| `SOURCE_READ_FAILED` | | eosa cannot read the file as a regular local file. |

An error names a location in the contract. It does not repeat input text, operator-defined names, or the file path.

## Limits

- `INPUT_DECLARED_BY_OPERATOR_NOT_VERIFIED`: eosa did not compare the record with runs, traces, or bills.
- `NO_FLAG_DOES_NOT_MEAN_CLAIM_IS_TRUE`: the four rules do not find all weak points. For example, they do not test the size of the difference or the quality of the grader.
- `ONLY_LISTED_VALUES_COMPARED`: eosa cannot find a difference that neither setting lists.
- `NO_SCORE_OR_APPROVAL`: the report does not rank claims and does not approve a change.
