"""CLI and safety tests for listing, installing, and removing the packaged eosa-review skill."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Protocol, cast

import pytest
from _repo_paths import repo_root
from jsonschema import Draft202012Validator

from eosa.cli import main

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
    monkeypatch.chdir(tmp_path)
    code, report = _run_json(["skill", "install", "--target", "agents"], capsys)
    assert code == 0
    assert report["destinations"][0]["target"] == "agents"
    assert (tmp_path / ".agents/skills/eosa-review/SKILL.md").is_file()
    code, removed = _run_json(["skill", "remove", "--target", "agents"], capsys)
    assert code == 0
    assert removed["action"] == "remove"
    assert not (tmp_path / ".agents/skills/eosa-review").exists()

