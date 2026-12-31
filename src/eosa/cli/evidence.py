"""Bounded I/O and diagnostics for the independent evidence pilot commands."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NoReturn, TextIO, cast

from eosa_core.canonical import canonical_bytes
from jsonschema.exceptions import ValidationError

from eosa.cli.local_json import Validator, read_document, validate
from eosa.cli.schema_failure import describe
from eosa.error_contract.registry import EVIDENCE_ACTIONS, evidence_projection
from eosa.instrument.ingest.schema import SchemaConfigurationError, packaged_validator

REPORT_MAX_BYTES = 1024 * 1024
DISPLAY_LIMIT = 1024
type OutputSchemas = str | tuple[str, ...]


def display(value: object) -> str:
    """One escaped JSON value for human output, bounded and marked if truncated."""
    text = json.dumps(value, ensure_ascii=True, sort_keys=True)
    return text if len(text) <= DISPLAY_LIMIT else text[:DISPLAY_LIMIT] + " [truncated]"


@dataclass(frozen=True)
class ReportOutput:
    """Output contract and presentation for a composed CLI report.

    `notice` can explain a successful report on stderr. It never changes stdout or the
    exit code."""

    schema: OutputSchemas | Callable[[argparse.Namespace], OutputSchemas]
    max_bytes: int = REPORT_MAX_BYTES
    exit_status: Callable[[dict[str, object]], int] | None = None
    human: Callable[[dict[str, object]], str] | None = None
    json_encoder: Callable[[dict[str, object]], str] | None = None
    summary: Callable[[dict[str, object]], str] | None = None
    notice: Callable[[dict[str, object]], str | None] | None = None


def output_line_size(encoded: str | bytes) -> int:
    """Account for the exact UTF-8 payload plus the emitter's final newline."""
    return len(encoded.encode("utf-8") if isinstance(encoded, str) else encoded) + 1


ERROR_ACTIONS = EVIDENCE_ACTIONS
_REASON_TOKEN = re.compile(r"[A-Z][A-Z0-9_]*\Z")
_LOCATION_SEGMENT = re.compile(r"(?:[A-Za-z_][A-Za-z0-9_.~-]*|0|[1-9][0-9]*)\Z")
_INVALID_POINTER_ESCAPE = re.compile(r"~(?![01])")
_LEGACY_LOCATIONS = frozenset({"/", "trajectory"})
MAX_ERROR_REASON_LENGTH = 128
MAX_ERROR_LOCATION_LENGTH = 512
ERROR_SCHEMA = "evidence_error.v2"
# Only a refusal that names the values of a choice that the user must make has this version.
CHOICE_ERROR_SCHEMA = "evidence_error.v3"
# Only a refusal of the comparison question has this version. It says what to write.
REFUSAL_ERROR_SCHEMA = "evidence_error.v4"
MAX_ERROR_MESSAGE_LENGTH = 1024
# Stored record analyses keep this earlier shape; record contracts embed it unchanged.
RECORD_ERROR_SCHEMA = "evidence_error.v1"

# Fixed expectations for manual input checks. The reason selects these values;
# no source value, source member name, or exception text is read for this detail.
_INPUT_EXPECTATIONS: dict[str, tuple[str, object]] = {
    "DEEPEVAL_ARRAY_REQUIRED": ("type", "array"),
    "DEEPEVAL_OBJECT_REQUIRED": ("type", "object"),
    "LANGFUSE_NUMBER_INVALID": ("type", "number"),
    "PROMPTFOO_OUTPUT_OBJECT_REQUIRED": ("type", "object"),
    "PROMPTFOO_SUMMARY_OBJECT_REQUIRED": ("type", "object"),
    "BASELINE_DIGEST_INVALID": ("pattern", "^sha256:[0-9a-f]{64}$"),
}


def _safe_error_fields(reason: str, location: str) -> bool:
    if (
        type(reason) is not str
        or len(reason) > MAX_ERROR_REASON_LENGTH
        or _REASON_TOKEN.fullmatch(reason) is None
    ):
        return False
    if type(location) is str and location in _LEGACY_LOCATIONS:
        return True
    return _safe_pointer(location)


def _safe_pointer(location: object) -> bool:
    """An empty or structural JSON pointer of bounded length (no legacy root forms)."""
    if type(location) is not str or len(location) > MAX_ERROR_LOCATION_LENGTH:
        return False
    if not location:
        return True
    if not location.startswith("/"):
        return False
    return all(
        _LOCATION_SEGMENT.fullmatch(segment) is not None
        and _INVALID_POINTER_ESCAPE.search(segment) is None
        for segment in location.split("/")[1:]
    )


