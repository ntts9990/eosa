# Three-arm comparison v1

Run `eosa statistics-three-arm --input INPUT --declaration DECLARATION --partition PARTITION --sidecar SIDECAR --json`.

Run `eosa statistics-three-arm --validate-report REPORT --json` to check a saved result. This mode checks the installed JSON Schema and recomputes report consistency. It returns the checked result.

Add `--view summary` without `--json` for a short text. The text gives the decision, difference, interval, missing slot count, and reason of each comparison, followed by the next step. JSON output always contains the full result.

If an independently retained input digest exists, add `--expected-input-sha256 HEX`. The command rejects a different input before it measures outcomes. The result records whether the external digest was checked.

Each of the four files is canonical JSON followed by one line feed. Canonical JSON admits only NFC strings. The command rejects other bytes with `NONCANONICAL_JSON_INPUT` and gives the location of the file.

The declaration fixes the planned arms, slots, case answers, actions, group partition, minimum difference, and bootstrap rows. The declaration file has no self-hash. Each input slot names the SHA-256 digest of the exact declaration file bytes. Canonical JSON writes a whole number without a decimal point, so the integer `0` is a valid minimum difference. The bootstrap seed is an integer from `0` to `2^53 - 1`.

Every planned arm has a different `value` in `arm_identities`. A result file names its arm by this value alone. Two arms with one value therefore reject the exchange, even if their `kind` differs.

The declaration always contains `control_rule`. If control is planned, the value is an object with exactly `rule_id`, `version`, and `rule_source`, and each one is a nonempty string. If control is not planned, the value is `null`. Every other combination is rejected.

`policy.invariant_expected` is a name of 1 to 128 characters or `null`. The value `null` means that the declaration fixes no condition. Every slot then has no observed condition, no slot is excluded, and no slot counts as `condition_mismatch` or `condition_unreported` for its condition. A slot that still reports a condition rejects the whole exchange.

The partition file contains one `clusters` array. Each planned case belongs to exactly one group. The declaration binds the raw partition file digest. The sidecar binds the same partition and the full input file digest.

The primary comparison uses repeat `0`. Extra repeats contribute to the separate agreement count. Retries remain inside one planned slot. Each case has equal weight. Each bootstrap row samples complete groups with replacement. Both comparisons use the same rows.

The report gives the candidate minus baseline and candidate minus control success-rate differences. Each comparison has a 95% interval. When control is planned, the report also gives a 97.5% Bonferroni interval for each of the two claims. The `statistical_decision` records the interval result. The final `decision` can support improvement only on the confirm split, without transcribed judgments, and with a reported budget comparison within the declared cap. Other measured effects remain descriptive or exploratory. An unresolved interval does not establish equivalence.

A missing, duplicate, condition-mismatched, or condition-unreported control slot withholds only the control claim when baseline and candidate remain valid. The report gives the reason and issue count. An unplanned control produces `not_planned` for the control comparison. A missing action does not count as `none`.

The reason `condition_mismatch` means that an observed condition differs from the declared condition, or that a slot names another declaration digest. The reason `condition_unreported` means that an attached slot reports no observed condition although the declaration fixes one. The report counts either slot as missing and does not use its value or action. The budget still counts its reported usage, because an attempt spends the same amount under any condition. When a cap exists, the reader also checks the `budget_state` of this slot.

These reasons withhold a comparison only when the slot belongs to repeat `0`. A condition problem in a later repeat removes that repeat from the agreement count. The comparison can then still have the decision `supported`, and its `decision_reason` is `null`. `slot_issues` and the summary text always give the number of these slots for each arm.

The declared `verifier_profile` fixes the outcome origin of every `graded_observed` slot, including an excluded slot. The profile `goppi_exact_match_v1` permits only `goppi_verifier_recomputed`. The profile `operator_json_stdio_v1` permits only `external_judgment_transcribed`. Every other profile name is rejected, and so is a declaration without this field. One slot with a different origin rejects the whole exchange with `VERIFIER_PROFILE_MISMATCH`. JSON Schema cannot compare the two files, so the reader checks this rule.

An outcome origin of `external_judgment_transcribed` means that the source copied a judgment and did not recompute it. The report keeps the counts, differences, and intervals as descriptive statistics. On the confirm split, a measured comparison that uses an arm with such a slot has the decision `withheld` and the decision reason `external_judgment_transcribed`. A slot in any repeat has this effect. This reason comes before a budget reason, and the budget result still gives its own reason. A comparison between two other arms keeps its decision. An explore result stays `exploratory`. `slot_issues` gives the number of input slots with this origin for each arm on both splits. This number includes the slots that count as missing for another reason.

The action metrics use only observed primary actions. The unnecessary-action rate applies to cases whose expected action is `none`. The opposite-direction rate applies to cases with a declared opposite action. Each metric gives its numerator, denominator, and missing count. A zero denominator gives `not_measured`.

