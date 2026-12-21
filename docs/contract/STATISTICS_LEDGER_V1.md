# Statistics ledger and synthesis v1

Status: implemented in `eosa statistics-ledger`.
Contracts: `statistics_ledger.v1`, `statistics_synthesis_policy.v1`, and `statistics_synthesis.v1`.
The case-by-repeat method also uses `statistics_case_repeat_input.v1` and `statistics_case_repeat_reliability.v1`.

This step follows [statistics method selection v1](STATISTICS_SELECTION_V1.md).
Each selected method runs on its own. The ledger records every result.
The synthesis reads only the ledger and gives one conclusion.
The conclusion is `reject` or `needs_human_review`. The synthesis cannot approve a change.

## Procedure

1. Write the shape-only declaration. Run `eosa statistics-select` on it.
2. Write the synthesis policy with the harm criteria. Do this before results exist.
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

The `--policy` option is optional. Without a policy, no harm criterion exists, and the conclusion is `needs_human_review`.
`--result` and `--policy` belong to different modes. eosa refuses `--result` with `--ledger`, and `--policy` with `--declaration` or `--case-repeat`.
For a multiverse, give one `--ledger` for each declared choice. See [Multiverse](#multiverse).

## Command profiles

`statistics-ledger` serves the profiles below. Its existing entry points are listed
in both capability catalogs. Use `eosa capabilities --schema-version v2 --json`
to discover command registrations beyond the v1 catalog.

| Profile | Options | Output |
| --- | --- | --- |
| `assemble` | `--declaration`, `--result` | `statistics_ledger.v1` |
| `synthesis` | `--ledger`, optional `--policy` | `statistics_synthesis.v1` |
| `multiverse-synthesis` | `--ledger` (one for each choice), `--policy` | `statistics_synthesis.v1` |
| `case-repeat-reliability` | `--case-repeat` | `statistics_case_repeat_reliability.v1` |

## Ledger

The ledger holds the declaration document, its identity, and the selection that eosa computes again from it.
The ledger has one entry for each selected method, in selection order. Each entry has these fields:

| Field | Meaning |
| --- | --- |
| `rule`, `goal`, `method`, `command`, `result_schema` | The decision-table row. The method identity includes its version, for example `paired_case_mean_percentile_sign_flip.v1`. |
| `randomness` | `caller_supplied_resampling_indices` for `statistics-paired` (the policy file holds the indices), else `none`. `seed` is `null`; no registered method uses a seed. |
| `state`, `reason` | `recorded`, or `not_measured` with `result_not_supplied`. eosa does not fill a missing result from another method. |
| `input_identity` | The `source.identity` of the result. |
| `policy_sha256` | The policy file hash in the result, or `null` for `statistics-bounds`. |
| `result_file_sha256` | The SHA-256 of the result file bytes. |
| `result_digest` | The `eosa-canonical-json/v1` digest of the embedded result. |
| `result` | The result object, unchanged. |

The results of `statistics-paired`, `statistics-bounds`, and `statistics-rare` read the same paired input.
They must have one `source.identity` and one stage and split. The ledger `input_identity` is that identity, or `null` if the ledger has none of these results.
The case-by-repeat result reads a separate score table. Its entry keeps its own `input_identity`. Its randomness is `none`.

eosa refuses the results in these conditions:

| Reason | Error code | Condition |
| --- | --- | --- |
| `UNSUPPORTED_RESULT_SCHEMA` | `INVALID_INPUT` | The result is not one of the four registered result contracts. |
| `CASE_REPEAT_SOURCES_MISMATCH` | `INVALID_INPUT` | A case-by-repeat result does not have one row for each source in the order of its design. The command refuses this result when it checks the result contract. The pure ledger function refuses it with this reason. |
| `METHOD_NOT_SELECTED` | `INPUT_BINDING_MISMATCH` | The selection refused the method of the result, or did not consider it. |
| `DUPLICATE_METHOD_RESULT` | `INPUT_BINDING_MISMATCH` | Two results are for the same method. |
| `RESULT_INPUT_IDENTITY_MISMATCH` | `INPUT_BINDING_MISMATCH` | The results have different `source.identity` values. |
| `RESULT_SELECTION_MISMATCH` | `INPUT_BINDING_MISMATCH` | The results have different stage or split selections. |
| `DECLARATION_COUNTS_MISMATCH` | `INPUT_BINDING_MISMATCH` | The planned cases, complete cases, or unavailable slots in a result differ from the declaration. For the case-by-repeat result: the cases differ from `planned_cases`, or the repeats differ from `runs`. For the known-label, stratum-rate, and rare-violation results: the unavailable counts cannot occur with the declared complete cases and unavailable slots. |

## Synthesis input checks

Before the synthesis, eosa checks the ledger again. eosa checks the declaration, the selection, and each embedded result against their contracts.
Then eosa does these checks. A failed check is an `INPUT_BINDING_MISMATCH` error, and eosa writes no report.

| Reason | Condition |
| --- | --- |
| `DECISION_TABLE_MISMATCH` | The ledger uses a different decision table digest. |
| `LEDGER_SELECTION_MISMATCH` | The selection is not the selection of the declaration. |
| `LEDGER_ENTRIES_MISMATCH` | The entries do not agree with the selected rules or with their results. This includes a `randomness` value that is not the value of the rule. |
| `LEDGER_ENTRY_DIGEST_MISMATCH` | An embedded result does not have its recorded digest. |
| `RESULT_INPUT_IDENTITY_MISMATCH`, `DECLARATION_COUNTS_MISMATCH` | As for the ledger. |
| `CASE_REPEAT_SOURCES_MISMATCH` | As for the ledger. This check gives `INVALID_INPUT`. |

These checks find changes that make the ledger inconsistent. They do not authenticate the ledger.

If eosa refuses an older ledger, do these steps:

1. Keep the original ledger file and its SHA-256. Do not overwrite the file.
2. Make the ledger again and write it to a new path. Use the reason of the refusal:

   | Reason | Cause | How to make the ledger again |
   | --- | --- | --- |
   | `DECISION_TABLE_MISMATCH` | The decision table changed. | Use the same declaration and results. |
   | `SCHEMA_VALIDATION_FAILED` | A result in the ledger was made under an older contract. The old result file is refused with the same reason. | Produce each refused result again with the current command. Use its original input, groups, and policy files, and write the result to a new path. Then use the same declaration, the new results, and the results that are still accepted. |

   For a ledger that binds a checklist, give the same `--checklist` file when you make the ledger and when you read it.
3. Review the selection and the conclusion again. A changed decision table can select or refuse different methods, and a new result can hold other values or limits, so the earlier conclusion does not carry over.

## Synthesis policy

| Field | Value | Harm criterion |
| --- | --- | --- |
| `compare_versions` | `null`, or `{"harm_margin": m}` with `0 <= m < 1` | The candidate is worse than the baseline by more than `m`. |
| `violation_rate` | `null`, or `{"max_violations": k}` with `0 <= k` | The candidate arm has more than `k` observed violations. |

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

The effect direction is candidate minus baseline. A negative effect means that the candidate passes fewer cases.

## Conclusion rules

eosa applies these rules in a fixed order. The same ledger and policy bytes give the same report bytes.

For `compare_versions` with margin `m`:

| Condition | Goal finding | Code |
| --- | --- | --- |
| The paired interval high end is less than `-m`, and the missingness upper bound is less than `-m` | `harm_established` | `HARM_PAIRED_DIFFERENCE_BELOW_MARGIN` |
| The paired interval high end is less than `-m`, and the missingness upper bound is `-m` or more | `undetermined` | `MISSINGNESS_CAN_FLIP` |
| The paired interval low end is less than `-m`, and the high end is `-m` or more | `undetermined` | `INTERVAL_CROSSES_MARGIN` |
| No harm in the paired interval, and the missingness bounds are on the two sides of `-m` | `undetermined` | `MISSINGNESS_CAN_FLIP` |
| A needed method was refused, or its result names an unasserted assumption | `undetermined` | `PRECONDITION_FAILED` |
| A needed method has no result, or its result is `not_measured` | `undetermined` | `METHOD_NOT_MEASURED` |
| None of the above | `no_harm_found` | none |

Both `statistics-paired` and `statistics-bounds` are needed methods. If the paired interval shows no harm and the bounds have no result, the finding is `undetermined` with `METHOD_NOT_MEASURED`.
The complete-case interval alone cannot show that the missing outcomes do not change the finding.
A goal can have more than one code. Each code occurs one time only.

For `violation_rate` with limit `k`:

| Condition | Goal finding | Code |
| --- | --- | --- |
| Observed violations are more than `k` | `harm_established` | `HARM_VIOLATIONS_ABOVE_LIMIT` |
| Observed violations are `k` or less, and worst-case violations are more than `k` | `undetermined` | `MISSINGNESS_CAN_FLIP` |
| The result states `independent_units_unasserted`, or the method was refused | `undetermined` | `PRECONDITION_FAILED` |
| The method has no result | `undetermined` | `METHOD_NOT_MEASURED` |

Missing outcomes can only add violations. Thus an observed count above `k` is harm for all missing values.

A goal without a criterion gets `no_criterion` and `NO_HARM_CRITERION`.
`judge_reliability` has no harm criterion. Thus it always gets `no_criterion` and `NO_HARM_CRITERION` when a method is selected.
The method row shows the variance components and the coefficients.
A goal with no selected method gets `no_method_selected` and `NO_METHOD_SELECTED`.

The conclusion is `reject` if one or more goals have `harm_established`. Then `reasons` lists the harm codes.
Otherwise the conclusion is `needs_human_review`. Then `reasons` lists the goal codes in a fixed order and ends with `HUMAN_DECISION_REQUIRED`.
`HUMAN_DECISION_REQUIRED` is always present for `needs_human_review`. All results can look good, and a person must still make the decision.

The schema has only `reject` and `needs_human_review` in the `conclusion` enum. A report with `approve` does not meet the contract.

## Multiverse

A multiverse runs a small, declared set of analysis choices. Each choice is one ledger: its own declaration, its own results, and one ledger entry for each selected method.
Examples of a choice are a different split, or infrastructure failures counted as failures instead of as missing outcomes.
The multiverse is descriptive. Do not use it to find the specification that looks best. The policy names the primary choice before results exist.

1. Write the policy with `multiverse` and the harm criteria before results exist.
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
- If the findings are different, the goal gets `undetermined`. Its codes are the codes of all choices without the harm codes, and then `MULTIVERSE_UNSTABLE`.

Thus `reject` needs harm in every choice. If the conclusion changes with the choice, the conclusion is `needs_human_review` with `MULTIVERSE_UNSTABLE`.
Two choices can give identical ledgers, for example when a choice changes no value in the data. eosa accepts this.

eosa binds the ledgers to the choices in order. eosa cannot check that a ledger used the analysis choice that its label names.
The report shows the ledger identity, the declaration identity, and the input identity of each choice.

## Holm test family

The policy can declare one test family. Each member names a choice and the paired rule. The family size is the number of members, fixed in the policy.
eosa reads the `p_value` of the paired test in the ledger of that choice. If the method was refused, has no result, is not `measured`, or has no test, the test counts as `p = 1`.
eosa applies the Holm step-down adjustment, with the same arithmetic as R `stats::p.adjust(method = "holm")`.

The Holm values are descriptive. The conclusion rules use the intervals and the bounds, not the p-values.
A multiverse `reject` needs harm in every choice, so more choices cannot make a `reject` more likely.

## Report

The report has the ledger identity, the policy, the conclusion and reasons, one finding for each goal,
one row for each ledger entry with fixed values, and the refused methods with their codes.
For a multiverse, the ledger, method rows, and refused methods are those of the primary choice.
`multiverse` has one row for each choice with its goal findings and method rows, and `stable` (`false` when a goal has `MULTIVERSE_UNSTABLE`). It is `null` without a `multiverse` block.
`multiplicity` has the Holm family members with the p-value, the counted p-value, and the adjusted p-value. It is `null` without a `test_family`.
The report has no free text. An agent can write a narrative from the report. That narrative has no authority and cannot change the conclusion.
The `result_reason` of a method row is `null`, a `reason` value from the result contract of that method, or `result_not_supplied`. The contract refuses all other values.

The report has these limits:

- `deterministic_rules_only`: fixed rules and templates make the report. No model writes it.
- `criteria_registration_time_not_verified`: eosa cannot prove that the policy existed before the results.
- `ledger_not_authenticated`: the hashes show byte identity, not the producer.
- `no_approval_authority`: the report does not approve a change.

The methods measure different estimands. Thus the report does not compare methods for agreement, and it does not combine their test values.
The Holm family adjusts the same paired test across declared choices only.
