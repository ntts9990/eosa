"""Card: wheel-smoke | Paper: installed-artifact verification | Stage: release-quality

Isolate wheel acquisition, installation and package identity checks from CLI pilots.
"""

from __future__ import annotations

import hashlib
import json
import locale
import os
import select
import selectors
import signal
import subprocess
import sys
import tempfile
import time
import tomllib
import urllib.parse
import urllib.request
import zipfile
from collections import deque
from collections.abc import Generator
from concurrent.futures import CancelledError
from contextlib import ExitStack, closing, contextmanager, nullcontext
from contextvars import ContextVar
from email.parser import BytesParser
from pathlib import Path
from threading import Event, Lock, current_thread, main_thread
from typing import Any, cast

ROOT = Path(__file__).resolve().parents[1]
COMMAND_TIMEOUT = 120
REAP_SECONDS = 2
PROCESS_TABLE_TIMEOUT = 10
REGISTRY_INDEX = "https://pypi.org/simple/"
REGISTRY_MAX_BYTES = 16 * 1024 * 1024


class SmokeFailure(Exception):
    """A wheel or installed CLI did not satisfy the release smoke contract."""


class LiveProcessError(SmokeFailure):
    """A command's process group could not be shown to have ended."""


def require(condition: bool, message: str) -> None:
    if not condition:
        raise SmokeFailure(message)


def wheels(dist: Path) -> tuple[Path, Path]:
    require(dist.is_dir(), f"distribution directory is missing: {dist}")
    pairs: list[Path] = []
    for pattern in ("eosa_core-*.whl", "eosa-*.whl"):
        found = sorted(dist.glob(pattern))
        require(len(found) == 1, f"expected one {pattern} in {dist}; found {len(found)}")
        pairs.append(found[0])
    return pairs[0], pairs[1]


class SmokeRun:
    """One invocation shares cancellation across its workers, never across invocations."""

    def __init__(self) -> None:
        self._admission = Lock()
        self.stop_requested = Event()
        self._pending: deque[BaseException] = deque()
        self.first_error: BaseException | None = None
        self._secondary: list[BaseException] = []
        self.interrupt: int | None = None
        self.live_process = False

    def request_interrupt(self, signum: int, frame: object) -> None:
        # A signal can interrupt the thread that holds the admission lock.
        if self.interrupt is None:
            self.interrupt = signum

    def stopped(self) -> bool:
        return self.interrupt is not None or self.stop_requested.is_set()

    @contextmanager
    def admission(self) -> Generator[None, None, None]:
        # Only construction holds this lock. An admitted spawn precedes failure
        # publication. A pending failure closes admission to later spawns.
        with self._admission:
            if self.stopped():
                raise CancelledError()
            yield

    def fail(self, error: BaseException) -> None:
        if isinstance(error, CancelledError) and self.stopped():
            return
        # Preserve arrival order even if two failures wait behind the same spawn.
        self._pending.append(error)
        self.stop_requested.set()
        with self._admission:
            error = self._pending.popleft()
            if self.first_error is None:
                self.first_error = error
            elif error is not self.first_error and all(error is not e for e in self._secondary):
                # A worker and the scheduler may observe the same exception via Future.result().
                self._secondary.append(error)
                detail = f" (errno {error.errno})" if isinstance(error, OSError) else ""
                self.first_error.add_note(f"Secondary failure: {type(error).__name__}{detail}")

    @contextmanager
    def capture_failure(self) -> Generator[None, None, None]:
        try:
            yield
        except BaseException as error:
            self.fail(error)
            raise


_current_run: ContextVar[SmokeRun | None] = ContextVar("wheel_smoke", default=None)


@contextmanager
def smoke_run() -> Generator[SmokeRun, None, None]:
    run = _current_run.get()
    if run is not None:
        yield run
        return
    run = SmokeRun()
    token = _current_run.set(run)
    try:
        with ExitStack() as restore:
            if current_thread() is main_thread():
                for sig in (signal.SIGINT, signal.SIGTERM):
                    previous = signal.signal(sig, run.request_interrupt)
                    restore.callback(signal.signal, sig, previous)
            try:
                yield run
            except BaseException as error:
                if run.first_error is None or error is run.first_error:
                    raise
                # A temporary directory cleanup error must not replace a pilot failure.
                run.fail(error)
                raise run.first_error from error
    finally:
        _current_run.reset(token)
        # Preserve the caller's signal semantics after joining workers and removing work.
        if run.interrupt is not None:
            signal.raise_signal(run.interrupt)
            if sys.exc_info()[1] is None:
                # Still running: the restored handler ignored the signal, which a parent
                # passes on to a background child. Cancelled pilots must not pass.
                raise SmokeFailure(
                    f"interrupted by signal {run.interrupt}: the caller's handler ignored it"
                ) from None


