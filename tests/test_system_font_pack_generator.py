"""Tests for the System Font Pack generator CLI and bundled PSFP runtime asset."""

from __future__ import annotations

import pathlib
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

from PIL import ImageFont

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
GEN_SCRIPT = REPO_ROOT / "tools" / "build_system_font_pack.py"
BUNDLED_PSFP = REPO_ROOT / "python" / "halo_atlas" / "assets" / "pebble_system_fonts.psfp"
LICENSE_FILE = REPO_ROOT / "python" / "halo_atlas" / "assets" / "PEBBLE_SYSTEM_FONTS_LICENSE.txt"

PSFP_MAGIC = b"PSFP"
PSFP_VERSION = 1
PSFP_HEADER_SIZE = 12
PSFP_ENTRY_SIZE = 40
PSFP_KEY_BYTES = 32

PFO_FEAT_OFFSET_16 = 0x01
PFO_FEAT_RLE4 = 0x02
PFO_MAX_GLYPH_BYTES = 1024
WILDCARD_CP = 0x25AF

EXPECTED_FULL_KEYS = (
    # Gothic (11)
    "GOTHIC_09",
    "GOTHIC_14",
    "GOTHIC_14_BOLD",
    "GOTHIC_18",
    "GOTHIC_18_BOLD",
    "GOTHIC_24",
    "GOTHIC_24_BOLD",
    "GOTHIC_28",
    "GOTHIC_28_BOLD",
    "GOTHIC_36",
    "GOTHIC_36_BOLD",
    # Bitham (7)
    "BITHAM_18_LIGHT_SUBSET",
    "BITHAM_30_BLACK",
    "BITHAM_34_LIGHT_SUBSET",
    "BITHAM_34_MEDIUM_NUMBERS",
    "BITHAM_42_BOLD",
    "BITHAM_42_LIGHT",
    "BITHAM_42_MEDIUM_NUMBERS",
    # LECO (9)
    "LECO_20_BOLD_NUMBERS",
    "LECO_26_BOLD_NUMBERS_AM_PM",
    "LECO_28_LIGHT_NUMBERS",
    "LECO_32_BOLD_NUMBERS",
    "LECO_36_BOLD_NUMBERS",
    "LECO_38_BOLD_NUMBERS",
    "LECO_42_NUMBERS",
    "LECO_60_REGULAR_NUMBERS",
    "LECO_60_BOLD_NUMBERS",
    # Roboto & Droid Serif (3)
    "ROBOTO_CONDENSED_21",
    "ROBOTO_BOLD_SUBSET_49",
    "DROID_SERIF_28_BOLD",
)

COMPACT_OMITTED_KEYS = (
    "GOTHIC_36",
    "GOTHIC_36_BOLD",
    "LECO_60_REGULAR_NUMBERS",
    "LECO_60_BOLD_NUMBERS",
)

EXPECTED_COMPACT_KEYS = tuple(k for k in EXPECTED_FULL_KEYS if k not in COMPACT_OMITTED_KEYS)

