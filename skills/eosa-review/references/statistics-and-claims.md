# Statistics, claim review, checklist, and native measurement workflows

Load this reference when reviewing comparison claims, running `statistics-*`
commands, projecting checklists, rendering statistics reports, evaluating paired
binary evidence, or running the native `ingest -> measure -> accept` pipeline.
Confirm available profiles with `eosa capabilities --schema-version v2 --json`.
Most commands below are CLI-only (only `review-pair` has an MCP summary tool,
`eosa_review_pair`) and have no one-call `records` capture route (only `measure`
has `records measure` / `records replay-measure`). If your runner does not
record the exit code, report `"not recorded"` (Korean: `"기록하지 못함"`).

## Comparison claim review (`review-claim`)

Use `eosa review-claim --input CLAIM.json --json` (`comparison_claim.v1` ->
`comparison_claim_review.v1`, listed in `capabilities --schema-version v2`).

- Flags weak points in one operator-declared comparison claim (single run, extra
  confounding differences, task selection on earlier results, missing cost,
  uncompared simpler method, or "not worse" claim lacking a pre-fixed permitted
  decline or check).
- Always report `claim_state`, `declared_not_checked` (even when `flags` is
  empty), `better_basis_statement` when non-null, and every flag's `rule`,
  `code`, `statement`, and `next_action`.
- Never invent values omitted by the source (`not_reported` stays
  `not_reported`); no flags never proves the claim is true, and human review is
  always required.

## Statistics workflow (`statistics-*`, `project-checklist`, `render-report`)

1. **Method selection before reading outcomes (`statistics-select`):**
   `eosa statistics-select --input PLAN.json --json` (or `--human`). Reads a
   shape-only declaration (`statistics_selection_input.v1`/`.v2`/`.v3`) and
   names registered methods and `no_change_preview` bounds. Do not pick
   `harm_margin` from the preview. Lock the declaration before running; do not
   edit it post-hoc to hide missing slots.
2. **Optional checklist projection (`project-checklist`):**
   `eosa project-checklist --input TABLE.json [--view paired|groups|inventory|evidence] --json`
   reads `checklist_table.v1`. Keep `--view paired` and `--view groups` outputs
   unmodified (bytes are digest-bound). `--view evidence` also requires
   `--unit-id ID`. Missing cells remain missing; explicit nulls carry reasons.
3. **Paired statistics (`statistics-paired`):**
   - Policy generation: `eosa statistics-paired --make-policy --input INPUT --seed-from-declaration PLAN.json ... --json`
     (or `--seed-hex`). Assumption flags (`--independent-units`,
     `--sign-flip-invariance`, `--fixed-sample`, `--pre-outcome-uniform-sampling`)
     are operator assertions that eosa cannot verify; set them only when backed
     by evidence.
   - Evaluation: `eosa statistics-paired --input INPUT --policy POLICY --json`
     (plus `--groups GROUPS` for clustered v2 inputs, or `--exchange DIR --stage ... --split ... --goppi-executable PATH`
     for verified Goppi input, or `--external` for external declared paired runs).
4. **Missingness bounds (`statistics-bounds`):**
   `eosa statistics-bounds --input INPUT --json` (or `--exchange ...`) bounds
   missing planned paired outcomes while keeping observed values separate.
5. **Rare violations (`statistics-rare`):**
   `eosa statistics-rare --input INPUT --policy POLICY --json` computes exact
   upper limits and separates observed failures from blanks. Note the `one_means`
   distinction: when `1` means `pass` (`violation_value: 0`), `endpoint_failure`
   counts as an observed failure; when `1` means `bad_event` (`violation_value: 1`),
   `endpoint_failure` counts as a blank.
6. **Known-label judge validity (`statistics-judge`):**
   `eosa statistics-judge --input PAIRED --groups GROUPS --policy JUDGE_POLICY --json`
   compares recorded decisions against declared `known_good` / `known_bad` strata.
   Read `counts` before `estimate`; unavailable strata stay `not_measured`.
7. **Cost and timing summary (`statistics-cost`):**
   `eosa statistics-cost --input RUNS.json --json` reads
   `statistics_cost_time_input.v1`, keeping `0` separate from `null` (missing)
   and separating completion, acceptance, `censored`, and failed runs.
