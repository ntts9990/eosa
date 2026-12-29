"""Every tagged release publishes the lockstep core, then the app, then the GitHub Release."""

import json
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any, cast

import yaml

ROOT = Path(__file__).parents[2]


def _workflow(name: str) -> dict[str, Any]:
    # BaseLoader preserves GitHub's `on` key rather than YAML 1.1 Boolean coercion.
    return cast(
        dict[str, Any],
        yaml.load((ROOT / ".github/workflows" / name).read_text(), Loader=yaml.BaseLoader),
    )


RELEASE_ONLY = "github.event_name == 'push' && startsWith(github.ref, 'refs/tags/v')"
SCRIPT = "uv run --no-project --python 3.12 python scripts/pypi_release.py"


def test_release_publishes_core_then_app_after_full_checks() -> None:
    workflow = _workflow("publish.yml")
    # A pushed v* tag releases; a manual run has no inputs and is only a dry run.
    assert workflow["on"] == {"push": {"tags": ["v*"]}, "workflow_dispatch": ""}
    build = workflow["jobs"]["build"]
    steps = cast(list[dict[str, Any]], build["steps"])
    assert not any("--registry-core" in step.get("run", "") for step in steps)
    smoke_run = "scripts/smoke_wheels.py --dist dist"
    smoke = next(step for step in steps if step.get("run", "").endswith(smoke_run))
    upload = next(
        step for step in steps if step.get("uses", "").startswith("actions/upload-artifact@")
    )
    assert steps.index(smoke) < steps.index(upload)
    # Only the tag checks are conditional, and they run only for a release.
    conditional = [step["name"] for step in steps if "if" in step]
    assert conditional == [
        "Require a tag on main",
        "Require the tag to name the package version and its changelog",
    ]
    assert all(step["if"] == "github.event_name == 'push'" for step in steps if "if" in step)
    preflight = next(
        i for i, s in enumerate(steps) if "preflight.py --mode full" in s.get("run", "")
    )
    assert all(steps.index(step) < preflight for step in steps if "if" in step)
    # The registry check runs before any approval and only previews on a dry run.
    (registry,) = [step for step in steps if f"{SCRIPT} plan --dist dist" in step.get("run", "")]
    assert registry["env"] == {"DRY_RUN": "${{ github.event_name != 'push' }}"}
    assert steps.index(smoke) < steps.index(registry) < steps.index(upload)
    (candidate,) = [
        step
        for step in steps
        if "goppi_release_pin.py check --mode candidate-record" in step.get("run", "")
    ]
    (contract,) = [
        step
        for step in steps
        if "goppi_release_pin.py check --mode exchange-contract" in step.get("run", "")
    ]
    assert (
        steps.index(smoke) < steps.index(candidate) < steps.index(contract) < steps.index(registry)
    )
    assert "new_version=true" in candidate["run"]
    assert "new_version=true" in contract["run"]
    assert "steps.goppi-contract.outputs.new_version" in build["outputs"]["new_version"]
    assert all(
        "continue-on-error" not in step and "always()" not in step.get("if", "") for step in steps
    )
    assert "permissions" not in build  # The build never receives OIDC or write access.


