"""Read integer fields shared by ledger assembly, synthesis and report binding."""

from eosa.instrument.evidence.statistics_numbers import MAX_SAFE_INTEGER, checked_integer


class StatisticsLedgerError(ValueError):
    """Results or a ledger do not bind to one declaration, selection, and input."""

    def __init__(self, code: str, *, binding: bool = False) -> None:
        super().__init__(code)
        self.code = code
        self.binding = binding


def ledger_integer(
    value: object, minimum: int = -MAX_SAFE_INTEGER, maximum: int = MAX_SAFE_INTEGER,
) -> int:
    """Reject invalid counts even when the caller supplies results directly in Python."""
    try:
        return checked_integer(value, minimum, maximum)
    except ValueError as exc:
        raise StatisticsLedgerError("INVALID_LEDGER") from exc
