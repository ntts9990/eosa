# Changelog

## 0.0.2

- The project formerly published as `underwrite` is now **eosa** (maintainer
  decision (2026-12-08), for name distinctiveness and to avoid confusion with
  existing names). Its release number now matches goppi (goppi 0.0.2 ↔ eosa 0.0.2).
- Distributions are `eosa` and `eosa-core`, released together at the same
  version; the app requires `eosa-core>=0.0.2,<0.0.3`. Commands are `eosa` and
  `eosa-mcp`, imports `eosa` and `eosa_core`, MCP tools `eosa_*`, contract IDs
  `urn:eosa:contract:*`, and `EOSA_SIBLINGS_ROOT`. Digest and wire identities that
  contain the former name are unchanged, including the input format name
  `underwrite.evidence-bundle` (v1), which is kept on purpose.
- Includes the result-contract changes made after underwrite 0.2.0; see the
  [migration guide](MIGRATION.md#from-underwrite-to-eosa). `underwrite` 0.2.0
  stays published unchanged.
- `eosa --version` and `eosa-mcp --version` print the installed version.
  `eosa-mcp --help` prints a short usage note and exits without serving; other
  arguments to `eosa-mcp` are usage errors (exit 2), and starting it with no
  arguments serves stdio as before.
- The Goppi conformance fixtures are pinned to the goppi 0.0.2 release candidate
  (maintainer decision (2026-12-08)): the operator-answer exchange members are Goppi's
  own bytes again, including the `evidence_result.v1` schema it now exports, and
  the execution.v2 fixture names the `@ntts9990/goppi` 0.0.2 tarball digest. A
  fixture whose `SOURCE.md` names a different source commit than its `pins.json`
  now fails the fixture provenance gate.
- The underwrite 0.2.0 `review-handoff` command, its capability profiles, the
  `paired_handoff_review.v1` contract and its Python entry point are removed
  (maintainer decision (2026-12-09)): no public tool produces the handoff bundle it
  read. See the [migration guide](MIGRATION.md#from-underwrite-to-eosa).
- The development-only Goppi operator-answer exchange review uses public names: the
  reader profile `goppi.operator-answer-selected-fields.v1`, capability profiles
  `goppi-operator-answer|promptfoo-summary-v3[...]`, refusal reasons
  `OPERATOR_ANSWER_*`, and the module `eosa.instrument.evidence.operator_answer_selected`.
  These names were not in underwrite 0.2.0. A tracked-file gate keeps internal work
  labels out of public names and text.

## 0.2.0

- Supported Promptfoo SummaryV3, Langfuse blob/official-CLI captures and DeepEval
  TestRuns now use automatic input selection. Unknown producer versions stay
  unknown; explicit historical selectors retain their earlier JSON contracts.
- Focused DeepEval trace and Langfuse row-index views, version-neutral DeepEval
  meaning bindings and common-result v2 inspection keep source claims, errors
  and missing evidence distinct.
- Goppi trajectory review compares recorded case/stage/repeat tool statuses and
  outcomes. One-call recording retains the exact seven input files, analysis or
  supported diagnostic, and verification history. Typed reopen verifies stored
  bytes without Goppi or the original export. Differences do not prove causality.
- Default JSON schemas change; see [migration](MIGRATION.md). Existing immutable
  records preserve their original bytes and remain readable without re-analysis.
- Only the app moves to `0.2.0`; unchanged `underwrite-core` remains `0.1.1` and
  the compatible `underwrite-core>=0.1.0,<0.2` requirement is preserved. App-only
  release checks install the candidate with the published core before upload.

## 0.1.1

- The package description now leads with an installed CLI/Python workflow and
  links to repository guides, examples, and legal files from PyPI. Examples that
  require a checkout are labeled separately.
- The existing archive-membership check guards the small runtime distribution
  boundary while retaining required schemas and legal metadata.
- Both distributions are versioned `0.1.1`. The app still accepts
  `underwrite-core>=0.1.0,<0.2`; this patch makes no runtime or core API change.

## 0.1.0

- Both `underwrite` and `underwrite-core` are `0.1.0`. The app requires
  `underwrite-core>=0.1.0,<0.2`; an older installed core cannot satisfy it.
- Since the published `0.0.1` artifacts, the supported local CLI and Python paths
  include version-selected producer evidence accounting and inspection, explicit
  unknowns and next evidence checks, optional private records, and separately
  scoped native binary-event measurement and acceptance classification.
- The `0.1.0` code refuses a crafted pin-manifest path that could overwrite a
  writable file outside the registry in published `0.0.1`. See the README's
  older-installation caution; this is not a claim about every filesystem risk.
- These paths do not authenticate producer claims, measure arbitrary external
  scores, analyze agent trajectories, or authorize merges or deployment. Consult
  `underwrite capabilities --json` on the installed artifact for exact support.
