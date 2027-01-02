"""CLI and safety tests for listing, installing, and removing the packaged eosa-review skill."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Protocol, cast

import pytest
from _repo_paths import repo_root
from jsonschema import Draft202012Validator

from eosa.cli import main
from eosa.service import skills as skill_service

ROOT = repo_root(Path(__file__).resolve())
SKILL_SOURCE = ROOT / "skills/eosa-review"
ERROR_EXIT = 2


class Validator(Protocol):
    def validate(self, instance: object) -> None: ...


def _validator(name: str) -> Validator:
    schema = json.loads((ROOT / "contracts" / f"{name}.schema.json").read_bytes())
    Draft202012Validator.check_schema(schema)
    return cast("Validator", Draft202012Validator(schema))


def _source_files() -> dict[str, bytes]:
    return {
        path.relative_to(SKILL_SOURCE).as_posix(): path.read_bytes()
        for path in sorted(SKILL_SOURCE.rglob("*"))
        if path.is_file()
    }


def _run_json(
    argv: list[str], capsys: pytest.CaptureFixture[str]
) -> tuple[int, dict[str, Any]]:
    code = main.main([*argv, "--json"])
    streams = capsys.readouterr()
    if code == 0:
        assert streams.err == ""
        payload = cast(dict[str, Any], json.loads(streams.out))
        _validator("skill_operation.v1").validate(payload)
        return code, payload
    assert streams.out == ""
    error = cast(dict[str, Any], json.loads(streams.err))
    _validator("evidence_error.v2").validate(error)
    return code, error


def test_skill_list_matches_authored_skill_bytes(capsys: pytest.CaptureFixture[str]) -> None:
    code, report = _run_json(["skill", "list"], capsys)
    assert code == 0
    assert report["action"] == "list"
    assert report["skill"] == "eosa-review"
    assert report["destinations"] == []
    expected = _source_files()
    assert [row["path"] for row in report["files"]] == sorted(expected)
    assert {row["path"]: row["bytes"] for row in report["files"]} == {
        name: len(data) for name, data in expected.items()
    }

    assert main.main(["skill", "list"]) == 0
    human = capsys.readouterr()
    assert human.err == ""
    assert "Packaged skill: eosa-review" in human.out


@pytest.mark.parametrize(
    ("target", "expected_subdir", "expected_label"),
    [
        ("agents", ".agents/skills/eosa-review", "agents"),
        ("codex", ".agents/skills/eosa-review", "agents"),
        ("antigravity", ".agents/skills/eosa-review", "agents"),
        ("opencode", ".agents/skills/eosa-review", "agents"),
        ("claude", ".claude/skills/eosa-review", "claude"),
    ],
)
def test_skill_install_and_remove_target_presets(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    target: str,
    expected_subdir: str,
    expected_label: str,
) -> None:
    project = tmp_path / "project"
    project.mkdir()
    agents_md = project / "AGENTS.md"
    claude_md = project / "CLAUDE.md"
    agents_md.write_text("# user agents\n", encoding="utf-8")
    claude_md.write_text("# user claude\n", encoding="utf-8")

    code, report = _run_json(
        ["skill", "install", "--target", target, "--project", str(project)], capsys
    )
    assert code == 0
    assert report["action"] == "install"
    assert len(report["destinations"]) == 1
    assert report["destinations"][0]["target"] == expected_label

    installed_dir = project / expected_subdir
    expected = _source_files()
    for rel, content in expected.items():
        path = installed_dir / rel
        assert path.is_file() and not path.is_symlink()
        assert path.read_bytes() == content
    assert agents_md.read_text(encoding="utf-8") == "# user agents\n"
    assert claude_md.read_text(encoding="utf-8") == "# user claude\n"

    code, removed = _run_json(
        ["skill", "remove", "--target", target, "--project", str(project)], capsys
    )
    assert code == 0
    assert removed["action"] == "remove"
    assert not installed_dir.exists()
    assert installed_dir.parent.is_dir()
    assert agents_md.read_text(encoding="utf-8") == "# user agents\n"
    assert claude_md.read_text(encoding="utf-8") == "# user claude\n"


def test_skill_install_all_and_atomic_preflight_on_collision(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    project = tmp_path / "project"
    project.mkdir()
    claude_existing = project / ".claude/skills/eosa-review"
    claude_existing.mkdir(parents=True)
    sentinel = claude_existing / "SKILL.md"
    sentinel.write_text("existing\n", encoding="utf-8")

    code, error = _run_json(
        ["skill", "install", "--target", "all", "--project", str(project)], capsys
    )
    assert code == ERROR_EXIT
    assert error["reason"] == "SKILL_TARGET_EXISTS"
    assert not (project / ".agents/skills/eosa-review").exists()
    assert sentinel.read_text(encoding="utf-8") == "existing\n"

    code, report = _run_json(
        ["skill", "install", "--target", "all", "--project", str(project), "--force"], capsys
    )
    assert code == 0
    assert [row["target"] for row in report["destinations"]] == ["agents", "claude"]
    assert (project / ".agents/skills/eosa-review/SKILL.md").read_bytes() == (
        SKILL_SOURCE / "SKILL.md"
    ).read_bytes()
    assert (project / ".claude/skills/eosa-review/SKILL.md").read_bytes() == (
        SKILL_SOURCE / "SKILL.md"
    ).read_bytes()

    code, removed = _run_json(
        ["skill", "remove", "--target", "all", "--project", str(project)], capsys
    )
    assert code == 0
    assert removed["action"] == "remove"
    assert not (project / ".agents/skills/eosa-review").exists()
    assert not (project / ".claude/skills/eosa-review").exists()


def test_skill_install_dest_and_usage_errors(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    dest = tmp_path / "custom"
    dest.mkdir()

    code, report = _run_json(["skill", "install", "--dest", str(dest)], capsys)
    assert code == 0
    assert report["destinations"][0]["target"] == "dest"
    assert (dest / "eosa-review/SKILL.md").read_bytes() == (SKILL_SOURCE / "SKILL.md").read_bytes()

    code, err = _run_json(["skill", "install", "--dest", str(dest)], capsys)
    assert code == ERROR_EXIT
    assert err["reason"] == "SKILL_TARGET_EXISTS"

    code, err = _run_json(
        ["skill", "install", "--dest", str(dest), "--project", str(tmp_path)], capsys
    )
    assert code == ERROR_EXIT
    assert err["code"] == "USAGE_ERROR"

    code, removed = _run_json(["skill", "remove", "--dest", str(dest)], capsys)
    assert code == 0
    assert removed["action"] == "remove"
    assert not (dest / "eosa-review").exists()


def test_skill_install_and_remove_reject_symlinks_and_path_traversal(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    real_dir = tmp_path / "real"
    real_dir.mkdir()
    linked_project = tmp_path / "linked-project"
    linked_project.symlink_to(real_dir)

    code, err = _run_json(
        ["skill", "install", "--target", "agents", "--project", str(linked_project)], capsys
    )
    assert code == ERROR_EXIT
    assert err["reason"] == "SKILL_SYMLINK_REJECTED"

    # Symlinked intermediate .agents directory
    proj_mid = tmp_path / "proj-mid"
    proj_mid.mkdir()
    (proj_mid / ".agents").symlink_to(real_dir)
    code, err = _run_json(
        ["skill", "install", "--target", "agents", "--project", str(proj_mid)], capsys
    )
    assert code == ERROR_EXIT
    assert err["reason"] == "SKILL_SYMLINK_REJECTED"

    # Symlinked skill directory even with --force
    proj_leaf = tmp_path / "proj-leaf"
    (proj_leaf / ".agents/skills").mkdir(parents=True)
    (proj_leaf / ".agents/skills/eosa-review").symlink_to(real_dir)
    code, err = _run_json(
        ["skill", "install", "--target", "agents", "--project", str(proj_leaf), "--force"], capsys
    )
    assert code == ERROR_EXIT
    assert err["reason"] == "SKILL_SYMLINK_REJECTED"

    # Symlink nested inside existing skill directory even with --force and remove
    proj_nested = tmp_path / "proj-nested"
    nested_dir = proj_nested / ".agents/skills/eosa-review"
    nested_dir.mkdir(parents=True)
    (nested_dir / "SKILL.md").write_text("x\n", encoding="utf-8")
    outside = tmp_path / "outside.txt"
    outside.write_text("secret\n", encoding="utf-8")
    (nested_dir / "escape.md").symlink_to(outside)

    code, err = _run_json(
        ["skill", "install", "--target", "agents", "--project", str(proj_nested), "--force"],
        capsys,
    )
    assert code == ERROR_EXIT
    assert err["reason"] == "SKILL_SYMLINK_REJECTED"
    assert outside.read_text(encoding="utf-8") == "secret\n"

    code, err = _run_json(
        ["skill", "remove", "--target", "agents", "--project", str(proj_nested)], capsys
    )
    assert code == ERROR_EXIT
    assert err["reason"] == "SKILL_SYMLINK_REJECTED"
    assert outside.read_text(encoding="utf-8") == "secret\n"

    # Path traversal with ..
    code, err = _run_json(
        ["skill", "install", "--dest", str(tmp_path / "real" / ".." / "escape")], capsys
    )
    assert code == ERROR_EXIT
    assert err["reason"] == "SKILL_PATH_INVALID"


def test_skill_refuses_unrelated_directory_and_regular_file_collision(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    project = tmp_path / "project"
    unrelated = project / ".agents/skills/eosa-review"
    unrelated.mkdir(parents=True)
    keep = unrelated / "notes.txt"
    keep.write_text("do not delete\n", encoding="utf-8")

    code, err = _run_json(
        ["skill", "install", "--target", "agents", "--project", str(project), "--force"], capsys
    )
    assert code == ERROR_EXIT
    assert err["reason"] == "SKILL_DIR_INVALID"
    assert keep.read_text(encoding="utf-8") == "do not delete\n"

    code, err = _run_json(
        ["skill", "remove", "--target", "agents", "--project", str(project)], capsys
    )
    assert code == ERROR_EXIT
    assert err["reason"] == "SKILL_DIR_INVALID"
    assert keep.read_text(encoding="utf-8") == "do not delete\n"

    # Regular file at target path
    proj_file = tmp_path / "proj-file"
    (proj_file / ".claude/skills").mkdir(parents=True)
    regular = proj_file / ".claude/skills/eosa-review"
    regular.write_text("not a dir\n", encoding="utf-8")
    code, err = _run_json(
        ["skill", "install", "--target", "claude", "--project", str(proj_file), "--force"], capsys
    )
    assert code == ERROR_EXIT
    assert err["reason"] == "SKILL_TARGET_NOT_DIRECTORY"
    assert regular.read_text(encoding="utf-8") == "not a dir\n"


def test_skill_command_is_v2_only_and_preserves_v1_catalog(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main.main(["capabilities", "--json"]) == 0
    v1 = json.loads(capsys.readouterr().out)
    assert "skill" not in {row["command"] for row in v1["commands"]}

    assert main.main(["capabilities", "--schema-version", "v2", "--json"]) == 0
    v2 = json.loads(capsys.readouterr().out)
    skill_entry = next(row for row in v2["commands"] if row["command"] == "skill")
    assert [profile["name"] for profile in skill_entry["profiles"]] == [
        "list",
        "install",
        "remove",
    ]


def test_skill_install_defaults_project_to_cwd(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    real_tmp = tmp_path.resolve()
    monkeypatch.chdir(real_tmp)
    code, report = _run_json(["skill", "install", "--target", "agents"], capsys)
    assert code == 0
    assert report["destinations"][0]["target"] == "agents"
    assert (real_tmp / ".agents/skills/eosa-review/SKILL.md").is_file()
    code, removed = _run_json(["skill", "remove", "--target", "agents"], capsys)
    assert code == 0
    assert removed["action"] == "remove"
    assert not (real_tmp / ".agents/skills/eosa-review").exists()


@pytest.mark.parametrize(
    "case",
    [
        "user-file",
        "space-file",
        "nested-custom-dir",
        "empty-subdir-with-skill",
        "empty-subdir-only",
        "skill-md-is-dir",
        "empty-skill-dir",
        "hardlink-skill-md",
    ],
)
def test_skill_rejects_unmanaged_entries_empty_dirs_and_hardlinks(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], case: str
) -> None:
    project = tmp_path.resolve() / "project"
    skill_dir = project / ".agents/skills/eosa-review"
    skill_dir.mkdir(parents=True)
    preserved: Path | None = None

    if case == "user-file":
        (skill_dir / "SKILL.md").write_text("managed\n", encoding="utf-8")
        preserved = skill_dir / "USER_SECRET.txt"
        preserved.write_text("keep me\n", encoding="utf-8")
    elif case == "space-file":
        (skill_dir / "SKILL.md").write_text("managed\n", encoding="utf-8")
        preserved = skill_dir / "my notes.txt"
        preserved.write_text("keep spaces\n", encoding="utf-8")
    elif case == "nested-custom-dir":
        (skill_dir / "SKILL.md").write_text("managed\n", encoding="utf-8")
        (skill_dir / "custom_dir").mkdir()
        preserved = skill_dir / "custom_dir/notes.md"
        preserved.write_text("keep nested\n", encoding="utf-8")
    elif case == "empty-subdir-with-skill":
        (skill_dir / "SKILL.md").write_text("managed\n", encoding="utf-8")
        preserved = skill_dir / "empty_user_folder/deep"
        preserved.mkdir(parents=True)
    elif case == "empty-subdir-only":
        preserved = skill_dir / "empty_user_folder/deep"
        preserved.mkdir(parents=True)
    elif case == "skill-md-is-dir":
        preserved = skill_dir / "SKILL.md"
        preserved.mkdir()
    elif case == "hardlink-skill-md":
        external = tmp_path.resolve() / "external-secret.txt"
        external.write_text("linked secret\n", encoding="utf-8")
        preserved = skill_dir / "SKILL.md"
        os.link(external, preserved)

    for argv in (
        ["skill", "remove", "--target", "agents", "--project", str(project)],
        ["skill", "install", "--target", "agents", "--project", str(project), "--force"],
    ):
        code, err = _run_json(argv, capsys)
        assert code == ERROR_EXIT
        assert err["reason"] == "SKILL_DIR_INVALID"
        assert skill_dir.is_dir()
        if preserved is not None:
            assert preserved.exists()


def test_skill_install_force_preserves_existing_on_mid_write_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    project = tmp_path.resolve() / "project"
    project.mkdir()
    code, _ = _run_json(
        ["skill", "install", "--target", "agents", "--project", str(project)], capsys
    )
    assert code == 0
    skill_dir = project / ".agents/skills/eosa-review"
    (skill_dir / "SKILL.md").write_text("previous version\n", encoding="utf-8")

    real_write = skill_service._write_asset  # pyright: ignore[reportPrivateUsage]
    calls = 0

    fail_on_write = 3

    def fail_third(skill_fd: int, asset: skill_service.SkillAsset, location: str) -> None:
        nonlocal calls
        calls += 1
        if calls == fail_on_write:
            raise skill_service.SkillError("SKILL_WRITE_FAILED", location)
        real_write(skill_fd, asset, location)

    monkeypatch.setattr(skill_service, "_write_asset", fail_third)
    code, err = _run_json(
        ["skill", "install", "--target", "agents", "--project", str(project), "--force"], capsys
    )
    assert code == ERROR_EXIT
    assert err["reason"] == "SKILL_WRITE_FAILED"
    assert (skill_dir / "SKILL.md").read_text(encoding="utf-8") == "previous version\n"
    leftovers = [p.name for p in (project / ".agents/skills").iterdir()]
    assert leftovers == ["eosa-review"]


def test_skill_install_force_rolls_back_on_rename_failure_and_target_all(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    project = tmp_path.resolve() / "project"
    project.mkdir()
    code, _ = _run_json(
        ["skill", "install", "--target", "all", "--project", str(project)], capsys
    )
    assert code == 0
    agents_skill = project / ".agents/skills/eosa-review/SKILL.md"
    claude_skill = project / ".claude/skills/eosa-review/SKILL.md"
    agents_skill.write_text("old agents\n", encoding="utf-8")
    claude_skill.write_text("old claude\n", encoding="utf-8")

    real_rename = os.rename
    rename_calls = 0

    fail_on_rename = 4

    def fail_fourth_rename(src: Any, dst: Any, **kwargs: Any) -> None:
        nonlocal rename_calls
        rename_calls += 1
        # 1: agents->backup, 2: stage->agents, 3: claude->backup, 4: stage->claude (fail!)
        if rename_calls == fail_on_rename:
            raise OSError("simulated rename failure")
        real_rename(src, dst, **kwargs)

    monkeypatch.setattr(os, "rename", fail_fourth_rename)
    code, err = _run_json(
        ["skill", "install", "--target", "all", "--project", str(project), "--force"], capsys
    )
    assert code == ERROR_EXIT
    assert err["reason"] == "SKILL_WRITE_FAILED"
    assert agents_skill.read_text(encoding="utf-8") == "old agents\n"
    assert claude_skill.read_text(encoding="utf-8") == "old claude\n"
    assert [p.name for p in (project / ".agents/skills").iterdir()] == ["eosa-review"]
    assert [p.name for p in (project / ".claude/skills").iterdir()] == ["eosa-review"]


def test_skill_rejects_ancestor_symlinks_on_project_and_dest(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    real_parent = tmp_path.resolve() / "real-parent"
    sub = real_parent / "child"
    sub.mkdir(parents=True)
    link_parent = tmp_path.resolve() / "link-parent"
    link_parent.symlink_to(real_parent)
    aliased_sub = link_parent / "child"

    for argv in (
        ["skill", "install", "--target", "agents", "--project", str(aliased_sub)],
        ["skill", "install", "--dest", str(aliased_sub)],
        ["skill", "remove", "--target", "agents", "--project", str(aliased_sub)],
        ["skill", "remove", "--dest", str(aliased_sub)],
    ):
        code, err = _run_json(argv, capsys)
        assert code == ERROR_EXIT
        assert err["reason"] == "SKILL_SYMLINK_REJECTED"
    assert list(sub.iterdir()) == []


@pytest.mark.parametrize(
    ("argv", "expected_location"),
    [
        (["skill", "install", "--dest", ""], "/dest"),
        (["skill", "install", "--dest", "   "], "/dest"),
        (["skill", "install", "--target", "agents", "--project", ""], "/project"),
        (["skill", "install", "--target", "agents", "--project", "   "], "/project"),
        (["skill", "install", "--dest", "/"], "/dest"),
        (["skill", "install", "--target", "agents", "--project", "/"], "/project"),
        (["skill", "remove", "--dest", ""], "/dest"),
        (["skill", "remove", "--dest", "/"], "/dest"),
    ],
)
def test_skill_rejects_empty_whitespace_and_filesystem_root_paths(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    argv: list[str],
    expected_location: str,
) -> None:
    real_tmp = tmp_path.resolve()
    monkeypatch.chdir(real_tmp)
    code, err = _run_json(argv, capsys)
    assert code == ERROR_EXIT
    assert err["reason"] == "SKILL_PATH_INVALID"
    assert err["location"] == expected_location
    assert list(real_tmp.iterdir()) == []


def _assert_installed_intact(skill_dir: Path, expected: dict[str, bytes]) -> None:
    actual = {
        path.relative_to(skill_dir).as_posix(): path.read_bytes()
        for path in sorted(skill_dir.rglob("*"))
        if path.is_file()
    }
    assert actual == expected


def test_skill_install_force_preserves_backup_when_rollback_rename_also_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    project = tmp_path.resolve() / "project"
    project.mkdir()
    code, _ = _run_json(
        ["skill", "install", "--target", "agents", "--project", str(project)], capsys
    )
    assert code == 0
    skill_dir = project / ".agents/skills/eosa-review"
    (skill_dir / "SKILL.md").write_text("precious previous version\n", encoding="utf-8")

    real_rename = os.rename
    rename_calls = 0

    def fail_second_and_third(src: Any, dst: Any, **kwargs: Any) -> None:
        nonlocal rename_calls
        rename_calls += 1
        # 1: eosa-review->backup, 2: stage->eosa-review (fail), 3: backup->eosa-review (fail)
        if rename_calls in {2, 3}:
            raise OSError("simulated double rename failure")
        real_rename(src, dst, **kwargs)

    monkeypatch.setattr(os, "rename", fail_second_and_third)
    code, err = _run_json(
        ["skill", "install", "--target", "agents", "--project", str(project), "--force"], capsys
    )
    assert code == ERROR_EXIT
    assert err["reason"] == "SKILL_WRITE_FAILED"
    entries = sorted(p.name for p in (project / ".agents/skills").iterdir())
    backups = [name for name in entries if name.startswith(".eosa-skill-backup-")]
    assert len(backups) == 1
    assert not any(name.startswith(".eosa-skill-stage-") for name in entries)
    backup_dir = project / ".agents/skills" / backups[0]
    assert (backup_dir / "SKILL.md").read_text(encoding="utf-8") == "precious previous version\n"


def test_skill_install_force_target_all_preserves_backup_when_rollback_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    project = tmp_path.resolve() / "project"
    project.mkdir()
    code, _ = _run_json(
        ["skill", "install", "--target", "all", "--project", str(project)], capsys
    )
    assert code == 0
    (project / ".agents/skills/eosa-review/SKILL.md").write_text("old agents\n", encoding="utf-8")
    (project / ".claude/skills/eosa-review/SKILL.md").write_text("old claude\n", encoding="utf-8")

    real_rename = os.rename
    rename_calls = 0

    def fail_claude_and_agents_rollback(src: Any, dst: Any, **kwargs: Any) -> None:
        nonlocal rename_calls
        rename_calls += 1
        # 1: agents->backup, 2: stage->agents, 3: claude->backup, 4: stage->claude (fail),
        # 5: claude backup->eosa-review (ok), 6: agents backup->eosa-review (fail)
        if rename_calls in {4, 6}:
            raise OSError("simulated target-all commit + rollback failure")
        real_rename(src, dst, **kwargs)

    monkeypatch.setattr(os, "rename", fail_claude_and_agents_rollback)
    code, err = _run_json(
        ["skill", "install", "--target", "all", "--project", str(project), "--force"], capsys
    )
    assert code == ERROR_EXIT
    assert err["reason"] == "SKILL_WRITE_FAILED"
    assert (project / ".claude/skills/eosa-review/SKILL.md").read_text(
        encoding="utf-8"
    ) == "old claude\n"
    agent_entries = sorted(p.name for p in (project / ".agents/skills").iterdir())
    backups = [name for name in agent_entries if name.startswith(".eosa-skill-backup-")]
    assert len(backups) == 1
    assert (project / ".agents/skills" / backups[0] / "SKILL.md").read_text(
        encoding="utf-8"
    ) == "old agents\n"


def test_skill_install_all_cleans_newly_created_empty_parents_on_rollback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    project = tmp_path.resolve() / "project"
    project.mkdir()
    # Pre-existing .claude dir with user content must never be removed on rollback.
    preexisting_claude = project / ".claude"
    preexisting_claude.mkdir()
    marker = preexisting_claude / "settings.json"
    marker.write_text("{}\n", encoding="utf-8")

    real_rename = os.rename
    rename_calls = 0
    fail_on_call = 2

    def fail_second_rename(src: Any, dst: Any, **kwargs: Any) -> None:
        nonlocal rename_calls
        rename_calls += 1
        # 1: agents stage->eosa-review (succeeds), 2: claude stage->eosa-review (fail)
        if rename_calls == fail_on_call:
            raise OSError("simulated second target rename failure")
        real_rename(src, dst, **kwargs)

    monkeypatch.setattr(os, "rename", fail_second_rename)
    code, err = _run_json(
        ["skill", "install", "--target", "all", "--project", str(project)], capsys
    )
    assert code == ERROR_EXIT
    assert err["reason"] == "SKILL_WRITE_FAILED"
    assert not (project / ".agents").exists()
    assert not (project / ".claude/skills").exists()
    assert preexisting_claude.is_dir()
    assert marker.read_text(encoding="utf-8") == "{}\n"


def test_skill_remove_two_phase_rolls_back_and_preserves_unrecovered_temp(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    project = tmp_path.resolve() / "project"
    project.mkdir()
    expected = _source_files()
    code, _ = _run_json(
        ["skill", "install", "--target", "all", "--project", str(project)], capsys
    )
    assert code == 0

    # Target 2 rename fails -> target 1 restored cleanly.
    real_rename = os.rename
    calls = 0
    fail_on_call = 2

    def fail_second(src: Any, dst: Any, **kwargs: Any) -> None:
        nonlocal calls
        calls += 1
        if calls == fail_on_call:
            raise OSError("simulated remove phase-1 failure")
        real_rename(src, dst, **kwargs)

    monkeypatch.setattr(os, "rename", fail_second)
    code, err = _run_json(
        ["skill", "remove", "--target", "all", "--project", str(project)], capsys
    )
    assert code == ERROR_EXIT
    assert err["reason"] == "SKILL_REMOVE_FAILED"
    _assert_installed_intact(project / ".agents/skills/eosa-review", expected)
    _assert_installed_intact(project / ".claude/skills/eosa-review", expected)

    # Target 2 rename fails AND rollback rename of target 1 fails -> temp dir preserved.
    calls = 0

    def fail_second_and_third(src: Any, dst: Any, **kwargs: Any) -> None:
        nonlocal calls
        calls += 1
        if calls in {2, 3}:
            raise OSError("simulated remove + rollback failure")
        real_rename(src, dst, **kwargs)

    monkeypatch.setattr(os, "rename", fail_second_and_third)
    code, err = _run_json(
        ["skill", "remove", "--target", "all", "--project", str(project)], capsys
    )
    assert code == ERROR_EXIT
    assert err["reason"] == "SKILL_REMOVE_FAILED"
    agent_entries = sorted(p.name for p in (project / ".agents/skills").iterdir())
    temps = [name for name in agent_entries if name.startswith(".eosa-skill-remove-")]
    assert len(temps) == 1
    _assert_installed_intact(project / ".agents/skills" / temps[0], expected)
    _assert_installed_intact(project / ".claude/skills/eosa-review", expected)


def test_skill_rejects_destination_path_exceeding_contract_max_length(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Keep cur <= 1016 bytes so mkdir succeeds on macOS (PATH_MAX=1024) while
    # cur/eosa-review (len 1028) and cur/.agents/skills/eosa-review (len 1043) exceed 1024.
    cur = tmp_path.resolve()
    target_base_len = 1016
    max_path_len = 1024
    while len(str(cur)) + 81 < target_base_len:
        cur = cur / ("a" * 80)
        cur.mkdir()
    rem = target_base_len - len(str(cur)) - 1
    if rem > 0:
        cur = cur / ("b" * rem)
        cur.mkdir()
    assert len(str(cur / "eosa-review")) > max_path_len

    code, err = _run_json(["skill", "install", "--dest", str(cur)], capsys)
    assert code == ERROR_EXIT
    assert err["code"] == "INVALID_INPUT"
    assert err["reason"] == "SKILL_PATH_INVALID"
    assert err["location"] == "/dest"
    assert list(cur.iterdir()) == []

    code, err = _run_json(
        ["skill", "install", "--target", "agents", "--project", str(cur)], capsys
    )
    assert code == ERROR_EXIT
    assert err["code"] == "INVALID_INPUT"
    assert err["reason"] == "SKILL_PATH_INVALID"
    assert err["location"] == "/project"
    assert list(cur.iterdir()) == []

    # Pre-create an installed skill under cur via dir_fd so remove is tested on an existing dir.
    base_fd = os.open(str(cur), os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.mkdir("eosa-review", 0o755, dir_fd=base_fd)
        skill_fd = os.open("eosa-review", os.O_RDONLY | os.O_DIRECTORY, dir_fd=base_fd)
        try:
            file_fd = os.open(
                "SKILL.md", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644, dir_fd=skill_fd
            )
            try:
                os.write(file_fd, b"existing\n")
            finally:
                os.close(file_fd)
        finally:
            os.close(skill_fd)
        code, err = _run_json(["skill", "remove", "--dest", str(cur)], capsys)
        assert code == ERROR_EXIT
        assert err["code"] == "INVALID_INPUT"
        assert err["reason"] == "SKILL_PATH_INVALID"
        assert err["location"] == "/dest"
        assert os.listdir(base_fd) == ["eosa-review"]
    finally:
        os.close(base_fd)


def test_skill_readonly_directory_returns_typed_error_not_internal_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    if os.geteuid() == 0:
        pytest.skip("root bypasses 0555 directory permissions")
    expected = _source_files()

    readonly_dest = tmp_path.resolve() / "ro-dest"
    readonly_dest.mkdir()
    readonly_dest.chmod(0o555)
    try:
        code, err = _run_json(["skill", "install", "--dest", str(readonly_dest)], capsys)
        assert code == ERROR_EXIT
        assert err["code"] != "INTERNAL_ERROR"
        assert err["reason"] == "SKILL_WRITE_FAILED"
    finally:
        readonly_dest.chmod(0o755)

    # (a) 0555 parent directory preserves all installed files and recovers after chmod 0755.
    project_a = tmp_path.resolve() / "ro-remove-parent"
    project_a.mkdir()
    code, _ = _run_json(
        ["skill", "install", "--target", "agents", "--project", str(project_a)], capsys
    )
    assert code == 0
    skills_parent = project_a / ".agents/skills"
    skills_parent.chmod(0o555)
    try:
        code, err = _run_json(
            ["skill", "remove", "--target", "agents", "--project", str(project_a)], capsys
        )
        assert code == ERROR_EXIT
        assert err["code"] != "INTERNAL_ERROR"
        assert err["reason"] == "SKILL_REMOVE_FAILED"
        _assert_installed_intact(skills_parent / "eosa-review", expected)
    finally:
        skills_parent.chmod(0o755)
    code, removed = _run_json(
        ["skill", "remove", "--target", "agents", "--project", str(project_a)], capsys
    )
    assert code == 0
    assert removed["action"] == "remove"
    assert not (skills_parent / "eosa-review").exists()


def test_skill_remove_readonly_target_all_and_subdir_preserves_files(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    if os.geteuid() == 0:
        pytest.skip("root bypasses 0555 directory permissions")
    expected = _source_files()

    # (b) --target all with 2nd parent 0555 preserves BOTH targets and recovers after chmod 0755.
    project_b = tmp_path.resolve() / "ro-remove-all"
    project_b.mkdir()
    code, _ = _run_json(
        ["skill", "install", "--target", "all", "--project", str(project_b)], capsys
    )
    assert code == 0
    claude_parent = project_b / ".claude/skills"
    claude_parent.chmod(0o555)
    try:
        code, err = _run_json(
            ["skill", "remove", "--target", "all", "--project", str(project_b)], capsys
        )
        assert code == ERROR_EXIT
        assert err["code"] != "INTERNAL_ERROR"
        assert err["reason"] == "SKILL_REMOVE_FAILED"
        _assert_installed_intact(project_b / ".agents/skills/eosa-review", expected)
        _assert_installed_intact(claude_parent / "eosa-review", expected)
    finally:
        claude_parent.chmod(0o755)
    code, removed = _run_json(
        ["skill", "remove", "--target", "all", "--project", str(project_b)], capsys
    )
    assert code == 0
    assert not (project_b / ".agents/skills/eosa-review").exists()
    assert not (claude_parent / "eosa-review").exists()

    # (c) 0555 references/ subdir preserves SKILL.md and all files, and recovers after chmod 0755.
    project_c = tmp_path.resolve() / "ro-remove-subdir"
    project_c.mkdir()
    code, _ = _run_json(
        ["skill", "install", "--target", "agents", "--project", str(project_c)], capsys
    )
    assert code == 0
    skill_dir_c = project_c / ".agents/skills/eosa-review"
    refs_dir_c = skill_dir_c / "references"
    refs_dir_c.chmod(0o555)
    try:
        code, err = _run_json(
            ["skill", "remove", "--target", "agents", "--project", str(project_c)], capsys
        )
        assert code == ERROR_EXIT
        assert err["code"] != "INTERNAL_ERROR"
        assert err["reason"] == "SKILL_REMOVE_FAILED"
        _assert_installed_intact(skill_dir_c, expected)
    finally:
        refs_dir_c.chmod(0o755)
    code, removed = _run_json(
        ["skill", "remove", "--target", "agents", "--project", str(project_c)], capsys
    )
    assert code == 0
    assert removed["action"] == "remove"
    assert not skill_dir_c.exists()


