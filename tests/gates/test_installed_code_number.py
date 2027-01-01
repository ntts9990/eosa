"""The number in `eosa --version` names the installed files as they are, or it is unknown.

These tests build wheels from the repository and install them with uv and pip.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import re
import shutil
import socket
import subprocess
import sysconfig
import tomllib
import venv
import zipfile
from collections.abc import Callable
from pathlib import Path

import pytest
from _repo_paths import repo_root

from eosa.cli import installed_code

ROOT = repo_root(Path(__file__).resolve())
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
CORE = Path("packages/eosa-core")
APP_CODE = Path("src/eosa/cli/render.py")
APP_DATA = Path("contracts/capabilities.v1.schema.json")
CORE_CODE = CORE / "src/eosa_core/seal.py"
UNKNOWN = f"eosa {VERSION} (code unknown)"
Wheels = tuple[Path, Path]


def _run(args: list[str], cwd: Path, **extra: str) -> subprocess.CompletedProcess[str]:
    env = {
        name: value
        for name, value in os.environ.items()
        if name not in {"PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV"}
    }
    # A command that waits for a pipe must fail the test, not stop the test run.
    return subprocess.run(
        args,
        cwd=cwd,
        env={**env, **extra},
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )


def _success(args: list[str], cwd: Path) -> None:
    result = _run(args, cwd)
    assert result.returncode == 0, result.stderr


def _copy_source(target: Path) -> Path:
    """Copy only what the two distributions are built from."""
    target.mkdir()
    for name in ("pyproject.toml", "uv.lock", "README.md", "LICENSE", "NOTICE"):
        shutil.copy(ROOT / name, target / name)
    ignored = shutil.ignore_patterns("__pycache__")
    for name in ("src", "contracts", "skills", "packages"):
        shutil.copytree(ROOT / name, target / name, symlinks=True, ignore=ignored)
    return target


def _build(source: Path) -> Wheels:
    out = source / "dist"
    _success(
        ["uv", "build", "--offline", "--wheel", "--all-packages", "--out-dir", str(out)], source
    )
    (core,) = out.glob("eosa_core-*.whl")
    (app,) = out.glob("eosa-*.whl")
    return core, app


def _expected(wheels: Wheels, edited: dict[str, bytes] | None = None) -> str:
    """Compute the documented rule from the packed files, not from any RECORD."""
    lines: dict[str, str] = {}
    for wheel in wheels:
        with zipfile.ZipFile(wheel) as archive:
            for name in archive.namelist():
                if name.startswith(("eosa/", "eosa_core/")) and not name.endswith("/"):
                    data = (edited or {}).get(name, archive.read(name))
                    lines[name] = f"{hashlib.sha256(data).hexdigest()}  {name}\n"
    digest = hashlib.sha256("".join(lines[name] for name in sorted(lines)).encode()).hexdigest()
    return f"eosa {VERSION} (code {digest[:12]})"


class Installation:
    """One virtual environment that borrows only the third-party packages of this run."""

    def __init__(self, folder: Path, *, with_pip: bool = False) -> None:
        venv.create(folder, with_pip=with_pip, symlinks=True)
        self.folder = folder
        (self.site,) = folder.glob("lib/python*/site-packages")
        borrowed = sysconfig.get_path("purelib")
        (self.site / "third-party.pth").write_text(f"{borrowed}\n", encoding="utf-8")

    @property
    def python(self) -> str:
        return str(self.folder / "bin/python")

    def uv(self, *arguments: str | Path) -> Installation:
        # A hard link would let a test damage the uv cache.
        options = ["--offline", "--no-deps", "--link-mode", "copy", "--python", self.python]
        _success(["uv", "pip", "install", *options, *map(str, arguments)], self.folder)
        return self

    def pip(self, *wheels: Path) -> Installation:
        options = ["--disable-pip-version-check", "--no-index", "--no-deps"]
        _success([self.python, "-m", "pip", "install", *options, *map(str, wheels)], self.folder)
        return self

    def record(self, distribution: str) -> Path:
        return self.site / f"{distribution}-{VERSION}.dist-info/RECORD"

    def version(self, **extra: str) -> str:
        result = _run([self.python, "-m", "eosa.cli.main", "--version"], self.folder, **extra)
        assert (result.returncode, result.stderr) == (0, "")
        assert result.stdout.endswith("\n") and result.stdout.count("\n") == 1
        return result.stdout.removesuffix("\n")


@pytest.fixture(scope="module")
def source(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return _copy_source(tmp_path_factory.mktemp("source") / "eosa")


@pytest.fixture(scope="module")
def wheels(source: Path) -> Wheels:
    return _build(source)


@pytest.fixture(scope="module")
def changed(tmp_path_factory: pytest.TempPathFactory) -> dict[Path, Wheels]:
    """Build one pair of wheels for each single changed file."""
    folder = tmp_path_factory.mktemp("changed")
    result: dict[Path, Wheels] = {}
    for index, path in enumerate((APP_CODE, APP_DATA, CORE_CODE)):
        copy = _copy_source(folder / str(index))
        with (copy / path).open("a", encoding="utf-8") as stream:
            stream.write("\n")
        result[path] = _build(copy)
    return result


@pytest.fixture(scope="module")
def installed(tmp_path_factory: pytest.TempPathFactory, wheels: Wheels) -> Installation:
    result = Installation(tmp_path_factory.mktemp("installed") / "venv").uv(*wheels)
    assert result.version() == _expected(wheels)
    return result


def test_one_package_gives_one_number_with_uv_and_with_pip(
    tmp_path: Path, installed: Installation, wheels: Wheels
) -> None:
    by_pip = Installation(tmp_path / "venv", with_pip=True).pip(*wheels)
    assert "eosa/__pycache__/" in by_pip.record("eosa").read_text(encoding="utf-8")
    assert "eosa/__pycache__/" not in installed.record("eosa").read_text(encoding="utf-8")
    assert re.fullmatch(rf"eosa {re.escape(VERSION)} \(code [0-9a-f]{{12}}\)", _expected(wheels))
    assert installed.version() == by_pip.version() == _expected(wheels)


def test_source_archives_give_the_number_of_the_wheels(
    tmp_path: Path, source: Path, wheels: Wheels
) -> None:
    out = tmp_path / "archives"
    _success(
        ["uv", "build", "--offline", "--sdist", "--all-packages", "--out-dir", str(out)], source
    )
    archives = sorted(out.glob("*.tar.gz"))
    assert len(archives) == len(wheels)
    assert Installation(tmp_path / "venv").uv(*archives).version() == _expected(wheels)


def test_installation_from_git_gives_the_number_of_the_wheels(
    tmp_path: Path, source: Path, wheels: Wheels
) -> None:
    clone = tmp_path / "repository"
    shutil.copytree(source, clone, symlinks=True, ignore=shutil.ignore_patterns("dist"))
    identity = ["-c", "user.name=test", "-c", "user.email=test@example.invalid"]
    _success(["git", "init", "--quiet"], clone)
    _success(["git", "add", "--all"], clone)
    _success(["git", *identity, "commit", "--quiet", "--no-gpg-sign", "-m", "test"], clone)
    url = f"git+{clone.as_uri()}"
    from_git = Installation(tmp_path / "venv").uv(url, f"{url}#subdirectory={CORE.as_posix()}")
    direct_url = from_git.record("eosa").with_name("direct_url.json").read_text(encoding="utf-8")
    assert '"vcs":"git"' in direct_url.replace(" ", "")
    assert from_git.version() == _expected(wheels)


def test_one_changed_file_in_either_package_gives_another_number(
    tmp_path: Path, wheels: Wheels, changed: dict[Path, Wheels]
) -> None:
    lines = {_expected(wheels)}
    for index, pair in enumerate(changed.values()):
        line = Installation(tmp_path / str(index)).uv(*pair).version()
        assert line == _expected(pair)
        lines.add(line)
    assert len(lines) == len(changed) + 1


def test_a_mixed_pair_has_its_own_number(
    tmp_path: Path, wheels: Wheels, changed: dict[Path, Wheels]
) -> None:
    pair = (changed[CORE_CODE][0], changed[APP_CODE][1])
    line = Installation(tmp_path / "venv").uv(*pair).version()
    assert line == _expected(pair)
    assert line not in {_expected(wheels), *map(_expected, changed.values())}


def test_the_first_copy_on_the_path_is_the_one_that_is_named(
    tmp_path: Path, installed: Installation, changed: dict[Path, Wheels]
) -> None:
    first = tmp_path / "first"
    installed.uv("--target", first, *changed[APP_CODE])
    assert installed.version(PYTHONPATH=str(first)) == _expected(changed[APP_CODE])


def test_editable_installation_is_unknown(tmp_path: Path, source: Path, wheels: Wheels) -> None:
    both = Installation(tmp_path / "both").uv("-e", source, "-e", source / CORE)
    assert both.version() == UNKNOWN
    core_only = Installation(tmp_path / "core").uv(wheels[1], "-e", source / CORE)
    assert core_only.version() == UNKNOWN


def test_source_folder_is_unknown_beside_an_installed_copy(
    installed: Installation, source: Path
) -> None:
    path = os.pathsep.join((str(source / "src"), str(source / CORE / "src")))
    assert installed.version(PYTHONPATH=path) == UNKNOWN


def test_source_folder_without_any_installed_copy_has_no_version(
    tmp_path: Path, source: Path
) -> None:
    third_party = tmp_path / "third-party"
    third_party.mkdir()
    for path in Path(sysconfig.get_path("purelib")).iterdir():
        if not path.name.startswith(("eosa", "_eosa")):
            (third_party / path.name).symlink_to(path)
    alone = Installation(tmp_path / "venv")
    (alone.site / "third-party.pth").write_text(f"{third_party}\n", encoding="utf-8")
    path = os.pathsep.join((str(source / "src"), str(source / CORE / "src")))
    assert alone.version(PYTHONPATH=path) == "eosa unknown (code unknown)"


def _package_rows(record: str) -> list[int]:
    rows = record.splitlines()
    return [index for index, row in enumerate(rows) if row.startswith(("eosa/", "eosa_core/"))]


def _without_last_file(record: str) -> str:
    rows = record.splitlines(keepends=True)
    del rows[_package_rows(record)[-1]]
    return "".join(rows)


def _cut_inside_a_row(record: str) -> str:
    return record[: record.index("sha256=") + 20]


def _repeated_file(record: str) -> str:
    return record + record.splitlines()[_package_rows(record)[0]] + "\n"


def _without_hashes(record: str) -> str:
    return re.sub(r"sha256=[^,]*", "", record)


def _with_other_hashes(record: str) -> str:
    return record.replace("sha256=", "sha384=")


DAMAGE: dict[str, Callable[[str], str]] = {
    "empty": lambda _: "",
    "not-a-record": lambda _: "\x00\x01 no record \n",
    "open-quote": lambda record: '"' + record,
    "cut-inside-a-row": _cut_inside_a_row,
    "lost-row": _without_last_file,
    "repeated-row": _repeated_file,
    "row-without-size": lambda record: re.sub(r",\d+\n", "\n", record, count=1),
    "row-without-hash": lambda record: record + "eosa/absent.py,,\n",
    "no-hashes": _without_hashes,
    "other-hash-algorithm": _with_other_hashes,
}


@pytest.fixture
def original(installed: Installation) -> dict[Path, bytes]:
    """Give the intact records, so that a test can put them back."""
    return {path: path.read_bytes() for path in map(installed.record, ("eosa", "eosa_core"))}


@pytest.mark.parametrize("distribution", ["eosa", "eosa_core"])
def test_missing_record_is_unknown(
    distribution: str, installed: Installation, original: dict[Path, bytes]
) -> None:
    record = installed.record(distribution)
    record.unlink()
    try:
        assert installed.version() == UNKNOWN
    finally:
        record.write_bytes(original[record])


@pytest.mark.parametrize("damage", DAMAGE)
def test_damaged_or_hash_free_record_is_unknown(
    damage: str, installed: Installation, original: dict[Path, bytes]
) -> None:
    # Damage one distribution; the other one is intact and must not be enough.
    record = installed.record("eosa_core" if damage == "no-hashes" else "eosa")
    text = original[record].decode("utf-8")
    assert DAMAGE[damage](text) != text
    record.write_text(DAMAGE[damage](text), encoding="utf-8")
    try:
        assert installed.version() == UNKNOWN
    finally:
        record.write_bytes(original[record])


@pytest.fixture
def own(tmp_path: Path, wheels: Wheels) -> Installation:
    """Give one installation that a test can damage."""
    return Installation(tmp_path / "venv").uv(*wheels)


def test_an_edited_file_gives_another_number(own: Installation, wheels: Wheels) -> None:
    lines = {_expected(wheels)}
    edited: dict[str, bytes] = {}
    for name in ("eosa/cli/render.py", "eosa/_contracts/read.v2.schema.json", "eosa_core/seal.py"):
        original = (own.site / name).read_bytes()
        edited[name] = original + b"\n"
        (own.site / name).write_bytes(edited[name])
        line = own.version()
        assert line == _expected(wheels, edited)
        lines.add(line)
    assert len(lines) == len(edited) + 1
    own.uv("--reinstall", *wheels)
    assert own.version() == _expected(wheels)


def test_an_edit_that_keeps_size_and_time_gives_another_number(
    own: Installation, wheels: Wheels
) -> None:
    path = own.site / "eosa/cli/render.py"
    data, times = path.read_bytes(), path.stat()
    data = data[:-1] + b" "
    path.write_bytes(data)
    os.utime(path, ns=(times.st_atime_ns, times.st_mtime_ns))
    assert own.version() == _expected(wheels, {"eosa/cli/render.py": data}) != _expected(wheels)


def _delete(path: Path) -> None:
    path.unlink()


def _add(path: Path) -> None:
    path.with_name("added.py").touch()


def _add_linked_folder(path: Path) -> None:
    path.with_name("added").symlink_to(path.parent, target_is_directory=True)


def _forbid(path: Path) -> None:
    path.chmod(0)


def _forbid_added_folder(path: Path) -> None:
    folder = path.with_name("added")
    folder.mkdir()
    folder.chmod(0)


def _break_link(path: Path) -> None:
    path.unlink()
    path.symlink_to(path.with_name("absent"))


def _link_to_itself(path: Path) -> None:
    path.unlink()
    path.symlink_to(path)


def _link_to_pipe(path: Path) -> None:
    path.unlink()
    pipe = path.parents[2] / "pipe"
    os.mkfifo(pipe)
    path.symlink_to(pipe)


def _replace_with_pipe(path: Path) -> None:
    path.unlink()
    os.mkfifo(path)


def _replace_with_socket(path: Path) -> None:
    path.unlink()
    # A socket address has about 100 characters at most, so the name must be relative.
    with contextlib.chdir(path.parent), socket.socket(socket.AF_UNIX) as server:
        server.bind(path.name)


def _link_to_endless_device(path: Path) -> None:
    path.unlink()
    path.symlink_to("/dev/zero")


def _make_huge(path: Path) -> None:
    os.truncate(path, 1 << 40)


UNUSABLE_FILES: dict[str, Callable[[Path], None]] = {
    "deleted": _delete,
    "added": _add,
    "added-linked-folder": _add_linked_folder,
    "no-permission": _forbid,
    "added-folder-without-permission": _forbid_added_folder,
    "broken-link": _break_link,
    "link-to-itself": _link_to_itself,
    "link-to-pipe": _link_to_pipe,
    "pipe": _replace_with_pipe,
    "socket": _replace_with_socket,
    "link-to-endless-device": _link_to_endless_device,
    "huge": _make_huge,
}


@pytest.mark.parametrize("change", UNUSABLE_FILES)
def test_a_missing_added_or_unusable_file_is_unknown(change: str, own: Installation) -> None:
    if "permission" in change and os.geteuid() == 0:
        pytest.skip("root can read every file")
    # No eosa command imports py.typed, so only the number depends on it.
    folder = own.site / "eosa_core"
    UNUSABLE_FILES[change](folder / "py.typed")
    try:
        assert own.version() == UNKNOWN
    finally:
        if (folder / "added").is_dir():
            (folder / "added").chmod(0o700)


@pytest.mark.parametrize(
    "change", ["pipe", "socket", "link-to-pipe", "link-to-endless-device", "huge", "no-permission"]
)
@pytest.mark.parametrize("name", ["RECORD", "METADATA"])
def test_an_unusable_installation_file_does_not_stop_the_command(
    name: str, change: str, own: Installation, wheels: Wheels
) -> None:
    if change == "no-permission" and os.geteuid() == 0:
        pytest.skip("root can read every file")
    UNUSABLE_FILES[change](own.record("eosa").with_name(name))
    without_version = _expected(wheels).replace(VERSION, "unknown", 1)
    assert own.version() == (UNKNOWN if name == "RECORD" else without_version)


def _add_recorded_file(own: Installation, name: str, data: bytes = b"") -> None:
    (own.site / name).write_bytes(data)
    record = own.record("eosa_core")
    with record.open("a", encoding="utf-8", newline="") as stream:
        stream.write(f'"{name}",sha256={"A" * 43},{len(data)}\n')


def test_the_size_limit_is_for_all_files_together(own: Installation) -> None:
    for name in ("eosa_core/first.bin", "eosa_core/second.bin"):
        _add_recorded_file(own, name)
        os.truncate(own.site / name, 40 * 1024 * 1024)
        is_first = name.endswith("first.bin")
        assert (own.version() != UNKNOWN) is is_first


@pytest.mark.parametrize("sign", ["\n", "\r", "\x1b", "\x7f"], ids=["lf", "cr", "escape", "delete"])
def test_a_control_character_in_a_file_name_is_unknown(sign: str, own: Installation) -> None:
    _add_recorded_file(own, "eosa_core/plain name.txt")
    assert own.version() != UNKNOWN
    _add_recorded_file(own, f"eosa_core/a{sign}b.txt")
    assert own.version() == UNKNOWN


def test_files_that_are_links_to_the_uv_cache_have_the_same_number(
    tmp_path: Path, own: Installation, wheels: Wheels
) -> None:
    store = tmp_path / "store"
    for package in ("eosa", "eosa_core"):
        for path in sorted((own.site / package).rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts:
                target = store / path.relative_to(own.site)
                target.parent.mkdir(parents=True, exist_ok=True)
                path.rename(target)
                path.symlink_to(target)
    assert own.version() == _expected(wheels)


def test_compiled_files_are_not_part_of_the_number(own: Installation, wheels: Wheels) -> None:
    """Hold the documented limit: a change only in __pycache__ is not visible."""
    folder = own.site / "eosa_core/__pycache__"
    folder.mkdir(exist_ok=True)
    (folder / "absent.cpython-312.pyc").write_bytes(b"changed")
    assert own.version() == _expected(wheels)


@pytest.mark.parametrize("change", [b"longer than before", b"", b"same size"])
def test_a_file_that_changes_during_the_read_is_refused(
    change: bytes, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "file"
    path.write_bytes(b"old bytes")
    os.utime(path, ns=(1, 1))
    assert installed_code.read_stable_file(path, 9) == b"old bytes"

    def read_then_change(fd: int, max_bytes: int) -> bytes:
        data = os.read(fd, max_bytes)
        path.write_bytes(change)
        return data

    monkeypatch.setattr(installed_code, "read_descriptor", read_then_change)
    with pytest.raises(ValueError, match="FILE_CHANGED_DURING_READ"):
        installed_code.read_stable_file(path, 9)


@pytest.mark.parametrize(
    "content", [None, b"", b"\xff\xfe\n"], ids=["missing", "empty", "not-utf-8"]
)
def test_damaged_metadata_gives_an_unknown_version_and_no_error(
    content: bytes | None, installed: Installation, wheels: Wheels
) -> None:
    metadata = installed.record("eosa").with_name("METADATA")
    intact = metadata.read_bytes()
    metadata.unlink()
    if content is not None:
        metadata.write_bytes(content)
    try:
        assert installed.version() == _expected(wheels).replace(VERSION, "unknown", 1)
    finally:
        metadata.write_bytes(intact)


def test_closed_standard_output_is_not_an_error(installed: Installation, wheels: Wheels) -> None:
    command = f'exec "{installed.python}" -m eosa.cli.main --version >&-'
    result = _run(["sh", "-c", command], installed.folder)
    assert (result.returncode, result.stdout, result.stderr) == (0, "", f"{_expected(wheels)}\n")


def test_output_without_a_reader_is_not_an_error_if_python_does_not_buffer(
    installed: Installation,
) -> None:
    reader, writer = os.pipe()
    os.close(reader)
    try:
        result = subprocess.run(
            [installed.python, "-m", "eosa.cli.main", "--version"],
            cwd=installed.folder,
            env={**os.environ, "PYTHONUNBUFFERED": "1"},
            stdout=writer,
            stderr=subprocess.PIPE,
            text=True,
            check=False,
            timeout=120,
        )
    finally:
        os.close(writer)
    assert (result.returncode, result.stderr) == (0, "")


def test_two_records_beside_one_package_are_unknown(
    installed: Installation, original: dict[Path, bytes]
) -> None:
    left_over = installed.site / "eosa-0.0.1.dist-info"
    shutil.copytree(installed.record("eosa").parent, left_over)
    try:
        assert installed.version().endswith(" (code unknown)")
    finally:
        shutil.rmtree(left_over)


def test_row_order_and_path_signs_do_not_change_the_number(
    installed: Installation, original: dict[Path, bytes], wheels: Wheels
) -> None:
    for record, raw in original.items():
        rows = raw.decode("utf-8").splitlines()
        rows = [row.replace("/", "\\", row.split(",")[0].count("/")) for row in reversed(rows)]
        record.write_text("\r\n".join(rows) + "\r\n", encoding="utf-8", newline="")
    try:
        assert installed.version() == _expected(wheels)
    finally:
        for record, raw in original.items():
            record.write_bytes(raw)
