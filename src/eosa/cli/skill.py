"""List, install, or remove the packaged eosa-review agent skill."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Final, cast

from eosa.cli.evidence import ReportOutput, run_cli, usage_error
from eosa.cli.statistics_input import common_input_error
from eosa.service.skills import (
    DEFAULT_SKILL,
    PACKAGED_SKILLS,
    TARGET_CHOICES,
    SkillAsset,
    SkillDestinationResult,
    SkillError,
    install_skill,
    load_packaged_skill,
    remove_skill,
)

RESULT_SCHEMA: Final = "skill_operation.v1"
LIMITATIONS: Final[list[str]] = [
    "SKILL_IS_AGENT_GUIDANCE_NOT_VALIDATOR",
    "NO_CLI_OR_MCP_REGISTRATION_PERFORMED",
    "NO_USER_INSTRUCTION_FILES_MODIFIED",
    "NO_APPROVAL_AUTHORITY",
]
_NEXT_ACTIONS: Final[dict[str, list[str]]] = {
    "list": ["INSTALL_SKILL_TO_AGENT_TARGET"],
    "install": ["VERIFY_AGENT_SESSION_LOADS_SKILL"],
    "remove": ["CONFIRM_SKILL_REMOVAL_IN_AGENT_SESSION"],
}


def _add_destination_options(parser: argparse.ArgumentParser) -> None:
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument(
        "--target",
        choices=TARGET_CHOICES,
        help=(
            "Agent skill location under --project: agents/codex/antigravity/opencode "
            "(.agents/skills/eosa-review), claude (.claude/skills/eosa-review), or all (both)."
        ),
    )
    group.add_argument(
        "--dest",
        type=str,
        default=None,
        metavar="DIR",
        help="Existing non-symlink directory (real path) to hold the eosa-review skill folder.",
    )
    parser.add_argument(
        "--project",
        type=str,
        default=None,
        metavar="DIR",
        help=(
            "Existing non-symlink project directory (real path) for --target "
            "(defaults to current working directory)."
        ),
    )
    parser.add_argument(
        "--name",
        choices=PACKAGED_SKILLS,
        default=DEFAULT_SKILL,
        help="Packaged skill name (default: eosa-review).",
    )


def configure(parser: argparse.ArgumentParser) -> None:
    parser.description = (
        "Inspect, install, or remove the packaged eosa-review agent skill without cloning the "
        "repository. Never modifies AGENTS.md, CLAUDE.md, or MCP client configuration."
    )
    subparsers = parser.add_subparsers(dest="skill_command", required=True)

    listing = subparsers.add_parser("list", help="List packaged skill files and SHA-256 digests.")
    listing.add_argument(
        "--name",
        choices=PACKAGED_SKILLS,
        default=DEFAULT_SKILL,
        help="Packaged skill name (default: eosa-review).",
    )
    listing.add_argument("--json", action="store_true", help="Emit skill_operation.v1 JSON.")

    install = subparsers.add_parser(
        "install",
        help="Install the packaged skill into .agents/skills, .claude/skills, or --dest.",
    )
    _add_destination_options(install)
    install.add_argument(
        "--force",
        action="store_true",
        help="Replace an existing non-symlink eosa-review skill directory.",
    )
    install.add_argument("--json", action="store_true", help="Emit skill_operation.v1 JSON.")

    remove = subparsers.add_parser(
        "remove",
        help="Safely remove an installed eosa-review skill directory.",
    )
    _add_destination_options(remove)
    remove.add_argument("--json", action="store_true", help="Emit skill_operation.v1 JSON.")


def _build_report(
    action: str,
    skill: str,
    assets: tuple[SkillAsset, ...],
    destinations: tuple[SkillDestinationResult, ...],
) -> dict[str, object]:
    return {
        "schema": RESULT_SCHEMA,
        "action": action,
        "skill": skill,
        "status": "ok",
        "files": [asset.summary() for asset in assets],
        "destinations": [item.render() for item in destinations],
        "next_actions": list(_NEXT_ACTIONS[action]),
        "limitations": list(LIMITATIONS),
    }


def _parse_optional_path(raw: str | None, location: str) -> Path | None:
    if raw is None:
        return None
    if not raw or not raw.strip():
        raise SkillError("SKILL_PATH_INVALID", location)
    return Path(raw)


def _produce(args: argparse.Namespace) -> dict[str, object]:
    action = cast(str, args.skill_command)
    skill = cast(str, args.name)
    try:
        if action == "list":
            assets = load_packaged_skill(skill)
            return _build_report(action, skill, assets, ())
        raw_dest = cast(str | None, args.dest)
        raw_project = cast(str | None, args.project)
        if raw_dest is not None and raw_project is not None:
            raise usage_error()
        dest = _parse_optional_path(raw_dest, "/dest")
        project = _parse_optional_path(raw_project, "/project")
        target = cast(str | None, args.target)
        if action == "install":
            assets, destinations = install_skill(
                skill_name=skill,
                target=target,
                project=project,
                dest=dest,
                force=bool(args.force),
            )
            return _build_report(action, skill, assets, destinations)
        assets, destinations = remove_skill(
            skill_name=skill,
            target=target,
            project=project,
            dest=dest,
        )
        return _build_report(action, skill, assets, destinations)
    except SkillError as exc:
        raise common_input_error(exc.reason, exc.location, code=exc.code) from None


def _human(report: dict[str, object]) -> str:
    action = cast(str, report["action"])
    skill = cast(str, report["skill"])
    files = cast(list[dict[str, object]], report["files"])
    destinations = cast(list[dict[str, object]], report["destinations"])
    if action == "list":
        lines = [f"Packaged skill: {skill} ({len(files)} files)"]
        lines.extend(f"  {row['path']} ({row['bytes']} B, {row['sha256']})" for row in files)
        return "\n".join(lines)
    verb = "Installed" if action == "install" else "Removed"
    lines = [f"{verb} skill {skill}:"]
    for item in destinations:
        item_files = cast(list[str], item["files"])
        lines.append(f"  [{item['target']}] {item['path']} ({len(item_files)} files)")
    lines.append("No AGENTS.md, CLAUDE.md, or MCP client config was modified.")
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    return run_cli("skill", argv, configure, _produce, ReportOutput(RESULT_SCHEMA, human=_human))
