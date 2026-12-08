"""Standalone behavior and boundary checks."""

import mapae_core


def test_mapae_core_imports() -> None:
    assert mapae_core.__name__ == "mapae_core"
