"""Decide, verify and describe a lockstep PyPI release from the exact built archives.

The publish workflow calls this script between its jobs. It reads public PyPI and the
GitHub release JSON it is given, never uploads anything itself, and exits non-zero
whenever the registry holds bytes other than the ones the build produced. A failure that
a re-run would only repeat sets the step output `new_version=true`.
"""

from __future__ import annotations

import argparse
import base64
import binascii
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
PYPI_INTEGRITY = "https://pypi.org/integrity"
ATTESTATION_ATTEMPTS = 6
ATTESTATION_DELAY_SECONDS = 10.0
# The trusted publisher of each project: this repository, this workflow, this environment.
PUBLISH_WORKFLOW = "publish.yml"
PUBLISH_ENVIRONMENTS = {"eosa-core": "pypi", "eosa": "pypi-eosa"}

Action = Literal["upload", "skip"]
# Returns the body, or None when the URL answers 404; raises for any other failure.
Fetch = Callable[[str], bytes | None]


class ReleaseError(Exception):
    """The registry, release or checkout disagrees with the built archives.

    `new_version` marks a failure that re-running cannot change, such as a tag that names
    another version or registry files with other bytes: only a new version fixes it.
    """

    def __init__(
        self, message: str, *, new_version: bool = False, check_by_hand: bool = False
    ) -> None:
        super().__init__(message)
        self.new_version = new_version
        # Something already on GitHub needs a maintainer's look; nothing was deleted.
        self.check_by_hand = check_by_hand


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
        raise ReleaseError("; ".join(problems), new_version=True)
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
    differing = compare(local, {name: digest for name, (digest, _) in files.items()})
    for name in sorted(set(local) & set(files)):
        body = fetch(files[name][1])
        actual = None if body is None else hashlib.sha256(body).hexdigest()
        if actual != local[name]:
            differing.append(f"{name} downloaded with sha256 {actual}, built {local[name]}")
    # A file that has not appeared yet may still appear; other bytes stay other bytes.
    missing = [f"{name} is not on the registry" for name in sorted(set(local) - set(files))]
    if differing or missing:
        raise ReleaseError(
            f"{package.project} {package.version}: " + "; ".join(differing + missing),
            new_version=bool(differing),
        )


def provenance_url(package: Package, archive: Archive) -> str:
    return f"{PYPI_INTEGRITY}/{package.project}/{package.version}/{archive.name}/provenance"


def _attests(attestation: dict[str, object], archive: Archive) -> bool:
    """True when the attestation's statement names this file with the built SHA-256."""
    envelope = cast(dict[str, object], attestation.get("envelope") or {})
    try:
        encoded = base64.b64decode(cast(str, envelope.get("statement", "")))
        statement = cast(dict[str, object], json.loads(encoded))
        subjects = cast(list[dict[str, object]], statement.get("subject") or [])
        return any(
            subject.get("name") == archive.name
            and cast(dict[str, object], subject.get("digest") or {}).get("sha256") == archive.sha256
            for subject in subjects
        )
    except (binascii.Error, ValueError, TypeError, AttributeError):
        # Not base64, not JSON, or not the shape of an in-toto statement: no attestation.
        return False


def attestation_problem(
    document: bytes, package: Package, archive: Archive, repository: str
) -> str | None:
    """Why the provenance does not attest this file from this workflow, or None if it does.

    PyPI checks each attestation when it accepts the upload. This check requires that one of
    them names the trusted publisher of the project and the built SHA-256 of the file.
    Raises ValueError when the document is not a provenance object in JSON.
    """
    publisher = {
        "kind": "GitHub",
        "repository": repository,
        "workflow": PUBLISH_WORKFLOW,
        "environment": PUBLISH_ENVIRONMENTS[package.project],
    }
    try:
        parsed = cast(dict[str, object], json.loads(document))
        for bundle in cast(list[dict[str, object]], parsed.get("attestation_bundles") or []):
            identity = cast(dict[str, object], bundle.get("publisher") or {})
            if any(identity.get(key) != value for key, value in publisher.items()):
                continue
            attestations = cast(list[dict[str, object]], bundle.get("attestations") or [])
            if any(_attests(attestation, archive) for attestation in attestations):
                return None
    except (AttributeError, TypeError) as error:
        raise ValueError("not a provenance object") from error
    return (
        f"{archive.name} has no attestation from {repository} {PUBLISH_WORKFLOW} "
        f"(environment {publisher['environment']}) for sha256 {archive.sha256}"
    )


