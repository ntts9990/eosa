"""A release uploads, skips or stops by comparing PyPI's bytes with the built archives."""

from __future__ import annotations

import base64
import hashlib
import json
import urllib.error
from email.message import Message
from pathlib import Path
from typing import cast

import pytest

from scripts import pypi_release as release

VERSION = "1.2.3"


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _dist(tmp_path: Path) -> Path:
    dist = tmp_path / "dist"
    dist.mkdir()
    for name in ("eosa_core", "eosa"):
        (dist / f"{name}-{VERSION}-py3-none-any.whl").write_bytes(f"{name} wheel".encode())
        (dist / f"{name}-{VERSION}.tar.gz").write_bytes(f"{name} sdist".encode())
    return dist


def _registry(files: dict[str, bytes]) -> dict[str, bytes | None]:
    """Serve a PyPI version document for `files` and each file's bytes, as PyPI would."""
    urls = [
        {
            "filename": name,
            "digests": {"sha256": _sha(data)},
            "url": f"https://files.example/{name}",
        }
        for name, data in files.items()
    ]
    served: dict[str, bytes | None] = {f"https://files.example/{n}": d for n, d in files.items()}
    for project in ("eosa-core", "eosa"):
        prefix = project.replace("-", "_") + "-"
        mine = [entry for entry in urls if str(entry["filename"]).startswith(prefix)]
        document = json.dumps({"urls": mine}).encode() if mine else None
        served[f"{release.PYPI_JSON}/{project}/{VERSION}/json"] = document
    return served


def _built(dist: Path, project: str) -> dict[str, bytes]:
    prefix = project.replace("-", "_") + "-"
    return {path.name: path.read_bytes() for path in dist.glob(f"{prefix}*")}


def test_selects_exactly_one_wheel_and_sdist_of_one_version(tmp_path: Path) -> None:
    dist = _dist(tmp_path)
    app = release.select_package(dist, "eosa")
    assert app.version == VERSION
    assert [archive.name for archive in app.archives] == [
        f"eosa-{VERSION}-py3-none-any.whl",
        f"eosa-{VERSION}.tar.gz",
    ]
    assert app.archives[1].sha256 == _sha(b"eosa sdist")
    (dist / f"eosa-{VERSION}.tar.gz").rename(dist / "eosa-1.2.4.tar.gz")
    with pytest.raises(release.ReleaseError, match="different versions"):
        release.select_package(dist, "eosa")
    (dist / f"eosa-{VERSION}.tar.gz").write_bytes(b"second")
    with pytest.raises(release.ReleaseError, match="found 1 and 2"):
        release.select_package(dist, "eosa")
    assert release.select_package(dist, "eosa-core").version == VERSION


def test_decides_upload_skip_or_stop() -> None:
    built = {"a.whl": "1", "a.tar.gz": "2"}
    assert release.decide(built, None) == "upload"  # No such version yet.
    assert release.decide(built, {"a.whl": "1", "a.tar.gz": "2"}) == "skip"
    # A partial release: upload, and uv's --check-url skips the identical file.
    assert release.decide(built, {"a.whl": "1"}) == "upload"
    with pytest.raises(release.ReleaseError, match="a.tar.gz is on the registry with sha256 9"):
        release.decide(built, {"a.whl": "1", "a.tar.gz": "9"})
    with pytest.raises(release.ReleaseError, match="b.whl is on the registry but was not built"):
        release.decide(built, {"a.whl": "1", "a.tar.gz": "2", "b.whl": "3"})


def test_plan_reads_the_version_document(tmp_path: Path) -> None:
    dist = _dist(tmp_path)
    core = release.select_package(dist, "eosa-core")
    assert release.plan(core, _registry({}).get) == "upload"
    assert release.plan(core, _registry(_built(dist, "eosa-core")).get) == "skip"
    other = {name: b"rebuilt" for name in _built(dist, "eosa-core")}
    with pytest.raises(release.ReleaseError, match="with sha256"):
        release.plan(core, _registry(other).get)