def _safe_count_mismatch(detail: Mapping[str, object]) -> bool:
    return (
        set(detail) == {"declared_at", "declared", "counted"}
        and detail["declared_at"] == "/population/observed_count"
        and all(
            type(detail[field]) is int and cast(int, detail[field]) >= 0
            for field in ("declared", "counted")
        )
    )


class EvidenceError(ValueError):
    """Only adapter-owned codes, reasons and structural locations reach stderr.

    Optional diagnostics carry contract-side facts only: a schema refusal's declared
    path, keyword and contract values, the result formats that the refusing command
    accepts, or the two numbers of a count invariant."""

    def __init__(
        self,
        code: str,
        reason: str,
        location: str = "",
        context: str = "default",
        *,
        count_mismatch: Mapping[str, object] | None = None,
        accepted_formats: Sequence[str] = (),
    ) -> None:
        if not _safe_error_fields(reason, location):
            code, reason, location, context = "INTERNAL_ERROR", "INTERNAL_ERROR", "", "default"
            count_mismatch = None
        projection = evidence_projection(code, context)
        self.exit_code = projection.exit_code
        self.human_guidance: str | None = None
        self.payload: dict[str, object] = {
            "schema": ERROR_SCHEMA,
            "code": code,
            "reason": reason,
            "location": location,
            "next_action": projection.next_action,
            "retryable": False,
            "exit_code": self.exit_code,
        }
        if (
            count_mismatch is not None
            and code == "INVALID_INPUT"
            and reason == "RESULT_ITEM_COUNT_MISMATCH"
            and _safe_count_mismatch(count_mismatch)
        ):
            self.payload["count_mismatch"] = dict(count_mismatch)
        if code == "INVALID_INPUT" and _safe_pointer(location):
            expectation = _INPUT_EXPECTATIONS.get(reason)
            if reason == "UNSUPPORTED_RESULT_SCHEMA" and accepted_formats:
                expectation = ("enum", list(accepted_formats))
            if expectation is not None:
                keyword, expected = expectation
                self.payload["schema_failure"] = {
                    "path": "", "keyword": keyword, "expected": expected
                }
        super().__init__(reason)

    @property
    def record_payload(self) -> dict[str, object]:
        """Return the evidence_error.v1 form that record analyses store.

        v1 allows schema_failure only for SCHEMA_VALIDATION_FAILED, so the fixed
        manual-check detail is left out. The code, reason, and location stay."""
        payload = {**self.payload, "schema": RECORD_ERROR_SCHEMA}
        if payload["reason"] != "SCHEMA_VALIDATION_FAILED":
            payload.pop("schema_failure", None)
        return payload

    def with_schema_failure(self, error: ValidationError) -> None:
        """Attach contract-side facts about an input schema refusal."""
        if (
            self.payload["code"] == "INVALID_INPUT"
            and self.payload["reason"] == "SCHEMA_VALIDATION_FAILED"
        ):
            failure = describe(error)
            if failure is not None:
                self.payload["schema_failure"] = failure


def with_choice(error: EvidenceError, path: str, choices: Mapping[str, str]) -> EvidenceError:
    """Explain each value of a choice that the user did not make.

    `path` and `choices` come from the installed contract, never from the input.
    """
    error.payload["schema"] = CHOICE_ERROR_SCHEMA
    error.payload["choice_required"] = {
        "path": path,
        "choices": [{"value": value, "effect": effect} for value, effect in choices.items()],
    }
    return error


def with_message(error: EvidenceError, message: str) -> EvidenceError:
    """Say in words what is wrong and what to write.

    The caller gives fixed text of the contract. It never copies a name from the input.
    """
    error.payload["schema"] = REFUSAL_ERROR_SCHEMA
    error.payload["message"] = message[:MAX_ERROR_MESSAGE_LENGTH]
    return error


def usage_error() -> EvidenceError:
    """Return the CLI's fixed, content-minimized argument refusal."""
    return EvidenceError("USAGE_ERROR", "INVALID_ARGUMENTS_SEE_HELP")


def output_limit_error() -> EvidenceError:
    """Return the CLI's fixed, content-minimized output limit refusal."""
    return EvidenceError("OUTPUT_LIMIT_EXCEEDED", "OUTPUT_LIMIT_EXCEEDED")


