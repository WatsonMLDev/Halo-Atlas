"""End-to-end tests for Ticket #3: PDC vector graphics (GDrawCommand*, 43 SDK 3+ syscalls)."""

from __future__ import annotations

import pathlib
import shutil
import struct
import subprocess
import tempfile
import unittest

import numpy as np

from tests.watchapp_harness import REPO_ROOT, display_px, run_watchapp

# Common Pebble GColor8 ARGB2222 literals
GCOLOR_CLEAR = 0x00
GCOLOR_BLACK = 0xC0
GCOLOR_RED = 0xF0
GCOLOR_GREEN = 0xCC
GCOLOR_BLUE = 0xC3
GCOLOR_YELLOW = 0xFC
GCOLOR_CYAN = 0xCF
GCOLOR_MAGENTA = 0xF3
GCOLOR_WHITE = 0xFF

# GDrawCommandType values
PDC_TYPE_INVALID = 0
PDC_TYPE_PATH = 1
PDC_TYPE_CIRCLE = 2
PDC_TYPE_PRECISE_PATH = 3

# Shared freestanding C declarations matching Pebble SDK 3+ ABI (-fshort-enums).
PDC_C_PREAMBLE = """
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
typedef struct GDrawCommand GDrawCommand;
typedef struct GDrawCommandList GDrawCommandList;
typedef struct GDrawCommandFrame GDrawCommandFrame;
typedef struct GDrawCommandImage GDrawCommandImage;
typedef struct GDrawCommandSequence GDrawCommandSequence;

typedef enum {
    GDrawCommandTypeInvalid = 0,
    GDrawCommandTypePath = 1,
    GDrawCommandTypeCircle = 2,
    GDrawCommandTypePrecisePath = 3,
} GDrawCommandType;

typedef bool (*GDrawCommandListIteratorCb)(GDrawCommand *command, uint32_t index, void *context);
typedef void (*LayerUpdateProc)(Layer *layer, GContext *ctx);
typedef void (*WindowHandler)(Window *window);
typedef struct {
    WindowHandler load;
    WindowHandler appear;
    WindowHandler disappear;
    WindowHandler unload;
} WindowHandlers;

extern Window *window_create(void);
extern void window_destroy(Window *window);
extern Layer *window_get_root_layer(const Window *window);
extern void window_set_background_color(Window *window, GColor8 color);
extern void window_set_window_handlers(Window *window, WindowHandlers handlers);
extern void window_stack_push(Window *window, bool animated);
extern void layer_set_update_proc(Layer *layer, LayerUpdateProc proc);
extern void graphics_context_set_stroke_color(GContext *ctx, GColor8 color);
extern void graphics_context_set_fill_color(GContext *ctx, GColor8 color);
extern void graphics_context_set_stroke_width(GContext *ctx, uint8_t stroke_width);
extern void graphics_draw_line(GContext *ctx, GPoint p0, GPoint p1);
extern void graphics_fill_rect(GContext *ctx, GRect rect, uint16_t corner_radius, uint8_t corner_mask);
extern void app_event_loop(void);

/* All 43 SDK 3+ GDrawCommand* syscalls */
extern void gdraw_command_draw(GContext *ctx, GDrawCommand *command);
extern GDrawCommandType gdraw_command_get_type(GDrawCommand *command);
extern void gdraw_command_set_fill_color(GDrawCommand *command, GColor8 fill_color);
extern GColor8 gdraw_command_get_fill_color(GDrawCommand *command);
extern void gdraw_command_set_stroke_color(GDrawCommand *command, GColor8 stroke_color);
extern GColor8 gdraw_command_get_stroke_color(GDrawCommand *command);
extern void gdraw_command_set_stroke_width(GDrawCommand *command, uint8_t stroke_width);
extern uint8_t gdraw_command_get_stroke_width(GDrawCommand *command);
extern uint16_t gdraw_command_get_num_points(GDrawCommand *command);
extern void gdraw_command_set_point(GDrawCommand *command, uint16_t point_idx, GPoint point);
extern GPoint gdraw_command_get_point(GDrawCommand *command, uint16_t point_idx);
extern void gdraw_command_set_radius(GDrawCommand *command, uint16_t radius);
extern uint16_t gdraw_command_get_radius(GDrawCommand *command);
extern void gdraw_command_set_path_open(GDrawCommand *command, bool path_open);
extern bool gdraw_command_get_path_open(GDrawCommand *command);
extern void gdraw_command_set_hidden(GDrawCommand *command, bool hidden);
extern bool gdraw_command_get_hidden(GDrawCommand *command);

extern void gdraw_command_list_iterate(GDrawCommandList *command_list, GDrawCommandListIteratorCb cb, void *ctx);
extern void gdraw_command_list_draw(GContext *ctx, GDrawCommandList *command_list);
extern GDrawCommand *gdraw_command_list_get_command(GDrawCommandList *command_list, uint16_t command_idx);
extern uint32_t gdraw_command_list_get_num_commands(GDrawCommandList *command_list);

extern void gdraw_command_frame_draw(GContext *ctx, GDrawCommandSequence *sequence, GDrawCommandFrame *frame, GPoint offset);
extern void gdraw_command_frame_set_duration(GDrawCommandFrame *frame, uint32_t duration);
extern uint32_t gdraw_command_frame_get_duration(GDrawCommandFrame *frame);
extern GDrawCommandList *gdraw_command_frame_get_command_list(GDrawCommandFrame *frame);

extern GDrawCommandImage *gdraw_command_image_create_with_resource(uint32_t resource_id);
extern GDrawCommandImage *gdraw_command_image_clone(GDrawCommandImage *image);
extern void gdraw_command_image_destroy(GDrawCommandImage *image);
extern void gdraw_command_image_draw(GContext *ctx, GDrawCommandImage *image, GPoint offset);
extern GSize gdraw_command_image_get_bounds_size(GDrawCommandImage *image);
extern void gdraw_command_image_set_bounds_size(GDrawCommandImage *image, GSize size);
extern GDrawCommandList *gdraw_command_image_get_command_list(GDrawCommandImage *image);

extern GDrawCommandSequence *gdraw_command_sequence_create_with_resource(uint32_t resource_id);
extern GDrawCommandSequence *gdraw_command_sequence_clone(GDrawCommandSequence *sequence);
extern void gdraw_command_sequence_destroy(GDrawCommandSequence *sequence);
extern GDrawCommandFrame *gdraw_command_sequence_get_frame_by_elapsed(GDrawCommandSequence *sequence, uint32_t elapsed_ms);
extern GDrawCommandFrame *gdraw_command_sequence_get_frame_by_index(GDrawCommandSequence *sequence, uint32_t index);
extern GSize gdraw_command_sequence_get_bounds_size(GDrawCommandSequence *sequence);
extern void gdraw_command_sequence_set_bounds_size(GDrawCommandSequence *sequence, GSize size);
extern uint32_t gdraw_command_sequence_get_play_count(GDrawCommandSequence *sequence);
extern void gdraw_command_sequence_set_play_count(GDrawCommandSequence *sequence, uint32_t play_count);
extern uint32_t gdraw_command_sequence_get_total_duration(GDrawCommandSequence *sequence);
extern uint32_t gdraw_command_sequence_get_num_frames(GDrawCommandSequence *sequence);
"""


def _build_pbpack(entries: list[bytes]) -> bytes:
    if len(entries) > 256:
        raise ValueError("app_resources.pbpack supports at most 256 entries")
    table = bytearray(256 * 16)
    data = bytearray()
    for idx, payload in enumerate(entries):
        struct.pack_into("<IIII", table, idx * 16, idx + 1, len(data), len(payload), 0)
        data.extend(payload)
    header = struct.pack("<III", len(entries), 0, 0)
    return header + bytes(table) + bytes(data)


def _pdc_command(
    cmd_type: int,
    points: list[tuple[int, int]],
    *,
    stroke_color: int = GCOLOR_WHITE,
    stroke_width: int = 1,
    fill_color: int = GCOLOR_CLEAR,
    extra: int = 0,
    hidden: bool = False,
) -> bytes:
    flags = 0x01 if hidden else 0x00
    hdr = struct.pack(
        "<BBBBBHH",
        cmd_type,
        flags,
        stroke_color,
        stroke_width,
        fill_color,
        extra,
        len(points),
    )
    pts = b"".join(struct.pack("<hh", x, y) for x, y in points)
    return hdr + pts


def _pdc_command_list(commands: list[bytes]) -> bytes:
    return struct.pack("<H", len(commands)) + b"".join(commands)


def _build_pdci(width: int, height: int, commands: list[bytes], *, version: int = 1) -> bytes:
    payload = struct.pack("<BBhh", version, 0, width, height) + _pdc_command_list(commands)
    return b"PDCI" + struct.pack("<I", len(payload)) + payload


