# Case-by-repeat generalizability and Holm adjustment

Status: pure library functions. No command or result contract uses them yet.

This page gives the calculation rules for two functions:

- `eosa.instrument.evidence.generalizability`
- `eosa.instrument.evidence.multiplicity.holm_adjust`

## Input

The input is a table of scores. Row `i` is case `i`. Column `j` is repeat `j`.

- The table must have 2 or more cases and 2 or more repeats.
- Every case must have the same number of repeats (a balanced design).
- Each score must be an integer or a float. A Boolean is not a score.
- The absolute value of each score must be 1e100 or less. This limit keeps
  every sum of squares finite.
- The table must have 1,000,000 scores or fewer.

## Designs

| Design | Use when | Components |
| --- | --- | --- |
| `case_x_repeat` | Repeat `j` is the same condition for all cases, for example the same batch. | `case`, `repeat`, `residual` |
| `repeat_within_case` | Repeat `j` has no shared meaning across cases. | `case`, `residual` |

## Estimates

The function computes the ANOVA mean squares and solves the expected mean
squares. For `n` cases and `k` repeats:

- `case_x_repeat`: `case = (MS_case - MS_residual) / k`,
  `repeat = (MS_repeat - MS_residual) / n`, `residual = MS_residual`.
- `repeat_within_case`: `case = (MS_case - MS_within) / k`,
  `residual = MS_within`.

## Negative estimates

An ANOVA estimate can be negative. The rules are:

1. `components` keeps the negative value. The result does not change it.
2. `negative_components` names each component with a negative value.
3. Each component comes directly from the mean squares. A negative value does
   not change the calculation of a different component.
4. `reliability` sets each negative value to zero before it computes a
   coefficient. This is the only place where a value is set to zero.

A negative estimate usually means that the true component is near zero, or
that the sample is small. Report it. Do not hide it.

REML (for example R lme4) does not give a negative value. With a negative ANOVA
estimate, REML puts that component at zero and estimates the other components
again. The two methods then give different values. When all ANOVA estimates are
positive, REML and ANOVA give the same values for a balanced design.

## Coefficients

`reliability(analysis, repeats=m)` gives the coefficients for the mean over
`m` repeats of each case. `m` must be from 1 to 1,000,000.

- `relative` (generalizability coefficient):
  `case / (case + residual / m)`.
- `absolute` (dependability coefficient):
  `case / (case + (repeat + residual) / m)`. For `repeat_within_case`,
  `repeat` is zero, so `absolute` equals `relative`.
- A coefficient is `null` when its denominator is zero. This occurs when all
  scores are equal.

## Holm adjustment

`holm_adjust` adjusts one planned family of p-values. The plan sets the family
and its size before a result exists.

- Each p-value must be an integer or a float from 0 to 1.
- Put `p = 1` for a planned test that was refused or that failed. Do not remove
  the test from the family.
- The arithmetic is the same as R `stats::p.adjust(method = "holm")`:
  `min(1, cummax((m - i + 1) * p_(i)))` over ascending p-values. The result
  keeps the input order.

## Refusal codes

| Code | Meaning |
| --- | --- |
| `UNKNOWN_DESIGN` | The design is not `case_x_repeat` or `repeat_within_case`. |
| `INVALID_SCORE_TABLE` | The table is not a list of lists. |
| `INSUFFICIENT_CASES` | The table has fewer than 2 cases. |
| `INSUFFICIENT_REPEATS` | The table has fewer than 2 repeats for each case. |
| `UNBALANCED_DESIGN` | The cases have different numbers of repeats. |
| `TOO_MANY_SCORES` | The table has more than 1,000,000 scores. |
| `INVALID_SCORE` | A score is not an integer or a float, or it is NaN. |
| `SCORE_OUT_OF_RANGE` | The absolute value of a score is more than 1e100. |
| `INVALID_DECISION_REPEATS` | `repeats` for `reliability` is not an integer from 1 to 1,000,000. |
| `INVALID_FAMILY` | The p-values are not a list. |
| `EMPTY_FAMILY` | The family has no p-values. |
| `FAMILY_TOO_LARGE` | The family has more than 100,000 p-values. |
| `INVALID_P_VALUE` | A p-value is not an integer or a float from 0 to 1. |

## Reference fixtures

`fixtures/conformance/statistics-gtheory-v1` contains synthetic data only.
`scripts/statistics-gtheory-r-reference.R` makes the files again with R 4.5.2,
lme4 2.0.1, and jsonlite 2.0.0. R is not necessary to install or test eosa.

| Check | Reference | Tolerance |
| --- | --- | --- |
| Mean squares, components, coefficients | R `anova(lm(...))` | relative 1e-10, absolute 1e-12 |
| Components, all ANOVA estimates positive | lme4 `lmer(..., REML = TRUE)` | absolute 1e-7 |
| Components, one ANOVA estimate negative | lme4 boundary fit against the closed-form boundary solution | absolute 1e-7 |
| Holm | `stats::p.adjust(method = "holm")` | exact |

The test code holds these tolerances. The fixture must name the same values.