def test_release_jobs_run_only_for_a_tag_in_order() -> None:
    jobs = _workflow("publish.yml")["jobs"]
    assert set(jobs) == {"build", "publish", "publish-eosa", "release", "report"}
    # PyPI binds one trusted publisher (repository + workflow + environment) to one project.
    core, app, release = jobs["publish"], jobs["publish-eosa"], jobs["release"]
    assert core["needs"] == "build"
    assert app["needs"] == "publish"  # A core failure blocks the app.
    assert release["needs"] == "publish-eosa"  # The Release waits for both packages.
    assert core["environment"] == "pypi"
    assert app["environment"] == "pypi-eosa"
    assert "environment" not in release
    assert core["permissions"] == {"contents": "read", "id-token": "write"}
    assert app["permissions"] == {"contents": "read", "id-token": "write"}
    assert release["permissions"] == {"contents": "write"}
    for job in (core, app, release):
        assert job["if"] == RELEASE_ONLY
        assert "continue-on-error" not in job
        download = next(
            step
            for step in job["steps"]
            if step.get("uses", "").startswith("actions/download-artifact@")
        )
        assert download["with"]["name"] == "pypi-distributions"
    for job, project, dist_name in ((core, "eosa-core", "eosa_core"), (app, "eosa", "eosa")):
        job_steps = cast(list[dict[str, Any]], job["steps"])
        plan, publication, verify = job_steps[-3:]
        assert plan["id"] == "plan"
        assert plan["run"] == f"{SCRIPT} plan --dist dist --project {project}"
        assert publication["if"] == "steps.plan.outputs.upload == 'true'"
        assert "continue-on-error" not in publication
        assert publication["env"] == {"DIST_NAME": dist_name}
        run = publication["run"]
        assert "shopt -s nullglob" in run
        assert 'test "${#wheels[@]}" -eq 1' in run and 'test "${#sdists[@]}" -eq 1' in run
        assert "--trusted-publishing always" in run
        assert "--check-url https://pypi.org/simple/" in run
        # Skipped or uploaded, the job passes only when PyPI serves the built bytes.
        assert "if" not in verify
        assert verify["run"] == f"{SCRIPT} verify --dist dist --project {project}"
    verify_all, _, _, publication = cast(list[dict[str, Any]], release["steps"])[-4:]
    assert verify_all["run"] == f"{SCRIPT} verify --dist dist"
    assert "if" not in publication
    assert "release-plan --dist dist" in publication["run"]
    # Each job hands its result to the closing report, which runs after any outcome.
    assert (
        core["outputs"]
        == app["outputs"]
        == {
            "upload": "${{ steps.plan.outputs.upload }}",
            "new_version": (
                "${{ steps.plan.outputs.new_version || steps.verify.outputs.new_version }}"
            ),
        }
    )
    assert release["outputs"] == {
        "url": "${{ steps.release.outputs.url }}",
        "new_version": (
            "${{ steps.verify.outputs.new_version || steps.attestations.outputs.new_version"
            " || steps.goppi.outputs.new_version }}"
        ),
        "check": "${{ steps.release.outputs.check }}",
        "deleted": "${{ steps.release.outputs.deleted }}",
    }
    report = jobs["report"]
    assert report["needs"] == ["build", "publish", "publish-eosa", "release"]
    assert report["if"] == "always()"
    assert "permissions" not in report and "environment" not in report
    (summary,) = [step for step in report["steps"] if "run" in step]
    assert summary["run"] == f'{SCRIPT} outcome >> "$GITHUB_STEP_SUMMARY"'
    for job in report["needs"]:
        suffix = job.upper().replace("-", "_")
        assert summary["env"][f"RESULT_{suffix}"] == f"${{{{ needs.{job}.result }}}}"
        # A failure a re-run would repeat reaches the report as the job's new_version output.
        assert (
            summary["env"][f"NEW_VERSION_{suffix}"] == f"${{{{ needs.{job}.outputs.new_version }}}}"
        )
        assert "new_version" in jobs[job]["outputs"]
    # Release assets a maintainer must check reach the report as the release job's output.
    assert summary["env"]["CHECK_RELEASE"] == "${{ needs.release.outputs.check }}"
    assert summary["env"]["DELETED_RELEASE"] == "${{ needs.release.outputs.deleted }}"


def test_publish_jobs_upload_each_file_with_its_attestation() -> None:
    jobs = _workflow("publish.yml")["jobs"]
    # The Release waits for an attestation from this workflow on each of the four files,
    # after PyPI serves the built bytes.
    verify_all, attestations = cast(list[dict[str, Any]], jobs["release"]["steps"])[-4:-2]
    assert verify_all["id"] == "verify"
    assert attestations["id"] == "attestations"
    assert attestations["run"] == (
        f'{SCRIPT} attestations --dist dist --repository "$GITHUB_REPOSITORY"'
    )
    assert "if" not in attestations and "continue-on-error" not in attestations
    for job, dist_name in (("publish", "eosa_core"), ("publish-eosa", "eosa")):
        job_steps = cast(list[dict[str, Any]], jobs[job]["steps"])
        plan, publication, _ = job_steps[-3:]
        # Each job signs its own two files with its OIDC identity before any uv is set up:
        # the action brings its own uv, and the pinned uv 0.14.0 uploads the result.
        (attest,) = [
            step
            for step in job_steps
            if step.get("uses", "").startswith("astral-sh/attest-action@")
        ]
        setup_uv = next(
            step for step in job_steps if step.get("uses", "").startswith("astral-sh/setup-uv@")
        )
        assert job_steps.index(attest) < job_steps.index(setup_uv) < job_steps.index(plan)
        # Pinned to a full commit SHA, never to a tag that can move.
        assert re.fullmatch(r"astral-sh/attest-action@[0-9a-f]{40}", attest["uses"])
        assert attest["with"] == {
            "paths": f"dist/{dist_name}-*-py3-none-any.whl dist/{dist_name}-*.tar.gz"
        }
        assert "if" not in attest and "continue-on-error" not in attest
        # Every file uploads with its attestation, which uv matches by its file name.
        run = publication["run"]
        assert 'test -f "${wheels[0]}.publish.attestation"' in run
        assert 'test -f "${sdists[0]}.publish.attestation"' in run
        assert " ".join(run.split()).endswith(
            '"${wheels[0]}" "${wheels[0]}.publish.attestation" \\ '
            '"${sdists[0]}" "${sdists[0]}.publish.attestation"'
        )