def test_verify_waits_for_the_upload_then_compares_downloaded_bytes(tmp_path: Path) -> None:
    dist = _dist(tmp_path)
    app = release.select_package(dist, "eosa")
    published = _registry(_built(dist, "eosa"))
    answers = [None, published[f"{release.PYPI_JSON}/eosa/{VERSION}/json"]]
    sleeps: list[float] = []

    def fetch(url: str) -> bytes | None:
        return answers.pop(0) if url.endswith("/json") else published[url]

    release.verify(app, fetch, sleep=sleeps.append)
    assert sleeps == [release.VERIFY_DELAY_SECONDS]

    # The index lists the built digest but the file served has other bytes.
    published[f"https://files.example/eosa-{VERSION}.tar.gz"] = b"tampered"
    with pytest.raises(release.ReleaseError, match=f"eosa-{VERSION}.tar.gz downloaded"):
        release.verify(app, published.get, sleep=sleeps.append)

    sleeps.clear()
    with pytest.raises(release.ReleaseError, match="is not on the registry"):
        release.verify(app, _registry({}).get, attempts=3, sleep=sleeps.append)
    assert sleeps == [release.VERIFY_DELAY_SECONDS] * 2  # No wait after the last attempt.


CORE_WHEEL = f"eosa_core-{VERSION}-py3-none-any.whl"
CORE_SDIST = f"eosa_core-{VERSION}.tar.gz"
APP_FILES = (f"eosa-{VERSION}-py3-none-any.whl", f"eosa-{VERSION}.tar.gz")


def _asset(
    asset_id: int,
    name: str,
    served: bytes | None,
    *,
    state: str = "uploaded",
    digest: str | None = "served",
) -> dict[str, object]:
    """A release asset; `served` is what downloading it returns, None when that fails."""
    if digest == "served":
        digest = None if served is None else f"sha256:{_sha(served)}"
    return {"id": asset_id, "name": name, "state": state, "digest": digest, "served": served}


def _release(tag: str, assets: list[dict[str, object]], **fields: object) -> dict[str, object]:
    return {
        "id": 7,
        "tag_name": tag,
        "draft": False,
        "prerelease": False,
        "assets": assets,
        **fields,
    }


def _plan_release(tmp_path: Path, *releases: dict[str, object]) -> release.ReleasePlan:
    dist = tmp_path / "dist" if (tmp_path / "dist").exists() else _dist(tmp_path)
    packages = [release.select_package(dist, project) for project in release.PROJECTS]
    downloads = tmp_path / "downloads"
    downloads.mkdir(exist_ok=True)
    for path in downloads.iterdir():
        path.unlink()
    listed: list[dict[str, object]] = []
    for entry in releases:
        assets = cast(list[dict[str, object]], entry["assets"])
        for asset in assets:
            if isinstance(served := asset["served"], bytes):
                (downloads / str(asset["id"])).write_bytes(served)
        stripped = [{k: v for k, v in asset.items() if k != "served"} for asset in assets]
        listed.append({**entry, "assets": stripped})
    # `gh api --paginate --slurp` wraps each page in a list.
    pages = json.dumps([listed[:1], listed[1:]]).encode()
    tag = f"v{VERSION}"
    ids = [
        cast(int, a["id"])
        for e in listed
        if e["tag_name"] == tag
        for a in cast(list[dict[str, object]], e["assets"])
    ]
    finished = release.release_downloads(pages, tag)
    assert set(finished) <= set(ids)
    return release.release_plan(packages, pages, tag, downloads)


def _stops_without_deleting(tmp_path: Path, entry: dict[str, object], reason: str) -> None:
    with pytest.raises(release.ReleaseError, match=reason) as caught:
        _plan_release(tmp_path, entry)
    assert caught.value.check_by_hand and not caught.value.new_version
    assert "nothing was deleted" in str(caught.value)


