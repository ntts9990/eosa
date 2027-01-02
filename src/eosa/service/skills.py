"""Read, install, and remove packaged agent skill files without modifying user configs."""

from __future__ import annotations

import errno
import os
import secrets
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
_MAX_DESTINATION_PATH_LEN: Final = 1024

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


@dataclass
class _PreparedInstall:
    """One staged install destination ready to swap atomically into place."""

    label: str
    parent_parts: tuple[str, ...]
    parent_fd: int
    opened_fds: list[int]
    created_parents: list[tuple[int, str]]
    staging_name: str
    had_existing: bool
    backup_name: str | None = None
    swapped: bool = False


@dataclass
class _PreparedRemove:
    """One verified skill destination prepared for two-phase atomic removal."""

    label: str
    parent_parts: tuple[str, ...]
    parent_fd: int
    opened_fds: list[int]
    files: tuple[str, ...]
    temp_name: str | None = None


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


def _managed_paths(assets: Sequence[SkillAsset]) -> tuple[frozenset[str], frozenset[str]]:
    managed_files = frozenset(asset.relative_path for asset in assets)
    managed_dirs: set[str] = set()
    for rel in managed_files:
        parts = rel.split("/")
        for index in range(1, len(parts)):
            managed_dirs.add("/".join(parts[:index]))
    return managed_files, frozenset(managed_dirs)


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
    if not raw or not raw.strip() or "\x00" in raw or ".." in path.parts:
        raise SkillError("SKILL_PATH_INVALID", location)
    try:
        os.fsencode(path)
    except UnicodeError:
        raise SkillError("SKILL_PATH_INVALID", location) from None
    try:
        absolute = path if path.is_absolute() else Path.cwd() / path
    except OSError:
        raise SkillError("SKILL_BASE_NOT_FOUND", location) from None
    if not absolute.anchor or len(absolute.parts) <= 1:
        raise SkillError("SKILL_PATH_INVALID", location)
    return absolute


def _check_destination_paths(
    base_display: Path,
    routes: Sequence[tuple[str, tuple[str, ...]]],
    skill_name: str,
    location: str,
) -> None:
    for _, parent_parts in routes:
        rendered = str(base_display.joinpath(*parent_parts, skill_name))
        if len(rendered) > _MAX_DESTINATION_PATH_LEN:
            raise SkillError("SKILL_PATH_INVALID", location)


def _close_quietly(fd: int) -> None:
    try:
        os.close(fd)
    except OSError:
        pass


def _step_base_component(
    descriptor: int, part: str, flags: int, location: str, *, io_reason: str
) -> int:
    try:
        info = os.stat(part, dir_fd=descriptor, follow_symlinks=False)
    except FileNotFoundError:
        raise SkillError("SKILL_BASE_NOT_FOUND", location) from None
    except OSError:
        raise SkillError(io_reason, location) from None
    if stat.S_ISLNK(info.st_mode):
        raise SkillError("SKILL_SYMLINK_REJECTED", location)
    if not stat.S_ISDIR(info.st_mode):
        raise SkillError("SKILL_BASE_NOT_DIRECTORY", location)
    try:
        return os.open(part, flags, dir_fd=descriptor)
    except FileNotFoundError:
        raise SkillError("SKILL_BASE_NOT_FOUND", location) from None
    except OSError as exc:
        if exc.errno in {errno.ELOOP, errno.ENOTDIR}:
            raise SkillError("SKILL_SYMLINK_REJECTED", location) from None
        raise SkillError(io_reason, location) from None


@contextmanager
def _open_base_dir(path: Path, location: str, *, io_reason: str) -> Generator[tuple[int, Path]]:
    """Anchor every component of the base directory without following any symlink."""
    absolute = _check_base_path(path, location)
    flags = _dir_flags()
    descriptor: int | None = None
    try:
        try:
            descriptor = os.open(absolute.anchor, flags)
        except OSError:
            raise SkillError(io_reason, location) from None
        for part in absolute.parts[1:]:
            child = _step_base_component(
                descriptor, part, flags, location, io_reason=io_reason
            )
            parent, descriptor = descriptor, child
            _close_quietly(parent)
        try:
            if not stat.S_ISDIR(os.fstat(descriptor).st_mode):
                raise SkillError("SKILL_BASE_NOT_DIRECTORY", location)
        except OSError:
            raise SkillError(io_reason, location) from None
        yield descriptor, absolute
    finally:
        if descriptor is not None:
            _close_quietly(descriptor)


