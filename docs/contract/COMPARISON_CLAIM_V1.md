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

[weak-claim.json](../../fixtures/examples/claims/weak-claim.json) says that one setting is better. It breaks the first five rules.
[controlled-claim.json](../../fixtures/examples/claims/controlled-claim.json) breaks none.

```sh
eosa review-claim --input fixtures/examples/claims/not-worse-claim.json
```

[not-worse-claim.json](../../fixtures/examples/claims/not-worse-claim.json) says that an early stop keeps the pass rate. It rests only on a difference that is not significant, gives no permitted decline, and does not say if a simpler method was compared. The output is:

```text
Claim state: not_assessed
Flags: 3
claim.missing_simplest_method.v1 SIMPLEST_METHOD_NOT_REPORTED
  /claim/simplest_method: "not_reported"
  It is not reported if the simplest method was compared. The reader cannot conclude that a compared setting is better than a simpler method.
  Next: REPORT_MISSING_VALUE
claim.no_difference_read_as_equal.v1 PERMITTED_DECLINE_NOT_REPORTED
  /claim/conclusion: "not_worse"
  /claim/permitted_decline: "not_reported"
  The permitted decline is not reported. The reader cannot conclude from a difference that was not found that the result is not worse.
  Next: FIX_PERMITTED_DECLINE_BEFORE_RUNS
claim.no_difference_read_as_equal.v1 NO_SIGNIFICANT_DIFFERENCE_ONLY
  /claim/conclusion: "not_worse"
  /claim/not_worse_basis: "no_significant_difference"
  The claim rests only on a difference that is not significant. The reader cannot conclude that the result is not worse.
  Next: TEST_AGAINST_PERMITTED_DECLINE
The operator declared every input value. eosa did not verify them.
No flag does not mean that the claim is true.
eosa compared only the values that the input lists.
Human review required. This report grants no approval.
```

[not-worse-with-margin-claim.json](../../fixtures/examples/claims/not-worse-with-margin-claim.json) is the same claim with a permitted decline that was fixed before the runs, a confidence interval that stays inside it, and a named simpler method. It breaks no rule. All four files are synthetic.

Exit 0 means that eosa made a report, with or without flags.
Exit 2 is a refusal. eosa then writes one `evidence_error.v2` object to stderr and no report.

`capabilities.v1` has no room for more commands. Use `eosa capabilities --schema-version v2 --json` to find this command.

## Input

The input states facts, not judgments. The schema is closed, and eosa refuses an unknown field.
Each field is required. If a value is not known, write `"not_reported"`.
Each `not_reported` claim field, attribute, count, cost, time, and task selection field gives a flag or is part of one. eosa never reads it as good.

eosa refuses an attribute value that has no letter and no digit, for example `-`. It also refuses common words for an unknown value, for example `unknown`, `n/a`, and `not measured`, and a few words in Korean, Japanese, Chinese, German, French, and Spanish.
eosa refuses the same words as a cost unit, and also the units `not_reported` and `none`.
This word list is limited. eosa reads any other word as a real value, so two equal texts that mean "unknown" in other words can pass without a flag.
eosa refuses the same words as the label of a third method. It also refuses a label that starts with the word `not`, for example `not compared`, and a few texts that name no method, for example `none`. This list is limited too, and the report does not show the label. Read the input to see which method it names.
The rules do not read `claim.statement`. eosa does not guess from its words what the claim says. It reads only the values that you select.
eosa does not check if the labels of the two settings are useful or different. It uses them only to refuse a third method with the same label.

One record compares two settings. For more settings, write one record for each pair.