def test_release_plan_creates_resumes_or_rejects_the_tag_release(tmp_path: Path) -> None:
    tag = f"v{VERSION}"
    built = sorted([CORE_WHEEL, CORE_SDIST, *APP_FILES])
    assert _plan_release(tmp_path) == release.ReleasePlan(None, (), tuple(built), True)
    # A draft with an unfinished upload: delete that asset and upload it again.
    draft = _release(
        tag,
        [
            _asset(100, CORE_WHEEL, b"eosa_core wheel"),
            _asset(101, CORE_SDIST, None, state="open", digest=None),
        ],
        draft=True,
    )
    resumed = _plan_release(tmp_path, draft)
    assert resumed.release_id == draft["id"]
    assert resumed.delete == ((101, CORE_SDIST),)
    assert resumed.upload == tuple(sorted([CORE_SDIST, *APP_FILES]))
    other = _release(tag, [_asset(100, CORE_WHEEL, b"other")], draft=True)
    _stops_without_deleting(tmp_path, other, f"{CORE_WHEEL} is on the release with sha256")
    extra = _release(tag, [_asset(100, "notes.txt", b"x")], draft=True)
    _stops_without_deleting(tmp_path, extra, "notes.txt is on the release but was not built")
    with pytest.raises(release.ReleaseError, match="2 releases use tag"):
        _plan_release(tmp_path, draft, _release(tag, [], draft=True))


def test_finished_assets_are_judged_by_their_downloaded_bytes(tmp_path: Path) -> None:
    tag = f"v{VERSION}"
    # Finished, no digest reported, same bytes: kept, nothing deleted or uploaded again.
    kept = _plan_release(
        tmp_path,
        _release(tag, [_asset(100, CORE_WHEEL, b"eosa_core wheel", digest=None)], draft=True),
    )
    assert kept.delete == ()
    assert CORE_WHEEL not in kept.upload
    # Finished, no digest reported, other bytes: stop and leave it for a maintainer.
    no_digest = _asset(100, CORE_WHEEL, b"other", digest=None)
    _stops_without_deleting(
        tmp_path, _release(tag, [no_digest], draft=True), f"{CORE_WHEEL} is on the release"
    )
    # Finished, but it cannot be downloaded: stop rather than delete what may be fine.
    unreadable = _asset(100, CORE_WHEEL, None, digest=f"sha256:{_sha(b'eosa_core wheel')}")
    _stops_without_deleting(
        tmp_path, _release(tag, [unreadable], draft=True), "could not be downloaded"
    )
    # A digest that disagrees with the downloaded bytes, even when those match the build.
    lying = _asset(100, CORE_WHEEL, b"eosa_core wheel", digest="sha256:0")
    _stops_without_deleting(tmp_path, _release(tag, [lying], draft=True), "GitHub reports sha256:0")
    # An unfinished upload on a published Release is never deleted automatically.
    unfinished = _asset(100, CORE_SDIST, None, state="open", digest=None)
    _stops_without_deleting(
        tmp_path, _release(tag, [unfinished]), "upload never finished on the published Release"
    )


def test_release_plan_never_demotes_a_newer_published_release(tmp_path: Path) -> None:
    newer = _release("v1.10.0", [])
    assert not _plan_release(tmp_path, newer).latest
    # Drafts, prereleases and older versions of the series do not count.
    assert _plan_release(tmp_path, {**newer, "draft": True}).latest
    assert _plan_release(tmp_path, {**newer, "prerelease": True}).latest
    assert _plan_release(tmp_path, _release("v1.2.2", []), _release("nightly", [])).latest


def test_tagged_commit_must_already_be_on_main() -> None:
    for status in ("behind", "identical"):
        release.require_on_main(status, "abc")
    for status in ("ahead", "diverged", ""):
        with pytest.raises(release.ReleaseError, match="not on main") as caught:
            release.require_on_main(status, "abc")
        assert caught.value.new_version


def _checkout(tmp_path: Path, core: str = VERSION, changelog: str = "") -> Path:
    root = tmp_path / "checkout"
    (root / "packages/eosa-core").mkdir(parents=True)
    (root / "pyproject.toml").write_text(f'[project]\nversion = "{VERSION}"\n')
    (root / "packages/eosa-core/pyproject.toml").write_text(f'[project]\nversion = "{core}"\n')
    (root / "CHANGELOG.md").write_text(
        changelog or f"# Changelog\n\n## {VERSION}\n\n- New.\n\n## 1.2.2\n\n- Old.\n"
    )
    return root