def _lstat_entry(
    parent_fd: int, name: str, location: str, *, io_reason: str
) -> os.stat_result | None:
    try:
        return os.lstat(name, dir_fd=parent_fd)
    except FileNotFoundError:
        return None
    except OSError:
        raise SkillError(io_reason, location) from None


@contextmanager
def _open_existing_subdir(
    parent_fd: int, name: str, location: str, *, io_reason: str
) -> Generator[int]:
    flags = _dir_flags()
    info = _lstat_entry(parent_fd, name, location, io_reason=io_reason)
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
        raise SkillError(io_reason, location) from None
    try:
        yield fd
    finally:
        _close_quietly(fd)


def _ensure_subdir(parent_fd: int, name: str, location: str) -> tuple[int, bool]:
    flags = _dir_flags()
    created = False
    info = _lstat_entry(parent_fd, name, location, io_reason="SKILL_WRITE_FAILED")
    if info is not None:
        if stat.S_ISLNK(info.st_mode):
            raise SkillError("SKILL_SYMLINK_REJECTED", location)
        if not stat.S_ISDIR(info.st_mode):
            raise SkillError("SKILL_TARGET_NOT_DIRECTORY", location)
    else:
        try:
            os.mkdir(name, _DIR_MODE, dir_fd=parent_fd)
            created = True
        except FileExistsError:
            pass
        except OSError:
            raise SkillError("SKILL_WRITE_FAILED", location) from None
    try:
        return os.open(name, flags, dir_fd=parent_fd), created
    except OSError as exc:
        if created:
            try:
                os.rmdir(name, dir_fd=parent_fd)
            except OSError:
                pass
        if exc.errno in {errno.ELOOP, errno.ENOTDIR}:
            raise SkillError("SKILL_SYMLINK_REJECTED", location) from None
        raise SkillError("SKILL_WRITE_FAILED", location) from None


def _cleanup_created_parents(created_parents: Sequence[tuple[int, str]]) -> None:
    """Remove only empty directories created during this failed operation."""
    for parent_fd, name in reversed(created_parents):
        try:
            os.rmdir(name, dir_fd=parent_fd)
        except OSError:
            pass


def _require_dir_writable(dir_fd: int, location: str, *, io_reason: str) -> None:
    if os.access not in os.supports_dir_fd:
        return
    try:
        writable = os.access(
            ".",
            os.W_OK | os.X_OK,
            dir_fd=dir_fd,
            effective_ids=os.access in os.supports_effective_ids,
        )
    except OSError:
        raise SkillError(io_reason, location) from None
    if not writable:
        raise SkillError(io_reason, location)


def _listdir_safe(dir_fd: int, location: str, *, io_reason: str) -> list[str]:
    try:
        return sorted(os.listdir(dir_fd))
    except OSError:
        raise SkillError(io_reason, location) from None


def _scan_existing_skill_dir(
    dir_fd: int,
    prefix: tuple[str, ...],
    location: str,
    *,
    io_reason: str,
    require_writable: bool = False,
) -> tuple[list[str], list[str]]:
    """Return regular files and subdirectories, refusing symlinks, hardlinks, and special files."""
    if require_writable:
        _require_dir_writable(dir_fd, location, io_reason=io_reason)
    files_found: list[str] = []
    dirs_found: list[str] = []
    for name in _listdir_safe(dir_fd, location, io_reason=io_reason):
        info = _lstat_entry(dir_fd, name, location, io_reason=io_reason)
        if info is None:
            continue
        rel = "/".join((*prefix, name))
        if stat.S_ISLNK(info.st_mode):
            raise SkillError("SKILL_SYMLINK_REJECTED", location)
        if stat.S_ISDIR(info.st_mode):
            dirs_found.append(rel)
            with _open_existing_subdir(dir_fd, name, location, io_reason=io_reason) as child_fd:
                child_files, child_dirs = _scan_existing_skill_dir(
                    child_fd,
                    (*prefix, name),
                    location,
                    io_reason=io_reason,
                    require_writable=require_writable,
                )
            files_found.extend(child_files)
            dirs_found.extend(child_dirs)
            continue
        if not stat.S_ISREG(info.st_mode) or info.st_nlink > 1:
            raise SkillError("SKILL_DIR_INVALID", location)
        files_found.append(rel)
    return files_found, dirs_found


