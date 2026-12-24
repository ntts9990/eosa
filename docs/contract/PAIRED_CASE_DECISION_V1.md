# Paired case decision rule v1

Status: implemented in `eosa.instrument.evidence.paired_case_decision`. No eosa command uses it.
The name of the rule in a record is `goppi_eosa.paired_case_decision.v1`. The name of its method is `tango_score_case_table.v1`.

This text defines the full calculation. A second implementation must follow it and must give the results in the [shared samples](#shared-samples).

The rule compares one paired binary difference with a registered threshold, for cases that are single independent units.
It gives only a position: `above` the threshold, or `withheld`.
The limit `e` does not need a condition on how the two arms of a case depend on each other. The only declaration in the input is that the cases are independent.
The caller checks two other points: each arm has its own run ([limit](#what-the-rule-does-not-cover)), and the mixed order was kept ([failed baseline slots](#failed-baseline-slots)).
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
| outcomes | For each planned case, the [outcome](#outcomes-of-a-slot) of the baseline slot and of the candidate slot. |
| `threshold`, `t` | [Decimal text](#decimal-text) with `-1 < t < 1`. For a margin `m` below zero, `t = -m`. |
| `error_per_direction`, `e` | Decimal text with `0 < e <= 0.05`. |
| `cases_independent` | True, false, or unknown (`null`). |

Refuse an input that does not agree with these conditions. Do not calculate a result for it.

`n` is the planned number of cases, not the number of available cases.
`e` is the permitted probability of a wrong `above`. It comes from a fixed rule, never from a measured value. A record names the same text `alpha`.
`t` and the question are also registered before the first outcome is known. If they are chosen after an outcome is known, the limit `e` does not hold.
`cases_independent` declares that the result of one case does not change the probability of another case.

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

### Outcomes of a slot

A slot is one arm of one case. The outcome of a slot is one of these:

| Outcome | Meaning | The slot counts as |
| --- | --- | --- |
| `pass` | A grader judged the answer, and it passed. The version was within its limits. | pass |
| `fail` | A grader judged the answer, and it did not pass. No rule below makes it a missing outcome. | fail |
| A failed slot | The version did not give a usable answer within its limits, and the reason is one of the four below. A right answer that came over the time limit or the budget is also a failed slot. | fail, in the two arms |
| A missing outcome | There is no judged answer and the reason is not one of the four, or a rule that was fixed before the test says that a wrong answer does not count. | fail for the candidate, pass for the baseline |

A slot is a failed slot only if its reason is one of these four. The list is closed.

- `agent_timeout`: the version reached its time limit.
- `agent_budget`: the version used up its budget.
- `agent_answer`: the version gave no answer that a grader can judge.
- `agent_build`: the build of the version failed.

Each other reason is a missing outcome. Examples: a failure of the infrastructure, a problem of the verifier, retries that are used up, a slot that did not start. Another example is `unplanned_image`: the model opened an image itself, the plan did not say that the model accepts images, and the answer is wrong. A right answer of such a slot stays `pass`. A planned case with no record has two missing outcomes.

This version of the rule is for tests in which `pass` means that the task was done. The four reasons are failed slots only in such a test.
In a test that counts a bad event, `pass` means that the event did not occur. This document does not fix how a slot without an answer counts there.
The functions cannot see the kind of the test. They count the four reasons as failures in each test. So do not use them for a test that counts a bad event and has such slots.

This way to count is for the question "is the candidate better?", with `t >= 0`, and for its [opposite question](#the-opposite-question).
For the question "did the candidate not get worse?", [some points are open](#did-the-candidate-not-get-worse).

Do not remove a case because an outcome is missing or failed. `n` stays the planned number.

### Counts

Count the cases after each slot has its value from the table above:

- `improved`, `b`: the baseline slot counts as fail, and the candidate slot counts as pass.
- `worsened`, `c`: the baseline slot counts as pass, and the candidate slot counts as fail.
- All other cases are the same. `b + c <= n`.

This gives these results for a missing outcome:

| Baseline | Candidate | Counts as |
| --- | --- | --- |
| pass | missing | worsened |
| fail | missing | same |
| missing | pass | same |
| missing | fail | worsened |
| missing | missing | worsened |

The filled result has at most as many improved cases and at least as many worsened cases as the complete result. So it is `above` only if the complete result is also `above`. This holds for each reason of a missing outcome.

Count also the failed baseline slots, for [the second calculation](#failed-baseline-slots):

- `failed_baseline_slots`: the number of baseline slots that are failed slots, and this number for each of the four reasons.
- `f_i`: the number of improved cases whose baseline slot is a failed slot.
- `f_s`: the number of same cases whose baseline slot is a failed slot. The candidate slot of these cases counts as fail.

### The opposite question

The rule answers one question: is the mean difference above `t`?
"Improved" is this question with the recorded arms.
For `t >= 0`, "worse" is the same question with the two arms exchanged, with the same `n`, `t`, `e`, and table. Exchange the two slots of each case first. Then give each slot its value and count.
`above` then means that the mean difference is below `-t`.
Do not use a negative `t` for "worse". The exchanged question at `t = -0.2` only says that the mean difference is below 0.2, and a candidate that is better can also give `above`. A plan that asks if the candidate did not get worse uses `t = -margin` for that question, and its improvement threshold, 0 or more, for "worse".
The opposite question has no second calculation and no notice, because its conclusion is a refusal in each case.

### Did the candidate not get worse?

The functions accept a negative threshold, and the calculation is the same. `above` at `t = -margin` means that the mean difference is above `-margin`.
Two conditions apply. "Worse" uses the improvement threshold and not the margin ([the opposite question](#the-opposite-question)). A record that uses one run for the two arms is refused before the calculation ([what the rule does not cover](#what-the-rule-does-not-cover)).

This document does not fix these points for this question:

- how a failed baseline slot counts, and how a missing outcome counts,
- the error `e`,
- the largest permitted margin.

The functions count the slots as in [Outcomes of a slot](#outcomes-of-a-slot) for each threshold. For a negative threshold, that is only what the functions do. It is not a rule for this question.
[Comparison question v1](COMPARISON_QUESTION_V1.md) fixes these points.

## Calculation

Use binary floating-point numbers with 64 bits. Convert `t` and `e` from decimal text to the nearest binary number.

**Step 1. Rule.** The planned unit sizes choose the rule. Never choose it from the outcomes.

- If each planned unit has one case, use this rule.
- If one or more units have more than one case, use [the rule for groups](PAIRED_DECISION_V1.md) for all units.

**Step 2. Truths.** A truth gives each case its own probability to improve and its own probability to get worse. The cases are independent.
There is no condition on the two arms inside a case. The two arms can depend on each other in each possible way.
If `cases_independent` is not true, the result is withheld in step 9.

**Step 3. Statistic.** `S(b, c)` is the score statistic of Tango (1998) for "the difference is `t`". For `t >= 0`, use this order of operations. Each operation is one 64-bit operation, and the brackets give the order. Do not combine a multiplication and an addition into one operation.

- `G = (n * t) * (1 - t)`
- `B = ((-b) - c) + (((2 * n) - b) + c) * t`
- `D = sqrt((B * B) + ((8 * c) * G))`
- `V = ((D - B) / 2) + G`
- `S = ((b - c) - (n * t)) / sqrt(V)`. If `V = 0`, `S = 0`.

For `t < 0`, calculate the statistic of the exchanged result at `-t` in this order, and change its sign: `S(b, c) at t` is `-S(c, b) at -t`.
`V = 0` occurs only for `t = 0` with `b = c = 0`.

**Step 4. Results at least as favorable.** A result is a pair of counts `(b', c')` with `b' >= 0`, `c' >= 0`, and `b' + c' <= n`.
`A(b, c)` is the set of all results with `S(b', c') >= S(b, c) - 0.000000001` (1e-9).

The value 1e-9 is a part of the rule. Two results whose calculated statistics are equal, or nearer than 1e-9, are always in the same set.
Near `t = -1` and `t = 1`, a rounding error can be larger than 1e-9 and can separate two results whose exact statistics are nearer than that. An example is 20 cases at `t = -0.999999` with the results (12, 2) and (7, 0).
The fixed order of step 3 gives each implementation the same sets. The limit `e` does not depend on this, because the probability is calculated for the set that is used.

**Step 5. Family of truths.** The calculation uses these truths. `K` is an integer from 0 to `n`, `s` is `+1` or `-1`, and `0 <= y <= 1`.

- `K` cases always change. Each of them improves with the probability `r` and gets worse with the probability `1 - r`.
- The other `n - K` cases change in one direction only. For `s = +1`, each improves with the probability `y` and never gets worse. For `s = -1`, each gets worse with the probability `y` and never improves.
- The mean difference is `t`: `K * (2r - 1) + s * (n - K) * y = n * t`.

So `r = 1/2 + (n * t - s * (n - K) * y) / (2K)` for `K >= 1`, and the truth exists only if `0 <= r <= 1`:

- `1 <= K < n`: `y` is from `max(0, (s * n * t - K) / (n - K))` to `min(1, (s * n * t + K) / (n - K))`. If the first value is larger than the second, this `K` and `s` have no truth.
- `K = n`: one truth, with `r = (1 + t) / 2`.
- `K = 0`: one truth, with `y = |t|` and `s` the sign of `t`. For `t = 0` no case changes.

Do not leave out a `K`. Each `K` from 0 to `n` has a truth for one or both directions.

For a truth, the improved count is `b1 + j` and the worsened count is `K - b1` if `s = +1`. They are `b1` and `K - b1 + j` if `s = -1`.
`b1` comes from the cases that always change: it has the binomial probability `C(K, b1) * r^b1 * (1 - r)^(K - b1)`.
`j` comes from the other cases, independently of `b1`: it has the binomial probability `C(n - K, j) * y^j * (1 - y)^(n - K - j)`.

`P(A)` of a truth is the sum of the probabilities of the results in `A`.

**Step 6. Largest probability.** `M(A)` is the largest `P(A)` over all truths of step 5.
Calculate a number `Q` with `M(A) <= Q <= M(A) + 1e-10`. `Q` must be an upper limit of the largest value. It must not be the largest value on a grid.
[Upper limit](#upper-limit) gives one method.

**Step 7. Outward rounding.** Let `d = 0.000000001` (1e-9). The probability of the result is `p = min(1, Q + d)`.
The outward rounding is a part of the rule. Use this value at this step in each implementation.

**Step 8. Table.** `above(b, c)` is true if `p <= e` for the set `A(b, c)`.
For each worsened count `c` from 0 to `n`, `T[c]` is the smallest `b` with `b + c <= n` for which `above(b, c)` is true. If there is no such `b`, `T[c]` is `never`.
`required_improved` is the array of the numbers `T[0]`, `T[1]`, and so on, up to the last `T[c]` that is a number. If `T[0]` is `never`, the array is empty.

The table depends only on `n`, `t`, and `e`. It does not depend on the recorded outcomes.
Each planned case count has its own table. A plan with stages of different sizes has one table for each stage.
[Table](#table) gives a method, the form of the table in a record, and the digest.

**Step 9. Result.** Use the first line that applies:

| Order | Condition | `state` | `reason` |
| --- | --- | --- | --- |
| 1 | `cases_independent` is not true | `withheld` | `independence_not_declared` |
| 2 | `n > 200` | `withheld` | `too_many_cases` |
| 3 | `required_improved` has an entry `c`, and `b` is at least this entry | `above` | none |
| 4 | `required_improved` is empty | `withheld` | `too_few_cases` |
| 5 | All other conditions | `withheld` | `not_enough_improved_cases` |

In lines 1 and 2, the table and the probability have no value.
For more than 200 cases the rule gives no table. It never changes to a different method.
The last step compares integers only. A withheld result is not evidence that the difference is at or below the threshold.

## Failed baseline slots

A failed baseline slot counts as a failure of the baseline. That helps the candidate. So the result says when it depends on these slots.

If the state is `above` and `failed_baseline_slots` is 1 or more, make a second calculation. In it, each failed baseline slot is a missing outcome. A missing baseline outcome counts as a pass. Failed candidate slots stay failures.

- An improved case with a failed baseline slot becomes a same case.
- A same case with a failed baseline slot becomes a worsened case. This includes a case in which the two slots failed.
- So the second counts are `b - f_i` improved cases and `c + f_s` worsened cases. Compare them with the same table: the second state is `above` if `required_improved` has an entry `c + f_s` and `b - f_i` is at least this entry. If not, it is `withheld`.

The result has these values:

| Value | Meaning |
| --- | --- |
| `failed_baseline_slots` | The number of failed baseline slots. |
| `failed_baseline_slots_by_reason` | The number for each of the four reasons. |
| `state_with_failed_baseline_missing` | The state of the second calculation. It has no value if the first state is not `above`, or if no baseline slot failed. |
| `baseline_failure_notice` | True if the second state is `withheld`. False in each other condition. |

The notice does not change the first state or its name. It tells the reader that the result is `above` only because failed baseline slots count as failures.
The first state is the result only if the test kept the registered mixed order of the two arms. If an external test did not keep it, or if this is not known, each failed baseline slot is a missing outcome from the start. The state of the second calculation is then the state of the result. If the second calculation has no value, the first state is the state of the result.
The functions do not know the order of the runs. The caller uses `state_with_failed_baseline_missing` for such a test.
A reader of a record makes the two calculations again and refuses the record if one of them is different.
The limit `e` holds for the first state if each failed slot was counted correctly. [What the rule does not cover](#what-the-rule-does-not-cover) has the size of the error for a slot that was counted wrongly.

The rule for groups uses the same outcomes and the same two calculations. [Its text](PAIRED_DECISION_V1.md#failed-baseline-slots) gives the limits of a case for each outcome.
It accepts the same values of `e`, from 0.000001 to 0.05.

## Upper limit

For a fixed `K` and `s`, write `y = low + (high - low) * x` with `0 <= x <= 1`, where `low` and `high` are the ends of the range of step 5.
Then `y`, `1 - y`, `r`, and `1 - r` all have the form `f0 * (1 - x) + f1 * x` with `f0 >= 0` and `f1 >= 0`.
`P(A)` is a polynomial in `x`. Its degree is at most `n`.

Write the polynomial in the Bernstein form: `P(A) = sum of g[i] * C(n, i) * x^i * (1 - x)^(n - i)`, for `i` from 0 to `n`.

- The weights `C(n, i) * x^i * (1 - x)^(n - i)` are not negative, and their sum is 1. So each value of `P(A)` on the range is a weighted mean of the numbers `g[i]`, and the largest `g[i]` is an upper limit.
- `g[0]` and `g[n]` are the values of `P(A)` at the two ends of the range. They are values of real truths.
- `g[i]` is the probability of `A` if `i` of the `n` cases, selected at random, have their probabilities at `high` and the others have them at `low`. So each `g[i]` is a sum of products of numbers that are not negative. The rounding error stays small in relation to the value.

Procedure:

1. Calculate the numbers `g` for each `K` and each `s` on the full range. A range of one point has one value.
2. `best` is the largest value of a real truth that was found. `limit` is the largest `g[i]` of all pieces.
3. If `limit > best + 5e-11`, halve the piece that has the largest `g[i]`. The de Casteljau step gives the numbers `g` of the two halves. Their middle value is a value of a real truth. Do step 2 again.
4. `Q = limit`.

This limit is safe for these reasons. It is larger than each value of the polynomial, not only than the values at some points. It does not use a property of the set `A`. It includes each `K` and both directions.
A different method is permitted if it gives an upper limit with the same accuracy.

## Table

`S` grows with `b` and falls with `c`. So `p` does not grow if `S` grows, and the true values of `above` are the results with the largest statistics.

1. List all results with their statistics. Sort them, the largest statistic first.
2. Find the last result in this order for which `above` is true. A bisection is sufficient. Results with equal statistics have the same set `A`, so they have the same value.
3. `T[c]` is the smallest `b` among the true results with this `c`.

The array `required_improved` has one meaning only if these three conditions are true:

1. For each `c`, the true results are all counts from `T[c]` to `n - c`.
2. `T[c]` never falls when `c` grows.
3. No `T[c]` that is a number comes after a `T[c]` that is `never`.

They follow from the order of the statistic. If `above(b, c)` is true and `S(b', c') >= S(b, c)`, the set `A(b', c')` is a part of the set `A(b, c)`. Its largest probability is then not larger, so `above(b', c')` is true.
`S` grows with `b`: this gives condition 1. `S` falls with `c`: if `above(b, c + 1)` is true, `above(b, c)` is true and `b + c <= n`. So `T[c]` is a number and `T[c] <= T[c + 1]`. This gives conditions 2 and 3.
The order of the statistic was calculated, not derived: `S` grows with `b` and falls with `c` for each `n` up to 200 at the thresholds 0, 0.01, 0.02, 0.03, 0.05, 0.1, and 0.2, and their negative values.
So check the three conditions for each calculated table. If one is false, refuse the calculation.

A check of `T[0]` for `t > 0`: let `k` cases always change, with the probability `(1 + t * n / k) / 2` to improve, and let all other cases never change. The mean difference is `t`. All `k` cases improve with the probability `((1 + t * n / k) / 2)^k`.
For `k = T[0] - 1` this probability must be above `e`. With `t = 0.05` it is 5.51%, 7.78%, 6.62%, and 5.63% for 12, 20, 50, and 100 cases. So no rule for these truths can need fewer improved cases if no case gets worse.

### Table in a record and digest

A table in a record has exactly these six members:

| Member | Value |
| --- | --- |
| `schema` | `goppi_eosa.paired_case_decision_table.v1` |
| `stage` | `held_in` or `held_out` |
| `planned_cases` | `n` |
| `alpha` | `e`, in the canonical decimal form |
| `threshold` | `t`, in the canonical decimal form |
| `required_improved` | The array of step 8. Entry `c` is for `c` worsened cases. |

The array has no entry for a worsened count that cannot be `above`. For such a count, the needed improved count plus the worsened count is larger than `n`.
An empty array means that no result of this number of cases is `above`.

The canonical form is one line of JSON in UTF-8, with the members in the order of their names and with no space:

```json
{"alpha":"0.05","planned_cases":20,"required_improved":[6,8,10,12,14,15],"schema":"goppi_eosa.paired_case_decision_table.v1","stage":"held_out","threshold":"0.05"}
```

The digest is `sha256:` and the lowercase hexadecimal SHA-256 of these bytes. For the example it is `sha256:6d31582d276357249bc7adadd34fcd087452fc5b56e79919832c86e5e788b271`.
The stage is a member, so the digest changes with the stage.

A producer writes the table into its registered plan, before it sees a result. A reader calculates its own table and compares the two arrays. They must be equal in each entry.
If they are different, the record does not agree with this rule. A difference in floating-point arithmetic can show as a different table, before a result exists. For the same table, the state is always the same. The displayed lower limit and the probability can still be different if an implementation does not use the order of step 3.

### Largest case count and time

The rule calculates a table for 200 cases or fewer. For more cases the result is withheld with the reason `too_many_cases`.
A caller that follows [comparison question v1](COMPARISON_QUESTION_V1.md#exceeds-and-declines) uses the rule for groups with one case in each unit for such a test.
A table is necessary one time for each planned case count, threshold, and error. With the table, a result is a comparison of two integers.

The eosa function is Python and uses one process. On one desktop computer it needed this processor time for one table: 0.05 s for 50 cases, 0.4 s for 100 cases, 1.8 s for 150 cases, and 4 to 6 s for 200 cases.
The time grows with about the fourth power of `n`. The probability of one result needs about the time of one table. The displayed lower limit needs the time of one to four tables.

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
- Do not take a new order for each threshold. With a new order, a result can be above one threshold and not above a smaller one. For example, 13 improved and 4 worsened of 20 cases, with `e = 0.05`: at the registered threshold 0.055 the result is `above`, and at the registered threshold 0.05 it is withheld.
- If `cases_independent` is not true, the limit has no value.

## A probability equal to the error

Compare `p` with `e` directly. `p = e` gives a true `above`.
If the largest probability `M(A)` is equal to `e`, or less than 1e-9 below `e`, the outward rounding moves `p` above `e`. The result is then not `above`.
This is the safe result: a value that is as near to the error as the accuracy of the calculation is not accepted.

Two shared samples show this. All 15 cases improve, and `e = 0.000031`. The largest probability is `((1 + t) / 2)^15`.
At `t = 0.001043` it is 4.7e-10 below `e - 1e-9`, and the result is `above`. At `t = 0.001045` it is 4.6e-10 above `e - 1e-9` and below `e`, and the result is withheld.
An implementation without the outward rounding gives `above` for the second sample. An implementation that rounds two times gives a withheld first sample.

## Three arms

A plan with three arms has two comparisons. "Improved" is stated only if both comparisons are `above`, each with `e = 0.05`.
The error is not divided: a wrong statement needs a wrong `above` in a comparison whose true difference is at or below its threshold, and that has a probability of `e` or less.
This holds only with the condition that one passed comparison alone is never reported as "improved".

## Planning numbers

These numbers help to plan the number of cases. They are never a part of a result, and they never decide one.

- `T[0]`: the smallest number of improved cases that is `above` if no case gets worse. It has no value if `required_improved` is empty.
- The chance of `above` for equal cases: each case improves with the probability `u` and gets worse with the probability `w`, with `u >= 0`, `w >= 0`, and `u + w <= 1`. The chance is the sum, over all results with `T[c]` a number and `b >= T[c]`, of `n! / (b! * c! * (n - b - c)!) * u^b * w^c * (1 - u - w)^(n - b - c)`.

With `t = 0.05`, `e = 0.05`, `u = 0.3`, and `w = 0.05`, the chance is 8% for 12 cases, 32% for 20, 71% for 50, and 94% for 100.
`u` and `w` are decimal text. They are assumptions of the planner. A record of a result does not have them.

## Definition and basis

**Definition.** `above` is intended to mean: for each truth of step 2 whose mean difference is at or below `t`, the probability of a result in `A(b, c)` is `e` or less.

**Calculation.** The rule calculates the largest probability over the family of step 5 only. It is not proved that the error is at most `e` for each truth. The probability `p` of a withheld result is not an upper limit over all truths.

| Statement | Basis |
| --- | --- |
| The largest probability is at a mean difference equal to the threshold. | Mathematics. One more improved case, or one fewer worsened case, never leaves the set `A`. So a larger probability to improve, or a smaller probability to get worse, in one case never lowers `P(A)`. |
| A worst truth exists in which each case is one of six kinds: always improved, always worsened, always the same, never worsened, never improved, and always changed. | Mathematics. With the other cases and the difference of one case fixed, `P(A)` is linear in the probability that this case gets worse. So an end of its range is as bad or worse. |
| The cases of one kind have one common probability. | Mathematics (Hoeffding 1956). |
| For a set whose largest probability is near `e` or below it, no truth with a larger probability than the family was found. | A search, not a proof. All counts of the six kinds for case counts from 6 to 30 (not each count at each threshold), at the last accepted and the first refused set. Searches without the six kinds for 6 to 200 cases at the thresholds -0.05, -0.1 and -0.2. A climbing search for 16 to 200 cases at the thresholds 0, 0.05 and 0.1. |
| For a set with a large probability, the family can be too small. | An example: 20 cases, `t = 0.05`, the result (3, 1). The family gives 0.5625. Three cases that always change and improve with 5/6, one case that always gets worse, and 16 cases that never change give 0.5787. The smallest family value for which a difference was found is 0.256. No state depends on such a set. |
| `Q` is an upper limit of the largest probability over the family. | The Bernstein form ([Upper limit](#upper-limit)). |
| `S` grows with `b` and falls with `c`. | A calculation with 50 digits for each `n` up to 200 at the thresholds of [Table](#table). Each calculated table is checked ([Table](#table)). |

The searches and the mathematics of the first five lines are from a statistics review of this rule. They are not part of the tests in this repository.

**Random cases from a population.** The statement holds also for the mean difference of a population, if the planned cases are independent random draws from it.
Each drawn case then has the same probability to improve and the same probability to get worse, before the draw. This is one truth of step 2, and its mean difference is the mean difference of the population. The probability then includes the draw of the cases.

## What the rule does not cover

- **Groups of dependent cases.** Cases that share an outage, a cache, or a time effect are not independent. Use [the rule for groups](PAIRED_DECISION_V1.md).
- **More than one repeat.** A case has one pair of outcomes. The rule does not combine repeats.
- **Cases that are selected, but not at random.** The statement about a population needs independent random draws. For a selection by hand, the rule makes a statement about the planned cases only.
- **A wrongly recorded outcome.** The rule does not correct it. The counts are safe only if a missing outcome is recorded as missing. An example: on a case that the two versions always pass, one baseline outcome is recorded as a failure. With 6 to 60 cases and `t = 0.05`, the probability of a wrong `above` then reached 5.45% (59 cases) if the two arms of each case are independent, and 9.57% (9 cases) if they can depend on each other. At `t` = -0.05, -0.1 and -0.2, a smaller search found 9.43%, 8.81% and 8.69%. A search found these values. They are not upper limits.
- **One run for the two arms.** Each case is then the same in the two arms, and the comparison has no content. For `t >= 0` the result is never `above`. For `t < 0` it is `above` if the number of cases is sufficient, for example 15 cases at `t = -0.2`, also if the candidate is much worse. The rule cannot see this. Refuse a record that uses one run for the two arms.

## Special results

`d` is the outward rounding of step 7. A test compares each line with the function on a grid of case counts, thresholds, and errors. The grid has thresholds near -1 and near 1, and errors from 0.000001 to 0.05.

| Result | What the rule gives |
| --- | --- |
| No case changes, `t >= 0` | `p = 1`, because a truth in which no case gets worse has only results of the set `A`. Withheld. For `t = 0`, `S = 0` by the rule for `V = 0`. |
| No case changes, `t < 0` | `p` is `(1 + t)^n + d` or more. The result is `above` only if `n` is sufficient. With `t = -0.05` and `e = 0.05`, 63 cases are sufficient and 62 are not. |
| Each case improves | The set `A` has this one result. The result is `above` if `p <= e`. If it is not, no result of this plan is `above`, and the reason of each result is `too_few_cases`. With `t = 0.05` and `e = 0.05`, 5 cases are sufficient and 4 are not. |
| Each case gets worse | `A` has all results, and `p = 1`. Withheld for each threshold. The displayed limit is `-1`. |
| One case that improves | `p = (1 + t) / 2 + d`. The result is `above` only if `p <= e`. With `e = 0.05`, it is `above` for `t = -0.900001` and withheld for `t = -0.9`. |
| One case that is the same | `p = 1` for `t >= 0`, and `p = 1 + t + d` for `t < 0`. With `e = 0.05`, it is `above` for `t = -0.96` and withheld for `t = -0.95`. |
| One case that gets worse | `p = 1`. Withheld. |
| `t = 0` | `S = (b - c) / sqrt(b + c)`. Many results have equal statistics. |

## Comparison of two implementations

- The tolerance for a comparison of two calculated statistics or probabilities is 1e-10. It is smaller than the tie value of step 4 and the outward rounding of step 7.
- The largest error of the statistic in binary arithmetic was 5e-15, against a calculation with 50 digits, for each result of each `n` up to 200 at the thresholds of [Table](#table).
- Never use the tolerance to decide a result. A different `state`, `reason`, table, count, notice, or lower limit is a failure, also if the numbers agree within the tolerance.

Two different statistics can be nearer than 1e-9. The nearest pairs for `n` up to 200 at these thresholds have the distances 2.5e-10, 4.8e-10, 6.0e-10, and 6.1e-10. Step 4 puts each such pair into one set.
The next distances are 1.3e-9 and 1.4e-9. No distance is nearer than 3e-10 to the tie value, and the error of the statistic is 5e-15. So the two implementations make the same sets for these inputs.
For other thresholds, a distance can be nearer to the tie value. Two implementations make the same sets there only if they use the order of operations of step 3. A different order can change the displayed lower limit and not the table.

## Shared samples

[`samples.json`](../../fixtures/conformance/paired-case-decision-v1/samples.json) is test material. No eosa command reads it. It has these members:

- `method`: the name of the method. Each expected result has it also.
- `tables`: tables in the form of a record, each with its `digest`. All have `alpha` 0.05 and the stage `held_out`. A table for the stage `held_in` has the same array and a different digest.
  - For the thresholds 0.05 and 0.1: each `n` from 1 to 200. A producer and a reader that calculate at different times must give the same table for each accepted `n`. So the file has each `n`, not a selection.
  - For the thresholds 0 and -0.05: each `n` from 1 to 60.
- `samples`: single results from counts, with the expected `state`, `reason`, `statistic`, `probability` (the value `p` of step 7), and `lower_limit`.
  - `boundary-`: for 6, 8, 10, 12, 14, 16, 20, 23, 30, 43, 50, 100, and 200 cases, the smallest improved count that is `above` with 0 and with 1 worsened case, and one count fewer.
  - `limit-`: four results at two registered thresholds each. They show that the displayed limit depends on the registered threshold.
  - `level-`: a smaller error, as for a share of 0.05.
  - `one-case-`: one case at thresholds from -0.96 to 0.05, with the thresholds next to `2e - 1`.
  - `one-direction-cases-`: a result for which a family without the one-direction cases of step 5 gives a different state.
  - `equal-statistics-`: two results whose statistics are equal. Binary arithmetic gives two different numbers for them.
  - `edge-`: two results whose largest probability is less than 1e-9 from `e - 1e-9`. A missing or a double outward rounding changes the state of one of them.
  - The other names are special results and declarations.
- `outcome_samples`: results from outcomes. `outcomes` has rows with a baseline outcome, a candidate outcome, and the number of cases with this pair. The expected values are the counts, the failed baseline slots, the two states, and the notice. They have one or more samples for each of the four reasons, with a notice and without one, and samples with a reason that is not in the list. One of these has the reason `unplanned_image`.
- `planning`: [planning numbers](#planning-numbers) with the expected `T[0]` and chance.
- `refused`: inputs that must be refused. Each entry has a full input, with one threshold or error that is not permitted. No result exists for it.
- `worst_truth` is information only: the `K` and the value `s * y` at which the reference found the largest probability.

A sample for more than 100 cases has no `lower_limit`, because the reference search for it is slow.
`scripts/paired_case_decision_reference.py` makes the file. It uses decimal arithmetic with 50 digits and a fine search, not a bound, and it does not import eosa.
