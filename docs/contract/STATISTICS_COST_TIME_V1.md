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
Human touches, total tokens, `cost_amount`, and `run_elapsed_ms` each use null
for missing and zero for a recorded zero.

## Cost amount

`cost_amount` is the total cost of the run until it finished or stopped, also for a
failed run. It is a decimal amount in the declared `currency`, as a JSON number.
With `currency: "USD"`, `0.0042` is 0.42 cents and `4` is four dollars. Do not
convert the amount to cents. An amount needs a declared currency.

- A negative amount, a string, a Boolean, NaN, and an infinite number are refused.
- An amount above 1,000,000,000,000 is refused. It is not cut to the limit.
- Negative zero (`-0` or `-0.0`) is equal to zero, so it is a recorded zero. The
  result shows `0`.
- An amount keeps about 15 significant digits. More digits are rounded when the
  file is read, before the other checks. An amount that is too small for a double
  becomes 0.

The result has the same name, `cost_amount`, with the count of recorded amounts,
the median, and the maximum. `design.cost_unit` is `currency_unit`: the amounts
are in the declared currency. The method takes the shortest decimal text of each
number and calculates the median from these texts without a rounding error. Thus
the median of `0.1` and `0.2` is `0.15`. The result is a JSON number, so a median
with more digits than a double can hold is rounded to the nearest double.

The report and the text output of the command show amounts without an exponent,
for example `0.0000001`. The `--json` output uses the canonical JSON number form.
That form has no exponent for amounts from 0.000001, and `1e-7` for the example.

## Time that the run used

`run_elapsed_ms` is the time on the declared clock from the start until the run
finished or stopped. It is null if this time is unknown. The result gives only the
count, the median, and the maximum. The reach fractions, the endpoint medians and
intervals, the Kaplan–Meier median, the sign flip, and the policy caps do not use
it. It does not replace an endpoint time: a finished run without a completion time
stays `missing`.

A run cannot reach completion after it ended. If the time of a reached completion
is later than `run_elapsed_ms`, the input is refused with
`ENDPOINT_ORDER_INCONSISTENT`. Acceptance can come after the end of the run, so its
time is not compared. The bound of a censored completion is not compared.

## Repeats

The input has one baseline and one candidate run at most for each case. This run is
repeat 0. Only repeat 0 is used, also when repeat 0 failed or has no record. No
other repeat replaces it. `additional_repeat_slots_excluded` is the number of the
other repeat slots that the input leaves out, as in
`goppi_eosa.paired_binary_common_input.v1`. It is a required integer from 0 to
9007199254740991; give 0 if there are no other repeats. One slot is one case, one
arm, and one repeat. For example, 10 paired cases with 3 repeats have 60 slots. The
input uses 20 of them, so the value is 40. The result repeats this
declared number in `counts`. It changes no other value.

## Method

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
--result FILE --json` to get `statistics_ledger.v4`, or `statistics_ledger.v7` if
a locked declaration does not have the
[counted outcomes](STATISTICS_LEDGER_V1.md#counted-outcomes). A
`statistics_synthesis_policy.v2` block names one arm, endpoint and clock
scope, plus at least one explicit cap. `max_median_elapsed_ms` requires an
interval for the full arm population reaching the selected endpoint.
`max_human_touches` caps the median of recorded run totals and requires a fully
recorded arm. Each cap needs only its own interval, so a touch cap remains
evaluable when every endpoint outcome is missing. A finding needs an interval
with an achieved coverage of at least `1 - 0.05 / k`, where `k` is the number of
caps in the registered policy: 95% for one cap, and 97.5% for each of two caps.
The limit is exceeded if one interval is above its cap, so two caps share the error
of one decision. The same level applies to both findings. Set `confidence` in the input
to 0.95 for one cap or 0.975 for two caps. The input value does not change the
necessary level. A lower coverage gives `undetermined` with
`INTERVAL_LEVEL_BELOW_DECISION_LEVEL`.

A cap is a registered limit, so its findings have the words of a limit and do not
say "harm":

| Condition | Goal finding | Code |
| --- | --- | --- |
| The policy names the baseline arm | `undetermined` | `COST_ARM_NOT_CANDIDATE` |
| The low end of one interval is above its cap | `limit_exceeded` | `COST_TIME_ABOVE_LIMIT` |
| The high end of each interval is at or below its cap | `limit_not_exceeded` | none |
| A cap is in its interval | `undetermined` | `INTERVAL_CROSSES_LIMIT` |

In the present behaviour of eosa, `limit_exceeded` gives the conclusion `reject` and
the evidence state `criteria_not_met`. See [Evidence state](STATISTICS_LEDGER_V1.md#evidence-state).
The finding is about the candidate: it compares the interval of that arm with the cap.
It does not compare the two arms. The summary and the report show the arm, the endpoint,
each cap, its interval, and the coverage of that interval. The JSON records byte
identities and requires human review for the decision.

Python callers can use `parse_cost_time_input` and `summarize_cost_time` from
`eosa.instrument.evidence.statistics_cost`, supplying
`eosa.instrument.service.rare_violation.exact_interval` for the CLI's two-sided
binomial interval.
