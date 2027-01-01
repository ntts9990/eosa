"""Read, install, and remove packaged agent skill files without modifying user configs."""

from __future__ import annotations

import errno
import os
import stat
from collections.abc import Generator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from importlib.resources import files
from importlib.resources.abc import Traversable
from pathlib import Path
from typing import Final

from eosa_core.canonical import digest_bytes

DEFAULT_SKILL: Final = "eosa-review"
PACKAGED_SKILLS: Final[tuple[str, ...]] = (DEFAULT_SKILL,)
TARGET_CHOICES: Final[tuple[str, ...]] = (
    "agents",
    "claude",
    "codex",
    "antigravity",
    "opencode",
    "all",
)
_TARGET_ROUTES: Final[Mapping[str, tuple[tuple[str, tuple[str, ...]], ...]]] = {
    "agents": (("agents", (".agents", "skills")),),
    "codex": (("agents", (".agents", "skills")),),
    "antigravity": (("agents", (".agents", "skills")),),
    "opencode": (("agents", (".agents", "skills")),),
    "claude": (("claude", (".claude", "skills")),),
    "all": (
        ("agents", (".agents", "skills")),
        ("claude", (".claude", "skills")),
    ),
}
_DIR_MODE: Final = 0o755
_FILE_MODE: Final = 0o644
_MAX_SKILL_FILES: Final = 32
_MAX_SKILL_FILE_BYTES: Final = 256 * 1024

_REASON_TO_CODE: Final[Mapping[str, str]] = {
    "SKILL_NOT_FOUND": "INVALID_INPUT",
    "SKILL_TARGET_INVALID": "USAGE_ERROR",
    "SKILL_PATH_INVALID": "INVALID_INPUT",
    "SKILL_BASE_NOT_FOUND": "SOURCE_READ_FAILED",
    "SKILL_BASE_NOT_DIRECTORY": "SOURCE_READ_FAILED",
    "SKILL_SYMLINK_REJECTED": "SOURCE_READ_FAILED",
    "SKILL_TARGET_EXISTS": "INVALID_INPUT",
    "SKILL_TARGET_NOT_DIRECTORY": "INVALID_INPUT",
    "SKILL_DIR_INVALID": "INVALID_INPUT",
    "SKILL_NOT_INSTALLED": "INVALID_INPUT",
    "SKILL_WRITE_FAILED": "SOURCE_READ_FAILED",
    "SKILL_REMOVE_FAILED": "SOURCE_READ_FAILED",
    "SKILL_RESOURCE_MISSING": "SCHEMA_CONFIGURATION_ERROR",
    "SKILL_PLATFORM_UNSUPPORTED": "UNSUPPORTED_PLATFORM",
}


@dataclass(frozen=True)
class SkillAsset:
    """One packaged skill file with its canonical relative path and byte identity."""

    relative_path: str
    data: bytes
    sha256: str
    size: int

    def summary(self) -> dict[str, object]:
        return {"path": self.relative_path, "sha256": self.sha256, "bytes": self.size}


@dataclass(frozen=True)
class SkillDestinationResult:
    """One concrete skill directory affected by install or remove."""

    target: str
    path: str
    files: tuple[str, ...]

    def render(self) -> dict[str, object]:
        return {"target": self.target, "path": self.path, "files": list(self.files)}


class SkillError(ValueError):
    """Finite failure for packaged skill installation or removal."""

    def __init__(self, reason: str, location: str = "") -> None:
        self.reason = reason if reason in _REASON_TO_CODE else "SKILL_WRITE_FAILED"
        self.code = _REASON_TO_CODE[self.reason]
        self.location = location
        super().__init__(self.reason)


def _dir_flags() -> int:
    directory = getattr(os, "O_DIRECTORY", None)
    nofollow = getattr(os, "O_NOFOLLOW", None)
    if directory is None or nofollow is None:
        raise SkillError("SKILL_PLATFORM_UNSUPPORTED")
    return os.O_RDONLY | int(directory) | int(nofollow)


def _file_create_flags() -> int:
    nofollow = getattr(os, "O_NOFOLLOW", None)
    if nofollow is None:
        raise SkillError("SKILL_PLATFORM_UNSUPPORTED")
    return os.O_WRONLY | os.O_CREAT | os.O_EXCL | int(nofollow)


