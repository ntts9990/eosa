# Contributing

Bug reports, documentation improvements, and pull requests are welcome. For a bug,
include a small reproducible example, your Python and eosa versions, the
command you ran, and the result you expected. Remove credentials and private data
from examples. Report security vulnerabilities using [SECURITY.md](SECURITY.md).

For a change, fork the repository, create a branch, and submit a pull request that
explains the problem and resulting behavior. Keep changes focused and add tests
for changed behavior. Ordinary Git commits are sufficient; no special author
trailers or contributor agreement are required.

## Development

Use Python 3.12 or later and [uv](https://docs.astral.sh/uv/):

```sh
uv run --frozen --no-sync python scripts/preflight.py
```

Run targeted regression tests while editing, then run preflight after your final
edit and before committing or pushing. It synchronizes frozen dependencies and
selects the checks from the committed changes against `origin/main`, plus staged,
unstaged, and untracked files. Use `--base <ref>` for another review base, `--plan`
to inspect selection without running checks, or `--mode full` for a complete run.

Code, contracts, dependencies, automation, unknown paths, and uncertain comparisons
receive the full suite: lint, strict typing, import/dependency boundaries, tests,
both distribution builds, an installed-wheel CLI workflow outside the checkout,
and pure tests in an environment without application dependencies. A narrow
allowlist of documentation changes gets licensing and packaged-resource tests,
both builds, and the installed-wheel workflow. The allowlist and commands live in
`scripts/preflight.py`; there is no manual documentation-only bypass.

The runner stops on failure and writes local diagnostics to the ignored
`output/preflight.json`. A report describes that run, not future edits. Do not
submit it as proof that CI can be skipped. Correct failures before pushing; an
unchanged, verified tree does not need another run merely to create its commit.

GitHub runs full preflight in the stable `checks` job for every PR and manual CI
run; release preparation also uses the full lane. Local preflight retains its
automatic selection. The upstream repository protects `main` with a PR rule,
zero required human approvals, and strict required checks from the GitHub Actions
and GitGuardian apps. Keep branches current with `main`; normal merges require
both `checks` and `GitGuardian Security Checks` to succeed. There are no routine
bypasses, direct pushes, force pushes or deletions of `main`.

Automatic CI runs on PRs, without a duplicate full run after merge. A documentation
PR also receives full remote validation; abandoned PRs and stale-branch refreshes
can therefore use more checks than the former selected PR lane. Fork maintainers
must configure their own protection. If removing protection, first restore the
`push` trigger for `main` through a checked PR and verify the restored main check.
Never remove protection first to work around an unavailable required check.
Manual runs remain diagnostic coverage, not a substitute for a successful PR run.

Superseded PR runs are cancelled. There are no scheduled workflows, additional
runner matrices, or routine artifact uploads. The existing uv download cache is
reused. Standard GitHub-hosted runner compute for public repositories is currently
free; larger runners and storage have separate billing rules. See
[GitHub Actions billing](https://docs.github.com/en/billing/concepts/product-billing/github-actions).

Codex and Claude Code can discover the shared `eosa-preflight` skill through
their repository skill directories. Its single source is
[SKILL.md](.codex/skills/eosa-preflight/SKILL.md); `AGENTS.md` makes it the
default completion workflow and `CLAUDE.md` points to those same instructions.

Tests cover both the application and `packages/eosa-core`. Keep pure modules
free of application dependencies and filesystem, network, or clock effects.
See [AGENTS.md](AGENTS.md) for repository layout and technical constraints.

## Producer compatibility

Normal intake should interpret supported format families without asking users to
choose producer package versions. Keep exact version/profile options for legacy
reproduction. Distinguish a file's declared producer version (or unknown) from
eosa's reader policy; structural compatibility does not identify or
authenticate the producer. A compatible release string alone is not an admission
gate, and accepting its shape does not certify an untested release.

Maintain a latest-stable native fixture check and older regression examples when
changing an adapter or preparing a release. Preserve truthful fixture provenance.
Validate the fields and populations the task consumes, tolerate unconsumed additive
fields with an explicit selected scope, and reject unsupported format generations
or changed critical semantics without trying older readers to conceal the failure.
Keep producer execution, runtime network lookups and updates outside input parsing.
Test no-selector audit and same-byte record workflows as well as explicit legacy
contracts. Document any default output-schema migration; do not alter old stored
contracts to pretend they are new results.

For the optional Goppi first-party companion path, keep the products independently
installable. Goppi 0.0.2 on npm (`@ntts9990/goppi`) includes the native
paired-export and verifier commands; the earlier npm `0.0.1` does not. Fetch its
tarball with `npm pack @ntts9990/goppi@0.0.2`, or build one from an isolated copy
of an accepted source commit with its declared Node/pnpm toolchain (`pnpm pack`).
`uv build --all-packages --wheel --out-dir output/eosa-dist` builds both eosa wheels. A compatible
`npm` CLI must be on `PATH`; the checker launches it with the explicit Node 24 or
26 binary supplied below (Goppi supports both; development uses 26). Then run local installed-pair acceptance:

```sh
uv run --frozen --no-sync python scripts/check_goppi_installed_pair.py \
  --goppi-tarball /absolute/path/to/goppi.tgz \
  --goppi-tarball-sha256 sha256:EXPECTED_TARBALL_DIGEST \
  --eosa-wheel /absolute/path/to/eosa.whl \
  --eosa-core-wheel /absolute/path/to/eosa_core.whl \
  --node /absolute/path/to/node-26 \
  --report output/goppi-installed-pair.json
```

Pass the tarball digest pinned in `goppi_tarball_sha256` of
`fixtures/conformance/goppi-execution-v2/pins.json` (currently the local Goppi
0.0.4 candidate tarball digest), matching the accepted tarball you supply;
any other tarball is refused before installation. The default profile accepts
installed Goppi, eosa, and eosa-core versions with the same major.minor, for example
Goppi 0.0.4 with eosa 0.0.5.

To check a Goppi release candidate, add `--fixture-profile candidate` and
`--candidate-pins /absolute/path/to/candidate-pins.json`. The candidate record's
`release` entry gives the version. The checker uses the one
`fixtures/conformance/goppi-execution-v2-candidate-*` directory whose own `pins.json`
names that version in `producer.goppi_version`; the directory name does not select
it. The checker never uses the fixture of another version. It stops before
installation if no fixture or more than one fixture names the version, if any
candidate fixture has a missing or invalid `pins.json`, or if the fixture bytes or
the exported Goppi version differ from the record.

The candidate record must repeat the fixture's `pins.json` fields and add the
candidate `release` and `candidate_verification` entries. Its release tarball digest
must equal the supplied tarball. Goppi, eosa, and eosa-core must report the exact
candidate version. A tarball or record that does not match is refused before
installation, with `next_action: CORRECT_ARGUMENTS`. The report names the record
digest, version, source commit, and tarball digest under `candidate_record`. Both
profiles record the version rule and the installed versions under `package_versions`.

Each Goppi release needs a new candidate fixture, because the exported files contain
the Goppi version. Neither the checker nor the fixture tests need an edit. Start when
the Goppi candidate commit is frozen and you have its tarball, and put these steps in
one PR. The example is Goppi 0.0.6.

First set the eosa and eosa-core versions to 0.0.6, add the `## 0.0.6` changelog
section, and refresh the [Goppi release pin](docs/release/GOPPI_PIN.md). Then export a
synthetic run from the candidate with Node 24 or 26. `goppi try` takes about two
minutes and contacts no model. Name the directory by the three-digit patch number,
because the Goppi release check looks for that name. If a fixture directory of this
version exists, the steps delete it, with its `SOURCE.md`, so no old file stays. They
also make a refused copy of `schema.json` with one wrong byte: `[` in place of the
first `{`.

```sh
VERSION=0.0.6
COMMIT=FULL_40_CHARACTER_GIT_SHA
TARBALL=/absolute/path/to/goppi-0.0.6.tgz
FIXTURE="$PWD/fixtures/conformance/goppi-execution-v2-candidate-006"
REFUSED="$FIXTURE/paired-exchange-v2-rejections/refused-v2-schema-corrupt/paired"
WORK="$(mktemp -d)"
npm install --prefix "$WORK/npm" --ignore-scripts --no-audit --no-fund "$TARBALL"
GOPPI="$WORK/npm/node_modules/.bin/goppi"
(cd "$WORK" && "$GOPPI" try --json)
(cd "$WORK/goppi-try" && "$GOPPI" run export-paired --run try-1 --exchange-format v2 \
  --output "$WORK/exchange" --assignment-salt-output "$WORK/salt" --json)
rm -rf "$FIXTURE"
mkdir -p "$REFUSED"
cp -R "$WORK/exchange" "$FIXTURE/paired-exchange-v2"
{ printf '['; tail -c +2 "$WORK/exchange/paired/schema.json"; } > "$REFUSED/schema.json"
python3 - "$FIXTURE" "$VERSION" "$COMMIT" "$TARBALL" <<'EOF'
import hashlib
import json
import sys
from pathlib import Path

fixture, version, commit = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
tarball = hashlib.sha256(Path(sys.argv[4]).read_bytes()).hexdigest()
pins = {
    "goppi_tarball_sha256": tarball,
    "members": {
        path.relative_to(fixture).as_posix(): {
            "bytes": path.stat().st_size,
            "sha256": "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest(),
        }
        for path in fixture.glob("paired-exchange-v2*/**/*")
        if path.is_file()
    },
    "producer": {
        "goppi_version": version,
        "origin_tarball_sha256": tarball,
        "source_commit": commit,
        "source_status": "public_synthetic_deterministic_try",
    },
    "schema": "eosa.goppi_execution_v2_fixture_pins.v1",
    "source_commit": commit,
}
(fixture / "pins.json").write_text(json.dumps(pins, indent=2, sort_keys=True) + "\n")
EOF
```

Do not commit the salt. Write `SOURCE.md` beside `pins.json`, like the one in
`goppi-execution-v2-candidate-005`. It needs the line ``Source commit: `COMMIT` `` with
the full commit, and it must name no other commit. Then build the wheels, join the
fixture and the release pin into the candidate record, and check the pair:

```sh
uv build --all-packages --wheel --out-dir "$WORK/dist"
python3 -c 'import json, sys
fixture, pin = (json.load(open(path)) for path in sys.argv[1:3])
keys = ("release", "candidate_verification")
json.dump({**fixture, **{key: pin[key] for key in keys}}, open(sys.argv[3], "w"))' \
  "$FIXTURE/pins.json" fixtures/conformance/goppi-execution-v2/pins.json \
  "$WORK/candidate-pins.json"
uv run --frozen --no-sync python scripts/check_goppi_installed_pair.py \
  --goppi-tarball "$TARBALL" \
  --goppi-tarball-sha256 "sha256:$(shasum -a 256 "$TARBALL" | cut -d ' ' -f 1)" \
  --eosa-wheel "$WORK/dist/eosa-$VERSION-py3-none-any.whl" \
  --eosa-core-wheel "$WORK/dist/eosa_core-$VERSION-py3-none-any.whl" \
  --fixture-profile candidate --candidate-pins "$WORK/candidate-pins.json" \
  --node /absolute/path/to/node-26 --report output/goppi-installed-pair.json
```

Give `--node` a standalone binary, such as one from nodejs.org. The checker runs a copy
of it, and a copy of Homebrew's `node` does not start. The report must have
`"status":"passed"`. If the check stops with `EOSA_CANDIDATE_V2_CONTRACT_DRIFT`, look
for `verifier_infra` in `$FIXTURE/paired-exchange-v2/paired/rows.jsonl`. If it is there,
the grader failed in some rows. Delete the fixture directory and make the fixture again
from the start when the computer is not busy.

For a new fixture, the report must also have `"matches_export_build_digest":true` in both
places under `package_tree`: `tarball` and `installed`. The checker compares the hash of
the package files with the build hash that Goppi wrote into the export. `false` means
that a Goppi build with other package files made the export. This does not stop the
check, so read the value yourself. Goppi reports the build hash itself, so `true` does
not prove who made the export.

Finish with the normal preflight. Its tests find the new fixture and check its bytes,
source commit, version, directory name, and the directories in `paired-exchange-v2`.
They fail if the release pin names a version that has no candidate fixture.

The checker takes the package name and CLI entry from the
tarball's own `package/package.json`, not from a fixed install layout. It refuses
a missing, ambiguous or escaping entry, and members outside that single package
root or other than regular files and directories. After installation, every file
npm placed anywhere under the package directory, nested `node_modules` included,
must equal the tarball member at the same path, with no extra or missing file. It
compares the installed tree because npm may read member names and the end of the
archive differently from the checker's own reader. An installation that nests
registry dependencies or links inside the package directory is therefore refused.
It repeats the comparison after the checks run.

The script installs the selected artifacts in a fresh temporary directory and
exercises the pinned public synthetic trajectory with native positive and refusal
cases. It records artifact hashes, the package manifest and CLI digests, and the
observed npm/Python dependency-resolution identities. Registry access is allowed
for installation; the runtime is not a network sandbox. It does not claim
reproducible transitive resolution, producer
authentication, real-provider performance, or permission to merge. Run it for Goppi integration changes and
release preparation, not as a scheduled or everyday CI dependency. Before changing
how a Goppi contract, fixture pin, or verifier output is consumed, tell the Goppi
maintainers and agree on the integration order. The normal
eosa preflight remains mandatory for changed code and documentation.

The formats that Goppi and eosa exchange have one contract. eosa keeps a copy of it in
[`fixtures/conformance/goppi-exchange-contract`](fixtures/conformance/goppi-exchange-contract/SOURCE.md),
and one digest pins the copy. If you change how eosa reads one of these formats, or change an eosa
schema in the contract, `tests/gates/test_goppi_exchange_contract.py` fails. Do not edit the copy
to make it pass. Change the contract in Goppi first, then import it with its new digest.

## Implementation owners

The optional workspace policy loaded by AGENTS.md owns shared development and
quality criteria for goppi and eosa. This table maps those criteria to
eosa's implementation; it does not copy the shared policy or introduce
another gate. Standalone contributors use this guide and AGENTS.md without a
sibling checkout. Keep the observable contract stable during refactoring and
record why a genuinely different boundary needs a new implementation.

Decide whether eosa should own a feature before assigning its module.
eosa's distinctive result is comparable, missingness-aware evidence and
the next verification task across producer formats. It may own a domain
measurement when that meaning and evidence boundary are its distinctive work;
it does not need to own every statistic or every useful agent feature. A producer
such as goppi owns its execution capture, native trace/verifier binding, trace
export, proposals, and controlled reruns. The calling agent can write narrative,
label hypotheses, and prepare a patch through the producer's review path.

For a proposed integration, record the user's concrete task, the producer-owned
artifact/operation, and the smallest handoff that lets eosa check it.
eosa still validates bounded input and selected raw-byte identity. It checks
manifest bindings, cross-references, roster and coverage when the chosen contract
declares them, and owns the meaning of its comparison. Producer-native verification
stays a source claim. Independently reperforming a calculation can establish
calculation agreement, not authenticate producer execution or the truth of
source claims.
If that narrow handoff cannot deliver the result, explain the
observed gap before adding an eosa implementation; compare user steps,
semantic correctness, maintenance cost, and measured result, not code volume.
For example, ask goppi to export its already bound case trace and verifier facts
before porting its digest and sort rules to Python. A version-specific local
adapter may still be warranted once a portable product handoff exists.

For a common module, identify the shared responsibility, observable contract,
invariants, failure meaning, and reason for change. Code can implement the same
rule differently; similar code can also represent different domain concepts.
Reuse the existing owner when the meanings agree, and document a meaningful
difference before creating another path. A number called a score is not enough to
combine task outcomes, calibration, statistical evidence, or decision policy.

Use the existing functional core and effectful shell. Pure computations depend on
domain contracts; CLI, filesystem, network, clock, and process adapters handle
technical interaction. Apply a small port at a concrete interaction or substitution
boundary when useful, without requiring an interface for every function or a DI
framework. [Ports and adapters](https://alistair.cockburn.us/hexagonal-architecture)
describes this separation; it is a design pattern, not a formal conformance standard.
Keep producer-specific semantics at their existing owners and test the shared
contract, including failure and interpretation boundaries, before refactoring.

| Concern | Existing owner | Maintain the boundary |
| --- | --- | --- |
| Bounded local input | `_fileio.read_descriptor`, `_json.decode_json` (re-exported by ingest transport), `cli.local_json.read_source`, `inspection.read_at`, `local_capture.RootReader` | Reuse strict decoding and descriptor reads; captured-byte flows must not reopen source paths for storage |
| CLI results and errors | `error_contract/registry.py` for common, record, measurement, and evidence failure meaning, with the remaining CLI/schema projections | Reuse the emitter and owned diagnostics; distinguish analysis, storage, and process exits |
| Composed record responses | `cli/record_capture.py` | Share storage-subdocument validator construction, response admission, component-error exit projection, storage verification and storage wording; retain producer-specific analysis, input selection and meaning in their command adapters |
| Paired calculation and review | `instrument/evidence/paired_review.evaluate_paired_review` | Calculate once; presentations project results rather than derive new verdicts |
| Common-result marginal comparison | `instrument/evidence/common_result.compare_result_marginals` and `cli/compare_results.py` | Compare only validated, same-format/same-unit histograms; keep item correspondence and semantic comparability unestablished, and request their separate evidence |
| Measurement meaning and read binding | `measurement_contract` | Share semantic identity and read invariants below independent pure domains; measurement owns statistics, acceptance owns claim binding and classification |
| Event policy preparation and validation | `measurement/event_policy` | Prepared and supplied policies use one validator; preparation leaves assumptions unknown and requires explicit consumer choices |
| Source joins | The exact profile's ingest adapter and pure evidence verifier | Keep path/byte access separate from semantic joins; do not execute supplied schemas or source code |
| Contracts and packaged resources | `contracts/`, `_contracts` links, single-purpose schema generators | One authored owner; generate composed views and verify installed bytes rather than hand-copy fields |
| Immutable records | `service/records.save_record`, `save_captured_record`, and `read_record_file` | Share publication and selected-byte read owners; publication/readback failures remain failures, and selected-file integrity is distinct from whole-record verification and provenance |
| Capability discovery | `cli/main.py` command descriptors and the trusted codec registry | Advertise actual registered paths and installed schema resources; a package version is insufficient |
| Completion checks | The preflight skill and `scripts/preflight.py` | Use the maintained selector after the final edit; do not add a competing command list |
| Installed-wheel environment and identity | `scripts/_wheel_smoke.py` | Own subprocess isolation, installation and archive identity checks; keep CLI task scenarios and orchestration in `scripts/smoke_wheels.py` |

Include the observed user result, relevant regression/entry-point evidence,
refactoring rationale (including when no change is justified), independent review
for material boundaries, and remaining gaps in the PR. Test counts alone do not
establish maintainability, human time savings, or superiority over another tool.

## Maintainer delivery loop

External contributors need only the guidance above. Maintainers and coding agents
working on a planned slice also follow this loop. It applies the workspace
delivery loop and implementation rules to this repository; it adds no command,
gate, or CI job.

1. **Specify the slice.** Record facts with `file:line` evidence, scope and
   exclusions, constraints, success and failure examples, and how each will be
   verified. One slice delivers one outcome; record discovered follow-ups as the
   next slice instead of widening this one.
2. **Record the owner before editing.** For a defect or review finding, write the
   failed invariant, its owner from [Implementation owners](#implementation-owners),
   and the adjacent entry points that share the cause in the plan or PR, then fix
   there and test each variant.
3. **Keep parallel lanes from duplicating work.** When slices run in parallel,
   each uses its own branch, worktree, and agent, and the primary checkout stays
   free for integration. Before starting, add a row to the lane impact table in
   the active plan (or the PR description when there is no plan):

   | Lane | Files to change | Overlaps with open lanes | Integration order | Cross-effects |
   | --- | --- | --- | --- | --- |

   Tell an affected lane as soon as an overlap appears. The later integrator
   rebases; a lane that deletes code also removes its remains and moves surviving
   invariant tests with the code.
4. **Implement RED, GREEN, then refactor.** Pin changed behavior with a failing
   regression first, then implement. In the refactoring pass decide owners and
   boundaries before local simplification, and remove duplicated decisions, dead
   paths, extra layers, and inconsistent names or errors. Known unnecessary code
   left behind means the slice is not done. Larger moves follow the
   [structure program](docs/plan/STRUCTURE_PROGRAM.ko.md).
5. **Show that new tests can fail.** For a new or changed gate or invariant test,
   deliberately break the guarded code once, confirm the test fails, restore it,
   and record that in the PR. This is a manual check, not a new dependency.
6. **Review independently, then fix in one round.** A different agent or person
   reviews code quality and architecture fit. Changes to trust boundaries, paths,
   subprocesses, stored records, or the agent surface also get a security review.
   Fix all findings that share a file or cause in one round, including low ones
   that would otherwise reopen the same code. A confirmation review checks only
   that fix. "Approve after changes" is not approval, and the writer never
   approves their own fix. Branch protection does not enforce this review; the
   PR record does.
7. **Verify and record.** Run preflight after the final edit and cite its lane,
   outcome, and the commit it covered. The report remains local diagnostics.
   Maintainer commits end with a `Not-tested:` line naming what was not verified
   (or `none`), and may add `Track:` (program or plan item) and `Plan:` (plan
   section). These lines are not machine-checked and do not apply to external
   contributions. Write the PR body in this order: What changed, Why, Evidence,
   Scope and limits, then a checklist of the quality criteria that apply.
8. **Integrate within authority.** Batch small documentation changes so one PR
   uses one `checks` run. Merging to `main`, publication, releases, and version
   changes remain the owner's decisions; a passing slice does not grant them.

## Releasing the application and core

Keep versions unchanged until the maintainer explicitly requests a version
increase. Publish only after explicit release authorization. Prepare and verify
the changes through the protected PR flow before dispatching `Publish PyPI` on
`main`. [RELEASING.md](RELEASING.md) covers the one-time PyPI setup, the
publishing steps, post-release verification, and recovery from a failed upload.

By intentionally submitting a contribution for inclusion, you agree that it is
provided under Apache-2.0, unless explicitly stated otherwise, as described in
section 5 of [LICENSE](LICENSE). The adapted community and trademark policy
texts retain their [file-specific licenses](LICENSING.md).
Please follow the [Code of Conduct](CODE_OF_CONDUCT.md).
