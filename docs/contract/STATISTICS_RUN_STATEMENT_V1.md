# Statistics run statement v1

Contract: `statistics_run_statement.v1`.

After a run, the operator can know two things that eosa cannot see:

- if the plan was followed, for example the rule to stop;
- how often the changed code ran. If it did not run, the results say nothing about the effect of the change.

The operator can state both in one file. The file is optional. Give it when you make the ledger:

```sh
eosa statistics-ledger --declaration declaration.json \
  --result paired.json --result bounds.json \
  --run-statement run-statement.json --json > ledger.json
```

eosa does not check if the statement is true. Its scope is `operator_declared_unverified`.
The statement never changes a finding, a conclusion, a reason, or an exit code. A user who states a deviation loses no result.

## Fields

The contract is closed, and all fields are required. `null` means "not stated". It does not mean zero.

| Field | Type | Meaning |
| --- | --- | --- |
| `schema` | `statistics_run_statement.v1` | The contract of the file. |
| `declaration_identity` | `sha256:` with 64 hexadecimal digits, or `null` | The SHA-256 of the declaration file of this run. |
| `plan_followed` | `"yes"`, `"no"`, or `null` | If the plan was followed. |
| `plan_deviations` | 0 to 16 texts, each with 1 to 200 code points | What was not followed. `"no"` needs one text or more. `"yes"` and `null` need an empty list. |
| `changed_code_executions` | integer from 0 to 2^53-1, or `null` | How often the changed code ran. |
| `changed_code_opportunities` | integer from 0 to 2^53-1, or `null` | How often the changed code could have run. It is not smaller than the executions. |

### The two counts

Count only in the runs that the result uses. In this version, that is repeat 0 of each planned case of the candidate.
If you cannot separate the repeats, write `null`. Do not write a total of all repeats.

An opportunity is one time that the changed code could run. An execution is one opportunity at which it ran.
The writer selects the unit, for example one run or one call. The two counts have the same unit.

### The texts

A text has at least one visible letter, number, punctuation mark, or symbol (Unicode categories `L`, `N`, `P`, and `S`). The fillers U+115F, U+1160, U+2800, U+3164, and U+FFA0 show nothing, so they do not count.
It has no control character, format character, lone surrogate, or line separator
(Unicode categories `Cc`, `Cf`, `Cs`, `Zl`, and `Zp`). Do not write private data in a text. eosa keeps it unchanged in the ledger.

## Refusals

| Reason | Error code | Condition |
| --- | --- | --- |
| `SCHEMA_VALIDATION_FAILED` | `INVALID_INPUT` | The file does not agree with the contract. `schema_failure` names the limit, for example `maxLength` with the value 200. eosa does not cut a text. |
| `BYTE_LIMIT_EXCEEDED` | `INPUT_LIMIT_EXCEEDED` | The file has more than 1,048,576 bytes. |
| `INVALID_RUN_STATEMENT` | `INVALID_INPUT` | A value does not have the exact type. For example, `1.0` is not an integer here. |
| `INVALID_PLAN_DEVIATION_TEXT` | `INVALID_INPUT` | A text shows nothing or has a refused character. |
| `EXECUTIONS_EXCEED_OPPORTUNITIES` | `INVALID_INPUT` | The executions are more than the opportunities. |
| `RUN_STATEMENT_DECLARATION_MISMATCH` | `INPUT_BINDING_MISMATCH` | `declaration_identity` names a different declaration. |
| `RUN_STATEMENT_DIGEST_MISMATCH` | `INPUT_BINDING_MISMATCH` | The statement in a ledger does not have its recorded digest. |

Two runs can have the same declaration file, because it has only the shape of the test. Then eosa cannot see that a statement belongs to the other run.

## Ledger

Each ledger version has the optional member `run_statement`:

| Field | Meaning |
| --- | --- |
| `file_sha256` | The SHA-256 of the statement file. |
| `statement_digest` | The `eosa-canonical-json/v1` digest of the statement. |
| `claim_scope` | Always `operator_declared_unverified`. |
| `statement` | The statement, unchanged. |

A ledger without this member stays valid. The ledger cannot know when the operator wrote the statement, so the operator could already know the result.

