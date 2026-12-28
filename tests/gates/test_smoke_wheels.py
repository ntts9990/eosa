"""The wheel smoke gate fails visibly when installation inputs or CLI output drift."""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

import pytest
from _child_limit import CHILD_LIMIT_SECONDS

from scripts import preflight, smoke_wheels

# Far below the 50 seconds that a held command lives, so a missed command fails the test.
STOP_SECONDS = 20
# The checkout's own `_smoke`, with an empty installation and every pilot replaced by two
# commands. Each command locks a file of its own, so a held lock is a live command: the system
# frees it when the process ends, even if nobody has reaped the process yet.
STOP_DRIVER = """
import linecache, signal, sys, threading, time
from pathlib import Path
signal.signal(signal.SIGINT, signal.default_int_handler)  # a background job inherits "ignore"
sys.path.insert(0, sys.argv[1])
from scripts import smoke_wheels as smoke
trial = Path(sys.argv[2])
HOLD = (
    "import fcntl, os, sys, time; from pathlib import Path; trial = Path(sys.argv[1]); "
    "held = (trial / f'lock-{os.getpid()}').open('w'); fcntl.flock(held, fcntl.LOCK_EX); "
    "end = time.monotonic() + 50\\n"
    "while not (trial / 'release').exists() and time.monotonic() < end: time.sleep(0.01)"
)
def pilot(*args):
    for _ in range(2):
        smoke.wheel.success([sys.executable, "-c", HOLD, str(trial)], trial)
for name in [name for name in vars(smoke) if name.startswith("_") and "pilot" in name]:
    setattr(smoke, name, pilot)
smoke._pin_cli_pilot = lambda *args: None
smoke.wheel.stale_core_upgrade = pilot
smoke.wheel.wheels = lambda dist: (dist, dist)
smoke.wheel.install_wheels = smoke.wheel.check_wheel_origins = lambda *args: None
def interrupt_the_loop_condition(frame, event, arg):
    if frame.f_code.co_name != "_finish_despite_interrupts":
        return None
    line = linecache.getline(frame.f_code.co_filename, frame.f_lineno)
    running = len(list(trial.glob("lock-*"))) == smoke.PILOT_WORKERS
    if event == "line" and "while not ended" in line and running:
        (trial / "forced").touch()
        signal.raise_signal(signal.SIGINT)
    return interrupt_the_loop_condition
def interrupted_start(thread, start=threading.Thread.start):
    start(thread)
    if threading.current_thread() is threading.main_thread():
        end = time.monotonic() + 2  # as if the system did not schedule this thread
        while len(list(trial.glob("lock-*"))) < smoke.PILOT_WORKERS and time.monotonic() < end:
            time.sleep(0.01)
        (trial / "forced").touch()
        signal.raise_signal(signal.SIGINT)
if sys.argv[3:] == ["loop"]:
    sys.settrace(interrupt_the_loop_condition)
elif sys.argv[3:] == ["start"]:
    threading.Thread.start = interrupted_start
raise SystemExit(smoke.main(["--dist", str(trial)]))
"""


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

    monkeypatch.setattr(smoke_wheels.wheel.subprocess, "run", timeout)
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

    monkeypatch.setattr(smoke_wheels.wheel.subprocess, "run", response)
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

    monkeypatch.setattr(smoke_wheels.wheel.subprocess, "run", record)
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

    monkeypatch.setattr(smoke_wheels.wheel.subprocess, "run", record)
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

    monkeypatch.setattr(smoke_wheels.wheel.subprocess, "run", response)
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


def _until(condition: Callable[[], bool], what: str, seconds: int = CHILD_LIMIT_SECONDS) -> None:
    end = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < end, f"timed out waiting for {what}"
        time.sleep(0.01)


def _live_commands(trial: Path) -> int:
    live = 0
    for path in trial.glob("lock-*"):
        with path.open() as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                live += 1
    return live


