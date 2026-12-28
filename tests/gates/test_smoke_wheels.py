"""The wheel smoke gate fails visibly when installation inputs or CLI output drift."""

from __future__ import annotations

import errno
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import tomllib
import zipfile
from collections.abc import Iterator
from concurrent.futures import CancelledError, Future, ThreadPoolExecutor, wait
from contextlib import ExitStack, nullcontext
from pathlib import Path
from threading import Barrier, Event, Lock
from typing import Any, cast

import pytest
from _child_limit import CHILD_LIMIT_SECONDS

from scripts import smoke_wheels


def test_direct_script_help_outside_checkout(tmp_path: Path) -> None:
    result = subprocess.run(
        [sys.executable, str(smoke_wheels.wheel.ROOT / "scripts/smoke_wheels.py"), "--help"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
        timeout=CHILD_LIMIT_SECONDS,
    )
    assert result.returncode == 0
    assert result.stderr == ""
    assert "--dist" in result.stdout and "--registry-core" in result.stdout


def test_command_timeout_has_finite_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def timeout(args: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        assert kwargs["timeout"] == smoke_wheels.wheel.COMMAND_TIMEOUT
        raise subprocess.TimeoutExpired(args, smoke_wheels.wheel.COMMAND_TIMEOUT)

    monkeypatch.setattr(smoke_wheels.wheel, "run_child", timeout)
    with pytest.raises(smoke_wheels.wheel.SmokeFailure) as caught:
        smoke_wheels.wheel.command(["uv", "sync"], tmp_path)
    assert str(caught.value) == (
        f"command timed out after {smoke_wheels.wheel.COMMAND_TIMEOUT}s: uv"
    )


def test_local_install_failure_prevents_origin_checks_and_pilots(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for name in ("eosa_core", "eosa"):
        (tmp_path / f"{name}-0.0.2-py3-none-any.whl").write_bytes(b"candidate")
    calls: list[list[str]] = []

    def response(args: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        calls.append(args)
        return subprocess.CompletedProcess(args, 1, "", "cannot install dependencies")

    def forbidden(*args: object) -> None:
        pytest.fail("failed local installation must stop before origin checks or pilots")

    monkeypatch.setattr(smoke_wheels.wheel, "run_child", response)
    monkeypatch.setattr(smoke_wheels.wheel, "check_wheel_origins", forbidden)
    monkeypatch.setattr(smoke_wheels, "_evidence_pilots", forbidden)
    assert smoke_wheels.main(["--dist", str(tmp_path)]) == 1
    assert len(calls) == 1 and calls[0][:2] == ["uv", "sync"]
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "cannot install dependencies" in captured.err


def test_default_mode_does_not_select_registry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    calls: list[Path] = []

    def local(dist: Path) -> None:
        calls.append(dist)

    def registry(dist: Path) -> None:
        pytest.fail("default smoke must not select registry mode")

    monkeypatch.setattr(smoke_wheels, "_smoke", local)
    monkeypatch.setattr(smoke_wheels, "_registry_core_smoke", registry)
    assert smoke_wheels.main(["--dist", str(tmp_path)]) == 0
    assert calls == [tmp_path.resolve()]
    captured = capsys.readouterr()
    assert captured.err == ""
    assert captured.out == (
        "installed wheel native/evidence flows and malformed-input smoke passed\n"
    )


def test_locked_dependency_sync_precedes_app_only_local_resolution(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("UV_PROJECT_ENVIRONMENT", str(tmp_path / "main-venv"))
    monkeypatch.setenv("PYTHONPATH", str(tmp_path / "source"))
    calls: list[tuple[list[str], dict[str, str]]] = []

    def record(args: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        calls.append((args, cast(dict[str, str], kwargs["env"])))
        return subprocess.CompletedProcess(
            args, 1 if args[:2] == [str(venv / "bin/python"), "-I"] else 0, "", ""
        )

    monkeypatch.setattr(smoke_wheels.wheel, "run_child", record)
    venv = tmp_path / "smoke-venv"
    wheels = (tmp_path / "core.whl", tmp_path / "app.whl")
    smoke_wheels.wheel.install_wheels(tmp_path, venv, wheels)

    sync, absent, install, check = (args for args, _ in calls)
    assert sync[:2] == ["uv", "sync"]
    assert {"--frozen", "--no-default-groups", "--no-install-workspace", "--project"} <= set(sync)
    assert install[:3] == ["uv", "pip", "install"]
    assert absent[:2] == [str(venv / "bin/python"), "-I"]
    assert {"--offline", "--no-index", "--find-links", str(wheels[1])} <= set(install)
    assert str(wheels[0].parent) in install
    assert str(wheels[0]) not in install
    assert "--no-deps" not in install
    assert check[:3] == ["uv", "pip", "check"]
    assert all(env["UV_PROJECT_ENVIRONMENT"] == str(venv) for _, env in calls)
    assert all("PYTHONPATH" not in env for _, env in calls)


def test_origin_guard_rejects_editable_install(tmp_path: Path) -> None:
    version = tomllib.loads(
        (smoke_wheels.wheel.ROOT / "packages/eosa-core/pyproject.toml").read_text()
    )["project"]["version"]
    venv = tmp_path / "venv"
    site = (
        venv / "lib" / f"python{sys.version_info.major}.{sys.version_info.minor}" / "site-packages"
    )
    wheels = (
        tmp_path / f"eosa_core-{version}-py3-none-any.whl",
        tmp_path / f"eosa-{version}-py3-none-any.whl",
    )
    for name, wheel in zip(("eosa_core", "eosa"), wheels, strict=True):
        metadata = f"Name: {name.replace('_', '-')}\nVersion: {version}\n"
        with zipfile.ZipFile(wheel, "w") as archive:
            archive.writestr(f"{name}/__init__.py", b"# installed fixture\n")
            archive.writestr(f"{name}-{version}.dist-info/METADATA", metadata)
        package = site / name
        package.mkdir(parents=True)
        (package / "__init__.py").write_bytes(b"# installed fixture\n")
        record = site / f"{name}-{version}.dist-info"
        record.mkdir()
        (record / "METADATA").write_text(metadata)
        if name == "eosa":
            (record / "direct_url.json").write_text(json.dumps({"url": wheel.as_uri()}))
    smoke_wheels.wheel.check_wheel_origins(venv, wheels)
    core_file = site / "eosa_core/__init__.py"
    core_file.write_text("# wrong core bytes\n")
    with pytest.raises(smoke_wheels.wheel.SmokeFailure, match="core bytes differ"):
        smoke_wheels.wheel.check_wheel_origins(venv, wheels)
    core_file.write_bytes(b"# installed fixture\n")
    editable_record = site / f"eosa-{version}.dist-info/direct_url.json"
    editable_record.write_text(
        json.dumps({"url": tmp_path.as_uri(), "dir_info": {"editable": True}}), encoding="utf-8"
    )
    with pytest.raises(smoke_wheels.wheel.SmokeFailure, match="not installed from its built wheel"):
        smoke_wheels.wheel.check_wheel_origins(venv, wheels)


def test_missing_wheel_fails_before_install(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert smoke_wheels.main(["--dist", str(tmp_path)]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "expected one eosa_core-*.whl" in captured.err


@pytest.mark.parametrize(
    ("returncode", "stdout", "stderr", "failure"),
    [
        (1, "", "CLI failed", "command failed"),
        (0, "not JSON", "", "invalid CLI JSON"),
        (0, "[]", "", "CLI JSON is not an object"),
    ],
)
def test_cli_output_failures_are_not_written_as_evidence(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    returncode: int,
    stdout: str,
    stderr: str,
    failure: str,
) -> None:
    def response(
        args: list[str],
        cwd: Path,
        *,
        project_environment: Path | None = None,
        registry_only: bool = False,
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(args, returncode, stdout, stderr)

    monkeypatch.setattr(smoke_wheels.wheel, "command", response)
    output = tmp_path / "observation.json"
    with pytest.raises(smoke_wheels.wheel.SmokeFailure, match=failure):
        smoke_wheels._cli_json(  # pyright: ignore[reportPrivateUsage]
            tmp_path / "eosa", ["ingest"], output, tmp_path
        )
    assert not output.exists()


@pytest.mark.parametrize(
    "returncode,stdout,payload",
    [
        (0, "", {"code": "INVALID_READ", "reason": "SEMANTIC_DIGEST_MISMATCH"}),
        (2, "partial", {"code": "INVALID_READ", "reason": "SEMANTIC_DIGEST_MISMATCH"}),
        (2, "", {"code": "INVALID_READ", "reason": "OTHER"}),
        (2, "", []),
    ],
)
def test_native_refusal_gate_rejects_wrong_exit_output_or_reason(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    returncode: int,
    stdout: str,
    payload: object,
) -> None:
    def response(
        args: list[str],
        cwd: Path,
        *,
        project_environment: Path | None = None,
        registry_only: bool = False,
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(args, returncode, stdout, json.dumps(payload))

    monkeypatch.setattr(smoke_wheels.wheel, "command", response)
    with pytest.raises(smoke_wheels.wheel.SmokeFailure):
        smoke_wheels._native_refusal(  # pyright: ignore[reportPrivateUsage]
            tmp_path / "cli",
            ["accept"],
            tmp_path,
            "INVALID_READ",
            "SEMANTIC_DIGEST_MISMATCH",
        )


def test_registry_core_install_has_no_local_dependency_sources(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("UV_INDEX", "https://untrusted.invalid/simple")
    monkeypatch.setenv("UV_FIND_LINKS", str(tmp_path / "local-core"))
    monkeypatch.setenv("PIP_INDEX_URL", "https://untrusted.invalid/simple")
    monkeypatch.setenv("UV_CONSTRAINT", str(tmp_path / "constraint.txt"))
    monkeypatch.setenv("PYTHONPATH", str(smoke_wheels.wheel.ROOT))
    calls: list[tuple[list[str], dict[str, str]]] = []
    checked: list[tuple[Path, tuple[Path, Path]]] = []
    venv, app = tmp_path / "venv", tmp_path / "eosa-0.0.2-py3-none-any.whl"
    core = tmp_path / "registry-core.whl"

    def record(args: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        calls.append((args, cast(dict[str, str], kwargs["env"])))
        return subprocess.CompletedProcess(
            args, 0, "0.0.2\n" if args[0] == str(venv / "bin/python") else "", ""
        )

    def published(work: Path, version: str) -> tuple[Path, dict[str, object]]:
        assert work == tmp_path and version == "0.0.2"
        return core, {"version": version}

    monkeypatch.setattr(smoke_wheels.wheel, "run_child", record)
    monkeypatch.setattr(smoke_wheels.wheel, "published_core", published)

    def origin(venv: Path, wheels: tuple[Path, Path]) -> None:
        checked.append((venv, wheels))

    monkeypatch.setattr(smoke_wheels.wheel, "check_wheel_origins", origin)
    smoke_wheels.wheel.install_registry_core(tmp_path, venv, app)
    create, install, check, version = (args for args, _ in calls)
    assert create[:4] == ["uv", "--no-config", "--no-cache", "venv"]
    assert {
        "--no-config",
        "--no-cache",
        "--no-sources",
        "--default-index",
        smoke_wheels.wheel.REGISTRY_INDEX,
        str(app),
    } <= set(install)
    assert not {"--find-links", "--no-deps", "--offline", "--no-index"} & set(install)
    assert str(core) not in install
    assert check[:4] == ["uv", "--no-config", "pip", "check"]
    assert version[:2] == [str(venv / "bin/python"), "-I"]
    assert all(not any(key.startswith(("UV_", "PIP_")) for key in env) for _, env in calls)
    assert all("PYTHONPATH" not in env for _, env in calls)
    assert checked == [(venv, (core, app))]


def test_registry_install_failure_prevents_fetch_and_tasks(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    (tmp_path / "eosa-0.0.2-py3-none-any.whl").write_bytes(b"candidate")
    calls: list[list[str]] = []

    def response(args: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        calls.append(args)
        return subprocess.CompletedProcess(
            args, 1 if "install" in args else 0, "", "no compatible registry core"
        )

    def forbidden(*args: object) -> None:
        pytest.fail("failed dependency resolution must stop before origin fetch or tasks")

    monkeypatch.setattr(smoke_wheels.wheel, "run_child", response)
    monkeypatch.setattr(smoke_wheels.wheel, "published_core", forbidden)
    monkeypatch.setattr(smoke_wheels, "_native_measurement_pilot", forbidden)
    assert smoke_wheels.main(["--dist", str(tmp_path), "--registry-core"]) == 1
    assert ["venv" in args for args in calls] == [True, False]
    assert "install" in calls[-1]


@pytest.mark.parametrize("fault", ["hash", "name", "version", "missing"])
def test_published_core_identity_failure_is_closed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fault: str,
) -> None:
    metadata: dict[str, Any] = {
        "info": {"name": "eosa-core", "version": "0.0.2"},
        "urls": [
            {
                "packagetype": "bdist_wheel",
                "filename": "eosa_core-0.0.2-py3-none-any.whl",
                "url": "https://files.pythonhosted.org/core.whl",
                "digests": {"sha256": "wrong"},
            }
        ],
    }
    if fault == "name":
        metadata["info"]["name"] = "other"
    elif fault == "version":
        metadata["info"]["version"] = "0.0.0"
    elif fault == "missing":
        metadata["urls"] = []

    def read(url: str) -> bytes:
        return json.dumps(metadata).encode() if url.endswith("/json") else b"wrong archive"

    monkeypatch.setattr(smoke_wheels.wheel, "registry_bytes", read)
    with pytest.raises(smoke_wheels.wheel.SmokeFailure):
        smoke_wheels.wheel.published_core(tmp_path, "0.0.2")
    assert list(tmp_path.glob("*.whl")) == []


def test_registry_download_disallows_alternate_host() -> None:
    with pytest.raises(smoke_wheels.wheel.SmokeFailure, match="unexpected registry artifact URL"):
        smoke_wheels.wheel.registry_bytes("https://untrusted.invalid/core.whl")


@pytest.mark.parametrize("raw", [b"{}", b"[]", b"null", b"not JSON"])
def test_malformed_registry_metadata_has_finite_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    raw: bytes,
) -> None:
    def read(url: str) -> bytes:
        return raw

    monkeypatch.setattr(smoke_wheels.wheel, "registry_bytes", read)
    with pytest.raises(
        smoke_wheels.wheel.SmokeFailure, match="invalid published core metadata or archive"
    ):
        smoke_wheels.wheel.published_core(tmp_path, "0.0.2")


def test_registry_redirect_is_refused_before_following(monkeypatch: pytest.MonkeyPatch) -> None:
    from http.client import HTTPMessage
    from io import BytesIO
    from urllib.request import HTTPRedirectHandler, Request

    requested: list[str] = []

    class RedirectResponse:
        def __init__(self, handler: HTTPRedirectHandler) -> None:
            self.handler = handler

        def open(self, url: str, *, timeout: int) -> None:
            requested.append(url)
            headers = HTTPMessage()
            headers["Location"] = "https://untrusted.invalid/core.whl"
            self.handler.http_error_302(Request(url), BytesIO(), 302, "Found", headers)
            pytest.fail("redirect must stop before another request")

    def opener(handler: HTTPRedirectHandler) -> RedirectResponse:
        return RedirectResponse(handler)

    monkeypatch.setattr(smoke_wheels.wheel.urllib.request, "build_opener", opener)
    with pytest.raises(
        smoke_wheels.wheel.SmokeFailure, match="registry redirects are not accepted"
    ):
        smoke_wheels.wheel.registry_bytes("https://pypi.org/pypi/eosa-core/0.0.2/json")
    assert requested == ["https://pypi.org/pypi/eosa-core/0.0.2/json"]


def test_command_siblings_root_does_not_mutate_process_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    captured_env: dict[str, str] = {}

    def record(args: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        captured_env.clear()
        captured_env.update(cast(dict[str, str], kwargs["env"]))
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.delenv("EOSA_SIBLINGS_ROOT", raising=False)
    monkeypatch.setattr(smoke_wheels.wheel, "run_child", record)
    smoke_wheels.wheel.command(
        ["eosa", "--help"],
        tmp_path,
        siblings_root=tmp_path / "absent",
    )
    assert captured_env["EOSA_SIBLINGS_ROOT"] == str(tmp_path / "absent")
    assert "EOSA_SIBLINGS_ROOT" not in os.environ
    smoke_wheels.wheel.command(["eosa", "--help"], tmp_path)
    assert "EOSA_SIBLINGS_ROOT" not in captured_env


@pytest.mark.parametrize(
    ("cpus", "tasks", "expected"), [(None, 10, 1), (1, 10, 1), (4, 2, 2), (32, 40, 8)]
)
def test_smoke_concurrency_is_bounded(
    cpus: int | None, tasks: int, expected: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(os, "cpu_count", lambda: cpus)
    assert smoke_wheels.smoke_worker_count(tasks) == expected


def test_empty_smoke_selection_cannot_pass(tmp_path: Path) -> None:
    with pytest.raises(smoke_wheels.wheel.SmokeFailure, match="no installed wheel pilots"):
        smoke_wheels.run_pilots(tmp_path, ())


def test_parallel_pilots_have_private_workspaces(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(os, "cpu_count", lambda: 2)
    rendezvous = Barrier(2)
    active = 0
    peak = 0
    lock = Lock()

    def pilot(work: Path) -> None:
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
        marker = work / "same-name"
        marker.write_text(work.name, encoding="utf-8")
        rendezvous.wait(timeout=CHILD_LIMIT_SECONDS)
        assert marker.read_text(encoding="utf-8") == work.name
        with lock:
            active -= 1

    names = ("a", "b", "c", "d")
    smoke_wheels.run_pilots(tmp_path, tuple((name, pilot) for name in names))
    assert {p.name for p in tmp_path.iterdir()} == set(names)
    assert peak == rendezvous.parties
    assert active == 0


def test_smoke_failure_stops_new_pilots_and_cleans_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for name in ("eosa_core", "eosa"):
        (tmp_path / f"{name}-0.0.2-py3-none-any.whl").write_bytes(b"candidate")
    calls: list[Path] = []

    def fail(cli: Path, fixtures: Path, work: Path) -> None:
        calls.append(work)
        raise smoke_wheels.wheel.SmokeFailure("pilot failed")

    def unexpected(*args: object) -> None:
        calls.append(tmp_path)
        raise AssertionError("another pilot ran after failure")

    def installed(*args: object) -> None:
        pass

    monkeypatch.setattr(os, "cpu_count", lambda: 1)
    monkeypatch.setattr(smoke_wheels.wheel, "install_wheels", installed)
    monkeypatch.setattr(smoke_wheels.wheel, "check_wheel_origins", installed)
    monkeypatch.setattr(smoke_wheels, "_baseline_and_measurement_chain", fail)
    monkeypatch.setattr(smoke_wheels, "_mcp_surface_pilot", unexpected)
    assert smoke_wheels.main(["--dist", str(tmp_path)]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == "wheel smoke failed: pilot failed\n"
    assert len(calls) == 1
    assert not calls[0].parent.exists()


def test_failure_waits_for_the_other_running_pilot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(os, "cpu_count", lambda: 2)
    started = Barrier(2)
    finished = Event()

    def fail(work: Path) -> None:
        started.wait(timeout=CHILD_LIMIT_SECONDS)
        raise smoke_wheels.wheel.SmokeFailure("worker error")

    def finish(work: Path) -> None:
        started.wait(timeout=CHILD_LIMIT_SECONDS)
        (work / "result").write_text("done", encoding="utf-8")
        finished.set()

    with pytest.raises(smoke_wheels.wheel.SmokeFailure, match="worker error"):
        smoke_wheels.run_pilots(tmp_path, (("fail", fail), ("finish", finish)))
    assert finished.is_set()
    assert (tmp_path / "finish/result").read_text(encoding="utf-8") == "done"


def test_failure_before_refill_prevents_another_pilot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    release = Event()
    late = Event()
    monkeypatch.setattr(os, "cpu_count", lambda: 2)

    def fail(work: Path) -> None:
        assert release.wait(CHILD_LIMIT_SECONDS)
        raise smoke_wheels.wheel.SmokeFailure("failure between waits")

    def paused_wait(
        pending: set[Future[None]], *, return_when: str
    ) -> tuple[set[Future[None]], set[Future[None]]]:
        done, remaining = wait(pending, timeout=CHILD_LIMIT_SECONDS, return_when=return_when)
        assert done
        if not release.is_set():
            release.set()
            assert not wait(remaining, timeout=CHILD_LIMIT_SECONDS).not_done
        return done, remaining

    monkeypatch.setattr(smoke_wheels, "wait", paused_wait)
    with pytest.raises(smoke_wheels.wheel.SmokeFailure, match="failure between waits"):
        smoke_wheels.run_pilots(
            tmp_path,
            (("fast", lambda work: None), ("fail", fail), ("late", lambda work: late.set())),
        )
    assert not late.is_set()
    assert not (tmp_path / "late").exists()


_SIGNAL_SMOKE = """
import os, signal, sys
from pathlib import Path
from scripts import smoke_wheels as smoke

# A launching shell passes ignored signals on to a background job; start from the
# interpreter defaults so the test exercises the smoke, not the launcher.
signal.signal(signal.SIGINT, signal.default_int_handler)
signal.signal(signal.SIGTERM, signal.SIG_DFL)
root = Path(sys.argv[1])
os.cpu_count = lambda: 2
smoke.wheel.install_wheels = lambda *args: None
smoke.wheel.check_wheel_origins = lambda *args: None

def block(*args):
    work = args[-1]
    code = (
        "import os,signal,sys,time; from pathlib import Path; "
        "signal.signal(signal.SIGTERM, signal.SIG_IGN); "
        "Path(sys.argv[1]).write_text(str(os.getpid())); time.sleep(5); "
        "Path(sys.argv[1]).with_suffix('.finished').touch()"
    )
    smoke.wheel.command([sys.executable, "-c", code, str(root / work.name)], work)
    smoke.wheel.command([sys.executable, "-c", "open('late', 'w').close()"], root)

def late(*args):
    (root / "late").touch()
    raise smoke.wheel.SmokeFailure("late pilot")

smoke._baseline_event_pilot = block
smoke._baseline_record_pilot = late
smoke._mcp_surface_pilot = block
smoke.wheel.stale_core_upgrade = late
raise SystemExit(smoke.main(["--dist", str(root)]))
"""


def _owned_process(pid: int, parent: int, marker: Path) -> None:
    # -ww: older procps truncates a piped command line to 80 columns and hides the marker.
    details = subprocess.check_output(
        ["ps", "-ww", "-p", str(pid), "-o", "pid,ppid,lstart,command"], text=True
    )
    assert details.splitlines()[1].split()[:2] == [str(pid), str(parent)]
    assert str(marker) in details


@pytest.mark.parametrize("sig", [signal.SIGINT, signal.SIGTERM])
def test_parent_signal_reaps_children_before_removing_work(
    tmp_path: Path, sig: signal.Signals
) -> None:
    for name in ("eosa_core", "eosa"):
        (tmp_path / f"{name}-0.0.2-py3-none-any.whl").write_bytes(b"candidate")
    markers = (tmp_path / "baseline-measurement-chain", tmp_path / "mcp-surface")
    with subprocess.Popen(
        [sys.executable, "-c", _SIGNAL_SMOKE, str(tmp_path)],
        cwd=smoke_wheels.wheel.ROOT,
        env={**os.environ, "TMPDIR": str(tmp_path)},
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    ) as process:
        deadline = time.monotonic() + CHILD_LIMIT_SECONDS
        while not all(p.exists() and p.stat().st_size for p in markers):
            assert process.poll() is None and time.monotonic() < deadline
            time.sleep(0.01)
        children = [int(p.read_text()) for p in markers]
        for pid, marker in zip(children, markers, strict=True):
            _owned_process(pid, process.pid, marker)
        _owned_process(process.pid, os.getpid(), tmp_path)
        process.send_signal(sig)
        stdout, stderr = process.communicate(timeout=CHILD_LIMIT_SECONDS)
        assert process.returncode == -sig, stderr
        assert not stdout
    for pid in children:
        with pytest.raises(ProcessLookupError):
            os.kill(pid, 0)
    assert not (tmp_path / "late").exists()
    assert not list(tmp_path.glob("*.finished"))
    assert not list(tmp_path.glob("eosa-wheel-smoke-*"))


def test_pilot_failure_reaps_a_running_sibling(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(os, "cpu_count", lambda: 2)
    marker = tmp_path / "child.pid"

    def fail(work: Path) -> None:
        deadline = time.monotonic() + CHILD_LIMIT_SECONDS
        while not marker.exists() or not marker.stat().st_size:
            assert time.monotonic() < deadline
            time.sleep(0.01)
        _owned_process(int(marker.read_text()), os.getpid(), marker)
        raise smoke_wheels.wheel.SmokeFailure("primary failure")

    def sibling(work: Path) -> None:
        code = (
            "import os, sys, time; from pathlib import Path; "
            "Path(sys.argv[1]).write_text(str(os.getpid())); "
            "time.sleep(5); Path('finished').touch()"
        )
        smoke_wheels.wheel.command([sys.executable, "-c", code, str(marker)], work)
        (work / "late").touch()

    with pytest.raises(smoke_wheels.wheel.SmokeFailure, match="primary failure"):
        smoke_wheels.run_pilots(tmp_path, (("fail", fail), ("sibling", sibling)))
    with pytest.raises(ProcessLookupError):
        os.kill(int(marker.read_text()), 0)
    assert not list((tmp_path / "sibling").iterdir())


# One direct child starts one grandchild in the process group it inherited, publishes both
# PIDs under the marker directory, then blocks. Every process ends on its own within the
# limit, so a failed test cannot leave one behind.
_TREE = """\
import os, signal, subprocess, sys, time
from pathlib import Path

limit = sys.argv[2]
markers = Path(sys.argv[1])
markers.mkdir(parents=True, exist_ok=True)
grandchild = (
    "import os, signal, sys, time; from pathlib import Path; "
    "signal.signal(signal.SIGTERM, signal.SIG_IGN); "
    "Path(sys.argv[1]).write_text(str(os.getpid())); time.sleep(float(sys.argv[2]))"
)
subprocess.Popen([sys.executable, "-c", grandchild, str(markers / "grandchild.pid"), limit])
(markers / "child.pid").write_text(str(os.getpid()), encoding="utf-8")
published = markers / "grandchild.pid"
deadline = time.monotonic() + float(limit)
while not (published.exists() and published.stat().st_size):
    assert time.monotonic() < deadline, "grandchild did not publish its pid"
    time.sleep(0.01)
signal.signal(signal.SIGTERM, signal.SIG_IGN)
(markers / "ready").write_text("ready", encoding="utf-8")
time.sleep(float(limit))
"""
_TREE_LIMIT = "5"
_GRANDCHILD_SIGNAL_SMOKE = """
import json, os, signal, subprocess, sys, tempfile
from pathlib import Path
from scripts import smoke_wheels as smoke

root, tree, limit = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
# Start from the interpreter defaults, whatever the launching shell passed on.
signal.signal(signal.SIGINT, signal.default_int_handler)
signal.signal(signal.SIGTERM, signal.SIG_DFL)
if sys.argv[4:] == ["ignore-int"]:
    signal.signal(signal.SIGINT, signal.SIG_IGN)
os.cpu_count = lambda: 2
smoke.wheel.install_wheels = lambda *args: None
smoke.wheel.check_wheel_origins = lambda *args: None


def state(pid):
    details = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True)
    found = details.stdout.strip()
    return found if details.returncode == 0 and found else "gone"


def block(*args):
    work = args[-1]
    smoke.wheel.command([sys.executable, str(tree), str(root / work.name), limit], work)
    smoke.wheel.command([sys.executable, "-c", "open('late', 'w').close()"], root)


def observe(directory):
    # Each grandchild state is recorded when the smoke work directory goes away.
    if Path(directory.name).name.startswith(("eosa-wheel-smoke-", "eosa-registry-core-smoke-")):
        published = {path.parent.name: state(int(path.read_text()))
                     for path in root.glob("*/grandchild.pid")}
        (root / "states.json").write_text(json.dumps(published))
    cleanup(directory)


cleanup = tempfile.TemporaryDirectory.cleanup
tempfile.TemporaryDirectory.cleanup = observe
smoke._baseline_and_measurement_chain = block
smoke._mcp_surface_pilot = block
mode = []
if sys.argv[4:] == ["registry"]:
    mode = ["--registry-core"]
    smoke.wheel.install_registry_core = lambda work, venv, app: smoke.wheel.command(
        [sys.executable, str(tree), str(root / "registry"), limit], work)
raise SystemExit(smoke.main(["--dist", str(root), *mode]))
"""


def _write_tree(root: Path) -> Path:
    tree = root / "tree.py"
    tree.write_text(_TREE, encoding="utf-8")
    return tree


def _run_tree(tree: Path, markers: Path, work: Path) -> None:
    smoke_wheels.wheel.command([sys.executable, str(tree), str(markers), _TREE_LIMIT], work)


def _process_state(pid: int) -> str:
    """Scheduler state of a PID; a zombie has already terminated and cannot run again."""
    details = subprocess.run(
        ["ps", "-o", "stat=", "-p", str(pid)],
        capture_output=True,
        text=True,
        check=False,
        timeout=CHILD_LIMIT_SECONDS,
    )
    state = details.stdout.strip()
    return state if details.returncode == 0 and state else "gone"


def _terminated(state: str) -> bool:
    return state == "gone" or state.startswith("Z")


def _wait_for_trees(*markers: Path) -> None:
    deadline = time.monotonic() + CHILD_LIMIT_SECONDS
    while not all(_published(directory) for directory in markers):
        assert time.monotonic() < deadline, "tree did not publish its processes"
        time.sleep(0.01)


def _published(directory: Path) -> bool:
    ready = directory / "ready"
    return ready.exists() and all(
        (directory / name).stat().st_size for name in ("child.pid", "grandchild.pid")
    )


def _record_grandchildren_at_work_removal(
    monkeypatch: pytest.MonkeyPatch, root: Path
) -> list[dict[str, str]]:
    """Record each tracked grandchild's state whenever a smoke work directory is removed."""
    records: list[dict[str, str]] = []

    class ObservedDirectory(tempfile.TemporaryDirectory[str]):
        def cleanup(self) -> None:
            if Path(self.name).name.startswith("eosa-wheel-smoke-"):
                published = {
                    path.parent.name: _process_state(int(path.read_text()))
                    for path in root.glob("*/grandchild.pid")
                }
                records.append(published)
            super().cleanup()

    monkeypatch.setattr(tempfile, "TemporaryDirectory", ObservedDirectory)
    return records


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups")
def test_run_child_timeout_reaps_grandchildren_before_work_removal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tree = _write_tree(tmp_path)
    markers = tmp_path / "timeout"
    records = _record_grandchildren_at_work_removal(monkeypatch, tmp_path)
    with tempfile.TemporaryDirectory(prefix="eosa-wheel-smoke-", dir=tmp_path) as directory:
        with pytest.raises(subprocess.TimeoutExpired):
            smoke_wheels.wheel.run_child(
                [sys.executable, str(tree), str(markers), _TREE_LIMIT],
                cwd=Path(directory),
                timeout=1,
            )
        assert _published(markers), "the tree never reached the timeout path"
        child = int((markers / "child.pid").read_text())
        grandchild = int((markers / "grandchild.pid").read_text())
        with pytest.raises(ProcessLookupError):
            os.kill(child, 0)
        assert _terminated(_process_state(grandchild))
    assert len(records) == 1 and set(records[0]) == {"timeout"}
    assert all(_terminated(state) for state in records[0].values())
    assert _terminated(_process_state(grandchild))


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups")
def test_timeout_survives_a_group_that_holds_only_its_exited_leader(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The command exited, but a process outside its group holds the output pipe open."""
    release, ended, started = (tmp_path / name for name in ("release", "ended", "started"))
    holder = (
        "import sys, time; from pathlib import Path; "
        "Path(sys.argv[4]).touch(); end = time.monotonic() + float(sys.argv[3])\n"
        "while not Path(sys.argv[1]).exists() and time.monotonic() < end: time.sleep(0.01)\n"
        "Path(sys.argv[2]).touch()"
    )
    code = (
        "import subprocess, sys; "
        "subprocess.Popen([sys.executable, '-c', *sys.argv[1:]], start_new_session=True)"
    )
    limit = str(CHILD_LIMIT_SECONDS)
    states: list[str] = []
    original = smoke_wheels.wheel.reap_tree

    def reap_tree(child: subprocess.Popen[bytes]) -> None:
        states.append(_process_state(child.pid))
        original(child)

    monkeypatch.setattr(smoke_wheels.wheel, "reap_tree", reap_tree)
    try:
        # macOS answers EPERM, not success, when every member of the group is a zombie.
        with pytest.raises(subprocess.TimeoutExpired):
            smoke_wheels.wheel.run_child(
                [sys.executable, "-c", code, holder]
                + [str(release), str(ended), limit, str(started)],
                cwd=tmp_path,
                timeout=3,
            )
        assert started.exists() and not ended.exists(), "the pipe was not held open"
        assert len(states) == 1 and states[0].startswith("Z"), "the command had not exited"
    finally:
        release.touch()
        deadline = time.monotonic() + CHILD_LIMIT_SECONDS
        while started.exists() and not ended.exists() and time.monotonic() < deadline:
            time.sleep(0.01)


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups")
@pytest.mark.parametrize("ending", ["success", "failure", "undecodable", "cancelled"])
def test_an_exited_command_leaves_no_grandchild_behind(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ending: str
) -> None:
    """The grandchild holds no pipe, so the command completes while it still runs."""
    marker = tmp_path / "grandchild.pid"
    code = (
        "import subprocess, sys, time; from pathlib import Path\n"
        "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(5)'],"
        " stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
        "Path(sys.argv[1]).write_text(str(child.pid))\n"
        "if sys.argv[2] == 'undecodable': sys.stdout.buffer.write(bytes([255]))\n"
        "raise SystemExit(3 if sys.argv[2] == 'failure' else 0)"
    )
    before: list[str] = []
    original = smoke_wheels.wheel.reap_tree

    def reap_tree(child: subprocess.Popen[bytes]) -> None:
        before.append(_process_state(int(marker.read_text())))
        original(child)

    monkeypatch.setattr(smoke_wheels.wheel, "reap_tree", reap_tree)
    args = [sys.executable, "-c", code, str(marker), ending]
    with smoke_wheels.wheel.smoke_run() as run:
        if ending == "cancelled":

            def cancel(child: subprocess.Popen[bytes], *limits: float) -> None:
                while not _terminated(_process_state(child.pid)):
                    time.sleep(0.01)
                run.stop_requested.set()

            monkeypatch.setattr(smoke_wheels.wheel, "_wait_for_exit", cancel)
        if ending in {"success", "failure"}:
            result = smoke_wheels.wheel.run_child(args, cwd=tmp_path, timeout=CHILD_LIMIT_SECONDS)
            assert result.returncode == (3 if ending == "failure" else 0)
        else:
            error = CancelledError if ending == "cancelled" else UnicodeDecodeError
            with pytest.raises(error):
                smoke_wheels.wheel.run_child(args, cwd=tmp_path, timeout=CHILD_LIMIT_SECONDS)
    assert len(before) == 1 and not _terminated(before[0])
    assert _terminated(_process_state(int(marker.read_text())))


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups")
@pytest.mark.parametrize(
    "fault", ["member alive", "leader alive", "no process table", "failing process table"]
)
def test_a_live_process_keeps_the_work_directory(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    fault: str,
) -> None:
    for name in ("eosa_core", "eosa"):
        (tmp_path / f"{name}-0.0.2-py3-none-any.whl").write_bytes(b"candidate")
    real_killpg = os.killpg

    def refuse(pgid: int, sig: int) -> None:
        if sig == signal.SIGKILL and fault != "leader alive":
            real_killpg(pgid, sig)
        raise PermissionError(errno.EPERM, "Operation not permitted")

    def install(work: Path, venv: Path, wheels: tuple[Path, Path]) -> None:
        seconds = 4 if fault == "leader alive" else 0
        code = f"import os, time; os.close(1); os.close(2); time.sleep({seconds})"
        smoke_wheels.wheel.command([sys.executable, "-c", code], work)

    def live(pgid: int) -> bool:
        return True

    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr(os, "killpg", refuse)
    monkeypatch.setattr(smoke_wheels.wheel, "REAP_SECONDS", 1)
    monkeypatch.setattr(smoke_wheels.wheel, "install_wheels", install)
    if fault == "member alive":
        monkeypatch.setattr(smoke_wheels.wheel, "_has_live_member", live)
        message = "still has a live member after SIGKILL"
    elif fault == "leader alive":
        monkeypatch.setattr(smoke_wheels.wheel, "COMMAND_TIMEOUT", 1)
        message = "is still alive after SIGKILL"
    else:
        if fault == "failing process table":
            (tmp_path / "ps").write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
            (tmp_path / "ps").chmod(0o755)
        monkeypatch.setenv("PATH", str(tmp_path))
        message = "after SIGKILL"
    assert smoke_wheels.main(["--dist", str(tmp_path)]) == 1
    kept = list(tmp_path.glob("eosa-wheel-smoke-*"))
    captured = capsys.readouterr()
    assert len(kept) == 1
    assert captured.err.startswith(f"wheel smoke kept its work directory: {kept[0]}\n")
    assert captured.err.endswith(f"{message}\n") and captured.out == ""


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups")
def test_a_live_process_of_a_failed_run_keeps_the_work_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The first failure owns the result, although the live process belongs to its sibling."""
    for name in ("eosa_core", "eosa"):
        (tmp_path / f"{name}-0.0.2-py3-none-any.whl").write_bytes(b"candidate")
    tree = _write_tree(tmp_path)
    markers = tmp_path / "sibling"

    def fail(cli: Path, work: Path) -> None:
        _wait_for_trees(markers)
        raise smoke_wheels.wheel.SmokeFailure("primary failure")

    def sibling(cli: Path, fixtures: Path, work: Path) -> None:
        _run_tree(tree, markers, work)

    def installed(*args: object) -> None:
        pass

    def refuse(pgid: int, sig: int) -> None:
        if sig == signal.SIGKILL:  # Only then is the leader still unreaped.
            os.kill(pgid, sig)
        raise PermissionError(errno.EPERM, "Operation not permitted")

    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr(os, "cpu_count", lambda: 2)
    monkeypatch.setattr(os, "killpg", refuse)
    monkeypatch.setattr(smoke_wheels.wheel, "REAP_SECONDS", 1)
    monkeypatch.setattr(smoke_wheels.wheel, "install_wheels", installed)
    monkeypatch.setattr(smoke_wheels.wheel, "check_wheel_origins", installed)
    monkeypatch.setattr(smoke_wheels, "_baseline_and_measurement_chain", sibling)
    monkeypatch.setattr(smoke_wheels, "_mcp_surface_pilot", fail)
    assert smoke_wheels.main(["--dist", str(tmp_path)]) == 1
    # The grandchild is really alive here and ends by itself at the limit of the tree.
    kept = list(tmp_path.glob("eosa-wheel-smoke-*"))
    assert len(kept) == 1
    assert capsys.readouterr().err == (
        f"wheel smoke kept its work directory: {kept[0]}\nwheel smoke failed: primary failure\n"
    )


@pytest.fixture
def group(tmp_path: Path) -> Iterator[tuple[subprocess.Popen[bytes], subprocess.Popen[bytes]]]:
    """A group leader and a second member. This process reaps both, so it decides when."""
    args = [sys.executable, "-c", f"import time; time.sleep({CHILD_LIMIT_SECONDS})"]
    with ExitStack() as stack:
        leader = stack.enter_context(subprocess.Popen(args, process_group=0))
        stack.callback(leader.kill)
        member = stack.enter_context(subprocess.Popen(args, process_group=leader.pid))
        stack.callback(member.kill)
        yield leader, member


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups")
def test_reaping_waits_until_an_exited_member_has_left_the_group(
    group: tuple[subprocess.Popen[bytes], subprocess.Popen[bytes]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    leader, member = group
    original = os.killpg
    probes: list[str] = []
    reaped_at = 3

    def killpg(pgid: int, sig: int) -> None:
        if sig == 0:
            probes.append(_process_state(member.pid))
            if len(probes) == reaped_at:
                member.wait(CHILD_LIMIT_SECONDS)
        original(pgid, sig)

    monkeypatch.setattr(smoke_wheels.wheel, "REAP_SECONDS", CHILD_LIMIT_SECONDS)
    monkeypatch.setattr(os, "killpg", killpg)
    smoke_wheels.wheel.reap_tree(leader)
    # No probe of the zombie ended the wait. The probe after it was reaped did.
    assert len(probes) == reaped_at and all(state != "gone" for state in probes)
    assert leader.returncode == member.returncode == -signal.SIGKILL


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups")
@pytest.mark.parametrize("alive", [True, False])
def test_a_refused_group_signal_hides_no_live_member(
    group: tuple[subprocess.Popen[bytes], subprocess.Popen[bytes]],
    monkeypatch: pytest.MonkeyPatch,
    alive: bool,
) -> None:
    """EPERM also means a live member of another user; only that case is a failure."""
    leader, member = group

    def refuse(pgid: int, sig: int) -> None:
        leader.kill()
        raise PermissionError(errno.EPERM, "Operation not permitted")

    if not alive:
        member.kill()
        deadline = time.monotonic() + CHILD_LIMIT_SECONDS
        while not _terminated(_process_state(member.pid)):
            assert time.monotonic() < deadline
            time.sleep(0.01)
    monkeypatch.setattr(os, "killpg", refuse)
    expected = (
        pytest.raises(smoke_wheels.wheel.SmokeFailure, match="live member")
        if alive
        else nullcontext()
    )
    with expected:
        smoke_wheels.wheel.reap_tree(leader)
    assert member.returncode is None


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups")
@pytest.mark.parametrize("answers", ["accept", "refuse", "refuse accept refuse"])
def test_a_member_missed_by_the_group_signal_cannot_stay_unnoticed(
    group: tuple[subprocess.Popen[bytes], subprocess.Popen[bytes]],
    monkeypatch: pytest.MonkeyPatch,
    answers: str,
) -> None:
    """macOS signals a snapshot of the group and misses a member forked at that moment.

    The call is refused if everyone in the snapshot has exited by then.
    """
    leader, member = group
    original = os.killpg
    missed = answers.split()

    def killpg(pgid: int, sig: int) -> None:
        if sig == signal.SIGKILL and missed:
            leader.kill()
            if missed.pop(0) == "refuse":
                raise PermissionError(errno.EPERM, "Operation not permitted")
            return
        original(pgid, sig)
        if sig == signal.SIGKILL:
            member.wait(CHILD_LIMIT_SECONDS)

    monkeypatch.setattr(os, "killpg", killpg)
    if answers == "refuse" or sys.platform == "darwin":
        smoke_wheels.wheel.reap_tree(leader)
        assert member.returncode == -signal.SIGKILL
    else:
        # Linux restarts a fork that a group signal interrupts, so one signal reaches
        # everyone. If that did not hold, the live member would be reported.
        with pytest.raises(smoke_wheels.wheel.SmokeFailure, match="live member"):
            smoke_wheels.wheel.reap_tree(leader)
        assert member.returncode is None


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups")
def test_pilot_failure_reaps_a_running_siblings_grandchildren(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    for name in ("eosa_core", "eosa"):
        (tmp_path / f"{name}-0.0.2-py3-none-any.whl").write_bytes(b"candidate")
    tree = _write_tree(tmp_path)
    sibling_markers = tmp_path / "baseline-measurement-chain"
    grandchildren: list[int] = []

    def fail(cli: Path, work: Path) -> None:
        _wait_for_trees(sibling_markers)
        grandchildren.append(int((sibling_markers / "grandchild.pid").read_text()))
        raise smoke_wheels.wheel.SmokeFailure("primary failure")

    def sibling(cli: Path, fixtures: Path, work: Path) -> None:
        _run_tree(tree, sibling_markers, work)
        (work / "late").touch()

    def installed(*args: object) -> None:
        pass

    monkeypatch.setattr(os, "cpu_count", lambda: 2)
    monkeypatch.setattr(smoke_wheels.wheel, "install_wheels", installed)
    monkeypatch.setattr(smoke_wheels.wheel, "check_wheel_origins", installed)
    monkeypatch.setattr(smoke_wheels, "_baseline_and_measurement_chain", sibling)
    monkeypatch.setattr(smoke_wheels, "_mcp_surface_pilot", fail)
    records = _record_grandchildren_at_work_removal(monkeypatch, tmp_path)
    assert smoke_wheels.main(["--dist", str(tmp_path)]) == 1
    assert len(records) == 1 and set(records[0]) == {"baseline-measurement-chain"}
    assert all(_terminated(state) for state in records[0].values())
    assert len(grandchildren) == 1
    assert _terminated(_process_state(grandchildren[0]))
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == "wheel smoke failed: primary failure\n"
    assert not list(tmp_path.glob("eosa-wheel-smoke-*"))


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups")
@pytest.mark.parametrize("sig", [signal.SIGINT, signal.SIGTERM])
def test_parent_signal_reaps_grandchildren_before_removing_work(
    tmp_path: Path, sig: signal.Signals
) -> None:
    for name in ("eosa_core", "eosa"):
        (tmp_path / f"{name}-0.0.2-py3-none-any.whl").write_bytes(b"candidate")
    tree = _write_tree(tmp_path)
    names = ("baseline-measurement-chain", "mcp-surface")
    markers = [tmp_path / name for name in names]
    with subprocess.Popen(
        [sys.executable, "-c", _GRANDCHILD_SIGNAL_SMOKE, str(tmp_path), str(tree), _TREE_LIMIT],
        cwd=smoke_wheels.wheel.ROOT,
        env={**os.environ, "TMPDIR": str(tmp_path)},
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    ) as process:
        _wait_for_trees(*markers)
        trees = [
            (
                int((directory / "child.pid").read_text()),
                int((directory / "grandchild.pid").read_text()),
            )
            for directory in markers
        ]
        for directory, (child, grandchild) in zip(markers, trees, strict=True):
            _owned_process(grandchild, child, directory)
            _owned_process(child, process.pid, directory)
        process.send_signal(sig)
        stdout, stderr = process.communicate(timeout=CHILD_LIMIT_SECONDS)
        assert process.returncode == -sig, stderr
        assert not stdout
        if sig == signal.SIGTERM:
            assert stderr == ""
        else:
            # Only the interpreter's own SIGINT report; no chained cancellation from this run.
            assert "KeyboardInterrupt" in stderr and "CancelledError" not in stderr
    states = json.loads((tmp_path / "states.json").read_text())
    assert set(states) == set(names) and all(_terminated(state) for state in states.values())
    assert all(_terminated(_process_state(grandchild)) for _, grandchild in trees)
    assert not (tmp_path / "late").exists()
    assert not list(tmp_path.glob("eosa-wheel-smoke-*"))


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups")
@pytest.mark.parametrize("sig", [signal.SIGINT, signal.SIGTERM])
def test_parent_signal_ends_the_registry_smoke_before_removing_work(
    tmp_path: Path, sig: signal.Signals
) -> None:
    (tmp_path / "eosa-0.0.2-py3-none-any.whl").write_bytes(b"candidate")
    tree = _write_tree(tmp_path)
    markers = tmp_path / "registry"
    harness = [str(tmp_path), str(tree), _TREE_LIMIT, "registry"]
    with subprocess.Popen(
        [sys.executable, "-c", _GRANDCHILD_SIGNAL_SMOKE, *harness],
        cwd=smoke_wheels.wheel.ROOT,
        env={**os.environ, "TMPDIR": str(tmp_path)},
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    ) as process:
        _wait_for_trees(markers)
        process.send_signal(sig)
        stdout, stderr = process.communicate(timeout=CHILD_LIMIT_SECONDS)
        assert process.returncode == -sig, stderr
        assert not stdout
    states = json.loads((tmp_path / "states.json").read_text())
    assert set(states) == {"registry"} and _terminated(states["registry"])
    assert _terminated(_process_state(int((markers / "grandchild.pid").read_text())))
    assert not list(tmp_path.glob("eosa-registry-core-smoke-*"))


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups")
def test_an_ignored_interrupt_cannot_report_success(tmp_path: Path) -> None:
    """A parent passes an ignored SIGINT on to a background child; pilots were cancelled."""
    for name in ("eosa_core", "eosa"):
        (tmp_path / f"{name}-0.0.2-py3-none-any.whl").write_bytes(b"candidate")
    tree = _write_tree(tmp_path)
    names = ("baseline-measurement-chain", "mcp-surface")
    markers = [tmp_path / name for name in names]
    with subprocess.Popen(
        [
            sys.executable,
            "-c",
            _GRANDCHILD_SIGNAL_SMOKE,
            str(tmp_path),
            str(tree),
            _TREE_LIMIT,
            "ignore-int",
        ],
        cwd=smoke_wheels.wheel.ROOT,
        env={**os.environ, "TMPDIR": str(tmp_path)},
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    ) as process:
        _wait_for_trees(*markers)
        grandchildren = [int((directory / "grandchild.pid").read_text()) for directory in markers]
        process.send_signal(signal.SIGINT)
        stdout, stderr = process.communicate(timeout=CHILD_LIMIT_SECONDS)
        assert process.returncode == 1, (stdout, stderr)
        assert stdout == ""
        assert stderr == (
            "wheel smoke failed: interrupted by signal 2: the caller's handler ignored it\n"
        )
    assert all(_terminated(_process_state(pid)) for pid in grandchildren)
    states = json.loads((tmp_path / "states.json").read_text())
    assert set(states) == set(names) and all(_terminated(state) for state in states.values())
    assert not list(tmp_path.glob("eosa-wheel-smoke-*"))


def test_child_communication_retries_keep_all_input_and_output(tmp_path: Path) -> None:
    payload = "input" * 65536
    code = (
        "import sys,time; print('ready', flush=True); time.sleep(0.25); "
        "sys.stdout.write(sys.stdin.read()); print('done', file=sys.stderr)"
    )
    result = smoke_wheels.wheel.run_child(
        [sys.executable, "-c", code], cwd=tmp_path, timeout=CHILD_LIMIT_SECONDS, input=payload
    )
    assert result.returncode == 0
    assert result.stdout == "ready\n" + payload
    assert result.stderr == "done\n"


def test_command_without_input_gets_a_closed_stdin(tmp_path: Path) -> None:
    result = smoke_wheels.wheel.run_child(
        [sys.executable, "-c", "import sys; print(sys.stdin.read() == '', sys.stdin.isatty())"],
        cwd=tmp_path,
        timeout=CHILD_LIMIT_SECONDS,
    )
    assert result.returncode == 0
    assert result.stdout == "True False\n"


def test_primary_error_survives_later_cleanup_in_the_same_batch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    both_started = Barrier(2)
    cleanup = Event()
    primary = smoke_wheels.wheel.SmokeFailure("original failure")

    def fail(work: Path) -> None:
        both_started.wait(CHILD_LIMIT_SECONDS)
        raise primary

    def fail_cleanup(work: Path) -> None:
        both_started.wait(CHILD_LIMIT_SECONDS)
        assert cleanup.wait(CHILD_LIMIT_SECONDS)
        raise OSError(errno.EIO, "secondary cleanup")

    def cleanup_first(
        pending: set[Future[None]], *, return_when: str
    ) -> tuple[list[Future[None]], set[Future[None]]]:
        done, remaining = wait(pending, timeout=CHILD_LIMIT_SECONDS, return_when=return_when)
        assert len(done) == 1 and len(remaining) == 1
        cleanup.set()
        assert not wait(remaining, timeout=CHILD_LIMIT_SECONDS).not_done
        # A completed set has no ordering guarantee. Deliver cleanup first.
        return [*remaining, *done], set()

    monkeypatch.setattr(os, "cpu_count", lambda: 2)
    monkeypatch.setattr(smoke_wheels, "wait", cleanup_first)
    with pytest.raises(smoke_wheels.wheel.SmokeFailure) as caught:
        smoke_wheels.run_pilots(tmp_path, (("primary", fail), ("cleanup", fail_cleanup)))
    assert caught.value is primary
    assert caught.value.__notes__ == [f"Secondary failure: OSError (errno {errno.EIO})"]


@pytest.mark.parametrize("stage", ["mkdir", "submit"])
def test_dispatch_error_stops_running_group_before_shutdown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stage: str
) -> None:
    marker = tmp_path / "active.pid"
    release = tmp_path / "release"
    original_mkdir = Path.mkdir
    original_submit = ThreadPoolExecutor.submit
    original_shutdown = ThreadPoolExecutor.shutdown

    def fail_dispatch() -> None:
        deadline = time.monotonic() + CHILD_LIMIT_SECONDS
        while not marker.exists() or not marker.stat().st_size:
            assert time.monotonic() < deadline
            time.sleep(0.01)
        _owned_process(int(marker.read_text()), os.getpid(), marker)
        raise OSError(errno.ENOSPC, "setup failure")

    def mkdir(path: Path, *args: Any, **kwargs: Any) -> None:
        if stage == "mkdir" and path == tmp_path / "second":
            fail_dispatch()
        original_mkdir(path, *args, **kwargs)

    def submit(pool: ThreadPoolExecutor, *args: Any, **kwargs: Any) -> Future[Any]:
        if stage == "submit" and (tmp_path / "second").exists():
            fail_dispatch()
        return original_submit(pool, *args, **kwargs)

    def shutdown(pool: ThreadPoolExecutor, *args: Any, **kwargs: Any) -> None:
        release.touch()
        original_shutdown(pool, *args, **kwargs)

    def first(work: Path) -> None:
        code = (
            "import os,sys,time\nfrom pathlib import Path\n"
            "Path(sys.argv[1]).write_text(str(os.getpid()))\n"
            "end = time.monotonic() + 5\n"
            "while not Path(sys.argv[2]).exists() and time.monotonic() < end: time.sleep(.01)\n"
        )
        smoke_wheels.wheel.command([sys.executable, "-c", code, str(marker), str(release)], work)
        smoke_wheels.wheel.command([sys.executable, "-c", "open('late','w').close()"], work)

    monkeypatch.setattr(os, "cpu_count", lambda: 2)
    monkeypatch.setattr(Path, "mkdir", mkdir)
    monkeypatch.setattr(ThreadPoolExecutor, "submit", submit)
    monkeypatch.setattr(ThreadPoolExecutor, "shutdown", shutdown)
    with pytest.raises(OSError) as caught:
        smoke_wheels.run_pilots(tmp_path, (("first", first), ("second", lambda work: None)))
    assert caught.value.errno == errno.ENOSPC
    assert not (tmp_path / "first/late").exists()
    with pytest.raises(ProcessLookupError):
        os.kill(int(marker.read_text()), 0)


def test_no_process_is_created_after_failure_publication(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    constructor = Event()
    order: list[str] = []
    original = subprocess.Popen

    def fail(work: Path) -> None:
        assert constructor.wait(CHILD_LIMIT_SECONDS)
        raise smoke_wheels.wheel.SmokeFailure("peer failure")

    def launch(work: Path) -> None:
        smoke_wheels.wheel.command([sys.executable, "-c", "pass"], work)

    def pause(*args: Any, **kwargs: Any) -> subprocess.Popen[bytes]:
        constructor.set()
        # Pause inside Popen until the peer requests cancellation. The in-flight
        # constructor must finish before the failure is published to its future.
        assert run.stop_requested.wait(CHILD_LIMIT_SECONDS)
        assert run.first_error is None
        child = cast("subprocess.Popen[bytes]", original(*args, **kwargs))
        order.append("created")
        return child

    monkeypatch.setattr(os, "cpu_count", lambda: 2)
    monkeypatch.setattr(subprocess, "Popen", pause)
    with smoke_wheels.wheel.smoke_run() as run:
        with pytest.raises(smoke_wheels.wheel.SmokeFailure, match="peer failure"):
            smoke_wheels.run_pilots(tmp_path, (("launch", launch), ("failure", fail)))
        assert isinstance(run.first_error, smoke_wheels.wheel.SmokeFailure)
        with pytest.raises(CancelledError):
            launch(tmp_path)
    assert order == ["created"]


def test_final_cleanup_error_keeps_the_original_failure(tmp_path: Path) -> None:
    primary = smoke_wheels.wheel.SmokeFailure("pilot failed")

    def fail(work: Path) -> None:
        raise primary

    def cleanup() -> None:
        raise OSError(errno.EIO, "final cleanup")

    with pytest.raises(smoke_wheels.wheel.SmokeFailure) as caught:
        with smoke_wheels.wheel.smoke_run(), ExitStack() as stack:
            stack.callback(cleanup)
            smoke_wheels.run_pilots(tmp_path, (("only", fail),))
    assert caught.value is primary
    assert caught.value.__notes__ == [f"Secondary failure: OSError (errno {errno.EIO})"]
