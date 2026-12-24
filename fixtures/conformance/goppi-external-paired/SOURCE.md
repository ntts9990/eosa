# Goppi external paired exchange samples

Source commit: `227cbef47fab15376ba1d8cd67c1cc5bbf6f8007`

The source commit is in the Goppi development repository, which is private. The pinned bytes are
sufficient for the checks in this repository. All samples are synthetic. They contain no model
output, credential, answer text or private verifier material.

The [exchange contract](../goppi-exchange-contract/SOURCE.md) does not have this format yet. Goppi
owns that contract and must add the format first. Until then, this directory pins the format.

| Sample | Origin | Content |
| --- | --- | --- |
| `complete` | Goppi repository | Each slot has a grade |
| `missing` | Goppi repository | Reserved, not reserved, retry limit reached, and graded slots |
| `unjudged` | Goppi repository | No slot has a grade |
| `one-arm-candidate-exclude`, `one-arm-candidate-record` | Goppi command | In `pipe-b`, only the candidate is attached, and its condition differs |
| `one-arm-baseline-exclude`, `one-arm-baseline-record` | Goppi command | In `pipe-b`, only the baseline is attached, and its condition differs |

- The first three samples are byte-for-byte copies.
- A Goppi package built from the source commit wrote the other four with `goppi external
  export-paired`. Each reservation has a random nonce, so a new export has other digests.
- `verify-results` has the output of `goppi run verify-paired --json` for each sample.
- `pins.json` has the SHA-256 of each file and of the two schemas. `list_sha256` is the SHA-256 of a
  `sha256sum` list of the seven files, with paths below `list_root`.

Do not edit these files. `tests/gates/test_goppi_external_paired_samples.py` fails if a file
differs, or if eosa reads a sample differently.
