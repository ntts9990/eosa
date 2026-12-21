# Three-arm comparison v1

Run `eosa statistics-three-arm --input INPUT --declaration DECLARATION --partition PARTITION --sidecar SIDECAR --json`.

If an independently retained input digest exists, add `--expected-input-sha256 HEX`. The command rejects a different input before it measures outcomes. The result records whether the external digest was checked.

The declaration fixes the planned arms, slots, case answers, actions, group partition, minimum difference, and bootstrap rows. The declaration file has no self-hash. Each input slot names the SHA-256 digest of the declaration file bytes.

The partition file contains one `clusters` array. Each planned case belongs to exactly one group. The declaration binds the raw partition file digest. The sidecar binds the same partition and the full input file digest. The input file must equal canonical JSON followed by one line feed.

The primary comparison uses repeat `0`. Extra repeats contribute to the separate agreement count. Retries remain inside one planned slot. Each case has equal weight. Each bootstrap row samples complete groups with replacement. Both comparisons use the same rows.

The report gives the candidate minus baseline and candidate minus control success-rate differences. Each comparison has a 95% interval. When control is planned, the report also gives a 97.5% Bonferroni interval for each of the two claims. A claim is supported only when its adjusted lower bound exceeds the declared minimum difference. An unresolved interval does not establish equivalence.

A missing, duplicate, or condition-mismatched control slot withholds only the control claim when baseline and candidate remain valid. The report gives the reason and issue count. An unplanned control produces `not_planned` for the control comparison. A missing action does not count as `none`.

The action metrics use only observed primary actions. The unnecessary-action rate applies to cases whose expected action is `none`. The opposite-direction rate applies to cases with a declared opposite action. Each metric gives its numerator, denominator, and missing count. A zero denominator gives `not_measured`.

The sidecar checks internal file consistency. The optional external digest checks the full input against a separately retained identity. This direct file command does not verify an exchange manifest. The source, group independence, registration time, and bootstrap generator claim are not independently verified. The sealed bootstrap rows are the numerical source. The report limits interpretation to the declared partition and split. It grants no automatic approval.
