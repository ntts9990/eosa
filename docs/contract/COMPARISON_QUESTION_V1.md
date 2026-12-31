# Comparison question v1

Status: specification and shared samples. Eosa uses `eosa.instrument.evidence.comparison_question` for a harm margin in `statistics-ledger` with `statistics_synthesis_policy.v4` and `statistics_ledger.v9`, and in `check-result`.
The name of the rule in a record is `goppi_eosa.comparison_question.v1`.

This text says how a test with two versions answers the question that was locked before the start.
Goppi and eosa use this text and the same [shared samples](#shared-samples).
Each rule is in one place. If a program needs a different answer for one case, change the rule here and the samples. Do not add an exception to a program.
A program that has only a part of these rules must not be released. [What belongs together](#what-belongs-together) names the parts.

The calculation is not in this text:

- [Paired case decision rule v1](PAIRED_CASE_DECISION_V1.md) is for cases that are single independent units.
- [Paired decision rule v1](PAIRED_DECISION_V1.md) is for groups of cases.

This text fixes what those two documents leave open for the question "did the candidate not get worse?".

## Inputs

These values are locked before the first outcome is known. A program refuses a record that changes one of them later.

| Field | Values | Condition |
| --- | --- | --- |
| `one_means` | `pass` or `bad_event` | There is no default. See [Kind of test](#kind-of-test). |
| `question` | `improvement` or `non_regression` | There is no default. |
| `error_per_direction` | [Decimal text](#form-of-a-value) | `non_regression` and `harm_margin`: exactly `0.05`. `improvement`: from `0.000001` to `0.05`. The producer writes `0.05` into the locked record if the author writes nothing. A record can name it `alpha`. |
| `improvement_threshold`, `d` | Decimal text | `non_regression`: from `0` to `0.05`. `improvement`: from `0` to below `1`. |
| `margin`, `m`, and `harm_margin` | Decimal text, from `0` to `0.2` | `margin` is for `non_regression`. |
| `missing_outcomes` | `count_against_candidate` or `refuse` | The producer writes `count_against_candidate` into the locked record if the author writes nothing. |
| `minimum_pairs` | An integer, 1 or more | For `improvement`. The producer writes `1` into the locked record if the author writes nothing. See [Stages](#stages). |
| `screen_requires` | A list of names, also if it is empty | For `source` `goppi`. See [Claims that a plan requires](#claims-that-a-plan-requires). |
| `maximum_case_drop_rate` | Decimal text from `0` to below `1` | For the claim `data_completeness`. Without this claim it would have no effect. |
| Planned cases of each stage, and their groups | | From the plan. The outcomes and the state of a stage never change them. The plan says if it has groups: true or false. |
| Third arm | True or false | From the plan. |
| `independence_declared` | True, false, or `null` for unknown | For the cases, or for the groups. |

`margin` is the loss in the pass rate that the author accepts. `0.2` is 20 percentage points: two cases in ten.
`margin` and `improvement_threshold` are different values with different work. The margin decides only "not worse". The improvement threshold decides "better" and "worse".
For `non_regression`, the error and the largest threshold are fixed. With a smaller error or a larger threshold, a confirmed decline inside the margin would become `not_worse`.

These values are facts of the run. The author does not lock them. They are in the record or in the input file:

| Field | Values | Condition |
| --- | --- | --- |
| `source` | `goppi`, `external`, or `eosa` | Who ran the test, or that only eosa reads it. |
| `stages` | `held_in` and `held_out` | For `source` `goppi`. See [Stages](#stages). |
| Outcomes of the cases | [Names of outcomes](#outcomes) | One name for each slot. |
| `mixed_order_kept` | True, false, or `null` for unknown | If the run kept the registered mixed order. |
| `other_claims_passed` of `held_in` and of `held_out` | True or false | See [Claims that a plan requires](#claims-that-a-plan-requires). |
| `run` of each slot | Text, or `null` for no run or unknown | The run, the attempt, or the receipt of the slot. [Form of a record](#form-of-a-record) says when `null` is permitted. |

`one_means` is locked in the plan or in the policy. The input file has it too.

[Form of a record](#form-of-a-record) and the table of [refusals](#refused-before-the-calculation) say when a field must be there and when it is refused. [Harm margin in eosa alone](#harm-margin-in-eosa-alone) is for a policy of eosa, which has `harm_margin` and no question.

### Form of a record

A reader checks the form first, and then the table of [refusals](#refused-before-the-calculation) in its order. It reports one code. No condition of this text is left out because a field is not there.

**`RECORD_FORM_INVALID` comes before each other code of the table.** It applies if one of these conditions applies, at any place of the document:

1. **Name.** A field has a name that neither this text nor the format of the document has at this place. Examples: `harm_margins`, or `screen` inside `held_out`. The names of the stages are not such names, and nobody looks at the content of an additional stage, also not for large numbers. The same applies to `same_batch` in a plan.
   The planned cases, the groups and the outcomes next to the groups or next to `stages` are a question of condition 4. Each other field at a wrong place is a wrong name, for example `margin` inside `held_in`.
2. **Type.** A value does not have the type of the table below. The types are the types of JSON: text, number, true or false, list, and object. The text `"no"` and the number `1` are not true or false, and `true` is not a number.
   A number above `9007199254740991` or below `-9007199254740991` does not have the right type, at each place of a document that this text looks into, for example in `minimum_pairs` or in the number of a repeat. The languages of the two programs read larger numbers differently. This rule does not apply inside an additional stage, inside `same_batch` of a plan, or inside `violation_rate`, `multiverse`, and `test_family` of [a policy of eosa](#the-new-policy-of-eosa).
3. **`null`.** A value is `null`, and the table below does not permit it. `null` is never the same as an absent field.
4. **Absent or not permitted.** The table below has a condition with "Form" for this field, and it applies.

| Field | Type | "Form": the code is `RECORD_FORM_INVALID` if | Other lines of the table of refusals that read it |
| --- | --- | --- | --- |
| `one_means` | Text | | `OUTCOME_MEANING_REQUIRED`, `OUTCOME_MEANING_MISMATCH`, `COMPARISON_NEEDS_PASS_OUTCOMES` |
| `one_means` of the input | Text | | `OUTCOME_MEANING_REQUIRED`, `OUTCOME_MEANING_MISMATCH` |
| `violation_value` | Number | | `OUTCOME_MEANING_MISMATCH` |
| `question` | Text | | `HARM_MARGIN_WITH_QUESTION`, `QUESTION_REQUIRED` |
| `harm_margin` | Text | | `HARM_MARGIN_WITH_QUESTION`, `DECIMAL_TEXT`, `MARGIN_TOO_LARGE` |
| `error_per_direction` | Text | | `DECIMAL_TEXT`, `ERROR_INVALID` |
| `improvement_threshold` | Text | It is in a policy record | `DECIMAL_TEXT`, `IMPROVEMENT_THRESHOLD_INVALID` |
| `margin` | Text | It is in a policy record | `DECIMAL_TEXT`, `MARGIN_REQUIRED`, `MARGIN_NOT_ALLOWED`, `MARGIN_TOO_LARGE` |
| `missing_outcomes` | Text | | `MISSING_OUTCOMES_INVALID` |
| `minimum_pairs` | Number | | `MINIMUM_PAIRS_INVALID` |
| `stages` | Object. Each of the two stages is an object. | | `STAGES_REQUIRED`, `STAGES_NOT_ALLOWED` |
| Required claims of `held_in` and of `held_out`, only in a plan | List of texts | One of the two stages is there without its list, or a list has the same name two times. An empty list is permitted. | `SCREEN_CLAIM_NOT_ALLOWED`, `REQUIRED_CLAIM_NOT_ALLOWED` |
| `screen_requires`, only in a record | List of texts | Absent for `source` `goppi`, there for another source, or the same name two times | `SCREEN_CLAIM_NOT_ALLOWED`, `CASE_DROP_RATE_INVALID` |
| `maximum_case_drop_rate` | Text | It is there, and `screen_requires` does not have `data_completeness` | `DECIMAL_TEXT`, `CASE_DROP_RATE_INVALID` |
| `source` | Text | Absent, not one of the three values, or not `eosa` in a policy record | |
| `independence_declared`, `mixed_order_kept` | True, false, or `null` | Absent | |
| Third arm | True or false | Absent | `CONTROL_ARM_NOT_ALLOWED` |
| If the plan has groups | True or false | Absent | |
| Planned cases | Number, and a different name for each case | Absent (in each stage and in each state), below 1, with a fraction, or the same case name two times in one stage | `CASE_IN_TWO_STAGES`, `CASE_NOT_PLANNED`, `DECLINE_NOT_REACHABLE` |
| Groups | List | There in a plan without groups, or a list without a group | `GROUP_REQUIRED` |
| `status` of a stage | Text | Absent, or not one of the three values | |
| Outcomes | List | Absent in the one stage, or in a stage that is `evaluated` | `OUTCOMES_WITHOUT_EVALUATION`, `CASE_NOT_PLANNED`, `SLOT_RECORDED_TWICE` |
| Arm and repeat of an outcome, if the document has these fields | Text, and number | The arm is not one of the two versions, or the repeat is below 0 or has a fraction | `SLOT_RECORDED_TWICE` |
| `screen` of `held_in`, with `passed` and `other_claims_passed` | Object, with true or false | It, or one of its two fields, is absent in an `evaluated` stage, or it is there in another state | `SCREEN_DOES_NOT_AGREE` |
| `other_claims_passed` of `held_out` | True or false | Absent in an `evaluated` stage, or there in another state | |
| `run` of each slot | Text, or `null` | Absent, or a text without a character. For `source` `goppi` also `null`, if the outcome of the slot is not a blank. So for goppi `null` is permitted only for a slot with a blank or with no record. For the other sources it is always permitted. | `ONE_RUN_FOR_TWO_ARMS` |

- A **policy record** is a record with `harm_margin` and without `question`.
- **The place of the cases.** If there is `stages`, the planned cases, the groups and the outcomes are inside each stage, and at the place next to `stages` they are not permitted (`RECORD_FORM_INVALID`). If there is no `stages`, they are next to the other fields. If there is no `stages` and the `source` is `goppi`, condition 4 does not look at the cases, and the code is `STAGES_REQUIRED`. "The cases" are here the planned cases, the groups and the outcomes next to the other fields, and each field in them, also `run`, the arm and the repeat. Conditions 1 to 3 still apply there.
  So a record of goppi without `stages` and with an outcome without `run`, with an unknown arm, or with the repeat `-1` has the code `STAGES_REQUIRED`. The same record with an unknown name, a wrong type, or a `null` that is not permitted has the code `RECORD_FORM_INVALID`. The type column permits `null` for `run`, so a `null` there is a question of condition 4.
- **With groups**, the planned cases and the outcomes are inside each group, and not next to the groups (`RECORD_FORM_INVALID`). The conditions for them then apply to each group. This is condition 4, so for a record of goppi without `stages` the code is `STAGES_REQUIRED`.
- `1.0` and `1` are the same number, so `minimum_pairs` can be `1.0`. `1.5` is a number too, so its type is right.
- `null` means that the fact is not known. Then its condition is not met: the independence is not declared, and the order was not kept.
- **Only the producer writes a value that the author left out.** It writes it before the lock. A reader never adds a value.
- An outcome with a name that this text does not have is no refusal. [Outcomes](#outcomes) says what it is.
- At the lock there are no facts of the run and no outcomes. So the lock checks only the fields of the plan, in the same way.
- `screen_requires` is not a field of a plan, and there it is a wrong name. The lock [makes it](#claims-that-a-plan-requires) from the required claims of `held_in`. Each line that reads `screen_requires` reads this list at the lock. Without `stages` or without `held_in`, this list is empty, condition 4 does not look at `maximum_case_drop_rate`, and the code is `STAGES_REQUIRED`. Conditions 1 to 3 still apply to `maximum_case_drop_rate`, so a wrong type, `null`, or a number outside the safe range still gives `RECORD_FORM_INVALID`.
- **A field that this text does not name**, but that the format of the document has, keeps the rules and the codes of its own contract, also for its type, for `null` and for its absence. Only the rule for large numbers applies to it too, except in the blocks that this text does not look into (an additional stage, `same_batch` of a plan, and `violation_rate`, `multiverse` and `test_family` of a policy of eosa). The refusals of this text come first.
- A policy of eosa has only the fields of [the new policy of eosa](#the-new-policy-of-eosa). That section says which of them can be absent or `null`, and which blocks this text does not look into. The other fields of the table above are not in a policy, so the check of a policy does not ask for them. The error is one of them: eosa writes it into the record of its calculation.
- A `question` or `minimum_pairs` next to `harm_margin` in a policy is not a wrong name. The table of refusals has its own line for each of them.
- The field names inside the versions of goppi and eosa can be different. The rule is the same.

**The same key two times in one JSON object:** eosa refuses each input file for its statistics commands that has this, with `INVALID_JSON_INPUT`, before it looks at the version. This text does not decide it for a file that goppi made itself and reads again.

### Form of a value

The five values `error_per_direction`, `improvement_threshold`, `margin`, `harm_margin` and `maximum_case_drop_rate` are [decimal text](PAIRED_CASE_DECISION_V1.md#decimal-text) in the shortest form: no zeros at the end of the fraction, no point without a fraction, and no minus sign.
So `"0.1"` is accepted, and `"0.10"`, `"0.0"`, `"-0"` and `"-0.1"` are refused with `DECIMAL_TEXT`. The number `0.1` without quotation marks has the wrong type, so the code is `RECORD_FORM_INVALID`.
The messages of the two codes show what to write, for example: `Write "0.1".`

### Refused before the calculation

Check the conditions in the order of this table, and report the first code that applies. A line applies only if the condition that is written in it applies.

| Code | Condition | Where |
| --- | --- | --- |
| `RECORD_FORM_INVALID` | One of the four conditions of [Form of a record](#form-of-a-record) applies. | Lock, record, policy |
| `OUTCOME_MEANING_REQUIRED` | `one_means` is absent or has another value, in the plan or in the policy. Or it has another value in the input, or it is absent there and the record has `harm_margin` and no question. | Lock, record, policy |
| `OUTCOME_MEANING_MISMATCH` | The `one_means` of the policy is not the one of the input, or there is a `violation_value` and it does not agree. | When the two values are first read together |
| `COMPARISON_NEEDS_PASS_OUTCOMES` | `one_means` is `bad_event`, and the plan has a `question`, or a policy has `harm_margin`. | Lock, record, policy |
| `HARM_MARGIN_WITH_QUESTION` | One document has `harm_margin` and `question`. | Lock, record, policy |
| `QUESTION_REQUIRED` | There is no `harm_margin`, and `question` is absent or has another value. | Lock, record |
| `CONTROL_ARM_NOT_ALLOWED` | The question is `non_regression`, and the plan has a third arm. | Lock, record |
| `DECIMAL_TEXT` | One of the five values does not have the shortest form. | Lock, record, policy |
| `ERROR_INVALID` | The error is absent in the record, or it is not in its [range](#inputs). | Lock, record |
| `IMPROVEMENT_THRESHOLD_INVALID` | The threshold is absent and there is a question, or it is not in its [range](#inputs). | Lock, record |
| `MARGIN_REQUIRED` | The question is `non_regression`, and there is no `margin`. | Lock, record |
| `MARGIN_NOT_ALLOWED` | The question is `improvement`, and there is a `margin`. | Lock, record |
| `MARGIN_TOO_LARGE` | `margin` or `harm_margin` is above its [range](#inputs). | Lock, record, policy |
| `MISSING_OUTCOMES_INVALID` | There is a `question` or a `harm_margin`, and `missing_outcomes` is absent. Or it has another value. | Lock, record, policy |
| `MINIMUM_PAIRS_INVALID` | The question is `improvement`, and `minimum_pairs` is absent or not one of its [values](#inputs). Or `minimum_pairs` is there without this question. | Lock, record, policy |
| `STAGES_REQUIRED` | A plan of goppi, or a record with the `source` `goppi`, does not have exactly the two stages `held_in` and `held_out`. In a record, a stage that did not run is there as `not_run`. In a plan, `same_batch` does not count: this text does not read it. | Lock, record |
| `STAGES_NOT_ALLOWED` | The record has stages, and its `source` is `external` or `eosa`. | Record |
| `SCREEN_CLAIM_NOT_ALLOWED` | `screen_requires` has a name that is not `target_improvement` or `data_completeness`, or it has one of them and the question is `non_regression`. | Lock, record |
| `REQUIRED_CLAIM_NOT_ALLOWED` | The plan requires a claim for `held_in` or `held_out` that it [cannot require there](#claims-that-a-plan-requires). | Lock |
| `CASE_DROP_RATE_INVALID` | `screen_requires` has `data_completeness`, and `maximum_case_drop_rate` is absent. Or the rate is not in its [range](#inputs). | Lock, record |
| `OUTCOMES_WITHOUT_EVALUATION` | A stage that is `not_run` or `closed` has outcomes in the record, also in one of its groups. | Record |
| `GROUP_REQUIRED` | The plan has groups, and a planned case of any stage, in any state, has no group. | Lock, record |
| `CASE_IN_TWO_STAGES` | The planned cases of `held_in` and of `held_out` have the same case name. The states of the stages have no effect. | Lock, record |
| `CASE_NOT_PLANNED` | The record has a case that the plan does not have, or a stage or a group has more cases with an outcome than planned cases. | Record |
| `SLOT_RECORDED_TWICE` | The record has two outcomes for the same slot and the same repeat. | Record |
| `ONE_RUN_FOR_TWO_ARMS` | The two slots of a case name the same run, attempt, or receipt. | Record |
| `DECLINE_NOT_REACHABLE` | The question is `non_regression`, and no result of the planned units of the [main stage](#stages) can be a confirmed decline at `d`. The state of this stage has no effect. | Lock, record |
| `SCREEN_DOES_NOT_AGREE` | The recorded mark of the screen is not the calculated one. | Record. In eosa this is no refusal: the check is `failed`. |

"Lock" is the lock of a plan of the new version. "Record" is each record of the new version, before its calculation. "Policy" is each time that eosa reads a policy of the new version.
A line applies only at the places in its column "Where". So a policy that has only `violation_rate` is accepted: it needs `one_means`, but no question, no `missing_outcomes`, and no value for a comparison. Eosa makes no record of a comparison for it.
The table applies only to documents of the new version. The version comes first: see [Versions](#versions).
A refusal refuses the full document. It is an input error. It is not a result, and it has no conclusion.
A reader checks these conditions again. It does not trust that the producer checked them.

### Kind of test

`one_means` says what the recorded value 1 is.

- `pass`: 1 means that the task was done. This is a test of right answers.
- `bad_event`: 1 means that a bad event occurred, for example that a secret was shown.

The names of the two arms, the word "failure", and the data do not show the kind. So the author must write it.
A policy with `violation_value` must agree: `pass` with `violation_value` 0, and `bad_event` with `violation_value` 1.

This version compares two versions only for `pass`. With `bad_event`, a larger value is worse, and the comparison would call an improvement a harm.
The message of `COMPARISON_NEEDS_PASS_OUTCOMES` says this, and it names the criterion to use: a limit on the number of bad events, `violation_rate.max_violations`.
[Blanks and the limit on violations](STATISTICS_BLANKS_V1.md) has the rules for that criterion, also for the two reasons that the new paired input adds.

## Outcomes

A slot is one arm of one planned case. A record names the outcome of a slot. It never names the class.
[Outcomes of a slot](PAIRED_CASE_DECISION_V1.md#outcomes-of-a-slot) defines the outcomes.
The table gives the class of each outcome in a test of right answers. No other place in a program decides the class.

| ID | Outcome | `improvement`, baseline | `improvement`, candidate | `non_regression`, baseline | `non_regression`, candidate |
| --- | --- | --- | --- | --- | --- |
| `pass` | `pass`. Also a right answer after an image that was opened without a declaration. | pass | pass | pass | pass |
| `fail` | `fail`: a judged answer that is wrong | fail | fail | fail | fail |
| `timeout` | `agent_timeout` | stopped | fail | stopped | fail |
| `budget` | `agent_budget` | stopped | fail | stopped | fail |
| `build` | `agent_build` | stopped | fail | stopped | fail |
| `answer` | `agent_answer`: no answer that a grader can judge. This includes an empty answer and an answer in a wrong format. | stopped | fail | stopped | fail |
| `image` | `unplanned_image`: a wrong answer after the model opened an image itself, and the plan does not say that the model accepts images | blank | blank | blank | blank |
| `abstained` | `abstained`: the grader or a person looked at the answer and gave no judgment. It is not `agent_answer`: there is an answer, and nobody says that it is wrong. | blank | blank | blank | blank |
| `other` | Each other reason, also with a name that this table does not have, and a slot with no record (`no_record`). The output shows the name from the record. | blank | blank | blank | blank |

Each cell is a design decision. If a decision changes, change the cell here and make the samples again. Do not write the change into a program first.
A policy with `harm_margin` uses the columns of `non_regression`.

- If a planned case has a record for one arm only, the other arm is one blank. If it has no record, it has two blanks.
- If the agent asked a question and stopped, the grader judges its answer like each other answer. The slot is `pass` or `fail`. The output shows the number of such slots if the record has it.
- If a plan has repeats, the outcomes of repeat 0 are the outcomes of the case. The other repeats never change a result, a count of this text, or a notice. The output shows their number.

### Readings

A reading gives each slot the value pass or fail. Only this table defines the readings:

| Class | Arm | `blanks_for` | `blanks_against` | `strict` | `strict_without_blanks` | `recorded_without_blanks` |
| --- | --- | --- | --- | --- | --- | --- |
| pass | The two arms | pass | pass | pass | pass | pass |
| fail | The two arms | fail | fail | fail | fail | fail |
| stopped | Baseline | fail | fail | pass | pass | fail, or pass if the candidate slot is a blank |
| blank | Candidate | pass | fail | fail | pass | pass |
| blank | Baseline | fail | pass | pass | fail, or pass if the candidate slot is a blank | fail, or pass if the candidate slot is a blank |

- `blanks_for` counts each slot as recorded and gives each blank the value that helps the candidate. It finds "worse" that no blank can remove.
- `blanks_against` counts each slot as recorded and gives each blank the value that does not help the candidate.
- `strict` also counts a stopped baseline as a pass. A baseline that stopped cannot help the candidate in this reading.
- `strict_without_blanks` and `recorded_without_blanks` are only for [notices](#notices). They never decide a result. A case that has no judged answer in the two arms is the same in them if the candidate slot is a blank.

A case is improved if the baseline fails and the candidate passes. It is worsened if the baseline passes and the candidate fails. All other cases are the same.
No case is left out. The number of planned cases stays the same in each reading.

### Exceeds and declines

Two checks use the calculation rules. `X` is a reading and `t` is a threshold.

- `exceeds(X, t)`: the calculation rule gives `above` (cases) or `at_or_above` (groups) at the threshold `t`.
- `declines(X, t)`: the same check with the two arms of the reading exchanged, for `t >= 0`.

The planned units of a stage choose the rule before an outcome is known:

| Planned units | Rule |
| --- | --- |
| Single cases, 200 or fewer | [The rule for cases](PAIRED_CASE_DECISION_V1.md) |
| Single cases, more than 200 | [The rule for groups](PAIRED_DECISION_V1.md) with one case in each unit |
| One or more groups with more than one case | The rule for groups, for all units |

The rule for groups needs more changed cases. So there is a step at 200: with a threshold of 0.1 and only worsened cases, a decline is confirmed from 28 of 200 cases, and from 34 of 201 cases.
The output names the rule and the number of units.

For groups, a reading gives each case one value. The net change of a group is its improved cases minus its worsened cases, and the lowest and the highest change of the group are both this number.
All other rules of this text are the same for cases and for groups.

## Result

The conditions are in the order of the tables. Use the first line that applies. If a line reads more than one stage, look at `held_in` first and then at `held_out`, never in the key order of the `stages` JSON object. Go to the next line only if no stage meets the condition.
There is one exception: in the line for `stage_not_evaluated`, a closed stage comes first. If `held_in` is `not_run` and `held_out` is `closed`, the stage of the result is `held_out`.
So a confirmed decline of `held_out` comes before a closed stage, a refused blank, or a hidden decline of `held_in`.
The result has the name of the stage that decided it. The counts of a result are those of this stage.

### Stages

A test of goppi has the two stages `held_in` and `held_out`, always in that order regardless of key order in `stages`. An external test, and an input that eosa reads alone, has one stage.
Goppi gives no result for an external test yet: it shows the counts. Eosa uses the rules for one stage for its own input.

Goppi divides the cases by a hash of the case name. So a correct record never has the error `CASE_IN_TWO_STAGES`.
The same group can have cases in the two stages. This is no refusal, and the error limits stay: `better` needs the rule in `held_in` alone, `not_worse` needs it in `held_out` alone, and the other stage can only prevent such a result. But `held_out` is then not a check with new groups.

| Question | Main stage | Work of the other stage |
| --- | --- | --- |
| `non_regression` | `held_out` | `held_in` can give `worse`, and it can prevent `not_worse`: lines 2 to 7 of the [table](#question-non_regression). A small loss in `held_in` that is no decline does not prevent it. |
| `improvement` | `held_in` | `held_out` can give `worse`, and it can prevent `better`: the [table](#question-improvement) and the stage conditions below. |

A stage is `evaluated`, `closed` (it stopped before its evaluation) or `not_run`. The tables read outcomes only from evaluated stages. An evaluated `held_out` counts also if `held_in` did not pass its screen.
The result tables give `better` and `not_worse` only if the two stages are evaluated. So a run that was paused after `held_in` cannot give one of them.
Goppi does not start `held_out` if `held_in` did not pass its [screen](#the-screen-of-held_in). Then the result shows the reason that `held_in` gives. The result tables have the exact conditions.

**If there is one stage, it is the main stage**, for the two questions, and there is no screen. Conditions 2 and 3 below then read this stage.

**Stage conditions of `better`**, for a reading `X`. `met(X)` is true if `exceeds(X, d)` is true in the main stage and all three conditions apply:

1. `held_in` passed its [screen](#the-screen-of-held_in).
2. `held_in`, or the one stage of the test, has at least `minimum_pairs` complete pairs. A complete pair has no blank.
3. In `held_out`, or in the one stage of the test, `X` has more improved cases than worsened cases.

These conditions come from the present comparison of goppi, with these differences:

| Condition | Goppi now, with `goppi.measurement_policy.v2` | This text |
| --- | --- | --- |
| The rule in `held_in` | An interval for the complete pairs | `exceeds(X, d)` for all planned cases |
| The screen of `held_in` | Required | The same |
| `minimum_pairs` in `held_in` | Required | The same |
| More improved than worsened cases in the last stage | In the last stage with a complete pair, from the complete pairs | In `held_out`, from all planned cases |
| A run that was paused after `held_in` | No result, if `held_in` passed its screen | `not_available` |
| `held_out` did not run because `held_in` did not pass its screen | `unchanged` or `worse` | The same, with the reason of `held_in` |
| A missing outcome | No result | Counted against the candidate, or refused |
| A closed stage | No result, also if the other stage has a decline | `worse` if an evaluated stage confirms a decline. If not, `not_available`. |
| A run with the classification `confirmed` | No result | The classification has no effect on the result |
| A decline | In `held_in` or in the last stage | In each evaluated stage |

The stage `same_batch` has no work in this text.

### The screen of `held_in`

The screen passes if each of its claims passes:

| Claim | When it is a part of the screen | It passes if |
| --- | --- | --- |
| `target_improvement` | It is in `screen_requires` | Stage condition 2 of [`better`](#stages) applies, and `exceeds(blanks_against, d)` is true |
| `data_completeness` | It is in `screen_requires` | The share of the planned cases of `held_in` with a blank is not above `maximum_case_drop_rate` of the plan |
| `held_in` does not prevent `not_worse` | `non_regression`, always | No line 2, 4, 5 or 6 of its table applies to `held_in` |
| `other_claims_passed` | The two questions | It is true. The producer records it, because the outcomes do not show it. |

- **If the independence is not declared, the screen does not pass**, for the two questions. No answer except `not_available` is possible then, so `held_out` would only cost money. The reason of the result is `independence_not_declared`, from line 1.
- The share of `data_completeness` is compared without rounding: the cases with one or two blanks are not more than the rate times the planned cases.
- Goppi and eosa calculate the screen again from the outcomes, the locked values and `other_claims_passed`. The recorded mark `passed` is never an input of a result. `SCREEN_DOES_NOT_AGREE` in the table of [refusals](#refused-before-the-calculation) says what a different mark does.

### Claims that a plan requires

This section is the only place that says which claims a plan can require, and what `other_claims_passed` is. It is only about `held_in` and `held_out`.
**Each claim that a plan requires counts.** So a plan can require only a claim that a run measures at that place. A claim that always fails would refuse each change, and a claim that always passes would show a pass that nobody measured. The list of claims is closed:

| Claim | A plan can require it for | Why not for another place |
| --- | --- | --- |
| `target_improvement` | `improvement`: `held_in` | The comparison looks for the improvement in `held_in` only. An improvement is not the question of `non_regression`. |
| `data_completeness` | `improvement`: `held_in` | In `held_out`, and for `non_regression`, `missing_outcomes` already says what a blank does. |
| `non_regression` | Nowhere | The question asks it. It is not a claim of a stage. |
| `confirmation_readiness` | Nowhere | No run of goppi measures it yet: confirmation is disabled. |
| `evaluation_reliability` | Nowhere | No run of goppi measures it yet. |
| `catastrophe_absence` | Nowhere | No run of goppi measures it yet. A critical failure counts without this claim: see `other_claims_passed` below. |
| `selection_validity` | Nowhere | No run of goppi measures it yet. |
| Each name that is not in this table | Nowhere | No program knows it. It can be a wrong spelling. |

- The list of a stage can be empty. For `non_regression` the two lists are always empty, and for `improvement` the list of `held_out` is.
- `screen_requires` has the names `target_improvement` and `data_completeness` that the plan requires for `held_in`, and no other name. Goppi makes this list from the plan, and nobody writes it by hand. So it is the same list as the one of the plan for `held_in`.
- One of these two claims in `held_in` of a `non_regression` plan has the code `SCREEN_CLAIM_NOT_ALLOWED`. Each other claim at a wrong place, and each name that is not in the table, has the code `REQUIRED_CLAIM_NOT_ALLOWED`.
- The messages of the two codes name the stage, the claim to remove, the reason from this table, and the claims that the question permits for this stage, or that it permits none.
- **`other_claims_passed` of a stage is false** if there was a critical failure in the stage. If not, it is true.
- A later version can permit more claims when a run measures them. Such a claim then also belongs to `other_claims_passed`: it is false if the claim did not pass, was not measured, or is not known.

### A confirmed decline comes first

If the independence is declared, line 2 of the two tables comes before each other line. It gives `worse` for each evaluated stage, also if a blank is refused or the other stage is closed.

- **It stays true for each value of the blanks.** `blanks_for` already gives each blank the value that is best for the candidate: the candidate passes, and the baseline fails. Each other value removes an improved case or adds a worsened case. With that, a decline that is confirmed stays confirmed, because each table of the calculation goes in one direction.
- **Line 1 is before it.** Without a declared independence, the calculation has no meaning, so nothing is confirmed.
- **The chance of a wrong `worse`.** For one stage it is at most the error of the calculation rule, `0.05` for `non_regression`, if the real decline is not above `d`. With two stages there are two chances, so it is at most two times the error: `0.1` for `non_regression`. The limit is not divided between the stages. For two equal versions and `d = 0.05` it is much smaller. Example: each stage has 30 cases, and each case improves with a chance of 10% and gets worse with a chance of 10%. Then a wrong `worse` occurs in 0.5% of the tests.
- The second stage does not make a wrong `better` or `not_worse` more frequent. [Stages](#stages) gives the reason.

### Question `non_regression`

| Order | Condition | Stage | Result | Reason |
| ---: | --- | --- | --- | --- |
| 1 | The independence is not declared | Main | `not_available` | `independence_not_declared` |
| 2 | `declines(blanks_for, d)` | Each evaluated | `worse` | `decline_confirmed` |
| 3 | A stage is closed, or `held_in` is `not_run` | That stage | `not_available` | `stage_not_evaluated` |
| 4 | `missing_outcomes` is `refuse`, and a slot is a blank | Each evaluated | `not_available` | `missing_outcome_refused` |
| 5 | `declines(blanks_against, d)` | Each evaluated | `inconclusive` | `decline_with_blanks_counted` |
| 6 | `declines(strict, d)` | Each evaluated | `inconclusive` | `decline_with_stopped_baseline_as_pass` |
| 7 | `held_in` did not pass its screen | `held_in` | `not_available` | `held_in_screen_not_passed` |
| 8 | `held_out` is `not_run` | `held_out` | `not_available` | `stage_not_evaluated` |
| 9 | `exceeds(strict, -m)` | `held_out` | `not_worse` | `margin_met` |
| 10 | All other conditions | `held_out` | `inconclusive` | `margin_not_met` |

If `m` is `0`, the threshold `-m` of line 9 is `0`. Then "not worse" needs an improvement. The value of `d` does not change.

- Line 2 is before line 9. A confirmed decline inside the margin is `worse`, not `not_worse`.
- Lines 5 and 6 are necessary for the same reason. Without them, a blank in the place of a failure changes `worse` to `not_worse`. The example has 82 cases, `d = 0.05`, `m = 0.2`: 10 worsened cases are `worse`. If one of them is a blank, line 2 does not apply, and the margin is met.
- The two stages need this too. With 7 worsened cases of 30 in `held_in`, the result is `worse`. With 6 and one blank it is `inconclusive`, also if `held_out` has no change.
- Line 7 is after the lines that name the exact cause: a decline or a blank in `held_in`. So it applies only if `other_claims_passed` is false.
- `inconclusive` is never shown as "unchanged" or "the same". It says that the test does not answer the question.
- `not_worse` does not say that the two versions are equal, and not that the candidate is better.

### Question `improvement`

| Order | Condition | Stage | Result | Reason |
| ---: | --- | --- | --- | --- |
| 1 | The independence is not declared | Main | `not_available` | `independence_not_declared` |
| 2 | `declines(blanks_for, d)` | Each evaluated | `worse` | `decline_confirmed` |
| 3 | A stage is closed, or `held_in` is `not_run`, or `held_out` is `not_run` and `held_in` passed its screen | That stage | `not_available` | `stage_not_evaluated` |
| 4 | `missing_outcomes` is `refuse`, and a slot is a blank | Each evaluated | `not_available` | `missing_outcome_refused` |
| 5 | `met(strict)` | `held_in` | `better` | `improvement_met` |
| 6 | `met(blanks_against)`, and the test kept the registered mixed order | `held_in` | `better` | `improvement_met` |
| 7 | `met(blanks_against)` | `held_in`, or `held_out` if `held_in` meets `exceeds(strict, d)` | `not_available` | `stopped_baseline_without_mixed_order` |
| 8 | `declines(blanks_against, d)` | Each evaluated | `unchanged` | `decline_with_blanks_counted` |
| 9 | `declines(strict, d)` | Each evaluated | `unchanged` | `decline_with_stopped_baseline_as_pass` |
| 10 | `exceeds(blanks_against, d)`, and `held_in` has fewer than `minimum_pairs` complete pairs | `held_in` | `unchanged` | `minimum_pairs_not_met` |
| 11 | `exceeds(blanks_against, d)`, and `held_in` did not pass its screen | `held_in` | `unchanged` | `held_in_screen_not_passed` |
| 12 | `exceeds(blanks_against, d)` in `held_in` | `held_out` | `unchanged` | `last_stage_not_positive` |
| 13 | All other conditions | `held_in` | `unchanged` | `improvement_not_met` |

- Line 6 always has the notice `depends_on_stopped_baseline`.
- In line 7 the order was not kept, or it is not known. Its stage is `held_in` when `held_in` depends on stopped baselines (`exceeds(strict, d)` is false), and `held_out` when `held_in` meets `exceeds(strict, d)` and only `held_out` depends on stopped baselines to be positive.
- Lines 8 and 9 show a decline that only the blanks or the stopped baselines hide. The text of the result names the reason, and it does not say that there is no difference. Line 8 cannot apply together with `met(blanks_against)`: a stage with this decline has more worsened cases than improved cases.
- Line 9 is after line 6, because this question counts a stopped baseline as recorded if the mixed order was kept.
- The mixed order has no effect on `non_regression`, because `strict` does not use a stopped baseline to help the candidate. The record still says if the order was kept.

## Harm margin in eosa alone

A policy of eosa has `harm_margin` and no question. It uses the `non_regression` table with `d = harm_margin` and `m = harm_margin`, for one stage:

| Result and reason of the `non_regression` table | Finding | Code | Conclusion |
| --- | --- | --- | --- |
| `worse` | `harm_established` | `HARM_PAIRED_DIFFERENCE_BELOW_MARGIN` | `reject` |
| `inconclusive`, `decline_with_blanks_counted` | `harm_with_blanks` | `HARM_WITH_BLANKS_BELOW_MARGIN` | `reject` |
| `not_available`, `missing_outcome_refused` | `undetermined` | `MISSING_OUTCOME_REFUSED` | `reject` |
| `not_worse` | `no_harm_found` | none | `needs_human_review` |
| `inconclusive`, `decline_with_stopped_baseline_as_pass` | `undetermined` | `STOPPED_BASELINE_CAN_HIDE_HARM` | `needs_human_review` |
| `inconclusive`, `margin_not_met` | `undetermined` | `MARGIN_NOT_MET` | `needs_human_review` |
| `not_available`, `independence_not_declared` | `undetermined` | `PRECONDITION_FAILED` | `needs_human_review` |

- A blank never removes a `reject`: `harm_with_blanks` is for a decline that exists only with the blanks counted against the candidate. Its text is "With the blanks counted, the margin is exceeded".
- A stopped baseline alone never gives a `reject`: a person decides, and the output shows the number. An outage can stop the two versions, and two equal versions must not be rejected for it.
- If the independence is not declared, a person decides, also if each case is worse. This is the same as in version 1 of the policy.
- `harm_margin` has no improvement threshold. So this criterion does not find a decline inside the margin. The output says so.
- With 30 cases and `harm_margin` `0.1`, 8 worsened cases and no improved case give `reject`, and 7 do not. 7 worsened cases and one blank of the candidate on a case that the baseline passed also give `reject`.
- Too few cases for a `harm_established` finding are not refused. The notice `harm_not_reachable` says it.

### More than one choice

A policy with a [`multiverse`](STATISTICS_LEDGER_V1.md#multiverse) has one ledger for each choice. The table above gives a finding, a code and a conclusion for each choice.
Eosa joins the conclusions of the choices, not the names of the findings. This is the rule for the comparison of the two versions in version 4 of the policy:

| Order | Condition | Finding | Codes | Conclusion |
| ---: | --- | --- | --- | --- |
| 1 | Each choice gives `reject`, and the findings are the same | That finding | All | `reject` |
| 2 | Each choice gives `reject`, and each finding is `harm_established` or `harm_with_blanks` | `harm_with_blanks` | All | `reject` |
| 3 | Each choice gives `reject` | `undetermined` | All | `reject` |
| 4 | The findings and the conclusions of the choices are the same | That finding | All | `needs_human_review` |
| 5 | All other conditions | `undetermined` | All without those of a `reject`, and then `MULTIVERSE_UNSTABLE` | `needs_human_review` |

"All" is the codes of all choices, without repeats, in the order of the choices.

- So a blank that one choice counts as a failure and another choice does not count never removes a `reject`. And the goal is never `reject` if one choice does not give it.
- The limit on violations keeps its rule. It has only one finding that gives `reject`.

## Conclusion

Goppi and eosa use this table when goppi has a sealed result. Use the first line that applies.

| Order | Condition | Conclusion | Reason of the conclusion |
| ---: | --- | --- | --- |
| 1 | The check of eosa is not `passed`, or there is no check | Refused | `check_failed` |
| 2 | The result is not `better` for `improvement`, and not `not_worse` for `non_regression` | Refused | `result_not_accepted` |
| 3 | `other_claims_passed` is false in an evaluated stage | Refused | `required_condition_not_met` |
| 4 | All other conditions: **all required conditions are met** | A person must decide | none (`null`) |

"All required conditions are met" has only this meaning: lines 2 and 3 do not apply. The result of line 2 already contains the screen of `held_in`. [Claims that a plan requires](#claims-that-a-plan-requires) says when `other_claims_passed` is false.

The value of `other_claims_passed` of `held_out` does not change the result, the reason, or a notice. It changes only the conclusion. So a critical failure in `held_out` gives, for example, the result `not_worse` with the conclusion "refused".

- No result approves a change.
- The check of eosa has two values. Eosa calculates the result, the reason, the stage, the mark of the screen, the counts of each reading, and the notices again from the outcomes and the locked values of the record. The check is `passed` if all of them are the same, and `failed` if one is different. It never makes a better result.
- A `harm_margin` in a policy does not replace the locked values of the record.
- This text does not change the calculation of the gate for an agent that improves itself. The gate refuses each record of the new version, and each record with the question `non_regression`.

## Text below the conclusion

The first lines below the conclusion are, in this order:

1. For each evaluated stage in which something required did not pass, the name of the stage and these names. If there is no such stage, this line is not there. A test with one stage never has it.
   - If `other_claims_passed` is false: the critical failure. If the record does not have its name, the text says that a critical failure occurred.
   - Each claim of `screen_requires` that did not pass in [the screen](#the-screen-of-held_in). The programs calculate this, so they always know the name. If the independence is not declared, the calculation has no meaning, and the line does not name these claims. Then it names only a critical failure.
   - If `other_claims_passed` is true, the text does not say that critical failures were checked: see [What the programs cannot see](#what-the-programs-cannot-see).
2. The number of time limits of each version, also if it is zero, and the number of the other stopped or failed slots for each reason, if there is one. Example: `Time limits: new version 2, old version 3. No usable answer: old version 1.`
3. The number of blanks for each reason and arm, if there is one.
4. The question, the margin if there is one, the improvement threshold, the stage, the number of planned cases, the rule, and the number of units. Example: `Question: did it not get worse? Margin: 20 percentage points. Worse from: 5 percentage points. Stage: held_out. Planned cases: 30. Rule: single cases (30).`
   After that, what was required. For `improvement`: `minimum_pairs`. For `source` `goppi` also what `held_in` required: an improvement, if `screen_requires` has `target_improvement`, and the largest share of cases with a missing outcome, if it has `data_completeness`. If it does not have `data_completeness`, the text says that nothing about missing outcomes was required. Example: `Required for held_in: 20 complete pairs, an improvement, nothing about missing outcomes.` For `non_regression` and `harm_margin`: what `missing_outcomes` does with a missing outcome.
5. The notices that apply.

So a critical failure or a claim that did not pass, and then the number of the cases on which the old version stopped, are at the top. In a test that eosa reads alone, the number of these cases is the first line.
Line 1 is for the two stages. Lines 2 and 3 are for the stage of the result. If there is a second evaluated stage, its lines 2 and 3 are below, with its name. If the stage of the result was not evaluated, only the evaluated stage is shown.

### Notices

The notices for `non_regression` also apply to a policy with `harm_margin`, with the `d` and `m` of [that section](#harm-margin-in-eosa-alone).

For the notices with `blocked`, `clear(X)` is true if the reading `X` alone gives `not_worse`: `declines(X, d)` is false in each evaluated stage, `other_claims_passed` of `held_in` is true when there are two stages, the main stage is `evaluated`, and `exceeds(X, -m)` is true in the main stage.

| Notice | Condition | What the text says |
| --- | --- | --- |
| `depends_on_stopped_baseline` | The result is `better` by line 6 | The result depends on cases on which the old version stopped. Run the test again. |
| `blocked_by_stopped_baseline` | The `non_regression` result is `inconclusive`, and `clear(blanks_against)`: without the stops of the old version, the result is `not_worse` | Without the stops of the old version, the answer is possible. Remove the cause, or run a new test with a higher limit. |
| `blocked_by_blanks` | The `non_regression` result is `inconclusive`, and `clear(strict_without_blanks)`: without the blanks, the result is `not_worse` | Without the missing outcomes, the answer is possible. The numbers are above. |
| `blocked_by_stopped_baseline_and_blanks` | The `non_regression` result is `inconclusive`, `clear(recorded_without_blanks)`, and the two notices before do not apply | The answer is possible only without the stops of the old version and without the missing outcomes. |
| `weak_baseline` | The result is `not_worse`, and it is still `not_worse` if each candidate outcome of the main stage is `fail` | The old version passes so few cases that this result is possible also if the new version passes no case. |
| `harm_not_reachable` | A policy has `harm_margin`, and no result of the planned units can be `worse` | There are too few cases for a harm finding with this margin. |
| `failure_without_reason` | The test is external, or eosa reads its own input, and a slot has the outcome `fail` | A failure without a reason can be a time limit. The programs cannot see this. |
| `order_not_kept` | The test did not keep the registered mixed order, or this is not known | The two versions did not run in the registered mixed order, or this is not known. |

- The three `blocked_` notices say what to remove. If it is enough to remove the stops, the first one is shown. If it is enough to remove the blanks, the second one is shown. If each of them is enough, both are shown. The third one is only for the case that the stops and the blanks must both be removed.
- A record lists the notices in the order of the table.
- A notice never changes the result or the conclusion.
- `not_worse_not_reachable` is a notice at the lock. A producer shows it if the planned units of the [main stage](#stages) cannot give `not_worse` when no case changes. With a margin of 0.2, this is the condition for 14 single cases or fewer. With a margin of 0 it always applies.

## Versions

This section is the only place that says what goppi and eosa do with documents of other versions.
Versions 0.0.x do not keep compatibility. A version is removed if a rule, a branch, or a second calculation goes with it.

- A document that is not read is refused with the reason and with what to do. No program reads it with the new rules, gives it a value that it does not have, changes it, or deletes it.
- There is no program that changes an old document into a new one.
- A document that is still read keeps its rule, its bytes, and its result. The output names the rule.

Check the version before all other conditions. Use the first line that applies.

| Code | Condition |
| --- | --- |
| `VERSION_NOT_READ` | The document has no version, the program does not know the version, or the version is in the table below. |
| `VERSION_ONLY_FOR_THE_GATE` | A person locks, starts, or continues a test with `goppi.measurement_policy.v2`, or calculates a conclusion with `statistics_synthesis_policy.v1`, and does not say that it is for the gate of an agent that improves itself. Or a person starts or continues a test with `goppi.measurement_policy.v2` whose lock does not record that it is for the gate. |
| `VERSIONS_NOT_FOR_EACH_OTHER` | A policy of eosa and the ledger are for different versions of the paired input, or the ledger does not say its version. |

### Not read any more

| Document | Program | Why it is removed | What the message says to do |
| --- | --- | --- | --- |
| `goppi.measurement_policy.v1` and each plan and run with it | goppi | It has a second test for "better" and a second range of margins. | Read the run with goppi 0.0.6. For a new test, write the new policy. |
| `goppi.local_docker_cycle_plan.v1`, `.v2` | goppi | They can have only that policy. | The same |
| `goppi.local_run_result.v1`, `.v2`, `.v3` | goppi | Each needs its own check of the stages and of the evidence. | Read the run with goppi 0.0.6. |
| `goppi.local_run_view.v1` to `.v5` | goppi | Only version 6 is written. The others need their own conditions. | Make the view again from the run. |
| `statistics_synthesis_policy.v3` | eosa | Version 4 has each of its fields. It was in no release. | Write version 4. |
| `rare_violation_upper.v2` | eosa | It does not show the failures and the blanks separately. | Make the input again with the new version, and run the command again. |
| `goppi_eosa.paired_binary_common_input.v1` with groups, for the comparison and for the violation rate | eosa | Its results have no outcomes of the groups. So no comparison of groups was possible. | Write the new version of the paired input. |
| `paired_binary_cluster_result.v1`, `.v2`, `paired_binary_cluster_report.v1`, `.v2` | eosa | The same | The same |

### Still read

| Document | Why it stays |
| --- | --- |
| `goppi.measurement_policy.v2`, its plans, runs, and views | The gate of an agent that improves itself uses them, and its calculation does not change. |
| `statistics_synthesis_policy.v1`, the paired input version 1 for single cases, and their results and ledgers | The same. The error stays 0.025 in each direction. |
| `goppi.external_paired_plan.v1`, `.v2`, `goppi.external_paired_submission.v1`, `.v2` | Nothing takes their place. Goppi shows only counts for them, and says that they are no result. |
| `eosa.statistics_paired_external_report.v1`, `eosa.statistics_paired_external_ledger.v1` | Nothing takes their place. Eosa only describes the difference in them, and says that they are no result. |
| `statistics_synthesis_policy.v2` | It has only cost and time. This text does not change it. |

- A new test with `goppi.measurement_policy.v2` is possible only for that gate. The person who locks the plan says so in the command, and goppi records it next to the plan. Goppi cannot see if it is true. For each other use, the message says what to change in the plan: write the new policy version, add `one_means`, `question`, and `improvement_threshold`, and for "did it not get worse?" add `margin`.
- A finished run with `goppi.measurement_policy.v2` can be shown, with the rule of its version, for each use.
- `statistics_synthesis_policy.v1` starts a calculation only for that gate too. The caller says so with one option of the command, `--for-self-improvement-gate`. Goppi uses the same name for its lock. Eosa cannot see if it is true. Without the option, eosa refuses the policy, says that it is the old rule, and says to write `statistics_synthesis_policy.v4` with `one_means` and, for a comparison, `harm_margin` as decimal text and `missing_outcomes`. The message also says to make the paired input and the ledger again, because version 4 refuses a ledger from version 1 of the paired input.
- With the option, the calculation and the JSON output do not change. In the text for a person, the line directly below the conclusion is: `This is the old rule of the self-improvement gate. For another test, use statistics_synthesis_policy.v4.` The program finds the rule in the result, so each command that shows a saved result has this line too.
- A saved result of `statistics_synthesis_policy.v1` can be shown without the option, because no command calculates it again. A new calculation from a saved ledger needs the option: eosa cannot see how old the test is.
- `statistics_synthesis_policy.v1` reads only ledgers from version 1 of the paired input. `statistics_synthesis_policy.v4` reads only ledgers from version 2. So no old rule judges a new record, and the new rule judges no old one.

**A test that was started with an earlier version and is not finished:** goppi refuses to continue it with `VERSION_ONLY_FOR_THE_GATE`, also for the gate, because its lock does not say what the test is for. Finish it with the version that started it, or start a new test. The message says this, and the files stay as they are.

### The new policy of eosa

`statistics_synthesis_policy.v4` has these fields at the top, and no other field:

| Field | Absent or `null` | Who checks the content | Difference from the earlier versions |
| --- | --- | --- | --- |
| `schema` | Never | The [versions](#versions) | |
| `one_means` | Never. Absent: `OUTCOME_MEANING_REQUIRED`. | This text | New, also if the policy has no `harm_margin`. |
| `compare_versions` | It can be `null`, but not absent. | This text | `harm_margin` is decimal text, with the range of [Inputs](#inputs). Before: a number from 0 to below 1. `missing_outcomes` is new. |
| `violation_rate` | It can be `null`, but not absent. | [Blanks and the limit on violations](STATISTICS_BLANKS_V1.md) | None from version 3: `max_violations` and `blanks`. Version 1 does not have `blanks`. |
| `multiverse` | It can be `null` or absent. | [Synthesis policy](STATISTICS_LEDGER_V1.md#synthesis-policy) | The same fields. The comparison is joined in another way: see [More than one choice](#more-than-one-choice). |
| `test_family` | It can be `null` or absent. | [Synthesis policy](STATISTICS_LEDGER_V1.md#synthesis-policy) | None |

If `compare_versions` is not `null`, `harm_margin` must be there. If it is absent, the code is `RECORD_FORM_INVALID`: without the margin, `missing_outcomes` would have no effect.

Eosa checks a policy in this order, after the version:

1. The form of this text: the names of the fields at the top, `violation_rate` and `compare_versions` that are absent, `one_means`, and the content of `compare_versions`.
2. The table of [refusals](#refused-before-the-calculation).
3. The content of `violation_rate`, `multiverse` and `test_family`, by their own contracts and with their own codes. This text does not look into these three blocks, also not for `null` or large numbers. So a `violation_rate.blanks` that is `null` or `1` has the code `BLANKS_RULE_REQUIRED`.

```json
{"schema": "statistics_synthesis_policy.v4", "one_means": "pass",
 "compare_versions": {"harm_margin": "0.1", "missing_outcomes": "count_against_candidate"},
 "violation_rate": {"max_violations": 1, "blanks": "count_as_failures"}}
```

A policy that has only a limit on violations, here for a test in which 1 is a bad event:

```json
{"schema": "statistics_synthesis_policy.v4", "one_means": "bad_event",
 "compare_versions": null,
 "violation_rate": {"max_violations": 1, "blanks": "count_as_failures"}}
```

For a test of right answers, these results are different only with the new policy version:

| Input | Version 1 | Version 4 |
| --- | --- | --- |
| Error of the comparison | 0.025 in each direction | 0.05 in each direction |
| Independent cases, 200 or fewer | The limits of the rule for groups with one case in each unit | The rule for cases |
| Independent cases, more than 200 | The same limits | The same rule, with the error 0.05 |
| 30 cases, margin 0.1, only worsened cases | `reject` from 14 | `reject` from 8 |
| A time limit, a budget limit, or no answer in the comparison | No finding: the case has no complete pair | The class of the [outcome table](#outcomes) |
| A build failure | The paired input has no value for it. A producer can write it as `agent_answer`. | The new reason `agent_build` in a new version of the paired input |
| A blank in the comparison | No finding | Counted against the candidate, or refused |
| Groups | Refused | The rule for groups. The ledger needs the outcomes of each group. |

The significance test and the resampling interval of `statistics-paired` stay a description of the complete pairs. They never decide a result of this text.

## What belongs together

A release of goppi or eosa has all of these parts or none of them:

1. The outcome table, the readings, the stages, and the two result tables, as one function for each program. Each command that shows one of these results uses that function.
2. The refusals before the calculation, at each place where a plan, a record, or a policy enters.
3. The kind of test, and the new reasons in the paired input.
4. The conclusion table and the notices.
5. The new versions of the records and policies, and the refusals of the [versions](#versions) that are not read.
6. The shared samples as a test in the two programs, from the same file.

## What the programs cannot see

- If a person wrote the question, the margin, or the policy after the outcomes of an external test or of a test that only eosa reads. Goppi can see this only for its own runs.
- If `one_means` is true. The programs compare it only with `violation_value`.
- If a failure without a reason was a time limit.
- If an outcome of the baseline was falsely written as a time limit. In the place of a blank, it can change `unchanged` to `better`, and in eosa alone `reject` to `needs_human_review`. In the place of a pass, it can do the same.
- If there was a critical failure that nobody recorded. Goppi today writes no critical failure into an evaluated stage. A run that goes above its budget closes the stage. So `other_claims_passed` true means that no critical failure was recorded. It does not mean that somebody looked for one.
- If `other_claims_passed` of `held_in` and of `held_out` agrees with the run. Eosa cannot calculate it. It only reads it. Goppi can see it only for its own runs.
- If `mixed_order_kept` of a goppi record is true. The record gives eosa no start times, so eosa cannot calculate it. It reads the value that goppi recorded. A false `true` can change `not_available` to `better`.
- If a case is in the two stages, when one of them is not evaluated. For such a stage, the record of goppi gives eosa only the number of the cases and not their names. This is no error of the form, and eosa cannot see `CASE_IN_TWO_STAGES` there. Goppi checks it before the lock.
- If the two arms were exchanged.
- If the time limit was chosen so that the old version stops.
- If a case was removed from the plan and from the record together, before eosa reads them.
- If the groups are true. One declared group of two cases selects the rule for groups for all cases, and that rule needs more changed cases. With 30 cases and `harm_margin` `0.1`, 8 worsened cases then give `needs_human_review` in the place of `reject`. The output shows the rule and the number of units.
- If an external test used the registered order. The programs compare only the numbers that the user gives.
- If the locked values of a record are those of the plan. Eosa reads the record, not the plan. So eosa cannot see which claims the plan required, for example if a claim was removed from `screen_requires`. Goppi can compare the two for its own runs.
- If a test that goppi ran is written as `external`. Then the rules for the two stages do not apply.
- If the two slots of a case are the same run, and the `run` is `null`.
- If two records with different names are copies of one run.
- If the cases are independent. The author declares it.
- If a version gets worse by a small amount in each of many tests. Each test can be `not_worse`. Compare with the first version from time to time.

## Basis

- The error of `not_worse` is the error of the calculation rule at `-m` in the reading `strict`. That rule says [what is mathematics and what is a search](PAIRED_CASE_DECISION_V1.md#definition-and-basis). A search is not a proof.
- The limit of 5% is for the values that `strict` gives. If a version really stops on a case, a stop counts as a failure of the candidate. It counts as a pass of the baseline, so this reading can only make `not_worse` less frequent.
- A blank in the place of an outcome never changes a result to `better` or `not_worse`, in each stage, and in eosa alone never removes a `reject`. The reason is the direction of the readings: the blank has the worse value in `blanks_against` and `strict`, each table of the calculation goes in one direction, and each stage condition also goes in this direction. This is not true if a recorded blank is replaced by a stopped baseline.
- The cost is large if the old version stops often. With 30 cases and a margin of 0.2, two equal versions with a pass rate of 90% that both stop on three cases get `not_worse` in 12% of the tests. Without the stops it is about 70%.

## Shared samples

[`samples.json`](../../fixtures/conformance/comparison-question-v1/samples.json) is test material. No command reads it. Goppi uses a copy with the same bytes.

- `samples`: results for a question. `input` has the locked values and the outcomes. `expected` has the result, the reason, the stage, the notices, the rule, the number of units, the counts of each reading, and the number of stopped or failed slots and of blanks for each arm and reason.
- The `samples` with the `source` `external` and a question test the function only. No program gives a result for such a test yet.
- `harm_samples`: results of `harm_margin` in eosa alone, with the finding, the code, and the conclusion.
- `multiverse`: the findings, codes and conclusions of the choices, and the joined ones of [More than one choice](#more-than-one-choice).
- `planning`: planned units, margin and improvement threshold, with the notice at the lock.
- `refused`: inputs that are refused before the calculation, with the code. Each input has only the error that its name says: one correction gives an accepted record. The names with `first-code` are the exception. They test the order, so they can have two errors. `record_problem`, `control_arm` (a third arm) and `grouped` (the plan has groups) describe the record or the plan. They are not field names of a contract. `one_means_of_the_input` is there if a policy and an input are read together.
- `required_claims`: the question and the claims that a plan requires for the two stages, with the code at the lock, or `null` if the plan can require them.
- `plans`: the question and the stages of a plan of goppi with their `required_claims`, with the code at the lock, or `null` if this part is accepted. Some also have `maximum_case_drop_rate`. It is not a full plan. The samples show the form of these fields and the names of the stages.
- `policies`: full documents of `statistics_synthesis_policy.v4`, with the code when eosa reads the policy, or `null` if it is accepted. They show the column "Where" of the refusals. `null` says only that this text accepts the policy: the contract of another block can still refuse it.
- `versions`: documents of other versions, with the code, or `null` if the document is read. `stated_for_the_gate` says if the command names the gate. `lock_stated_for_the_gate` says if the existing lock of a test records that it is for the gate; when absent or false, starting or continuing an unfinished test is refused even if the command names the gate.
- `conclusions`: the conclusion table. Each entry has the question, the result, the check of eosa, and the fields of the two stages that the conclusion reads. It is not a full record.
- The samples of goppi in `samples` also have `conclusion` and `conclusion_reason`, for a check of eosa that is `passed`. The other `samples` do not have them.
- `tables`: the arrays `required_improved` that the samples use.

In `outcomes`, each row has a baseline outcome, a candidate outcome, and the number of cases with this pair. A group sample has `groups`: each entry has the number of equal groups and the outcomes of one group.
Planned cases that have no row have the outcome `no_record` in the two arms.
A row can have `without_run`: the arms in which the `run` of these slots is `null`. In all other slots, the `run` is a text, and it is different for each slot.
The other fields are those of [Form of a record](#form-of-a-record). A sample without `stages` has one stage, and its `stage` is `null`. If the stage of the result was not evaluated, the rule, the units, the counts and the slots are `null`.

`scripts/comparison_question_reference.py` makes the file. It does not import eosa. It uses the reference calculations of the two calculation rules, and its own counts and its own order of the checks.
