# ADR-024: Allow a read-only local stdio MCP server over CLI result contracts

Status: accepted and implemented for the bounded read-only stdio surface.

Coding agents already call `eosa` through the documented CLI, the importable
Python API, and the `eosa-review` skill. The owner has asked for a Model
Context Protocol (MCP) surface as well. `AGENTS.md` previously said not to expand
the product into "Docker, a server, or a web interface". That rule exists to keep
eosa a local evidence tool: no network listener, hosted service, background
process, or second product with its own semantics.

MCP calls the tool provider a "server" even when it is a child process speaking
over stdin/stdout. Such a process can stay inside the rule's intent if it is
another projection of the same results. eosa therefore narrows the rule
instead of removing it:

- The only permitted server is a **local stdio** MCP server that the calling
  client starts and stops. No network listener, HTTP transport, socket, daemon,
  hosted service, telemetry, or web interface is added.
- The server is **read-only**. A tool that writes local records or has any other
  effect needs a separate decision and an explicit start-time flag. Tool
  annotations declare effects, but they are hints to the client, not enforcement.
- Every tool returns the **same result contract** as the corresponding CLI JSON
  output, from the same owner; the text content is serialized the same way as CLI
  stdout. The server does not compute
  verdicts, error meanings, limits, or next actions of its own. Where a CLI command
  lacks a suitable machine contract or a needed shape (for example a bounded result
  on overflow), that contract is extended first, with the existing limit codes such
  as `OUTPUT_LIMIT_EXCEEDED`, and the CLI uses it too.
- Measurement comes before tools: model-visible bytes of the tool list and
  descriptions get a budget and a shrink-only ratchet, and each description states
  when to use and when not to use the tool. The gate lands in the same change as
  the first tools, with initial ceilings equal to the measured values.
- Untrusted strings from inputs (paths, names, free text) are handled in two ways.
  The text content and CLI JSON escape control and format characters (Unicode Cc,
  Cf, Zl, Zp). Most emitters use `ensure_ascii=True`; bounded retained JSON
  escapes those categories after canonical serialization. The stdio adapter
  rejects any remaining raw characters. Parsing text yields structured content. Structured content
  is parsed by the client, so serialization escaping does not protect it there:
  fields an agent acts on (status, verdict, reason codes, summaries, next actions,
  errors) carry only eosa-owned vocabulary and grammar-checked identifiers,
  and input strings appear only in bounded data fields described as data. A client
  that renders those data fields raw remains unprotected; this is stated, not
  claimed solved. Existing action fields that already carry input strings are
  listed first and moved by a feature slice with its own migration, not silently.
  Input validation failures are tool execution errors.
- Tool names use the `eosa_` prefix so the server can sit beside other MCP
  servers in one client without collisions.

A new runtime dependency (for example the official MCP Python SDK) is not accepted
by this ADR. The implementing slice compares it with a standard-library stdio
JSON-RPC implementation on protocol conformance, maintenance cost, install
footprint, and pure-layer isolation, and records the result before adding anything.

## First-tool implementation decision (2026-11-16)

