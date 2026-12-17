"""Verify the serialized sampling matrices with Python's documented generator."""

from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Any, cast

ROOT = Path(__file__).resolve().parents[1] / "fixtures" / "conformance" / "statistics-common-v1"
REPLICATES = 64
EXACT_MAX_CASES = 12


def fixture(name: str) -> dict[str, Any]:
    return cast(dict[str, Any], json.loads((ROOT / name).read_text(encoding="utf-8")))


for name, seed, size in (
    ("common-12-v1.json", 20261215, 12),
    ("common-13-v1.json", 20261216, 13),
    ("common-threshold-equal-v1.json", 20261217, 6),
    ("common-threshold-below-v1.json", 20261217, 6),
    ("common-zeros-v1.json", 20261218, 2),
    ("common-endpoint-v1.json", 20261219, 2),
    ("common-negative-v1.json", 20261220, 2),
):
    data = fixture(name)
    policy = data["policy"]
    rng = random.Random(seed)
    indices = [[rng.randrange(size) for _ in range(size)] for _ in range(REPLICATES)]
    assert policy["bootstrap_indices"] == indices, name
    if size > EXACT_MAX_CASES:
        signs = [[rng.choice((-1, 1)) for _ in range(size)] for _ in range(REPLICATES)]
        assert policy["sign_vectors"] == signs, name
    else:
        assert "sign_vectors" not in policy, name
    print(f"{name}: matrix verified")

assert (
    fixture("common-missing-v1.json")["policy"]["bootstrap_indices"]
    == fixture("common-12-v1.json")["policy"]["bootstrap_indices"]
)
assert fixture("common-one-case-v1.json")["policy"]["bootstrap_indices"] == [
    [0] for _ in range(REPLICATES)
]
print("common-missing-v1.json: shared matrix verified")
print("common-one-case-v1.json: fixed matrix verified")
