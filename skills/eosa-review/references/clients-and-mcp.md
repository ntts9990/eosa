# Coding agent setup: skills and `eosa-mcp`

This reference covers the four supported coding-agent environments:
**Claude Code**, **Codex**, **Antigravity**, and **OpenCode**.
None of these commands install `eosa` itself, register MCP servers
automatically, add hooks, or modify user instruction files (`AGENTS.md`,
`CLAUDE.md`).

## Install the packaged `eosa-review` skill from the CLI

`eosa` ships `eosa-review` inside the PyPI package, so after
`uv tool install eosa@latest` no repository clone is required:

```sh
# Inspect packaged skill files and SHA-256 digests (read-only)
eosa skill list --json

# Install for Codex, Antigravity, and OpenCode (.agents/skills/eosa-review)
eosa skill install --target agents --project /path/to/your-project --json

# Install for Claude Code (.claude/skills/eosa-review)
eosa skill install --target claude --project /path/to/your-project --json

# Install to both .agents/skills/eosa-review and .claude/skills/eosa-review
eosa skill install --target all --project /path/to/your-project --json

# Export into a custom existing directory (<DIR>/eosa-review)
eosa skill install --dest /path/to/custom-skills --json

# Remove an installed skill directory safely (never touches AGENTS.md or CLAUDE.md)
eosa skill remove --target agents --project /path/to/your-project --json
```

Target aliases `--target codex`, `--target antigravity`, and `--target opencode`
all resolve to `<project>/.agents/skills/eosa-review`. Pass real, symlink-free
paths for `--project` and `--dest` (on macOS `/tmp` is a symlink; resolve with
`pwd -P`). By default, `install` refuses to overwrite existing files
(`SKILL_TARGET_EXISTS`), rejects symlinks (including ancestor symlinks) and
path traversal, and refuses to replace or delete any directory containing
unmanaged files, subdirectories, or hardlinked files. Pass `--force` only when
intentionally replacing an existing managed `eosa-review` directory.

## Per-agent skill paths and `eosa-mcp` configuration

`eosa-mcp` is a client-started read-only local stdio MCP server (no background
daemon or open port). Verify `eosa-mcp --version` on `PATH` before configuring a
client.

| Agent | Project skill path | `eosa-mcp` configuration format |
| --- | --- | --- |
| **Claude Code** | `.claude/skills/eosa-review` | `.mcp.json` or `claude mcp add` (JSON `mcpServers`) |
| **Codex** | `.agents/skills/eosa-review` | `.codex/config.toml` or `~/.codex/config.toml` (TOML `[mcp_servers.eosa]`) |
| **Antigravity** | `.agents/skills/eosa-review` | Client MCP JSON (`mcpServers`) |
| **OpenCode** | `.agents/skills/eosa-review` | `opencode.json` (`mcp.eosa` with `"type": "local"`) |

### Claude Code

Skill installation:

```sh
eosa skill install --target claude --project /path/to/your-project
```

Project MCP config (`.mcp.json`):

```json
{
  "mcpServers": {
    "eosa": {
      "command": "eosa-mcp"
    }
  }
}
```

### Codex

Skill installation:

```sh
eosa skill install --target codex --project /path/to/your-project
```

TOML MCP config (`~/.codex/config.toml` or project `.codex/config.toml`):

```toml
[mcp_servers.eosa]
command = "eosa-mcp"
```

### Antigravity

Skill installation:

```sh
eosa skill install --target antigravity --project /path/to/your-project
```

JSON MCP config (`mcp_config.json`):

```json
{
  "mcpServers": {
    "eosa": {
      "command": "eosa-mcp"
    }
  }
}
```

### OpenCode

Skill installation:

```sh
eosa skill install --target opencode --project /path/to/your-project
```

Project MCP config (`opencode.json`):

```json
{
  "$schema": "https://opencode.ai/config.json",
  "mcp": {
    "eosa": {
      "type": "local",
      "command": ["eosa-mcp"],
      "enabled": true
    }
  }
}
```

## Environment-specific verification caveat

The `eosa-mcp` stdio protocol and `eosa skill install/remove/list` commands are
verified locally by automated tests in this repository. Live client auto-loading
behavior across every version of Claude Code, Codex, Antigravity, and OpenCode
is client-owned and not independently tested inside `eosa`'s test suite. If a
client does not detect a newly installed skill automatically, restart its
session or point it directly to the installed `SKILL.md`.