# Upstream relative paths inside a PebbleOS sources directory.
SYNTHETIC_PBF_PATHS = {
    "GOTHIC_09": "pebble/resources/normal/base/pbf/GOTHIC_09.pbf",
    "GOTHIC_14": "pebble/resources/common/base/pbf/GOTHIC_14.pbf",
    "GOTHIC_14_BOLD": "pebble/resources/normal/base/pbf/GOTHIC_14_BOLD.pbf",
    "GOTHIC_18": "pebble/resources/normal/base/pbf/GOTHIC_18.pbf",
    "GOTHIC_18_BOLD": "pebble/resources/common/base/pbf/GOTHIC_18_BOLD.pbf",
    "GOTHIC_24": "pebble/resources/common/base/pbf/GOTHIC_24.pbf",
    "GOTHIC_24_BOLD": "pebble/resources/normal/base/pbf/GOTHIC_24_BOLD.pbf",
    "GOTHIC_28": "pebble/resources/normal/base/pbf/GOTHIC_28.pbf",
    "GOTHIC_28_BOLD": "pebble/resources/normal/base/pbf/GOTHIC_28_BOLD.pbf",
    "GOTHIC_36": "pebble/resources/normal/base/pbf/GOTHIC_36.pbf",
    "GOTHIC_36_BOLD": "pebble/resources/common/base/pbf/GOTHIC_36_BOLD.pbf",
    "BITHAM_18_LIGHT_SUBSET": "pebble/resources/normal/base/pbf/BITHAM_18_LIGHT_SUBSET.pbf",
    "BITHAM_30_BLACK": "pebble/resources/normal/base/pbf/BITHAM_30_BLACK.pbf",
    "BITHAM_34_LIGHT_SUBSET": "pebble/resources/normal/base/pbf/BITHAM_34_LIGHT_SUBSET.pbf",
    "BITHAM_34_MEDIUM_NUMBERS": "pebble/resources/normal/base/pbf/BITHAM_34_MEDIUM_NUMBERS.pbf",
    "BITHAM_42_BOLD": "pebble/resources/normal/base/pbf/BITHAM_42_BOLD.pbf",
    "BITHAM_42_LIGHT": "pebble/resources/normal/base/pbf/BITHAM_42_LIGHT.pbf",
    "BITHAM_42_MEDIUM_NUMBERS": "pebble/resources/normal/base/pbf/BITHAM_42_MEDIUM_NUMBERS.pbf",
    "LECO_20_BOLD_NUMBERS": "pebble/resources/normal/base/pbf/LECO_20_BOLD_NUMBERS.pbf",
    "LECO_26_BOLD_NUMBERS_AM_PM": "pebble/resources/normal/base/pbf/LECO_26_BOLD_NUMBERS_AM_PM.pbf",
    "LECO_28_LIGHT_NUMBERS": "pebble/resources/normal/base/pbf/LECO_28_LIGHT_NUMBERS.pbf",
    "LECO_32_BOLD_NUMBERS": "pebble/resources/normal/base/pbf/LECO_32_BOLD_NUMBERS.pbf",
    "LECO_36_BOLD_NUMBERS": "pebble/resources/normal/base/pbf/LECO_36_BOLD_NUMBERS.pbf",
    "LECO_38_BOLD_NUMBERS": "pebble/resources/normal/base/pbf/LECO_38_BOLD_NUMBERS.pbf",
    "LECO_42_NUMBERS": "pebble/resources/normal/base/pbf/LECO_42_NUMBERS.pbf",
    "LECO_60_REGULAR_NUMBERS": "pebble/resources/normal/base/pbf/LECO_60_NUMBERS_AM_PM.pbf",
    "LECO_60_BOLD_NUMBERS": "pebble/resources/normal/base/pbf/LECO_60_BOLD_NUMBERS_AM_PM.pbf",
    "DROID_SERIF_28_BOLD": "pebble/resources/normal/base/pbf/DROID_SERIF_28_BOLD.pbf",
}


def parse_psfp(blob: bytes) -> dict[str, tuple[int, int, bytes]]:
    """Independent PSFP v1 parser verifying all container invariants."""
    if len(blob) < PSFP_HEADER_SIZE:
        raise AssertionError(f"PSFP too short: {len(blob)} bytes")
    magic, version, entry_count, reserved = struct.unpack_from("<4sHHI", blob, 0)
    if magic != PSFP_MAGIC:
        raise AssertionError(f"bad PSFP magic: {magic!r}")
    if version != PSFP_VERSION:
        raise AssertionError(f"bad PSFP version: {version}")
    if reserved != 0:
        raise AssertionError(f"non-zero PSFP reserved field: {reserved:#x}")
    dir_end = PSFP_HEADER_SIZE + entry_count * PSFP_ENTRY_SIZE
    if len(blob) < dir_end:
        raise AssertionError(f"PSFP truncated before directory end {dir_end}")

    entries: dict[str, tuple[int, int, bytes]] = {}
    keys_in_order: list[str] = []
    spans: list[tuple[int, int, str]] = []
    for idx in range(entry_count):
        pos = PSFP_HEADER_SIZE + idx * PSFP_ENTRY_SIZE
        raw_key, offset, length = struct.unpack_from("<32sII", blob, pos)
        if b"\x00" not in raw_key:
            raise AssertionError(f"entry {idx} key missing NUL terminator: {raw_key!r}")
        nul = raw_key.index(0)
        if any(b != 0 for b in raw_key[nul:]):
            raise AssertionError(f"entry {idx} key not zero-padded after NUL: {raw_key!r}")
        key = raw_key[:nul].decode("ascii")
        if offset < dir_end or offset % 4 != 0:
            raise AssertionError(f"entry {key} offset {offset} invalid (dir_end={dir_end})")
        if length == 0 or offset + length > len(blob):
            raise AssertionError(f"entry {key} range [{offset}, {offset + length}) out of bounds")
        keys_in_order.append(key)
        spans.append((offset, offset + length, key))
        entries[key] = (offset, length, blob[offset : offset + length])

    if keys_in_order != sorted(keys_in_order):
        raise AssertionError("PSFP directory entries are not sorted canonically")
    if len(set(keys_in_order)) != len(keys_in_order):
        raise AssertionError("duplicate keys in PSFP directory")

    spans.sort()
    for (s0, e0, k0), (s1, e1, k1) in zip(spans, spans[1:]):
        if e0 > s1:
            raise AssertionError(f"overlapping payloads: {k0}[{s0},{e0}) vs {k1}[{s1},{e1})")

    return entries