def test_release_step_names_the_draft_by_its_id() -> None:
    (step,) = [
        step
        for step in _workflow("publish.yml")["jobs"]["release"]["steps"]
        if step.get("id") == "release"
    ]
    run = step["run"]
    # The draft is created by the REST API, after the tag is required to exist, and every
    # later call names it by the id in that response instead of looking it up by tag.
    assert '"repos/$GITHUB_REPOSITORY/git/ref/tags/$RELEASE_TAG"' in run
    assert 'gh api -X POST "repos/$GITHUB_REPOSITORY/releases" --input - --jq .id' in run
    assert "gh release " not in run


def test_goppi_pin_check_precedes_github_release() -> None:
    release = _workflow("publish.yml")["jobs"]["release"]
    attestations, verify_goppi, publication = cast(list[dict[str, Any]], release["steps"])[-3:]
    assert attestations["id"] == "attestations"
    assert "scripts/goppi_release_pin.py check --mode published" in verify_goppi["run"]
    assert 'if test "$status" -eq 1; then echo "new_version=true"' in verify_goppi["run"]
    assert "if" not in verify_goppi
    assert publication["id"] == "release"


def test_build_summary_starts_with_where_the_run_came_from() -> None:
    steps = cast(list[dict[str, Any]], _workflow("publish.yml")["jobs"]["build"]["steps"])
    summaries = [step for step in steps if "GITHUB_STEP_SUMMARY" in step.get("run", "")]
    # Written right after checkout, before anything that can fail, without the hashes.
    assert steps.index(summaries[0]) == 1
    assert summaries[0]["run"] == (
        'python3 scripts/pypi_release.py identity >> "$GITHUB_STEP_SUMMARY"'
    )
    build = next(step for step in steps if step.get("run", "").startswith("uv build"))
    hashes = steps[steps.index(build) + 1]
    assert hashes["run"] == f'{SCRIPT} hashes --dist dist >> "$GITHUB_STEP_SUMMARY"'


def test_every_run_step_fails_on_any_failing_command_in_a_pipe() -> None:
    workflow = _workflow("publish.yml")
    # GitHub's implicit shell is `bash -e {0}`; an explicit `bash` adds `-o pipefail`.
    assert workflow["defaults"] == {"run": {"shell": "bash"}}
    piped = 0
    for job in workflow["jobs"].values():
        assert "defaults" not in job
        for step in cast(list[dict[str, Any]], job["steps"]):
            assert step.get("shell", "bash") == "bash"
            piped += " | " in step.get("run", "")
    assert piped  # The registry check and release notes pipe into `tee`.


def test_runs_wait_per_tag_instead_of_cancelling_each_other() -> None:
    concurrency = _workflow("publish.yml")["concurrency"]
    assert concurrency["cancel-in-progress"] == "false"
    assert concurrency["group"].endswith("-${{ github.ref }}")


def test_release_jobs_select_only_their_own_package(tmp_path: Path) -> None:
    jobs = _workflow("publish.yml")["jobs"]
    dist = tmp_path / "dist"
    dist.mkdir()
    for name in ("eosa_core", "eosa"):
        for archive in (f"{name}-1.2.3-py3-none-any.whl", f"{name}-1.2.3.tar.gz"):
            (dist / archive).touch()
            (dist / f"{archive}.publish.attestation").touch()

    def selected(job: str) -> subprocess.CompletedProcess[str]:
        (step,) = [step for step in jobs[job]["steps"] if "uv publish" in step.get("run", "")]
        script = step["run"].replace("uv publish", "echo")
        return subprocess.run(
            ["bash", "-e", "-c", script],
            cwd=tmp_path,
            env={"PATH": os.environ["PATH"], **step["env"]},
            capture_output=True,
            text=True,
            check=False,
        )

    for job, name in (("publish", "eosa_core"), ("publish-eosa", "eosa")):
        result = selected(job)
        assert result.returncode == 0, result.stderr
        assert result.stdout.split()[-4:] == [
            f"dist/{name}-1.2.3-py3-none-any.whl",
            f"dist/{name}-1.2.3-py3-none-any.whl.publish.attestation",
            f"dist/{name}-1.2.3.tar.gz",
            f"dist/{name}-1.2.3.tar.gz.publish.attestation",
        ]
    # A file without its attestation uploads nothing.
    (dist / "eosa-1.2.3.tar.gz.publish.attestation").unlink()
    assert selected("publish").returncode == 0
    assert selected("publish-eosa").returncode != 0
    (dist / "eosa-1.2.3.tar.gz.publish.attestation").touch()
    (dist / "eosa-1.2.4.tar.gz").touch()
    assert selected("publish").returncode == 0
    assert selected("publish-eosa").returncode != 0  # Two app sdists: upload nothing.
    (dist / "eosa-1.2.3.tar.gz").unlink()
    assert selected("publish").returncode == 0
    assert selected("publish-eosa").returncode != 0  # Wheel 1.2.3 with sdist 1.2.4 fails.
    for path in dist.iterdir():
        path.unlink()
    assert selected("publish").returncode != 0  # Nothing to upload fails.
    assert selected("publish-eosa").returncode != 0


