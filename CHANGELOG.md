# Changelog

## 0.0.2

- The project formerly published as `underwrite` is now **mapae** (maintainer
  decision (2026-12-08), for name distinctiveness and to avoid confusion with
  existing names). underwrite 0.2.0 → mapae 0.0.2: the number goes down, but
  0.0.2 is the newer release. The project starts over under the new name and
  shares its release number with its paired tool goppi (goppi 0.0.2 ↔ mapae 0.0.2).
- Distributions are `mapae` and `mapae-core`, released together at the same
  version; the app requires `mapae-core>=0.0.2,<0.0.3`. Commands are `mapae` and
  `mapae-mcp`, imports `mapae` and `mapae_core`, MCP tools `mapae_*`.
- New schemas use `urn:mapae:contract:*`; readers that check a contract ID still
  accept `urn:underwrite:contract:*`. Existing records, including `review-handoff`
  members named `underwrite/*.json`, stay readable without rewriting.
  `MAPAE_SIBLINGS_ROOT` replaces `UNDERWRITE_SIBLINGS_ROOT`, which is still read
  when the new variable is unset. Digest and wire identities that contain the
  former name are unchanged.
- Includes the result-contract changes made after underwrite 0.2.0; see the
  [migration guide](MIGRATION.md#from-underwrite-020-to-mapae-002) for both the
  rename and those changes. The final `underwrite` 0.2.1 release only points to mapae.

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
