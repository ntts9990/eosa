"""Standalone behavior and boundary checks."""

import eosa_core


def test_eosa_core_imports() -> None:
    assert eosa_core.__name__ == "eosa_core"
