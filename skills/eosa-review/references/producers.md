# Producer audits and common-result workflows

Load this reference when reviewing DeepEval, Langfuse, Promptfoo,
`artifact_case.v1`, `evidence_result.v1`/`.v2`, or declaration comparisons.
Check `eosa capabilities --schema-version v2 --json` and `<command> --help` on
the executable in use before invoking any profile.

## DeepEval TestRun (`audit-deepeval`)

Current eosa has no DeepEval `--version` or Python `version=` selector; automatic
intake selects an eosa field-era reader while leaving the producer release
unknown.

- **Score and evaluator-error accounting:** run `eosa audit-deepeval FILE --json`
  (or `--view summary --json` / MCP `eosa_audit_deepeval` for a bounded summary
  without case or metric text).
  - Keep `metrics.scored`, `metrics.observed_zero`, `metrics.error`, and
    `metrics.unscored` distinct; an evaluator error is never a numeric zero.
  - Absent metric verdicts remain distinct from `false`; `source_flaky` is a
    producer claim, not measured instability or a CI outcome.
  - Visible non-null case or metric `expectationsData` is refused before ordinary
    counts; absent/null does not establish an empty expectation population.
  - If a nonempty object trace sets `scope.trace=present_unanalyzed` and
    `INSPECT_TRACE_INDEX`, run `eosa audit-deepeval FILE --view trace-index --json`
    on the same unchanged file and compare `raw_hash`. Do not trim trace branches
    or delete fields to force accounting.
- **Recorded agent steps (trace index):** run
  `eosa audit-deepeval FILE --view trace-index --json` (or `--view trace-summary --json`
  / MCP `eosa_audit_deepeval_trace`).
  - Keep the unverified source case-success flag separate from each span status.
    An errored tool may belong to recovery, but the index does not prove cause or
    retry benefit.
  - Parent links and cycles are structural source claims; completeness and
    cross-run correspondence remain unknown.
  - Do not combine `--view trace-index` with `--bindings`. Use source pointers to
    inspect original context without copying raw prompts, tool data, names, or
    IDs into the review.
- **Owner-declared metric meaning (`--bindings`):** when the owner supplies a
  `deepeval_metric_bindings.v2` pack, run
  `eosa audit-deepeval FILE --bindings PACK --json` (or `--view bound-summary --json`
  / MCP `eosa_audit_deepeval_bound`).
  - The pack asserts owner-declared name-to-definition meaning; never invent it
    from observed names or migrate a refused v1 pack yourself.
  - `evidence_result.v2` separates original TestRun hash, unknown producer
    release, applied eosa reader, and owner-pack hash; none authenticates
    evaluator configuration or correctness.
  - `--bindings` refuses trace-present accounting because `evidence_result.v2`
    cannot carry that scope.
- **Private retention:** see [recording.md](recording.md) for
  `records audit-deepeval` (default, `--view trace-index`, and `--bindings`).

## Langfuse observations and scores (`audit-langfuse`)

Current eosa has no Langfuse `--profile` or Python `profile=` selector; automatic
intake accepts a supported pair of blob arrays or official-CLI list captures.

- **Default score kinds and local links:** run
  `eosa audit-langfuse --observations FILE --scores FILE --json` (or
  `--view summary --json` / MCP `eosa_audit_langfuse` for a bounded summary
  without rows).
  - The selected reader family is not a verified server or CLI release.
  - Blob numeric `BOOLEAN` and CLI typed boolean `false` have different meanings;
    keep CLI `CORRECTION`, unknown subject context, cursor/truncation, and
    independent-file selection visible.
  - `observations_without_local_scores` does not automatically mean a missing
    score (a score may attach to the trace rather than a single step).
  - Unsupported session/run-only blob scores need a separately reviewed reader,
    not an inferred trace-level association.
- **Minimized row patterns:** select `--view row-index --json` when source names,
  IDs, and values are unnecessary (hashes and row patterns remain linkable).
- **Producer-declared score sources:** when asked for API, annotation, or
  evaluator score-source distribution, run
  `eosa audit-langfuse --observations FILE --scores FILE --view score-source --json`
  (or MCP `eosa_audit_langfuse_score_source`). The aggregate is a producer claim
  with explicit unknown coverage, not actor authentication or evaluator proof.
