# The statistics commands before the comparison question

All outcomes are synthetic. The code at commit `5844105` made these files, before a command used
`docs/contract/COMPARISON_QUESTION_V1.md`. `tests/unit/shell/_statistics_snapshot.py` has the
input files and the commands.

- Each scenario file lists its commands with the exit code, stdout and stderr. Together they have
  each version of the paired results, the ledger and the synthesis, as JSON, text, Markdown and
  HTML, and the refusals.
- `contracts.json` has the SHA-256 of each contract file that these commands read or write.

The test compares the bytes. Do not make these files again. If eosa stops reading a version, remove
its scenario, and add a test of the refusal.
