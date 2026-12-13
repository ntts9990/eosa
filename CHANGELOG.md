# Changelog

## 0.0.3

- Distributions are `eosa` and `eosa-core`, released together at `0.0.3`; the app
  requires `eosa-core>=0.0.3,<0.0.4`.
- eosa 0.0.3 cannot read 0.0.2 native evidence inputs. It also cannot read or
  verify existing 0.0.2 native acceptance seals. Native inputs use
  `eosa.evidence-bundle` `v1` with payload schema `eosa.evidence-bundle.v1`.
- Canonical JSON is identified as `eosa-canonical-json/v1`. The receipt predicate
  is `urn:eosa:contract:receipt.v1` (required by both `receipt.v1.schema.json`
  and `eosa_core.receipt.build_statement`, so 0.0.2 receipts using
  `https://underwrite.dev/receipt/v1` no longer validate). Measurement semantics,
  ordered case inventory, declared claims, and regression case digests use eosa
  domains. Re-export native inputs and regenerate their dependent hashes,
  policies, claims seals, receipts, and regression case IDs. Keep 0.0.2 artifacts
  with the tooling that produced them. Unchanged raw bytes and untagged canonical
  values retain their SHA-256 digests. See
  [contract migration](CONTRACT_MIGRATION.md#003-native-identity-break).
- Development evaluation formats and current conformance pin schema labels use
  the eosa namespace.
- `evidence_error.v1` adds optional `schema_failure` and `count_mismatch` details
  for input schema refusals and analyzed-result item-count mismatches. The former
  identifies a contract-declared path, keyword, and bounded expected constraint;
  the latter reports the declared count and actual item length. Input values and
  input-chosen member names remain private. Existing error fields and errors
  without these details retain their meanings and bytes. The 15 composed record
  and trajectory-read schemas that embed `evidence_error.v1` are updated to match.
- `pair-binary` now lists all assumptions declared `false` in
  `assumptions.declared_false`, even when a missing inventory, an incomplete
  primary cohort, or too few primary cases determines the `not_measured` reason.
  Once those checks pass, a false assumption yields `ASSUMPTIONS_DECLARED_FALSE`.
  An assumption left out of the policy is still rejected as `INVALID_INPUT`
  (exit 2). `paired_binary_evidence.v1`, `paired_review.v1` and
  `paired_review_summary.v1` add the new reason value; `declared_false` is
  optional in the schema, and `ASSUMPTIONS_NOT_DECLARED` stays valid, so reports
  from 0.0.2 still validate. Both review schemas require a null reason for
  `measured` and a listed reason for `not_measured`. When present,
  `declared_false` must list exactly the assumptions declared `false`. Reports
  using `ASSUMPTIONS_NOT_DECLARED` must omit that field. In every report,
  `measured` requires all three assumptions declared `true`, and
  `ASSUMPTIONS_NOT_DECLARED` requires at least one declared `false`, as eosa has
  always produced. Because the paired report gains a field, its digest and the
  `paired_evidence_ref.digest` that `review-pair` binds change for the same
  input and policy.
- `paired_binary_input.v1` accepts `missing_reason: "abstained"` for a slot
  whose verifier ran but deliberately withheld a verdict, so it is no longer
  folded into `verifier` (the verifier failed to produce a verdict). The slot
  stays missing, never a zero. `paired_binary_evidence.v1` and the partition
  groups of `paired_review.v1` report it as `missing_by_reason.abstained`; the
  count is optional in the schema, so reports from 0.0.2 still validate. Current
  reports always include it, so the paired report digest, and the
  `paired_evidence_ref.digest` that `review-pair` binds, change for the same
  input and policy. AGENT_USAGE documents how `evidence_result.v1` availability
  maps to `missing_reason`.
- Strict-consumer compatibility: consumers validating against pinned 0.0.2 schemas
  (which use `additionalProperties: false` and closed enums) will reject every
  0.0.3 `paired_binary_evidence.v1` and `paired_review.v1` report (which always
  emit `assumptions.declared_false` and `missing_by_reason.abstained`), reject
  `paired_review_summary.v1` when `reason` is `ASSUMPTIONS_DECLARED_FALSE`,
  reject `paired_binary_input.v1` using `missing_reason: "abstained"`, and reject
  `evidence_error.v1` (and composed record/read schemas embedding it) when
  `schema_failure` or `count_mismatch` is present. Update pinned schemas to 0.0.3
  before validating 0.0.3 outputs.
- Companion Goppi wire contracts (`evidence_result.v1`, `evidence_result.v2`,
  `goppi_trajectory_review.v3`/`.v4`, `goppi_trajectory_outcome_actions.v3`/`.v4`,
  and `goppi_trajectory_verifier_response.v2`/`.v3`) are unchanged from 0.0.2.
  `fixtures/conformance/goppi-execution-v2/pins.json` pins the verified
  `@ntts9990/goppi` 0.0.3 release-candidate tarball digest
  (`2aa41d404add90f9c3e869133e8727b3d8b8a370607eabcb11d37ae1d469a815`, snapshot
  tree digest `sha256:e56265f4c3bb8e071f2f8d415be373af1b770facf9ea58dd0638dbd79f2c258f`).
  `fixtures/conformance/goppi-operator-answer-exchange` retains the published
  Goppi 0.0.2 source commit pin (all five members are byte-identical in the
  0.0.3 candidate), and public npm install guidance remains
  `@ntts9990/goppi@0.0.2` until Goppi 0.0.3 is merged and published.
- Release automation and documentation updates since 0.0.2: `v*` tag releases
  now verify PyPI and GitHub Release asset SHA-256 digests (`RELEASING.md`),
  READMEs are restructured with `docs/GUIDE.md` and `docs/GUIDE.ko.md`, and
  Goppi handoff instructions point at the published npm package.

## 0.0.2

- First release of **eosa**. Its release number matches goppi (goppi 0.0.2 ↔ eosa 0.0.2).
- Distributions are `eosa` and `eosa-core`, released together at the same
  version; the app requires `eosa-core>=0.0.2,<0.0.3`. Commands are `eosa` and
  `eosa-mcp`, imports `eosa` and `eosa_core`, MCP tools `eosa_*`, contract IDs
  `urn:eosa:contract:*`, and `EOSA_SIBLINGS_ROOT`.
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
- The development-only Goppi operator-answer exchange review uses public names: the
  reader profile `goppi.operator-answer-selected-fields.v1`, capability profiles
  `goppi-operator-answer|promptfoo-summary-v3[...]`, refusal reasons
  `OPERATOR_ANSWER_*`, and the module `eosa.instrument.evidence.operator_answer_selected`.
  A tracked-file gate keeps internal work labels out of public names and text.