## Synthesis

The synthesis has the optional member `run_statements`, with one row for each ledger that has a statement, in ledger order. If no ledger has one, the member is absent.

| Field | Meaning |
| --- | --- |
| `choice` | The name of the analysis choice of the ledger. Without a multiverse, it is `primary`. |
| `file_sha256`, `statement_digest`, `claim_scope` | As in the ledger. |
| `declaration_identity`, `plan_followed`, `plan_deviations`, `changed_code_executions`, `changed_code_opportunities` | The stated values, unchanged. |
| `codes` | `PLAN_NOT_FOLLOWED` if `plan_followed` is `"no"`. `CHANGED_CODE_DID_NOT_RUN` if `changed_code_executions` is 0, also for 0 of 0. A `null` gives no code. |

The codes are not in the `reasons` of the conclusion. eosa adds the rows after the conclusion is complete.
So the finding, `conclusion`, `reasons`, `evidence_state`, and exit code are the same with each statement and without one.
This is also true if the changed code did not run: a synthesis can have `criteria_met` and `CHANGED_CODE_DID_NOT_RUN` together. The reader must read both.

The summary shows the statement directly after the first line. The default view shows it after the conclusion and before the JSON. This is the output for the example file `fixtures/examples/statistics/run-statement.json`:

```text
Synthesis: needs_human_review. The evidence does not decide at least one registered criterion.
  This is the old rule of the self-improvement gate. For another test, use statistics_synthesis_policy.v4.
Stated by the operator. eosa did not check it.
  Changed code executions: 0 of 6. The changed code did not run. These results say nothing about the effect of the change.
  Plan followed: no. If the deviation changed which cases ran or when the run stopped, the stated coverage and error limits may not apply. Plan deviations: 1.
  Plan deviation 1: The run did not stop after the third failure, as the plan said.
  The statement does not name the declaration of this run.
```

A count that is `null` gives `Changed code executions: not stated.` An answer that is `null` gives `Plan followed: not stated.`
After `Plan followed: no.` the text says: "If the deviation changed which cases ran or when the run stopped, the stated coverage and error limits may not apply." See [Limits after a deviation](#limits-after-a-deviation).
A number of executions above 0 is only shown. eosa does not say if it is enough.
With more than one analysis choice, each line starts with the name of its choice. If only some choices have a statement, each other choice has the line `No statement.` If no choice has one, the text has no such line. The counts and answers of all choices come before the texts.

### Limits after a deviation

If the deviation changed which cases ran or when the run stopped, the stated coverage and error limits may not apply.
This is also true if the plan itself lets the results decide when to stop, for example "stop after the third failure". Then the limits may not apply even if the operator followed the plan, and the text for `Plan followed: yes.` does not say so.

The rule for `compare_versions` needs a number of independent pairs that does not depend on the results. Then the probability of each wrong finding is 2.5% or less. This example shows what can occur without a fixed number:

- The pairs are independent, and the harm margin is 10 percentage points.
- The candidate is worse by 10.1 percentage points: each pair changes from pass to fail with a probability of 10.1%, and no pair changes from fail to pass. So `no_harm_found` is a wrong finding.
- The operator looks at the finding after every pair and stops at the first `no_harm_found`.

The probability of this wrong finding is 2.6% if the operator looks at up to 100 pairs, and 8.0% for up to 1,000 pairs. The limit is 2.5%. With a number of pairs that is fixed before the run, the probability in this example is not more than 1.2% for each number up to 1,000. The largest value is at 42 pairs.
These are the values for this example only. A different deviation can have a larger or a smaller effect, or none. eosa does not calculate the effect of a stated deviation.

## Report

`render-report` shows the statement directly after the recorded conclusion. A text can be private, so the report shows only the number of texts and the digest of the statement file. With `--local`, it shows the texts.
The ledger, the synthesis JSON, and the summaries always contain the texts. Read them before you share these files.
The report compares the rows with the ledgers. If they are different, or if a statement is missing in the synthesis, it refuses the files with `INPUT_BINDING_MISMATCH` and the reason `REPORT_RUN_STATEMENT_MISMATCH`.