def _validate_skill_name(skill_name: str) -> str:
    if skill_name not in PACKAGED_SKILLS:
        raise SkillError("SKILL_NOT_FOUND", "/name")
    return skill_name


def _collect_traversable(node: Traversable, prefix: tuple[str, ...]) -> list[SkillAsset]:
    found: list[SkillAsset] = []
    for child in sorted(node.iterdir(), key=lambda item: item.name):
        name = child.name
        if not name or name.startswith(".") or name == "__pycache__":
            continue
        parts = (*prefix, name)
        if child.is_dir():
            found.extend(_collect_traversable(child, parts))
        elif child.is_file():
            data = child.read_bytes()
            if len(data) > _MAX_SKILL_FILE_BYTES:
                raise SkillError("SKILL_RESOURCE_MISSING", "/skill")
            found.append(SkillAsset("/".join(parts), data, digest_bytes(data), len(data)))
    return found


def load_packaged_skill(skill_name: str = DEFAULT_SKILL) -> tuple[SkillAsset, ...]:
    """Load every regular file belonging to a packaged skill in deterministic order."""
    validated = _validate_skill_name(skill_name)
    root = files("eosa").joinpath("_skills", validated)
    if not root.is_dir():
        raise SkillError("SKILL_RESOURCE_MISSING", "/skill")
    assets = _collect_traversable(root, ())
    if not assets or len(assets) > _MAX_SKILL_FILES:
        raise SkillError("SKILL_RESOURCE_MISSING", "/skill")
    if not any(asset.relative_path == "SKILL.md" for asset in assets):
        raise SkillError("SKILL_RESOURCE_MISSING", "/skill")
    return tuple(sorted(assets, key=lambda item: item.relative_path))


def _check_base_path(path: Path, location: str) -> Path:
    raw = str(path)
    if not raw or "\x00" in raw or ".." in path.parts:
        raise SkillError("SKILL_PATH_INVALID", location)
    return path


@contextmanager
def _open_base_dir(path: Path, location: str) -> Generator[int]:
    checked = _check_base_path(path, location)
    flags = _dir_flags()
    try:
        info = checked.lstat()
    except FileNotFoundError:
        raise SkillError("SKILL_BASE_NOT_FOUND", location) from None
    except OSError:
        raise SkillError("SKILL_WRITE_FAILED", location) from None
    if stat.S_ISLNK(info.st_mode):
        raise SkillError("SKILL_SYMLINK_REJECTED", location)
    if not stat.S_ISDIR(info.st_mode):
        raise SkillError("SKILL_BASE_NOT_DIRECTORY", location)
    try:
        fd = os.open(checked, flags)
    except FileNotFoundError:
        raise SkillError("SKILL_BASE_NOT_FOUND", location) from None
    except OSError as exc:
        if exc.errno in {errno.ELOOP, errno.ENOTDIR}:
            raise SkillError("SKILL_SYMLINK_REJECTED", location) from None
        raise SkillError("SKILL_WRITE_FAILED", location) from None
    try:
        yield fd
    finally:
        os.close(fd)


@contextmanager
def _open_existing_subdir(parent_fd: int, name: str, location: str) -> Generator[int]:
    flags = _dir_flags()
    info = _lstat_entry(parent_fd, name, location)
    if info is None:
        raise SkillError("SKILL_NOT_INSTALLED", location)
    if stat.S_ISLNK(info.st_mode):
        raise SkillError("SKILL_SYMLINK_REJECTED", location)
    if not stat.S_ISDIR(info.st_mode):
        raise SkillError("SKILL_TARGET_NOT_DIRECTORY", location)
    try:
        fd = os.open(name, flags, dir_fd=parent_fd)
    except FileNotFoundError:
        raise SkillError("SKILL_NOT_INSTALLED", location) from None
    except OSError as exc:
        if exc.errno in {errno.ELOOP, errno.ENOTDIR}:
            raise SkillError("SKILL_SYMLINK_REJECTED", location) from None
        raise SkillError("SKILL_REMOVE_FAILED", location) from None
    try:
        yield fd
    finally:
        os.close(fd)


