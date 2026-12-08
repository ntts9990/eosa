# underwrite has been renamed to mapae

This final `underwrite` release (0.2.1) contains no evaluation code. It only
tells you where the project went. The maintainer renamed the project for name
distinctiveness and to avoid confusion with existing names.

| Before | Now |
| --- | --- |
| `pip install underwrite` / `uv tool install underwrite` | `pip install mapae` / `uv tool install mapae` |
| `underwrite`, `underwrite-mcp` | `mapae`, `mapae-mcp` |
| `import underwrite`, `import underwrite_core` | `import mapae`, `import mapae_core` |
| MCP tools `underwrite_*` | MCP tools `mapae_*` |

After installing this release, `import underwrite` raises `ImportError` and the
`underwrite` and `underwrite-mcp` commands print these directions and exit 2.
Nothing runs silently under the old name, so a changed result contract cannot
pass for an old one.

To keep the last working release under the old name, pin `underwrite==0.2.0`.
Records and results written by `underwrite` stay readable by mapae. See the
[migration guide](https://github.com/ntts9990/mapae/blob/main/MIGRATION.md).
