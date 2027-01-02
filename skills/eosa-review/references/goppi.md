# Goppi exchange and cross-artifact workflows

Load this reference when reviewing Goppi paired result exports (v4), paired
trajectory exports (v1/v2), baseline exchanges (v2), operator-answer + Promptfoo
reviews, grounded-pilot inventories, or evalset authoring exchanges.

Always pass a real, symlink-free path for `--exchange` (on macOS `/tmp` is a
symlink; resolve with `(cd DIR && pwd -P)`). Never add files inside an exchange
directory (redirect outputs to a separate directory outside the export).

## Goppi paired result exchange v4 (`check-result`)

Use `check-result` for a completed Goppi paired export whose **outer export
directory** contains `manifest.json` (`goppi.paired_run_exchange.manifest.v2`),
`paired/` (including `paired/result.json`), and `trajectory/`:

```sh
eosa check-result --exchange DIR --json
# With a separately kept SHA-256 of the outer manifest.json:
eosa check-result --exchange DIR --expected-manifest-sha256 SHA256 --json
```

- **Target the outer export directory:** pass the outer directory containing
  `manifest.json` and `paired/result.json`, never `paired/` by itself. Do not
  remove `manifest.json` to try `audit-trajectory`.
- **CLI only (v2 catalog):** `eosa capabilities --schema-version v2 --json` lists
  `check-result` (`capabilities.v1` and `eosa-mcp` do not). It needs no `goppi`
  executable, model, or network, and writes no file.
- **No `records` capture route:** `check-result` has no one-call `records`
  command; if your runner does not record the exit code, report `"not recorded"`
  (Korean: `"기록하지 못함"`).
- **Reading `eosa.result_check.v1`:**
  - Exit `0` means the check finished, **not** that it passed or was approved.
    Read `status`, `conclusion`, `conclusion_reason`, `differences`, `goppi`,
    `recomputed`, `reasons`, and `merge_authorized` (always `false`).
  - `status: "failed"` yields `conclusion: "rejected"`. When `status` is
    `"passed"`, `conclusion` is `"rejected"` or `"human_review_required"`.
  - Without `--expected-manifest-sha256`, another self-consistent replacement
    record can still pass; report `manifest.reference` (`"not_given"` vs
    `"matched"`).
  - Exit `2` writes an error to stderr with empty stdout (`VERSION_NOT_READ`,
    `RECORD_HAS_NO_RESULT`, `RECORD_TOO_LARGE`, `RECORD_FORM_INVALID`, etc.).
  - Extra unexpected files in the directory (such as `.DS_Store`) cause
    `record_file_unexpected`.
  - Omit `--json` for the human summary (which also displays the declared runner
    provider/model/thinking level when `status == "passed"`, or read
    `source.runner_declaration` in `paired/execution.json`). Mixed order and
    other required claims are repeated from Goppi, not recomputed; the check
    does not prove that the run occurred.

## Goppi paired trajectory export v1/v2 (`audit-trajectory`)

Use `audit-trajectory` only for an outer export directory containing **only**
`paired/` and `trajectory/` (format v1 or v2, no outer `manifest.json`). A v4
export with `manifest.json` is refused with `TRAJECTORY_COMPLETE_HANDOFF_REQUIRED`
— use `check-result` instead and never delete files.

```sh
eosa audit-trajectory --exchange DIR --json > /path/outside-export/trajectory.json
```

- **CLI only + offline Goppi verifier:** `audit-trajectory` sends the captured
  bytes to an already installed offline Goppi executable (`run verify-paired`)
  and accepts a bounded report (`goppi_trajectory_review.v3` or `.v4`). eosa
  does not authenticate the executable or independently confirm its closure
  work. Do not install Goppi automatically or fall back to partial input on
  verifier failure (`GOPPI_VERIFIER_UNAVAILABLE` / `GOPPI_VERIFIER_REFUSED`).
- **Separate stderr from stdout:** on exit `0`, eosa may write a plain-text
  `Note:` line to stderr explaining `unknown` comparability pairs; never merge
  stderr into the JSON file (`2>&1`).
- **What to report:**
  - `populations`, `cycle`, `stages`, `comparisons`, `trust_scope`,
    `interpretation_limits`, and `next_verification_tasks`.
  - `cycle.status == "stopped"`, a `digest_only` stage verdict, `closed` /
    `not_run` stages, or cycle-level tasks mean the export does not establish a
    completed or confirmed result.
  - Check `outcome.status` in `comparisons`: `missing` means incomplete
    comparison (neither pass nor fail); `endpoint_failure` is counted as failure
    by Goppi and must be surfaced explicitly alongside pass-to-fail regressions.
  - Repeated cases (`primary_inference: false`), stages, and spans are different
    units; missing capture is not zero tool calls. Check `comparability.state`
    (`not_comparable` vs `unknown` with `unavailable_reason`).