def _provenances(
    package: Package, fetch: Fetch, attempts: int, sleep: Callable[[float], None]
) -> dict[str, bytes]:
    """The provenance body of each file, by name; a file PyPI still answers 404 for is absent."""
    documents: dict[str, bytes] = {}
    for attempt in range(attempts):
        for archive in package.archives:
            if archive.name not in documents:
                document = fetch(provenance_url(package, archive))
                if document is not None:
                    documents[archive.name] = document
        if len(documents) == len(package.archives):
            break
        if attempt + 1 < attempts:
            # The Integrity API can answer 404 for a moment after the upload.
            sleep(ATTESTATION_DELAY_SECONDS)
    return documents


def verify_attestations(
    package: Package,
    fetch: Fetch,
    repository: str,
    attempts: int = ATTESTATION_ATTEMPTS,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    """Require a PEP 740 attestation on PyPI for each built file of `package`."""
    documents = _provenances(package, fetch, attempts, sleep)
    differing: list[str] = []
    unreadable: list[str] = []
    missing: list[str] = []
    for archive in package.archives:
        if archive.name not in documents:
            missing.append(f"{archive.name} has no attestation on PyPI")
            continue
        try:
            problem = attestation_problem(documents[archive.name], package, archive, repository)
        except ValueError:
            # For example an HTML error page: like an outage, a re-run can read it again.
            unreadable.append(f"{archive.name}: PyPI returned a provenance that is not readable")
            continue
        if problem is not None:
            differing.append(problem)
    if differing or unreadable or missing:
        # PyPI keeps the attestations of an upload and adds none later. Only an unreadable or
        # missing answer can still change, so only those failures are worth a re-run.
        raise ReleaseError(
            f"{package.project} {package.version}: " + "; ".join(differing + unreadable + missing),
            new_version=bool(differing),
        )


@dataclass(frozen=True)
class ReleasePlan:
    """How to bring the tag's GitHub Release, draft or public, to exactly the built files."""

    release_id: int | None
    delete: tuple[tuple[int, str], ...]
    upload: tuple[str, ...]
    latest: bool

    def to_json(self) -> str:
        return json.dumps(
            {
                "release_id": self.release_id,
                "delete": [{"id": asset, "name": name} for asset, name in self.delete],
                "upload": list(self.upload),
                "latest": self.latest,
            }
        )


def _version_key(tag: str) -> tuple[int, ...] | None:
    match = re.fullmatch(r"v(\d+(?:\.\d+)*)", tag)
    return None if match is None else tuple(int(part) for part in match.group(1).split("."))


def _release_entries(document: object) -> list[dict[str, object]]:
    # `gh api --paginate --slurp` returns one list per page.
    pages = cast(list[object], document)
    if pages and all(isinstance(page, list) for page in pages):
        return [entry for page in cast(list[list[dict[str, object]]], pages) for entry in page]
    return cast(list[dict[str, object]], pages)


def _tag_release(entries: list[dict[str, object]], tag: str) -> dict[str, object] | None:
    matching = [entry for entry in entries if entry["tag_name"] == tag]
    if len(matching) > 1:
        raise ReleaseError(f"{len(matching)} releases use tag {tag}; delete the extra drafts")
    return matching[0] if matching else None


def _assets(release: dict[str, object]) -> list[dict[str, object]]:
    return cast(list[dict[str, object]], release["assets"])


def release_downloads(releases: bytes, tag: str) -> list[int]:
    """The ids of the tag Release's finished assets, whose bytes the plan must compare."""
    release = _tag_release(_release_entries(json.loads(releases)), tag)
    if release is None:
        return []
    return [cast(int, a["id"]) for a in _assets(release) if a.get("state") == "uploaded"]


def _asset_problem(asset: dict[str, object], assets_dir: Path) -> str | None:
    """Why a finished asset cannot be trusted, or None when its downloaded bytes are known."""
    name = cast(str, asset["name"])
    path = assets_dir / str(asset["id"])
    if not path.is_file():
        return f"{name}: could not be downloaded to compare its bytes"
    digest = asset.get("digest")
    actual = sha256_file(path)
    if isinstance(digest, str) and digest.removeprefix("sha256:") != actual:
        return f"{name}: GitHub reports {digest}, but the downloaded bytes have sha256 {actual}"
    return None


# Asset states GitHub documents for an upload that has not finished.
UNFINISHED_STATES = frozenset({"open", "starter"})


def _check_message(tag: str, problems: list[str], deleted: list[tuple[int, str]]) -> str:
    if deleted:
        removed = ", ".join(f"{name} (id {asset})" for asset, name in deleted)
        done = f"this run deleted only unfinished uploads from the draft ({removed})"
    else:
        done = "nothing was deleted"
    return f"Release {tag} needs a maintainer's check; {done}:\n" + "\n".join(
        f"- {problem}" for problem in problems
    )


def release_plan(
    packages: Iterable[Package],
    releases: bytes,
    tag: str,
    assets_dir: Path,
    deleted: tuple[tuple[int, str], ...] = (),
) -> ReleasePlan:
    """Plan the Release for `tag` from the repository's releases, drafts included.

    `assets_dir` holds the downloaded bytes of each finished asset, named by asset id. A
    finished asset is kept only when those bytes (and GitHub's digest, if it reports one)
    equal the build. Only an asset in a documented unfinished state on a Release whose
    `draft` is `true` is deleted and uploaded again; anything else that disagrees, an
    unknown or missing state included, stops the plan and deletes nothing. `deleted` lists
    the (id, name) of assets this run already deleted, for the message. The Release
    becomes latest unless a published Release of a higher version exists, so re-running
    an old tag does not demote the newest.
    """
    local = {name: digest for package in packages for name, digest in package.digests().items()}
    entries = _release_entries(json.loads(releases))
    published = [
        version
        for entry in entries
        if not entry.get("draft") and not entry.get("prerelease")
        if (version := _version_key(cast(str, entry["tag_name"]))) is not None
    ]
    key = _version_key(tag)
    latest = key is not None and all(version <= key for version in published)
    release = _tag_release(entries, tag)
    if release is None:
        return ReleasePlan(None, (), tuple(sorted(local)), latest)
    draft = release.get("draft") is True
    attached: dict[str, str] = {}
    delete: list[tuple[int, str]] = []
    problems: list[str] = []
    for asset in _assets(release):
        name = cast(str, asset["name"])
        state = asset.get("state")
        if state == "uploaded":
            if (problem := _asset_problem(asset, assets_dir)) is not None:
                problems.append(problem)
            else:
                attached[name] = sha256_file(assets_dir / str(asset["id"]))
        elif state not in UNFINISHED_STATES:
            problems.append(f"{name}: GitHub reports the unknown asset state {state!r}")
        elif draft:
            delete.append((cast(int, asset["id"]), name))
        else:
            problems.append(f"{name}: upload never finished on the published Release")
    problems += compare(local, attached, "the release")
    if problems:
        raise ReleaseError(_check_message(tag, problems, list(deleted)), check_by_hand=True)
    upload = tuple(sorted(set(local) - set(attached)))
    return ReleasePlan(cast(int, release["id"]), tuple(delete), upload, latest)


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
        raise ReleaseError(f"package versions differ: {versions}", new_version=True)
    version = versions["eosa"]
    if tag != f"v{version}":
        raise ReleaseError(
            f"tag {tag} does not name the package version {version}", new_version=True
        )
    try:
        changelog_section((root / "CHANGELOG.md").read_text(encoding="utf-8"), version)
    except ReleaseError as error:
        raise ReleaseError(str(error), new_version=True) from error
    return version


def require_on_main(status: str, commit: str) -> None:
    """Accept the GitHub compare status of main...commit only when main contains the commit."""
    if status not in ("behind", "identical"):
        raise ReleaseError(f"tagged commit {commit} is not on main ({status})", new_version=True)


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
    new_version: frozenset[str] = frozenset()
    check: frozenset[str] = frozenset()
    release_deleted: int = 0


RELEASE_JOBS = ("build", "publish", "publish-eosa", "release")
JOB_PROJECT = {"publish": "eosa-core", "publish-eosa": "eosa"}


def identity(facts: RunFacts) -> str:
    """Where the run came from, written first so it stays even if the build fails."""
    title = f"eosa release {facts.tag}" if facts.release else "eosa dry run"
    lines = [
        f"## {title}",
        "",
        f"- Repository: `{facts.repository}`",
        f"- Tag: `{facts.tag}`" if facts.release else f"- Ref: `{facts.tag}`",
        f"- Commit: `{facts.commit}`",
        f"- Run: {facts.run_url}",
    ]
    return "\n".join(lines) + "\n"


def expected_hashes(packages: Iterable[Package]) -> str:
    """The SHA-256 of every built file, for a maintainer to compare with PyPI and the Release."""
    lines = ["", "| File | Expected SHA-256 |", "| --- | --- |"]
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
    if stopped in facts.check:
        done = (
            f"This run deleted {facts.release_deleted} unfinished draft upload(s), named in "
            "that job's summary, and nothing else"
            if stopped == "release" and facts.release_deleted
            else "Nothing was deleted"
        )
        lines += [
            "",
            f"Stopped at `{stopped}` ({facts.results[stopped]}). {done}: a maintainer must "
            "check the Release assets listed in that job's summary, then re-run only the "
            "failed jobs within the 7-day artifact retention: "
            f"`gh run rerun {facts.run_id} --failed`",
        ]
    elif stopped in facts.new_version:
        lines += [
            "",
            f"Stopped at `{stopped}` ({facts.results[stopped]}). A re-run would fail the same "
            "way: fix the cause through a PR and release a new version with a new tag.",
        ]
    elif stopped is not None:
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
        new_version=frozenset(
            job
            for job in RELEASE_JOBS
            if environ.get(f"NEW_VERSION_{job.upper().replace('-', '_')}") == "true"
        ),
        check=frozenset(
            job
            for job in RELEASE_JOBS
            if environ.get(f"CHECK_{job.upper().replace('-', '_')}") == "true"
        ),
        release_deleted=int(environ.get("DELETED_RELEASE") or 0),
    )


