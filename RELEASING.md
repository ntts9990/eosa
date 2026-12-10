# Releasing eosa

This guide is for maintainers who publish `eosa` and `eosa-core` to PyPI.
[한국어](RELEASING.ko.md)

Publish only after the maintainer explicitly authorizes a release, and change
versions only when the maintainer explicitly requests it. Prepare the release
through the protected PR flow in [CONTRIBUTING.md](CONTRIBUTING.md) first.

## At a glance

The **Publish PyPI** workflow (`.github/workflows/publish.yml`) runs three jobs
from `main`:

```text
build ──▶ publish: eosa-core ──────────▶ publish-eosa: eosa
          environment pypi                environment pypi-eosa
          (one approval)                  (runs only after the core succeeds)
```

`build` runs the full preflight, builds both packages once, and validates and
smoke-tests the exact archives. Both publish jobs upload from that one artifact.
`eosa` requires `eosa-core` of its own version, so the two packages share one
version and every release publishes both.

## One-time setup

Create both GitHub environments, restrict their deployment branches to `main`,
and register a PyPI GitHub Trusted Publisher for each package:

| Package | PyPI project | Owner | Repository | Workflow | Environment | Required reviewers |
| --- | --- | --- | --- | --- | --- | --- |
| core | `eosa-core` | `ntts9990` | `eosa` | `publish.yml` | `pypi` | yes |
| app | `eosa` | `ntts9990` | `eosa` | `publish.yml` | `pypi-eosa` | none, on purpose |

PyPI binds a pending publisher with one repository, workflow, and environment to
a single project, so the packages need separate environments. Only `pypi` has
reviewers: a release is approved once, on the core job, and the app job follows
it without a second approval. Only the two publish jobs receive OIDC permission;
no stored PyPI token is used.

Before a project's first release, register its publisher as a
[pending publisher](https://docs.pypi.org/trusted-publishers/creating-a-project-through-oidc/)
with the values in its row.

## Before the first release

A pending publisher does not reserve the project name. If someone else registers
`eosa` or `eosa-core` before the first upload, the pending publisher becomes
invalid. Right before the first release, check that both names are still
unregistered: `https://pypi.org/pypi/eosa/json` and
`https://pypi.org/pypi/eosa-core/json` should both return 404. A 404 only means no
project exists under that name; it does not guarantee that PyPI accepts the name,
which can still be refused as too similar to an existing project or as reserved.

## Publishing

1. Confirm that the release commit is on `main` and its checks passed.
2. In GitHub Actions, run **Publish PyPI** manually on `main`.
3. Wait for `build` to pass, then approve the `pypi` deployment.
   `publish` uploads `eosa-core`; `publish-eosa` then uploads `eosa`.
4. Confirm that PyPI shows the new version for both
   [`eosa-core`](https://pypi.org/project/eosa-core/) and
   [`eosa`](https://pypi.org/project/eosa/), that the registry files match the
   workflow artifact, and that a fresh installation of `eosa` at that version works.
   A development wheel carrying the previous version does not show a successful
   upgrade.

Each publish job uploads exactly one wheel and one sdist of its own package and
fails before uploading if it finds none, more, or mismatched versions.

## If publishing fails

- **`build` failed.** Nothing was uploaded. Fix the cause through a PR and run
  the workflow again.
- **`eosa-core` uploaded but `eosa` failed.** Open the same run and use
  **Re-run failed jobs** within the artifact's 7-day retention. Only
  `publish-eosa` runs again, from the same archives, and needs no new approval.
- **A publish job failed partway.** Re-run failed jobs on the same run as well;
  files already on PyPI with identical bytes are skipped. Rerunning the core job
  asks for the `pypi` approval again.

Do not dispatch a new run to recover a partial release. A new run rebuilds the
archives, and identical source can produce different archive hashes; the core
step's `--check-url` then rejects them because `eosa-core` already has different
files under that version. Never upload different files under an existing
version, and never ignore a failed core upload.

After the 7-day artifact retention, a re-run can no longer download the
archives, so only a new run remains. If its rebuilt archives are byte-identical,
`--check-url` skips the files already on PyPI and the run succeeds. If they
differ, the core step fails without uploading anything; then publish a new
version instead.

## References

- [uv: building and publishing a package](https://docs.astral.sh/uv/guides/package/)
- [PyPI: publishing with a Trusted Publisher](https://docs.pypi.org/trusted-publishers/using-a-publisher/)
- [PyPI: creating a project through OIDC (pending publishers)](https://docs.pypi.org/trusted-publishers/creating-a-project-through-oidc/)
