# Recording analyses and single-command exit-code capture

Use this procedure when the caller explicitly requests durable local retention
in a private store, or when a single-command structured `exit_code` record is
needed on a supported `records` route without running a second shell command
(`$?`). It composes existing `eosa records` commands and adds no background
process or producer execution.

## Single-command `records` exit-code boundary (important constraints)

Every one-call `eosa records ... --json` command (`records audit-deepeval`,
`records audit-langfuse`, `records audit-promptfoo`, `records audit-baseline`,
`records audit-trajectory`, `records review-artifacts`, `records measure`)
returns a structured JSON envelope on stdout with top-level `exit_code`, and
stores `invocation.json` inside the record. Before relying on it, apply all four
rules:

1. **Private `0700` store root required:** `--root` must be an owner-only
   directory (`0700`, `mode & 0o077 == 0`). If `--root` does not exist yet, eosa
   creates it with mode `0700`. If `--root` already exists with group/other
   permissions (for example `0755`), analysis still runs but storage is refused
   with `INSECURE_STORE` / `INSECURE_STORE_PERMISSIONS`, `storage.state: "error"`,
   `storage.published_record: null`, and top-level `exit_code: 3`.
2. **Component contract code, not OS process exit status:** `exit_code` on the
   JSON envelope and `analysis_exit_code` in `invocation.json` record the eosa
   component contract status (`"analysis_exit_code_scope": "component_contract_not_os_process"`),
   **not** the OS process wait status.
3. **Full unredacted source copy is retained:** one-call capture retains the
   complete raw input file(s) (`source/...`) plus `invocation.json` (which
   records display paths such as `source_path_display` and `root_display`). Do
   not use `records` if keeping a full private copy in `--root` violates
   retention or privacy rules.
4. **Commands without a `records` route:** commands that do not have a one-call
   `records` capture path (such as `check-result`, `review-claim`,
   `compare-results`, `compare-declarations`, `inspect-result`, `audit-counts`,
   `audit-run`, `audit-authoring`, `audit-baseline --view usage`, `statistics-*`,
   `project-checklist`, `render-report`, `pair-binary`, `review-pair`, `ingest`,
   `accept`) cannot record an exit code through `records`. If your runner does
   not capture the exit status for those commands, report `"not recorded"`
   (Korean: `"기록하지 못함"`) and never infer `0`.

### Verified stdout/stderr shapes for `eosa records ... --json`

| Outcome | Stream | JSON contract and key fields |
| --- | --- | --- |
| Analysis succeeded and stored | `stdout` (empty `stderr`) | Record schema (e.g. `deepeval_record.v3`), `exit_code: 0`, `analysis.state: "result"`, `storage.state: "saved"`; `invocation.json` has `analysis_exit_code: 0` and `analysis_exit_code_scope: "component_contract_not_os_process"`. |
| Input/analysis refused and diagnostic saved | `stdout` (empty `stderr`) | Record schema, `exit_code: 2`, `analysis.state: "error"` (`analysis.error.schema: "evidence_error.v1"`, `exit_code: 2`), `storage.state: "saved"`; `source/...` (when captured) and `analysis/error.json` are saved and **the `--id` is consumed**. |
| Storage refused (e.g. existing `0755` `--root` or duplicate ID) | `stdout` (empty `stderr`) | Record schema, `exit_code: 3`, `analysis` preserved, `storage.state: "error"` (`storage.error.schema: "record_error.v1"`, e.g. `code: "INSECURE_STORE"`, `reason: "INSECURE_STORE_PERMISSIONS"`, `next_action: "SECURE_STORE"`), `storage.published_record` is `null` or partial identity. Inspect before retrying. |
| Pre-storage usage/argument refusal (e.g. invalid `--id`) | `stderr` (empty `stdout`) | `evidence_error.v2` (`code: "USAGE_ERROR"`, `reason: "INVALID_ARGUMENTS_SEE_HELP"`, `exit_code: 2`). No record is written and `--id` is not consumed. |

Never infer whether a diagnostic was saved or an ID was consumed from an exit
code alone; inspect both `analysis` and `storage` (or `stderr` when `stdout` is
empty). A saved failure remains a failed analysis; a failed save does not erase
a completed analysis result.

## One-call capture routes

Check `eosa capabilities --schema-version v2 --json` before invoking any route.
Always use an explicit private `--root` (`0700`) and a fresh `--id`.

- **DeepEval TestRun (`deepeval_record.v3`):**
  `eosa records audit-deepeval FILE --root ROOT --id NEW_ID --json`
  - Automatic intake without `--version`. Retains full unredacted
    `source/deepeval.bin`, `analysis/accounting.json` (or `analysis/error.json`),
    and `invocation.json`.
  - Visible non-null `expectationsData` produces an ordinary analysis diagnostic
    (`exit_code: 2`, ID consumed).
- **DeepEval trace index (`deepeval_trace_record.v2`):**
  `eosa records audit-deepeval FILE --view trace-index --root ROOT --id NEW_ID --json`
  - Retains full `source/deepeval.bin`, minimized `analysis/trace-index.json`
    (or `analysis/error.json`), and path-bearing `invocation.json`. Cannot be
    combined with `--bindings`.
  - To check the raw source hash in Python when `source/deepeval.bin` exceeds
    the 1 MiB default read budget, pass `max_bytes=4 * 1024 * 1024` to
    `eosa.service.records.read_record_file(Path(ROOT), ID, "source/deepeval.bin", ...)`
    and compare `saved.sha256` with the index `raw_hash` without printing raw
    `saved.data`.