def _validate_managed_contents(
    existing_files: Sequence[str],
    existing_dirs: Sequence[str],
    assets: Sequence[SkillAsset],
    location: str,
) -> list[str]:
    """Require SKILL.md as a regular file and reject any file or directory outside packaged set."""
    managed_files, managed_dirs = _managed_paths(assets)
    if "SKILL.md" not in existing_files:
        raise SkillError("SKILL_DIR_INVALID", location)
    if not set(existing_files) <= managed_files or not set(existing_dirs) <= managed_dirs:
        raise SkillError("SKILL_DIR_INVALID", location)
    return sorted(existing_files)


def _classify_verified_entries(
    dir_fd: int, location: str, *, io_reason: str
) -> tuple[list[str], list[str]]:
    subdirs: list[str] = []
    reg_files: list[str] = []
    for name in _listdir_safe(dir_fd, location, io_reason=io_reason):
        info = _lstat_entry(dir_fd, name, location, io_reason=io_reason)
        if info is None:
            continue
        if stat.S_ISLNK(info.st_mode):
            raise SkillError("SKILL_SYMLINK_REJECTED", location)
        if stat.S_ISDIR(info.st_mode):
            subdirs.append(name)
        elif stat.S_ISREG(info.st_mode):
            if info.st_nlink > 1:
                raise SkillError("SKILL_DIR_INVALID", location)
            reg_files.append(name)
        else:
            raise SkillError("SKILL_DIR_INVALID", location)
    return subdirs, reg_files


def _clear_verified_dir(dir_fd: int, location: str, *, io_reason: str) -> None:
    """Remove verified subdirectories first, then regular files, beneath an open directory fd."""
    subdirs, reg_files = _classify_verified_entries(dir_fd, location, io_reason=io_reason)
    for name in subdirs:
        with _open_existing_subdir(dir_fd, name, location, io_reason=io_reason) as child_fd:
            _clear_verified_dir(child_fd, location, io_reason=io_reason)
        try:
            os.rmdir(name, dir_fd=dir_fd)
        except OSError:
            raise SkillError(io_reason, location) from None
    for name in reg_files:
        try:
            os.unlink(name, dir_fd=dir_fd)
        except OSError:
            raise SkillError(io_reason, location) from None


def _remove_dir_best_effort(parent_fd: int, name: str, location: str, *, io_reason: str) -> None:
    info = _lstat_entry(parent_fd, name, location, io_reason=io_reason)
    if info is None or stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
        return
    with _open_existing_subdir(parent_fd, name, location, io_reason=io_reason) as child_fd:
        _clear_verified_dir(child_fd, location, io_reason=io_reason)
    try:
        os.rmdir(name, dir_fd=parent_fd)
    except OSError:
        raise SkillError(io_reason, location) from None


def _open_parent_step(
    parent_fd: int, part: str, *, location: str, io_reason: str
) -> int:
    try:
        return os.open(part, _dir_flags(), dir_fd=parent_fd)
    except OSError as exc:
        if exc.errno in {errno.ELOOP, errno.ENOTDIR}:
            raise SkillError("SKILL_SYMLINK_REJECTED", location) from None
        raise SkillError(io_reason, location) from None


def _walk_existing_parents(
    base_fd: int,
    parent_parts: Sequence[str],
    *,
    location: str,
    missing_reason: str | None,
    io_reason: str,
) -> tuple[int, list[int]] | None:
    """Open existing parent directories without following symlinks."""
    opened: list[int] = []
    current_fd = base_fd
    try:
        for part in parent_parts:
            info = _lstat_entry(current_fd, part, location, io_reason=io_reason)
            if info is None:
                if missing_reason is not None:
                    raise SkillError(missing_reason, location)
                for fd in reversed(opened):
                    _close_quietly(fd)
                return None
            if stat.S_ISLNK(info.st_mode):
                raise SkillError("SKILL_SYMLINK_REJECTED", location)
            if not stat.S_ISDIR(info.st_mode):
                raise SkillError("SKILL_TARGET_NOT_DIRECTORY", location)
            child_fd = _open_parent_step(current_fd, part, location=location, io_reason=io_reason)
            opened.append(child_fd)
            current_fd = child_fd
    except BaseException:
        for fd in reversed(opened):
            _close_quietly(fd)
        raise
    return current_fd, opened


