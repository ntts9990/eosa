# Three-arm comparison v1

Run `eosa statistics-three-arm --input INPUT --declaration DECLARATION --partition PARTITION --sidecar SIDECAR --json`.

Run `eosa statistics-three-arm --validate-report REPORT --json` to check a saved result. This mode checks the installed JSON Schema and recomputes report consistency. It returns the checked result.

If an independently retained input digest exists, add `--expected-input-sha256 HEX`. The command rejects a different input before it measures outcomes. The result records whether the external digest was checked.

The declaration fixes the planned arms, slots, case answers, actions, group partition, minimum difference, and bootstrap rows. The declaration file has no self-hash. It must use canonical JSON followed by one line feed. Each input slot names the SHA-256 digest of those exact bytes. Noncanonical numeric declarations are rejected before comparison.

The partition file contains one `clusters` array. Each planned case belongs to exactly one group. The declaration binds the raw partition file digest. The sidecar binds the same partition and the full input file digest. The input file must equal canonical JSON followed by one line feed.

The primary comparison uses repeat `0`. Extra repeats contribute to the separate agreement count. Retries remain inside one planned slot. Each case has equal weight. Each bootstrap row samples complete groups with replacement. Both comparisons use the same rows.

The report gives the candidate minus baseline and candidate minus control success-rate differences. Each comparison has a 95% interval. When control is planned, the report also gives a 97.5% Bonferroni interval for each of the two claims. The `statistical_decision` records the interval result. The final `decision` can support improvement only on the confirm split with a reported budget comparison within the declared cap. Other measured effects remain descriptive or exploratory. An unresolved interval does not establish equivalence.

A missing, duplicate, or condition-mismatched control slot withholds only the control claim when baseline and candidate remain valid. The report gives the reason and issue count. An unplanned control produces `not_planned` for the control comparison. A missing action does not count as `none`.

The action metrics use only observed primary actions. The unnecessary-action rate applies to cases whose expected action is `none`. The opposite-direction rate applies to cases with a declared opposite action. Each metric gives its numerator, denominator, and missing count. A zero denominator gives `not_measured`.

The declaration can set one `budget_cap` for every planned case, repeat, and arm slot. The cap names the cumulative-attempt scope, a duration limit in milliseconds, and a cost limit in US dollars. The budget result sums all reported retries within each slot. It preserves each attempt's duration, cost, source, and retry reason. A reported value of zero is distinct from an unavailable value.

The budget result reports cost totals as exact decimal strings. It compares the decimal values of the reported JSON numbers. It does not round to cents or use a comparison tolerance.

Without a cap, the budget state is `cap_absent`. A missing required usage value gives `usage_unreported`. A known sum above either limit gives `reported_over_cap`, even when another value is missing. Complete sums within both limits give `reported_within_cap`. A slot with no attempts does not report zero usage. The result checks a source `budget_state` against the computed state when a cap exists.

The budget result gives a separate status for each comparison. An uncertain or exceeded arm withholds only comparisons that use that arm. The success-rate effects remain descriptive when a budget comparison is withheld. `actual_compliance` stays `not_authenticated` because the reported usage is a source claim.

JSON Schema checks field types, states, and declarative relationships. JSON Schema cannot sum attempts or compare dynamic arm groups with slot rows. The result verifier recomputes slot totals, arm counts, budget comparisons, and final decisions. The same decision table produces and verifies the final decision. Python callers can use `validate_three_arm_result` after schema validation.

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
| `observed` | `graded_observed` | `goppi_verifier_recomputed` |
| `missing` with `verifier` | `graded_missing` | `not_evaluated` |
| `missing` with `unknown`, and an observed condition that differs from the declared condition | `graded_observed` | `goppi_verifier_recomputed` |
| `missing` with `unknown`, and an observed condition that differs from the declared condition | `graded_missing` | `not_evaluated` |
| `missing` with a reason other than `not_started` | `graded_missing` | `goppi_verifier_recomputed` |
| `missing` with a reason other than `not_started` | `missing` | `not_evaluated` |
| `endpoint_failure` | `endpoint_failure` | `not_evaluated` |

An attached slot can report an observed action. The action metrics use this action only when the outcome is observed.

This exchange permits at most three infrastructure retries. One slot therefore has at most four reservations, and this count includes the first reservation. A retry limit of four or more is invalid. A fifth reservation is invalid.

The sidecar checks internal file consistency. The optional external digest checks the full input against a separately retained identity. This direct file command does not verify an exchange manifest. The source, group independence, registration time, and bootstrap generator claim are not independently verified. The sealed bootstrap rows are the numerical source. The report limits interpretation to the declared partition and split. It grants no automatic approval.
