"""Desktop System Font Pack wiring, UI widget defaults, override & CLI tests (Ticket #15)."""

from __future__ import annotations

import os
import pathlib
import shutil
import struct
import subprocess
import tempfile
import unittest
from unittest import mock

import numpy as np
from PIL import Image

from tests.pbw_builder import build_pebble_app_bin
from tests.watchapp_harness import pack_pbw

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
    platform: str = "basalt",
    max_frames: int = 1,
    time_epoch: int | None = 1735655400,
) -> tuple[int, list[np.ndarray], str]:
    qemu = _find_qemu_arm()
    with tempfile.TemporaryDirectory() as tmp:
        bin_path = pathlib.Path(tmp) / "pebble-app.bin"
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
        if time_epoch is not None:
            cmd.extend(["--time-epoch", str(time_epoch)])
        if system_fonts is not None:
            cmd.extend(["--system-fonts", str(system_fonts)])
        cmd.append(str(bin_path))
        proc = subprocess.run(cmd, capture_output=True, timeout=30)
        stderr = proc.stderr.decode("utf-8", errors="replace")
        frames = _parse_streamed_frames(proc.stdout) if proc.returncode == 0 else []
        return proc.returncode, frames, stderr


def _display_region(
    frame: np.ndarray, x: int, y: int, w: int, h: int, *, platform: str = "basalt"
) -> np.ndarray:
    ox, oy = (56, 44) if platform in ("basalt", "aplite") else (38, 38)
    return frame[oy + y : oy + y + h, ox + x : ox + x + w]


def _count_color(region: np.ndarray, rgb: tuple[int, int, int]) -> int:
    return int(np.count_nonzero(np.all(region == list(rgb), axis=2)))