def check_cancelled() -> None:
    run = _current_run.get()
    if run is not None and run.stopped():
        raise CancelledError()


@contextmanager
def work_directory(prefix: str) -> Generator[str, None, None]:
    """A temporary directory that is removed unless a live process may still use it."""
    temporary = tempfile.TemporaryDirectory(prefix=prefix, delete=False)
    run = _current_run.get()
    keep = False
    try:
        yield temporary.name
    except LiveProcessError:
        keep = True
        raise
    finally:
        # Another pilot's failure can own the result, so also ask the run.
        if keep or (run is not None and run.live_process):
            print(f"wheel smoke kept its work directory: {temporary.name}", file=sys.stderr)
        else:
            temporary.cleanup()


def _exchange(
    child: subprocess.Popen[bytes], payload: str | None, timeout: float
) -> tuple[str, str]:
    """Drain both pipes while writing a possibly larger-than-pipe MCP transcript."""
    assert child.stdout is not None and child.stderr is not None
    encoding = locale.getpreferredencoding(False)
    output = {child.stdout.fileno(): bytearray(), child.stderr.fileno(): bytearray()}
    deadline = time.monotonic() + timeout
    with selectors.DefaultSelector() as selector:
        for fd in output:
            selector.register(fd, selectors.EVENT_READ)
        data = memoryview(b"")
        if child.stdin is not None:
            data = memoryview((payload or "").encode(encoding))
            os.set_blocking(child.stdin.fileno(), False)
            selector.register(child.stdin, selectors.EVENT_WRITE)
        while selector.get_map():
            check_cancelled()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise subprocess.TimeoutExpired(child.args, timeout)
            for key, event in selector.select(min(0.1, remaining)):
                if event == selectors.EVENT_WRITE:
                    data = _write_input(child, data, selector)
                elif chunk := os.read(key.fd, 65536):
                    output[key.fd].extend(chunk)
                else:
                    selector.unregister(key.fd)
    _wait_for_exit(child, deadline, timeout)
    check_cancelled()
    return (
        _decode_output(output[child.stdout.fileno()], encoding),
        _decode_output(output[child.stderr.fileno()], encoding),
    )


def _has_exited(child: subprocess.Popen[bytes]) -> bool:
    """Look for the exit without reaping on POSIX, so the PID keeps naming the group."""
    if sys.platform == "darwin":
        # Python 3.12 has no os.waitid on macOS. For a process that has already exited,
        # the registration itself comes back as an ESRCH event.
        exit_event = select.kevent(
            child.pid, select.KQ_FILTER_PROC, select.KQ_EV_ADD, select.KQ_NOTE_EXIT
        )
        with closing(select.kqueue()) as queue:
            return bool(queue.control([exit_event], 1, 0))
    if os.name == "posix":
        options = os.WEXITED | os.WNOWAIT | os.WNOHANG
        return os.waitid(os.P_PID, child.pid, options) is not None
    return child.poll() is not None


def _wait_for_exit(child: subprocess.Popen[bytes], deadline: float, timeout: float) -> None:
    while not _has_exited(child):
        check_cancelled()
        if time.monotonic() >= deadline:
            raise subprocess.TimeoutExpired(child.args, timeout)
        time.sleep(0.005)


def _write_input(
    child: subprocess.Popen[bytes], data: memoryview, selector: selectors.BaseSelector
) -> memoryview:
    assert child.stdin is not None
    try:
        data = data[os.write(child.stdin.fileno(), data) :]
    except BrokenPipeError:
        data = data[:0]
    except BlockingIOError:
        return data
    if not data:
        selector.unregister(child.stdin)
        child.stdin.close()
    return data


def _decode_output(output: bytearray, encoding: str) -> str:
    return output.decode(encoding).replace("\r\n", "\n").replace("\r", "\n")


def _kill_group(pgid: int, deadline: float) -> None:
    """Send SIGKILL to every member. The caller has not reaped the leader yet.

    One signal reaches everyone on Linux, which restarts a fork that a signal interrupts.
    macOS signals a snapshot of the group and can miss a member forked at that moment, so
    signal again until no live member accepts it. A group of zombies answers EPERM there.
    A second refusal is needed: a member can fork and exit while the first one is decided.
    """
    refused = False
    while True:
        try:
            os.killpg(pgid, signal.SIGKILL)
        except ProcessLookupError:
            return
        except PermissionError:
            if refused:
                return
            refused = True
            continue
        refused = False
        if sys.platform != "darwin" or time.monotonic() >= deadline:
            return
        time.sleep(0.005)


