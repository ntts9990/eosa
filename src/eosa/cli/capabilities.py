"""Derive the installed agent-facing capability report from CLI and codec registrations."""

from __future__ import annotations

import argparse
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Literal, cast

from eosa.cli.evidence import ReportOutput, run_cli
from eosa.cli.instrument import CAPABILITY_REQUIRED_INPUTS
from eosa.instrument.ingest.formats import external_codecs, native_codecs, trusted_codecs

Configure = Callable[[argparse.ArgumentParser], None]
Handler = Callable[[str, list[str]], int]
type SchemaVersion = Literal["v1", "v2"]


@dataclass(frozen=True)
class CommandProfile:
    """One implemented command mode and the local artifacts it requires and emits."""

    name: str
    required_inputs: tuple[str, ...]
    input_schemas: tuple[str, ...]
    output_schemas: tuple[str, ...]
    v2_only: bool = False

    def render(self) -> dict[str, object]:
        return {
            "name": self.name,
            "required_inputs": list(self.required_inputs),
            "input_schemas": list(self.input_schemas),
            "output_schemas": list(self.output_schemas),
        }


@dataclass(frozen=True)
class CommandDescriptor:
    """The single registration used for help, dispatch, and capability discovery."""

    command: str
    help: str
    configure: Configure
    profiles: tuple[CommandProfile, ...]
    handler: Handler | None = None
    aliases: tuple[str, ...] = ()
    v2_only: bool = False

    def profiles_for(self, schema_version: SchemaVersion) -> tuple[CommandProfile, ...]:
        return tuple(row for row in self.profiles if schema_version == "v2" or not row.v2_only)

    def render(self, schema_version: SchemaVersion) -> dict[str, object]:
        return {
            "command": self.command,
            "aliases": list(self.aliases),
            "profiles": [profile.render() for profile in self.profiles_for(schema_version)],
        }


def profile(
    name: str,
    required_inputs: tuple[str, ...],
    input_schemas: tuple[str, ...],
    output_schemas: tuple[str, ...],
    *,
    v2_only: bool = False,
) -> CommandProfile:
    """Keep descriptor declarations compact while retaining immutable tuple fields."""
    return CommandProfile(name, required_inputs, input_schemas, output_schemas, v2_only)


def report(
    descriptors: Sequence[CommandDescriptor], *, schema_version: SchemaVersion = "v1"
) -> dict[str, object]:
    """Render command registrations and exact installed codec selectors deterministically."""
    native = set(native_codecs())
    external = set(external_codecs())
    trusted = trusted_codecs()
    if native & external or set(trusted) != native | external:
        raise ValueError("INCONSISTENT_CODEC_REGISTRY")
    return {
        "schema": f"capabilities.{schema_version}",
        "commands": [
            descriptor.render(schema_version)
            for descriptor in sorted(descriptors, key=lambda item: item.command)
            if schema_version == "v2" or not descriptor.v2_only
        ],
        "codecs": [
            {
                "format": format_name,
                "format_version": version,
                "classification": "native" if selector in native else "external",
                "commands": ["ingest", "project"],
                "output_schema": "observation.v1",
                "required_inputs": list(CAPABILITY_REQUIRED_INPUTS),
            }
            for selector in sorted(trusted)
            for format_name, version in (selector,)
        ],
    }


def configure(parser: argparse.ArgumentParser) -> None:
    parser.description = (
        "List command and exact codec capabilities derived from this installed program. "
        "The package version alone does not establish capability equivalence."
    )
    parser.add_argument(
        "--schema-version",
        choices=("v1", "v2"),
        default="v1",
        help="Select the compatibility catalog (v1) or the full installed catalog (v2).",
    )
    parser.add_argument("--json", action="store_true", help="Emit the selected capabilities JSON.")


def _output_schema(args: argparse.Namespace) -> str:
    return f"capabilities.{args.schema_version}"


def _produce(args: argparse.Namespace) -> dict[str, object]:
    from eosa.cli.main import COMMAND_DESCRIPTORS

    return report(COMMAND_DESCRIPTORS, schema_version=cast(SchemaVersion, args.schema_version))


def main(argv: list[str]) -> int:
    return run_cli("capabilities", argv, configure, _produce, ReportOutput(_output_schema))
