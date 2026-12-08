"""Every release publishes the lockstep core before the app on the acceptance branch."""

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
    release = workflow["on"]["workflow_dispatch"]["inputs"]["release"]
    assert release["options"] == ["mapae", "underwrite-notice"]
    assert release["default"] == "mapae"
    build = workflow["jobs"]["build"]
    steps = cast(list[dict[str, Any]], build["steps"])
    assert not any("--registry-core" in step.get("run", "") for step in steps)
    smoke_run = "scripts/smoke_wheels.py --dist dist"
    smoke = next(step for step in steps if step.get("run", "").endswith(smoke_run))
    upload = next(
        step for step in steps if step.get("uses", "").startswith("actions/upload-artifact@")
    )
    assert steps.index(smoke) < steps.index(upload)
    notice_check = next(
        step for step in steps if "scripts/check_underwrite_notice.py" in step.get("run", "")
    )
    assert notice_check["if"] == "${{ inputs.release == 'underwrite-notice' }}"
    assert steps.index(notice_check) < steps.index(upload)
    assert any("scripts/preflight.py --mode full" in step.get("run", "") for step in steps)
    assert all(
        "continue-on-error" not in step and "always()" not in step.get("if", "") for step in steps
    )
    publish = workflow["jobs"]["publish"]
    assert publish["needs"] == "build"
    assert publish["if"] == "github.ref == 'refs/heads/main'"
    assert publish["environment"] == "pypi"
    assert publish["permissions"]["id-token"] == "write"
    publications = [step for step in publish["steps"] if "uv publish" in step.get("run", "")]
    core, app, notice = publications
    # Normal success() means a core failure blocks the app; no release skips the core.
    assert core["if"] == app["if"] == "${{ inputs.release == 'mapae' }}"
    assert notice["if"] == "${{ inputs.release == 'underwrite-notice' }}"
    assert "dist/underwrite-*.whl" in notice["run"]
    assert "dist/mapae_core-*.whl" in core["run"]
    assert "dist/mapae-*.whl" in app["run"]
    assert all("--check-url https://pypi.org/simple/" in step["run"] for step in publications)
    assert all("continue-on-error" not in step for step in publications)


def test_workflows_pin_the_uv_release_that_matches_the_build_backend() -> None:
    for project in ("pyproject.toml", "packages/mapae-core/pyproject.toml"):
        requires = tomllib.loads((ROOT / project).read_text())["build-system"]["requires"]
        assert requires == ["uv_build==0.12.5"]
    for name in ("ci.yml", "publish.yml"):
        for job in _workflow(name)["jobs"].values():
            for step in cast(list[dict[str, Any]], job["steps"]):
                if step.get("uses", "").startswith("astral-sh/setup-uv@"):
                    assert step["with"]["version"] == "0.12.5"


def test_app_requires_the_core_of_its_own_version() -> None:
    app = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    core = tomllib.loads((ROOT / "packages/mapae-core/pyproject.toml").read_text())["project"]
    assert core["version"] == app["version"]
    major, minor, patch = (int(part) for part in app["version"].split("."))
    assert f"mapae-core>={app['version']},<{major}.{minor}.{patch + 1}" in app["dependencies"]
