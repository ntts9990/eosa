# Statistics ledger and synthesis v1

Status: implemented in `eosa statistics-ledger`.
Contracts: `statistics_ledger.v1`, `statistics_synthesis_policy.v1`, and `statistics_synthesis.v1`.
The case-by-repeat method also uses `statistics_case_repeat_input.v1` and `statistics_case_repeat_reliability.v1`.

This step follows [statistics method selection v1](STATISTICS_SELECTION_V1.md).
Each selected method runs on its own. The ledger records every result.
The synthesis reads only the ledger and gives one conclusion.
The conclusion is `reject` or `needs_human_review`. The synthesis cannot approve a change.
`evidence_state` tells if a review has met criteria or evidence that is too weak. See [Evidence state](#evidence-state).

## Procedure

1. Write the shape-only declaration before the run, with no unavailable outcome. Run `eosa statistics-select` on it.
   Do not change it after the run, also if some outcomes are unavailable. See [Counted outcomes](#counted-outcomes).
2. Write the synthesis policy with the criteria: the harm margin and the limit on violations. Do this before results exist.
   A version 4 policy also says how blanks count against the limit. See [blanks and the limit](STATISTICS_BLANKS_V1.md).
3. Run each selected command (`statistics-paired`, `statistics-bounds`, `statistics-rare`) on the same input file. Keep each `--json` output in its own file.
   For the case-by-repeat rule of `judge_reliability`, run `eosa statistics-ledger --case-repeat scores.json --json` on the score table.
   See [case-by-repeat method](STATISTICS_CASE_REPEAT_METHOD.md).
4. Record the results in one ledger:

   ```sh
   eosa statistics-ledger --declaration declaration.json \
     --result paired.json --result bounds.json --result rare.json --json > ledger.json
   ```

5. Write the synthesis from the ledger:

   ```sh
   eosa statistics-ledger --ledger ledger.json --policy synthesis-policy.json --json
   ```

In step 4, `--run-statement FILE` is optional. It records what the operator states about the run: if the plan was followed, and how often the changed code ran.
eosa does not check the statement, and it changes no result. See [run statement](STATISTICS_RUN_STATEMENT_V1.md).

The `--policy` option is optional. Without a policy, no criterion is registered. The conclusion is `needs_human_review`, and the evidence state is `no_criterion_registered`.
`--result` and `--policy` belong to different modes. eosa refuses `--result` with `--ledger`, and `--policy` with `--declaration` or `--case-repeat`.
eosa also refuses `--run-statement` without `--declaration`.
For a multiverse, give one `--ledger` for each declared choice. See [Multiverse](#multiverse).

## Command profiles

`statistics-ledger` serves the profiles below. Its existing entry points are listed
in both capability catalogs. Use `eosa capabilities --schema-version v2 --json`
to discover command registrations beyond the v1 catalog.

| Profile | Options | Output |
| --- | --- | --- |
| `assemble` | `--declaration`, `--result` | `statistics_ledger.v1` |
| `assemble-with-run-statement` (v2 catalog only) | `--declaration`, `--run-statement`, `--result` | The ledger version of the declaration |
| `synthesis` | `--ledger`, optional `--policy` | `statistics_synthesis.v1` |
| `multiverse-synthesis` | `--ledger` (one for each choice), `--policy` | `statistics_synthesis.v1` |
| `case-repeat-reliability` | `--case-repeat` | `statistics_case_repeat_reliability.v1` |
| `assemble-with-outcome-counts-or-all-reasons` (v2 catalog only) | `--declaration`, `--result` or `--checklist` | `statistics_ledger.v6`; `v7` for cost and time |
| `synthesis-with-outcome-counts-or-all-reasons` (v2 catalog only) | `--ledger`, optional `--policy` | `statistics_synthesis.v4`; `v5` for cost and time |
| `assemble-from-input-v2` (v2 catalog only) | `--declaration`, `--result` | `statistics_ledger.v9` |
| `synthesis-of-the-comparison-question` (v2 catalog only) | `--ledger`, optional `--policy` | `statistics_synthesis.v7` |

eosa writes the versions of the last two rows only for results from version 2 of the paired input. See [the ledger from version 2 of the paired input](#the-ledger-from-version-2-of-the-paired-input).
eosa writes the versions of `assemble-with-outcome-counts-or-all-reasons` and `synthesis-with-outcome-counts-or-all-reasons` only if they have content: counted outcomes that a locked declaration does not have, or a result with two or more reasons.
In all other cases the version stays the same as before, and the bytes too, with one exception: an `undetermined` goal now lists each code that applies. For example, a violation result for the baseline arm can have `LIMIT_CANNOT_BE_EXCEEDED` after `VIOLATION_ARM_NOT_CANDIDATE`. eosa 0.0.6 cannot read the new versions.

## Ledger

The ledger holds the declaration document, its identity, and the selection that eosa computes again from it.
The ledger has one entry for each selected method, in selection order. Each entry has these fields:

| Field | Meaning |
| --- | --- |
| `rule`, `goal`, `method`, `command`, `result_schema` | The decision-table row. The method identity includes its version, for example `paired_case_mean_percentile_sign_flip.v1`. |
| `randomness` | `caller_supplied_resampling_indices` for `statistics-paired`, and for a `statistics-rare` or `statistics-judge` result that used `--cluster-policy`. The indices are in the `--policy` file for `statistics-paired`, and in the `--cluster-policy` file for the other two. Else `none`. `seed` is `null`; no registered method uses a seed. |
| `state`, `reason` | `recorded`, or `not_measured` with `result_not_supplied`. eosa does not fill a missing result from another method. |
| `input_identity` | The `source.identity` of the result. |
| `policy_sha256` | The hash of the `--policy` file in the result, or `null` for `statistics-bounds`, `statistics-cost`, and the case-by-repeat result, which use no policy. The hash of a `--cluster-policy` file is only in the result, in `policy.resampling_file_sha256`. |
| `result_file_sha256` | The SHA-256 of the result file bytes. |
| `result_digest` | The `eosa-canonical-json/v1` digest of the embedded result. |
| `result` | The result object, unchanged. |

A ledger can also have the optional member `run_statement`. A ledger without it stays valid. The [run statement](STATISTICS_RUN_STATEMENT_V1.md) contract gives its fields and refusals.

The results of `statistics-paired`, `statistics-bounds`, and `statistics-rare` read the same paired input.
They must have one `source.identity` and one stage and split. The ledger `input_identity` is that identity, or `null` if the ledger has none of these results.
The case-by-repeat result reads a separate score table. Its entry keeps its own `input_identity`. Its randomness is `none`.

eosa refuses the results in these conditions:

| Reason | Error code | Condition |
| --- | --- | --- |
| `UNSUPPORTED_RESULT_SCHEMA` | `INVALID_INPUT` | The result is not one of the registered result contracts. `schema_failure.expected` names the contracts that the ledger accepts. |
| `CASE_REPEAT_SOURCES_MISMATCH` | `INVALID_INPUT` | A case-by-repeat result does not have one row for each source in the order of its design. The command refuses this result when it checks the result contract. The pure ledger function refuses it with this reason. |
| `METHOD_NOT_SELECTED` | `INPUT_BINDING_MISMATCH` | The selection refused the method of the result, or did not consider it. |
| `DUPLICATE_METHOD_RESULT` | `INPUT_BINDING_MISMATCH` | Two results are for the same method. |
| `RESULT_INPUT_IDENTITY_MISMATCH` | `INPUT_BINDING_MISMATCH` | The results have different `source.identity` values. |
| `RESULT_SELECTION_MISMATCH` | `INPUT_BINDING_MISMATCH` | The results have different stage or split selections. |
| `PAIRED_COUNTS_MISMATCH` | `INPUT_BINDING_MISMATCH` | The transitions of the paired result do not agree with its own counts, effect, or direction, or with the missingness bounds. This includes a bound that is not its numerator divided by the planned cases. It also includes a violation result for the planned cohort with counts that cannot occur with the paired result of the same input. With the missingness bounds in the ledger, only one count is possible for each number of unavailable outcomes. |
| `COST_COVERAGE_MISMATCH` | `INPUT_BINDING_MISMATCH` | The coverage of a cost or time interval is not the coverage for its number of runs and the recorded `confidence`. |
| `DECLARATION_COUNTS_MISMATCH` | `INPUT_BINDING_MISMATCH` | The planned cases, complete cases, or unavailable slots in a result differ from the declaration. For the case-by-repeat result: the cases differ from `planned_cases`, or the repeats differ from `runs`. For the known-label, stratum-rate, and rare-violation results: the unavailable counts cannot occur with the declared complete cases and unavailable slots. If the declaration states no unavailable outcome, the counted outcomes replace the declared ones in this check. |
| `RESULT_BLANKS_MISMATCH` | `INPUT_BINDING_MISMATCH` | The numbers of failures, blanks, or reasons in a violation result from version 2 of the paired input do not agree with each other. This includes a result with a blank in the counted arm that is `measured` or has a value in `upper_without_blanks`. A disagreement with the paired result of the same input gives `PAIRED_COUNTS_MISMATCH`. |
| `RESULT_COUNTS_MISMATCH` | `INPUT_BINDING_MISMATCH` | The declaration states no unavailable outcome, and two results count different complete cases or unavailable slots. |
| `RESULT_REASONS_MISMATCH` | `INPUT_BINDING_MISMATCH` | The list of reasons in a paired result does not start with its `reason`, or it is not in the fixed order. For a grouped result, this includes `test_reasons`, which has the same reasons and can end with `cluster_sign_flip_invariance_unasserted`. It also includes a list that does not agree with the counts of the result for `primary_unavailable`, `insufficient_cases`, or `no_between_cluster_resampling`. The result does not record its policy assumptions, so eosa cannot check the reasons that end with `_unasserted`. |

### Counted outcomes

The planned cases, strata, clusters, repeats, and runs are known before the run. They must match in each case.
The number of unavailable outcomes is not known before the run. The declaration decides how eosa compares it:

| Declaration | Comparison |
| --- | --- |
| `unavailable_slots` is 0 | eosa treats it as written before the run. The results, or the checklist table, can count unavailable outcomes. All checks and answers use the counted numbers. |
| `unavailable_slots` is more than 0 | eosa treats it as written after the run. The numbers must match exactly. |

eosa cannot know when a person wrote the declaration. In this document, a locked declaration is one that states no unavailable outcome.
If the counted numbers are not the declared ones, the ledger has the member `outcome_counts`:

| Field | Meaning |
| --- | --- |
| `declared` | `complete_cases` and `unavailable_slots` of the declaration. |
| `counted` | The same numbers from the results, or `null`. It is `null` if there are unavailable outcomes, but no result counts the two arms of all planned cases. A violation result counts one arm, and a known-label result counts two strata. |
| `refused_methods` | Each method that the declaration selects, but that the counted numbers do not permit, with its codes. For example, one complete pair is too few for `statistics-paired` (`INSUFFICIENT_PAIRS`). The synthesis reads this method as refused, and `refusal_details` explains it. The top-level `refused_methods` lists only the methods that the declaration itself does not permit. |

The synthesis shows the same member, and each analysis choice of a multiverse has its own. The text views show the numbers side by side.
With the same counted numbers, a locked declaration never gives a better answer than a declaration that states them: the conclusion and the evidence state are the same.
A blank never makes a limit or a margin look met. But if it is in the place of a failure, `reject` can become `needs_human_review`, for example with `MISSINGNESS_CAN_FLIP`.
A version 4 policy with `"blanks": "count_as_failures"` prevents this for the limit on violations. Its `missing_outcomes` is the rule for the harm margin. See [blanks and the limit](STATISTICS_BLANKS_V1.md).
If only one arm is counted and the blanks are in the other arm, no result shows them, so eosa cannot show them either. A result of `statistics-rare` from version 2 of the paired input counts the two arms, so it shows them.

## Synthesis input checks

Before the synthesis, eosa checks the ledger again. eosa checks the declaration, the selection, and each embedded result against their contracts.
Then eosa does these checks. A failed check is an `INPUT_BINDING_MISMATCH` error, and eosa writes no report.

| Reason | Condition |
| --- | --- |
| `DECISION_TABLE_MISMATCH` | The ledger uses a different decision table digest. |
| `LEDGER_SELECTION_MISMATCH` | The selection is not the selection of the declaration. |
| `LEDGER_ENTRIES_MISMATCH` | The entries do not agree with the selected rules or with their results. This includes a `randomness` value that is not the value of the rule. |
| `LEDGER_ENTRY_DIGEST_MISMATCH` | An embedded result does not have its recorded digest. |
| `RESULT_INPUT_IDENTITY_MISMATCH`, `DECLARATION_COUNTS_MISMATCH`, `RESULT_COUNTS_MISMATCH`, `RESULT_BLANKS_MISMATCH`, `RESULT_REASONS_MISMATCH`, `PAIRED_COUNTS_MISMATCH`, `COST_COVERAGE_MISMATCH` | As for the ledger. |
| `LEDGER_OUTCOME_COUNTS_MISMATCH` | `outcome_counts` is not what the declaration and the results give, or the ledger version does not agree with its content. |
| `CASE_REPEAT_SOURCES_MISMATCH` | As for the ledger. This check gives `INVALID_INPUT`. |
| `RUN_STATEMENT_DIGEST_MISMATCH`, `RUN_STATEMENT_DECLARATION_MISMATCH` | The recorded run statement was changed, or it names a different declaration. |

These checks find changes that make the ledger inconsistent. They do not authenticate the ledger.
For example, eosa cannot check the two ends of a cost or time interval, because the result does not record the ranks or the single run values. eosa cannot know of a case that is in no input and in no declaration.
eosa cannot find a changed violation count that the other results still permit. This is possible if the ledger has no missingness bounds, if the number of unavailable outcomes of the arm also changed, or if the design is grouped, because the grouped paired result does not record the counts that this check needs.
A synthesis file is not authenticated either, and its schema does not check that a finding agrees with its interval.

`render-report` refuses a synthesis without `evidence_state` with the reason `SYNTHESIS_MUST_BE_MADE_AGAIN_FROM_LEDGER`. Such a file has the findings of earlier rules. Do not add the field to the file. Make the synthesis again from the same ledger and policy.
A case-by-repeat result from before the name `no_registered_criterion` is refused with `SCHEMA_VALIDATION_FAILED` at `/limitations`, also in a ledger. Run `--case-repeat` again on the score table, and make the ledger again.

If eosa refuses an older ledger, do these steps:

1. Keep the original ledger file and its SHA-256. Do not overwrite the file.
2. Make the ledger again and write it to a new path. Use the reason of the refusal:

   | Reason | Cause | How to make the ledger again |
   | --- | --- | --- |
   | `DECISION_TABLE_MISMATCH` | The decision table changed. | Use the same declaration and results. |
   | `SCHEMA_VALIDATION_FAILED` | A result in the ledger was made under an older contract. The old result file is refused with the same reason. | Produce each refused result again with the current command. Use its original input, groups, and policy files, and write the result to a new path. Then use the same declaration, the new results, and the results that are still accepted. |

   For a ledger that binds a checklist, give the same `--checklist` file when you make the ledger and when you read it.
3. Review the selection and the conclusion again. A changed decision table can select or refuse different methods, and a new result can hold other values or limits, so the earlier conclusion does not carry over.

## The ledger from version 2 of the paired input

`statistics_ledger.v9` records only results from version 2 of the paired input. Each of them has two new members:

| Member | Content |
| --- | --- |
| `paired_input` | The version of the input, what the recorded value 1 is, if the mixed order was kept, and where the test ran. All results of one ledger have the same values, and the ledger shows them. |
| `outcomes` (paired and grouped comparison only) | The number of cases for each pair of outcomes, in each planned unit. Equal units are one row with a count. It has no case names. |

eosa counts each number of the results again from `outcomes` when it makes or reads the ledger. It refuses a ledger in which one of them is different.
The ledger can include the paired result also if the decision table refuses it only for `INSUFFICIENT_PAIRS`, because version 4 of the policy uses the outcomes and not the interval.

`statistics_synthesis_policy.v4` is the policy for this ledger. [The comparison question](COMPARISON_QUESTION_V1.md#the-new-policy-of-eosa) has its fields and [its rule](COMPARISON_QUESTION_V1.md#harm-margin-in-eosa-alone). In `statistics_synthesis.v7`:

- The goal `compare_versions` has `comparison` in place of `decision_interval`: the result and its reason, the calculation, the number of units, the changed cases of each reading, the stops and the blanks of each arm, the notices, and the locked values.
- The other intervals and tests describe the difference. They decide nothing.
- `limitations` has `external_test_not_a_comparison_result` if the test ran outside goppi.
- In a multiverse, the goal rejects if each choice rejects. The finding is the common one. It is `harm_with_blanks` if the choices have different findings of harm. If not each choice rejects, the goal does not reject, and different findings or conclusions give `MULTIVERSE_UNSTABLE`. The limit on violations keeps the rule of [Multiverse](#multiverse).

## Synthesis policy

This section is about `statistics_synthesis_policy.v1`. It is only for the gate of an agent that improves itself: eosa calculates with it only with the option `--for-self-improvement-gate`, and it reads only ledgers from version 1 of the paired input. Version 3 of the policy was in no release and is not read; for a new test, use `statistics_synthesis_policy.v4` (which adds `one_means`, and `blanks` for a limit). See [blanks and the limit](STATISTICS_BLANKS_V1.md).

| Field | Value | Criterion that fails |
| --- | --- | --- |
| `compare_versions` | `null`, or `{"harm_margin": m}` with `0 <= m < 1` | Harm: the candidate is worse than the baseline by more than `m`. |
| `violation_rate` | `null`, or `{"max_violations": k}` with `0 <= k` | Limit: the candidate arm has more than `k` observed violations. The result must count the candidate arm. |

"Harm" is the word for the comparison of the two versions only. A limit compares one count with a registered number. It does not compare the candidate with the baseline.
A criterion in the policy applies only to a goal of the declaration. A criterion for a goal that the declaration does not have applies to no goal.
No evidence decides such a criterion. So the conclusion has the reason `CRITERION_WITHOUT_GOAL`, and the evidence state is `evidence_insufficient` if no criterion failed.

The policy can also have these optional fields. Register them before results exist.

| Field | Value | Meaning |
| --- | --- | --- |
| `multiverse` | `null`, or `{"primary": id, "choices": [id, ...]}` with 2 to 8 unique choice IDs | The declared analysis choices. `primary` names the primary choice. See [Multiverse](#multiverse). |
| `test_family` | `null`, or 1 to 16 unique `{"choice": id, "rule": "compare_versions.paired_common.v1"}` members | The Holm test family. See [Holm test family](#holm-test-family). |

A choice ID has 1 to 32 characters: a lowercase letter, then lowercase letters, digits, or `_`.
Without a `multiverse` block, the one ledger is the choice `primary`.

A policy change can change the conclusion for the same ledger. For example, a higher `max_violations` can turn `reject` into `needs_human_review`.
Before you change a policy, keep the earlier policy file, the earlier synthesis file, and the SHA-256 of each file.
Treat the changed policy as a new edition: write its synthesis to a new path and state what changed and why. The synthesis records the policy hash in `policy.file_sha256`, but it does not compare that hash with an earlier policy.

The effect direction is candidate minus baseline. A negative effect means that the candidate passes fewer cases. This is true only if the outcome value 1 means correct, so do not register `harm_margin` if 1 means a bad event. For such a test, use `violation_rate.max_violations` with `"violation_value": 1` in the `statistics-rare` policy instead. The two criteria answer different questions: `max_violations` checks whether the candidate's bad-event count is above the limit, not whether the candidate became worse than the baseline.

## Conclusion rules

eosa applies these rules in a fixed order. The same ledger and policy bytes give the same report bytes.

For `compare_versions` with margin `m`, eosa computes one decision interval from the recorded pair counts. See [Paired decision interval](#paired-decision-interval).

| Condition | Goal finding | Code |
| --- | --- | --- |
| The decision interval high end is less than `-m` | `harm_established` | `HARM_PAIRED_DIFFERENCE_BELOW_MARGIN` |
| The decision interval low end is `-m` or more | `no_harm_found` | none |
| `-m` is in the decision interval, and the number of independent units is too small for one of the two findings | `undetermined` | `INSUFFICIENT_INDEPENDENT_UNITS` |
| `-m` is in the decision interval, and there are enough units for the two findings | `undetermined` | `INTERVAL_CROSSES_MARGIN` |
| A needed method was refused, or its result names an unasserted assumption | `undetermined` | `PRECONDITION_FAILED` |
| A needed method has no result, or its result is `not_measured` | `undetermined` | `METHOD_NOT_MEASURED` |
| The paired result is not usable, and the missingness bounds are on the two sides of `-m` | `undetermined` | `MISSINGNESS_CAN_FLIP`, after the code of the paired result |

Both `statistics-paired` and `statistics-bounds` are needed methods.
If an outcome is missing, the paired result is `not_measured`, and there is no finding.
That result names each reason that blocks it: the missing outcome and each assumption that the operator did not assert. See [version 3 of the paired result](STATISTICS_COMMON_REASONS_V3.md). The goal then has `PRECONDITION_FAILED` and `METHOD_NOT_MEASURED`.
A paired result of eosa 0.0.6 names only the first reason. The ledger cannot show the others. Run `statistics-paired` again on the same input and policy files to see them.
A goal can have more than one code. Each code occurs one time only.

Read `finding` and `codes` in the JSON to separate the results:

| Result | `conclusion` | `finding` | `codes` |
| --- | --- | --- | --- |
| Harm is established | `reject` | `harm_established` | `HARM_PAIRED_DIFFERENCE_BELOW_MARGIN` |
| Not decided: the interval crosses `-m` | `needs_human_review` | `undetermined` | `INTERVAL_CROSSES_MARGIN` |
| Not decided: too few independent units | `needs_human_review` | `undetermined` | `INSUFFICIENT_INDEPENDENT_UNITS` |
| No harm is found | `needs_human_review` | `no_harm_found` | none |

`no_harm_found` says only that the expected difference is at or above `-m`. No finding says that the candidate is better.
`INSUFFICIENT_INDEPENDENT_UNITS` says only that the evidence does not decide if the candidate is worse by more than `m`. The interval can still show a change in one direction. For example, if 7 of 7 cases change from pass to fail and `m = 0.1`, the interval is -100% to -6.8%.
Grouped version 1 paired inputs and results are not read any more (`VERSION_NOT_READ`); use version 2 of the paired input (`goppi_eosa.paired_binary_common_input.v2`) and `statistics_synthesis_policy.v4` for grouped comparisons.

For `violation_rate` with limit `k`, the first row that applies decides the finding. An `undetermined` goal also has the codes `PRECONDITION_FAILED`, `LIMIT_CANNOT_BE_EXCEEDED`, and `MISSINGNESS_CAN_FLIP` of the later rows that apply. A result that counts one stratum is not compared with the limit, so it adds only `VIOLATION_ARM_NOT_CANDIDATE`. An `undetermined` goal never has the code of a failed criterion:

| Condition | Goal finding | Code |
| --- | --- | --- |
| The result counts an arm that is not the candidate | `undetermined` | `VIOLATION_ARM_NOT_CANDIDATE` |
| The result states `independent_units_unasserted` or `independence_unasserted`, or the method was refused | `undetermined` | `PRECONDITION_FAILED` |
| The result counts one stratum only | `undetermined` | `PRECONDITION_FAILED` |
| The method has no result | `undetermined` | `METHOD_NOT_MEASURED` |
| Observed violations are more than `k` | `limit_exceeded` | `VIOLATIONS_ABOVE_LIMIT` |
| `k` is equal to or above the number of planned cases | `undetermined` | `LIMIT_CANNOT_BE_EXCEEDED` |
| Observed violations are `k` or less, and worst-case violations are more than `k` | `undetermined` | `MISSINGNESS_CAN_FLIP` |
| Worst-case violations are `k` or less | `limit_not_exceeded` | none |

A result that counts one stratum of another arm gives both codes.
The method row shows `arm` and `violation_value`. Compare `violation_value` with the meaning of the outcome: eosa cannot check that this value is a violation.
This table is for a version 1 policy. With a version 4 policy, blanks can give two more codes: `VIOLATIONS_AND_BLANKS_ABOVE_LIMIT` for a failed criterion, and `BLANKS_WOULD_EXCEED_LIMIT` beside `MISSINGNESS_CAN_FLIP`. If the value 1 means correct (`violation_value` is 0), a timeout, a cost overrun, a build failure, or no acceptable answer is then an observed failure and not a blank; if 1 means a bad event (`violation_value` is 1), it is a blank. See [the conclusion with blanks](STATISTICS_BLANKS_V1.md#conclusion).
Missing outcomes can only add violations. Thus an observed count above `k` stays above `k` for all missing values, and a count is within the limit only if the worst case is.

`max_violations` is a limit on the number of observed violations of the candidate. It is not a limit on the violation rate, and eosa makes no test of the rate for this finding.
`limit_not_exceeded` says only that the candidate has `k` or fewer violations, also if each missing outcome is a violation. It does not say that the rate is low: with `k = 1`, 1 violation in 2 cases gives `limit_not_exceeded`, and the upper limit of the rate is 97.5%.
The same limit is strict for a large cohort: 2 violations in 1,000 cases give `limit_exceeded`. So register `k` together with the planned number of cases. The finding shows the two numbers together.
If `k` is equal to or above the number of planned cases, no result can exceed it, so the criterion tests nothing. For example, `k = 6` permits six violations in six cases. The finding is then `undetermined` with `LIMIT_CANNOT_BE_EXCEEDED`, and the evidence state is `evidence_insufficient`. The conclusion is `needs_human_review`, as for a met limit. Register a limit below the number of planned cases before the next test.
For the rate, read the upper limit in the method row. The finding does not use the baseline.

A candidate with more violations than the limit that was registered before the test is rejected. This is a decision of the maintainer (2026-12-22) for the limit on violations. It also holds if the baseline has the same count or a larger count.

### Counts of the two arms

For a goal with a registered limit and a violation result for the planned cohort, the goal row has `limit_counts`. Without them it is `null`.
The fields below are for a version 1 policy. [Blanks and the limit](STATISTICS_BLANKS_V1.md#what-the-output-shows) gives the fields for a version 4 policy.

| Field | Meaning |
| --- | --- |
| `limit`, `violation_value`, `planned_opportunities` | The registered `k`, the outcome value that the violation policy counts, and the planned cases of each arm. |
| `candidate` | `observed_violations` and `unavailable_opportunities` of the candidate. It comes only from a violation result that counts the candidate, as the finding does. It is `null` if the result counts the baseline. |
| `baseline` | The same two counts for the baseline, or `null` if the ledger has no source for them. |
| `baseline_source` | `paired_result`, `violation_result`, or `null`. |
| `rate_upper_limit`, `rate_confidence` | The one-sided upper limit of the candidate violation rate from the violation result, and its confidence. The limit is `null` if the violation result has no such limit or does not count the candidate. |

The baseline count is for comparison by the reader. eosa does not test the difference of the two counts. The goal `compare_versions` with a harm margin does that.
The count of each arm uses the same input, the same `violation_value`, and all observed outcomes of that arm.
With `baseline_source: paired_result`, eosa calculates the baseline count from two results in the ledger. The paired result has the number of observed slots of the two arms with each value. The violation result has the count of the candidate. The difference is the count of the baseline.
The ledger has no other source: the grouped paired result does not record these slots. eosa never reads a file that the ledger does not bind for this count.

The text views show the finding in one sentence:

```text
Limit exceeded. Candidate: 3. Baseline: 20. Registered limit: 1. Planned cases: 20. Counted outcome value: 0. This is a limit on the count, not evidence about the rate. eosa does not test the difference of the two counts.
```

The sentence starts with `Limit not exceeded.` for `limit_not_exceeded` and with `No finding on the limit.` for `undetermined`. An arm with unavailable outcomes shows their number, for example `Candidate: 1 (unavailable outcomes: 2)`.
`Counted outcome value` is `violation_value`. If it is 1, the counts are counts of the outcome 1, so read them with the meaning of that outcome.
Without a source the text is `Baseline: not in the ledger`. A measured upper limit of the rate comes at the end of the sentence.

### Goals without a finding

A goal without a criterion gets `no_criterion` and `NO_CRITERION_REGISTERED`.
`judge_reliability` has no criterion. Thus it always gets `no_criterion` and `NO_CRITERION_REGISTERED` when a method is selected.
The method row shows the variance components and the coefficients.
A goal with no selected method gets `no_method_selected` and `NO_METHOD_SELECTED`.

### Conclusion

A criterion fails with `harm_established`, `harm_with_blanks` or `limit_exceeded`. The conclusion is `reject` if one or more goals have one of these three findings, or the code `MISSING_OUTCOME_REFUSED`. Then `reasons` lists the codes of the failed criteria:

| Code | Failed criterion |
| --- | --- |
| `HARM_PAIRED_DIFFERENCE_BELOW_MARGIN` | The harm margin of `compare_versions`. |
| `HARM_WITH_BLANKS_BELOW_MARGIN` | The harm margin of version 4 of the policy, with the blanks counted against the candidate. The finding is `harm_with_blanks`. |
| `MISSING_OUTCOME_REFUSED` | Version 4 of the policy refuses a missing outcome, and one is missing. The finding is `undetermined`, and the conclusion is still `reject`. |
| `VIOLATIONS_ABOVE_LIMIT` | The limit on violations of `violation_rate`. |
| `VIOLATIONS_AND_BLANKS_ABOVE_LIMIT` | The same limit. Only the observed failures and the blanks together are above it, and the policy counts blanks as failures. |
| `COST_TIME_ABOVE_LIMIT` | A limit on time or on human touches. See [cost and time](STATISTICS_COST_TIME_V1.md). |

The rejection for `VIOLATIONS_ABOVE_LIMIT` is the decided rule above. The rejection for `COST_TIME_ABOVE_LIMIT` is the present behaviour of eosa. No decision of the maintainer covers it.

Otherwise the conclusion is `needs_human_review`. Then `reasons` lists the goal codes in a fixed order and ends with `HUMAN_DECISION_REQUIRED`.
With version 4 of the policy, `STOPPED_BASELINE_CAN_HIDE_HARM` and `MARGIN_NOT_MET` can also be in the list. [The comparison question](COMPARISON_QUESTION_V1.md#harm-margin-in-eosa-alone) says when.
`CRITERION_WITHOUT_GOAL` comes before it if the policy registers a criterion for a goal that the declaration does not have.
`HUMAN_DECISION_REQUIRED` is always present for `needs_human_review`. All results can look good, and a person must still make the decision.

### Evidence state

`needs_human_review` has more than one cause. `evidence_state` separates them. It has one of four values:

| `evidence_state` | Meaning | `conclusion` |
| --- | --- | --- |
| `criteria_not_met` | One or more criteria failed. | `reject` |
| `evidence_insufficient` | No criterion failed, and the evidence does not decide one or more registered criteria. | `needs_human_review` |
| `criteria_met` | Each registered criterion has the finding `no_harm_found` or `limit_not_exceeded`. Only the decision of a person is open. | `needs_human_review` |
| `no_criterion_registered` | No goal has a criterion, so eosa makes no finding. | `needs_human_review` |

eosa applies the rows in this order, and the first row that is true gives the value. So one failed criterion gives `criteria_not_met`, also if another criterion is not decided.
Only goals with a criterion count. A goal with a criterion and no selected method is not decided, so it gives `evidence_insufficient`.
A criterion of the policy for a goal that the declaration does not have is also not decided. It gives `evidence_insufficient`, also if no goal has a criterion. So a declaration without a goal cannot make the criterion of that goal look met.
A goal without a criterion decides nothing. If one goal has a met criterion and another goal has no criterion, the value is `criteria_met`. The text then adds the number of goals without a criterion, and the goal row shows `no_criterion`.
For a multiverse, eosa uses the combined goal findings.

`criteria_met` is not an approval. It says only that the registered criteria are met on this evidence.
Each text view starts with the conclusion and one of these sentences. In the summary it is the first line. In the default view, it is the line before the JSON or before a run statement. In a report, it is the `Recorded conclusion` line:

| `evidence_state` | Sentence |
| --- | --- |
| `criteria_not_met` | At least one registered criterion is not met. |
| `evidence_insufficient` | The evidence does not decide at least one registered criterion. |
| `criteria_met` | Every registered criterion is met. A person makes the decision now. |
| `no_criterion_registered` | No goal has a registered criterion, so eosa makes no finding. |

After the sentence of `criteria_not_met`, the line names each failed goal with the words of its finding. So harm and a count above a limit have different words in the first line:

```text
Synthesis: reject. At least one registered criterion is not met. Failed: violation_rate (above the limit).
Synthesis: reject. At least one registered criterion is not met. Failed: compare_versions (harm found under the registered criterion).
```

After the sentence of `criteria_met`, the line names each met goal with the words of its finding and the number of planned cases, or of planned runs for a cost or time limit. So one case does not look like many:

```text
Synthesis: needs_human_review. Every registered criterion is met. A person makes the decision now. Met: violation_rate (not above the limit, 1 planned case).
```

For a multiverse, this number is that of the primary choice, and the text says so.
If the policy registers a criterion for a goal that the declaration does not have, the line adds: `The policy registers a criterion for a goal that the declaration does not have.` A rejection has this sentence too, but its `reasons` list only the codes of the failed criteria.
If some goals have no criterion and others have one, the line ends with their number, for example `Goals without a registered criterion: 1 of 3.`

A [run statement](STATISTICS_RUN_STATEMENT_V1.md) does not change `evidence_state`. `criteria_met` stays, also if the operator states that the changed code never ran. The text views show the statement directly after the conclusion.

For `compare_versions` with a registered margin, the text views show the margin with the finding: `Registered margin: 10 percentage points. A loss up to this margin is not called harm.` So a reader sees a margin that permits a large loss.

The schema has only `reject` and `needs_human_review` in the `conclusion` enum. A report with `approve` does not meet the contract.

### Paired decision interval

The interval bounds the expected candidate-minus-baseline change for each planned case. Its coverage is at least 95%, and this level is fixed. No input, policy field, seed, or matrix can change it.

- **Unit:** one case is one independent unit. The declaration and the paired policy must both state independence.
- **Bounds:** for `g` cases that change from fail to pass and `r` cases that change from pass to fail, the low end is `L(g) - U(r)` and the high end is `U(g) - L(r)`. `L` and `U` are one-sided Clopper-Pearson limits.
- **Error:** each wrong finding has a probability of 2.5% or less, at each number of cases and for each dependence between `g` and `r`.
- **Premise:** a fixed sample of independent units. The target of each limit is the average probability over the planned units, so the units can have different probabilities. Each limit has the error `1 - exp(-0.0125)`, which is a little less than 1.25%, to keep the total correct in that condition.
- **Rounding:** each limit moves outward by `1e-9`. A tie with `-m` gives no finding.

The goal row shows the interval in `decision_interval`, with `independent_units` and three smallest numbers of units:

| Field | Finding | Condition |
| --- | --- | --- |
| `minimum_units_no_harm` | `no_harm_found` | Every case changes from fail to pass. |
| `minimum_units_no_harm_unchanged` | `no_harm_found` | No case changes. |
| `minimum_units_harm` | `harm_established` | Every case changes from pass to fail. |

Other outcomes can need more units. A field is `null` if no number of units is sufficient. For example, `minimum_units_no_harm_unchanged` is `null` if `m = 0`. The text report says so in words. It also tells if a number is more than 10,000, the largest cohort that eosa accepts, or more than 7,812, the largest number of cases for `statistics-paired`.
With no change in any case, `no_harm_found` needs 86 cases at `m = 0.05`, 42 cases at `m = 0.1`, and 20 cases at `m = 0.2`.
For a multiverse, the goal row shows the interval of the primary choice, and each choice shows its own interval.

The bootstrap interval in the method row only describes the sample. No finding uses it. `interval_coverage` is `not_established_for_small_samples`.

### Paired decision function

Other comparisons in this repository can call `decide_paired_difference` in `eosa.instrument.evidence.paired_decision`. The function is pure. It is not a public API of the package.
[Paired decision rule v1](PAIRED_DECISION_V1.md) gives the full calculation and the shared samples for a second implementation.

| Argument | Meaning |
| --- | --- |
| `units` | One `PairedUnit(cases, lowest, highest)` for each planned independent unit. `cases` is the planned size. `lowest` and `highest` are the smallest and largest possible values of the net change: fail-to-pass cases minus pass-to-fail cases. They differ only if an outcome is missing. A unit with no outcome has `-cases` and `cases`. |
| `independence_declared` | `True` only if the operator declared independent units. If not, the decision is withheld. |
| `threshold` | The value to compare with the expected change. It is `-m` for the harm margin. Another comparison can register a positive minimum difference. |
| `error_per_direction` | The permitted probability of each wrong state, from 0.000001 to 0.05. The harm search uses `DECISION_ERROR`, 0.025. A statement that is checked in one direction can use up to 0.05. A family of comparisons divides it by a fixed rule. It must not come from a measured input. |
| `exact_upper` | `exact_upper_limit` from `eosa.instrument.service.rare_violation`. |

The `state` is `at_or_above`, `below`, or `withheld`. It gives only the position of the expected difference against the registered threshold. `at_or_above` does not say that the candidate is better, also with a positive threshold.
A withheld decision has the reason `independence_not_declared`, `too_few_independent_units`, or `interval_crosses_threshold`.
The result also has the estimate, the two bounds, the number of units, `size_ratio`, and the smallest numbers of units at that size ratio.

The planned sizes choose the method, not the outcomes. If each unit has one case, the function uses Clopper-Pearson limits.
If a unit has more than one case, it uses Chernoff-Hoeffding limits on the change of each group. These limits permit any dependence in a group.
The estimate and the bounds give each planned case the same weight. `size_ratio` is the largest unit size divided by the mean unit size. A larger ratio makes the interval wider.

This example compares eight conversations of three cases with a registered minimum difference of 0.03. It is one of two comparisons, so it gets half of the error.

```python
from eosa.instrument.evidence.paired_decision import (
    DECISION_ERROR, PairedUnit, decide_paired_difference,
)
from eosa.instrument.service.rare_violation import exact_upper_limit

# In seven conversations each case changes from fail to pass. One has two such cases and
# one missing outcome.
units = [PairedUnit(3, 3, 3)] * 7 + [PairedUnit(3, 2, 3)]
decision = decide_paired_difference(
    units,
    independence_declared=True,
    threshold=0.03,
    error_per_direction=DECISION_ERROR / 2,
    exact_upper=exact_upper_limit,
)
assert decision.state == "withheld"
assert decision.reason == "interval_crosses_threshold"
assert decision.minimum_units_at_or_above == 8
```

## Multiverse

A multiverse runs a small, declared set of analysis choices. Each choice is one ledger: its own declaration, its own results, and one ledger entry for each selected method.
Examples of a choice are a different split, or infrastructure failures counted as failures instead of as missing outcomes.
The multiverse is descriptive. Do not use it to find the specification that looks best. The policy names the primary choice before results exist.

1. Write the policy with `multiverse` and the criteria before results exist.
2. For each choice, prepare its input, run the selected methods, and assemble its ledger.
3. Write one synthesis from all ledgers. Give the ledgers in the order of `multiverse.choices`:

   ```sh
   eosa statistics-ledger --ledger primary-ledger.json --ledger held-out-ledger.json \
     --policy synthesis-policy.json --json
   ```

eosa checks each ledger as for one ledger. Then eosa does these checks. A failed check is an `INPUT_BINDING_MISMATCH` error.

| Reason | Condition |
| --- | --- |
| `MULTIVERSE_CHOICES_MISMATCH` | The number of ledgers is not the number of choices. Without a `multiverse` block, there must be one ledger. |
| `MULTIVERSE_GOALS_MISMATCH` | The ledgers do not have the same goals in the same order. |

eosa applies the goal rules to each choice. Then eosa combines the findings for each goal:

- If all choices have the same finding, the goal gets that finding. Its codes are the codes of all choices, without repeats, in choice order.
- If the findings are different, the goal gets `undetermined`. Its codes are the codes of all choices without the codes of a failed criterion, and then `MULTIVERSE_UNSTABLE`. This also holds for a goal without a criterion, for example if only one choice selects a method.
- The goal row has the `limit_counts` of the primary choice. The text then adds `These counts are of the primary choice.` Each choice row has its own counts.
- A code of the goal row can come from one choice only. For `LIMIT_CANNOT_BE_EXCEEDED`, the text says `In at least one analysis choice`.

Thus `reject` needs the same failed criterion in every choice: harm in every choice, or a count above the limit in every choice. If the conclusion changes with the choice, the conclusion is `needs_human_review` with `MULTIVERSE_UNSTABLE`.

Version 4 of the policy joins the comparison of the two versions in another way: see [More than one choice](COMPARISON_QUESTION_V1.md#more-than-one-choice). There, choices with different findings can also give `reject`, if each choice gives `reject`.

Two choices can give identical ledgers, for example when a choice changes no value in the data. eosa accepts this.

eosa binds the ledgers to the choices in order. eosa cannot check that a ledger used the analysis choice that its label names.
The report shows the ledger identity, the declaration identity, and the input identity of each choice.

## Holm test family

The policy can declare one test family. Each member names a choice and the paired rule. The family size is the number of members, fixed in the policy.
eosa reads the `p_value` of the paired test in the ledger of that choice. If the method was refused, has no result, is not `measured`, or has no test, the test counts as `p = 1`.
eosa applies the Holm step-down adjustment, with the same arithmetic as R `stats::p.adjust(method = "holm")`.

The Holm values are descriptive. The conclusion rules use the intervals and the bounds, not the p-values.
A multiverse `reject` needs a failed criterion in every choice, so more choices cannot make a `reject` more likely.

## Report

The report has the ledger identity, the policy, the conclusion and reasons, the evidence state, one finding for each goal,
one row for each ledger entry with fixed values, and the refused methods with their codes.
The method row of `statistics-paired` has the four counts of complete pairs: `fail_pass_cases`, `pass_fail_cases`, `fail_fail_cases`, and `pass_pass_cases`. It also has `unavailable_by_reason`, the number of unavailable outcomes of the two arms for each reason.
The text views show `Fail to pass: 0. Pass to fail: 0. Both failed: 3. Both passed: 3.` for a measured paired result. A difference of zero then does not look like a cohort in which each case passed.
The grouped result of `statistics-paired --groups` does not record these four counts. Its text shows the effect and the number of clusters only, so an effect of 0% can also mean that each case failed in the two versions.
A paired result that is not measured shows only the two changes, because its complete pairs are not the planned cohort. With unavailable outcomes, the text adds `Unavailable outcomes by reason:` and the count for each reason.
For a multiverse, the ledger, method rows, and refused methods are those of the primary choice.
`multiverse` has one row for each choice with its goal findings and method rows, and `stable` (`false` when a goal has `MULTIVERSE_UNSTABLE`). It is `null` without a `multiverse` block.
`multiplicity` has the Holm family members with the p-value, the counted p-value, and the adjusted p-value. It is `null` without a `test_family`.
`run_statements` has one row for each ledger that has a run statement. Without such a ledger, the report does not have this member.
A report of `render-report` says in its conclusion section that no finding says that the candidate is better.
Only the texts of `plan_deviations` in these rows are free text. The operator wrote them, and no rule reads them. An agent can write a narrative from the report. That narrative has no authority and cannot change the conclusion.
The `result_reason` of a method row is `null`, a `reason` value from the result contract of that method, or `result_not_supplied`. The contract refuses all other values.
If two or more reasons block a result, the row also has `result_reasons`, a list that starts with `result_reason`. The text views show all of them.
`statistics-rare`, `statistics-judge`, and `statistics-cost` still record one `reason`. Their policy or design and their counts show the other reasons, so the synthesis lists them also for an older result.
A known-label result without unavailable outcomes is `measured`, also if nobody asserted that its clusters are independent. It then has no reason, and its intervals are `null`.

The report has these limits:

- `deterministic_rules_only`: fixed rules and templates make the report. No model writes it.
- `criteria_registration_time_not_verified`: eosa cannot prove that the policy existed before the results.
- `ledger_not_authenticated`: the hashes show byte identity, not the producer.
- `no_approval_authority`: the report does not approve a change.

In one comparison of the same commands on Linux and macOS, no finding, code, or conclusion differed. The last digits of an interval can differ, so compare the findings and not the digits.
Thus two synthesis files from the same ledger can have different digests. If the files come from different computers, compare the findings, not the digests.

The methods measure different estimands. Thus the report does not compare methods for agreement, and it does not combine their test values.
The Holm family adjusts the same paired test across declared choices only.
