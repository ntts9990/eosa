"""Exercise installed wheels; optionally resolve the core only from public PyPI."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import tempfile
import threading
import time
from collections import Counter
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, cast
from unittest.mock import patch

from jsonschema import Draft202012Validator

if __package__:
    from . import _wheel_smoke as wheel
else:
    import _wheel_smoke as wheel

EVIDENCE_ERROR_EXIT = 2
STORAGE_ERROR_EXIT = 3
PILOT_WORKERS = 4
BASELINE_RECORD_FILE_COUNT = 7
TRAJECTORY_OUTCOME_ACTION_SCOPE_COUNT = 64
LEGACY_USAGE_CANARY = "PRIVATE_AGENT_TOKEN"
COMMON_MISSING_BOUND = (10, 12, 12)
RARE_REFERENCE_TOLERANCE = 1e-10


def _cli_json(cli: Path, args: list[str], output: Path, cwd: Path) -> dict[str, object]:
    result = wheel.success([str(cli), *args, "--json"], cwd)
    wheel.require(result.stderr == "", f"unexpected CLI stderr: {result.stderr[:500]}")
    try:
        document: object = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise wheel.SmokeFailure(f"invalid CLI JSON for {args[0]}") from exc
    wheel.require(isinstance(document, dict), f"CLI JSON is not an object for {args[0]}")
    output.write_text(result.stdout, encoding="utf-8")
    return cast(dict[str, object], document)


def _pin_cli_pilot(cli: Path, work: Path) -> None:
    """An installed command must not derive registry roots from its wheel or cwd."""
    contract = json.loads((wheel.ROOT / "contracts/cli_result.v1.schema.json").read_bytes())
    validator = Draft202012Validator(contract)
    pins = work / "contracts/pins"
    pins.mkdir(parents=True)
    siblings = work / "siblings"
    repo = siblings / "smoke-repo"
    repo.mkdir(parents=True)
    source = repo / "contract.json"
    source.write_bytes(b'{"smoke":true}\n')
    selected = pins / "active/smoke-repo"
    selected.mkdir(parents=True)
    (selected / source.name).write_bytes(source.read_bytes())
    (selected / "PINS.json").write_text(
        json.dumps(
            {
                "schema": "pins.v1",
                "repo": "smoke-repo",
                "source_root": "smoke-repo",
                "source_commit": "fixture",
                "captured_at": "2026-01-01T00:00:00Z",
                "files": {
                    source.name: {
                        "source_path": source.name,
                        "sha256": "sha256:" + hashlib.sha256(source.read_bytes()).hexdigest(),
                    }
                },
            }
        ),
        encoding="utf-8",
    )

    def invoke(*args: str) -> tuple[int, dict[str, object]]:
        observed = wheel.command([str(cli), *args, "--json"], work)
        wheel.require(observed.stderr == "", f"pin CLI emitted stderr: {observed.stderr[:300]}")
        result = cast(dict[str, object], json.loads(observed.stdout))
        wheel.require(
            validator.is_valid(cast(Any, result)),  # pyright: ignore[reportUnknownMemberType]
            f"installed {' '.join(args[:2])} broke cli_result.v1",
        )
        return observed.returncode, result

    with patch.dict(os.environ, {"EOSA_SIBLINGS_ROOT": str(work / "absent")}, clear=False):
        code, result = invoke("drift", "check")
        wheel.require(
            code == EVIDENCE_ERROR_EXIT
            and result["details"] == {"reason": "PINS_ROOT_REQUIRED", "location": "/pins"},
            "installed drift inferred an implicit pin registry",
        )
        code, result = invoke("drift", "check", "--pins-root", str(pins))
        wheel.require(
            code == EVIDENCE_ERROR_EXIT
            and result["state"] == "UNCONFIGURED"
            and cast(dict[str, object], result["details"])["unconfigured_repos"] == ["smoke-repo"],
            "installed drift ignored the siblings environment override",
        )
        code, result = invoke(
            "drift", "check", "--pins-root", str(pins), "--siblings-root", str(siblings)
        )
        wheel.require(
            code == 0 and result["state"] == "PASS",
            "installed drift ignored the explicit siblings root",
        )
    code, result = invoke(
        "drift", "check", "--pins-root", str(work / "missing"), "--siblings-root", str(siblings)
    )
    wheel.require(
        code == EVIDENCE_ERROR_EXIT
        and result["details"] == {"reason": "PIN_READ_FAILED", "location": "/pins"},
        "installed drift treated a missing explicit registry as an empty population",
    )
    empty = work / "empty-pins"
    empty.mkdir()
    code, result = invoke(
        "drift", "check", "--pins-root", str(empty), "--siblings-root", str(siblings)
    )
    wheel.require(
        code == 1 and result["state"] == "EMPTY_POPULATION",
        "installed drift lost the existing empty-registry outcome",
    )

    code, result = invoke("pins", "refresh", "--repo", "smoke-repo")
    wheel.require(
        code == EVIDENCE_ERROR_EXIT
        and result["details"]
        == {"reason": "PINS_ROOT_REQUIRED", "location": "/pins", "publication": "not_started"},
        "installed refresh did not return JSON for missing configuration",
    )
    wheel.success(["git", "-C", str(repo), "init", "-q"], work)
    wheel.success(["git", "-C", str(repo), "add", "contract.json"], work)
    wheel.success(
        [
            "git",
            "-C",
            str(repo),
            "-c",
            "user.email=fixture@test.invalid",
            "-c",
            "user.name=fixture",
            "commit",
            "-q",
            "-m",
            "fixture",
        ],
        work,
    )
    code, result = invoke(
        "pins",
        "refresh",
        "--repo",
        "smoke-repo",
        "--pins-root",
        str(pins),
        "--siblings-root",
        str(siblings),
    )
    wheel.require(
        code == 0 and result["state"] == "PASS" and result["schema"] == "cli_result.v1",
        "installed refresh JSON success changed",
    )
    published = json.loads((selected / "PINS.json").read_bytes())
    actual_commit = wheel.success(
        ["git", "-C", str(repo), "rev-parse", "HEAD"], work
    ).stdout.strip()
    details = cast(dict[str, object], result["details"])
    wheel.require(
        details
        == {
            "repo": published["repo"],
            "source_commit": published["source_commit"],
            "captured_at": published["captured_at"],
            "files": sorted(published["files"]),
        }
        and details["source_commit"] == actual_commit,
        "installed refresh JSON disagrees with published pin manifest or Git commit",
    )
    code, result = invoke(
        "pins",
        "refresh",
        "--repo",
        "../unsafe",
        "--pins-root",
        str(pins),
        "--siblings-root",
        str(siblings),
    )
    wheel.require(
        code == EVIDENCE_ERROR_EXIT
        and result["details"] == {"reason": "INVALID_REPO", "publication": "not_started"},
        "installed refresh JSON refusal lost publication state",
    )
    capabilities = _cli_json(cli, ["capabilities"], work / "pins-capabilities.json", work)
    commands = cast(list[dict[str, object]], capabilities["commands"])
    for name, required in (
        ("drift", ["pins_root", "siblings_root"]),
        ("pins", ["repo", "pins_root", "siblings_root"]),
    ):
        descriptor = next(row for row in commands if row["command"] == name)
        selected_profile = cast(list[dict[str, object]], descriptor["profiles"])[0]
        wheel.require(
            selected_profile["required_inputs"] == required
            and selected_profile["output_schemas"] == ["cli_result.v1"],
            f"installed {name} capability metadata drifted",
        )


def _legacy_usage_pilot(cli: Path, work: Path) -> None:
    """Installed root parsing must preserve the typed, content-minimized error boundary."""
    contract = json.loads((wheel.ROOT / "contracts/evidence_error.v2.schema.json").read_bytes())
    validator = Draft202012Validator(contract)
    observed = wheel.command(
        [
            str(cli),
            "boundary",
            "scan",
            str(work),
            "--unexpected",
            LEGACY_USAGE_CANARY,
            "--json",
        ],
        work,
    )
    wheel.require(observed.returncode == EVIDENCE_ERROR_EXIT, "legacy usage exit changed")
    wheel.require(observed.stdout == "", "legacy usage error wrote stdout")
    wheel.require(
        LEGACY_USAGE_CANARY not in observed.stderr,
        "legacy usage error reflected a private argument",
    )
    try:
        parsed: object = json.loads(observed.stderr)
    except json.JSONDecodeError as exc:
        raise wheel.SmokeFailure("legacy usage error did not write JSON stderr") from exc
    wheel.require(isinstance(parsed, dict), "legacy usage error was not a JSON object")
    diagnostic = cast(dict[str, object], parsed)
    wheel.require(
        validator.is_valid(cast(Any, diagnostic)),  # pyright: ignore[reportUnknownMemberType]
        "legacy usage error broke evidence_error.v2",
    )
    wheel.require(
        diagnostic.get("code") == "USAGE_ERROR"
        and diagnostic.get("reason") == "INVALID_ARGUMENTS_SEE_HELP",
        "legacy usage error changed its stable classification",
    )


def _paired_review_mcp_inputs(work: Path) -> tuple[Path, Path, Path]:
    examples = wheel.ROOT / "fixtures/examples/evidence"
    paired_input = examples / "synthetic-paired-complete.json"
    paired_policy = examples / "paired-binary-policy.json"
    paired_context = work / "private-review-context.json"
    review_context = json.loads((examples / "synthetic-review-context.json").read_text())
    review_context["conditions"][0]["baseline"] = "PRIVATE_REVIEW_CANARY"
    paired_context.write_text(json.dumps(review_context), encoding="utf-8")
    return paired_input, paired_policy, paired_context


def _check_mcp_paired_review(
    cli: Path,
    work: Path,
    paired: dict[str, Any],
    paths: tuple[Path, Path, Path],
) -> None:
    paired_input, paired_policy, paired_context = paths
    cli_paired = wheel.success(
        [
            str(cli),
            "review-pair",
            "--input",
            str(paired_input),
            "--policy",
            str(paired_policy),
            "--context",
            str(paired_context),
            "--view",
            "summary",
            "--json",
        ],
        work,
    )
    wheel.require(paired["isError"] is False, "installed MCP paired review returned an error")
    wheel.require(
        paired["content"] == [{"type": "text", "text": cli_paired.stdout[:-1]}],
        "installed MCP paired review text drift",
    )
    wheel.require(
        paired["structuredContent"] == json.loads(cli_paired.stdout)
        and paired["structuredContent"]["schema"] == "paired_review_summary.v1",
        "installed MCP paired review result drift",
    )
    wheel.require("PRIVATE_REVIEW_CANARY" not in str(paired), "MCP leaked declared review text")


def _cross_artifact_review_mcp_inputs(work: Path) -> tuple[Path, Path, Path]:
    source = wheel.ROOT / "fixtures/conformance/goppi-operator-answer-exchange"
    assessment = source / "assessment.json"
    result = source / "evidence-result.json"
    case_ids = [case["case_id"] for case in json.loads(assessment.read_bytes())["cases"]]
    rows = [
        {
            "success": False,
            "failureReason": 1,
            "testCase": {"metadata": {"case_id": "control", "slot_kind": "control"}},
            "prompt": "PRIVATE_CROSS_ARTIFACT_CANARY",
        },
        *[
            {
                "success": False,
                "failureReason": 1,
                "testCase": {"metadata": {"case_id": case_id, "slot_kind": "subject"}},
            }
            for case_id in case_ids
        ],
    ]
    promptfoo = work / "private-cross-artifact-promptfoo.json"
    promptfoo.write_text(
        json.dumps(
            {
                "results": {
                    "version": 3,
                    "results": rows,
                    "stats": {"successes": 0, "failures": len(rows), "errors": 0},
                },
                "metadata": {"promptfooVersion": "0.123.0"},
            }
        ),
        encoding="utf-8",
    )
    return assessment, result, promptfoo


def _check_mcp_cross_artifact_review(
    cli: Path, work: Path, projected: dict[str, Any], paths: tuple[Path, Path, Path]
) -> None:
    assessment, result, promptfoo = paths
    selected = wheel.success(
        [
            str(cli),
            "review-artifacts",
            "--goppi-assessment",
            str(assessment),
            "--goppi-result",
            str(result),
            "--promptfoo",
            str(promptfoo),
            "--view",
            "summary",
            "--json",
        ],
        work,
    )
    wheel.require(projected["isError"] is False, "installed MCP artifact review returned an error")
    wheel.require(
        projected["content"] == [{"type": "text", "text": selected.stdout[:-1]}],
        "installed MCP artifact review text drift",
    )
    wheel.require(
        projected["structuredContent"] == json.loads(selected.stdout)
        and projected["structuredContent"]["schema"] == "cross_artifact_review_summary.v1",
        "installed MCP artifact review result drift",
    )
    wheel.require("PRIVATE_CROSS_ARTIFACT_CANARY" not in str(projected), "MCP leaked source text")


def _cross_artifact_readiness_mcp_inputs(work: Path) -> tuple[Path, Path, Path]:
    source = wheel.ROOT / "fixtures/conformance/goppi-operator-answer-exchange"
    promptfoo = work / "private-readiness-promptfoo.json"
    golden = wheel.ROOT / "fixtures/golden/external/promptfoo-0.124.1/results.json"
    document = json.loads(golden.read_bytes())
    document["results"]["results"][0]["prompt"] = "PRIVATE_READINESS_CANARY"
    promptfoo.write_text(json.dumps(document), encoding="utf-8")
    return source / "assessment.json", source / "evidence-result.json", promptfoo


def _check_mcp_cross_artifact_readiness(
    cli: Path, work: Path, projected: dict[str, Any], paths: tuple[Path, Path, Path]
) -> None:
    assessment, result, promptfoo = paths
    selected = wheel.success(
        [
            str(cli),
            "review-artifacts",
            "--goppi-assessment",
            str(assessment),
            "--goppi-result",
            str(result),
            "--promptfoo",
            str(promptfoo),
            "--view",
            "readiness-summary",
            "--json",
        ],
        work,
    )
    wheel.require(projected["isError"] is False, "installed MCP readiness returned an error")
    wheel.require(
        projected["content"] == [{"type": "text", "text": selected.stdout[:-1]}],
        "installed MCP readiness text drift",
    )
    wheel.require(
        projected["structuredContent"] == json.loads(selected.stdout)
        and projected["structuredContent"]["schema"] == "cross_artifact_readiness_summary.v1",
        "installed MCP readiness result drift",
    )
    wheel.require("PRIVATE_READINESS_CANARY" not in str(projected), "MCP leaked source text")


def _mcp_review_inputs(
    work: Path,
) -> tuple[tuple[Path, Path, Path], tuple[Path, Path, Path], tuple[Path, Path, Path]]:
    return (
        _paired_review_mcp_inputs(work),
        _cross_artifact_review_mcp_inputs(work),
        _cross_artifact_readiness_mcp_inputs(work),
    )


def _record_list_mcp_root(cli: Path, work: Path) -> Path:
    source = work / "private-record-input"
    source.mkdir()
    fixtures = wheel.ROOT / "fixtures/examples/records"
    (source / "note.txt").write_bytes((fixtures / "note.txt").read_bytes())
    spec = json.loads((fixtures / "record-spec.json").read_bytes())
    spec["label"] = "PRIVATE_RECORD_LABEL_CANARY"
    specification = source / "spec.json"
    specification.write_text(json.dumps(spec), encoding="utf-8")
    root = work / "private-record-list-root"
    wheel.success(
        [str(cli), "records", "save", "--root", str(root), "--spec", str(specification), "--json"],
        work,
    )
    stored = root / "records/synthetic.capture-001/files/source/note.txt"
    original = stored.read_bytes()
    stored.write_bytes(b"x" * len(original))
    return root


def _record_json_mcp_root(cli: Path, work: Path) -> Path:
    source = work / "private-json-input"
    source.mkdir()
    (source / "data.json").write_bytes(b'{"content":"stored\\u202e data"}')
    fixtures = wheel.ROOT / "fixtures/examples/records"
    spec = json.loads((fixtures / "record-spec.json").read_bytes())
    spec["files"][0].update(
        {"name": "source/data.json", "path": "data.json", "media_type": "application/json"}
    )
    specification = source / "spec.json"
    specification.write_text(json.dumps(spec), encoding="utf-8")
    root = work / "private-json-record-root"
    wheel.success(
        [str(cli), "records", "save", "--root", str(root), "--spec", str(specification), "--json"],
        work,
    )
    return root


def _check_mcp_record_list(cli: Path, work: Path, projected: dict[str, Any], root: Path) -> None:
    selected = wheel.success(
        [
            str(cli),
            "records",
            "list",
            "--root",
            str(root),
            "--view",
            "page",
            "--offset",
            "0",
            "--json",
        ],
        work,
    )
    wheel.require(projected["isError"] is False, "installed MCP record list returned an error")
    wheel.require(
        projected["content"] == [{"type": "text", "text": selected.stdout[:-1]}],
        "installed MCP record list text drift",
    )
    wheel.require(
        projected["structuredContent"] == json.loads(selected.stdout)
        and projected["structuredContent"]["schema"] == "record_catalog_page.v1",
        "installed MCP record list result drift",
    )
    wheel.require("PRIVATE_RECORD_LABEL_CANARY" not in str(projected), "MCP leaked record label")
    wheel.require("private-record-list-root" not in str(projected), "MCP leaked root path")


def _check_mcp_record_show(cli: Path, work: Path, projected: dict[str, Any], root: Path) -> None:
    selected = wheel.success(
        [
            str(cli),
            "records",
            "show",
            "--root",
            str(root),
            "--id",
            "synthetic.capture-001",
            "--view",
            "summary",
            "--file-offset",
            "0",
            "--json",
        ],
        work,
    )
    wheel.require(projected["isError"] is False, "installed MCP record show returned an error")
    wheel.require(
        projected["content"] == [{"type": "text", "text": selected.stdout[:-1]}],
        "installed MCP record show text drift",
    )
    wheel.require(
        projected["structuredContent"] == json.loads(selected.stdout)
        and projected["structuredContent"]["schema"] == "record_view_summary.v1",
        "installed MCP record show result drift",
    )
    wheel.require("PRIVATE_RECORD_LABEL_CANARY" not in str(projected), "MCP leaked record label")
    wheel.require("private-record-list-root" not in str(projected), "MCP leaked root path")


def _check_mcp_record_verify(cli: Path, work: Path, projected: dict[str, Any], root: Path) -> None:
    selected = wheel.success(
        [
            str(cli),
            "records",
            "verify",
            "--root",
            str(root),
            "--id",
            "synthetic.capture-001",
            "--view",
            "summary",
            "--json",
        ],
        work,
    )
    wheel.require(projected["isError"] is False, "installed MCP verify returned an error")
    wheel.require(
        projected["content"] == [{"type": "text", "text": selected.stdout[:-1]}],
        "installed MCP verify text drift",
    )
    wheel.require(
        projected["structuredContent"] == json.loads(selected.stdout)
        and projected["structuredContent"]["schema"] == "record_verification_summary.v1"
        and projected["structuredContent"]["valid"] is False,
        "installed MCP verify result drift",
    )
    wheel.require("private-record-list-root" not in str(projected), "MCP leaked root path")
    wheel.require("source/note.txt" not in str(projected), "MCP leaked finding coordinates")


def _check_mcp_record_read_json(
    cli: Path, work: Path, projected: dict[str, Any], root: Path
) -> None:
    selected = wheel.success(
        [
            str(cli),
            "records",
            "read-json",
            "--root",
            str(root),
            "--id",
            "synthetic.capture-001",
            "--name",
            "source/data.json",
            "--view",
            "bounded",
        ],
        work,
    )
    wheel.require(projected["isError"] is False, "installed MCP read-json returned an error")
    wheel.require(
        projected["content"] == [{"type": "text", "text": selected.stdout[:-1]}],
        "installed MCP read-json text drift",
    )
    wheel.require(
        projected["structuredContent"] == json.loads(selected.stdout)
        and projected["structuredContent"]["schema"] == "record_document.v1"
        and projected["structuredContent"]["content"] == {"content": "stored\u202e data"},
        "installed MCP read-json result drift",
    )
    wheel.require(len(selected.stdout.encode()) <= 16 * 1024, "MCP read-json exceeded budget")
    wheel.require("private-json-record-root" not in str(projected), "MCP leaked root path")


def _check_mcp_inspect(
    cli: Path, work: Path, projected: dict[str, Any], case: Path, state: str
) -> None:
    observed = wheel.command([str(cli), "inspect", str(case), "--json"], work)
    wheel.require(
        observed.returncode == (0 if state == "created" else 1) and observed.stderr == "",
        "installed CLI inspect result drift",
    )
    wheel.require(projected["isError"] is False, "installed MCP inspect returned an error")
    wheel.require(
        projected["content"] == [{"type": "text", "text": observed.stdout[:-1]}],
        "installed MCP inspect text drift",
    )
    wheel.require(
        projected["structuredContent"] == json.loads(observed.stdout)
        and projected["structuredContent"]["projection"] == state,
        "installed MCP inspect result drift",
    )
    wheel.require(len(observed.stdout.encode()) < 16 * 1024, "MCP inspect exceeded budget")


def _check_mcp_promptfoo(cli: Path, work: Path, projected: dict[str, Any], source: Path) -> None:
    selected = wheel.success(
        [str(cli), "audit-promptfoo", str(source), "--view", "summary", "--json"],
        work,
    )
    wheel.require(projected["isError"] is False, "installed MCP Promptfoo returned an error")
    wheel.require(
        projected["content"] == [{"type": "text", "text": selected.stdout[:-1]}],
        "installed MCP Promptfoo text drift",
    )
    wheel.require(
        projected["structuredContent"] == json.loads(selected.stdout)
        and projected["structuredContent"]["schema"] == "promptfoo_accounting_summary.v1",
        "installed MCP Promptfoo result drift",
    )
    wheel.require(len(selected.stdout.encode()) <= 16 * 1024, "MCP Promptfoo exceeded budget")
    wheel.require("row_index" not in str(projected), "MCP Promptfoo leaked row coordinates")


def _check_mcp_audit_counts(cli: Path, work: Path, projected: dict[str, Any], case: Path) -> None:
    selected = wheel.success(
        [str(cli), "audit-counts", str(case), "--view", "summary", "--json"],
        work,
    )
    wheel.require(projected["isError"] is False, "installed MCP audit-counts returned an error")
    wheel.require(
        projected["content"] == [{"type": "text", "text": selected.stdout[:-1]}],
        "installed MCP audit-counts text drift",
    )
    wheel.require(
        projected["structuredContent"] == json.loads(selected.stdout)
        and projected["structuredContent"]["source_binding"]["kind"] == "manifest_case",
        "installed MCP audit-counts result drift",
    )
    wheel.require(len(selected.stdout.encode()) <= 16 * 1024, "MCP audit-counts exceeded budget")


def _check_mcp_deepeval(cli: Path, work: Path, projected: dict[str, Any], source: Path) -> None:
    selected = wheel.success(
        [str(cli), "audit-deepeval", str(source), "--view", "summary", "--json"],
        work,
    )
    wheel.require(projected["isError"] is False, "installed MCP DeepEval returned an error")
    wheel.require(
        projected["content"] == [{"type": "text", "text": selected.stdout[:-1]}],
        "installed MCP DeepEval text drift",
    )
    wheel.require(
        projected["structuredContent"] == json.loads(selected.stdout)
        and projected["structuredContent"]["schema"] == "deepeval_accounting_summary.v1",
        "installed MCP DeepEval result drift",
    )
    wheel.require(len(selected.stdout.encode()) <= 16 * 1024, "MCP DeepEval exceeded budget")
    wheel.require(
        "synthetic deterministic evaluator error" not in str(projected), "MCP leaked text"
    )


def _check_mcp_deepeval_trace(
    cli: Path, work: Path, projected: dict[str, Any], source: Path
) -> None:
    selected = wheel.success(
        [str(cli), "audit-deepeval", str(source), "--view", "trace-summary", "--json"],
        work,
    )
    wheel.require(projected["isError"] is False, "installed MCP trace returned an error")
    wheel.require(
        projected["content"] == [{"type": "text", "text": selected.stdout[:-1]}],
        "installed MCP trace text drift",
    )
    wheel.require(
        projected["structuredContent"] == json.loads(selected.stdout)
        and projected["structuredContent"]["schema"] == "deepeval_trace_summary.v1",
        "installed MCP trace result drift",
    )
    wheel.require(len(selected.stdout.encode()) <= 16 * 1024, "MCP trace exceeded budget")
    wheel.require("/testCases/" not in str(projected), "MCP trace leaked coordinates")


def _check_mcp_deepeval_bound(
    cli: Path, work: Path, projected: dict[str, Any], source: Path, pack: Path
) -> None:
    selected = wheel.success(
        [
            str(cli),
            "audit-deepeval",
            str(source),
            "--bindings",
            str(pack),
            "--view",
            "bound-summary",
            "--json",
        ],
        work,
    )
    wheel.require(projected["isError"] is False, "installed MCP bound returned an error")
    wheel.require(
        projected["content"] == [{"type": "text", "text": selected.stdout[:-1]}],
        "installed MCP bound text drift",
    )
    wheel.require(
        projected["structuredContent"] == json.loads(selected.stdout)
        and projected["structuredContent"]["schema"] == "deepeval_bound_summary.v1",
        "installed MCP bound result drift",
    )
    wheel.require(len(selected.stdout.encode()) <= 16 * 1024, "MCP bound exceeded budget")
    wheel.require("fixed_score" not in str(projected), "MCP bound leaked item detail")


def _check_mcp_langfuse(
    cli: Path, work: Path, projected: dict[str, Any], observations: Path, scores: Path
) -> None:
    selected = wheel.success(
        [
            str(cli),
            "audit-langfuse",
            "--observations",
            str(observations),
            "--scores",
            str(scores),
            "--view",
            "summary",
            "--json",
        ],
        work,
    )
    wheel.require(projected["isError"] is False, "installed MCP Langfuse returned an error")
    wheel.require(
        projected["content"] == [{"type": "text", "text": selected.stdout[:-1]}],
        "installed MCP Langfuse text drift",
    )
    wheel.require(
        projected["structuredContent"] == json.loads(selected.stdout)
        and projected["structuredContent"]["schema"] == "langfuse_accounting_summary.v1",
        "installed MCP Langfuse result drift",
    )
    wheel.require(len(selected.stdout.encode()) <= 16 * 1024, "MCP Langfuse exceeded budget")
    wheel.require("synthetic review" not in str(projected), "MCP Langfuse leaked score text")


def _check_mcp_review_claim(
    cli: Path, work: Path, projected: dict[str, Any], claim_path: Path
) -> None:
    selected = wheel.success(
        [
            str(cli),
            "review-claim",
            "--input",
            str(claim_path),
            "--view",
            "summary",
            "--json",
        ],
        work,
    )
    wheel.require(projected["isError"] is False, "installed MCP review-claim returned an error")
    wheel.require(
        projected["content"] == [{"type": "text", "text": selected.stdout[:-1]}],
        "installed MCP review-claim text drift",
    )
    wheel.require(
        projected["structuredContent"] == json.loads(selected.stdout)
        and projected["structuredContent"]["schema"] == "comparison_claim_review_summary.v1",
        "installed MCP review-claim result drift",
    )
    wheel.require(len(selected.stdout.encode()) <= 16 * 1024, "MCP review-claim exceeded budget")
    wheel.require("PRIVATE_CLAIM_CANARY" not in str(projected), "MCP review-claim leaked text")


def _check_mcp_langfuse_score_source(
    cli: Path, work: Path, projected: dict[str, Any], observations: Path, scores: Path
) -> None:
    selected = wheel.success(
        [
            str(cli),
            "audit-langfuse",
            "--observations",
            str(observations),
            "--scores",
            str(scores),
            "--view",
            "score-source",
            "--json",
        ],
        work,
    )
    wheel.require(projected["isError"] is False, "installed MCP score source returned an error")
    wheel.require(
        projected["content"] == [{"type": "text", "text": selected.stdout[:-1]}],
        "installed MCP score source text drift",
    )
    wheel.require(
        projected["structuredContent"] == json.loads(selected.stdout)
        and projected["structuredContent"]["schema"] == "langfuse_score_source_summary.v1",
        "installed MCP score source result drift",
    )
    wheel.require(len(selected.stdout.encode()) <= 16 * 1024, "MCP score source exceeded budget")
    wheel.require("synthetic review" not in str(projected), "MCP score source leaked text")


def _check_mcp_extended_tools(
    cli: Path,
    work: Path,
    responses: list[dict[str, Any]],
    review_paths: tuple[tuple[Path, Path, Path], tuple[Path, Path, Path], tuple[Path, Path, Path]],
    record_root: Path,
    record_json_root: Path,
) -> None:
    paired_paths, cross_artifact_paths, readiness_paths = review_paths
    _check_mcp_paired_review(cli, work, responses[8]["result"], paired_paths)
    _check_mcp_cross_artifact_review(cli, work, responses[9]["result"], cross_artifact_paths)
    _check_mcp_cross_artifact_readiness(cli, work, responses[10]["result"], readiness_paths)
    _check_mcp_record_list(cli, work, responses[11]["result"], record_root)
    _check_mcp_record_show(cli, work, responses[13]["result"], record_root)
    _check_mcp_record_verify(cli, work, responses[15]["result"], record_root)
    _check_mcp_record_read_json(cli, work, responses[17]["result"], record_json_root)
    refused = responses[12]["result"]
    wheel.require(refused["isError"] is True, "installed MCP record list refusal was not an error")
    wheel.require(
        json.loads(refused["content"][0]["text"])["schema"] == "record_error.v1",
        "installed MCP record list refused with the wrong error owner",
    )
    wheel.require("private-missing-record-root" not in str(refused), "MCP leaked missing root")
    show_refused = responses[14]["result"]
    wheel.require(
        show_refused["isError"] is True,
        "installed MCP record show refusal was not an error",
    )
    wheel.require(
        json.loads(show_refused["content"][0]["text"])["schema"] == "record_error.v1",
        "installed MCP record show refused with the wrong error owner",
    )
    verify_refused = responses[16]["result"]
    wheel.require(
        verify_refused["isError"] is True
        and json.loads(verify_refused["content"][0]["text"])["schema"] == "record_error.v1",
        "installed MCP record verify refused with the wrong error owner",
    )
    read_refused = responses[18]["result"]
    wheel.require(
        read_refused["isError"] is True
        and json.loads(read_refused["content"][0]["text"])["schema"] == "record_error.v1",
        "installed MCP read-json refused with the wrong error owner",
    )


def _mcp_surface_pilot(cli: Path, work: Path) -> None:  # noqa: PLR0915 - one wire transcript
    """The installed stdio tools must project their installed CLI results."""
    mcp = cli.with_name("eosa-mcp")
    wheel.require(mcp.is_file(), "installed read-only MCP entrypoint is missing")
    first = wheel.ROOT / "fixtures/examples/evidence/common-result-operator-answer.json"
    second = work / "private-input-v2.json"
    second_report = _cli_json(
        cli,
        [
            "audit-deepeval",
            str(wheel.ROOT / "fixtures/examples/deepeval-auto-4.3.1/ordinary.json"),
            "--bindings",
            str(wheel.ROOT / "fixtures/examples/evidence/synthetic-deepeval.bindings.v2.json"),
        ],
        second,
        work,
    )
    wheel.require(second_report["schema"] == "evidence_result.v2", "v2 smoke input drift")
    baseline_exchange = Path(
        shutil.copytree(
            wheel.ROOT / "fixtures/examples/baseline-event/exchange",
            work / "private-baseline-exchange",
        )
    )
    paired_paths, cross_artifact_paths, readiness_paths = _mcp_review_inputs(work)
    record_root = _record_list_mcp_root(cli, work)
    record_json_root = _record_json_mcp_root(cli, work)
    inspect_case = (
        wheel.ROOT / "fixtures/examples/evidence/synthetic-promptfoo-count-mismatch.case.json"
    )
    promptfoo_source = (
        wheel.ROOT / "fixtures/examples/evidence/synthetic-promptfoo-count-mismatch.json"
    )
    deepeval_source = wheel.ROOT / "fixtures/examples/deepeval-auto-4.3.1/ordinary.json"
    trace_source = wheel.ROOT / "fixtures/examples/deepeval-auto-4.3.1/recovery.json"
    deepeval_pack = wheel.ROOT / "fixtures/examples/evidence/synthetic-deepeval.bindings.v2.json"
    langfuse_folder = wheel.ROOT / "fixtures/examples/langfuse-cli"
    langfuse_observations = langfuse_folder / "observations.json"
    langfuse_scores = langfuse_folder / "scores.json"
    mismatch_case = work / "private-inspect-case.json"
    mismatch = json.loads(inspect_case.read_bytes())
    mismatch["artifact"]["expected_hash"] = "sha256:" + "0" * 64
    mismatch_case.write_text(json.dumps(mismatch), encoding="utf-8")
    artifact = mismatch["artifact"]["path"]
    shutil.copyfile(inspect_case.parent / artifact, work / artifact)
    claim_doc = json.loads(
        (wheel.ROOT / "fixtures/examples/claims/weak-claim.json").read_bytes()
    )
    claim_doc["claim"]["statement"] = "PRIVATE_CLAIM_CANARY"
    claim_doc["settings"][0]["attributes"]["model"] = "PRIVATE_CLAIM_CANARY_MODEL"
    claim_path = work / "private-claim.json"
    claim_path.write_text(json.dumps(claim_doc), encoding="utf-8")
    messages: tuple[dict[str, object], ...] = (
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-11-25",
                "capabilities": {},
                "clientInfo": {"name": "wheel-smoke", "version": "1"},
            },
        },
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "eosa_capabilities", "arguments": {}},
        },
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {"name": "eosa_inspect_result_v1", "arguments": {"file": str(first)}},
        },
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {"name": "eosa_inspect_result_v2", "arguments": {"file": str(second)}},
        },
        {
            "jsonrpc": "2.0",
            "id": 6,
            "method": "tools/call",
            "params": {
                "name": "eosa_audit_baseline",
                "arguments": {"exchange": str(baseline_exchange)},
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 7,
            "method": "tools/call",
            "params": {
                "name": "eosa_inspect_result_v1_actions",
                "arguments": {"file": str(first)},
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 8,
            "method": "tools/call",
            "params": {
                "name": "eosa_inspect_result_v2_actions",
                "arguments": {"file": str(second)},
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 9,
            "method": "tools/call",
            "params": {
                "name": "eosa_review_pair",
                "arguments": {
                    "input": str(paired_paths[0]),
                    "policy": str(paired_paths[1]),
                    "context": str(paired_paths[2]),
                },
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 10,
            "method": "tools/call",
            "params": {
                "name": "eosa_review_artifacts",
                "arguments": {
                    "goppi_assessment": str(cross_artifact_paths[0]),
                    "goppi_result": str(cross_artifact_paths[1]),
                    "promptfoo": str(cross_artifact_paths[2]),
                },
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 11,
            "method": "tools/call",
            "params": {
                "name": "eosa_review_artifacts_readiness",
                "arguments": {
                    "goppi_assessment": str(readiness_paths[0]),
                    "goppi_result": str(readiness_paths[1]),
                    "promptfoo": str(readiness_paths[2]),
                },
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 12,
            "method": "tools/call",
            "params": {
                "name": "eosa_records_list",
                "arguments": {"root": str(record_root)},
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 13,
            "method": "tools/call",
            "params": {
                "name": "eosa_records_list",
                "arguments": {"root": str(work / "private-missing-record-root")},
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 14,
            "method": "tools/call",
            "params": {
                "name": "eosa_records_show",
                "arguments": {"root": str(record_root), "id": "synthetic.capture-001"},
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 15,
            "method": "tools/call",
            "params": {
                "name": "eosa_records_show",
                "arguments": {"root": str(record_root), "id": "missing.record"},
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 16,
            "method": "tools/call",
            "params": {
                "name": "eosa_records_verify",
                "arguments": {"root": str(record_root), "id": "synthetic.capture-001"},
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 17,
            "method": "tools/call",
            "params": {
                "name": "eosa_records_verify",
                "arguments": {"root": str(record_root), "id": "missing.record"},
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 18,
            "method": "tools/call",
            "params": {
                "name": "eosa_records_read_json",
                "arguments": {
                    "root": str(record_json_root),
                    "id": "synthetic.capture-001",
                    "name": "source/data.json",
                },
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 19,
            "method": "tools/call",
            "params": {
                "name": "eosa_records_read_json",
                "arguments": {
                    "root": str(record_json_root),
                    "id": "missing.record",
                    "name": "source/data.json",
                },
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 20,
            "method": "tools/call",
            "params": {"name": "eosa_inspect", "arguments": {"case": str(inspect_case)}},
        },
        {
            "jsonrpc": "2.0",
            "id": 21,
            "method": "tools/call",
            "params": {"name": "eosa_inspect", "arguments": {"case": str(mismatch_case)}},
        },
        {
            "jsonrpc": "2.0",
            "id": 22,
            "method": "tools/call",
            "params": {
                "name": "eosa_audit_promptfoo",
                "arguments": {"file": str(promptfoo_source)},
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 23,
            "method": "tools/call",
            "params": {
                "name": "eosa_audit_promptfoo",
                "arguments": {"file": str(work / "PRIVATE_MISSING_PROMPTFOO")},
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 24,
            "method": "tools/call",
            "params": {
                "name": "eosa_audit_counts",
                "arguments": {"case": str(inspect_case)},
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 25,
            "method": "tools/call",
            "params": {
                "name": "eosa_audit_counts",
                "arguments": {"case": str(work / "PRIVATE_MISSING_CASE")},
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 26,
            "method": "tools/call",
            "params": {
                "name": "eosa_audit_deepeval",
                "arguments": {"file": str(deepeval_source)},
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 27,
            "method": "tools/call",
            "params": {
                "name": "eosa_audit_deepeval",
                "arguments": {"file": str(work / "PRIVATE_MISSING_DEEPEVAL")},
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 28,
            "method": "tools/call",
            "params": {
                "name": "eosa_audit_deepeval_trace",
                "arguments": {"file": str(trace_source)},
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 29,
            "method": "tools/call",
            "params": {
                "name": "eosa_audit_deepeval_trace",
                "arguments": {"file": str(work / "PRIVATE_MISSING_TRACE")},
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 30,
            "method": "tools/call",
            "params": {
                "name": "eosa_audit_deepeval_bound",
                "arguments": {"file": str(deepeval_source), "bindings": str(deepeval_pack)},
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 31,
            "method": "tools/call",
            "params": {
                "name": "eosa_audit_deepeval_bound",
                "arguments": {
                    "file": str(deepeval_source),
                    "bindings": str(work / "PRIVATE_MISSING_PACK"),
                },
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 32,
            "method": "tools/call",
            "params": {
                "name": "eosa_audit_langfuse",
                "arguments": {
                    "observations": str(langfuse_observations),
                    "scores": str(langfuse_scores),
                },
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 33,
            "method": "tools/call",
            "params": {
                "name": "eosa_audit_langfuse",
                "arguments": {
                    "observations": str(langfuse_observations),
                    "scores": str(work / "PRIVATE_MISSING_SCORES"),
                },
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 34,
            "method": "tools/call",
            "params": {
                "name": "eosa_audit_langfuse_score_source",
                "arguments": {
                    "observations": str(langfuse_observations),
                    "scores": str(langfuse_scores),
                },
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 35,
            "method": "tools/call",
            "params": {
                "name": "eosa_audit_langfuse_score_source",
                "arguments": {
                    "observations": str(langfuse_observations),
                    "scores": str(work / "PRIVATE_MISSING_SOURCE_SCORES"),
                },
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 36,
            "method": "tools/call",
            "params": {"name": "eosa_capabilities_v2", "arguments": {}},
        },
        {
            "jsonrpc": "2.0",
            "id": 37,
            "method": "tools/call",
            "params": {"name": "eosa_review_claim", "arguments": {"input": str(claim_path)}},
        },
        {
            "jsonrpc": "2.0",
            "id": 38,
            "method": "tools/call",
            "params": {
                "name": "eosa_review_claim",
                "arguments": {"input": str(work / "PRIVATE_MISSING_CLAIM")},
            },
        },
    )
    request = "".join(json.dumps(message, separators=(",", ":")) + "\n" for message in messages)
    observed = wheel.command([str(mcp)], work, stdin=request)
    wheel.require(observed.returncode == 0 and observed.stderr == "", "installed MCP failed")
    responses = [json.loads(line) for line in observed.stdout.splitlines()]
    wheel.require(
        len(responses) == len(messages) - 1,
        "installed MCP wrote extra or missing stdout lines",
    )
    wheel.require(
        [item["id"] for item in responses] == list(range(1, 39)),
        "MCP request ids changed",
    )
    tools = responses[1]["result"]["tools"]
    wheel.require(
        [tool["name"] for tool in tools]
        == [
            "eosa_capabilities",
            "eosa_inspect_result_v1",
            "eosa_inspect_result_v2",
            "eosa_audit_baseline",
            "eosa_inspect",
            "eosa_audit_promptfoo",
            "eosa_audit_counts",
            "eosa_audit_deepeval",
            "eosa_audit_deepeval_trace",
            "eosa_audit_deepeval_bound",
            "eosa_audit_langfuse",
            "eosa_audit_langfuse_score_source",
            "eosa_inspect_result_v1_actions",
            "eosa_inspect_result_v2_actions",
            "eosa_records_read_trajectory",
            "eosa_review_pair",
            "eosa_review_artifacts",
            "eosa_review_artifacts_readiness",
            "eosa_records_list",
            "eosa_records_show",
            "eosa_records_verify",
            "eosa_records_read_json",
            "eosa_capabilities_v2",
            "eosa_review_claim",
        ],
        "MCP tool drift",
    )
    cli_result = wheel.success([str(cli), "capabilities", "--json"], work)
    result = responses[2]["result"]
    wheel.require(result["isError"] is False, "installed MCP capabilities returned an error")
    wheel.require(cli_result.stdout.endswith("\n"), "installed CLI JSON lost its line delimiter")
    wheel.require(
        result["content"] == [{"type": "text", "text": cli_result.stdout[:-1]}],
        "MCP text drift",
    )
    wheel.require(result["structuredContent"] == json.loads(cli_result.stdout), "MCP result drift")
    for index, source in ((3, first), (4, second)):
        selected = responses[index]["result"]
        cli_inspection = wheel.success([str(cli), "inspect-result", str(source), "--json"], work)
        wheel.require(selected["isError"] is False, "installed MCP inspection returned an error")
        wheel.require(
            selected["content"] == [{"type": "text", "text": cli_inspection.stdout[:-1]}],
            "installed MCP inspection text drift",
        )
        wheel.require(
            selected["structuredContent"] == json.loads(cli_inspection.stdout),
            "installed MCP inspection result drift",
        )
        wheel.require("private-input-v2" not in str(selected), "MCP reflected an input path")
    baseline_result = responses[5]["result"]
    cli_baseline = wheel.success(
        [str(cli), "audit-baseline", "--exchange", str(baseline_exchange), "--json"], work
    )
    wheel.require(baseline_result["isError"] is False, "installed MCP baseline returned an error")
    wheel.require(
        baseline_result["content"] == [{"type": "text", "text": cli_baseline.stdout[:-1]}],
        "installed MCP baseline text drift",
    )
    wheel.require(
        baseline_result["structuredContent"] == json.loads(cli_baseline.stdout),
        "installed MCP baseline result drift",
    )
    wheel.require("private-baseline-exchange" not in str(baseline_result), "MCP reflected a path")
    for index, source in ((6, first), (7, second)):
        selected = responses[index]["result"]
        cli_actions = wheel.success(
            [str(cli), "inspect-result", str(source), "--view", "actions", "--json"], work
        )
        wheel.require(selected["isError"] is False, "installed MCP actions returned an error")
        wheel.require(
            selected["content"] == [{"type": "text", "text": cli_actions.stdout[:-1]}],
            "installed MCP actions text drift",
        )
        wheel.require(
            selected["structuredContent"] == json.loads(cli_actions.stdout),
            "installed MCP actions result drift",
        )
        wheel.require("private-input-v2" not in str(selected), "MCP reflected an input path")
    compared = wheel.success(
        [
            str(cli),
            "compare-results",
            "--baseline",
            str(first),
            "--candidate",
            str(first),
            "--json",
        ],
        work,
    )
    comparison = json.loads(compared.stdout)
    wheel.require(
        comparison["schema"] == "common_result_marginal_comparison.v1"
        and comparison["marginal_calculation"]["state"] == "computed"
        and comparison["marginal_calculation"]["availability_counts"]["delta"]["total"] == 0
        and comparison["item_correspondence"]["state"] == "not_established",
        "installed marginal comparison drift",
    )
    wheel.require("private-input-v2" not in compared.stdout, "comparison reflected an input path")
    mixed = wheel.success(
        [
            str(cli),
            "compare-results",
            "--baseline",
            str(first),
            "--candidate",
            str(second),
            "--json",
        ],
        work,
    )
    ineligible = json.loads(mixed.stdout)["marginal_calculation"]
    wheel.require(
        ineligible["state"] == "not_computed"
        and ineligible["reason"] == "RESULT_FORMAT_MISMATCH"
        and ineligible["item_next_action_counts"] is None,
        "installed comparison mixed-format refusal drift",
    )
    _check_mcp_extended_tools(
        cli,
        work,
        responses,
        (paired_paths, cross_artifact_paths, readiness_paths),
        record_root,
        record_json_root,
    )
    _check_mcp_inspect(cli, work, responses[19]["result"], inspect_case, "created")
    _check_mcp_inspect(cli, work, responses[20]["result"], mismatch_case, "not_created")
    _check_mcp_promptfoo(cli, work, responses[21]["result"], promptfoo_source)
    promptfoo_refused = responses[22]["result"]
    wheel.require(
        promptfoo_refused["isError"] is True
        and json.loads(promptfoo_refused["content"][0]["text"])["schema"] == "evidence_error.v2"
        and "PRIVATE_MISSING_PROMPTFOO" not in str(promptfoo_refused),
        "installed MCP Promptfoo refusal drift",
    )
    _check_mcp_audit_counts(cli, work, responses[23]["result"], inspect_case)
    counts_refused = responses[24]["result"]
    wheel.require(
        counts_refused["isError"] is True
        and json.loads(counts_refused["content"][0]["text"])["schema"] == "evidence_error.v2"
        and "PRIVATE_MISSING_CASE" not in str(counts_refused),
        "installed MCP audit-counts refusal drift",
    )
    _check_mcp_deepeval(cli, work, responses[25]["result"], deepeval_source)
    deepeval_refused = responses[26]["result"]
    wheel.require(
        deepeval_refused["isError"] is True
        and json.loads(deepeval_refused["content"][0]["text"])["schema"] == "evidence_error.v2"
        and "PRIVATE_MISSING_DEEPEVAL" not in str(deepeval_refused),
        "installed MCP DeepEval refusal drift",
    )
    _check_mcp_deepeval_trace(cli, work, responses[27]["result"], trace_source)
    trace_refused = responses[28]["result"]
    wheel.require(
        trace_refused["isError"] is True
        and json.loads(trace_refused["content"][0]["text"])["schema"] == "evidence_error.v2"
        and "PRIVATE_MISSING_TRACE" not in str(trace_refused),
        "installed MCP trace refusal drift",
    )
    _check_mcp_deepeval_bound(cli, work, responses[29]["result"], deepeval_source, deepeval_pack)
    bound_refused = responses[30]["result"]
    wheel.require(
        bound_refused["isError"] is True
        and json.loads(bound_refused["content"][0]["text"])["schema"] == "evidence_error.v2"
        and "PRIVATE_MISSING_PACK" not in str(bound_refused),
        "installed MCP bound refusal drift",
    )
    _check_mcp_langfuse(cli, work, responses[31]["result"], langfuse_observations, langfuse_scores)
    langfuse_refused = responses[32]["result"]
    wheel.require(
        langfuse_refused["isError"] is True
        and json.loads(langfuse_refused["content"][0]["text"])["schema"] == "evidence_error.v2"
        and "PRIVATE_MISSING_SCORES" not in str(langfuse_refused),
        "installed MCP Langfuse refusal drift",
    )
    _check_mcp_langfuse_score_source(
        cli, work, responses[33]["result"], langfuse_observations, langfuse_scores
    )
    score_source_refused = responses[34]["result"]
    wheel.require(
        score_source_refused["isError"] is True
        and json.loads(score_source_refused["content"][0]["text"])["schema"] == "evidence_error.v2"
        and "PRIVATE_MISSING_SOURCE_SCORES" not in str(score_source_refused),
        "installed MCP score source refusal drift",
    )
    cli_caps_v2 = wheel.success(
        [str(cli), "capabilities", "--schema-version", "v2", "--json"], work
    )
    caps_v2_result = responses[35]["result"]
    wheel.require(
        caps_v2_result["isError"] is False
        and caps_v2_result["content"] == [{"type": "text", "text": cli_caps_v2.stdout[:-1]}]
        and caps_v2_result["structuredContent"] == json.loads(cli_caps_v2.stdout)
        and caps_v2_result["structuredContent"]["schema"] == "capabilities.v2",
        "installed MCP capabilities v2 drift",
    )
    _check_mcp_review_claim(cli, work, responses[36]["result"], claim_path)
    claim_refused = responses[37]["result"]
    wheel.require(
        claim_refused["isError"] is True
        and json.loads(claim_refused["content"][0]["text"])["schema"] == "evidence_error.v2"
        and "PRIVATE_MISSING_CLAIM" not in str(claim_refused),
        "installed MCP review-claim refusal drift",
    )
    _mcp_modern_surface_pilot(mcp, cli, work, first, claim_path, len(tools))


def _mcp_modern_surface_pilot(
    mcp: Path, cli: Path, work: Path, first: Path, claim_path: Path, expected_tools: int
) -> None:
    """Installed eosa-mcp must speak 2026-07-28 discover and stateless tool calls."""
    meta = {
        "io.modelcontextprotocol/protocolVersion": "2026-07-28",
        "io.modelcontextprotocol/clientCapabilities": {},
        "io.modelcontextprotocol/clientInfo": {"name": "wheel-smoke", "version": "1"},
    }
    messages: tuple[dict[str, object], ...] = (
        {"jsonrpc": "2.0", "id": 1, "method": "server/discover", "params": {"_meta": meta}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {"_meta": meta}},
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "eosa_capabilities", "arguments": {}, "_meta": meta},
        },
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {
                "name": "eosa_inspect_result_v1",
                "arguments": {"file": str(first)},
                "_meta": meta,
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {"name": "eosa_capabilities_v2", "arguments": {}, "_meta": meta},
        },
        {
            "jsonrpc": "2.0",
            "id": 6,
            "method": "tools/call",
            "params": {
                "name": "eosa_review_claim",
                "arguments": {"input": str(claim_path)},
                "_meta": meta,
            },
        },
        {"jsonrpc": "2.0", "id": 7, "method": "ping", "params": {"_meta": meta}},
    )
    request = "".join(json.dumps(message, separators=(",", ":")) + "\n" for message in messages)
    observed = wheel.command([str(mcp)], work, stdin=request)
    wheel.require(observed.returncode == 0 and observed.stderr == "", "installed modern MCP failed")
    responses = [json.loads(line) for line in observed.stdout.splitlines()]
    wheel.require(
        [item["id"] for item in responses] == [1, 2, 3, 4, 5, 6, 7], "modern MCP ids drift"
    )
    discover = responses[0]["result"]
    wheel.require(
        discover["supportedVersions"] == ["2026-07-28", "2025-11-25"]
        and discover["capabilities"] == {"tools": {"listChanged": False}}
        and discover["cacheScope"] == "private"
        and discover["ttlMs"] == 0
        and discover["resultType"] == "complete"
        and discover["_meta"]["io.modelcontextprotocol/serverInfo"]["name"] == "eosa",
        "installed modern MCP server/discover drift",
    )
    listed = responses[1]["result"]
    wheel.require(
        listed["cacheScope"] == "private"
        and listed["ttlMs"] == 0
        and listed["resultType"] == "complete"
        and len(listed["tools"]) == expected_tools,
        "installed modern MCP tools/list drift",
    )
    cli_caps = wheel.success([str(cli), "capabilities", "--json"], work)
    caps_result = responses[2]["result"]
    wheel.require(
        caps_result["isError"] is False
        and caps_result["resultType"] == "complete"
        and caps_result["content"] == [{"type": "text", "text": cli_caps.stdout[:-1]}]
        and caps_result["structuredContent"] == json.loads(cli_caps.stdout),
        "installed modern MCP capabilities drift",
    )
    cli_insp = wheel.success([str(cli), "inspect-result", str(first), "--json"], work)
    insp_result = responses[3]["result"]
    wheel.require(
        insp_result["isError"] is False
        and insp_result["resultType"] == "complete"
        and insp_result["structuredContent"] == json.loads(cli_insp.stdout),
        "installed modern MCP inspect-result drift",
    )
    cli_caps_v2 = wheel.success(
        [str(cli), "capabilities", "--schema-version", "v2", "--json"], work
    )
    caps_v2_result = responses[4]["result"]
    wheel.require(
        caps_v2_result["isError"] is False
        and caps_v2_result["resultType"] == "complete"
        and caps_v2_result["structuredContent"] == json.loads(cli_caps_v2.stdout),
        "installed modern MCP capabilities v2 drift",
    )
    _check_mcp_review_claim(cli, work, responses[5]["result"], claim_path)
    wheel.require(
        responses[5]["result"]["resultType"] == "complete",
        "installed modern MCP review-claim resultType drift",
    )
    wheel.require(
        responses[6]["result"]["resultType"] == "complete",
        "installed modern MCP ping drift",
    )
    stateless_req = json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "eosa_capabilities", "arguments": {}, "_meta": meta},
        },
        separators=(",", ":"),
    ) + "\n"
    stateless = wheel.command([str(mcp)], work, stdin=stateless_req)
    wheel.require(
        stateless.returncode == 0 and stateless.stderr == "",
        "installed stateless modern MCP failed",
    )
    stateless_res = json.loads(stateless.stdout.splitlines()[0])["result"]
    wheel.require(
        stateless_res["isError"] is False
        and stateless_res["resultType"] == "complete"
        and stateless_res["structuredContent"] == json.loads(cli_caps.stdout),
        "installed stateless modern MCP result drift",
    )


def _registry_core_smoke(dist: Path) -> None:
    candidates = sorted(dist.glob("eosa-*.whl"))
    wheel.require(len(candidates) == 1, "expected one application wheel for registry-core smoke")
    app = candidates[0]
    with tempfile.TemporaryDirectory(prefix="eosa-registry-core-smoke-") as directory:
        work = Path(directory).resolve()
        wheel.require(
            not work.is_relative_to(wheel.ROOT), "temporary directory must be outside checkout"
        )
        venv = work / "venv"
        _, registry = wheel.install_registry_core(work, venv, app)
        cli = venv / "bin/eosa"
        _legacy_usage_pilot(cli, work)
        _mcp_surface_pilot(cli, work)
        _pin_cli_pilot(cli, work)
        fixtures = wheel.ROOT / "fixtures/examples"
        _native_measurement_pilot(cli, fixtures, work)
        _baseline_event_pilot(cli, fixtures, work)
        _measurement_record_pilot(cli, work)
        _measurement_replay_pilot(cli, work)
        _trajectory_pilot(cli, work)
        print(
            json.dumps(
                {
                    "mode": "registry-core",
                    "app_wheel": app.name,
                    "app_sha256": hashlib.sha256(app.read_bytes()).hexdigest(),
                    "published_core": registry,
                    "index": wheel.REGISTRY_INDEX,
                    "installed_package_bytes_match_archives": True,
                    "tasks": "measurement_record_replay_and_trajectory",
                    "state": "passed",
                },
                sort_keys=True,
            )
        )


def _promptfoo_numeric_pilot(
    cli: Path, evidence: Path, work: Path, baseline: dict[str, object]
) -> None:
    body = json.loads((evidence / "synthetic-promptfoo-category-mismatch.json").read_bytes())
    for name in ("successes", "failures", "errors"):
        body["results"]["stats"][name] = float(body["results"]["stats"][name])
    for row in body["results"]["results"]:
        for name in ("promptIdx", "testIdx"):
            row[name] = float(row[name])
    source = work / "promptfoo-integral-counts.json"
    source.write_text(json.dumps(body), encoding="utf-8")
    manifest = work / "promptfoo-integral-counts.case.json"
    manifest.write_text(
        json.dumps(
            {
                "schema": "artifact_case.v1",
                "artifact": {"path": source.name},
                "source": {"format": "promptfoo.eval-output", "format_version": "0.123.0"},
            }
        ),
        encoding="utf-8",
    )
    observed = _cli_json(
        cli,
        [
            "ingest",
            "--format",
            "promptfoo.eval-output",
            "--version",
            "0.123.0",
            "--file",
            str(source),
        ],
        work / "promptfoo-integral-observation.json",
        work,
    )
    audited = _cli_json(
        cli,
        ["audit-counts", str(manifest)],
        work / "promptfoo-integral-audit.json",
        work,
    )
    _cli_json(
        cli,
        ["audit-promptfoo", str(source)],
        work / "promptfoo-integral-direct.json",
        work,
    )
    wheel.require(
        (work / "promptfoo-integral-direct.json").read_bytes()
        == (work / "promptfoo-integral-audit.json").read_bytes(),
        "raw and manifest canonical output differs",
    )
    for key in baseline:
        if key == "raw_hash":
            wheel.require(
                audited[key] != baseline[key], "different raw sources lost their identity"
            )
        else:
            wheel.require(
                audited[key] == baseline[key], "integral count spelling changed accounting"
            )
    raw = cast(dict[str, object], observed["raw"])
    wheel.require(
        raw["hash"] == audited["raw_hash"], "ingest/audit consumed different source bytes"
    )


def _promptfoo_record_pilot(
    cli: Path,
    original: Path,
    work: Path,
    expected: dict[str, object],
) -> None:
    raw = original.read_bytes()
    source = work / "selected-promptfoo.json"
    source.write_bytes(raw)
    store = work / "promptfoo-records"
    report = _cli_json(
        cli,
        [
            "records",
            "audit-promptfoo",
            str(source),
            "--root",
            str(store),
            "--id",
            "captured",
        ],
        work / "promptfoo-record.json",
        work,
    )
    analysis = cast(dict[str, object], report["analysis"])
    storage = cast(dict[str, object], report["storage"])
    wheel.require(analysis["report"] == expected, "record capture changed accounting")
    wheel.require(storage["state"] == "saved", "record capture did not save")
    wheel.require(
        cast(dict[str, object], storage["verification"])["valid"] is True,
        "record capture did not verify",
    )
    wheel.require(
        (store / "records/captured/files/source/promptfoo.bin").read_bytes() == raw,
        "captured source differs from the selected bytes",
    )
    source.unlink()
    recovered = _cli_json(
        cli,
        [
            "records",
            "read-json",
            "--root",
            str(store),
            "--id",
            "captured",
            "--name",
            "analysis/accounting.json",
        ],
        work / "recovered-accounting.json",
        work,
    )
    wheel.require(recovered["content"] == expected, "selected read changed the saved result")
    wheel.require(
        recovered["manifest_digest"] == storage["manifest_digest"]
        and recovered["verification_scope"] == "selected_file_against_manifest",
        "selected read misrepresented its identity or scope",
    )
    malformed = work / "malformed-promptfoo.json"
    malformed.write_bytes(b"{")
    failed = wheel.command(
        [
            str(cli),
            "records",
            "audit-promptfoo",
            str(malformed),
            "--root",
            str(store),
            "--id",
            "diagnostic",
            "--json",
        ],
        work,
    )
    wheel.require(
        failed.returncode == EVIDENCE_ERROR_EXIT and failed.stderr == "",
        "wrong saved-diagnostic exit",
    )
    diagnostic = json.loads(failed.stdout)
    wheel.require(
        diagnostic["analysis"]["state"] == "error" and diagnostic["storage"]["state"] == "saved",
        "saved analysis failure lost independent outcomes",
    )
    wheel.require(
        (store / "records/diagnostic/files/source/promptfoo.bin").read_bytes() == b"{",
        "malformed complete source was not retained",
    )
    recovered_error = _cli_json(
        cli,
        [
            "records",
            "read-json",
            "--root",
            str(store),
            "--id",
            "diagnostic",
            "--name",
            "analysis/error.json",
        ],
        work / "recovered-error.json",
        work,
    )
    wheel.require(
        recovered_error["content"] == diagnostic["analysis"]["error"],
        "selected read replaced the saved diagnostic",
    )
    invocation = _cli_json(
        cli,
        [
            "records",
            "read-json",
            "--root",
            str(store),
            "--id",
            "diagnostic",
            "--name",
            "invocation.json",
        ],
        work / "recovered-invocation.json",
        work,
    )
    content = cast(dict[str, object], invocation["content"])
    arguments = cast(dict[str, object], content["arguments"])
    wheel.require(
        arguments["selection_mode"] == "auto"
        and "reader_profile" not in arguments
        and "producer_version" not in arguments,
        "failed automatic input selection fabricated an applied reader or source version",
    )


def _promptfoo_manifest_pilot(cli: Path, directory: Path, raw: bytes) -> None:
    source = directory / "manifest-source.json"
    source.write_bytes(raw)
    expected_hash = "sha256:" + hashlib.sha256(raw).hexdigest()
    artifact = {"path": source.name, "expected_hash": expected_hash}
    manifest = {
        "schema": "artifact_case.v1",
        "artifact": artifact,
        "source": {
            "format": "promptfoo.eval-output",
            "format_version": "0.124.1",
            "ref": "synthetic:manifest-export",
            "locator": "synthetic:manifest-locator",
        },
    }
    case = directory / "case.json"
    case.write_text(json.dumps(manifest), encoding="utf-8")
    inspected = _cli_json(cli, ["inspect", str(case)], directory / "inspection.json", directory)
    counted = _cli_json(
        cli, ["audit-counts", str(case)], directory / "manifest-audit.json", directory
    )
    identity = cast(dict[str, object], counted["source"])
    wheel.require(
        counted["schema"] == "promptfoo_accounting.v2"
        and counted["raw_hash"] == inspected["raw_hash"] == expected_hash
        and inspected["expected_hash_check"] == "matched"
        and identity["producer_version"] == json.loads(raw)["metadata"]["promptfooVersion"]
        and identity["producer_version_state"] == "declared"
        and identity["claims_verified"] is False
        and "observation_digest" not in counted
        and counted["row_tallies"] == {"successes": 3, "failures": 1, "errors": 3, "total": 7},
        "manifest audit lost raw hash binding, declared source identity or counts",
    )
    artifact["expected_hash"] = "sha256:" + "0" * 64
    case.write_text(json.dumps(manifest), encoding="utf-8")
    refused = wheel.command([str(cli), "audit-counts", str(case), "--json"], directory)
    wheel.require(
        refused.returncode == EVIDENCE_ERROR_EXIT
        and refused.stdout == ""
        and json.loads(refused.stderr)["code"] == "EXPECTED_HASH_MISMATCH",
        "manifest count audit accepted mismatching artifact bytes",
    )


def _promptfoo_auto_mutations(cli: Path, source: Path, work: Path) -> None:
    payload = json.loads(source.read_bytes())
    payload.pop("metadata", None)
    payload["unconsumed"] = "PRIVATE_CANARY"
    selected = work / "undeclared-source.json"
    selected.write_text(json.dumps(payload), encoding="utf-8")
    report = _cli_json(
        cli,
        ["audit-promptfoo", str(selected), "--view", "row-index"],
        work / "undeclared-result.json",
        work,
    )
    identity = cast(dict[str, object], report["source"])
    wheel.require(
        identity["producer_version"] is None
        and identity["producer_version_state"] == "unknown"
        and "PRIVATE_CANARY" not in json.dumps(report),
        "auto intake fabricated a version or leaked an unconsumed field",
    )
    payload["results"]["version"] = 4
    selected.write_text(json.dumps(payload), encoding="utf-8")
    refused = wheel.command([str(cli), "audit-promptfoo", str(selected), "--json"], work)
    wheel.require(
        refused.returncode == EVIDENCE_ERROR_EXIT
        and refused.stdout == ""
        and "PRIVATE_CANARY" not in refused.stderr,
        "unknown export generation bypassed the auto reader",
    )


def _promptfoo_auto_pilot(cli: Path, work: Path) -> None:
    retired = ("promptfoo_accounting", "promptfoo_row_index", "promptfoo_record")
    assets = wheel.success(
        [
            str(cli.with_name("python")),
            "-c",
            "import json,sys; from importlib.resources import files; "
            "names=json.loads(sys.argv[1]); "
            "print(json.dumps({name: files('eosa').joinpath('_contracts', "
            "name+'.v1.schema.json').is_file() for name in names}))",
            json.dumps(retired),
        ],
        work,
    )
    wheel.require(
        json.loads(assets.stdout) == {name: False for name in retired},
        "installed package retained superseded Promptfoo output schemas",
    )
    for folder in ("promptfoo", "promptfoo-0.124.1"):
        directory = work / f"{folder}-auto"
        directory.mkdir()
        source = directory / "source.json"
        raw = (wheel.ROOT / "fixtures/golden/external" / folder / "results.json").read_bytes()
        source.write_bytes(raw)
        declared_version = json.loads(raw)["metadata"]["promptfooVersion"]
        report = _cli_json(
            cli, ["audit-promptfoo", str(source)], directory / "auto.json", directory
        )
        removed = wheel.command(
            [str(cli), "audit-promptfoo", str(source), "--version", declared_version, "--json"],
            directory,
        )
        wheel.require(
            removed.returncode == EVIDENCE_ERROR_EXIT
            and removed.stdout == ""
            and json.loads(removed.stderr)["code"] == "USAGE_ERROR",
            "removed Promptfoo output selector was not refused",
        )
        wheel.require(
            report["schema"] == "promptfoo_accounting.v2"
            and report["raw_hash"] == "sha256:" + hashlib.sha256(raw).hexdigest()
            and "observation_digest" not in report,
            "auto accounting changed byte identity or invented a full-source observation",
        )
        identity = cast(dict[str, object], report["source"])
        wheel.require(
            identity["producer_version"] == declared_version
            and identity["producer_version_state"] == "declared"
            and identity["claims_verified"] is False,
            "auto accounting lost declared-version limits",
        )
        api = wheel.success(
            [
                str(cli.with_name("python")),
                "-c",
                "import json,sys; from pathlib import Path; "
                "from eosa.instrument.ingest.accounting import audit_promptfoo_bytes; "
                "print(json.dumps(audit_promptfoo_bytes(Path(sys.argv[1]).read_bytes())))",
                str(source),
            ],
            directory,
        )
        wheel.require(json.loads(api.stdout) == report, "installed auto API and CLI disagree")
        actions = _cli_json(
            cli,
            ["audit-promptfoo", str(source), "--view", "actions"],
            directory / "actions.json",
            directory,
        )
        actions_api = wheel.success(
            [
                str(cli.with_name("python")),
                "-c",
                "import json,sys; from pathlib import Path; "
                "from eosa.instrument.ingest.accounting "
                "import audit_promptfoo_actions_bytes; "
                "print(json.dumps(audit_promptfoo_actions_bytes(Path(sys.argv[1]).read_bytes())))",
                str(source),
            ],
            directory,
        )
        wheel.require(
            actions["schema"] == "promptfoo_accounting_actions.v1"
            and actions["next_actions"] == []
            and actions["raw_hash"] == report["raw_hash"]
            and json.loads(actions_api.stdout) == actions,
            "installed Promptfoo action view diverged from accounting or Python API",
        )
        _promptfoo_record_pilot(cli, source, directory, report)
        verified = _cli_json(
            cli,
            [
                "records",
                "verify",
                "--root",
                str(directory / "promptfoo-records"),
                "--id",
                "captured",
            ],
            directory / "whole-verification.json",
            directory,
        )
        wheel.require(verified["valid"] is True, "auto record did not verify after input removal")
        _promptfoo_auto_mutations(cli, source, directory)
    mismatch = wheel.ROOT / "fixtures/examples/evidence/synthetic-promptfoo-count-mismatch.json"
    guided = _cli_json(
        cli,
        ["audit-promptfoo", str(mismatch), "--view", "actions"],
        work / "promptfoo-mismatch-actions.json",
        work,
    )
    wheel.require(
        guided["declared_relation"] == "inconsistent"
        and guided["next_actions"] == ["RECONCILE_SOURCE_DECLARED_COUNTS"],
        "installed Promptfoo mismatch did not yield the bounded next action",
    )


def _promptfoo_current_pilot(cli: Path, work: Path) -> None:
    directory = work / "promptfoo-current"
    directory.mkdir()
    source = wheel.ROOT / "fixtures/golden/external/promptfoo-0.124.1/results.json"
    raw = source.read_bytes()
    observation = directory / "observation.json"
    projected = _cli_json(
        cli,
        [
            "ingest",
            "--format",
            "promptfoo.eval-output",
            "--version",
            "0.124.1",
            "--file",
            str(source),
        ],
        observation,
        directory,
    )
    wheel.require(projected["payload"] == json.loads(raw), "new profile changed source")
    report = _cli_json(
        cli,
        ["audit-promptfoo", str(source)],
        directory / "accounting.json",
        directory,
    )
    expected = {"successes": 3, "failures": 1, "errors": 3, "total": 7}
    wheel.require(
        report["row_tallies"] == report["producer_stats"] == expected
        and report["declared_relation"] == "consistent",
        "current Promptfoo capture changed declared category meaning",
    )
    row_view = _cli_json(
        cli,
        ["audit-promptfoo", str(source), "--view", "row-index"],
        directory / "row-index.json",
        directory,
    )
    selected_rows = row_view.get("rows")
    wheel.require(
        isinstance(selected_rows, list), "installed Promptfoo row index did not return rows"
    )
    source_rows = cast(list[object], selected_rows)
    wheel.require(
        all(isinstance(row, dict) for row in source_rows),
        "installed Promptfoo row index contains non-object rows",
    )
    rows = cast(list[dict[str, object]], source_rows)
    wheel.require(
        row_view.get("schema") == "promptfoo_row_index.v2"
        and row_view.get("raw_hash") == "sha256:" + hashlib.sha256(raw).hexdigest()
        and [row.get("row_index") for row in rows] == list(range(expected["total"]))
        and [row.get("category") for row in rows]
        == ["successes", "failures", "errors", "errors", "successes", "errors", "successes"]
        and all(
            set(row)
            == {"row_index", "category", "source_success", "source_failure_reason", "grading_pass"}
            for row in rows
        )
        and row_view.get("verification") == [],
        "installed Promptfoo row index changed selection, identity or content boundary",
    )
    _promptfoo_record_pilot(cli, source, directory, report)
    _promptfoo_manifest_pilot(cli, directory, raw)
    refused = wheel.command(
        [
            str(cli),
            "measure",
            "--observation",
            str(observation),
            "--policy",
            str(wheel.ROOT / "fixtures/examples/event-acceptance/policy.json"),
            "--json",
        ],
        directory,
    )
    wheel.require(
        refused.returncode == EVIDENCE_ERROR_EXIT
        and refused.stdout == ""
        and json.loads(refused.stderr)["code"] == "UNSUPPORTED_PROFILE",
        "Promptfoo version admission bypassed native measurement boundary",
    )


def _evidence_pilots(cli: Path, fixtures: Path, work: Path) -> None:
    evidence = fixtures / "evidence"
    audit = _cli_json(
        cli,
        ["audit-counts", str(evidence / "synthetic-promptfoo-category-mismatch.case.json")],
        work / "audit.json",
        work,
    )
    wheel.require(audit.get("declared_relation") == "inconsistent", "count mismatch was hidden")
    _promptfoo_numeric_pilot(cli, evidence, work, audit)
    _promptfoo_record_pilot(
        cli, evidence / "synthetic-promptfoo-category-mismatch.json", work, audit
    )
    _promptfoo_current_pilot(cli, work)
    _promptfoo_auto_pilot(cli, work)
    comparison = _cli_json(
        cli,
        [
            "compare-declarations",
            "--baseline",
            str(evidence / "baseline-accounting.json"),
            "--candidate",
            str(evidence / "candidate-accounting.json"),
            "--manifest",
            str(evidence / "comparison-declarations.json"),
        ],
        work / "comparison.json",
        work,
    )
    wheel.require(comparison.get("declared_relation") == "different", "declaration mismatch hidden")
    wheel.require(comparison.get("actual_conditions_verified") is False, "unverified conditions")
    for fixture, expected in (
        ("paired-complete", "measured"),
        ("paired-incomplete", "not_measured"),
        ("observed-and-missing", "not_measured"),
    ):
        paired = _cli_json(
            cli,
            [
                "pair-binary",
                "--input",
                str(evidence / f"synthetic-{fixture}.json"),
                "--policy",
                str(evidence / "paired-binary-policy.json"),
            ],
            work / f"paired-{fixture}.json",
            work,
        )
        wheel.require(paired.get("schema") == "paired_binary_evidence.v1", "paired schema mismatch")
        wheel.require(paired.get("status") == expected, "paired missingness was hidden")
        if fixture == "observed-and-missing":
            accounting = cast(dict[str, object], paired["accounting"])
            examples = cast(list[dict[str, object]], accounting["observed_reason_examples"])
            wheel.require(len(examples) == 1, "observed reason was lost")
            wheel.require(examples[0]["outcome"] == 0, "observed zero was recoded")
            wheel.require(examples[0]["source_claim_unverified"] is True, "source reason promoted")
    review = _cli_json(
        cli,
        [
            "review-pair",
            "--input",
            str(evidence / "synthetic-paired-complete.json"),
            "--policy",
            str(evidence / "paired-binary-policy.json"),
            "--context",
            str(evidence / "synthetic-review-partition.json"),
        ],
        work / "paired-review.json",
        work,
    )
    wheel.require(review.get("schema") == "paired_review.v1", "review schema mismatch")
    wheel.require(
        review.get("actual_conditions_verified") is False, "review verified source claims"
    )
    reference = cast(dict[str, object], review["paired_evidence_ref"])
    wheel.require(reference.get("status") == "measured", "review lost measured status")
    history = cast(dict[str, object], review["evaluation_history"])
    statuses = cast(dict[str, object], history["selected_statuses"])
    wheel.require(statuses.get("baseline") == "invalidated", "history invalidation was lost")
    partition = cast(dict[str, object], review["case_partition"])
    groups = cast(list[dict[str, object]], partition["groups"])
    wheel.require(groups[-1]["category"] is None, "unknown category was lost")
    wheel.require(groups[0]["case_count"] == 0, "empty category was lost")
    error = wheel.command([str(cli), "pair-binary", "--json"], work)
    wheel.require(
        error.returncode == EVIDENCE_ERROR_EXIT and error.stdout == "",
        "pilot error channel mismatch",
    )
    diagnostic = json.loads(error.stderr)
    wheel.require(diagnostic.get("schema") == "evidence_error.v2", "pilot error schema mismatch")


def _statistics_common_pilot(cli: Path, work: Path) -> None:
    """Check the installed optional method and distinct sensitivity results."""
    fixtures = wheel.ROOT / "fixtures/conformance/statistics-common-v1"
    names = (
        "12",
        "13",
        "missing",
        "endpoint",
        "zeros",
        "one-case",
        "threshold-equal",
        "threshold-below",
        "negative",
    )
    for name in names:
        fixture = cast(
            dict[str, Any], json.loads((fixtures / f"common-{name}-v1.json").read_text())
        )
        input_path = work / f"common-{name}-input.json"
        policy_path = work / f"common-{name}-policy.json"
        input_path.write_text(json.dumps(fixture["input"]))
        policy_path.write_text(json.dumps(fixture["policy"]))
        report = _cli_json(
            cli,
            ["statistics-paired", "--input", str(input_path), "--policy", str(policy_path)],
            work / f"common-{name}-report.json",
            work,
        )
        wheel.require(
            report["schema"] == "goppi_eosa.paired_binary_common_report.v1"
            and report["result"] == fixture["expected"],
            f"installed common statistic differs for {name}",
        )
        source = cast(dict[str, object], report["source"])
        wheel.require(
            source["kind"] == "operator_supplied"
            and source["identity"]
            == "sha256:" + hashlib.sha256(input_path.read_bytes()).hexdigest(),
            "installed common input identity changed",
        )
        if name == "missing":
            bounds = _cli_json(
                cli,
                ["statistics-bounds", "--input", str(input_path)],
                work / "common-missing-bounds.json",
                work,
            )
            values = cast(dict[str, object], bounds["bounds"])
            wheel.require(
                bounds["state"] == "bounded"
                and (
                    values["lower_numerator"],
                    values["upper_numerator"],
                    values["denominator"],
                )
                == COMMON_MISSING_BOUND,
                "installed missingness bound lost observed pairs",
            )
            rare_policy = work / "rare-policy.json"
            rare_policy.write_text(
                json.dumps(
                    {
                        "schema": "rare_violation_policy.v1",
                        "arm": "candidate",
                        "violation_value": 0,
                        "confidence": 0.95,
                        "independent_units": True,
                    }
                )
            )
            rare = _cli_json(
                cli,
                ["statistics-rare", "--input", str(input_path), "--policy", str(rare_policy)],
                work / "common-missing-rare.json",
                work,
            )
            wheel.require(
                rare["state"] == "not_measured"
                and rare["exact_upper_complete"] is None
                and abs(cast(float, rare["upper_missing_as_violation"]) - 0.3386806684340324)
                < RARE_REFERENCE_TOLERANCE,
                "installed rare-violation sensitivity differs",
            )
    threshold_cases = cast(
        dict[str, Any], json.loads((fixtures / "common-mc-threshold-v1.json").read_text())
    )["cases"]
    input_path = work / "common-13-input.json"
    policy_path = work / "common-13-policy.json"
    for case in threshold_cases:
        changed = cast(dict[str, Any], json.loads(policy_path.read_text()))
        changed["alpha"] = case["alpha"]
        policy_path.write_text(json.dumps(changed))
        report = _cli_json(
            cli,
            ["statistics-paired", "--input", str(input_path), "--policy", str(policy_path)],
            work / f"common-mc-{case['id']}.json",
            work,
        )
        result = cast(dict[str, object], report["result"])
        test = cast(dict[str, object], result["test"])
        wheel.require(
            test["p_value"] == case["expected_p"]
            and test["test_decision"] == case["expected_decision"],
            "installed common Monte Carlo threshold decision changed",
        )


def _names_smoke_path(cli: Path, output: str) -> bool:
    """Whether ``output`` contains a path of this smoke, also one of the installed packages.

    ``cli`` is ``<smoke directory>/venv/bin/eosa``. The directory of one pilot is not enough:
    the installation is outside it.
    """
    return str(cli.parents[2]) in output


def _statistics_report_pilot(cli: Path, work: Path) -> None:
    """Run selection, synthesis, and both render formats from installed wheels."""
    fixture = wheel.ROOT / "fixtures/examples/statistics"
    declaration = str(fixture / "report-declaration.json")
    selection = work / "report-selection.json"
    _cli_json(cli, ["statistics-select", "--input", declaration], selection, work)
    ledger = work / "report-ledger.json"
    _cli_json(cli, ["statistics-ledger", "--declaration", declaration], ledger, work)
    synthesis = work / "report-synthesis.json"
    report = _cli_json(
        cli, ["statistics-ledger", "--ledger", str(ledger), "--report-ready",
              "--for-self-improvement-gate",
              "--policy", str(fixture / "report-synthesis-policy.json")], synthesis, work,
    )
    wheel.require("report_binding" in report, "installed synthesis did not bind report inputs")
    details = cast(list[dict[str, object]], report["refusal_details"])
    wheel.require(
        len(details) == 1 and details[0]["goal"] == "judge_reliability"
        and cast(list[dict[str, object]], details[0]["conditions"])[0]["next_action"]
        == "COLLECT_MORE_CASES",
        "installed synthesis did not link the per-goal refusal",
    )
    base = [str(cli), "render-report", "--selection", str(selection), "--synthesis",
            str(synthesis), "--ledger", str(ledger), "--format"]
    for fmt in ("md", "html"):
        result = wheel.command([*base, fmt], work)
        wheel.require(
            result.returncode == 0 and not result.stderr and "INSUFFICIENT_CASES" in result.stdout
            and ("<!doctype html>" in result.stdout) == (fmt == "html")
            and "merge_authorized: false" in result.stdout
            and not _names_smoke_path(cli, result.stdout),
            f"installed statistics report failed its {fmt} projection",
        )
    ledger.write_bytes(ledger.read_bytes() + b"\n")
    error = wheel.command([*base, "md"], work)
    wheel.require(
        error.returncode == EVIDENCE_ERROR_EXIT and not error.stdout
        and "INPUT_BINDING_MISMATCH" in error.stderr
        and not _names_smoke_path(cli, error.stderr),
        "installed statistics report did not refuse changed ledger file bytes",
    )


def _statistics_measurement_pilot(cli: Path, work: Path) -> None:
    """Run the checklist, judge, and cost commands and one refusal of each."""

    def refused(arguments: list[str], reason: str) -> None:
        result = wheel.command([str(cli), *arguments, "--json"], work)
        wheel.require(
            result.returncode == EVIDENCE_ERROR_EXIT and not result.stdout
            and json.loads(result.stderr)["reason"] == reason
            and not _names_smoke_path(cli, result.stderr),
            f"installed {arguments[0]} did not refuse with {reason}",
        )

    def saved(name: str, document: dict[str, object]) -> str:
        path = work / name
        path.write_text(json.dumps(document))
        return str(path)

    project = ["project-checklist", "--input",
               str(wheel.ROOT / "fixtures/examples/statistics/checklist-table.json"), "--view"]
    paired, groups = work / "checklist-paired.json", work / "checklist-groups.json"
    _cli_json(cli, [*project, "paired"], paired, work)
    binding = _cli_json(cli, [*project, "groups"], groups, work)
    wheel.require(
        binding["input_identity"] == "sha256:" + hashlib.sha256(paired.read_bytes()).hexdigest(),
        "installed checklist groups did not bind the paired file bytes",
    )
    refused([*project, "evidence"], "INVALID_ARGUMENTS_SEE_HELP")

    judge = ["statistics-judge", "--groups", str(groups), "--policy", saved("judge-policy.json", {
        "schema": "judge_validity_policy.v1", "known_good_expected": 1, "known_bad_expected": 0,
        "confidence": 0.95, "dependence": "clustered", "independent_clusters": False,
    }), "--input"]
    judged = _cli_json(cli, [*judge, str(paired)], work / "judge.json", work)
    estimates = {
        row["stratum"]: (row["arms"]["candidate"]["estimate"], row["both_wrong"])
        for row in cast(list[dict[str, Any]], judged["strata"])
    }
    wheel.require(
        judged["state"] == "not_measured"
        and estimates == {"known_good": (None, 1), "known_bad": (0.5, 1)},
        "installed judge measurement lost missing or shared wrong decisions",
    )
    changed = work / "checklist-paired-changed.json"
    changed.write_bytes(paired.read_bytes() + b"\n")
    refused([*judge, str(changed)], "INPUT_BINDING_MISMATCH")

    clock, missing = "start_to_endpoint", {"state": "missing", "elapsed_ms": None}
    run: dict[str, object] = {
        "run_id": "run-1", "case_id": "case-1", "arm": "candidate", "cluster_id": None,
        "clock_scope": clock, "measurement_grade": True,
        "completion": {"state": "reached", "elapsed_ms": 1200},
        "acceptance": {"state": "failed_before_endpoint", "elapsed_ms": None},
        "human_touches": 0, "tokens_total": 900, "cost_amount": 0.1, "run_elapsed_ms": 1500,
    }
    absent = run | {"run_id": "run-2", "case_id": "case-2", "completion": missing,
                    "acceptance": missing, "human_touches": None, "tokens_total": None,
                    "cost_amount": None, "run_elapsed_ms": None}
    second = run | {"run_id": "run-3", "case_id": "case-3", "human_touches": None,
                    "cost_amount": 0.2}
    runs: dict[str, object] = {
        "schema": "statistics_cost_time_input.v1", "dependence": "independent",
        "cluster_unit": None, "pairing": "unpaired", "clock_scope": clock, "currency": "USD",
        "confidence": 0.95, "fixed_sample": False, "sign_flip_invariance": False,
        "additional_repeat_slots_excluded": 2, "runs": [run, absent, second],
    }
    cost = _cli_json(
        cli, ["statistics-cost", "--input", saved("cost-runs.json", runs)], work / "cost.json", work
    )
    arm = cast(dict[str, Any], cost["arms"])["candidate"]
    wheel.require(
        arm["planned_runs"] == len(cast(list[object], runs["runs"]))
        and arm["human_touches"] == {"recorded": 1, "median": 0, "max": 0}
        and arm["cost_amount"] == {"recorded": 2, "median": 0.15, "max": 0.2}
        and arm["run_elapsed_ms"] == {"recorded": 2, "median": 1500, "max": 1500}
        and cast(dict[str, Any], cost["counts"])["additional_repeat_slots_excluded"]
        == runs["additional_repeat_slots_excluded"]
        and arm["endpoints"]["acceptance"]["counts"]
        == {"reached": 0, "censored": 0, "failed_before_endpoint": 2, "missing": 1},
        "installed cost summary merged zero, failed, and missing values",
    )
    mixed = runs | {"runs": [run, absent | {"clock_scope": "another_clock"}]}
    refused(["statistics-cost", "--input", saved("cost-mixed.json", mixed)], "CLOCK_SCOPE_MIXED")


def _bound_deepeval_record_pilot(
    cli: Path, work: Path, capabilities: dict[str, object], *, source_fixture: Path
) -> None:
    commands = cast(list[dict[str, object]], capabilities["commands"])
    records_entry = next(item for item in commands if item["command"] == "records")
    profiles = cast(list[dict[str, object]], records_entry["profiles"])
    selector = "audit-deepeval|owner-asserted-metric-bindings"
    selected = next(item for item in profiles if item["name"] == selector)
    required = ["file", "bindings", "root", "id"]
    wheel.require(
        selected["required_inputs"] == required
        and selected["input_schemas"] == ["deepeval_metric_bindings.v2"]
        and selected["output_schemas"] == ["deepeval_bound_record.v2"],
        "installed bound DeepEval capability does not describe its executable route",
    )
    output_schemas = cast(list[str], selected["output_schemas"])
    source = work / "bound-deepeval-source.json"
    source_raw = source_fixture.read_bytes()
    source.write_bytes(source_raw)
    bindings = work / "bound-deepeval-bindings.json"
    pack_raw = (
        wheel.ROOT / "fixtures/examples/evidence/synthetic-deepeval.bindings.v2.json"
    ).read_bytes()
    bindings.write_bytes(pack_raw)
    store = work / "bound-deepeval-store"
    values = {"bindings": str(bindings), "root": str(store), "id": "bound"}
    args = ["records", "audit-deepeval", str(source)]
    for requirement in cast(list[str], selected["required_inputs"])[1:]:
        args.extend(("--" + requirement, values[requirement]))
    report = _cli_json(cli, args, work / "bound-deepeval-record.json", work)
    analysis = cast(dict[str, object], report["analysis"])
    result = cast(dict[str, object], analysis["report"])
    source_identity = cast(dict[str, object], cast(dict[str, object], result["source"])["identity"])
    sources = cast(dict[str, dict[str, object]], report["sources"])
    storage = cast(dict[str, object], report["storage"])
    verification = cast(dict[str, object], storage["verification"])
    wheel.require(
        report["schema"] == output_schemas[0]
        and source_identity["raw_hash"]
        == sources["deepeval"]["raw_hash"]
        == "sha256:" + hashlib.sha256(source_raw).hexdigest()
        and sources["bindings"]["raw_hash"] == "sha256:" + hashlib.sha256(pack_raw).hexdigest()
        and verification["files_checked"] == 2 + len(sources),
        "installed bound DeepEval capture changed source identity or retained file count",
    )
    identity = cast(dict[str, object], result["source"])
    declaration = cast(dict[str, object], result["declaration_source"])
    wheel.require(
        result["schema"] == "evidence_result.v2"
        and identity["producer_version"] is None
        and identity["producer_version_state"] == "unknown"
        and declaration["raw_hash"] == sources["bindings"]["raw_hash"],
        "automatic bound result invented a producer version or lost its declaration bytes",
    )
    direct = _cli_json(
        cli,
        ["audit-deepeval", str(source), "--bindings", str(bindings)],
        work / "bound-direct.json",
        work,
    )
    wheel.require(direct == result, "automatic direct and retained bound results differ")
    for view, schema in (
        ("summary", "common_result_inspection.v3"),
        ("actions", "common_result_inspection_actions.v3"),
    ):
        inspection = _cli_json(
            cli,
            ["inspect-result", str(work / "bound-direct.json"), "--view", view],
            work / f"bound-inspected-{view}.json",
            work,
        )
        wheel.require(
            inspection["schema"] == schema
            and inspection["selected_result"]
            == {
                "format": "evidence_result.v2",
                "raw_hash": "sha256:"
                + hashlib.sha256((work / "bound-direct.json").read_bytes()).hexdigest(),
            },
            "current bound inspection changed its original input identity",
        )
    source.unlink()
    bindings.unlink()
    verified = _cli_json(
        cli,
        ["records", "verify", "--root", str(store), "--id", "bound"],
        work / "bound-deepeval-verification.json",
        work,
    )
    recovered = _cli_json(
        cli,
        [
            "records",
            "read-json",
            "--root",
            str(store),
            "--id",
            "bound",
            "--name",
            "analysis/evidence_result.json",
        ],
        work / "bound-deepeval-recovered.json",
        work,
    )
    wheel.require(
        verified["valid"] is True and recovered["content"] == result,
        "installed bound DeepEval result did not survive source removal",
    )
    recovery_code = (
        "import json,sys; from pathlib import Path; "
        "from eosa.service.records import read_record_file; "
        "print(json.dumps({role:read_record_file(Path(sys.argv[1]),'bound',"
        "f'source/{role}.bin',max_bytes=4*1024*1024).sha256 "
        "for role in ('deepeval','bindings')}))"
    )
    raw_recovery = wheel.success(
        [str(cli.with_name("python")), "-c", recovery_code, str(store)], work
    )
    wheel.require(
        json.loads(raw_recovery.stdout)
        == {role: captured["raw_hash"] for role, captured in sources.items()},
        "bound record did not recover both original source byte identities",
    )


def _deepeval_legacy_pack_refusals(cli: Path, work: Path) -> None:
    """Keep old scope assertions intact and test direct versus capture admission order."""
    selected = work / "rejected-owner-pack"
    selected.mkdir()
    old_pack = wheel.ROOT / "fixtures/examples/evidence/synthetic-deepeval-4.2.8.bindings.json"
    refused = wheel.command(
        [
            str(cli),
            "audit-deepeval",
            str(selected / "missing-source.json"),
            "--bindings",
            str(old_pack),
            "--json",
        ],
        selected,
    )
    error = json.loads(refused.stderr)
    wheel.require(
        refused.returncode == EVIDENCE_ERROR_EXIT
        and refused.stdout == ""
        and error["code"] == "UNSUPPORTED_PROFILE"
        and error["reason"] == "DEEPEVAL_BINDING_PACK_SCOPE_UNSUPPORTED"
        and error["location"] == "/bindings/schema",
        "old pack was widened or direct binding read its missing TestRun before pack admission",
    )
    source = selected / "source.json"
    source_raw = (wheel.ROOT / "fixtures/examples/deepeval-auto-4.3.1/ordinary.json").read_bytes()
    source.write_bytes(source_raw)
    pack_raw = old_pack.read_bytes()
    store = selected / "records"
    captured = wheel.command(
        [
            str(cli),
            "records",
            "audit-deepeval",
            str(source),
            "--bindings",
            str(old_pack),
            "--root",
            str(store),
            "--id",
            "old-pack-refused",
            "--json",
        ],
        selected,
    )
    report = json.loads(captured.stdout)
    diagnostic_files = (
        "source/deepeval.bin",
        "source/bindings.bin",
        "analysis/error.json",
        "invocation.json",
    )
    wheel.require(
        captured.returncode == EVIDENCE_ERROR_EXIT
        and captured.stderr == ""
        and report["schema"] == "deepeval_bound_record.v2"
        and report["analysis"]
        == {
            "state": "error",
            "phase": "analysis",
            # Saved diagnostics keep the v1 label; this reason has no manual-check detail.
            "error": {**error, "schema": "evidence_error.v1"},
        }
        and report["storage"]["state"] == "saved"
        and report["storage"]["verification"]["valid"] is True
        and report["storage"]["verification"]["files_checked"] == len(diagnostic_files),
        "old-pack capture lost its distinct retained analysis diagnostic semantics",
    )
    for role, raw in (("deepeval", source_raw), ("bindings", pack_raw)):
        wheel.require(
            report["sources"][role]["state"] == "captured"
            and report["sources"][role]["raw_hash"] == "sha256:" + hashlib.sha256(raw).hexdigest()
            and (store / "records/old-pack-refused/files/source" / f"{role}.bin").read_bytes()
            == raw,
            "old-pack diagnostic capture changed or lost a complete original input",
        )


def _record_pilots(cli: Path, fixtures: Path, work: Path) -> None:
    installed_capabilities = _cli_json(cli, ["capabilities"], work / "capabilities.json", work)
    checkout_capabilities = wheel.success(
        [sys.executable, "-m", "eosa.cli.main", "capabilities", "--json"], wheel.ROOT
    )
    wheel.require(
        installed_capabilities == json.loads(checkout_capabilities.stdout),
        "checkout and installed capabilities differ",
    )
    v2_arguments = ["capabilities", "--schema-version", "v2"]
    installed_v2 = _cli_json(cli, v2_arguments, work / "capabilities-v2.json", work)
    checkout_v2 = wheel.success(
        [sys.executable, "-m", "eosa.cli.main", *v2_arguments, "--json"], wheel.ROOT
    )
    wheel.require(
        installed_v2["schema"] == "capabilities.v2"
        and installed_v2 == json.loads(checkout_v2.stdout),
        "checkout and installed capabilities v2 differ",
    )
    for name, source_fixture in (
        (
            "bound-source-4.2.8",
            wheel.ROOT / "fixtures/golden/external/deepeval-4.2.8/ordinary.json",
        ),
        ("bound-source-4.3.1", wheel.ROOT / "fixtures/examples/deepeval-auto-4.3.1/ordinary.json"),
    ):
        selected_work = work / name
        selected_work.mkdir()
        _bound_deepeval_record_pilot(
            cli, selected_work, installed_capabilities, source_fixture=source_fixture
        )
    _deepeval_legacy_pack_refusals(cli, work)
    commands = cast(list[dict[str, object]], installed_capabilities["commands"])
    for command, name, fixture, version, schema in (
        (
            "audit-deepeval",
            "deepeval.test-run|auto",
            "deepeval-4.2.8/ordinary.json",
            None,
            "deepeval_accounting.v3",
        ),
        (
            "audit-promptfoo",
            "promptfoo.eval-output|auto",
            "promptfoo-0.124.1/results.json",
            "0.124.1",
            "promptfoo_accounting.v2",
        ),
    ):
        descriptor = next(item for item in commands if item["command"] == command)
        profiles = cast(list[dict[str, object]], descriptor["profiles"])
        selected = next(item for item in profiles if item["name"] == name)
        wheel.require(
            selected["required_inputs"] == ["file"] and selected["output_schemas"] == [schema],
            f"installed {name} capability selector changed",
        )
        args = [command, str(wheel.ROOT / "fixtures/golden/external" / fixture)]
        observed = _cli_json(cli, args, work / f"{command}-advertised.json", work)
        source = cast(dict[str, object], observed["source"])
        wheel.require(
            observed["schema"] == schema
            and source["producer_version"] == version
            and source["producer_version_state"] == ("unknown" if version is None else "declared"),
            f"installed {name} capability selected the wrong source profile",
        )
    audit = _cli_json(
        cli,
        ["audit-run", "--input", str(fixtures / "run-audit/synthetic-inventory.json")],
        work / "run-audit.json",
        work,
    )
    wheel.require(audit.get("schema") == "binary_run_audit.v1", "run audit schema mismatch")
    store = work / "records-store"
    saved = _cli_json(
        cli,
        [
            "records",
            "save",
            "--root",
            str(store),
            "--spec",
            str(fixtures / "records/record-spec.json"),
        ],
        work / "saved.json",
        work,
    )
    wheel.require(saved.get("schema") == "record_view.v1", "record view schema mismatch")
    shown = _cli_json(
        cli,
        ["records", "show", "--root", str(store), "--id", "synthetic.capture-001"],
        work / "shown.json",
        work,
    )
    wheel.require(saved == shown, "installed record save/show changed manifest")
    checked = _cli_json(
        cli,
        ["records", "verify", "--root", str(store), "--id", "synthetic.capture-001"],
        work / "verified.json",
        work,
    )
    wheel.require(checked.get("valid") is True, "installed record verification failed")
    listing = _cli_json(cli, ["records", "list", "--root", str(store)], work / "catalog.json", work)
    wheel.require(listing.get("record_count") == 1, "installed record catalog mismatch")


def _deepeval_record_pilot(
    cli: Path,
    work: Path,
    source: Path,
    expected: dict[str, object],
    *,
    view: str = "accounting",
) -> None:
    selected = work / "deepeval-selected.json"
    raw = source.read_bytes()
    selected.write_bytes(raw)
    store = work / "deepeval-records"
    arguments = ["records", "audit-deepeval", str(selected), "--root", str(store)]
    if view != "accounting":
        arguments.extend(["--view", view])
    report = _cli_json(cli, [*arguments, "--id", "captured"], work / "deepeval-record.json", work)
    analysis = cast(dict[str, object], report["analysis"])
    storage = cast(dict[str, object], report["storage"])
    wheel.require(
        report["schema"]
        == ("deepeval_record.v3" if view == "accounting" else "deepeval_trace_record.v2")
        and analysis["report"] == expected,
        "DeepEval capture changed current analysis contract",
    )
    wheel.require(storage["state"] == "saved", "DeepEval capture failed to save")
    wheel.require(
        (store / "records/captured/files/source/deepeval.bin").read_bytes() == raw,
        "DeepEval source bytes changed",
    )
    selected.unlink()
    verification = _cli_json(
        cli,
        ["records", "verify", "--root", str(store), "--id", "captured"],
        work / "deepeval-verified.json",
        work,
    )
    wheel.require(
        verification == storage["verification"], "DeepEval retained record no longer verifies"
    )
    recovered = _cli_json(
        cli,
        [
            "records",
            "read-json",
            "--root",
            str(store),
            "--id",
            "captured",
            "--name",
            f"analysis/{view}.json",
        ],
        work / "deepeval-recovered.json",
        work,
    )
    wheel.require(
        recovered["content"] == expected, "DeepEval retained analysis could not be reused"
    )
    wheel.require(
        recovered["manifest_digest"] == storage["manifest_digest"],
        "DeepEval recovered manifest differs",
    )
    raw_identity = wheel.success(
        [
            str(cli.with_name("python")),
            "-c",
            "import sys; from pathlib import Path; "
            "from eosa.service.records import read_record_file; "
            "from eosa.instrument.ingest.application import DEFAULT_MAX_BYTES; "
            "print(read_record_file(Path(sys.argv[1]), 'captured', 'source/deepeval.bin', "
            "max_bytes=DEFAULT_MAX_BYTES).sha256)",
            str(store),
        ],
        work,
    )
    wheel.require(
        raw_identity.stdout.strip() == expected["raw_hash"],
        "bounded stored-source read lost original identity after input removal",
    )
    failed = wheel.command([str(cli), *arguments, "--id", "unavailable", "--json"], work)
    wheel.require(
        failed.returncode == EVIDENCE_ERROR_EXIT and failed.stderr == "",
        "DeepEval diagnostic capture used the wrong channel or exit",
    )
    diagnostic = json.loads(failed.stdout)
    shown = _cli_json(
        cli,
        ["records", "show", "--root", str(store), "--id", "unavailable"],
        work / "deepeval-unavailable-record.json",
        work,
    )
    metadata = cast(dict[str, object], cast(dict[str, object], shown["record"])["metadata"])
    wheel.require(
        "source_format_version" not in diagnostic
        and not {"format_version", "producer_version", "producer_version_state", "reader_profile"}
        & metadata.keys(),
        "failed DeepEval capture invented a producer version or applied reader",
    )
    wheel.require(
        diagnostic["source"]["state"] == "unavailable"
        and diagnostic["analysis"]["phase"] == "acquisition"
        and diagnostic["storage"]["state"] == "saved",
        "DeepEval acquisition failure lost independent outcomes",
    )


def _deepeval_pilot(cli: Path, work: Path) -> None:
    source = work / "normalization-source.json"
    source.write_text(
        json.dumps(
            {
                "testCases": [
                    {
                        "name": "synthetic",
                        "input": "local",
                        "success": False,
                        "metricsData": [
                            {"name": "example", "threshold": 0.5, "success": False, "score": -0.0},
                            {
                                "name": "evaluator",
                                "threshold": 0.5,
                                "success": False,
                                "error": "synthetic error",
                            },
                            {"name": "integer", "threshold": 1, "success": True, "score": 1},
                        ],
                    }
                ],
                "traceMetricsScores": {
                    "agent": {},
                    "tool": {},
                    "retriever": {},
                    "llm": {},
                    "base": {},
                },
            }
        ),
        encoding="utf-8",
    )
    observed = _cli_json(
        cli,
        ["ingest", "--format", "deepeval.test-run", "--version", "4.1.1", "--file", str(source)],
        work / "normalization-cli.json",
        work,
    )
    library = wheel.success(
        [
            str(cli.parent / "python"),
            "-c",
            "import json, sys; from pathlib import Path; "
            "from eosa.instrument.ingest.application import packaged_ingestor; "
            "from eosa.instrument.ingest.project import Source; "
            "result = packaged_ingestor(max_bytes=4096, max_depth=16).file("
            "Path(sys.argv[1]), Source('deepeval.test-run', '4.1.1', None)); "
            "print(json.dumps(result.observation, sort_keys=True))",
            str(source),
        ],
        work,
    )
    wheel.require(library.stderr == "", "installed library emitted unexpected diagnostics")
    wheel.require(
        library.stdout.strip() == json.dumps(observed, sort_keys=True),
        "installed API and CLI disagree on normalized JSON value representation",
    )
    payload = cast(dict[str, object], observed["payload"])
    cases = cast(list[dict[str, object]], payload["testCases"])
    metric = cast(list[dict[str, object]], cases[0]["metricsData"])[0]
    wheel.require(
        type(metric["score"]) is int and metric["score"] == 0,
        "canonical negative zero was not normalized",
    )
    wheel.require(
        metric["success"] is False and "error" not in metric,
        "normalization merged boolean, score, or field absence",
    )

    accounting = _cli_json(
        cli,
        ["audit-deepeval", str(source)],
        work / "deepeval-accounting.json",
        work,
    )
    counts = cast(dict[str, dict[str, int]], accounting["counts"])
    _deepeval_record_pilot(cli, work, source, accounting)
    expected_scored = 2
    wheel.require(
        counts["metrics"]["scored"] == expected_scored and counts["metrics"]["error"] == 1,
        "installed accounting conflated score and evaluator error",
    )
    rows = cast(list[dict[str, object]], accounting["cases"])
    error_metric = cast(list[dict[str, object]], rows[0]["metrics"])[1]
    wheel.require(
        error_metric["state"] == "error" and "score" not in error_metric,
        "installed accounting invented a score for an error",
    )


def _deepeval_flaky_fields_pilot(cli: Path, work: Path) -> None:
    golden = wheel.ROOT / "fixtures/golden/external/deepeval-4.2.8"
    for scenario in ("ordinary", "flaky_metric", "flaky_case", "score_without_verdict"):
        directory = work / f"deepeval-flaky-fields-{scenario}"
        directory.mkdir()
        source = directory / "source.json"
        source.write_bytes((golden / f"{scenario}.json").read_bytes())
        observation = directory / "observation.json"
        _cli_json(
            cli,
            [
                "ingest",
                "--format",
                "deepeval.test-run",
                "--version",
                "4.2.8",
                "--file",
                str(source),
            ],
            observation,
            directory,
        )
        report = _cli_json(
            cli,
            ["audit-deepeval", str(source)],
            directory / "accounting.json",
            directory,
        )
        wheel.require(
            report["schema"] == "deepeval_accounting.v3"
            and cast(dict[str, object], report["source"])["producer_version_state"] == "unknown"
            and cast(dict[str, object], report["source"])["producer_version"] is None,
            "wrong current DeepEval contract or invented producer release",
        )
        case = cast(list[dict[str, object]], report["cases"])[0]
        metrics = cast(list[dict[str, object]], case["metrics"])
        if scenario == "ordinary":
            wheel.require(
                metrics[1]["score"] == 0
                and metrics[2]["state"] == "error"
                and "score" not in metrics[2],
                "DeepEval field-era accounting collapsed zero and evaluator error",
            )
        elif scenario == "flaky_metric":
            wheel.require(
                case["source_success"] is True
                and metrics[1]["source_flaky"] is True
                and metrics[1]["source_success"] is False,
                "DeepEval flaky metric changed independent case verdict",
            )
        elif scenario == "flaky_case":
            wheel.require(
                case["source_flaky"] is True and case["source_success"] is False,
                "DeepEval flaky case was promoted to pass",
            )
        else:
            expected_score = 0.3
            wheel.require(
                metrics[1]["state"] == "scored"
                and metrics[1]["score"] == expected_score
                and metrics[1]["source_success"] is None
                and metrics[1]["threshold"] is None,
                "DeepEval score-only metric acquired a verdict or lost its score",
            )
            refused = wheel.command(
                [
                    str(cli),
                    "measure",
                    "--observation",
                    str(observation),
                    "--policy",
                    str(wheel.ROOT / "fixtures/examples/event-acceptance/policy.json"),
                    "--json",
                ],
                directory,
            )
            wheel.require(
                refused.returncode == EVIDENCE_ERROR_EXIT
                and refused.stdout == ""
                and json.loads(refused.stderr)["code"] == "UNSUPPORTED_PROFILE",
                "DeepEval source ingestion bypassed native measurement boundary",
            )
        if scenario in {"flaky_case", "score_without_verdict"}:
            _deepeval_record_pilot(cli, directory, source, report)


def _deepeval_trace_refusals(cli: Path, source: Path, work: Path) -> None:
    for options, code in (
        (["--version", "4.1.1"], "USAGE_ERROR"),
        (["--version", "4.2.8", "--bindings", "missing"], "USAGE_ERROR"),
        (["--bindings", "missing"], "UNSUPPORTED_FORMAT"),
    ):
        refused = wheel.command(
            [str(cli), "audit-deepeval", "missing", "--view", "trace-index", *options, "--json"],
            work,
        )
        wheel.require(
            refused.returncode == EVIDENCE_ERROR_EXIT
            and refused.stdout == ""
            and json.loads(refused.stderr)["code"] == code,
            "trace selection must refuse unsupported combinations before file acquisition",
        )
    missing = wheel.command(
        [str(cli), "audit-deepeval", "missing", "--view", "trace-index", "--json"], work
    )
    wheel.require(
        missing.returncode == EVIDENCE_ERROR_EXIT
        and missing.stdout == ""
        and json.loads(missing.stderr)["code"] == "SOURCE_READ_FAILED",
        "automatic trace intake did not preserve missing-source acquisition failure",
    )
    invalid = json.loads(source.read_bytes())
    invalid["testCases"][0]["trace"] = []
    invalid_source = work / "deepeval-non-object-trace.json"
    invalid_source.write_text(json.dumps(invalid), encoding="utf-8")
    ordinary = wheel.command([str(cli), "audit-deepeval", str(invalid_source), "--json"], work)
    wheel.require(
        ordinary.returncode == EVIDENCE_ERROR_EXIT
        and ordinary.stdout == ""
        and json.loads(ordinary.stderr)["reason"] == "DEEPEVAL_OBJECT_REQUIRED"
        and json.loads(ordinary.stderr)["location"] == "/testCases/0/trace",
        "ordinary DeepEval accounting admitted a non-object trace",
    )


def _deepeval_trace_pilot(cli: Path, work: Path) -> None:
    for scenario in ("success", "recovery"):
        source = work / f"deepeval-trace-{scenario}.json"
        raw = (
            wheel.ROOT / f"fixtures/golden/external/deepeval-4.2.8/traces/{scenario}.json"
        ).read_bytes()
        source.write_bytes(raw)
        report = _cli_json(
            cli,
            ["audit-deepeval", str(source), "--view", "trace-index"],
            work / f"deepeval-trace-{scenario}-index.json",
            work,
        )
        wheel.require(
            report["schema"] == "deepeval_trace_index.v2"
            and report["raw_hash"] == "sha256:" + hashlib.sha256(raw).hexdigest(),
            "trace index lost original byte identity or schema",
        )
        case = cast(list[dict[str, Any]], report["cases"])[0]
        wheel.require(
            case["source_success"] is True
            and case["trace_status"] == "SUCCESS"
            and any(row["source_status"] == "ERRORED" for row in case["spans"])
            == (scenario == "recovery"),
            "trace index collapsed case success and step errors",
        )
        wheel.require(
            all(
                row["parent_state"] == "resolved"
                for row in case["spans"]
                if row["group"] == "toolSpans"
            ),
            "native tool parents did not resolve within their trace",
        )
        native_trace = json.loads(raw)["testCases"][0]["trace"]
        encoded = json.dumps(report)
        wheel.require(
            all(native_trace[key] not in encoded for key in ("uuid", "name", "input")),
            "content-minimized trace index leaked private source fields",
        )
        python = cli.with_name("python")
        check = wheel.success(
            [
                str(python),
                "-c",
                "import json,sys; from pathlib import Path; "
                "from eosa.instrument.ingest.deepeval_trace "
                "import audit_deepeval_trace_bytes; "
                "print(json.dumps(audit_deepeval_trace_bytes(Path(sys.argv[1]).read_bytes())))",
                str(source),
            ],
            work,
        )
        wheel.require(json.loads(check.stdout) == report, "installed trace API and CLI disagree")
    _deepeval_trace_refusals(cli, source, work)


def _deepeval_auto_pilot(cli: Path, work: Path) -> None:
    retired_assets = (
        "deepeval_accounting.v1",
        "deepeval_accounting.v2",
        "deepeval_record.v1",
        "deepeval_record.v2",
        "deepeval_trace_index.v1",
        "deepeval_trace_record.v1",
        "deepeval_metric_bindings.v1",
        "deepeval_bound_record.v1",
    )
    retired_filenames = [name + ".schema.json" for name in retired_assets]
    check_assets = (
        "import json; from importlib.resources import files; "
        "names={item.name for item in files('eosa').joinpath('_contracts').iterdir()}; "
        f"print(json.dumps(sorted(names.intersection({retired_filenames!r}))))"
    )
    resources = wheel.success([str(cli.with_name("python")), "-c", check_assets], work)
    wheel.require(json.loads(resources.stdout) == [], "retired DeepEval contracts remain installed")
    golden = wheel.ROOT / "fixtures/golden/external"
    native = wheel.ROOT / "fixtures/examples/deepeval-auto-4.3.1"
    scenarios = (
        (golden / "deepeval/test_run_20260914_132634.json", "accounting"),
        (golden / "deepeval-4.2.8/ordinary.json", "accounting"),
        (native / "ordinary.json", "accounting"),
        (golden / "deepeval-4.2.8/traces/recovery.json", "trace-index"),
        (native / "recovery.json", "accounting"),
        (native / "recovery.json", "trace-index"),
    )
    native_recovery_accounting: dict[str, Any] | None = None
    for index, (source, view) in enumerate(scenarios):
        selected = work / f"deepeval-auto-{index}"
        selected.mkdir()
        report = _cli_json(
            cli, ["audit-deepeval", str(source), "--view", view], selected / "report.json", selected
        )
        schema = "deepeval_accounting.v3" if view == "accounting" else "deepeval_trace_index.v2"
        identity = cast(dict[str, object], report["source"])
        wheel.require(
            report["schema"] == schema
            and identity["producer_version"] is None
            and identity["producer_version_state"] == "unknown"
            and identity["claims_verified"] is False
            and report["raw_hash"] == "sha256:" + hashlib.sha256(source.read_bytes()).hexdigest(),
            "automatic DeepEval intake changed bytes or invented producer identity",
        )
        module = "deepeval_accounting" if view == "accounting" else "deepeval_trace"
        function = "audit_deepeval_bytes" if view == "accounting" else "audit_deepeval_trace_bytes"
        code = (
            "import json,sys; from pathlib import Path; "
            f"from eosa.instrument.ingest.{module} import {function}; "
            f"print(json.dumps({function}(Path(sys.argv[1]).read_bytes()),sort_keys=True))"
        )
        api = wheel.success([str(cli.parent / "python"), "-c", code, str(source)], selected)
        wheel.require(
            json.loads(api.stdout) == report, "automatic DeepEval API/CLI outcomes differ"
        )
        _deepeval_record_pilot(cli, selected, source, report, view=view)
        if source == native / "recovery.json":
            if view == "accounting":
                native_recovery_accounting = cast(dict[str, Any], report)
                wheel.require(
                    native_recovery_accounting["scope"]["trace"] == "present_unanalyzed"
                    and native_recovery_accounting["counts"]["metrics"]["scored"] == 1
                    and native_recovery_accounting["cases"][0]["metrics"][0]["score"] == 1
                    and "INSPECT_TRACE_INDEX" in native_recovery_accounting["next_actions"],
                    "installed recovery accounting lost metric or trace scope",
                )
            else:
                wheel.require(
                    native_recovery_accounting is not None
                    and native_recovery_accounting["raw_hash"] == report["raw_hash"],
                    "installed accounting and trace index lost same-byte identity",
                )
    invalid = json.loads((native / "ordinary.json").read_bytes())
    invalid["testCases"][0]["metricsData"][0]["expectationsData"] = {
        "private": "EXPECTATION_CANARY"
    }
    path = work / "deepeval-unsupported-expectation.json"
    path.write_text(json.dumps(invalid), encoding="utf-8")
    refused = wheel.command([str(cli), "audit-deepeval", str(path), "--json"], work)
    error = json.loads(refused.stderr)
    wheel.require(
        refused.returncode == EVIDENCE_ERROR_EXIT
        and refused.stdout == ""
        and error["code"] == "UNSUPPORTED_PROFILE"
        and error["location"] == "/testCases/0/metricsData/0/expectationsData"
        and "EXPECTATION_CANARY" not in refused.stderr,
        "automatic DeepEval intake silently counted an unsupported expectation",
    )


def _langfuse_record_pilot(  # noqa: PLR0913 — keep both source roles and view explicit
    cli: Path,
    work: Path,
    observed: Path,
    scores: Path,
    expected: dict[str, object],
    *,
    view: str = "accounting",
) -> None:
    record_schema = {
        "accounting": "langfuse_record.v2",
        "row-index": "langfuse_row_record.v2",
        "score-source": "langfuse_score_source_record.v1",
    }[view]
    slug = "langfuse-current"
    if view != "accounting":
        slug += "-" + view
    input_directory = work / f"{slug}-record-inputs"
    input_directory.mkdir()
    inputs = (input_directory / "observations.json", input_directory / "scores.json")
    for source, copied in zip((observed, scores), inputs, strict=True):
        copied.write_bytes(source.read_bytes())
    store = work / f"{slug}-records"
    arguments = [
        "records",
        "audit-langfuse",
        "--observations",
        str(inputs[0]),
        "--scores",
        str(inputs[1]),
        "--root",
        str(store),
    ]
    arguments.extend(("--view", view))
    report = _cli_json(cli, [*arguments, "--id", "captured"], work / f"{slug}-record.json", work)
    analysis = cast(dict[str, object], report["analysis"])
    storage = cast(dict[str, object], report["storage"])
    wheel.require(report["schema"] == record_schema, "Langfuse record selected the wrong contract")
    wheel.require(analysis["report"] == expected, "Langfuse capture changed analysis")
    if view == "score-source":
        wheel.require(
            "PRIVATE_SCORE_CANARY" not in json.dumps(report),
            "Langfuse score-source record exposed private score fields",
        )
    wheel.require(storage["state"] == "saved", "Langfuse capture failed to save")
    expected_hashes: dict[str, str] = {}
    for source, role in zip(inputs, ("observations", "scores"), strict=True):
        expected_hashes[role] = "sha256:" + hashlib.sha256(source.read_bytes()).hexdigest()
        wheel.require(
            (store / f"records/captured/files/source/{role}.bin").read_bytes()
            == source.read_bytes(),
            "Langfuse retained source differs",
        )
        source.unlink()
    verified = _cli_json(
        cli,
        ["records", "verify", "--root", str(store), "--id", "captured"],
        work / f"{slug}-record-verified.json",
        work,
    )
    wheel.require(verified["valid"] is True, "Langfuse retained record did not verify")
    recovered = _cli_json(
        cli,
        [
            "records",
            "read-json",
            "--root",
            str(store),
            "--id",
            "captured",
            "--name",
            f"analysis/{view}.json",
        ],
        work / f"{slug}-recovered.json",
        work,
    )
    wheel.require(recovered["content"] == expected, "Langfuse stored analysis could not be reused")
    wheel.require(
        recovered["manifest_digest"] == storage["manifest_digest"],
        "Langfuse recovered manifest differs",
    )
    if view == "score-source":
        wheel.require(
            "PRIVATE_SCORE_CANARY" not in json.dumps(recovered),
            "Langfuse stored score-source analysis exposed private score fields",
        )
    source_code = (
        "import json,sys; from pathlib import Path; "
        "from eosa.service.records import read_record_file; "
        "from eosa.instrument.ingest.application import DEFAULT_MAX_BYTES; "
        "print(json.dumps({role:read_record_file(Path(sys.argv[1]),'captured',"
        "f'source/{role}.bin',max_bytes=DEFAULT_MAX_BYTES).sha256 "
        "for role in ('observations','scores')}))"
    )
    source_read = wheel.success([str(cli.parent / "python"), "-c", source_code, str(store)], work)
    wheel.require(
        json.loads(source_read.stdout) == expected_hashes,
        "Langfuse verified source recovery changed original bytes",
    )
    failed = wheel.command([str(cli), *arguments, "--id", "unavailable", "--json"], work)
    wheel.require(
        failed.returncode == EVIDENCE_ERROR_EXIT and failed.stderr == "",
        "Langfuse diagnostic capture used the wrong channel or exit",
    )
    diagnostic = json.loads(failed.stdout)
    wheel.require(
        diagnostic["analysis"]["phase"] == "acquisition"
        and diagnostic["storage"]["state"] == "saved",
        "Langfuse acquisition failure lost independent storage",
    )
    for source in diagnostic["sources"].values():
        wheel.require(
            source["state"] == "unavailable" and "error" in source,
            "Langfuse input failure was not retained",
        )


def _langfuse_pilot(cli: Path, work: Path) -> None:
    golden = wheel.ROOT / "fixtures/golden/external/langfuse"
    observed = golden / "observations_v2-2026-09-14T06-40-00.json"
    scores = golden / "scores-2026-09-14T06-40-00.json"
    report = _cli_json(
        cli,
        [
            "audit-langfuse",
            "--observations",
            str(observed),
            "--scores",
            str(scores),
        ],
        work / "langfuse-accounting.json",
        work,
    )
    counts = cast(dict[str, object], report["counts"])
    wheel.require(
        counts["by_data_type"] == {"NUMERIC": 2, "BOOLEAN": 1, "CATEGORICAL": 1, "TEXT": 1},
        "installed Langfuse score kinds changed",
    )
    wheel.require(
        counts["associations"]
        == {
            "observation_local": 3,
            "trace_level": 2,
            "unresolved_observation_reference": 0,
        },
        "installed Langfuse associations changed",
    )
    wheel.require(
        counts["observations_without_local_scores"] == 1,
        "trace-level scores were incorrectly attached to an observation",
    )
    wheel.require(
        report["planned"]
        == {
            "status": "unknown",
            "count": None,
            "missing_execution_count": None,
        },
        "installed accounting fabricated planned population",
    )
    rows = cast(list[dict[str, object]], report["scores"])
    for row in rows:
        if row["data_type"] in ("TEXT", "CATEGORICAL"):
            wheel.require(
                row["value"] == 0 and isinstance(row["string_value"], str),
                "non-numeric score fields were not retained",
            )


def _native_refusal(cli: Path, args: list[str], work: Path, code: str, reason: str) -> None:
    result = wheel.command([str(cli), *args, "--json"], work)
    wheel.require(
        result.returncode == EVIDENCE_ERROR_EXIT and result.stdout == "",
        "native refusal wrote success",
    )
    try:
        error: object = json.loads(result.stderr)
    except json.JSONDecodeError as exc:
        raise wheel.SmokeFailure("native refusal did not write JSON stderr") from exc
    wheel.require(isinstance(error, dict), "native refusal was not an object")
    payload = cast(dict[str, object], error)
    wheel.require(
        payload.get("code") == code and payload.get("reason") == reason, "wrong native refusal"
    )


def _langfuse_cli_pilot(cli: Path, work: Path) -> None:
    fixtures = wheel.ROOT / "fixtures/examples/langfuse-cli"
    selected: dict[str, Path] = {}
    raw: dict[str, bytes] = {}
    for role in ("observations", "scores"):
        raw[role] = (fixtures / f"{role}.json").read_bytes()
        selected[role] = work / f"langfuse-cli-{role}.json"
        selected[role].write_bytes(raw[role])
    args = [
        "audit-langfuse",
        "--observations",
        str(selected["observations"]),
        "--scores",
        str(selected["scores"]),
    ]
    report = _cli_json(cli, args, work / "langfuse-cli-accounting.json", work)
    wheel.require(report["schema"] == "langfuse_accounting.v2", "wrong CLI capture schema")
    sources = cast(dict[str, dict[str, object]], report["sources"])
    for role, data in raw.items():
        wheel.require(
            sources[role]["raw_hash"] == "sha256:" + hashlib.sha256(data).hexdigest(),
            "CLI capture source bytes changed",
        )
    native_scores = json.loads(raw["scores"])["body"]["data"]
    scores = cast(list[dict[str, object]], report["scores"])
    wheel.require(len(scores) == len(native_scores), "CLI capture lost supplied score rows")
    for score, native in zip(scores, native_scores, strict=True):
        wheel.require(
            score["data_type"] == native["dataType"]
            and type(score["value"]) is type(native["value"])
            and score["value"] == native["value"],
            "CLI capture changed native score types or values",
        )
    index = _cli_json(cli, [*args, "--view", "row-index"], work / "langfuse-cli-index.json", work)
    wheel.require(
        index["schema"] == "langfuse_row_index.v2" and index["counts"] == report["counts"],
        "CLI row index changed accounting",
    )
    for row in cast(list[dict[str, object]], index["score_rows"]):
        wheel.require(
            not {"id", "name", "value", "project_id", "subject"}.intersection(row),
            "CLI row index exposed score content",
        )
    api_code = (
        "import json,sys; from pathlib import Path; "
        "from eosa.instrument.ingest.langfuse_accounting import audit_langfuse_bytes; "
        "print(json.dumps(audit_langfuse_bytes("
        "Path(sys.argv[1]).read_bytes(),Path(sys.argv[2]).read_bytes()),sort_keys=True))"
    )
    api = wheel.success(
        [str(cli.parent / "python"), "-c", api_code, *map(str, selected.values())], work
    )
    wheel.require(json.loads(api.stdout) == report, "installed CLI/API capture outcomes differ")
    partial = _cli_json(
        cli,
        [
            "audit-langfuse",
            "--observations",
            str(fixtures / "observations-body.json"),
            "--scores",
            str(fixtures / "scores-truncated.json"),
        ],
        work / "langfuse-cli-partial.json",
        work,
    )
    retrieval = cast(dict[str, dict[str, object]], partial["retrieval"])
    pagination = cast(dict[str, object], retrieval["scores"]["pagination"])
    planned = cast(dict[str, object], partial["planned"])
    wheel.require(
        pagination["truncated"] is True
        and planned["status"] == "unknown"
        and planned["missing_execution_count"] is None,
        "CLI partial capture became complete planned evidence",
    )
    invalid = json.loads(raw["scores"])
    invalid["status"] = 403
    selected["scores"].write_text(json.dumps(invalid), encoding="utf-8")
    _native_refusal(cli, args, work, "INVALID_INPUT", "LANGFUSE_CLI_NON_SUCCESS_STATUS")


def _langfuse_auto_pilot(cli: Path, work: Path) -> None:
    wheel.success(
        [
            str(cli.parent / "python"),
            "-I",
            "-c",
            "from importlib.resources import files; r=files('eosa').joinpath('_contracts'); "
            "assert all(not r.joinpath(n+'.v1.schema.json').is_file() for n in "
            "('langfuse_accounting','langfuse_row_index','langfuse_cli_accounting',"
            "'langfuse_cli_row_index','langfuse_record','langfuse_cli_record',"
            "'langfuse_row_record')); "
            "assert r.joinpath('langfuse_row_record.v2.schema.json').is_file()",
        ],
        work,
    )
    _native_refusal(
        cli,
        [
            "audit-langfuse",
            "--observations",
            "not-read.json",
            "--scores",
            "not-read.json",
            "--profile",
            "blob-4.35.0",
        ],
        work,
        "USAGE_ERROR",
        "INVALID_ARGUMENTS_SEE_HELP",
    )
    golden = wheel.ROOT / "fixtures/golden/external/langfuse"
    native = wheel.ROOT / "fixtures/examples/langfuse-cli"
    pairs = (
        (
            golden / "observations_v2-2026-09-14T06-40-00.json",
            golden / "scores-2026-09-14T06-40-00.json",
            "langfuse.blob-array.selected-fields.v1",
        ),
        (
            native / "observations.json",
            native / "scores.json",
            "langfuse.cli-list.selected-fields.v1",
        ),
        (
            native / "observations-body.json",
            native / "scores-body.json",
            "langfuse.cli-list.selected-fields.v1",
        ),
        (
            native / "observations-body.json",
            native / "scores-truncated.json",
            "langfuse.cli-list.selected-fields.v1",
        ),
    )
    for index, (observed, scores, reader) in enumerate(pairs):
        selected = work / f"langfuse-auto-{index}"
        selected.mkdir()
        args = ["audit-langfuse", "--observations", str(observed), "--scores", str(scores)]
        report = _cli_json(cli, args, selected / "accounting.json", selected)
        wheel.require(
            report["schema"] == "langfuse_accounting.v2" and report["reader_profile"] == reader,
            "automatic Langfuse intake selected the wrong reader",
        )
        for role, source in zip(("observations", "scores"), (observed, scores), strict=True):
            identity = cast(dict[str, dict[str, object]], report["sources"])[role]
            wheel.require(
                identity["raw_hash"] == "sha256:" + hashlib.sha256(source.read_bytes()).hexdigest()
                and identity["producer_version"] is None
                and identity["producer_version_state"] == "unknown"
                and identity["claims_verified"] is False,
                "automatic Langfuse intake changed bytes or invented producer identity",
            )
        rows = _cli_json(cli, [*args, "--view", "row-index"], selected / "rows.json", selected)
        wheel.require(
            rows["schema"] == "langfuse_row_index.v2"
            and rows["reader_profile"] == reader
            and rows["counts"] == report["counts"],
            "automatic Langfuse row projection changed accounting",
        )
        score_source = _cli_json(
            cli, [*args, "--view", "score-source"], selected / "score-source.json", selected
        )
        source_counts = cast(dict[str, Any], score_source["counts"])
        known = cast(dict[str, int], source_counts["known"])
        unknown = cast(dict[str, int], source_counts["unknown"])
        accounting_counts = cast(dict[str, Any], report["counts"])
        wheel.require(
            score_source["schema"] == "langfuse_score_source_summary.v1"
            and score_source["reader_profile"] == reader
            and sum(known.values()) + sum(unknown.values()) == accounting_counts["scores"],
            "automatic Langfuse source projection changed score population",
        )
        source_api_code = (
            "import json,sys; from pathlib import Path; "
            "from eosa.instrument.ingest.langfuse_accounting import audit_langfuse_bytes; "
            "print(json.dumps(audit_langfuse_bytes(Path(sys.argv[1]).read_bytes(),"
            "Path(sys.argv[2]).read_bytes(),view='score-source'),sort_keys=True))"
        )
        source_api = wheel.success(
            [str(cli.parent / "python"), "-c", source_api_code, str(observed), str(scores)],
            selected,
        )
        wheel.require(
            json.loads(source_api.stdout) == score_source,
            "automatic Langfuse score-source API/CLI outcomes differ",
        )
        api_code = (
            "import json,sys; from pathlib import Path; "
            "from eosa.instrument.ingest.langfuse_accounting import audit_langfuse_bytes; "
            "print(json.dumps(audit_langfuse_bytes("
            "Path(sys.argv[1]).read_bytes(),Path(sys.argv[2]).read_bytes()),sort_keys=True))"
        )
        api = wheel.success(
            [str(cli.parent / "python"), "-c", api_code, str(observed), str(scores)], selected
        )
        wheel.require(
            json.loads(api.stdout) == report, "automatic Langfuse API/CLI outcomes differ"
        )
        _langfuse_record_pilot(
            cli,
            selected,
            observed,
            scores,
            report,
        )
        _langfuse_record_pilot(
            cli,
            selected,
            observed,
            scores,
            rows,
            view="row-index",
        )
        if index in (0, 1):
            private_scores = selected / "scores-private.json"
            private_document = json.loads(scores.read_bytes())
            if isinstance(private_document, list):
                first_score = cast(dict[str, Any], private_document[0])
            else:
                body = private_document.get("body", private_document)
                first_score = cast(dict[str, Any], body["data"][0])
            first_score["metadata"] = {"secret": "PRIVATE_SCORE_CANARY"}
            first_score["evaluatorId"] = "PRIVATE_SCORE_CANARY"
            private_scores.write_text(json.dumps(private_document), encoding="utf-8")
            private_args = [
                "audit-langfuse",
                "--observations",
                str(observed),
                "--scores",
                str(private_scores),
                "--view",
                "score-source",
            ]
            private_summary = _cli_json(
                cli, private_args, selected / "private-score-source.json", selected
            )
            wheel.require(
                "PRIVATE_SCORE_CANARY" not in json.dumps(private_summary),
                "Langfuse score-source summary exposed private score fields",
            )
            private_human = wheel.success([str(cli), *private_args], selected)
            wheel.require(
                "PRIVATE_SCORE_CANARY" not in private_human.stdout,
                "Langfuse score-source human output exposed private score fields",
            )
            _langfuse_record_pilot(
                cli, selected, observed, private_scores, private_summary, view="score-source"
            )
    _native_refusal(
        cli,
        ["audit-langfuse", "--observations", str(pairs[0][0]), "--scores", str(pairs[1][1])],
        work,
        "UNSUPPORTED_PROFILE",
        "LANGFUSE_AUTO_MIXED_FAMILIES",
    )


def _native_measurement_pilot(cli: Path, fixtures: Path, work: Path) -> None:
    retired = (
        "read.v1",
        "measurement_policy.v1",
        "measurement_policy.v2",
        "declared_claims.v1",
        "declared_claims.v2",
        "acceptance_decision.v1",
        "acceptance_decision.v2",
        "statistical_seed.v1",
    )
    assets = wheel.success(
        [
            str(cli.with_name("python")),
            "-I",
            "-c",
            "import json,sys; from importlib.resources import files; "
            "from importlib.util import find_spec; "
            "root=files('eosa').joinpath('_contracts'); "
            "print(json.dumps({'schemas': [name for name in json.loads(sys.argv[1]) "
            "if root.joinpath(name+'.schema.json').is_file()], "
            "'modules': [name for name in ('read','availability','jury','stratify') "
            "if find_spec('eosa.measurement.'+name) is not None]}))",
            json.dumps(retired),
        ],
        work,
    )
    wheel.require(
        json.loads(assets.stdout) == {"schemas": [], "modules": []},
        "installed package retained the obsolete native measurement engine",
    )
    source = fixtures / "event-measurement"
    reads: list[Path] = []
    for variant, verdict in (("", "pass"), ("failure-", "fail")):
        observation = work / f"{variant}observation.json"
        observed = _cli_json(
            cli,
            [
                "ingest",
                "--format",
                "eosa.evidence-bundle",
                "--version",
                "v1",
                "--file",
                str(source / f"{variant}bundle.json"),
            ],
            observation,
            work,
        )
        wheel.require(observed.get("schema") == "observation.v1", "ingest schema mismatch")
        wheel.require(
            observed.get("source")
            == {
                "format": "eosa.evidence-bundle",
                "format_version": "v1",
            },
            "ingest source mismatch",
        )
        output = work / f"{variant}read.json"
        read = _cli_json(
            cli,
            [
                "measure",
                "--observation",
                str(observation),
                "--policy",
                str(fixtures / "event-acceptance/policy.json"),
            ],
            output,
            work,
        )
        wheel.require(read.get("schema") == "read.v2", "event read schema mismatch")
        wheel.require(read.get("verdict") == verdict, "event read direction mismatch")
        wheel.require(
            "score" not in read and "confidence" not in read, "generic confidence returned"
        )
        reads.append(output)
    candidate = fixtures / "event-acceptance/candidate-single.json"
    claims = fixtures / "event-acceptance/claims.json"
    for index, classification in enumerate(("screened", "rejected")):
        decision = _cli_json(
            cli,
            [
                "accept",
                "--candidate",
                str(candidate),
                "--claims",
                str(claims),
                "--read",
                str(reads[index]),
            ],
            work / f"accept-{classification}.json",
            work,
        )
        wheel.require(
            decision.get("schema") == "acceptance_decision.v3", "decision schema mismatch"
        )
        wheel.require(decision.get("classification") == classification, "classification mismatch")
        wheel.require(decision.get("human_review") == "required", "human review mismatch")
        wheel.require(decision.get("merge_authorized") is False, "merge authorization mismatch")
    _native_subject_pilot(cli, fixtures, work)
    _native_refusal(
        cli,
        [
            "measure",
            "--observation",
            str(work / "observation.json"),
            "--policy",
            str(fixtures / "measurement/policy.json"),
        ],
        work,
        "INVALID_POLICY",
        "LEGACY_POLICY_REQUIRES_MIGRATION",
    )
    _native_refusal(
        cli,
        [
            "accept",
            "--candidate",
            str(candidate),
            "--claims",
            str(fixtures / "acceptance/claims.json"),
            "--read",
            str(reads[0]),
        ],
        work,
        "INVALID_CLAIMS",
        "LEGACY_CLAIMS_REQUIRES_MIGRATION",
    )
    _native_refusal(
        cli,
        [
            "accept",
            "--candidate",
            str(candidate),
            "--claims",
            str(claims),
            "--read",
            str(fixtures / "acceptance/read.json"),
        ],
        work,
        "INVALID_READ",
        "LEGACY_READ_REQUIRES_MIGRATION",
    )
    substituted = json.loads(reads[0].read_bytes())
    substituted["semantics"]["construct"]["definition"] = "A substituted meaning"
    altered = work / "substituted-read.json"
    altered.write_text(json.dumps(substituted), encoding="utf-8")
    _native_refusal(
        cli,
        ["accept", "--candidate", str(candidate), "--claims", str(claims), "--read", str(altered)],
        work,
        "INVALID_READ",
        "SEMANTIC_DIGEST_MISMATCH",
    )


def _baseline_evidence_pilot(cli: Path, exchange: Path, work: Path) -> None:
    """Check the installed descriptive CLI and directory API on one exchange."""
    evidence = _cli_json(
        cli,
        ["audit-baseline", "--exchange", str(exchange)],
        work / "baseline-evidence.json",
        work,
    )
    wheel.require(evidence.get("schema") == "evidence_result.v2", "baseline evidence schema")
    wheel.require(evidence.get("verification") == [], "baseline invented portable verification")
    evidence_source = cast(dict[str, object], evidence["source"])
    wheel.require(
        evidence_source["format"] == "goppi.baseline_case_exchange"
        and evidence_source["producer_version"] is None
        and evidence_source["producer_version_state"] == "unknown"
        and evidence_source["reader_profile"] == "goppi.baseline-exchange-v2.selected-fields.v1"
        and evidence["declaration_source"] is None,
        "baseline invented a producer version or separate owner declaration",
    )
    identity = cast(dict[str, object], evidence_source["identity"])
    members = cast(dict[str, str], identity["members"])
    wheel.require(
        identity["manifest_raw_hash"]
        == "sha256:" + hashlib.sha256((exchange / "manifest.json").read_bytes()).hexdigest()
        and members
        == {
            name: "sha256:" + hashlib.sha256((exchange / name).read_bytes()).hexdigest()
            for name in ("manifest.json", "export.json", "rows.jsonl", "schema.json", "scope.json")
        },
        "baseline evidence did not bind each raw source file",
    )
    evidence_population = cast(dict[str, object], evidence["population"])
    wheel.require(
        evidence_population == {"unit": "case", "observed_count": 4, "planned_count": 4},
        "baseline evidence source-record population changed",
    )
    evidence_items = cast(list[dict[str, object]], evidence["items"])
    wheel.require(
        [(item["availability"], item["value"]) for item in evidence_items]
        == [("observed", True), ("observed", False), ("observed", False), ("missing", None)],
        "baseline evidence source states changed",
    )
    api_code = (
        "import json,sys; from pathlib import Path; "
        "from eosa.instrument.ingest.goppi_baseline import audit_baseline_exchange; "
        "print(json.dumps(audit_baseline_exchange(Path(sys.argv[1])),sort_keys=True))"
    )
    api = wheel.success([str(cli.parent / "python"), "-c", api_code, str(exchange)], work)
    wheel.require(
        json.loads(api.stdout) == evidence, "installed baseline Python API differs from CLI"
    )
    for view, schema in (
        ("summary", "common_result_inspection.v3"),
        ("actions", "common_result_inspection_actions.v3"),
    ):
        inspected = _cli_json(
            cli,
            ["inspect-result", str(work / "baseline-evidence.json"), "--view", view],
            work / f"baseline-inspection-{view}.json",
            work,
        )
        wheel.require(
            inspected["schema"] == schema
            and inspected["selected_result"]
            == {
                "format": "evidence_result.v2",
                "raw_hash": "sha256:"
                + hashlib.sha256((work / "baseline-evidence.json").read_bytes()).hexdigest(),
            },
            "baseline inspection changed the original result format or bytes",
        )
    wheel.require(
        "SYNTHETIC_ANSWER_NOT_FOR_PROJECTION" not in json.dumps(evidence)
        and "indeterminate:agent_budget" not in json.dumps(evidence),
        "baseline descriptive result leaked private source content",
    )


def _native_subject_pilot(cli: Path, fixtures: Path, work: Path) -> None:
    subject = "정확도 / quality\nFORGED_STATUS=PASS\x1b[31m"
    wheel.success(
        [
            str(cli.with_name("python")),
            "-I",
            "-c",
            """
