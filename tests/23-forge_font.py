"""Build minimal sfnt fixtures: exactly the tables the index reads, and nothing else.

These fixtures exist so the refusal rules and the parser can be tested without
shipping a font whose licence we would then have to justify. They are not
installable fonts and are never published: no outlines, one empty glyph, a
minimal cmap. `families/` holds the real releases.

Everything is a pure function of its arguments, so a fixture tree built twice is
byte-identical and the golden index hash is stable.
"""

from __future__ import annotations

import struct

NAME_IDS = {
    "copyright": 0,
    "family": 1,
    "subfamily": 2,
    "unique": 3,
    "full": 4,
    "version": 5,
    "postscript": 6,
    "typographic_family": 16,
    "typographic_subfamily": 17,
}


def _pad4(data: bytes) -> bytes:
    return data + b"\x00" * ((4 - len(data) % 4) % 4)


def _checksum(data: bytes) -> int:
    padded = _pad4(data)
    total = 0
    for offset in range(0, len(padded), 4):
        total = (total + struct.unpack_from(">I", padded, offset)[0]) & 0xFFFFFFFF
    return total


def name_table(records: dict[int, str]) -> bytes:
    """A format-0 name table with one Windows/Unicode/English record per name id."""
    encoded = []
    for name_id in sorted(records):
        text = records[name_id].encode("utf-16-be")
        encoded.append((name_id, text))
    header = struct.pack(">HHH", 0, len(encoded), 6 + 12 * len(encoded))
    string_offset = 6 + 12 * len(encoded)
    directory = b""
    blob = b""
    for name_id, text in encoded:
        directory += struct.pack(">HHHHHH", 3, 1, 0x0409, name_id, len(text), len(blob))
        blob += text
    return header + directory + blob


def os2_table(weight: int, width: int, fs_type: int, italic: bool) -> bytes:
    """OS/2 version 4, 96 bytes, with the fields the index reads filled in."""
    data = bytearray(96)
    struct.pack_into(">H", data, 0, 4)              # version
    struct.pack_into(">h", data, 2, 500)            # xAvgCharWidth
    struct.pack_into(">H", data, 4, weight)         # usWeightClass
    struct.pack_into(">H", data, 6, width)          # usWidthClass
    struct.pack_into(">H", data, 8, fs_type)        # fsType
    data[32:42] = bytes([2, 0, 5, 3, 0, 0, 0, 0, 0, 0])  # PANOSE
    data[58:62] = b"TEST"                            # achVendID
    fs_selection = 0
    if italic:
        fs_selection |= 1 << 0
    else:
        fs_selection |= 1 << 6                      # REGULAR
    struct.pack_into(">H", data, 62, fs_selection)
    struct.pack_into(">H", data, 64, 0x0020)        # usFirstCharIndex
    struct.pack_into(">H", data, 66, 0xFFFF)        # usLastCharIndex
    struct.pack_into(">h", data, 68, 800)           # sTypoAscender
    struct.pack_into(">h", data, 70, -200)          # sTypoDescender
    struct.pack_into(">h", data, 72, 0)             # sTypoLineGap
    struct.pack_into(">H", data, 74, 800)           # usWinAscent
    struct.pack_into(">H", data, 76, 200)           # usWinDescent
    struct.pack_into(">h", data, 84, 500)           # sxHeight
    struct.pack_into(">h", data, 86, 700)           # sCapHeight
    return bytes(data)


def head_table(units_per_em: int, italic: bool, bold: bool) -> bytes:
    data = bytearray(54)
    struct.pack_into(">I", data, 0, 0x00010000)     # version
    struct.pack_into(">I", data, 4, 0x00010000)     # fontRevision
    struct.pack_into(">I", data, 12, 0x5F0F3CF5)    # magicNumber
    struct.pack_into(">H", data, 18, units_per_em)
    mac_style = 0
    if bold:
        mac_style |= 1 << 0
    if italic:
        mac_style |= 1 << 1
    struct.pack_into(">H", data, 44, mac_style)
    return bytes(data)