def _build_pdcs(
    width: int,
    height: int,
    frames: list[tuple[int, list[bytes]]],
    *,
    play_count: int = 1,
    version: int = 1,
) -> bytes:
    body = bytearray(struct.pack("<BBhhHH", version, 0, width, height, play_count, len(frames)))
    for duration_ms, cmds in frames:
        body.extend(struct.pack("<H", duration_ms))
        body.extend(_pdc_command_list(cmds))
    return b"PDCS" + struct.pack("<I", len(body)) + bytes(body)


def _run_watchapp(
    c_body: str,
    resources: list[bytes],
    *,
    app_name: str = "PdcTest",
    platform: str = "chalk",
    max_frames: int = 1,
) -> tuple[object, list[np.ndarray]]:
    return run_watchapp(
        PDC_C_PREAMBLE + c_body,
        app_name=app_name,
        platform=platform,
        max_frames=max_frames,
        resources_pbpack=_build_pbpack(resources),
    )


def _chalk_px(fb: np.ndarray, x: int, y: int) -> tuple[int, int, int]:
    return display_px(fb, x, y, platform="chalk")


class PdcVectorGraphicsTests(unittest.TestCase):
    def test_pdci_closed_path_open_polyline_circle_and_context_preservation(self) -> None:
        """PDCI renders closed fill+stroke, open stroke-only, and circle at offset while preserving GContext."""
        # Command 0: Closed square (0,0)-(30,0)-(30,30)-(0,30), red fill, white 1px stroke
        cmd_closed = _pdc_command(
            PDC_TYPE_PATH,
            [(0, 0), (30, 0), (30, 30), (0, 30)],
            stroke_color=GCOLOR_WHITE,
            stroke_width=1,
            fill_color=GCOLOR_RED,
            extra=0,  # path_open = false
        )
        # Command 1: Open C-shape (40,0)-(70,0)-(70,30)-(40,30), blue fill (MUST NOT fill), green stroke
        cmd_open = _pdc_command(
            PDC_TYPE_PATH,
            [(40, 0), (70, 0), (70, 30), (40, 30)],
            stroke_color=GCOLOR_GREEN,
            stroke_width=1,
            fill_color=GCOLOR_BLUE,
            extra=1,  # path_open = true
        )
        # Command 2: Circle centered at (35, 65), radius 15, yellow fill, cyan 1px stroke
        cmd_circle = _pdc_command(
            PDC_TYPE_CIRCLE,
            [(35, 65)],
            stroke_color=GCOLOR_CYAN,
            stroke_width=1,
            fill_color=GCOLOR_YELLOW,
            extra=15,  # radius = 15
        )
        pdci = _build_pdci(80, 90, [cmd_closed, cmd_open, cmd_circle])

        c_body = """
static GDrawCommandImage *g_img = NULL;
static int g_err = 0;

static void on_draw(Layer *layer, GContext *ctx) {
    (void)layer;
    GColor8 magenta = { .argb = 0xF3u };
    GColor8 blue = { .argb = 0xC3u };

    /* Set distinct caller GContext state before drawing PDC. */
    graphics_context_set_fill_color(ctx, magenta);
    graphics_context_set_stroke_color(ctx, blue);
    graphics_context_set_stroke_width(ctx, 3u);

    gdraw_command_image_draw(ctx, g_img, (GPoint){20, 30});

    /* Caller state (origin, fill_color, stroke_color, stroke_width) must be intact. */
    graphics_fill_rect(ctx, (GRect){{120, 20}, {16, 16}}, 0u, 0u);
    graphics_draw_line(ctx, (GPoint){120, 50}, (GPoint){150, 50});
}

static void on_load(Window *w) {
    layer_set_update_proc(window_get_root_layer(w), on_draw);
}

int main(void) {
    g_img = gdraw_command_image_create_with_resource(1u);
    if (g_img == NULL) {
        return 10;
    }
    GSize sz = gdraw_command_image_get_bounds_size(g_img);
    if (sz.w != 80 || sz.h != 90) {
        g_err = 11;
    }
    gdraw_command_image_set_bounds_size(g_img, (GSize){84, 94});
    sz = gdraw_command_image_get_bounds_size(g_img);
    if (sz.w != 84 || sz.h != 94) {
        g_err = 12;
    }

    Window *w = window_create();
    window_set_background_color(w, (GColor8){ .argb = 0xC0u });
    WindowHandlers h = { .load = on_load };
    window_set_window_handlers(w, h);
    window_stack_push(w, false);
    app_event_loop();
    window_destroy(w);
    gdraw_command_image_destroy(g_img);
    return g_err;
}
"""
        summary, frames = _run_watchapp(c_body, [pdci], app_name="PdcSlice1")
        self.assertEqual(summary.returncode, 0, summary.stderr)
        self.assertIn("App exited cleanly (rc=0,", summary.stderr)
        self.assertNotIn("(stub)", summary.stderr)
        self.assertEqual(len(frames), 1)
        fb = frames[0]

        # Closed square shifted by offset (20, 30) -> [20..50, 30..60]
        self.assertEqual(_chalk_px(fb, 35, 45), (255, 0, 0), "closed path interior must be filled red")
        self.assertEqual(_chalk_px(fb, 35, 30), (255, 255, 255), "closed path top edge must be stroked white")
        self.assertEqual(_chalk_px(fb, 20, 45), (255, 255, 255), "closed path closing left edge must be stroked white")

        # Open polyline shifted by (20, 30) -> (60,30)-(90,30)-(90,60)-(60,60)
        self.assertEqual(_chalk_px(fb, 75, 45), (0, 0, 0), "open path interior must NOT be filled")
        self.assertEqual(_chalk_px(fb, 60, 45), (0, 0, 0), "open path must NOT draw closing segment")
        self.assertEqual(_chalk_px(fb, 75, 30), (0, 255, 0), "open path top segment must be green")
        self.assertEqual(_chalk_px(fb, 90, 45), (0, 255, 0), "open path right segment must be green")
        self.assertEqual(_chalk_px(fb, 75, 60), (0, 255, 0), "open path bottom segment must be green")

        # Circle centered at (20+35, 30+65) = (55, 95), r=15
        self.assertEqual(_chalk_px(fb, 55, 95), (255, 255, 0), "circle interior must be yellow")
        self.assertEqual(_chalk_px(fb, 55 + 15, 95), (0, 255, 255), "circle outline must be cyan")
        self.assertEqual(_chalk_px(fb, 55, 95 - 15), (0, 255, 255), "circle top outline must be cyan")

        # Caller GContext preservation: rect at (120,20) must be magenta, thick line at (135,50) must be blue
        self.assertEqual(_chalk_px(fb, 128, 28), (255, 0, 255), "caller fill_color & origin must be preserved")
        self.assertEqual(_chalk_px(fb, 135, 50), (0, 0, 255), "caller stroke_color must be preserved")
        self.assertEqual(_chalk_px(fb, 135, 51), (0, 0, 255), "caller stroke_width=3 must be preserved")

    def test_precise_path_rounding_zero_width_transparent_and_hidden(self) -> None:
        """PrecisePath 13.3 rounding (pos & neg), stroke_width=0, alpha=0, and hidden flag work accurately."""
        # 1) PrecisePath rectangle with fractional 13.3 coordinates, drawn at offset (40, 40):
        #    x0 = -5 (-0.625 -> -1), y0 = -4 (-0.5 -> 0)
        #    x1 = 84 (+10.5 -> +11), y1 = 83 (+10.375 -> +10)
        #    Resulting local rect: x in [-1..11], y in [0..10] -> screen [39..51, 40..50]
        cmd_precise = _pdc_command(
            PDC_TYPE_PRECISE_PATH,
            [(-5, -4), (84, -4), (84, 83), (-5, 83)],
            stroke_color=GCOLOR_WHITE,
            stroke_width=1,
            fill_color=GCOLOR_GREEN,
            extra=0,
        )
        # 2) Zero stroke width closed path: red fill only, opaque blue stroke_color MUST NOT draw!
        #    Rect [40..60, 0..20] -> screen [80..100, 40..60]
        cmd_zero_sw = _pdc_command(
            PDC_TYPE_PATH,
            [(40, 0), (60, 0), (60, 20), (40, 20)],
            stroke_color=GCOLOR_BLUE,
            stroke_width=0,
            fill_color=GCOLOR_RED,
            extra=0,
        )
        # 3) Zero stroke width circle: yellow fill only, opaque cyan stroke_color MUST NOT draw!
        #    Center (90, 10) -> screen (130, 50), r=8
        cmd_zero_sw_circle = _pdc_command(
            PDC_TYPE_CIRCLE,
            [(90, 10)],
            stroke_color=GCOLOR_CYAN,
            stroke_width=0,
            fill_color=GCOLOR_YELLOW,
            extra=8,
        )
        # 4) Transparent stroke & transparent fill: draws nothing
        cmd_transparent = _pdc_command(
            PDC_TYPE_PATH,
            [(0, 40), (20, 40), (20, 60), (0, 60)],
            stroke_color=GCOLOR_CLEAR,
            stroke_width=3,
            fill_color=GCOLOR_CLEAR,
            extra=0,
        )
        # 5) Hidden command: opaque white fill & red stroke, hidden=True -> draws nothing
        cmd_hidden = _pdc_command(
            PDC_TYPE_PATH,
            [(40, 40), (70, 40), (70, 70), (40, 70)],
            stroke_color=GCOLOR_RED,
            stroke_width=2,
            fill_color=GCOLOR_WHITE,
            extra=0,
            hidden=True,
        )
        pdci = _build_pdci(
            120,
            100,
            [cmd_precise, cmd_zero_sw, cmd_zero_sw_circle, cmd_transparent, cmd_hidden],
        )

        c_body = """
static GDrawCommandImage *g_img = NULL;

static void on_draw(Layer *layer, GContext *ctx) {
    (void)layer;
    gdraw_command_image_draw(ctx, g_img, (GPoint){40, 40});
}

static void on_load(Window *w) {
    layer_set_update_proc(window_get_root_layer(w), on_draw);
}

int main(void) {
    g_img = gdraw_command_image_create_with_resource(1u);
    if (g_img == NULL) return 20;
    Window *w = window_create();
    window_set_background_color(w, (GColor8){ .argb = 0xC0u });
    WindowHandlers h = { .load = on_load };
    window_set_window_handlers(w, h);
    window_stack_push(w, false);
    app_event_loop();
    window_destroy(w);
    gdraw_command_image_destroy(g_img);
    return 0;
}
"""
        summary, frames = _run_watchapp(c_body, [pdci], app_name="PdcSlice2A")
        self.assertEqual(summary.returncode, 0, summary.stderr)
        self.assertIn("App exited cleanly (rc=0,", summary.stderr)
        self.assertNotIn("(stub)", summary.stderr)
        fb = frames[0]

        # PrecisePath: x in [39..51], y in [40..50]
        self.assertEqual(_chalk_px(fb, 39, 45), (255, 255, 255), "PrecisePath -5 -> -1 (x=39) stroke")
        self.assertEqual(_chalk_px(fb, 38, 45), (0, 0, 0), "PrecisePath outside left (x=38) stays black")
        self.assertEqual(_chalk_px(fb, 51, 45), (255, 255, 255), "PrecisePath +84 -> +11 (x=51) stroke")
        self.assertEqual(_chalk_px(fb, 52, 45), (0, 0, 0), "PrecisePath outside right (x=52) stays black")
        self.assertEqual(_chalk_px(fb, 45, 40), (255, 255, 255), "PrecisePath -4 -> 0 (y=40) stroke")
        self.assertEqual(_chalk_px(fb, 45, 39), (0, 0, 0), "PrecisePath outside top (y=39) stays black")
        self.assertEqual(_chalk_px(fb, 45, 50), (255, 255, 255), "PrecisePath +83 -> +10 (y=50) stroke")
        self.assertEqual(_chalk_px(fb, 45, 51), (0, 0, 0), "PrecisePath outside bottom (y=51) stays black")
        self.assertEqual(_chalk_px(fb, 45, 45), (0, 255, 0), "PrecisePath interior filled green")

        # Zero stroke width closed path: [80..100, 40..60] red fill, NO blue stroke on edges
        self.assertEqual(_chalk_px(fb, 90, 50), (255, 0, 0), "zero-sw path interior red")
        self.assertEqual(_chalk_px(fb, 80, 50), (255, 0, 0), "zero-sw path left edge red (not blue)")
        self.assertEqual(_chalk_px(fb, 90, 40), (255, 0, 0), "zero-sw path top edge red (not blue)")

        # Zero stroke width circle: center (130, 50), r=8, yellow fill, NO cyan stroke
        self.assertEqual(_chalk_px(fb, 130, 50), (255, 255, 0), "zero-sw circle interior yellow")
        self.assertEqual(_chalk_px(fb, 138, 50), (255, 255, 0), "zero-sw circle edge yellow (not cyan)")

        # Transparent & hidden commands draw nothing
        self.assertEqual(_chalk_px(fb, 50, 90), (0, 0, 0), "transparent command must not draw")
        self.assertEqual(_chalk_px(fb, 95, 95), (0, 0, 0), "hidden command interior must not draw")
        self.assertEqual(_chalk_px(fb, 80, 95), (0, 0, 0), "hidden command edge must not draw")

    def test_large_polygon_over_64_vertices_spills_scanline_scratch_cleanly(self) -> None:
        """A >64-vertex comb polygon (>32 scanline crossings) fills completely via transient HAL scratch."""
        # Build a 74-vertex comb with 18 vertical teeth (each tooth is 4px wide, 4px gap, 36 edges crossing y=50):
        # Teeth span x in [10..150], y in [20..80]; base bar spans y in [80..100].
        pts: list[tuple[int, int]] = [(10, 100)]
        num_teeth = 18  # 18 * 4 = 72 + 2 = 74 vertices (>64!), 36 vertical edges crossing y=50 (>32 stack nodes!)
        for t in range(num_teeth):
            x0 = 10 + t * 8
            x1 = x0 + 4
            pts.append((x0, 20))
            pts.append((x1, 20))
            pts.append((x1, 80))
            if t < num_teeth - 1:
                pts.append((x0 + 8, 80))
        pts.append((10 + (num_teeth - 1) * 8 + 4, 100))
        self.assertGreater(len(pts), 64)

        cmd_comb = _pdc_command(
            PDC_TYPE_PATH,
            pts,
            stroke_color=GCOLOR_CLEAR,
            stroke_width=0,
            fill_color=GCOLOR_CYAN,
            extra=0,
        )
        pdci = _build_pdci(180, 180, [cmd_comb])

        c_body = """
static GDrawCommandImage *g_img = NULL;

static void on_draw(Layer *layer, GContext *ctx) {
    (void)layer;
    gdraw_command_image_draw(ctx, g_img, (GPoint){0, 0});
}

static void on_load(Window *w) {
    layer_set_update_proc(window_get_root_layer(w), on_draw);
}

int main(void) {
    g_img = gdraw_command_image_create_with_resource(1u);
    if (g_img == NULL) return 21;
    Window *w = window_create();
    window_set_background_color(w, (GColor8){ .argb = 0xC0u });
    WindowHandlers h = { .load = on_load };
    window_set_window_handlers(w, h);
    window_stack_push(w, false);
    app_event_loop();
    window_destroy(w);
    gdraw_command_image_destroy(g_img);
    return 0;
}
"""
        summary, frames = _run_watchapp(c_body, [pdci], app_name="PdcSlice2Large")
        self.assertEqual(summary.returncode, 0, summary.stderr)
        self.assertIn("App exited cleanly (rc=0,", summary.stderr)
        self.assertNotIn("(stub)", summary.stderr)
        fb = frames[0]

        # Check first tooth (t=0), middle tooth (t=9), and LAST tooth (t=17, edges #35 and #36 > 32!)
        for t in (0, 9, 16, 17):
            x_in_tooth = 10 + t * 8 + 2
            self.assertEqual(
                _chalk_px(fb, x_in_tooth, 50),
                (0, 255, 255),
                f"tooth {t} at x={x_in_tooth} must be filled cyan (proves >32 crossings spill)",
            )
            if t < num_teeth - 1:
                x_in_gap = 10 + t * 8 + 6
                self.assertEqual(
                    _chalk_px(fb, x_in_gap, 50),
                    (0, 0, 0),
                    f"gap after tooth {t} at x={x_in_gap} must remain black",
                )
        # Base bar filled
        self.assertEqual(_chalk_px(fb, 80, 90), (0, 255, 255))

    def test_command_mutators_list_iteration_direct_draw_and_image_clone(self) -> None:
        """All GDrawCommand & GDrawCommandList getters/setters/iterators/draw and GDrawCommandImage clone work."""
        # cmd 0: Path square [10..30, 10..30], red fill, white 1px stroke
        cmd0 = _pdc_command(
            PDC_TYPE_PATH,
            [(10, 10), (30, 10), (30, 30), (10, 30)],
            stroke_color=GCOLOR_WHITE,
            stroke_width=1,
            fill_color=GCOLOR_RED,
            extra=0,
        )
        # cmd 1: Circle center (60, 20), r=10, blue fill, yellow 2px stroke
        cmd1 = _pdc_command(
            PDC_TYPE_CIRCLE,
            [(60, 20)],
            stroke_color=GCOLOR_YELLOW,
            stroke_width=2,
            fill_color=GCOLOR_BLUE,
            extra=10,
        )
        # cmd 2: PrecisePath triangle [(160, 480), (320, 480), (240, 640)] => (20,60)-(40,60)-(30,80), green fill
        cmd2 = _pdc_command(
            PDC_TYPE_PRECISE_PATH,
            [(160, 480), (320, 480), (240, 640)],
            stroke_color=GCOLOR_CYAN,
            stroke_width=1,
            fill_color=GCOLOR_GREEN,
            extra=0,
        )
        pdci = _build_pdci(100, 100, [cmd0, cmd1, cmd2])

        c_body = """
static GDrawCommandImage *g_orig = NULL;
static GDrawCommandImage *g_clone = NULL;
static int g_err = 0;

typedef struct {
    uint32_t visited;
    uint32_t index_sum;
    uint32_t stop_at;
} IterState;

static bool iter_cb(GDrawCommand *cmd, uint32_t idx, void *ctx) {
    IterState *st = (IterState *)ctx;
    if (cmd == NULL) {
        g_err = 99;
        return false;
    }
    st->visited++;
    st->index_sum += idx;
    return (idx < st->stop_at);
}

static void on_draw(Layer *layer, GContext *ctx) {
    (void)layer;
    /* Draw original via gdraw_command_list_draw (no extra offset -> local coords) */
    gdraw_command_list_draw(ctx, gdraw_command_image_get_command_list(g_orig));

    /* Draw mutated clone at offset (80, 0) */
    gdraw_command_image_draw(ctx, g_clone, (GPoint){80, 0});

    /* Draw single command directly via gdraw_command_draw (cmd0 of clone, shifted in-place) */
    GDrawCommandList *cl = gdraw_command_image_get_command_list(g_clone);
    GDrawCommand *c0 = gdraw_command_list_get_command(cl, 0u);
    gdraw_command_set_fill_color(c0, (GColor8){ .argb = 0xFCu }); /* yellow */
    gdraw_command_set_point(c0, 0u, (GPoint){10, 110});
    gdraw_command_set_point(c0, 1u, (GPoint){30, 110});
    gdraw_command_set_point(c0, 2u, (GPoint){30, 130});
    gdraw_command_set_point(c0, 3u, (GPoint){10, 130});
    gdraw_command_draw(ctx, c0);
}

static void on_load(Window *w) {
    layer_set_update_proc(window_get_root_layer(w), on_draw);
}

int main(void) {
    g_orig = gdraw_command_image_create_with_resource(1u);
    if (g_orig == NULL) return 30;

    GDrawCommandList *list = gdraw_command_image_get_command_list(g_orig);
    if (list == NULL || gdraw_command_list_get_num_commands(list) != 3u) return 31;
    if (gdraw_command_list_get_command(list, 3u) != NULL) return 32;

    GDrawCommand *c0 = gdraw_command_list_get_command(list, 0u);
    GDrawCommand *c1 = gdraw_command_list_get_command(list, 1u);
    GDrawCommand *c2 = gdraw_command_list_get_command(list, 2u);

    /* Types */
    if (gdraw_command_get_type(c0) != GDrawCommandTypePath) return 33;
    if (gdraw_command_get_type(c1) != GDrawCommandTypeCircle) return 34;
    if (gdraw_command_get_type(c2) != GDrawCommandTypePrecisePath) return 35;
    if (gdraw_command_get_type(NULL) != GDrawCommandTypeInvalid) return 36;

    /* Initial getters */
    if (gdraw_command_get_fill_color(c0).argb != 0xF0u) return 37;
    if (gdraw_command_get_stroke_color(c0).argb != 0xFFu) return 38;
    if (gdraw_command_get_stroke_width(c0) != 1u) return 39;
    if (gdraw_command_get_num_points(c0) != 4u) return 40;
    if (gdraw_command_get_path_open(c0) != false) return 41;
    if (gdraw_command_get_hidden(c0) != false) return 42;
    if (gdraw_command_get_radius(c0) != 0u) return 43;

    /* Type-gating: set_radius on Path must be no-op; set_path_open on Circle must be no-op */
    gdraw_command_set_radius(c0, 99u);
    if (gdraw_command_get_radius(c0) != 0u) return 44;

    if (gdraw_command_get_radius(c1) != 10u) return 45;
    gdraw_command_set_path_open(c1, true);
    if (gdraw_command_get_path_open(c1) != false) return 46;

    /* PrecisePath returns raw 13.3 coordinates unchanged */
    GPoint p20 = gdraw_command_get_point(c2, 0u);
    if (p20.x != 160 || p20.y != 480) return 47;
    /* Out-of-bounds get_point returns (0,0) safely */
    GPoint oob = gdraw_command_get_point(c2, 99u);
    if (oob.x != 0 || oob.y != 0) return 48;

    /* List iteration: full & early stop */
    IterState st_full = {0u, 0u, 100u};
    gdraw_command_list_iterate(list, iter_cb, &st_full);
    if (st_full.visited != 3u || st_full.index_sum != 3u) return 49;

    IterState st_stop = {0u, 0u, 1u};
    gdraw_command_list_iterate(list, iter_cb, &st_stop);
    if (st_stop.visited != 2u || st_stop.index_sum != 1u) return 50;

    /* Deep clone & independent mutation */
    g_clone = gdraw_command_image_clone(g_orig);
    if (g_clone == NULL) return 51;
    GDrawCommandList *clist = gdraw_command_image_get_command_list(g_clone);
    GDrawCommand *cc0 = gdraw_command_list_get_command(clist, 0u);
    GDrawCommand *cc1 = gdraw_command_list_get_command(clist, 1u);
    GDrawCommand *cc2 = gdraw_command_list_get_command(clist, 2u);

    gdraw_command_set_fill_color(cc0, (GColor8){ .argb = 0xF3u }); /* magenta */
    gdraw_command_set_stroke_color(cc0, (GColor8){ .argb = 0xCCu }); /* green */
    gdraw_command_set_stroke_width(cc0, 0u);
    gdraw_command_set_radius(cc1, 6u);
    gdraw_command_set_hidden(cc2, true);
    gdraw_command_set_path_open(cc2, true);
    if (gdraw_command_get_fill_color(cc0).argb != 0xF3u) return 52;
    if (gdraw_command_get_stroke_color(cc0).argb != 0xCCu) return 53;
    if (gdraw_command_get_stroke_width(cc0) != 0u) return 54;
    if (gdraw_command_get_radius(cc1) != 6u) return 55;
    if (gdraw_command_get_hidden(cc2) != true) return 56;
    if (gdraw_command_get_path_open(cc2) != true) return 57;

    /* Original must remain completely unchanged */
    if (gdraw_command_get_fill_color(c0).argb != 0xF0u) return 58;
    if (gdraw_command_get_radius(c1) != 10u) return 59;
    if (gdraw_command_get_hidden(c2) != false) return 60;
    if (gdraw_command_get_path_open(c2) != false) return 61;

    Window *w = window_create();
    window_set_background_color(w, (GColor8){ .argb = 0xC0u });
    WindowHandlers h = { .load = on_load };
    window_set_window_handlers(w, h);
    window_stack_push(w, false);
    app_event_loop();
    window_destroy(w);

    gdraw_command_image_destroy(g_orig);
    gdraw_command_image_destroy(g_clone);
    return g_err;
}
"""
        summary, frames = _run_watchapp(c_body, [pdci], app_name="PdcSlice3")
        self.assertEqual(summary.returncode, 0, summary.stderr)
        self.assertIn("App exited cleanly (rc=0,", summary.stderr)
        self.assertNotIn("(stub)", summary.stderr)
        fb = frames[0]

        # Original cmd0 square at [10..30, 10..30]: red fill, white stroke
        self.assertEqual(_chalk_px(fb, 20, 20), (255, 0, 0))
        self.assertEqual(_chalk_px(fb, 10, 20), (255, 255, 255))
        # Original cmd2 PrecisePath triangle at (30, 70): green fill
        self.assertEqual(_chalk_px(fb, 30, 70), (0, 255, 0))

        # Clone cmd0 shifted by (80, 0) -> [90..110, 10..30]: magenta fill, stroke_width=0 (left edge magenta!)
        self.assertEqual(_chalk_px(fb, 100, 20), (255, 0, 255))
        self.assertEqual(_chalk_px(fb, 90, 20), (255, 0, 255))
        # Clone cmd1 circle shifted by (80,0) -> center (140, 20), mutated r=6 (blue at center, black at r=10!)
        self.assertEqual(_chalk_px(fb, 140, 20), (0, 0, 255))
        self.assertEqual(_chalk_px(fb, 150, 20), (0, 0, 0))
        # Clone cmd2 hidden=true shifted by (80,0) -> (110, 70) must remain black
        self.assertEqual(_chalk_px(fb, 110, 70), (0, 0, 0))

        # Direct gdraw_command_draw of mutated yellow square at [10..30, 110..130]
        self.assertEqual(_chalk_px(fb, 20, 120), (255, 255, 0))

    def test_pdcs_sequence_frames_elapsed_lookup_clone_and_null_safety(self) -> None:
        """All 15 PDCS Sequence & Frame syscalls work end-to-end with frame rendering, elapsed lookup, clone, and NULL safety."""
        f0_cmd = _pdc_command(
            PDC_TYPE_PATH,
            [(0, 0), (20, 0), (20, 20), (0, 20)],
            stroke_color=GCOLOR_WHITE,
            stroke_width=1,
            fill_color=GCOLOR_RED,
            extra=0,
        )
        f1_cmd = _pdc_command(
            PDC_TYPE_CIRCLE,
            [(10, 10)],
            stroke_color=GCOLOR_YELLOW,
            stroke_width=1,
            fill_color=GCOLOR_GREEN,
            extra=10,
        )
        f2_cmd = _pdc_command(
            PDC_TYPE_PRECISE_PATH,
            [(0, 0), (160, 0), (160, 160), (0, 160)],
            stroke_color=GCOLOR_CYAN,
            stroke_width=1,
            fill_color=GCOLOR_BLUE,
            extra=0,
        )
        # Resource 1: 3-frame PDCS (durations 100, 200, 150 ms; play_count=3; bounds 24x24)
        pdcs = _build_pdcs(
            24,
            24,
            [(100, [f0_cmd]), (200, [f1_cmd]), (150, [f2_cmd])],
            play_count=3,
        )
        # Resource 2: 0-frame PDCS (valid empty sequence)
        pdcs_empty = _build_pdcs(12, 12, [], play_count=0)

        c_body = """
static GDrawCommandSequence *g_seq = NULL;
static GDrawCommandSequence *g_seq_clone = NULL;
static int g_err = 0;

static void on_draw(Layer *layer, GContext *ctx) {
    (void)layer;
    GColor8 magenta = { .argb = 0xF3u };
    graphics_context_set_fill_color(ctx, magenta);

    /* Draw frame 0 (elapsed=0) at (20, 30), frame 1 (elapsed=150) at (60, 30),
       frame 2 (elapsed=9999 -> clamped to last frame) at (100, 30) */
    GDrawCommandFrame *f0 = gdraw_command_sequence_get_frame_by_elapsed(g_seq, 0u);
    GDrawCommandFrame *f1 = gdraw_command_sequence_get_frame_by_elapsed(g_seq, 150u);
    GDrawCommandFrame *f2 = gdraw_command_sequence_get_frame_by_elapsed(g_seq, 9999u);
    gdraw_command_frame_draw(ctx, g_seq, f0, (GPoint){20, 30});
    gdraw_command_frame_draw(ctx, g_seq, f1, (GPoint){60, 30});
    gdraw_command_frame_draw(ctx, g_seq, f2, (GPoint){100, 30});

    /* Draw mutated clone frame 0 (yellow fill) at (20, 80) */
    GDrawCommandFrame *cf0 = gdraw_command_sequence_get_frame_by_index(g_seq_clone, 0u);
    gdraw_command_frame_draw(ctx, g_seq_clone, cf0, (GPoint){20, 80});

    /* Caller fill_color (magenta) and origin must still be intact */
    graphics_fill_rect(ctx, (GRect){{60, 80}, {20, 20}}, 0u, 0u);

    /* NULL draw calls must be safe no-ops */
    gdraw_command_draw(ctx, NULL);
    gdraw_command_list_draw(ctx, NULL);
    gdraw_command_image_draw(ctx, NULL, (GPoint){5, 5});
    gdraw_command_frame_draw(ctx, g_seq, NULL, (GPoint){5, 5});
}

static void on_load(Window *w) {
    layer_set_update_proc(window_get_root_layer(w), on_draw);
}

int main(void) {
    g_seq = gdraw_command_sequence_create_with_resource(1u);
    if (g_seq == NULL) return 70;

    if (gdraw_command_sequence_get_num_frames(g_seq) != 3u) return 71;
    if (gdraw_command_sequence_get_play_count(g_seq) != 3u) return 72;
    GSize sz = gdraw_command_sequence_get_bounds_size(g_seq);
    if (sz.w != 24 || sz.h != 24) return 73;
    if (gdraw_command_sequence_get_total_duration(g_seq) != 450u) return 74;

    /* Bounds & play count mutators (incl. PLAY_COUNT_INFINITE = UINT32_MAX) */
    gdraw_command_sequence_set_bounds_size(g_seq, (GSize){32, 36});
    sz = gdraw_command_sequence_get_bounds_size(g_seq);
    if (sz.w != 32 || sz.h != 36) return 75;
    gdraw_command_sequence_set_play_count(g_seq, 0xFFFFFFFFu);
    if (gdraw_command_sequence_get_play_count(g_seq) != 0xFFFFFFFFu) return 76;

    /* Index lookup & out-of-bounds */
    GDrawCommandFrame *f0 = gdraw_command_sequence_get_frame_by_index(g_seq, 0u);
    GDrawCommandFrame *f1 = gdraw_command_sequence_get_frame_by_index(g_seq, 1u);
    GDrawCommandFrame *f2 = gdraw_command_sequence_get_frame_by_index(g_seq, 2u);
    if (f0 == NULL || f1 == NULL || f2 == NULL) return 77;
    if (gdraw_command_sequence_get_frame_by_index(g_seq, 3u) != NULL) return 78;

    /* Exact elapsed boundary checks: [0,100), [100,300), [300,450), >=450 -> f2 */
    if (gdraw_command_sequence_get_frame_by_elapsed(g_seq, 0u) != f0) return 79;
    if (gdraw_command_sequence_get_frame_by_elapsed(g_seq, 99u) != f0) return 80;
    if (gdraw_command_sequence_get_frame_by_elapsed(g_seq, 100u) != f1) return 81;
    if (gdraw_command_sequence_get_frame_by_elapsed(g_seq, 299u) != f1) return 82;
    if (gdraw_command_sequence_get_frame_by_elapsed(g_seq, 300u) != f2) return 83;
    if (gdraw_command_sequence_get_frame_by_elapsed(g_seq, 450u) != f2) return 84;
    if (gdraw_command_sequence_get_frame_by_elapsed(g_seq, 0xFFFFFFFFu) != f2) return 85;

    /* Frame duration & command_list accessors */
    if (gdraw_command_frame_get_duration(f1) != 200u) return 86;
    gdraw_command_frame_set_duration(f1, 250u);
    if (gdraw_command_frame_get_duration(f1) != 250u) return 87;
    if (gdraw_command_sequence_get_total_duration(g_seq) != 500u) return 88;

    /* Deep sequence clone & independent mutation */
    g_seq_clone = gdraw_command_sequence_clone(g_seq);
    if (g_seq_clone == NULL) return 89;
    GDrawCommandFrame *cf0 = gdraw_command_sequence_get_frame_by_index(g_seq_clone, 0u);
    gdraw_command_frame_set_duration(cf0, 500u);
    GDrawCommandList *cfl0 = gdraw_command_frame_get_command_list(cf0);
    if (cfl0 == NULL || gdraw_command_list_get_num_commands(cfl0) != 1u) return 90;
    GDrawCommand *cfc0 = gdraw_command_list_get_command(cfl0, 0u);
    gdraw_command_set_fill_color(cfc0, (GColor8){ .argb = 0xFCu }); /* yellow */

    /* Original frame 0 must stay untouched */
    if (gdraw_command_frame_get_duration(f0) != 100u) return 91;
    GDrawCommandList *ofl0 = gdraw_command_frame_get_command_list(f0);
    if (gdraw_command_get_fill_color(gdraw_command_list_get_command(ofl0, 0u)).argb != 0xF0u) return 92;

    /* 0-frame valid PDCS */
    GDrawCommandSequence *empty = gdraw_command_sequence_create_with_resource(2u);
    if (empty == NULL) return 93;
    if (gdraw_command_sequence_get_num_frames(empty) != 0u) return 94;
    if (gdraw_command_sequence_get_frame_by_elapsed(empty, 0u) != NULL) return 95;
    if (gdraw_command_sequence_get_frame_by_index(empty, 0u) != NULL) return 96;
    if (gdraw_command_sequence_get_total_duration(empty) != 0u) return 97;
    gdraw_command_sequence_destroy(empty);

    /* NULL safety checks across remaining syscalls */
    if (gdraw_command_image_clone(NULL) != NULL) return 98;
    if (gdraw_command_sequence_clone(NULL) != NULL) return 99;
    if (gdraw_command_frame_get_command_list(NULL) != NULL) return 100;
    if (gdraw_command_frame_get_duration(NULL) != 0u) return 101;
    if (gdraw_command_sequence_get_num_frames(NULL) != 0u) return 102;
    if (gdraw_command_sequence_get_total_duration(NULL) != 0u) return 103;
    if (gdraw_command_sequence_get_play_count(NULL) != 0u) return 104;
    gdraw_command_image_destroy(NULL);
    gdraw_command_sequence_destroy(NULL);

    Window *w = window_create();
    window_set_background_color(w, (GColor8){ .argb = 0xC0u });
    WindowHandlers h = { .load = on_load };
    window_set_window_handlers(w, h);
    window_stack_push(w, false);
    app_event_loop();
    window_destroy(w);

    gdraw_command_sequence_destroy(g_seq);
    gdraw_command_sequence_destroy(g_seq_clone);
    return g_err;
}
"""
        summary, frames = _run_watchapp(c_body, [pdcs, pdcs_empty], app_name="PdcSlice4")
        self.assertEqual(summary.returncode, 0, summary.stderr)
        self.assertIn("App exited cleanly (rc=0,", summary.stderr)
        self.assertNotIn("(stub)", summary.stderr)
        fb = frames[0]

        # Frame 0 at (20, 30): red square
        self.assertEqual(_chalk_px(fb, 30, 40), (255, 0, 0))
        # Frame 1 at (60, 30): green circle centered at (70, 40)
        self.assertEqual(_chalk_px(fb, 70, 40), (0, 255, 0))
        # Frame 2 at (100, 30): blue PrecisePath square [100..120, 30..50]
        self.assertEqual(_chalk_px(fb, 110, 40), (0, 0, 255))
        # Mutated clone frame 0 at (20, 80): yellow square
        self.assertEqual(_chalk_px(fb, 30, 90), (255, 255, 0))
        # Caller GContext fill_color (magenta) preserved at (60, 80)
        self.assertEqual(_chalk_px(fb, 70, 90), (255, 0, 255))

    def test_malformed_and_truncated_pdci_pdcs_return_null_without_leaks(self) -> None:
        """Truncated, corrupted, and mismatched PDCI/PDCS payloads return NULL cleanly with zero leaks."""
        good_cmd = _pdc_command(
            PDC_TYPE_PATH,
            [(0, 0), (10, 0), (10, 10), (0, 10)],
            stroke_color=GCOLOR_WHITE,
            stroke_width=1,
            fill_color=GCOLOR_RED,
        )
        valid_pdci = _build_pdci(20, 20, [good_cmd])
        valid_pdcs = _build_pdcs(20, 20, [(100, [good_cmd]), (100, [good_cmd])], play_count=1)

        # Build malformed payloads (1-based resource IDs 1..15):
        # 1: empty
        r1_empty = b""
        # 2: short header (< 8 bytes)
        r2_short = b"PDCI\x04\x00"
        # 3: bad magic
        r3_bad_magic = b"NOPE" + valid_pdci[4:]
        # 4: bad version (version=2)
        r4_bad_ver_pdci = _build_pdci(20, 20, [good_cmd], version=2)
        # 5: oversized data_size (0xFFFFFFFF)
        r5_oversize_dsize = b"PDCI" + struct.pack("<I", 0xFFFFFFFF) + valid_pdci[8:]
        # 6: data_size smaller than header (6 bytes -> missing num_commands)
        r6_short_payload = b"PDCI" + struct.pack("<I", 6) + valid_pdci[8:14]
        # 7: truncated inside points array (drop last 2 bytes of valid_pdci while keeping declared data_size)
        r7_trunc_points = valid_pdci[:-2]
        # 8: declared data_size matches shortened buffer, but num_points exceeds buffer
        trunc_inner = valid_pdci[8:-2]
        r8_trunc_inner = b"PDCI" + struct.pack("<I", len(trunc_inner)) + trunc_inner
        # 9: inflated num_commands (says 50 commands, only 1 present)
        bad_nc = struct.pack("<BBhhH", 1, 0, 20, 20, 50) + good_cmd
        r9_inflated_nc = b"PDCI" + struct.pack("<I", len(bad_nc)) + bad_nc
        # 10: invalid command type (type=4)
        bad_type_cmd = _pdc_command(4, [(0, 0), (5, 5)])
        r10_bad_type = _build_pdci(20, 20, [bad_type_cmd])
        # 11: Circle with num_points == 2 (invalid; must be 1)
        bad_circle_cmd = _pdc_command(PDC_TYPE_CIRCLE, [(10, 10), (20, 20)], extra=5)
        r11_bad_circle = _build_pdci(20, 20, [bad_circle_cmd])
        # 12: PDCS with bad version (version=0)
        r12_bad_ver_pdcs = _build_pdcs(20, 20, [(100, [good_cmd])], version=0)
        # 13: PDCS with valid frame 0 and truncated frame 1 (must free/not leak anything)
        trunc_pdcs_inner = valid_pdcs[8:-4]
        r13_trunc_frame1 = b"PDCS" + struct.pack("<I", len(trunc_pdcs_inner)) + trunc_pdcs_inner
        # 14: valid PDCI (also used to test mismatch when passed to sequence_create)
        r14_valid_pdci = valid_pdci
        # 15: valid PDCS (also used to test mismatch when passed to image_create)
        r15_valid_pdcs = valid_pdcs

        resources = [
            r1_empty,
            r2_short,
            r3_bad_magic,
            r4_bad_ver_pdci,
            r5_oversize_dsize,
            r6_short_payload,
            r7_trunc_points,
            r8_trunc_inner,
            r9_inflated_nc,
            r10_bad_type,
            r11_bad_circle,
            r12_bad_ver_pdcs,
            r13_trunc_frame1,
            r14_valid_pdci,
            r15_valid_pdcs,
        ]

        c_body = """
int main(void) {
    /* All malformed PDCI resources (1..13) + mismatched PDCS (15) + missing (99) must return NULL */
    for (uint32_t id = 1u; id <= 13u; ++id) {
        if (gdraw_command_image_create_with_resource(id) != NULL) {
            return (int)(100u + id);
        }
    }
    if (gdraw_command_image_create_with_resource(15u) != NULL) return 120;
    if (gdraw_command_image_create_with_resource(99u) != NULL) return 121;

    /* All malformed PDCS resources (1..13) + mismatched PDCI (14) + missing (99) must return NULL */
    for (uint32_t id = 1u; id <= 13u; ++id) {
        if (gdraw_command_sequence_create_with_resource(id) != NULL) {
            return (int)(130u + id);
        }
    }
    if (gdraw_command_sequence_create_with_resource(14u) != NULL) return 150;
    if (gdraw_command_sequence_create_with_resource(99u) != NULL) return 151;

    /* Repeat failing parses 200x to prove zero Watchapp-heap or HAL-scratch leaks */
    for (uint32_t iter = 0u; iter < 200u; ++iter) {
        if (gdraw_command_image_create_with_resource(9u) != NULL) return 160;
        if (gdraw_command_sequence_create_with_resource(13u) != NULL) return 161;
    }

    /* Valid PDCI (14) and valid PDCS (15) still allocate & destroy cleanly afterward */
    GDrawCommandImage *img = gdraw_command_image_create_with_resource(14u);
    if (img == NULL) return 170;
    GDrawCommandSequence *seq = gdraw_command_sequence_create_with_resource(15u);
    if (seq == NULL) {
        gdraw_command_image_destroy(img);
        return 171;
    }
    gdraw_command_image_destroy(img);
    gdraw_command_sequence_destroy(seq);
    return 0;
}
"""
        summary, _ = _run_watchapp(c_body, resources, app_name="PdcMalformed", max_frames=0)
        self.assertEqual(summary.returncode, 0, summary.stderr)
        self.assertIn("App exited cleanly (rc=0,", summary.stderr)
        self.assertNotIn("(stub)", summary.stderr)

    def test_all_43_syscalls_exercised_with_zero_stubs_and_zero_static_ram(self) -> None:
        """All 43 SDK 3+ GDrawCommand* syscalls execute with zero stubs, and pebble_pdc.o uses 0 B static data+bss."""
        cmd_path = _pdc_command(PDC_TYPE_PATH, [(0, 0), (10, 0), (10, 10)], fill_color=GCOLOR_RED)
        cmd_circle = _pdc_command(PDC_TYPE_CIRCLE, [(5, 5)], extra=4, fill_color=GCOLOR_BLUE)
        pdci = _build_pdci(20, 20, [cmd_path, cmd_circle])
        pdcs = _build_pdcs(20, 20, [(100, [cmd_path])], play_count=2)

        c_body = """
static GDrawCommandImage *g_img = NULL;
static GDrawCommandSequence *g_seq = NULL;

static bool noop_iter(GDrawCommand *cmd, uint32_t idx, void *ctx) {
    (void)cmd; (void)idx; (void)ctx;
    return true;
}

static void on_draw(Layer *layer, GContext *ctx) {
    (void)layer;
    GDrawCommandList *list = gdraw_command_image_get_command_list(g_img);
    GDrawCommand *c0 = gdraw_command_list_get_command(list, 0u);
    gdraw_command_draw(ctx, c0);
    gdraw_command_list_draw(ctx, list);
    gdraw_command_image_draw(ctx, g_img, (GPoint){0, 0});
    GDrawCommandFrame *f0 = gdraw_command_sequence_get_frame_by_index(g_seq, 0u);
    gdraw_command_frame_draw(ctx, g_seq, f0, (GPoint){20, 0});
}

static void on_load(Window *w) {
    layer_set_update_proc(window_get_root_layer(w), on_draw);
}

int main(void) {
    g_img = gdraw_command_image_create_with_resource(1u);
    GDrawCommandImage *img_copy = gdraw_command_image_clone(g_img);
    (void)gdraw_command_image_get_bounds_size(g_img);
    gdraw_command_image_set_bounds_size(g_img, (GSize){24, 24});
    GDrawCommandList *list = gdraw_command_image_get_command_list(g_img);
    (void)gdraw_command_list_get_num_commands(list);
    gdraw_command_list_iterate(list, noop_iter, NULL);
    GDrawCommand *c0 = gdraw_command_list_get_command(list, 0u);
    GDrawCommand *c1 = gdraw_command_list_get_command(list, 1u);

    (void)gdraw_command_get_type(c0);
    gdraw_command_set_fill_color(c0, (GColor8){ .argb = 0xF0u });
    (void)gdraw_command_get_fill_color(c0);
    gdraw_command_set_stroke_color(c0, (GColor8){ .argb = 0xFFu });
    (void)gdraw_command_get_stroke_color(c0);
    gdraw_command_set_stroke_width(c0, 1u);
    (void)gdraw_command_get_stroke_width(c0);
    (void)gdraw_command_get_num_points(c0);
    gdraw_command_set_point(c0, 0u, (GPoint){1, 1});
    (void)gdraw_command_get_point(c0, 0u);
    gdraw_command_set_radius(c1, 5u);
    (void)gdraw_command_get_radius(c1);
    gdraw_command_set_path_open(c0, false);
    (void)gdraw_command_get_path_open(c0);
    gdraw_command_set_hidden(c0, false);
    (void)gdraw_command_get_hidden(c0);

    g_seq = gdraw_command_sequence_create_with_resource(2u);
    GDrawCommandSequence *seq_copy = gdraw_command_sequence_clone(g_seq);
    (void)gdraw_command_sequence_get_bounds_size(g_seq);
    gdraw_command_sequence_set_bounds_size(g_seq, (GSize){24, 24});
    (void)gdraw_command_sequence_get_play_count(g_seq);
    gdraw_command_sequence_set_play_count(g_seq, 5u);
    (void)gdraw_command_sequence_get_total_duration(g_seq);
    (void)gdraw_command_sequence_get_num_frames(g_seq);
    GDrawCommandFrame *f0 = gdraw_command_sequence_get_frame_by_index(g_seq, 0u);
    (void)gdraw_command_sequence_get_frame_by_elapsed(g_seq, 50u);
    gdraw_command_frame_set_duration(f0, 120u);
    (void)gdraw_command_frame_get_duration(f0);
    (void)gdraw_command_frame_get_command_list(f0);

    Window *w = window_create();
    WindowHandlers h = { .load = on_load };
    window_set_window_handlers(w, h);
    window_stack_push(w, false);
    app_event_loop();
    window_destroy(w);

    gdraw_command_image_destroy(img_copy);
    gdraw_command_image_destroy(g_img);
    gdraw_command_sequence_destroy(seq_copy);
    gdraw_command_sequence_destroy(g_seq);
    return 0;
}
"""
        summary, _ = _run_watchapp(c_body, [pdci, pdcs], app_name="PdcAll43")
        self.assertEqual(summary.returncode, 0, summary.stderr)
        self.assertIn("App exited cleanly (rc=0,", summary.stderr)
        self.assertNotIn("(stub)", summary.stderr)

        # Verify all 43 distinct gdraw_command_* syscall names were traced as implemented!
        seen: set[str] = set()
        for line in summary.stderr.splitlines():
            if "] gdraw_command_" in line:
                name = line.split("] ", 1)[1].strip()
                seen.add(name)
        self.assertEqual(len(seen), 43, f"expected 43 distinct PDC syscalls, saw {len(seen)}: {sorted(seen)}")

        # Verify pebble_pdc.o compiles for Cortex-M55 with 0 B static data+bss and exports buffer parsers.
        res_dir = subprocess.check_output(["clang", "-print-resource-dir"], text=True).strip()
        freestanding_inc = pathlib.Path(res_dir) / "include"
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = pathlib.Path(tmp)
            gen_dir = tmp_path / "gen"
            subprocess.run(
                [
                    "python3",
                    str(REPO_ROOT / "tools" / "gen_syscall_table.py"),
                    "--lib",
                    str(REPO_ROOT / "third_party" / "pebble_sdk" / "libpebble.a"),
                    "--out-dir",
                    str(gen_dir),
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            obj = tmp_path / "pebble_pdc.o"
            proc = subprocess.run(
                [
                    "clang",
                    "--target=arm-none-eabi",
                    "-mcpu=cortex-m55",
                    "-mthumb",
                    "-mfloat-abi=hard",
                    "-ffreestanding",
                    "-nostdinc",
                    "-isystem",
                    str(freestanding_inc),
                    "-I",
                    str(REPO_ROOT / "runtime" / "core" / "include"),
                    "-I",
                    str(gen_dir),
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    "-Os",
                    "-c",
                    str(REPO_ROOT / "runtime" / "core" / "src" / "pebble_pdc.c"),
                    "-o",
                    str(obj),
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            size_out = subprocess.check_output(["llvm-size", str(obj)], text=True)
            row = [ln.split() for ln in size_out.splitlines()[1:] if ln.strip()][0]
            data_plus_bss = int(row[1]) + int(row[2])
            self.assertEqual(data_plus_bss, 0, f"pebble_pdc.o must have 0 B static data+bss, got:\n{size_out}")
            nm_out = subprocess.check_output(["llvm-nm", "--defined-only", "-g", str(obj)], text=True)
            self.assertIn("pebble_pdc_image_create_from_buffer", nm_out)
            self.assertIn("pebble_pdc_sequence_create_from_buffer", nm_out)

    def test_pdc_buffer_loaders_declared_in_header_and_parse_valid_and_malformed(self) -> None:
        """pebble_pdc_{image,sequence}_create_from_buffer are declared in pebble_internal.h and handle valid+malformed buffers."""
        good_cmd = _pdc_command(
            PDC_TYPE_PATH,
            [(0, 0), (10, 0), (10, 10), (0, 10)],
            stroke_color=GCOLOR_WHITE,
            stroke_width=1,
            fill_color=GCOLOR_RED,
        )
        valid_pdci = _build_pdci(24, 32, [good_cmd])
        valid_pdcs = _build_pdcs(20, 20, [(100, [good_cmd]), (150, [good_cmd])], play_count=2)
        trunc_pdci = valid_pdci[:-3]
        trunc_pdcs = valid_pdcs[:-4]

        def _c_bytes(data: bytes) -> str:
            return ", ".join(f"0x{b:02X}u" for b in data)

        harness_c = f"""
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "pebble_internal.h"
#include "pebble_syscall_table_gen.h"

/* Tiny freestanding arena allocator for ARM Thumb-2 buffer-loader execution test. */
static uint8_t g_arena[8192];
static size_t g_arena_off = 0u;
static size_t g_live_allocs = 0u;
void *pebble_app_calloc(size_t count, size_t size) {{
    size_t n = count * size;
    size_t aligned = (n + 7u) & ~(size_t)7u;
    if (g_arena_off + aligned > sizeof(g_arena)) return NULL;
    uint8_t *p = g_arena + g_arena_off;
    g_arena_off += aligned;
    pebble_memset_bytes(p, 0u, aligned);
    g_live_allocs++;
    return p;
}}
void pebble_app_free(void *ptr) {{
    if (ptr != NULL) g_live_allocs--;
}}
void *pebble_rt_alloc_data(size_t size) {{ return pebble_app_calloc(1u, size); }}
void pebble_rt_free_data(void *ptr, size_t size) {{ (void)size; pebble_app_free(ptr); }}
void pebble_rt_record_syscall(uint32_t slot, bool implemented) {{ (void)slot; (void)implemented; }}
bool pebble_res_lookup_id(uint32_t id, uint32_t *off, uint32_t *len) {{ (void)id; (void)off; (void)len; return false; }}
size_t pebble_res_read_abs(uint32_t off, void *dst, size_t len) {{ (void)off; (void)dst; (void)len; return 0u; }}
void pebble_gfx_save_state(const pebble_gcontext_t *ctx, pebble_gcontext_state_t *out) {{ (void)ctx; (void)out; }}
void pebble_gfx_restore_state(pebble_gcontext_t *ctx, const pebble_gcontext_state_t *in) {{ (void)ctx; (void)in; }}
void pebble_gfx_get_display_size(int16_t *w, int16_t *h) {{ if (w) *w = 180; if (h) *h = 180; }}
pebble_gpoint_t pebble_gfx_get_origin(const pebble_gcontext_t *ctx) {{ (void)ctx; return (pebble_gpoint_t){{0, 0}}; }}
void pebble_gfx_set_origin_internal(pebble_gcontext_t *ctx, pebble_gpoint_t orig) {{ (void)ctx; (void)orig; }}
void pebble_gfx_plot_local(const pebble_gcontext_t *ctx, int32_t x, int32_t y, uint8_t argb) {{ (void)ctx; (void)x; (void)y; (void)argb; }}
void pebble_gfx_draw_line_raw(const pebble_gcontext_t *ctx, int32_t x0, int32_t y0, int32_t x1, int32_t y1, uint8_t sw, uint8_t argb) {{ (void)ctx; (void)x0; (void)y0; (void)x1; (void)y1; (void)sw; (void)argb; }}
void pebble_gfx_fill_circle_raw(const pebble_gcontext_t *ctx, int32_t cx, int32_t cy, int32_t r, uint8_t argb) {{ (void)ctx; (void)cx; (void)cy; (void)r; (void)argb; }}
void pebble_gfx_draw_circle_outline_raw(const pebble_gcontext_t *ctx, int32_t cx, int32_t cy, int32_t r, uint8_t sw, uint8_t argb) {{ (void)ctx; (void)cx; (void)cy; (void)r; (void)sw; (void)argb; }}

typedef pebble_gsize_t (*img_bounds_fn)(pebble_gdraw_command_image_t *);
typedef void (*img_destroy_fn)(pebble_gdraw_command_image_t *);
typedef uint32_t (*seq_u32_fn)(pebble_gdraw_command_sequence_t *);
typedef void (*seq_destroy_fn)(pebble_gdraw_command_sequence_t *);

int32_t runner_main(int32_t argc, char **argv) {{
    (void)argc;
    (void)argv;
    static const uint8_t kValidPdci[] = {{ {_c_bytes(valid_pdci)} }};
    static const uint8_t kValidPdcs[] = {{ {_c_bytes(valid_pdcs)} }};
    static const uint8_t kTruncPdci[] = {{ {_c_bytes(trunc_pdci)} }};
    static const uint8_t kTruncPdcs[] = {{ {_c_bytes(trunc_pdcs)} }};
    static const uint8_t kBadMagic[] = {{ 'B', 'A', 'D', '!', 0, 0, 0, 0, 1, 0, 10, 0, 10, 0, 0, 0 }};

    static void *table[PEBBLE_SYSCALL_TABLE_SLOTS];
    pebble_pdc_register_syscalls(table);
    img_bounds_fn get_img_bounds = (img_bounds_fn)table[PEBBLE_SYS_GDRAW_COMMAND_IMAGE_GET_BOUNDS_SIZE];
    img_destroy_fn destroy_img = (img_destroy_fn)table[PEBBLE_SYS_GDRAW_COMMAND_IMAGE_DESTROY];
    seq_u32_fn get_seq_frames = (seq_u32_fn)table[PEBBLE_SYS_GDRAW_COMMAND_SEQUENCE_GET_NUM_FRAMES];
    seq_u32_fn get_seq_dur = (seq_u32_fn)table[PEBBLE_SYS_GDRAW_COMMAND_SEQUENCE_GET_TOTAL_DURATION];
    seq_destroy_fn destroy_seq = (seq_destroy_fn)table[PEBBLE_SYS_GDRAW_COMMAND_SEQUENCE_DESTROY];

    /* Valid PDCI buffer */
    pebble_gdraw_command_image_t *img = pebble_pdc_image_create_from_buffer(kValidPdci, sizeof(kValidPdci));
    if (img == NULL) return 1;
    pebble_gsize_t b = get_img_bounds(img);
    if (b.w != 24 || b.h != 32) return 2;
    destroy_img(img);

    /* Valid PDCS buffer */
    pebble_gdraw_command_sequence_t *seq = pebble_pdc_sequence_create_from_buffer(kValidPdcs, sizeof(kValidPdcs));
    if (seq == NULL) return 3;
    if (get_seq_frames(seq) != 2u || get_seq_dur(seq) != 250u) return 4;
    destroy_seq(seq);

    /* Malformed, truncated, NULL, and cross-mismatched buffers return NULL without leaks */
    if (pebble_pdc_image_create_from_buffer(NULL, 16u) != NULL) return 10;
    if (pebble_pdc_image_create_from_buffer(kTruncPdci, sizeof(kTruncPdci)) != NULL) return 11;
    if (pebble_pdc_image_create_from_buffer(kBadMagic, sizeof(kBadMagic)) != NULL) return 12;
    if (pebble_pdc_image_create_from_buffer(kValidPdcs, sizeof(kValidPdcs)) != NULL) return 13;

    if (pebble_pdc_sequence_create_from_buffer(NULL, 16u) != NULL) return 20;
    if (pebble_pdc_sequence_create_from_buffer(kTruncPdcs, sizeof(kTruncPdcs)) != NULL) return 21;
    if (pebble_pdc_sequence_create_from_buffer(kBadMagic, sizeof(kBadMagic)) != NULL) return 22;
    if (pebble_pdc_sequence_create_from_buffer(kValidPdci, sizeof(kValidPdci)) != NULL) return 23;

    if (g_live_allocs != 0u) return 30;
    return 0;
}}
"""
        qemu = shutil.which("qemu-arm-static") or shutil.which("qemu-arm")
        self.assertIsNotNone(qemu, "qemu-arm-static or qemu-arm must be installed")
        res_dir = subprocess.check_output(["clang", "-print-resource-dir"], text=True).strip()
        freestanding_inc = pathlib.Path(res_dir) / "include"
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = pathlib.Path(tmp)
            gen_dir = tmp_path / "gen"
            subprocess.run(
                [
                    "python3",
                    str(REPO_ROOT / "tools" / "gen_syscall_table.py"),
                    "--lib",
                    str(REPO_ROOT / "third_party" / "pebble_sdk" / "libpebble.a"),
                    "--out-dir",
                    str(gen_dir),
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            harness_src = tmp_path / "pdc_buf_test.c"
            harness_src.write_text(harness_c, encoding="utf-8")
            harness_bin = tmp_path / "pdc_buf_test"
            build = subprocess.run(
                [
                    "clang",
                    "--target=arm-linux-gnueabihf",
                    "-march=armv7ve",
                    "-mthumb",
                    "-mfpu=vfpv3-d16",
                    "-mfloat-abi=hard",
                    "-ffreestanding",
                    "-fno-stack-protector",
                    "-nostdinc",
                    "-isystem",
                    str(freestanding_inc),
                    "-I",
                    str(REPO_ROOT / "runtime" / "core" / "include"),
                    "-I",
                    str(gen_dir),
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    "-O2",
                    "-fuse-ld=lld",
                    "-nostdlib",
                    "-static",
                    str(REPO_ROOT / "runtime" / "hal" / "posix_arm" / "linux_arm_start.S"),
                    str(REPO_ROOT / "runtime" / "hal" / "posix_arm" / "freestanding_rt.c"),
                    str(harness_src),
                    str(REPO_ROOT / "runtime" / "core" / "src" / "pebble_pdc.c"),
                    "-o",
                    str(harness_bin),
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(build.returncode, 0, f"buffer loader harness failed to build:\n{build.stderr}")
            run = subprocess.run([qemu, str(harness_bin)], capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, f"buffer loader harness failed with rc={run.returncode}")


if __name__ == "__main__":
    unittest.main()
