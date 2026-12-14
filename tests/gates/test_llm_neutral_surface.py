"""Public surface, code, contracts, help text, and dependencies stay LLM-neutral."""

from __future__ import annotations

import argparse
import io
import re
import subprocess
import tarfile
import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import cast

import pytest
from _repo_paths import repo_root

from eosa.cli.main import build_parser

ROOT = repo_root(Path(__file__).resolve())
# Patterns split with character classes so this gate scans itself cleanly.
ZAI_OR_GLM = re.compile(
    r"(?<![0-9A-Za-z])(?:[z]\.ai|[z]ai|[z]hipu|[b]igmodel)(?![0-9A-Za-z])"
    r"|(?<![0-9A-Za-z])[g]lm-\d",
    re.IGNORECASE,
)
PROVIDER_API_KEY = re.compile(
    r"(?<![0-9A-Za-z])(?:[z]ai|[o]penai|[a]nthropic|[g]emini|[d]eepseek|[o]penrouter)"
    r"_[a]pi_key(?![0-9A-Za-z])",
    re.IGNORECASE,
)
FORBIDDEN_PACKAGES = frozenset(
    {
        "aiohttp",
        "anthropic",
        "boto3",
        "google-genai",
        "google-generativeai",
        "httpx",
        "langchain",
        "litellm",
        "openai",
        "requests",
        "urllib3",
        "zhipuai",
    }
)
# Verbatim historical Goppi/eosa evidence files not packaged in eosa distributions.
# execution.v2 (fixtures/conformance/goppi-execution-v2/) and the neutralized v1 fixture
# (fixtures/conformance/goppi-trajectory-neutral/) carry zero vendor/model strings and
# receive no exemption. Only the published 0.0.3 pre-neutralization v1 exchange (pinned
# by tests/fixtures/cq-provenance-v1.json.raw and goppi_cq_provenance.MEMBER_PINS) and
# the three frozen historical record archives remain listed by exact path.
PINNED_PRODUCER_FIXTURE_PREFIXES: tuple[str, ...] = ()
PINNED_PRODUCER_FIXTURE_FILES = frozenset(
    {
        "fixtures/conformance/goppi-trajectory/exchange/trajectory/trajectory.json",
        "tests/fixtures/goppi-trajectory-pi15/exchange.tar.gz",
        "tests/fixtures/trajectory-record-v1/legacy-records-v1.tar.gz",
        "tests/fixtures/trajectory-record-v2/prechange-records-v2.tar.gz",
    }
)
# This file spells the refused names with character classes; its own test rows name
# them and are not public surface.
SELF = "tests/gates/test_llm_neutral_surface.py"
# Negative credential-stripping test canary verifying isolated_env drops provider keys.
CREDENTIAL_CANARY_TESTS = frozenset({"tests/gates/test_goppi_installed_pair_script.py"})
ARCHIVE_SUFFIXES = (".tar.gz", ".tgz", ".tar")
SKIP_BINARY_SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".ico", ".pdf", ".woff2")
MIN_CLI_HELP_TARGETS = 20


