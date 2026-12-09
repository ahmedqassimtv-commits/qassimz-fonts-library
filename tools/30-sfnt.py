"""Minimal sfnt reader: just the tables the index needs, with named refusals.

Reads a TrueType/OpenType file far enough to answer: what family is this, what
weight and width does it declare, is it italic, and what does its PostScript
name say. Nothing here rasterises or validates outlines; the index build only
needs the metadata that a font states about itself.

Every refusal is a FontError with a code and a message that names the table and
the reason, so the build tool can report which rule fired.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass


class FontError(Exception):
    """A font file that cannot be read, with a stable code."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


SFNT_TRUETYPE = 0x00010000
SFNT_CFF = 0x4F54544F      # 'OTTO'
SFNT_TRUE = 0x74727565     # 'true' (older Apple)

REQUIRED_TABLES = ("head", "name", "OS/2", "post")

# name IDs the index reads.
NAME_FAMILY = 1
NAME_SUBFAMILY = 2
NAME_UNIQUE = 3
NAME_FULL = 4
NAME_VERSION = 5
NAME_POSTSCRIPT = 6
NAME_TYPOGRAPHIC_FAMILY = 16
NAME_TYPOGRAPHIC_SUBFAMILY = 17

# OS/2 fsSelection bits.
FS_ITALIC = 1 << 0
FS_BOLD = 1 << 5

# head macStyle bits.
MAC_STYLE_BOLD = 1 << 0
MAC_STYLE_ITALIC = 1 << 1


@dataclass(frozen=True)
class TableRef:
    offset: int
    length: int


def _u16(data: bytes, at: int) -> int:
    if at + 2 > len(data):
        raise FontError("table_truncated", f"read past end at byte {at}")
    return struct.unpack_from(">H", data, at)[0]


def _s16(data: bytes, at: int) -> int:
    if at + 2 > len(data):
        raise FontError("table_truncated", f"read past end at byte {at}")
    return struct.unpack_from(">h", data, at)[0]


def _u32(data: bytes, at: int) -> int:
    if at + 4 > len(data):
        raise FontError("table_truncated", f"read past end at byte {at}")
    return struct.unpack_from(">I", data, at)[0]


def read_table_directory(data: bytes) -> dict[str, TableRef]:
    """Parse the sfnt header and table directory."""
    if len(data) < 12:
        raise FontError("not_a_font", f"file is {len(data)} bytes, shorter than an sfnt header")
    version = _u32(data, 0)
    if version not in (SFNT_TRUETYPE, SFNT_CFF, SFNT_TRUE):
        raise FontError(
            "not_a_font",
            f"sfnt version 0x{version:08x} is not TrueType (0x00010000), CFF ('OTTO') or 'true'",
        )
    num_tables = _u16(data, 4)
    if num_tables == 0:
        raise FontError("no_tables", "table directory declares zero tables")
    if 12 + num_tables * 16 > len(data):
        raise FontError(
            "table_directory_truncated",
            f"{num_tables} table records need {12 + num_tables * 16} bytes, file is {len(data)}",
        )
    tables: dict[str, TableRef] = {}
    for index in range(num_tables):
        base = 12 + index * 16
        tag = data[base:base + 4].decode("latin-1")
        offset = _u32(data, base + 8)
        length = _u32(data, base + 12)
        if offset + length > len(data):
            raise FontError(
                "table_out_of_bounds",
                f"table '{tag}' claims bytes {offset}..{offset + length}, file is {len(data)}",
            )
        tables[tag] = TableRef(offset, length)
    for tag in REQUIRED_TABLES:
        if tag not in tables:
            raise FontError("missing_table", f"required table '{tag}' is absent")
    return tables


def _table_bytes(data: bytes, tables: dict[str, TableRef], tag: str) -> bytes:
    ref = tables[tag]
    return data[ref.offset:ref.offset + ref.length]


