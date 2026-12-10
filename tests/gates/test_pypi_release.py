"""A release uploads, skips or stops by comparing PyPI's bytes with the built archives."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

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


def test_release_assets_lists_missing_files_and_rejects_others(tmp_path: Path) -> None:
    dist = _dist(tmp_path)
    packages = [release.select_package(dist, project) for project in release.PROJECTS]

    def document(assets: dict[str, str | None]) -> bytes:
        entries = [{"name": name, "digest": digest} for name, digest in assets.items()]
        return json.dumps({"assets": entries}).encode()

    core_wheel = f"eosa_core-{VERSION}-py3-none-any.whl"
    digest = f"sha256:{_sha(b'eosa_core wheel')}"
    missing = release.missing_release_assets(packages, document({core_wheel: digest}))
    assert missing == sorted(
        [
            f"eosa_core-{VERSION}.tar.gz",
            f"eosa-{VERSION}-py3-none-any.whl",
            f"eosa-{VERSION}.tar.gz",
        ]
    )
    with pytest.raises(release.ReleaseError, match="on the release with sha256 0"):
        release.missing_release_assets(packages, document({core_wheel: "sha256:0"}))
    with pytest.raises(release.ReleaseError, match="notes.txt is on the release but was not"):
        release.missing_release_assets(packages, document({"notes.txt": "sha256:0"}))
    with pytest.raises(release.ReleaseError, match="no sha256 digest"):
        release.missing_release_assets(packages, document({core_wheel: None}))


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
    assert output.read_text() == "upload=true\n"  # Only a single-package plan sets it.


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


def test_handoff_names_the_tag_commit_run_and_expected_bytes(tmp_path: Path) -> None:
    dist = _dist(tmp_path)
    packages = [release.select_package(dist, project) for project in release.PROJECTS]
    text = release.handoff(packages, _facts())
    assert text.startswith(f"## eosa release v{VERSION}\n")
    assert "- Repository: `owner/eosa`" in text and "- Commit: `abc123`" in text
    assert "- Run: https://github.com/owner/eosa/actions/runs/42" in text
    for name, data in {**_built(dist, "eosa-core"), **_built(dist, "eosa")}.items():
        assert f"| `{name}` | `{_sha(data)}` |" in text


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
