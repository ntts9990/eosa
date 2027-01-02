"""Standalone behavior and boundary checks."""

from __future__ import annotations

import gzip
import io
import stat
import subprocess
import tarfile
import tomllib
import zipfile
from collections.abc import Mapping
from email.parser import BytesParser
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

import pytest
from _repo_paths import repo_root
from readme_renderer.markdown import render

ROOT = repo_root(Path(__file__).resolve())
PACKAGED = Path("src/eosa/_contracts")
OWNERS = Path("contracts")
WHEEL_DIR = "eosa/_contracts/"
PACKAGED_SKILLS = Path("src/eosa/_skills/eosa-review")
SKILL_OWNERS = Path("skills/eosa-review")
WHEEL_SKILL_DIR = "eosa/_skills/eosa-review/"
TAR_PAX_IDENTITY = b"ustar\x0000"
TAR_BASE256_MASK = 0x80
TAR_EOF_ZERO_BLOCKS = 2
DISALLOWED_PAX_PREFIXES = ("SCHILY.", "LIBARCHIVE.", "GNU.")
GNU_TAR_TYPEFLAGS = frozenset({b"L", b"K", b"S", b"D", b"M", b"N", b"V"})
ALLOWED_PAX_TYPEFLAGS = frozenset({b"0", b"\x00", b"1", b"2", b"5", b"x", b"g"})
OCTAL_DIGITS = frozenset(b"01234567")


def population(root: Path) -> list[str]:
    return sorted(path.name for path in (root / PACKAGED).iterdir())


def skill_population(root: Path) -> list[str]:
    base = root / PACKAGED_SKILLS
    return sorted(
        path.relative_to(base).as_posix()
        for path in base.rglob("*")
        if path.is_file() or path.is_symlink()
    )


def skill_owners_population(root: Path) -> list[str]:
    base = root / SKILL_OWNERS
    return sorted(
        path.relative_to(base).as_posix()
        for path in base.rglob("*")
        if path.is_file() or path.is_symlink()
    )


def check_source(root: Path, name: str) -> bytes:
    resource, owner = root / PACKAGED / name, root / OWNERS / name
    assert resource.is_symlink(), "RESOURCE_NOT_FILE_SYMLINK"
    assert resource.readlink() == Path("../../..") / OWNERS / name, "WRONG_RESOURCE_LINK_TARGET"
    assert not owner.is_symlink(), "CANONICAL_OWNER_NOT_AUTHORED_FILE"
    assert owner.is_file() and resource.is_file(), "RESOURCE_LINK_NOT_CANONICAL_FILE"
    assert resource.resolve() == owner.resolve(), "RESOURCE_LINK_NOT_CANONICAL_FILE"
    assert resource.read_bytes() == owner.read_bytes(), "RESOURCE_BYTES_DIFFER"
    return owner.read_bytes()


def check_skill_source(root: Path, relative: str) -> bytes:
    resource, owner = root / PACKAGED_SKILLS / relative, root / SKILL_OWNERS / relative
    depth = len(PACKAGED_SKILLS.parts) + len(Path(relative).parts) - 1
    expected_link = Path(*([".."] * depth)) / SKILL_OWNERS / relative
    assert resource.is_symlink(), "SKILL_RESOURCE_NOT_FILE_SYMLINK"
    assert resource.readlink() == expected_link, "WRONG_SKILL_RESOURCE_LINK_TARGET"
    assert not owner.is_symlink(), "CANONICAL_SKILL_NOT_AUTHORED_FILE"
    assert owner.is_file() and resource.is_file(), "SKILL_LINK_NOT_CANONICAL_FILE"
    assert resource.resolve() == owner.resolve(), "SKILL_LINK_NOT_CANONICAL_FILE"
    assert resource.read_bytes() == owner.read_bytes(), "SKILL_BYTES_DIFFER"
    return owner.read_bytes()


def check_build_config(root: Path) -> None:
    config = tomllib.loads((root / "pyproject.toml").read_text())
    assert config["build-system"]["build-backend"] == "uv_build"
    includes = config["tool"]["uv"]["build-backend"]["source-include"]
    listed = [item for item in includes if item.startswith(f"{OWNERS}/")]
    # A pattern stands for the authored files that the build finds with it.
    owners = sorted(
        name for item in listed
        for name in (
            (path.relative_to(root).as_posix() for path in root.glob(item)) if "*" in item
            else [item]
        )
    )
    assert owners == [f"{OWNERS}/{name}" for name in population(root)], "UNLINKED_OR_UNINCLUDED"


def check_skill_build_config(root: Path) -> None:
    config = tomllib.loads((root / "pyproject.toml").read_text())
    assert config["build-system"]["build-backend"] == "uv_build"
    includes = config["tool"]["uv"]["build-backend"]["source-include"]
    listed = [item for item in includes if item.startswith(f"{SKILL_OWNERS.as_posix()}/")]
    owners = sorted(
        name for item in listed
        for name in (
            (path.relative_to(root).as_posix() for path in root.glob(item)) if "*" in item
            else [item]
        )
    )
    authored = [f"{SKILL_OWNERS.as_posix()}/{name}" for name in skill_owners_population(root)]
    packaged = [f"{SKILL_OWNERS.as_posix()}/{name}" for name in skill_population(root)]
    assert authored == packaged, "SKILL_UNLINKED_OR_UNINCLUDED"
    assert owners == packaged, "SKILL_UNLINKED_OR_UNINCLUDED"


def check_wheel(path: Path, name: str, expected: bytes) -> None:
    with zipfile.ZipFile(path) as archive:
        matches = [item for item in archive.infolist() if item.filename == WHEEL_DIR + name]
        assert len(matches) == 1, "RESOURCE_MEMBER_POPULATION"
        assert stat.S_ISREG(matches[0].external_attr >> 16), "RESOURCE_NOT_REGULAR_FILE"
        assert archive.read(matches[0]) == expected, "RESOURCE_BYTES_DIFFER"


def check_skill_wheel(path: Path, relative: str, expected: bytes) -> None:
    with zipfile.ZipFile(path) as archive:
        matches = [
            item for item in archive.infolist() if item.filename == WHEEL_SKILL_DIR + relative
        ]
        assert len(matches) == 1, "SKILL_MEMBER_POPULATION"
        assert stat.S_ISREG(matches[0].external_attr >> 16), "SKILL_NOT_REGULAR_FILE"
        assert archive.read(matches[0]) == expected, "SKILL_BYTES_DIFFER"


def check_sdist(path: Path, name: str, expected: bytes) -> None:
    with tarfile.open(path) as archive:
        for suffix in (f"{OWNERS}/{name}", f"{PACKAGED}/{name}"):
            matches = [item for item in archive.getmembers() if item.name.endswith("/" + suffix)]
            assert len(matches) == 1, "RESOURCE_MEMBER_POPULATION"
            assert matches[0].isfile(), "RESOURCE_NOT_REGULAR_FILE"
            stream = archive.extractfile(matches[0])
            assert stream is not None
            assert stream.read() == expected, "RESOURCE_BYTES_DIFFER"


def check_skill_sdist(path: Path, relative: str, expected: bytes) -> None:
    with tarfile.open(path) as archive:
        for suffix in (
            f"{SKILL_OWNERS.as_posix()}/{relative}",
            f"{PACKAGED_SKILLS.as_posix()}/{relative}",
        ):
            matches = [item for item in archive.getmembers() if item.name.endswith("/" + suffix)]
            assert len(matches) == 1, "SKILL_MEMBER_POPULATION"
            assert matches[0].isfile(), "SKILL_NOT_REGULAR_FILE"
            stream = archive.extractfile(matches[0])
            assert stream is not None
            assert stream.read() == expected, "SKILL_BYTES_DIFFER"


