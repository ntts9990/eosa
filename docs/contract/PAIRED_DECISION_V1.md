# Paired decision rule v1

Status: implemented as `decide_paired_difference` in `eosa.instrument.evidence.paired_decision`.
`decide_paired_outcomes` in `eosa.instrument.evidence.paired_outcome_decision` takes the outcomes of each slot and makes the two calculations for [failed baseline slots](#failed-baseline-slots). No eosa command uses that second function.

This text defines the full calculation. A second implementation must follow it and must give the results in the [shared samples](#shared-samples).

The rule compares one paired binary difference with a registered threshold. It gives only a position: at or above the threshold, below the threshold, or withheld.
`at_or_above` does not say that the candidate is better, also with a positive threshold.
[Statistics ledger v1](STATISTICS_LEDGER_V1.md#paired-decision-interval) tells how eosa uses the rule to find harm.

## Quantity

The rule bounds the expected candidate-minus-baseline change for each planned case. The planned unit sizes are fixed.
Each planned case has the same weight. Thus, a unit with more cases has more weight. The estimate and the two bounds describe this same quantity.

The rule needs a fixed sample of independent units. A unit is one case, or a group of cases that can depend on each other.
The units can have different probabilities of a change. The target is the average over the planned units.

## Inputs

| Input | Condition |
| --- | --- |
| `units` | One or more units. Each unit has three integers: `cases`, `lowest`, and `highest`, with `cases >= 1` and `-cases <= lowest <= highest <= cases`. |
| `independence_declared` | True, false, or unknown (`null`). |
| `threshold`, `t` | A finite number with `-1 < t < 1`. For a harm margin `m`, `t = -m`. |
| `error_per_direction`, `e` | A number with `0.000001 <= e <= 0.05` (1e-6 to 0.05). |

`cases` is the planned number of cases, not the number of available cases.
The net change of a unit is the number of cases that change from fail to pass, minus the number that change from pass to fail.
`lowest` and `highest` are the smallest and the largest value that the net change can have. If all outcomes are available, they are equal.

Refuse a record that uses one run for the two arms. For a negative threshold it gives `at_or_above` if there are sufficient units. The function cannot see this.

Refuse an input that does not agree with these conditions. Do not calculate a result for it.
Refuse, for example: no units, `cases = 0`, `lowest > highest`, `highest > cases`, `t = 1`, `t = -1`, `e = 0`, `e = 0.0000009`, `e = 0.051`, and a value that is not a number or not finite.

A threshold that is a whole number is permitted. The only one is 0. The Python function takes it as the float `0.0` and refuses the integer type. That is a condition of the Python function and not of this rule.

`e` is the permitted probability of a wrong `at_or_above`, and also of a wrong `below`. It comes from a fixed rule, never from a measured value.
The largest value, 0.05, is for a statement that is checked in one direction only. An example is "the candidate is better by the threshold or more".
The harm search of eosa uses 0.025, because it reports the two directions at a level of 95%. The two values use the same calculation.
A family of `k` comparisons can give each comparison `e / k`.

### Missing outcomes

Give each case the smallest and the largest change that its recorded outcomes permit:

| Baseline | Candidate | Smallest | Largest |
| --- | --- | --- | --- |
| pass | missing | -1 | 0 |
| fail | missing | 0 | +1 |
| missing | pass | 0 | +1 |
| missing | fail | -1 | 0 |
| missing | missing | -1 | +1 |

`lowest` is the sum of the smallest changes in the unit. `highest` is the sum of the largest changes.
A unit with no recorded outcome has `lowest = -cases` and `highest = cases`. Do not remove a case or a unit because its outcomes are missing.

Example: a unit has four cases. One changes from fail to pass. One changes from pass to fail. One passed in the baseline and has no candidate outcome. One has no outcome. The smallest changes are +1, -1, -1, -1, and the largest are +1, -1, 0, +1. Thus `cases = 4`, `lowest = -2`, and `highest = 1`.

[The rule for single cases](PAIRED_CASE_DECISION_V1.md#outcomes-of-a-slot) defines the outcomes of a slot: `pass`, `fail`, a failed slot, and a missing outcome.
A failed slot counts as `fail` in the two arms. The table above is for missing outcomes only.

## Calculation

Use binary floating-point numbers with 64 bits.

**Step 1. Sizes.** Calculate these values from the planned sizes:

- `K` = the number of units.
- `N` = the sum of `cases`.
- `S` = the largest `cases`.
- `c = K * S / N`. This is the size ratio. It is 1 if all units have the same size.

**Step 2. Method.** The planned sizes choose the method. Never choose it from the outcomes.

- If `S = 1`, use the binomial method, `clopper_pearson_paired_union.v1`.
- If `S > 1`, use the group method, `chernoff_kl_group_union.v1`, for all units, also for the units with one case.

**Step 3. Error of each limit.** `a = 1 - exp(-e / 2)`. Each bound uses two limits, and each limit has the error `a`.
The value is a little less than `e / 2`. For units with different probabilities, a binomial limit with the error `a` can miss with a probability of up to `-ln(1 - a)`, and that is `e / 2`.
For a small `e`, the literal expression loses digits. Calculate it as `-expm1(-e / 2)`. For the same reason, calculate `1 - a^(1/K)` in step 5 as `-expm1(ln(a) / K)`.

**Step 4. Four totals.** For each unit, use the positive part and the negative part of the net change:

- `P_low` = the sum of `max(lowest, 0)`.
- `M_high` = the sum of `max(-lowest, 0)`.
- `P_high` = the sum of `max(highest, 0)`.
- `M_low` = the sum of `max(-highest, 0)`.

`P_low` and `M_high` are the worst case for the lower bound. `P_high` and `M_low` are the worst case for the upper bound.

**Step 5. Upper limit of a share.** `U(T)` is the one-sided upper limit for a total `T`, where `T` is an integer from 0 to `K * S`. Let `x = T / (K * S)`.

- If `T = 0`, `U = 1 - a^(1/K)`.
- If `T = K * S`, `U = 1`.
- In the binomial method, `U` is the value `p` for which a binomial variable with `K` trials and the probability `p` is `T` or less with the probability `a`.
- In the group method, `U` is the value `p` with `x < p < 1` and `K * (x * ln(x / p) + (1 - x) * ln((1 - x) / (1 - p))) = ln(1 / a)`.

The group formula applies to each real share `x` with `0 < x < 1`. `x` does not have to come from a whole total.

Each of the last two conditions has one solution. When `p` increases, the binomial probability decreases, and the expression of the group method increases. Thus bisection finds the solution: start with the interval from 0 to 1 for the binomial method, or from `x` to 1 for the group method. Stop when there is no floating-point number between the two ends.
Another numerical method is permitted. The error of each `U` must be less than `1e-11 / c`. Then the error of each bound is less than the tolerance of 1e-10.

**Step 6. Outward rounding and scale.** Let `d = 0.000000001` (1e-9). Move each limit outward by `d` first. Then multiply by `c`. Then apply the limit of 0 or 1:

- `high(T) = min(1, c * (U(T) + d))`
- `low(T) = max(0, c * (1 - U(K * S - T) - d))`

The outward rounding is a part of the rule. Use this value at this step in each implementation. Do not use a different value, and do not round the bounds of step 7.

**Step 7. Bounds.**

- `lower = low(P_low) - high(M_high)`
- `upper = high(P_high) - low(M_low)`

**Step 8. Result.** Use the first line that applies:

| Order | Condition | `state` | `reason` |
| --- | --- | --- | --- |
| 1 | `independence_declared` is not true | `withheld` | `independence_not_declared` |
| 2 | `lower >= t` | `at_or_above` | none |
| 3 | `upper < t` | `below` | none |
| 4 | One of the two states is out of reach for these units | `withheld` | `too_few_independent_units` |
| 5 | All other conditions | `withheld` | `interval_crosses_threshold` |

In line 1, the two bounds have no value. Give all other output, also the method, the estimate, the size ratio, and the minimums.

For line 4, run steps 4 to 7 two more times with the same planned units:

- If all cases change from fail to pass (`lowest = highest = cases`), `at_or_above` is out of reach if `lower < t`.
- If all cases change from pass to fail (`lowest = highest = -cases`), `below` is out of reach if `upper >= t`.

A withheld result leaves the position against the threshold open. The bounds can still show a change in one direction.

## Failed baseline slots

A failed baseline slot counts as a failure of the baseline. That helps the candidate. So the result says when it depends on these slots.
The reasons of a failed slot are the closed list of [the rule for single cases](PAIRED_CASE_DECISION_V1.md#outcomes-of-a-slot).
The limits of that text apply here too. It is for tests in which `pass` means that the task was done. If the mixed order of the two arms was not kept, [the second state is the result](PAIRED_CASE_DECISION_V1.md#failed-baseline-slots). For a negative threshold, [some points are open](PAIRED_CASE_DECISION_V1.md#did-the-candidate-not-get-worse), and this section says only what the function does.

The first calculation counts each failed slot as `fail`. A missing outcome leaves its slot open, as in the table of [missing outcomes](#missing-outcomes).
A planned case with no record has two missing outcomes.

If the state is `at_or_above` and one or more baseline slots are failed slots, make a second calculation with the same planned units, the same `t`, and the same `e`.
In it, each failed baseline slot is a missing outcome. Failed candidate slots stay failures. The cases with a failed baseline slot get these limits:

| Candidate slot counts as | First calculation: smallest, largest | Second calculation: smallest, largest |
| --- | --- | --- |
| pass | +1, +1 | 0, +1 |
| fail | 0, 0 | -1, 0 |
| missing | 0, +1 | -1, +1 |

The result has these values:

| Value | Meaning |
| --- | --- |
| `failed_baseline_slots` | The number of failed baseline slots. |
| `failed_baseline_slots_by_reason` | The number for each reason of the list. |
| `state_with_failed_baseline_missing` | The state of the second calculation. It has no value if the first state is not `at_or_above`, or if no baseline slot failed. |
| `baseline_failure_notice` | True if the second state is not `at_or_above`. False in each other condition. |

The notice does not change the first state or its name.
The state `below` has no second calculation and no notice, because its conclusion is a refusal in each case.
A baseline slot with a reason that is not in the list is a missing outcome in the first calculation. It gets no second calculation.

In the second calculation, `lowest` of a unit decreases by its number of failed baseline slots, and `highest` does not change. Thus the lower bound decreases or stays, and only the state `at_or_above` can change.

## A bound that is equal to the threshold

Compare the rounded bounds with `t` directly. `lower = t` gives `at_or_above`. `upper = t` does not give `below`. No shared sample shows this, because the smallest numerical difference changes the result there.
If a bound is equal to the threshold before the outward rounding, the rounding moves it away. The result is then `withheld`.
An estimate that is equal to the threshold has no special rule.

## Other output

- `estimate`: the sum of the net changes divided by `N`. It has no value if an outcome is missing.
- `size_ratio`: `c`.
- `minimum_units_at_or_above` and `minimum_units_below`: the smallest number of units that can reach each state at the same size ratio.
- `minimum_units_no_change`: the smallest number of units that gives `at_or_above` at the same size ratio if no case changes.

For the first two minimums, calculate this value for `n` units. `V_n(x)` is the limit of step 5 with `n` in the place of `K`, for the share `x`:

`B(n) = max(0, c * (1 - V_n(1 - 1/c) - d)) - min(1, c * (V_n(0) + d))`

`1 - 1/c` is the share of a unit size that is not used. Calculate it as `(K * S - N) / (K * S)` with the planned `K`, so that it is exactly 0 if all units have the same size. It is usually not a whole total for `n` units. If it is 0, use the first line of step 5. If not, use the group formula.

The first minimum is the smallest `n >= 1` with `B(n) >= t`. The second is the smallest `n >= 1` with `-B(n) < t`.
The third minimum is the smallest `n >= 1` with `-min(1, c * (V_n(0) + d)) >= t`. It has no value if `t >= 0`. Only the three shared samples with a name that starts with `no-change-minimum-` contain it, as `minimum_units_no_change`.
`B(n)` and `-min(1, c * (V_n(0) + d))` do not decrease when `n` increases. Thus you can double `n` until the condition is true, and then use bisection.
If no `n` up to 2^40 is sufficient, the minimum has no value.
Above 1,000,000 units, two correct implementations can give a different minimum, because the values for `n` and `n + 1` are too close. Do not compare such minimums exactly. eosa accepts 10,000 cases at most.
The minimums are for the reader. Give them also if independence is not declared. They do not decide the result.

## Comparison of two implementations

The tolerance for a comparison of two calculated bounds is 1e-10. It is smaller than the outward rounding of 1e-9.
It is larger than the numerical error of this implementation. Against a calculation with 50 digits, the largest measured error of one limit was 2.3e-12, for values of `e` near 1e-6. For `e >= 0.0001`, the largest measured error of a bound was 4.5e-14.
The measurements used up to 5000 single cases, or up to 6000 units in groups, and a size ratio of up to 200.
A value of `e` below 1e-6 is refused, because the error of the limits can then be larger than the tolerance.

Never use this tolerance to decide a result. The result comes only from the rounded bounds and the threshold.

For the shared samples, a different `state`, `reason`, or `method` is a failure, also if the numbers agree within the tolerance.
No sample has a threshold within 1e-10 of a bound, or of a bound that line 4 of step 8 uses.

For other inputs, a threshold can be within 1e-10 of such a bound. Two correct implementations can then give a different `state` or `reason`.
A program that checks a result must refuse it if the `state` is different. The program does not decide which of the two results is correct.

## Shared samples

[`samples.json`](../../fixtures/conformance/paired-decision-v1/samples.json) has inputs with their expected bounds, results, reasons, and methods.
It is test material. No eosa command reads it.
No sample has an input that must be refused. The member `samples` gives `lowest` and `highest` directly. Test the refusals separately.

- A row in `units` stands for `count` equal units.
- The names that start with `edge-` have a threshold 1e-9 or 2e-9 from a bound. A missing, different, or misplaced outward rounding changes the result of one or more of them.
- The first 59 entries of `samples` have an error of 0.025 or less. They are the samples of the earlier version of the file, and they do not change.
- The entries after them are for the largest error, 0.05. Each pair `error-wide-` and `error-narrow-` has the same input with 0.05 and with 0.025, and the state is different.
- `scripts/paired_decision_reference.py` makes the file. It uses decimal arithmetic with 50 digits and does not import eosa.

The member `outcome_samples` gives the outcomes of each slot, not `lowest` and `highest`:

- A row in `units` stands for `count` equal units of `cases` planned cases. A row in `outcomes` stands for `count` cases of one unit with these two outcomes. A planned case with no row has no record.
- `units` and `units_with_failed_baseline_missing` in the expected values are the ranges for the first and for the second calculation.
- The samples have each of the four reasons with a notice and without a notice. They have single cases and groups, and the errors 0.05 and 0.025.
- They also have a reason outside the list, a failed slot of the candidate only, two failed slots in one case, a case with no record, a first state that is not `at_or_above`, and a missing declaration.