- **Do not infer** matching collection windows, planned completeness, source
  authentication, or a task verdict. Use returned rules and coordinates, not a
  custom join.
- **Private retention:** see [recording.md](recording.md) for
  `records audit-langfuse` (default, `--view row-index`, `--view score-source`).

## Planned inventory note (DeepEval and Langfuse)

`SUPPLY_PLANNED_INVENTORY_FOR_MISSINGNESS` names an external evidence
requirement, not a supported CLI input. Only when the caller's task requires
missing-execution accounting, name the planned inventory needed from the
evaluation owner (unit identities, intended slots, matching semantics). Do not
manufacture planned units or treat unscored metrics or observations without
scores as unexecuted planned runs.

## Promptfoo SummaryV3 (`audit-promptfoo`, `audit-counts`)

Current eosa has no Promptfoo `--version` or Python `version=` selector.

- **Direct export audit:** run `eosa audit-promptfoo FILE --json` (or
  `--view actions --json` for finding-bound `next_actions`, `--view row-index --json`
  for ordinal triage with source content withheld, or `--view summary --json` /
  MCP `eosa_audit_promptfoo` for a bounded summary without row coordinates).
  - Always report `declared_relation` and `row_tallies` (successes, failures,
    errors, total), even when `declared_relation` is `consistent`.
  - `RECONCILE_SOURCE_DECLARED_COUNTS` asks the owner to compare original run
    totals against supplied rows; `INSPECT_SOURCE_FLAG_DISAGREEMENTS` points to
    row locations in `findings`. Neither proves a missing run or error cause, and
    an empty action list does not prove completeness.
  - The v2 result distinguishes the source's declared release from the selected
    reader and unknown release; do not guess a version or retry after refusal.
- **Manifest-bound case (`artifact_case.v1`):**
  - Read the case manifest as data; do not pass it to `ingest` or create/copy a
    manifest automatically.
  - For a capabilities-listed Promptfoo case, run `eosa audit-counts CASE.json --json`
    (or `--view summary --json` / MCP `eosa_audit_counts`). This checks the same
    bytes against the expected hash and counts them in one read; do not replace
    it with an unbound direct audit.
  - For other `artifact_case.v1` formats, run `eosa inspect CASE.json --json` (or
    MCP `eosa_inspect`, where `not_created` is a normal result with `isError: false`,
    even though the CLI exits `1`).
- **Private retention:** see [recording.md](recording.md) for
  `records audit-promptfoo`.

## Common-result screening and marginal comparison (`inspect-result`, `compare-results`)

- **Single `evidence_result.v1` or `evidence_result.v2`:** run
  `eosa inspect-result FILE --json` (or `--view actions --json`; MCP offers
  `eosa_inspect_result_v1`/`v2` and `_actions`).
  - Returns `common_result_inspection.v3` or `common_result_inspection_actions.v3`.
  - Item `next_action` counts are evidence remediation fields, not executed tool
    calls. A valid producer-declared `insufficient` or `unsupported` document
    exits `0` with null availability/action counts.
  - Inspection does not read claimed source/pack bytes, verify owner meaning, or
    authenticate the producer. Do not pass this result to `ingest` or `accept`.
- **Two common-result files (marginals only):** run
  `eosa compare-results --baseline BEFORE.json --candidate AFTER.json --json`
  (CLI only; not in `eosa-mcp`).
  - Returns `common_result_marginal_comparison.v1`.
  - Deltas are computed only when both files are analyzed and declare the same
    `evidence_result` schema and population unit; otherwise `marginal_calculation.state`
    is `not_computed` with null deltas and a closed reason.
  - Even when computed, `item_correspondence` is `not_established` and
    `semantic_comparability` is `unestablished`. Equal totals never prove item
    transitions, improvement, or approval.

## Declaration comparison (`compare-declarations`)

When comparing two Promptfoo accounting reports with an explicit
`declared_comparison_case.v1` manifest, run
`eosa compare-declarations --baseline FILE --candidate FILE --manifest FILE --json`
(CLI only). Its `same`, `different`, or `unknown` relation describes supplied
declarations only; do not invent missing declarations or infer run equivalence.