def _check_pax_key(path: Path, label: str, key: str) -> None:
    if key.startswith(DISALLOWED_PAX_PREFIXES):
        raise AssertionError(f"{path.name}: {label}: disallowed PAX header {key!r}")


def _check_pax_headers(path: Path, label: str, headers: Mapping[str, str]) -> None:
    for key in headers:
        _check_pax_key(path, label, key)


def _parse_tar_octal(field: bytes, label: str, path: Path, offset: int) -> int | None:
    """Return the value of a strict ASCII octal header field, or None when it is blank."""
    if field[0] & TAR_BASE256_MASK:
        raise AssertionError(
            f"{path.name}: offset {offset}: GNU base-256 tar {label} not allowed ({field!r})"
        )
    octal = field.lstrip(b" ").rstrip(b"\x00 ")
    if not octal:
        return None
    if any(byte not in OCTAL_DIGITS for byte in octal):
        raise AssertionError(
            f"{path.name}: offset {offset}: invalid octal tar {label} {field!r}"
        )
    return int(octal.decode("ascii"), 8)


def _parse_tar_size(size_field: bytes, path: Path, offset: int) -> int:
    return _parse_tar_octal(size_field, "size", path, offset) or 0


def _check_tar_checksum(header: bytes, path: Path, offset: int) -> None:
    stored = _parse_tar_octal(header[148:156], "checksum", path, offset)
    assert stored is not None, f"{path.name}: offset {offset}: empty tar header checksum"
    # POSIX sums the unsigned header bytes with the checksum field itself read as spaces.
    computed = sum(header[:148]) + 8 * 0x20 + sum(header[156 : tarfile.BLOCKSIZE])
    assert stored == computed, (
        f"{path.name}: offset {offset}: tar header checksum {stored:o} != {computed:o}"
    )