class BuiltInWidgetSystemFontDefaultsTests(unittest.TestCase):
    def test_text_layer_defaults_to_gothic_14_bold_with_pack_and_dogica_without(self) -> None:
        """TextLayer without text_layer_set_font matches explicit GOTHIC_14_BOLD and falls back to Dogica."""
        c_src = r"""
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

typedef struct { uint8_t argb; } GColor8;
typedef struct { int16_t x; int16_t y; } GPoint;
typedef struct { int16_t w; int16_t h; } GSize;
typedef struct { GPoint origin; GSize size; } GRect;
typedef struct Window Window;
typedef struct Layer Layer;
typedef struct TextLayer TextLayer;
typedef void *GFont;
typedef void (*WindowHandler)(Window *);
typedef struct { WindowHandler load, appear, disappear, unload; } WindowHandlers;

extern Window *window_create(void);
extern void window_destroy(Window *);
extern Layer *window_get_root_layer(const Window *);
extern void window_set_background_color(Window *, GColor8);
extern void window_set_window_handlers(Window *, WindowHandlers);
extern void window_stack_push(Window *, bool);
extern void layer_add_child(Layer *, Layer *);
extern TextLayer *text_layer_create(GRect);
extern void text_layer_destroy(TextLayer *);
extern Layer *text_layer_get_layer(TextLayer *);
extern void text_layer_set_text(TextLayer *, const char *);
extern void text_layer_set_background_color(TextLayer *, GColor8);
extern void text_layer_set_text_color(TextLayer *, GColor8);
extern void text_layer_set_font(TextLayer *, GFont);
extern GSize text_layer_get_content_size(TextLayer *);
extern GFont fonts_get_system_font(const char *);
extern void app_event_loop(void);

static TextLayer *s_tl_default;
static TextLayer *s_tl_explicit;
static int s_rc = 0;

static void on_load(Window *w) {
    Layer *root = window_get_root_layer(w);

    /* Top band (y=10..34): default TextLayer (no text_layer_set_font call) */
    s_tl_default = text_layer_create((GRect){{4, 10}, {136, 24}});
    text_layer_set_background_color(s_tl_default, (GColor8){0xC0u});
    text_layer_set_text_color(s_tl_default, (GColor8){0xFFu});
    text_layer_set_text(s_tl_default, "Hello 72F");
    layer_add_child(root, text_layer_get_layer(s_tl_default));

    /* Bottom band (y=50..74): explicit GOTHIC_14_BOLD */
    s_tl_explicit = text_layer_create((GRect){{4, 50}, {136, 24}});
    text_layer_set_background_color(s_tl_explicit, (GColor8){0xC0u});
    text_layer_set_text_color(s_tl_explicit, (GColor8){0xFFu});
    text_layer_set_font(s_tl_explicit, fonts_get_system_font("RESOURCE_ID_GOTHIC_14_BOLD"));
    text_layer_set_text(s_tl_explicit, "Hello 72F");
    layer_add_child(root, text_layer_get_layer(s_tl_explicit));

    GSize sz_def = text_layer_get_content_size(s_tl_default);
    GSize sz_exp = text_layer_get_content_size(s_tl_explicit);
    if (sz_def.w != sz_exp.w || sz_def.h != sz_exp.h) {
        s_rc = 11;
    }
}

int main(void) {
    Window *w = window_create();
    window_set_background_color(w, (GColor8){0xC0u});
    window_set_window_handlers(w, (WindowHandlers){.load = on_load});
    window_stack_push(w, false);
    app_event_loop();
    text_layer_destroy(s_tl_default);
    text_layer_destroy(s_tl_explicit);
    window_destroy(w);
    return s_rc;
}
"""
        app_bin = build_pebble_app_bin(c_src, app_name="TextLayerDefaultFont")

        rc_pack, frames_pack, err_pack = _run_posix_runner(app_bin, system_fonts=BUNDLED_PSFP)
        self.assertEqual(rc_pack, 0, f"failed with pack:\n{err_pack}")
        f_pack = frames_pack[0]

        rc_dogica, frames_dogica, err_dogica = _run_posix_runner(app_bin, system_fonts=None)
        self.assertEqual(rc_dogica, 0, f"failed without pack:\n{err_dogica}")
        f_dogica = frames_dogica[0]

        def_pack = _display_region(f_pack, 4, 10, 136, 24)
        exp_pack = _display_region(f_pack, 4, 50, 136, 24)
        def_dogica = _display_region(f_dogica, 4, 10, 136, 24)
        exp_dogica = _display_region(f_dogica, 4, 50, 136, 24)

        self.assertGreater(_count_color(def_pack, (255, 255, 255)), 40)
        self.assertTrue(
            np.array_equal(def_pack, exp_pack),
            "Default TextLayer must render identically to explicit RESOURCE_ID_GOTHIC_14_BOLD",
        )
        self.assertTrue(
            np.array_equal(def_dogica, exp_dogica),
            "Unmounted default TextLayer must match unmounted GOTHIC_14_BOLD (1x Dogica)",
        )
        diff = int(np.count_nonzero(np.any(def_pack != def_dogica, axis=2)))
        self.assertGreater(diff, 30, "TextLayer default with PSFP must visibly differ from Dogica fallback")

    def test_status_bar_and_menu_widgets_use_authentic_gothic_defaults(self) -> None:
        """StatusBarLayer (GOTHIC_14), MenuLayer, and SimpleMenuLayer (GOTHIC_24_BOLD/18/14_BOLD) fit cleanly."""
        c_src = r"""
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

typedef struct { uint8_t argb; } GColor8;
typedef struct { int16_t x; int16_t y; } GPoint;
typedef struct { int16_t w; int16_t h; } GSize;
typedef struct { GPoint origin; GSize size; } GRect;
typedef struct Window Window;
typedef struct Layer Layer;
typedef struct GContext GContext;
typedef struct StatusBarLayer StatusBarLayer;
typedef struct SimpleMenuLayer SimpleMenuLayer;
typedef struct GBitmap GBitmap;
typedef void (*WindowHandler)(Window *);
typedef struct { WindowHandler load, appear, disappear, unload; } WindowHandlers;
typedef void (*SimpleMenuLayerSelectCallback)(int index, void *context);
typedef struct {
    const char *title;
    const char *subtitle;
    GBitmap *icon;
    SimpleMenuLayerSelectCallback callback;
} SimpleMenuItem;
typedef struct {
    const char *title;
    const SimpleMenuItem *items;
    uint32_t num_items;
} SimpleMenuSection;

extern Window *window_create(void);
extern void window_destroy(Window *);
extern Layer *window_get_root_layer(const Window *);
extern void window_set_background_color(Window *, GColor8);
extern void window_set_window_handlers(Window *, WindowHandlers);
extern void window_stack_push(Window *, bool);
extern void layer_add_child(Layer *, Layer *);
extern StatusBarLayer *status_bar_layer_create(void);
extern void status_bar_layer_destroy(StatusBarLayer *);
extern Layer *status_bar_layer_get_layer(StatusBarLayer *);
extern void status_bar_layer_set_colors(StatusBarLayer *, GColor8 bg, GColor8 fg);
extern void status_bar_layer_set_separator_mode(StatusBarLayer *, uint8_t mode);
extern SimpleMenuLayer *simple_menu_layer_create(
    GRect frame, Window *win, const SimpleMenuSection *sections, int32_t num_sections, void *ctx);
extern void simple_menu_layer_destroy(SimpleMenuLayer *);
extern Layer *simple_menu_layer_get_layer(const SimpleMenuLayer *);
extern void app_event_loop(void);

static StatusBarLayer *s_sb;
static SimpleMenuLayer *s_sm;
static SimpleMenuItem s_items[2];
static SimpleMenuSection s_sections[1];

static void on_load(Window *w) {
    Layer *root = window_get_root_layer(w);

    s_sb = status_bar_layer_create();
    status_bar_layer_set_colors(s_sb, (GColor8){0xF0u}, (GColor8){0xFFu});
    status_bar_layer_set_separator_mode(s_sb, 1u);
    layer_add_child(root, status_bar_layer_get_layer(s_sb));

    s_items[0] = (SimpleMenuItem){.title = "Weather", .subtitle = "Sunny 72F", .icon = NULL, .callback = NULL};
    s_items[1] = (SimpleMenuItem){.title = "Alarms", .subtitle = NULL, .icon = NULL, .callback = NULL};
    s_sections[0] = (SimpleMenuSection){.title = "APPS", .items = s_items, .num_items = 2u};

    /* Positioned directly below 16px status bar: header y=16..31, row0 y=32..75, row1 y=76..119 */
    s_sm = simple_menu_layer_create((GRect){{0, 16}, {144, 152}}, w, s_sections, 1, NULL);
    layer_add_child(root, simple_menu_layer_get_layer(s_sm));
}

int main(void) {
    Window *w = window_create();
    window_set_background_color(w, (GColor8){0xFFu});
    window_set_window_handlers(w, (WindowHandlers){.load = on_load});
    window_stack_push(w, false);
    app_event_loop();
    simple_menu_layer_destroy(s_sm);
    status_bar_layer_destroy(s_sb);
    window_destroy(w);
    return 0;
}
"""
        app_bin = build_pebble_app_bin(c_src, app_name="WidgetGothicDefaults")

        rc_pack, frames_pack, err_pack = _run_posix_runner(app_bin, system_fonts=BUNDLED_PSFP)
        self.assertEqual(rc_pack, 0, err_pack)
        f_pack = frames_pack[0]

        rc_dogica, frames_dogica, err_dogica = _run_posix_runner(app_bin, system_fonts=None)
        self.assertEqual(rc_dogica, 0, err_dogica)
        f_dogica = frames_dogica[0]

        # 1. StatusBarLayer (y=0..15): clock text renders in GOTHIC_14, distinct from Dogica, y=15 separator clean
        sb_pack = _display_region(f_pack, 44, 0, 56, 15)
        sb_dogica = _display_region(f_dogica, 44, 0, 56, 15)
        self.assertGreater(_count_color(sb_pack, (255, 255, 255)), 25)
        self.assertGreater(_count_color(sb_dogica, (255, 255, 255)), 25)
        self.assertGreater(
            int(np.count_nonzero(np.any(sb_pack != sb_dogica, axis=2))),
            20,
            "StatusBarLayer clock text must render with GOTHIC_14 instead of 1x Dogica when pack is mounted",
        )
        # Dotted separator row y=15 must stay intact (odd pixels red, even pixels white) across full width
        sep_pack = _display_region(f_pack, 0, 15, 144, 1)[0]
        for x in range(0, 144, 2):
            self.assertEqual(tuple(int(c) for c in sep_pack[x]), (255, 255, 255), f"sep even x={x}")
            self.assertEqual(tuple(int(c) for c in sep_pack[x + 1]), (255, 0, 0), f"sep odd x={x + 1}")

        # 2. Section header (y=16..31): GOTHIC_14_BOLD, distinct from Dogica
        hdr_pack = _display_region(f_pack, 0, 16, 100, 16)
        hdr_dogica = _display_region(f_dogica, 0, 16, 100, 16)
        self.assertGreater(_count_color(hdr_pack, (0, 0, 0)), 25)
        self.assertGreater(
            int(np.count_nonzero(np.any(hdr_pack != hdr_dogica, axis=2))),
            20,
            "Menu section header must render with GOTHIC_14_BOLD instead of 1x Dogica",
        )

        # 3. Row 0 selected (y=32..75, black bg + white fg): title (GOTHIC_24_BOLD) in top half & subtitle (GOTHIC_18) in bottom half
        r0_title_pack = _display_region(f_pack, 4, 32, 136, 22)
        r0_sub_pack = _display_region(f_pack, 4, 54, 136, 22)
        r0_title_dogica = _display_region(f_dogica, 4, 32, 136, 22)
        r0_sub_dogica = _display_region(f_dogica, 4, 54, 136, 22)
        self.assertGreater(_count_color(r0_title_pack, (255, 255, 255)), 80)
        self.assertGreater(_count_color(r0_sub_pack, (255, 255, 255)), 50)
        self.assertGreater(
            int(np.count_nonzero(np.any(r0_title_pack != r0_title_dogica, axis=2))),
            50,
            "Menu row title must render with GOTHIC_24_BOLD instead of 2x Dogica",
        )
        self.assertGreater(
            int(np.count_nonzero(np.any(r0_sub_pack != r0_sub_dogica, axis=2))),
            40,
            "Menu row subtitle must render with GOTHIC_18 instead of 1x Dogica",
        )

        # 4. Row 1 unselected title-only (y=76..119, white bg + black fg): GOTHIC_24_BOLD centered
        r1_pack = _display_region(f_pack, 4, 76, 136, 44)
        r1_dogica = _display_region(f_dogica, 4, 76, 136, 44)
        self.assertGreater(_count_color(r1_pack, (0, 0, 0)), 80)
        self.assertGreater(
            int(np.count_nonzero(np.any(r1_pack != r1_dogica, axis=2))),
            50,
            "Title-only menu row must render with GOTHIC_24_BOLD instead of 2x Dogica",
        )

    def test_menu_layer_40px_rows_fit_gothic_title_subtitle_and_header_without_clipping_or_overlap(self) -> None:
        """MenuLayer 40px rows (title+subtitle, title-only, subtitle-only) & 16px header fit cleanly in both modes."""
        c_src = r"""
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

typedef struct { uint8_t argb; } GColor8;
typedef struct { int16_t x; int16_t y; } GPoint;
typedef struct { int16_t w; int16_t h; } GSize;
typedef struct { GPoint origin; GSize size; } GRect;
typedef struct Window Window;
typedef struct Layer Layer;
typedef struct MenuLayer MenuLayer;
typedef struct GContext GContext;
typedef struct GBitmap GBitmap;
typedef void (*WindowHandler)(Window *);
typedef struct { WindowHandler load, appear, disappear, unload; } WindowHandlers;
typedef struct { uint16_t section; uint16_t row; } MenuIndex;

typedef struct {
    uint16_t (*get_num_sections)(MenuLayer *, void *);
    uint16_t (*get_num_rows)(MenuLayer *, uint16_t, void *);
    int16_t (*get_cell_height)(MenuLayer *, MenuIndex *, void *);
    int16_t (*get_header_height)(MenuLayer *, uint16_t, void *);
    void (*draw_row)(GContext *, const Layer *, MenuIndex *, void *);
    void (*draw_header)(GContext *, const Layer *, uint16_t, void *);
    void (*select_click)(MenuLayer *, MenuIndex *, void *);
    void (*select_long_click)(MenuLayer *, MenuIndex *, void *);
    void (*selection_changed)(MenuLayer *, MenuIndex, MenuIndex, void *);
    int16_t (*get_separator_height)(MenuLayer *, MenuIndex *, void *);
    void (*draw_separator)(GContext *, const Layer *, MenuIndex *, void *);
    void (*selection_will_change)(MenuLayer *, MenuIndex *, MenuIndex, void *);
    void (*draw_background)(GContext *, const Layer *, bool, void *);
} MenuLayerCallbacks;

extern Window *window_create(void);
extern void window_destroy(Window *);
extern Layer *window_get_root_layer(const Window *);
extern void window_set_window_handlers(Window *, WindowHandlers);
extern void window_stack_push(Window *, bool);
extern void layer_add_child(Layer *, Layer *);
extern GRect layer_get_bounds(const Layer *);
extern MenuLayer *menu_layer_create(GRect);
extern void menu_layer_destroy(MenuLayer *);
extern Layer *menu_layer_get_layer(const MenuLayer *);
extern void menu_layer_set_callbacks(MenuLayer *, void *, MenuLayerCallbacks);
extern void menu_layer_set_normal_colors(MenuLayer *, GColor8 bg, GColor8 fg);
extern void menu_layer_set_highlight_colors(MenuLayer *, GColor8 bg, GColor8 fg);
extern void menu_layer_reload_data(MenuLayer *);
extern void menu_cell_basic_draw(GContext *, const Layer *, const char *, const char *, GBitmap *);
extern void menu_cell_title_draw(GContext *, const Layer *, const char *);
extern void menu_cell_basic_header_draw(GContext *, const Layer *, const char *);
extern void app_event_loop(void);

static MenuLayer *s_ml;

static uint16_t cb_sections(MenuLayer *m, void *c) { (void)m; (void)c; return 1u; }
static uint16_t cb_rows(MenuLayer *m, uint16_t s, void *c) { (void)m; (void)s; (void)c; return 3u; }
static int16_t cb_cell_h(MenuLayer *m, MenuIndex *i, void *c) { (void)m; (void)i; (void)c; return 40; }
static int16_t cb_hdr_h(MenuLayer *m, uint16_t s, void *c) { (void)m; (void)s; (void)c; return 16; }

static void cb_draw_hdr(GContext *ctx, const Layer *cell, uint16_t s, void *c) {
    (void)s; (void)c;
    menu_cell_basic_header_draw(ctx, cell, "SECTION");
}

static void cb_draw_row(GContext *ctx, const Layer *cell, MenuIndex *idx, void *c) {
    (void)c;
    if (idx->row == 0u) {
        menu_cell_basic_draw(ctx, cell, "TITLE", "SUBTITLE", NULL);
    } else if (idx->row == 1u) {
        menu_cell_title_draw(ctx, cell, "ONLY TITLE");
    } else {
        menu_cell_basic_draw(ctx, cell, NULL, "ONLY SUB", NULL);
    }
}

static void on_load(Window *w) {
    Layer *root = window_get_root_layer(w);
    s_ml = menu_layer_create(layer_get_bounds(root));
    menu_layer_set_normal_colors(s_ml, (GColor8){0xFFu}, (GColor8){0xC0u});
    menu_layer_set_highlight_colors(s_ml, (GColor8){0xC0u}, (GColor8){0xFFu});
    menu_layer_set_callbacks(s_ml, NULL, (MenuLayerCallbacks){
        .get_num_sections = cb_sections,
        .get_num_rows = cb_rows,
        .get_cell_height = cb_cell_h,
        .get_header_height = cb_hdr_h,
        .draw_row = cb_draw_row,
        .draw_header = cb_draw_hdr,
    });
    menu_layer_reload_data(s_ml);
    layer_add_child(root, menu_layer_get_layer(s_ml));
}

int main(void) {
    Window *w = window_create();
    window_set_window_handlers(w, (WindowHandlers){.load = on_load});
    window_stack_push(w, false);
    app_event_loop();
    menu_layer_destroy(s_ml);
    window_destroy(w);
    return 0;
}
"""
        app_bin = build_pebble_app_bin(c_src, app_name="MenuLayer40pxFit")
        rc_pack, frames_pack, err_pack = _run_posix_runner(app_bin, system_fonts=BUNDLED_PSFP)
        self.assertEqual(rc_pack, 0, err_pack)
        rc_dog, frames_dog, err_dog = _run_posix_runner(app_bin, system_fonts=None)
        self.assertEqual(rc_dog, 0, err_dog)
        f_pack, f_dog = frames_pack[0], frames_dog[0]

        # Header y=0..15 (black text on white bg): clean top/bottom 1px margin (rows y=0 and y=15 stay white)
        for label, frame in [("PSFP", f_pack), ("Dogica", f_dog)]:
            hdr = _display_region(frame, 4, 0, 136, 16)
            self.assertGreater(_count_color(hdr, (0, 0, 0)), 30, f"{label} header empty")
            self.assertEqual(_count_color(hdr[0:1, :], (0, 0, 0)), 0, f"{label} header clipped at top y=0")
            self.assertEqual(_count_color(hdr[15:16, :], (0, 0, 0)), 0, f"{label} header clipped at bottom y=15")

        # Row 0 (selected, y=16..55, 40px tall, white text on black bg):
        # Verify top margin (row y=0), clean gap separating title & subtitle (at least 1 blank row), bottom margin (y=39)
        for label, frame in [("PSFP", f_pack), ("Dogica", f_dog)]:
            row0 = _display_region(frame, 4, 16, 136, 40)
            row_ink = [int(np.count_nonzero(np.all(row0[y : y + 1, :] == [255, 255, 255], axis=2))) for y in range(40)]
            self.assertEqual(row_ink[0], 0, f"{label} row0 title clipped at top")
            self.assertEqual(row_ink[39], 0, f"{label} row0 subtitle clipped at bottom")
            # Must have two distinct non-empty ink bands separated by >= 1 clean blank row
            top_band = sum(row_ink[:20])
            bot_band = sum(row_ink[20:])
            self.assertGreater(top_band, 50, f"{label} row0 title missing")
            self.assertGreater(bot_band, 40, f"{label} row0 subtitle missing")
            self.assertIn(0, row_ink[18:26], f"{label} row0 title and subtitle overlapped: {row_ink}")

        # Row 1 (title-only, y=56..95) & Row 2 (subtitle-only, y=96..135) must visibly differ between PSFP & Dogica
        for label, y0 in [("Row1 title-only", 56), ("Row2 subtitle-only", 96)]:
            reg_p = _display_region(f_pack, 4, y0, 136, 40)
            reg_d = _display_region(f_dog, 4, y0, 136, 40)
            self.assertGreater(_count_color(reg_p, (0, 0, 0)), 40, f"{label} PSFP empty")
            self.assertGreater(_count_color(reg_d, (0, 0, 0)), 40, f"{label} Dogica empty")
            self.assertGreater(
                int(np.count_nonzero(np.any(reg_p != reg_d, axis=2))),
                30,
                f"{label} must differ between Gothic PSFP and Dogica fallback",
            )