| Field | Value |
| --- | --- |
| `claim.statement` | The claim, text of 1 to 1024 characters. The report does not repeat it. |
| `claim.attribute` | The name of the attribute that the claim is about. |
| `claim.conclusion` | `better`, `not_worse`, or `not_reported`. See [Better or not worse](#better-or-not-worse). |
| `claim.permitted_decline` | `not_applicable`, `not_reported`, or `{"percentage_points": 5, "fixed": "before_any_run"}`. The number is 0 or more and less than 100. `fixed` is `before_any_run`, `after_a_run`, or `not_reported`. |
| `claim.not_worse_basis` | `not_applicable`, `bound_within_decline`, `no_significant_difference`, `point_values_only`, or `not_reported`. |
| `claim.simplest_method` | `compared_setting`, `not_compared`, `not_reported`, or `{"label": "one-agent"}`. The label is text of 1 to 128 characters. See [The simplest method](#the-simplest-method). |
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

### Better or not worse

Write `better` if the claim says that one setting has the better result.
Write `not_worse` if the claim says that the result did not become worse. Also write `not_worse` if the claim says that the result is the same, equal, unchanged, or kept, for example "the same performance at a lower cost".
If a claim says both, write one record for each statement.

`not_worse` means that the pass rate did not decrease by more than the permitted decline. It does not mean "better", and it does not mean "no difference".
The permitted decline is the largest decrease of the pass rate that the claim still calls "not worse". It is a number of percentage points of the pass rate, not a relative change. The harm margin of `eosa statistics-ledger` is a fraction: a margin of `0.1` is `10` here.
Zero is a value. It permits no decrease. Then equal results do not show "not worse", for any number of tasks.
If the claim is about a result that is not a pass rate, this version has no field for its margin. Write `not_reported`.

`before_any_run` means before the first run of each compared setting. If a result was known when the value was selected, write `after_a_run`.
With `better`, write `"permitted_decline": "not_applicable"`. eosa refuses `not_applicable` with another conclusion, and another value with `better`. The same applies to `not_worse_basis`.

`not_worse_basis` says what the conclusion rests on:

- `bound_within_decline`: the largest decline in a confidence interval is smaller than the permitted decline, or a test for "not worse" with this permitted decline shows the same. If the two values are equal, this is not shown.
- `no_significant_difference`: a test for a difference found none that is significant.
- `point_values_only`: only the measured values were compared, for example 71% and 70%.
- `not_reported`: you do not know.

Write `bound_within_decline` only if the comparison used the value in `permitted_decline`. An interval that contains zero is not enough.

### The simplest method

The simplest method is the one with the fewest added parts that can do the same tasks, for example one agent without a team tool.

- Write `compared_setting` if one of the two settings is already the simplest method.
- Write an object with a label if a third, simpler method ran on the same tasks. Also write a record for the pair with that method, because this record does not describe how it ran.
- Write `not_compared` if a simpler method exists but did not run on the same tasks.
- Write `not_reported` if you do not know.

The report repeats a recorded value when a flag is about it. Do not put private names in attribute values, attribute names, or cost units.

Each text needs one or more visible characters. eosa refuses these characters in a text: control characters, line separators, soft hyphens (U+00AD), zero-width spaces (U+200B, U+FEFF), bidirectional format characters (U+061C, U+200E, U+200F, U+202A to U+202E), U+2060 to U+206F, U+FFF9 to U+FFFB, and U+E0000 to U+E01EF (tag characters and variation selectors).
eosa accepts U+200C and U+200D in visible text, because some languages need them. It also accepts the variation selectors U+FE00 to U+FE0F there, because emoji need them. The JSON report repeats these characters if they are in a flagged value. The text output escapes them.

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
| `claim.missing_simplest_method.v1` | `SIMPLEST_METHOD_NOT_COMPARED` | A simpler method exists, but it did not run on the same tasks. |
| | `SIMPLEST_METHOD_NOT_REPORTED` | It is not reported if the simplest method was compared. |
| `claim.no_difference_read_as_equal.v1` | `CONCLUSION_NOT_REPORTED` | It is not reported if the claim says better or not worse. |
| | `PERMITTED_DECLINE_NOT_REPORTED` | The conclusion is not `better`, and the permitted decline is not reported. |
| | `PERMITTED_DECLINE_FIXED_AFTER_A_RUN` | The conclusion is not `better`, and the permitted decline was fixed after a run. |
| | `PERMITTED_DECLINE_TIME_NOT_REPORTED` | The conclusion is not `better`, and it is not reported when the permitted decline was fixed. |
| | `NO_SIGNIFICANT_DIFFERENCE_ONLY` | The conclusion is not `better`, and it rests only on a difference that is not significant. |
| | `POINT_VALUES_ONLY` | The conclusion is not `better`, and it rests only on the measured values. |
| | `NOT_WORSE_BASIS_NOT_REPORTED` | The conclusion is not `better`, and it is not reported what it rests on. |

eosa compares attribute values exactly, with upper and lower case. The number `1` and the number `1.0` are equal. The number `1` and the text `"1"` are different.
The claimed attribute has a wider rule, because a difference in form is not the difference that the claim is about. eosa reads two claimed values as the same if they differ only in type, case, character width, outer or repeated spaces, or invisible format characters. Thus `1` and `"1"`, and `GPT` and `gpt`, give `CLAIMED_ATTRIBUTE_SAME`. The texts `"1"` and `"1.0"` stay different, because they can be versions. A superscript is not a form of a digit: `10⁶` and `106` stay different. A variation selector is not a format character, so a text with one is different from the text without it.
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

### Why the simplest method matters

A team of agents can be better than one agent that also uses the team tool, and not better than one agent without it. The tool can make the single agent worse.
The comparison of the two settings is then correct, but it does not show that the team is worth its cost.

### Why "no difference found" is not "equal"

A test with few tasks often finds no difference, also if one setting is worse. A result that is not significant says only that the test did not find a difference.
To say "not worse", fix the largest decline that you accept before the runs, and then show that the decline is not larger. If you select the value after the results, you can always select one that fits.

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
| `INVALID_INPUT` | `USE_NOT_REPORTED` | The label of a third method does not name a method, for example `unknown`, `none`, or `not compared`. |
| `INVALID_INPUT` | `SIMPLEST_METHOD_IS_COMPARED_SETTING` | The third method has the label of a compared setting. The two labels can differ in form. Write `compared_setting`, or correct the label. |
| `INVALID_INPUT` | `PERMITTED_DECLINE_INCONSISTENT` | `conclusion` and `permitted_decline` contradict each other. |
| `INVALID_INPUT` | `NOT_WORSE_BASIS_INCONSISTENT` | `conclusion` and `not_worse_basis` contradict each other. |
| `INVALID_INPUT` | `INTEGER_REQUIRED` | A count is written with a fraction part, for example `1.0`. |
| `INVALID_INPUT` | `TASK_SELECTION_INCONSISTENT` | `method` and `results_from` contradict each other. |
| `INPUT_LIMIT_EXCEEDED` | `BYTE_LIMIT_EXCEEDED`, `DEPTH_LIMIT_EXCEEDED` | The input is larger than 64 KiB or deeper than 16 levels. |
| `SOURCE_READ_FAILED` | | eosa cannot read the file as a regular local file. |

An error names a location in the contract. It does not repeat input text, operator-defined names, or the file path.

## Limits

- `INPUT_DECLARED_BY_OPERATOR_NOT_VERIFIED`: eosa did not compare the record with runs, traces, or bills.
- `NO_FLAG_DOES_NOT_MEAN_CLAIM_IS_TRUE`: the six rules do not find all weak points. For example, they do not test the size of the difference or the quality of the grader.
  The record has no results. Thus eosa does not check if a declared `bound_within_decline` is correct, if the permitted decline is too large, if the third method had the better result, or if the number of tasks is enough.
  The record has no field that says which setting is the baseline, or which setting is the simplest method. It also has no field for a margin of a result that is not a pass rate.
  The last two rules find a weak point only if the author selects values that agree with the claim. If the text says "not worse" and the author writes `better`, no flag appears.
- `ONLY_LISTED_VALUES_COMPARED`: eosa cannot find a difference that neither setting lists.
- `NO_SCORE_OR_APPROVAL`: the report does not rank claims and does not approve a change.
