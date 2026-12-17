"""Standalone behavior and boundary checks."""

import eosa
import eosa.acceptance
import eosa.adjudication
import eosa.cli
import eosa.fleet
import eosa.instrument
import eosa.instrument.evidence
import eosa.instrument.ingest
import eosa.measurement
import eosa.service

_SUBPACKAGES = (
    eosa,
    eosa.acceptance,
    eosa.adjudication,
    eosa.cli,
    eosa.fleet,
    eosa.instrument,
    eosa.instrument.evidence,
    eosa.instrument.ingest,
    eosa.measurement,
    eosa.service,
)


def test_eosa_subpackages_import() -> None:
    for module in _SUBPACKAGES:
        assert module.__name__ == "eosa" or module.__name__.startswith("eosa.")