The declaration can set one `budget_cap` for every planned case, repeat, and arm slot. The cap names the cumulative-attempt scope, a duration limit in milliseconds, and a cost limit in US dollars. The budget result sums all reported retries within each slot. It preserves each attempt's duration, cost, source, and retry reason. A reported value of zero is distinct from an unavailable value.

An attempt duration is a finite nonnegative number and can have a fractional part. The declared duration limit is an integer. Each reported duration or cost, and each declared limit, is at most `2^53 - 1`. A total can be larger. The budget result reports duration and cost totals as exact decimal strings. A total has no exponent and no trailing fractional zero, so `0.50` is written as `0.5` and `1E-7` as `0.0000001`. The budget check adds and compares the decimal values of the reported JSON numbers. It does not round a total or use a comparison tolerance.

Without a cap, the budget state is `cap_absent`. A missing required usage value gives `usage_unreported`. A known sum above either limit gives `reported_over_cap`, even when another value is missing. Complete sums within both limits give `reported_within_cap`. A slot with no attempts does not report zero usage. The result checks a source `budget_state` against the computed state when a cap exists.

The budget result gives a separate status for each comparison. An uncertain or exceeded arm withholds only comparisons that use that arm. The success-rate effects remain descriptive when a budget comparison is withheld. `actual_compliance` stays `not_authenticated` because the reported usage is a source claim.

The JSON Schemas and the reader accept the same range for each field value. The reader alone checks rules that compare fields, positions, or files. The file `fixtures/conformance/three-arm-range-vectors-v1/range-vectors.json` lists boundary values and the decided answer for each one. JSON Schema checks field types, states, and declarative relationships. JSON Schema cannot sum attempts or compare dynamic arm groups with slot rows. The result verifier recomputes slot totals, arm counts, budget comparisons, and final decisions. The same decision table produces and verifies the final decision. Python callers can use `validate_three_arm_result` after schema validation.

The final attempt sets the permitted states of a slot. A slot is attached when its final attempt has an attachment digest. An earlier attempt cannot have this digest. The outcome, origin, terminal state, reservation count, and attachment must agree. Inconsistent claims are rejected before measurement.

An unattached slot has no observed action, and its outcome origin is `not_evaluated`. If `r` is the retry limit and `n` is the reservation count, only these states are valid:

| Reservations | Outcome | Terminal state |
| --- | --- | --- |
| `n = 0` | `missing` with `not_started` | `not_started` |
| `1 ≤ n ≤ r` | `missing` with `unknown` | `abandoned` |
| `n = r + 1` | `missing` with `unknown` | `abandoned_retry_limit` |

A reserved slot without an attachment also has no observed condition. The `missing` and `endpoint_failure` terminal states are not valid for an unattached slot.

An attached slot has one of these states:

| Outcome | Terminal state | Outcome origin |
| --- | --- | --- |
| `observed` | `graded_observed` | the origin that the declared profile permits |
| `missing` with `verifier` | `graded_missing` | `not_evaluated` |
| `missing` with `unknown`, for an excluded slot | `graded_observed` | the origin that the declared profile permits |
| `missing` with `unknown`, for an excluded slot | `graded_missing` | `not_evaluated` |
| `missing` with a reason other than `not_started` | `graded_missing` | `goppi_verifier_recomputed` |
| `missing` with a reason other than `not_started` | `missing` | `not_evaluated` |
| `endpoint_failure` | `endpoint_failure` | `not_evaluated` |

A slot is excluded when the declaration sets `invariant_mismatch` to `exclude`, the slot belongs to repeat `0`, and its observed condition is absent or differs from the declared condition. A declaration without a condition excludes no slot. If the condition is absent under this rule, an `observed` outcome is rejected. If the declaration omits `invariant_mismatch` or sets it to `record`, no slot is excluded. If the declaration fixes a condition, an `observed` outcome without a condition is then counted as missing with `condition_unreported`. The same applies to a later repeat under `exclude`.

This reader also accepts four states that the producer does not write: `not_started` with an observed condition, an attached slot with `missing` and `not_evaluated`, an attached slot with `graded_missing` and `goppi_verifier_recomputed`, and an attached slot with `endpoint_failure`. Each one counts only as missing and supplies no value.

An attached slot can report an observed action. The action metrics use this action only when the outcome is observed.

This exchange permits at most three infrastructure retries. One slot therefore has at most four reservations, and this count includes the first reservation. A retry limit of four or more is invalid. A fifth reservation is invalid.

The sidecar checks internal file consistency. The optional external digest checks the full input against a separately retained identity. This direct file command does not verify an exchange manifest. The source, group independence, registration time, and bootstrap generator claim are not independently verified. The sealed bootstrap rows are the numerical source. The report limits interpretation to the declared partition and split. It grants no automatic approval.
