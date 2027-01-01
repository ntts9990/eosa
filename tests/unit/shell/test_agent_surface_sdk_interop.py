"""Interoperability gate against the official Python MCP SDK client."""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
from pathlib import Path
from typing import Any, Literal, cast

import mcp_types._v2026_07_28 as mcp_v26
import pytest
from _child_limit import CHILD_LIMIT_SECONDS
from _repo_paths import repo_root
from mcp import Client, StdioServerParameters
from mcp.types import TextContent

from eosa.agent_surface.tools import catalog

ROOT = repo_root(Path(__file__).resolve())
Mode = Literal["auto", "legacy", "2026-07-28"]


def _cli_json(*args: str) -> tuple[str, dict[str, Any]]:
    observed = subprocess.run(
        [sys.executable, "-I", "-m", "eosa.cli.main", *args, "--json"],
        capture_output=True,
        cwd=ROOT,
        timeout=CHILD_LIMIT_SECONDS,
        check=False,
    )
    assert observed.returncode == 0 and observed.stderr == b""
    text = observed.stdout.decode("utf-8")
    assert text.endswith("\n")
    return text[:-1], cast(dict[str, Any], json.loads(text))


def _server_params() -> StdioServerParameters:
    return StdioServerParameters(
        command=sys.executable,
        args=["-I", "-m", "eosa.agent_surface"],
        cwd=str(ROOT),
    )


async def _check_session_state(client: Client, mode: Mode, expected_version: str) -> None:
    session = client.session
    assert session.protocol_version == expected_version
    if mode == "auto":
        assert session.discover_result is not None
        assert session.initialize_result is None
        assert session.discover_result.supported_versions == ["2026-07-28", "2025-11-25"]
        assert session.discover_result.cache_scope == "private"
        assert session.discover_result.ttl_ms == 0
        assert session.discover_result.result_type == "complete"
        assert session.server_info is not None
        assert session.server_info.name == "eosa"
    elif mode == "legacy":
        assert session.initialize_result is not None
        assert session.discover_result is None
        assert session.server_info is not None
        assert session.server_info.name == "eosa"
    else:
        assert session.discover_result is not None
        assert session.initialize_result is None
    await session.send_ping()


@pytest.mark.parametrize(
    ("mode", "expected_version"),
    [
        ("auto", "2026-07-28"),
        ("legacy", "2025-11-25"),
        ("2026-07-28", "2026-07-28"),
    ],
)
def test_official_sdk_client_interoperates_across_all_three_modes(
    mode: Mode, expected_version: str
) -> None:
    expected_tools = [cast(str, tool["name"]) for tool in catalog()]
    cap_text, cap_doc = _cli_json("capabilities")
    cap_v2_text, cap_v2_doc = _cli_json("capabilities", "--schema-version", "v2")
    claim_source = ROOT / "fixtures/examples/claims/weak-claim.json"
    claim_text, claim_doc = _cli_json(
        "review-claim", "--input", str(claim_source), "--view", "summary"
    )
    inspect_source = ROOT / "fixtures/examples/evidence/common-result-operator-answer.json"
    inspect_text, inspect_doc = _cli_json("inspect-result", str(inspect_source))
    langfuse_dir = ROOT / "fixtures/examples/langfuse-cli"
    langfuse_obs = langfuse_dir / "observations.json"
    langfuse_scores = langfuse_dir / "scores.json"
    langfuse_text, langfuse_doc = _cli_json(
        "audit-langfuse",
        "--observations",
        str(langfuse_obs),
        "--scores",
        str(langfuse_scores),
        "--view",
        "summary",
    )

    async def exercise() -> None:
        async with Client(
            _server_params(),
            mode=mode,
            read_timeout_seconds=float(CHILD_LIMIT_SECONDS),
        ) as client:
            await _check_session_state(client, mode, expected_version)
            listed = await client.list_tools()
            assert [tool.name for tool in listed.tools] == expected_tools
            if expected_version == "2026-07-28":
                assert listed.cache_scope == "private"
                assert listed.ttl_ms == 0
                assert listed.result_type == "complete"

            for name, arguments, expected_text, expected_doc in (
                ("eosa_capabilities", {}, cap_text, cap_doc),
                ("eosa_capabilities_v2", {}, cap_v2_text, cap_v2_doc),
                (
                    "eosa_review_claim",
                    {"input": str(claim_source)},
                    claim_text,
                    claim_doc,
                ),
                (
                    "eosa_inspect_result_v1",
                    {"file": str(inspect_source)},
                    inspect_text,
                    inspect_doc,
                ),
                (
                    "eosa_audit_langfuse",
                    {"observations": str(langfuse_obs), "scores": str(langfuse_scores)},
                    langfuse_text,
                    langfuse_doc,
                ),
            ):
                result = await client.call_tool(name, arguments)
                assert result.is_error is False
                assert result.structured_content == expected_doc
                assert len(result.content) == 1
                block = result.content[0]
                assert isinstance(block, TextContent)
                assert block.text == expected_text
                if expected_version == "2026-07-28":
                    assert result.result_type == "complete"

            for bad_name, bad_args, expected_code in (
                ("eosa_capabilities", {"extra": "PRIVATE_CANARY"}, "USAGE_ERROR"),
                ("eosa_capabilities_v2", {"extra": "PRIVATE_CANARY"}, "USAGE_ERROR"),
                (
                    "eosa_review_claim",
                    {"input": "/tmp/PRIVATE_CANARY_MISSING"},
                    "SOURCE_READ_FAILED",
                ),
            ):
                refused = await client.call_tool(bad_name, bad_args)
                assert refused.is_error is True
                assert refused.structured_content is None
                assert len(refused.content) == 1
                refused_block = refused.content[0]
                assert isinstance(refused_block, TextContent)
                assert json.loads(refused_block.text)["code"] == expected_code
                assert "PRIVATE_CANARY" not in refused_block.text

    asyncio.run(exercise())


