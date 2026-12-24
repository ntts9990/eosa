# Comparison question v1

Status: specification and shared samples. No program implements it yet.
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
| `error_per_direction` | [Decimal text](PAIRED_CASE_DECISION_V1.md#decimal-text), above 0 and at most `0.05` | `0.05` if the author writes nothing. The producer writes the value into the locked record. A record can name it `alpha`. |
| `improvement_threshold`, `d` | Decimal text, `0 <= d < 1` | Required for each question. |
| `margin`, `m` | Decimal text, `0 <= m <= 0.2` | Required for `non_regression`. Refused for `improvement`. |
| `missing_outcomes` | `count_against_candidate` or `refuse` | `count_against_candidate` if the author writes nothing. The producer writes the value into the locked record. |
| Planned cases, and their groups | | From the plan. The outcomes never change them. |
| `independence_declared` | True, false, or unknown | For the cases, or for the groups. |

`margin` is the loss in the pass rate that the author accepts. `0.2` is 20 percentage points: two cases in ten.
`margin` and `improvement_threshold` are different values with different work. The margin decides only "not worse". The improvement threshold decides "better" and "worse".

### Refused before the calculation

| Code | Condition | Where |
| --- | --- | --- |
| `OUTCOME_MEANING_REQUIRED` | `one_means` is absent or has another value. | At the lock, and for each record of this version |
| `OUTCOME_MEANING_MISMATCH` | `one_means` does not agree with `violation_value`. | When the two values are first read together |
| `COMPARISON_NEEDS_PASS_OUTCOMES` | `one_means` is `bad_event`, and the plan has a `question`, or a policy has `harm_margin`. | At the lock, and for each record or policy of this version |
| `QUESTION_REQUIRED` | `question` is absent or has another value. | At the lock |
| `MARGIN_TOO_LARGE` | `margin` or `harm_margin` is above `0.2`. | At the lock, at the declaration of an external test, and when eosa reads a policy of the new version |
| `MARGIN_REQUIRED`, `MARGIN_NOT_ALLOWED` | The margin does not agree with the question. | At the lock |
| `TOO_MANY_CASES` | More than 200 planned cases in one stage are single independent units. | At the lock. The message names the rule for groups. |
| `DECLINE_NOT_REACHABLE` | The question is `non_regression`, and no result of the planned units can be "worse" at `d`. | At the lock |
| `CONTROL_ARM_NOT_ALLOWED` | The question is `non_regression`, and the plan has a third arm. | At the lock |
| `OUTCOME_NOT_DECIDED` | A slot has the outcome `asked`. | Before the calculation. The full record is refused. |
| `ONE_RUN_FOR_TWO_ARMS` | The two slots of a case name the same run, attempt, or receipt. | Before the calculation. The full record is refused. |

A decimal value that has another form is refused with the code `DECIMAL_TEXT`, as in the calculation rule. A margin of zero is `0`, and the threshold is then `0`. `-0` is refused.
A refusal is an input error. It is not a result, and it has no conclusion.

A reader checks these conditions again. It does not trust that the producer checked them.

### Kind of test

`one_means` says what the recorded value 1 is.

- `pass`: 1 means that the task was done. This is a test of right answers.
- `bad_event`: 1 means that a bad event occurred, for example that a secret was shown.

The names of the two arms, the word "failure", and the data do not show the kind. So the author must write it.
A policy with `violation_value` must agree: `pass` with `violation_value` 0, and `bad_event` with `violation_value` 1.

This version compares two versions only for `pass`. With `bad_event`, a larger value is worse, and the comparison would call an improvement a harm.
The message of `COMPARISON_NEEDS_PASS_OUTCOMES` says this, and it names the criterion to use: a limit on the number of bad events, `violation_rate.max_violations`.
[Blanks and the limit on violations](STATISTICS_BLANKS_V1.md) has the rules for that criterion. This text does not change them.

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
| `answer` | `agent_answer`: no answer that a grader can judge. This includes an empty answer. | stopped | fail | stopped | fail |
| `image` | `unplanned_image`: a wrong answer after the model opened an image itself, and the plan does not say that the model accepts images | blank | blank | blank | blank |
| `asked` | The agent asked a question and stopped | refused | refused | refused | refused |
| `other` | Each other reason, and a planned case with no record | blank | blank | blank | blank |

Each cell is a design decision. If a decision changes, change the cell here and make the samples again. Do not write the change into a program first.

For the outcome `asked`, a program refuses the record before the calculation with the code `OUTCOME_NOT_DECIDED`. This version has no class for it.
A producer must not write such a slot with a different reason.

### Readings

A reading gives each slot the value pass or fail. There are three readings. Only this table defines them:

| Class | Arm | `blanks_for` | `blanks_against` | `strict` |
| --- | --- | --- | --- | --- |
| pass | The two arms | pass | pass | pass |
| fail | The two arms | fail | fail | fail |
| stopped | Baseline | fail | fail | pass |
| blank | Candidate | pass | fail | fail |
| blank | Baseline | fail | pass | pass |

- `blanks_for` counts each slot as recorded and gives each blank the value that helps the candidate. It finds "worse" that no blank can remove.
- `blanks_against` counts each slot as recorded and gives each blank the value that does not help the candidate.
- `strict` also counts a stopped baseline as a pass. A baseline that stopped cannot help the candidate in this reading.

A case is improved if the baseline fails and the candidate passes. It is worsened if the baseline passes and the candidate fails. All other cases are the same.
No case is left out. The number of planned cases stays the same in each reading.

### Exceeds and declines

Two checks use the calculation rules. `X` is a reading and `t` is a threshold.

- `exceeds(X, t)`: the calculation rule gives `above` (cases) or `at_or_above` (groups) at the threshold `t`.
- `declines(X, t)`: the same check with the two arms of the reading exchanged, for `t >= 0`.

The planned units choose the rule for cases or the rule for groups, as in [step 1](PAIRED_CASE_DECISION_V1.md#calculation).
For groups, a reading gives each case one value. The net change of a group is its improved cases minus its worsened cases, and the lowest and the highest change of the group are both this number.
All other rules of this text are the same for cases and for groups.

## Result

### Question `non_regression`

Use the first line that applies:

| Order | Condition | Result | Reason |
| ---: | --- | --- | --- |
| 1 | The independence is not declared | `not_available` | `independence_not_declared` |
| 2 | `declines(blanks_for, d)` | `worse` | `decline_confirmed` |
| 3 | `missing_outcomes` is `refuse`, and a slot is a blank | `not_available` | `missing_outcome_refused` |
| 4 | `declines(blanks_against, d)` | `inconclusive` | `decline_with_blanks_counted` |
| 5 | `declines(strict, d)` | `inconclusive` | `decline_with_stopped_baseline_as_pass` |
| 6 | `exceeds(strict, -m)` | `not_worse` | `margin_met` |
| 7 | All other conditions | `inconclusive` | `margin_not_met` |

- Line 2 is before line 6. A confirmed decline inside the margin is `worse`, not `not_worse`.
- Lines 4 and 5 are necessary for the same reason. Without them, a blank in the place of a failure changes `worse` to `not_worse`. The example has 82 cases, `d = 0.05`, `m = 0.2`: 10 worsened cases are `worse`. If one of them is a blank, line 2 does not apply, and the margin is met.
- `inconclusive` is never shown as "unchanged" or "the same". It says that the test does not answer the question.
- `not_worse` does not say that the two versions are equal, and not that the candidate is better.

### Question `improvement`

| Order | Condition | Result | Reason |
| ---: | --- | --- | --- |
| 1 | The independence is not declared | `not_available` | `independence_not_declared` |
| 2 | `declines(blanks_for, d)` | `worse` | `decline_confirmed` |
| 3 | `missing_outcomes` is `refuse`, and a slot is a blank | `not_available` | `missing_outcome_refused` |
| 4 | `exceeds(strict, d)` | `better` | `improvement_met` |
| 5 | `exceeds(blanks_against, d)`, and the test kept the registered mixed order | `better` | `improvement_met` |
| 6 | `exceeds(blanks_against, d)` | `not_available` | `stopped_baseline_without_mixed_order` |
| 7 | All other conditions | `unchanged` | `improvement_not_met` |

- Line 5 always has the notice `depends_on_stopped_baseline`.
- In line 6 the order was not kept, or it is not known.
- The mixed order has no effect on `non_regression`, because `strict` does not use a stopped baseline to help the candidate. The record still says if the order was kept.

### Stages

A producer with more than one stage answers `non_regression` from the stage `held_out`. A decline in `held_in` that line 2 finds gives `worse`, as for `improvement`.
A producer can have more conditions on its stages for `better`. They can only change `better` to a different result. They are in the contract of the producer.

## Harm margin in eosa alone

A policy of eosa has `harm_margin` and no question. It uses the same table with `d = harm_margin` and `m = harm_margin`:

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
- A stopped baseline alone never gives a `reject`. An outage can stop the two versions, and two equal versions must not be rejected for it. A person decides, and the output shows the number.
- `harm_margin` has no improvement threshold. So this criterion does not find a decline inside the margin. The output says so.
- With 30 cases and `harm_margin` `0.1`, 8 worsened cases and no improved case give `reject`, and 7 do not. 7 worsened cases and one blank of the candidate on a case that the baseline passed also give `reject`.

## Conclusion

Goppi and eosa use this table when goppi has a sealed result. A combination that is not in the table is a refusal.

| Result | Necessary conditions | Conclusion |
| --- | --- | --- |
| `better` for `improvement` | All required conditions are met, and the check of eosa is `passed` or `worsening_not_assessed` | A person must decide |
| `not_worse` for `non_regression` | All required conditions are met, and the check of eosa is `passed` | A person must decide |
| Each other result | | Refused |

- No result approves a change.
- The gate for an agent that improves itself accepts only `better` for `improvement`. It refuses each record with the question `non_regression`. It also refuses a record with a blank.
- eosa calculates the result, the reason, the counts of each reading, and the notices again from the outcomes. It refuses the record if one of them is different. It never makes a better result.
- The check of eosa for a goppi record uses the locked values of the record. A `harm_margin` in a policy does not replace them.

## Text below the conclusion

The first lines below the conclusion are, in this order:

1. The question, the margin if there is one, the improvement threshold, the number of planned cases, and the number of groups if there are groups. Example: `Question: did it not get worse? Margin: 20 percentage points. Planned cases: 30.`
2. The number of time limits of each version, also if it is zero. Example: `Time limits: new version 2, old version 3.`
3. The number of the other stopped or failed slots for each reason and arm, and the number of blanks for each reason and arm, if there is one.
4. The notices that apply.

| Notice | Condition | What the text says |
| --- | --- | --- |
| `depends_on_stopped_baseline` | The result is `better` by line 5 | The result depends on cases on which the old version stopped. Run the test again. |
| `blocked_by_stopped_baseline` | The question is `non_regression`, the result is `inconclusive`, and lines 4 to 7 give `not_worse` if each `strict` is replaced by `blanks_against` | The old version stopped on some cases, and so there is no answer. Remove the cause, or run a new test with a higher limit. |
| `blocked_by_blanks` | The question is `non_regression`, the result is `inconclusive`, a slot is a blank, and lines 4 to 7 give `not_worse` if each blank has the value of `blanks_for` | Missing outcomes prevent an answer. The numbers are above. |
| `weak_baseline` | The result is `not_worse`, and the number of baseline passes is at most `m * n` | The old version passes no more cases than the margin permits it to lose. So this result is possible also if the new version passes no case. |
| `failure_without_reason` | The test is external, or eosa reads its own input, and a slot has the outcome `fail` | A failure without a reason can be a time limit. The programs cannot see this. |
| `order_not_kept` | The test did not keep the registered mixed order, or this is not known | The two versions did not run in the registered mixed order, or this is not known. |

- `n` is the planned number of cases. A baseline pass is a recorded `pass`. The comparison with `m * n` uses decimal numbers.
- A notice never changes the result or the conclusion.
- At the lock, a producer warns if the planned units cannot give `not_worse` also when no case changes. With a margin of 0.2 and an error of 0.05, this is the condition for 14 cases or fewer.

## Old versions

- A plan, a record, or a policy that was made before this version keeps its version, its bytes, its digest, and its result. No program gives it a value for `one_means`, `question`, or a new limit.
- A plan without `question` is read with the rules of its own version. It is never read as `non_regression`. An old margin above 0.2 stays valid in an old plan or policy.
- The new rules apply only to a new version of the plan, the declaration, the record, or the policy. The next eosa policy is `statistics_synthesis_policy.v4`.

`statistics_synthesis_policy.v4` has the fields of version 3 with these differences:

| Field | Difference from version 3 |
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

| Input | Versions 1 and 3 | Version 4 |
| --- | --- | --- |
| Error of the comparison | 0.025 in each direction | 0.05 in each direction |
| Independent cases | The limits of the rule for groups with one case in each unit | The rule for cases |
| 30 cases, margin 0.1, only worsened cases | `reject` from 14 | `reject` from 8 |
| A time limit, a budget limit, or no answer in the comparison | No finding: the case has no complete pair | The class of the [outcome table](#outcomes) |
| A build failure | The paired input has no value for it | The new reason `agent_build` in a new version of the paired input |
| A blank in the comparison | No finding | Counted against the candidate, or refused |
| Groups | No finding, because the ledger has only the total change | The rule for groups. The ledger needs the outcomes of each group. |
| More than 200 independent cases | A finding is possible | Refused. Use groups, or an old policy version. |

Version 2 of the policy has only cost and time. It does not change.
The significance test and the resampling interval of `statistics-paired` stay a description of the complete pairs. They never decide a result of this text.

## What belongs together

A release of goppi or eosa has all of these parts or none of them:

1. The outcome table, the three readings, and the two result tables, as one function for each program. Each command that shows one of these results uses that function.
2. The refusals before the calculation, at each place where a plan, a declaration, a record, or a policy enters.
3. The kind of test, and the new reasons in the paired input.
4. The conclusion table and the notices.
5. The new versions of the records and policies, and the readers of the old versions.
6. The shared samples as a test in the two programs, from the same file.

## What the programs cannot see

- If a person wrote the question, the margin, or the policy after the outcomes of an external test or of a test that only eosa reads. Goppi can see this only for its own runs.
- If `one_means` is true. The programs compare it only with `violation_value`.
- If a failure without a reason was a time limit, or if a blank was written as a time limit. For the baseline, a false time limit in the place of a blank can change `reject` to `needs_human_review` in eosa alone.
- If the time limit was chosen so that the old version stops.
- If a case was removed from the plan and from the record together, before eosa reads them.
- If an external test used the registered order. The programs compare only the numbers that the user gives.
- If two records with different names are copies of one run.
- If the cases are independent. The author declares it.
- If a version gets worse by a small amount in each of many tests. Each test can be `not_worse`. Compare with the first version from time to time.

## Basis

- The error of `not_worse` is the error of the calculation rule at `-m` in the reading `strict`. That rule says [what is mathematics and what is a search](PAIRED_CASE_DECISION_V1.md#definition-and-basis). A search is not a proof.
- The limit of 5% is for the values that `strict` gives. If a version really stops on a case, a stop counts as a failure of the candidate. It counts as a pass of the baseline, so this reading can only make `not_worse` less frequent.
- A blank in the place of an outcome never changes a result to `better` or `not_worse`, and in eosa alone never removes a `reject`. The reason is the direction of the readings: the blank has the worse value in `blanks_against` and `strict`, and each table of the calculation goes in one direction. This is not true with `strict` replaced by another reading in lines 5 and 6.
- The cost is large if the old version stops often. With 30 cases and a margin of 0.2, two equal versions with a pass rate of 90% that both stop on three cases get `not_worse` in 12% of the tests. Without the stops it is about 70%.

## Shared samples

[`samples.json`](../../fixtures/conformance/comparison-question-v1/samples.json) is test material. No command reads it. Goppi uses a copy with the same bytes.

- `samples`: results for a question. `input` has the locked values and the outcomes. `expected` has the counts of each reading, the number of stopped or failed slots and of blanks for each arm, the result, the reason, and the notices.
- `harm_samples`: results of `harm_margin` in eosa alone, with the finding, the code, and the conclusion.
- `refused`: inputs that are refused before the calculation, with the code. `cases_with_one_run_for_two_arms` and `control_arm` describe the record or the plan. They are not field names of a contract.
- `conclusions`: the conclusion table, one entry for each combination. `eosa_check` has the value `failed` for each other result of the check of eosa.
- `tables`: the arrays `required_improved` that the samples use.

In `outcomes`, each row has a baseline outcome, a candidate outcome, and the number of cases with this pair. A group sample has `groups`: each entry has the number of equal groups and the outcomes of one group.
Planned cases that have no row have two blanks.
`mixed_order_kept` is true, false, or `null` for unknown. `source` is `goppi`, `external`, or `eosa`.

`scripts/comparison_question_reference.py` makes the file. It does not import eosa. It uses the reference calculations of the two calculation rules, and its own counts and its own order of the checks.