def decode_pfo_v3(blob: bytes) -> dict:
    """Independent PFO v3 decoder mirroring runtime/core/src/pebble_font.c."""
    if len(blob) < 10:
        raise AssertionError(f"PFO too short: {len(blob)} bytes")
    version, max_height, num_glyphs, wildcard_cp, ht_size, cp_bytes, hdr_size, features = (
        struct.unpack_from("<BBHHBBBB", blob, 0)
    )
    if version != 3:
        raise AssertionError(f"expected PFO v3, got v{version}")
    if max_height == 0 or num_glyphs == 0:
        raise AssertionError(f"invalid PFO metrics: max_height={max_height} num_glyphs={num_glyphs}")
    if hdr_size < 10 or ht_size == 0 or cp_bytes not in (2, 4):
        raise AssertionError(
            f"invalid PFO v3 header: hdr_size={hdr_size} ht_size={ht_size} cp_bytes={cp_bytes}"
        )
    if features & ~0x03:
        raise AssertionError(f"unsupported PFO features: {features:#x}")

    offset_bytes = 2 if (features & PFO_FEAT_OFFSET_16) else 4
    entry_size = cp_bytes + offset_bytes
    ht_offset = hdr_size
    ot_offset = hdr_size + ht_size * 4
    gt_offset = ot_offset + num_glyphs * entry_size
    if gt_offset > len(blob):
        raise AssertionError(f"PFO truncated: gt_offset={gt_offset} > len={len(blob)}")

    glyphs: dict[int, dict] = {}
    total_entries = 0
    for bucket in range(ht_size):
        hval, count, bucket_off = struct.unpack_from("<BBH", blob, ht_offset + bucket * 4)
        if hval != bucket:
            raise AssertionError(f"hash bucket {bucket} has mismatched hash_val {hval}")
        total_entries += count
        for i in range(count):
            rel = ot_offset + bucket_off + i * entry_size
            if rel + entry_size > gt_offset:
                raise AssertionError(f"offset table entry out of bounds at {rel}")
            cp = struct.unpack_from("<H" if cp_bytes == 2 else "<I", blob, rel)[0]
            if cp % ht_size != bucket:
                raise AssertionError(f"codepoint {cp:#x} placed in wrong bucket {bucket}")
            glyph_rel = struct.unpack_from(
                "<H" if offset_bytes == 2 else "<I", blob, rel + cp_bytes
            )[0]
            gpos = gt_offset + glyph_rel
            if gpos + 5 > len(blob):
                raise AssertionError(f"glyph header out of bounds for cp={cp:#x}")
            width, h_or_u, off_left, off_top, horiz_adv = struct.unpack_from("<BBbbb", blob, gpos)
            data_pos = gpos + 5
            avail = len(blob) - data_pos

            pixels: list[list[int]] = []
            if width > 0 and h_or_u > 0:
                if features & PFO_FEAT_RLE4:
                    units = h_or_u
                    need = (units + 1) // 2
                    if need > PFO_MAX_GLYPH_BYTES or need > avail:
                        raise AssertionError(
                            f"RLE4 glyph cp={cp:#x} need={need} exceeds limit/avail={avail}"
                        )
                    raw = blob[data_pos : data_pos + need]
                    flat: list[int] = []
                    for u in range(units):
                        byte = raw[u >> 1]
                        nib = (byte & 0x0F) if ((u & 1) == 0) else ((byte >> 4) & 0x0F)
                        sym = (nib >> 3) & 1
                        run = (nib & 0x07) + 1
                        flat.extend([sym] * run)
                    if len(flat) % width != 0:
                        raise AssertionError(
                            f"RLE4 glyph cp={cp:#x} decoded {len(flat)} px not divisible by width {width}"
                        )
                    height = len(flat) // width
                    pixels = [flat[r * width : (r + 1) * width] for r in range(height)]
                else:
                    height = h_or_u
                    need = (width * height + 7) // 8
                    if need > PFO_MAX_GLYPH_BYTES or need > avail:
                        raise AssertionError(
                            f"plain glyph cp={cp:#x} need={need} exceeds limit/avail={avail}"
                        )
                    raw = blob[data_pos : data_pos + need]
                    pixels = [
                        [
                            (raw[(yy * width + xx) >> 3] >> ((yy * width + xx) & 7)) & 1
                            for xx in range(width)
                        ]
                        for yy in range(height)
                    ]
            glyphs[cp] = {
                "width": width,
                "height": len(pixels),
                "height_or_units": h_or_u,
                "offset_left": off_left,
                "offset_top": off_top,
                "horiz_advance": horiz_adv,
                "pixels": pixels,
            }

    if total_entries != num_glyphs:
        raise AssertionError(f"hash table count {total_entries} != header num_glyphs {num_glyphs}")

    return {
        "version": version,
        "max_height": max_height,
        "num_glyphs": num_glyphs,
        "wildcard_cp": wildcard_cp,
        "hash_table_size": ht_size,
        "codepoint_bytes": cp_bytes,
        "offset_bytes": offset_bytes,
        "features": features,
        "glyphs": glyphs,
    }