For one no-input `eosa_capabilities` tool, choose a standard-library JSON-RPC
stdio adapter. It adds no dependency and calls the existing CLI result path. The
official Python SDK's [low-level Server](https://py.sdk.modelcontextprotocol.io/advanced/low-level-server/)
would handle more transport and lifecycle machinery, but its low-level tool
handler still needs explicit argument validation. Its installation also brings
additional runtime packages, and its [v2 migration](https://py.sdk.modelcontextprotocol.io/migration/)
shows an API change that would need version-specific maintenance. Here the
smaller dependency-free adapter is justified only with real-process transcript
tests for the [2025-11-25 stdio transport](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports),
[lifecycle](https://modelcontextprotocol.io/specification/2025-11-25/basic/lifecycle),
[ping](https://modelcontextprotocol.io/specification/2025-11-25/basic/utilities/ping),
and [tools](https://modelcontextprotocol.io/specification/2025-11-25/server/tools).
If more protocol revisions, resources, prompts, or client interoperability are
needed, compare the then-current SDK again and pin its exact version before adoption.

The entrypoint ships in the default application wheel rather than an optional
extra: it is a small command and uses only existing dependencies, while the
calling client alone starts it. No daemon, network listener, provider call, or
client registration is installed. The adapter supports the `2025-11-25` handshake
and a bounded read-only tool catalog; it does not claim a general MCP feature set. It accepts
standard `_meta` on supported requests and negotiates its supported version at
initialization. A tool execution/input error uses `isError: true` and the existing
CLI error JSON as text. Successful `structuredContent` follows the tool's
installed output schema; errors omit `structuredContent` so they do not falsely
claim to be a successful result schema. Text omits the CLI stream's final newline to keep
raw control characters out, while its JSON bytes otherwise match the CLI.

The next two catalog entries correspond to the existing `inspect-result` CLI
profiles for `evidence_result.v1` and `evidence_result.v2`. Each takes one local
file, emits only the CLI's `common_result_inspection.v3` structural summary, and
returns the existing typed `UNSUPPORTED_RESULT_SCHEMA` error for a mismatched
profile. The adapter does not verify the producer's claims or make a new verdict.
The Goppi baseline entry projects the existing `audit-baseline --exchange` CLI
profile from one local exchange directory to `evidence_result.v2`. It does not
invoke a Goppi verifier or infer statistical improvement from the source claims.
The two `inspect-result` action-view entries project the CLI's installed
`common_result_inspection_actions.v3` contract for v1 and v2 input files.
They count declared item actions and semantic bindings without executing actions.

The existing `audit-trajectory` CLI does not enter this default read-only catalog.
It creates a private temporary snapshot and executes a selected Goppi verifier.
The process timeout and output cap do not constrain that executable's filesystem
or network effects. A later effectful tool requires a separate decision and an
explicit startup opt-in; advertising it with read-only annotations would misstate
the current boundary.

The retained `records read-trajectory --view summary` profile is a separate
read-only tool: it checks stored bytes and direct links without invoking Goppi
or writing a record. It returns a bounded, content-minimized
`trajectory_record_read_summary.v1` result for legacy v1/v2 record layouts,
preserving that contract's original bytes and output shape. Layout v4 returns
`trajectory_record_read_summary.v2` with exact source-format and analysis-limit
fields. The MCP tool advertises the v2 union schema, which accepts both summary
versions. The default full `trajectory_record_read.v3` or `.v4` result remains
available through CLI only: its large success payload would be duplicated in MCP
text and structured content. The compact summary can advertise its installed
output schema in `tools/list`.

The `review-pair` MCP entry likewise uses an additive CLI `--view summary` profile.
The full `paired_review.v1` includes bounded but untrusted declaration strings;
the new `paired_review_summary.v1` returns only digests, closed states, counts,
and explicit interpretation limits under 16 KiB. CLI `--view full` remains the
default with its prior JSON bytes, and the MCP tool does not execute native
verification or grant approval.

The strict `review-artifacts` MCP entry uses a separate CLI `--view summary`
profile. Its output keeps source hashes, reader profiles and version state,
populations, correspondence state, finding counts, grouped verification tasks,
and limits. Pair details, row coordinates and source strings are omitted under
16 KiB. A separate `eosa_review_artifacts_readiness` tool projects
`--view readiness-summary` with blocker code counts and explicit unknown roles,
without row coordinates. The existing `--view review` and `--view readiness`
CLI contracts keep their prior behavior.

The `records list` MCP entry uses an additive CLI `--view page` profile. It
returns up to 50 identifier-only entries, omits free-text labels, and carries
the next offset beside the observed catalog digest. A changed digest returns no
entries and requires a restart at offset zero. This detects changes between
calls; it does not create a filesystem snapshot or verify stored file bytes.

The `records show` MCP entry uses an additive CLI `--view summary` profile.
It pages at most 16 exact logical file names and closed manifest meanings,
omitting label, metadata, source locators and link targets. A continuation
reuses the top-level manifest digest; a changed digest returns no file page
and a restart offset. Declared file sizes and hashes are not byte checks.

The `records verify` MCP entry projects an additive CLI `--view summary`
profile after checking stored file bytes and direct linked manifests. It keeps
the verification verdict and checked populations as bounded check-state code
arrays. File and linked-record coordinates are omitted. A false verdict
remains a successful tool result, with no source provenance or approval claim.

The `records read-json` MCP entry uses an additive CLI `--view bounded` profile
and the existing `record_document.v1` contract. It returns all selected content
or a typed `OUTPUT_LIMIT_EXCEEDED` error, never a truncated document. The
escaped CLI JSON line including newline is limited to 16 KiB; the default full
CLI view is unchanged. A shared formatter escapes raw Unicode Cc, Cf, Zl and
Zp characters in this bounded view without changing parsed data. The selected
file is checked against its manifest; nested content is untrusted retained data,
not a tool instruction, verdict, next action, provenance or approval.

The `inspect` MCP entry uses the existing `artifact_inspection.v1` CLI result.
The result contains only bounded identifiers, digests, closed states and at
most one owner-generated diagnostic, even when the selected file is large.
CLI exit 1 for `not_created` remains a successful MCP result; invocation errors
use the existing `artifact_inspection_error.v1` text contract. It has no
release or deployment authority.

The `audit-promptfoo` MCP entry uses a new CLI `--view summary` projection of
the existing one-file actions audit. It preserves source identity, declared and
supplied populations, deltas, relation, finding code counts and fixed next
actions. Row coordinates are omitted and output is capped at 16 KiB. The
default accounting, actions and row-index CLI views remain unchanged; this
summary does not establish export completeness, producer truth or approval.

The `audit-counts` MCP entry reuses that summary contract for a manifest-bound
Promptfoo read. The inspection owner checks the contained artifact and optional
expected hash in the same read used for accounting. The summary distinguishes
`manifest_case` with `matched` or `not_supplied` from `direct_file` with
`not_applicable`; it exposes the manifest byte hash, not its paths, source
locators or authenticity. A mismatch retains the existing invocation error.

The default DeepEval accounting MCP entry uses a separate CLI `--view summary`
projection. It keeps both reader-profile count contracts, declared case-count
comparison, raw byte identity, missingness and closed next actions. Per-case
names, metric names and evaluator error text are omitted under 16 KiB. Trace
structure and owner-asserted metric bindings remain separate CLI routes; the
summary does not infer planned executions or approve a change.

The DeepEval trace MCP entry uses `--view trace-summary` over the existing
trace-index owner. It preserves supplied case/trace/span counts, source status,
parent-reference and cycle counts, limitations and next actions under 16 KiB.
Individual coordinates and parent pointers are omitted. Its linkability limit
names the remaining source hash rather than pointers absent from this view.
Parent links do not establish causality, chronology or instrumentation coverage.

The DeepEval owner-binding MCP entry uses a separate `--view bound-summary`
contract over the existing one-read TestRun plus one-read owner pack path. It
does not reuse the common-result *file* inspection contract because no result
file was read: its raw hash would have a different meaning. The bounded view
keeps source and declaration byte identities, observed occurrence population,
availability, item action and declared binding counts. Owner meaning remains
asserted and unverified; item values and coordinates are omitted under 16 KiB.

The Langfuse MCP entry uses a new CLI `--view summary` over the existing two
file accounting owner. Both blob-array and CLI-list reader contracts retain
their own counts, source hashes, scope, planned unknowns and next actions;
CLI-list retrieval/pagination metadata is also retained. Observation and score
rows are omitted under 16 KiB. The summary replaces the full view's row-pattern
linkability limit with the remaining source-hash linkability. Independent file
selection does not establish matching collection windows or completeness.

The Langfuse score-source MCP entry projects the existing CLI `--view
score-source` and installed `langfuse_score_source_summary.v1` contract. Its
known/unknown source-class counts and fixed limitations carry no score content.
The CLI now checks that this already finite result fits 16 KiB including the
newline before emission. Claimed source class does not authenticate an actor or
prove evaluator execution.

Existing CLI stdout, stderr, exit codes, and schemas are unchanged by this
decision. When the first tools ship, the README tagline ("No server") and the
`AGENT_USAGE.md` skill recipe note are updated in the same change. The ordered
program, current measurements, and success criteria are in
[the agent surface program](../plan/AGENT_SURFACE_PROGRAM.ko.md).

## Dual-era `2026-07-28` support and SDK interoperability gate (2027-01-01)

The standard-library JSON-RPC stdio adapter now supports both MCP `2026-07-28`
(stateless per-request `_meta` envelope with `server/discover`, `tools/list`,
`tools/call`, and `ping`) and the existing `2025-11-25` handshake
(`initialize` → `notifications/initialized` → `tools/*`, `ping`) without adding
any runtime dependency. Adopting the official Python MCP SDK (`mcp==2.4.1`) at
runtime would bring 22 additional packages into the application wheel; keeping
the stdio adapter on the standard library preserves the runtime install
footprint and pure-layer isolation.

Protocol era locking follows the dual-era stdio model:

- `server/discover` advertises `supportedVersions: ["2026-07-28", "2025-11-25"]`,
  `capabilities: {"tools": {"listChanged": false}}`, `cacheScope: "private"`,
  `ttlMs: 0`, `resultType: "complete"`, and the `_meta`
  `io.modelcontextprotocol/serverInfo` stamp.
- A first valid `2026-07-28` request (whether `server/discover`, `tools/list`,
  `tools/call`, or `ping`) locks the stream to `2026-07-28` and returns
  `resultType: "complete"` (plus `cacheScope: "private"` and `ttlMs: 0` on
  cacheable `server/discover` and `tools/list` results). Subsequent `initialize`
  requests on a `2026-07-28` stream receive `-32022`
  (`Unsupported protocol version`) naming `["2026-07-28"]`.
- Unsupported modern protocol versions on a fresh stream return `-32022` naming
  `["2026-07-28", "2025-11-25"]` without locking the stream, allowing
  auto-negotiating clients to retry or fall back to `2025-11-25`.
- Existing `2025-11-25` handshake responses remain byte-unchanged; once a stream
  starts `initialize`, requests carrying a `2026-07-28` `_meta` envelope are
  refused with `-32600` (`Invalid Request`).
- All existing stdio hardening invariants (64 KiB request limit, duplicate JSON
  key rejection, non-finite float rejection, safe integer IDs, raw control
  character refusal, and fixed internal error messages without input or
  exception reflection) apply to both eras.

To verify real client interoperability instead of relying solely on custom wire
transcripts, `mcp==2.4.1` is pinned strictly in `[dependency-groups].dev`.
Automated tests launch the real `eosa-mcp` process and exercise the official
client in `mode="auto"`, `mode="legacy"`, and `mode="2026-07-28"`, while
packaging gates assert that neither `mcp` nor `mcp-types` enters built wheel or
sdist metadata. Running that gate against `mode="legacy"` uncovered a `2025-11-25`
conformance gap in `langfuse_accounting_summary.v1.schema.json` (its root lacked
`"type": "object"` because each `if`/`then`/`else` branch declared it
separately); hoisting `"type": "object"` to the root in
`scripts/build_langfuse_accounting_summary.py` preserves identical JSON Schema
validation semantics while shrinking the tool catalog by 16 bytes.

## Unfreezing the 22-tool cap: multi-`error_schema`, `capabilities.v2`, and `review-claim` summary (2027-01-01)

With the dual-era stdio surface and official SDK interoperability gate in place,
the 22-tool freeze is lifted to project 0.0.7 read-only CLI capabilities over
MCP without altering any existing tool or CLI contract:

- **Multi-`error_schema` projection in `_cli_result()`:** The stdio adapter now
  accepts `error_schema: str | tuple[str, ...]` and defaults to
  `("evidence_error.v2", "evidence_error.v3", "evidence_error.v4")`. Typed
  choice (`v3`) and comparison-refusal (`v4`) errors emitted on CLI stderr are
  projected as MCP tool errors (`isError: true`, `structuredContent` omitted)
  instead of failing stream validation and becoming `-32603 Internal error`.
  Commands with dedicated error owners (`inspect`, `records`) continue to pass
  their single exact error schema.
- **`eosa_capabilities_v2` (23rd tool):** Rather than changing `eosa_capabilities`
  to accept an optional argument and synthesizing a non-installed union output
  schema, `eosa_capabilities_v2` is added as a separate zero-argument read-only
  tool over `eosa capabilities --schema-version v2 --json` and the installed
  `capabilities.v2` schema. Existing `eosa_capabilities` (`capabilities.v1`, no
  arguments) remains byte-unchanged.
- **`eosa_review_claim` (24th tool) and untrusted operator-string boundary:**
  The full `comparison_claim_review.v1` contract repeats flagged operator
  attribute values (free text up to 256 characters per attribute, including
  permitted `U+200C`/`U+200D` Unicode `Cf` joiners that `canonical_bytes` emits
  literally), operator-chosen attribute names in JSON pointers, and
  operator-chosen cost units, and can exceed 16 KiB on large attribute sets.
  Exposing it verbatim over MCP would admit untrusted free text into
  `structuredContent`, risk > 16 KiB overflow, and trip the stdio raw-`Cf`
  refusal on valid joiner inputs. Following the same owner-first pattern as
  `review-pair` and `review-artifacts`, `review-claim` gains an additive
  `--view summary` profile and installed `comparison_claim_review_summary.v1`
  contract (generated from `comparison_claim_review.v1`, capped at 16 KiB). It
  preserves `input_digest`, `claim_state`, closed `declared_not_checked` values
  and cost amounts, `better_basis_statement`, `rules_applied`, grouped
  `flag_counts` (`rule`, `code`, `count`, fixed owner `statement`, `next_action`),
  deduplicated `next_actions`, `detail_state` (pointing to
  `review-claim --view full`), `limitations`, `human_review`, and
  `merge_authorized`, while omitting all operator-supplied strings (claim
  statement, setting labels, attribute names and values, and cost units). The
  default CLI `review-claim --view full` output, contract, and exit codes remain
  unchanged.
- **Budget ratchet:** Adding `eosa_capabilities_v2` (2,548 canonical bytes;
  271-byte description) and `eosa_review_claim` (8,173 canonical bytes;
  310-byte description) moves the 24-tool `tools/list` canonical JSON from
  152,579 bytes to 163,302 bytes (+10,723 bytes). The budget gate tightens both
  the total catalog ceiling and all 24 per-tool description ceilings to exact
  measured values with zero margin.