def _packages(dist: Path, projects: Iterable[str]) -> tuple[Package, ...]:
    packages = tuple(select_package(dist, project) for project in projects)
    if len({package.version for package in packages}) != 1:
        raise ReleaseError("the built packages name different versions")
    return packages


def _deleted(path: Path | None) -> tuple[tuple[int, str], ...]:
    if path is None or not path.is_file():
        return ()
    rows = (line.split("\t", 1) for line in path.read_text(encoding="utf-8").splitlines() if line)
    return tuple((int(asset), name) for asset, name in rows)


def _write_summary(text: str) -> None:
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as stream:
            stream.write(text)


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


def _verify_attestations(packages: tuple[Package, ...], repository: str) -> None:
    for package in packages:
        verify_attestations(package, fetch_url, repository)
        print(f"{package.project} {package.version}: every file has a PyPI attestation")


def _run(args: argparse.Namespace) -> None:
    if args.command == "check-tag":
        print(check_tag(ROOT, args.tag))
        return
    if args.command == "on-main":
        require_on_main(args.status, args.commit)
        return
    if args.command == "release-downloads":
        for asset in release_downloads(args.releases.read_bytes(), args.tag):
            print(asset)
        return
    if args.command in ("identity", "outcome"):
        facts = run_facts(dict(os.environ))
        sys.stdout.write(identity(facts) if args.command == "identity" else outcome(facts))
        return
    packages = _packages(args.dist, args.project or PROJECTS)
    if args.command == "plan":
        _plan(packages, args.preview)
    elif args.command == "verify":
        _verify(packages)
    elif args.command == "attestations":
        _verify_attestations(packages, args.repository)
    elif args.command == "release-plan":
        plan = release_plan(
            packages, args.releases.read_bytes(), args.tag, args.assets_dir, _deleted(args.deleted)
        )
        print(plan.to_json())
    else:
        hashes = args.command == "hashes"
        sys.stdout.write(expected_hashes(packages) if hashes else release_notes(ROOT, packages))


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    tag = commands.add_parser("check-tag", help="require the tag to name this version")
    tag.add_argument("--tag", required=True)
    on_main = commands.add_parser("on-main", help="require main to contain the tagged commit")
    on_main.add_argument("--status", required=True, help="GitHub compare status of main...commit")
    on_main.add_argument("--commit", required=True)
    commands.add_parser("identity", help="print the run's repository, tag, commit and link")
    downloads = commands.add_parser(
        "release-downloads", help="print the ids of the tag Release's finished assets"
    )
    downloads.add_argument("--releases", type=Path, required=True)
    downloads.add_argument("--tag", required=True)
    commands.add_parser("outcome", help="print each release job's result from the environment")
    for name, text in (
        ("plan", "print upload or skip for each package; fail on differing registry files"),
        ("verify", "require PyPI to serve exactly the built files"),
        ("attestations", "require a PyPI attestation from this workflow for each built file"),
        ("release-plan", "print how to bring the tag's GitHub Release to the built files"),
        ("notes", "print GitHub release notes for the built files"),
        ("hashes", "print the expected SHA-256 of each built file"),
    ):
        command = commands.add_parser(name, help=text)
        command.add_argument("--dist", type=Path, required=True)
        command.add_argument("--project", action="append", choices=PROJECTS)
        if name == "plan":
            command.add_argument(
                "--preview", action="store_true", help="report a stop instead of failing"
            )
        if name == "attestations":
            command.add_argument(
                "--repository", required=True, help="owner/name of the trusted publisher"
            )
        if name == "release-plan":
            command.add_argument("--releases", type=Path, required=True)
            command.add_argument("--tag", required=True)
            command.add_argument(
                "--assets-dir", type=Path, required=True, help="downloaded assets, by id"
            )
            command.add_argument(
                "--deleted", type=Path, help="lines of `id<TAB>name` this run deleted"
            )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        _run(args)
    except ReleaseError as error:
        if error.new_version:
            _write_output("new_version", "true")
        if error.check_by_hand:
            _write_output("check", "true")
            _write_summary(f"### What to check\n\n{error}\n")
        print(f"pypi_release: {error}", file=sys.stderr)
        return 1
    except urllib.error.URLError as error:
        # An HTTP error other than 404, or no answer: worth a re-run.
        print(
            f"pypi_release: cannot read {getattr(error, 'url', 'PyPI')}: {error}", file=sys.stderr
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