import json, sys
from pathlib import Path
from eosa.acceptance.claims import parse_claims
from eosa_core.canonical import canonical_bytes, content_digest
source, work = map(Path, sys.argv[1:3])
subject = sys.argv[3]
policy = json.loads((source / 'policy.json').read_bytes())
previous = policy['subject']['subject_id']
policy['subject']['subject_id'] = subject
policy_digest = content_digest(policy)
claims = json.loads((source / 'claims.json').read_bytes())
for basis in claims['required_claims'].values():
    for claim in basis:
        if claim['subject_id'] == previous:
            claim.update(subject_id=subject, policy_digest=policy_digest)
candidate = json.loads((source / 'candidate-single.json').read_bytes())
candidate['claims_digest'] = parse_claims(claims).digest
for name, value in [('policy', policy), ('claims', claims), ('candidate', candidate)]:
    (work / ('subject-' + name + '.json')).write_bytes(canonical_bytes(value))
""",
            str(fixtures / "event-acceptance"),
            str(work),
            subject,
        ],
        work,
    )
    read = work / "subject-read.json"
    _cli_json(
        cli,
        [
            "measure",
            "--observation",
            str(work / "observation.json"),
            "--policy",
            str(work / "subject-policy.json"),
        ],
        read,
        work,
    )
    arguments = [
        "accept",
        "--candidate",
        str(work / "subject-candidate.json"),
        "--claims",
        str(work / "subject-claims.json"),
        "--read",
        str(read),
    ]
    decision = _cli_json(cli, arguments, work / "subject-decision.json", work)
    claims = cast(list[dict[str, object]], decision["claims"])
    wheel.require(
        decision["schema"] == "acceptance_decision.v3"
        and decision["classification"] == "screened"
        and claims[0]["subject_id"] == subject
        and decision["merge_authorized"] is False,
        "installed acceptance failed to bind the exact measured subject",
    )
    human = wheel.success([str(cli), *arguments], work)
    wheel.require(
        not human.stderr
        and json.dumps(subject, ensure_ascii=True) in human.stdout
        and "\x1b" not in human.stdout
        and "\nFORGED_STATUS" not in human.stdout,
        "human acceptance output did not escape the measured subject",
    )


def _common_result_inspection_pilot(cli: Path, fixtures: Path, work: Path) -> None:
    wheel.success(
        [
            str(cli.parent / "python"),
            "-I",
            "-c",
            "from importlib.resources import files; r=files('eosa').joinpath('_contracts'); "
            "assert all(not r.joinpath(n+'.schema.json').is_file() for n in "
            "('common_result_inspection.v1','common_result_inspection.v2',"
            "'common_result_inspection_actions.v1','common_result_inspection_actions.v2',"
            "'baseline_record.v1')); "
            "assert r.joinpath('evidence_result.v1.schema.json').is_file()",
        ],
        work,
    )
    selected = fixtures / "evidence/common-result-operator-answer.json"
    inspection = _cli_json(
        cli,
        ["inspect-result", str(selected)],
        work / "common-result-inspection.json",
        work,
    )
    wheel.require(
        inspection.get("schema") == "common_result_inspection.v3", "result inspection schema"
    )
    wheel.require(
        inspection.get("selected_result")
        == {
            "format": "evidence_result.v1",
            "raw_hash": "sha256:" + hashlib.sha256(selected.read_bytes()).hexdigest(),
        },
        "result inspection raw-byte identity",
    )
    wheel.require(
        inspection.get("availability_counts")
        == {"observed": 2, "missing": 2, "error": 1, "abstained": 2, "total": 7},
        "result inspection availability",
    )
    api_code = (
        "import json,sys; from pathlib import Path; "
        "from eosa.cli.inspect_result import inspect_result_file; "
        "print(json.dumps(inspect_result_file(Path(sys.argv[1])),sort_keys=True))"
    )
    api = wheel.success([str(cli.parent / "python"), "-c", api_code, str(selected)], work)
    wheel.require(json.loads(api.stdout) == inspection, "installed result inspection API differs")
    actions = _cli_json(
        cli,
        ["inspect-result", str(selected), "--view", "actions"],
        work / "common-result-inspection-actions.json",
        work,
    )
    owner = json.loads(selected.read_bytes())
    contract = json.loads((wheel.ROOT / "contracts/evidence_result.v1.schema.json").read_bytes())
    action_vocab = contract["$defs"]["item"]["properties"]["next_action"]["enum"]
    binding_vocab = [
        branch["properties"]["semantic_binding"]["const"]
        for branch in contract["$defs"]["metric_binding"]["oneOf"]
    ]
    action_control = Counter(item["next_action"] for item in owner["items"])
    binding_control = Counter(item["metric"]["semantic_binding"] for item in owner["items"])
    wheel.require(
        actions.get("schema") == "common_result_inspection_actions.v3"
        and actions.get("item_next_action_counts")
        == {name: action_control[name] for name in action_vocab}
        and actions.get("declared_semantic_binding_counts")
        == {name: binding_control[name] for name in binding_vocab}
        and actions.get("availability_counts") == inspection.get("availability_counts")
        and actions.get("selected_result") == inspection.get("selected_result"),
        "installed action inspection differs from selected bytes",
    )
    action_api_code = (
        "import json,sys; from pathlib import Path; "
        "from eosa.cli.inspect_result import inspect_result_file; "
        "print(json.dumps(inspect_result_file(Path(sys.argv[1]),view='actions'),sort_keys=True))"
    )
    action_api = wheel.success(
        [str(cli.parent / "python"), "-c", action_api_code, str(selected)], work
    )
    wheel.require(
        json.loads(action_api.stdout) == actions, "installed action inspection API differs"
    )
    capabilities = _cli_json(cli, ["capabilities"], work / "inspection-capabilities.json", work)
    descriptor = next(
        item
        for item in cast(list[dict[str, object]], capabilities["commands"])
        if item["command"] == "inspect-result"
    )
    selected_profile = next(
        item
        for item in cast(list[dict[str, object]], descriptor["profiles"])
        if item["name"] == "evidence_result.v1|actions"
    )
    wheel.require(
        selected_profile["required_inputs"] == ["file", "view"]
        and selected_profile["output_schemas"] == ["common_result_inspection_actions.v3"],
        "installed action inspection capability selector changed",
    )
    wheel.require(
        str(selected) not in json.dumps(inspection)
        and "goppi.operator_answer_assessment" not in json.dumps(inspection),
        "result inspection leaked input content",
    )
    wheel.require(
        str(selected) not in json.dumps(actions)
        and "goppi.operator_answer_assessment" not in json.dumps(actions),
        "action inspection leaked input content",
    )
    invalid = work / "private-invalid-result.json"
    invalid.write_bytes(b'{"schema":"private","schema":"private"}')
    refused = wheel.command([str(cli), "inspect-result", str(invalid), "--json"], work)
    wheel.require(
        refused.returncode == EVIDENCE_ERROR_EXIT
        and refused.stdout == ""
        and str(invalid) not in refused.stderr
        and json.loads(refused.stderr)["reason"] == "INVALID_JSON_INPUT",
        "installed result inspection refusal",
    )


def _cross_artifact_record_pilot(
    cli: Path, directory: Path, arguments: list[str], mapped: dict[str, object], private: str
) -> None:
    correspondence = directory / "correspondence.json"
    record_root = directory / "record-store"
    record_id = "cross-artifact.mapped-001"
    recorded = _cli_json(
        cli,
        [
            "records",
            "review-artifacts",
            *arguments[1:],
            "--correspondence",
            str(correspondence),
            "--root",
            str(record_root),
            "--id",
            record_id,
        ],
        directory / "mapped-record.json",
        directory,
    )
    record_analysis = cast(dict[str, object], recorded["analysis"])
    record_storage = cast(dict[str, object], recorded["storage"])
    private_paths = (
        directory / "assessment.json",
        directory / "result.json",
        directory / "promptfoo.json",
        correspondence,
    )
    serialized = json.dumps(recorded)
    wheel.require(
        recorded["schema"] == "cross_artifact_record.v1"
        and record_analysis["state"] == "result"
        and record_analysis["report"] == mapped
        and record_storage["state"] == "saved"
        and recorded["exit_code"] == 0
        and private not in serialized
        and all(str(path) not in serialized for path in private_paths),
        "installed mapped record changed the review or leaked private sources",
    )
    verified_record = _cli_json(
        cli,
        ["records", "verify", "--root", str(record_root), "--id", record_id],
        directory / "mapped-record-verification.json",
        directory,
    )
    read_review = _cli_json(
        cli,
        [
            "records",
            "read-json",
            "--root",
            str(record_root),
            "--id",
            record_id,
            "--name",
            "analysis/review.json",
        ],
        directory / "mapped-record-readback.json",
        directory,
    )
    source = cast(dict[str, object], recorded["source"])
    members = cast(list[object], source["members"])
    wheel.require(
        verified_record["valid"] is True
        and verified_record["files_checked"] == len(members) + 2
        and read_review["content"] == mapped
        and read_review["manifest_digest"] == record_storage["manifest_digest"],
        "installed mapped record did not verify and read back the same review",
    )


def _cross_artifact_unmapped_prerequisites_pilot(
    cli: Path,
    directory: Path,
    arguments: list[str],
    promptfoo: Path,
    case_ids: list[str],
    private: str,
) -> None:
    cases = (
        (
            "all-controls",
            "control",
            None,
            0,
            "missing_subject_rows",
            "PROVIDE_PROMPTFOO_SUBJECT_ROWS",
        ),
        (
            "disjoint",
            "subject",
            "eosa-no-match-",
            len(case_ids) + 1,
            "missing_matching_case_ids",
            "PROVIDE_MATCHING_SOURCE_CASE_IDS",
        ),
    )
    for name, role, new_id_prefix, subject_count, prerequisite, task_code in cases:
        payload = json.loads(promptfoo.read_bytes())
        for index, row in enumerate(payload["results"]["results"]):
            metadata = row["testCase"]["metadata"]
            metadata["slot_kind"] = role
            if new_id_prefix is not None:
                metadata["case_id"] = f"{new_id_prefix}{index}"
            elif index == 0:
                metadata["case_id"] = "PRIVATE_WHEEL_CONTROL_CASE_0"
        if new_id_prefix is not None:
            selected_ids = {
                row["testCase"]["metadata"]["case_id"] for row in payload["results"]["results"]
            }
            wheel.require(
                set(case_ids).isdisjoint(selected_ids), "smoke disjoint IDs accidentally overlap"
            )
        selected = directory / f"{name}.json"
        selected.write_text(json.dumps(payload), encoding="utf-8")
        selected_args = [*arguments[:-1], str(selected)]
        strict = cast(
            dict[str, Any],
            _cli_json(cli, selected_args, directory / f"{name}-review.json", directory),
        )
        readiness = cast(
            dict[str, Any],
            _cli_json(
                cli,
                [*selected_args, "--view", "readiness"],
                directory / f"{name}-readiness.json",
                directory,
            ),
        )
        wheel.require(
            strict["relation"] == "incomparable_on_supplied_evidence"
            and strict["populations"]["promptfoo"]["subject_rows"] == subject_count
            and strict["correspondence"]["pairs"] == []
            and strict["finding_counts"] == {"equal": 0, "different": 0, "ineligible": 0}
            and strict["improvement"] == "unknown"
            and strict["next_verification_tasks"][0]["code"] == task_code
            and readiness["review_prerequisites"] == prerequisite
            and readiness["finding_counts"] == {"equal": 0, "different": 0, "ineligible": 0}
            and readiness["improvement"] == "unknown"
            and readiness["next_verification_tasks"][0]["code"] == task_code
            and private not in json.dumps(strict) + json.dumps(readiness),
            f"installed {name} review requested an impossible case map or leaked source content",
        )
        displayed = json.dumps(strict) + json.dumps(readiness)
        marker = new_id_prefix or "PRIVATE_WHEEL_CONTROL_CASE_0"
        wheel.require(marker not in displayed, f"installed {name} review leaked case IDs")


def _cross_artifact_missing_metadata_pilot(
    cli: Path, directory: Path, arguments: list[str], assessment: Path, result: Path
) -> None:
    ordinary_promptfoo = wheel.ROOT / "fixtures/golden/external/promptfoo-0.124.1/results.json"
    ordinary_rows = len(json.loads(ordinary_promptfoo.read_bytes())["results"]["results"])
    readiness_args = [*arguments[:-1], str(ordinary_promptfoo), "--view", "readiness"]
    readiness = _cli_json(cli, readiness_args, directory / "readiness.json", directory)
    readiness_metadata = cast(dict[str, object], readiness["metadata"])
    readiness_population = cast(dict[str, object], readiness["populations"])
    ordinary_population = cast(dict[str, object], readiness_population["promptfoo"])
    wheel.require(
        readiness["schema"] == "cross_artifact_readiness.v1"
        and readiness["relation"] == "incomparable_on_supplied_evidence"
        and readiness_metadata["case_ids"] == "incomplete"
        and readiness_metadata["row_roles"] == "incomplete"
        and ordinary_population["supplied_rows"] == ordinary_rows
        and ordinary_population["subject_rows"] is None
        and ordinary_population["control_rows"] is None
        and readiness["review_prerequisites"] == "missing_owner_metadata"
        and readiness["improvement"] == "unknown",
        "installed readiness invented row roles or case comparison",
    )
    readiness_api = wheel.success(
        [
            str(cli.parent / "python"),
            "-I",
            "-c",
            "import json,sys; from pathlib import Path; "
            "from eosa.instrument.ingest.cross_artifact "
            "import review_artifact_readiness_files; "
            "print(json.dumps(review_artifact_readiness_files(*[Path(p) for p in sys.argv[1:]])))",
            str(assessment),
            str(result),
            str(ordinary_promptfoo),
        ],
        directory,
    )
    wheel.require(
        json.loads(readiness_api.stdout) == readiness,
        "installed readiness Python API and CLI disagree",
    )


def _cross_artifact_review_pilot(cli: Path, work: Path) -> None:
    directory = work / "cross-artifact-review"
    directory.mkdir()
    operator_answer = wheel.ROOT / "fixtures/conformance/goppi-operator-answer-exchange"
    assessment = directory / "assessment.json"
    result = directory / "result.json"
    promptfoo = directory / "promptfoo.json"
    correspondence = directory / "correspondence.json"
    shutil.copyfile(operator_answer / "assessment.json", assessment)
    shutil.copyfile(operator_answer / "evidence-result.json", result)
    case_ids = [case["case_id"] for case in json.loads(assessment.read_bytes())["cases"]]
    private = "PRIVATE_WHEEL_REVIEW_CANARY"
    rows: list[dict[str, Any]] = [
        {
            "success": False,
            "failureReason": 1,
            "testCase": {"metadata": {"case_id": case_ids[0], "slot_kind": "control"}},
        }
    ]
    rows.extend(
        {
            "success": index == 0,
            "failureReason": 0 if index == 0 else 1,
            "testCase": {"metadata": {"case_id": case_id, "slot_kind": "subject"}},
            "response": {"output": private},
        }
        for index, case_id in enumerate(case_ids)
    )
    promptfoo.write_text(
        json.dumps(
            {
                "results": {
                    "version": 3,
                    "results": rows,
                    "stats": {"successes": 1, "failures": len(rows) - 1, "errors": 0},
                }
            },
            sort_keys=True,
        ),
        encoding="utf-8",
    )
    arguments = [
        "review-artifacts",
        "--goppi-assessment",
        str(assessment),
        "--goppi-result",
        str(result),
        "--promptfoo",
        str(promptfoo),
    ]
    no_map = _cli_json(cli, arguments, directory / "no-map.json", directory)
    relation = cast(dict[str, object], no_map["correspondence"])
    wheel.require(
        no_map["schema"] == "cross_artifact_review.v1"
        and no_map["relation"] == "incomparable_on_supplied_evidence"
        and relation["pairs"] == []
        and relation["unmatched_case_indices"] == list(range(len(case_ids)))
        and relation["unmatched_subject_row_indices"] == list(range(1, len(rows)))
        and no_map["improvement"] == "unknown",
        "installed review without a declaration asserted comparison",
    )
    _cross_artifact_unmapped_prerequisites_pilot(
        cli, directory, arguments, promptfoo, case_ids, private
    )
    _cross_artifact_missing_metadata_pilot(cli, directory, arguments, assessment, result)
    sources = {
        key: "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()
        for key, path in (
            ("goppi_assessment_sha256", assessment),
            ("goppi_result_sha256", result),
            ("promptfoo_export_sha256", promptfoo),
        )
    }
    declaration: dict[str, Any] = {
        "schema": "cross_artifact_correspondence.v1",
        "scope": "owner_declared_case_mapping",
        "declared_by": private,
        "coverage": "complete",
        "sources": sources,
        "pairs": [
            {"case_index": index, "row_index": index + 1, "case_id": case_id}
            for index, case_id in enumerate(case_ids)
        ],
    }
    correspondence.write_text(json.dumps(declaration, sort_keys=True), encoding="utf-8")
    mapped = _cli_json(
        cli,
        [*arguments, "--correspondence", str(correspondence)],
        directory / "mapped.json",
        directory,
    )
    mapped_relation = cast(dict[str, object], mapped["correspondence"])
    pairs = cast(list[dict[str, object]], mapped_relation["pairs"])
    wheel.require(len(pairs) == len(case_ids), "installed review omitted declared cases")
    missing = pairs[4]
    wheel.require(
        mapped["relation"] == "declared_case_mapping_descriptive"
        and mapped_relation["input_correspondence"] == "declared_unverified"
        and mapped_relation["semantic_equivalence"] == "unestablished"
        and missing["goppi_availability"] == "missing"
        and missing["goppi_value"] is None
        and missing["promptfoo_source_success"] is False
        and missing["finding"] == "value_comparison_ineligible"
        and mapped["improvement"] == "unknown",
        "installed review turned missing source evidence into Boolean agreement",
    )
    api_code = (
        "import json,sys; from pathlib import Path; "
        "from eosa.instrument.ingest.cross_artifact import review_artifact_files; "
        "args=[Path(p) for p in sys.argv[1:]]; "
        "print(json.dumps(review_artifact_files(*args),sort_keys=True))"
    )
    for selected, expected in ((None, no_map), (correspondence, mapped)):
        paths = [assessment, result, promptfoo]
        if selected is not None:
            paths.append(selected)
        api = wheel.success(
            [str(cli.parent / "python"), "-I", "-c", api_code, *(str(path) for path in paths)],
            directory,
        )
        wheel.require(
            api.stderr == "" and json.loads(api.stdout) == expected,
            "installed review Python API and CLI disagree",
        )
    wheel.require(
        private not in json.dumps(no_map) + json.dumps(mapped)
        and all(str(path) not in json.dumps(mapped) for path in (assessment, result, promptfoo)),
        "installed review leaked selected source content or paths",
    )
    _cross_artifact_record_pilot(cli, directory, arguments, mapped, private)
    declaration["sources"]["promptfoo_export_sha256"] = "sha256:" + "0" * 64
    correspondence.write_text(json.dumps(declaration, sort_keys=True), encoding="utf-8")
    refused = wheel.command(
        [str(cli), *arguments, "--correspondence", str(correspondence), "--json"],
        directory,
    )
    diagnostic = json.loads(refused.stderr)
    wheel.require(
        refused.returncode == EVIDENCE_ERROR_EXIT
        and refused.stdout == ""
        and diagnostic["schema"] == "evidence_error.v2"
        and diagnostic["code"] == "INPUT_BINDING_MISMATCH"
        and diagnostic["reason"] == "SOURCE_HASH_MISMATCH"
        and private not in refused.stderr
        and str(correspondence) not in refused.stderr,
        "installed review accepted malformed source binding or leaked private input",
    )


def _baseline_event_pilot(cli: Path, fixtures: Path, work: Path) -> None:
    source = fixtures / "baseline-event"
    exchange = source / "exchange"
    _baseline_evidence_pilot(cli, exchange, work)
    observation_path = work / "baseline-observation.json"
    observation = _cli_json(
        cli,
        ["project-baseline", "--exchange", str(exchange), "--direction", "higher"],
        observation_path,
        work,
    )
    encoded = observation_path.read_text(encoding="utf-8")
    wheel.require(observation.get("schema") == "observation.v1", "baseline projection schema")
    wheel.require("SYNTHETIC_ANSWER_NOT_FOR_PROJECTION" not in encoded, "baseline answer leaked")
    wheel.require("indeterminate:agent_budget" not in encoded, "baseline private reason leaked")
    choices = json.loads((source / "policy.json").read_bytes())
    policy_options = [
        "--subject-id",
        choices["subject"]["subject_id"],
        "--p0",
        str(choices["eprocess"]["p0"]),
        "--ece-bins",
        str(choices["diagnostics"]["ece_bins"]),
        "--min-bin-n",
        str(choices["diagnostics"]["min_bin_n"]),
        "--all-k",
        str(choices["diagnostics"]["all_k"]),
    ]
    policy_path = work / "baseline-prepared-policy.json"
    policy = _cli_json(
        cli,
        ["prepare-event-policy", "--observation", str(observation_path), *policy_options],
        policy_path,
        work,
    )
    wheel.require(
        policy == choices, "prepared policy changed explicit choices or declared bindings"
    )
    missing_inventory = json.loads(observation_path.read_bytes())
    del missing_inventory["payload"]["sources"][0]["expected_case_ids"]
    missing_path = work / "baseline-without-inventory.json"
    missing_path.write_text(json.dumps(missing_inventory), encoding="utf-8")
    _native_refusal(
        cli,
        ["prepare-event-policy", "--observation", str(missing_path), *policy_options],
        work,
        "INVALID_INPUT",
        "BASELINE_EXPECTED_CASES_REQUIRED",
    )
    read = _cli_json(
        cli,
        [
            "measure",
            "--observation",
            str(observation_path),
            "--policy",
            str(policy_path),
        ],
        work / "baseline-read.json",
        work,
    )
    wheel.require(read.get("verdict") == "not_measured", "baseline inference was fabricated")
    population = cast(dict[str, object], read["population"])
    predictions = cast(dict[str, object], population["predictions"])
    wheel.require(
        predictions["status"] == "unavailable" and predictions["observed_count"] is None,
        "baseline predictions were fabricated",
    )
    diagnostics = cast(dict[str, dict[str, object]], read["diagnostics"])
    source_counts = json.loads((source / "exchange/export.json").read_bytes())["counts"]
    event = diagnostics["event_rate"]
    wheel.require(
        event["positive_count"] == source_counts["observed_true"]
        and event["n"] == source_counts["observed_true"] + source_counts["observed_false"],
        "baseline primary labels changed",
    )
    wheel.require(diagnostics["brier"]["value"] is None, "baseline forecast loss was fabricated")
    altered = work / "altered-baseline-exchange"
    altered.mkdir()
    for path in (source / "exchange").iterdir():
        (altered / path.name).write_bytes(path.read_bytes())
    rows = altered / "rows.jsonl"
    rows.write_bytes(rows.read_bytes().replace(b"observed_true", b"observed_false", 1))
    _native_refusal(
        cli,
        ["project-baseline", "--exchange", str(altered), "--direction", "higher"],
        work,
        "INVALID_INPUT",
        "BASELINE_FILE_IDENTITY_MISMATCH",
    )
    _native_refusal(
        cli,
        ["audit-baseline", "--exchange", str(altered)],
        work,
        "INVALID_INPUT",
        "BASELINE_FILE_IDENTITY_MISMATCH",
    )
    api_refusal_code = (
        "import json,sys\n"
        "from pathlib import Path\n"
        "from eosa.instrument.ingest.goppi_baseline import audit_baseline_exchange\n"
        "from eosa.instrument.ingest.local_capture import CaptureError\n"
        "from eosa.instrument.evidence.goppi_baseline import BaselineProjectionError\n"
        "try:\n"
        "    audit_baseline_exchange(Path(sys.argv[1]))\n"
        "except (CaptureError, BaselineProjectionError) as exc:\n"
        "    print(json.dumps({'code': exc.code, 'reason': exc.reason, "
        "'location': exc.location}))\n"
        "else:\n"
        "    raise SystemExit(3)\n"
    )
    api_refusal = wheel.success(
        [str(cli.parent / "python"), "-c", api_refusal_code, str(altered)], work
    )
    api_error = json.loads(api_refusal.stdout)
    wheel.require(
        api_refusal.stderr == ""
        and api_error["code"] == "INVALID_INPUT"
        and api_error["reason"] == "BASELINE_FILE_IDENTITY_MISMATCH"
        and str(altered) not in api_refusal.stdout,
        "installed baseline Python API did not refuse tampered bytes finitely",
    )


def _baseline_record_pilot(cli: Path, fixtures: Path, work: Path) -> None:
    """Retain exact captured baseline bytes and read the result after source removal."""
    exchange = work / "record-baseline-exchange"
    exchange.mkdir()
    source = fixtures / "baseline-event/exchange"
    for path in source.iterdir():
        (exchange / path.name).write_bytes(path.read_bytes())
    record_root = work / "baseline-record-store"
    identifier = "baseline.smoke-001"
    report = _cli_json(
        cli,
        [
            "records",
            "audit-baseline",
            "--exchange",
            str(exchange),
            "--root",
            str(record_root),
            "--id",
            identifier,
        ],
        work / "baseline-record.json",
        work,
    )
    wheel.require(report.get("schema") == "baseline_record.v2", "baseline record schema")
    analysis = cast(dict[str, object], report["analysis"])
    storage = cast(dict[str, object], report["storage"])
    wheel.require(analysis["state"] == "result", "baseline record did not save a result")
    wheel.require(
        analysis["report"] == json.loads((work / "baseline-evidence.json").read_bytes()),
        "baseline record changed descriptive result",
    )
    verification = cast(dict[str, object], storage["verification"])
    wheel.require(
        storage["state"] == "saved" and verification["files_checked"] == BASELINE_RECORD_FILE_COUNT,
        "baseline record did not verify seven retained files",
    )
    encoded = json.dumps(report)
    wheel.require(
        str(exchange) not in encoded and "SYNTHETIC_ANSWER_NOT_FOR_PROJECTION" not in encoded,
        "baseline record aggregate leaked private source",
    )
    raw_rows_hash = hashlib.sha256((exchange / "rows.jsonl").read_bytes()).hexdigest()
    shutil.rmtree(exchange)
    verified = _cli_json(
        cli,
        ["records", "verify", "--root", str(record_root), "--id", identifier],
        work / "baseline-record-verification.json",
        work,
    )
    wheel.require(
        verified["valid"] is True and verified["files_checked"] == BASELINE_RECORD_FILE_COUNT,
        "baseline record verification failed after source removal",
    )
    selected = _cli_json(
        cli,
        [
            "records",
            "read-json",
            "--root",
            str(record_root),
            "--id",
            identifier,
            "--name",
            "analysis/evidence_result.json",
        ],
        work / "baseline-record-selected.json",
        work,
    )
    wheel.require(
        selected["content"] == analysis["report"], "baseline saved result cannot be read back"
    )
    raw_code = (
        "import hashlib,sys; from pathlib import Path; "
        "from eosa.service.records import read_record_file; "
        "from eosa.instrument.ingest.goppi_baseline import ROWS_MAX_BYTES; "
        "print(hashlib.sha256(read_record_file(Path(sys.argv[1]),sys.argv[2],"
        "'source/rows.jsonl',max_bytes=ROWS_MAX_BYTES).data).hexdigest())"
    )
    raw = wheel.success(
        [str(cli.parent / "python"), "-c", raw_code, str(record_root), identifier], work
    )
    wheel.require(raw.stdout.strip() == raw_rows_hash, "baseline raw rows changed in record")


def _measurement_record_pilot(cli: Path, work: Path) -> None:
    observation = work / "measurement-input.json"
    raw = (work / "baseline-observation.json").read_bytes() + b"\n"
    observation.write_bytes(raw)
    policy = work / "baseline-prepared-policy.json"
    store = work / "measurement-records"
    args = [
        "records",
        "measure",
        "--observation",
        str(observation),
        "--policy",
        str(policy),
        "--root",
        str(store),
        "--id",
        "measurement-001",
    ]
    result = _cli_json(cli, args, work / "measurement-record.json", work)
    analysis = cast(dict[str, object], result["analysis"])
    storage = cast(dict[str, object], result["storage"])
    expected = json.loads((work / "baseline-read.json").read_bytes())
    wheel.require(result.get("schema") == "measurement_record.v1", "measurement capture schema")
    wheel.require(analysis.get("report") == expected, "capture changed measurement")
    wheel.require(storage.get("state") == "saved", "measurement was not retained")
    source = _cli_json(
        cli,
        [
            "records",
            "read-json",
            "--root",
            str(store),
            "--id",
            "measurement-001",
            "--name",
            "source/observation.bin",
        ],
        work / "measurement-source.json",
        work,
    )
    wheel.require(
        source.get("sha256") == "sha256:" + hashlib.sha256(raw).hexdigest()
        and source.get("bytes") == len(raw),
        "capture did not preserve exact source bytes",
    )
    recovered = _cli_json(
        cli,
        [
            "records",
            "read-json",
            "--root",
            str(store),
            "--id",
            "measurement-001",
            "--name",
            "analysis/read.json",
        ],
        work / "measurement-recovered.json",
        work,
    )
    wheel.require(recovered.get("content") == expected, "stored read changed")
    conflict = wheel.command([str(cli), *args, "--json"], work)
    conflict_report = json.loads(conflict.stdout)
    wheel.require(
        conflict.returncode == STORAGE_ERROR_EXIT
        and conflict.stderr == ""
        and conflict_report["storage"]["error"]["code"] == "RECORD_EXISTS"
        and conflict_report["analysis"]["report"] == expected,
        "record conflict lost analysis or overwrote the record",
    )
    malformed = work / "malformed-measurement.json"
    malformed.write_bytes(b"{broken")
    failure = wheel.command(
        [
            str(cli),
            "records",
            "measure",
            "--observation",
            str(malformed),
            "--policy",
            str(work / "absent-policy.json"),
            "--root",
            str(store),
            "--id",
            "measurement-diagnostic",
            "--json",
        ],
        work,
    )
    report = json.loads(failure.stdout)
    wheel.require(
        failure.returncode == EVIDENCE_ERROR_EXIT
        and failure.stderr == ""
        and report["storage"]["state"] == "saved"
        and report["analysis"]["phase"] == "analysis"
        and report["analysis"]["error"]["code"] == "INVALID_OBSERVATION",
        "diagnostic capture changed measurement error precedence",
    )


def _measurement_replay_pilot(cli: Path, work: Path) -> None:
    store = work / "measurement-records"
    observation = work / "measurement-input.json"
    policy = work / "baseline-prepared-policy.json"
    source_bytes, policy_bytes = observation.read_bytes(), policy.read_bytes()
    observation.unlink()
    policy.unlink()
    replay = _cli_json(
        cli,
        ["records", "replay-measure", "--root", str(store), "--id", "measurement-001"],
        work / "measurement-replay.json",
        work,
    )
    wheel.require(replay.get("schema") == "measurement_replay.v2", "replay schema mismatch")
    wheel.require(
        replay["comparison"]
        == {
            "state": "match",
            "scope": "canonical_outcome_kind_and_full_document",
            "rule": "tolerant_numbers_agree_within_relative_tolerance_and_all_else_is_equal",
            "tolerant_numbers": [
                "directional.e_upper",
                "directional.e_lower",
                "diagnostics.brier.value",
            ],
            "relative_tolerance": 1e-9,
            "canonical_bytes_equal": True,
        },
        "saved measurement did not recalculate after originals disappeared",
    )
    _native_refusal(
        cli,
        ["records", "replay-measure", "--root", str(store), "--id", "measurement-diagnostic"],
        work,
        "INVALID_INPUT",
        "INCOMPLETE_MEASUREMENT_RECORD",
    )
    policy.write_bytes(policy_bytes)
    malformed = work / "malformed-measurement.json"
    diagnostic = wheel.command(
        [
            str(cli),
            "records",
            "measure",
            "--observation",
            str(malformed),
            "--policy",
            str(policy),
            "--root",
            str(store),
            "--id",
            "complete-diagnostic",
            "--json",
        ],
        work,
    )
    wheel.require(diagnostic.returncode == EVIDENCE_ERROR_EXIT, "diagnostic was not captured")
    error_replay = _cli_json(
        cli,
        ["records", "replay-measure", "--root", str(store), "--id", "complete-diagnostic"],
        work / "diagnostic-replay.json",
        work,
    )
    recomputed = cast(dict[str, object], error_replay["recomputed"])
    outcome = cast(dict[str, object], recomputed["outcome"])
    wheel.require(
        error_replay["comparison"] == replay["comparison"] and outcome["state"] == "error",
        "matching refusal became a successful measurement",
    )
    large = work / "large-measurement-input.json"
    large.write_bytes(source_bytes + b" " * (1024 * 1024))
    _cli_json(
        cli,
        [
            "records",
            "measure",
            "--observation",
            str(large),
            "--policy",
            str(policy),
            "--root",
            str(store),
            "--id",
            "large-measurement",
        ],
        work / "large-measurement-record.json",
        work,
    )
    large.unlink()
    policy.unlink()
    large_replay = _cli_json(
        cli,
        ["records", "replay-measure", "--root", str(store), "--id", "large-measurement"],
        work / "large-measurement-replay.json",
        work,
    )
    wheel.require(large_replay["comparison"] == replay["comparison"], "large input replay failed")
    refused = wheel.command(
        [
            str(cli),
            "records",
            "read-json",
            "--root",
            str(store),
            "--id",
            "large-measurement",
            "--name",
            "source/observation.bin",
            "--json",
        ],
        work,
    )
    failure = json.loads(refused.stderr)
    wheel.require(
        refused.returncode == EVIDENCE_ERROR_EXIT
        and refused.stdout == ""
        and failure["schema"] == "record_error.v1"
        and failure["code"] == "INPUT_LIMIT_EXCEEDED",
        "replay widened the JSON viewer limit",
    )


def _authoring_pilot(cli: Path, work: Path) -> None:
    """Installed public authoring admission with a non-verifying protocol stub."""
    fixture = wheel.ROOT / "fixtures/conformance/goppi-authoring-public-v1"
    verifier = work / "authoring-verifier-stub"
    verifier.write_text(
        f"#!{cli.parent / 'python'}\n"
        + (wheel.ROOT / "tests/drivers/goppi_authoring_verifier_stub.py").read_text(
            encoding="utf-8"
        ),
        encoding="utf-8",
    )
    verifier.chmod(0o700)
    for case, state in (("approved", "evalset_approved"), ("pending", "draft_pending_review")):
        exchange = work / f"authoring-{case}"
        shutil.copytree(fixture / case, exchange)
        report = _cli_json(
            cli,
            ["audit-authoring", "--exchange", str(exchange), "--goppi-executable", str(verifier)],
            work / f"authoring-{case}-report.json",
            work,
        )
        trust = cast(dict[str, object], report["trust_scope"])
        wheel.require(
            report["schema"] == "goppi_authoring_review.v1"
            and report["state"] == state
            and (report["approval"] is not None) == (state == "evalset_approved")
            and trust["private_draft_digest_independently_recomputed"] is False
            and trust["profile_criteria_sealed"] is False,
            "installed authoring public state or trust scope changed",
        )
    for case in ("missing", "tampered", "cross-mismatch"):
        exchange = work / f"authoring-{case}"
        shutil.copytree(fixture / case, exchange)
        refused = wheel.command(
            [
                str(cli),
                "audit-authoring",
                "--exchange",
                str(exchange),
                "--goppi-executable",
                str(verifier),
                "--json",
            ],
            work,
        )
        error = json.loads(refused.stderr)
        wheel.require(
            refused.returncode == EVIDENCE_ERROR_EXIT
            and refused.stdout == ""
            and error["schema"] == "evidence_error.v2",
            f"installed authoring {case} was accepted",
        )


def _trajectory_pilot(cli: Path, work: Path) -> None:
    """Installed wiring with an explicit stub, not native Goppi validation evidence."""
    exchange = work / "trajectory-exchange"
    shutil.copytree(wheel.ROOT / "fixtures/conformance/goppi-trajectory/exchange", exchange)
    verifier = work / "offline-verifier-stub"
    verifier.write_text(
        f"#!{cli.parent / 'python'}\n"
        + (wheel.ROOT / "tests/drivers/goppi_trajectory_verifier_stub.py").read_text(
            encoding="utf-8"
        ),
        encoding="utf-8",
    )
    verifier.chmod(0o700)
    args = ["audit-trajectory", "--exchange", str(exchange), "--goppi-executable", str(verifier)]
    report = _cli_json(cli, args, work / "trajectory-review.json", work)
    populations = cast(dict[str, object], report["populations"])
    manifest = json.loads((exchange / "paired/manifest.json").read_bytes())
    wheel.require(report["schema"] == "goppi_trajectory_review.v3", "trajectory output contract")
    wheel.require(populations["paired_rows"] == manifest["row_count"], "trajectory row population")
    tasks = cast(list[dict[str, object]], report["next_verification_tasks"])
    wheel.require(
        "inspect_tool_status_difference" in {task["kind"] for task in tasks},
        "trajectory tool difference missing",
    )
    execution_source = json.loads((exchange / "paired/execution.json").read_bytes())["source"]
    runner = cast(dict[str, object], report["runner"])
    wheel.require(
        cast(dict[str, object], report["cycle"])["status"] == execution_source["cycle_status"]
        and runner["profile"] == execution_source["runner"]["profile"]
        and runner["model_unrecorded_rows"] == 0
        and "obtain_evaluated_stage_verdict" in {task["kind"] for task in tasks}
        and "evaluated_stage_verdicts_are_digest_only"
        in cast(list[str], report["interpretation_limits"]),
        "trajectory cycle, verdict or runner disclosure missing",
    )
    code = (
        "import json,sys; from pathlib import Path; "
        "from eosa.instrument.ingest.goppi_trajectory import audit_goppi_trajectory; "
        "kwargs={} if len(sys.argv)==3 else {'view':sys.argv[3]}; "
        "print(json.dumps(audit_goppi_trajectory(Path(sys.argv[1]),"
        "goppi_executable=Path(sys.argv[2]),**kwargs)))"
    )
    result = wheel.success(
        [str(cli.parent / "python"), "-c", code, str(exchange), str(verifier)], work
    )
    wheel.require(json.loads(result.stdout) == report, "trajectory installed API/CLI mismatch")
    actions = _cli_json(
        cli, [*args, "--view", "outcome-actions"], work / "trajectory-outcome-actions.json", work
    )
    wheel.require(
        actions["schema"] == "goppi_trajectory_outcome_actions.v3",
        "trajectory outcome-actions output contract",
    )
    installed_contract = (
        "import hashlib,json,sys; from importlib.resources import files; "
        "from eosa.instrument.ingest.schema import packaged_validator; "
        "name='goppi_trajectory_outcome_actions.v3'; "
        "packaged_validator(name).validate(json.load(open(sys.argv[1],encoding='utf-8'))); "
        "print(hashlib.sha256(files('eosa').joinpath('_contracts',"
        "name+'.schema.json').read_bytes()).hexdigest())"
    )
    checked = wheel.success(
        [
            str(cli.parent / "python"),
            "-c",
            installed_contract,
            str(work / "trajectory-outcome-actions.json"),
        ],
        work,
    )
    wheel.require(
        checked.stdout.strip()
        == hashlib.sha256(
            (wheel.ROOT / "contracts/goppi_trajectory_outcome_actions.v3.schema.json").read_bytes()
        ).hexdigest(),
        "trajectory installed contract differs from authored contract",
    )
    action_result = wheel.success(
        [
            str(cli.parent / "python"),
            "-c",
            code,
            str(exchange),
            str(verifier),
            "outcome-actions",
        ],
        work,
    )
    wheel.require(
        json.loads(action_result.stdout) == actions,
        "trajectory outcome-actions installed API/CLI mismatch",
    )
    action_tasks = [
        task
        for task in cast(list[dict[str, object]], actions["next_verification_tasks"])
        if task["kind"] == "inspect_outcome_change_without_tool_status_change"
    ]
    wheel.require(len(action_tasks) == 1, "trajectory outcome-actions task population")
    action_scope = cast(list[dict[str, object]], action_tasks[0]["scope"])
    eligible_ids = {
        item["id"]
        for item in cast(list[dict[str, object]], actions["comparisons"])
        if cast(dict[str, object], item["comparability"])["state"] == "comparable"
        and cast(dict[str, object], item["difference"])["state"] == "observed"
        and cast(dict[str, object], item["difference"])["outcome_changed"] is True
        and cast(dict[str, object], item["difference"])["tool_status_deltas"] == []
    }
    wheel.require(
        len(action_scope) == TRAJECTORY_OUTCOME_ACTION_SCOPE_COUNT
        and {item["comparison_id"] for item in action_scope} == eligible_ids
        and all(item["arms"] == ["baseline", "candidate"] for item in action_scope)
        and action_tasks[0]["execution_authorized"] is False,
        "trajectory outcome-actions scope or authority changed",
    )
    trust = cast(dict[str, object], actions["trust_scope"])
    authority = cast(dict[str, object], actions["authority"])
    wheel.require(
        trust == report["trust_scope"]
        and trust["verifier_report_state"] == "report_accepted"
        and trust["verifier_source"] == "operator_configured_executable"
        and trust["verifier_identity_verified"] is False
        and trust["response_snapshot_binding"] == "selected_fields_matched"
        and trust["snapshot_postcheck"] == "unchanged"
        and trust["content_closure"] == "verifier_reported_valid"
        and trust["authenticity"] == "verifier_reported_content_digest_only"
        and "native_verification" not in trust
        and trust["source_authentication_independently_verified"] is False
        and trust["producer_projection_independently_verified"] is False
        and authority == report["authority"]
        and authority["human_review"] == "required"
        and authority["execution_authorized"] is False,
        "trajectory outcome-actions widened source trust or decision authority",
    )
    stale = work / "trajectory-stale-manifest"
    shutil.copytree(exchange, stale)
    execution = stale / "paired/execution.json"
    execution.write_bytes(execution.read_bytes() + b"\n")
    reported_only = _cli_json(
        cli,
        ["audit-trajectory", "--exchange", str(stale), "--goppi-executable", str(verifier)],
        work / "trajectory-stale-report.json",
        work,
    )
    stale_trust = cast(dict[str, object], reported_only["trust_scope"])
    wheel.require(
        stale_trust["verifier_report_state"] == "report_accepted"
        and stale_trust["content_closure"] == "verifier_reported_valid"
        and stale_trust["verifier_identity_verified"] is False
        and "native_verification" not in stale_trust,
        "non-verifying stub was promoted to native closure for stale manifest",
    )
    _native_refusal(
        cli,
        [
            "audit-trajectory",
            "--exchange",
            str(exchange / "paired"),
            "--goppi-executable",
            str(verifier),
        ],
        work,
        "INVALID_INPUT",
        "TRAJECTORY_COMPLETE_HANDOFF_REQUIRED",
    )
    _native_refusal(
        cli,
        [
            "audit-trajectory",
            "--exchange",
            str(exchange),
            "--goppi-executable",
            str(work / "missing-verifier"),
        ],
        work,
        "SOURCE_READ_FAILED",
        "GOPPI_VERIFIER_UNAVAILABLE",
    )
    _trajectory_record_pilot(cli, work, exchange, verifier, report)


def _trajectory_record_pilot(
    cli: Path, work: Path, exchange: Path, verifier: Path, expected: dict[str, object]
) -> None:
    """Exercise installed retention with the explicit process stub, then remove it."""
    store = work / "trajectory-records"
    identifier = "trajectory.smoke-001"
    captured = _cli_json(
        cli,
        [
            "records",
            "audit-trajectory",
            "--exchange",
            str(exchange),
            "--goppi-executable",
            str(verifier),
            "--root",
            str(store),
            "--id",
            identifier,
        ],
        work / "trajectory-record.json",
        work,
    )
    analysis = cast(dict[str, object], captured["analysis"])
    storage = cast(dict[str, object], captured["storage"])
    wheel.require(captured["schema"] == "trajectory_record.v3", "trajectory record contract")
    wheel.require(analysis["report"] == expected, "trajectory retention changed analysis")
    wheel.require(storage["state"] == "saved", "trajectory retention failed")
    hashes = {
        path.relative_to(exchange).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in exchange.rglob("*")
        if path.is_file()
    }
    shutil.rmtree(exchange)
    verifier.unlink()
    reopened = _cli_json(
        cli,
        ["records", "read-trajectory", "--root", str(store), "--id", identifier],
        work / "trajectory-record-read.json",
        work,
    )
    wheel.require(reopened["analysis"] == analysis, "trajectory reopen changed historical analysis")
    mcp = cli.with_name("eosa-mcp")
    messages: tuple[dict[str, object], ...] = (
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-11-25",
                "capabilities": {},
                "clientInfo": {"name": "wheel-smoke", "version": "1"},
            },
        },
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": "eosa_records_read_trajectory",
                "arguments": {"root": str(store), "id": identifier},
            },
        },
    )
    request = "".join(json.dumps(message, separators=(",", ":")) + "\n" for message in messages)
    observed = wheel.command([str(mcp)], work, stdin=request)
    wheel.require(observed.returncode == 0 and observed.stderr == "", "MCP retained read failed")
    responses = [json.loads(line) for line in observed.stdout.splitlines()]
    wheel.require([item["id"] for item in responses] == [1, 2], "MCP retained read ids")
    selected = responses[1]["result"]
    cli_read = wheel.success(
        [
            str(cli),
            "records",
            "read-trajectory",
            "--root",
            str(store),
            "--id",
            identifier,
            "--view",
            "summary",
            "--json",
        ],
        work,
    )
    wheel.require(selected["isError"] is False, "MCP retained read returned an error")
    wheel.require(
        selected["content"] == [{"type": "text", "text": cli_read.stdout[:-1]}],
        "MCP retained read text drift",
    )
    wheel.require(
        selected["structuredContent"] == json.loads(cli_read.stdout),
        "MCP retained summary result drift",
    )
    wheel.require(
        selected["structuredContent"]["schema"] == "trajectory_record_read_summary.v1"
        and selected["structuredContent"]["native_verification_performed_now"] is False
        and "source_format" not in selected["structuredContent"]
        and "analysis_limitations" not in selected["structuredContent"],
        "MCP retained summary claimed fresh native verification",
    )
    _trajectory_record_v4_summary_pilot(cli, work, expected)
    wheel.require("trajectory-records" not in str(selected), "MCP retained read leaked store path")
    interpretation = cast(dict[str, object], reopened["verification_interpretation"])
    wheel.require(
        reopened["schema"] == "trajectory_record_read.v3"
        and interpretation["state"] == "current_report_only"
        and interpretation["verifier_identity_verified"] is False
        and interpretation["current_native_verification"] == "not_performed",
        "trajectory reopen promoted a verifier report to native verification",
    )
    wheel.require(
        reopened["native_verification_performed_now"] is False,
        "trajectory reopen invented native verification",
    )
    verification = cast(dict[str, object], reopened["current_storage_verification"])
    wheel.require(verification["valid"] is True, "trajectory retained bytes did not verify")
    code = (
        "import hashlib,json,sys; from pathlib import Path; "
        "from eosa.service.records import read_record_file; "
        "from eosa.instrument.ingest.goppi_trajectory import trajectory_member_limits; "
        "print(json.dumps({name:hashlib.sha256(read_record_file(Path(sys.argv[1]),"
        "sys.argv[2],'source/'+name,max_bytes=limit).data).hexdigest() "
        "for name,limit in trajectory_member_limits().items()}))"
    )
    restored = wheel.success([str(cli.parent / "python"), "-c", code, str(store), identifier], work)
    wheel.require(
        json.loads(restored.stdout) == hashes, "trajectory raw source recovery changed bytes"
    )


def _trajectory_record_v4_summary_pilot(
    cli: Path, work: Path, legacy_review: dict[str, object]
) -> None:
    """Installed v4 records validate and retain exact summary source metadata."""
    v2_source = wheel.ROOT / "fixtures/conformance/goppi-execution-v2/paired-exchange-v2"
    exchange = work / "trajectory-exchange-v2"
    exchange.mkdir()
    for family in ("paired", "trajectory"):
        shutil.copytree(v2_source / family, exchange / family)
    verifier = work / "offline-v2-verifier-stub"
    verifier.write_text(
        f"#!{cli.parent / 'python'}\n"
        + (wheel.ROOT / "tests/drivers/goppi_trajectory_verifier_stub.py").read_text(
            encoding="utf-8"
        ),
        encoding="utf-8",
    )
    verifier.chmod(0o700)
    store = work / "trajectory-records-v2"
    identifier = "trajectory.v2-smoke-001"
    captured = _cli_json(
        cli,
        [
            "records",
            "audit-trajectory",
            "--exchange",
            str(exchange),
            "--goppi-executable",
            str(verifier),
            "--root",
            str(store),
            "--id",
            identifier,
        ],
        work / "trajectory-record-v2.json",
        work,
    )
    wheel.require(
        captured["schema"] == "trajectory_record.v4"
        and cast(dict[str, object], captured["source"])["source_format"]
        == "goppi.paired_run_exchange.execution.v2",
        "installed v2 trajectory capture lost its exact source format",
    )
    summary_path = work / "trajectory-record-read-v2-summary.json"
    summary = _cli_json(
        cli,
        [
            "records",
            "read-trajectory",
            "--root",
            str(store),
            "--id",
            identifier,
            "--view",
            "summary",
        ],
        summary_path,
        work,
    )
    wheel.require(
        summary["schema"] == "trajectory_record_read_summary.v2"
        and summary["record_layout"] == "trajectory-record.v4"
        and summary["source_format"] == "goppi.paired_run_exchange.execution.v2"
        and summary["analysis_limitations"] == []
        and "analysis" not in summary
        and len(summary_path.read_bytes()) <= 16 * 1024,
        "installed v4 summary lost source or limitation metadata",
    )
    legacy_path = work / "trajectory-review-v3.json"
    legacy_path.write_text(json.dumps(legacy_review), encoding="utf-8")
    captured_path = work / "trajectory-record-v2.json"
    rebind_legacy_report = (
        "import json,sys; from pathlib import Path; "
        "from eosa_core.canonical import canonical_bytes,digest_bytes; "
        "from eosa.instrument.ingest.schema import packaged_validator; "
        "store=Path(sys.argv[1]); identifier=sys.argv[2]; "
        "report=json.loads(Path(sys.argv[3]).read_bytes()); "
        "captured=json.loads(Path(sys.argv[4]).read_bytes()); "
        "members=captured['source']['source_members']; "
        "report['input_members']=["
        "{'path':item['name'],'sha256':item['raw_hash'],'bytes':item['bytes']} "
        "for item in members]; history=captured['verifier_report_history']; "
        "fields=('verifier_report_state','verifier_source','verifier_identity_verified',"
        "'response_snapshot_binding','snapshot_postcheck','content_closure','authenticity',"
        "'source_authentication_independently_verified',"
        "'producer_projection_independently_verified'); "
        "report['trust_scope'].update({field:history[field] for field in fields}); "
        "packaged_validator(report['schema']).validate(report); "
        "record=store/'records'/identifier; path=record/'files/analysis/trajectory.json'; "
        "raw=canonical_bytes(report)+b'\\n'; path.write_bytes(raw); "
        "manifest_path=record/'manifest.json'; manifest=json.loads(manifest_path.read_bytes()); "
        "entry=next(item for item in manifest['files'] "
        "if item['name']=='analysis/trajectory.json'); "
        "entry.update(bytes=len(raw),sha256=digest_bytes(raw)); "
        "manifest_path.write_bytes(canonical_bytes(manifest))"
    )
    wheel.success(
        [
            str(cli.parent / "python"),
            "-c",
            rebind_legacy_report,
            str(store),
            identifier,
            str(legacy_path),
            str(captured_path),
        ],
        work,
    )
    refused = wheel.command(
        [
            str(cli),
            "records",
            "read-trajectory",
            "--root",
            str(store),
            "--id",
            identifier,
            "--view",
            "summary",
            "--json",
        ],
        work,
    )
    refusal = json.loads(refused.stderr)
    wheel.require(
        refused.returncode == EVIDENCE_ERROR_EXIT
        and refused.stdout == ""
        and refusal["code"] == "INPUT_BINDING_MISMATCH"
        and refusal["reason"] == "TRAJECTORY_RECORD_BINDING_MISMATCH"
        and str(store) not in refused.stderr,
        "installed v4 summary accepted a rebound v3 review",
    )


def _skill_cli_pilot(cli: Path, work: Path) -> None:
    """Installed wheels carry eosa-review and install/remove it safely without a checkout."""
    contract = json.loads((wheel.ROOT / "contracts/skill_operation.v1.schema.json").read_bytes())
    validator = Draft202012Validator(contract)
    source_root = wheel.ROOT / "skills/eosa-review"
    expected_bytes = {
        path.relative_to(source_root).as_posix(): path.read_bytes()
        for path in sorted(source_root.rglob("*"))
        if path.is_file()
    }
    listed = _cli_json(cli, ["skill", "list"], work / "skill-list.json", work)
    wheel.require(
        validator.is_valid(cast(Any, listed)),  # pyright: ignore[reportUnknownMemberType]
        "installed skill list broke skill_operation.v1",
    )
    wheel.require(
        [row["path"] for row in cast(list[dict[str, object]], listed["files"])]
        == sorted(expected_bytes),
        "installed skill list file set drifted from skills/eosa-review",
    )

    project = work / "agent-project"
    project.mkdir()
    agents_md = project / "AGENTS.md"
    claude_md = project / "CLAUDE.md"
    agents_md.write_text("# untouched agents\n", encoding="utf-8")
    claude_md.write_text("# untouched claude\n", encoding="utf-8")

    installed_all = _cli_json(
        cli,
        ["skill", "install", "--target", "all", "--project", str(project)],
        work / "skill-install.json",
        work,
    )
    wheel.require(
        validator.is_valid(cast(Any, installed_all)),  # pyright: ignore[reportUnknownMemberType]
        "installed skill install broke skill_operation.v1",
    )
    for subdir in (".agents/skills/eosa-review", ".claude/skills/eosa-review"):
        for rel, content in expected_bytes.items():
            target_file = project / subdir / rel
            wheel.require(
                target_file.is_file()
                and not target_file.is_symlink()
                and target_file.read_bytes() == content,
                f"installed skill file mismatch at {subdir}/{rel}",
            )
    wheel.require(
        agents_md.read_text(encoding="utf-8") == "# untouched agents\n"
        and claude_md.read_text(encoding="utf-8") == "# untouched claude\n",
        "skill install modified user instruction files",
    )

    collision = wheel.command(
        [str(cli), "skill", "install", "--target", "agents", "--project", str(project), "--json"],
        work,
    )
    wheel.require(
        collision.returncode == EVIDENCE_ERROR_EXIT
        and collision.stdout == ""
        and json.loads(collision.stderr)["reason"] == "SKILL_TARGET_EXISTS",
        "installed skill install overwrote existing files without --force",
    )

    linked = work / "linked-project"
    linked.symlink_to(project)
    symlink_refusal = wheel.command(
        [str(cli), "skill", "install", "--target", "agents", "--project", str(linked), "--json"],
        work,
    )
    wheel.require(
        symlink_refusal.returncode == EVIDENCE_ERROR_EXIT
        and symlink_refusal.stdout == ""
        and json.loads(symlink_refusal.stderr)["reason"] == "SKILL_SYMLINK_REJECTED",
        "installed skill install accepted a symlinked project directory",
    )

    ancestor_sub = linked / "sub"
    (project / "sub").mkdir()
    ancestor_refusal = wheel.command(
        [str(cli), "skill", "install", "--dest", str(ancestor_sub), "--json"],
        work,
    )
    wheel.require(
        ancestor_refusal.returncode == EVIDENCE_ERROR_EXIT
        and ancestor_refusal.stdout == ""
        and json.loads(ancestor_refusal.stderr)["reason"] == "SKILL_SYMLINK_REJECTED",
        "installed skill install accepted an ancestor symlink",
    )

    escape_refusal = wheel.command(
        [
            str(cli),
            "skill",
            "install",
            "--dest",
            str(project / ".." / "escaped-dir"),
            "--json",
        ],
        work,
    )
    wheel.require(
        escape_refusal.returncode == EVIDENCE_ERROR_EXIT
        and escape_refusal.stdout == ""
        and json.loads(escape_refusal.stderr)["reason"] == "SKILL_PATH_INVALID",
        "installed skill install accepted a path traversal",
    )

    removed = _cli_json(
        cli,
        ["skill", "remove", "--target", "all", "--project", str(project)],
        work / "skill-remove.json",
        work,
    )
    wheel.require(
        validator.is_valid(cast(Any, removed))  # pyright: ignore[reportUnknownMemberType]
        and not (project / ".agents/skills/eosa-review").exists()
        and not (project / ".claude/skills/eosa-review").exists(),
        "installed skill remove failed to clean up skill directories",
    )


def _baseline_measurement_pilots(cli: Path, fixtures: Path, work: Path) -> None:
    """These pilots read each other's records, so they share one directory and stay in order."""
    _baseline_event_pilot(cli, fixtures, work)
    _baseline_record_pilot(cli, fixtures, work)
    _measurement_record_pilot(cli, work)
    _measurement_replay_pilot(cli, work)