def _ensure_subdir(parent_fd: int, name: str, location: str) -> int:
    flags = _dir_flags()
    info = _lstat_entry(parent_fd, name, location)
    if info is not None:
        if stat.S_ISLNK(info.st_mode):
            raise SkillError("SKILL_SYMLINK_REJECTED", location)
        if not stat.S_ISDIR(info.st_mode):
            raise SkillError("SKILL_TARGET_NOT_DIRECTORY", location)
    else:
        try:
            os.mkdir(name, _DIR_MODE, dir_fd=parent_fd)
        except FileExistsError:
            pass
        except OSError:
            raise SkillError("SKILL_WRITE_FAILED", location) from None
    try:
        return os.open(name, flags, dir_fd=parent_fd)
    except OSError as exc:
        if exc.errno in {errno.ELOOP, errno.ENOTDIR}:
            raise SkillError("SKILL_SYMLINK_REJECTED", location) from None
        raise SkillError("SKILL_WRITE_FAILED", location) from None


def _lstat_entry(parent_fd: int, name: str, location: str) -> os.stat_result | None:
    try:
        return os.lstat(name, dir_fd=parent_fd)
    except FileNotFoundError:
        return None
    except OSError:
        raise SkillError("SKILL_WRITE_FAILED", location) from None


def _scan_existing_skill_dir(
    dir_fd: int, prefix: tuple[str, ...], location: str
) -> list[str]:
    """List regular files in an existing skill directory, refusing any symlink or special file."""
    found: list[str] = []
    for name in sorted(os.listdir(dir_fd)):
        info = _lstat_entry(dir_fd, name, location)
        if info is None:
            continue
        if stat.S_ISLNK(info.st_mode):
            raise SkillError("SKILL_SYMLINK_REJECTED", location)
        if stat.S_ISDIR(info.st_mode):
            with _open_existing_subdir(dir_fd, name, location) as child_fd:
                found.extend(_scan_existing_skill_dir(child_fd, (*prefix, name), location))
            continue
        if not stat.S_ISREG(info.st_mode):
            raise SkillError("SKILL_DIR_INVALID", location)
        found.append("/".join((*prefix, name)))
    return found


def _clear_verified_dir(dir_fd: int, location: str) -> None:
    """Remove all verified regular files and subdirectories beneath an open directory fd."""
    for name in sorted(os.listdir(dir_fd)):
        info = _lstat_entry(dir_fd, name, location)
        if info is None:
            continue
        if stat.S_ISLNK(info.st_mode):
            raise SkillError("SKILL_SYMLINK_REJECTED", location)
        if stat.S_ISDIR(info.st_mode):
            with _open_existing_subdir(dir_fd, name, location) as child_fd:
                _clear_verified_dir(child_fd, location)
            os.rmdir(name, dir_fd=dir_fd)
        elif stat.S_ISREG(info.st_mode):
            os.unlink(name, dir_fd=dir_fd)
        else:
            raise SkillError("SKILL_DIR_INVALID", location)


def _walk_existing_parents(
    base_fd: int,
    parent_parts: Sequence[str],
    *,
    location: str,
    missing_reason: str | None,
) -> tuple[int, list[int]] | None:
    """Open existing parent directories without following symlinks."""
    opened: list[int] = []
    current_fd = base_fd
    try:
        for part in parent_parts:
            info = _lstat_entry(current_fd, part, location)
            if info is None:
                if missing_reason is not None:
                    raise SkillError(missing_reason, location)
                for fd in reversed(opened):
                    os.close(fd)
                return None
            if stat.S_ISLNK(info.st_mode):
                raise SkillError("SKILL_SYMLINK_REJECTED", location)
            if not stat.S_ISDIR(info.st_mode):
                raise SkillError("SKILL_TARGET_NOT_DIRECTORY", location)
            child_fd = os.open(part, _dir_flags(), dir_fd=current_fd)
            opened.append(child_fd)
            current_fd = child_fd
    except BaseException:
        for fd in reversed(opened):
            os.close(fd)
        raise
    return current_fd, opened


