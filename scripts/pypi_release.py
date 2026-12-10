"""Decide, verify and describe a lockstep PyPI release from the exact built archives.

The publish workflow calls this script between its jobs. It reads public PyPI and the
GitHub release JSON it is given, never uploads anything itself, and exits non-zero
whenever the registry holds bytes other than the ones the build produced.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
import tomllib
import urllib.error
import urllib.request
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from http import HTTPStatus
from pathlib import Path
from typing import Literal, cast

ROOT = Path(__file__).resolve().parents[1]
PYPI_JSON = "https://pypi.org/pypi"
PROJECTS = ("eosa-core", "eosa")
FETCH_TIMEOUT = 60
VERIFY_ATTEMPTS = 10
VERIFY_DELAY_SECONDS = 30.0

Action = Literal["upload", "skip"]
# Returns the body, or None when the URL answers 404; raises for any other failure.
Fetch = Callable[[str], bytes | None]


class ReleaseError(Exception):
    """The registry, release or checkout disagrees with the built archives."""


@dataclass(frozen=True)
class Archive:
    path: Path
    sha256: str

    @property
    def name(self) -> str:
        return self.path.name


@dataclass(frozen=True)
class Package:
    project: str
    version: str
    archives: tuple[Archive, ...]

    def digests(self) -> dict[str, str]:
        return {archive.name: archive.sha256 for archive in self.archives}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def select_package(dist: Path, project: str) -> Package:
    """Return the one wheel and one sdist of `project` in `dist`, of a single version."""
    prefix = project.replace("-", "_") + "-"
    wheels = sorted(dist.glob(f"{prefix}*-py3-none-any.whl"))
    sdists = sorted(dist.glob(f"{prefix}*.tar.gz"))
    if len(wheels) != 1 or len(sdists) != 1:
        raise ReleaseError(
            f"{project}: expected one wheel and one sdist in {dist}, "
            f"found {len(wheels)} and {len(sdists)}"
        )
    wheel, sdist = wheels[0], sdists[0]
    version = sdist.name[len(prefix) : -len(".tar.gz")]
    if wheel.name != f"{prefix}{version}-py3-none-any.whl":
        raise ReleaseError(f"{project}: {wheel.name} and {sdist.name} name different versions")
    archives = tuple(Archive(path, sha256_file(path)) for path in (wheel, sdist))
    return Package(project, version, archives)


def registry_files(document: bytes) -> dict[str, tuple[str, str]]:
    """Map each file of a PyPI version JSON document to its (sha256, download URL)."""
    parsed = cast(dict[str, object], json.loads(document))
    files: dict[str, tuple[str, str]] = {}
    for entry in cast(list[dict[str, object]], parsed["urls"]):
        digests = cast(dict[str, str], entry["digests"])
        files[cast(str, entry["filename"])] = (digests["sha256"], cast(str, entry["url"]))
    return files


def compare(
    local: dict[str, str], remote: dict[str, str], where: str = "the registry"
) -> list[str]:
    """List every way `remote` disagrees with `local`; files only built locally are fine."""
    problems = [
        f"{name} is on {where} with sha256 {remote[name]}, built {digest}"
        for name, digest in sorted(local.items())
        if name in remote and remote[name] != digest
    ]
    problems.extend(
        f"{name} is on {where} but was not built" for name in sorted(set(remote) - set(local))
    )
    return problems


def decide(local: dict[str, str], registry: dict[str, str] | None) -> Action:
    """Upload unless every built file is already on the registry with the same bytes."""
    if registry is None:
        return "upload"
    problems = compare(local, registry)
    if problems:
        raise ReleaseError("; ".join(problems))
    return "skip" if set(local) <= set(registry) else "upload"


def fetch_url(url: str) -> bytes | None:
    request = urllib.request.Request(url, headers={"User-Agent": "eosa-release-check"})
    try:
        with urllib.request.urlopen(request, timeout=FETCH_TIMEOUT) as response:
            return cast(bytes, response.read())
    except urllib.error.HTTPError as error:
        if error.code == HTTPStatus.NOT_FOUND:
            return None
        raise


def version_url(package: Package) -> str:
    return f"{PYPI_JSON}/{package.project}/{package.version}/json"


def plan(package: Package, fetch: Fetch) -> Action:
    document = fetch(version_url(package))
    if document is None:
        return decide(package.digests(), None)
    registry = {name: digest for name, (digest, _) in registry_files(document).items()}
    return decide(package.digests(), registry)


def verify(
    package: Package,
    fetch: Fetch,
    attempts: int = VERIFY_ATTEMPTS,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    """Require the registry to serve exactly the built files, comparing downloaded bytes."""
    local = package.digests()
    files: dict[str, tuple[str, str]] = {}
    for attempt in range(attempts):
        document = fetch(version_url(package))
        files = {} if document is None else registry_files(document)
        if set(files) >= set(local):
            break
        if attempt + 1 < attempts:
            # A new upload can take a moment to appear in the JSON API.
            sleep(VERIFY_DELAY_SECONDS)
    problems = compare(local, {name: digest for name, (digest, _) in files.items()})
    problems.extend(f"{name} is not on the registry" for name in sorted(set(local) - set(files)))
    for name in sorted(set(local) & set(files)):
        body = fetch(files[name][1])
        actual = None if body is None else hashlib.sha256(body).hexdigest()
        if actual != local[name]:
            problems.append(f"{name} downloaded with sha256 {actual}, built {local[name]}")
    if problems:
        raise ReleaseError(f"{package.project} {package.version}: " + "; ".join(problems))


def missing_release_assets(packages: Iterable[Package], release: bytes) -> list[str]:
    """Return built files the GitHub release lacks; fail if it holds anything else."""
    local = {name: digest for package in packages for name, digest in package.digests().items()}
    assets = cast(list[dict[str, object]], cast(dict[str, object], json.loads(release))["assets"])
    attached: dict[str, str] = {}
    for asset in assets:
        digest = asset.get("digest")
        name = cast(str, asset["name"])
        if not isinstance(digest, str) or not digest.startswith("sha256:"):
            raise ReleaseError(f"release asset {name} has no sha256 digest to compare")
        attached[name] = digest.removeprefix("sha256:")
    problems = compare(local, attached, "the release")
    if problems:
        raise ReleaseError("; ".join(problems))
    return sorted(set(local) - set(attached))


def project_versions(root: Path) -> dict[str, str]:
    paths = {
        "eosa": root / "pyproject.toml",
        "eosa-core": root / "packages/eosa-core/pyproject.toml",
    }
    return {
        name: cast(str, tomllib.loads(path.read_text(encoding="utf-8"))["project"]["version"])
        for name, path in paths.items()
    }


def changelog_section(changelog: str, version: str) -> str:
    match = re.search(
        rf"^## {re.escape(version)}[ \t]*\n(.*?)(?=^## |\Z)", changelog, re.MULTILINE | re.DOTALL
    )
    if match is None or not match.group(1).strip():
        raise ReleaseError(f"CHANGELOG.md has no section for {version}")
    return match.group(1).strip()


def check_tag(root: Path, tag: str) -> str:
    """Require `tag` to name the lockstep version and the changelog to describe it."""
    versions = project_versions(root)
    if len(set(versions.values())) != 1:
        raise ReleaseError(f"package versions differ: {versions}")
    version = versions["eosa"]
    if tag != f"v{version}":
        raise ReleaseError(f"tag {tag} does not name the package version {version}")
    changelog_section((root / "CHANGELOG.md").read_text(encoding="utf-8"), version)
    return version


def release_notes(root: Path, packages: Iterable[Package]) -> str:
    packages = tuple(packages)
    version = packages[0].version
    changelog = (root / "CHANGELOG.md").read_text(encoding="utf-8")
    lines = [changelog_section(changelog, version), "", "## Files", ""]
    lines += ["| File | SHA-256 |", "| --- | --- |"]
    for package in packages:
        lines += [f"| `{archive.name}` | `{archive.sha256}` |" for archive in package.archives]
    lines.append("")
    lines += [
        f"PyPI: [{package.project}](https://pypi.org/project/{package.project}/{version}/)"
        for package in packages
    ]
    return "\n".join(lines) + "\n"


@dataclass(frozen=True)
class RunFacts:
    """Where a run came from, and each release job's result as GitHub reports it."""

    repository: str
    tag: str
    commit: str
    run_url: str
    run_id: str
    release: bool
    results: dict[str, str]
    uploads: dict[str, str]
    release_url: str = ""