def _build_solid_block_pfo_v3(
    glyphs: dict[int, tuple[int, int, int]],
    *,
    max_height: int = 14,
) -> bytes:
    """Build a minimal uncompressed PFO v3 font where each listed codepoint renders as a solid w x h block."""
    ht_size = 16
    hdr_size = 10
    features = 0x01  # FEATURE_OFFSET_16 (uncompressed 1-bit bitmap)
    wildcard_cp = 0x25AF
    all_glyphs = dict(glyphs)
    if wildcard_cp not in all_glyphs:
        all_glyphs[wildcard_cp] = (4, 4, 6)

    buckets: list[list[tuple[int, int]]] = [[] for _ in range(ht_size)]
    glyph_table = bytearray()
    for cp in sorted(all_glyphs):
        w, h, adv = all_glyphs[cp]
        goff = len(glyph_table)
        glyph_table.extend(struct.pack("<BBbbb", w, h, 0, 0, adv))
        nbytes = (w * h + 7) // 8
        glyph_table.extend(b"\xFF" * nbytes)
        buckets[cp % ht_size].append((cp, goff))

    hash_table = bytearray()
    offset_table = bytearray()
    for b_idx, items in enumerate(buckets):
        boff = len(offset_table)
        hash_table.extend(struct.pack("<BBH", b_idx, len(items), boff))
        for cp, goff in items:
            offset_table.extend(struct.pack("<HH", cp, goff))

    header = struct.pack(
        "<BBHHBBBB",
        3,
        max_height,
        len(all_glyphs),
        wildcard_cp,
        ht_size,
        2,
        hdr_size,
        features,
    )
    return bytes(header + hash_table + offset_table + glyph_table)