def test_tag_must_name_the_lockstep_version_with_a_changelog(tmp_path: Path) -> None:
    assert release.check_tag(_checkout(tmp_path), f"v{VERSION}") == VERSION
    with pytest.raises(release.ReleaseError, match="does not name the package version"):
        release.check_tag(_checkout(tmp_path / "wrong"), "v1.2.4")
    with pytest.raises(release.ReleaseError, match="package versions differ"):
        release.check_tag(_checkout(tmp_path / "split", core="1.2.4"), f"v{VERSION}")
    stale = _checkout(tmp_path / "stale", changelog="# Changelog\n\n## 1.2.2\n\n- Old.\n")
    with pytest.raises(release.ReleaseError, match=f"no section for {VERSION}"):
        release.check_tag(stale, f"v{VERSION}")


def test_notes_carry_the_changelog_section_and_every_digest(tmp_path: Path) -> None:
    dist = _dist(tmp_path)
    packages = [release.select_package(dist, project) for project in release.PROJECTS]
    notes = release.release_notes(_checkout(tmp_path), packages)
    assert notes.startswith("- New.\n\n## Files\n")
    assert "Old." not in notes
    for name, data in {**_built(dist, "eosa-core"), **_built(dist, "eosa")}.items():
        assert f"| `{name}` | `{_sha(data)}` |" in notes
    assert f"https://pypi.org/project/eosa-core/{VERSION}/" in notes


def test_cli_plan_writes_the_step_output_and_previews_a_stop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    dist = _dist(tmp_path)
    output = tmp_path / "github-output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    registry = _registry({name: b"other" for name in _built(dist, "eosa")})
    monkeypatch.setattr(release, "fetch_url", registry.get)

    argv = ["plan", "--dist", str(dist), "--project", "eosa-core"]
    assert release.main(argv) == 0
    assert output.read_text() == "upload=true\n"
    assert release.main(["plan", "--dist", str(dist), "--project", "eosa"]) == 1
    assert "pypi_release: eosa-" in capsys.readouterr().err
    assert release.main(["plan", "--dist", str(dist), "--preview"]) == 0
    out = capsys.readouterr().out
    assert f"eosa-core {VERSION}: upload\n" in out
    assert f"eosa {VERSION}: stop (" in out
    # The strict eosa plan asked for a new version; the preview added nothing.
    assert output.read_text() == "upload=true\nnew_version=true\n"


def _facts(**results: str) -> release.RunFacts:
    environ = {
        "GITHUB_REPOSITORY": "owner/eosa",
        "GITHUB_REF_NAME": f"v{VERSION}",
        "GITHUB_SHA": "abc123",
        "GITHUB_RUN_ID": "42",
        "GITHUB_EVENT_NAME": "push",
        "RELEASE_URL": "https://github.com/owner/eosa/releases/tag/v1.2.3",
        **results,
    }
    return release.run_facts(environ)


def test_summary_names_the_tag_commit_run_and_expected_bytes(tmp_path: Path) -> None:
    text = release.identity(_facts())
    assert text.startswith(f"## eosa release v{VERSION}\n")
    assert "- Repository: `owner/eosa`" in text and "- Commit: `abc123`" in text
    assert "- Run: https://github.com/owner/eosa/actions/runs/42" in text
    dist = _dist(tmp_path)
    hashes = release.expected_hashes(
        release.select_package(dist, project) for project in release.PROJECTS
    )
    for name, data in {**_built(dist, "eosa-core"), **_built(dist, "eosa")}.items():
        assert f"| `{name}` | `{_sha(data)}` |" in hashes