RELEASE_JOBS = ("build", "publish", "publish-eosa", "release")
JOB_PROJECT = {"publish": "eosa-core", "publish-eosa": "eosa"}


def handoff(packages: Iterable[Package], facts: RunFacts) -> str:
    """The block a maintainer passes on after pushing a tag: where, what, expected bytes."""
    title = f"eosa release {facts.tag}" if facts.release else "eosa dry run"
    lines = [
        f"## {title}",
        "",
        f"- Repository: `{facts.repository}`",
        f"- Tag: `{facts.tag}`" if facts.release else f"- Ref: `{facts.tag}`",
        f"- Commit: `{facts.commit}`",
        f"- Run: {facts.run_url}",
        "",
        "| File | Expected SHA-256 |",
        "| --- | --- |",
    ]
    for package in packages:
        lines += [f"| `{archive.name}` | `{archive.sha256}` |" for archive in package.archives]
    return "\n".join(lines) + "\n"


def _publish_result(job: str, facts: RunFacts) -> str:
    result = facts.results.get(job, "")
    if result != "success":
        return {"skipped": "not run", "": "not run"}.get(result, result)
    if facts.uploads.get(job) == "false":
        return "skipped: already on PyPI with the same bytes; PyPI SHA-256 matches the build"
    return "published; PyPI SHA-256 matches the build"


