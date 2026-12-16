# Public synthetic Goppi trajectory fixture

Source commit: `484cccbe0e939db968be39801404a118d81251bc`

The seven immutable source members in `exchange/` were copied from accepted Goppi
main. `pins.json` records the exact source commit, source directory and member
SHA-256/byte lengths. The parent adoption audit checked the Git blobs against the
retained handoff and exercised Goppi’s installed offline portable verifier.

Upstream: Goppi (Apache-2.0). The source commit is in Goppi's development
repository, which is private, so anonymous readers cannot open it or
independently rebuild this fixture. The public repository
[ntts9990/goppi](https://github.com/ntts9990/goppi) starts from history-free
release snapshots and does not contain this commit; the pinned bytes are self-contained for
consumer regression. These public synthetic fixtures retain source claims;
hashes establish byte identity, not independent provenance or real-provider
effectiveness. No private prompts, answers, provider credentials or raw tool
payloads are added. Metadata is not claimed anonymous.

The copied native schema files are inert fixture members. Goppi owns native
closure verification. eosa owns bounded admission, descriptive comparison,
missingness and next verification tasks. Pure tests deliberately mutate decoded
copies to test consumer meanings; those copies are not native-verified bundles.

This directory retains the pre-neutralization member bytes for compatibility
with published eosa 0.0.3 evidence (`tests/fixtures/cq-provenance-v1.json.raw`,
`src/eosa/instrument/evidence/goppi_cq_provenance.py` `MEMBER_PINS`, and the
three frozen historical record archives). The neutralized v1 sibling fixture
lives in `fixtures/conformance/goppi-trajectory-neutral` with its own pin set.