def _build_plain_pbf(max_height: int, glyphs: dict[int, tuple[int, int, int, int, list[list[int]]]]) -> bytes:
    """Build a minimal uncompressed PFO v3 (.pbf) fixture for offline tests."""
    ht_size = 31
    glyph_table = bytearray(b"\x00\x00\x00\x00")
    cp_offsets: list[tuple[int, int]] = []
    for cp in sorted(glyphs):
        off_left, off_top, adv, _unused, rows = glyphs[cp]
        h = len(rows)
        w = len(rows[0]) if h else 0
        goff = len(glyph_table)
        glyph_table += struct.pack("<BBbbb", w, h, off_left, off_top, adv)
        if w and h:
            flat = [rows[y][x] for y in range(h) for x in range(w)]
            nbytes = (len(flat) + 7) // 8
            buf = bytearray(nbytes)
            for i, bit in enumerate(flat):
                if bit:
                    buf[i >> 3] |= 1 << (i & 7)
            while len(buf) % 4 != 0:
                buf.append(0)
            glyph_table += buf
        cp_offsets.append((cp, goff))

    buckets: list[list[tuple[int, int]]] = [[] for _ in range(ht_size)]
    for cp, goff in cp_offsets:
        buckets[cp % ht_size].append((cp, goff))

    hash_table = bytearray()
    offset_table = bytearray()
    acc = 0
    for b_idx, items in enumerate(buckets):
        hash_table += struct.pack("<BBH", b_idx, len(items), acc)
        for cp, goff in items:
            offset_table += struct.pack("<HH", cp, goff)
        acc += len(items) * 4

    header = struct.pack(
        "<BBHHBBBB", 3, max_height, len(cp_offsets), WILDCARD_CP, ht_size, 2, 10, PFO_FEAT_OFFSET_16
    )
    return bytes(header + hash_table + offset_table + glyph_table)


def _find_system_ttf() -> pathlib.Path | None:
    for root in (pathlib.Path("/usr/share/fonts"),):
        if not root.exists():
            continue
        for candidate in sorted(root.rglob("*.ttf")):
            try:
                font = ImageFont.truetype(str(candidate), 21)
                if (
                    font.getmask("A", mode="1").size[0] > 0
                    and font.getmask("0", mode="1").size[0] > 0
                    and font.getmask("\u00b0", mode="1").size[0] > 0
                ):
                    return candidate
            except OSError:
                continue
    return None