8. **Ledger assembly and synthesis (`statistics-ledger`):**
   - Assemble: `eosa statistics-ledger --declaration PLAN.json --result ... [--run-statement STATEMENT.json] --json`
     (or `--case-repeat` for case-repeat reliability, `--external-report` for
     external paired reports, `--checklist` for checklist ledgers).
   - Synthesize: `eosa statistics-ledger --ledger LEDGER.json --policy CRITERIA.json --view summary`
     (or `--json`).
   - Current comparison rule uses `statistics_synthesis_policy.v4` with explicit
     `one_means` (`pass` vs `bad_event`), `harm_margin` (`"0"`..`"0.2"`, only
     valid for `one_means: "pass"`), `missing_outcomes`
     (`count_against_candidate` | `refuse`), and `blanks` (`count_as_failures` |
     `person_decides`) next to `max_violations`. Older `v1` policies require
     `--for-self-improvement-gate`.
   - Conclusions are only `reject` or `needs_human_review` (never approval).
     Report `evidence_state` (`criteria_not_met`, `evidence_insufficient`,
     `criteria_met`, `no_criterion_registered`), findings (`harm_established`,
     `harm_with_blanks`, `no_harm_found`, `undetermined`, `limit_exceeded`,
     `limit_not_exceeded`), stops, and missing outcomes.
9. **Rendered statistics report (`render-report`):**
   Generate a report-ready synthesis with `statistics-ledger --ledger LEDGER.json --report-ready --json`
   (or include `--policy CRITERIA.json`), then run
   `eosa render-report --selection SEL.json --synthesis SYN.json --ledger LEDGER.json --format md|html`
   only when the user requests a formatted report.

## Explicit paired binary evidence (`pair-binary`, `review-pair`)

- `eosa pair-binary --input INPUT --policy POLICY --json` measures only complete
  declared primary repeat-zero pairs under declared assumptions; other repeats
  stay separate. Do not pool explore/confirm splits or repeats to meet a sample
  minimum, turn grading scores into calibrated probabilities, or reuse example
  policies for real data.
- `eosa review-pair --input INPUT --policy POLICY --context CONTEXT --json` (or
  `--view summary --json` / MCP `eosa_review_pair`) reviews declared comparison
  context alongside paired evidence; unchanged declarations never prove
  controlled conditions or improvement.

## Native measurement and acceptance (`ingest` -> `measure` -> `accept`)

1. **Ingest:** `eosa ingest --format FORMAT --version VERSION --file FILE --json`
   (alias `project`).
   - For native measurement, use `--format eosa.evidence-bundle --version v1`
     (`eosa.evidence-bundle.v1`). External formats (`inspect.eval-log`,
     `openinference.traces`, `otlp-json.traces`) produce `observation.v1` as
     source claims and byte identity only and cannot enter `measure`.
   - Legacy `underwrite.evidence-bundle` inputs are refused; regenerate from the
     original source under current contracts rather than relabeling.
2. **Measure:** `eosa measure --observation OBS.json --policy POLICY.json --json`
   produces `read.v2` under `measurement_policy.v3`. Prefer `records measure`
   when private retention is requested (see [recording.md](recording.md)).
   Read semantic binding, expected-case coverage, directional status, and
   limitations; Brier/ECE are diagnostics, not favorable quality evidence.
3. **Accept:** when the caller supplies `change_candidate.v1`,
   `declared_claims.v3`, and at least one actual `read.v2`, run:
   `eosa accept --candidate CANDIDATE.json --claims CLAIMS.json --read READ.json --json`
   (repeat `--read` for available reads; leave unread claims explicit).
   - Emits `acceptance_decision.v3`. Always report its human-review requirement
     and `merge_authorized` value.
   - Never pass an external observation, accounting report, comparison report,
     or paired evidence report as `--read`.
   - If the owner authors a new `declared_claims.v3` document, compute its seal
     with `eosa.acceptance.claims.parse_claims(document).digest` and bind that
     digest in the candidate; never relabel legacy v1/v2 claims or policies.