- **Outcome-change view:** when specifically asked which comparable source
  outcomes changed while recorded tool-status counts stayed the same, run
  `eosa audit-trajectory --exchange DIR --view outcome-actions --json` (direct
  CLI only; not recordable).
- **Private retention:** see [recording.md](recording.md) for
  `records audit-trajectory` and `records read-trajectory` (MCP offers bounded
  summary reopening via `eosa_records_read_trajectory`).

## Goppi baseline exchange v2 (`audit-baseline`, `project-baseline`, `prepare-event-policy`)

- **Descriptive common evidence:** run
  `eosa audit-baseline --exchange DIR --json` (or MCP `eosa_audit_baseline`).
  - Returns source-claimed `evidence_result.v2` (`declaration_source: null`,
    unknown Goppi software version).
  - `population.observed_count` counts parsed source rows including rows whose
    primary outcome is missing; count `true`, `false`, and missing separately
    from `items[].availability` and `items[].value`.
  - `coordinate.index` is the 0-based position in `scope.selection.case_ids`;
    keep the source directory because hashes are not retrieval paths.
- **Per-case tokens and cost (`--view usage`):** run
  `eosa audit-baseline --exchange DIR --view usage --json` (CLI only; not in
  `eosa-mcp` and no one-call `records` route).
  - Returns `goppi_baseline_usage.v1` with producer-claimed per-case status
    (`observed`, `partial`, `cost_unknown`, `unknown`, `not_stored_per_case`).
  - Unknown cost is `null`, never `0`. If `cost_total.status` is `"withheld"`,
    report `reasons` (for example `COST_UNKNOWN_FOR_CASES`,
    `COST_SOURCES_DIFFER`, `PI_REPORTED_ZERO_COST`) and do not compare withheld
    or mixed-source totals across runs.
- **Native event projection and draft policy:**
  - `eosa project-baseline --exchange DIR --direction higher|lower --json`
    emits `observation.v1` (producer primary `observed_true`; zero includes
    producer-attributed endpoint failures; missing remains missing).
  - `eosa prepare-event-policy` assembles a draft `measurement_policy.v3` only
    from caller-supplied explicit subject/reference/diagnostic choices, leaving
    every assumption unknown; never pick missing choices from observed results.
- **Private retention:** see [recording.md](recording.md) for
  `records audit-baseline`.

## Goppi operator-answer + Promptfoo alignment (`review-artifacts`)

Use exact files: Goppi `assessment.json`, its `evidence-result.json`, and a
Promptfoo SummaryV3 export.

- **Without an owner correspondence map:** run
  `eosa review-artifacts --goppi-assessment FILE --goppi-result FILE --promptfoo FILE --view readiness --json`
  (or `--view readiness-summary --json` / MCP `eosa_review_artifacts_readiness`).
  - Checks byte identities and Promptfoo accounting once, preserving unknown
    `subject_rows` / `control_rows` as `null` and reporting row-indexed metadata
    blockers. Makes no case comparison.
  - Do not edit originals to add `case_id` / `slot_kind` or infer a map from
    names or row order.
- **Strict review (with or without `--correspondence FILE`):** run
  `eosa review-artifacts --goppi-assessment FILE --goppi-result FILE --promptfoo FILE [--correspondence MAP] --json`
  (or `--view summary --json` / MCP `eosa_review_artifacts`).
  - Without `--correspondence`, `relation` stays `incomparable_on_supplied_evidence`.
  - With an owner-supplied `cross_artifact_correspondence.v1`, findings describe
    co-occurrence of source Boolean fields only; Goppi `missing`/`error`/`abstained`
    and Promptfoo error rows are `value_comparison_ineligible`.
  - Stop after `review-artifacts` when it already answers the question; run
    `inspect-result` separately only for a requested item-level common-result
    question.
- **Private retention (owner-mapped only):** see [recording.md](recording.md) for
  `records review-artifacts`.

## Other Goppi routes (`audit-run`, `audit-authoring`)

- **Execution inventory (`audit-run`):** `eosa audit-run --input INVENTORY --json`
  (`binary_run_inventory.v1`) or
  `eosa audit-run --goppi-grounded-pilot-exchange DIR --json`. Preserves distinct
  groups, arms, missing values, and non-binary `endpoint_failure` without
  pooling revisions or deriving planned counts from reported rows.
- **Evalset authoring exchange (`audit-authoring`):**
  `eosa audit-authoring --exchange DIR --json` checks a public Goppi evalset
  authoring exchange with its offline verifier (CLI only).
