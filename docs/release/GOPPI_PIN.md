# Goppi release pin

The Goppi release gate must supply its candidate tarball, confirmed version, and confirmed source commit before publication. Run this check against those exact inputs:

```sh
python scripts/goppi_release_pin.py check --mode candidate \
  --tarball /path/to/goppi-candidate.tgz \
  --version 0.0.5 \
  --source-commit FULL_40_CHARACTER_GIT_SHA
```

Run this command to update the release pin after checking the candidate:

```sh
python scripts/goppi_release_pin.py refresh --mode candidate \
  --tarball /path/to/goppi-candidate.tgz \
  --version 0.0.5 \
  --source-commit FULL_40_CHARACTER_GIT_SHA
```

The Eosa package version must equal the Goppi version. Update the Eosa version through the separate release process before you refresh a new pin. The command keeps older release pins in `release_history`. It does not change fixture member hashes or the fixture tarball hash.

Before PyPI approval, the publish workflow checks the committed candidate record:

```sh
python scripts/goppi_release_pin.py check --mode candidate-record
```

This check compares `release` with the existing fixture tarball hash and the `producer` version and source commit. The candidate record must come from the reviewed Goppi candidate. This check reads no tarball and makes no network request. Run the tarball check above when the candidate file is available. A changed candidate needs a reviewed fixture pin update before the release tag.

Refreshing an existing version with the same commit and tarball is idempotent. Refreshing it with different content fails. Keep a confirmed source commit for a new version. Use `null` when an older commit cannot be confirmed.

After npm publishes Goppi, run this check:

```sh
python scripts/goppi_release_pin.py check --mode published
```

The Eosa publish workflow also runs this check before it publishes the GitHub Release.
Eosa reaches PyPI before Goppi reaches npm. The public check therefore runs after the Eosa uploads. If npm has not published Goppi yet, rerun the failed Release job after publication. If npm serves different bytes, prepare a new version through a PR. Do not rerun the same tag expecting its fixed pin to change.

The published check downloads the tarball for the pinned version from npm. It fails if the version, tarball identity, or SHA-256 differs. It also fails if npm has no tarball for that version. The candidate check does not contact npm. Both checks print one JSON result. A match exits with code 0. A mismatch exits with code 1. An input or download error exits with code 2.

The `release.source_commit` value names a confirmed source commit. Leave it `null` when no commit has been confirmed. A tag target or source claim alone does not prove the bytes of a package.
