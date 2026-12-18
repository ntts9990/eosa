# Statistics ledger and synthesis v1

Status: implemented in `eosa statistics-ledger`.
Contracts: `statistics_ledger.v1`, `statistics_synthesis_policy.v1`, and `statistics_synthesis.v1`.

This step follows [statistics method selection v1](STATISTICS_SELECTION_V1.md).
Each selected method runs on its own. The ledger records every result.
The synthesis reads only the ledger and gives one conclusion.
The conclusion is `reject` or `needs_human_review`. The synthesis cannot approve a change.

## Procedure

1. Write the shape-only declaration. Run `eosa statistics-select` on it.
2. Write the synthesis policy with the harm criteria. Do this before results exist.
3. Run each selected command (`statistics-paired`, `statistics-bounds`, `statistics-rare`) on the same input file. Keep each `--json` output in its own file.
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
`--result` and `--policy` belong to different modes. eosa refuses `--result` with `--ledger`, and `--policy` with `--declaration`.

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

eosa refuses the results in these conditions:

| Reason | Error code | Condition |
| --- | --- | --- |
| `UNSUPPORTED_RESULT_SCHEMA` | `INVALID_INPUT` | The result is not one of the three registered result contracts. |
| `METHOD_NOT_SELECTED` | `INPUT_BINDING_MISMATCH` | The selection refused the method of the result, or did not consider it. |
| `DUPLICATE_METHOD_RESULT` | `INPUT_BINDING_MISMATCH` | Two results are for the same method. |
| `RESULT_INPUT_IDENTITY_MISMATCH` | `INPUT_BINDING_MISMATCH` | The results have different `source.identity` values. |
| `RESULT_SELECTION_MISMATCH` | `INPUT_BINDING_MISMATCH` | The results have different stage or split selections. |
| `DECLARATION_COUNTS_MISMATCH` | `INPUT_BINDING_MISMATCH` | The planned cases, complete cases, or unavailable slots in a result differ from the declaration. |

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

These checks find changes that make the ledger inconsistent. They do not authenticate the ledger.

## Synthesis policy

| Field | Value | Harm criterion |
| --- | --- | --- |
| `compare_versions` | `null`, or `{"harm_margin": m}` with `0 <= m < 1` | The candidate is worse than the baseline by more than `m`. |
| `violation_rate` | `null`, or `{"max_violations": k}` with `0 <= k` | The candidate arm has more than `k` observed violations. |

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
A goal with no selected method gets `no_method_selected` and `NO_METHOD_SELECTED`.

The conclusion is `reject` if one or more goals have `harm_established`. Then `reasons` lists the harm codes.
Otherwise the conclusion is `needs_human_review`. Then `reasons` lists the goal codes in a fixed order and ends with `HUMAN_DECISION_REQUIRED`.
`HUMAN_DECISION_REQUIRED` is always present for `needs_human_review`. All results can look good, and a person must still make the decision.

The schema has only `reject` and `needs_human_review` in the `conclusion` enum. A report with `approve` does not meet the contract.

## Report

The report has the ledger identity, the policy, the conclusion and reasons, one finding for each goal,
one row for each ledger entry with fixed values, and the refused methods with their codes.
The report has no free text. An agent can write a narrative from the report. That narrative has no authority and cannot change the conclusion.
The `result_reason` of a method row is `null`, a `reason` value from the result contract of that method, or `result_not_supplied`. The contract refuses all other values.

The report has these limits:

- `deterministic_rules_only`: fixed rules and templates make the report. No model writes it.
- `criteria_registration_time_not_verified`: eosa cannot prove that the policy existed before the results.
- `ledger_not_authenticated`: the hashes show byte identity, not the producer.
- `no_approval_authority`: the report does not approve a change.

The P0 methods measure different estimands. Thus the report does not compare methods for agreement, and it does not combine their test values.