def _build_mini_psfp(entries: dict[str, bytes]) -> bytes:
    """Pack canonical key -> PFO blob entries into a valid PSFP v1 container."""
    sorted_keys = sorted(entries)
    count = len(sorted_keys)
    dir_end = 12 + count * 40
    payload = bytearray()
    dir_bytes = bytearray()
    for key in sorted_keys:
        while (dir_end + len(payload)) % 4 != 0:
            payload.append(0)
        off = dir_end + len(payload)
        blob = entries[key]
        payload.extend(blob)
        raw_key = key.encode("ascii")[:31].ljust(32, b"\x00")
        dir_bytes.extend(struct.pack("<32sII", raw_key, off, len(blob)))
    header = struct.pack("<4sHHI", b"PSFP", 1, count, 0)
    return bytes(header + dir_bytes + payload)


_AAA_WATCHAPP_SRC = r"""
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

typedef struct { uint8_t argb; } GColor8;
typedef struct { int16_t x; int16_t y; } GPoint;
typedef struct { int16_t w; int16_t h; } GSize;
typedef struct { GPoint origin; GSize size; } GRect;
typedef struct Window Window;
typedef struct Layer Layer;
typedef struct TextLayer TextLayer;
typedef void (*WindowHandler)(Window *);
typedef struct { WindowHandler load, appear, disappear, unload; } WindowHandlers;

extern Window *window_create(void);
extern void window_destroy(Window *);
extern Layer *window_get_root_layer(const Window *);
extern void window_set_background_color(Window *, GColor8);
extern void window_set_window_handlers(Window *, WindowHandlers);
extern void window_stack_push(Window *, bool);
extern void layer_add_child(Layer *, Layer *);
extern TextLayer *text_layer_create(GRect);
extern void text_layer_destroy(TextLayer *);
extern Layer *text_layer_get_layer(TextLayer *);
extern void text_layer_set_text(TextLayer *, const char *);
extern void text_layer_set_background_color(TextLayer *, GColor8);
extern void text_layer_set_text_color(TextLayer *, GColor8);
extern void app_event_loop(void);

static TextLayer *s_tl;

static void on_load(Window *w) {
    s_tl = text_layer_create((GRect){{10, 20}, {120, 30}});
    text_layer_set_background_color(s_tl, (GColor8){0xC0u});
    text_layer_set_text_color(s_tl, (GColor8){0xFFu});
    text_layer_set_text(s_tl, "AAA");
    layer_add_child(window_get_root_layer(w), text_layer_get_layer(s_tl));
}

int main(void) {
    Window *w = window_create();
    window_set_background_color(w, (GColor8){0xC0u});
    window_set_window_handlers(w, (WindowHandlers){.load = on_load});
    window_stack_push(w, false);
    app_event_loop();
    text_layer_destroy(s_tl);
    window_destroy(w);
    return 0;
}
"""


