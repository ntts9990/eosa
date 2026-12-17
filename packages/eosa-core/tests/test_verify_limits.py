"""Bounded reading and safe presentation in the shipped standalone verifier."""

from __future__ import annotations

import io
import tarfile
from pathlib import Path

import pytest
from _paths import core_root
from _verify_loader import load_module_from_path

verify = load_module_from_path("verify_limits", core_root() / "build" / "verify.py")
MAX_TEST_READ = 5


def _archive(path: Path, entries: list[tuple[str, bytes | None]]) -> None:
    with tarfile.open(path, "w:") as archive:
        for name, data in entries:
            member = tarfile.TarInfo(name)
            if data is None:
                member.type = tarfile.DIRTYPE
                archive.addfile(member)
            else:
                member.size = len(data)
                archive.addfile(member, io.BytesIO(data))


def test_exact_limits_use_streaming_and_sized_reads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "bundle.tar"
    _archive(path, [("data", None), ("data/one", b"abcd"), ("data/two", b"ef")])
    monkeypatch.setattr(verify, "MAX_MEMBERS", 3)
    monkeypatch.setattr(verify, "MAX_MEMBER_BYTES", 4)
    monkeypatch.setattr(verify, "MAX_TOTAL_BYTES", 6)

    def no_getmembers(self: tarfile.TarFile) -> list[tarfile.TarInfo]:
        pytest.fail("archive members must be visited sequentially")

    read = tarfile.ExFileObject.read

    def sized_read(self: tarfile.ExFileObject, size: int = -1) -> bytes:
        assert 0 <= size <= MAX_TEST_READ
        return read(self, size)

    monkeypatch.setattr(tarfile.TarFile, "getmembers", no_getmembers)
    monkeypatch.setattr(tarfile.ExFileObject, "read", sized_read)
    assert verify._read_bundle_tar(str(path)) == {"data/one": b"abcd", "data/two": b"ef"}


@pytest.mark.parametrize(
    ("entries", "limits", "reason"),
    [
        ([("a", None), ("b", None), ("c", None), ("d", None)], (3, 4, 6), "MEMBER_LIMIT_EXCEEDED"),
        ([("a", b"abcde")], (3, 4, 6), "MEMBER_SIZE_LIMIT_EXCEEDED"),
        ([("a", b"abcd"), ("b", b"efg")], (3, 4, 6), "BUNDLE_SIZE_LIMIT_EXCEEDED"),
    ],
)
def test_first_value_above_each_limit_is_refused(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    entries: list[tuple[str, bytes | None]],
    limits: tuple[int, int, int],
    reason: str,
) -> None:
    path = tmp_path / "bundle.tar"
    _archive(path, entries)
    members, member_bytes, total_bytes = limits
    monkeypatch.setattr(verify, "MAX_MEMBERS", members)
    monkeypatch.setattr(verify, "MAX_MEMBER_BYTES", member_bytes)
    monkeypatch.setattr(verify, "MAX_TOTAL_BYTES", total_bytes)
    report, code = verify._build_report(str(path), frozenset({"receipt"}))
    assert code == 1
    assert report["integrity"] == "FAIL"
    assert report["reasons"][0][0] == reason


def test_unreadable_archive_has_finite_report(tmp_path: Path) -> None:
    path = tmp_path / "bundle.tar"
    path.write_bytes(b"not a tar file")
    report, code = verify._build_report(str(path), frozenset({"receipt"}))
    assert code == 1
    assert report["reasons"] == [["ARCHIVE_UNREADABLE", "bundle"]]


def test_directory_must_have_zero_size(tmp_path: Path) -> None:
    path = tmp_path / "bundle.tar"
    with tarfile.open(path, "w:") as archive:
        member = tarfile.TarInfo("data")
        member.type = tarfile.DIRTYPE
        member.size = 1
        archive.addfile(member, io.BytesIO(b"x"))
    report, code = verify._build_report(str(path), frozenset({"receipt"}))
    assert code == 1
    assert report["reasons"] == [["UNSAFE_MEMBER_TYPE", "data"]]


def test_human_summary_escapes_received_control_characters(
    capsys: pytest.CaptureFixture[str],
) -> None:
    report = verify._report_shape(
        integrity="FAIL",
        reasons=[("UNSAFE_PATH", "line\nnext\titem")],
        raw_included="no\nother",
        ledger_anchored="not_measured",
    )
    verify._print_human_summary(report)
    output = capsys.readouterr().out
    assert 'UNSAFE_PATH: "line\\nnext\\titem"' in output
    assert 'raw_included: "no\\nother"' in output
    assert "line\nnext" not in output
