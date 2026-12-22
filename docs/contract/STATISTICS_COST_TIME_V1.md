# Cost and time statistics

Run `eosa statistics-cost --input RUNS.json --json` with
`statistics_cost_time_input.v1`. The input lists every planned run slot,
including a row with missing measurements for a run that never reported.
`run_id` and `(case_id, arm)` must each be unique. A paired case has both a
baseline and a candidate slot. Unpaired runs have distinct case identifiers.
A clustered design assigns each case to one declared group. A paired case uses
the same group in both arms.

| Endpoint state | Meaning of `elapsed_ms` |
| --- | --- |
| `reached` | Milliseconds from the declared clock origin to the endpoint |
| `censored` | Milliseconds observed without reaching the endpoint |
| `failed_before_endpoint` | Definitive failure with no time to the endpoint |
| `missing` | Endpoint observation unavailable |

Each run reports separate `completion` and `acceptance` endpoints on the same
clock. A completed run can fail acceptance. Acceptance requires completion
and its time or observation bound cannot precede completion. A shared
`clock_scope` identifies the timing convention across the entire input.
Human touches, total tokens, and cost in minor units of the declared currency
each use null for missing and zero for a recorded zero.

The method reports per-arm state counts, observed reach fractions, and
possible reach fractions that leave censored and missing endpoints unresolved.
A two-sided Clopper–Pearson interval requires every outcome to be resolved.
Reached-only time summaries include a distribution-free median interval with
its achieved coverage when a finite interval meets the requested confidence.
Exact intervals require measurement-grade runs and a fixed independent sample.
Kaplan–Meier uses reached and right-censored times, counts events before
censoring at ties, and reports a median only when survival reaches one half.
The result withholds that median when a failure or missing time prevents the
estimate from covering the planned population. Its interpretation assumes
noninformative censoring. Clustered runs retain descriptive results. A paired
endpoint reports the mean candidate-minus-baseline difference over reached
pairs. Its exact two-sided sign flip requires a complete set of reached pairs,
a fixed independent sample, declared sign-flip invariance and the existing
2–12 pair enumeration range.

Use `statistics_selection_input.v3` with `compare_versions`, a planned case
inventory, one repeat, `measurement.kind: cost_time` and the same
`measurement.clock_scope`. `complete_cases` and `unavailable_slots` refer to
missing acceptance observations. Censoring and failure remain recorded
observations. Record the result with `statistics-ledger --declaration FILE
--result FILE --json` to get `statistics_ledger.v4`. A
`statistics_synthesis_policy.v2` block names one arm, endpoint and clock
scope, plus at least one explicit cap. `max_median_elapsed_ms` requires an
interval for the full arm population reaching the selected endpoint.
`max_human_touches` caps the median of recorded run totals and requires a fully
recorded arm. Each cap needs only its own interval, so a touch cap remains
evaluable when every endpoint outcome is missing. A finding needs an interval
with an achieved coverage of at least `1 - 0.05 / k`, where `k` is the number of
caps in the registered policy: 95% for one cap, and 97.5% for each of two caps.
Harm follows if one interval is above its cap, so two caps share the error of one
decision. The same level applies to both findings. Set `confidence` in the input
to 0.95 for one cap or 0.975 for two caps. The input value does not change the
necessary level. A lower coverage gives `undetermined` with
`INTERVAL_LEVEL_BELOW_DECISION_LEVEL`. A lower bound
strictly above its cap yields `HARM_COST_TIME_ABOVE_LIMIT`. The JSON records byte identities
and requires human review for the decision.

Python callers can use `parse_cost_time_input` and `summarize_cost_time` from
`eosa.instrument.evidence.statistics_cost`, supplying
`eosa.instrument.service.rare_violation.exact_interval` for the CLI's two-sided
binomial interval.
