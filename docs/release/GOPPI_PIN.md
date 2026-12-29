# Goppi release pin

The Goppi release gate must supply its candidate tarball, confirmed version, and confirmed source commit before publication. Run this check when a pin already exists for those exact inputs:

```sh
python scripts/goppi_release_pin.py check --mode candidate \
  --tarball /path/to/goppi-candidate.tgz \
  --version 0.0.6 \
  --source-commit FULL_40_CHARACTER_GIT_SHA
```

To record a new release or add a contract to an existing release pin, run the refresh with those same confirmed candidate inputs:

```sh
python scripts/goppi_release_pin.py refresh --mode candidate \
  --tarball /path/to/goppi-candidate.tgz \
  --version 0.0.6 \
  --source-commit FULL_40_CHARACTER_GIT_SHA \
  --contract /path/to/goppi/fixtures/exchange-contract/contract.json
```

The Eosa package version must equal the Goppi version. Update the Eosa version through the separate release process before you refresh a new pin. The command keeps older release pins in `release_history`. It records the checked candidate in `candidate_verification`, copies Goppi's `contract.json` bytes into `fixtures/conformance/goppi-execution-v2/goppi-exchange-contract.json`, and records `exchange_contract_path` and `exchange_contract_sha256` inside `release`. It does not change fixture member hashes, the fixture tarball hash, or the fixture producer record.

A new version also needs its own candidate fixture in the same PR. The tests fail without it. [Producer compatibility](../../CONTRIBUTING.md#producer-compatibility) gives the steps.

After the refresh, update `fixtures/conformance/goppi-execution-v2/README.md` and `SOURCE.md` in the same PR: `release` names the new version, and `release_history` also keeps the previous one.

Before PyPI approval, the publish workflow checks the committed candidate record and verifies offline that eosa's imported exchange contract copy still contains the pinned Goppi contract:

```sh
python scripts/goppi_release_pin.py check --mode candidate-record
python scripts/goppi_release_pin.py check --mode exchange-contract
```

The `candidate-record` check compares `release` with `candidate_verification`. The `exchange-contract` check verifies that `fixtures/conformance/goppi-exchange-contract/` matches its own `pins.json`, that the pinned `goppi-exchange-contract.json` matches `release.exchange_contract_sha256`, and that eosa's copy still contains every file, schema, format, and example of that Goppi contract (newer contract versions and extra `facts` keys in eosa are allowed). Both checks read only committed files and make no network request. The committed record alone does not prove the source commit, tarball origin, or contract origin. Goppi's release gate must check the same release pin and `exchange_contract_sha256` against its candidate tarball and `fixtures/exchange-contract/contract.json` before either package is published.

The fixture member hashes, fixture tarball hash, and fixture producer record remain separate evidence. The fixture conformance checks continue to verify the pinned member bytes. An older pin without `candidate_verification` uses the fixture record. A new release with different candidate bytes needs `candidate_verification`. The committed check reads no tarball and makes no network request.

The release checks read contract indexes and pins as UTF-8 JSON without a byte order mark. Object keys must be unique after decoding escapes. Strings must contain Unicode scalar values. Escaped and literal forms of the same character compare equally, and different normalization forms remain distinct. An input can nest up to 128 objects or arrays.

Numbers compare by value, so `1`, `1.0`, and `1e0` are equivalent. Integral values must be within ±(2⁵³ − 1). A fractional token must denote the same decimal value as the shortest decimal that round-trips its IEEE 754 binary64 value. The reader rejects overflow, underflow to zero, precision loss under this rule, and negative zero. Boolean values are distinct from numbers.

An existing release pin with neither contract field can be extended by supplying the same version, source commit, and tarball. Pass the confirmed source commit explicitly when adding the fields. Repeating the refresh with those inputs and the same contract succeeds. If a contract is already pinned, restore its original index bytes at the pinned path before rerunning the check. If only one contract field is present or a contract field is `null`, restore the reviewed pin before retrying. Changing an existing release's source commit, tarball, or pinned contract fails. Keep a confirmed source commit for a new version. For older unconfirmed records, the source commit may be `null` in both the release pin and candidate record. A candidate record for a confirmed release needs a source commit.

After npm publishes Goppi, run this check:

```sh
python scripts/goppi_release_pin.py check --mode published
```

The Eosa publish workflow also runs this check before it publishes the GitHub Release.
Eosa reaches PyPI before Goppi reaches npm. The public check therefore runs after the Eosa uploads. If npm has not published Goppi yet, rerun the failed Release job after publication. If npm serves different bytes, prepare a new version through a PR. Do not rerun the same tag expecting its fixed pin to change.

The published check downloads the tarball for the pinned version from npm. It fails if the version, tarball identity, or SHA-256 differs. It also fails if npm has no tarball for that version. The candidate check does not contact npm. Both checks print one JSON result. A match exits with code 0. A mismatch exits with code 1. An input or download error exits with code 2.

The `release.source_commit` value names a confirmed source commit. Leave it `null` when no commit has been confirmed. A tag target or source claim alone does not prove the bytes of a package.
