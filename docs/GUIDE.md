# eosa user guide

**English** · [한국어](GUIDE.ko.md)

This guide holds the details behind the [README](../README.md): install options,
the full quickstart result, supported profiles, local records and what each result
means. It targets `eosa==0.0.7`. Run `eosa capabilities --json` on the executable you
use to confirm its routes; the package version alone does not identify them.
When its help lists `--schema-version`, use `eosa capabilities --schema-version v2 --json`
for the full installed catalog. The default and explicit `v1` selection return the
compatibility catalog.

## Install

eosa needs **Python 3.12+**. File-based CLI workflows are tested with CPython 3.12 on
Linux and macOS: CI runs the full checks on Ubuntu 26.04 (x64) and macOS 26 (arm64)
for every pull request and every push to `main`. They require Unix/POSIX file APIs,
including for ordinary artifact reads.

### CLI

```sh
uv tool install 'eosa==0.0.7'
eosa --help
eosa capabilities --json
```

The app-only install resolves a compatible `eosa-core` automatically. The same
`uv tool install` command updates an older uv-managed `eosa` tool without `--force`.
If your shell cannot find `eosa`, run `uv tool update-shell` and open a new shell.
To run a single command without installing, use `uvx eosa@0.0.7 <command>`.

### Python API

Install the same app version into a Python 3.12 environment:

```sh
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python 'eosa==0.0.7'
.venv/bin/python - <<'PY'
from pathlib import Path
from eosa.instrument.ingest.deepeval_accounting import audit_deepeval_file

result = audit_deepeval_file(Path("/path/to/test_run.json"))
print(result["next_actions"])
PY
```

Automatic intake selects a supported reader from the input shape without guessing a
producer release and returns the current result contracts.

The installed distributions contain runtime code, JSON schemas, and the packaged
`eosa-review` agent skill (installed via `eosa skill install`). This guide, the
synthetic fixtures, and contributor tools live in the GitHub repository and need
a checkout to run.

### Development checkout

Use a checkout to work on the source or run repository examples. Run its commands
through `uv run` inside that directory, keeping the installed tool separate:

```sh
git clone https://github.com/ntts9990/eosa.git
cd eosa
uv sync --frozen --all-groups
uv run --frozen --no-sync eosa capabilities --json
uv run --frozen --no-sync eosa audit-deepeval \
  fixtures/examples/deepeval-auto-4.3.1/ordinary.json --json
```

This reads the same DeepEval file as the README quickstart. The automatic reader
produces `deepeval_accounting.v3`; the file declares no DeepEval version, so the
producer release stays unknown rather than guessed. No version flag, producer
installation, Goppi or provider call is needed. Use the
`uv run --frozen --no-sync eosa` prefix for every checkout command.

## Read the quickstart result

The README quickstart audits a synthetic DeepEval TestRun: unchanged output from a
DeepEval run with fixed metrics, where no model was called. Besides the fields shown
there, the result lists its interpretation limits:

```json
{
  "limitations": [
    "SOURCE_CLAIMS_UNVERIFIED",
    "PLANNED_INVENTORY_UNKNOWN",
    "METRIC_AGGREGATES_NOT_CHECKED",
    "NO_CAUSAL_FAILURE_ATTRIBUTION",
    "NO_STATISTICAL_OR_APPROVAL_AUTHORITY",
    "FLAKY_DECLARATIONS_NOT_CI_OUTCOMES",
    "SOURCE_VERSION_UNKNOWN",
    "SERIALIZED_METRICS_ONLY",
    "EXPECTATION_POPULATION_UNKNOWN",
    "READER_PROFILE_NOT_PRODUCER_VERSION",
    "DATASET_VERSION_NOT_ANALYZED"
  ]
}
```

A zero score is not read as a task failure. Inspect the evaluator error before
drawing conclusions from that metric, and compare the file with the planned case
inventory before claiming that nothing is missing. `INSPECT_EVALUATOR_ERRORS`,
`PLANNED_INVENTORY_UNKNOWN` and `NO_CAUSAL_FAILURE_ATTRIBUTION` make those limits
explicit. Exit `0` means the report was produced, not that the run passed or the
source's verdict was verified.

