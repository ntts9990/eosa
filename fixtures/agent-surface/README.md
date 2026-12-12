# Agent-surface evaluation fixtures

The snapshots and suites in this checkout are offline regression inputs for
0.0.3, with eosa names and new SHA-256 pins. The original evaluation metadata
and pins are recorded at commit `c441642f6393fe785a69b74af0fb62bc7b31e82d`.

- The first evaluation used the [v1 catalog](https://github.com/ntts9990/eosa/blob/c441642f6393fe785a69b74af0fb62bc7b31e82d/fixtures/agent-surface/tool-catalog-seven.v1.json),
  [intent suite](https://github.com/ntts9990/eosa/blob/c441642f6393fe785a69b74af0fb62bc7b31e82d/fixtures/agent-surface/selection-intents.v1.json),
  and [v1 scorer](https://github.com/ntts9990/eosa/blob/c441642f6393fe785a69b74af0fb62bc7b31e82d/scripts/evaluate_agent_surface.py).
- The original v2 inputs include the [seven-tool catalog](https://github.com/ntts9990/eosa/blob/c441642f6393fe785a69b74af0fb62bc7b31e82d/fixtures/agent-surface/tool-catalog-current-seven.v2.json)
  and [22-tool catalog](https://github.com/ntts9990/eosa/blob/c441642f6393fe785a69b74af0fb62bc7b31e82d/fixtures/agent-surface/tool-catalog-twenty-two.v2.json)
  pinned by the [v2 scorer](https://github.com/ntts9990/eosa/blob/c441642f6393fe785a69b74af0fb62bc7b31e82d/scripts/evaluate_agent_surface_v2.py).

Consult the live `eosa-mcp` catalog for installed tools.
