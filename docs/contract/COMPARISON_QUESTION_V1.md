# Comparison question v1

Status: specification and shared samples. Eosa has the function `eosa.instrument.evidence.comparison_question`. No command uses it.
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
| `one_means` | `pass` or `bad_event` | Required. There is no default. See [Kind of test](#kind-of-test). |
| `question` | `improvement` or `non_regression` | Required. There is no default. |
| `error_per_direction` | [Decimal text](#form-of-a-value) | `non_regression`: exactly `0.05`. `improvement`: from `0.000001` to `0.05`. The producer writes `0.05` into the locked record if the author writes nothing. A record can name it `alpha`. |
| `improvement_threshold`, `d` | Decimal text | Required. `non_regression`: from `0` to `0.05`. `improvement`: from `0` to below `1`. |
| `margin`, `m` | Decimal text, from `0` to `0.2` | Required for `non_regression`. Refused for `improvement`. |
| `missing_outcomes` | `count_against_candidate` or `refuse` | The producer writes `count_against_candidate` into the locked record if the author writes nothing. |
| `minimum_pairs` | An integer, 1 or more | Required for `improvement`, refused for `non_regression`. The producer writes `1` into the locked record if the author writes nothing. See [Stages](#stages). |
| `screen_requires` | A list of names, also if it is empty | Only for `source` `goppi`. The [calculated claims](#the-screen-of-held_in) that the plan requires for `held_in`. |
| `maximum_case_drop_rate` | Decimal text from `0` to below `1` | Required if `screen_requires` has `data_completeness`. If not, it is refused, because it would have no effect. |
| Planned cases of each stage, and their groups | | From the plan. The outcomes never change them. The plan says if it has groups: true or false. |
| Third arm | True or false | From the plan. |
| `independence_declared` | True, false, or `null` for unknown | For the cases, or for the groups. |

`margin` is the loss in the pass rate that the author accepts. `0.2` is 20 percentage points: two cases in ten.
`margin` and `improvement_threshold` are different values with different work. The margin decides only "not worse". The improvement threshold decides "better" and "worse".
For `non_regression`, the error and the largest threshold are fixed. With a smaller error or a larger threshold, a confirmed decline inside the margin would become `not_worse`.

These values are facts of the run. The author does not lock them. They are in the record or in the input file:

| Field | Values | Condition |
| --- | --- | --- |
| `source` | `goppi`, `external`, or `eosa` | Who ran the test, or that only eosa reads it. Each use of `harm_margin` is `eosa`. |
| `stages` | `held_in` and `held_out` | Required for `goppi`, refused for the others. See [Stages](#stages). |
| Outcomes of the cases | [Names of outcomes](#outcomes) | For the one stage, or for each stage that is `evaluated`. |
| `mixed_order_kept` | True, false, or `null` for unknown | If the run kept the registered mixed order. |
| `run` of each slot | Text, or `null` | The same text in the two slots of a case is a refusal. `null` is for a slot with no record. In a test that goppi did not run, it is also for unknown. |

`one_means` is locked in the plan or in the policy. The input file has it too, and the two values must be equal.

A policy of eosa has `harm_margin` and no question. Its error is always `0.05`. See [Harm margin in eosa alone](#harm-margin-in-eosa-alone).

### Form of a record

This rule is for each field of a record, also for the fields inside `stages` and `screen`. No condition of this text is left out because a field is not there.

- **Each field of the two tables is there.** A field that its table refuses for this question or source is not there. A field that neither this text nor the format of the document names is refused.
- **Each field has exactly the permitted type and one of the permitted values.** True and false are not a text such as `"no"` and not a number such as `1`.
- **`null` is permitted only where the table says so.** Then the condition is not met: the independence is not declared, and the order was not kept.
- **Only the producer writes a value that the author left out.** It writes it before the lock. A reader never adds a value.
- **An outcome with a name that the [outcome table](#outcomes) does not have is a blank.** A planned case with no record has two blanks.

All other records are refused. If a line of the table [below](#refused-before-the-calculation) names the field, that code is used. If not, the code is `RECORD_FORM_INVALID`.
The field names inside the versions of goppi and eosa can be different. The rule is the same.

### Form of a value

The five values `error_per_direction`, `improvement_threshold`, `margin`, `harm_margin` and `maximum_case_drop_rate` are [decimal text](PAIRED_CASE_DECISION_V1.md#decimal-text) in the shortest form: no zeros at the end of the fraction, no point without a fraction, and no minus sign.
So `0.1` is accepted, and `0.10`, `0.0`, `-0`, `-0.1` and the number 0.1 without quotation marks are refused.
The message of `DECIMAL_TEXT` shows the form to write, for example: `Write "0.1".`

### Refused before the calculation

Check the conditions in the order of this table. Report the first code that applies.

| Code | Condition | Where |
| --- | --- | --- |
| `OUTCOME_MEANING_REQUIRED` | `one_means` is absent or has another value, in the plan, in the policy, or in the input. | Lock, record, policy |
| `OUTCOME_MEANING_MISMATCH` | The `one_means` of the policy is not the one of the input, or there is a `violation_value` and it does not agree. | When the two values are first read together |
| `COMPARISON_NEEDS_PASS_OUTCOMES` | `one_means` is `bad_event`, and the plan has a `question`, or a policy has `harm_margin`. | Lock, record, policy |
| `HARM_MARGIN_WITH_QUESTION` | One document has `harm_margin` and `question`. | Lock, record, policy |
| `QUESTION_REQUIRED` | A plan or its record has no `question`, or it has another value. | Lock, record |
| `CONTROL_ARM_NOT_ALLOWED` | The question is `non_regression`, and the plan has a third arm. | Lock, record |
| `DECIMAL_TEXT` | One of the five values does not have the shortest form. | Lock, record, policy |
| `ERROR_INVALID` | The error is absent in the record, or it is not in its range. | Lock, record |
| `IMPROVEMENT_THRESHOLD_INVALID` | The threshold is absent, or it is not in its range. | Lock, record |
| `MARGIN_REQUIRED` | The question is `non_regression`, and there is no `margin`. | Lock, record |
| `MARGIN_NOT_ALLOWED` | The question is `improvement`, and there is a `margin`. | Lock, record |
| `MARGIN_TOO_LARGE` | `margin` or `harm_margin` is above `0.2`. | Lock, record, policy |
| `MISSING_OUTCOMES_INVALID` | `missing_outcomes` is absent in the record or in a policy with `harm_margin`, or it has another value. | Lock, record, policy |
| `MINIMUM_PAIRS_INVALID` | `minimum_pairs` is not an integer of 1 or more, or it is there without the question `improvement`. | Lock, record, policy |
| `STAGES_REQUIRED` | The `source` is `goppi`, and the record does not have exactly the two stages `held_in` and `held_out`. A stage that did not run is there as `not_run`. | Record |
| `STAGES_NOT_ALLOWED` | The record has stages, and its `source` is `external` or `eosa`. | Record |
| `SCREEN_CLAIM_NOT_ALLOWED` | `screen_requires` has a name that is not `target_improvement` or `data_completeness`, or it has one of them and the question is `non_regression`. | Lock, record |
| `CASE_DROP_RATE_INVALID` | `held_in` requires `data_completeness`, and `maximum_case_drop_rate` is absent, or it is 1 or more. | Lock, record |
| `OUTCOMES_WITHOUT_EVALUATION` | A stage that is `not_run` or `closed` has outcomes in the record. | Record |
| `RECORD_FORM_INVALID` | The record breaks the [rule for its form](#form-of-a-record), and no other line of this table names the field. | Lock, record, policy |
| `GROUP_REQUIRED` | The plan has groups, and a case of any stage has no group. | Lock, record |
| `CASE_NOT_PLANNED` | The record has a case that the plan does not have, or more cases than the plan. | Record |
| `SLOT_RECORDED_TWICE` | The record has two outcomes for the same slot and the same repeat. | Record |
| `ONE_RUN_FOR_TWO_ARMS` | The two slots of a case name the same run, attempt, or receipt. | Record |
| `DECLINE_NOT_REACHABLE` | The question is `non_regression`, and no result of the planned units of `held_out` can be a confirmed decline at `d`. | Lock, record |
| `SCREEN_DOES_NOT_AGREE` | The recorded mark of the screen is not the calculated one. | Record. In eosa the check is `failed`. |

"Lock" is the lock of a plan of the new version. "Record" is each record of the new version, before its calculation. "Policy" is each time that eosa reads a policy of the new version.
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
| `other` | Each other reason, and a slot with no record (`no_record`) | blank | blank | blank | blank |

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

The conditions are in the order of the tables. Use the first line that applies. If a line reads more than one stage, look at `held_in` first and then at `held_out`. Go to the next line only if no stage meets the condition.
There is one exception: in the line for `stage_not_evaluated`, a closed stage comes first. If `held_in` is `not_run` and `held_out` is `closed`, the stage of the result is `held_out`.
So a confirmed decline of `held_out` comes before a closed stage, a refused blank, or a hidden decline of `held_in`.
The result has the name of the stage that decided it. The counts of a result are those of this stage.

### Stages

A record of goppi always has the two stages `held_in` and `held_out`, also if one of them did not run. An external test, and an input that eosa reads alone, has one stage. Stages there are a refusal.
Goppi gives no result for an external test yet: it shows the counts. Eosa uses the rules for one stage for its own input.

| Question | Main stage | Work of the other stage |
| --- | --- | --- |
| `non_regression` | `held_out` | A decline in `held_in` prevents `not_worse`, also if only the blanks or the stopped baselines make it a decline. A blank in `held_in` prevents it if `missing_outcomes` is `refuse`. A small loss in `held_in` that is no decline does not prevent it. |
| `improvement` | `held_in` | A decline in `held_out` gives `worse`. `better` also needs the three stage conditions below. |

A stage is `evaluated`, `closed` (it stopped before its evaluation) or `not_run`. The tables read outcomes only from evaluated stages. A record has no outcomes of the other stages.
`better` and `not_worse` always need the two stages of the plan evaluated. So a run that was paused after `held_in` cannot give one of them.
Goppi does not start `held_out` if `held_in` did not pass its [screen](#the-screen-of-held_in). Then the result shows the reason that `held_in` gives. The result tables have the exact conditions.

If there is one stage, it is the main stage, and there is no screen. Conditions 2 and 3 below then read this stage.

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

The screen decides if goppi goes on to `held_out`. It passes if each of its claims passes:

| Claim | When it is a part of the screen | It passes if |
| --- | --- | --- |
| `target_improvement` | `improvement`, and the plan requires it | `held_in` has `minimum_pairs` complete pairs, and `exceeds(blanks_against, d)` is true |
| `data_completeness` | `improvement`, and the plan requires it | The share of the planned cases of `held_in` with a blank is not above `maximum_case_drop_rate` of the plan |
| `held_in` does not prevent `not_worse` | `non_regression`, always | No line 2, 4, 5 or 6 of its table applies to `held_in` |
| Each other claim that the plan requires, and no critical failure | The two questions | The producer records it: `other_claims_passed`. The outcomes do not show it. |

- A plan with the question `non_regression` cannot require `target_improvement` or `data_completeness` for `held_in`. An improvement is not its question, and `missing_outcomes` already says what a blank does.
- `other_claims_passed` is false if one of these claims did not pass, was not measured, or is not known. It is also false if there was a critical failure, also if the plan does not require that claim.
- `screen_requires` names only the two calculated claims. Each other claim of the plan goes into `other_claims_passed`.
- Goppi and eosa calculate the screen again from the outcomes, the locked values and `other_claims_passed`. The recorded mark `passed` is never an input of a result.
- If the mark is different from the calculation, goppi refuses the record with `SCREEN_DOES_NOT_AGREE`, and the check of eosa is `failed`.

### A confirmed decline comes first

If the independence is declared, line 2 of the two tables comes before each other line. It gives `worse` for each evaluated stage, also if a blank is refused or the other stage is closed.

- **It stays true for each value of the blanks.** `blanks_for` already gives each blank the value that is best for the candidate: the candidate passes, and the baseline fails. Each other value removes an improved case or adds a worsened case. With that, a decline that is confirmed stays confirmed, because each table of the calculation goes in one direction.
- **Line 1 is before it.** Without a declared independence, the calculation has no meaning, so nothing is confirmed.
- **The chance of a wrong `worse`.** For one stage it is at most the error of the calculation rule, `0.05` for `non_regression`, if the real decline is not above `d`. With two stages there are two chances, so it is at most two times the error: `0.1` for `non_regression`. The limit is not divided between the stages. For two equal versions and `d = 0.05` it is much smaller. Example: each stage has 30 cases, and each case improves with a chance of 10% and gets worse with a chance of 10%. Then a wrong `worse` occurs in 0.5% of the tests.
- The second stage does not make a wrong `not_worse` more frequent: only `held_out` can give it, and `held_in` can only prevent it.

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
- Line 7 is after the lines that name the exact cause: a decline or a blank in `held_in`. So it applies only if `other_claims_passed` is false, for example after a critical failure.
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
| 7 | `met(blanks_against)` | `held_in` | `not_available` | `stopped_baseline_without_mixed_order` |
| 8 | `declines(blanks_against, d)` | Each evaluated | `unchanged` | `decline_with_blanks_counted` |
| 9 | `declines(strict, d)` | Each evaluated | `unchanged` | `decline_with_stopped_baseline_as_pass` |
| 10 | `exceeds(blanks_against, d)`, and `held_in` has fewer than `minimum_pairs` complete pairs | `held_in` | `unchanged` | `minimum_pairs_not_met` |
| 11 | `exceeds(blanks_against, d)`, and `held_in` did not pass its screen | `held_in` | `unchanged` | `held_in_screen_not_passed` |
| 12 | `exceeds(blanks_against, d)` in `held_in` | `held_out` | `unchanged` | `last_stage_not_positive` |
| 13 | All other conditions | `held_in` | `unchanged` | `improvement_not_met` |

- Line 6 always has the notice `depends_on_stopped_baseline`.
- In line 7 the order was not kept, or it is not known.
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

## Conclusion

Goppi and eosa use this table when goppi has a sealed result. A combination that is not in the table is a refusal.

| Result | Necessary conditions | Conclusion |
| --- | --- | --- |
| `better` for `improvement` | All required conditions are met, and the check of eosa is `passed` | A person must decide |
| `not_worse` for `non_regression` | All required conditions are met, and the check of eosa is `passed` | A person must decide |
| Each other result | | Refused |

- No result approves a change.
- The check of eosa has two values. Eosa calculates the result, the reason, the stage, the mark of the screen, the counts of each reading, and the notices again from the outcomes and the locked values of the record. The check is `passed` if all of them are the same, and `failed` if one is different. It never makes a better result.
- A `harm_margin` in a policy does not replace the locked values of the record.
- This text does not change the calculation of the gate for an agent that improves itself. The gate refuses each record of the new version, and each record with the question `non_regression`.

## Text below the conclusion

The first lines below the conclusion are, in this order:

1. The number of time limits of each version, also if it is zero, and the number of the other stopped or failed slots for each reason, if there is one. Example: `Time limits: new version 2, old version 3. No usable answer: old version 1.`
2. The number of blanks for each reason and arm, if there is one.
3. The question, the margin if there is one, the improvement threshold, the stage, the number of planned cases, the rule, and the number of units. Example: `Question: did it not get worse? Margin: 20 percentage points. Worse from: 5 percentage points. Stage: held_out. Planned cases: 30. Rule: single cases (30).`
4. The notices that apply.

So the number of the cases on which the old version stopped is directly below the conclusion, also in eosa alone.
If there is a second evaluated stage, its lines 1 and 2 are below, with its name.

### Notices

The notices for `non_regression` also apply to a policy with `harm_margin`. There, `d` and `m` are both `harm_margin`.

For the notices with `blocked`, `clear(X)` is true if the reading `X` alone gives `not_worse`: `declines(X, d)` is false in each evaluated stage, and `exceeds(X, -m)` is true in the main stage.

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
- `not_worse_not_reachable` is a notice at the lock. A producer shows it if the planned units of `held_out` cannot give `not_worse` when no case changes. With a margin of 0.2, this is the condition for 14 single cases or fewer. With a margin of 0 it always applies.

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
| `VERSION_ONLY_FOR_THE_GATE` | A person locks, starts, or continues a test with `goppi.measurement_policy.v2`, or calculates a conclusion with `statistics_synthesis_policy.v1`, and does not say that it is for the gate of an agent that improves itself. |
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
| `statistics_synthesis_policy.v2` | It has only cost and time. This text does not change it. |

- A new test with `goppi.measurement_policy.v2` is possible only for that gate. The person who locks the plan says so in the command, and goppi records it next to the plan. Goppi cannot see if it is true. For each other use, the message says what to change in the plan: write the new policy version, add `one_means`, `question`, and `improvement_threshold`, and for "did it not get worse?" add `margin`.
- A finished run with `goppi.measurement_policy.v2` can be shown, with the rule of its version, for each use.
- `statistics_synthesis_policy.v1` starts a calculation only for that gate too. The caller says so with one option of the command, `--for-self-improvement-gate`. Goppi uses the same name for its lock. Eosa cannot see if it is true. Without the option, eosa refuses the policy, says that it is the old rule, and says to write `statistics_synthesis_policy.v4` with `one_means` and, for a comparison, `harm_margin` as decimal text and `missing_outcomes`. The message also says to make the paired input and the ledger again, because version 4 refuses a ledger from version 1 of the paired input.
- With the option, the calculation and the JSON output do not change. In the text for a person, the line directly below the conclusion is: `This is the old rule of the self-improvement gate. For another test, use statistics_synthesis_policy.v4.` The program finds the rule in the result, so each command that shows a saved result has this line too.
- A saved result of `statistics_synthesis_policy.v1` can be shown without the option, because no command calculates it again. A new calculation from a saved ledger needs the option: eosa cannot see how old the test is.
- `statistics_synthesis_policy.v1` reads only ledgers from version 1 of the paired input. `statistics_synthesis_policy.v4` reads only ledgers from version 2. So no old rule judges a new record, and the new rule judges no old one.

**A test that was started with an earlier version and is not finished:** goppi refuses to continue it, also for the gate, because its lock does not say what the test is for. Finish it with the version that started it, or start a new test. The message says this, and the files stay as they are.

### The new policy of eosa

`statistics_synthesis_policy.v4` has the fields of version 1, the field `violation_rate.blanks` of [the limit on violations](STATISTICS_BLANKS_V1.md), and these differences:

| Field | Difference |
| --- | --- |
| `one_means` | New and required, also if the policy has no `harm_margin`. |
| `compare_versions.harm_margin` | Decimal text from `0` to `0.2`. Before: a number from 0 to below 1. |
| `compare_versions.missing_outcomes` | New. `count_against_candidate` or `refuse`. Required with `harm_margin`. |

```json
{"schema": "statistics_synthesis_policy.v4", "one_means": "pass",
 "compare_versions": {"harm_margin": "0.1", "missing_outcomes": "count_against_candidate"},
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
- If `other_claims_passed` of the screen agrees with the run. Eosa reads it. Goppi can see it only for its own runs.
- If the two arms were exchanged.
- If the time limit was chosen so that the old version stops.
- If a case was removed from the plan and from the record together, before eosa reads them.
- If the groups are true. One declared group of two cases selects the rule for groups for all cases, and that rule needs more changed cases. With 30 cases and `harm_margin` `0.1`, 8 worsened cases then give `needs_human_review` in the place of `reject`. The output shows the rule and the number of units.
- If an external test used the registered order. The programs compare only the numbers that the user gives.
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
- `harm_samples`: results of `harm_margin` in eosa alone, with the finding, the code, and the conclusion.
- `planning`: planned units, margin and improvement threshold, with the notice at the lock.
- `refused`: inputs that are refused before the calculation, with the code. `record_problem`, `control_arm` (a third arm) and `grouped` (the plan has groups) describe the record or the plan. They are not field names of a contract. `one_means_of_the_input` is there if a policy and an input are read together.
- `versions`: documents of other versions, with the code, or `null` if the document is read. `stated_for_the_gate` says if the lock or the command names the gate.
- `conclusions`: the conclusion table, one entry for each combination.
- `tables`: the arrays `required_improved` that the samples use.

In `outcomes`, each row has a baseline outcome, a candidate outcome, and the number of cases with this pair. A group sample has `groups`: each entry has the number of equal groups and the outcomes of one group.
Planned cases that have no row have two blanks with the reason `no_record`.
`stages` has the two stages with their state. `screen_requires` has the required claims of `held_in` that are calculated. An evaluated `held_in` has `screen` with the mark `passed` and with `other_claims_passed`. A sample without `stages` has one stage, and its `stage` is `null`. If the stage of the result was not evaluated, the rule, the units, the counts and the slots are `null`.
`mixed_order_kept` is true, false, or `null` for unknown. `source` is `goppi`, `external`, or `eosa`.

`scripts/comparison_question_reference.py` makes the file. It does not import eosa. It uses the reference calculations of the two calculation rules, and its own counts and its own order of the checks.