@pytest.fixture
def stop_driver(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[list[str], Path, Path]:
    trial = tmp_path / "trial"
    temporary = tmp_path / "temporary"
    trial.mkdir()
    temporary.mkdir()
    monkeypatch.setenv("TMPDIR", str(temporary))
    driver = tmp_path / "driver.py"
    driver.write_text(STOP_DRIVER, encoding="utf-8")
    return [sys.executable, str(driver), str(smoke_wheels.wheel.ROOT), str(trial)], trial, temporary


@pytest.mark.parametrize("earlier_fails_first", [True, False])
def test_two_pilot_failures_are_reported_in_list_order(
    earlier_fails_first: bool,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    started = {name: tmp_path / f"{name}-started" for name in ("earlier", "later")}
    failing = tmp_path / "failing"

    def fail(name: str, other: str, first: bool) -> Callable[[Path], None]:
        def pilot(own: Path) -> None:
            started[name].touch()
            _until(started[other].exists if first else failing.exists, "the other pilot")
            if first:
                failing.touch()
            else:
                time.sleep(0.1)
            raise smoke_wheels.wheel.SmokeFailure(f"{name} broke")

        return pilot

    def smoke(dist: Path) -> None:
        with tempfile.TemporaryDirectory(dir=tmp_path) as work:
            smoke_wheels.run_pilots(
                Path(work),
                [
                    fail("earlier", "later", earlier_fails_first),
                    fail("later", "earlier", not earlier_fails_first),
                ],
            )

    monkeypatch.setattr(smoke_wheels, "_smoke", smoke)
    assert smoke_wheels.main(["--dist", str(tmp_path)]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == (
        "wheel smoke failed: earlier broke\n"
        "another pilot also failed: SmokeFailure('later broke')\n"
    )


def test_pilot_failure_waits_for_running_commands_and_starts_no_later_pilot(
    tmp_path: Path,
) -> None:
    started, failing, finished = (tmp_path / name for name in ("started", "failing", "finished"))
    code = (
        "import sys, time; from pathlib import Path; own, *paths = map(Path, sys.argv[1:]); "
        "paths[0].touch(); end = time.monotonic() + 50\n"
        "while not paths[1].exists() and time.monotonic() < end: time.sleep(0.01)\n"
        "time.sleep(0.3); (own / 'result').write_text('kept'); paths[2].touch()"
    )
    later: list[Path] = []

    def running(own: Path) -> None:
        paths = (str(path) for path in (own, started, failing, finished))
        smoke_wheels.wheel.success([sys.executable, "-c", code, *paths], own)

    def broken(own: Path) -> None:
        _until(started.exists, "the running command")
        failing.touch()
        raise smoke_wheels.wheel.SmokeFailure("broken pilot")

    work = tmp_path / "work"
    work.mkdir()
    pilots = [running, broken, *[later.append] * (3 * smoke_wheels.PILOT_WORKERS)]
    pilots[2:2] = [running] * (smoke_wheels.PILOT_WORKERS - 2)
    with pytest.raises(smoke_wheels.wheel.SmokeFailure, match="broken pilot") as caught:
        smoke_wheels.run_pilots(work, pilots)
    assert finished.exists()
    assert not hasattr(caught.value, "__notes__")
    assert later == []


@pytest.mark.parametrize("stop", [subprocess.TimeoutExpired("smoke", 0), KeyboardInterrupt()])
def test_preflight_stop_leaves_no_wheel_command(
    stop: BaseException,
    stop_driver: tuple[list[str], Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    argv, trial, _ = stop_driver

    class StoppedWait(subprocess.Popen[bytes]):
        def wait(self, timeout: float | None = None) -> int:
            if timeout is None:
                return super().wait()
            _until(lambda: _live_commands(trial) == smoke_wheels.PILOT_WORKERS, "the commands")
            raise stop

    monkeypatch.setattr(preflight.subprocess, "Popen", StoppedWait)
    step = preflight.Step("wheel_smoke", tuple(argv), 600)
    status, _, _ = preflight._execute_step(step, trial)  # pyright: ignore[reportPrivateUsage]
    assert status in {"timed_out", "interrupted"}
    _until(lambda: _live_commands(trial) == 0, "the killed commands", STOP_SECONDS)
    assert len(list(trial.glob("lock-*"))) == smoke_wheels.PILOT_WORKERS


def test_every_command_goes_through_the_interruptible_owner() -> None:
    source = Path(smoke_wheels.__file__).read_text(encoding="utf-8")
    assert re.search(r"^\s*(import|from) subprocess", source, re.MULTILINE) is None


def test_interrupt_refuses_commands_until_the_task_ended_and_not_after(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    refused = threading.Event()

    def task() -> None:
        _until(lambda: smoke_wheels.wheel.interrupted, "the interrupt")
        with pytest.raises(smoke_wheels.wheel.SmokeFailure, match="interrupted"):
            smoke_wheels.wheel.command([sys.executable, "-c", ""], tmp_path)
        refused.set()

    class Clock:
        @staticmethod
        def sleep(seconds: float) -> None:
            main = threading.current_thread() is threading.main_thread()
            if main and not smoke_wheels.wheel.interrupted:
                raise KeyboardInterrupt

    monkeypatch.setattr(smoke_wheels, "time", Clock)
    with pytest.raises(KeyboardInterrupt):
        smoke_wheels._finish_despite_interrupts(task)  # pyright: ignore[reportPrivateUsage]
    assert refused.is_set()
    assert smoke_wheels.wheel.command([sys.executable, "-c", ""], tmp_path).returncode == 0


@pytest.mark.parametrize("leak", ["", "md", "html", "refusal"])
def test_report_pilot_rejects_a_path_of_the_installed_package(
    leak: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cli, work = tmp_path / "smoke/venv/bin/eosa", tmp_path / "smoke/pilot-00"
    work.mkdir(parents=True)
    installed = str(cli.parents[1] / "lib/python/site-packages/eosa/cli/statistics_report.py")

    def saved(cli: Path, args: list[str], output: Path, cwd: Path) -> dict[str, object]:
        output.write_text("{}", encoding="utf-8")
        condition = {"next_action": "COLLECT_MORE_CASES"}
        detail = {"goal": "judge_reliability", "conditions": [condition]}
        return {"report_binding": {}, "refusal_details": [detail]}

    def command(args: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
        if (work / "report-ledger.json").read_text(encoding="utf-8") != "{}":
            error = "INPUT_BINDING_MISMATCH" + installed * (leak == "refusal")
            return subprocess.CompletedProcess(args, smoke_wheels.EVIDENCE_ERROR_EXIT, "", error)
        report = "<!doctype html>" * (args[-1] == "html") + installed * (leak == args[-1])
        report += "INSUFFICIENT_CASES merge_authorized: false"
        return subprocess.CompletedProcess(args, 0, report, "")

    monkeypatch.setattr(smoke_wheels, "_cli_json", saved)
    monkeypatch.setattr(smoke_wheels.wheel, "command", command)
    pilot = smoke_wheels._statistics_report_pilot  # pyright: ignore[reportPrivateUsage]
    if not leak:
        pilot(cli, work)
        return
    expected = "changed ledger file bytes" if leak == "refusal" else f"failed its {leak} projection"
    with pytest.raises(smoke_wheels.wheel.SmokeFailure, match=expected):
        pilot(cli, work)


@pytest.mark.parametrize("leak", [False, True])
def test_measurement_pilot_rejects_a_path_of_the_installed_package(
    leak: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cli, work = tmp_path / "smoke/venv/bin/eosa", tmp_path / "smoke/pilot-00"
    work.mkdir(parents=True)

    class FirstRefusalAccepted(Exception):
        pass

    def saved(cli: Path, args: list[str], output: Path, cwd: Path) -> dict[str, object]:
        if args[0] == "statistics-judge":
            raise FirstRefusalAccepted
        output.write_text("{}", encoding="utf-8")
        return {"input_identity": "sha256:" + hashlib.sha256(b"{}").hexdigest()}

    def command(args: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
        diagnostic = {"reason": "INVALID_ARGUMENTS_SEE_HELP"}
        if leak:
            diagnostic["module"] = str(cli.parents[1] / "lib/python/site-packages/eosa/cli/x.py")
        return subprocess.CompletedProcess(
            args, smoke_wheels.EVIDENCE_ERROR_EXIT, "", json.dumps(diagnostic)
        )

    monkeypatch.setattr(smoke_wheels, "_cli_json", saved)
    monkeypatch.setattr(smoke_wheels.wheel, "command", command)
    with pytest.raises(smoke_wheels.wheel.SmokeFailure if leak else FirstRefusalAccepted):
        smoke_wheels._statistics_measurement_pilot(  # pyright: ignore[reportPrivateUsage]
            cli, work
        )


def test_no_check_searches_only_for_the_directory_of_one_pilot() -> None:
    source = Path(smoke_wheels.__file__).read_text(encoding="utf-8")
    assert re.findall(r"str\((?:work|own)\) (?:not )?in .*", source) == []


def test_second_interrupt_inside_the_first_handler_does_not_end_the_wait(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    finished = threading.Event()

    class Wheel:
        value = False
        missed = 0

        @property
        def interrupted(self) -> bool:
            return self.value

        @interrupted.setter
        def interrupted(self, value: bool) -> None:
            if value and not self.missed:
                self.missed = 1
                raise KeyboardInterrupt
            self.value = value

    class Clock:
        @staticmethod
        def sleep(seconds: float) -> None:
            if threading.current_thread() is threading.main_thread() and not fake.missed:
                raise KeyboardInterrupt

    fake = Wheel()

    def task() -> None:
        _until(lambda: fake.interrupted, "the interrupt")
        time.sleep(0.2)
        finished.set()

    monkeypatch.setattr(smoke_wheels, "wheel", fake)
    monkeypatch.setattr(smoke_wheels, "time", Clock)
    with pytest.raises(KeyboardInterrupt):
        smoke_wheels._finish_despite_interrupts(task)  # pyright: ignore[reportPrivateUsage]
    assert finished.is_set() and fake.missed == 1


def test_interrupt_of_the_loop_condition_and_a_later_one_wait_for_every_command(
    stop_driver: tuple[list[str], Path, Path],
) -> None:
    argv, trial, temporary = stop_driver
    process = subprocess.Popen([*argv, "loop"], start_new_session=True, stderr=subprocess.PIPE)
    try:
        _until((trial / "forced").exists, "the interrupt of the loop condition")
        for _ in range(2):
            time.sleep(0.5)
            assert process.poll() is None and len(list(temporary.iterdir())) == 1
            assert _live_commands(trial) == smoke_wheels.PILOT_WORKERS
            process.send_signal(signal.SIGINT)
        time.sleep(0.5)
        assert process.poll() is None and len(list(temporary.iterdir())) == 1
        (trial / "release").touch()
        process.communicate(timeout=STOP_SECONDS)
    finally:
        (trial / "release").touch()
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()
    assert process.returncode == -signal.SIGINT
    assert _live_commands(trial) == 0 and list(temporary.iterdir()) == []


@pytest.mark.parametrize("repeated", [False, True])
def test_interrupt_while_the_thread_starts_meets_no_running_command(
    repeated: bool, stop_driver: tuple[list[str], Path, Path]
) -> None:
    argv, trial, temporary = stop_driver
    process = subprocess.Popen([*argv, "start"], start_new_session=True, stderr=subprocess.PIPE)
    try:
        _until((trial / "forced").exists, "the interrupt of the thread start")
        time.sleep(0.5)
        if repeated and process.poll() is None:
            process.send_signal(signal.SIGINT)
        process.communicate(timeout=STOP_SECONDS)
        assert _live_commands(trial) == 0
    finally:
        (trial / "release").touch()
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()
    assert process.returncode == -signal.SIGINT
    assert list(trial.glob("lock-*")) == [] and list(temporary.iterdir()) == []


@pytest.mark.parametrize(("to_group", "gap"), [(True, 0.0), (False, 0.2), (False, 0.0)])
def test_interrupt_ends_every_command_before_the_work_directory_goes(
    to_group: bool, gap: float, stop_driver: tuple[list[str], Path, Path]
) -> None:
    argv, trial, temporary = stop_driver
    process = subprocess.Popen(argv, start_new_session=True, stderr=subprocess.PIPE)
    try:
        _until(lambda: _live_commands(trial) == smoke_wheels.PILOT_WORKERS, "the commands")
        if to_group:  # what a terminal does on Ctrl-C
            os.killpg(process.pid, signal.SIGINT)
        else:
            for _ in range(4):  # an impatient user must not remove files in use
                process.send_signal(signal.SIGINT)
                time.sleep(gap)
            for _ in range(20):
                time.sleep(0.02)
                assert _live_commands(trial) == smoke_wheels.PILOT_WORKERS
                assert process.poll() is None and len(list(temporary.iterdir())) == 1
            (trial / "release").touch()
        _, stderr = process.communicate(timeout=STOP_SECONDS)
    finally:
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()
    assert process.returncode == -signal.SIGINT
    assert stderr.rstrip().endswith(b"KeyboardInterrupt")
    assert _live_commands(trial) == 0
    assert list(temporary.iterdir()) == []
    assert len(list(trial.glob("lock-*"))) == smoke_wheels.PILOT_WORKERS