class RunnerSystemFontsPrecedenceTests(unittest.TestCase):
    def test_default_system_fonts_path_resolves_bundled_asset_and_none_when_absent(self) -> None:
        from halo_atlas.runner import default_system_fonts_path

        resolved = default_system_fonts_path()
        self.assertIsNotNone(resolved)
        assert resolved is not None
        self.assertEqual(resolved.resolve(), BUNDLED_PSFP.resolve())
        self.assertTrue(resolved.is_file())

        with mock.patch("pathlib.Path.is_file", return_value=False):
            self.assertIsNone(default_system_fonts_path())

    def test_runner_session_auto_loading_override_env_and_no_system_fonts_precedence(self) -> None:
        """PebbleRunnerSession honors no_system_fonts > system_fonts > HALO_ATLAS_SYSTEM_FONTS > bundled."""
        from halo_atlas.runner import PebbleRunnerSession, RunnerOptions

        app_bin = build_pebble_app_bin(_AAA_WATCHAPP_SRC, app_name="SysFontPrecedence")
        custom_pfo = _build_solid_block_pfo_v3({ord("A"): (12, 12, 14)}, max_height=14)
        custom_psfp_bytes = _build_mini_psfp({"GOTHIC_14_BOLD": custom_pfo})

        with tempfile.TemporaryDirectory() as tmp:
            d = pathlib.Path(tmp)
            pbw_path = d / "aaa.pbw"
            pack_pbw(pbw_path, app_bin=app_bin, platform="basalt")
            custom_psfp = d / "custom_override.psfp"
            custom_psfp.write_bytes(custom_psfp_bytes)

            def _run_session(options: RunnerOptions, env_override: dict[str, str] | None = None) -> np.ndarray:
                frames: list[np.ndarray] = []

                def on_frame(rgb: bytes) -> None:
                    frames.append(np.frombuffer(rgb, dtype=np.uint8).reshape(256, 256, 3).copy())

                cleaned_env = {k: v for k, v in os.environ.items() if k != "HALO_ATLAS_SYSTEM_FONTS"}
                if env_override:
                    cleaned_env.update(env_override)
                with mock.patch.dict(os.environ, cleaned_env, clear=True):
                    sess = PebbleRunnerSession(
                        pbw_path,
                        on_frame=on_frame,
                        options=options,
                        runner_bin=RUNNER_BIN,
                    )
                    summary = sess.run()
                self.assertEqual(summary.returncode, 0, summary.stderr)
                self.assertEqual(len(frames), 1)
                return frames[0]

            # 1. Default: auto-loads bundled PSFP
            f_default = _run_session(RunnerOptions(platform="basalt", max_frames=1))
            # 2. Explicit no_system_fonts=True: Dogica fallback even if system_fonts & env are set!
            f_dogica = _run_session(
                RunnerOptions(
                    platform="basalt",
                    max_frames=1,
                    system_fonts=custom_psfp,
                    no_system_fonts=True,
                ),
                env_override={"HALO_ATLAS_SYSTEM_FONTS": str(custom_psfp)},
            )
            # 3. HALO_ATLAS_SYSTEM_FONTS env var overrides bundled default
            f_env = _run_session(
                RunnerOptions(platform="basalt", max_frames=1),
                env_override={"HALO_ATLAS_SYSTEM_FONTS": str(custom_psfp)},
            )
            # 4. Explicit system_fonts option overrides HALO_ATLAS_SYSTEM_FONTS env var
            f_explicit = _run_session(
                RunnerOptions(platform="basalt", max_frames=1, system_fonts=custom_psfp),
                env_override={"HALO_ATLAS_SYSTEM_FONTS": str(BUNDLED_PSFP)},
            )
            # 5. Reference direct POSIX runner with bundled PSFP
            rc_ref, ref_frames, _ = _run_posix_runner(app_bin, system_fonts=BUNDLED_PSFP, platform="basalt")
            self.assertEqual(rc_ref, 0)
            f_bundled_ref = ref_frames[0]

            reg_def = _display_region(f_default, 10, 20, 120, 30)
            reg_ref = _display_region(f_bundled_ref, 10, 20, 120, 30)
            reg_dog = _display_region(f_dogica, 10, 20, 120, 30)
            reg_env = _display_region(f_env, 10, 20, 120, 30)
            reg_exp = _display_region(f_explicit, 10, 20, 120, 30)

            self.assertTrue(
                np.array_equal(reg_def, reg_ref),
                "PebbleRunnerSession must auto-load bundled System Font Pack by default",
            )
            self.assertGreater(
                int(np.count_nonzero(np.any(reg_def != reg_dog, axis=2))),
                20,
                "no_system_fonts=True must disable System Font Pack and render Dogica fallback",
            )
            # Custom solid-block 'A' is 12x12 = 144 px; "AAA" = 432 exact white pixels!
            self.assertEqual(_count_color(reg_env, (255, 255, 255)), 432)
            self.assertEqual(_count_color(reg_exp, (255, 255, 255)), 432)
            self.assertTrue(np.array_equal(reg_env, reg_exp))
            self.assertFalse(np.array_equal(reg_def, reg_exp))


