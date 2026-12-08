"""Standalone behavior and boundary checks."""

import mapae
import mapae.acceptance
import mapae.adjudication
import mapae.cli
import mapae.fleet
import mapae.instrument
import mapae.instrument.evidence
import mapae.instrument.ingest
import mapae.measurement
import mapae.service

_SUBPACKAGES = (
    mapae,
    mapae.acceptance,
    mapae.adjudication,
    mapae.cli,
    mapae.fleet,
    mapae.instrument,
    mapae.instrument.evidence,
    mapae.instrument.ingest,
    mapae.measurement,
    mapae.service,
)


def test_mapae_subpackages_import() -> None:
    for module in _SUBPACKAGES:
        assert module.__name__ == "mapae" or module.__name__.startswith("mapae.")
