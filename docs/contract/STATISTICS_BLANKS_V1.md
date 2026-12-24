# Blanks and the limit on violations

Status: implemented in `eosa statistics-rare` and `eosa statistics-ledger`.
Contracts: `statistics_synthesis_policy.v3`, `rare_violation_upper.v3`, `rare_violation_upper.v4`, `statistics_ledger.v8`, `statistics_synthesis.v6`, and `evidence_error.v3`.

A blank is a planned outcome that is not available. The limit is `max_violations`.
You choose how blanks count against the limit. eosa has no default for this choice and recommends no value.

Write the choice into the policy before the test, together with the limit. eosa cannot check when a policy was written.
Keep the SHA-256 of the policy file from before the test. The synthesis records the hash of the file that it read in `policy.file_sha256`, so a person can compare the two.

`statistics_synthesis_policy.v4` has the same field `blanks` with the same rule. It reads results from version 2 of the paired input: `rare_violation_upper.v5` for cases and `rare_violation_upper.v6` for groups. `statistics-rare` always counts the failures and the blanks of these results separately, so the option `--split-blanks` is not needed.

## The choice

`statistics_synthesis_policy.v3` has the same fields as version 1. A registered limit also needs `blanks`:

```json
{"schema": "statistics_synthesis_policy.v3",
 "compare_versions": null,
 "violation_rate": {"max_violations": 1, "blanks": "count_as_failures"}}
```

| `blanks` | Effect |
| --- | --- |
| `count_as_failures` | Observed failures plus blanks above `max_violations` give the conclusion `reject`. |
| `person_decides` | Only observed failures above `max_violations` give the conclusion `reject`. If the blanks would take the count above the limit, a person decides, and the output says so. |

If `blanks` is not there, or has another value, eosa stops before the calculation with exit code 2.
The error is `evidence_error.v3` with the reason `BLANKS_RULE_REQUIRED`. Its field `choice_required` gives the two values and the effect of each one.
If `violation_rate` is `null`, no choice is necessary.

Versions 1 and 2 of the policy do not change.

## What counts as a failure and what is a blank

This rule is the same for the two values of `blanks`, and for the candidate and the baseline:

| Outcome in the paired input | The violation policy counts the value 0 | The violation policy counts the value 1 |
| --- | --- | --- |
| `observed` with the counted value | Observed failure | Observed failure |
| `observed` with the other value | Not a failure | Not a failure |
| `endpoint_failure`: a timeout, a cost overrun, a build failure, or no acceptable answer | Observed failure | Blank |
| `missing` | Blank | Blank |

An endpoint failure has the outcome value 0. If the violation is the value 1, eosa does not know that the violation occurred. But an endpoint failure must not become a good outcome. So it stays a blank, and the text says why.

