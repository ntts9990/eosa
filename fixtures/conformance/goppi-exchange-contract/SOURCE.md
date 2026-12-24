# Goppi and eosa exchange contract

Source commit: `4f07787bfc42356d5793bac95c6d6f0cbb21aa82`

This directory is a byte-for-byte copy of the exchange contract that Goppi keeps. The contract has
the formats that the two programs exchange, with their schemas, examples and expected facts.

- `exchange-contract/contract.json` is the index. It lists the SHA-256 of each other file.
- `pins.json` records the SHA-256 of that index. One digest thus pins every file.
- The paths are the paths below `fixtures/` in the Goppi repository.

The source commit is in the Goppi development repository, which is private. The pinned bytes are
sufficient for the checks in this repository. All examples are synthetic. They contain no live
answer, model output, credential or private verifier material.

eosa owns seven schemas in the contract. The contract entry `eosa_path` names each source file in
this repository. The gate checks that the two copies are equal.

## Update

Do not edit the copied files. Goppi reports the new contract digest. Use a Goppi checkout at the
new source commit, then run these commands:

```bash
uv run python scripts/import_goppi_exchange_contract.py \
  --source /path/to/goppi \
  --contract-sha256 sha256:<64 hex characters> \
  --source-commit <40 hex characters>
uv run pytest tests/gates/test_goppi_exchange_contract.py
```

The import refuses a file that differs from the digest. The gate fails if eosa reads an example
differently from the contract.