def _check_existing_install_target(
    parent_fd: int,
    skill_name: str,
    assets: Sequence[SkillAsset],
    *,
    force: bool,
    location: str,
) -> bool:
    """Return True if a valid replaceable skill directory exists, False if absent."""
    target_info = _lstat_entry(parent_fd, skill_name, location, io_reason="SKILL_WRITE_FAILED")
    if target_info is None:
        return False
    if stat.S_ISLNK(target_info.st_mode):
        raise SkillError("SKILL_SYMLINK_REJECTED", location)
    if not force:
        raise SkillError("SKILL_TARGET_EXISTS", location)
    if not stat.S_ISDIR(target_info.st_mode):
        raise SkillError("SKILL_TARGET_NOT_DIRECTORY", location)
    with _open_existing_subdir(
        parent_fd, skill_name, location, io_reason="SKILL_WRITE_FAILED"
    ) as skill_fd:
        existing_files, existing_dirs = _scan_existing_skill_dir(
            skill_fd, (), location, io_reason="SKILL_WRITE_FAILED"
        )
        _validate_managed_contents(existing_files, existing_dirs, assets, location)
    return True


def _preflight_install_route(
    base_fd: int,
    parent_parts: Sequence[str],
    skill_name: str,
    assets: Sequence[SkillAsset],
    *,
    force: bool,
    location: str,
) -> None:
    """Check one install destination before modifying anything on disk."""
    walked = _walk_existing_parents(
        base_fd,
        parent_parts,
        location=location,
        missing_reason=None,
        io_reason="SKILL_WRITE_FAILED",
    )
    if walked is None:
        return
    current_fd, opened = walked
    try:
        _check_existing_install_target(
            current_fd, skill_name, assets, force=force, location=location
        )
    finally:
        for fd in reversed(opened):
            _close_quietly(fd)


def _write_asset(skill_fd: int, asset: SkillAsset, location: str) -> None:
    parts = asset.relative_path.split("/")
    opened: list[int] = []
    current_fd = skill_fd
    try:
        for folder in parts[:-1]:
            child_fd, _ = _ensure_subdir(current_fd, folder, location)
            opened.append(child_fd)
            current_fd = child_fd
        file_fd = os.open(parts[-1], _file_create_flags(), _FILE_MODE, dir_fd=current_fd)
        try:
            view = memoryview(asset.data)
            written = 0
            while written < len(view):
                written += os.write(file_fd, view[written:])
        finally:
            _close_quietly(file_fd)
    except SkillError:
        raise
    except OSError:
        raise SkillError("SKILL_WRITE_FAILED", location) from None
    finally:
        for fd in reversed(opened):
            _close_quietly(fd)


def _stage_one(
    base_fd: int,
    route: tuple[str, tuple[str, ...]],
    skill_name: str,
    assets: Sequence[SkillAsset],
    *,
    force: bool,
    location: str,
) -> _PreparedInstall:
    """Ensure parent directories and write all packaged assets into a sibling staging dir."""
    label, parent_parts = route
    opened: list[int] = []
    created_parents: list[tuple[int, str]] = []
    current_fd = base_fd
    staging_name: str | None = None
    try:
        for part in parent_parts:
            child_fd, created = _ensure_subdir(current_fd, part, location)
            if created:
                created_parents.append((current_fd, part))
            opened.append(child_fd)
            current_fd = child_fd
        had_existing = _check_existing_install_target(
            current_fd, skill_name, assets, force=force, location=location
        )
        staging_name = f".eosa-skill-stage-{secrets.token_hex(8)}"
        try:
            os.mkdir(staging_name, _DIR_MODE, dir_fd=current_fd)
        except OSError:
            staging_name = None
            raise SkillError("SKILL_WRITE_FAILED", location) from None
        with _open_existing_subdir(
            current_fd, staging_name, location, io_reason="SKILL_WRITE_FAILED"
        ) as stage_fd:
            for asset in assets:
                _write_asset(stage_fd, asset, location)
        return _PreparedInstall(
            label, parent_parts, current_fd, opened, created_parents, staging_name, had_existing
        )
    except BaseException:
        if staging_name is not None:
            try:
                _remove_dir_best_effort(
                    current_fd, staging_name, location, io_reason="SKILL_WRITE_FAILED"
                )
            except SkillError:
                pass
        _cleanup_created_parents(created_parents)
        for fd in reversed(opened):
            _close_quietly(fd)
        raise