def _check_existing_install_target(
    parent_fd: int, skill_name: str, *, force: bool, location: str
) -> None:
    target_info = _lstat_entry(parent_fd, skill_name, location)
    if target_info is None:
        return
    if stat.S_ISLNK(target_info.st_mode):
        raise SkillError("SKILL_SYMLINK_REJECTED", location)
    if not force:
        raise SkillError("SKILL_TARGET_EXISTS", location)
    if not stat.S_ISDIR(target_info.st_mode):
        raise SkillError("SKILL_TARGET_NOT_DIRECTORY", location)
    with _open_existing_subdir(parent_fd, skill_name, location) as skill_fd:
        existing = _scan_existing_skill_dir(skill_fd, (), location)
        if existing and "SKILL.md" not in existing:
            raise SkillError("SKILL_DIR_INVALID", location)


def _preflight_install_route(
    base_fd: int,
    parent_parts: Sequence[str],
    skill_name: str,
    *,
    force: bool,
    location: str,
) -> None:
    """Check one install destination before modifying anything on disk."""
    walked = _walk_existing_parents(
        base_fd, parent_parts, location=location, missing_reason=None
    )
    if walked is None:
        return
    current_fd, opened = walked
    try:
        _check_existing_install_target(current_fd, skill_name, force=force, location=location)
    finally:
        for fd in reversed(opened):
            os.close(fd)


def _write_asset(skill_fd: int, asset: SkillAsset, location: str) -> None:
    parts = asset.relative_path.split("/")
    opened: list[int] = []
    current_fd = skill_fd
    try:
        for folder in parts[:-1]:
            child_fd = _ensure_subdir(current_fd, folder, location)
            opened.append(child_fd)
            current_fd = child_fd
        file_fd = os.open(parts[-1], _file_create_flags(), _FILE_MODE, dir_fd=current_fd)
        try:
            view = memoryview(asset.data)
            written = 0
            while written < len(view):
                written += os.write(file_fd, view[written:])
        finally:
            os.close(file_fd)
    except SkillError:
        raise
    except OSError:
        raise SkillError("SKILL_WRITE_FAILED", location) from None
    finally:
        for fd in reversed(opened):
            os.close(fd)


def _write_fresh_skill_dir(
    parent_fd: int, skill_name: str, assets: Sequence[SkillAsset], location: str
) -> None:
    try:
        os.mkdir(skill_name, _DIR_MODE, dir_fd=parent_fd)
    except FileExistsError:
        raise SkillError("SKILL_TARGET_EXISTS", location) from None
    try:
        with _open_existing_subdir(parent_fd, skill_name, location) as skill_fd:
            for asset in assets:
                _write_asset(skill_fd, asset, location)
    except BaseException:
        with _open_existing_subdir(parent_fd, skill_name, location) as skill_fd:
            _clear_verified_dir(skill_fd, location)
        os.rmdir(skill_name, dir_fd=parent_fd)
        raise


def _install_one(
    base_fd: int,
    parent_parts: Sequence[str],
    skill_name: str,
    assets: Sequence[SkillAsset],
    *,
    force: bool,
    location: str,
) -> tuple[str, ...]:
    opened: list[int] = []
    current_fd = base_fd
    try:
        for part in parent_parts:
            child_fd = _ensure_subdir(current_fd, part, location)
            opened.append(child_fd)
            current_fd = child_fd
        existing = _lstat_entry(current_fd, skill_name, location)
        if existing is not None:
            if stat.S_ISLNK(existing.st_mode):
                raise SkillError("SKILL_SYMLINK_REJECTED", location)
            if not force:
                raise SkillError("SKILL_TARGET_EXISTS", location)
            if not stat.S_ISDIR(existing.st_mode):
                raise SkillError("SKILL_TARGET_NOT_DIRECTORY", location)
            with _open_existing_subdir(current_fd, skill_name, location) as skill_fd:
                _clear_verified_dir(skill_fd, location)
                for asset in assets:
                    _write_asset(skill_fd, asset, location)
        else:
            _write_fresh_skill_dir(current_fd, skill_name, assets, location)
        return tuple(asset.relative_path for asset in assets)
    finally:
        for fd in reversed(opened):
            os.close(fd)