class EvidenceArgumentParser(argparse.ArgumentParser):
    """Argument parser whose failures never repeat caller-supplied values."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        kwargs.setdefault("allow_abbrev", False)
        super().__init__(*args, **kwargs)

    def error(self, message: str) -> NoReturn:
        raise usage_error()


def read_validated(
    path: Path, schema: str, location: str, max_bytes: int, max_depth: int
) -> tuple[dict[str, Any], str]:
    """Read one bounded object against a code-selected installed contract."""
    document, digest = read_document(
        path, max_bytes, max_depth, location, "INVALID_INPUT", EvidenceError
    )
    validate(packaged_validator(schema), document, EvidenceError, "INVALID_INPUT", location)
    return document, digest


def _write_line(stream: TextIO, output: str) -> bool:
    line = output + "\n"
    try:
        if stream.write(line) != len(line):
            raise OSError("short output write")
        stream.flush()
    except (OSError, ValueError):
        # CPython retries flushing the original streams at exit. Detach a failed
        # process stream so that retry cannot emit a second error or change the exit status.
        if stream is sys.__stdout__ or stream is sys.__stderr__:
            try:
                with open(os.devnull, "wb") as sink:
                    os.dup2(sink.fileno(), stream.fileno())
            except (OSError, ValueError):
                pass
        return False
    return True


def emit_error(error: EvidenceError, *, as_json: bool) -> int:
    """Emit one fixed diagnostic without caller-controlled error details."""
    encoded = canonical_bytes(error.payload).decode("utf-8")
    output = encoded if as_json else "Evidence command could not complete: " + encoded
    if not as_json and error.human_guidance:
        output = error.human_guidance + "\n" + output
    _write_line(sys.stderr, output)
    return error.exit_code


def _emit_report(output: str, exit_code: int, *, as_json: bool, notice: str | None = None) -> int:
    if _write_line(sys.stdout, output):
        if notice is not None:
            _write_line(sys.stderr, notice)
        return exit_code
    return emit_error(EvidenceError("INTERNAL_ERROR", "OUTPUT_WRITE_FAILED"), as_json=as_json)


def emit_text(output: str) -> int:
    """Emit a bounded human report through the standard stream handling."""
    return _emit_report(output, 0, as_json=False)


def plain_report(report: dict[str, object]) -> str:
    """Return the human view of a report that has no view of its own."""
    return (
        "Completed evidence computation; no approval or independent provenance.\n"
        + json.dumps(report, ensure_ascii=True, sort_keys=True, indent=2)
    )


def run_cli(
    command: str,
    argv: list[str],
    configure: Callable[[argparse.ArgumentParser], None],
    produce: Callable[[argparse.Namespace], dict[str, object]],
    result_schema: str | ReportOutput,
    output_max_bytes: int = REPORT_MAX_BYTES,
) -> int:
    """Emit a complete report once, or one typed error with no stdout prefix."""
    parser = EvidenceArgumentParser(prog=f"eosa {command}")
    specification = (
        ReportOutput(result_schema, output_max_bytes)
        if isinstance(result_schema, str)
        else result_schema
    )
    try:
        configure(parser)
        args = parser.parse_args(argv)
        schema = (
            specification.schema(args) if callable(specification.schema) else specification.schema
        )
        choices: dict[str, Validator] | None = None
        if isinstance(schema, tuple):
            if (
                not schema
                or any(type(name) is not str or not name for name in schema)
                or len(set(schema)) != len(schema)
            ):
                raise SchemaConfigurationError("INVALID_OUTPUT_SCHEMA_SET")
            choices = {name: packaged_validator(name) for name in schema}
        report = produce(args)
        if choices is not None:
            selected = report.get("schema")
            if type(selected) is not str or selected not in choices:
                raise EvidenceError("INTERNAL_ERROR", "UNDECLARED_OUTPUT_SCHEMA", "/schema")
            validator = choices[selected]
        else:
            assert isinstance(schema, str)
            validator = packaged_validator(schema)
        validate(validator, report, EvidenceError, "INTERNAL_ERROR")
        human = specification.human
        if specification.summary is not None and getattr(args, "view", None) == "summary":
            human = specification.summary
        output = (
            (
                specification.json_encoder(report)
                if specification.json_encoder is not None
                else canonical_bytes(report).decode("utf-8")
            )
            if args.json
            else human(report)
            if human is not None
            else plain_report(report)
        )
        if output_line_size(output) > specification.max_bytes:
            raise output_limit_error()
        exit_code = (
            specification.exit_status(report) if specification.exit_status is not None else 0
        )
        notice = specification.notice(report) if specification.notice is not None else None
    except EvidenceError as exc:
        return emit_error(exc, as_json="--json" in argv)
    except SchemaConfigurationError:
        return emit_error(
            EvidenceError("SCHEMA_CONFIGURATION_ERROR", "INVALID_PACKAGED_CONTRACT"),
            as_json="--json" in argv,
        )
    except Exception:
        return emit_error(
            EvidenceError("INTERNAL_ERROR", "INTERNAL_ERROR"), as_json="--json" in argv
        )
    return _emit_report(output, exit_code, as_json=args.json, notice=notice)
