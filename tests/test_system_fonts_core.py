"""Core System Font Pack (PSFP), shared PFO reader, and POSIX ARM runner tests (Ticket #14)."""

from __future__ import annotations

import pathlib
import shutil
import struct
import subprocess
import tempfile
import unittest

import numpy as np

from tests.pbw_builder import build_pebble_app_bin

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
RUNNER_BIN = REPO_ROOT / "build" / "pebble-runner"
BUNDLED_PSFP = REPO_ROOT / "python" / "halo_atlas" / "assets" / "pebble_system_fonts.psfp"
FRAME_MAGIC = b"HALO"
FRAME_RGB888_BYTES = 256 * 256 * 3


def _find_qemu_arm() -> str:
    qemu = shutil.which("qemu-arm-static") or shutil.which("qemu-arm")
    if not qemu:
        raise RuntimeError("qemu-arm-static (or qemu-arm) not found on PATH")
    return qemu


def _parse_streamed_frames(stdout: bytes) -> list[np.ndarray]:
    frames: list[np.ndarray] = []
    pos = 0
    while pos < len(stdout):
        if pos + 8 > len(stdout) or stdout[pos : pos + 4] != FRAME_MAGIC:
            raise AssertionError(f"desynchronized frame stream at offset {pos}: {stdout[pos : pos + 8]!r}")
        (payload_len,) = struct.unpack_from("<I", stdout, pos + 4)
        if payload_len != FRAME_RGB888_BYTES or pos + 8 + payload_len > len(stdout):
            raise AssertionError(f"truncated or invalid frame payload size {payload_len} at {pos}")
        rgb = stdout[pos + 8 : pos + 8 + payload_len]
        frames.append(np.frombuffer(rgb, dtype=np.uint8).reshape(256, 256, 3).copy())
        pos += 8 + payload_len
    return frames


def _run_posix_runner(
    app_bin: bytes,
    *,
    system_fonts: pathlib.Path | None = None,
    resources_pbpack: bytes | None = None,
    platform: str = "chalk",
    max_frames: int = 1,
) -> tuple[int, list[np.ndarray], str]:
    qemu = _find_qemu_arm()
    with tempfile.TemporaryDirectory() as tmp:
        d = pathlib.Path(tmp)
        bin_path = d / "pebble-app.bin"
        bin_path.write_bytes(app_bin)

        cmd = [
            qemu,
            str(RUNNER_BIN),
            "--stream-frames",
            "--platform",
            platform,
            "--max-frames",
            str(max_frames),
        ]
        if resources_pbpack is not None:
            res_path = d / "app_resources.pbpack"
            res_path.write_bytes(resources_pbpack)
            cmd.extend(["--resources", str(res_path)])
        if system_fonts is not None:
            cmd.extend(["--system-fonts", str(system_fonts)])
        cmd.append(str(bin_path))

        proc = subprocess.run(cmd, capture_output=True, timeout=30)
        stderr = proc.stderr.decode("utf-8", errors="replace")
        frames = _parse_streamed_frames(proc.stdout) if proc.returncode == 0 else []
        return proc.returncode, frames, stderr


def _display_region(frame: np.ndarray, x: int, y: int, w: int, h: int, *, platform: str = "chalk") -> np.ndarray:
    ox, oy = (56, 44) if platform in ("basalt", "aplite") else (38, 38)
    return frame[oy + y : oy + y + h, ox + x : ox + x + w]


def _count_color(region: np.ndarray, rgb: tuple[int, int, int]) -> int:
    return int(np.count_nonzero(np.all(region == list(rgb), axis=2)))