def test_outcome_reports_uploads_skips_the_release_and_where_it_stopped() -> None:
    done = release.outcome(
        _facts(
            RESULT_BUILD="success",
            RESULT_PUBLISH="success",
            RESULT_PUBLISH_EOSA="success",
            RESULT_RELEASE="success",
            UPLOAD_PUBLISH="false",
            UPLOAD_PUBLISH_EOSA="true",
        )
    )
    assert "| eosa-core | skipped: already on PyPI with the same bytes;" in done
    assert "| eosa | published; PyPI SHA-256 matches the build |" in done
    assert "| GitHub Release | https://github.com/owner/eosa/releases/tag/v1.2.3 |" in done
    assert "Stopped" not in done

    stopped = release.outcome(
        _facts(RESULT_BUILD="success", RESULT_PUBLISH="success", RESULT_PUBLISH_EOSA="failure")
    )
    assert "| eosa | failure |" in stopped
    assert "| GitHub Release | not created |" in stopped
    assert stopped.rstrip().endswith(
        "Stopped at `publish-eosa` (failure). Re-run only the failed jobs within the 7-day "
        "artifact retention: `gh run rerun 42 --failed`"
    )

    dry = release.outcome(
        release.run_facts({"GITHUB_EVENT_NAME": "workflow_dispatch", "RESULT_BUILD": "success"})
    )
    assert dry == "## Result\n\nDry run: no approval, upload or Release.\n- build: success\n"


def test_outcome_after_an_early_build_failure_points_to_a_rerun_or_a_new_version() -> None:
    early = release.outcome(
        _facts(
            RESULT_BUILD="failure",
            RESULT_PUBLISH="skipped",
            RESULT_PUBLISH_EOSA="skipped",
            RESULT_RELEASE="skipped",
        )
    )
    assert "| build | failure |" in early
    assert "| eosa-core | not run |" in early and "| eosa | not run |" in early
    assert "| GitHub Release | not created |" in early
    assert early.rstrip().endswith("`gh run rerun 42 --failed`")
    # A wrong tag, a commit off main or other bytes on PyPI fail the same way every time.
    final = release.outcome(_facts(RESULT_BUILD="failure", NEW_VERSION_BUILD="true"))
    assert "gh run rerun" not in final
    assert final.rstrip().endswith(
        "Stopped at `build` (failure). A re-run would fail the same way: fix the cause "
        "through a PR and release a new version with a new tag."
    )


def test_verify_rejects_a_file_only_the_registry_has(tmp_path: Path) -> None:
    dist = _dist(tmp_path)
    core = release.select_package(dist, "eosa-core")
    extra = {**_built(dist, "eosa-core"), f"eosa_core-{VERSION}-py3-none-manylinux.whl": b"x"}
    with pytest.raises(
        release.ReleaseError, match="manylinux.whl is on the registry but"
    ) as caught:
        release.verify(core, _registry(extra).get)
    assert caught.value.new_version
    # Only missing after every attempt: possibly late, so a re-run may still pass.
    with pytest.raises(release.ReleaseError) as late:
        release.verify(core, _registry({}).get, attempts=1)
    assert not late.value.new_version


REPOSITORY = "owner/eosa"


def _provenance(
    name: str,
    data: bytes,
    *,
    repository: str = REPOSITORY,
    workflow: str = "publish.yml",
    environment: str = "pypi-eosa",
    statement: str | None = None,
) -> bytes:
    """A PyPI provenance object with one attestation of `name` with the sha256 of `data`."""
    if statement is None:
        subject = [{"name": name, "digest": {"sha256": _sha(data)}}]
        statement = base64.b64encode(
            json.dumps({"_type": "https://in-toto.io/Statement/v1", "subject": subject}).encode()
        ).decode()
    publisher = {
        "kind": "GitHub",
        "repository": repository,
        "workflow": workflow,
        "environment": environment,
        "claims": None,
    }
    attestation = {"version": 1, "envelope": {"statement": statement, "signature": "sig"}}
    bundle = {"publisher": publisher, "attestations": [attestation]}
    return json.dumps({"version": 1, "attestation_bundles": [bundle]}).encode()


def _attested(dist: Path, project: str, **publisher: str) -> dict[str, bytes | None]:
    package = release.select_package(dist, project)
    publisher.setdefault("environment", release.PUBLISH_ENVIRONMENTS[project])
    return {
        release.provenance_url(package, archive): _provenance(
            archive.name, archive.path.read_bytes(), **publisher
        )
        for archive in package.archives
    }