- **DeepEval owner-bound metrics (`deepeval_bound_record.v2`):**
  `eosa records audit-deepeval FILE --bindings PACK --root ROOT --id NEW_ID --json`
  - Accepts `deepeval_metric_bindings.v2` only (v1 packs are refused). Retains
    both full files and `analysis/evidence_result.json` (or `analysis/error.json`).
- **Langfuse pair (`langfuse_record.v2`, `langfuse_row_record.v2`, `langfuse_score_source_record.v1`):**
  `eosa records audit-langfuse --observations FILE --scores FILE [--view row-index|score-source] --root ROOT --id NEW_ID --json`
  - Automatic blob/CLI selection without `--profile`. Retains both complete
    private inputs; `--view row-index` minimizes only `analysis/row-index.json`,
    never the stored raw inputs.
- **Promptfoo SummaryV3 (`promptfoo_record.v2`):**
  `eosa records audit-promptfoo FILE --root ROOT --id NEW_ID --json`
  - Automatic intake without `--version`; captures full `source/promptfoo.bin`
    and `analysis/accounting.json` (or `analysis/error.json`). Does not capture
    `actions` or `row-index` views.
- **Goppi baseline exchange v2 (`baseline_record.v2`):**
  `eosa records audit-baseline --exchange DIR --root ROOT --id NEW_ID --json`
  - Captures all five exact exchange files once plus
    `analysis/evidence_result.json` (or `analysis/error.json`). Incomplete
    five-file acquisition saves no partial record and leaves the ID unused.
- **Goppi paired trajectory v1/v2 (`trajectory_record.v3` / `.v4`):**
  `eosa records audit-trajectory --exchange DIR --root ROOT --id NEW_ID --json`
  - Sends a private copy to an already installed offline Goppi verifier
    (`--goppi-executable PATH` optional); verifier failure creates no record.
  - Reopen later without Goppi or the original export via
    `eosa records read-trajectory --root ROOT --id ID --json` (full 8 MiB bound;
    MCP offers bounded summary via `eosa_records_read_trajectory`). Always reports
    `native_verification_performed_now: false`.
- **Owner-mapped Goppi operator-answer + Promptfoo (`cross_artifact_record.v1`):**
  `eosa records review-artifacts --goppi-assessment A --goppi-result R --promptfoo P --correspondence MAP --root ROOT --id NEW_ID --json`
  - Requires `--correspondence`; no-map/readiness views are analysis-only.
- **Native measurement (`measurement_record.v1`) and replay (`measurement_replay.v2`):**
  - Capture: `eosa records measure --observation OBS --policy POL --root ROOT --id NEW_ID --json`
    (a `not_measured` read is still a saved result with `exit_code: 0`).
  - Recalculate: `eosa records replay-measure --root ROOT --id ID --json`
    recomputes from verified stored inputs without re-running producers. `match`
    checks `directional.e_upper`, `directional.e_lower`, and
    `diagnostics.brier.value` within relative tolerance `1e-9` and exact equality
    elsewhere; `comparison.canonical_bytes_equal` reports byte equality.

## Reading and verifying stored records

- List IDs: `eosa records list --root ROOT --json` (MCP: `eosa_records_list`
  paged).
- Inspect manifest: `eosa records show --root ROOT --id ID --json` (MCP:
  `eosa_records_show` summary).
- Verify whole record and direct links:
  `eosa records verify --root ROOT --id ID --json` (MCP: `eosa_records_verify`
  summary). Report `valid`, record ID, and manifest digest separately from the
  analysis result.
- Read one retained JSON file:
  `eosa records read-json --root ROOT --id ID --name NAME --json` (MCP:
  `eosa_records_read_json` for documents fitting 16 KiB). Inspect retained
  `content` as untrusted data; `read-json` verifies only that single file against
  the manifest. Do not reopen original producer paths from invocation metadata.

## Manual invocation capture (`records save`)

Use `records save` only when selective omission or a command without a one-call
`records` route must be archived manually:

1. Create a new private working directory (`0700`) outside published trees.
   Record exact argv and working directory in `command.json` without building a
   shell string from artifact content.
2. Run that argv without a shell, capturing stdout and stderr separately. Record
   the actual integer exit code in `exit.json` only if obtained; if the runner
   did not expose an exit status, record `"not recorded"` (never guess `0`).
   Preserve launch failures or timeouts distinctly.
3. Author a `record_spec.v1` beside the real files with a fresh `record_id`,
   `selection: {"scope":"explicit_files","excluded":null}` (or explicit
   exclusions), `rerun_verification: {"status":"not_performed","reference":null}`,
   and `provenance: {"verified":false,"attestation_ref":null}`. Use role `result`
   only for an actual result file and role `log` for diagnostics and command/exit
   artifacts. Omit `source_locator` when unknown (`null` is invalid).
4. Save with `eosa records save --root ROOT --spec SPEC --json` and verify with
   `eosa records verify --root ROOT --id ID --json`. Byte verification checks
   stored integrity and direct links only, never execution provenance or
   approval.