def _populate_synthetic_sources(root: pathlib.Path, *, checkerboard_key: str | None = None) -> None:
    """Create a minimal complete offline PebbleOS-layout font source directory."""
    # Distinct 5x5 glyph patterns for independent pixel round-trip verification.
    glyph_A = [
        [0, 1, 1, 1, 0],
        [1, 0, 0, 0, 1],
        [1, 1, 1, 1, 1],
        [1, 0, 0, 0, 1],
        [1, 0, 0, 0, 1],
    ]
    glyph_0 = [
        [0, 1, 1, 0],
        [1, 0, 0, 1],
        [1, 0, 0, 1],
        [1, 0, 0, 1],
        [0, 1, 1, 0],
    ]
    glyph_deg = [
        [0, 1, 0],
        [1, 0, 1],
        [0, 1, 0],
    ]
    glyph_wild = [
        [1, 1, 1],
        [1, 0, 1],
        [1, 0, 1],
        [1, 1, 1],
    ]
    # 18x18 alternating checkerboard => 324 single-pixel runs (> 255 RLE4 unit cap).
    glyph_checker = [[(r + c) & 1 for c in range(18)] for r in range(18)]

    base_glyphs = {
        0x20: (0, 14, 4, 0, []),
        ord("A"): (1, 9, 7, 0, glyph_A),
        ord("M"): (1, 9, 7, 0, glyph_A),
        ord("P"): (1, 9, 7, 0, glyph_A),
        ord("0"): (1, 9, 6, 0, glyph_0),
        ord("9"): (1, 9, 6, 0, glyph_0),
        ord(":"): (1, 9, 4, 0, glyph_deg),
        ord("k"): (1, 9, 6, 0, glyph_A),
        ord("m"): (1, 9, 6, 0, glyph_A),
        0x00B0: (1, 8, 5, 0, glyph_deg),
        0x2013: (1, 10, 5, 0, glyph_deg),
        0x2014: (1, 10, 5, 0, glyph_deg),
        0x2026: (1, 12, 5, 0, glyph_deg),
        0x2022: (1, 10, 5, 0, glyph_deg),
        WILDCARD_CP: (0, 8, 5, 0, glyph_wild),
        # Extra high Latin glyph that should be stripped by compact ASCII subsetting
        0x00E9: (1, 9, 6, 0, glyph_A),
    }

    for key, relpath in SYNTHETIC_PBF_PATHS.items():
        glyphs = dict(base_glyphs)
        if key == checkerboard_key:
            glyphs[ord("0")] = (0, 4, 20, 0, glyph_checker)
        # Pick height from digits in key
        digits = [int(tok) for tok in key.split("_") if tok.isdigit()]
        max_h = digits[0] if digits else 14
        dest = root / relpath
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(_build_plain_pbf(max_h, glyphs))

    ttf = _find_system_ttf()
    if ttf is None:
        raise unittest.SkipTest("no usable system .ttf font available for offline fixture")
    for rel in (
        "pebble/resources/normal/base/ttf/Roboto-Condensed.ttf",
        "pebble/resources/normal/base/ttf/Roboto-Bold.ttf",
    ):
        dest = root / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ttf, dest)