def _late(served: dict[str, bytes | None]) -> release.Fetch:
    """Answer 404 for the first request of each URL, then serve it."""
    late = set(served)

    def fetch(url: str) -> bytes | None:
        if url in late:
            late.discard(url)
            return None
        return served[url]

    return fetch


def test_attestation_check_waits_then_requires_this_workflow_and_the_built_bytes(
    tmp_path: Path,
) -> None:
    dist = _dist(tmp_path)
    for project in ("eosa-core", "eosa"):
        package = release.select_package(dist, project)
        served = _attested(dist, project)
        assert all(
            url.startswith(f"{release.PYPI_INTEGRITY}/{project}/{VERSION}/") for url in served
        )
        # The Integrity API answers 404 once, then serves each provenance.
        sleeps: list[float] = []
        release.verify_attestations(package, _late(served), REPOSITORY, sleep=sleeps.append)
        assert sleeps == [release.ATTESTATION_DELAY_SECONDS]

    app = release.select_package(dist, "eosa")
    wheel_url, sdist_url = (release.provenance_url(app, archive) for archive in app.archives)
    wheel, sdist = (archive.name for archive in app.archives)
    # No attestation after every attempt: the error asks for a re-run, not a new version.
    missing = _attested(dist, "eosa")
    del missing[sdist_url]
    sleeps = []
    with pytest.raises(release.ReleaseError, match=f"{sdist} has no attestation on PyPI") as late_:
        release.verify_attestations(app, missing.get, REPOSITORY, attempts=3, sleep=sleeps.append)
    assert not late_.value.new_version
    assert sleeps == [release.ATTESTATION_DELAY_SECONDS] * 2  # No wait after the last attempt.

    # An attestation from another repository, workflow or environment, of other bytes, or
    # without a readable statement does not count. PyPI never replaces it, so only a new
    # version fixes it.
    built = (dist / wheel).read_bytes()
    for provenance in (
        _provenance(wheel, built, repository="fork/eosa"),
        _provenance(wheel, built, workflow="other.yml"),
        _provenance(wheel, built, environment="pypi"),
        _provenance(wheel, b"other bytes"),
        _provenance(f"eosa-{VERSION}-py3-none-manylinux.whl", built),
        _provenance(wheel, built, statement="not base64 json"),
        _provenance(wheel, built, statement=base64.b64encode(b"[1]").decode()),
    ):
        served = {**_attested(dist, "eosa"), wheel_url: provenance}
        with pytest.raises(release.ReleaseError, match=f"{wheel} has no attestation from") as bad:
            release.verify_attestations(app, served.get, REPOSITORY, attempts=1)
        assert bad.value.new_version


def test_cli_checks_attestations_of_all_four_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    dist = _dist(tmp_path)
    output = tmp_path / "github-output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    served = {**_attested(dist, "eosa-core"), **_attested(dist, "eosa")}
    monkeypatch.setattr(release, "fetch_url", served.get)
    args = ["attestations", "--dist", str(dist), "--repository", REPOSITORY]
    assert release.main(args) == 0
    assert capsys.readouterr().out.splitlines() == [
        f"eosa-core {VERSION}: every file has a PyPI attestation",
        f"eosa {VERSION}: every file has a PyPI attestation",
    ]
    other = {**served, **_attested(dist, "eosa", repository="fork/eosa")}
    monkeypatch.setattr(release, "fetch_url", other.get)
    assert release.main(args) == 1
    assert output.read_text() == "new_version=true\n"


def test_attestation_check_reads_every_bundle(tmp_path: Path) -> None:
    dist = _dist(tmp_path)
    app = release.select_package(dist, "eosa")
    wheel = app.archives[0]
    # A bundle from another publisher comes first; the second bundle attests the file.
    other = json.loads(_provenance(wheel.name, wheel.path.read_bytes(), workflow="other.yml"))
    good = json.loads(_provenance(wheel.name, wheel.path.read_bytes()))
    bundles = other["attestation_bundles"] + good["attestation_bundles"]
    document = json.dumps({"version": 1, "attestation_bundles": bundles}).encode()
    assert release.attestation_problem(document, app, wheel, REPOSITORY) is None


