#!/usr/bin/env python3
"""Reproducible Pebble System Font Pack ("PSFP") generator.

Compiles coredevices/PebbleOS Apache-2.0 `.pbf` bitmap fonts and Apache-2.0
Roboto / Droid Serif `.ttf` fonts into verbatim PFO v3 blobs packed into a
single self-describing, little-endian `"PSFP"` binary container.

PSFP v1 Binary Layout (little-endian, 4-byte aligned):
  Header (12 bytes at offset 0):
    [0..3]   char[4]   magic        = "PSFP" (0x50 0x53 0x46 0x50)
    [4..5]   uint16_t  version      = 1
    [6..7]   uint16_t  entry_count  = number of System Font entries
    [8..11]  uint32_t  reserved     = 0

  Directory Table (entry_count * 40 bytes at offset 12, sorted ascending by ASCII key):
    [0..31]  char[32]  key          = canonical key without RESOURCE_ID_/FONT_KEY_
                                      prefix (e.g. "GOTHIC_14", "LECO_26_BOLD_NUMBERS_AM_PM"),
                                      ASCII NUL-terminated and zero-padded to 32 bytes
    [32..35] uint32_t  offset       = 4-byte-aligned absolute byte offset to PFO v3 blob
    [36..39] uint32_t  length       = exact byte length of PFO v3 blob

  Payload Section (starting at offset 12 + entry_count * 40):
    Verbatim PFO v3 font blobs, each starting at a 4-byte-aligned file offset
    with 0..3 zero padding bytes inserted between blobs as needed.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import itertools
import pathlib
import struct
import sys
import urllib.request

from PIL import ImageFont

PEBBLEOS_REPO = "coredevices/PebbleOS"
PEBBLEOS_COMMIT = "7b70f00da5892d048b86a12c74584415994a15b9"
PEBBLEOS_RAW_BASE = f"https://raw.githubusercontent.com/{PEBBLEOS_REPO}/{PEBBLEOS_COMMIT}"

PSFP_MAGIC = b"PSFP"
PSFP_VERSION = 1
PSFP_HEADER_SIZE = 12
PSFP_ENTRY_SIZE = 40
PSFP_KEY_BYTES = 32

PFO_VERSION_3 = 3
PFO_HDR_SIZE = 10
PFO_FEAT_OFFSET_16 = 0x01
PFO_FEAT_RLE4 = 0x02
PFO_MAX_GLYPH_BYTES = 1024
WILDCARD_CP = 0x25AF

FULL_TEXT_CPS = frozenset(range(0x20, 0x7F)) | frozenset(
    (0x00B0, 0x2013, 0x2014, 0x2026, 0x2022, WILDCARD_CP)
)
NUMERIC_CPS = frozenset(ord(c) for c in " 0123456789:.,-+/%") | frozenset(
    (0x00B0, 0x2026, WILDCARD_CP)
)
NUMERIC_AMPM_CPS = NUMERIC_CPS | frozenset(ord(c) for c in "AMPamp")


@dataclass(frozen=True)
class FontSpec:
    key: str
    kind: str  # "pbf" or "ttf"
    relpath: str
    subset: str  # "full_text", "pbf_all", "numeric", "numeric_ampm"
    ttf_size: int = 0
    compact: bool = True
    supplement_ttf: str | None = None


@dataclass(frozen=True)
class Glyph:
    width: int
    height: int
    offset_left: int
    offset_top: int
    horiz_advance: int
    bits: tuple[int, ...]  # row-major 0/1 pixels, len == width * height


# Complete public Pebble SDK 3/4 System Font catalog (30 keys; excludes AGENCY_FB_*).
FONT_CATALOG: tuple[FontSpec, ...] = (
    # Gothic (11)
    FontSpec("GOTHIC_09", "pbf", "pebble/resources/normal/base/pbf/GOTHIC_09.pbf", "full_text"),
    FontSpec("GOTHIC_14", "pbf", "pebble/resources/common/base/pbf/GOTHIC_14.pbf", "full_text"),
    FontSpec(
        "GOTHIC_14_BOLD", "pbf", "pebble/resources/normal/base/pbf/GOTHIC_14_BOLD.pbf", "full_text"
    ),
    FontSpec("GOTHIC_18", "pbf", "pebble/resources/normal/base/pbf/GOTHIC_18.pbf", "full_text"),
    FontSpec(
        "GOTHIC_18_BOLD", "pbf", "pebble/resources/common/base/pbf/GOTHIC_18_BOLD.pbf", "full_text"
    ),
    FontSpec("GOTHIC_24", "pbf", "pebble/resources/common/base/pbf/GOTHIC_24.pbf", "full_text"),
    FontSpec(
        "GOTHIC_24_BOLD", "pbf", "pebble/resources/normal/base/pbf/GOTHIC_24_BOLD.pbf", "full_text"
    ),
    FontSpec("GOTHIC_28", "pbf", "pebble/resources/normal/base/pbf/GOTHIC_28.pbf", "full_text"),
    FontSpec(
        "GOTHIC_28_BOLD", "pbf", "pebble/resources/normal/base/pbf/GOTHIC_28_BOLD.pbf", "full_text"
    ),
    FontSpec(
        "GOTHIC_36",
        "pbf",
        "pebble/resources/normal/base/pbf/GOTHIC_36.pbf",
        "full_text",
        compact=False,
    ),
    FontSpec(
        "GOTHIC_36_BOLD",
        "pbf",
        "pebble/resources/common/base/pbf/GOTHIC_36_BOLD.pbf",
        "full_text",
        compact=False,
    ),
    # Bitham (7)
    FontSpec(
        "BITHAM_18_LIGHT_SUBSET",
        "pbf",
        "pebble/resources/normal/base/pbf/BITHAM_18_LIGHT_SUBSET.pbf",
        "pbf_all",
    ),
    FontSpec(
        "BITHAM_30_BLACK", "pbf", "pebble/resources/normal/base/pbf/BITHAM_30_BLACK.pbf", "full_text"
    ),
    FontSpec(
        "BITHAM_34_LIGHT_SUBSET",
        "pbf",
        "pebble/resources/normal/base/pbf/BITHAM_34_LIGHT_SUBSET.pbf",
        "pbf_all",
    ),
    FontSpec(
        "BITHAM_34_MEDIUM_NUMBERS",
        "pbf",
        "pebble/resources/normal/base/pbf/BITHAM_34_MEDIUM_NUMBERS.pbf",
        "pbf_all",
    ),
    FontSpec(
        "BITHAM_42_BOLD", "pbf", "pebble/resources/normal/base/pbf/BITHAM_42_BOLD.pbf", "full_text"
    ),
    FontSpec(
        "BITHAM_42_LIGHT", "pbf", "pebble/resources/normal/base/pbf/BITHAM_42_LIGHT.pbf", "full_text"
    ),
    FontSpec(
        "BITHAM_42_MEDIUM_NUMBERS",
        "pbf",
        "pebble/resources/normal/base/pbf/BITHAM_42_MEDIUM_NUMBERS.pbf",
        "pbf_all",
    ),
    # LECO (9)
    FontSpec(
        "LECO_20_BOLD_NUMBERS",
        "pbf",
        "pebble/resources/normal/base/pbf/LECO_20_BOLD_NUMBERS.pbf",
        "numeric_ampm",
    ),
    FontSpec(
        "LECO_26_BOLD_NUMBERS_AM_PM",
        "pbf",
        "pebble/resources/normal/base/pbf/LECO_26_BOLD_NUMBERS_AM_PM.pbf",
        "numeric_ampm",
    ),
    FontSpec(
        "LECO_28_LIGHT_NUMBERS",
        "pbf",
        "pebble/resources/normal/base/pbf/LECO_28_LIGHT_NUMBERS.pbf",
        "numeric_ampm",
    ),
    FontSpec(
        "LECO_32_BOLD_NUMBERS",
        "pbf",
        "pebble/resources/normal/base/pbf/LECO_32_BOLD_NUMBERS.pbf",
        "numeric_ampm",
    ),
    FontSpec(
        "LECO_36_BOLD_NUMBERS",
        "pbf",
        "pebble/resources/normal/base/pbf/LECO_36_BOLD_NUMBERS.pbf",
        "numeric_ampm",
    ),
    FontSpec(
        "LECO_38_BOLD_NUMBERS",
        "pbf",
        "pebble/resources/normal/base/pbf/LECO_38_BOLD_NUMBERS.pbf",
        "numeric_ampm",
    ),
    FontSpec(
        "LECO_42_NUMBERS",
        "pbf",
        "pebble/resources/normal/base/pbf/LECO_42_NUMBERS.pbf",
        "numeric_ampm",
    ),
    FontSpec(
        "LECO_60_REGULAR_NUMBERS",
        "pbf",
        "pebble/resources/normal/base/pbf/LECO_60_NUMBERS_AM_PM.pbf",
        "numeric_ampm",
        compact=False,
    ),
    FontSpec(
        "LECO_60_BOLD_NUMBERS",
        "pbf",
        "pebble/resources/normal/base/pbf/LECO_60_BOLD_NUMBERS_AM_PM.pbf",
        "numeric_ampm",
        compact=False,
    ),
    # Roboto & Droid Serif (3)
    FontSpec(
        "ROBOTO_CONDENSED_21",
        "ttf",
        "pebble/resources/normal/base/ttf/Roboto-Condensed.ttf",
        "full_text",
        ttf_size=21,
    ),
    FontSpec(
        "ROBOTO_BOLD_SUBSET_49",
        "ttf",
        "pebble/resources/normal/base/ttf/Roboto-Bold.ttf",
        "numeric",
        ttf_size=49,
    ),
    FontSpec(
        "DROID_SERIF_28_BOLD",
        "pbf",
        "pebble/resources/normal/base/pbf/DROID_SERIF_28_BOLD.pbf",
        "full_text",
        ttf_size=28,
        supplement_ttf="pebble/resources/normal/base/ttf/DroidSerif-Bold.ttf",
    ),
)

# Pinned SHA-256 digests for upstream coredevices/PebbleOS @ 7b70f00da5892d048b86a12c74584415994a15b9.
UPSTREAM_SHA256: dict[str, str] = {
    "pebble/resources/common/base/pbf/GOTHIC_14.pbf": "a8e82f9182d61198dbf52190c8192c678bec37acc5cd392a64765eeada30c224",
    "pebble/resources/common/base/pbf/GOTHIC_18_BOLD.pbf": "f7ce213bf3d29018ed1168d47e3469f2c71438d4309d6281db9582aca84bd9da",
    "pebble/resources/common/base/pbf/GOTHIC_24.pbf": "27fe5b315638be1a5b187ba81d27bf98d19e43a73cd798253eefdbfee862a72b",
    "pebble/resources/common/base/pbf/GOTHIC_36_BOLD.pbf": "84961a2328d27ab22dabd8897af9c4ded18cd3787c4d07a72aacd34fdeedbf82",
    "pebble/resources/normal/base/pbf/GOTHIC_09.pbf": "492b6f0dcbef6bea74a7340f0794f0d11b5da0e62510dd914aaa5b84a74ba647",
    "pebble/resources/normal/base/pbf/GOTHIC_14_BOLD.pbf": "2a177a0f20a7cbf01c0af6e523514ff3773070525a89d5bf72b4ec19a9f30584",
    "pebble/resources/normal/base/pbf/GOTHIC_18.pbf": "8beeca139ad28f24cde3feaeaedbd6fe73b8f443f32bf4d6088c9ac536b43339",
    "pebble/resources/normal/base/pbf/GOTHIC_24_BOLD.pbf": "b5332e573999b539cf6dcfcabc8dfb4766b852f1355d50829e7d1f404fcfdc11",
    "pebble/resources/normal/base/pbf/GOTHIC_28.pbf": "9baf8662b43ee06db5adb1eea4755bff7ed5ff607f0a3fdc080f739408e83156",
    "pebble/resources/normal/base/pbf/GOTHIC_28_BOLD.pbf": "471dfa583b81e43c1747b2ecb7e31efea90f7d0e0e2cbb11a0ac651cf4c315fd",
    "pebble/resources/normal/base/pbf/GOTHIC_36.pbf": "0979324efd0c48199e3c605a4b0262b97e5863fd1b6286b69b4c0d448402d48f",
    "pebble/resources/normal/base/pbf/BITHAM_18_LIGHT_SUBSET.pbf": "fb75087578e59ef1e46f1cd2d852fc2ae2806aec8dfa5f3af37ab856175fa2d8",
    "pebble/resources/normal/base/pbf/BITHAM_30_BLACK.pbf": "08d17b31cdeda603e855d359226a031f376dc3697e363a0beedbd3a6715a15fe",
    "pebble/resources/normal/base/pbf/BITHAM_34_LIGHT_SUBSET.pbf": "ac941f81169b9ee4e8da468754f80ff9bc41510cd045ab6a5437a3e08743c3c4",
    "pebble/resources/normal/base/pbf/BITHAM_34_MEDIUM_NUMBERS.pbf": "eb64d4c49b8b6a4d5b5ab1c8e1236bfc2f58c2f92e5cbd0d687d9745b2645d3b",
    "pebble/resources/normal/base/pbf/BITHAM_42_BOLD.pbf": "f0cd728188079573331c73c5d3f52bd9513f576ed9c2fc7250d2abe72092cff3",
    "pebble/resources/normal/base/pbf/BITHAM_42_LIGHT.pbf": "fd2dabe96b0d7659e9d9168383cef2ec9577dbefe48e40127280c433251f9639",
    "pebble/resources/normal/base/pbf/BITHAM_42_MEDIUM_NUMBERS.pbf": "acfe9d85d94ad018aa8ac1683c0715c6271241b4f9d068d4a98b52d2f3b2dbcb",
    "pebble/resources/normal/base/pbf/DROID_SERIF_28_BOLD.pbf": "fd4b11662ec05a03388d2be80e036e926627a2c20dd1dbdb8e76b6597e7419f2",
    "pebble/resources/normal/base/pbf/LECO_20_BOLD_NUMBERS.pbf": "13d426c5fa801aeb88046ac8e02c5118cd1c58e17c528bf19af1eec9ccd8988c",
    "pebble/resources/normal/base/pbf/LECO_26_BOLD_NUMBERS_AM_PM.pbf": "f5ff48eac163e703c14fe32a3ff826d3e75c91bfc2b406ba30815b3765ecf73c",
    "pebble/resources/normal/base/pbf/LECO_28_LIGHT_NUMBERS.pbf": "c139563783d0933745998345627638cf290c944362b640d20ea93252ce857e2a",
    "pebble/resources/normal/base/pbf/LECO_32_BOLD_NUMBERS.pbf": "7a3a036bfe52544f69d3d671c3e3697232c17492f2e21296f0fa4a95c1281cd6",
    "pebble/resources/normal/base/pbf/LECO_36_BOLD_NUMBERS.pbf": "bf0036f724eb016a77e152e5673f8f33a998445d5e11c3fcc265fec87617735e",
    "pebble/resources/normal/base/pbf/LECO_38_BOLD_NUMBERS.pbf": "1a133d814b4292685c588b5eb58c22aa5fbc1b0b2524272e6839f87989b430e4",
    "pebble/resources/normal/base/pbf/LECO_42_NUMBERS.pbf": "9ca724237ff7edbfc2e7b42f04b894181f88b115e4ffa41972ded743dad4012a",
    "pebble/resources/normal/base/pbf/LECO_60_NUMBERS_AM_PM.pbf": "36f94ada4365f62fe6dd80c189922152329e7788c73b971078b68eec0f50d1a6",
    "pebble/resources/normal/base/pbf/LECO_60_BOLD_NUMBERS_AM_PM.pbf": "00e1f8177b2aec448cf17d0b86efba2e61abaa0f2f7054d5628a15b3d513c260",
    "pebble/resources/normal/base/ttf/Roboto-Condensed.ttf": "2af71369b6e1ab597407c5d720ca6e3fcf33554762c14953aa21dbb8667c55f0",
    "pebble/resources/normal/base/ttf/Roboto-Bold.ttf": "deb990e241954e1af87c6033d40a76cf0f48e0d112541794526051ac4a3ee2c8",
    "pebble/resources/normal/base/ttf/DroidSerif-Bold.ttf": "c746c6383a03effbcad6ccb028e4b39e87071ff1a146a24fb2110a23e05776bb",
}


def _clamp_i8(val: int) -> int:
    return max(-128, min(127, val))


def _synthesize_wildcard_glyph(max_height: int) -> Glyph:
    """Create a hollow vertical rectangle wildcard glyph scaled to max_height."""
    h = max(6, min(max_height, max(8, int(round(max_height * 0.72)))))
    w = max(4, min(28, int(round(h * 0.55))))
    border = max(1, min(3, h // 12))
    bits = []
    for y in range(h):
        for x in range(w):
            is_edge = x < border or x >= (w - border) or y < border or y >= (h - border)
            bits.append(1 if is_edge else 0)
    off_top = _clamp_i8(max_height - h)
    adv = _clamp_i8(w + max(1, border))
    return Glyph(width=w, height=h, offset_left=1, offset_top=off_top, horiz_advance=adv, bits=tuple(bits))


def _decode_rle4(raw: bytes, width: int, units: int) -> tuple[int, tuple[int, ...]]:
    pixels: list[int] = []
    for u in range(units):
        byte = raw[u >> 1]
        nib = (byte & 0x0F) if ((u & 1) == 0) else ((byte >> 4) & 0x0F)
        sym = (nib >> 3) & 1
        run = (nib & 0x07) + 1
        pixels.extend([sym] * run)
    if width == 0 or len(pixels) % width != 0:
        raise ValueError(f"RLE4 pixel count {len(pixels)} not divisible by width {width}")
    return len(pixels) // width, tuple(pixels)


def decode_pbf(data: bytes) -> tuple[int, int, dict[int, Glyph]]:
    """Decode an upstream Pebble .pbf (PFO v2/v3) binary into Glyph descriptors."""
    if len(data) < 8:
        raise ValueError(f"PBF too short ({len(data)} bytes)")
    version, max_height, num_glyphs, wildcard_cp = struct.unpack_from("<BBHH", data, 0)
    if version == 2:
        ht_size, cp_bytes = struct.unpack_from("<BB", data, 6)
        hdr_size = 8
        features = 0
    elif version == 3:
        if len(data) < 10:
            raise ValueError("PBF v3 header truncated")
        ht_size, cp_bytes, hdr_size, features = struct.unpack_from("<BBBB", data, 6)
    else:
        raise ValueError(f"Unsupported PBF version {version}")

    if features & ~0x03:
        raise ValueError(f"Unsupported PBF features {features:#x}")
    if ht_size == 0 or cp_bytes not in (2, 4) or hdr_size < 8:
        raise ValueError("Invalid PBF header fields")

    offset_bytes = 2 if (features & PFO_FEAT_OFFSET_16) else 4
    entry_size = cp_bytes + offset_bytes
    ot_offset = hdr_size + ht_size * 4
    gt_offset = ot_offset + num_glyphs * entry_size
    if gt_offset > len(data):
        raise ValueError("PBF truncated before glyph table")

    glyphs: dict[int, Glyph] = {}
    for bucket in range(ht_size):
        _, count, bucket_off = struct.unpack_from("<BBH", data, hdr_size + bucket * 4)
        for i in range(count):
            pos = ot_offset + bucket_off + i * entry_size
            cp = struct.unpack_from("<H" if cp_bytes == 2 else "<I", data, pos)[0]
            goff = struct.unpack_from("<H" if offset_bytes == 2 else "<I", data, pos + cp_bytes)[0]
            gpos = gt_offset + goff
            w, h_or_u, off_left, off_top, adv = struct.unpack_from("<BBbbb", data, gpos)
            dpos = gpos + 5
            if w == 0 or h_or_u == 0:
                glyphs[cp] = Glyph(0, 0, off_left, off_top, adv, ())
            elif features & PFO_FEAT_RLE4:
                need = (h_or_u + 1) // 2
                h, bits = _decode_rle4(data[dpos : dpos + need], w, h_or_u)
                glyphs[cp] = Glyph(w, h, off_left, off_top, adv, bits)
            else:
                need = (w * h_or_u + 7) // 8
                raw = data[dpos : dpos + need]
                bits = tuple((raw[idx >> 3] >> (idx & 7)) & 1 for idx in range(w * h_or_u))
                glyphs[cp] = Glyph(w, h_or_u, off_left, off_top, adv, bits)
    return max_height, wildcard_cp, glyphs


def rasterize_ttf_char(font: ImageFont.FreeTypeFont, max_height: int, cp: int) -> Glyph:
    """Rasterize one codepoint with Pillow/FreeType matching PebbleOS fontgen.py metrics."""
    ch = chr(cp)
    ascent, _ = font.getmetrics()
    mask, (ox, oy) = font.getmask2(ch, mode="1")
    mw, mh = mask.size
    adv = _clamp_i8(int(round(font.getlength(ch))))
    if mw == 0 or mh == 0:
        return Glyph(0, 0, 0, _clamp_i8(max_height), adv, ())

    rows = [[1 if mask.getpixel((x, y)) else 0 for x in range(mw)] for y in range(mh)]
    non_empty_rows = [y for y in range(mh) if any(rows[y])]
    if not non_empty_rows:
        return Glyph(0, 0, 0, _clamp_i8(max_height), adv, ())
    y0, y1 = non_empty_rows[0], non_empty_rows[-1] + 1
    non_empty_cols = [x for x in range(mw) if any(rows[y][x] for y in range(y0, y1))]
    x0, x1 = non_empty_cols[0], non_empty_cols[-1] + 1

    w = x1 - x0
    h = y1 - y0
    off_left = _clamp_i8(ox + x0)
    off_top = _clamp_i8((max_height - ascent) + oy + y0)
    bits = tuple(rows[y][x] for y in range(y0, y1) for x in range(x0, x1))
    return Glyph(w, h, off_left, off_top, adv, bits)


def rasterize_ttf_subset(ttf_path: pathlib.Path, size: int, codepoints: frozenset[int]) -> tuple[int, dict[int, Glyph]]:
    """Rasterize a subset of codepoints from a TrueType font."""
    font = ImageFont.truetype(str(ttf_path), size)
    glyphs: dict[int, Glyph] = {}
    for cp in sorted(codepoints):
        if cp == WILDCARD_CP:
            glyphs[cp] = _synthesize_wildcard_glyph(size)
        else:
            glyphs[cp] = rasterize_ttf_char(font, size, cp)
    return size, glyphs


def _encode_rle4(bits: tuple[int, ...]) -> tuple[bytes, int]:
    if not bits:
        return b"", 0
    units: list[tuple[int, int]] = []
    for sym, grp in itertools.groupby(bits):
        rem = sum(1 for _ in grp)
        while rem > 0:
            run = min(rem, 8)
            units.append((sym, run))
            rem -= run
    num_units = len(units)
    if num_units % 2 == 1:
        units.append((0, 1))
    out = bytearray()
    for i in range(0, len(units), 2):
        s0, l0 = units[i]
        s1, l1 = units[i + 1]
        out.append((s0 << 3) | (l0 - 1) | (s1 << 7) | ((l1 - 1) << 4))
    return bytes(out), num_units


def _encode_plain_bits(bits: tuple[int, ...]) -> bytes:
    if not bits:
        return b""
    buf = bytearray((len(bits) + 7) // 8)
    for idx, bit in enumerate(bits):
        if bit:
            buf[idx >> 3] |= 1 << (idx & 7)
    return bytes(buf)


def _choose_hash_table_size(num_glyphs: int) -> int:
    if num_glyphs >= 40:
        return 61
    if num_glyphs >= 18:
        return 29
    return 17


def encode_pfo_v3(max_height: int, glyphs: dict[int, Glyph], wildcard_cp: int = WILDCARD_CP) -> bytes:
    """Encode glyphs into a deterministic PFO v3 blob compatible with pebble_font.c.

    Uses FEATURE_OFFSET_16 | FEATURE_RLE4 whenever every glyph fits within 255
    RLE4 units and 1024 payload bytes, falling back cleanly to plain 1-bit PFO v3
    with FEATURE_OFFSET_16 otherwise.
    """
    if not glyphs:
        raise ValueError("Cannot encode empty font")
    if max_height <= 0 or max_height > 255:
        raise ValueError(f"Invalid max_height {max_height}")

    sorted_cps = sorted(glyphs.keys())
    rle_encoded: dict[int, tuple[bytes, int]] = {}
    can_rle4 = True
    for cp in sorted_cps:
        g = glyphs[cp]
        if g.width > 255 or g.height > 255:
            raise ValueError(f"Glyph {cp:#x} dimensions {g.width}x{g.height} exceed uint8")
        if g.width > 0 and g.height > 0:
            raw, num_units = _encode_rle4(g.bits)
            if num_units > 255 or len(raw) > PFO_MAX_GLYPH_BYTES:
                can_rle4 = False
                break
            rle_encoded[cp] = (raw, num_units)
        else:
            rle_encoded[cp] = (b"", 0)

    # Deduplicate identical glyph blobs while preserving deterministic order.
    glyph_table = bytearray(b"\x00\x00\x00\x00")
    blob_offsets: dict[bytes, int] = {}
    cp_offsets: list[tuple[int, int]] = []
    for cp in sorted_cps:
        g = glyphs[cp]
        if g.width == 0 or g.height == 0:
            payload = b""
            h_or_u = 0
            w = 0
        elif can_rle4:
            payload, h_or_u = rle_encoded[cp]
            w = g.width
        else:
            payload = _encode_plain_bits(g.bits)
            if len(payload) > PFO_MAX_GLYPH_BYTES:
                raise ValueError(
                    f"Glyph {cp:#x} plain payload {len(payload)} B exceeds {PFO_MAX_GLYPH_BYTES} B"
                )
            h_or_u = g.height
            w = g.width

        entry_blob = (
            struct.pack("<BBbbb", w, h_or_u, g.offset_left, g.offset_top, g.horiz_advance)
            + payload
        )
        goff = blob_offsets.get(entry_blob)
        if goff is None:
            goff = len(glyph_table)
            blob_offsets[entry_blob] = goff
            glyph_table += entry_blob
        cp_offsets.append((cp, goff))

    cp_bytes = 2 if max(sorted_cps) <= 0xFFFF else 4
    use_offset_16 = len(glyph_table) < 65536
    offset_bytes = 2 if use_offset_16 else 4
    features = (PFO_FEAT_OFFSET_16 if use_offset_16 else 0) | (PFO_FEAT_RLE4 if can_rle4 else 0)

    ht_size = _choose_hash_table_size(len(cp_offsets))
    buckets: list[list[tuple[int, int]]] = [[] for _ in range(ht_size)]
    for cp, goff in cp_offsets:
        buckets[cp % ht_size].append((cp, goff))

    entry_size = cp_bytes + offset_bytes
    entry_fmt = "<" + ("H" if cp_bytes == 2 else "I") + ("H" if offset_bytes == 2 else "I")

    hash_table = bytearray()
    offset_table = bytearray()
    acc = 0
    for b_idx, items in enumerate(buckets):
        if len(items) > 255:
            raise ValueError(f"Hash bucket {b_idx} overflow ({len(items)} items)")
        if acc > 65535:
            raise ValueError(f"Offset table bucket offset {acc} exceeds uint16")
        hash_table += struct.pack("<BBH", b_idx, len(items), acc)
        for cp, goff in items:
            offset_table += struct.pack(entry_fmt, cp, goff)
        acc += len(items) * entry_size

    header = struct.pack(
        "<BBHHBBBB",
        PFO_VERSION_3,
        max_height,
        len(cp_offsets),
        wildcard_cp,
        ht_size,
        cp_bytes,
        PFO_HDR_SIZE,
        features,
    )
    return bytes(header + hash_table + offset_table + glyph_table)


def verify_pfo_v3(blob: bytes, font_key: str) -> None:
    """Verify every generated PFO v3 blob against runtime/core/src/pebble_font.c rules."""
    if len(blob) < PFO_HDR_SIZE:
        raise ValueError(f"{font_key}: PFO blob too short ({len(blob)} B)")
    ver, max_h, num_g, wild, ht_sz, cp_b, hdr_sz, feat = struct.unpack_from("<BBHHBBBB", blob, 0)
    if ver != PFO_VERSION_3 or hdr_sz < PFO_HDR_SIZE or ht_sz == 0 or cp_b not in (2, 4):
        raise ValueError(f"{font_key}: invalid PFO v3 header")
    if feat & ~0x03:
        raise ValueError(f"{font_key}: unsupported PFO features {feat:#x}")
    off_b = 2 if (feat & PFO_FEAT_OFFSET_16) else 4
    ent_sz = cp_b + off_b
    ot_off = hdr_sz + ht_sz * 4
    gt_off = ot_off + num_g * ent_sz
    if gt_off > len(blob):
        raise ValueError(f"{font_key}: truncated before glyph table")

    seen: set[int] = set()
    for b in range(ht_sz):
        hval, cnt, boff = struct.unpack_from("<BBH", blob, hdr_sz + b * 4)
        if hval != b:
            raise ValueError(f"{font_key}: bucket {b} has hash_val {hval}")
        for i in range(cnt):
            rel = ot_off + boff + i * ent_sz
            if rel + ent_sz > gt_off:
                raise ValueError(f"{font_key}: offset table out of bounds")
            cp = struct.unpack_from("<H" if cp_b == 2 else "<I", blob, rel)[0]
            if cp % ht_sz != b:
                raise ValueError(f"{font_key}: cp {cp:#x} in wrong bucket {b}")
            goff = struct.unpack_from("<H" if off_b == 2 else "<I", blob, rel + cp_b)[0]
            gpos = gt_off + goff
            if gpos + 5 > len(blob):
                raise ValueError(f"{font_key}: glyph header out of bounds for cp {cp:#x}")
            w, h_or_u, _, _, _ = struct.unpack_from("<BBbbb", blob, gpos)
            dpos = gpos + 5
            avail = len(blob) - dpos
            if w > 0 and h_or_u > 0:
                if feat & PFO_FEAT_RLE4:
                    need = (h_or_u + 1) // 2
                    if need > PFO_MAX_GLYPH_BYTES or need > avail:
                        raise ValueError(f"{font_key}: RLE4 glyph {cp:#x} exceeds buffer ({need})")
                    _decode_rle4(blob[dpos : dpos + need], w, h_or_u)
                else:
                    need = (w * h_or_u + 7) // 8
                    if need > PFO_MAX_GLYPH_BYTES or need > avail:
                        raise ValueError(f"{font_key}: plain glyph {cp:#x} exceeds buffer ({need})")
            seen.add(cp)
    if len(seen) != num_g:
        raise ValueError(f"{font_key}: decoded {len(seen)} glyphs != header {num_g}")
    if wild not in seen:
        raise ValueError(f"{font_key}: missing wildcard codepoint {wild:#x}")


def pack_psfp(blobs: dict[str, bytes]) -> bytes:
    """Pack canonical key -> PFO v3 blobs into a deterministic PSFP v1 container."""
    sorted_keys = sorted(blobs.keys())
    entry_count = len(sorted_keys)
    dir_end = PSFP_HEADER_SIZE + entry_count * PSFP_ENTRY_SIZE

    directory = bytearray()
    payload = bytearray()
    for key in sorted_keys:
        key_bytes = key.encode("ascii")
        if len(key_bytes) >= PSFP_KEY_BYTES:
            raise ValueError(f"Font key exceeds {PSFP_KEY_BYTES - 1} ASCII bytes: {key}")
        blob = blobs[key]
        if not blob:
            raise ValueError(f"Empty PFO blob for key {key}")
        while len(payload) % 4 != 0:
            payload.append(0)
        offset = dir_end + len(payload)
        directory += struct.pack("<32sII", key_bytes.ljust(PSFP_KEY_BYTES, b"\x00"), offset, len(blob))
        payload += blob

    header = struct.pack("<4sHHI", PSFP_MAGIC, PSFP_VERSION, entry_count, 0)
    return bytes(header + directory + payload)


def _subset_codepoints(name: str) -> frozenset[int] | None:
    if name == "full_text":
        return FULL_TEXT_CPS
    if name == "numeric":
        return NUMERIC_CPS
    if name == "numeric_ampm":
        return NUMERIC_AMPM_CPS
    if name == "pbf_all":
        return None
    raise ValueError(f"Unknown subset mode: {name}")


def _fetch_upstream_file(relpath: str, dest: pathlib.Path) -> None:
    url = f"{PEBBLEOS_RAW_BASE}/{relpath}"
    dest.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(url, timeout=30) as resp:
        data = resp.read()
    expected = UPSTREAM_SHA256.get(relpath)
    if expected is not None:
        actual = hashlib.sha256(data).hexdigest()
        if actual != expected:
            raise RuntimeError(
                f"SHA-256 mismatch for {relpath}: expected {expected}, got {actual}"
            )
    dest.write_bytes(data)


def _ensure_source(sources_dir: pathlib.Path, relpath: str, *, fetch: bool, verify_hashes: bool) -> pathlib.Path:
    path = sources_dir / relpath
    if not path.is_file():
        if fetch:
            _fetch_upstream_file(relpath, path)
        else:
            raise FileNotFoundError(
                f"Missing font source {path} (supply --sources-dir or pass --fetch)"
            )
    if verify_hashes and relpath in UPSTREAM_SHA256:
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
        expected = UPSTREAM_SHA256[relpath]
        if actual != expected:
            raise RuntimeError(
                f"SHA-256 mismatch for {path}: expected {expected}, got {actual}"
            )
    return path


def build_font_blob(
    spec: FontSpec, sources_dir: pathlib.Path, *, fetch: bool = False, verify_hashes: bool = False
) -> bytes:
    src_path = _ensure_source(sources_dir, spec.relpath, fetch=fetch, verify_hashes=verify_hashes)
    keep_cps = _subset_codepoints(spec.subset)

    if spec.kind == "pbf":
        max_h, wild, glyphs = decode_pbf(src_path.read_bytes())
        if keep_cps is not None:
            glyphs = {cp: g for cp, g in glyphs.items() if cp in keep_cps}
        if spec.supplement_ttf is not None and keep_cps is not None:
            supp_path = sources_dir / spec.supplement_ttf
            if fetch and not supp_path.is_file():
                _fetch_upstream_file(spec.supplement_ttf, supp_path)
            if supp_path.is_file():
                missing = [cp for cp in sorted(keep_cps) if cp not in glyphs and cp != WILDCARD_CP]
                if missing:
                    font = ImageFont.truetype(str(supp_path), spec.ttf_size or max_h)
                    for cp in missing:
                        g = rasterize_ttf_char(font, max_h, cp)
                        if g.width > 0 and g.height > 0:
                            glyphs[cp] = g
        if WILDCARD_CP not in glyphs:
            glyphs[WILDCARD_CP] = _synthesize_wildcard_glyph(max_h)
        blob = encode_pfo_v3(max_h, glyphs, wildcard_cp=WILDCARD_CP)
    elif spec.kind == "ttf":
        if keep_cps is None:
            raise ValueError(f"TTF font {spec.key} requires an explicit subset")
        max_h, glyphs = rasterize_ttf_subset(src_path, spec.ttf_size, keep_cps)
        blob = encode_pfo_v3(max_h, glyphs, wildcard_cp=WILDCARD_CP)
    else:
        raise ValueError(f"Unsupported font source kind: {spec.kind}")

    verify_pfo_v3(blob, spec.key)
    return blob


def build_pack(
    sources_dir: pathlib.Path,
    *,
    profile: str = "full",
    fetch: bool = False,
    verify_hashes: bool = False,
) -> bytes:
    if profile not in ("full", "compact"):
        raise ValueError(f"Unsupported profile: {profile}")
    specs = [s for s in FONT_CATALOG if profile == "full" or s.compact]
    blobs = {
        spec.key: build_font_blob(spec, sources_dir, fetch=fetch, verify_hashes=verify_hashes)
        for spec in specs
    }
    return pack_psfp(blobs)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build a deterministic Pebble System Font Pack (.psfp) binary."
    )
    parser.add_argument(
        "--profile",
        choices=("full", "compact"),
        default="full",
        help="Font catalog profile: 'full' (all 30 SDK 3/4 keys) or 'compact' (omits 36px Gothic & 60px LECO).",
    )
    parser.add_argument(
        "--sources-dir",
        type=pathlib.Path,
        required=True,
        help="Directory containing pinned coredevices/PebbleOS font sources.",
    )
    parser.add_argument(
        "--out",
        type=pathlib.Path,
        required=True,
        help="Output path for the generated .psfp binary.",
    )
    parser.add_argument(
        "--fetch",
        action="store_true",
        help=f"Download missing pinned source files from {PEBBLEOS_REPO}@{PEBBLEOS_COMMIT[:12]}.",
    )
    parser.add_argument(
        "--verify-hashes",
        action="store_true",
        help="Verify SHA-256 digests of upstream source files against pinned manifest.",
    )
    args = parser.parse_args(argv)

    try:
        psfp_bytes = build_pack(
            args.sources_dir,
            profile=args.profile,
            fetch=args.fetch,
            verify_hashes=args.verify_hashes,
        )
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(psfp_bytes)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