def _commit_prepared(
    prepared: _PreparedInstall,
    skill_name: str,
    assets: Sequence[SkillAsset],
    *,
    force: bool,
    location: str,
) -> None:
    """Swap one staged directory into skill_name, preserving an existing install in backup_name."""
    had_existing = _check_existing_install_target(
        prepared.parent_fd, skill_name, assets, force=force, location=location
    )
    if had_existing:
        backup_name = f".eosa-skill-backup-{secrets.token_hex(8)}"
        try:
            os.rename(
                skill_name,
                backup_name,
                src_dir_fd=prepared.parent_fd,
                dst_dir_fd=prepared.parent_fd,
            )
        except OSError:
            raise SkillError("SKILL_WRITE_FAILED", location) from None
        prepared.backup_name = backup_name
    try:
        os.rename(
            prepared.staging_name,
            skill_name,
            src_dir_fd=prepared.parent_fd,
            dst_dir_fd=prepared.parent_fd,
        )
    except OSError:
        raise SkillError("SKILL_WRITE_FAILED", location) from None
    prepared.swapped = True


def _rollback_prepared(
    items: Sequence[_PreparedInstall], skill_name: str, location: str
) -> None:
    """Restore backed-up directories and clean up staging and newly created empty parents."""
    for item in reversed(items):
        if item.swapped:
            try:
                _remove_dir_best_effort(
                    item.parent_fd, skill_name, location, io_reason="SKILL_WRITE_FAILED"
                )
            except SkillError:
                pass
            item.swapped = False
        if item.backup_name is not None:
            try:
                os.rename(
                    item.backup_name,
                    skill_name,
                    src_dir_fd=item.parent_fd,
                    dst_dir_fd=item.parent_fd,
                )
                item.backup_name = None
            except OSError:
                pass
        try:
            _remove_dir_best_effort(
                item.parent_fd, item.staging_name, location, io_reason="SKILL_WRITE_FAILED"
            )
        except SkillError:
            pass
        _cleanup_created_parents(item.created_parents)


def _verify_removable_target(
    parent_fd: int, skill_name: str, assets: Sequence[SkillAsset], location: str
) -> list[str]:
    _require_dir_writable(parent_fd, location, io_reason="SKILL_REMOVE_FAILED")
    info = _lstat_entry(parent_fd, skill_name, location, io_reason="SKILL_REMOVE_FAILED")
    if info is None:
        raise SkillError("SKILL_NOT_INSTALLED", location)
    if stat.S_ISLNK(info.st_mode):
        raise SkillError("SKILL_SYMLINK_REJECTED", location)
    if not stat.S_ISDIR(info.st_mode):
        raise SkillError("SKILL_TARGET_NOT_DIRECTORY", location)
    with _open_existing_subdir(
        parent_fd, skill_name, location, io_reason="SKILL_REMOVE_FAILED"
    ) as skill_fd:
        existing_files, existing_dirs = _scan_existing_skill_dir(
            skill_fd,
            (),
            location,
            io_reason="SKILL_REMOVE_FAILED",
            require_writable=True,
        )
        return _validate_managed_contents(existing_files, existing_dirs, assets, location)


def _prepare_remove_one(
    base_fd: int,
    route: tuple[str, tuple[str, ...]],
    skill_name: str,
    assets: Sequence[SkillAsset],
    location: str,
) -> _PreparedRemove:
    label, parent_parts = route
    walked = _walk_existing_parents(
        base_fd,
        parent_parts,
        location=location,
        missing_reason="SKILL_NOT_INSTALLED",
        io_reason="SKILL_REMOVE_FAILED",
    )
    assert walked is not None
    current_fd, opened = walked
    try:
        existing = _verify_removable_target(current_fd, skill_name, assets, location)
        return _PreparedRemove(label, parent_parts, current_fd, opened, tuple(existing))
    except BaseException:
        for fd in reversed(opened):
            _close_quietly(fd)
        raise