def post_table(italic: bool) -> bytes:
    data = bytearray(32)
    struct.pack_into(">I", data, 0, 0x00030000)     # version 3.0
    struct.pack_into(">i", data, 4, 0x00010000 if italic else 0)  # italicAngle, 16.16
    struct.pack_into(">h", data, 8, -100)           # underlinePosition
    struct.pack_into(">h", data, 10, 50)            # underlineThickness
    return bytes(data)


def hhea_table() -> bytes:
    data = bytearray(36)
    struct.pack_into(">I", data, 0, 0x00010000)
    struct.pack_into(">h", data, 4, 800)            # ascender
    struct.pack_into(">h", data, 6, -200)           # descender
    struct.pack_into(">h", data, 8, 0)              # lineGap
    struct.pack_into(">H", data, 34, 1)             # numberOfHMetrics
    return bytes(data)


def maxp_table() -> bytes:
    return struct.pack(">IH", 0x00010000, 1)


def cmap_table() -> bytes:
    """One format-4 subtable with the mandatory 0xFFFF segment only."""
    seg_count = 1
    subtable = struct.pack(
        ">HHHHHHH",
        4,
        16 + 8 * seg_count,
        0,
        seg_count * 2,
        2,
        0,
        0,
    ) + struct.pack(">HH", 0xFFFF, 0) + struct.pack(">HH", 0xFFFF, 1) + struct.pack(">h", 1)
    header = struct.pack(">HH", 0, 1) + struct.pack(">HHI", 3, 1, 12)
    return header + subtable


def build_font(
    *,
    family: str,
    subfamily: str = "Regular",
    weight: int = 400,
    italic: bool = False,
    typographic_family: str | None = None,
    typographic_subfamily: str | None = None,
    postscript_name: str | None = None,
    version: str = "Version 1.000",
    fs_type: int = 0,
    width: int = 5,
    units_per_em: int = 1000,
    copyright_text: str = "Copyright (c) 2026 qassimz fixture",
    omit_tables: tuple[str, ...] = (),
    glyph_payload: bytes = b"",
) -> bytes:
    """Return one minimal sfnt file as bytes."""
    postscript = postscript_name or (family.replace(" ", "") + "-" + subfamily.replace(" ", ""))
    names = {
        NAME_IDS["copyright"]: copyright_text,
        NAME_IDS["family"]: family,
        NAME_IDS["subfamily"]: subfamily,
        NAME_IDS["unique"]: f"{family};{subfamily};{version}",
        NAME_IDS["full"]: f"{family} {subfamily}".strip(),
        NAME_IDS["version"]: version,
        NAME_IDS["postscript"]: postscript,
    }
    if typographic_family:
        names[NAME_IDS["typographic_family"]] = typographic_family
    if typographic_subfamily:
        names[NAME_IDS["typographic_subfamily"]] = typographic_subfamily

    tables: dict[str, bytes] = {
        "head": head_table(units_per_em, italic, weight >= 700),
        "hhea": hhea_table(),
        "maxp": maxp_table(),
        "OS/2": os2_table(weight, width, fs_type, italic),
        "name": name_table(names),
        "post": post_table(italic),
        "cmap": cmap_table(),
        "glyf": glyph_payload,
        "loca": struct.pack(">HH", 0, len(glyph_payload) // 2),
    }
    for tag in omit_tables:
        tables.pop(tag, None)

    tags = sorted(tables)
    num_tables = len(tags)
    search_range = 16 * (2 ** (num_tables.bit_length() - 1)) if num_tables else 0
    entry_selector = num_tables.bit_length() - 1 if num_tables else 0
    range_shift = num_tables * 16 - search_range

    header = struct.pack(">IHHHH", 0x00010000, num_tables, search_range, entry_selector, range_shift)
    directory = b""
    body = b""
    offset = 12 + 16 * num_tables
    for tag in tags:
        payload = tables[tag]
        directory += struct.pack(">4sIII", tag.encode("latin-1"), _checksum(payload), offset, len(payload))
        body += _pad4(payload)
        offset += len(_pad4(payload))
    return header + directory + body