def read_name_table(data: bytes, tables: dict[str, TableRef]) -> dict[int, str]:
    """Return name_id -> best string, preferring Windows English, then Unicode, then Mac."""
    raw = _table_bytes(data, tables, "name")
    if len(raw) < 6:
        raise FontError("name_table_truncated", "name table is shorter than its header")
    count = _u16(raw, 2)
    string_offset = _u16(raw, 4)
    if 6 + count * 12 > len(raw):
        raise FontError("name_table_truncated", f"{count} name records do not fit in {len(raw)} bytes")

    candidates: dict[int, list[tuple[int, str]]] = {}
    for index in range(count):
        base = 6 + index * 12
        platform = _u16(raw, base)
        encoding = _u16(raw, base + 2)
        language = _u16(raw, base + 4)
        name_id = _u16(raw, base + 6)
        length = _u16(raw, base + 8)
        offset = _u16(raw, base + 10)
        start = string_offset + offset
        end = start + length
        if end > len(raw):
            raise FontError(
                "name_table_truncated",
                f"name record {index} points at {start}..{end}, table is {len(raw)} bytes",
            )
        blob = raw[start:end]
        try:
            if platform == 3:
                text = blob.decode("utf-16-be")
            elif platform == 0:
                text = blob.decode("utf-16-be")
            elif platform == 1 and encoding == 0:
                text = blob.decode("mac-roman")
            else:
                continue
        except UnicodeDecodeError:
            continue
        # Rank: Windows/Unicode English first, then any Windows/Unicode, then Mac.
        if platform == 3 and language == 0x0409:
            rank = 0
        elif platform == 3:
            rank = 1
        elif platform == 0:
            rank = 2
        else:
            rank = 3
        candidates.setdefault(name_id, []).append((rank, text))

    best: dict[int, str] = {}
    for name_id, options in candidates.items():
        options.sort(key=lambda item: item[0])
        best[name_id] = options[0][1]
    return best


@dataclass(frozen=True)
class Os2:
    version: int
    weight_class: int
    width_class: int
    fs_selection: int
    fs_type: int
    vendor_id: str

    @property
    def italic(self) -> bool:
        return bool(self.fs_selection & FS_ITALIC)


@dataclass(frozen=True)
class Head:
    units_per_em: int
    mac_style: int

    @property
    def italic(self) -> bool:
        return bool(self.mac_style & MAC_STYLE_ITALIC)


@dataclass(frozen=True)
class Face:
    """What the index needs from one font file."""

    family: str
    subfamily: str
    typographic_family: str
    typographic_subfamily: str
    full_name: str
    postscript_name: str
    version: str
    weight_class: int
    width_class: int
    italic: bool
    units_per_em: int
    fs_type: int
    vendor_id: str
    is_cff: bool


def read_face(data: bytes) -> Face:
    """Read one face's metadata, refusing anything the index cannot trust."""
    tables = read_table_directory(data)
    names = read_name_table(data, tables)

    for required, label in (
        (NAME_FAMILY, "family (name ID 1)"),
        (NAME_SUBFAMILY, "subfamily (name ID 2)"),
        (NAME_POSTSCRIPT, "PostScript name (name ID 6)"),
    ):
        if not names.get(required):
            raise FontError("name_missing", f"name table has no usable {label}")

    os2_raw = _table_bytes(data, tables, "OS/2")
    if len(os2_raw) < 64:
        raise FontError("os2_table_truncated", f"OS/2 table is {len(os2_raw)} bytes, needs at least 64")
    os2 = Os2(
        version=_u16(os2_raw, 0),
        weight_class=_u16(os2_raw, 4),
        width_class=_u16(os2_raw, 6),
        fs_type=_u16(os2_raw, 8),
        fs_selection=_u16(os2_raw, 62),
        vendor_id=os2_raw[58:62].decode("latin-1"),
    )

    head_raw = _table_bytes(data, tables, "head")
    if len(head_raw) < 54:
        raise FontError("head_table_truncated", f"head table is {len(head_raw)} bytes, needs 54")
    head = Head(units_per_em=_u16(head_raw, 18), mac_style=_u16(head_raw, 44))

    post_raw = _table_bytes(data, tables, "post")
    if len(post_raw) < 32:
        raise FontError("post_table_truncated", f"post table is {len(post_raw)} bytes, needs 32")
    italic_angle = _u32(post_raw, 4)  # Fixed 16.16; read for completeness, not used for the flag.

    if os2.weight_class < 1 or os2.weight_class > 1000:
        raise FontError("weight_out_of_range", f"OS/2 usWeightClass is {os2.weight_class}")
    if head.units_per_em == 0:
        raise FontError("units_per_em_zero", "head unitsPerEm is zero")

    italic = os2.italic or head.italic or italic_angle != 0
    return Face(
        family=names[NAME_FAMILY],
        subfamily=names.get(NAME_SUBFAMILY, ""),
        typographic_family=names.get(NAME_TYPOGRAPHIC_FAMILY, ""),
        typographic_subfamily=names.get(NAME_TYPOGRAPHIC_SUBFAMILY, ""),
        full_name=names.get(NAME_FULL, ""),
        postscript_name=names[NAME_POSTSCRIPT],
        version=names.get(NAME_VERSION, ""),
        weight_class=os2.weight_class,
        width_class=os2.width_class,
        italic=italic,
        units_per_em=head.units_per_em,
        fs_type=os2.fs_type,
        vendor_id=os2.vendor_id,
        is_cff=(tables is not None and "CFF " in tables),
    )