def _tracked_files() -> list[str]:
    listing = subprocess.run(
        ["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True
    ).stdout
    return sorted(name for name in listing.decode("utf-8").split("\0") if name)


def _is_pinned_producer_fixture(name: str) -> bool:
    return name in PINNED_PRODUCER_FIXTURE_FILES or any(
        name.startswith(prefix) for prefix in PINNED_PRODUCER_FIXTURE_PREFIXES
    )


def _scan_text(label: str, text: str, pattern: re.Pattern[str], hits: list[str]) -> None:
    for number, line in enumerate(text.splitlines(), 1):
        if pattern.search(line) is not None:
            hits.append(f"{label}:{number}")


def _scan_archive(name: str, path: Path, pattern: re.Pattern[str], hits: list[str]) -> None:
    with tarfile.open(path) as archive:
        for member in archive.getmembers():
            stream = archive.extractfile(member) if member.isfile() else None
            if stream is None:
                continue
            try:
                content = stream.read().decode("utf-8")
            except UnicodeDecodeError:
                continue
            _scan_text(f"{name}!{member.name}", content, pattern, hits)


def scan_paths(root: Path, names: list[str]) -> tuple[list[str], list[str]]:
    """Return Z.ai/GLM hits and provider-API-key hits outside explicit pinned exceptions."""
    zai_hits: list[str] = []
    key_hits: list[str] = []
    for name in names:
        if name.endswith(SKIP_BINARY_SUFFIXES):
            continue
        path = root / name
        if not path.is_file():
            continue
        check_zai = name != SELF and not _is_pinned_producer_fixture(name)
        check_key = name not in CREDENTIAL_CANARY_TESTS and name != SELF
        if name.endswith(ARCHIVE_SUFFIXES):
            if check_zai:
                _scan_archive(name, path, ZAI_OR_GLM, zai_hits)
            if check_key:
                _scan_archive(name, path, PROVIDER_API_KEY, key_hits)
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        if check_zai:
            _scan_text(name, text, ZAI_OR_GLM, zai_hits)
        if check_key:
            _scan_text(name, text, PROVIDER_API_KEY, key_hits)
    return zai_hits, key_hits


def forbidden_dependencies(requirements: list[str]) -> list[str]:
    """Return any declared package name that belongs to the forbidden LLM/HTTP set."""
    found: list[str] = []
    for item in requirements:
        name = re.split(r"[<>=!~;\[\s]", item.strip(), maxsplit=1)[0].lower().replace("_", "-")
        if name in FORBIDDEN_PACKAGES:
            found.append(name)
    return sorted(set(found))


def _all_subparser_help(parser: argparse.ArgumentParser, prefix: str = "eosa") -> dict[str, str]:
    texts = {prefix: parser.format_help()}
    actions: list[argparse.Action] = getattr(parser, "_actions", [])
    for action in actions:
        choices: object = getattr(action, "choices", None)
        if not isinstance(choices, Mapping):
            continue
        mapping = cast(Mapping[object, object], choices)
        for name, subparser in sorted(mapping.items(), key=lambda pair: str(pair[0])):
            if isinstance(name, str) and isinstance(subparser, argparse.ArgumentParser):
                texts.update(_all_subparser_help(subparser, f"{prefix} {name}"))
    return texts


def test_runtime_dependencies_include_no_llm_or_http_sdk() -> None:
    app = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    core = tomllib.loads((ROOT / "packages/eosa-core/pyproject.toml").read_text(encoding="utf-8"))[
        "project"
    ]
    assert core["dependencies"] == []
    assert forbidden_dependencies(list(app["dependencies"])) == []


def test_tracked_public_surface_contains_no_zai_glm_or_provider_api_keys() -> None:
    if not (ROOT / ".git").exists():
        pytest.skip("requires a git checkout")
    tracked = _tracked_files()
    assert {SELF, *PINNED_PRODUCER_FIXTURE_FILES, *CREDENTIAL_CANARY_TESTS} <= set(tracked)
    zai_hits, key_hits = scan_paths(ROOT, tracked)
    assert zai_hits == []
    assert key_hits == []


def test_cli_help_surface_contains_no_zai_glm_or_provider_api_keys() -> None:
    texts = _all_subparser_help(build_parser())
    assert len(texts) >= MIN_CLI_HELP_TARGETS
    for command, help_text in texts.items():
        assert ZAI_OR_GLM.search(help_text) is None, command
        assert PROVIDER_API_KEY.search(help_text) is None, command


@pytest.mark.parametrize(
    ("content", "expect_zai", "expect_key"),
    [
        ("Use " + "z." + "ai endpoint", True, False),
        ('{"provider": "' + "z" + 'ai"}', True, False),
        ('{"model": "' + "g" + 'lm-5.3-flash"}', True, False),
        ("export " + "Z" + "AI_API_KEY=demo", True, True),
        ("export " + "O" + "PENAI_API_KEY=demo", False, True),
        ("export " + "A" + "NTHROPIC_API_KEY=demo", False, True),
        ('{"provider": "example-provider", "model": "example-model-1"}', False, False),
    ],
)
def test_surface_scanner_catches_provider_leaks_and_allows_neutral_names(
    tmp_path: Path, content: str, expect_zai: bool, expect_key: bool
) -> None:
    (tmp_path / "doc.md").write_text(content + "\n", encoding="utf-8")
    zai_hits, key_hits = scan_paths(tmp_path, ["doc.md"])
    assert bool(zai_hits) is expect_zai
    assert bool(key_hits) is expect_key


def test_surface_scanner_checks_archive_members(tmp_path: Path) -> None:
    archive_path = tmp_path / "sample.tar.gz"
    payload = ('{"model": "' + "g" + 'lm-5.3-flash"}\n').encode("utf-8")
    with tarfile.open(archive_path, "w:gz") as archive:
        info = tarfile.TarInfo("nested/run.json")
        info.size = len(payload)
        archive.addfile(info, io.BytesIO(payload))
    zai_hits, key_hits = scan_paths(tmp_path, ["sample.tar.gz"])
    assert zai_hits == ["sample.tar.gz!nested/run.json:1"]
    assert key_hits == []


def test_dependency_guard_rejects_llm_and_http_sdks() -> None:
    assert forbidden_dependencies(["jsonschema>=4.26.0", "pyyaml>=6.0.3"]) == []
    assert forbidden_dependencies(["openai>=1.0", "httpx>=0.27", "anthropic"]) == [
        "anthropic",
        "httpx",
        "openai",
    ]