class EmulatorAndCliSystemFontsTests(unittest.TestCase):
    def test_atlas_halo_emulator_lua_options_auto_load_override_and_disable(self) -> None:
        """AtlasHaloEmulator frame.pebble.run auto-loads bundled PSFP and honors system_fonts & no_system_fonts."""
        from halo_atlas.emulator import AtlasHaloEmulator

        app_bin = build_pebble_app_bin(_AAA_WATCHAPP_SRC, app_name="EmuSysFontOpts")
        custom_pfo = _build_solid_block_pfo_v3({ord("A"): (12, 12, 14)}, max_height=14)
        custom_psfp_bytes = _build_mini_psfp({"GOTHIC_14_BOLD": custom_pfo})

        with tempfile.TemporaryDirectory() as tmp:
            d = pathlib.Path(tmp)
            pbw_path = d / "aaa.pbw"
            pack_pbw(pbw_path, app_bin=app_bin, platform="basalt")
            custom_psfp = d / "custom.psfp"
            custom_psfp.write_bytes(custom_psfp_bytes)

            cleaned_env = {k: v for k, v in os.environ.items() if k != "HALO_ATLAS_SYSTEM_FONTS"}
            with mock.patch.dict(os.environ, cleaned_env, clear=True):
                with AtlasHaloEmulator(print_handler=None, runner_bin=RUNNER_BIN) as emu:
                    emu.connect()

                    emu.execute_lua(f"frame.pebble.run('{pbw_path.as_posix()}', {{ max_frames = 1 }})")
                    f_default = np.array(emu.get_framebuffer().convert("RGB"))

                    emu.execute_lua(
                        f"frame.pebble.run('{pbw_path.as_posix()}', "
                        f"{{ max_frames = 1, system_fonts = '{custom_psfp.as_posix()}' }})"
                    )
                    f_custom = np.array(emu.get_framebuffer().convert("RGB"))

                    with mock.patch.dict(os.environ, {"HALO_ATLAS_SYSTEM_FONTS": str(custom_psfp)}):
                        emu.execute_lua(
                            f"frame.pebble.run('{pbw_path.as_posix()}', "
                            "{ max_frames = 1, no_system_fonts = true })"
                        )
                        f_dogica = np.array(emu.get_framebuffer().convert("RGB"))

            rc_ref, ref_frames, _ = _run_posix_runner(app_bin, system_fonts=BUNDLED_PSFP, platform="basalt")
            self.assertEqual(rc_ref, 0)
            f_ref = ref_frames[0]

            reg_def = _display_region(f_default, 10, 20, 120, 30)
            reg_ref = _display_region(f_ref, 10, 20, 120, 30)
            reg_custom = _display_region(f_custom, 10, 20, 120, 30)
            reg_dogica = _display_region(f_dogica, 10, 20, 120, 30)

            self.assertTrue(
                np.array_equal(reg_def, reg_ref),
                "AtlasHaloEmulator must auto-load bundled System Font Pack by default",
            )
            self.assertEqual(_count_color(reg_custom, (255, 255, 255)), 432)
            self.assertGreater(
                int(np.count_nonzero(np.any(reg_def != reg_dogica, axis=2))),
                20,
                "Lua no_system_fonts=true must render Dogica fallback even with HALO_ATLAS_SYSTEM_FONTS set",
            )

    def test_cli_flags_and_env_override_end_to_end(self) -> None:
        """halo-atlas CLI supports default auto-load, --system-fonts, HALO_ATLAS_SYSTEM_FONTS, and --no-system-fonts."""
        from halo_atlas.cli import main as cli_main

        app_bin = build_pebble_app_bin(_AAA_WATCHAPP_SRC, app_name="CliSysFontOpts")
        custom_pfo = _build_solid_block_pfo_v3({ord("A"): (12, 12, 14)}, max_height=14)
        custom_psfp_bytes = _build_mini_psfp({"GOTHIC_14_BOLD": custom_pfo})

        with tempfile.TemporaryDirectory() as tmp:
            d = pathlib.Path(tmp)
            pbw_path = d / "aaa.pbw"
            pack_pbw(pbw_path, app_bin=app_bin, platform="basalt")
            custom_psfp = d / "custom.psfp"
            custom_psfp.write_bytes(custom_psfp_bytes)

            def _run_cli(extra_args: list[str], env_override: dict[str, str] | None = None) -> np.ndarray:
                gif_path = d / f"out_{len(list(d.glob('out_*.gif')))}.gif"
                cleaned_env = {k: v for k, v in os.environ.items() if k != "HALO_ATLAS_SYSTEM_FONTS"}
                if env_override:
                    cleaned_env.update(env_override)
                with mock.patch.dict(os.environ, cleaned_env, clear=True):
                    rc = cli_main(
                        [
                            str(pbw_path),
                            "--headless",
                            "--max-frames",
                            "1",
                            "--record",
                            str(gif_path),
                            "--fps",
                            "30",
                            *extra_args,
                        ]
                    )
                self.assertEqual(rc, 0)
                with Image.open(gif_path) as im:
                    im.seek(im.n_frames - 1)
                    return np.array(im.convert("RGB"))

            f_default = _run_cli([])
            f_custom = _run_cli(["--system-fonts", str(custom_psfp)])
            f_env = _run_cli([], env_override={"HALO_ATLAS_SYSTEM_FONTS": str(custom_psfp)})
            f_dogica = _run_cli(
                ["--no-system-fonts"],
                env_override={"HALO_ATLAS_SYSTEM_FONTS": str(custom_psfp)},
            )

            reg_def = _display_region(f_default, 10, 20, 120, 30)
            reg_custom = _display_region(f_custom, 10, 20, 120, 30)
            reg_env = _display_region(f_env, 10, 20, 120, 30)
            reg_dogica = _display_region(f_dogica, 10, 20, 120, 30)

            # GIF quantization preserves exact pure white (255,255,255) on pure black (0,0,0)
            self.assertEqual(_count_color(reg_custom, (255, 255, 255)), 432)
            self.assertEqual(_count_color(reg_env, (255, 255, 255)), 432)
            self.assertGreater(
                int(np.count_nonzero(np.any(reg_def != reg_dogica, axis=2))),
                20,
                "CLI default auto-loaded System Font Pack must differ from --no-system-fonts Dogica fallback",
            )
            self.assertGreater(
                int(np.count_nonzero(np.any(reg_def != reg_custom, axis=2))),
                100,
                "CLI --system-fonts custom override must differ from bundled System Font Pack",
            )

    def test_real_fixture_test_app_pbw_renders_cleanly_with_default_system_fonts(self) -> None:
        """Real Pebble fixture test-app.pbw renders cleanly through AtlasHaloEmulator with bundled PSFP active."""
        from halo_atlas.emulator import AtlasHaloEmulator

        fixture_pbw = REPO_ROOT / "tests" / "fixtures" / "test-app.pbw"
        with AtlasHaloEmulator(print_handler=None, runner_bin=RUNNER_BIN) as emu:
            emu.connect()
            frames = emu.execute_lua(
                f"return frame.pebble.run('{fixture_pbw.as_posix()}', "
                "{ time_epoch = 1767236400, max_frames = 1 })"
            )
            self.assertEqual(frames, 1)
            arr = np.array(emu.get_framebuffer().convert("RGB"))
            center = arr[38:218, 38:218]
            self.assertGreater(int(np.count_nonzero(center.any(axis=2))), 500)


if __name__ == "__main__":
    unittest.main()
