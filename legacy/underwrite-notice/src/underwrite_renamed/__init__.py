"""Directions printed by the final release under the former name."""

from __future__ import annotations

import sys

MESSAGE = """underwrite has been renamed to mapae.
This final underwrite release has no evaluation code.

  install:   uv tool install mapae    (or: pip install mapae)
  commands:  underwrite -> mapae, underwrite-mcp -> mapae-mcp
  imports:   underwrite -> mapae, underwrite_core -> mapae_core
  MCP tools: underwrite_* -> mapae_*

Existing records and results stay readable by mapae. To keep the old release,
pin underwrite==0.2.0. Migration guide:
https://github.com/ntts9990/mapae/blob/main/MIGRATION.md"""

EXIT_CODE = 2


def main() -> int:
    """Print the directions instead of running any former command."""
    print(MESSAGE, file=sys.stderr)
    return EXIT_CODE
