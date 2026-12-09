# Synthetic Goppi operator-answer exchange fixture

Source commit: `3933c69e67c793b04c2e16718a7c6053fbc3a26c`

The five exchange members in this directory are byte-for-byte copies of Goppi
commit
[`3933c69e67c793b04c2e16718a7c6053fbc3a26c`](https://github.com/ntts9990/goppi/commit/3933c69e67c793b04c2e16718a7c6053fbc3a26c),
directory `fixtures/conformance/operator-answer-exchange/`, recorded in
`pins.json`. That commit is the final Goppi 0.0.2 release candidate (maintainer
decision, 2026-12-10); its public snapshot has tree digest
`sha256:b943e3236683ee4a032ebde140dbc7a865ca1f83a826609bb55c2486568f1878`. The
members are byte-identical to that commit's committed files and to the same
paths in its public snapshot.
The source repository is currently private, so anonymous readers cannot open these
upstream links or independently rebuild this fixture; the pinned bytes are
self-contained for consumer regression. `pins.json` records each member's
SHA-256 and byte length. The files are public synthetic examples; no live
answer, integrity key, or private verifier material is included. The Goppi source
README describes its attribution and test scope.

Goppi exports
[`contracts/evidence_result.v1.schema.json`](https://github.com/ntts9990/eosa/blob/36f6ace6d9cf2c2a278feb0cf56b26fb42c90b6a/contracts/evidence_result.v1.schema.json)
from this repository's commit `36f6ace6d9cf2c2a278feb0cf56b26fb42c90b6a` as
`ume1-schema.json`, an Apache-2.0 schema whose `$id` is
`urn:eosa:contract:evidence_result.v1`. Every member in `pins.json` therefore
has `"origin": "source_commit"`, and no member is replaced locally. The gate
checks that the `ume1-schema.json` and member hashes named inside `schema.json`
and `manifest.json` match the pinned bytes, that `ume1-schema.json` equals
this repository's current contract file, and that the source commit above equals
`pins.json`'s `source_commit`.

This repository's gate checks the selected common-result file against its installed
schema and item invariants, the source assessment byte hash, and the seven ordered
operator-answer-to-common-result meanings in this fixture. The fixture's manifest is retained
as a pinned source member, but this gate does not verify its content digest,
permissions, source authentication, task correctness, or deployment authority.
Goppi's own portable verifier owns bundle closure checks. These source claims
remain descriptive and require human review. This fixture does not establish
registry publication, producer identity, or a trajectory companion contract.
