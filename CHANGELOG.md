# Changelog

## 0.0.2

- First release of **eosa**. Its release number matches goppi (goppi 0.0.2 ↔ eosa 0.0.2).
- Distributions are `eosa` and `eosa-core`, released together at the same
  version; the app requires `eosa-core>=0.0.2,<0.0.3`. Commands are `eosa` and
  `eosa-mcp`, imports `eosa` and `eosa_core`, MCP tools `eosa_*`, contract IDs
  `urn:eosa:contract:*`, and `EOSA_SIBLINGS_ROOT`.
- `eosa --version` and `eosa-mcp --version` print the installed version.
  `eosa-mcp --help` prints a short usage note and exits without serving; other
  arguments to `eosa-mcp` are usage errors (exit 2), and starting it with no
  arguments serves stdio as before.
- The Goppi conformance fixtures are pinned to the goppi 0.0.2 release candidate
  (maintainer decision (2026-12-08)): the operator-answer exchange members are Goppi's
  own bytes again, including the `evidence_result.v1` schema it now exports, and
  the execution.v2 fixture names the `@ntts9990/goppi` 0.0.2 tarball digest. A
  fixture whose `SOURCE.md` names a different source commit than its `pins.json`
  now fails the fixture provenance gate.
- The development-only Goppi operator-answer exchange review uses public names: the
  reader profile `goppi.operator-answer-selected-fields.v1`, capability profiles
  `goppi-operator-answer|promptfoo-summary-v3[...]`, refusal reasons
  `OPERATOR_ANSWER_*`, and the module `eosa.instrument.evidence.operator_answer_selected`.
  A tracked-file gate keeps internal work labels out of public names and text.
