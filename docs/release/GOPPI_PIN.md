# Goppi release pin

The Goppi release gate must supply its candidate tarball, confirmed version, and confirmed source commit before publication. Run this check against those exact inputs:

```sh
python scripts/goppi_release_pin.py check --mode candidate \
  --tarball /path/to/goppi-candidate.tgz \
  --version 0.0.6 \
  --source-commit FULL_40_CHARACTER_GIT_SHA
```

Run this command to update the release pin after checking the candidate:

```sh
python scripts/goppi_release_pin.py refresh --mode candidate \
  --tarball /path/to/goppi-candidate.tgz \
  --version 0.0.6 \
  --source-commit FULL_40_CHARACTER_GIT_SHA
```

The Eosa package version must equal the Goppi version. Update the Eosa version through the separate release process before you refresh a new pin. The command keeps older release pins in `release_history`. It records the checked candidate in `candidate_verification`. It does not change fixture member hashes, the fixture tarball hash, or the fixture producer record.

A new version also needs its own candidate fixture in the same PR. The tests fail without it. [Producer compatibility](../../CONTRIBUTING.md#producer-compatibility) gives the steps.

After the refresh, update `fixtures/conformance/goppi-execution-v2/README.md` and `SOURCE.md` in the same PR: `release` names the new version, and `release_history` also keeps the previous one.

Before PyPI approval, the publish workflow checks the committed candidate record:

```sh
python scripts/goppi_release_pin.py check --mode candidate-record
```

This check compares `release` with `candidate_verification`. The record includes the candidate version, confirmed source commit, tarball SHA-256, and package metadata SHA-256. `refresh --mode candidate` creates the record from the candidate tarball. The committed record alone does not prove the source commit or tarball origin. Goppi's release gate must check the same release pin against its candidate tarball before either package is published.

The fixture member hashes, fixture tarball hash, and fixture producer record remain separate evidence. The fixture conformance checks continue to verify the pinned member bytes. An older pin without `candidate_verification` uses the fixture record. A new release with different candidate bytes needs `candidate_verification`. The committed check reads no tarball and makes no network request.

Refreshing an existing version with the same commit and tarball is idempotent. Refreshing it with different content fails. Keep a confirmed source commit for a new version. Use `null` when an older commit cannot be confirmed.

After npm publishes Goppi, run this check:

```sh
python scripts/goppi_release_pin.py check --mode published
```

The Eosa publish workflow also runs this check before it publishes the GitHub Release.
Eosa reaches PyPI before Goppi reaches npm. The public check therefore runs after the Eosa uploads. If npm has not published Goppi yet, rerun the failed Release job after publication. If npm serves different bytes, prepare a new version through a PR. Do not rerun the same tag expecting its fixed pin to change.

The published check downloads the tarball for the pinned version from npm. It fails if the version, tarball identity, or SHA-256 differs. It also fails if npm has no tarball for that version. The candidate check does not contact npm. Both checks print one JSON result. A match exits with code 0. A mismatch exits with code 1. An input or download error exits with code 2.

The `release.source_commit` value names a confirmed source commit. Leave it `null` when no commit has been confirmed. A tag target or source claim alone does not prove the bytes of a package.
