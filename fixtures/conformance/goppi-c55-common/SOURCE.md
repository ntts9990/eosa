# Synthetic Goppi C55 common-result fixture

The five exchange members in this directory are byte-for-byte copies of Goppi
commit
[`df9fb6b8e84059f855ba59e1684a717dc1edaf73`](https://github.com/ntts9990/goppi/commit/df9fb6b8e84059f855ba59e1684a717dc1edaf73),
directory `fixtures/conformance/operator-answer-exchange/`, recorded in
`pins.json`. That commit merged [PR #376](https://github.com/ntts9990/goppi/pull/376)
into a Goppi integration branch; it is not yet on Goppi main. The members were
first captured from Goppi commit `0da07b7a2b032a345b0bd9aa3ec526f3c4d15663` and
later pinned at Goppi main commit `ff037e517830dec3a311ac652a52cd3ca3ad0140`.
The source repository is currently private, so anonymous readers cannot open these
upstream links or independently rebuild this fixture; the pinned bytes are
self-contained for consumer regression. `pins.json` records each member's
SHA-256 and byte length. The files are public synthetic examples; no live
answer, integrity key, or private verifier material is included. The Goppi source
README describes its attribution and test scope.

Goppi exports
[`contracts/evidence_result.v1.schema.json`](https://github.com/ntts9990/eosa/blob/14f7257a74c303ce50991f0af1be636b35203abb/contracts/evidence_result.v1.schema.json)
from this repository's commit `14f7257a74c303ce50991f0af1be636b35203abb` as
`ume1-schema.json`. That copy predates the `urn:eosa:contract:` contract IDs, so
`ume1-schema.json` is replaced here with this repository's current
`contracts/evidence_result.v1.schema.json`, an Apache-2.0 schema whose `$id` is
`urn:eosa:contract:evidence_result.v1`. `pins.json` records its new hash and
length, marks it `"origin": "local_replacement"`, and keeps the replaced Goppi
copy's length and hash as `source_bytes` and `source_sha256`. The other four
members are unchanged Goppi bytes (`"origin": "source_commit"`), so the
`ume1-schema.json` hash inside `schema.json` and `manifest.json` still names the
Goppi copy; the gate checks that they agree with `source_sha256` and that
`ume1-schema.json` equals this repository's current contract file. Pin the fixture
again once Goppi exports the schema with the current contract ID.

This repository's gate checks the selected common-result file against its installed
schema and item invariants, the source assessment byte hash, and the seven ordered
C55-to-common-result meanings in this fixture. The fixture's manifest is retained
as a pinned source member, but this gate does not verify its content digest,
permissions, source authentication, task correctness, or deployment authority.
Goppi's own portable verifier owns bundle closure checks. These source claims
remain descriptive and require human review. This fixture does not establish
registry publication, producer identity, or a trajectory companion contract.