def test_cli_reports_an_unreadable_provenance_or_an_outage_without_a_traceback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    dist = _dist(tmp_path)
    output = tmp_path / "github-output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    app = release.select_package(dist, "eosa")
    wheel_url = release.provenance_url(app, app.archives[0])
    args = ["attestations", "--dist", str(dist), "--project", "eosa", "--repository", REPOSITORY]
    # An HTML error page with status 200, or JSON that is not a provenance object.
    for body in (b"<html>Service Unavailable</html>", b"[1]", b'{"attestation_bundles": [1]}'):
        served = {**_attested(dist, "eosa"), wheel_url: body}
        monkeypatch.setattr(release, "fetch_url", served.get)
        assert release.main(args) == 1
        error = capsys.readouterr().err
        assert f"{app.archives[0].name}: PyPI returned a provenance that is not readable" in error
        assert "Traceback" not in error
    # A 5xx or a timeout from the Integrity API stops the job the same way.
    failures: list[Exception] = [
        urllib.error.HTTPError(wheel_url, 503, "unavailable", Message(), None),
        urllib.error.URLError(TimeoutError("timed out")),
    ]

    def urlopen(*args: object, **kwargs: object) -> object:
        raise failures.pop(0)

    monkeypatch.undo()  # Back to the real fetch_url, which calls urlopen.
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.setattr(release.urllib.request, "urlopen", urlopen)
    for expected in ("HTTP Error 503", "timed out"):
        assert release.main(args) == 1
        error = capsys.readouterr().err
        assert "pypi_release: cannot read" in error and expected in error
    # A re-run can read the provenance again, so none of these asks for a new version.
    assert not output.exists()


def test_cli_reports_registry_outages_without_a_traceback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    dist = _dist(tmp_path)
    output = tmp_path / "github-output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    failures: list[Exception] = [
        urllib.error.HTTPError("https://pypi.example/json", 503, "unavailable", Message(), None),
        urllib.error.URLError("no route to host"),
    ]

    def urlopen(*args: object, **kwargs: object) -> object:
        raise failures.pop(0)

    monkeypatch.setattr(release.urllib.request, "urlopen", urlopen)
    for expected in ("HTTP Error 503", "no route to host"):
        assert release.main(["verify", "--dist", str(dist), "--project", "eosa"]) == 1
        assert expected in capsys.readouterr().err
    # An outage is worth a re-run, so it never asks for a new version.
    assert not output.exists()


def test_cli_marks_a_registry_mismatch_as_needing_a_new_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dist = _dist(tmp_path)
    output = tmp_path / "github-output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    other = _registry({name: b"other" for name in _built(dist, "eosa")})
    monkeypatch.setattr(release, "fetch_url", other.get)
    assert release.main(["plan", "--dist", str(dist), "--project", "eosa"]) == 1
    assert output.read_text() == "new_version=true\n"


def test_only_finished_assets_of_the_tag_release_are_downloaded() -> None:
    tag = f"v{VERSION}"
    assets = [
        {"id": 100, "name": CORE_WHEEL, "state": "uploaded", "digest": None},
        {"id": 101, "name": CORE_SDIST, "state": "open", "digest": None},
    ]
    other = {"id": 8, "tag_name": "v1.2.2", "assets": [{"id": 200, "state": "uploaded"}]}
    pages = json.dumps([[{"id": 7, "tag_name": tag, "assets": assets}, other]]).encode()
    assert release.release_downloads(pages, tag) == [100]
    assert release.release_downloads(json.dumps([[]]).encode(), tag) == []