def test_workflows_pin_the_uv_release_that_matches_the_build_backend() -> None:
    for project in ("pyproject.toml", "packages/eosa-core/pyproject.toml"):
        requires = tomllib.loads((ROOT / project).read_text())["build-system"]["requires"]
        assert requires == ["uv_build==0.14.0"]
    for name in ("ci.yml", "publish.yml"):
        for job in _workflow(name)["jobs"].values():
            for step in cast(list[dict[str, Any]], job["steps"]):
                if step.get("uses", "").startswith("astral-sh/setup-uv@"):
                    assert step["with"]["version"] == "0.14.0"


def test_publish_validation_checks_sdist_pax_format() -> None:
    steps = cast(list[dict[str, Any]], _workflow("publish.yml")["jobs"]["build"]["steps"])
    (validate,) = [
        step for step in steps if step.get("name") == "Validate the exact distributions to publish"
    ]
    run = validate["run"]
    assert "check_sdist_pax" in run
    assert 'if path.name.endswith(".tar.gz"):' in run
    assert "check_sdist_pax(path)" in run


def test_app_requires_the_core_of_its_own_version() -> None:
    app = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    core = tomllib.loads((ROOT / "packages/eosa-core/pyproject.toml").read_text())["project"]
    assert core["version"] == app["version"]
    major, minor, patch = (int(part) for part in app["version"].split("."))
    assert f"eosa-core>={app['version']},<{major}.{minor}.{patch + 1}" in app["dependencies"]


# Stands in for `gh` in the release step: a repository's releases kept in a JSON file.
# It answers only the calls the step makes by release id; a lookup by tag name, such as
# `gh release upload <tag>`, is an unknown command here and fails.
FAKE_GH = r"""
import hashlib, json, os, re, sys, urllib.parse
from pathlib import Path

state_path = Path(os.environ["FAKE_GH_STATE"])
state = json.loads(state_path.read_text())
args = sys.argv[1:]
releases = state["releases"]
REPO = "repos/owner/eosa"
UPLOADS = "https://uploads.example/" + REPO


def finish(code):
    state_path.write_text(json.dumps(state))
    sys.exit(code)


def by_id(release_id):
    found = [entry for entry in releases if str(entry["id"]) == release_id]
    if not found:
        print("gh: Not Found (HTTP 404)", file=sys.stderr)
        finish(1)
    return found[0]


def new_id():
    state["next_id"] += 1
    return state["next_id"]


def asset_id():
    return int(args[3].rsplit("/", 1)[1])


code = 0
if args[:2] == ["api", "-X"]:
    state["writes"] += 1  # POST, DELETE and PATCH: every call that changes a Release.
release_path = re.fullmatch(REPO + "/releases/([^/]+)", args[3] if len(args) > 3 else "")
if args[:3] == ["api", "--paginate", "--slurp"]:
    # GitHub's list of releases can omit a just-created draft for a moment.
    state["lists"] += 1
    hidden = state["list_lag"] > 0 or state["lists"] in state["hidden_lists"]
    state["list_lag"] = max(state["list_lag"] - 1, 0)
    print(json.dumps([[entry for entry in releases if not (hidden and entry.get("new"))]]))
elif args[:3] == ["api", "-H", "Accept: application/octet-stream"]:
    found = [a for entry in releases for a in entry["assets"] if a["id"] == asset_id()]
    flaky = state["flaky"].get(str(asset_id()), 0)
    if flaky:
        state["flaky"][str(asset_id())] = flaky - 1
        code = 1
    elif asset_id() in state["unreadable"] or not found:
        code = 1
    else:
        sys.stdout.buffer.write(bytes.fromhex(found[0]["data"]))
elif len(args) == 4 and args[0] == "api" and args[2] == "--jq":
    entry = by_id(re.fullmatch(REPO + "/releases/([^/]+)", args[1]).group(1))
    if args[3] == ".draft":
        # A maintainer may publish the draft between the listing and a deletion.
        print(json.dumps(entry["draft"] and not state["published_on_read"]))
    elif args[3] == r'"\(.draft) \(.upload_url | split("{")[0])"':
        print(f"{json.dumps(entry['draft'])} {UPLOADS}/releases/{entry['id']}/assets")
    else:
        assert args[3] == r'"\(.draft) \(.html_url)"', args[3]
        print(f"{json.dumps(entry['draft'])} https://github.example/releases/{entry['tag_name']}")
elif args[:2] == ["api", REPO + "/git/ref/tags/" + os.environ["RELEASE_TAG"]]:
    assert args[2:] == ["--silent"]
    if state["missing_tag"]:
        print("gh: Not Found (HTTP 404)", file=sys.stderr)
        code = 1
elif args == ["api", "-X", "POST", REPO + "/releases", "--input", "-", "--jq", ".id"]:
    body = json.load(sys.stdin)
    state["created"].append(body)
    entry = {"id": new_id(), "tag_name": body["tag_name"], "assets": [], "new": True}
    entry.update(draft=body["draft"], prerelease=body["prerelease"])
    releases.append(entry)
    print(state["create_id"] if state["create_id"] is not None else entry["id"])
elif args[:3] == ["api", "-X", "POST"] and args[3].startswith(UPLOADS):
    target, query = re.fullmatch(UPLOADS + r"/releases/(\d+)/assets\?name=(.+)", args[3]).groups()
    name = urllib.parse.unquote(query)
    assert query == urllib.parse.quote(name, safe="")
    headers = ["-H", "Content-Type: application/octet-stream"]
    assert args[4:] == [*headers, "--input", f"dist/{name}", "--silent"]
    entry = by_id(target)
    data = b"corrupt" if state["corrupt_uploads"] else Path(f"dist/{name}").read_bytes()
    asset = {"id": new_id(), "name": name, "state": "uploaded", "data": data.hex()}
    if state["corrupt_uploads"]:
        asset["digest"] = None
    elif state["fail_uploads"]:
        state["fail_uploads"] -= 1
        asset.update(state="open", digest=None)
        code = 1
    else:
        asset["digest"] = "sha256:" + hashlib.sha256(data).hexdigest()
    entry["assets"].append(asset)
    # A maintainer may publish the draft while the step is still uploading.
    state["uploads"] += 1
    if state["uploads"] == state["publish_after_uploads"]:
        entry["draft"] = False
elif args[:3] == ["api", "-X", "DELETE"]:
    state["deleted"].append(asset_id())
    for entry in releases:
        entry["assets"] = [item for item in entry["assets"] if item["id"] != asset_id()]
elif args[:3] == ["api", "-X", "PATCH"] and release_path:
    entry = by_id(release_path.group(1))
    assert args[4:10] == ["-F", "draft=false", "-F", "prerelease=false", "-f", args[9]]
    entry["draft"] = False
    state["make_latest"] = args[9].split("=", 1)[1]
    state["patched"].append(entry["id"])
    print(f"https://github.example/releases/{entry['tag_name']}")
else:
    code = 2
finish(code)
"""
# Stands in for `uv run --no-project --python 3.12 python ...`.
FAKE_UV = """
import os, sys
args = sys.argv[1:]
os.execv(sys.executable, [sys.executable, *args[args.index("python") + 1:]])
"""