def outcome(facts: RunFacts) -> str:
    """Each job's result, the Release link, and where a failed run stopped."""
    lines = ["## Result", ""]
    if not facts.release:
        lines.append("Dry run: no approval, upload or Release.")
        lines.append(f"- build: {facts.results.get('build', '') or 'not run'}")
    else:
        lines += ["| Step | Result |", "| --- | --- |"]
        lines.append(f"| build | {facts.results.get('build', '') or 'not run'} |")
        for job, project in JOB_PROJECT.items():
            lines.append(f"| {project} | {_publish_result(job, facts)} |")
        if facts.results.get("release") == "success" and facts.release_url:
            lines.append(f"| GitHub Release | {facts.release_url} |")
        else:
            lines.append("| GitHub Release | not created |")
    stopped = next(
        (job for job in RELEASE_JOBS if facts.results.get(job) in ("failure", "cancelled")), None
    )
    if stopped is not None:
        lines += [
            "",
            f"Stopped at `{stopped}` ({facts.results[stopped]}). Re-run only the failed jobs "
            f"within the 7-day artifact retention: `gh run rerun {facts.run_id} --failed`",
        ]
    return "\n".join(lines) + "\n"


def run_facts(environ: dict[str, str]) -> RunFacts:
    """Read the run's identity and job results from the variables the workflow sets."""
    server = environ.get("GITHUB_SERVER_URL", "https://github.com")
    repository = environ.get("GITHUB_REPOSITORY", "")
    run_id = environ.get("GITHUB_RUN_ID", "")
    return RunFacts(
        repository=repository,
        tag=environ.get("GITHUB_REF_NAME", ""),
        commit=environ.get("GITHUB_SHA", ""),
        run_url=f"{server}/{repository}/actions/runs/{run_id}",
        run_id=run_id,
        release=environ.get("GITHUB_EVENT_NAME") == "push",
        results={
            job: environ.get(f"RESULT_{job.upper().replace('-', '_')}", "") for job in RELEASE_JOBS
        },
        uploads={
            job: environ.get(f"UPLOAD_{job.upper().replace('-', '_')}", "") for job in JOB_PROJECT
        },
        release_url=environ.get("RELEASE_URL", ""),
    )


def _packages(dist: Path, projects: Iterable[str]) -> tuple[Package, ...]:
    packages = tuple(select_package(dist, project) for project in projects)
    if len({package.version for package in packages}) != 1:
        raise ReleaseError("the built packages name different versions")
    return packages


def _write_output(name: str, value: str) -> None:
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as stream:
            stream.write(f"{name}={value}\n")


def _plan(packages: tuple[Package, ...], preview: bool) -> None:
    for package in packages:
        try:
            action = plan(package, fetch_url)
        except ReleaseError as error:
            if not preview:
                raise
            action = f"stop ({error})"
        print(f"{package.project} {package.version}: {action}")
        if len(packages) == 1:
            _write_output("upload", str(action == "upload").lower())


def _verify(packages: tuple[Package, ...]) -> None:
    for package in packages:
        verify(package, fetch_url)
        print(f"{package.project} {package.version}: registry files match the build")


def _run(args: argparse.Namespace) -> None:
    if args.command == "check-tag":
        print(check_tag(ROOT, args.tag))
        return
    if args.command == "outcome":
        sys.stdout.write(outcome(run_facts(dict(os.environ))))
        return
    packages = _packages(args.dist, args.project or PROJECTS)
    if args.command == "plan":
        _plan(packages, args.preview)
    elif args.command == "verify":
        _verify(packages)
    elif args.command == "release-assets":
        print("\n".join(missing_release_assets(packages, args.release.read_bytes())))
    elif args.command == "handoff":
        sys.stdout.write(handoff(packages, run_facts(dict(os.environ))))
    else:
        sys.stdout.write(release_notes(ROOT, packages))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    tag = commands.add_parser("check-tag", help="require the tag to name this version")
    tag.add_argument("--tag", required=True)
    commands.add_parser("outcome", help="print each release job's result from the environment")
    for name, text in (
        ("plan", "print upload or skip for each package; fail on differing registry files"),
        ("verify", "require PyPI to serve exactly the built files"),
        ("release-assets", "print built files missing from a GitHub release JSON"),
        ("notes", "print GitHub release notes for the built files"),
        ("handoff", "print the run's tag, commit and expected SHA-256 of each file"),
    ):
        command = commands.add_parser(name, help=text)
        command.add_argument("--dist", type=Path, required=True)
        command.add_argument("--project", action="append", choices=PROJECTS)
        if name == "plan":
            command.add_argument(
                "--preview", action="store_true", help="report a stop instead of failing"
            )
        if name == "release-assets":
            command.add_argument("--release", type=Path, required=True)
    try:
        _run(parser.parse_args(argv))
    except ReleaseError as error:
        print(f"pypi_release: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