def _move_aside_for_remove(prepared: _PreparedRemove, skill_name: str, location: str) -> None:
    temp_name = f".eosa-skill-remove-{secrets.token_hex(8)}"
    try:
        os.rename(
            skill_name,
            temp_name,
            src_dir_fd=prepared.parent_fd,
            dst_dir_fd=prepared.parent_fd,
        )
    except OSError:
        raise SkillError("SKILL_REMOVE_FAILED", location) from None
    prepared.temp_name = temp_name


def _rollback_removed(items: Sequence[_PreparedRemove], skill_name: str) -> None:
    """Restore moved-aside skill directories on failure; never delete unrecovered temps."""
    for item in reversed(items):
        if item.temp_name is not None:
            try:
                os.rename(
                    item.temp_name,
                    skill_name,
                    src_dir_fd=item.parent_fd,
                    dst_dir_fd=item.parent_fd,
                )
                item.temp_name = None
            except OSError:
                pass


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


def _cleanup_committed_backups(items: Sequence[_PreparedInstall], location: str) -> None:
    """Remove backup directories only after every install target has committed."""
    for item in items:
        if item.backup_name is None:
            continue
        try:
            _remove_dir_best_effort(
                item.parent_fd,
                item.backup_name,
                location,
                io_reason="SKILL_WRITE_FAILED",
            )
        except SkillError:
            pass


def install_skill(
    *,
    skill_name: str = DEFAULT_SKILL,
    target: str | None = None,
    project: Path | None = None,
    dest: Path | None = None,
    force: bool = False,
) -> tuple[tuple[SkillAsset, ...], tuple[SkillDestinationResult, ...]]:
    """Install one packaged skill atomically into validated destination directories."""
    validated = _validate_skill_name(skill_name)
    assets = load_packaged_skill(validated)
    base, location, routes = _resolve_routes(target, project, dest)
    _check_destination_paths(_check_base_path(base, location), routes, validated, location)
    with _open_base_dir(base, location, io_reason="SKILL_WRITE_FAILED") as (base_fd, base_display):
        for _, parent_parts in routes:
            _preflight_install_route(
                base_fd, parent_parts, validated, assets, force=force, location=location
            )
        prepared: list[_PreparedInstall] = []
        try:
            for route in routes:
                prepared.append(
                    _stage_one(
                        base_fd,
                        route,
                        validated,
                        assets,
                        force=force,
                        location=location,
                    )
                )
            for item in prepared:
                _commit_prepared(item, validated, assets, force=force, location=location)
        except BaseException:
            _rollback_prepared(prepared, validated, location)
            raise
        else:
            _cleanup_committed_backups(prepared, location)
        finally:
            for item in prepared:
                for fd in reversed(item.opened_fds):
                    _close_quietly(fd)
        written = tuple(asset.relative_path for asset in assets)
        results = tuple(
            SkillDestinationResult(
                item.label, str(base_display.joinpath(*item.parent_parts, validated)), written
            )
            for item in prepared
        )
    return assets, results


def remove_skill(
    *,
    skill_name: str = DEFAULT_SKILL,
    target: str | None = None,
    project: Path | None = None,
    dest: Path | None = None,
) -> tuple[tuple[SkillAsset, ...], tuple[SkillDestinationResult, ...]]:
    """Safely remove an installed skill directory without touching unmanaged files or configs."""
    validated = _validate_skill_name(skill_name)
    assets = load_packaged_skill(validated)
    base, location, routes = _resolve_routes(target, project, dest)
    _check_destination_paths(_check_base_path(base, location), routes, validated, location)
    with _open_base_dir(base, location, io_reason="SKILL_REMOVE_FAILED") as (base_fd, base_display):
        prepared: list[_PreparedRemove] = []
        try:
            for route in routes:
                prepared.append(
                    _prepare_remove_one(base_fd, route, validated, assets, location)
                )
            for item in prepared:
                _move_aside_for_remove(item, validated, location)
        except BaseException:
            _rollback_removed(prepared, validated)
            raise
        else:
            for item in prepared:
                assert item.temp_name is not None
                _remove_dir_best_effort(
                    item.parent_fd,
                    item.temp_name,
                    location,
                    io_reason="SKILL_REMOVE_FAILED",
                )
        finally:
            for item in prepared:
                for fd in reversed(item.opened_fds):
                    _close_quietly(fd)
        results = tuple(
            SkillDestinationResult(
                item.label,
                str(base_display.joinpath(*item.parent_parts, validated)),
                item.files,
            )
            for item in prepared
        )
    return assets, results