def run_pilots(work: Path, pilots: Sequence[Callable[[Path], None]]) -> None:
    """Run independent pilots on a few threads, each in its own directory below ``work``.

    A running pilot is never cancelled: this returns or raises only after every started
    command ended, by itself or at its own time limit. After a failure no later pilot starts.
    The first failure in list order is raised, as a serial run would do; a later pilot that
    also failed is added as a note.
    """
    failed: list[int] = []

    def run(index: int, pilot: Callable[[Path], None]) -> None:
        if any(other < index for other in failed):
            return
        try:
            directory = work / f"pilot-{index:02d}"
            directory.mkdir()
            pilot(directory)
        except BaseException:
            failed.append(index)
            raise

    with ThreadPoolExecutor(max_workers=PILOT_WORKERS) as pool:
        futures = [pool.submit(run, index, pilot) for index, pilot in enumerate(pilots)]
    errors = [error for future in futures if (error := future.exception()) is not None]
    if errors:
        for error in errors[1:]:
            errors[0].add_note(f"another pilot also failed: {error!r}")
        raise errors[0]


def _finish_despite_interrupts(task: Callable[[], None]) -> None:
    """Run ``task`` on a thread, because Python raises KeyboardInterrupt only in the main one.

    An interrupt keeps new commands from starting; ``task`` still waits for the running ones
    before it removes their directory. An interrupt can arrive between any two statements, so
    the outer loop catches one that misses the inner handler, for example while that handles
    an earlier one. ``task`` does not begin before both loops can. Only an interrupt that also
    misses the outer handler leaves this function early; after that, the next one can end the
    process while commands run.
    """
    ended: list[BaseException | None] = []
    waiting = False

    def run() -> None:
        # Under load the main thread can still be in start() when this thread runs. No command
        # may start before the loops below can catch an interrupt.
        while not waiting and not wheel.interrupted:
            time.sleep(0.01)
        failure = None
        try:
            task()
        except BaseException as error:
            failure = error
        ended.append(failure)

    try:
        threading.Thread(target=run).start()
        while not ended:
            try:
                waiting = True
                while not ended:
                    try:
                        time.sleep(0.05)
                    except KeyboardInterrupt:
                        wheel.interrupted = True
            except KeyboardInterrupt:
                wheel.interrupted = True
        if wheel.interrupted:
            raise KeyboardInterrupt
    finally:
        wheel.interrupted = not ended
    if ended[0] is not None:
        raise ended[0]


