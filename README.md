<div align="center">

<h1>eosa</h1>

**goppi holds the reins. eosa audits the ride.**

*eosa* (어사, "EO-sa"): a Joseon secret royal inspector (암행어사), the official who did not
take reports on trust but looked into them in person.

### The eval finished. What can you actually claim?

Know what supported eval files establish, what is missing, and what to check next.

**Agent-ready local CLI · Typed JSON · No network service or model calls**

[![CI](https://github.com/ntts9990/eosa/actions/workflows/ci.yml/badge.svg)](https://github.com/ntts9990/eosa/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/eosa)](https://pypi.org/project/eosa/)
[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-blue)](https://pypi.org/project/eosa/)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue)](https://github.com/ntts9990/eosa/blob/main/LICENSE)

**[Try it](#quickstart)** · [Use with an agent](#agent-use) · [Supported formats](#supported-formats) · [Docs](#documentation)

**English** · [한국어](https://github.com/ntts9990/eosa/blob/main/README.ko.md)

</div>

**A concrete example:** a DeepEval test run reports one failed case with three
metrics: one scored `1`, one scored `0`, and one whose evaluator raised an error.
eosa counts the error as its own state instead of inventing a score, and keeps
the planned case inventory unknown. It then names the next checks: inspect the
evaluator error and supply the planned inventory. Your coding agent can use the
JSON counts and limits to investigate;
selected inputs and the result can also be kept together for later review.

eosa reads supported completed local files from evaluation tools. It does
not rerun evaluations, independently prove a producer's verdict, or assign one
quality score across tools. No Docker, dashboard, or provider credentials are
needed to inspect supported files.

We are developing eosa as an **optional first-party evidence-review
companion to Goppi**. Goppi owns evaluation execution, export, and native
offline verification; eosa reads completed exports to describe supported
comparisons, missing evidence, and next checks. They remain separate CLI
packages, and eosa also reads DeepEval, Langfuse, and other supported
files. This relationship does not authenticate a producer or turn a
source verdict into independent truth. The Goppi handoff currently requires a
compatible local source build; the public Goppi npm `0.0.1` lacks the commands.

> [!NOTE]
> **This guide targets `eosa==0.0.2`**. [Install the CLI](#installed-package--002)
> for automatic input handling, focused evidence views and retained trajectory review.
> A [source checkout](#development-checkout--current-main) is optional for repository
> examples and development. Use `capabilities --json` to confirm the installed routes.

## Quickstart

Requires **Python 3.12+** and [uv](https://docs.astral.sh/uv/); the optional
synthetic download below uses `curl`.
File-based CLI workflows are tested with CPython 3.12 on Linux and macOS: CI runs
the full checks on Ubuntu 26.04 (x64) and macOS 26 (arm64) for every pull request
and every push to `main`. They require Unix/POSIX file APIs, including for ordinary artifact reads.

### Installed package · 0.0.2

**1. Install and check a file.** The app-only install resolves a compatible
`eosa-core` automatically. Download the public synthetic example; no
checkout or API key is needed:

```sh
uv tool install 'eosa==0.0.2'
eosa capabilities --json
example_dir=$(mktemp -d)
curl -fsSLo "$example_dir/test_run.json" \
  https://raw.githubusercontent.com/ntts9990/eosa/ad043e0a3da26b80bca134bb6ead56401b8d846b/fixtures/examples/deepeval-auto-4.3.1/ordinary.json
eosa audit-deepeval "$example_dir/test_run.json" --json
```

The same `uv tool install` command updates an older uv-managed `eosa`
tool without `--force`. If your shell cannot find `eosa`, run
`uv tool update-shell` and open a new shell.

**2. Read the result.** The file holds **1 case** with **3 metrics**: two scored
(`1` and `0`) and **1 evaluator error**. The error keeps its own state with no
invented score, and a zero score is not read as a task failure. The passed and
failed case counts DeepEval declared match the supplied case. Selected fields
from its actual output:

```json
{
  "schema": "deepeval_accounting.v3",
  "counts": {
    "cases": {"source_false": 1, "source_true": 0, "total": 1},
    "metrics": {"error": 1, "observed_zero": 1, "scored": 2, "total": 3, "unscored": 0}
  },
  "declared_case_counts": {"comparison": {"failed": "matches", "passed": "matches"}},
  "source": {"format": "deepeval.test-run", "producer_version_state": "unknown"},
  "next_actions": ["INSPECT_EVALUATOR_ERRORS", "SUPPLY_PLANNED_INVENTORY_FOR_MISSINGNESS"],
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

**3. Next check.** Inspect the evaluator error before drawing conclusions from
that metric, and compare the file with the planned case inventory before claiming
that nothing is missing. `INSPECT_EVALUATOR_ERRORS`, `PLANNED_INVENTORY_UNKNOWN`
and `NO_CAUSAL_FAILURE_ATTRIBUTION` make those limits explicit. Exit `0` means
the report was produced, not that the run passed or the source's verdict was
verified. To keep the input and analysis together,
[save them in a local record](#keep-results-you-can-return-to).

For your own completed DeepEval TestRun, replace the path and use a
[supported input shape](#supported-formats). The downloaded file is unchanged
output from a synthetic DeepEval run with fixed metrics; no model was called.

### Development checkout · current main

Use a checkout to work on the source or run repository examples. Run its commands
through `uv run` inside that directory, keeping the installed tool separate. If you
already have a checkout, open its root and start at `uv sync` below:

```sh
git clone https://github.com/ntts9990/eosa.git
cd eosa
uv sync --frozen --all-groups
uv run --frozen --no-sync eosa capabilities --json
uv run --frozen --no-sync eosa audit-deepeval \
  fixtures/examples/deepeval-auto-4.3.1/ordinary.json --json
```

This reads the same DeepEval file as above. The automatic reader produces
`deepeval_accounting.v3`; the file declares no DeepEval version, so the producer
release stays unknown rather than guessed. No version flag, producer
installation, Goppi, or provider call is needed for this example.
Use this `uv run --frozen --no-sync eosa` prefix for all checkout commands.
See [included workflows](#included-workflows) for the other routes.

<details>
<summary><strong>Try the native measurement → acceptance workflow</strong></summary>

After preparing the checkout above, run this example from its root. Its policies
and fixtures live in the repository, outside the installed package:

```sh
mkdir -p output
uv run --frozen --no-sync eosa ingest \
  --format underwrite.evidence-bundle --version v1 \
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
The `read.v2` uses an explicit `measurement_policy.v3`; calibration diagnostics do
not vote on its verdict. The final classification is `screened`, requires human
review, and keeps `merge_authorized` false. Repeat `--read` for each required claim.
See [measurement meaning](https://github.com/ntts9990/eosa/blob/main/AGENT_USAGE.md#measurement-meaning-and-migration).

</details>

## Why eosa?

| Question after an evaluation | What eosa gives you |
| --- | --- |
| Does the summary match the supplied records? | Account for DeepEval scores, evaluator errors and declared case counts, or Langfuse score kinds and associations. Metric aggregate summaries are not assumed checked. |
| What is still unknown? | See when planned cases are unknown or source claims are unverified; unknown is not counted as zero. |
| Can this evidence support a measurement? | Use the separate native binary-event path with a declared event and policy; external scores are not a universal quality verdict. |
| Can I revisit the conclusion? | Save selected input bytes and the analysis in a private record, then verify and retrieve them later. |

## How it works

- **Evaluation tool:** runs the evaluation and exports result files.
- **eosa:** checks the supplied results, returns JSON with findings and
  unanswered questions, and can save selected original files with the result.
- **You or your agent:** check the missing evidence and decide what to do next.

Each command checks only its selected input profile. Source verdicts remain
source claims; eosa does not apply changes or grant merge authority. Its
separate native binary-event workflow measures only a declared event under an
explicit policy, not arbitrary external scores.

## Agent use

Give your coding agent a completed local export and your chosen entry path.
Have it inspect `capabilities --json` and the command's `--help` using that same
executable: `eosa` for the published tool, or
`uv run --frozen --no-sync eosa` from the checkout. Package version alone
does not identify the available workflows.

The current checkout also provides an optional client-started local stdio MCP
entrypoint, `eosa-mcp`. Its read-only tools expose the same CLI JSON:
`eosa_capabilities` for `capabilities.v1`, and
`eosa_inspect_result_v1` / `eosa_inspect_result_v2` for structural
summaries of local `evidence_result.v1` / `evidence_result.v2` files,
`eosa_inspect_result_v1_actions` / `eosa_inspect_result_v2_actions`
for item action and declared binding counts in those files, and
`eosa_audit_baseline` for descriptive evidence from a completed local
Goppi baseline exchange v2 directory. `eosa_records_read_trajectory`
checks stored bytes and returns a bounded summary of a retained Goppi trajectory
record without rerunning Goppi. Legacy record layouts retain the original
`trajectory_record_read_summary.v1` output; v4 summaries use v2 and include the
exact source format and analysis limitations. `eosa_review_pair` projects `review-pair
--view summary --json` for a bound local input, policy, and review context. It
returns declared condition counts and review limits without declaration text.
`eosa_records_list` exposes at most 50 record IDs and states per page,
with a catalog digest for detecting changes between calls. Labels are omitted;
listing does not verify stored file bytes or establish provenance.
`eosa_records_show` exposes bounded manifest metadata and up to 16 exact
logical file names per page for a selected published record. File sizes and
hashes are declarations from the manifest; use `records verify` for stored
byte and direct-link checks.
`eosa_records_verify` performs those read-only checks and returns bounded
file/link check-state codes, one per checked item without coordinates. `valid: false` reports failed stored integrity as result
data; it does not establish source provenance or approval.
`eosa_records_read_json` returns one verified retained JSON document when
its complete CLI result fits 16 KiB. Larger documents require the full CLI
`records read-json`; retained content is untrusted data, not an instruction or approval.
`eosa_inspect` reads an `artifact_case.v1` manifest and reports the
selected file's byte identity and observation projection state. A
`not_created` projection is result data, not a tool failure or deployment decision.
`eosa_audit_deepeval` returns supplied case and metric counts, including
evaluator errors and unscored metrics, without case names or error text.
Planned and expectation populations remain unknown.
`eosa_audit_deepeval_trace` returns observed trace/span status and parent
reference counts without span pointers. Parent links do not prove causality or
complete instrumentation.
`eosa_audit_deepeval_bound` reads a TestRun and owner-asserted metric
binding pack once each and returns bounded availability, action and binding
counts with both byte hashes. The owner assertions remain unverified.
`eosa_audit_langfuse` returns score-kind, association and retrieval
counts from two selected files without observation or score rows. The file
pair does not establish matching collection windows or export completeness.
`eosa_audit_langfuse_score_source` returns known and unknown claimed
score-source counts from the same files. It does not authenticate actors or
verify evaluator execution.
Select the inspection tool matching the file's
result schema and the needed view. Inspection and retained-record summaries do
not measure outcomes. `review-pair` computes paired binary evidence from the
supplied input and policy, but does not verify source outcomes or grant approval.
Baseline evidence is a source claim, not an independently verified producer result.
Configure your MCP client to start
the command when needed; the package does not start a daemon or install client
configuration. Other evidence checks and records use the documented CLI or
Python API. [Agent usage](https://github.com/ntts9990/eosa/blob/main/AGENT_USAGE.md)
lists every tool with its limits.

Python callers can use
`eosa.instrument.ingest.deepeval_accounting.audit_deepeval_file(Path(...))` in
the chosen environment. Automatic intake selects a supported reader from the
input shape without guessing a producer release and returns current result
contracts.

Example task for an agent with terminal access:

> Review `/absolute/path/to/completed-deepeval-test-run.json` using our selected
> eosa entry path. Inspect its capabilities and help, then use the
> supported accounting route. Use automatic intake when advertised; otherwise
> require evidence of a supported published profile rather than guessing a version.
> Report evaluator errors, unscored metrics, input identity, missing evidence,
> interpretation limits, and the next useful check. Do not rerun the producer or treat exit `0`
> as agreement or approval.

The optional [eosa-review skill](https://github.com/ntts9990/eosa/blob/main/skills/eosa-review/SKILL.md) provides
reusable guidance for Codex and Claude Code. [Setup and usage](https://github.com/ntts9990/eosa/blob/main/AGENT_USAGE.md#optional-artifact-review-skill)
are explicit: the skill lives in the repository, not the PyPI package, and does
not install the CLI or add a background service.
The same CLI and importable Python APIs are available to your own automation.

## Supported formats

Support covers selected local payloads, not every producer API, export, or
version. Use capabilities from your chosen executable and the linked workflows
for exact input requirements.

### Supported profiles · 0.0.2

| Your input | Supported profile | Start here |
| --- | --- | --- |
| **Goppi** | Completed baseline exchange manifest v2; adopted paired trajectory | [`audit-baseline`](https://github.com/ntts9990/eosa/blob/main/AGENT_USAGE.md#audit-a-completed-goppi-baseline-as-common-evidence) · [`project-baseline`](https://github.com/ntts9990/eosa/blob/main/AGENT_USAGE.md#project-a-completed-goppi-baseline-into-event-observations) · [`audit-trajectory`](https://github.com/ntts9990/eosa/blob/main/AGENT_USAGE.md#compare-a-goppi-paired-trajectory) |
| **Langfuse** | Compatible blob arrays or official-CLI list captures; automatic pair selection | [`audit-langfuse`](https://github.com/ntts9990/eosa/blob/main/AGENT_USAGE.md#account-for-langfuse-score-kinds-and-associations) |
| **DeepEval** | Compatible TestRun; automatic accounting, optional trace view and meaning bindings | [`audit-deepeval`](https://github.com/ntts9990/eosa/blob/main/AGENT_USAGE.md#account-for-deepeval-scores-and-evaluator-errors) |
| **External common result** | `evidence_result.v1` or `evidence_result.v2` | [`inspect-result`](https://github.com/ntts9990/eosa/blob/main/AGENT_USAGE.md#inspect-an-external-common-result) |
| **Native evidence** | `underwrite.evidence-bundle` / `v1` | `ingest` → `measure` → `accept` |
| **Inspect AI** | `inspect.eval-log` / `0.3.263` | `ingest` |
| **OpenInference** | `openinference.traces` / `0.1.38` | `ingest` |
| **OTLP JSON** | `otlp-json.traces` / `0.160.0` | `ingest` |

eosa can also read Promptfoo results; see [its guide](https://github.com/ntts9990/eosa/blob/main/AGENT_USAGE.md#audit-promptfoo-counts).

The native input format name `underwrite.evidence-bundle` is kept for data
compatibility and will be tidied up in the next version.

The linked trajectory guide also covers development-checkout contracts. eosa 0.0.2
and the current checkout return `goppi_trajectory_review.v3`, which reports the
export's cycle status, stage verdict states and declared runner as producer
claims, and adds `--view outcome-actions`. Check `capabilities --json` on the executable you use
before selecting a view or interpreting a verifier label. Both the package and the checkout still need
a compatible Goppi source build for the paired export and offline verifier.

### Included workflows

- **Automatic intake:** compatible DeepEval TestRun and Langfuse blob arrays or [official-CLI list captures](https://github.com/ntts9990/eosa/blob/main/AGENT_USAGE.md#read-official-langfuse-cli-captures-offline)
  without selecting a producer version/profile. Actual producer release stays
  unknown when the payload does not establish it; explicit selectors remain for
  reproducing older contracts.
- **Focused views and storage:** selected DeepEval trace structure, version-neutral
  `deepeval_metric_bindings.v2` packs, and Langfuse row-index recording. Follow the
  linked producer workflows above for their separate contracts and limits.
- **Common results:** `inspect-result` also accepts `evidence_result.v2`.
- **Goppi steps:** [`audit-trajectory`](https://github.com/ntts9990/eosa/blob/main/AGENT_USAGE.md#compare-a-goppi-paired-trajectory)
  compares recorded tool states and evaluation results from a paired+trajectory
  export, including runs that stopped early. This optional route requires installed
  Goppi with `run verify-paired` for an offline verifier report; eosa
  does not authenticate the configured executable or its closure work. Public Goppi npm
  `0.0.1` does not supply it. The current handoff is a local source-build path.
  eosa does not run providers, establish causality,
  or measure retry effects. [`records audit-trajectory`](https://github.com/ntts9990/eosa/blob/main/STORAGE.md#retain-a-goppi-paired-trajectory)
  retains the same inputs and result; `records read-trajectory` reopens them
  without Goppi or the original export.

See [artifact requirements](https://github.com/ntts9990/eosa/blob/main/AGENT_USAGE.md#get-the-right-producer-artifact) and
[producer checks](https://github.com/ntts9990/eosa/blob/main/EVIDENCE_REVIEW.md)
for fixture origins and tested scope. A controlled fixture does not prove
live-server interoperability or export completeness.

| Goppi | eosa | Notes |
| --- | --- | --- |
| 0.0.2 | 0.0.2 | Paired release numbers; eosa-core 0.0.2 ships with each eosa release. |

Generic `ingest` / `project` normalizes supported exports; external observations
do not enter the current `measure` path. Goppi `audit-baseline` produces
descriptive common evidence, while `project-baseline` can produce native event
observations. `inspect-result` screens the installed common-result contract and
counts items without verifying source truth or admitting them to measurement
or acceptance. Its action view counts recorded next checks, not executed tools.

## Keep results you can return to

Use `records` when you want the analysis and its selected source bytes retained
together. This example uses the **published package** with a completed local
DeepEval TestRun:

```sh
eosa records audit-deepeval /path/to/test_run.json \
  --root ./review-store --id review-001 --json

eosa records read-json \
  --root ./review-store --id review-001 \
  --name analysis/accounting.json --json
```

Automatic intake needs no producer version flag. In a checkout, prefix both
commands with `uv run --frozen --no-sync`. Use a fresh ID for each capture;
existing records are never overwritten.
`records verify` checks stored integrity. `records measure` captures a native
measurement, and `records replay-measure` recalculates it from verified saved
inputs using the current engine, without executing the original producer.
For an exact completed goppi baseline v2 directory, `records audit-baseline`
captures its five files and the descriptive result together in one call; see
[the goppi record workflow](https://github.com/ntts9990/eosa/blob/main/STORAGE.md#retain-a-completed-goppi-baseline).

Records retain raw inputs, which may contain private content. Choose a private
local POSIX filesystem and a backup strategy; `./review-store` is only an example
location, not a backup. [Storage contracts and recovery](https://github.com/ntts9990/eosa/blob/main/STORAGE.md).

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

## Install

Install the versioned app; its dependency resolves the compatible core. Use
`eosa --help` and `eosa capabilities --json` to see the installed
profiles:

```sh
uv tool install 'eosa==0.0.2'
eosa --help
eosa capabilities --json
```

The same `uv tool install` command updates an older uv-managed installation
without `--force`. If the executable is not on `PATH`, run `uv tool update-shell`
and open a new shell.

For the importable Python API, install into a Python 3.12 environment instead:

```sh
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python 'eosa==0.0.2'
.venv/bin/python - <<'PY'
from pathlib import Path
from eosa.instrument.ingest.deepeval_accounting import audit_deepeval_file

result = audit_deepeval_file(Path("/path/to/test_run.json"))
print(result["next_actions"])
PY
```

The installed distributions contain runtime code and schemas. The guide,
synthetic fixtures, optional agent skill, and contributor tools live in the
GitHub repository and require a checkout if you want to run those examples.

## CLI

Use `eosa <command> --help` for options and `eosa --version` for the installed
version. Alongside the workflows above,
`inspect` checks artifact manifests, `check` examines release evidence linkage,
`absence` checks population presence, `boundary scan` checks configured verdict
vocabulary, and `drift check` / `pins refresh` work with supplied pin registries.
[JSON contracts](https://github.com/ntts9990/eosa/tree/main/contracts/) define each command family's results and errors.

For scan and pin resource limits and filesystem-selection caveats, see
[Scan and pin limits](https://github.com/ntts9990/eosa/blob/main/AGENT_USAGE.md#scan-and-pin-limits).

<a id="development-checkout-evidence-pilots"></a>

## Documentation

These guides and examples are on GitHub, outside the runtime wheel. The installed
package includes the schemas needed for its CLI and Python APIs.

| Explore | Guide |
| --- | --- |
| Run from an agent, choose inputs, interpret JSON | [Agent usage](https://github.com/ntts9990/eosa/blob/main/AGENT_USAGE.md) |
| Compare two common-result marginal counts without claiming item transitions | [Marginal comparison](https://github.com/ntts9990/eosa/blob/main/AGENT_USAGE.md#compare-two-common-result-marginals) |
| Compare declarations, paired evidence, and producer handoffs | [Evidence workflows](https://github.com/ntts9990/eosa/blob/main/AGENT_USAGE.md#compare-declarations) |
| Save, verify, retrieve, and recalculate | [Local records](https://github.com/ntts9990/eosa/blob/main/STORAGE.md) |
| Understand producer fixtures and tested boundaries | [Producer evidence](https://github.com/ntts9990/eosa/blob/main/EVIDENCE_REVIEW.md) |
| Extend the CLI and pure calculation core | [Contributing](https://github.com/ntts9990/eosa/blob/main/CONTRIBUTING.md) · [Architecture rules](https://github.com/ntts9990/eosa/blob/main/AGENTS.md) |

## Contributing

Bring a reproducible artifact, a concrete workflow, or a fix.
[Open an issue](https://github.com/ntts9990/eosa/issues) with the producer
version and expected result; share only sanitized examples. See
[CONTRIBUTING.md](https://github.com/ntts9990/eosa/blob/main/CONTRIBUTING.md) for local preflight and PR checks, and
[SECURITY.md](https://github.com/ntts9990/eosa/blob/main/SECURITY.md) for private vulnerability reports.

Maintainers publish releases by following
[RELEASING.md](https://github.com/ntts9990/eosa/blob/main/RELEASING.md).

## License

[Apache-2.0](https://github.com/ntts9990/eosa/blob/main/LICENSE). [LICENSING.md](https://github.com/ntts9990/eosa/blob/main/LICENSING.md) records the adapted policy
templates' CC licenses.