def _has_live_member(pgid: int) -> bool:
    """Read the process table: a signal cannot tell a zombie from a live process."""
    try:
        table = subprocess.run(
            ["ps", "-A", "-o", "pgid=", "-o", "stat="],
            capture_output=True,
            text=True,
            check=True,
            timeout=PROCESS_TABLE_TIMEOUT,
            process_group=0,  # A second terminal interrupt must not end this check.
        )
    except (OSError, subprocess.SubprocessError) as error:
        raise LiveProcessError(f"cannot check process group {pgid} after SIGKILL") from error
    rows = (line.split() for line in table.stdout.splitlines())
    return any(row[0] == str(pgid) and not row[1].startswith("Z") for row in rows)


def _wait_for_group(pgid: int, deadline: float) -> None:
    """Return once no live process is left in the group; fail if one outlives the budget.

    What remains is a zombie waiting for its reaper or a process blocked in the kernel.
    Only ESRCH proves that the group is empty. EPERM does not: macOS reports it for a
    group of zombies and also for a live member of another user. The leader is reaped, so
    its group ID can be reused once the group is empty. Only signal 0 is sent here.
    """
    while True:
        try:
            os.killpg(pgid, 0)
        except ProcessLookupError:
            return
        except PermissionError:
            pass
        if time.monotonic() >= deadline:
            break
        time.sleep(0.005)
    # An orphaned zombie can stay for good, for example in a container without an init.
    if _has_live_member(pgid):
        raise LiveProcessError(f"process group {pgid} still has a live member after SIGKILL")


def reap_tree(child: subprocess.Popen[bytes]) -> None:
    """End the command's process group before its work directory can be removed.

    This also covers a command that exited by itself and left a process behind. A
    descendant that moved to its own session or group is outside this group and is missed.
    """
    if child.returncode is not None:
        return  # Already reaped; its PID may belong to another process.
    # The direct child is unreaped, so its PID still names this command's group only.
    # Signal the group before reaping: an unreaped PID cannot have been reused.
    deadline = time.monotonic() + REAP_SECONDS
    if os.name == "posix":
        _kill_group(child.pid, deadline)
    elif child.poll() is None:
        child.kill()
    try:
        child.wait(timeout=REAP_SECONDS)
    except subprocess.TimeoutExpired as error:
        raise LiveProcessError(f"process {child.pid} is still alive after SIGKILL") from error
    if os.name == "posix":
        _wait_for_group(child.pid, deadline)


def run_child(
    args: list[str],
    *,
    cwd: Path,
    timeout: float,
    env: dict[str, str] | None = None,
    input: str | None = None,
) -> subprocess.CompletedProcess[str]:
    """Communicate in bounded intervals so a parent-only signal also stops active children."""
    run = _current_run.get()
    with run.admission() if run is not None else nullcontext():
        child = subprocess.Popen(
            args,
            cwd=cwd,
            env=env,
            # No input is expected: a closed stdin keeps tools non-interactive and never
            # reads the caller's terminal from a background process group.
            stdin=subprocess.PIPE if input is not None else subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            # POSIX: the child leads its own group, so one signal ends its descendants too.
            process_group=0 if os.name == "posix" else -1,
        )
    try:
        try:
            stdout, stderr = _exchange(child, input, timeout)
        finally:
            # Only this worker owns and waits for this direct child. Descendants can hold
            # inherited pipe ends open, so do not drain the pipes again on cancellation.
            reap_tree(child)
        return subprocess.CompletedProcess(args, child.returncode, stdout, stderr)
    except LiveProcessError:
        if run is not None:
            run.live_process = True
        raise
    finally:
        for stream in (child.stdin, child.stdout, child.stderr):
            if stream is not None:
                stream.close()