def _smoke(dist: Path) -> None:
    core_wheel, app_wheel = wheel.wheels(dist)
    fixtures = wheel.ROOT / "fixtures/examples"
    with tempfile.TemporaryDirectory(prefix="eosa-wheel-smoke-") as directory:
        work = Path(directory).resolve()
        wheel.require(
            not work.is_relative_to(wheel.ROOT), "temporary directory must be outside checkout"
        )
        venv = work / "venv"
        cli = venv / "bin/eosa"
        wheels = (core_wheel, app_wheel)
        wheel.install_wheels(work, venv, wheels)
        wheel.check_wheel_origins(venv, wheels)
        # Not in the pool: this pilot changes os.environ, which every thread would see.
        _pin_cli_pilot(cli, work)
        run_pilots(
            work,
            (
                lambda own: wheel.stale_core_upgrade(own, wheels),
                lambda own: _legacy_usage_pilot(cli, own),
                lambda own: _skill_cli_pilot(cli, own),
                lambda own: _mcp_surface_pilot(cli, own),
                lambda own: _evidence_pilots(cli, fixtures, own),
                lambda own: _statistics_common_pilot(cli, own),
                lambda own: _statistics_report_pilot(cli, own),
                lambda own: _statistics_measurement_pilot(cli, own),
                lambda own: _record_pilots(cli, fixtures, own),
                lambda own: _deepeval_pilot(cli, own),
                lambda own: _deepeval_flaky_fields_pilot(cli, own),
                lambda own: _deepeval_trace_pilot(cli, own),
                lambda own: _deepeval_auto_pilot(cli, own),
                lambda own: _langfuse_pilot(cli, own),
                lambda own: _langfuse_cli_pilot(cli, own),
                lambda own: _langfuse_auto_pilot(cli, own),
                lambda own: _authoring_pilot(cli, own),
                lambda own: _trajectory_pilot(cli, own),
                lambda own: _native_measurement_pilot(cli, fixtures, own),
                lambda own: _baseline_measurement_pilots(cli, fixtures, own),
                lambda own: _common_result_inspection_pilot(cli, fixtures, own),
                lambda own: _cross_artifact_review_pilot(cli, own),
            ),
        )

        malformed = work / "malformed-bundle.json"
        malformed.write_text(
            '{"schema_version":"eosa.evidence-bundle.v1","run_id":"",'
            '"sources":[],"readings":[],"availability":[]}\n',
            encoding="utf-8",
        )
        error = wheel.command(
            [
                str(cli),
                "ingest",
                "--format",
                "eosa.evidence-bundle",
                "--version",
                "v1",
                "--file",
                str(malformed),
                "--json",
            ],
            work,
        )
        wheel.require(error.returncode == 1, f"malformed ingest exit was {error.returncode}")
        wheel.require(error.stdout == "", "malformed ingest wrote stdout")
        try:
            diagnostic: object = json.loads(error.stderr)
        except json.JSONDecodeError as exc:
            raise wheel.SmokeFailure("malformed ingest did not write JSON stderr") from exc
        wheel.require(
            diagnostic
            == {
                "schema": "instrument_error.v2",
                "command": "ingest",
                "code": "INVALID_INPUT",
                "reason": "MALFORMED_EVIDENCE_BUNDLE_PAYLOAD",
                "exit_code": 1,
            },
            "malformed ingest diagnostic mismatch",
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dist",
        required=True,
        type=Path,
        help="Built app/core wheels; registry-core mode requires only the app wheel",
    )
    parser.add_argument(
        "--registry-core",
        action="store_true",
        help="Install only the candidate app and resolve core from public PyPI",
    )
    args = parser.parse_args(argv)
    try:
        if args.registry_core:
            _registry_core_smoke(args.dist.resolve())
        else:
            _finish_despite_interrupts(lambda: _smoke(args.dist.resolve()))
    except (wheel.SmokeFailure, OSError, json.JSONDecodeError) as exc:
        lines = (f"wheel smoke failed: {exc}", *getattr(exc, "__notes__", ()))
        print(*lines, sep="\n", file=sys.stderr)
        return 1
    print(
        "installed wheel native/evidence flows and malformed-input smoke passed"
        if not args.registry_core
        else "installed application with published core smoke passed"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
