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

After the project rename, Goppi exports
[`contracts/evidence_result.v1.schema.json`](https://github.com/ntts9990/mapae/blob/14f7257a74c303ce50991f0af1be636b35203abb/contracts/evidence_result.v1.schema.json)
from this repository's commit `14f7257a74c303ce50991f0af1be636b35203abb` as
`ume1-schema.json`, an Apache-2.0 schema whose `$id` is
`urn:mapae:contract:evidence_result.v1`. Every member in `pins.json` therefore
has `"origin": "source_commit"`, and no member is replaced locally. The gate
checks that the `ume1-schema.json` and member hashes named inside `schema.json`
and `manifest.json` match the pinned bytes, and that `ume1-schema.json` equals
this repository's current contract file.

This repository's gate checks the selected common-result file against its installed
schema and item invariants, the source assessment byte hash, and the seven ordered
C55-to-common-result meanings in this fixture. The fixture's manifest is retained
as a pinned source member, but this gate does not verify its content digest,
permissions, source authentication, task correctness, or deployment authority.
Goppi's own portable verifier owns bundle closure checks. These source claims
remain descriptive and require human review. This fixture does not establish
registry publication, producer identity, or a trajectory companion contract.
