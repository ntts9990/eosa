# Three-arm range vectors

This file lists boundary values for the three-arm exchange and the decided answer for each one. The producer and both verifiers use the same list. All values are synthetic. This repository keeps the exact bytes, and the command tests pin the SHA-256 digest.

`how_to_use` in the file describes the procedure. The tests in `tests/unit/shell/test_three_arm_contract_ranges.py` build each base exchange, apply one vector, make the digests consistent, and run the command.
