#!/usr/bin/env python3
"""Reproducible Pebble System Font Pack ("PSFP") generator.

Compiles coredevices/PebbleOS Apache-2.0 `.pbf` bitmap fonts, Apache-2.0
Droid Serif `.ttf`, and SIL OFL 1.1 Roboto `.ttf` fonts into verbatim PFO v3
font payloads (using RLE4 where glyphs fit the 255-unit uint8_t RLE4 limit and
falling back cleanly to uncompressed 1-bit PFO v3 for oversized display glyphs)
packed into a single self-describing, little-endian `"PSFP"` binary container.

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
    [32..35] uint32_t  offset       = 4-byte-aligned absolute byte offset to PFO v3 payload
    [36..39] uint32_t  length       = exact byte length of PFO v3 payload

  Payload Section (starting at offset 12 + entry_count * 40):
    Verbatim PFO v3 font payloads, each starting at a 4-byte-aligned file offset
    with 0..3 zero padding bytes inserted between payloads as needed.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from enum import Enum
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


class FontSourceKind(Enum):
    PBF = "pbf"
    TTF = "ttf"


class GlyphSubset(Enum):
    FULL_TEXT = "full_text"
    PBF_ALL = "pbf_all"
    NUMERIC = "numeric"
    NUMERIC_AMPM = "numeric_ampm"


@dataclass(frozen=True)
class FontSpec:
    key: str
    kind: FontSourceKind
    relpath: str
    subset: GlyphSubset
    ttf_size: int = 0
    compact: bool = True
    supplement_ttf: str | None = None
    supplement_pbf: str | None = None


@dataclass(frozen=True)
class Glyph:
    width: int
    height: int
    offset_left: int
    offset_top: int
    horiz_advance: int
    bits: tuple[int, ...]  # row-major 0/1 pixels, len == width * height


@dataclass(frozen=True)
class ParsedPfo:
    version: int
    max_height: int
    num_glyphs: int
    wildcard_cp: int
    hash_table_size: int
    codepoint_bytes: int
    offset_bytes: int
    features: int
    glyphs: dict[int, Glyph]


# Complete public Pebble SDK 3/4 System Font catalog (30 keys; excludes AGENCY_FB_*).
FONT_CATALOG: tuple[FontSpec, ...] = (
    # Gothic (11)
    FontSpec(
        "GOTHIC_09",
        FontSourceKind.PBF,
        "pebble/resources/normal/base/pbf/GOTHIC_09.pbf",
        GlyphSubset.FULL_TEXT,
    ),
    FontSpec(
        "GOTHIC_14",
        FontSourceKind.PBF,
        "pebble/resources/common/base/pbf/GOTHIC_14.pbf",
        GlyphSubset.FULL_TEXT,
    ),
    FontSpec(
        "GOTHIC_14_BOLD",
        FontSourceKind.PBF,
        "pebble/resources/normal/base/pbf/GOTHIC_14_BOLD.pbf",
        GlyphSubset.FULL_TEXT,
    ),
    FontSpec(
        "GOTHIC_18",
        FontSourceKind.PBF,
        "pebble/resources/normal/base/pbf/GOTHIC_18.pbf",
        GlyphSubset.FULL_TEXT,
    ),
    FontSpec(
        "GOTHIC_18_BOLD",
        FontSourceKind.PBF,
        "pebble/resources/common/base/pbf/GOTHIC_18_BOLD.pbf",
        GlyphSubset.FULL_TEXT,
    ),
    FontSpec(
        "GOTHIC_24",
        FontSourceKind.PBF,
        "pebble/resources/common/base/pbf/GOTHIC_24.pbf",
        GlyphSubset.FULL_TEXT,
    ),
    FontSpec(
        "GOTHIC_24_BOLD",
        FontSourceKind.PBF,
        "pebble/resources/normal/base/pbf/GOTHIC_24_BOLD.pbf",
        GlyphSubset.FULL_TEXT,
    ),
    FontSpec(
        "GOTHIC_28",
        FontSourceKind.PBF,
        "pebble/resources/normal/base/pbf/GOTHIC_28.pbf",
        GlyphSubset.FULL_TEXT,
    ),
    FontSpec(
        "GOTHIC_28_BOLD",
        FontSourceKind.PBF,
        "pebble/resources/normal/base/pbf/GOTHIC_28_BOLD.pbf",
        GlyphSubset.FULL_TEXT,
    ),
    FontSpec(
        "GOTHIC_36",
        FontSourceKind.PBF,
        "pebble/resources/normal/base/pbf/GOTHIC_36.pbf",
        GlyphSubset.FULL_TEXT,
        compact=False,
    ),
    FontSpec(
        "GOTHIC_36_BOLD",
        FontSourceKind.PBF,
        "pebble/resources/common/base/pbf/GOTHIC_36_BOLD.pbf",
        GlyphSubset.FULL_TEXT,
        compact=False,
    ),
    # Bitham (7)
    FontSpec(
        "BITHAM_18_LIGHT_SUBSET",
        FontSourceKind.PBF,
        "pebble/resources/normal/base/pbf/BITHAM_18_LIGHT_SUBSET.pbf",
        GlyphSubset.PBF_ALL,
    ),
    FontSpec(
        "BITHAM_30_BLACK",
        FontSourceKind.PBF,
        "pebble/resources/normal/base/pbf/BITHAM_30_BLACK.pbf",
        GlyphSubset.FULL_TEXT,
    ),
    FontSpec(
        "BITHAM_34_LIGHT_SUBSET",
        FontSourceKind.PBF,
        "pebble/resources/normal/base/pbf/BITHAM_34_LIGHT_SUBSET.pbf",
        GlyphSubset.PBF_ALL,
    ),
    FontSpec(
        "BITHAM_34_MEDIUM_NUMBERS",
        FontSourceKind.PBF,
        "pebble/resources/normal/base/pbf/BITHAM_34_MEDIUM_NUMBERS.pbf",
        GlyphSubset.NUMERIC,
        supplement_pbf="pebble/resources/normal/base/pbf/BITHAM_30_BLACK.pbf",
    ),
    FontSpec(
        "BITHAM_42_BOLD",
        FontSourceKind.PBF,
        "pebble/resources/normal/base/pbf/BITHAM_42_BOLD.pbf",
        GlyphSubset.FULL_TEXT,
    ),
    FontSpec(
        "BITHAM_42_LIGHT",
        FontSourceKind.PBF,
        "pebble/resources/normal/base/pbf/BITHAM_42_LIGHT.pbf",
        GlyphSubset.FULL_TEXT,
    ),
    FontSpec(
        "BITHAM_42_MEDIUM_NUMBERS",
        FontSourceKind.PBF,
        "pebble/resources/normal/base/pbf/BITHAM_42_MEDIUM_NUMBERS.pbf",
        GlyphSubset.NUMERIC,
        supplement_pbf="pebble/resources/normal/base/pbf/BITHAM_42_BOLD.pbf",
    ),
    # LECO (9)
    FontSpec(
        "LECO_20_BOLD_NUMBERS",
        FontSourceKind.PBF,
        "pebble/resources/normal/base/pbf/LECO_20_BOLD_NUMBERS.pbf",
        GlyphSubset.NUMERIC_AMPM,
    ),
    FontSpec(
        "LECO_26_BOLD_NUMBERS_AM_PM",
        FontSourceKind.PBF,
        "pebble/resources/normal/base/pbf/LECO_26_BOLD_NUMBERS_AM_PM.pbf",
        GlyphSubset.NUMERIC_AMPM,
    ),
    FontSpec(
        "LECO_28_LIGHT_NUMBERS",
        FontSourceKind.PBF,
        "pebble/resources/normal/base/pbf/LECO_28_LIGHT_NUMBERS.pbf",
        GlyphSubset.NUMERIC_AMPM,
    ),
    FontSpec(
        "LECO_32_BOLD_NUMBERS",
        FontSourceKind.PBF,
        "pebble/resources/normal/base/pbf/LECO_32_BOLD_NUMBERS.pbf",
        GlyphSubset.NUMERIC_AMPM,
    ),
    FontSpec(
        "LECO_36_BOLD_NUMBERS",
        FontSourceKind.PBF,
        "pebble/resources/normal/base/pbf/LECO_36_BOLD_NUMBERS.pbf",
        GlyphSubset.NUMERIC_AMPM,
    ),
    FontSpec(
        "LECO_38_BOLD_NUMBERS",
        FontSourceKind.PBF,
        "pebble/resources/normal/base/pbf/LECO_38_BOLD_NUMBERS.pbf",
        GlyphSubset.NUMERIC_AMPM,
    ),
    FontSpec(
        "LECO_42_NUMBERS",
        FontSourceKind.PBF,
        "pebble/resources/normal/base/pbf/LECO_42_NUMBERS.pbf",
        GlyphSubset.NUMERIC_AMPM,
    ),
    FontSpec(
        "LECO_60_REGULAR_NUMBERS",
        FontSourceKind.PBF,
        "pebble/resources/normal/base/pbf/LECO_60_NUMBERS_AM_PM.pbf",
        GlyphSubset.NUMERIC_AMPM,
        compact=False,
    ),
    FontSpec(
        "LECO_60_BOLD_NUMBERS",
        FontSourceKind.PBF,
        "pebble/resources/normal/base/pbf/LECO_60_BOLD_NUMBERS_AM_PM.pbf",
        GlyphSubset.NUMERIC_AMPM,
        compact=False,
    ),
    # Roboto & Droid Serif (3)
    FontSpec(
        "ROBOTO_CONDENSED_21",
        FontSourceKind.TTF,
        "pebble/resources/normal/base/ttf/Roboto-Condensed.ttf",
        GlyphSubset.FULL_TEXT,
        ttf_size=21,
    ),
    FontSpec(
        "ROBOTO_BOLD_SUBSET_49",
        FontSourceKind.TTF,
        "pebble/resources/normal/base/ttf/Roboto-Bold.ttf",
        GlyphSubset.NUMERIC,
        ttf_size=49,
    ),
    FontSpec(
        "DROID_SERIF_28_BOLD",
        FontSourceKind.PBF,
        "pebble/resources/normal/base/pbf/DROID_SERIF_28_BOLD.pbf",
        GlyphSubset.FULL_TEXT,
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


def _stretch_glyph_horizontally(src: Glyph, new_width: int) -> Glyph:
    """Stretch a glyph horizontally via nearest-column sampling, preserving height & stroke."""
    w = max(1, min(255, new_width))
    h = src.height
    bits: list[int] = []
    for y in range(h):
        row_off = y * src.width
        for x in range(w):
            sx = (x * src.width) // w
            bits.append(src.bits[row_off + sx])
    side_pad = max(1, src.horiz_advance - src.width)
    adv = _clamp_i8(w + side_pad)
    return Glyph(
        width=w,
        height=h,
        offset_left=src.offset_left,
        offset_top=src.offset_top,
        horiz_advance=adv,
        bits=tuple(bits),
    )


def _synthesize_bullet_glyph(max_height: int, glyphs: dict[int, Glyph]) -> Glyph:
    """Synthesize a crisp rounded bullet matching the font's dot weight and hyphen midline."""
    dot = glyphs.get(ord("."))
    hyphen = glyphs.get(ord("-"))
    if dot is not None and dot.width > 0 and dot.height > 0:
        base_d = max(dot.width, dot.height)
        d = max(4, min(max_height // 2, int(round(base_d * 1.4))))
        off_left = max(1, dot.offset_left)
    else:
        d = max(4, min(max_height // 2, int(round(max_height * 0.24))))
        off_left = 1

    bits: list[int] = []
    r2 = d * d
    for y in range(d):
        dy = 2 * y + 1 - d
        for x in range(d):
            dx = 2 * x + 1 - d
            bits.append(1 if (dx * dx + dy * dy) <= r2 else 0)

    if hyphen is not None and hyphen.height > 0:
        mid_y = hyphen.offset_top + hyphen.height // 2
    else:
        mid_y = int(round(max_height * 0.6))
    off_top = _clamp_i8(mid_y - d // 2)
    adv = _clamp_i8(d + off_left * 2)
    return Glyph(width=d, height=d, offset_left=off_left, offset_top=off_top, horiz_advance=adv, bits=tuple(bits))


def _synthesize_missing_full_text_symbols(max_height: int, glyphs: dict[int, Glyph]) -> None:
    """Fill missing en-dash, em-dash, and bullet glyphs cleanly from the font's own metrics."""
    hyphen = glyphs.get(ord("-"))
    if hyphen is not None and hyphen.width > 0 and hyphen.height > 0:
        if 0x2013 not in glyphs:
            en_w = max(hyphen.width + 2, int(round(hyphen.width * 1.5)))
            glyphs[0x2013] = _stretch_glyph_horizontally(hyphen, en_w)
        if 0x2014 not in glyphs:
            em_w = max(hyphen.width + 4, int(round(hyphen.width * 2.2)))
            glyphs[0x2014] = _stretch_glyph_horizontally(hyphen, em_w)
    if 0x2022 not in glyphs:
        glyphs[0x2022] = _synthesize_bullet_glyph(max_height, glyphs)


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


def parse_pfo(
    data: bytes,
    *,
    allowed_versions: tuple[int, ...] = (2, 3),
    strict: bool = False,
    label: str = "PFO",
) -> ParsedPfo:
    """Parse and optionally strictly validate a Pebble PFO v2/v3 font payload."""
    min_hdr = PFO_HDR_SIZE if (strict or allowed_versions == (PFO_VERSION_3,)) else 8
    if len(data) < min_hdr:
        raise ValueError(f"{label}: PFO payload too short ({len(data)} B)")
    version, max_height, num_glyphs, wildcard_cp = struct.unpack_from("<BBHH", data, 0)
    if version not in allowed_versions:
        raise ValueError(f"{label}: unsupported PFO version {version}")
    if version == 2:
        ht_size, cp_bytes = struct.unpack_from("<BB", data, 6)
        hdr_size = 8
        features = 0
    else:
        if len(data) < PFO_HDR_SIZE:
            raise ValueError(f"{label}: PFO v3 header truncated")
        ht_size, cp_bytes, hdr_size, features = struct.unpack_from("<BBBB", data, 6)

    if features & ~0x03:
        raise ValueError(f"{label}: unsupported PFO features {features:#x}")
    if ht_size == 0 or cp_bytes not in (2, 4) or hdr_size < (PFO_HDR_SIZE if version == 3 else 8):
        raise ValueError(f"{label}: invalid PFO header fields")

    offset_bytes = 2 if (features & PFO_FEAT_OFFSET_16) else 4
    entry_size = cp_bytes + offset_bytes
    ot_offset = hdr_size + ht_size * 4
    gt_offset = ot_offset + num_glyphs * entry_size
    if gt_offset > len(data):
        raise ValueError(f"{label}: truncated before glyph table")

    glyphs: dict[int, Glyph] = {}
    for bucket in range(ht_size):
        hval, count, bucket_off = struct.unpack_from("<BBH", data, hdr_size + bucket * 4)
        if strict and hval != bucket:
            raise ValueError(f"{label}: bucket {bucket} has hash_val {hval}")
        for i in range(count):
            pos = ot_offset + bucket_off + i * entry_size
            if strict and pos + entry_size > gt_offset:
                raise ValueError(f"{label}: offset table out of bounds")
            cp = struct.unpack_from("<H" if cp_bytes == 2 else "<I", data, pos)[0]
            if strict and cp % ht_size != bucket:
                raise ValueError(f"{label}: cp {cp:#x} in wrong bucket {bucket}")
            goff = struct.unpack_from("<H" if offset_bytes == 2 else "<I", data, pos + cp_bytes)[0]
            gpos = gt_offset + goff
            if strict and gpos + 5 > len(data):
                raise ValueError(f"{label}: glyph header out of bounds for cp {cp:#x}")
            w, h_or_u, off_left, off_top, adv = struct.unpack_from("<BBbbb", data, gpos)
            dpos = gpos + 5
            avail = len(data) - dpos
            if w == 0 or h_or_u == 0:
                glyphs[cp] = Glyph(0, 0, off_left, off_top, adv, ())
            elif features & PFO_FEAT_RLE4:
                need = (h_or_u + 1) // 2
                if strict and (need > PFO_MAX_GLYPH_BYTES or need > avail):
                    raise ValueError(f"{label}: RLE4 glyph {cp:#x} exceeds buffer ({need})")
                h, bits = _decode_rle4(data[dpos : dpos + need], w, h_or_u)
                glyphs[cp] = Glyph(w, h, off_left, off_top, adv, bits)
            else:
                need = (w * h_or_u + 7) // 8
                if strict and (need > PFO_MAX_GLYPH_BYTES or need > avail):
                    raise ValueError(f"{label}: plain glyph {cp:#x} exceeds buffer ({need})")
                raw = data[dpos : dpos + need]
                bits = tuple((raw[idx >> 3] >> (idx & 7)) & 1 for idx in range(w * h_or_u))
                glyphs[cp] = Glyph(w, h_or_u, off_left, off_top, adv, bits)

    if strict:
        if len(glyphs) != num_glyphs:
            raise ValueError(f"{label}: decoded {len(glyphs)} glyphs != header {num_glyphs}")
        if wildcard_cp not in glyphs:
            raise ValueError(f"{label}: missing wildcard codepoint {wildcard_cp:#x}")

    return ParsedPfo(
        version=version,
        max_height=max_height,
        num_glyphs=num_glyphs,
        wildcard_cp=wildcard_cp,
        hash_table_size=ht_size,
        codepoint_bytes=cp_bytes,
        offset_bytes=offset_bytes,
        features=features,
        glyphs=glyphs,
    )


def decode_pbf(data: bytes) -> tuple[int, int, dict[int, Glyph]]:
    """Decode an upstream Pebble .pbf (PFO v2/v3) binary into Glyph descriptors."""
    parsed = parse_pfo(data, allowed_versions=(2, 3), strict=False, label="PBF")
    return parsed.max_height, parsed.wildcard_cp, parsed.glyphs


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
    """Encode glyphs into a deterministic PFO v3 payload compatible with pebble_font.c.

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

    # Deduplicate identical glyph payloads while preserving deterministic order.
    glyph_table = bytearray(b"\x00\x00\x00\x00")
    entry_offsets: dict[bytes, int] = {}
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

        entry_bytes = (
            struct.pack("<BBbbb", w, h_or_u, g.offset_left, g.offset_top, g.horiz_advance)
            + payload
        )
        goff = entry_offsets.get(entry_bytes)
        if goff is None:
            goff = len(glyph_table)
            entry_offsets[entry_bytes] = goff
            glyph_table += entry_bytes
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


def verify_pfo_v3(pfo_payload: bytes, font_key: str) -> None:
    """Verify every generated PFO v3 payload against runtime/core/src/pebble_font.c rules."""
    parse_pfo(pfo_payload, allowed_versions=(PFO_VERSION_3,), strict=True, label=font_key)


def pack_psfp(payloads: dict[str, bytes]) -> bytes:
    """Pack canonical key -> PFO v3 payloads into a deterministic PSFP v1 container."""
    sorted_keys = sorted(payloads.keys())
    entry_count = len(sorted_keys)
    dir_end = PSFP_HEADER_SIZE + entry_count * PSFP_ENTRY_SIZE

    directory = bytearray()
    payload = bytearray()
    for key in sorted_keys:
        key_bytes = key.encode("ascii")
        if len(key_bytes) >= PSFP_KEY_BYTES:
            raise ValueError(f"Font key exceeds {PSFP_KEY_BYTES - 1} ASCII bytes: {key}")
        pfo_payload = payloads[key]
        if not pfo_payload:
            raise ValueError(f"Empty PFO font payload for key {key}")
        while len(payload) % 4 != 0:
            payload.append(0)
        offset = dir_end + len(payload)
        directory += struct.pack("<32sII", key_bytes.ljust(PSFP_KEY_BYTES, b"\x00"), offset, len(pfo_payload))
        payload += pfo_payload

    header = struct.pack("<4sHHI", PSFP_MAGIC, PSFP_VERSION, entry_count, 0)
    return bytes(header + directory + payload)


def _subset_codepoints(subset: GlyphSubset) -> frozenset[int] | None:
    if subset is GlyphSubset.FULL_TEXT:
        return FULL_TEXT_CPS
    if subset is GlyphSubset.NUMERIC:
        return NUMERIC_CPS
    if subset is GlyphSubset.NUMERIC_AMPM:
        return NUMERIC_AMPM_CPS
    if subset is GlyphSubset.PBF_ALL:
        return None
    raise ValueError(f"Unknown subset mode: {subset}")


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


def _supplement_from_pbf(
    glyphs: dict[int, Glyph],
    target_max_h: int,
    keep_cps: frozenset[int],
    supp_path: pathlib.Path,
) -> None:
    """Pull missing codepoints from a sibling .pbf font, aligning vertical offset cleanly."""
    supp_max_h, _, supp_glyphs = decode_pbf(supp_path.read_bytes())
    scale_y = (target_max_h / supp_max_h) if supp_max_h > 0 else 1.0
    for cp in sorted(keep_cps):
        if cp in glyphs or cp == WILDCARD_CP:
            continue
        sg = supp_glyphs.get(cp)
        if sg is None:
            continue
        if sg.width == 0 or sg.height == 0:
            glyphs[cp] = Glyph(0, 0, sg.offset_left, _clamp_i8(target_max_h), sg.horiz_advance, ())
        else:
            adj_top = sg.offset_top if supp_max_h == target_max_h else _clamp_i8(int(round(sg.offset_top * scale_y)))
            glyphs[cp] = Glyph(
                width=sg.width,
                height=sg.height,
                offset_left=sg.offset_left,
                offset_top=adj_top,
                horiz_advance=sg.horiz_advance,
                bits=sg.bits,
            )


def build_pfo_payload(
    spec: FontSpec, sources_dir: pathlib.Path, *, fetch: bool = False, verify_hashes: bool = False
) -> bytes:
    src_path = _ensure_source(sources_dir, spec.relpath, fetch=fetch, verify_hashes=verify_hashes)
    keep_cps = _subset_codepoints(spec.subset)

    if spec.kind is FontSourceKind.PBF:
        max_h, _, glyphs = decode_pbf(src_path.read_bytes())
        if keep_cps is not None:
            glyphs = {cp: g for cp, g in glyphs.items() if cp in keep_cps}
        if spec.supplement_pbf is not None and keep_cps is not None:
            supp_pbf_path = _ensure_source(
                sources_dir, spec.supplement_pbf, fetch=fetch, verify_hashes=verify_hashes
            )
            _supplement_from_pbf(glyphs, max_h, keep_cps, supp_pbf_path)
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
        if spec.subset is GlyphSubset.FULL_TEXT:
            _synthesize_missing_full_text_symbols(max_h, glyphs)
        if WILDCARD_CP not in glyphs:
            glyphs[WILDCARD_CP] = _synthesize_wildcard_glyph(max_h)
        pfo_payload = encode_pfo_v3(max_h, glyphs, wildcard_cp=WILDCARD_CP)
    elif spec.kind is FontSourceKind.TTF:
        if keep_cps is None:
            raise ValueError(f"TTF font {spec.key} requires an explicit subset")
        max_h, glyphs = rasterize_ttf_subset(src_path, spec.ttf_size, keep_cps)
        pfo_payload = encode_pfo_v3(max_h, glyphs, wildcard_cp=WILDCARD_CP)
    else:
        raise ValueError(f"Unsupported font source kind: {spec.kind}")

    verify_pfo_v3(pfo_payload, spec.key)
    return pfo_payload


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
    payloads = {
        spec.key: build_pfo_payload(spec, sources_dir, fetch=fetch, verify_hashes=verify_hashes)
        for spec in specs
    }
    return pack_psfp(payloads)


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
