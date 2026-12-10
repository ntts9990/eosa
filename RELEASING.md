# Releasing eosa

This guide is for maintainers who publish `eosa` and `eosa-core` to PyPI.
[한국어](RELEASING.ko.md)

Publish only after the maintainer explicitly authorizes a release, and change
versions only when the maintainer explicitly requests it. Prepare the release
through the protected PR flow in [CONTRIBUTING.md](CONTRIBUTING.md) first.

## At a glance

Pushing a `v*` tag runs the **Publish PyPI** workflow
(`.github/workflows/publish.yml`). The one manual step is approving the `pypi`
environment.

```text
build ──▶ publish: eosa-core ──▶ publish-eosa: eosa ──▶ release: GitHub Release
          environment pypi        environment pypi-eosa   public, latest,
          (one approval)          (no second approval)    with all four files
```

- `build` requires the tag to be on `main`, to name the version in both
  `pyproject.toml` files (`v0.0.3` for `0.0.3`), and to have a `## 0.0.3` section
  in `CHANGELOG.md`. It runs the full preflight, builds both packages once,
  validates and smoke-tests the exact archives, and checks PyPI: if that version
  already has files with other bytes, the run stops here, before any approval.
- `publish` and `publish-eosa` each upload their own wheel and sdist from that one
  build artifact, then download the files back from PyPI and require their SHA-256
  to equal the built archives. If PyPI already serves exactly those bytes, the job
  skips the upload and only checks them; if PyPI holds other bytes, it fails.
- `release` checks all four files on PyPI again, then creates the public GitHub
  Release for the tag, marked latest, with the changelog section, a SHA-256 table,
  and the four archives attached. If any hash differs, no Release is created.

`eosa` requires `eosa-core` of its own version, so the two packages share one
version and every release publishes both. Checking that the published version
installs and runs is outside this workflow.

### Dry run

Running **Publish PyPI** manually (`gh workflow run publish.yml --ref <branch>`)
is a dry run from any branch. It needs no tag, runs only `build`, and reports in
the job summary whether each package would upload, skip, or stop, plus the
release notes. It never asks for an approval, uploads, or creates a Release.

## One-time setup

These settings live outside the repository. Keep the environment names and the
workflow file name: PyPI trusts exactly one (repository, workflow, environment)
per project, so renaming either requires registering the publisher again.

1. **PyPI trusted publishers**, one per project (GitHub, owner `ntts9990`,
   repository `eosa`, workflow `publish.yml`):

   | PyPI project | Environment |
   | --- | --- |
   | `eosa-core` | `pypi` |
   | `eosa` | `pypi-eosa` |

2. **GitHub environments** under Settings → Environments:
   - `pypi`: required reviewer `ntts9990`. This is the one approval per release.
   - `pypi-eosa`: no reviewers, on purpose, so the app follows the core.
   - In both, set deployment branches and tags to **Selected branches and tags**
     with the tag rule `v*`. A tag-triggered run deploys from the tag, so a
     `main`-only branch rule makes the publish jobs fail.
3. **Tag protection**: a tag ruleset targeting `v*` that restricts creation,
   update and deletion to the maintainer, so only the maintainer can start a
   release and a published tag cannot move.

Only the two publish jobs receive OIDC permission, and only `release` can write
to the repository; no stored PyPI token is used.

## Publishing

1. Merge the release PR (version bump and changelog section) into `main` and wait
   for its checks.
2. Tag that commit and push the tag:
   `git tag v0.0.3 <commit> && git push origin v0.0.3`.
3. When `build` passes, approve the `pypi` deployment. The rest runs on its own.

## If publishing fails

Re-run only the failed jobs of the same run, within the artifact's 7-day
retention, so the same archives are used:

```sh
gh run rerun <run-id> --failed
```

- **`build` failed.** Nothing was uploaded. If the tag is wrong, fix it through a
  PR and tag a new version; a published tag is not moved.
- **A publish job failed.** The re-run uploads only what PyPI lacks and skips files
  already there with the same bytes. Re-running `publish` asks for the `pypi`
  approval again; `publish-eosa` does not.
- **`release` failed.** The re-run checks PyPI again and creates the Release, or
  attaches only the missing assets to a Release that already exists. An existing
  asset with different bytes fails the job.
- **A hash differs.** PyPI or the Release holds bytes other than the build. Do not
  delete or overwrite them; investigate, then publish a new version.

After the 7-day retention, the failed jobs can no longer download the archives.
`gh run rerun <run-id>` (all jobs) then rebuilds from the tag. Builds are
reproducible from the commit timestamp, so identical bytes are skipped and the
run completes; if they differ, `build` stops before anything is uploaded and a new
version is needed.

## References

- [uv: building and publishing a package](https://docs.astral.sh/uv/guides/package/)
- [PyPI: publishing with a Trusted Publisher](https://docs.pypi.org/trusted-publishers/using-a-publisher/)
- [GitHub: deployment environments](https://docs.github.com/en/actions/deployment/targeting-different-environments/using-environments-for-deployment)
- [GitHub: rulesets for tags](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/about-rulesets)