def test_modern_wire_responses_validate_against_mcp_types_2026_models() -> None:
    meta = {
        "io.modelcontextprotocol/protocolVersion": "2026-07-28",
        "io.modelcontextprotocol/clientCapabilities": {},
        "io.modelcontextprotocol/clientInfo": {"name": "eosa-sdk-interop", "version": "1"},
    }
    claim_source = ROOT / "fixtures/examples/claims/weak-claim.json"
    messages = (
        {"jsonrpc": "2.0", "id": 1, "method": "server/discover", "params": {"_meta": meta}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {"_meta": meta}},
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "eosa_capabilities_v2", "arguments": {}, "_meta": meta},
        },
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {
                "name": "eosa_review_claim",
                "arguments": {"input": str(claim_source)},
                "_meta": meta,
            },
        },
        {"jsonrpc": "2.0", "id": 5, "method": "ping", "params": {"_meta": meta}},
    )
    payload = b"".join(
        json.dumps(item, separators=(",", ":")).encode() + b"\n" for item in messages
    )
    observed = subprocess.run(
        [sys.executable, "-I", "-m", "eosa.agent_surface"],
        input=payload,
        capture_output=True,
        cwd=ROOT,
        timeout=CHILD_LIMIT_SECONDS,
        check=False,
    )
    assert observed.returncode == 0 and observed.stderr == b""
    responses = [json.loads(line) for line in observed.stdout.splitlines()]
    assert [item["id"] for item in responses] == [1, 2, 3, 4, 5]

    discover = mcp_v26.DiscoverResult.model_validate(responses[0]["result"], by_name=False)
    assert discover.supported_versions == ["2026-07-28", "2025-11-25"]
    assert discover.cache_scope == "private"
    assert discover.ttl_ms == 0
    assert discover.result_type == "complete"

    listed = mcp_v26.ListToolsResult.model_validate(responses[1]["result"], by_name=False)
    assert len(listed.tools) == len(catalog())
    assert listed.cache_scope == "private"
    assert listed.ttl_ms == 0
    assert listed.result_type == "complete"

    called_v2 = mcp_v26.CallToolResult.model_validate(responses[2]["result"], by_name=False)
    assert called_v2.is_error is False
    assert called_v2.result_type == "complete"

    called_claim = mcp_v26.CallToolResult.model_validate(responses[3]["result"], by_name=False)
    assert called_claim.is_error is False
    assert called_claim.result_type == "complete"

    pinged = mcp_v26.Result.model_validate(responses[4]["result"], by_name=False)
    assert pinged.result_type == "complete"