def test_cli_lists_what_a_maintainer_must_check_in_the_summary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dist = _dist(tmp_path)
    output, summary = tmp_path / "github-output", tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    unfinished: list[dict[str, object]] = [
        {"id": 101, "name": CORE_SDIST, "state": "open", "digest": None}
    ]
    releases = tmp_path / "releases.json"
    releases.write_text(json.dumps([[_release(f"v{VERSION}", unfinished)]]))
    argv = ["release-plan", "--dist", str(dist), "--tag", f"v{VERSION}"]
    argv += ["--releases", str(releases), "--assets-dir", str(tmp_path)]
    assert release.main(argv) == 1
    assert output.read_text() == "check=true\n"
    assert summary.read_text() == (
        f"### What to check\n\nRelease v{VERSION} needs a maintainer's check; nothing was "
        f"deleted:\n- {CORE_SDIST}: upload never finished on the published Release\n"
    )
    stopped = release.outcome(
        _facts(
            RESULT_BUILD="success",
            RESULT_PUBLISH="success",
            RESULT_PUBLISH_EOSA="success",
            RESULT_RELEASE="failure",
            CHECK_RELEASE="true",
        )
    )
    assert stopped.rstrip().endswith(
        "Stopped at `release` (failure). Nothing was deleted: a maintainer must check the "
        "Release assets listed in that job's summary, then re-run only the failed jobs "
        "within the 7-day artifact retention: `gh run rerun 42 --failed`"
    )
    after_deleting = release.outcome(
        _facts(RESULT_RELEASE="failure", CHECK_RELEASE="true", DELETED_RELEASE="2")
    )
    assert (
        "This run deleted 2 unfinished draft upload(s), named in that job's summary, and "
        "nothing else: a maintainer must check" in after_deleting
    )


def test_unknown_or_missing_asset_states_stop_without_deleting(tmp_path: Path) -> None:
    tag = f"v{VERSION}"
    for state in (None, "Uploaded", "deleted"):
        odd = _asset(101, CORE_SDIST, None, state="open", digest=None)
        odd["state"] = state
        _stops_without_deleting(
            tmp_path, _release(tag, [odd], draft=True), f"unknown asset state {state!r}"
        )
    missing = _asset(101, CORE_SDIST, None, state="open", digest=None)
    del missing["state"]
    _stops_without_deleting(
        tmp_path, _release(tag, [missing], draft=True), "unknown asset state None"
    )
    # Both documented unfinished states are deleted on a draft.
    for state in ("open", "starter"):
        unfinished = _asset(101, CORE_SDIST, None, state=state, digest=None)
        plan = _plan_release(tmp_path, _release(tag, [unfinished], draft=True))
        assert plan.delete == ((101, CORE_SDIST),)
    # Only a boolean `true` marks a draft; anything else is treated as published.
    unfinished = _asset(101, CORE_SDIST, None, state="open", digest=None)
    _stops_without_deleting(
        tmp_path, _release(tag, [unfinished], draft="true"), "upload never finished"
    )


def test_published_release_keeps_matching_bytes_and_stops_on_others(tmp_path: Path) -> None:
    tag = f"v{VERSION}"
    same = _plan_release(tmp_path, _release(tag, [_asset(100, CORE_WHEEL, b"eosa_core wheel")]))
    assert same.delete == () and CORE_WHEEL not in same.upload
    other = _release(tag, [_asset(100, CORE_WHEEL, b"other", digest=None)])
    _stops_without_deleting(tmp_path, other, f"{CORE_WHEEL} is on the release with sha256")


def test_a_stop_after_deleting_names_what_this_run_deleted(tmp_path: Path) -> None:
    dist = tmp_path / "dist" if (tmp_path / "dist").exists() else _dist(tmp_path)
    packages = [release.select_package(dist, project) for project in release.PROJECTS]
    entry = {**_release(f"v{VERSION}", []), "draft": True}
    entry["assets"] = [{"id": 102, "name": CORE_SDIST, "state": "uploaded", "digest": None}]
    pages = json.dumps([[entry]]).encode()
    (tmp_path / "102").write_bytes(b"other")
    with pytest.raises(release.ReleaseError) as caught:
        release.release_plan(packages, pages, f"v{VERSION}", tmp_path, ((101, CORE_SDIST),))
    assert caught.value.check_by_hand
    assert str(caught.value).startswith(
        f"Release v{VERSION} needs a maintainer's check; this run deleted only unfinished "
        f"uploads from the draft ({CORE_SDIST} (id 101)):\n- {CORE_SDIST} is on the release"
    )
    assert "nothing was deleted" not in str(caught.value)
