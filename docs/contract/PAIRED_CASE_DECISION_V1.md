# Paired case decision rule v1

Status: draft. The maintainer has not chosen this rule yet. The text and the samples can change.
The [shared samples](#shared-samples) are partial. The eosa function is not in the repository yet, and no eosa command uses the rule.
The name of the rule in a record is `goppi_eosa.paired_case_decision.v1`.

This text defines the full calculation. A second implementation must follow it and must give the results in the [shared samples](#shared-samples).

The rule compares one paired binary difference with a registered threshold, for cases that are single independent units.
It gives only a position: `above` the threshold, or `withheld`.
[Paired decision rule v1](PAIRED_DECISION_V1.md) is the rule for groups of cases. Step 1 chooses between the two rules.

## Quantity

The quantity is the mean, over the planned cases, of the candidate pass probability minus the baseline pass probability.
This is the same quantity as in the rule for groups. Each planned case has the same weight.

`above` means: if the mean difference is at the threshold or below it, a result as favorable as this one is rare.
"Rare" has the exact meaning of [the definition](#definition-and-basis).

## Inputs

| Input | Condition |
| --- | --- |
| `cases`, `n` | The planned number of cases. An integer, `n >= 1`. The rule calculates a table for `n <= 200` only. |
| `improved`, `b` | The number of cases that change from fail to pass. An integer, `b >= 0`. |
| `worsened`, `c` | The number of cases that change from pass to fail. An integer, `c >= 0` and `b + c <= n`. |
| `threshold`, `t` | Decimal text with `-1 < t < 1`. For a margin `m` below zero, `t = -m`. |
| `error_per_direction`, `e` | Decimal text with `0 < e <= 0.05`. |
| `cases_independent` | True, false, or unknown (`null`). |
| `arms_separate` | True, false, or unknown (`null`). |

Refuse an input that does not agree with these conditions. Do not calculate a result for it.

### Decimal text

Decimal text is a string. It has these parts, in this order:

1. An optional minus sign.
2. The integer part: `0`, or a digit from 1 to 9 with zero or more digits after it.
3. Optionally a point with one to six digits after it.

Refuse each other form. Do not repair it.

| Text | Result |
| --- | --- |
| `0.05`, `-0.1`, `0` | Accepted. |
| `0.050`, `0.0` | Accepted. Zeros at the end of the fraction do not change the value. `0.050` is the same input as `0.05`. |
| `-0`, `-0.0` | Refused. A zero has no minus sign. |
| `+0.05` | Refused. A plus sign is not permitted. |
| `.05` | Refused. The integer part is necessary. |
| `5e-2` | Refused. An exponent is not permitted. |
| `00.05`, `01` | Refused. A zero before the integer part is not permitted. |
| `0.` | Refused. A point needs a digit after it. |
| `0.0500000` | Refused. It has more than six digits after the point. |
| A space, a comma, or no character | Refused. |
| A JSON number, such as `0.05` without quotation marks | Refused. The input is text. |

The value of the text is the decimal number that it writes. Check the conditions `-1 < t < 1` and `0 < e <= 0.05` with decimal arithmetic, not with binary numbers.
The canonical form has no zeros at the end of the fraction and no point without a fraction. Zero is `0`. The table and its digest use the canonical form, so `0.050` and `0.05` give the same digest.

`n` is the planned number of cases, not the number of available cases.
`e` is the permitted probability of a wrong `above`. It comes from a fixed rule, never from a measured value.
`cases_independent` declares that the result of one case does not change the probability of another case.
`arms_separate` declares that, inside a case, the two arms ran separately, so that the result of one arm does not lower the pass probability of the other arm.

### Missing outcomes

A missing candidate outcome counts as fail. A missing baseline outcome counts as pass. Then count `b` and `c`.

| Baseline | Candidate | Counts as |
| --- | --- | --- |
| pass | missing | worsened |
| fail | missing | same |
| missing | pass | same |
| missing | fail | worsened |
| missing | missing | worsened |

Do not remove a case because an outcome is missing. `n` stays the planned number.
The filled result has at most as many improved cases and at least as many worsened cases as the complete result. So it is `above` only if the complete result is also `above`. This holds for each reason of a missing outcome.

### The opposite question

The rule answers one question: is the mean difference above `t`?
"Improved" is this question with the recorded arms.
"Worse" is the same question with the two arms exchanged: use `c` as the improved count and `b` as the worsened count, with the same `n`, `t`, `e`, and table. Fill missing outcomes after the exchange.
`above` then means that the mean difference is below `-t`.

## Calculation

Use binary floating-point numbers with 64 bits. Convert `t` and `e` from decimal text to the nearest binary number.

**Step 1. Rule.** The planned unit sizes choose the rule. Never choose it from the outcomes.

- If each planned unit has one case, use this rule.
- If one or more units have more than one case, use [the rule for groups](PAIRED_DECISION_V1.md) for all units.

**Step 2. Set of truths.** A truth gives each case its own probabilities to improve and to get worse. The cases are independent. The declarations choose the set of truths:

| `cases_independent` | `arms_separate` | `truths` |
| --- | --- | --- |
| true | true | `separate_runs` |
| true | false or unknown | `any_fixed_set` |
| false or unknown | all values | no set. The result is withheld in step 9. |

- `any_fixed_set`: there is no condition on the two arms inside a case.
- `separate_runs`: inside each case, the square roots of the two probabilities add to 1 or less. This is true if the two arms are independent, and also if they pass or fail together more frequently than that.

A missing second declaration never gives "no result". It gives the larger set of truths.

**Step 3. Statistic.** `S(b, c)` is the score statistic of Tango (1998) for "the difference is `t`". For `t >= 0`:

- `B = -b - c + (2n - b + c) * t`
- `D = sqrt(B * B + 8 * n * c * t * (1 - t))`
- `V = (D - B) / 2 + n * t * (1 - t)`
- `S = (b - c - n * t) / sqrt(V)`. If `V = 0`, `S = 0`.

For `t < 0`, calculate the statistic of the exchanged result at `-t`, and change its sign: `S(b, c) at t` is `-S(c, b) at -t`.
`V = 0` occurs only for `t = 0` with `b = c = 0`.

**Step 4. Results at least as favorable.** A result is a pair of counts `(b', c')` with `b' >= 0`, `c' >= 0`, and `b' + c' <= n`.
`A(b, c)` is the set of all results with `S(b', c') >= S(b, c) - 0.000000001` (1e-9).

The value 1e-9 is a part of the rule. Two results whose statistics are equal, or nearer than 1e-9, are always in the same set. A rounding error cannot separate them.

**Step 5. Family of truths.** The calculation uses these truths. `K` is an integer from 0 to `n`, `s` is `+1` or `-1`, and `0 <= y <= 1`.

- `K` cases vary with one rate `r`.
  - `any_fixed_set`: each of these cases improves with the probability `r` and gets worse with the probability `1 - r`.
  - `separate_runs`: the candidate passes with the probability `r`, and the baseline passes with the probability `1 - r`, independently. The case improves with `r * r`, gets worse with `(1 - r) * (1 - r)`, and stays the same with `2 * r * (1 - r)`.
- The other `n - K` cases change in one direction only. For `s = +1`, each improves with the probability `y` and never gets worse. For `s = -1`, each gets worse with the probability `y` and never improves.
- The mean difference is `t`: `K * (2r - 1) + s * (n - K) * y = n * t`.

So `r = 1/2 + (n * t - s * (n - K) * y) / (2K)` for `K >= 1`, and the truth exists only if `0 <= r <= 1`:

- `1 <= K < n`: `y` is from `max(0, (s * n * t - K) / (n - K))` to `min(1, (s * n * t + K) / (n - K))`. If the first value is larger than the second, this `K` and `s` have no truth.
- `K = n`: one truth, with `r = (1 + t) / 2`.
- `K = 0`: one truth, with `y = |t|` and `s` the sign of `t`. For `t = 0` no case changes.

Do not leave out a `K`. Each `K` from 0 to `n` has a truth for one or both directions.

For a truth, the improved count is `b1 + j` and the worsened count is `c1` if `s = +1`. They are `b1` and `c1 + j` if `s = -1`.
`j` comes from the other cases: it has the binomial probability `C(n - K, j) * y^j * (1 - y)^(n - K - j)`.
`(b1, c1)` comes from the varying cases, independently of `j`:

- `any_fixed_set`: `c1 = K - b1`, and `b1` has the probability `C(K, b1) * r^b1 * (1 - r)^(K - b1)`.
- `separate_runs`: `K! / (b1! * c1! * (K - b1 - c1)!) * r^(2 * b1) * (1 - r)^(2 * c1) * (2 * r * (1 - r))^(K - b1 - c1)`.

`P(A)` of a truth is the sum of the probabilities of the results in `A`.

**Step 6. Largest probability.** `M(A)` is the largest `P(A)` over all truths of step 5.
Calculate a number `Q` with `M(A) <= Q <= M(A) + 1e-10`. `Q` must be an upper limit of the largest value. It must not be the largest value on a grid.
[Upper limit](#upper-limit) gives one method.

**Step 7. Outward rounding.** Let `d = 0.000000001` (1e-9). The probability of the result is `p = min(1, Q + d)`.
The outward rounding is a part of the rule. Use this value at this step in each implementation.

**Step 8. Table.** `above(b, c)` is true if `p <= e` for the set `A(b, c)`.
For each worsened count `c` from 0 to `n`, `T[c]` is the smallest `b` with `b + c <= n` for which `above(b, c)` is true. If there is no such `b`, `T[c]` is `never`.

The table depends only on `n`, `t`, `e`, and `truths`. It does not depend on the recorded outcomes.
Each planned case count has its own table. A plan with stages of different sizes has one table for each stage.
[Table](#table) gives a method, the canonical form, and the digest.

**Step 9. Result.** Use the first line that applies:

| Order | Condition | `state` | `reason` |
| --- | --- | --- | --- |
| 1 | `cases_independent` is not true | `withheld` | `independence_not_declared` |
| 2 | `n > 200` | `withheld` | `too_many_cases` |
| 3 | `T[c]` is a number and `b >= T[c]` | `above` | none |
| 4 | `T[0]` is `never` | `withheld` | `too_few_cases` |
| 5 | All other conditions | `withheld` | `not_enough_improved_cases` |

In line 1, the set of truths, the table, and the probability have no value. In line 2, the table and the probability have no value.
For more than 200 cases the rule gives no table. It never changes to a different method.
The last step compares integers only. A withheld result is not evidence that the difference is at or below the threshold.

## Upper limit

For a fixed `K` and `s`, write `y = low + (high - low) * x` with `0 <= x <= 1`, where `low` and `high` are the ends of the range of step 5.
Then `y`, `1 - y`, `r`, and `1 - r` all have the form `f0 * (1 - x) + f1 * x` with `f0 >= 0` and `f1 >= 0`.
`P(A)` is a polynomial in `x`. Its degree is at most `N`, with `N = n` for `any_fixed_set` and `N = n + K` for `separate_runs`.

Write the polynomial in the Bernstein form: `P(A) = sum of g[i] * C(N, i) * x^i * (1 - x)^(N - i)`, for `i` from 0 to `N`.

- The weights `C(N, i) * x^i * (1 - x)^(N - i)` are not negative, and their sum is 1. So each value of `P(A)` on the range is a weighted mean of the numbers `g[i]`, and the largest `g[i]` is an upper limit.
- `g[0]` and `g[N]` are the values of `P(A)` at the two ends of the range. They are values of real truths.
- `g[i]` is the probability of `A` if `i` of the `N` factors, selected at random, have their value at `high` and the others have their value at `low`. So each `g[i]` is a sum of products of numbers that are not negative. The rounding error stays small in relation to the value.

Procedure:

1. Calculate the numbers `g` for each `K` and each `s` on the full range. A range of one point has one value.
2. `best` is the largest end value found. `limit` is the largest `g[i]` of all pieces.
3. If `limit > best + 5e-11`, halve the piece that has the largest `g[i]`. The de Casteljau step gives the numbers `g` of the two halves. Their middle value is a new end value. Do step 2 again.
4. `Q = limit`.

This limit is safe for these reasons. It is larger than each value of the polynomial, not only than the values at some points. It does not use a property of the set `A`. It includes each `K` and both directions.
A different method is permitted if it gives an upper limit with the same accuracy.

## Table

`S` grows with `b` and falls with `c`. So `p` does not grow if `S` grows, and the true values of `above` are the results with the largest statistics.

1. List all results with their statistics. Sort them, the largest statistic first.
2. Find the last result in this order for which `above` is true. A bisection is sufficient. Results with equal statistics have the same set `A`, so they have the same value.
3. `T[c]` is the smallest `b` among the true results with this `c`.

Check that the true results with each `c` are all counts from `T[c]` to `n - c`. If they are not, refuse the calculation.
The check passed for each `n` up to 200 at the thresholds 0, 0.01, 0.02, 0.03, 0.05, 0.1, and 0.2, and their negative values.

A check of `T[0]` for `any_fixed_set` and `t > 0`: let `k` cases always change, with the probability `(1 + t * n / k) / 2` to improve, and let all other cases never change. The mean difference is `t`. All `k` cases improve with the probability `((1 + t * n / k) / 2)^k`.
For `k = T[0] - 1` this probability must be above `e`. With `t = 0.05` it is 5.51%, 7.78%, 6.62%, and 5.63% for 12, 20, 50, and 100 cases. So no rule for `any_fixed_set` can need fewer improved cases if no case gets worse.

### Canonical form and digest

The canonical form is one line of JSON in UTF-8, with these six members in this order and with no space:

```json
{"cases":20,"error_per_direction":"0.05","rule":"goppi_eosa.paired_case_decision.v1","smallest_improved":[5,7,9,11,12,14,null,null,null,null,null,null,null,null,null,null,null,null,null,null,null],"threshold":"0.05","truths":"separate_runs"}
```

- `smallest_improved` has `n + 1` entries. Entry `c` is `T[c]`. `never` is `null`.
- `threshold` and `error_per_direction` are in the canonical decimal form.
- The digest is `sha256:` and the lowercase hexadecimal SHA-256 of these bytes.

A producer can write the table and its digest into its registered plan. A reader calculates its own table and compares the two.
If they are different, the record does not agree with this rule. A difference in floating-point arithmetic then shows as a different table, before a result exists. It never shows as a different result for the same table.

## Displayed lower limit

The limit is the largest threshold on a grid for which the same result is `above`. The grid has steps of 0.001 from the registered threshold.

Take the set `A = A(b, c)` once, with the statistic at the registered threshold `t`. Use the same set for each threshold of the limit calculation.
For an integer `k`, `t_k = t + k * 0.001`, calculated as a decimal number. `E(k)` is true if `-1 < t_k < 1` and `p <= e`, where `p` comes from steps 5 to 7 for the set `A` and the mean difference `t_k`.

1. `lo` is the largest `k` with `t_k <= -1`. `hi` is the smallest `k` with `t_k >= 1`.
2. If `E(0)` is true, `lo = 0`. If not, `hi = 0`.
3. While `hi - lo > 1`: `mid` is the largest integer that is not larger than `(lo + hi) / 2`. If `E(mid)` is true, `lo = mid`. If not, `hi = mid`.
4. The limit is the larger of `-1` and `t_lo`.

- The limit is at or above `t` exactly when the result is `above`. The limit and the result cannot disagree.
- The set of truths with a mean difference at or below a threshold grows with the threshold, and the set `A` is fixed. So the largest probability over all truths cannot fall when the threshold grows.
- The limit depends on the registered threshold, because the threshold fixes the order of the results. Show the registered threshold with the limit.
- Do not take a new order for each threshold. With a new order, a result can be above one threshold and not above a smaller one. For example, 9 improved and 3 worsened of 12 cases, with `e = 0.05` and `separate_runs`: at the registered threshold 0.03 the result is `above`, and at the registered threshold 0 it is withheld.
- If `cases_independent` is not true, the limit has no value.

## A probability equal to the error

Compare `p` with `e` directly. `p = e` gives a true `above`.
If the largest probability `M(A)` is equal to `e`, or less than 1e-9 below `e`, the outward rounding moves `p` above `e`. The result is then not `above`.
This is the safe result: a value that is as near to the error as the accuracy of the calculation is not accepted.

## Three arms

A plan with three arms has two comparisons. "Improved" is stated only if both comparisons are `above`, each with `e = 0.05`.
The error is not divided: a wrong statement needs a wrong `above` in a comparison whose true difference is at or below its threshold, and that has a probability of `e` or less.
This holds only with the condition that one passed comparison alone is never reported as "improved".

## Definition and basis

**Definition.** `above` is intended to mean: for each truth of the declared set (step 2) whose mean difference is at or below `t`, the probability of a result in `A(b, c)` is `e` or less.

**Calculation.** The rule calculates the largest probability over the family of step 5 only. It does not state that the error is at most `e` for each truth of the set.

| Statement | Basis |
| --- | --- |
| The largest probability is at a mean difference equal to the threshold. | Mathematics. One more improved case, or one fewer worsened case, never leaves the set `A`. So a larger probability to improve, or a smaller probability to get worse, in one case never lowers `P(A)`. |
| A worst truth exists in which each case is one of six kinds: always improved, always worsened, always the same, never worsened, never improved, and the varying kind of step 5. | Mathematics, for the two sets of truths. With the other cases and the difference of one case fixed, `P(A)` is linear in the probability that this case gets worse. So an end of its range is as bad or worse. |
| The cases of one kind have one common probability. | Mathematics for `any_fixed_set` (Hoeffding 1956). For `separate_runs`: mathematics for the two one-direction kinds, a search for the varying kind. |
| The family of step 5 has the largest probability. It has no case that always improves or always gets worse unless `r` or `y` is 0 or 1, and its other cases have one direction. | A search. All counts of the six kinds for 6 to 14 cases (`any_fixed_set`: also 20). A climbing search for 16 to 200 cases. Thresholds 0, 0.05, and 0.1. The largest difference was 0. |
| `Q` is an upper limit of the largest probability over the family. | The Bernstein form ([Upper limit](#upper-limit)). |
| `S` grows with `b` and falls with `c`. | A calculation with 50 digits for each `n` up to 200 at the thresholds of [Table](#table). |

The search and the mathematics of the first four lines are from a statistics review of this rule. They are not part of the tests in this repository.

## What the rule does not cover

- **Groups of dependent cases.** Cases that share an outage, a cache, or a time effect are not independent. Use [the rule for groups](PAIRED_DECISION_V1.md).
- **More than one repeat.** A case has one pair of outcomes. The rule does not combine repeats.
- **`separate_runs` with arms that work against each other.** A grader that sees the two answers and selects one. A verifier that uses the output of the other arm. A budget, a rate limit, or a lock that the two arms share. Do not declare `arms_separate` for these. `any_fixed_set` has no condition on the arms.
- **A population of cases.** `separate_runs` is a statement about the planned cases only. A statement about the population from which random cases come needs `any_fixed_set`.
- **A wrongly recorded outcome.** The rule does not correct it. The filling of [missing outcomes](#missing-outcomes) is safe only if a missing outcome is recorded as missing. An example: on a case that the two versions always pass, one baseline outcome is recorded as a failure. With separate arms and 6 to 60 cases, the probability of a wrong `above` then reached 5.32% for `any_fixed_set` (59 cases) and 10.62% for `separate_runs` (12 cases). With arms that can depend on each other, it reached 9.57% for `any_fixed_set` (9 cases). A search found these values. They are not upper limits.
- **One run for the two arms.** Each case is then the same in the two arms. No wrong `above` results from this, but the comparison has no content.

A seed or a cache that makes the two arms of a case pass or fail together does not break `separate_runs`.

## Special results

| Result | What the rule gives |
| --- | --- |
| No case changes, `t > 0` | The statistic is negative. Withheld. |
| No case changes, `t = 0` | `S = 0` by the rule for `V = 0`. Withheld. |
| No case changes, `t < 0` | `above` if `n` is sufficient. With `t = -0.05`, `e = 0.05`, and `separate_runs`, 100 cases are sufficient and 40 are not. |
| Each case improves | The set `A` has this one result. With `t = 0.05`, `e = 0.05`, and `separate_runs`, 3 cases are sufficient and 2 are not. |
| Each case gets worse | `A` has all results, and `p = 1`. Withheld for each threshold. The displayed limit is `-1`. |
| One case | Withheld for each result with `e <= 0.05`. The reason is `too_few_cases`. |
| `t = 0` | `S = (b - c) / sqrt(b + c)`. Many results have equal statistics. |

## Comparison of two implementations

- The tolerance for a comparison of two calculated statistics or probabilities is 1e-10. It is smaller than the tie value of step 4 and the outward rounding of step 7.
- The largest error of the statistic in binary arithmetic was 5e-15, against a calculation with 50 digits, for each result of each `n` up to 200 at the thresholds of [Table](#table).
- Never use the tolerance to decide a result. A different `state`, `reason`, `truths`, table, or lower limit is a failure, also if the numbers agree within the tolerance.

Two different statistics can be nearer than 1e-9. The nearest pairs for `n` up to 200 at these thresholds have the distances 2.5e-10, 4.8e-10, 6.0e-10, and 6.1e-10. Step 4 puts each such pair into one set.
The next distances are 1.3e-9 and 1.4e-9. No distance is nearer than 3e-10 to the tie value, and the error of the statistic is 5e-15. So the two implementations make the same sets for these inputs.
For other thresholds, a distance can be nearer to the tie value. The two tables then show the difference.

## Shared samples

[`samples.json`](../../fixtures/conformance/paired-case-decision-v1/samples.json) has tables, single results, and refused inputs. It is test material. No eosa command reads it.

The file of this draft is partial. Its member `draft` says so. It has the tables for 6 to 60, 80, 100, and 150 cases, and one table for 200 cases. It does not have the `boundary-` samples yet.

- `tables`: the table and its digest at the thresholds 0.05 and 0.1, with `e = 0.05`, for the two sets of truths. The complete file will have each `n` from 1 to 200. A producer and a reader that calculate at different times must give the same table for each accepted `n`. So the file will have each `n`, not a selection.
- `samples`: single results with the expected `state`, `reason`, `truths`, `statistic`, `probability` (the value `p` of step 7), and `lower_limit`.
  - `boundary-`: for 6, 8, 10, 12, 14, 16, 20, 23, 30, 43, 50, 100, and 200 cases, the smallest improved count that is `above` with 0 and with 1 worsened case, and one count fewer.
  - `limit-`: four results at two registered thresholds each. They show that the displayed limit depends on the registered threshold.
  - `level-`: a smaller error, as for a share of 0.05.
  - The other names are special results and declarations.
- `refused`: inputs that must be refused. Each entry has a full input in `given`, with one threshold or error that is not permitted. No result exists for it.
- `worst_truth` is information only: the `K` and the value `s * y` at which the reference found the largest probability.
- `scripts/paired_case_decision_reference.py` makes the file. It uses decimal arithmetic with 50 digits and a fine search, not a bound, and it does not import eosa.