def _padded_tar_size(size: int) -> int:
    block = tarfile.BLOCKSIZE
    return ((size + block - 1) // block) * block


def _parse_pax_decimal(value: str, label: str, path: Path, offset: int) -> int:
    message = f"{path.name}: offset {offset}: invalid PAX {label} {value[:32]!r}"
    assert value.isascii() and value.isdigit(), message
    try:
        return int(value)
    except ValueError as error:  # more digits than int() converts
        raise AssertionError(message) from error


def _parse_raw_pax_records(payload: bytes, path: Path, offset: int) -> dict[str, str]:
    records: dict[str, str] = {}
    pos = 0
    while pos < len(payload):
        space = payload.find(b" ", pos)
        assert space > pos, f"{path.name}: offset {offset}: malformed PAX record length"
        length_text = payload[pos:space].decode("ascii", "backslashreplace")
        length = _parse_pax_decimal(length_text, "record length", path, offset)
        end = pos + length
        assert length > space - pos + 1, (
            f"{path.name}: offset {offset}: too-short PAX record length {length}"
        )
        assert end <= len(payload), f"{path.name}: offset {offset}: truncated PAX record"
        assert payload[end - 1 : end] == b"\n", (
            f"{path.name}: offset {offset}: PAX record missing trailing newline"
        )
        body = payload[space + 1 : end - 1]
        eq = body.find(b"=")
        assert eq > 0, f"{path.name}: offset {offset}: malformed PAX record {body!r}"
        try:
            key = body[:eq].decode("utf-8", "strict")
        except UnicodeDecodeError as error:
            raise AssertionError(
                f"{path.name}: offset {offset}: non-UTF-8 PAX key {body[:eq]!r}"
            ) from error
        value = body[eq + 1 :].decode("utf-8", "surrogateescape")
        _check_pax_key(path, f"raw PAX header at offset {offset}", key)
        records[key] = value
        pos = end
    return records


def _check_raw_header_block(header: bytes, path: Path, offset: int) -> bytes:
    entry_name = header[0:100].split(b"\x00", 1)[0].decode("utf-8", "replace")
    typeflag = header[156:157]
    identity = header[257:265]
    assert typeflag != tarfile.CONTTYPE, (
        f"{path.name}: offset {offset} ({entry_name!r}): "
        f"contiguous member (typeflag b'7') not allowed"
    )
    assert typeflag not in GNU_TAR_TYPEFLAGS, (
        f"{path.name}: offset {offset} ({entry_name!r}): "
        f"GNU tar extension typeflag {typeflag!r} not allowed"
    )
    assert typeflag in ALLOWED_PAX_TYPEFLAGS, (
        f"{path.name}: offset {offset} ({entry_name!r}): "
        f"disallowed tar typeflag {typeflag!r}"
    )
    assert identity == TAR_PAX_IDENTITY, (
        f"{path.name}: offset {offset} ({entry_name!r}): "
        f"raw tar header identity {identity!r} != {TAR_PAX_IDENTITY!r} (typeflag={typeflag!r})"
    )
    _check_tar_checksum(header, path, offset)
    return typeflag


def _check_eof_zero_blocks(raw: bytes, offset: int, path: Path) -> None:
    block = tarfile.BLOCKSIZE
    zero_block = b"\x00" * block
    for pos in range(offset, len(raw), block):
        assert raw[pos : pos + block] == zero_block, (
            f"{path.name}: offset {pos}: non-zero block after EOF zero block"
        )
    zero_count = (len(raw) - offset) // block
    assert zero_count >= TAR_EOF_ZERO_BLOCKS, (
        f"{path.name}: offset {offset}: expected at least {TAR_EOF_ZERO_BLOCKS} "
        f"EOF zero blocks, found {zero_count}"
    )


def _check_tarfile_members(path: Path, raw_member_count: int) -> None:
    with tarfile.open(path, "r:gz") as archive:
        members = archive.getmembers()
        _check_pax_headers(path, "global PAX header", archive.pax_headers)
        assert members, f"{path.name}: empty tar archive"
        # After the first member, tarfile treats an invalid header as the end of the archive.
        assert len(members) == raw_member_count, (
            f"{path.name}: tarfile reads {len(members)} members, "
            f"raw tar stream has {raw_member_count}"
        )
        fileobj = archive.fileobj
        assert fileobj is not None, f"{path.name}: unreadable tar stream"
        for member in members:
            assert not member.issparse(), f"{path.name}: {member.name}: sparse member not allowed"
            assert member.type != tarfile.CONTTYPE, (
                f"{path.name}: {member.name}: contiguous member (typeflag b'7') not allowed"
            )
            _check_pax_headers(path, member.name, member.pax_headers)
            assert member.offset_data >= tarfile.BLOCKSIZE, (
                f"{path.name}: {member.name}: invalid member header offset {member.offset_data}"
            )
            fileobj.seek(member.offset_data - tarfile.BLOCKSIZE)
            raw_header = fileobj.read(tarfile.BLOCKSIZE)
            assert len(raw_header) == tarfile.BLOCKSIZE, (
                f"{path.name}: {member.name}: truncated 512-byte tar header"
            )
            identity = raw_header[257:265]
            assert identity == TAR_PAX_IDENTITY, (
                f"{path.name}: {member.name}: tar header identity {identity!r} "
                f"!= {TAR_PAX_IDENTITY!r}"
            )


def _check_raw_tar_blocks(path: Path) -> int:
    """Check every raw header block and return the number of non-PAX member headers."""
    raw = gzip.decompress(path.read_bytes())
    block = tarfile.BLOCKSIZE
    assert len(raw) >= block and len(raw) % block == 0, (
        f"{path.name}: tar stream length {len(raw)} is not a positive multiple of {block}"
    )
    zero_block = b"\x00" * block
    offset = 0
    member_count = 0
    pending_pax: tuple[int, bytes] | None = None
    saw_eof = False
    next_pax_size: int | None = None
    global_pax_size: int | None = None
    while offset < len(raw):
        header = raw[offset : offset + block]
        if header == zero_block:
            _check_eof_zero_blocks(raw, offset, path)
            assert pending_pax is None, (
                f"{path.name}: offset {pending_pax[0]}: "
                f"orphan PAX header {pending_pax[1]!r} without a following member"
            )
            saw_eof = True
            break
        typeflag = _check_raw_header_block(header, path, offset)
        header_size = _parse_tar_size(header[124:136], path, offset)
        if typeflag in (b"x", b"g"):
            data_start = offset + block
            data_end = data_start + header_size
            next_offset = data_start + _padded_tar_size(header_size)
            assert next_offset <= len(raw), (
                f"{path.name}: truncated tar payload past offset {len(raw)}"
            )
            records = _parse_raw_pax_records(raw[data_start:data_end], path, offset)
            if "size" in records:
                parsed_size = _parse_pax_decimal(records["size"], "size", path, offset)
                if typeflag == b"x":
                    next_pax_size = parsed_size
                else:
                    global_pax_size = parsed_size
            pending_pax = (offset, typeflag)
            offset = next_offset
            continue
        member_count += 1
        pending_pax = None
        payload_size = next_pax_size if next_pax_size is not None else global_pax_size
        effective_size = header_size if payload_size is None else payload_size
        next_pax_size = None
        offset += block + _padded_tar_size(effective_size)
        assert offset <= len(raw), f"{path.name}: truncated tar payload past offset {len(raw)}"
    assert member_count > 0, f"{path.name}: empty tar archive"
    assert saw_eof, f"{path.name}: missing POSIX {TAR_EOF_ZERO_BLOCKS}-zero-block EOF marker"
    return member_count


def check_sdist_pax(path: Path) -> None:
    """Require a PEP 625 / PyPI-compliant PAX tar.gz sdist without GNU or vendor extensions."""
    raw_member_count = _check_raw_tar_blocks(path)
    _check_tarfile_members(path, raw_member_count)


def read_metadata_bytes(path: Path) -> bytes:
    if path.suffix == ".whl":
        with zipfile.ZipFile(path) as archive:
            names = [name for name in archive.namelist() if name.endswith(".dist-info/METADATA")]
            assert len(names) == 1, "METADATA_MEMBER_POPULATION"
            return archive.read(names[0])
    with tarfile.open(path) as archive:
        members = [
            item
            for item in archive.getmembers()
            if item.name.count("/") == 1 and item.name.endswith("/PKG-INFO")
        ]
        assert len(members) == 1 and members[0].isfile(), "PKG_INFO_MEMBER_POPULATION"
        stream = archive.extractfile(members[0])
        assert stream is not None
        return stream.read()


@pytest.mark.parametrize("members", [[], ["a.dist-info/METADATA", "b.dist-info/METADATA"]])
def test_wheel_metadata_requires_one_member(tmp_path: Path, members: list[str]) -> None:
    artifact = tmp_path / "synthetic.whl"
    with zipfile.ZipFile(artifact, "w") as archive:
        for name in members:
            archive.writestr(name, b"Name: synthetic\n")
    with pytest.raises(AssertionError, match="METADATA_MEMBER_POPULATION"):
        read_metadata_bytes(artifact)


def test_wheel_metadata_does_not_require_unix_mode_bits(tmp_path: Path) -> None:
    artifact = tmp_path / "synthetic.whl"
    with zipfile.ZipFile(artifact, "w") as archive:
        member = zipfile.ZipInfo("synthetic.dist-info/METADATA")
        member.create_system = 0
        member.external_attr = 0x20
        archive.writestr(member, b"Name: synthetic\n")
    assert read_metadata_bytes(artifact) == b"Name: synthetic\n"


@pytest.mark.parametrize("member_type", [tarfile.REGTYPE, tarfile.SYMTYPE])
def test_sdist_metadata_requires_regular_member(tmp_path: Path, member_type: bytes) -> None:
    artifact = tmp_path / "synthetic.tar.gz"
    with tarfile.open(artifact, "w:gz") as archive:
        member = tarfile.TarInfo("synthetic/PKG-INFO")
        member.type = member_type
        member.size = len(b"Name: synthetic\n") if member_type == tarfile.REGTYPE else 0
        if member_type == tarfile.SYMTYPE:
            member.linkname = "elsewhere"
        content = io.BytesIO(b"Name: synthetic\n") if member_type == tarfile.REGTYPE else None
        archive.addfile(member, content)
    if member_type == tarfile.REGTYPE:
        assert read_metadata_bytes(artifact) == b"Name: synthetic\n"
    else:
        with pytest.raises(AssertionError, match="PKG_INFO_MEMBER_POPULATION"):
            read_metadata_bytes(artifact)


@pytest.mark.parametrize("names", [[], ["one/PKG-INFO", "two/PKG-INFO"]])
def test_sdist_metadata_requires_one_member(tmp_path: Path, names: list[str]) -> None:
    artifact = tmp_path / "synthetic.tar.gz"
    with tarfile.open(artifact, "w:gz") as archive:
        for name in names:
            data = b"Name: synthetic\n"
            member = tarfile.TarInfo(name)
            member.size = len(data)
            archive.addfile(member, io.BytesIO(data))
    with pytest.raises(AssertionError, match="PKG_INFO_MEMBER_POPULATION"):
        read_metadata_bytes(artifact)


def _readme_payload(metadata_bytes: bytes) -> str:
    metadata = BytesParser().parsebytes(metadata_bytes)
    assert metadata["Description-Content-Type"] == "text/markdown"
    payload = metadata.get_payload(decode=True)
    assert isinstance(payload, bytes), "README_PAYLOAD_MISSING"
    return payload.decode("utf-8", errors="strict")


class _RenderedLinks(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.ids: set[str] = set()
        self.links: list[str] = []
        self.images: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if (identifier := values.get("id")) is not None:
            self.ids.add(identifier)
        if tag == "a" and (href := values.get("href")) is not None:
            self.links.append(href)
        if tag == "img":
            self.images.append(values.get("src") or "")

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)


def _absolute_url(value: str, *, image: bool) -> bool:
    parsed = urlsplit(value)
    if parsed.scheme in {"http", "https"}:
        return bool(parsed.netloc)
    return not image and parsed.scheme == "mailto" and bool(parsed.path)


def _rendered_readme(text: str) -> tuple[str, _RenderedLinks]:
    html = render(text)
    assert html is not None and "\ufffd" not in html, "README_RENDER_FAILED"
    links = _RenderedLinks()
    links.feed(html)
    for href in links.links:
        if href.startswith("#"):
            assert unquote(href[1:]) in links.ids, "UNRESOLVED_README_FRAGMENT"
        else:
            assert _absolute_url(href, image=False), "RELATIVE_README_LINK"
    for src in links.images:
        assert _absolute_url(src, image=True), "RELATIVE_README_IMAGE"
    return html, links


@pytest.fixture(scope="session")
def distributions(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """One workspace build shared by contract and distribution-content checks."""
    out = tmp_path_factory.mktemp("dist")
    result = subprocess.run(
        ["uv", "build", "--offline", "--all-packages", "--out-dir", str(out)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return out


@pytest.fixture(scope="session")
def built(distributions: Path) -> tuple[Path, Path]:
    wheels = list(distributions.glob("eosa-*.whl"))
    sdists = list(distributions.glob("eosa-*.tar.gz"))
    assert len(wheels) == len(sdists) == 1
    return wheels[0], sdists[0]


def check_shipping_members(shipped: set[str], allowed: set[str]) -> None:
    assert shipped <= allowed, f"UNEXPECTED_DISTRIBUTION_FILES: {sorted(shipped - allowed)}"


@pytest.mark.parametrize("project_root", [Path("."), Path("packages/eosa-core")])
def test_distributions_ship_only_runtime_build_and_legal_files(
    distributions: Path, project_root: Path
) -> None:
    root = ROOT / project_root
    config = tomllib.loads((root / "pyproject.toml").read_text())
    project = config["project"]
    backend = config["tool"]["uv"]["build-backend"]
    module = backend["module-name"]
    source = root / backend["module-root"]
    runtime = {path.relative_to(source).as_posix() for path in (source / module).rglob("*.py")}
    typed = f"{module}/py.typed"
    if (source / typed).is_file():
        runtime.add(typed)
    schemas = population(ROOT) if module == "eosa" else []
    skills = skill_population(ROOT) if module == "eosa" else []
    runtime.update(f"{module}/_contracts/{name}" for name in schemas)
    runtime.update(f"{module}/_skills/eosa-review/{name}" for name in skills)
    archive_name = f"{project['name'].replace('-', '_')}-{project['version']}"
    metadata = f"{archive_name}.dist-info"
    legal = set(project["license-files"])
    wheel_files = (
        runtime
        | {f"{metadata}/{name}" for name in ("WHEEL", "METADATA", "RECORD")}
        | {f"{metadata}/licenses/{name}" for name in legal}
    )
    if project.get("scripts"):
        wheel_files.add(f"{metadata}/entry_points.txt")
    with zipfile.ZipFile(distributions / f"{archive_name}-py3-none-any.whl") as archive:
        check_shipping_members(
            {item.filename for item in archive.infolist() if not item.is_dir()}, wheel_files
        )
    sdist_files = (
        {f"{backend['module-root']}/{name}" for name in runtime}
        | legal
        | {"PKG-INFO", "pyproject.toml", "pyproject.toml.orig", project["readme"]}
        | {f"contracts/{name}" for name in schemas}
        | {f"skills/eosa-review/{name}" for name in skills}
    )
    with tarfile.open(distributions / f"{archive_name}.tar.gz") as archive:
        check_shipping_members(
            {
                item.name.removeprefix(f"{archive_name}/")
                for item in archive.getmembers()
                if not item.isdir()
            },
            sdist_files,
        )


@pytest.mark.parametrize("project_root", [Path("."), Path("packages/eosa-core")])
def test_distributions_ship_sdist_in_pax_format(distributions: Path, project_root: Path) -> None:
    project = tomllib.loads((ROOT / project_root / "pyproject.toml").read_text())["project"]
    archive_name = f"{project['name'].replace('-', '_')}-{project['version']}"
    check_sdist_pax(distributions / f"{archive_name}.tar.gz")


def test_population_is_the_build_includes() -> None:
    assert population(ROOT)
    check_build_config(ROOT)


@pytest.mark.parametrize("name", population(ROOT))
def test_packaged_contract_links_its_owner_and_ships_its_bytes(
    built: tuple[Path, Path], name: str
) -> None:
    expected = check_source(ROOT, name)
    check_wheel(built[0], name, expected)
    check_sdist(built[1], name, expected)


def test_wheel_ships_no_contract_outside_the_population(built: tuple[Path, Path]) -> None:
    with zipfile.ZipFile(built[0]) as archive:
        shipped = sorted(
            item.filename.removeprefix(WHEEL_DIR)
            for item in archive.infolist()
            if item.filename.startswith(WHEEL_DIR) and not item.is_dir()
        )
    assert shipped == population(ROOT)


def test_skill_population_is_the_build_includes() -> None:
    assert "SKILL.md" in skill_population(ROOT)
    check_skill_build_config(ROOT)


@pytest.mark.parametrize("relative", skill_population(ROOT))
def test_packaged_skill_links_its_owner_and_ships_its_bytes(
    built: tuple[Path, Path], relative: str
) -> None:
    expected = check_skill_source(ROOT, relative)
    check_skill_wheel(built[0], relative, expected)
    check_skill_sdist(built[1], relative, expected)


def test_wheel_ships_no_skill_outside_the_population(built: tuple[Path, Path]) -> None:
    with zipfile.ZipFile(built[0]) as archive:
        shipped = sorted(
            item.filename.removeprefix(WHEEL_SKILL_DIR)
            for item in archive.infolist()
            if item.filename.startswith(WHEEL_SKILL_DIR) and not item.is_dir()
        )
    assert shipped == skill_population(ROOT)


def test_app_wheel_and_sdist_keep_authored_core_requirement(built: tuple[Path, Path]) -> None:
    app = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    requirement = next(
        dependency for dependency in app["dependencies"] if dependency.startswith("eosa-core")
    )
    for artifact in built:
        metadata = BytesParser().parsebytes(read_metadata_bytes(artifact))
        assert metadata["Version"] == app["version"]
        dependencies = metadata.get_all("Requires-Dist") or []
        assert requirement in dependencies
        assert not any(
            item.startswith(("mcp", "mcp-types")) for item in dependencies
        ), "MCP_SDK_RUNTIME_DEPENDENCY"


@pytest.mark.parametrize("project_root", [Path("."), Path("packages/eosa-core")])
def test_built_readmes_are_authored_utf8_and_render_with_usable_links(
    distributions: Path, project_root: Path
) -> None:
    project = tomllib.loads((ROOT / project_root / "pyproject.toml").read_text())["project"]
    authored = (ROOT / project_root / project["readme"]).read_bytes()
    archive_name = f"{project['name'].replace('-', '_')}-{project['version']}"
    for suffix in ("-py3-none-any.whl", ".tar.gz"):
        metadata_bytes = read_metadata_bytes(distributions / f"{archive_name}{suffix}")
        metadata = BytesParser().parsebytes(metadata_bytes)
        assert not any(
            item.startswith("readme-renderer") for item in metadata.get_all("Requires-Dist") or []
        ), "RENDERER_RUNTIME_DEPENDENCY"
        text = _readme_payload(metadata_bytes)
        assert text.encode("utf-8") == authored, "README_METADATA_DIFFERS_FROM_SOURCE"
        _html, rendered = _rendered_readme(text)
        if project_root == Path("."):
            # The former name's logo is retired; no image may still carry that brand.
            assert not any("underwrite" in src for src in rendered.images), "README_OLD_LOGO"


def test_korean_readme_renders_unicode_and_links() -> None:
    source = (ROOT / "README.ko.md").read_text(encoding="utf-8")
    html, _ = _rendered_readme(source)
    assert any("가" <= character <= "힣" for character in html)


def test_readme_metadata_payload_needs_strict_utf8() -> None:
    metadata = b"Metadata-Version: 2.4\nDescription-Content-Type: text/markdown\n\n"
    assert _readme_payload(metadata + "빠른 시작\n".encode()) == "빠른 시작\n"
    with pytest.raises(UnicodeDecodeError):
        _readme_payload(metadata + bytes([0xFF]))


@pytest.mark.parametrize(
    ("markdown", "reason"),
    [
        (
            "[![License](https://img.shields.io/badge/license-blue)](LICENSE)",
            "RELATIVE_README_LINK",
        ),
        ("![logo](assets/logo.png)", "RELATIVE_README_IMAGE"),
        ("[Guide](AGENT_USAGE.md)", "RELATIVE_README_LINK"),
        ("# Guide\n\n[Missing](#absent)", "UNRESOLVED_README_FRAGMENT"),
    ],
)
def test_rendered_readme_rejects_broken_nested_and_relative_targets(
    markdown: str, reason: str
) -> None:
    with pytest.raises(AssertionError, match=reason):
        _rendered_readme(markdown)


def test_rendered_readme_accepts_absolute_badge_and_unicode_fragment() -> None:
    html, rendered = _rendered_readme(
        "# 빠른 시작\n\n[이동](#빠른-시작)\n\n"
        "[![License](https://img.shields.io/badge/license-blue)]"
        "(https://github.com/ntts9990/eosa/blob/main/LICENSE)"
    )
    assert "빠른 시작" in html
    assert "https://github.com/ntts9990/eosa/blob/main/LICENSE" in rendered.links


def _tree(tmp_path: Path, names: tuple[str, ...], includes: tuple[str, ...]) -> Path:
    (tmp_path / OWNERS).mkdir()
    (tmp_path / PACKAGED).mkdir(parents=True)
    for name in names:
        (tmp_path / OWNERS / name).write_bytes(b'{"canonical":"owner"}')
        (tmp_path / PACKAGED / name).symlink_to(Path("../../..") / OWNERS / name)
    listed = ", ".join(f'"{item}"' for item in includes)
    (tmp_path / "pyproject.toml").write_text(
        '[build-system]\nbuild-backend = "uv_build"\n'
        f"[tool.uv.build-backend]\nsource-include = [{listed}]\n"
    )
    return tmp_path


def test_config_guard_accepts_a_linked_included_population(tmp_path: Path) -> None:
    check_build_config(_tree(tmp_path, ("a.schema.json",), ("contracts/a.schema.json",)))


@pytest.mark.parametrize(
    "names,includes",
    [
        # A contracts/ schema the build includes but no _contracts link packages.
        (("a.schema.json",), ("contracts/a.schema.json", "contracts/b.schema.json")),
        # A packaged link whose owner the sdist would not carry.
        (("a.schema.json", "b.schema.json"), ("contracts/a.schema.json",)),
        # A pattern that finds only one of the two files, and one file that two items find.
        (("a.v1.schema.json", "b.schema.json"), ("contracts/a.v*.schema.json",)),
        (("a.v1.schema.json",), ("contracts/a.v*.schema.json", "contracts/a.v1.schema.json")),
    ],
    ids=["included-not-linked", "linked-not-included", "pattern-misses-one", "found-two-times"],
)
def test_config_guard_rejects_an_unpackaged_or_unincluded_schema(
    tmp_path: Path, names: tuple[str, ...], includes: tuple[str, ...]
) -> None:
    with pytest.raises(AssertionError, match="UNLINKED_OR_UNINCLUDED"):
        check_build_config(_tree(tmp_path, names, includes))


@pytest.mark.parametrize(
    "fault", ["missing", "flattened", "hand-copy", "wrong-same-bytes", "dangling"]
)
def test_source_guard_rejects_copies_and_wrong_targets_even_with_equal_bytes(
    tmp_path: Path, fault: str
) -> None:
    name = "a.schema.json"
    owner = tmp_path / OWNERS / name
    owner.parent.mkdir(parents=True)
    owner.write_bytes(b'{"canonical":"owner"}')
    resource = tmp_path / PACKAGED / name
    resource.parent.mkdir(parents=True)
    if fault == "flattened":
        resource.write_text(f"../../../contracts/{name}")
    elif fault == "hand-copy":
        resource.write_bytes(owner.read_bytes())
    elif fault == "wrong-same-bytes":
        owner.with_name("other.json").write_bytes(owner.read_bytes())
        resource.symlink_to("../../../contracts/other.json")
    elif fault == "dangling":
        resource.symlink_to(Path("../../..") / OWNERS / name)
        owner.unlink()
    with pytest.raises(AssertionError):
        check_source(tmp_path, name)


@pytest.mark.parametrize("fault", ["flattened", "symlink"])
def test_archive_guards_reject_link_text_and_link_members(tmp_path: Path, fault: str) -> None:
    name, expected = "a.schema.json", b'{"canonical":"owner"}'
    target = f"../../../contracts/{name}"
    body = target.encode() if fault == "flattened" else expected
    wheel = tmp_path / "negative.whl"
    with zipfile.ZipFile(wheel, "w") as archive:
        info = zipfile.ZipInfo(WHEEL_DIR + name)
        info.external_attr = ((stat.S_IFLNK if fault == "symlink" else stat.S_IFREG) | 0o644) << 16
        archive.writestr(info, body)
    with pytest.raises(AssertionError):
        check_wheel(wheel, name, expected)
    sdist = tmp_path / "negative.tar.gz"
    with tarfile.open(sdist, "w:gz") as archive:
        for path in (OWNERS / name, PACKAGED / name):
            member = tarfile.TarInfo(f"eosa-test/{path}")
            member.size = len(body)
            if fault == "symlink":
                member.type = tarfile.SYMTYPE
                member.linkname = target
            archive.addfile(member, io.BytesIO(body))
    with pytest.raises(AssertionError):
        check_sdist(sdist, name, expected)


@pytest.mark.parametrize("count", [0, 2])
def test_archive_guard_requires_one_resource_member(tmp_path: Path, count: int) -> None:
    name, expected = "a.schema.json", b"{}"
    wheel = tmp_path / "population.whl"
    with zipfile.ZipFile(wheel, "w") as archive:
        for index in range(count):
            info = zipfile.ZipInfo(WHEEL_DIR + name)
            info.external_attr = stat.S_IFREG << 16
            if index:
                with pytest.warns(UserWarning, match="Duplicate name"):
                    archive.writestr(info, expected)
            else:
                archive.writestr(info, expected)
    with pytest.raises(AssertionError, match="^RESOURCE_MEMBER_POPULATION"):
        check_wheel(wheel, name, expected)


def _rewrite_tar_checksum(header: bytearray) -> None:
    header[148:156] = b"        "
    checksum = sum(header[: tarfile.BLOCKSIZE])
    header[148:156] = f"{checksum:06o}\x00 ".encode("ascii")


def _write_synthetic_sdist(
    path: Path,
    tar_format: int,
    member_name: str = "demo-0.0.1/PKG-INFO",
    *,
    member_type: bytes = tarfile.REGTYPE,
    pax_headers: dict[str, str] | None = None,
    global_pax_headers: dict[str, str] | None = None,
) -> Path:
    payload = b"Name: demo\nVersion: 0.0.1\n"
    with tarfile.open(
        path, "w:gz", format=tar_format, pax_headers=global_pax_headers or {}
    ) as archive:
        member = tarfile.TarInfo(member_name)
        member.type = member_type
        member.size = len(payload)
        if pax_headers:
            member.pax_headers = pax_headers
        archive.addfile(member, io.BytesIO(payload))
    return path


@pytest.mark.parametrize(
    ("tar_format", "member_name"),
    [
        (tarfile.PAX_FORMAT, "demo-0.0.1/PKG-INFO"),
        (tarfile.PAX_FORMAT, "demo-0.0.1/" + ("long_segment_" * 9) + "유니코드.txt"),
        (tarfile.USTAR_FORMAT, "demo-0.0.1/PKG-INFO"),
    ],
    ids=["pax-short-ascii", "pax-long-unicode", "pure-ustar"],
)
def test_sdist_pax_check_accepts_pax_and_pure_ustar(
    tmp_path: Path, tar_format: int, member_name: str
) -> None:
    artifact = _write_synthetic_sdist(tmp_path / "valid.tar.gz", tar_format, member_name)
    check_sdist_pax(artifact)


@pytest.mark.parametrize(
    ("member_name", "expected_message"),
    [
        ("demo-0.0.1/PKG-INFO", "ustar  "),
        ("demo-0.0.1/" + ("gnu_long_path_" * 9) + "PKG-INFO", "GNU tar extension typeflag b'L'"),
    ],
    ids=["gnu-short", "gnu-longname-L"],
)
def test_sdist_pax_check_rejects_gnu_tar(
    tmp_path: Path, member_name: str, expected_message: str
) -> None:
    artifact = _write_synthetic_sdist(tmp_path / "gnu.tar.gz", tarfile.GNU_FORMAT, member_name)
    with pytest.raises(AssertionError, match=expected_message):
        check_sdist_pax(artifact)


def test_sdist_pax_check_rejects_v7_tar(tmp_path: Path) -> None:
    artifact = _write_synthetic_sdist(tmp_path / "v7.tar.gz", tarfile.USTAR_FORMAT)
    raw = bytearray(gzip.decompress(artifact.read_bytes()))
    raw[257:265] = b"\x00" * 8
    _rewrite_tar_checksum(raw)
    artifact.write_bytes(gzip.compress(bytes(raw)))
    with pytest.raises(AssertionError, match="tar header identity"):
        check_sdist_pax(artifact)


def test_sdist_pax_check_rejects_contiguous_member(tmp_path: Path) -> None:
    artifact = _write_synthetic_sdist(
        tmp_path / "contiguous.tar.gz", tarfile.PAX_FORMAT, member_type=tarfile.CONTTYPE
    )
    with pytest.raises(AssertionError, match="contiguous member"):
        check_sdist_pax(artifact)


def test_sdist_pax_check_rejects_gnu_sparse_typeflag(tmp_path: Path) -> None:
    artifact = tmp_path / "gnu_sparse.tar.gz"
    header = bytearray(tarfile.BLOCKSIZE)
    header[0:19] = b"demo-0.0.1/PKG-INFO"
    header[100:108] = b"0000644\x00"
    header[108:116] = b"0000000\x00"
    header[116:124] = b"0000000\x00"
    header[124:136] = b"00000000000\x00"
    header[136:148] = b"00000000000\x00"
    header[156:157] = b"S"
    header[257:265] = TAR_PAX_IDENTITY
    _rewrite_tar_checksum(header)
    artifact.write_bytes(gzip.compress(bytes(header) + b"\x00" * (tarfile.BLOCKSIZE * 2)))
    with pytest.raises(AssertionError, match="sparse member|GNU tar extension typeflag"):
        check_sdist_pax(artifact)


def test_sdist_pax_check_rejects_pax_gnu_sparse_headers(tmp_path: Path) -> None:
    artifact = tmp_path / "pax_sparse.tar.gz"
    body = b"Name: demo\nVersion: 0.0.1\n"
    sparse_map = f"1\n0\n{len(body)}\n".encode("ascii").ljust(tarfile.BLOCKSIZE, b"\x00")
    payload = sparse_map + body
    with tarfile.open(artifact, "w:gz", format=tarfile.PAX_FORMAT) as archive:
        member = tarfile.TarInfo("demo-0.0.1/PKG-INFO")
        member.size = len(payload)
        member.pax_headers = {
            "GNU.sparse.major": "1",
            "GNU.sparse.minor": "0",
            "GNU.sparse.name": "demo-0.0.1/PKG-INFO",
            "GNU.sparse.realsize": str(len(body)),
        }
        archive.addfile(member, io.BytesIO(payload))
    with tarfile.open(artifact, "r:gz") as archive:
        assert archive.getmembers()[0].issparse()
    with pytest.raises(AssertionError, match="sparse member"):
        _check_tarfile_members(artifact, 1)
    with pytest.raises(AssertionError, match="sparse member|disallowed PAX header"):
        check_sdist_pax(artifact)


@pytest.mark.parametrize(
    "header_key",
    ["SCHILY.xattr.user.test", "LIBARCHIVE.xattr.user.test", "GNU.dumpdir"],
)
def test_sdist_pax_check_rejects_vendor_and_gnu_pax_headers(
    tmp_path: Path, header_key: str
) -> None:
    artifact = _write_synthetic_sdist(
        tmp_path / "vendor.tar.gz", tarfile.PAX_FORMAT, pax_headers={header_key: "1"}
    )
    with pytest.raises(AssertionError, match="disallowed PAX header"):
        check_sdist_pax(artifact)


def test_sdist_pax_check_rejects_global_vendor_pax_header(tmp_path: Path) -> None:
    artifact = _write_synthetic_sdist(
        tmp_path / "global_vendor.tar.gz",
        tarfile.PAX_FORMAT,
        global_pax_headers={"SCHILY.xattr.user.global": "1"},
    )
    with pytest.raises(AssertionError, match="disallowed PAX header"):
        check_sdist_pax(artifact)


def test_sdist_pax_check_rejects_empty_tar_archive(tmp_path: Path) -> None:
    artifact = tmp_path / "empty.tar.gz"
    with tarfile.open(artifact, "w:gz", format=tarfile.PAX_FORMAT):
        pass
    with pytest.raises(AssertionError, match="empty tar archive"):
        check_sdist_pax(artifact)


def test_sdist_pax_check_rejects_gnu_longname_block_even_with_pax_identity(
    tmp_path: Path,
) -> None:
    artifact = _write_synthetic_sdist(
        tmp_path / "spoofed_L.tar.gz",
        tarfile.GNU_FORMAT,
        "demo-0.0.1/" + ("spoofed_long_path_" * 8) + "PKG-INFO",
    )
    raw = bytearray(gzip.decompress(artifact.read_bytes()))
    offset = 0
    block = tarfile.BLOCKSIZE
    zero_block = b"\x00" * block
    while offset < len(raw):
        chunk = raw[offset : offset + block]
        if bytes(chunk) == zero_block:
            offset += block
            continue
        raw[offset + 257 : offset + 265] = TAR_PAX_IDENTITY
        sub = bytearray(raw[offset : offset + block])
        _rewrite_tar_checksum(sub)
        raw[offset : offset + block] = sub
        size = _parse_tar_size(bytes(sub[124:136]), artifact, offset)
        offset += block + ((size + block - 1) // block) * block
    artifact.write_bytes(gzip.compress(bytes(raw)))
    with pytest.raises(AssertionError, match="GNU tar extension typeflag b'L'"):
        check_sdist_pax(artifact)


def _pax_record(key: str, value: str) -> bytes:
    body = f" {key}={value}\n".encode()
    length = len(body) + len(str(len(body)))
    while len(str(length)) + len(body) != length:
        length = len(str(length)) + len(body)
    return f"{length}".encode("ascii") + body


def _raw_tar_entry(
    name: bytes,
    typeflag: bytes,
    payload: bytes = b"",
    *,
    identity: bytes = TAR_PAX_IDENTITY,
    size_field: bytes | None = None,
) -> bytes:
    header = bytearray(tarfile.BLOCKSIZE)
    header[0 : len(name)] = name
    header[100:108] = b"0000644\x00"
    header[108:116] = b"0000000\x00"
    header[116:124] = b"0000000\x00"
    header[124:136] = (
        size_field if size_field is not None else f"{len(payload):011o}\x00".encode("ascii")
    )
    header[136:148] = b"00000000000\x00"
    header[156:157] = typeflag
    header[257:265] = identity
    _rewrite_tar_checksum(header)
    padded_payload = payload.ljust(_padded_tar_size(len(payload)), b"\x00")
    return bytes(header) + padded_payload


def test_sdist_pax_check_rejects_trailing_nonzero_block_after_eof(tmp_path: Path) -> None:
    artifact = _write_synthetic_sdist(tmp_path / "trailing.tar.gz", tarfile.PAX_FORMAT)
    raw = gzip.decompress(artifact.read_bytes())
    hidden = _raw_tar_entry(b"demo-0.0.1/hidden.py", b"0", b"x = 1\n")
    eof = b"\x00" * (tarfile.BLOCKSIZE * TAR_EOF_ZERO_BLOCKS)
    artifact.write_bytes(gzip.compress(raw + hidden + eof))
    with pytest.raises(AssertionError, match="non-zero block after EOF zero block"):
        check_sdist_pax(artifact)


@pytest.mark.parametrize(
    ("zero_blocks", "expected_message"),
    [
        (1, "expected at least 2 EOF zero blocks"),
        (0, "missing POSIX 2-zero-block EOF marker"),
    ],
    ids=["single-zero-block", "no-zero-blocks"],
)
def test_sdist_pax_check_rejects_incomplete_eof_zero_blocks(
    tmp_path: Path, zero_blocks: int, expected_message: str
) -> None:
    artifact = tmp_path / "short_eof.tar.gz"
    entry = _raw_tar_entry(b"demo-0.0.1/PKG-INFO", b"0", b"Name: demo\n")
    artifact.write_bytes(gzip.compress(entry + b"\x00" * (tarfile.BLOCKSIZE * zero_blocks)))
    with pytest.raises(AssertionError, match=expected_message):
        check_sdist_pax(artifact)


def test_sdist_pax_check_rejects_trailing_global_pax_header_after_last_member(
    tmp_path: Path,
) -> None:
    artifact = tmp_path / "trailing_global_pax.tar.gz"
    member = _raw_tar_entry(b"demo-0.0.1/PKG-INFO", b"0", b"Name: demo\n")
    trailing_global = _raw_tar_entry(
        b"pax_global_header", b"g", _pax_record("SCHILY.xattr.user.trailing", "1")
    )
    eof = b"\x00" * (tarfile.BLOCKSIZE * TAR_EOF_ZERO_BLOCKS)
    artifact.write_bytes(gzip.compress(member + trailing_global + eof))
    with pytest.raises(AssertionError, match="disallowed PAX header"):
        check_sdist_pax(artifact)


def test_sdist_pax_check_rejects_mid_archive_global_pax_header(tmp_path: Path) -> None:
    artifact = tmp_path / "mid_global_pax.tar.gz"
    first = _raw_tar_entry(b"demo-0.0.1/PKG-INFO", b"0", b"Name: demo\n")
    mid_global = _raw_tar_entry(
        b"pax_global_header", b"g", _pax_record("SCHILY.xattr.user.late", "1")
    )
    second = _raw_tar_entry(b"demo-0.0.1/README.md", b"0", b"# demo\n")
    eof = b"\x00" * (tarfile.BLOCKSIZE * TAR_EOF_ZERO_BLOCKS)
    artifact.write_bytes(gzip.compress(first + mid_global + second + eof))
    with pytest.raises(AssertionError, match="disallowed PAX header"):
        _check_tarfile_members(artifact, 2)
    with pytest.raises(AssertionError, match="disallowed PAX header"):
        check_sdist_pax(artifact)


def test_sdist_pax_check_rejects_gnu_base256_size(tmp_path: Path) -> None:
    artifact = tmp_path / "base256_size.tar.gz"
    entry = _raw_tar_entry(
        b"demo-0.0.1/PKG-INFO",
        b"0",
        b"",
        size_field=b"\x80" + (0).to_bytes(11, "big"),
    )
    eof = b"\x00" * (tarfile.BLOCKSIZE * TAR_EOF_ZERO_BLOCKS)
    artifact.write_bytes(gzip.compress(entry + eof))
    with pytest.raises(AssertionError, match="GNU base-256 tar size not allowed"):
        check_sdist_pax(artifact)


@pytest.mark.parametrize(
    "size_field",
    [
        b"-1000\x00\x00\x00\x00\x00\x00\x00",
        b"   -0001000\x00",
        b"+0000000001\x00",
        b"00000_00001\x00",
        b"00000000008\x00",
    ],
    ids=["negative", "leading-space-negative", "plus-sign", "underscore", "non-octal-digit"],
)
def test_parse_tar_size_rejects_signed_and_malformed_octal(
    tmp_path: Path, size_field: bytes
) -> None:
    artifact = tmp_path / "bad_octal.tar.gz"
    with pytest.raises(AssertionError, match="invalid octal tar size"):
        _parse_tar_size(size_field, artifact, 0)
    entry = _raw_tar_entry(b"demo-0.0.1/PKG-INFO", b"0", b"", size_field=size_field)
    eof = b"\x00" * (tarfile.BLOCKSIZE * TAR_EOF_ZERO_BLOCKS)
    artifact.write_bytes(gzip.compress(entry + eof))
    with pytest.raises(AssertionError, match="invalid octal tar size"):
        _check_raw_tar_blocks(artifact)


@pytest.mark.parametrize(
    "typeflag", [b"X", b"3", b"4", b"6"], ids=["solaris-X", "chr", "blk", "fifo"]
)
def test_sdist_pax_check_rejects_disallowed_typeflags(tmp_path: Path, typeflag: bytes) -> None:
    artifact = tmp_path / "bad_typeflag.tar.gz"
    entry = _raw_tar_entry(b"demo-0.0.1/special", typeflag, b"")
    follower = _raw_tar_entry(b"demo-0.0.1/PKG-INFO", b"0", b"Name: demo\n")
    eof = b"\x00" * (tarfile.BLOCKSIZE * TAR_EOF_ZERO_BLOCKS)
    artifact.write_bytes(gzip.compress(entry + follower + eof))
    with pytest.raises(AssertionError, match="disallowed tar typeflag"):
        check_sdist_pax(artifact)


def test_sdist_pax_check_rejects_non_pax_identity_on_pax_x_block(tmp_path: Path) -> None:
    artifact = _write_synthetic_sdist(
        tmp_path / "gnu_x_header.tar.gz",
        tarfile.PAX_FORMAT,
        "demo-0.0.1/" + ("long_segment_" * 9) + "PKG-INFO",
    )
    raw = bytearray(gzip.decompress(artifact.read_bytes()))
    assert raw[156:157] == b"x"
    raw[257:265] = b"ustar  \x00"
    first = bytearray(raw[: tarfile.BLOCKSIZE])
    _rewrite_tar_checksum(first)
    raw[: tarfile.BLOCKSIZE] = first
    artifact.write_bytes(gzip.compress(bytes(raw)))
    with pytest.raises(AssertionError, match="raw tar header identity b'ustar  \\\\x00'"):
        check_sdist_pax(artifact)


def test_sdist_pax_check_accepts_pax_size_override(tmp_path: Path) -> None:
    artifact = tmp_path / "pax_size_override.tar.gz"
    payload = b"Name: demo\nVersion: 0.0.1\n"
    pax_block = _raw_tar_entry(b"PaxHeaders/PKG-INFO", b"x", _pax_record("size", str(len(payload))))
    member_header = _raw_tar_entry(
        b"demo-0.0.1/PKG-INFO",
        b"0",
        b"",
        size_field=b"00000000000\x00",
    )
    padded_payload = payload.ljust(_padded_tar_size(len(payload)), b"\x00")
    second = _raw_tar_entry(b"demo-0.0.1/README.md", b"0", b"# demo\n")
    eof = b"\x00" * (tarfile.BLOCKSIZE * TAR_EOF_ZERO_BLOCKS)
    artifact.write_bytes(gzip.compress(pax_block + member_header + padded_payload + second + eof))
    check_sdist_pax(artifact)


def test_sdist_pax_check_rejects_truncated_tar_stream(tmp_path: Path) -> None:
    artifact = _write_synthetic_sdist(tmp_path / "truncated.tar.gz", tarfile.PAX_FORMAT)
    raw = gzip.decompress(artifact.read_bytes())
    artifact.write_bytes(gzip.compress(raw[:-100]))
    with pytest.raises(AssertionError, match="not a positive multiple of 512"):
        check_sdist_pax(artifact)


TAR_EOF = b"\x00" * (tarfile.BLOCKSIZE * TAR_EOF_ZERO_BLOCKS)
CORRUPT_CHECKSUM = b"000000\x00 "


def _with_checksum_field(entry: bytes, field: bytes) -> bytes:
    return entry[:148] + field + entry[156:]


@pytest.mark.parametrize(
    "case", ["second-member", "mid-x-before-member", "trailing-x", "trailing-g"]
)
def test_sdist_pax_check_rejects_corrupt_checksum_after_first_member(
    tmp_path: Path, case: str
) -> None:
    first = _raw_tar_entry(b"demo-0.0.1/PKG-INFO", b"0", b"Name: demo\n")
    second = _raw_tar_entry(b"demo-0.0.1/README.md", b"0", b"# demo\n")
    pax_x = _raw_tar_entry(b"PaxHeaders/README.md", b"x", _pax_record("comment", "x"))
    pax_g = _raw_tar_entry(b"pax_global_header", b"g", _pax_record("comment", "g"))
    corrupt, follower = {
        "second-member": (second, b""),
        "mid-x-before-member": (pax_x, second),
        "trailing-x": (pax_x, b""),
        "trailing-g": (pax_g, b""),
    }[case]
    artifact = tmp_path / "corrupt_checksum.tar.gz"
    artifact.write_bytes(
        gzip.compress(
            first + _with_checksum_field(corrupt, CORRUPT_CHECKSUM) + follower + TAR_EOF
        )
    )
    with tarfile.open(artifact, "r:gz") as archive:
        assert archive.getnames() == ["demo-0.0.1/PKG-INFO"]
    with pytest.raises(AssertionError, match=f"offset {len(first)}: tar header checksum 0 != "):
        check_sdist_pax(artifact)


@pytest.mark.parametrize(
    ("field", "expected_message"),
    [
        (b"        ", "empty tar header checksum"),
        (b"\x00" * 8, "empty tar header checksum"),
        (b"\x80" + b"\x00" * 7, "GNU base-256 tar checksum not allowed"),
        (b"-00001\x00 ", "invalid octal tar checksum"),
        (b"+00001\x00 ", "invalid octal tar checksum"),
        (b"00_001\x00 ", "invalid octal tar checksum"),
        (b"000008\x00 ", "invalid octal tar checksum"),
    ],
    ids=["spaces", "nuls", "base256", "minus", "plus", "underscore", "non-octal-digit"],
)
def test_sdist_pax_check_rejects_malformed_checksum_field(
    tmp_path: Path, field: bytes, expected_message: str
) -> None:
    entry = _raw_tar_entry(b"demo-0.0.1/PKG-INFO", b"0", b"Name: demo\n")
    artifact = tmp_path / "bad_checksum_field.tar.gz"
    artifact.write_bytes(gzip.compress(_with_checksum_field(entry, field) + TAR_EOF))
    with pytest.raises(AssertionError, match=expected_message):
        check_sdist_pax(artifact)


def test_sdist_pax_check_rejects_signed_byte_checksum(tmp_path: Path) -> None:
    entry = _raw_tar_entry("demo-0.0.1/유니코드.txt".encode(), b"0", b"demo\n")
    header = entry[: tarfile.BLOCKSIZE]
    high_bytes = sum(byte & TAR_BASE256_MASK != 0 for byte in header)
    signed = int(header[148:154], 8) - 256 * high_bytes
    artifact = tmp_path / "signed_checksum.tar.gz"
    artifact.write_bytes(
        gzip.compress(_with_checksum_field(entry, f"{signed:06o}\x00 ".encode()) + TAR_EOF)
    )
    with tarfile.open(artifact, "r:gz") as archive:
        assert len(archive.getmembers()) == 1
    with pytest.raises(AssertionError, match="tar header checksum"):
        check_sdist_pax(artifact)


@pytest.mark.parametrize("typeflag", [b"x", b"g"], ids=["x", "g"])
@pytest.mark.parametrize("with_member", [True, False], ids=["after-member", "no-member"])
def test_sdist_pax_check_rejects_orphan_pax_header(
    tmp_path: Path, typeflag: bytes, with_member: bool
) -> None:
    member = _raw_tar_entry(b"demo-0.0.1/PKG-INFO", b"0", b"Name: demo\n")
    orphan = _raw_tar_entry(b"PaxHeaders/orphan", typeflag, _pax_record("comment", "demo"))
    artifact = tmp_path / "orphan_pax.tar.gz"
    artifact.write_bytes(gzip.compress((member if with_member else b"") + orphan + TAR_EOF))
    with pytest.raises(AssertionError, match=f"orphan PAX header {typeflag!r}"):
        _check_raw_tar_blocks(artifact)
    with pytest.raises(AssertionError, match=f"orphan PAX header {typeflag!r}"):
        check_sdist_pax(artifact)


def test_sdist_pax_check_accepts_x_and_g_headers_before_a_member(tmp_path: Path) -> None:
    first = _raw_tar_entry(b"demo-0.0.1/PKG-INFO", b"0", b"Name: demo\n")
    pax_g = _raw_tar_entry(b"pax_global_header", b"g", _pax_record("comment", "g"))
    pax_x = _raw_tar_entry(b"PaxHeaders/README.md", b"x", _pax_record("comment", "x"))
    second = _raw_tar_entry(b"demo-0.0.1/README.md", b"0", b"# demo\n")
    artifact = tmp_path / "x_and_g.tar.gz"
    artifact.write_bytes(gzip.compress(first + pax_g + pax_x + second + TAR_EOF))
    check_sdist_pax(artifact)


def test_sdist_pax_check_rejects_member_count_mismatch(tmp_path: Path) -> None:
    # tarfile ignores the size of a directory, so it reads this payload as another member.
    hidden = _raw_tar_entry(b"demo-0.0.1/hidden.py", b"0", b"x = 1\n")
    first = _raw_tar_entry(b"demo-0.0.1/PKG-INFO", b"0", b"Name: demo\n")
    directory = _raw_tar_entry(b"demo-0.0.1/src", b"5", hidden)
    artifact = tmp_path / "member_count.tar.gz"
    artifact.write_bytes(gzip.compress(first + directory + TAR_EOF))
    with pytest.raises(AssertionError, match="tarfile reads 3 members, raw tar stream has 2"):
        check_sdist_pax(artifact)


def test_check_tarfile_members_rejects_silent_truncation(tmp_path: Path) -> None:
    first = _raw_tar_entry(b"demo-0.0.1/PKG-INFO", b"0", b"Name: demo\n")
    second = _raw_tar_entry(b"demo-0.0.1/README.md", b"0", b"# demo\n")
    artifact = tmp_path / "silent_truncation.tar.gz"
    artifact.write_bytes(
        gzip.compress(first + _with_checksum_field(second, CORRUPT_CHECKSUM) + TAR_EOF)
    )
    with pytest.raises(AssertionError, match="tarfile reads 1 members, raw tar stream has 2"):
        _check_tarfile_members(artifact, 2)


@pytest.mark.parametrize(
    ("records", "expected_message"),
    [
        (b"8 \xff\xfe=ab\n", "non-UTF-8 PAX key"),
        (b"\xb2 a=b\n", "invalid PAX record length"),
        ("９ a=b\n".encode(), "invalid PAX record length"),
        (b"9" * 5000 + b" a=b\n", "invalid PAX record length"),
        (_pax_record("size", "9" * 5000), "invalid PAX size"),
    ],
    ids=["non-utf8-key", "non-ascii-length", "fullwidth-length", "huge-length", "huge-size"],
)
def test_sdist_pax_check_rejects_undecodable_pax_records(
    tmp_path: Path, records: bytes, expected_message: str
) -> None:
    pax_block = _raw_tar_entry(b"PaxHeaders/PKG-INFO", b"x", records)
    member = _raw_tar_entry(b"demo-0.0.1/PKG-INFO", b"0", b"Name: demo\n")
    artifact = tmp_path / "bad_pax_record.tar.gz"
    artifact.write_bytes(gzip.compress(pax_block + member + TAR_EOF))
    with pytest.raises(AssertionError, match=expected_message):
        check_sdist_pax(artifact)
