# Releasing eosa

This guide is for maintainers who publish `eosa` and `eosa-core` to PyPI.
[한국어](RELEASING.ko.md)

Publish only after the maintainer explicitly authorizes a release, and change
versions only when the maintainer explicitly requests it. Prepare the release
through the protected PR flow in [CONTRIBUTING.md](CONTRIBUTING.md) first.

## At a glance

Pushing a `v*` tag runs the **Publish PyPI** workflow
(`.github/workflows/publish.yml`). The one manual step after the tag is a
maintainer approving the `pypi` environment.

```text
build ──▶ publish: eosa-core ──▶ publish-eosa: eosa ──▶ release: GitHub Release
          environment pypi        environment pypi-eosa   public, latest,
          (one approval)          (no second approval)    with all four files
```

- `build` requires the tag to be on `main`, to name the version in both
  `pyproject.toml` files (`v0.0.3` for `0.0.3`), and to have a `## 0.0.3` section
  in `CHANGELOG.md`. It runs the full preflight, builds both packages once,
  validates and smoke-tests the exact archives, checks the committed Goppi candidate pin,
  and checks PyPI: if that version
  already has files with other bytes, the run stops here, before any approval.
- `publish` and `publish-eosa` each upload their own wheel and sdist from that one
  build artifact, then download the files back from PyPI and require their SHA-256
  to equal the built archives. If PyPI already serves exactly those bytes, the job
  skips the upload and only checks them; if PyPI holds other bytes, it fails.
  Before the upload, each job makes a [PEP 740](https://peps.python.org/pep-0740/)
  attestation for its two files with
  [astral-sh/attest-action](https://github.com/astral-sh/attest-action). The action
  signs with the job's OIDC identity. `uv publish` uploads each file with its
  attestation, and the step stops before any upload if an attestation is missing.
  The action runs before `setup-uv`, because uv 0.12.5 cannot read the action's
  lock file. The action installs its own pinned uv for this step.
- `release` checks all four files on PyPI again. Then it requires a PEP 740
  attestation on PyPI for each file, from this repository, `publish.yml`, and the
  environment of the project, for the built SHA-256. It reads the
  [Integrity API](https://docs.pypi.org/api/integrity/) up to six times, 10 seconds
  apart. Then it downloads the pinned Goppi npm tarball.
  It then creates the GitHub Release
  for the tag as a draft with the changelog section and a SHA-256 table, attaches
  the four archives, and makes it public once every attached file, downloaded
  back, has the built bytes.
  The tag must already exist on GitHub. Uploads and publication use the draft's
  release id from the create response, not a lookup by tag name. The list of
  releases can omit a new draft for a few seconds, so the job reads it again up to
  six times, 5 seconds apart. If the draft is still not listed, the job stops before
  any upload. It waits the same way after the uploads, and does not publish a
  Release that the list does not show.
  It is marked latest unless a Release of a higher version is already public. If
  any hash differs, no Release is published.

The Goppi candidate check runs before PyPI approval and does not contact npm.
It compares the release version, source commit, and tarball SHA-256 with the
reviewed candidate record in `fixtures/conformance/goppi-execution-v2/pins.json`.
Right beside it, before PyPI approval and without network access, the build job
also runs `scripts/goppi_release_pin.py check --mode exchange-contract` to
verify that `fixtures/conformance/goppi-exchange-contract` matches its `pins.json`
and still contains every file, schema, format, and example of the pinned Goppi
exchange contract index.
The candidate tarball check is a separate command in
[Goppi release pin](docs/release/GOPPI_PIN.md).
The release check runs after the Eosa PyPI uploads because Eosa publishes first.

Every step runs under `bash -eo pipefail`, so a check that pipes its output into
the run summary still fails its step. Each tag runs in its own concurrency group:
a run waiting for approval is not cancelled by another tag's run.

### Run summary

The run's summary page starts with the block the maintainer who pushed the tag
passes on: repository, tag, commit and run link, written before anything else can
fail, then the expected SHA-256 of each of the four files once they are built. It
ends with a result block: for each package, whether it was published or skipped
because PyPI already held the same bytes, and that PyPI's SHA-256 matches the
build; the GitHub Release link; and, if the run failed, the job where it stopped
with either the command that re-runs only the failed jobs or, when a re-run would
fail the same way, the note that a new version is needed.

`eosa` requires `eosa-core` of its own version, so the two packages share one
version and every release publishes both. Checking that the published version
installs and runs is outside this workflow.

### Dry run

Running **Publish PyPI** manually (`gh workflow run publish.yml --ref <branch>`)
is a dry run from any branch. It needs no tag, runs only `build` and the closing
report, and shows in the summary whether each package would upload, skip, or
stop, plus the release notes. It never asks for an approval, uploads, or creates a Release.

## One-time setup

These settings live outside the repository. Keep the environment names and the
workflow file name: PyPI trusts exactly one (repository, workflow, environment)
per project, so renaming either requires registering the publisher again.

1. **PyPI trusted publishers**, one per project (GitHub, this repository's owner
   and name, workflow `publish.yml`):

   | PyPI project | Environment |
   | --- | --- |
   | `eosa-core` | `pypi` |
   | `eosa` | `pypi-eosa` |

   Each trusted publisher must name its environment. PyPI writes the environment
   of the publisher into each attestation, and the release check requires `pypi`
   for `eosa-core` and `pypi-eosa` for `eosa`. A publisher without an environment
   still lets the upload pass, but the release check then fails after the files
   are public. Before each release tag, check both publishers in PyPI → Your
   projects → Publishing.

2. **GitHub environments** under Settings → Environments:
   - `pypi`: the maintainers who approve releases as required reviewers. This is
     the one approval per release.
   - `pypi-eosa`: no reviewers, on purpose, so the app follows the core.
   - In both, set deployment branches and tags to **Selected branches and tags**
     with only the tag rule `v*`, and remove any branch rule such as `main`. The
     workflow runs its publish jobs only for tags, and a tag-triggered run
     deploys from the tag.
3. **Tag protection (required)**: a tag ruleset targeting `v*` that restricts
   creation, update and deletion to maintainers. `pypi-eosa` has no reviewer, so
   without this rule anyone who can push a tag could tag a commit with a changed
   workflow and publish `eosa` without the `pypi` approval. The rule also keeps a
   published tag from moving.

Only the two publish jobs receive OIDC permission. They use it to upload and to
sign the attestations. Only `release` can write to the repository; no stored PyPI
token is used.

## Publishing

1. A maintainer merges the release PR (version bump and changelog section) into
   `main`, waits for its checks, then tags that commit and pushes the tag:
   `git tag v0.0.3 <commit> && git push origin v0.0.3`.
2. That maintainer passes on the top block of the run summary.
3. When `build` passes, a maintainer approves the `pypi` deployment. The rest
   runs on its own; the result block at the end of the summary shows what was
   published and links the Release.
4. After the Release is public, verify the attestations of the four files by
   hand, as a user does. Use the command in
   [SECURITY.md](SECURITY.md#verify-a-release-from-pypi) with the released version.
   Each file must give `OK: <file name>`. If one does not, record it in an issue.
   Do not delete or replace the files on PyPI.

## If publishing fails

Re-run only the failed jobs of the same run, within the artifact's 7-day
retention, so the same archives are used:

```sh
gh run rerun <run-id> --failed
```

- **`build` failed.** Nothing was uploaded. If the tag is wrong, fix it through a
  PR and tag a new version; a published tag is not moved.
- **The Goppi candidate pin differs.** No PyPI file was uploaded.
  The tagged commit fixes the pin, so a rerun cannot repair it.
  Review the candidate evidence and prepare a new version through a PR.
- **A publish job failed.** The re-run uploads only what PyPI lacks and skips files
  already there with the same bytes. Re-running `publish` asks for the `pypi`
  approval again; `publish-eosa` does not.
- **`release` failed.** The re-run checks PyPI again and continues the tag's
  Release, draft or public, instead of creating a second one. It downloads every
  finished asset (`state` `uploaded`), trying each download a few times, and
  keeps it when the downloaded bytes equal the build and match GitHub's digest,
  if GitHub reports one. It deletes an asset only when the asset is in a documented
  unfinished state (`open` or `starter`); it then uploads what is missing and
  publishes the Release. It adds missing files only to a draft. Just before each
  deletion and upload, it reads the Release's `draft` again. If the Release is
  public, it does not write and the job stops; the summary names what this run
  already uploaded. Just before the publication it reads `draft` again too, and
  does not change a Release that is already public. GitHub has no conditional
  write, so a Release made public between such a read and the write itself is
  not detected. A Release that
  is already public when the re-run starts is only checked by its bytes. If a
  built file is missing from it, the job stops, uploads nothing, and lists the
  missing file in its summary. A finished
  asset with other bytes, one that cannot be downloaded, an unknown or missing state, or an unfinished upload on a public
  Release stops the job without deleting it. The release job's summary lists
  what to check and any unfinished draft uploads this run had already deleted,
  by name and id. Fix it by hand on the Release, then re-run the failed jobs
  within the 7-day artifact retention.
  The re-run does not run `publish` or `publish-eosa` again, so nothing is
  uploaded to PyPI.
- **The attestation check failed.** The PyPI files are already public. If a file
  has no attestation yet, or PyPI gave an answer that the check cannot read,
  re-run only the failed `release` job. If the file still has no attestation,
  PyPI will not add one: an attestation can only come with the upload. If an
  attestation names another repository, workflow, environment, or SHA-256, a
  re-run fails the same way. A trusted publisher without an environment is one
  cause; see the one-time setup. In both cases, find the cause, fix it through a PR,
  and release a new version. No GitHub Release is made for the version.
- **Goppi is not yet on npm.** Eosa PyPI files can already be public.
  Wait for the matching Goppi publication, then rerun only the failed `release` job.
  A missing public tarball is not a passing check.
- **The public Goppi tarball differs from the pin.** The same tag cannot change its pin.
  Do not rerun that tag expecting a match.
  Investigate the bytes and prepare a new version through a PR.
- **PyPI holds other bytes, the tag names another version, or the tagged commit
  is not on `main`.** A re-run fails the same way, and the result block says so.
  Do not delete or overwrite files on PyPI; fix the cause through a PR and
  release a new version with a new tag.

After the 7-day retention, the failed jobs can no longer download the archives.
`gh run rerun <run-id>` (all jobs) then rebuilds from the tag; GitHub allows
re-runs only within 30 days of the original run. Builds are reproducible from the
commit timestamp, so identical bytes are skipped and the run completes; if they
differ, `build` stops before anything is uploaded and a new version is needed.

## References

- [uv: building and publishing a package](https://docs.astral.sh/uv/guides/package/)
- [PyPI: publishing with a Trusted Publisher](https://docs.pypi.org/trusted-publishers/using-a-publisher/)
- [PyPI: producing attestations](https://docs.pypi.org/attestations/producing-attestations/)
- [PyPI: Integrity API](https://docs.pypi.org/api/integrity/)
- [GitHub: deployment environments](https://docs.github.com/en/actions/deployment/targeting-different-environments/using-environments-for-deployment)
- [GitHub: rulesets for tags](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/about-rulesets)