def command(
    args: list[str],
    cwd: Path,
    *,
    project_environment: Path | None = None,
    registry_only: bool = False,
    siblings_root: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    if registry_only:
        env = {key: value for key, value in env.items() if not key.startswith(("UV_", "PIP_"))}
    for name in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV"):
        env.pop(name, None)
    if project_environment is not None:
        env["UV_PROJECT_ENVIRONMENT"] = str(project_environment)
    if siblings_root is not None:
        env["EOSA_SIBLINGS_ROOT"] = str(siblings_root)
    try:
        return run_child(
            args,
            cwd=cwd,
            env=env,
            timeout=COMMAND_TIMEOUT,
        )
    except subprocess.TimeoutExpired as exc:
        raise SmokeFailure(f"command timed out after {COMMAND_TIMEOUT}s: {args[0]}") from exc


def success(
    args: list[str],
    cwd: Path,
    *,
    project_environment: Path | None = None,
    registry_only: bool = False,
) -> subprocess.CompletedProcess[str]:
    result = command(
        args, cwd, project_environment=project_environment, registry_only=registry_only
    )
    require(
        result.returncode == 0,
        f"command failed ({result.returncode}): {args[0]}: {result.stderr[:500]}",
    )
    return result


def prepare_wheel_environment(work: Path, venv: Path) -> None:
    success(
        [
            "uv",
            "sync",
            "--frozen",
            "--no-default-groups",
            "--no-install-workspace",
            "--project",
            str(ROOT),
            "--python",
            sys.executable,
        ],
        work,
        project_environment=venv,
    )


def install_app_from_local_dist(work: Path, venv: Path, wheels: tuple[Path, Path]) -> None:
    python = venv / "bin/python"
    success(
        [
            "uv",
            "pip",
            "install",
            "--offline",
            "--no-index",
            "--find-links",
            str(wheels[0].parent),
            "--python",
            str(python),
            str(wheels[1]),
        ],
        work,
        project_environment=venv,
    )
    success(["uv", "pip", "check", "--python", str(python)], work, project_environment=venv)


def install_wheels(work: Path, venv: Path, wheels: tuple[Path, Path]) -> None:
    prepare_wheel_environment(work, venv)
    python = venv / "bin/python"
    absent = command(
        [
            str(python),
            "-I",
            "-c",
            "from importlib.metadata import version; print(version('eosa-core'))",
        ],
        work,
        project_environment=venv,
    )
    require(absent.returncode != 0, "core was installed before app dependency resolution")
    install_app_from_local_dist(work, venv, wheels)


class _NoRegistryRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(
        self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str
    ) -> None:
        raise SmokeFailure("registry redirects are not accepted")


def registry_bytes(url: str) -> bytes:
    """Bound release-only registry reads; URLs are restricted to official PyPI hosts."""
    parsed = urllib.parse.urlsplit(url)
    require(
        parsed.scheme == "https" and parsed.netloc in {"pypi.org", "files.pythonhosted.org"},
        "unexpected registry artifact URL",
    )
    opener = urllib.request.build_opener(_NoRegistryRedirects())
    with opener.open(url, timeout=30) as response:
        raw = response.read(REGISTRY_MAX_BYTES + 1)
    require(len(raw) <= REGISTRY_MAX_BYTES, "registry artifact exceeded smoke byte limit")
    return raw


def published_core(work: Path, version: str) -> tuple[Path, dict[str, object]]:
    try:
        return published_core_artifact(work, version)
    except (KeyError, TypeError, ValueError, zipfile.BadZipFile) as exc:
        raise SmokeFailure("invalid published core metadata or archive") from exc


def published_core_artifact(work: Path, version: str) -> tuple[Path, dict[str, object]]:
    url = "https://pypi.org/pypi/eosa-core/" + urllib.parse.quote(version, safe="") + "/json"
    metadata = json.loads(registry_bytes(url))
    require(
        metadata["info"]["name"] == "eosa-core" and metadata["info"]["version"] == version,
        "published core release metadata mismatch",
    )
    choices = [
        item
        for item in metadata["urls"]
        if item["packagetype"] == "bdist_wheel"
        and item["filename"] == f"eosa_core-{version}-py3-none-any.whl"
    ]
    require(len(choices) == 1, "expected one published portable core wheel")
    selected = choices[0]
    raw = registry_bytes(selected["url"])
    digest = hashlib.sha256(raw).hexdigest()
    require(digest == selected["digests"]["sha256"], "published core wheel hash mismatch")
    require(Path(selected["filename"]).name == selected["filename"], "invalid core wheel filename")
    wheel = work / selected["filename"]
    wheel.write_bytes(raw)
    with zipfile.ZipFile(wheel) as archive:
        name = f"eosa_core-{version}.dist-info/METADATA"
        project = BytesParser().parsebytes(archive.read(name))
        require(
            project["Name"] == "eosa-core" and project["Version"] == version,
            "published core wheel metadata mismatch",
        )
    return wheel, {"version": version, "url": selected["url"], "sha256": digest}


def install_registry_core(
    work: Path, venv: Path, app_wheel: Path
) -> tuple[Path, dict[str, object]]:
    """Use app dependency resolution in a fresh venv; no workspace or local core input."""
    success(
        ["uv", "--no-config", "--no-cache", "venv", "--python", sys.executable, str(venv)],
        work,
        registry_only=True,
    )
    python = venv / "bin/python"
    success(
        [
            "uv",
            "--no-config",
            "--no-cache",
            "pip",
            "install",
            "--no-sources",
            "--default-index",
            REGISTRY_INDEX,
            "--python",
            str(python),
            str(app_wheel),
        ],
        work,
        registry_only=True,
    )
    success(
        ["uv", "--no-config", "pip", "check", "--python", str(python)], work, registry_only=True
    )
    resolved = success(
        [
            str(python),
            "-I",
            "-c",
            "from importlib.metadata import version; print(version('eosa-core'))",
        ],
        work,
        registry_only=True,
    )
    core, evidence = published_core(work, resolved.stdout.strip())
    check_wheel_origins(venv, (core, app_wheel))
    return core, evidence


def stale_core_upgrade(work: Path, wheels: tuple[Path, Path]) -> None:
    """Use a synthetic old-version surrogate, not published PyPI bytes."""
    build = tomllib.loads((ROOT / "packages/eosa-core/pyproject.toml").read_text())[
        "build-system"
    ]
    source = work / "stale-core-source"
    package = source / "src/eosa_core"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / "canonical.py").write_text("", encoding="utf-8")
    (source / "pyproject.toml").write_text(
        '[project]\nname = "eosa-core"\nversion = "0.0.1"\n'
        'requires-python = ">=3.12"\n'
        "[build-system]\n"
        f"requires = [{', '.join(json.dumps(requirement) for requirement in build['requires'])}]\n"
        f"build-backend = {json.dumps(build['build-backend'])}\n"
        '[tool.uv.build-backend]\nmodule-name = "eosa_core"\nmodule-root = "src"\n',
        encoding="utf-8",
    )
    dist = work / "stale-core-dist"
    success(
        [
            "uv",
            "build",
            "--offline",
            "--wheel",
            "--no-sources",
            "--project",
            str(source),
            "--out-dir",
            str(dist),
        ],
        work,
    )
    old = list(dist.glob("eosa_core-0.0.1-*.whl"))
    require(len(old) == 1, "stale-core surrogate wheel missing")
    venv = work / "stale-venv"
    prepare_wheel_environment(work, venv)
    python = venv / "bin/python"
    success(
        ["uv", "pip", "install", "--offline", "--no-deps", "--python", str(python), str(old[0])],
        work,
        project_environment=venv,
    )
    missing = command(
        [str(python), "-I", "-c", "from eosa_core.canonical import safe_integer_value"],
        work,
    )
    require(missing.returncode != 0, "stale-core surrogate unexpectedly has the new API")
    install_app_from_local_dist(work, venv, wheels)
    check_wheel_origins(venv, wheels)
    success([str(venv / "bin/eosa"), "--help"], work)