The next version of the paired input adds two reasons ([comparison question v1](COMPARISON_QUESTION_V1.md#versions)). No command accepts them yet:

- `agent_build`, a build failure, is an endpoint failure. If the policy counts the value 0, it is an observed failure. If it counts the value 1, it is a blank, and the output shows it with its reason.
- `unplanned_image` says that the model opened an image itself and that the answer is wrong. The input has this reason and does not have the value. In a test of right answers, the policy counts the value 0, and the slot is an observed failure, with each value of `blanks`. In a test of bad events, the policy counts the value 1. A wrong answer does not say that the bad event occurred, so the slot is a blank. In the comparison of the two versions it is a blank too.

The reason of a blank never changes the conclusion. eosa accepts only the reasons that the paired input format permits, and it shows the count for each reason.
The reasons come from the producer of the input. eosa does not check them.

Results of the earlier versions do not count an endpoint failure as a violation. For them it is an unavailable outcome.

## Procedure

1. Write the policy before the test.
2. After the test, run `statistics-rare` with `--split-blanks` on the same input as before:

   ```sh
   work=$(mktemp -d)
   examples=fixtures/examples/statistics
   eosa statistics-rare --input "$examples/common-missing-input.json" \
     --policy "$examples/rare-violation-policy.json" --split-blanks \
     --json > "$work/rare.json"
   ```

3. Make the ledger with `--result "$work/rare.json"`, and give the policy to `statistics-ledger --ledger`. See [statistics ledger and synthesis](STATISTICS_LEDGER_V1.md#procedure).

Without `--split-blanks`, the output of `statistics-rare` stays the same as before.

| Policy | Violation result | What eosa does |
| --- | --- | --- |
| Version 3 with a limit | With `--split-blanks` | Uses it. |
| Version 3 with a limit | Without `--split-blanks`, no unavailable outcome in the counted arm | Uses it. The conclusion is the same. The baseline is shown only if the ledger has the paired result of the same input. "No unavailable outcome" is about the arm that the violation policy counts. |
| Version 3 with a limit | Without `--split-blanks`, with unavailable outcomes in the counted arm | Stops with `VIOLATION_RESULT_MUST_BE_MADE_AGAIN_WITH_SPLIT_BLANKS`. The result does not say which outcomes are endpoint failures. Run the command again on the same input. |
| Version 1 with a limit | With `--split-blanks` | Stops with `SPLIT_BLANKS_NEED_SYNTHESIS_POLICY_V3`. Version 1 does not say how blanks count. |

## Result of `statistics-rare --split-blanks`

The result is `rare_violation_upper.v3`, or `rare_violation_upper.v4` with `--groups`.
`counts` has `planned_opportunities`, `complete_cases`, and one block for each arm:

| Field | Meaning |
| --- | --- |
| `observed_failures` | The recorded outcomes with the violation value plus the counted endpoint failures. |
| `endpoint_failures_counted`, `endpoint_failures_by_reason` | The part of `observed_failures` that has no recorded outcome. |
| `blanks`, `blanks_by_reason` | The blanks, and their count for each reason. |

The names are new, because the numbers do not have the meaning of the earlier `observed_violations` and `unavailable_opportunities`.
`complete_cases` keeps the meaning of the paired methods: an endpoint failure has no outcome there.

The upper limits of the rate use the same counts. They also have new names:

| Name before | Name now | Meaning |
| --- | --- | --- |
| `exact_upper_complete`, `exact_upper` | `upper_without_blanks` | The limit for the observed failures. It is `null` if the arm has a blank. |
| `upper_missing_as_violation` | `upper_blanks_as_violations` | The limit for the observed failures and the blanks together. |
| `clusters_with_events`, `clusters_with_unavailable`, `clusters_with_possible_events` | `clusters_with_failures`, `clusters_with_blanks`, `clusters_with_failures_or_blanks` | The same counts of clusters, with each counted endpoint failure as a failure. |

`estimate` and the bootstrap limit of a grouped result also use the new count. Their names do not change.

## Conclusion

`F` is the number of observed failures of the candidate, `B` the number of its blanks, and `k` the limit. The first row that applies decides, after the checks of the arm, the independence, and the stratum in [the ledger contract](STATISTICS_LEDGER_V1.md#conclusion-rules):

| Condition | `count_as_failures` | `person_decides` |
| --- | --- | --- |
| `F` is more than `k` | `limit_exceeded`, `VIOLATIONS_ABOVE_LIMIT` | The same |
| `k` is equal to or above the number of planned cases | `undetermined`, `LIMIT_CANNOT_BE_EXCEEDED` | The same |
| `F + B` is more than `k` | `limit_exceeded`, `VIOLATIONS_AND_BLANKS_ABOVE_LIMIT` | `undetermined`, `MISSINGNESS_CAN_FLIP` and `BLANKS_WOULD_EXCEED_LIMIT` |
| `F + B` is `k` or less | `limit_not_exceeded` | The same |

`limit_exceeded` gives `reject`. The other findings give `needs_human_review`.

With the same outcomes, `count_as_failures` never gives a better answer than `person_decides`.
With `count_as_failures`, a blank in the place of an observed failure does not remove a `reject` that comes from the limit.
This is not true for a `reject` that comes only from `harm_margin`. The choice has no effect on the comparison of the two versions. A blank still blocks that comparison, so a `reject` from the margin can become `needs_human_review`.

A result that counts the baseline, one stratum, or cases without asserted independence decides nothing about the limit, with either value.

## What the output shows

The text views show the two numbers directly below the conclusion. With `person_decides`, one observed failure, two blanks, and a limit of 1:

```text
Synthesis: needs_human_review. The evidence does not decide at least one registered criterion.
  Observed failures 1, blanks 2. With the blanks counted, the limit is exceeded. The limit is 1. The policy leaves blanks to a person.
```

With `count_as_failures` and the same outcomes:

```text
Synthesis: reject. At least one registered criterion is not met. Failed: violation_rate (above the limit with the blanks counted as failures).
  Observed failures 1, blanks 2. The policy counts blanks as failures: 3 against the limit of 1.
```

If the ledger has the reasons and the agent had a timeout or another endpoint failure, the line names each reason with its count, and it says how eosa counted it. This does not depend on the choice or on the limit. The names are the reasons of the paired input. The ledger has the reasons in these cases:

| Violation result with a version 3 policy | What the line shows |
| --- | --- |
| With `--split-blanks` | The reasons of the two arms. For one stratum, only those of that stratum. |
| Without the option, for all planned cases, and the ledger has the paired result for independent cases | The same reasons. They come from the paired result. |
| Without the option, for all planned cases, and the ledger does not have that paired result | The line says that the violation result does not show the outcomes of the other arm, and that `--split-blanks` shows them. The paired result for groups does not give the reasons. |
| Without the option, for one stratum | No line. |
| No violation result, or no limit in the policy | No line. |

For example, the violation policy counts the baseline, three of six candidate outcomes are timeouts, and the result was made without the option. If the ledger has only this result:

```text
  The violation result is for the baseline. It does not show if the candidate had timeouts or other unavailable outcomes. To see them, run statistics-rare again with --split-blanks.
```

If the ledger also has the paired result, or if the result was made with the option:

```text
  Observed failures 3 (including agent_timeout 3), blanks 0 of the candidate. The violation result is for the baseline, so eosa does not compare them with the limit. agent_timeout is an observed failure here. The numbers of unavailable outcomes include it.
```

In the next example, the counted value is 1, the limit is 2, and three of five candidate outcomes are timeouts. With `person_decides`:

```text
Synthesis: needs_human_review. The evidence does not decide at least one registered criterion.
  Observed failures 0, blanks 3 (agent_timeout 3). With the blanks counted, the limit is exceeded. The limit is 2. The policy leaves blanks to a person. agent_timeout is a blank here, because the counted value is 1.
```

With `count_as_failures`:

```text
Synthesis: reject. At least one registered criterion is not met. Failed: violation_rate (above the limit with the blanks counted as failures).
  Observed failures 0, blanks 3 (agent_timeout 3). The policy counts blanks as failures: 3 against the limit of 2. agent_timeout is a blank here, because the counted value is 1.
```

If the counted value is 0, the same timeouts are observed failures: `Observed failures 3 (including agent_timeout 3), blanks 0.`
If the violation result counts one stratum or the baseline, the line gives the numbers of the candidate and says that eosa does not compare them with the limit. For one stratum they are the numbers of that stratum.

In the JSON, `policy.blanks` is the chosen value and `policy.file_sha256` is the hash of the policy file. `limit_counts` of the goal `violation_rate` has these fields:

| Field | Meaning |
| --- | --- |
| `blanks_rule` | The chosen value. |
| `candidate`, `baseline` | The counts of each arm, as in the result above. As with version 1, `candidate` is `null` if the violation policy counts the baseline. |
| `counted_against_limit` | `F + B` with `count_as_failures`, and `F` with `person_decides`. |
| `limit_exceeded_with_blanks` | `true` if `F + B` is more than the limit, also if `F` alone is. |
| `rate_upper_limit` | The upper limit of the rate for the same count. With `person_decides` it is `null` if the candidate has a blank. |

`outcome_counts` in the ledger and the synthesis still uses the numbers of the paired methods. It counts the outcomes of the two arms, and an endpoint failure is unavailable there. So its number can be larger than the number of blanks.

## Versions

eosa writes `statistics_ledger.v8` only for a ledger with a `--split-blanks` result, and `statistics_synthesis.v6` only for such a ledger or a version 3 policy.
For all other files the versions stay the same. eosa 0.0.6 cannot read the new versions.
