<div align="center">

<h1>eosa</h1>

**The evaluation is finished. Check the result with eosa, the checker in goppi.**

eosa reads completed evaluation files and tells you, or your coding agent,
what they establish, what they do not show, and what to check next.

[![PyPI](https://img.shields.io/pypi/v/eosa)](https://pypi.org/project/eosa/)
[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue)](https://pypi.org/project/eosa/)
[![CI](https://github.com/ntts9990/eosa/actions/workflows/ci.yml/badge.svg)](https://github.com/ntts9990/eosa/actions/workflows/ci.yml)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue)](https://github.com/ntts9990/eosa/blob/main/LICENSE)

For people: [Install goppi](https://github.com/ntts9990/eosa/blob/main/README.md#install-goppi), or let your agent do the work. Send it the address of its guide and a request:

</div>

```text
https://github.com/ntts9990/eosa/blob/main/AGENT_USAGE.md
Install eosa and tell me what my result file shows.
```

<div align="center">

For agents: read [AGENT_USAGE.md](https://github.com/ntts9990/eosa/blob/main/AGENT_USAGE.md) first. It has the commands for each task and tells you how to read the result.

[**Quickstart**](#quickstart) · [**Formats**](#supported-formats) · [**Agents & MCP**](#use-with-agents-and-mcp) · [**Docs**](#documentation)

**English** · [한국어](https://github.com/ntts9990/eosa/blob/main/README.ko.md)

</div>

## What goppi does

goppi has two commands. `goppi` runs the comparison. `eosa` checks the result.

`goppi` runs the version before a change and the version after it. It uses the same cases and the same verifier. Then it records the differences.

`eosa` reads finished evaluation files and checks some reported counts against the rows. For example, it checks Promptfoo success, failure and error counts and the number of items fetched by the Langfuse CLI. For DeepEval, it checks reported pass and fail counts when every case records whether it passed. Per-metric totals are outside that check. It also tells you what the files do not show. It cannot tell you if the run occurred as the files record it. It does not use a model, a network or credentials.

| Your situation | What to install |
| --- | --- |
| You changed an agent's prompt or settings | `goppi` and `eosa` (default) |
| You want only the comparison | `goppi` only |
| You have only DeepEval, Langfuse or Promptfoo result files | `eosa` only |

`goppi try` and `goppi gate` export the paired result and run the installed `eosa` automatically when `eosa` is present. They print one conclusion line, the reason, the next action, and the path to the saved `eosa` JSON file instead of dumping raw JSON to stdout. If `eosa` is not installed, `goppi try` reports `eosa not checked`; if the first two numbers of the `goppi` and `eosa` versions differ, `goppi` skips the check and prints why along with the selected `eosa` path. In `goppi gate`, both cases are rejected with exit code 3. To run the check directly on an exported directory, see [check a recorded goppi result](https://github.com/ntts9990/eosa/blob/main/AGENT_USAGE.md#check-the-recorded-result-of-a-goppi-test).

goppi does not approve a merge. A person makes that decision.

## Install goppi

For `goppi`, you must have Node.js 24.x or 26.x. On 26.x, use 26.15.1 or later. For `eosa`, you must have [uv](https://docs.astral.sh/uv/). If Python 3.12 or later is not installed, uv downloads it.

On macOS and Linux, use one of these three procedures.

**`goppi` and `eosa` (default)**

```sh
npm install -g @ntts9990/goppi@latest
uv tool install eosa@latest
```

**`goppi` only**

```sh
npm install -g @ntts9990/goppi@latest
```

**`eosa` only**

```sh
uv tool install eosa@latest
```

If uv says that its directory is not on PATH, run `uv tool update-shell` and open a new terminal.

The commands for each file format are in the [list of supported formats](https://github.com/ntts9990/eosa/blob/main/README.md#supported-formats).

If you installed `goppi` (and optionally `eosa`), run the example that becomes worse. You do not need an API key. The example can take one to three minutes. If the computer is busy, it takes longer.

```sh
goppi try --scenario worse --human
```

In one command, `goppi try` runs the synthetic comparison, exports the paired v4 record, runs the installed `eosa check-result`, saves the raw `eosa` JSON under `goppi-try/.goppi/eosa-checks/try-1.json`, and prints one conclusion line, the reason, the saved JSON path, and the next action. With `eosa` installed, it prints `Result: worse; gate rejected; eosa checked` (`goppi gate --run try-1 --human` inside `goppi-try` exits with code 3). Without `eosa`, it reports `eosa not checked` with installation instructions. Exit code 0 from `goppi try` is not an approval.

To run `eosa check-result` directly on a standalone v4 export, export the run from inside `goppi-try` and check the exported directory. The export command creates `goppi-export` and `goppi-salt` next to `goppi-try`:

```sh
cd goppi-try
goppi run export-paired --run try-1 --exchange-format v4 \
  --output "$(cd .. && pwd -P)/goppi-export" \
  --assignment-salt-output "$(cd .. && pwd -P)/goppi-salt" --json
eosa check-result --exchange "$(cd .. && pwd -P)/goppi-export" --json
```

Both commands print JSON and return exit code 0. `eosa check-result` does not need `goppi`, a model, or a network, and writes no file. Its JSON (`eosa.result_check.v1`) reports `status: "passed"`, `conclusion: "rejected"` (`conclusion_reason: "result_not_accepted"`), `differences: []`, `worse` (`decline_confirmed`, `held_in`) in both `goppi` and `recomputed`, and `merge_authorized: false`. Exit code 0 means the check finished, not that the change passed or was approved. Omit `--json` for readable text, or pass `--expected-manifest-sha256` with a separately kept SHA-256 of the outer `manifest.json`.

## Why eosa?

An eval run ends with a summary: a pass rate, a few scores, maybe an error or two.
Before you claim anything from it, you need to know whether that summary matches the
rows underneath, which results are missing, and which "scores" were really evaluator
errors. eosa checks the finished file and answers in typed JSON, keeping unknowns
unknown and naming the next check. It runs locally: no model calls, no network
service, no credentials.

## Quickstart

Install the CLI with [uv](https://docs.astral.sh/uv/) (Python 3.12+):

```sh
uv tool install 'eosa==0.0.7'
```

Download a synthetic DeepEval test run and audit it:

```sh
curl -fsSLo test_run.json https://raw.githubusercontent.com/ntts9990/eosa/ad043e0a3da26b80bca134bb6ead56401b8d846b/fixtures/examples/deepeval-auto-4.3.1/ordinary.json
eosa audit-deepeval test_run.json --json
```

Selected fields from the actual output:

```json
{
  "schema": "deepeval_accounting.v3",
  "counts": {
    "cases": {"source_false": 1, "source_true": 0, "total": 1},
    "metrics": {"error": 1, "observed_zero": 1, "scored": 2, "total": 3, "unscored": 0}
  },
  "declared_case_counts": {"comparison": {"failed": "matches", "passed": "matches"}},
  "source": {"format": "deepeval.test-run", "producer_version_state": "unknown"},
  "next_actions": ["INSPECT_EVALUATOR_ERRORS", "SUPPLY_PLANNED_INVENTORY_FOR_MISSINGNESS"]
}
```

One case, three metrics: two scored (`1` and `0`) and one evaluator error, which
keeps its own state instead of getting an invented score. The pass and fail counts
DeepEval declared match the supplied case. The planned case list is unknown, so eosa
asks for it before anyone claims nothing is missing. Exit code `0` means the report
was produced, not that the run passed.

Want to try it without installing? `uvx eosa@0.0.7 audit-deepeval test_run.json --json`
runs the same command in a temporary environment. For the Python API, a source
checkout, and platform notes, see the [user guide](https://github.com/ntts9990/eosa/blob/main/docs/GUIDE.md#install).

## Highlights

- **Accounting, not a new score.** Compares reported DeepEval pass and fail counts
  with the supplied rows when each case records whether it passed. Accounts for
  DeepEval scores and evaluator errors and reports Langfuse score kinds and associations.
- **Unknown stays unknown.** Missing planned cases, unverified source claims and
  unstated producer versions are reported as such, never counted as zero or as a pass.
- **Next checks, as codes.** DeepEval and Langfuse accounting results list
  `next_actions` and `limitations` that an agent can act on without parsing prose.
- **Records you can return to.** `eosa records` keeps the selected input bytes next to
  the analysis, then verifies and re-reads them later.
- **A separate native measurement path.** `ingest` → `measure` → `accept` measures a
  declared binary event under an explicit policy. Acceptance always requires human
  review and never authorizes a merge.
- **Built for agents.** Typed JSON contracts, `eosa capabilities --json`, an
  importable Python API, and a read-only MCP server.

## Supported formats

| Input | What eosa reads | Start with |
| --- | --- | --- |
| **DeepEval** | Completed TestRun; optional trace view and metric bindings | [`audit-deepeval`](https://github.com/ntts9990/eosa/blob/main/AGENT_USAGE.md#account-for-deepeval-scores-and-evaluator-errors) |
| **Langfuse** | Blob arrays or official CLI list captures | [`audit-langfuse`](https://github.com/ntts9990/eosa/blob/main/AGENT_USAGE.md#account-for-langfuse-score-kinds-and-associations) |
| **Goppi** | Paired result exchange v4; completed baseline exchange v2; paired trajectory export | [`check-result`](https://github.com/ntts9990/eosa/blob/main/AGENT_USAGE.md#check-the-recorded-result-of-a-goppi-test) · [`audit-baseline`](https://github.com/ntts9990/eosa/blob/main/AGENT_USAGE.md#audit-a-completed-goppi-baseline-as-common-evidence) · [`audit-trajectory`](https://github.com/ntts9990/eosa/blob/main/AGENT_USAGE.md#compare-a-goppi-paired-trajectory) |
| **Common results** | `evidence_result.v1` and `evidence_result.v2` | [`inspect-result`](https://github.com/ntts9990/eosa/blob/main/AGENT_USAGE.md#inspect-an-external-common-result) |
| **Inspect AI** | `inspect.eval-log` `0.3.263` | `ingest` |
| **OpenInference** | `openinference.traces` `0.1.38` | `ingest` |
| **OTLP JSON** | `otlp-json.traces` `0.160.0` | `ingest` |
| **eosa evidence bundle** | Native binary-event observations | [`ingest` → `measure` → `accept`](https://github.com/ntts9990/eosa/blob/main/docs/GUIDE.md#native-measurement-workflow) |

eosa can also read Promptfoo results; see [its guide](https://github.com/ntts9990/eosa/blob/main/AGENT_USAGE.md#audit-promptfoo-counts).

Support covers the selected local payloads above, not every producer API, export or
version. Run `eosa capabilities --json` for the exact profiles of the executable you
use, and see the [user guide](https://github.com/ntts9990/eosa/blob/main/docs/GUIDE.md#supported-profiles) for profile details.

## Use with agents and MCP

`eosa-mcp` is a read-only local stdio MCP server that ships with the package. Your
MCP client starts it; there is no daemon, listener or automatic client registration.
Each of its 22 tools returns the JSON contract of a matching CLI command, usually
its summary or bounded view.

| Coding agent | Project skill path | `eosa-mcp` config |
| --- | --- | --- |
| **Claude Code** | `.claude/skills/eosa-review` | `.mcp.json` (`mcpServers`) |
| **Codex** | `.agents/skills/eosa-review` | `.codex/config.toml` or `~/.codex/config.toml` (`[mcp_servers.eosa]`) |
| **Antigravity** | `.agents/skills/eosa-review` | `mcp_config.json` (`mcpServers`) |
| **OpenCode** | `.agents/skills/eosa-review` | `opencode.json` (`mcp.eosa`, `"type": "local"`) |

Claude Code / Antigravity (JSON):

```json
{
  "mcpServers": {
    "eosa": {"command": "eosa-mcp"}
  }
}
```

Codex (TOML):

```toml
[mcp_servers.eosa]
command = "eosa-mcp"
```

OpenCode (`opencode.json`):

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

The optional [eosa-review skill](https://github.com/ntts9990/eosa/blob/main/skills/eosa-review/SKILL.md)
ships inside the PyPI package, so you can install it into a project directly from
the installed CLI without cloning this repository:

```sh
# Codex, Antigravity, and OpenCode (.agents/skills/eosa-review)
eosa skill install --target agents --project /path/to/your-project

# Claude Code (.claude/skills/eosa-review)
eosa skill install --target claude --project /path/to/your-project

# Both locations at once, or export into a custom existing directory
eosa skill install --target all --project /path/to/your-project
eosa skill install --dest /path/to/custom-skills
```

`eosa skill` refuses symlinks, path traversal, and overwriting existing files unless
`--force` is passed, and never modifies `AGENTS.md`, `CLAUDE.md`, or client MCP
configuration. Use `eosa skill list --json` to inspect packaged file hashes or
`eosa skill remove` to remove an installed skill directory. Automated tests verify
the `eosa-mcp` stdio server and `eosa skill` CLI locally; live skill/MCP discovery
behavior inside each client app is client-owned and not tested by eosa's suite.

Agents with a terminal or MCP client (such as Claude Code, Codex, Antigravity, or
OpenCode) can use `eosa` and `eosa-mcp` directly with no LLM dependency or provider
credentials. A task you can hand over:

> Review `/absolute/path/to/test_run.json` with eosa. Check
> `eosa capabilities --schema-version v2 --json` and the command's `--help`, then
> use the supported accounting route. Report evaluator errors, unscored metrics,
> missing evidence, interpretation limits, the recorded exit status (or `"not recorded"`
> if unavailable), and the next useful check. Do not rerun the producer or treat exit
> `0` as approval.

[Agent usage](https://github.com/ntts9990/eosa/blob/main/AGENT_USAGE.md)
lists every MCP tool and CLI route with its limits.

## Documentation

| Guide | What it covers |
| --- | --- |
| [User guide](https://github.com/ntts9990/eosa/blob/main/docs/GUIDE.md) | Install options, supported profiles, records, what results mean, CLI overview |
| [Statistics report guide](https://github.com/ntts9990/eosa/blob/main/docs/REPORT_GUIDE.md) | Evidence sources, denominators, decision wording, and the fixed report outline |
| [Agent usage](https://github.com/ntts9990/eosa/blob/main/AGENT_USAGE.md) | Every workflow and MCP tool, input selection, JSON interpretation |
| [Local records](https://github.com/ntts9990/eosa/blob/main/STORAGE.md) | Save, verify, retrieve and recalculate evidence |
| [Producer evidence](https://github.com/ntts9990/eosa/blob/main/EVIDENCE_REVIEW.md) | Fixture origins and tested boundaries for each producer |
| [JSON contracts](https://github.com/ntts9990/eosa/tree/main/contracts/) | Result and error schemas for each command family |
| [Contributing](https://github.com/ntts9990/eosa/blob/main/CONTRIBUTING.md) · [Architecture rules](https://github.com/ntts9990/eosa/blob/main/AGENTS.md) | Extend the CLI and the pure calculation core |
| [Changelog](https://github.com/ntts9990/eosa/blob/main/CHANGELOG.md) | Release history |

## Versions and compatibility

**Versions `0.0.x` do not keep backward compatibility** (maintainer decision, 2026-12-24). This
replaces the decision of 2026-12-14, which made `0.0.3` the first version that keeps compatibility.

- Policies, ledgers, records, results and commands of an earlier `0.0.x` version can stop working
  in a later one. The files that goppi and eosa exchange can also change.
- A version can still read some older files. That does not mean that the next version reads them.
  For example, `0.0.6` reads a trajectory record that `0.0.3` or `0.0.5` stored. It refuses a native
  evidence bundle of `0.0.2`.

What to do:

- **Before you update,** finish each review that you started, with the version that started it.
  `eosa --version` shows your version.
- **Keep** the original input files, the policies and the full record folder. Write down the
  version that you used.
- **If a newer version refuses an older file,** do not edit the file or its schema name. Read it with
  the version that wrote it. For example, `uvx eosa@0.0.5` starts `0.0.5` and does not change your
  installed eosa. To continue with the newer version, make the result again from the original input.
  To read a goppi export with an older eosa, goppi must also be the version that wrote it, because
  eosa first checks the file with the `goppi` on `PATH`. For example, run this command in the folder
  that contains `goppi-export`, an export of goppi `0.0.4`:

  ```sh
  npx -p @ntts9990/goppi@0.0.4 -- uvx eosa@0.0.4 audit-trajectory --exchange "$(pwd -P)/goppi-export" --json
  ```

- **Which goppi and eosa work together:** the first two numbers of the versions must be the same, for
  example `0.0`. The third number can differ. For example, goppi `0.0.5` with eosa `0.0.6` passed the
  check of installed pairs. In `0.0.x`, this rule alone is not sufficient: eosa `0.0.5` refuses some
  exports of goppi `0.0.6`.
- **To find a pair,** use a row of the [version table](https://github.com/ntts9990/eosa/blob/main/docs/GUIDE.md#supported-profiles). If eosa refuses an export of a pair that is not in
  the table, read it with the eosa in the row of the goppi that wrote the export, as in the command above.
  For an export with `manifest.json` next to `paired/` (format v4), use `check-result` in place of
  `audit-trajectory`. If you must export the stored run again, use the goppi that made the run,
  because a newer goppi can refuse it. For example, goppi `0.0.7` refuses a run of goppi `0.0.6`.
  To use the newest release of both, finish your review, install them, and run the comparison again.
- **Read the [changelog](https://github.com/ntts9990/eosa/blob/main/CHANGELOG.md)** before you update.

This section is only about `0.0.x`. There is no decision yet about `0.1.0` and later versions.

## FAQ

**What does the name mean?** *eosa* (어사, "EO-sa") comes from the Joseon secret royal
inspector (암행어사), the official who did not take reports on trust but looked into
them in person.

**How does eosa relate to Goppi?** eosa is the checker in goppi.
*goppi holds the reins. eosa audits the ride.*
Goppi owns evaluation execution, local acceptance of external patches, and paired or
trajectory exports; eosa reads completed local exports and describes what they support
without executing tasks, calling a model, authenticating declared model/provider
provenance, or authorizing merges. The two packages have
separate version numbers: the first two numbers must be the same, and the third can differ.
[Versions and compatibility](#versions-and-compatibility) tells which pairs work. eosa also reads other producers. For the Goppi
handoff, install Goppi 0.0.7 from npm (`npm install -g @ntts9990/goppi@0.0.7`); it includes
the paired export and verifier commands. You must have Node.js 24.x or 26.x. On 26.x, use
26.15.1 or later.

**Does eosa rerun evaluations or verify the producer's verdict?** No. It reads finished
files. Source verdicts stay source claims, and content hashes identify bytes, not
provenance.

**Which platforms are supported?** eosa is tested with CPython 3.12 on Linux and macOS.
CI runs the full checks on Ubuntu 26.04 (x64) and macOS 26 (arm64); file reads use
Unix/POSIX APIs.

## Contributing

Bring a reproducible artifact, a concrete workflow or a fix. [Open an issue](https://github.com/ntts9990/eosa/issues)
with the producer version and the result you expected, and share only sanitized
examples. [CONTRIBUTING.md](https://github.com/ntts9990/eosa/blob/main/CONTRIBUTING.md)
covers local preflight and PR checks; maintainers release by following
[RELEASING.md](https://github.com/ntts9990/eosa/blob/main/RELEASING.md).

## Security

Report vulnerabilities privately as described in [SECURITY.md](https://github.com/ntts9990/eosa/blob/main/SECURITY.md).

## License

[Apache-2.0](https://github.com/ntts9990/eosa/blob/main/LICENSE). [LICENSING.md](https://github.com/ntts9990/eosa/blob/main/LICENSING.md)
records the CC licenses of the adapted policy templates.