def _remove_one(
    base_fd: int, parent_parts: Sequence[str], skill_name: str, location: str
) -> tuple[str, ...]:
    walked = _walk_existing_parents(
        base_fd, parent_parts, location=location, missing_reason="SKILL_NOT_INSTALLED"
    )
    assert walked is not None
    current_fd, opened = walked
    try:
        existing = _verify_removable_target(current_fd, skill_name, location)
        with _open_existing_subdir(current_fd, skill_name, location) as skill_fd:
            _clear_verified_dir(skill_fd, location)
        os.rmdir(skill_name, dir_fd=current_fd)
        return tuple(sorted(existing))
    finally:
        for fd in reversed(opened):
            os.close(fd)


def _verify_removable_target(parent_fd: int, skill_name: str, location: str) -> list[str]:
    info = _lstat_entry(parent_fd, skill_name, location)
    if info is None:
        raise SkillError("SKILL_NOT_INSTALLED", location)
    if stat.S_ISLNK(info.st_mode):
        raise SkillError("SKILL_SYMLINK_REJECTED", location)
    if not stat.S_ISDIR(info.st_mode):
        raise SkillError("SKILL_TARGET_NOT_DIRECTORY", location)
    with _open_existing_subdir(parent_fd, skill_name, location) as skill_fd:
        existing = _scan_existing_skill_dir(skill_fd, (), location)
        if "SKILL.md" not in existing:
            raise SkillError("SKILL_DIR_INVALID", location)
        return existing


def _resolve_routes(
    target: str | None, project: Path | None, dest: Path | None
) -> tuple[Path, str, tuple[tuple[str, tuple[str, ...]], ...]]:
    if dest is not None:
        if target is not None or project is not None:
            raise SkillError("SKILL_TARGET_INVALID", "/dest")
        return dest, "/dest", (("dest", ()),)
    if target not in _TARGET_ROUTES:
        raise SkillError("SKILL_TARGET_INVALID", "/target")
    return (Path(".") if project is None else project), "/project", _TARGET_ROUTES[target]


def install_skill(
    *,
    skill_name: str = DEFAULT_SKILL,
    target: str | None = None,
    project: Path | None = None,
    dest: Path | None = None,
    force: bool = False,
) -> tuple[tuple[SkillAsset, ...], tuple[SkillDestinationResult, ...]]:
    """Install one packaged skill into validated destination directories."""
    validated = _validate_skill_name(skill_name)
    assets = load_packaged_skill(validated)
    base, location, routes = _resolve_routes(target, project, dest)
    with _open_base_dir(base, location) as base_fd:
        for _, parent_parts in routes:
            _preflight_install_route(
                base_fd, parent_parts, validated, force=force, location=location
            )
        results: list[SkillDestinationResult] = []
        base_display = base.resolve()
        for label, parent_parts in routes:
            written = _install_one(
                base_fd, parent_parts, validated, assets, force=force, location=location
            )
            full_path = base_display.joinpath(*parent_parts, validated)
            results.append(SkillDestinationResult(label, str(full_path), written))
    return assets, tuple(results)


def remove_skill(
    *,
    skill_name: str = DEFAULT_SKILL,
    target: str | None = None,
    project: Path | None = None,
    dest: Path | None = None,
) -> tuple[tuple[SkillAsset, ...], tuple[SkillDestinationResult, ...]]:
    """Safely remove an installed skill directory without touching parent dirs or configs."""
    validated = _validate_skill_name(skill_name)
    assets = load_packaged_skill(validated)
    base, location, routes = _resolve_routes(target, project, dest)
    with _open_base_dir(base, location) as base_fd:
        # Pre-check every destination before deleting any directory.
        for _, parent_parts in routes:
            _check_removable(base_fd, parent_parts, validated, location)
        results: list[SkillDestinationResult] = []
        base_display = base.resolve()
        for label, parent_parts in routes:
            removed = _remove_one(base_fd, parent_parts, validated, location)
            full_path = base_display.joinpath(*parent_parts, validated)
            results.append(SkillDestinationResult(label, str(full_path), removed))
    return assets, tuple(results)


def _check_removable(
    base_fd: int, parent_parts: Sequence[str], skill_name: str, location: str
) -> None:
    walked = _walk_existing_parents(
        base_fd, parent_parts, location=location, missing_reason="SKILL_NOT_INSTALLED"
    )
    assert walked is not None
    current_fd, opened = walked
    try:
        _verify_removable_target(current_fd, skill_name, location)
    finally:
        for fd in reversed(opened):
            os.close(fd)