class _ReleaseStep:
    """Runs the workflow's Release step against the fake `gh`, one run per call."""

    def __init__(self, tmp_path: Path) -> None:
        jobs = _workflow("publish.yml")["jobs"]
        (step,) = [step for step in jobs["release"]["steps"] if step.get("id") == "release"]
        self.script = cast(str, step["run"])
        version = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
        self.tag = f"v{version}"
        self.root = tmp_path
        self.work = tmp_path / "work"
        (self.work / "dist").mkdir(parents=True)
        (self.work / "scripts").symlink_to(ROOT / "scripts")
        self.built: dict[str, bytes] = {}
        for name in ("eosa_core", "eosa"):
            for suffix, label in (("-py3-none-any.whl", "w"), (".tar.gz", "s")):
                data = f"{name} {label}".encode()
                (self.work / "dist" / f"{name}-{version}{suffix}").write_bytes(data)
                self.built[f"{name}-{version}{suffix}"] = data
        self.bin = tmp_path / "bin"
        self.bin.mkdir()
        for name, body in (("gh", FAKE_GH), ("uv", FAKE_UV)):
            (self.bin / name).write_text(f"#!{sys.executable}\n{body}")
            (self.bin / name).chmod(0o755)
        self.state_path = tmp_path / "state.json"
        (tmp_path / "runner-temp").mkdir()

    def asset(
        self, asset_id: int, name: str, data: bytes, *, state: str = "uploaded"
    ) -> dict[str, Any]:
        """A finished asset that GitHub lists without a digest, holding `data`."""
        return {"id": asset_id, "name": name, "state": state, "digest": None, "data": data.hex()}

    def release(self, assets: list[dict[str, Any]], *, draft: bool) -> dict[str, Any]:
        return {
            "id": 7,
            "tag_name": self.tag,
            "draft": draft,
            "prerelease": False,
            "assets": assets,
        }

    def run(
        self,
        releases: list[Any] | None = None,
        fail_uploads: int = 0,
        unreadable: tuple[int, ...] = (),
        **faults: Any,
    ) -> int:
        saved: dict[str, Any] = (
            json.loads(self.state_path.read_text()) if self.state_path.exists() else {}
        )
        saved.update(fail_uploads=fail_uploads, unreadable=list(unreadable), deleted=[])
        saved.update(flaky={}, corrupt_uploads=False, published_on_read=False, list_lag=0)
        saved.update(missing_tag=False, created=[], patched=[], create_id=None)
        saved.update(lists=0, hidden_lists=[], writes=0, uploads=0, publish_after_uploads=0)
        saved.update(faults)
        saved.setdefault("next_id", 100)  # Above the ids the tests give their own assets.
        saved["releases"] = releases if releases is not None else saved.get("releases", [])
        self.state_path.write_text(json.dumps(saved))
        for name in ("output", "summary"):
            (self.root / name).unlink(missing_ok=True)
        env = {
            "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
            "FAKE_GH_STATE": str(self.state_path),
            "RELEASE_TAG": self.tag,
            "GITHUB_REPOSITORY": "owner/eosa",
            "RUNNER_TEMP": str(self.root / "runner-temp"),
            "GITHUB_OUTPUT": str(self.root / "output"),
            "GITHUB_STEP_SUMMARY": str(self.root / "summary"),
            "DOWNLOAD_RETRY_SECONDS": "0",
            "LIST_RETRY_SECONDS": "0",
        }
        result = subprocess.run(
            ["bash", "-eo", "pipefail", "-c", self.script],
            cwd=self.work,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.stderr = result.stderr
        return result.returncode

    def state(self) -> dict[str, Any]:
        return cast(dict[str, Any], json.loads(self.state_path.read_text()))

    def text(self, name: str) -> str:
        path = self.root / name
        return path.read_text() if path.exists() else ""


def test_release_step_creates_resumes_and_keeps_the_newest_release_latest(
    tmp_path: Path,
) -> None:
    step = _ReleaseStep(tmp_path)
    # An upload fails partway: the run fails and leaves a draft with an unfinished asset.
    assert step.run(releases=[], fail_uploads=1) != 0
    (created,) = step.state()["created"]
    assert created["tag_name"] == step.tag and created["name"] == f"eosa {step.tag[1:]}"
    assert created["draft"] is True and created["prerelease"] is False
    assert created["body"] == step.text("runner-temp/notes.md")
    assert "PyPI: [eosa]" in created["body"]
    (draft,) = step.state()["releases"]
    assert draft["draft"] and [asset["state"] for asset in draft["assets"]] == ["open"]
    unfinished = draft["assets"][0]["id"]
    # The re-run deletes only that unfinished upload on the draft, uploads it again, and
    # publishes the same Release instead of creating a second one.
    assert step.run() == 0
    assert step.state()["created"] == [] and step.state()["deleted"] == [unfinished]
    (published,) = step.state()["releases"]
    assert not published["draft"] and step.state()["make_latest"] == "true"
    assert step.state()["patched"] == [draft["id"]]
    assert {asset["name"] for asset in published["assets"]} == set(step.built)
    assert all(asset["digest"] for asset in published["assets"])
    assert step.text("output").endswith(f"url=https://github.example/releases/{step.tag}\n")
    newer: dict[str, Any] = {
        "id": 99,
        "tag_name": "v999.0.0",
        "draft": False,
        "prerelease": False,
        "assets": [],
    }
    # Re-running a tag whose Release is already public only checks its files by their bytes.
    assert step.run(releases=[published, newer]) == 0
    assert step.state()["writes"] == 0 and step.state()["deleted"] == []
    assert step.state()["releases"] == [published, newer]
    assert step.text("output") == f"url=https://github.example/releases/{step.tag}\n"
    # Publishing an old tag's draft after a higher version was published keeps that one latest.
    assert step.run(releases=[{**published, "draft": True}, newer]) == 0
    assert step.state()["make_latest"] == "false" and step.state()["patched"] == [draft["id"]]
    assert [entry["tag_name"] for entry in step.state()["releases"]] == [step.tag, "v999.0.0"]


def test_release_step_uses_the_new_draft_id_while_the_list_lags(tmp_path: Path) -> None:
    step = _ReleaseStep(tmp_path)
    # The list omits the new draft twice after it is created: the step waits for it, then
    # uploads to and publishes that draft by its id. Before, it published release `null`.
    assert step.run(releases=[], list_lag=3) == 0
    assert len(step.state()["created"]) == 1
    (published,) = step.state()["releases"]
    assert not published["draft"] and step.state()["patched"] == [published["id"]]
    assert {asset["name"] for asset in published["assets"]} == set(step.built)
    assert step.text("output") == f"url=https://github.example/releases/{step.tag}\n"


def test_release_step_stops_and_resumes_when_the_new_draft_stays_unlisted(
    tmp_path: Path,
) -> None:
    step = _ReleaseStep(tmp_path)
    # The new draft is never listed in this run: it stops before any upload or publication.
    assert step.run(releases=[], list_lag=99) != 0
    (draft,) = step.state()["releases"]
    assert draft["draft"] and draft["assets"] == [] and step.state()["patched"] == []
    assert f"Draft {draft['id']} for {step.tag} is not in the list of releases yet" in (
        step.text("summary")
    )
    # Re-running only the release job continues that draft; it creates no second one.
    assert step.run(list_lag=0) == 0
    assert step.state()["created"] == [] and step.state()["patched"] == [draft["id"]]
    (published,) = step.state()["releases"]
    assert published["id"] == draft["id"] and not published["draft"]
    assert {asset["name"] for asset in published["assets"]} == set(step.built)


def test_release_step_waits_for_the_list_before_publishing(tmp_path: Path) -> None:
    step = _ReleaseStep(tmp_path)
    # Listings: 1 before the create, 2 after it, then 3 after the uploads. The third one
    # omits the draft, so the step reads the list again before it publishes.
    after_uploads = 3
    assert step.run(releases=[], hidden_lists=[after_uploads]) == 0
    assert step.state()["lists"] == after_uploads + 1
    (published,) = step.state()["releases"]
    assert not published["draft"] and step.state()["patched"] == [published["id"]]
    # When the list never shows it again, the draft is not published, and a re-run does.
    assert step.run(releases=[], hidden_lists=list(range(after_uploads, 99))) != 0
    (draft,) = step.state()["releases"]
    assert draft["draft"] and step.state()["patched"] == []
    assert f"does not show Release {draft['id']} for {step.tag}" in step.text("summary")
    assert step.run() == 0
    assert step.state()["created"] == [] and step.state()["patched"] == [draft["id"]]


def test_release_step_stops_at_once_without_a_usable_new_id(tmp_path: Path) -> None:
    step = _ReleaseStep(tmp_path)
    assert step.run(releases=[], create_id="null") != 0
    # It does not wait for the list or upload anything.
    assert step.state()["lists"] == 1 and step.state()["patched"] == []
    assert all(entry["assets"] == [] for entry in step.state()["releases"])
    assert "GitHub returned no usable id (null)" in step.text("summary")


def test_release_step_never_changes_a_public_release_missing_a_file(tmp_path: Path) -> None:
    step = _ReleaseStep(tmp_path)
    (missing, *kept) = sorted(step.built)
    assets = [step.asset(i, name, step.built[name]) for i, name in enumerate(kept)]
    public = step.release(assets, draft=False)
    assert step.run(releases=[public]) != 0
    # Nothing is uploaded to, deleted from or published on the public Release.
    assert step.state()["writes"] == 0 and step.state()["releases"] == [public]
    assert step.state()["patched"] == [] and step.state()["deleted"] == []
    assert step.text("output") == "check=true\n"
    summary = step.text("summary")
    assert summary.startswith(f"### What to check\n\nRelease {step.tag} is public")
    assert f"- {missing}: built file missing from the public Release" in summary
    assert all(f"- {name}:" not in summary for name in kept)


def test_release_step_fills_a_draft_missing_a_file_then_publishes_it(tmp_path: Path) -> None:
    step = _ReleaseStep(tmp_path)
    (missing, *kept) = sorted(step.built)
    assets = [step.asset(i, name, step.built[name]) for i, name in enumerate(kept)]
    assert step.run(releases=[step.release(assets, draft=True)]) == 0
    # One upload and one publication; the finished assets are kept.
    upload_and_publish = 2
    assert step.state()["writes"] == upload_and_publish and step.state()["patched"] == [7]
    (published,) = step.state()["releases"]
    assert not published["draft"]
    assert sorted(asset["name"] for asset in published["assets"]) == sorted(step.built)
    assert [asset["id"] for asset in published["assets"][:-1]] == list(range(len(kept)))
    assert published["assets"][-1]["name"] == missing


def test_release_step_creates_nothing_without_the_tag(tmp_path: Path) -> None:
    step = _ReleaseStep(tmp_path)
    assert step.run(releases=[], missing_tag=True) != 0
    assert step.state()["releases"] == [] and step.state()["created"] == []
    assert f"Tag {step.tag} is not on GitHub; no Release was created." in step.text("summary")


def test_release_step_keeps_finished_assets_by_their_bytes_and_never_deletes_them(
    tmp_path: Path,
) -> None:
    step = _ReleaseStep(tmp_path)
    first, data = next(iter(step.built.items()))
    # Finished without a digest, but the downloaded bytes match: kept and published.
    assert step.run(releases=[step.release([step.asset(1, first, data)], draft=True)]) == 0
    assert step.state()["deleted"] == []
    (published,) = step.state()["releases"]
    assert [asset["id"] for asset in published["assets"]].count(1) == 1
    assert not published["draft"]

    def stops(releases: list[Any], reason: str, unreadable: tuple[int, ...] = ()) -> None:
        assert step.run(releases=releases, unreadable=unreadable) != 0
        assert step.state()["deleted"] == []
        assert all(entry["draft"] == releases[0]["draft"] for entry in step.state()["releases"])
        assert step.text("output") == "check=true\n"
        summary = step.text("summary")
        assert summary.startswith("### What to check\n") and reason in summary

    # Finished without a digest and with other bytes: stop, delete nothing.
    other = [step.release([step.asset(1, first, b"other")], draft=True)]
    stops(other, f"{first} is on the release with sha256")
    # Finished but not downloadable: stop, delete nothing.
    stops([step.release([step.asset(1, first, data)], draft=True)], "could not be downloaded", (1,))
    # An unfinished upload on a published Release: stop, delete nothing.
    unfinished = step.asset(1, first, b"", state="open")
    stops([step.release([unfinished], draft=False)], "upload never finished on the published")


def test_release_step_retries_downloads_and_handles_published_releases(tmp_path: Path) -> None:
    step = _ReleaseStep(tmp_path)
    first, data = next(iter(step.built.items()))
    # A just-uploaded asset that fails to download twice is still read and kept.
    flaky = [step.release([step.asset(1, first, data)], draft=True)]
    assert step.run(releases=flaky, flaky={"1": 2}) == 0
    assert step.state()["deleted"] == []
    # A published Release whose finished assets hold the built bytes is kept as it is.
    complete = [step.asset(i, name, body) for i, (name, body) in enumerate(step.built.items())]
    assert step.run(releases=[step.release(complete, draft=False)]) == 0
    assert step.state()["deleted"] == []
    (entry,) = step.state()["releases"]
    assert [asset["id"] for asset in entry["assets"]] == [0, 1, 2, 3]
    # A published Release with a finished asset of other bytes stops, deleting nothing.
    changed = [step.asset(1, first, b"other")]
    assert step.run(releases=[step.release(changed, draft=False)]) != 0
    assert step.state()["deleted"] == [] and step.text("output") == "check=true\n"


def test_release_step_reports_what_it_deleted_when_it_stops_later(tmp_path: Path) -> None:
    step = _ReleaseStep(tmp_path)
    first = next(iter(step.built))
    unfinished = [step.asset(1, first, b"", state="open")]
    # The unfinished draft upload is deleted, but every new upload comes back with other
    # bytes: the run stops and names the asset it deleted.
    assert step.run(releases=[step.release(unfinished, draft=True)], corrupt_uploads=True) != 0
    assert step.state()["deleted"] == [1]
    assert step.text("output") == "deleted=1\ncheck=true\n"
    assert f"this run deleted only unfinished uploads from the draft ({first} (id 1))" in step.text(
        "summary"
    )


def test_release_step_deletes_nothing_once_the_draft_is_published(tmp_path: Path) -> None:
    step = _ReleaseStep(tmp_path)
    first = next(iter(step.built))
    unfinished = [step.asset(1, first, b"", state="open")]
    # Listed as a draft, but published by the time it is read again before the deletion.
    assert step.run(releases=[step.release(unfinished, draft=True)], published_on_read=True) != 0
    assert step.state()["deleted"] == [] and step.state()["writes"] == 0
    assert step.text("output") == "check=true\n"
    assert f"{first} (id 1) was not deleted" in step.text("summary")


def test_release_step_stops_writing_once_the_draft_is_published_during_uploads(
    tmp_path: Path,
) -> None:
    step = _ReleaseStep(tmp_path)
    (first, second, *kept) = sorted(step.built)
    assets = [step.asset(i, name, step.built[name]) for i, name in enumerate(kept)]
    # Two files are missing; the draft is published right after the first upload.
    assert step.run(releases=[step.release(assets, draft=True)], publish_after_uploads=1) != 0
    # The state is read again before the second upload: no write follows the publication.
    assert step.state()["writes"] == 1 and step.state()["patched"] == []
    (entry,) = step.state()["releases"]
    assert [asset["name"] for asset in entry["assets"]] == [*kept, first]
    assert step.text("output") == "check=true\n"
    assert (
        f"Release {step.tag} is no longer a draft; {second} was not uploaded. "
        f"This run uploaded: {first}."
    ) in step.text("summary")


def test_release_step_stops_on_an_unknown_asset_state(tmp_path: Path) -> None:
    step = _ReleaseStep(tmp_path)
    first = next(iter(step.built))
    odd = [step.asset(1, first, b"", state="Uploaded")]
    assert step.run(releases=[step.release(odd, draft=True)]) != 0
    assert step.state()["deleted"] == []
    assert "unknown asset state 'Uploaded'" in step.text("summary")