For your own completed DeepEval TestRun, replace the path and use a
[supported input shape](#supported-profiles). To keep the input and analysis
together, [save them in a local record](#keep-results-you-can-return-to).

## Supported profiles

Support covers selected local payloads, not every producer API, export or version.

| Your input | Supported profile | Start here |
| --- | --- | --- |
| **Goppi** | Paired result exchange v4; completed baseline exchange manifest v2; adopted paired trajectory (format v1 or v2) | [`check-result`](../AGENT_USAGE.md#check-the-recorded-result-of-a-goppi-test) · [`audit-baseline`](../AGENT_USAGE.md#audit-a-completed-goppi-baseline-as-common-evidence) · [`project-baseline`](../AGENT_USAGE.md#project-a-completed-goppi-baseline-into-event-observations) · [`audit-trajectory`](../AGENT_USAGE.md#compare-a-goppi-paired-trajectory) |
| **Langfuse** | Compatible blob arrays or official-CLI list captures; automatic pair selection | [`audit-langfuse`](../AGENT_USAGE.md#account-for-langfuse-score-kinds-and-associations) |
| **DeepEval** | Compatible TestRun; automatic accounting, optional trace view and meaning bindings | [`audit-deepeval`](../AGENT_USAGE.md#account-for-deepeval-scores-and-evaluator-errors) |
| **External common result** | `evidence_result.v1` or `evidence_result.v2` | [`inspect-result`](../AGENT_USAGE.md#inspect-an-external-common-result) |
| **Native evidence** | `eosa.evidence-bundle` / `v1` (0.0.2 used `underwrite.evidence-bundle` / `v1`) | [`ingest` → `measure` → `accept`](#native-measurement-workflow) |
| **Inspect AI** | `inspect.eval-log` / `0.3.263` | `ingest` |
| **OpenInference** | `openinference.traces` / `0.1.38` | `ingest` |
| **OTLP JSON** | `otlp-json.traces` / `0.160.0` | `ingest` |

Since 0.0.3, eosa expects the payload schema `eosa.evidence-bundle.v1` and cannot read
0.0.2 native inputs (`underwrite.evidence-bundle.v1`) or verify 0.0.2 native
acceptance seals. Export native inputs with `eosa.evidence-bundle.v1` and
regenerate derived observations, hashes, seals, receipts, and case IDs. See
[contract migration](../CONTRACT_MIGRATION.md#003-native-identity-break).

### Included workflows

- **Automatic intake:** compatible DeepEval TestRun and Langfuse blob arrays or
  [official-CLI list captures](../AGENT_USAGE.md#read-official-langfuse-cli-captures-offline)
  without selecting a producer version or profile. The actual producer release stays
  unknown when the payload does not establish it; explicit selectors remain for
  reproducing older contracts.
- **Focused views and storage:** selected DeepEval trace structure, version-neutral
  `deepeval_metric_bindings.v2` packs, and Langfuse row-index recording. Follow the
  linked producer workflows above for their separate contracts and limits.
- **Common results:** `inspect-result` also accepts `evidence_result.v2`.
- **Goppi steps:** [`audit-trajectory`](../AGENT_USAGE.md#compare-a-goppi-paired-trajectory)
  compares recorded tool states and evaluation results from a paired+trajectory
  export, including runs that stopped early. Goppi owns evaluation execution and
  local acceptance of external patches; this optional route requires installed
  Goppi with `run verify-paired` for an offline verifier report, and eosa does not
  authenticate the configured executable, its closure work, or declared
  model/provider provenance. Goppi 0.0.7 on npm supplies it:
  `npm install -g @ntts9990/goppi@0.0.7` (Node.js 24.x, or 26.15.1 or
  later on 26.x). Goppi 0.0.7 writes this export only for a run of the self-improvement
  gate; for other runs, see [Check a recorded goppi result](#check-a-recorded-goppi-result).
  eosa does not run tasks or providers, establish causality, or
  measure retry effects.
  [`records audit-trajectory`](../STORAGE.md#retain-a-goppi-paired-trajectory) retains
  the same inputs and result; `records read-trajectory` reopens them without Goppi or
  the original export.

eosa 0.0.7 returns `goppi_trajectory_review.v3` for v1 exports and
`goppi_trajectory_review.v4` for `execution.v2` exports, reporting the export's cycle
status, stage verdict states, and declared runner/provider/model fields strictly as
unverified producer claims (with no fixed provider or model requirement), and offers
`--view outcome-actions`. Check `capabilities --json` on the executable you use before
selecting a view or interpreting a verifier label.

Versions `0.0.x` do not keep backward compatibility. The table shows the
eosa that was released with each Goppi. Other pairs can also work if the first two numbers are the
same; see [Versions and compatibility](../README.md#versions-and-compatibility).

| Goppi | eosa | Notes |
| --- | --- | --- |
| 0.0.7 | 0.0.7 | Released 2027-01-02. Adds `check-result`, which calculates the recorded result of a goppi comparison again, and `review-claim`, which flags weak points in a claim that compares two agent settings. `statistics-ledger` now answers if the new version is worse by more than a margin, also with missing outcomes. Some formats of 0.0.6 are not read any more. See the [changelog](../CHANGELOG.md#007). |
| 0.0.6 | 0.0.6 | Released 2026-12-24. Adds `statistics-select`, which selects statistics methods before a result exists, and `statistics-ledger`, which records the results and gives one overall conclusion. The conclusion is `reject` or `needs_human_review`; it is never an approval. See the [changelog](../CHANGELOG.md#006). |
| 0.0.5 | 0.0.5 | Released 2026-12-18. Goppi, `eosa`, and `eosa-core` use the same version. Adds `statistics-paired`, `statistics-bounds`, and `statistics-rare`; `eosa` now requires `scipy==1.18.1`. Accepts the `claude_code_2_1_341_native` runner profile. Error output on stderr uses `evidence_error.v2`, and `ingest` and `project` errors use `instrument_error.v2`. See the [changelog](../CHANGELOG.md#005). |
| 0.0.4 | 0.0.4 | Adds `audit-authoring` for Goppi public evalset authoring exchanges. `eosa-core` 0.0.4 ships with `eosa` 0.0.4. |
| 0.0.3 | 0.0.3 | Adds `pi_1_8_0` / `native_pi_1_8_lifecycle.v1` trajectory review and record validation; `eosa-core` 0.0.3 ships with `eosa` 0.0.3. |
| 0.0.2 | 0.0.2 | Historical paired release. Later versions refuse its native inputs. |

Generic `ingest` / `project` normalizes supported exports; external observations do
not enter the current `measure` path. Goppi `audit-baseline` produces descriptive
common evidence, while `project-baseline` can produce native event observations.
`inspect-result` screens the installed common-result contract and counts items
without verifying source truth or admitting them to measurement or acceptance. Its
action view counts recorded next checks, not executed tools.

See [artifact requirements](../AGENT_USAGE.md#get-the-right-producer-artifact) and
[producer checks](../EVIDENCE_REVIEW.md) for fixture origins and tested scope. A
controlled fixture does not prove live-server interoperability or export
completeness.

## Native measurement workflow

Run this example from the root of a [development checkout](#development-checkout).
It uses the 0.0.3 native selector, policies, and fixtures.

```sh
mkdir -p output
uv run --frozen --no-sync eosa ingest \
  --format eosa.evidence-bundle --version v1 \
  --file fixtures/examples/event-measurement/bundle.json --json \
  > output/observation.json

uv run --frozen --no-sync eosa measure \
  --observation output/observation.json \
  --policy fixtures/examples/event-acceptance/policy.json --json \
  > output/read-event.json

uv run --frozen --no-sync eosa accept \
  --candidate fixtures/examples/event-acceptance/candidate-single.json \
  --claims fixtures/examples/event-acceptance/claims.json \
  --read output/read-event.json --json
```

This measures a synthetic binary-event proportion, not general quality or latency.
The `read.v2` uses an explicit `measurement_policy.v3`; calibration diagnostics do not
vote on its verdict. The final classification is `screened`, requires human review,
and keeps `merge_authorized` false. Repeat `--read` for each required claim. See
[measurement meaning](../AGENT_USAGE.md#measurement-meaning-and-migration).

## Compare two versions with statistics

eosa can answer this question: did the candidate become worse than the baseline by
more than you accept? You set the largest loss that you accept. This is the
`harm_margin`. Set it before you see the results.

**Use `harm_margin` only if the outcome value 1 means correct.** The input and the policy both
say this with `one_means`: `pass` or `bad_event`. eosa refuses a margin with `bad_event`, such
as a leaked secret. For such a test, use `max_violations` with `"violation_value": 1` in
the `statistics-rare` policy. It answers a different question: is the number of bad events in
the candidate above your limit? It does not decide if the candidate became worse than the baseline.

The answer has a finding and a conclusion. For this comparison, the findings are:

| Finding | Meaning | Conclusion |
| --- | --- | --- |
| `harm_established` | The evidence shows that the candidate is worse by more than the margin. | `reject` |
| `harm_with_blanks` | The candidate is worse by more than the margin only if the missing outcomes count against it. | `reject` |
| `no_harm_found` | The evidence shows that the loss is not more than the margin. This does not mean that the candidate is better. | `needs_human_review` |
| `undetermined` | The evidence does not decide if the candidate is worse by more than the margin. | `needs_human_review` |

No conclusion approves a change. A person decides.

`needs_human_review` has more than one cause. The field `evidence_state` separates
them, and the first line of the output shows its sentence:

| `evidence_state` | Sentence in the first line | Conclusion |
| --- | --- | --- |
| `criteria_not_met` | At least one registered criterion is not met. | `reject` |
| `evidence_insufficient` | The evidence does not decide at least one registered criterion. | `needs_human_review` |
| `criteria_met` | Every registered criterion is met. A person makes the decision now. | `needs_human_review` |
| `no_criterion_registered` | No goal has a registered criterion, so eosa makes no finding. | `needs_human_review` |

`criteria_met` is not an approval. The line also names each met goal with its number of
planned cases, for example `Met: violation_rate (not above the limit, 1 planned case).`
For `reject`, it names each failed goal, for example
`Failed: violation_rate (above the limit).`

A goal can also have a limit that you register before the test, such as the largest
number of violations (`max_violations`). Its findings are `limit_exceeded` and
`limit_not_exceeded`. A candidate with more violations than the limit gets `reject`,
also if the baseline has the same number or more. The output shows the count of each
version next to the limit. `limit_not_exceeded` says only that the count is within the
limit. It does not say that the violation rate is low. Register a limit below the number
of planned cases. No result can exceed an equal or larger limit, so eosa then gives `undetermined`
with the code `LIMIT_CANNOT_BE_EXCEEDED`.

**You choose how blanks count against this limit.** A blank is a planned outcome that is not
available. The policy version `statistics_synthesis_policy.v4` (after eosa 0.0.6) has the field
`blanks` next to `max_violations`:

- `count_as_failures`: observed failures plus blanks above the limit give `reject`.
- `person_decides`: only observed failures above the limit give `reject`. If the blanks
  would take the count above the limit, the output says so below the conclusion.

If the agent had a timeout, the same line gives the number, for example `agent_timeout 3`.
There is no line if the ledger has no violation result.

The choice is only for the limit. For the comparison of the two versions, `missing_outcomes`
says what a blank does.

eosa has no default. Without the field, it stops and shows the two values. Choose before the
test, and keep the SHA-256 of the policy file. eosa cannot check when you wrote the policy.
With version 2 of the paired input, `statistics-rare` always counts the failures and the blanks
separately. If the value 1 means correct (`violation_value` is 0), a timeout, a cost overrun, a
build failure, or no acceptable answer is an observed failure, not a blank. If 1 means a bad
event (`violation_value` is 1), a timeout, a cost overrun, a build failure, or no acceptable
answer is a blank.
See [blanks and the limit](contract/STATISTICS_BLANKS_V1.md).

### Compare the recorded outcomes

This is the path for each new test. The rule is in
[the comparison question](contract/COMPARISON_QUESTION_V1.md#harm-margin-in-eosa-alone).
You write these values before the run:

| Where | Field | Value |
| --- | --- | --- |
| Paired input, version 2, and policy, version 4 | `one_means` | `pass`: the recorded value 1 means correct. `bad_event`: it means a bad event. |
| Policy, version 4 | `harm_margin` | The loss that you accept, as text from `"0"` to `"0.2"`. `"0.1"` is 10 percentage points. |
| Policy, version 4 | `missing_outcomes` | `count_against_candidate`: a missing outcome gets the value that does not help the candidate. `refuse`: one missing outcome gives `reject`. |

In the paired input, a slot with a time limit, a budget limit, a failed build, or no usable
answer is `endpoint_failure`. In this comparison (`one_means` is `pass`), it is a failure of the
version, not a missing outcome; in a `bad_event` violation count (`violation_value` is 1), it is
a blank. Each other reason is a missing outcome. For the baseline, a stop never makes the
candidate look better.
Write `mixed_order_kept` and the `run` of each slot as `null` if you do not know them.

**You need enough independent cases.** If no case changes, `no_harm_found` needs 63 cases for a
margin of 0.05, 31 cases for 0.1, and 15 cases for 0.2. If one case changes from pass to fail and
no case changes from fail to pass, it needs 97, 47, and 23 cases. With 30 cases and a margin of
0.1, 8 cases that become worse give `reject`, and 7 do not. Repeated runs of one case are not
more cases. Groups of dependent cases also get a finding. Then the groups must be independent of
each other, and eosa counts groups, not cases.

Run this example from the root of a [development checkout](#development-checkout). There, put
`uv run --frozen --no-sync` before each `eosa` command. The files are synthetic. The new version
had two time limits and one missing outcome in 30 cases:

```sh
work=$(mktemp -d)
examples=fixtures/examples/statistics
cat > "$work/plan.json" <<'JSON'
{"schema": "statistics_selection_input.v1", "goals": ["compare_versions"],
 "measurement": {"kind": "binary", "levels": null},
 "structure": {"arms": 2, "pairing": "paired_by_case", "unit_of_analysis": "case",
  "independent_units": true, "planned_inventory": true},
 "counts": {"planned_cases": 30, "complete_cases": 30, "unavailable_slots": 0,
  "runs": 1, "judges": 1, "dimensions": 1, "agent_configs": 2}}
JSON
cat > "$work/criteria.json" <<'JSON'
{"schema": "statistics_synthesis_policy.v4", "one_means": "pass",
 "compare_versions": {"harm_margin": "0.1", "missing_outcomes": "count_against_candidate"},
 "violation_rate": null}
JSON
eosa statistics-paired --make-policy --input "$examples/comparison-input.json" \
  --seed-from-declaration "$work/plan.json" --independent-units \
  --sign-flip-invariance --pre-outcome-uniform-sampling \
  --json > "$work/new-paired-policy.json"
eosa statistics-paired --input "$examples/comparison-input.json" \
  --policy "$work/new-paired-policy.json" --json > "$work/new-paired.json"
eosa statistics-bounds --input "$examples/comparison-input.json" \
  --json > "$work/new-bounds.json"
eosa statistics-ledger --declaration "$work/plan.json" \
  --result "$work/new-paired.json" --result "$work/new-bounds.json" \
  --json > "$work/new-ledger.json"
eosa statistics-ledger --ledger "$work/new-ledger.json" \
  --policy "$work/criteria.json" --view summary
```

The output starts with the stops and the missing outcomes of each version, because they can
change the answer:

```text
Synthesis: needs_human_review. The evidence does not decide at least one registered criterion.
  Time limits: new version 2, old version 0. No usable answer: old version 1.
  Missing outcomes: new version 1 (infra).
  Question: is the new version worse by more than the margin? Margin: 10 percentage points. Planned cases: 30. Rule: single cases (30). A missing outcome counts against the new version.
  A failure without a reason can be a time limit. The programs cannot see this.
```

The margin is not exceeded, and the outcomes also do not show that it is met. So the finding is
`undetermined` with the code `MARGIN_NOT_MET`, and a person decides.

If the test ran outside goppi, write `"source": "external"` in the paired input. The calculation
does not change. Each view then says that the test has no sealed result and that this is not a
result of the comparison.

The error limit of this rule is 5% for each of the two wrong findings, if the units are
independent and their number was fixed before the run. Set `--independent-units` only if you have
evidence for it. Without it, the finding is `undetermined` with `PRECONDITION_FAILED`. The other
options describe the interval in the result of `statistics-paired`. They do not change this
finding.

### The old rule, only for the gate of an agent that improves itself

Version 1 of the policy reads only version 1 of the paired input. eosa calculates with it only if
you add `--for-self-improvement-gate`. eosa cannot see if this is true. Without the option, it
refuses the policy and says what to write. The rest of this section is about this rule, and about
the commands that both rules use.

**You need enough independent cases.** Repeated runs of one case are not more cases.
If no case changes between the two versions, `no_harm_found` needs 86 cases for a
margin of 0.05, 42 cases for 0.1, and 20 cases for 0.2. If no case changes, fewer
cases give `undetermined`. Each case that becomes worse increases these numbers. If one
case changes from pass to fail and no case changes from fail to pass, `no_harm_found`
needs 126 cases for a margin of 0.05 and 62 cases for 0.1. With a margin of 0,
unchanged cases alone never give `no_harm_found`, however many you have.

**One missing outcome is enough to prevent a finding.** The finding is then
`undetermined`, also if the other cases became worse. Version 1 of the paired
input with groups is not read any more (`VERSION_NOT_READ`); use version 2 of
the paired input and `statistics_synthesis_policy.v4` for groups.

Start with `statistics-select`. It reads the shape of your data and names the commands
to run. It reads no results. Run this example from the root of a
[development checkout](#development-checkout). There, put `uv run --frozen --no-sync`
before each `eosa` command. The commands `statistics-select` and `statistics-ledger`
and the option `--make-policy` are new in eosa 0.0.6. The files are synthetic:

```sh
work=$(mktemp -d)
examples=fixtures/examples/statistics
cat > "$work/declaration.json" <<'JSON'
{"schema": "statistics_selection_input.v1", "goals": ["compare_versions"],
 "measurement": {"kind": "binary", "levels": null},
 "structure": {"arms": 2, "pairing": "paired_by_case", "unit_of_analysis": "case",
  "independent_units": true, "planned_inventory": true},
 "counts": {"planned_cases": 6, "complete_cases": 6, "unavailable_slots": 0,
  "runs": 1, "judges": 1, "dimensions": 1, "agent_configs": 2}}
JSON
cat > "$work/harm-policy.json" <<'JSON'
{"schema": "statistics_synthesis_policy.v1",
 "compare_versions": {"harm_margin": 0.1}, "violation_rate": null}
JSON
eosa statistics-select --input "$work/declaration.json" --human
eosa statistics-paired --make-policy --input "$examples/report-paired-input.json" \
  --seed-from-declaration "$work/declaration.json" --independent-units \
  --sign-flip-invariance --fixed-sample --pre-outcome-uniform-sampling \
  --json > "$work/paired-policy.json"
eosa statistics-paired --input "$examples/report-paired-input.json" \
  --policy "$work/paired-policy.json" --json > "$work/paired.json"
eosa statistics-bounds --input "$examples/report-paired-input.json" \
  --json > "$work/bounds.json"
eosa statistics-ledger --declaration "$work/declaration.json" \
  --result "$work/paired.json" --result "$work/bounds.json" \
  --json > "$work/ledger.json"
eosa statistics-ledger --ledger "$work/ledger.json" \
  --for-self-improvement-gate --policy "$work/harm-policy.json" --view summary
```

`statistics-select` also says, before the run, what this number of cases can show. The
last lines of its output are:

```text
Before the run, compare_versions (information only):
  Declared independent pairs: 6.
  If no pair changes and no outcome is missing, eosa can say at most: not worse by more than 52 percentage points.
  This limit is rounded up. Each pair that changes from pass to fail makes it larger.
  Smallest number of pairs that the rule of eosa needs for a margin in percentage points, if no pair changes: 86 for 5, 42 for 10, 20 for 20, 13 for 30.
  For a margin of 0, no number of unchanged pairs is enough.
  If pairs change from pass to fail, you need more pairs, for example 126 for 5 with one such pair.
  The margin is the loss that you accept. Do not take it from this limit. Register it before the run as compare_versions.harm_margin in the policy for statistics-ledger. Use harm_margin only if outcome value 1 means correct (one_means "pass"); if 1 means a bad event (one_means "bad_event"), use violation_rate.max_violations instead.
```

The margin is the largest loss that you accept. Do not take it from these numbers. The
numbers come from the old rule, which decides with an error of 2.5% for each wrong finding. For
version 4 of the policy, fewer pairs are enough: use the numbers above. They are
information only. Goppi uses its own rule, so it needs other numbers of pairs. The
command does not refuse a small test. The JSON output has the same
numbers in `no_change_preview`.

In this example, two of the six cases change from fail to pass and four do not change.
This does not decide the question of the margin, so the finding is `undetermined` with
the code `INSUFFICIENT_INDEPENDENT_UNITS`. The output of the last command starts with:

```text
Synthesis: needs_human_review. The evidence does not decide at least one registered criterion.
  This is the old rule of the self-improvement gate. For another test, use statistics_synthesis_policy.v4.
compare_versions: evidence leaves the finding undetermined (harm_margin)
  Registered margin: 10 percentage points. A loss up to this margin is not called harm.
```

eosa cannot see if you followed your plan or how often the changed code ran. You can
state both in a file and add it to the command that makes the ledger:
`--run-statement "$examples/run-statement.json"`. The synthesis then shows your statement
after its first line:

```text
Synthesis: needs_human_review. The evidence does not decide at least one registered criterion.
  This is the old rule of the self-improvement gate. For another test, use statistics_synthesis_policy.v4.
Stated by the operator. eosa did not check it.
  Changed code executions: 0 of 6. The changed code did not run. These results say nothing about the effect of the change.
  Plan followed: no. If the deviation changed which cases ran or when the run stopped, the stated coverage and error limits may not apply. Plan deviations: 1.
  Plan deviation 1: The run did not stop after the third failure, as the plan said.
  The statement does not name the declaration of this run.
```

The statement changes no finding, conclusion, reason, or exit code. If a value is
unknown, write `null`. Use 0 only if you know that the changed code did not run. The
error limits of eosa need a fixed number of cases. If you stopped the run because of its
results, they do not apply. See
[run statement](contract/STATISTICS_RUN_STATEMENT_V1.md).

Lock the declaration before the run: write it with all planned cases complete and with
`unavailable_slots` 0, and keep the file. Do not change it after the run. An outcome can
stay unavailable, for example because the time ran out. eosa then still makes the ledger,
and it shows the declared and the counted numbers side by side. This is new after eosa
0.0.6, which refused these results with `DECLARATION_COUNTS_MISMATCH`. In this example,
the two outcomes of one of twelve cases are missing. Nobody stated that the number of
cases was fixed, so `--fixed-sample` is not in the first command:

```sh
missing="$examples/common-missing-input.json"
sed 's/"planned_cases": 6, "complete_cases": 6/"planned_cases": 12, "complete_cases": 12/' \
  "$work/declaration.json" > "$work/locked-declaration.json"
eosa statistics-paired --make-policy --input "$missing" \
  --seed-from-declaration "$work/locked-declaration.json" --independent-units \
  --sign-flip-invariance --pre-outcome-uniform-sampling \
  --json > "$work/blank-policy.json"
eosa statistics-paired --input "$missing" --policy "$work/blank-policy.json" \
  --json > "$work/blank-paired.json"
eosa statistics-bounds --input "$missing" --json > "$work/blank-bounds.json"
eosa statistics-ledger --declaration "$work/locked-declaration.json" \
  --result "$work/blank-paired.json" --result "$work/blank-bounds.json" \
  --json > "$work/blank-ledger.json"
eosa statistics-ledger --ledger "$work/blank-ledger.json" \
  --for-self-improvement-gate --policy "$work/harm-policy.json" --view summary
```

The output starts with:

```text
Synthesis: needs_human_review. The evidence does not decide at least one registered criterion.
  This is the old rule of the self-improvement gate. For another test, use statistics_synthesis_policy.v4.
  Complete cases: 12 declared, 11 counted. Unavailable outcomes: 0 declared, 2 counted. All findings use the counted numbers.
```

All answers use the counted numbers. With the same counted
numbers, a locked declaration never gives a better answer than a declaration that states
them. A missing outcome never makes a limit or a margin look met: with one,
`compare_versions` gets no finding. But it can turn a `reject` into `needs_human_review`,
if the missing outcome is in the place of a failure. The other numbers of the plan must still match,
for example the planned cases. If no result counts the two arms of all planned cases, the
text says that the counted numbers are not known. The line of `statistics-paired` names
each reason that blocks the result, so a missing outcome does not hide the open statement:

```text
statistics-paired: not_measured (primary_unavailable, fixed_sample_unasserted)
```

With the default options, `--make-policy` stops above 100 cases with
`COMPUTATION_LIMIT_EXCEEDED`. For more cases, add smaller values to that command, such
as `--replicates 200 --sign-iterations 200`. These two options do not change the finding.

The options `--independent-units`, `--sign-flip-invariance`, `--fixed-sample`, and
`--pre-outcome-uniform-sampling` are your statements about the data. eosa cannot check
them. Set each option only if you have evidence for it. A finding needs all four
options: without one of them, the finding is `undetermined` with the code
`PRECONDITION_FAILED`. If the cases are independent
and their number was fixed in advance, each of the two possible wrong findings has a
probability of 2.5% or less.

For the full rules, see [Statistics ledger](contract/STATISTICS_LEDGER_V1.md) and
[Method selection](contract/STATISTICS_SELECTION_V1.md). For all options and more
examples, see [Agent usage](../AGENT_USAGE.md#optional-common-paired-statistics).

## Check a recorded goppi result

If goppi exported a finished comparison together with its result, `check-result` calculates
the result again from the recorded outcomes and compares the two. It does not need goppi:

```sh
eosa check-result --exchange DIR --expected-manifest-sha256 SHA256
```

The first line gives the conclusion: rejected, or a person must review the change. The
check does not show that the run happened, and it approves no change. goppi 0.0.6 and
earlier do not write this export. See
[check the recorded result](../AGENT_USAGE.md#check-the-recorded-result-of-a-goppi-test).

## Keep results you can return to

Use `records` when you want the analysis and its selected source bytes retained
together. With the installed CLI and a completed local DeepEval TestRun:

```sh
eosa records audit-deepeval /path/to/test_run.json \
  --root ./review-store --id review-001 --json

eosa records read-json \
  --root ./review-store --id review-001 \
  --name analysis/accounting.json --json
```

Automatic intake needs no producer version flag. In a checkout, prefix both commands
with `uv run --frozen --no-sync`. Use a fresh ID for each capture; existing records are
never overwritten. `records verify` checks stored integrity. `records measure`
captures a native measurement, and `records replay-measure` recalculates it from
verified saved inputs using the current engine, without executing the original
producer. `match` means that the two e-values and the Brier score agree to a relative
difference of 1e-9, and that all else is equal. For an exact completed Goppi baseline v2 directory, `records audit-baseline`
captures its five files and the descriptive result together in one call; see
[the Goppi record workflow](../STORAGE.md#retain-a-completed-goppi-baseline).

Records retain raw inputs, which may contain private content. Choose a private local
POSIX filesystem and a backup strategy; `./review-store` is only an example location,
not a backup. See [storage contracts and recovery](../STORAGE.md).

## What the result means

eosa keeps different kinds of evidence distinct:

| Result | What it establishes |
| --- | --- |
| Source accounting | Relationships among the supplied rows, scores, and declared summaries |
| Byte hashes and record verification | Identity and integrity of selected bytes, not independent provenance |
| Native measurement | A result under the supplied event definition, population, and statistical assumptions |
| Acceptance classification | A policy result from declared claims and reads; no merge or deployment authority |

`not_measured`, `indeterminate`, and `abstained` remain different states. Missing
information is explicit. A source score is not automatically a calibrated
probability, and a successful command is not approval to ship.

## Agents and MCP

Give your coding agent a completed local export and your chosen entry path. Have it
inspect `capabilities --json` and the command's `--help` using that same executable:
`eosa` for the published tool, or `uv run --frozen --no-sync eosa` from the checkout.

`eosa-mcp` is an optional client-started local stdio MCP server. Its read-only tools
project the CLI's JSON results unchanged. They cover, among others, capabilities,
DeepEval and Langfuse accounting, common-result inspection, Goppi baseline audit, paired review, artifact
manifest inspection, and bounded reads of local records. Inspection and
retained-record summaries do not measure outcomes, and no tool grants approval. The
package does not start a daemon or install client configuration. [Agent
usage](../AGENT_USAGE.md) lists every tool with its limits.

Agent usage also covers workflows beyond single-file accounting:
[comparing two common-result marginals](../AGENT_USAGE.md#compare-two-common-result-marginals)
without claiming item transitions, and
[comparing declarations, paired evidence and producer handoffs](../AGENT_USAGE.md#compare-declarations).

A fuller task for an agent with terminal access:

> Review `/absolute/path/to/completed-deepeval-test-run.json` using our selected
> eosa entry path. Inspect its capabilities and help, then use the
> supported accounting route. Use automatic intake when advertised; otherwise
> require evidence of a supported published profile rather than guessing a version.
> Report evaluator errors, unscored metrics, input identity, missing evidence,
> interpretation limits, and the next useful check. Do not rerun the producer or
> treat exit `0` as agreement or approval.

The optional [eosa-review skill](../skills/eosa-review/SKILL.md) ships inside the
PyPI package and can be installed directly from the installed CLI without cloning
this repository:

```sh
# Codex, Antigravity, and OpenCode (.agents/skills/eosa-review)
eosa skill install --target agents --project /path/to/your-project

# Claude Code (.claude/skills/eosa-review)
eosa skill install --target claude --project /path/to/your-project
```

Use `--target all` for both paths, `--dest DIR` to export into a custom existing
directory, `eosa skill list --json` to inspect file hashes, or `eosa skill remove`
to remove it safely. `eosa skill` refuses symlinks, path traversal, and overwriting
existing files unless `--force` is given, and never modifies `AGENTS.md`,
`CLAUDE.md`, or MCP client configuration.

For `eosa-mcp` client configuration, use JSON `mcpServers` in `.mcp.json` (Claude
Code) or `mcp_config.json` (Antigravity), TOML `[mcp_servers.eosa]` with
`command = "eosa-mcp"` in `.codex/config.toml` or `~/.codex/config.toml` (Codex),
or `"mcp": {"eosa": {"type": "local", "command": ["eosa-mcp"], "enabled": true}}`
in `opencode.json` (OpenCode). See
[Setup and usage](../AGENT_USAGE.md#optional-artifact-review-skill) for details;
only the `eosa-mcp` stdio protocol and `eosa skill` CLI are verified locally by
this repository's tests, not live auto-loading inside each client app.

## CLI

Use `eosa <command> --help` for options and `eosa --version` for the installed
version and [code number](#installed-code-number). Alongside the workflows above,
`inspect` checks artifact manifests, `check` examines release evidence linkage, `absence` checks population presence,
`boundary scan` checks configured verdict vocabulary, and `drift check` /
`pins refresh` work with supplied pin registries. [JSON contracts](../contracts/)
define each command family's results and errors. For scan and pin resource limits
and filesystem-selection caveats, see
[scan and pin limits](../AGENT_USAGE.md#scan-and-pin-limits).

### Installed code number

Different code can have the same version. `eosa --version` prints the version and a
number for the installed code, for example:

```text
eosa 0.0.7 (code 3f9a1c2b7d04)
eosa 0.0.7 (code unknown)
```

The 0.0.6 release on PyPI and earlier releases print only the version.

If two installations print the same number, you can treat their package files as the same.
This is not a security check.

- **What it covers:** every file of the packages `eosa` and `eosa_core`, including the
  JSON schemas. A change in one file of either package gives another number.
- **What it does not cover:** Python, the other dependencies, and package metadata such
  as the version. Compiled files in `__pycache__` are also not covered: if someone
  changes only a `.pyc` file, the number stays the same. The opposite can also occur: if
  someone edits a `.py` file and keeps its size and time, Python can still run the old
  `.pyc` file. The number then names the edited file, but the old code runs.
- **Files changed after the installation:** eosa reads the files as they are now. An edited
  file gives another number. A deleted or added file gives `unknown`.
  For example, Finder on macOS can add a `.DS_Store` file to a package folder.
- **How it is made:** the first 12 hex digits of the SHA-256 over one line for each file,
  `<SHA-256 of the file>  <path>`, sorted by path. The installation record (`RECORD`)
  tells eosa which files must be there.
- **When it is `unknown`:** eosa runs from an editable installation or a source folder;
  the installation record is missing, damaged, or without SHA-256 hashes; a package file
  is missing, added, not readable, or has a control character in its name; a file changes
  while eosa reads it; or the package files have more than 64 MiB.

To find the commit that belongs to a number, run this in an up-to-date clone and look for
the number; it prints the version line for the last 20 commits on `main` that changed
the packages:

```sh
for commit in $(git log -20 --format=%H origin/main -- src/eosa contracts packages/eosa-core/src); do
  echo "$commit $(uvx --from "git+file://$PWD@$commit" eosa --version)"
done
```

For code from another branch, replace `origin/main` with that branch. Later commits that
change only documentation or tests have the same number. Commits from before this feature
print no number. If someone edited the installed files, no commit has the number.
`pip install git+https://...` takes `eosa-core` from PyPI, so its number can also belong
to no commit.