def check_wheel_origins(venv: Path, wheels: tuple[Path, Path]) -> None:
    """Check installed versions and package bytes, including a resolved core wheel."""
    site = (
        venv / "lib" / f"python{sys.version_info.major}.{sys.version_info.minor}" / "site-packages"
    )
    for distribution, wheel in zip(("eosa_core", "eosa"), wheels, strict=True):
        with zipfile.ZipFile(wheel) as archive:
            metadata_name = next(
                name for name in archive.namelist() if name.endswith(".dist-info/METADATA")
            )
            metadata = BytesParser().parsebytes(archive.read(metadata_name))
            version = metadata["Version"]
            records = list(site.glob(f"{distribution}-*.dist-info"))
            require(
                len(records) == 1 and records[0].name == f"{distribution}-{version}.dist-info",
                f"installed {distribution} version differs from built wheel",
            )
            installed = BytesParser().parsebytes((records[0] / "METADATA").read_bytes())
            require(
                installed["Name"] == metadata["Name"]
                and installed["Version"] == version
                and installed.get_all("Requires-Dist") == metadata.get_all("Requires-Dist"),
                f"installed {distribution} metadata differs from built wheel",
            )
            members = [
                name
                for name in archive.namelist()
                if name.startswith(f"{distribution}/") and not name.endswith("/")
            ]
            require(bool(members), f"built {distribution} has no package members")
            for name in members:
                require(
                    (site / name).read_bytes() == archive.read(name),
                    f"installed {distribution} bytes differ from built wheel",
                )
        if distribution == "eosa":
            origin: object = json.loads((records[0] / "direct_url.json").read_text())
            require(isinstance(origin, dict), "invalid eosa origin record")
            record = cast(dict[str, object], origin)
            require(
                record.get("url") == wheel.as_uri() and "dir_info" not in record,
                "eosa was not installed from its built wheel",
            )