class SystemFontPackGeneratorTests(unittest.TestCase):
    def test_offline_cli_builds_valid_psfp_with_rle4_pfo_v3_and_subsetting(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src_dir = pathlib.Path(tmp) / "sources"
            out_path = pathlib.Path(tmp) / "full.psfp"
            _populate_synthetic_sources(src_dir)

            proc = subprocess.run(
                [
                    sys.executable,
                    str(GEN_SCRIPT),
                    "--sources-dir",
                    str(src_dir),
                    "--profile",
                    "full",
                    "--out",
                    str(out_path),
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, f"generator failed: {proc.stderr}")
            self.assertTrue(out_path.is_file())

            entries = parse_psfp(out_path.read_bytes())
            self.assertEqual(tuple(sorted(entries.keys())), tuple(sorted(EXPECTED_FULL_KEYS)))
            self.assertFalse(any(k.startswith("AGENCY_FB") for k in entries))

            # Verify GOTHIC_14 round-trips exact pixels via PFO v3 RLE4 + OFFSET_16 and strips 0x00E9.
            g14 = decode_pfo_v3(entries["GOTHIC_14"][2])
            self.assertEqual(g14["features"], PFO_FEAT_OFFSET_16 | PFO_FEAT_RLE4)
            self.assertEqual(g14["offset_bytes"], 2)
            self.assertEqual(g14["max_height"], 14)
            self.assertIn(WILDCARD_CP, g14["glyphs"])
            self.assertIn(0x00B0, g14["glyphs"])
            self.assertNotIn(0x00E9, g14["glyphs"])
            self.assertEqual(
                g14["glyphs"][ord("A")]["pixels"],
                [
                    [0, 1, 1, 1, 0],
                    [1, 0, 0, 0, 1],
                    [1, 1, 1, 1, 1],
                    [1, 0, 0, 0, 1],
                    [1, 0, 0, 0, 1],
                ],
            )
            self.assertEqual(g14["glyphs"][0x20]["width"], 0)
            self.assertEqual(g14["glyphs"][0x20]["horiz_advance"], 4)

    def test_huge_glyph_exceeding_255_rle4_units_falls_back_to_plain_v3(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src_dir = pathlib.Path(tmp) / "sources"
            out_path = pathlib.Path(tmp) / "fallback.psfp"
            _populate_synthetic_sources(src_dir, checkerboard_key="BITHAM_42_LIGHT")

            proc = subprocess.run(
                [
                    sys.executable,
                    str(GEN_SCRIPT),
                    "--sources-dir",
                    str(src_dir),
                    "--profile",
                    "compact",
                    "--out",
                    str(out_path),
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, f"generator failed: {proc.stderr}")

            entries = parse_psfp(out_path.read_bytes())
            b42 = decode_pfo_v3(entries["BITHAM_42_LIGHT"][2])
            self.assertEqual(b42["features"], PFO_FEAT_OFFSET_16)
            self.assertEqual(b42["offset_bytes"], 2)
            expected_checker = [[(r + c) & 1 for c in range(18)] for r in range(18)]
            self.assertEqual(b42["glyphs"][ord("0")]["pixels"], expected_checker)

            # Neighboring fonts without oversized glyphs still use RLE4.
            g14 = decode_pfo_v3(entries["GOTHIC_14"][2])
            self.assertEqual(g14["features"], PFO_FEAT_OFFSET_16 | PFO_FEAT_RLE4)

    def test_ttf_rasterization_and_compact_profile_and_determinism(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src_dir = pathlib.Path(tmp) / "sources"
            out_a = pathlib.Path(tmp) / "compact_a.psfp"
            out_b = pathlib.Path(tmp) / "compact_b.psfp"
            _populate_synthetic_sources(src_dir)

            for out_path in (out_a, out_b):
                proc = subprocess.run(
                    [
                        sys.executable,
                        str(GEN_SCRIPT),
                        "--sources-dir",
                        str(src_dir),
                        "--profile",
                        "compact",
                        "--out",
                        str(out_path),
                    ],
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(proc.returncode, 0, f"generator failed: {proc.stderr}")

            bytes_a = out_a.read_bytes()
            bytes_b = out_b.read_bytes()
            self.assertEqual(bytes_a, bytes_b, "PSFP output must be byte-for-byte deterministic")

            entries = parse_psfp(bytes_a)
            self.assertEqual(tuple(sorted(entries.keys())), tuple(sorted(EXPECTED_COMPACT_KEYS)))
            for omitted in COMPACT_OMITTED_KEYS:
                self.assertNotIn(omitted, entries)

            # Verify Roboto TTF rasterization (full text vs numeric subset)
            rc21 = decode_pfo_v3(entries["ROBOTO_CONDENSED_21"][2])
            self.assertEqual(rc21["max_height"], 21)
            for ch in ("A", "0", "°"):
                g = rc21["glyphs"][ord(ch)]
                fg = sum(sum(row) for row in g["pixels"])
                self.assertGreater(fg, 0, f"ROBOTO_CONDENSED_21 missing foreground pixels for {ch!r}")

            rb49 = decode_pfo_v3(entries["ROBOTO_BOLD_SUBSET_49"][2])
            self.assertEqual(rb49["max_height"], 49)
            for ch in ("0", "9", ":", "%", "°"):
                g = rb49["glyphs"][ord(ch)]
                fg = sum(sum(row) for row in g["pixels"])
                self.assertGreater(fg, 0, f"ROBOTO_BOLD_SUBSET_49 missing foreground pixels for {ch!r}")
            self.assertNotIn(ord("Z"), rb49["glyphs"])

    def test_missing_sources_dir_returns_clear_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proc = subprocess.run(
                [
                    sys.executable,
                    str(GEN_SCRIPT),
                    "--sources-dir",
                    f"{tmp}/does-not-exist",
                    "--out",
                    f"{tmp}/out.psfp",
                ],
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(proc.returncode, 0)
            self.assertTrue(proc.stderr.strip())

    def test_verify_hashes_rejects_mismatched_source_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src_dir = pathlib.Path(tmp) / "sources"
            out_path = pathlib.Path(tmp) / "out.psfp"
            _populate_synthetic_sources(src_dir)
            proc = subprocess.run(
                [
                    sys.executable,
                    str(GEN_SCRIPT),
                    "--sources-dir",
                    str(src_dir),
                    "--verify-hashes",
                    "--out",
                    str(out_path),
                ],
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("SHA-256 mismatch", proc.stderr)

    def test_bundled_psfp_runtime_asset_and_attribution_are_valid(self) -> None:
        self.assertTrue(BUNDLED_PSFP.is_file(), f"missing bundled asset: {BUNDLED_PSFP}")
        self.assertTrue(LICENSE_FILE.is_file(), f"missing license/attribution: {LICENSE_FILE}")

        license_text = LICENSE_FILE.read_text(encoding="utf-8")
        self.assertIn("coredevices/PebbleOS", license_text)
        self.assertIn("7b70f00da5892d048b86a12c74584415994a15b9", license_text)
        self.assertIn("Apache", license_text)
        self.assertIn("Roboto", license_text)
        self.assertIn("Droid Serif", license_text)

        raw = BUNDLED_PSFP.read_bytes()
        entries = parse_psfp(raw)
        self.assertEqual(tuple(sorted(entries.keys())), tuple(sorted(EXPECTED_FULL_KEYS)))
        self.assertFalse(any(k.startswith("AGENCY_FB") for k in entries))

        full_text_keys = {
            "GOTHIC_09",
            "GOTHIC_14",
            "GOTHIC_14_BOLD",
            "GOTHIC_18",
            "GOTHIC_18_BOLD",
            "GOTHIC_24",
            "GOTHIC_24_BOLD",
            "GOTHIC_28",
            "GOTHIC_28_BOLD",
            "GOTHIC_36",
            "GOTHIC_36_BOLD",
            "BITHAM_30_BLACK",
            "BITHAM_42_BOLD",
            "BITHAM_42_LIGHT",
            "ROBOTO_CONDENSED_21",
            "DROID_SERIF_28_BOLD",
        }
        all_five_symbols_keys = {
            k for k in full_text_keys if k.startswith("GOTHIC_")
        } | {"ROBOTO_CONDENSED_21", "DROID_SERIF_28_BOLD"}
        numeric_keys = {
            "BITHAM_34_MEDIUM_NUMBERS",
            "BITHAM_42_MEDIUM_NUMBERS",
            "LECO_20_BOLD_NUMBERS",
            "LECO_26_BOLD_NUMBERS_AM_PM",
            "LECO_28_LIGHT_NUMBERS",
            "LECO_32_BOLD_NUMBERS",
            "LECO_36_BOLD_NUMBERS",
            "LECO_38_BOLD_NUMBERS",
            "LECO_42_NUMBERS",
            "LECO_60_REGULAR_NUMBERS",
            "LECO_60_BOLD_NUMBERS",
            "ROBOTO_BOLD_SUBSET_49",
        }
        unit_subset_keys = {"BITHAM_18_LIGHT_SUBSET", "BITHAM_34_LIGHT_SUBSET"}

        expected_heights = {
            "GOTHIC_09": 9,
            "GOTHIC_14": 14,
            "GOTHIC_24": 24,
            "GOTHIC_36": 36,
            "BITHAM_30_BLACK": 30,
            "BITHAM_42_BOLD": 42,
            "LECO_20_BOLD_NUMBERS": 20,
            "LECO_42_NUMBERS": 42,
            "LECO_60_BOLD_NUMBERS": 60,
            "ROBOTO_CONDENSED_21": 21,
            "ROBOTO_BOLD_SUBSET_49": 49,
            "DROID_SERIF_28_BOLD": 28,
        }

        rle4_count = 0
        for key, (_off, _length, pfo_blob) in entries.items():
            pfo = decode_pfo_v3(pfo_blob)
            self.assertEqual(pfo["wildcard_cp"], WILDCARD_CP, f"{key}: unexpected wildcard")
            self.assertIn(WILDCARD_CP, pfo["glyphs"], f"{key}: wildcard missing from glyph table")
            self.assertTrue(pfo["features"] & PFO_FEAT_OFFSET_16, f"{key}: expected OFFSET_16")
            if pfo["features"] & PFO_FEAT_RLE4:
                rle4_count += 1
            if key in expected_heights:
                self.assertEqual(pfo["max_height"], expected_heights[key], f"{key}: wrong max_height")

            if key in full_text_keys:
                for ch in ("A", "a", "0", "9", ":", "\u00b0", "\u2026"):
                    g = pfo["glyphs"].get(ord(ch))
                    self.assertIsNotNone(g, f"{key}: missing {ch!r}")
                    fg = sum(sum(r) for r in g["pixels"])
                    self.assertGreater(fg, 0, f"{key}: empty pixels for {ch!r}")
                if key in all_five_symbols_keys:
                    for ch in ("\u2013", "\u2014", "\u2022"):
                        g = pfo["glyphs"].get(ord(ch))
                        self.assertIsNotNone(g, f"{key}: missing symbol {ch!r}")
                        fg = sum(sum(r) for r in g["pixels"])
                        self.assertGreater(fg, 0, f"{key}: empty pixels for {ch!r}")
            elif key in numeric_keys:
                for ch in ("0", "1", "2", "3", "4", "5", "6", "7", "8", "9", ":"):
                    g = pfo["glyphs"].get(ord(ch))
                    self.assertIsNotNone(g, f"{key}: missing digit/colon {ch!r}")
                    fg = sum(sum(r) for r in g["pixels"])
                    self.assertGreater(fg, 0, f"{key}: empty pixels for {ch!r}")
                if key == "LECO_26_BOLD_NUMBERS_AM_PM":
                    for ch in ("A", "M", "P"):
                        g = pfo["glyphs"].get(ord(ch))
                        self.assertIsNotNone(g, f"{key}: missing AM/PM glyph {ch!r}")
                        fg = sum(sum(r) for r in g["pixels"])
                        self.assertGreater(fg, 0, f"{key}: empty pixels for {ch!r}")
            elif key in unit_subset_keys:
                for ch in ("k", "m", "i"):
                    g = pfo["glyphs"].get(ord(ch))
                    self.assertIsNotNone(g, f"{key}: missing unit glyph {ch!r}")
                    fg = sum(sum(r) for r in g["pixels"])
                    self.assertGreater(fg, 0, f"{key}: empty pixels for {ch!r}")

        # Most fonts fit <= 255 RLE4 units and must be RLE4 compressed.
        self.assertGreaterEqual(rle4_count, 25)

        # Compact subset of bundled asset (same 26 compact keys) must fit comfortably under 65 KB.
        compact_payload_bytes = sum(
            ((length + 3) // 4) * 4
            for k, (_off, length, _blob) in entries.items()
            if k not in COMPACT_OMITTED_KEYS
        )
        compact_total_est = PSFP_HEADER_SIZE + len(EXPECTED_COMPACT_KEYS) * PSFP_ENTRY_SIZE + compact_payload_bytes
        self.assertLess(
            compact_total_est,
            65_536,
            f"compact profile estimated at {compact_total_est} B >= 65536 B",
        )


if __name__ == "__main__":
    unittest.main()