class SystemFontsCoreTests(unittest.TestCase):
    def test_all_five_families_render_distinct_glyphs_degree_and_accurate_layout_sizes(self) -> None:
        """All 5 System Font families render pixel-authentic glyphs (including °) and exact layout metrics."""
        c_src = r"""
#include <stdint.h>
#include <stdbool.h>
#include <stddef.h>

typedef struct { uint8_t argb; } GColor8;
typedef struct { int16_t x; int16_t y; } GPoint;
typedef struct { int16_t w; int16_t h; } GSize;
typedef struct { GPoint origin; GSize size; } GRect;
typedef struct Window Window;
typedef struct Layer Layer;
typedef struct GContext GContext;
typedef void *GFont;
typedef void (*WindowHandler)(Window *);
typedef void (*LayerUpdateProc)(Layer *, GContext *);
typedef struct { WindowHandler load, appear, disappear, unload; } WindowHandlers;

extern Window *window_create(void);
extern void window_destroy(Window *);
extern Layer *window_get_root_layer(const Window *);
extern void window_set_window_handlers(Window *, WindowHandlers);
extern void window_set_background_color(Window *, GColor8);
extern void window_stack_push(Window *, bool);
extern void layer_set_update_proc(Layer *, LayerUpdateProc);
extern GFont fonts_get_system_font(const char *);
extern void graphics_context_set_text_color(GContext *, GColor8);
extern void graphics_context_set_fill_color(GContext *, GColor8);
extern void graphics_fill_rect(GContext *, GRect, uint16_t, uint8_t);
extern void graphics_draw_text(GContext *, const char *, GFont, GRect, uint8_t, uint8_t, void *);
extern GSize graphics_text_layout_get_content_size(const char *, GFont, GRect, uint8_t, uint8_t);
extern GSize graphics_text_layout_get_content_size_with_attributes(
    const char *, GFont, GRect, uint8_t, uint8_t, void *);
extern GSize graphics_text_layout_get_max_used_size(
    GContext *, const char *, GFont, GRect, uint8_t, uint8_t, void *);
extern void app_event_loop(void);

static bool check_size_all_apis(
    GContext *ctx, const char *text, GFont f, int16_t exp_w, int16_t exp_h) {
    GRect box = {{0, 0}, {180, 120}};
    GSize s1 = graphics_text_layout_get_content_size(text, f, box, 0, 0);
    GSize s2 = graphics_text_layout_get_content_size_with_attributes(text, f, box, 0, 0, NULL);
    GSize s3 = graphics_text_layout_get_max_used_size(ctx, text, f, box, 0, 0, NULL);
    return (s1.w == exp_w && s1.h == exp_h &&
            s2.w == exp_w && s2.h == exp_h &&
            s3.w == exp_w && s3.h == exp_h);
}

static void draw_cb(Layer *l, GContext *ctx) {
    (void)l;
    GFont f_gothic = fonts_get_system_font("RESOURCE_ID_GOTHIC_18_BOLD");
    GFont f_bitham = fonts_get_system_font("RESOURCE_ID_BITHAM_30_BLACK");
    GFont f_bitham_plain = fonts_get_system_font("RESOURCE_ID_BITHAM_42_LIGHT");
    GFont f_leco = fonts_get_system_font("RESOURCE_ID_LECO_20_BOLD_NUMBERS");
    GFont f_roboto = fonts_get_system_font("RESOURCE_ID_ROBOTO_CONDENSED_21");
    GFont f_droid = fonts_get_system_font("RESOURCE_ID_DROID_SERIF_28_BOLD");
    GFont f_gothic28 = fonts_get_system_font("RESOURCE_ID_GOTHIC_28_BOLD");

    graphics_context_set_text_color(ctx, (GColor8){0xFF});
    /* Row 0 (y=0..22): Gothic 18 Bold "72°F" (left) + LECO 20 Bold "12:34" (right) */
    graphics_draw_text(ctx, "72\xC2\xB0" "F", f_gothic, (GRect){{4, 0}, {80, 22}}, 0, 0, NULL);
    graphics_draw_text(ctx, "12:34", f_leco, (GRect){{90, 0}, {86, 22}}, 0, 0, NULL);

    /* Row 1 (y=24..56): Bitham 30 Black "72°" (left) + Roboto Condensed 21 "72°F" (right) */
    graphics_draw_text(ctx, "72\xC2\xB0", f_bitham, (GRect){{4, 24}, {80, 32}}, 0, 0, NULL);
    graphics_draw_text(ctx, "72\xC2\xB0" "F", f_roboto, (GRect){{90, 24}, {86, 32}}, 0, 0, NULL);

    /* Row 2 (y=60..92): Droid Serif 28 Bold "72°F" (left) vs Gothic 28 Bold "72°F" (right) */
    graphics_draw_text(ctx, "72\xC2\xB0" "F", f_droid, (GRect){{4, 60}, {80, 32}}, 0, 0, NULL);
    graphics_draw_text(ctx, "72\xC2\xB0" "F", f_gothic28, (GRect){{90, 60}, {80, 32}}, 0, 0, NULL);

    /* Row 3 (y=96..140): Bitham 42 Light (uncompressed PFO v3) "12" (left) + standalone "°" (right) */
    graphics_draw_text(ctx, "12", f_bitham_plain, (GRect){{4, 96}, {60, 44}}, 0, 0, NULL);
    graphics_draw_text(ctx, "\xC2\xB0", f_gothic28, (GRect){{90, 96}, {30, 32}}, 0, 0, NULL);

    /* Verify all 3 layout-measurement syscalls against independent PSFP metrics. */
    bool ok = true;
    ok = ok && check_size_all_apis(ctx, "72\xC2\xB0" "F", f_gothic, 31, 18);
    ok = ok && check_size_all_apis(ctx, "72\xC2\xB0", f_bitham, 51, 30);
    ok = ok && check_size_all_apis(ctx, "12", f_bitham_plain, 33, 42);
    ok = ok && check_size_all_apis(ctx, "12:34", f_leco, 56, 20);
    ok = ok && check_size_all_apis(ctx, "72\xC2\xB0" "F", f_roboto, 38, 21);
    ok = ok && check_size_all_apis(ctx, "72\xC2\xB0" "F", f_droid, 60, 28);
    if (ok) {
        graphics_context_set_fill_color(ctx, (GColor8){0xCC}); /* Green = all 6 metrics matched */
        graphics_fill_rect(ctx, (GRect){{140, 140}, {16, 16}}, 0, 0);
    }
}

static void on_load(Window *w) {
    layer_set_update_proc(window_get_root_layer(w), draw_cb);
}

int main(void) {
    Window *w = window_create();
    window_set_background_color(w, (GColor8){0xC0});
    window_set_window_handlers(w, (WindowHandlers){.load = on_load});
    window_stack_push(w, false);
    app_event_loop();
    window_destroy(w);
    return 0;
}
"""
        app_bin = build_pebble_app_bin(c_src, app_name="SysFontFamilies")

        rc_pack, frames_pack, stderr_pack = _run_posix_runner(app_bin, system_fonts=BUNDLED_PSFP)
        self.assertEqual(rc_pack, 0, f"runner failed with --system-fonts:\n{stderr_pack}")
        self.assertEqual(len(frames_pack), 1)
        f_pack = frames_pack[0]

        rc_dogica, frames_dogica, stderr_dogica = _run_posix_runner(app_bin, system_fonts=None)
        self.assertEqual(rc_dogica, 0, f"runner failed without --system-fonts:\n{stderr_dogica}")
        self.assertEqual(len(frames_dogica), 1)
        f_dogica = frames_dogica[0]

        # Green metrics-pass indicator swatch at (140, 140) must be set ONLY with the PSFP pack mounted.
        self.assertEqual(_count_color(_display_region(f_pack, 140, 140, 16, 16), (0, 255, 0)), 256)
        self.assertEqual(_count_color(_display_region(f_dogica, 140, 140, 16, 16), (0, 255, 0)), 0)

        # Every family band must render non-empty white pixels and differ from Dogica fallback.
        for label, box in [
            ("Gothic 18 Bold", (4, 0, 80, 22)),
            ("LECO 20 Bold", (90, 0, 86, 22)),
            ("Bitham 30 Black", (4, 24, 80, 32)),
            ("Roboto Condensed 21", (90, 24, 86, 32)),
            ("Droid Serif 28 Bold", (4, 60, 80, 32)),
            ("Bitham 42 Light (plain)", (4, 96, 60, 44)),
        ]:
            reg_pack = _display_region(f_pack, *box)
            reg_dogica = _display_region(f_dogica, *box)
            self.assertGreater(_count_color(reg_pack, (255, 255, 255)), 20, f"{label} rendered empty")
            diff = int(np.count_nonzero(np.any(reg_pack != reg_dogica, axis=2)))
            self.assertGreater(diff, 20, f"{label} did not differ visibly from Dogica fallback")

        # Non-ASCII degree symbol "°" renders cleanly with System Font Pack, 0 px under Dogica.
        deg_pack = _count_color(_display_region(f_pack, 90, 96, 30, 32), (255, 255, 255))
        deg_dogica = _count_color(_display_region(f_dogica, 90, 96, 30, 32), (255, 255, 255))
        self.assertGreater(deg_pack, 10, f"expected degree symbol pixels with PSFP, got {deg_pack}")
        self.assertEqual(deg_dogica, 0, f"expected 0 degree symbol pixels in Dogica fallback, got {deg_dogica}")

        # Same point size, different families (Droid Serif 28 Bold vs Gothic 28 Bold) must render distinctly.
        droid_box = _display_region(f_pack, 4, 60, 80, 32)
        gothic28_box = _display_region(f_pack, 90, 60, 80, 32)
        family_diff = int(np.count_nonzero(np.any(droid_box != gothic28_box, axis=2)))
        self.assertGreater(family_diff, 50, "Droid Serif 28 Bold and Gothic 28 Bold rendered identically")

    def test_aliases_unknown_key_nearest_gothic_fallback_and_handle_stability(self) -> None:
        """Canonical aliases, unknown-key nearest-Gothic fallback, and repeated handle stability."""
        c_src = r"""
#include <stdint.h>
#include <stdbool.h>
#include <stddef.h>

typedef struct { uint8_t argb; } GColor8;
typedef struct { int16_t x; int16_t y; } GPoint;
typedef struct { int16_t w; int16_t h; } GSize;
typedef struct { GPoint origin; GSize size; } GRect;
typedef struct Window Window;
typedef struct Layer Layer;
typedef struct GContext GContext;
typedef void *GFont;
typedef void (*WindowHandler)(Window *);
typedef void (*LayerUpdateProc)(Layer *, GContext *);
typedef struct { WindowHandler load, appear, disappear, unload; } WindowHandlers;

extern Window *window_create(void);
extern void window_destroy(Window *);
extern Layer *window_get_root_layer(const Window *);
extern void window_set_window_handlers(Window *, WindowHandlers);
extern void window_set_background_color(Window *, GColor8);
extern void window_stack_push(Window *, bool);
extern void layer_set_update_proc(Layer *, LayerUpdateProc);
extern GFont fonts_get_system_font(const char *);
extern void graphics_context_set_fill_color(GContext *, GColor8);
extern void graphics_fill_rect(GContext *, GRect, uint16_t, uint8_t);
extern GSize graphics_text_layout_get_content_size(const char *, GFont, GRect, uint8_t, uint8_t);
extern void app_event_loop(void);

static int g_fail_code = 0;

static void draw_cb(Layer *l, GContext *ctx) {
    (void)l;
    GFont g09 = fonts_get_system_font("RESOURCE_ID_GOTHIC_09");
    GFont g14 = fonts_get_system_font("RESOURCE_ID_GOTHIC_14");
    GFont g14b = fonts_get_system_font("RESOURCE_ID_GOTHIC_14_BOLD");
    GFont g18b = fonts_get_system_font("RESOURCE_ID_GOTHIC_18_BOLD");
    GFont g24 = fonts_get_system_font("RESOURCE_ID_GOTHIC_24");
    GFont g24b = fonts_get_system_font("RESOURCE_ID_GOTHIC_24_BOLD");
    GFont leco20 = fonts_get_system_font("RESOURCE_ID_LECO_20_BOLD_NUMBERS");
    GFont leco26 = fonts_get_system_font("RESOURCE_ID_LECO_26_BOLD_NUMBERS_AM_PM");
    GFont leco60r = fonts_get_system_font("RESOURCE_ID_LECO_60_REGULAR_NUMBERS");
    GFont leco60b = fonts_get_system_font("RESOURCE_ID_LECO_60_BOLD_NUMBERS");

    if (fonts_get_system_font("RESOURCE_ID_FONT_FALLBACK") != g14) { g_fail_code = 1; return; }
    if (fonts_get_system_font("RESOURCE_ID_FONT_FALLBACK_INTERNAL") != g14) { g_fail_code = 2; return; }
    if (fonts_get_system_font("FONT_KEY_GOTHIC_14") != g14) { g_fail_code = 3; return; }
    if (fonts_get_system_font("GOTHIC_14") != g14) { g_fail_code = 4; return; }
    if (fonts_get_system_font("RESOURCE_ID_GOTHIC_9") != g09) { g_fail_code = 5; return; }
    if (fonts_get_system_font("RESOURCE_ID_LECO_26_BOLD_NUMBERS") != leco26) { g_fail_code = 6; return; }
    if (fonts_get_system_font("RESOURCE_ID_LECO_20_BOLD_NUMBERS_AM_PM") != leco20) { g_fail_code = 7; return; }
    if (fonts_get_system_font("RESOURCE_ID_LECO_60_NUMBERS_AM_PM") != leco60r) { g_fail_code = 8; return; }
    if (fonts_get_system_font("RESOURCE_ID_LECO_60_REGULAR_NUMBERS_AM_PM") != leco60r) { g_fail_code = 9; return; }
    if (fonts_get_system_font("RESOURCE_ID_LECO_60_BOLD_NUMBERS_AM_PM") != leco60b) { g_fail_code = 10; return; }

    /* Unknown keys fall back to nearest Gothic size (preferring _BOLD when key mentions BOLD). */
    if (fonts_get_system_font("RESOURCE_ID_UNKNOWN_22") != g24) { g_fail_code = 11; return; }
    if (fonts_get_system_font("RESOURCE_ID_UNKNOWN_20_BOLD") != g18b) { g_fail_code = 12; return; }
    if (fonts_get_system_font("RESOURCE_ID_UNKNOWN_24_BOLD") != g24b) { g_fail_code = 13; return; }
    if (fonts_get_system_font("RESOURCE_ID_MYSTERY_FONT") != g14) { g_fail_code = 14; return; }
    if (fonts_get_system_font("RESOURCE_ID_MYSTERY_BOLD_FONT") != g14b) { g_fail_code = 15; return; }

    /* Handle stability across 40 repeated lookups. */
    for (int i = 0; i < 40; ++i) {
        if (fonts_get_system_font("RESOURCE_ID_GOTHIC_24_BOLD") != g24b) { g_fail_code = 16; return; }
        if (fonts_get_system_font("RESOURCE_ID_LECO_60_NUMBERS") != leco60r) { g_fail_code = 17; return; }
    }

    /* Verify LECO_60_REGULAR_NUMBERS (plain uncompressed) measures real height 60. */
    GSize s60 = graphics_text_layout_get_content_size("12", leco60r, (GRect){{0, 0}, {180, 100}}, 0, 0);
    if (s60.w != 68 || s60.h != 60) { g_fail_code = 18; return; }

    graphics_context_set_fill_color(ctx, (GColor8){0xCC});
    graphics_fill_rect(ctx, (GRect){{10, 10}, {20, 20}}, 0, 0);
}

static void on_load(Window *w) {
    layer_set_update_proc(window_get_root_layer(w), draw_cb);
}

int main(void) {
    Window *w = window_create();
    window_set_background_color(w, (GColor8){0xC0});
    window_set_window_handlers(w, (WindowHandlers){.load = on_load});
    window_stack_push(w, false);
    app_event_loop();
    window_destroy(w);
    return g_fail_code;
}
"""
        app_bin = build_pebble_app_bin(c_src, app_name="SysFontAliases")
        rc, frames, stderr = _run_posix_runner(app_bin, system_fonts=BUNDLED_PSFP)
        self.assertEqual(rc, 0, f"runner failed:\n{stderr}")
        self.assertIn("App exited cleanly (rc=0,", stderr)
        self.assertEqual(len(frames), 1)
        self.assertEqual(_count_color(_display_region(frames[0], 10, 10, 20, 20), (0, 255, 0)), 400)

        # Also verify bidirectional GOTHIC_09 -> GOTHIC_9 alias on a custom PSFP pack naming its key "GOTHIC_9".
        from tests.test_resources_bitmaps_fonts_fb import _build_pfo_v3_rle4_font

        g9_bits = [1] * 16
        pfo_g9 = _build_pfo_v3_rle4_font(9, {ord("A"): (4, 4, 0, 1, 6, g9_bits)})
        psfp_g9 = bytearray(12 + 40)
        struct.pack_into("<4sHHI", psfp_g9, 0, b"PSFP", 1, 1, 0)
        struct.pack_into("<32sII", psfp_g9, 12, b"GOTHIC_9", 52, len(pfo_g9))
        psfp_g9.extend(pfo_g9)

        c_src_g9 = r"""
#include <stdint.h>
#include <stdbool.h>
typedef struct { uint8_t argb; } GColor8;
typedef struct { int16_t x; int16_t y; } GPoint;
typedef struct { int16_t w; int16_t h; } GSize;
typedef struct { GPoint origin; GSize size; } GRect;
typedef struct Window Window;
typedef struct Layer Layer;
typedef struct GContext GContext;
typedef void *GFont;
typedef void (*WindowHandler)(Window *);
typedef void (*LayerUpdateProc)(Layer *, GContext *);
typedef struct { WindowHandler load, appear, disappear, unload; } WindowHandlers;
extern Window *window_create(void);
extern void window_destroy(Window *);
extern Layer *window_get_root_layer(const Window *);
extern void window_set_window_handlers(Window *, WindowHandlers);
extern void window_stack_push(Window *, bool);
extern void layer_set_update_proc(Layer *, LayerUpdateProc);
extern GFont fonts_get_system_font(const char *);
extern GSize graphics_text_layout_get_content_size(const char *, GFont, GRect, uint8_t, uint8_t);
extern void app_event_loop(void);
static int g_rc = 0;
static void draw_cb(Layer *l, GContext *ctx) {
    (void)l; (void)ctx;
    GFont f09 = fonts_get_system_font("RESOURCE_ID_GOTHIC_09");
    GFont f9 = fonts_get_system_font("RESOURCE_ID_GOTHIC_9");
    GSize sz = graphics_text_layout_get_content_size("AA", f09, (GRect){{0, 0}, {100, 50}}, 0, 0);
    if (f09 != f9 || sz.w != 12 || sz.h != 9) g_rc = 1;
}
static void on_load(Window *w) { layer_set_update_proc(window_get_root_layer(w), draw_cb); }
int main(void) {
    Window *w = window_create();
    window_set_window_handlers(w, (WindowHandlers){.load = on_load});
    window_stack_push(w, false);
    app_event_loop();
    window_destroy(w);
    return g_rc;
}
"""
        g9_bin = build_pebble_app_bin(c_src_g9, app_name="Gothic09To9")
        with tempfile.TemporaryDirectory() as tmp:
            psfp_path = pathlib.Path(tmp) / "g9.psfp"
            psfp_path.write_bytes(bytes(psfp_g9))
            rc9, frames9, stderr9 = _run_posix_runner(g9_bin, system_fonts=psfp_path)
            self.assertEqual(rc9, 0, stderr9)
            self.assertIn("App exited cleanly (rc=0,", stderr9)
            self.assertEqual(len(frames9), 1)

    def test_custom_pfo_and_system_font_coexistence_and_unload_safety(self) -> None:
        """Custom PFO fonts and System Fonts coexist; fonts_unload_custom_font safely ignores System Font handles."""
        from tests.test_resources_bitmaps_fonts_fb import (
            _build_pbpack,
            _build_pfo_v2_font,
            _build_pfo_v3_rle4_font,
        )

        c_src = r"""
#include <stdint.h>
#include <stdbool.h>
#include <stddef.h>

typedef struct { uint8_t argb; } GColor8;
typedef struct { int16_t x; int16_t y; } GPoint;
typedef struct { int16_t w; int16_t h; } GSize;
typedef struct { GPoint origin; GSize size; } GRect;
typedef struct Window Window;
typedef struct Layer Layer;
typedef struct GContext GContext;
typedef void *ResHandle;
typedef void *GFont;
typedef void (*WindowHandler)(Window *);
typedef void (*LayerUpdateProc)(Layer *, GContext *);
typedef struct { WindowHandler load, appear, disappear, unload; } WindowHandlers;

extern Window *window_create(void);
extern void window_destroy(Window *);
extern Layer *window_get_root_layer(const Window *);
extern void window_set_window_handlers(Window *, WindowHandlers);
extern void window_set_background_color(Window *, GColor8);
extern void window_stack_push(Window *, bool);
extern void layer_set_update_proc(Layer *, LayerUpdateProc);
extern ResHandle resource_get_handle(uint32_t);
extern GFont fonts_load_custom_font(ResHandle);
extern void fonts_unload_custom_font(GFont);
extern GFont fonts_get_system_font(const char *);
extern void graphics_context_set_text_color(GContext *, GColor8);
extern void graphics_draw_text(GContext *, const char *, GFont, GRect, uint8_t, uint8_t, void *);
extern GSize graphics_text_layout_get_content_size(const char *, GFont, GRect, uint8_t, uint8_t);
extern void app_event_loop(void);

static GFont s_custom_v2;
static GFont s_custom_v3;
static GFont s_sys;
static int g_fail = 0;

static void draw_cb(Layer *l, GContext *ctx) {
    (void)l;
    /* Draw custom PFO v2 'X' at (10, 10) in Red */
    graphics_context_set_text_color(ctx, (GColor8){0xF0});
    graphics_draw_text(ctx, "X", s_custom_v2, (GRect){{10, 10}, {30, 20}}, 0, 0, NULL);

    /* Draw custom PFO v3 RLE4 '+' at (40, 10) in Green */
    graphics_context_set_text_color(ctx, (GColor8){0xCC});
    graphics_draw_text(ctx, "+", s_custom_v3, (GRect){{40, 10}, {30, 20}}, 0, 0, NULL);

    /* Calling fonts_unload_custom_font on a System Font handle must be a safe no-op! */
    fonts_unload_custom_font(s_sys);
    GSize s_hi = graphics_text_layout_get_content_size("HI", s_sys, (GRect){{0, 0}, {100, 50}}, 0, 0);
    if (s_hi.w != 14 || s_hi.h != 24) {
        g_fail = 1;
        return;
    }

    graphics_context_set_text_color(ctx, (GColor8){0xFF});
    graphics_draw_text(ctx, "HI", s_sys, (GRect){{10, 40}, {80, 40}}, 0, 0, NULL);
}

static void on_load(Window *w) {
    /* Request > 20 System Font lookups BEFORE loading custom fonts to verify slot isolation. */
    const char *keys[4] = {
        "RESOURCE_ID_GOTHIC_14",
        "RESOURCE_ID_GOTHIC_18_BOLD",
        "RESOURCE_ID_BITHAM_30_BLACK",
        "RESOURCE_ID_LECO_20_BOLD_NUMBERS",
    };
    for (int i = 0; i < 24; ++i) {
        (void)fonts_get_system_font(keys[i & 3]);
    }
    s_sys = fonts_get_system_font("RESOURCE_ID_GOTHIC_24_BOLD");
    s_custom_v2 = fonts_load_custom_font(resource_get_handle(1));
    s_custom_v3 = fonts_load_custom_font(resource_get_handle(2));
    layer_set_update_proc(window_get_root_layer(w), draw_cb);
}

int main(void) {
    Window *w = window_create();
    window_set_background_color(w, (GColor8){0xC0});
    window_set_window_handlers(w, (WindowHandlers){.load = on_load});
    window_stack_push(w, false);
    app_event_loop();
    fonts_unload_custom_font(s_custom_v2);
    fonts_unload_custom_font(s_custom_v3);
    window_destroy(w);
    return g_fail;
}
"""
        x_bits = [1 if (r == c or r + c == 5) else 0 for r in range(6) for c in range(6)]
        pfo_v2 = _build_pfo_v2_font(10, {ord("X"): (6, 6, 0, 2, 8, x_bits)})
        plus_bits = [1 if (r == 2 or c == 2) else 0 for r in range(5) for c in range(5)]
        pfo_v3 = _build_pfo_v3_rle4_font(8, {ord("+"): (5, 5, 0, 1, 7, plus_bits)})

        app_bin = build_pebble_app_bin(c_src, app_name="CoexistFonts")
        pbpack = _build_pbpack([pfo_v2, pfo_v3])

        rc, frames, stderr = _run_posix_runner(app_bin, system_fonts=BUNDLED_PSFP, resources_pbpack=pbpack)
        self.assertEqual(rc, 0, f"runner failed:\n{stderr}")
        self.assertIn("App exited cleanly (rc=0,", stderr)
        self.assertEqual(len(frames), 1)
        f = frames[0]

        def px(x: int, y: int) -> tuple[int, int, int]:
            r, g, b = f[38 + y, 38 + x]
            return int(r), int(g), int(b)

        for r in range(6):
            for c in range(6):
                expected = (255, 0, 0) if (r == c or r + c == 5) else (0, 0, 0)
                self.assertEqual(px(10 + c, 12 + r), expected)
        for r in range(5):
            for c in range(5):
                expected = (0, 255, 0) if (r == 2 or c == 2) else (0, 0, 0)
                self.assertEqual(px(40 + c, 11 + r), expected)

        self.assertGreater(_count_color(_display_region(f, 10, 40, 80, 40), (255, 255, 255)), 40)

    def test_missing_invalid_or_corrupt_system_fonts_flag_behavior(self) -> None:
        """Missing --system-fonts degrades to Dogica; nonexistent path exits 2; corrupt pack logs error and degrades."""
        c_src = r"""
#include <stdint.h>
#include <stdbool.h>
#include <stddef.h>

typedef struct { uint8_t argb; } GColor8;
typedef struct { int16_t x; int16_t y; } GPoint;
typedef struct { int16_t w; int16_t h; } GSize;
typedef struct { GPoint origin; GSize size; } GRect;
typedef struct Window Window;
typedef struct Layer Layer;
typedef struct GContext GContext;
typedef void *GFont;
typedef void (*WindowHandler)(Window *);
typedef void (*LayerUpdateProc)(Layer *, GContext *);
typedef struct { WindowHandler load, appear, disappear, unload; } WindowHandlers;

extern Window *window_create(void);
extern void window_destroy(Window *);
extern Layer *window_get_root_layer(const Window *);
extern void window_set_window_handlers(Window *, WindowHandlers);
extern void window_set_background_color(Window *, GColor8);
extern void window_stack_push(Window *, bool);
extern void layer_set_update_proc(Layer *, LayerUpdateProc);
extern GFont fonts_get_system_font(const char *);
extern GSize graphics_text_layout_get_content_size(const char *, GFont, GRect, uint8_t, uint8_t);
extern void app_event_loop(void);

static int g_rc = 0;

static void draw_cb(Layer *l, GContext *ctx) {
    (void)l;
    (void)ctx;
    GRect box = {{0, 0}, {180, 120}};
    GSize s1 = graphics_text_layout_get_content_size(
        "A", fonts_get_system_font("RESOURCE_ID_GOTHIC_14"), box, 0, 0);
    GSize s2 = graphics_text_layout_get_content_size(
        "A", fonts_get_system_font("RESOURCE_ID_GOTHIC_24_BOLD"), box, 0, 0);
    GSize s3 = graphics_text_layout_get_content_size(
        "A", fonts_get_system_font("RESOURCE_ID_BITHAM_42_BOLD"), box, 0, 0);
    /* Dogica fallback heights are 10 (1x), 20 (2x), 30 (3x). */
    if (s1.h != 10 || s2.h != 20 || s3.h != 30) {
        g_rc = 99;
    }
}

static void on_load(Window *w) {
    layer_set_update_proc(window_get_root_layer(w), draw_cb);
}

int main(void) {
    Window *w = window_create();
    window_set_background_color(w, (GColor8){0xC0});
    window_set_window_handlers(w, (WindowHandlers){.load = on_load});
    window_stack_push(w, false);
    app_event_loop();
    window_destroy(w);
    return g_rc;
}
"""
        app_bin = build_pebble_app_bin(c_src, app_name="DogicaFallback")

        # 1) Omitting --system-fonts cleanly uses Dogica (10/20/30 heights, zero errors).
        rc_none, frames_none, stderr_none = _run_posix_runner(app_bin, system_fonts=None)
        self.assertEqual(rc_none, 0, stderr_none)
        self.assertIn("App exited cleanly (rc=0,", stderr_none)
        self.assertEqual(len(frames_none), 1)
        self.assertNotIn("pebble_font:", stderr_none)

        # 2) Explicit nonexistent --system-fonts path fails cleanly with rc=2.
        with tempfile.TemporaryDirectory() as tmp:
            missing = pathlib.Path(tmp) / "missing.psfp"
            rc_missing, _, stderr_missing = _run_posix_runner(app_bin, system_fonts=missing)
            self.assertEqual(rc_missing, 2)
            self.assertIn("failed to read system font pack", stderr_missing)

            # 3) Corrupt PSFP payload logs an error and degrades gracefully to Dogica.
            corrupt = pathlib.Path(tmp) / "corrupt.psfp"
            corrupt.write_bytes(b"NOPE" + b"\x00" * 32)
            rc_corrupt, frames_corrupt, stderr_corrupt = _run_posix_runner(app_bin, system_fonts=corrupt)
            self.assertEqual(rc_corrupt, 0, stderr_corrupt)
            self.assertIn("App exited cleanly (rc=0,", stderr_corrupt)
            self.assertIn("pebble_font:", stderr_corrupt)
            self.assertEqual(len(frames_corrupt), 1)


if __name__ == "__main__":
    unittest.main()
