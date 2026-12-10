"""Every release publishes the lockstep core before the app on the acceptance branch."""

import os
import subprocess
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


def test_release_publishes_core_then_app_after_full_checks() -> None:
    workflow = _workflow("publish.yml")
    # No input can skip the core: every run publishes both lockstep packages.
    assert workflow["on"]["workflow_dispatch"] in ("", None, {})
    build = workflow["jobs"]["build"]
    steps = cast(list[dict[str, Any]], build["steps"])
    assert not any("--registry-core" in step.get("run", "") for step in steps)
    smoke_run = "scripts/smoke_wheels.py --dist dist"
    smoke = next(step for step in steps if step.get("run", "").endswith(smoke_run))
    upload = next(
        step for step in steps if step.get("uses", "").startswith("actions/upload-artifact@")
    )
    assert steps.index(smoke) < steps.index(upload)
    assert all("if" not in step for step in steps)
    assert any("scripts/preflight.py --mode full" in step.get("run", "") for step in steps)
    assert all(
        "continue-on-error" not in step and "always()" not in step.get("if", "") for step in steps
    )
    jobs = workflow["jobs"]
    assert set(jobs) == {"build", "publish", "publish-eosa"}
    # PyPI binds one trusted publisher (workflow + environment) to one project.
    core, app = jobs["publish"], jobs["publish-eosa"]
    assert core["needs"] == "build"
    assert app["needs"] == "publish"  # A core failure blocks the app.
    assert core["environment"] == "pypi"
    assert app["environment"] == "pypi-eosa"
    assert core["permissions"] == {"contents": "read", "id-token": "write"}
    assert app["permissions"] == {"id-token": "write"}
    for job, dist_name in ((core, "eosa_core"), (app, "eosa")):
        assert job["if"] == "github.ref == 'refs/heads/main'"
        assert "continue-on-error" not in job
        download = next(
            step
            for step in job["steps"]
            if step.get("uses", "").startswith("actions/download-artifact@")
        )
        assert download["with"]["name"] == "pypi-distributions"
        (publication,) = [step for step in job["steps"] if "uv publish" in step.get("run", "")]
        assert "if" not in publication and "continue-on-error" not in publication
        assert publication["env"] == {"DIST_NAME": dist_name}
        run = publication["run"]
        assert "shopt -s nullglob" in run
        assert 'test "${#wheels[@]}" -eq 1' in run and 'test "${#sdists[@]}" -eq 1' in run
        assert "--trusted-publishing always" in run
        assert "--check-url https://pypi.org/simple/" in run
        assert run.rstrip().endswith('"${wheels[0]}" "${sdists[0]}"')


def test_release_jobs_select_only_their_own_package(tmp_path: Path) -> None:
    jobs = _workflow("publish.yml")["jobs"]
    dist = tmp_path / "dist"
    dist.mkdir()
    for name in ("eosa_core", "eosa"):
        (dist / f"{name}-1.2.3-py3-none-any.whl").touch()
        (dist / f"{name}-1.2.3.tar.gz").touch()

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
        assert result.stdout.split()[-2:] == [
            f"dist/{name}-1.2.3-py3-none-any.whl",
            f"dist/{name}-1.2.3.tar.gz",
        ]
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
        assert requires == ["uv_build==0.12.5"]
    for name in ("ci.yml", "publish.yml"):
        for job in _workflow(name)["jobs"].values():
            for step in cast(list[dict[str, Any]], job["steps"]):
                if step.get("uses", "").startswith("astral-sh/setup-uv@"):
                    assert step["with"]["version"] == "0.12.5"


def test_app_requires_the_core_of_its_own_version() -> None:
    app = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    core = tomllib.loads((ROOT / "packages/eosa-core/pyproject.toml").read_text())["project"]
    assert core["version"] == app["version"]
    major, minor, patch = (int(part) for part in app["version"].split("."))
    assert f"eosa-core>={app['version']},<{major}.{minor}.{patch + 1}" in app["dependencies"]
