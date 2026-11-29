"""End-to-end ARM Watchapp tests for composite UI layers and lightweight services (#5)."""

from __future__ import annotations

import subprocess
import sys
import unittest

import numpy as np

from tests.watchapp_harness import REPO_ROOT, display_px, run_watchapp


def _run_app(
    c_src: str,
    *,
    app_name: str,
    platform: str = "basalt",
    max_frames: int | None = 1,
    time_epoch: int = 1767277800,  # 2026-01-01 14:30:00 UTC
    clock_12h: bool = False,
    inputs_per_frame: dict[int, list[bytes]] | None = None,
) -> tuple[list[np.ndarray], str, int]:
    summary, frames = run_watchapp(
        c_src,
        app_name=app_name,
        platform=platform,
        max_frames=max_frames,
        time_epoch=time_epoch,
        clock_12h=clock_12h,
        inputs_per_frame=inputs_per_frame,
    )
    return frames, summary.stderr, summary.returncode


def _px(frame: np.ndarray, x: int, y: int, *, platform: str = "basalt") -> tuple[int, int, int]:
    return display_px(frame, x, y, platform=platform)


class CompositeUIServicesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        proc = subprocess.run(
            ["make", "-C", str(REPO_ROOT), f"PYTHON={sys.executable}", "runner"],
            capture_output=True,
            text=True,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"make runner failed:\n{proc.stdout}\n{proc.stderr}")

    def test_battery_vibes_and_i18n_services(self) -> None:
        c_src = r"""
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

typedef struct {
    uint8_t charge_percent;
    bool is_charging;
    bool is_plugged;
} BatteryChargeState;

typedef void (*BatteryStateHandler)(BatteryChargeState charge);

typedef struct {
    const uint32_t *durations;
    uint32_t num_segments;
} VibePattern;

extern BatteryChargeState battery_state_service_peek(void);
extern void battery_state_service_subscribe(BatteryStateHandler handler);
extern void battery_state_service_unsubscribe(void);
extern void vibes_cancel(void);
extern void vibes_short_pulse(void);
extern void vibes_long_pulse(void);
extern void vibes_double_pulse(void);
extern void vibes_enqueue_custom_pattern(VibePattern pattern);
extern const char *i18n_get_system_locale(void);

static void on_battery(BatteryChargeState charge) {
    (void)charge;
}

int main(void) {
    BatteryChargeState st = battery_state_service_peek();
    if (st.charge_percent != 100u || st.is_charging || st.is_plugged) {
        return 1;
    }
    battery_state_service_subscribe(on_battery);
    battery_state_service_unsubscribe();

    vibes_short_pulse();
    vibes_long_pulse();
    vibes_double_pulse();
    vibes_cancel();
    static const uint32_t segs[2] = {100u, 200u};
    VibePattern pat = {.durations = segs, .num_segments = 2u};
    vibes_enqueue_custom_pattern(pat);

    const char *loc = i18n_get_system_locale();
    if (loc == NULL) {
        return 2;
    }
    if (loc[0] != 'e' || loc[1] != 'n' || loc[2] != '_' ||
        loc[3] != 'U' || loc[4] != 'S' || loc[5] != '\0') {
        return 3;
    }
    return 0;
}
"""
        _, stderr, rc = _run_app(c_src, app_name="ServicesTest", max_frames=None)
        self.assertEqual(rc, 0, stderr)
        self.assertIn("App exited cleanly (rc=0,", stderr)
        self.assertNotIn("(stub)", stderr)

    def test_status_bar_layer_renders_16px_clock_colors_and_dotted_separator(self) -> None:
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
typedef struct StatusBarLayer StatusBarLayer;
typedef struct GBitmap GBitmap;
typedef void (*WindowHandler)(Window *);
typedef struct { WindowHandler load, appear, disappear, unload; } WindowHandlers;

extern Window *window_create(void);
extern void window_destroy(Window *);
extern Layer *window_get_root_layer(const Window *);
extern void window_set_background_color(Window *, GColor8);
extern void window_set_window_handlers(Window *, WindowHandlers);
extern void window_set_status_bar_icon(Window *, const GBitmap *);
extern void window_stack_push(Window *, bool);
extern void layer_add_child(Layer *, Layer *);
extern GRect layer_get_frame(const Layer *);
extern void app_event_loop(void);

extern StatusBarLayer *status_bar_layer_create(void);
extern void status_bar_layer_destroy(StatusBarLayer *);
extern Layer *status_bar_layer_get_layer(StatusBarLayer *);
extern GColor8 status_bar_layer_get_background_color(const StatusBarLayer *);
extern GColor8 status_bar_layer_get_foreground_color(const StatusBarLayer *);
extern void status_bar_layer_set_colors(StatusBarLayer *, GColor8 bg, GColor8 fg);
extern void status_bar_layer_set_separator_mode(StatusBarLayer *, uint8_t mode);

static StatusBarLayer *s_sb;
static int s_rc = 0;

static void on_load(Window *w) {
    s_sb = status_bar_layer_create();
    if (s_sb == NULL) { s_rc = 1; return; }
    if (status_bar_layer_get_background_color(s_sb).argb != 0xFFu ||
        status_bar_layer_get_foreground_color(s_sb).argb != 0xC0u) {
        s_rc = 2;
        return;
    }
    GRect fr = layer_get_frame(status_bar_layer_get_layer(s_sb));
    if (fr.origin.x != 0 || fr.origin.y != 0 || fr.size.w != 144 || fr.size.h != 16) {
        s_rc = 3;
        return;
    }
    status_bar_layer_set_colors(s_sb, (GColor8){0xF0u}, (GColor8){0xFFu});
    if (status_bar_layer_get_background_color(s_sb).argb != 0xF0u ||
        status_bar_layer_get_foreground_color(s_sb).argb != 0xFFu) {
        s_rc = 4;
        return;
    }
    status_bar_layer_set_separator_mode(s_sb, 1u);
    window_set_status_bar_icon(w, NULL);
    layer_add_child(window_get_root_layer(w), status_bar_layer_get_layer(s_sb));
}

int main(void) {
    Window *w = window_create();
    window_set_background_color(w, (GColor8){0xC3u});
    window_set_window_handlers(w, (WindowHandlers){.load = on_load});
    window_stack_push(w, false);
    app_event_loop();
    status_bar_layer_destroy(s_sb);
    window_destroy(w);
    return s_rc;
}
"""
        frames, stderr, rc = _run_app(c_src, app_name="StatusBarTest", platform="basalt", max_frames=1)
        self.assertEqual(rc, 0, stderr)
        self.assertIn("App exited cleanly (rc=0,", stderr)
        self.assertNotIn("(stub)", stderr)
        self.assertEqual(len(frames), 1)
        f = frames[0]
        # Top-left inside 16px status bar is Red bg
        self.assertEqual(_px(f, 4, 4), (255, 0, 0))
        # Below 16px status bar is Blue window bg
        self.assertEqual(_px(f, 4, 20), (0, 0, 255))
        # Centered clock text ("14:30") has White pixels in middle band
        white_pixels = sum(
            1 for y in range(2, 14) for x in range(44, 100) if _px(f, x, y) == (255, 255, 255)
        )
        self.assertGreater(white_pixels, 20, "Expected rendered clock glyphs in StatusBarLayer")
        # Dotted separator at y=15: alternating white and red
        self.assertEqual(_px(f, 0, 15), (255, 255, 255))
        self.assertEqual(_px(f, 1, 15), (255, 0, 0))
        self.assertEqual(_px(f, 2, 15), (255, 255, 255))
        self.assertEqual(_px(f, 3, 15), (255, 0, 0))

    def test_action_bar_layer_renders_30px_icon_rail_and_dispatches_clicks(self) -> None:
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
typedef struct ActionBarLayer ActionBarLayer;
typedef struct GBitmap GBitmap;
typedef void *ClickRecognizerRef;
typedef void (*ClickHandler)(ClickRecognizerRef, void *);
typedef void (*ClickConfigProvider)(void *);
typedef void (*WindowHandler)(Window *);
typedef struct { WindowHandler load, appear, disappear, unload; } WindowHandlers;

extern Window *window_create(void);
extern void window_destroy(Window *);
extern void window_set_background_color(Window *, GColor8);
extern void window_set_window_handlers(Window *, WindowHandlers);
extern void window_stack_push(Window *, bool);
extern Window *window_stack_pop(bool);
extern void window_single_click_subscribe(uint8_t button_id, ClickHandler handler);
extern GRect layer_get_frame(const Layer *);
extern GBitmap *gbitmap_create_blank(GSize size, uint8_t format);
extern uint8_t *gbitmap_get_data(const GBitmap *);
extern void gbitmap_destroy(GBitmap *);
extern void app_event_loop(void);

extern ActionBarLayer *action_bar_layer_create(void);
extern void action_bar_layer_destroy(ActionBarLayer *);
extern Layer *action_bar_layer_get_layer(ActionBarLayer *);
extern void action_bar_layer_set_context(ActionBarLayer *, void *);
extern void action_bar_layer_set_click_config_provider(ActionBarLayer *, ClickConfigProvider);
extern void action_bar_layer_set_icon(ActionBarLayer *, uint8_t btn, const GBitmap *);
extern void action_bar_layer_set_icon_animated(ActionBarLayer *, uint8_t btn, const GBitmap *, bool);
extern void action_bar_layer_clear_icon(ActionBarLayer *, uint8_t btn);
extern void action_bar_layer_add_to_window(ActionBarLayer *, Window *);
extern void action_bar_layer_remove_from_window(ActionBarLayer *);
extern void action_bar_layer_set_background_color(ActionBarLayer *, GColor8);
extern void action_bar_layer_set_icon_press_animation(ActionBarLayer *, uint8_t btn, uint8_t anim);

static ActionBarLayer *s_ab;
static GBitmap *s_bmp_up;
static GBitmap *s_bmp_sel;
static GBitmap *s_bmp_dn;
static int s_ctx_sentinel = 12345;
static uint32_t s_click_mask = 0u;
static int s_rc = 0;

static GBitmap *make_solid_icon(uint8_t argb) {
    GBitmap *b = gbitmap_create_blank((GSize){8, 8}, 1u /* GBitmapFormat8Bit */);
    uint8_t *d = gbitmap_get_data(b);
    for (int i = 0; i < 64; ++i) d[i] = argb;
    return b;
}

static void on_up(ClickRecognizerRef r, void *ctx) {
    (void)r;
    if (ctx != &s_ctx_sentinel) { s_rc = 11; }
    s_click_mask |= 1u;
}
static void on_sel(ClickRecognizerRef r, void *ctx) {
    (void)r;
    if (ctx != &s_ctx_sentinel) { s_rc = 12; }
    s_click_mask |= 2u;
}
static void on_dn(ClickRecognizerRef r, void *ctx) {
    (void)r;
    if (ctx != &s_ctx_sentinel) { s_rc = 13; }
    s_click_mask |= 4u;
    action_bar_layer_clear_icon(s_ab, 1u);
    window_stack_pop(false);
}

static void click_cfg(void *ctx) {
    if (ctx != &s_ctx_sentinel) { s_rc = 10; }
    window_single_click_subscribe(1u, on_up);
    window_single_click_subscribe(2u, on_sel);
    window_single_click_subscribe(3u, on_dn);
}

static void on_load(Window *w) {
    s_bmp_up = make_solid_icon(0xF0u);   /* Red */
    s_bmp_sel = make_solid_icon(0xCCu);  /* Green */
    s_bmp_dn = make_solid_icon(0xC3u);   /* Blue */

    s_ab = action_bar_layer_create();
    action_bar_layer_set_background_color(s_ab, (GColor8){0xFCu}); /* Yellow */
    action_bar_layer_add_to_window(s_ab, w);
    action_bar_layer_set_context(s_ab, &s_ctx_sentinel);
    action_bar_layer_set_click_config_provider(s_ab, click_cfg);
    action_bar_layer_set_icon(s_ab, 1u, s_bmp_up);
    action_bar_layer_set_icon_animated(s_ab, 2u, s_bmp_sel, true);
    action_bar_layer_set_icon(s_ab, 3u, s_bmp_dn);
    action_bar_layer_set_icon_press_animation(s_ab, 2u, 1u);

    GRect fr = layer_get_frame(action_bar_layer_get_layer(s_ab));
    if (fr.origin.x != 114 || fr.origin.y != 0 || fr.size.w != 30 || fr.size.h != 168) {
        s_rc = 2;
    }
}

int main(void) {
    Window *w = window_create();
    window_set_background_color(w, (GColor8){0xC0u});
    window_set_window_handlers(w, (WindowHandlers){.load = on_load});
    window_stack_push(w, false);
    app_event_loop();

    action_bar_layer_remove_from_window(s_ab);
    action_bar_layer_destroy(s_ab);
    gbitmap_destroy(s_bmp_up);
    gbitmap_destroy(s_bmp_sel);
    gbitmap_destroy(s_bmp_dn);
    window_destroy(w);
    if (s_rc != 0) return s_rc;
    return (s_click_mask == 7u) ? 0 : 20;
}
"""
        frames, stderr, rc = _run_app(
            c_src,
            app_name="ActionBarTest",
            platform="basalt",
            max_frames=None,
            inputs_per_frame={0: [b"U\n", b"S\n", b"D\n", b"Q\n"]},
        )
        self.assertEqual(rc, 0, stderr)
        self.assertIn("App exited cleanly (rc=0,", stderr)
        self.assertNotIn("(stub)", stderr)
        self.assertGreaterEqual(len(frames), 1)
        f = frames[0]
        # Left window body is Black
        self.assertEqual(_px(f, 10, 84), (0, 0, 0))
        # Right 30px rail background is Yellow (top corner inside rail, outside icon)
        self.assertEqual(_px(f, 115, 2), (255, 255, 0))
        # 3 icon slots centered at x=129, y=28 (UP=Red), y=84 (SELECT=Green), y=140 (DOWN=Blue)
        self.assertEqual(_px(f, 129, 28), (255, 0, 0))
        self.assertEqual(_px(f, 129, 84), (0, 255, 0))
        self.assertEqual(_px(f, 129, 140), (0, 0, 255))

    def test_rot_bitmap_layer_and_graphics_draw_rotated_bitmap(self) -> None:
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
typedef struct RotBitmapLayer RotBitmapLayer;
typedef struct GContext GContext;
typedef struct GBitmap GBitmap;
typedef void (*WindowHandler)(Window *);
typedef void (*LayerUpdateProc)(Layer *, GContext *);
typedef struct { WindowHandler load, appear, disappear, unload; } WindowHandlers;

extern Window *window_create(void);
extern void window_destroy(Window *);
extern Layer *window_get_root_layer(const Window *);
extern void window_set_background_color(Window *, GColor8);
extern void window_set_window_handlers(Window *, WindowHandlers);
extern void window_stack_push(Window *, bool);
extern void layer_add_child(Layer *, Layer *);
extern GRect layer_get_frame(const Layer *);
extern void layer_set_frame(Layer *, GRect);
extern void layer_set_update_proc(Layer *, LayerUpdateProc);
extern void graphics_context_set_compositing_mode(GContext *, uint8_t);
extern void graphics_draw_rotated_bitmap(GContext *, GBitmap *, GPoint src_ic, int rotation, GPoint dest_ic);
extern GBitmap *gbitmap_create_blank(GSize size, uint8_t format);
extern GBitmap *gbitmap_create_blank_with_palette(GSize size, uint8_t format, GColor8 *palette, bool free_on_destroy);
extern uint8_t *gbitmap_get_data(const GBitmap *);
extern uint16_t gbitmap_get_bytes_per_row(const GBitmap *);
extern void gbitmap_destroy(GBitmap *);
extern void app_event_loop(void);

extern RotBitmapLayer *rot_bitmap_layer_create(GBitmap *);
extern void rot_bitmap_layer_destroy(RotBitmapLayer *);
extern Layer *rot_bitmap_layer_get_layer(const RotBitmapLayer *);
extern void rot_bitmap_layer_set_corner_clip_color(RotBitmapLayer *, GColor8);
extern void rot_bitmap_layer_set_angle(RotBitmapLayer *, int32_t);
extern void rot_bitmap_layer_increment_angle(RotBitmapLayer *, int32_t);
extern void rot_bitmap_set_src_ic(RotBitmapLayer *, GPoint);
extern void rot_bitmap_set_compositing_mode(RotBitmapLayer *, uint8_t);

static GBitmap *s_bar8;
static GBitmap *s_bar1;
static GBitmap *s_pal2;
static GBitmap *s_hand8;
static RotBitmapLayer *s_rot;
static GColor8 s_palette[4] = {{0x00u}, {0xF3u}, {0xFCu}, {0xFFu}};
static int s_rc = 0;

static void root_draw(Layer *layer, GContext *ctx) {
    (void)layer;
    /* 1) 8-bit 20x6 bar rotated 90 deg CW around (10,3) at dest_ic (40,40) */
    graphics_context_set_compositing_mode(ctx, 5u /* GCompOpSet */);
    graphics_draw_rotated_bitmap(ctx, s_bar8, (GPoint){10, 3}, 0x4000, (GPoint){40, 40});

    /* 2) 1-bit 10x4 bar rotated 90 deg CW around (5,2) at dest_ic (100,40) with GCompOpOr */
    graphics_context_set_compositing_mode(ctx, 2u /* GCompOpOr */);
    graphics_draw_rotated_bitmap(ctx, s_bar1, (GPoint){5, 2}, 0x4000, (GPoint){100, 40});

    /* 3) 2-bit palette 8x8 (top-left 4x4 Magenta, rest Clear) rotated 180 deg around (4,4) at (40,120) */
    graphics_context_set_compositing_mode(ctx, 5u /* GCompOpSet */);
    graphics_draw_rotated_bitmap(ctx, s_pal2, (GPoint){4, 4}, 0x8000, (GPoint){40, 120});
}

static void on_load(Window *w) {
    Layer *root = window_get_root_layer(w);
    layer_set_update_proc(root, root_draw);

    /* 8-bit 20x6 bar: x<10 Red (0xF0), x>=10 Green (0xCC) */
    s_bar8 = gbitmap_create_blank((GSize){20, 6}, 1u /* 8Bit */);
    uint8_t *d8 = gbitmap_get_data(s_bar8);
    uint16_t stride8 = gbitmap_get_bytes_per_row(s_bar8);
    for (int y = 0; y < 6; ++y) {
        for (int x = 0; x < 20; ++x) {
            d8[y * stride8 + x] = (x < 10) ? 0xF0u : 0xCCu;
        }
    }

    /* 1-bit 10x4 bar: all bits 1 for x in [2..7], 0 elsewhere */
    s_bar1 = gbitmap_create_blank((GSize){10, 4}, 0u /* 1Bit */);
    uint8_t *d1 = gbitmap_get_data(s_bar1);
    uint16_t stride1 = gbitmap_get_bytes_per_row(s_bar1);
    for (int y = 0; y < 4; ++y) {
        for (int x = 2; x <= 7; ++x) {
            d1[y * stride1 + (x >> 3)] |= (uint8_t)(1u << (x & 7));
        }
    }

    /* 2-bit palette 8x8: top-left 4x4 = index 1 (Magenta), rest = index 0 (Clear) */
    s_pal2 = gbitmap_create_blank_with_palette((GSize){8, 8}, 3u /* 2BitPalette */, s_palette, false);
    uint8_t *dp = gbitmap_get_data(s_pal2);
    uint16_t stridep = gbitmap_get_bytes_per_row(s_pal2);
    for (int y = 0; y < 4; ++y) {
        for (int x = 0; x < 4; ++x) {
            uint8_t shift = (uint8_t)(6 - 2 * (x & 3));
            dp[y * stridep + (x >> 2)] |= (uint8_t)(1u << shift);
        }
    }

    /* 8-bit 16x4 hand for RotBitmapLayer: x<4 Green, x>=4 Red */
    s_hand8 = gbitmap_create_blank((GSize){16, 4}, 1u /* 8Bit */);
    uint8_t *dh = gbitmap_get_data(s_hand8);
    uint16_t strideh = gbitmap_get_bytes_per_row(s_hand8);
    for (int y = 0; y < 4; ++y) {
        for (int x = 0; x < 16; ++x) {
            dh[y * strideh + x] = (x < 4) ? 0xCCu : 0xF0u;
        }
    }

    s_rot = rot_bitmap_layer_create(s_hand8);
    if (s_rot == NULL) { s_rc = 1; return; }
    GRect fr0 = layer_get_frame(rot_bitmap_layer_get_layer(s_rot));
    if (fr0.size.w < 16 || fr0.size.h < 16) { s_rc = 2; return; }

    /* Off-center pivot (2,2) -> max radius ~14 -> size must grow to >= 29 */
    rot_bitmap_set_src_ic(s_rot, (GPoint){2, 2});
    GRect fr1 = layer_get_frame(rot_bitmap_layer_get_layer(s_rot));
    if (fr1.size.w < 29 || fr1.size.h < 29) { s_rc = 3; return; }

    /* Center the RotBitmapLayer at (100, 110) */
    fr1.origin.x = (int16_t)(100 - fr1.size.w / 2);
    fr1.origin.y = (int16_t)(110 - fr1.size.h / 2);
    layer_set_frame(rot_bitmap_layer_get_layer(s_rot), fr1);

    rot_bitmap_layer_set_corner_clip_color(s_rot, (GColor8){0xCFu}); /* Cyan */
    rot_bitmap_set_compositing_mode(s_rot, 5u /* GCompOpSet */);
    rot_bitmap_layer_set_angle(s_rot, 0x2000);
    rot_bitmap_layer_increment_angle(s_rot, 0x2000); /* 90 deg CW total */
    layer_add_child(root, rot_bitmap_layer_get_layer(s_rot));
}

int main(void) {
    Window *w = window_create();
    window_set_background_color(w, (GColor8){0xC3u}); /* Blue */
    window_set_window_handlers(w, (WindowHandlers){.load = on_load});
    window_stack_push(w, false);
    app_event_loop();

    rot_bitmap_layer_destroy(s_rot);
    gbitmap_destroy(s_bar8);
    gbitmap_destroy(s_bar1);
    gbitmap_destroy(s_pal2);
    gbitmap_destroy(s_hand8);
    window_destroy(w);
    return s_rc;
}
"""
        frames, stderr, rc = _run_app(c_src, app_name="RotBitmapTest", platform="basalt", max_frames=1)
        self.assertEqual(rc, 0, stderr)
        self.assertIn("App exited cleanly (rc=0,", stderr)
        self.assertNotIn("(stub)", stderr)
        self.assertEqual(len(frames), 1)
        f = frames[0]
        # 1) 8-bit bar rotated 90 deg CW: left (Red) -> up (40,34), right (Green) -> down (40,46)
        self.assertEqual(_px(f, 40, 34), (255, 0, 0))
        self.assertEqual(_px(f, 40, 46), (0, 255, 0))
        self.assertEqual(_px(f, 30, 40), (0, 0, 255))  # untouched Blue bg
        # 2) 1-bit bar rotated 90 deg CW with GCompOpOr: center (100,40) is White, outside bits stay Blue
        self.assertEqual(_px(f, 100, 40), (255, 255, 255))
        self.assertEqual(_px(f, 100, 36), (0, 0, 255))  # x=1 bit was 0 -> transparent Blue
        # 3) 2-bit palette rotated 180 deg around (4,4): top-left Magenta moves to bottom-right (42,122); top-left (38,118) is Clear -> Blue
        self.assertEqual(_px(f, 42, 122), (255, 0, 255))
        self.assertEqual(_px(f, 38, 118), (0, 0, 255))
        # 4) RotBitmapLayer centered at (100,110), 90 deg CW: tip (dx_src=+12) -> down (100,122) Red; corner inside frame -> Cyan
        self.assertEqual(_px(f, 100, 122), (255, 0, 0))
        self.assertEqual(_px(f, 88, 98), (0, 255, 255))

    def test_menu_layer_multisection_colors_highlight_and_navigation(self) -> None:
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
typedef struct ScrollLayer ScrollLayer;
typedef struct MenuLayer MenuLayer;
typedef struct GContext GContext;
typedef struct GBitmap GBitmap;
typedef void (*WindowHandler)(Window *);
typedef struct { WindowHandler load, appear, disappear, unload; } WindowHandlers;

typedef struct { uint16_t section; uint16_t row; } MenuIndex;

typedef struct {
    uint16_t (*get_num_sections)(MenuLayer *, void *);
    uint16_t (*get_num_rows)(MenuLayer *, uint16_t, void *);
    int16_t  (*get_cell_height)(MenuLayer *, MenuIndex *, void *);
    int16_t  (*get_header_height)(MenuLayer *, uint16_t, void *);
    void     (*draw_row)(GContext *, const Layer *, MenuIndex *, void *);
    void     (*draw_header)(GContext *, const Layer *, uint16_t, void *);
    void     (*select_click)(MenuLayer *, MenuIndex *, void *);
    void     (*select_long_click)(MenuLayer *, MenuIndex *, void *);
    void     (*selection_changed)(MenuLayer *, MenuIndex, MenuIndex, void *);
    int16_t  (*get_separator_height)(MenuLayer *, MenuIndex *, void *);
    void     (*draw_separator)(GContext *, const Layer *, MenuIndex *, void *);
    void     (*selection_will_change)(MenuLayer *, MenuIndex *, MenuIndex, void *);
    void     (*draw_background)(GContext *, const Layer *, bool, void *);
} MenuLayerCallbacks;

extern Window *window_create(void);
extern void window_destroy(Window *);
extern Layer *window_get_root_layer(const Window *);
extern void window_set_window_handlers(Window *, WindowHandlers);
extern void window_stack_push(Window *, bool);
extern Window *window_stack_pop(bool);
extern void layer_add_child(Layer *, Layer *);
extern GRect layer_get_bounds(const Layer *);
extern Layer *scroll_layer_get_layer(ScrollLayer *);
extern GPoint scroll_layer_get_content_offset(ScrollLayer *);
extern void graphics_context_set_fill_color(GContext *, GColor8);
extern void graphics_fill_rect(GContext *, GRect, uint16_t, uint8_t);
extern void app_event_loop(void);

extern MenuLayer *menu_layer_create(GRect frame);
extern void menu_layer_destroy(MenuLayer *);
extern Layer *menu_layer_get_layer(const MenuLayer *);
extern ScrollLayer *menu_layer_get_scroll_layer(const MenuLayer *);
extern void menu_layer_set_callbacks(MenuLayer *, void *, MenuLayerCallbacks);
extern void menu_layer_set_click_config_onto_window(MenuLayer *, Window *);
extern void menu_layer_set_selected_next(MenuLayer *, bool up, uint8_t align, bool animated);
extern void menu_layer_set_selected_index(MenuLayer *, MenuIndex idx, uint8_t align, bool animated);
extern MenuIndex menu_layer_get_selected_index(const MenuLayer *);
extern bool menu_layer_is_index_selected(const MenuLayer *, MenuIndex *);
extern void menu_layer_reload_data(MenuLayer *);
extern void menu_layer_set_normal_colors(MenuLayer *, GColor8 bg, GColor8 fg);
extern void menu_layer_set_highlight_colors(MenuLayer *, GColor8 bg, GColor8 fg);
extern void menu_layer_pad_bottom_enable(MenuLayer *, bool enable);
extern int16_t menu_index_compare(const MenuIndex *, const MenuIndex *);
extern bool menu_cell_layer_is_highlighted(const Layer *);
extern void menu_cell_basic_draw(GContext *, const Layer *, const char *, const char *, GBitmap *);
extern void menu_cell_title_draw(GContext *, const Layer *, const char *);
extern void menu_cell_basic_header_draw(GContext *, const Layer *, const char *);

static MenuLayer *s_menu;
static int s_rc = 0;
static int s_will_change_cnt = 0;
static int s_changed_cnt = 0;
static int s_select_cnt = 0;
static int s_long_select_cnt = 0;
static int16_t s_off_after_first_down = 999;
static int16_t s_off_at_sec1_row1 = 999;

static uint16_t cb_num_sections(MenuLayer *ml, void *ctx) { (void)ml; (void)ctx; return 2u; }
static uint16_t cb_num_rows(MenuLayer *ml, uint16_t sec, void *ctx) { (void)ml; (void)sec; (void)ctx; return 3u; }
static int16_t cb_cell_height(MenuLayer *ml, MenuIndex *idx, void *ctx) { (void)ml; (void)idx; (void)ctx; return 40; }
static int16_t cb_header_height(MenuLayer *ml, uint16_t sec, void *ctx) { (void)ml; (void)sec; (void)ctx; return 16; }
static int16_t cb_sep_height(MenuLayer *ml, MenuIndex *idx, void *ctx) { (void)ml; (void)idx; (void)ctx; return 2; }

static void cb_draw_header(GContext *ctx, const Layer *cell, uint16_t sec, void *cb_ctx) {
    (void)cb_ctx;
    menu_cell_basic_header_draw(ctx, cell, sec == 0u ? "SEC A" : "SEC B");
}

static void cb_draw_row(GContext *ctx, const Layer *cell, MenuIndex *idx, void *cb_ctx) {
    (void)cb_ctx;
    bool sel = menu_layer_is_index_selected(s_menu, idx);
    bool hl = menu_cell_layer_is_highlighted(cell);
    if (sel != hl) {
        s_rc = 31;
    }
    if (idx->section == 0u) {
        menu_cell_basic_draw(ctx, cell, "ROW", "SUB", NULL);
    } else {
        menu_cell_title_draw(ctx, cell, "TITLE");
    }
}

static void cb_draw_sep(GContext *ctx, const Layer *cell, MenuIndex *idx, void *cb_ctx) {
    (void)idx; (void)cb_ctx;
    graphics_context_set_fill_color(ctx, (GColor8){0xC3u}); /* Blue */
    graphics_fill_rect(ctx, layer_get_bounds(cell), 0, 0);
}

static void cb_will_change(MenuLayer *ml, MenuIndex *new_idx, MenuIndex old_idx, void *ctx) {
    (void)ml; (void)new_idx; (void)old_idx; (void)ctx;
    s_will_change_cnt++;
}

static void cb_changed(MenuLayer *ml, MenuIndex new_idx, MenuIndex old_idx, void *ctx) {
    (void)old_idx; (void)ctx;
    s_changed_cnt++;
    int16_t oy = scroll_layer_get_content_offset(menu_layer_get_scroll_layer(ml)).y;
    if (new_idx.section == 0u && new_idx.row == 1u) {
        s_off_after_first_down = oy;
    }
    if (new_idx.section == 1u && new_idx.row == 1u) {
        s_off_at_sec1_row1 = oy;
    }
}

static void cb_select(MenuLayer *ml, MenuIndex *idx, void *ctx) {
    (void)ml; (void)ctx;
    if (idx->section != 1u || idx->row != 1u) {
        s_rc = 32;
    }
    s_select_cnt++;
}

static void cb_long_select(MenuLayer *ml, MenuIndex *idx, void *ctx) {
    (void)ml; (void)ctx;
    if (idx->section != 1u || idx->row != 1u) {
        s_rc = 33;
    }
    s_long_select_cnt++;
    window_stack_pop(false);
}

static void on_load(Window *w) {
    Layer *root = window_get_root_layer(w);
    GRect bounds = layer_get_bounds(root);
    s_menu = menu_layer_create(bounds);
    if (s_menu == NULL) { s_rc = 1; return; }
    ScrollLayer *sl = menu_layer_get_scroll_layer(s_menu);
    if (sl == NULL || scroll_layer_get_layer(sl) != menu_layer_get_layer(s_menu)) {
        s_rc = 2;
        return;
    }

    MenuIndex a = {0u, 1u}, b = {1u, 0u}, c = {0u, 1u};
    if (menu_index_compare(&a, &b) >= 0 || menu_index_compare(&b, &a) <= 0 || menu_index_compare(&a, &c) != 0) {
        s_rc = 3;
        return;
    }

    menu_layer_set_normal_colors(s_menu, (GColor8){0xFFu}, (GColor8){0xC0u});
    menu_layer_set_highlight_colors(s_menu, (GColor8){0xF0u}, (GColor8){0xFCu});
    menu_layer_pad_bottom_enable(s_menu, true);
    menu_layer_set_callbacks(s_menu, NULL, (MenuLayerCallbacks){
        .get_num_sections = cb_num_sections,
        .get_num_rows = cb_num_rows,
        .get_cell_height = cb_cell_height,
        .get_header_height = cb_header_height,
        .draw_row = cb_draw_row,
        .draw_header = cb_draw_header,
        .select_click = cb_select,
        .select_long_click = cb_long_select,
        .selection_changed = cb_changed,
        .get_separator_height = cb_sep_height,
        .draw_separator = cb_draw_sep,
        .selection_will_change = cb_will_change,
    });
    menu_layer_set_click_config_onto_window(s_menu, w);
    menu_layer_reload_data(s_menu);
    layer_add_child(root, menu_layer_get_layer(s_menu));
}

int main(void) {
    Window *w = window_create();
    window_set_window_handlers(w, (WindowHandlers){.load = on_load});
    window_stack_push(w, false);
    app_event_loop();

    MenuIndex cur = menu_layer_get_selected_index(s_menu);
    menu_layer_destroy(s_menu);
    window_destroy(w);
    if (s_rc != 0) return s_rc;
    if (cur.section != 1u || cur.row != 1u) return 40;
    if (s_will_change_cnt != 4 || s_changed_cnt != 4) return 41;
    if (s_select_cnt != 1 || s_long_select_cnt != 1) return 42;
    /* Edge-scrolling: row (0,1) fits in 168px viewport so offset stays 0; row (1,1) is past bottom so offset < 0 */
    if (s_off_after_first_down != 0) return 43;
    if (s_off_at_sec1_row1 >= 0) return 44;
    return 0;
}
"""
        frames, stderr, rc = _run_app(
            c_src,
            app_name="MenuLayerTest",
            platform="basalt",
            max_frames=None,
            inputs_per_frame={0: [b"D\n", b"D\n", b"D\n", b"D\n", b"S\n", b"s\n", b"Q\n"]},
        )
        self.assertEqual(rc, 0, stderr)
        self.assertIn("App exited cleanly (rc=0,", stderr)
        self.assertNotIn("(stub)", stderr)
        self.assertGreaterEqual(len(frames), 1)
        f0 = frames[0]
        # Header (y=0..15): White bg with Black text
        self.assertEqual(_px(f0, 140, 2), (255, 255, 255))
        # Row (0,0) selected (y=16..55): Red highlight bg + Yellow foreground glyphs
        self.assertEqual(_px(f0, 140, 20), (255, 0, 0))
        yellow_px = sum(
            1 for y in range(16, 56) for x in range(4, 120) if _px(f0, x, y) == (255, 255, 0)
        )
        self.assertGreater(yellow_px, 20, "Expected Yellow highlighted text on selected row 0")
        # Separator at y=56..57: Blue
        self.assertEqual(_px(f0, 72, 56), (0, 0, 255))
        # Row (0,1) unselected (y=58..97): White normal bg + Black foreground glyphs
        self.assertEqual(_px(f0, 140, 62), (255, 255, 255))
        black_px = sum(
            1 for y in range(58, 98) for x in range(4, 120) if _px(f0, x, y) == (0, 0, 0)
        )
        self.assertGreater(black_px, 20, "Expected Black normal text on unselected row 1")

    def test_menu_layer_center_focused_scrolling(self) -> None:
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
typedef struct ScrollLayer ScrollLayer;
typedef struct MenuLayer MenuLayer;
typedef struct GContext GContext;
typedef struct GBitmap GBitmap;
typedef void (*WindowHandler)(Window *);
typedef struct { WindowHandler load, appear, disappear, unload; } WindowHandlers;
typedef struct { uint16_t section; uint16_t row; } MenuIndex;

typedef struct {
    uint16_t (*get_num_sections)(MenuLayer *, void *);
    uint16_t (*get_num_rows)(MenuLayer *, uint16_t, void *);
    int16_t  (*get_cell_height)(MenuLayer *, MenuIndex *, void *);
    int16_t  (*get_header_height)(MenuLayer *, uint16_t, void *);
    void     (*draw_row)(GContext *, const Layer *, MenuIndex *, void *);
    void     (*draw_header)(GContext *, const Layer *, uint16_t, void *);
    void     (*select_click)(MenuLayer *, MenuIndex *, void *);
    void     (*select_long_click)(MenuLayer *, MenuIndex *, void *);
    void     (*selection_changed)(MenuLayer *, MenuIndex, MenuIndex, void *);
    int16_t  (*get_separator_height)(MenuLayer *, MenuIndex *, void *);
    void     (*draw_separator)(GContext *, const Layer *, MenuIndex *, void *);
    void     (*selection_will_change)(MenuLayer *, MenuIndex *, MenuIndex, void *);
    void     (*draw_background)(GContext *, const Layer *, bool, void *);
} MenuLayerCallbacks;

extern Window *window_create(void);
extern void window_destroy(Window *);
extern Layer *window_get_root_layer(const Window *);
extern void window_set_window_handlers(Window *, WindowHandlers);
extern void window_stack_push(Window *, bool);
extern Window *window_stack_pop(bool);
extern void layer_add_child(Layer *, Layer *);
extern GRect layer_get_bounds(const Layer *);
extern GPoint scroll_layer_get_content_offset(ScrollLayer *);
extern void app_event_loop(void);

extern MenuLayer *menu_layer_create(GRect frame);
extern void menu_layer_destroy(MenuLayer *);
extern Layer *menu_layer_get_layer(const MenuLayer *);
extern ScrollLayer *menu_layer_get_scroll_layer(const MenuLayer *);
extern void menu_layer_set_callbacks(MenuLayer *, void *, MenuLayerCallbacks);
extern void menu_layer_set_click_config_onto_window(MenuLayer *, Window *);
extern void menu_layer_set_selected_index(MenuLayer *, MenuIndex idx, uint8_t align, bool animated);
extern void menu_layer_set_normal_colors(MenuLayer *, GColor8 bg, GColor8 fg);
extern void menu_layer_set_highlight_colors(MenuLayer *, GColor8 bg, GColor8 fg);
extern bool menu_layer_get_center_focused(MenuLayer *);
extern void menu_layer_set_center_focused(MenuLayer *, bool center_focused);
extern void menu_layer_reload_data(MenuLayer *);
extern void menu_cell_title_draw(GContext *, const Layer *, const char *);

static MenuLayer *s_menu;
static int s_rc = 0;
static int16_t s_off0 = 0;
static int16_t s_off4 = 0;

static uint16_t cb_num_rows(MenuLayer *ml, uint16_t sec, void *ctx) { (void)ml; (void)sec; (void)ctx; return 6u; }
static void cb_draw_row(GContext *ctx, const Layer *cell, MenuIndex *idx, void *ctx2) {
    (void)idx; (void)ctx2;
    menu_cell_title_draw(ctx, cell, "");
}
static void cb_select(MenuLayer *ml, MenuIndex *idx, void *ctx) {
    (void)idx; (void)ctx;
    s_off4 = scroll_layer_get_content_offset(menu_layer_get_scroll_layer(ml)).y;
    window_stack_pop(false);
}

static void on_load(Window *w) {
    Layer *root = window_get_root_layer(w);
    s_menu = menu_layer_create(layer_get_bounds(root));
    if (menu_layer_get_center_focused(s_menu)) { s_rc = 1; return; }
    menu_layer_set_center_focused(s_menu, true);
    if (!menu_layer_get_center_focused(s_menu)) { s_rc = 2; return; }
    menu_layer_set_normal_colors(s_menu, (GColor8){0xC0u}, (GColor8){0xFFu});
    menu_layer_set_highlight_colors(s_menu, (GColor8){0xCCu}, (GColor8){0xC0u});
    menu_layer_set_callbacks(s_menu, NULL, (MenuLayerCallbacks){
        .get_num_rows = cb_num_rows,
        .draw_row = cb_draw_row,
        .select_click = cb_select,
    });
    menu_layer_set_click_config_onto_window(s_menu, w);
    menu_layer_reload_data(s_menu);
    s_off0 = scroll_layer_get_content_offset(menu_layer_get_scroll_layer(s_menu)).y;
    layer_add_child(root, menu_layer_get_layer(s_menu));
}

int main(void) {
    Window *w = window_create();
    window_set_window_handlers(w, (WindowHandlers){.load = on_load});
    window_stack_push(w, false);
    app_event_loop();
    menu_layer_destroy(s_menu);
    window_destroy(w);
    if (s_rc != 0) return s_rc;
    /* Moving down 4 rows of 44px in center_focused mode must decrease scroll offset by 4*44 = 176 */
    if (s_off4 != s_off0 - 176) return 10;
    return 0;
}
"""
        frames, stderr, rc = _run_app(
            c_src,
            app_name="CenterFocusedMenuTest",
            platform="chalk",
            max_frames=None,
            inputs_per_frame={0: [b"D\n", b"D\n", b"D\n", b"D\n", b"S\n", b"Q\n"]},
        )
        self.assertEqual(rc, 0, stderr)
        self.assertIn("App exited cleanly (rc=0,", stderr)
        self.assertNotIn("(stub)", stderr)
        self.assertGreaterEqual(len(frames), 1)
        # Frame 0: row 0 centered at y=90 (68..112) in Green; top (90, 20) is Black normal bg
        f0 = frames[0]
        self.assertEqual(_px(f0, 90, 90, platform="chalk"), (0, 255, 0))
        self.assertEqual(_px(f0, 90, 20, platform="chalk"), (0, 0, 0))
        # Last frame (after scrolling to row 4): row 4 is STILL centered at y=90 in Green!
        flast = frames[-1]
        self.assertEqual(_px(flast, 90, 90, platform="chalk"), (0, 255, 0))

    def test_simple_menu_layer_renders_sections_icons_and_dispatches_select(self) -> None:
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
extern void window_set_window_handlers(Window *, WindowHandlers);
extern void window_stack_push(Window *, bool);
extern Window *window_stack_pop(bool);
extern void layer_add_child(Layer *, Layer *);
extern GRect layer_get_bounds(const Layer *);
extern Layer *menu_layer_get_layer(const MenuLayer *);
extern GBitmap *gbitmap_create_blank(GSize size, uint8_t format);
extern uint8_t *gbitmap_get_data(const GBitmap *);
extern void gbitmap_destroy(GBitmap *);
extern void app_event_loop(void);

extern SimpleMenuLayer *simple_menu_layer_create(
    GRect frame, Window *win, const SimpleMenuSection *sections, int32_t num_sections, void *ctx);
extern void simple_menu_layer_destroy(SimpleMenuLayer *);
extern Layer *simple_menu_layer_get_layer(const SimpleMenuLayer *);
extern int simple_menu_layer_get_selected_index(const SimpleMenuLayer *);
extern void simple_menu_layer_set_selected_index(SimpleMenuLayer *, int32_t index, bool animated);
extern MenuLayer *simple_menu_layer_get_menu_layer(SimpleMenuLayer *);

static SimpleMenuLayer *s_sm;
static GBitmap *s_icon;
static int s_ctx_sentinel = 777;
static int s_rc = 0;
static int s_sec0_clicks = 0;
static int s_sec1_clicks = 0;

static void on_sec0_select(int index, void *ctx) {
    if (ctx != &s_ctx_sentinel || index != 1) {
        s_rc = 21;
    }
    s_sec0_clicks++;
}

static void on_sec1_select(int index, void *ctx) {
    if (ctx != &s_ctx_sentinel || index != 0) {
        s_rc = 22;
    }
    s_sec1_clicks++;
    window_stack_pop(false);
}

static SimpleMenuItem s_items0[2];
static SimpleMenuItem s_items1[1];
static SimpleMenuSection s_sections[2];

static void on_load(Window *w) {
    Layer *root = window_get_root_layer(w);
    s_icon = gbitmap_create_blank((GSize){8, 8}, 1u /* 8Bit */);
    uint8_t *d = gbitmap_get_data(s_icon);
    for (int i = 0; i < 64; ++i) d[i] = 0xF0u; /* Red */

    s_items0[0] = (SimpleMenuItem){.title = "ONE", .subtitle = "FIRST", .icon = s_icon, .callback = on_sec0_select};
    s_items0[1] = (SimpleMenuItem){.title = "TWO", .subtitle = "SECOND", .icon = NULL, .callback = on_sec0_select};
    s_items1[0] = (SimpleMenuItem){.title = "THREE", .subtitle = NULL, .icon = NULL, .callback = on_sec1_select};

    s_sections[0] = (SimpleMenuSection){.title = "MAIN", .items = s_items0, .num_items = 2u};
    s_sections[1] = (SimpleMenuSection){.title = "EXTRA", .items = s_items1, .num_items = 1u};

    s_sm = simple_menu_layer_create(layer_get_bounds(root), w, s_sections, 2, &s_ctx_sentinel);
    if (s_sm == NULL) { s_rc = 1; return; }
    MenuLayer *ml = simple_menu_layer_get_menu_layer(s_sm);
    if (ml == NULL || menu_layer_get_layer(ml) != simple_menu_layer_get_layer(s_sm)) {
        s_rc = 2;
        return;
    }
    simple_menu_layer_set_selected_index(s_sm, 1, false);
    if (simple_menu_layer_get_selected_index(s_sm) != 1) {
        s_rc = 3;
        return;
    }
    layer_add_child(root, simple_menu_layer_get_layer(s_sm));
}

int main(void) {
    Window *w = window_create();
    window_set_window_handlers(w, (WindowHandlers){.load = on_load});
    window_stack_push(w, false);
    app_event_loop();

    simple_menu_layer_destroy(s_sm);
    gbitmap_destroy(s_icon);
    window_destroy(w);
    if (s_rc != 0) return s_rc;
    if (s_sec0_clicks != 1 || s_sec1_clicks != 1) return 30;
    return 0;
}
"""
        frames, stderr, rc = _run_app(
            c_src,
            app_name="SimpleMenuTest",
            platform="basalt",
            max_frames=None,
            inputs_per_frame={0: [b"S\n", b"D\n", b"S\n", b"Q\n"]},
        )
        self.assertEqual(rc, 0, stderr)
        self.assertIn("App exited cleanly (rc=0,", stderr)
        self.assertNotIn("(stub)", stderr)
        self.assertGreaterEqual(len(frames), 1)
        f0 = frames[0]
        # Item 0 unselected (y=16..59): White bg + Red 8x8 icon centered vertically at y=34..41, x=5..12
        self.assertEqual(_px(f0, 140, 20), (255, 255, 255))
        self.assertEqual(_px(f0, 8, 38), (255, 0, 0))
        # Item 1 selected (y=60..103): Black default highlight bg + White fg glyphs
        self.assertEqual(_px(f0, 140, 64), (0, 0, 0))
        white_px = sum(
            1 for y in range(60, 104) for x in range(4, 120) if _px(f0, x, y) == (255, 255, 255)
        )
        self.assertGreater(white_px, 20, "Expected White highlighted text on SimpleMenuLayer row 1")

    def test_status_bar_layer_12h_and_24h_clock_formatting(self) -> None:

        c_src = r"""
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

typedef struct { uint8_t argb; } GColor8;
typedef struct Window Window;
typedef struct Layer Layer;
typedef struct StatusBarLayer StatusBarLayer;
typedef void (*WindowHandler)(Window *);
typedef struct { WindowHandler load, appear, disappear, unload; } WindowHandlers;

extern Window *window_create(void);
extern void window_destroy(Window *);
extern Layer *window_get_root_layer(const Window *);
extern void window_set_background_color(Window *, GColor8);
extern void window_set_window_handlers(Window *, WindowHandlers);
extern void window_stack_push(Window *, bool);
extern void layer_add_child(Layer *, Layer *);
extern void app_event_loop(void);
extern bool clock_is_24h_style(void);
extern void clock_copy_time_string(char *buffer, uint8_t size);
extern StatusBarLayer *status_bar_layer_create(void);
extern void status_bar_layer_destroy(StatusBarLayer *);
extern Layer *status_bar_layer_get_layer(StatusBarLayer *);
extern void status_bar_layer_set_colors(StatusBarLayer *, GColor8 bg, GColor8 fg);

static StatusBarLayer *s_sb;
static int s_rc = 0;

static void on_load(Window *w) {
    char buf[16] = {0};
    clock_copy_time_string(buf, sizeof(buf));
    if (clock_is_24h_style()) {
        if (buf[0] != '1' || buf[1] != '4' || buf[2] != ':' || buf[3] != '3' || buf[4] != '0') {
            s_rc = 11;
        }
    } else {
        if (buf[0] != '0' || buf[1] != '2' || buf[2] != ':' || buf[3] != '3' || buf[4] != '0') {
            s_rc = 12;
        }
    }
    s_sb = status_bar_layer_create();
    status_bar_layer_set_colors(s_sb, (GColor8){0xC0u}, (GColor8){0xFFu});
    layer_add_child(window_get_root_layer(w), status_bar_layer_get_layer(s_sb));
}

int main(void) {
    Window *w = window_create();
    window_set_background_color(w, (GColor8){0xC0u});
    window_set_window_handlers(w, (WindowHandlers){.load = on_load});
    window_stack_push(w, false);
    app_event_loop();
    status_bar_layer_destroy(s_sb);
    window_destroy(w);
    return s_rc;
}
"""
        sum24, frames24 = run_watchapp(
            c_src,
            app_name="StatusBar24h",
            platform="basalt",
            max_frames=1,
            time_epoch=1767277800,  # 14:30:00 UTC
            clock_12h=False,
        )
        self.assertEqual(sum24.returncode, 0, sum24.stderr)
        self.assertIn("App exited cleanly (rc=0,", sum24.stderr)
        self.assertNotIn("(stub)", sum24.stderr)

        sum12, frames12 = run_watchapp(
            c_src,
            app_name="StatusBar12h",
            platform="basalt",
            max_frames=1,
            time_epoch=1767277800,  # 14:30:00 UTC -> 02:30
            clock_12h=True,
        )
        self.assertEqual(sum12.returncode, 0, sum12.stderr)
        self.assertIn("App exited cleanly (rc=0,", sum12.stderr)
        self.assertNotIn("(stub)", sum12.stderr)

        strip24 = [display_px(frames24[0], x, y, platform="basalt") for y in range(16) for x in range(144)]
        strip12 = [display_px(frames12[0], x, y, platform="basalt") for y in range(16) for x in range(144)]
        self.assertNotEqual(strip24, strip12, "Expected StatusBarLayer 12h ('02:30') and 24h ('14:30') pixels to differ")
        self.assertGreater(sum(1 for p in strip12 if p == (255, 255, 255)), 20)

    def test_menu_layer_pad_bottom_enable_scroll_padding(self) -> None:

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
typedef struct ScrollLayer ScrollLayer;
typedef struct MenuLayer MenuLayer;
typedef struct GContext GContext;
typedef void (*WindowHandler)(Window *);
typedef struct { WindowHandler load, appear, disappear, unload; } WindowHandlers;
typedef struct { uint16_t section; uint16_t row; } MenuIndex;

typedef struct {
    uint16_t (*get_num_sections)(MenuLayer *, void *);
    uint16_t (*get_num_rows)(MenuLayer *, uint16_t, void *);
    int16_t  (*get_cell_height)(MenuLayer *, MenuIndex *, void *);
    int16_t  (*get_header_height)(MenuLayer *, uint16_t, void *);
    void     (*draw_row)(GContext *, const Layer *, MenuIndex *, void *);
    void     (*draw_header)(GContext *, const Layer *, uint16_t, void *);
    void     (*select_click)(MenuLayer *, MenuIndex *, void *);
    void     (*select_long_click)(MenuLayer *, MenuIndex *, void *);
    void     (*selection_changed)(MenuLayer *, MenuIndex, MenuIndex, void *);
    int16_t  (*get_separator_height)(MenuLayer *, MenuIndex *, void *);
    void     (*draw_separator)(GContext *, const Layer *, MenuIndex *, void *);
    void     (*selection_will_change)(MenuLayer *, MenuIndex *, MenuIndex, void *);
    void     (*draw_background)(GContext *, const Layer *, bool, void *);
} MenuLayerCallbacks;

extern Window *window_create(void);
extern void window_destroy(Window *);
extern Layer *window_get_root_layer(const Window *);
extern void window_set_window_handlers(Window *, WindowHandlers);
extern void window_stack_push(Window *, bool);
extern void layer_add_child(Layer *, Layer *);
extern GRect layer_get_bounds(const Layer *);
extern GSize scroll_layer_get_content_size(const ScrollLayer *);
extern GPoint scroll_layer_get_content_offset(ScrollLayer *);
extern void app_event_loop(void);

extern MenuLayer *menu_layer_create(GRect frame);
extern void menu_layer_destroy(MenuLayer *);
extern Layer *menu_layer_get_layer(const MenuLayer *);
extern ScrollLayer *menu_layer_get_scroll_layer(const MenuLayer *);
extern void menu_layer_set_callbacks(MenuLayer *, void *, MenuLayerCallbacks);
extern void menu_layer_set_selected_index(MenuLayer *, MenuIndex idx, uint8_t align, bool animated);
extern void menu_layer_set_normal_colors(MenuLayer *, GColor8 bg, GColor8 fg);
extern void menu_layer_set_highlight_colors(MenuLayer *, GColor8 bg, GColor8 fg);
extern void menu_layer_pad_bottom_enable(MenuLayer *, bool enable);
extern void menu_cell_title_draw(GContext *, const Layer *, const char *);

static MenuLayer *s_menu;
static int s_rc = 0;

static uint16_t cb_num_rows(MenuLayer *ml, uint16_t sec, void *ctx) { (void)ml; (void)sec; (void)ctx; return 5u; }
static void cb_draw_row(GContext *ctx, const Layer *cell, MenuIndex *idx, void *ctx2) {
    (void)idx; (void)ctx2;
    menu_cell_title_draw(ctx, cell, "");
}

static void on_load(Window *w) {
    Layer *root = window_get_root_layer(w);
    s_menu = menu_layer_create(layer_get_bounds(root));
    menu_layer_set_normal_colors(s_menu, (GColor8){0xC3u}, (GColor8){0xFFu});    /* Blue normal */
    menu_layer_set_highlight_colors(s_menu, (GColor8){0xF0u}, (GColor8){0xFFu}); /* Red highlight */
    menu_layer_set_callbacks(s_menu, NULL, (MenuLayerCallbacks){
        .get_num_rows = cb_num_rows,
        .draw_row = cb_draw_row,
    });
    ScrollLayer *sl = menu_layer_get_scroll_layer(s_menu);
    /* 5 rows * 44px = 220px. Default pad_bottom=true must exceed 220px. */
    GSize sz_padded = scroll_layer_get_content_size(sl);
    if (sz_padded.h <= 220) { s_rc = 1; return; }
    menu_layer_set_selected_index(s_menu, (MenuIndex){0u, 4u}, 0u, false);
    int16_t off_padded = scroll_layer_get_content_offset(sl).y;

    menu_layer_pad_bottom_enable(s_menu, false);
    GSize sz_unpadded = scroll_layer_get_content_size(sl);
    if (sz_unpadded.h != 220) { s_rc = 2; return; }
    menu_layer_set_selected_index(s_menu, (MenuIndex){0u, 4u}, 0u, false);
    int16_t off_unpadded = scroll_layer_get_content_offset(sl).y;
    if (off_padded >= off_unpadded) { s_rc = 3; return; }

    /* Re-enable pad_bottom and select last row for framebuffer check */
    menu_layer_pad_bottom_enable(s_menu, true);
    menu_layer_set_selected_index(s_menu, (MenuIndex){0u, 4u}, 0u, false);
    layer_add_child(root, menu_layer_get_layer(s_menu));
}

int main(void) {
    Window *w = window_create();
    window_set_window_handlers(w, (WindowHandlers){.load = on_load});
    window_stack_push(w, false);
    app_event_loop();
    menu_layer_destroy(s_menu);
    window_destroy(w);
    return s_rc;
}
"""
        summary, frames = run_watchapp(c_src, app_name="MenuPadBottom", platform="basalt", max_frames=1)
        self.assertEqual(summary.returncode, 0, summary.stderr)
        self.assertIn("App exited cleanly (rc=0,", summary.stderr)
        self.assertNotIn("(stub)", summary.stderr)
        # Bottom-most row of viewport (y=165) must be Blue normal bg padding, while row 4 above it (y=140) is Red highlight!
        self.assertEqual(display_px(frames[0], 72, 165, platform="basalt"), (0, 0, 255))
        self.assertEqual(display_px(frames[0], 72, 140, platform="basalt"), (255, 0, 0))

    def test_menu_layer_set_selected_index_invokes_selection_will_change(self) -> None:

        c_src = r"""
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

typedef struct { int16_t x; int16_t y; } GPoint;
typedef struct { int16_t w; int16_t h; } GSize;
typedef struct { GPoint origin; GSize size; } GRect;
typedef struct Window Window;
typedef struct Layer Layer;
typedef struct MenuLayer MenuLayer;
typedef struct GContext GContext;
typedef struct { uint16_t section; uint16_t row; } MenuIndex;

typedef struct {
    uint16_t (*get_num_sections)(MenuLayer *, void *);
    uint16_t (*get_num_rows)(MenuLayer *, uint16_t, void *);
    int16_t  (*get_cell_height)(MenuLayer *, MenuIndex *, void *);
    int16_t  (*get_header_height)(MenuLayer *, uint16_t, void *);
    void     (*draw_row)(GContext *, const Layer *, MenuIndex *, void *);
    void     (*draw_header)(GContext *, const Layer *, uint16_t, void *);
    void     (*select_click)(MenuLayer *, MenuIndex *, void *);
    void     (*select_long_click)(MenuLayer *, MenuIndex *, void *);
    void     (*selection_changed)(MenuLayer *, MenuIndex, MenuIndex, void *);
    int16_t  (*get_separator_height)(MenuLayer *, MenuIndex *, void *);
    void     (*draw_separator)(GContext *, const Layer *, MenuIndex *, void *);
    void     (*selection_will_change)(MenuLayer *, MenuIndex *, MenuIndex, void *);
    void     (*draw_background)(GContext *, const Layer *, bool, void *);
} MenuLayerCallbacks;

extern MenuLayer *menu_layer_create(GRect frame);
extern void menu_layer_destroy(MenuLayer *);
extern void menu_layer_set_callbacks(MenuLayer *, void *, MenuLayerCallbacks);
extern void menu_layer_set_selected_index(MenuLayer *, MenuIndex idx, uint8_t align, bool animated);
extern MenuIndex menu_layer_get_selected_index(const MenuLayer *);

static int s_will_cnt = 0;
static int s_changed_cnt = 0;

static uint16_t cb_num_rows(MenuLayer *ml, uint16_t sec, void *ctx) { (void)ml; (void)sec; (void)ctx; return 5u; }
static void cb_will_change(MenuLayer *ml, MenuIndex *new_idx, MenuIndex old_idx, void *ctx) {
    (void)ml; (void)ctx;
    s_will_cnt++;
    if (new_idx->row == 2u) {
        new_idx->row = 3u; /* redirect (0,2) -> (0,3) */
    } else if (new_idx->row == 1u) {
        *new_idx = old_idx; /* veto (0,1) -> stay on old_idx */
    }
}
static void cb_changed(MenuLayer *ml, MenuIndex new_idx, MenuIndex old_idx, void *ctx) {
    (void)ml; (void)new_idx; (void)old_idx; (void)ctx;
    s_changed_cnt++;
}

int main(void) {
    MenuLayer *ml = menu_layer_create((GRect){{0, 0}, {144, 168}});
    menu_layer_set_callbacks(ml, NULL, (MenuLayerCallbacks){
        .get_num_rows = cb_num_rows,
        .selection_will_change = cb_will_change,
        .selection_changed = cb_changed,
    });
    menu_layer_set_selected_index(ml, (MenuIndex){0u, 2u}, 0u, false);
    MenuIndex cur = menu_layer_get_selected_index(ml);
    if (cur.row != 3u || s_will_cnt != 1 || s_changed_cnt != 1) { menu_layer_destroy(ml); return 1; }

    menu_layer_set_selected_index(ml, (MenuIndex){0u, 1u}, 0u, false);
    cur = menu_layer_get_selected_index(ml);
    if (cur.row != 3u || s_will_cnt != 2 || s_changed_cnt != 1) { menu_layer_destroy(ml); return 2; }

    menu_layer_destroy(ml);
    return 0;
}
"""
        summary, _ = run_watchapp(c_src, app_name="MenuWillChangeIndex", platform="basalt", max_frames=1)
        self.assertEqual(summary.returncode, 0, summary.stderr)
        self.assertIn("App exited cleanly (rc=0,", summary.stderr)
        self.assertNotIn("(stub)", summary.stderr)

    def test_action_bar_icon_changes_reconfigure_clicks(self) -> None:

        c_src = r"""
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

typedef struct { int16_t w; int16_t h; } GSize;
typedef struct Window Window;
typedef struct GBitmap GBitmap;
typedef struct ActionBarLayer ActionBarLayer;
typedef void *ClickRecognizerRef;
typedef void (*ClickHandler)(ClickRecognizerRef, void *);
typedef void (*ClickConfigProvider)(void *);
typedef void (*WindowHandler)(Window *);
typedef struct { WindowHandler load, appear, disappear, unload; } WindowHandlers;

extern Window *window_create(void);
extern void window_destroy(Window *);
extern void window_set_window_handlers(Window *, WindowHandlers);
extern void window_stack_push(Window *, bool);
extern Window *window_stack_pop(bool);
extern void window_single_click_subscribe(uint8_t button_id, ClickHandler handler);
extern GBitmap *gbitmap_create_blank(GSize size, uint8_t format);
extern void gbitmap_destroy(GBitmap *);
extern void app_event_loop(void);

extern ActionBarLayer *action_bar_layer_create(void);
extern void action_bar_layer_destroy(ActionBarLayer *);
extern void action_bar_layer_set_click_config_provider(ActionBarLayer *, ClickConfigProvider);
extern void action_bar_layer_set_icon(ActionBarLayer *, uint8_t button_id, const GBitmap *);
extern void action_bar_layer_set_icon_animated(ActionBarLayer *, uint8_t button_id, const GBitmap *, bool);
extern void action_bar_layer_clear_icon(ActionBarLayer *, uint8_t button_id);
extern void action_bar_layer_add_to_window(ActionBarLayer *, Window *);

static ActionBarLayer *s_ab;
static GBitmap *s_ic1;
static GBitmap *s_ic2;
static int s_cfg_calls = 0;
static int s_mode = 0;
static int s_handler_v1 = 0;
static int s_handler_v2 = 0;

static void on_select_v2(ClickRecognizerRef r, void *ctx) {
    (void)r; (void)ctx;
    s_handler_v2++;
    action_bar_layer_clear_icon(s_ab, 2u /* SELECT */);
    window_stack_pop(false);
}

static void on_select_v1(ClickRecognizerRef r, void *ctx) {
    (void)r; (void)ctx;
    s_handler_v1++;
    s_mode = 1;
    action_bar_layer_set_icon(s_ab, 2u /* SELECT */, s_ic2);
}

static void click_cfg(void *ctx) {
    (void)ctx;
    s_cfg_calls++;
    window_single_click_subscribe(2u /* SELECT */, (s_mode == 0) ? on_select_v1 : on_select_v2);
}

static void on_load(Window *w) {
    s_ic1 = gbitmap_create_blank((GSize){8, 8}, 1u);
    s_ic2 = gbitmap_create_blank((GSize){8, 8}, 1u);
    s_ab = action_bar_layer_create();
    action_bar_layer_set_click_config_provider(s_ab, click_cfg);
    action_bar_layer_add_to_window(s_ab, w);
}

static void on_appear(Window *w) {
    (void)w;
    /* Window is now on-screen: animated icon update must re-run click_cfg! */
    action_bar_layer_set_icon_animated(s_ab, 2u /* SELECT */, s_ic1, false);
}

int main(void) {
    Window *w = window_create();
    window_set_window_handlers(w, (WindowHandlers){.load = on_load, .appear = on_appear});
    window_stack_push(w, false);
    app_event_loop();

    action_bar_layer_destroy(s_ab);
    gbitmap_destroy(s_ic1);
    gbitmap_destroy(s_ic2);
    window_destroy(w);
    if (s_handler_v1 != 1 || s_handler_v2 != 1) return 10;
    /* Expected >= 4 click_cfg calls: initial push + set_icon_animated + set_icon + clear_icon */
    if (s_cfg_calls < 4) return 11;
    return 0;
}
"""
        summary, _ = run_watchapp(
            c_src,
            app_name="ActionBarIconReconfig",
            platform="basalt",
            max_frames=None,
            inputs_per_frame={0: [b"S\n", b"S\n", b"Q\n"]},
        )
        self.assertEqual(summary.returncode, 0, summary.stderr)
        self.assertIn("App exited cleanly (rc=0,", summary.stderr)
        self.assertNotIn("(stub)", summary.stderr)

    def test_rot_bitmap_layer_2bit_legacy_slot_remains_stubbed(self) -> None:

        c_src = r"""
#include <stdint.h>
typedef struct RotBitmapLayer RotBitmapLayer;
extern void rot_bitmap_layer_set_corner_clip_color_2bit(RotBitmapLayer *, int32_t);
int main(void) {
    rot_bitmap_layer_set_corner_clip_color_2bit((RotBitmapLayer *)0, 1);
    return 0;
}
"""
        summary, _ = run_watchapp(c_src, app_name="RotBitmap2BitStub", platform="basalt", max_frames=1)
        self.assertEqual(summary.returncode, 0, summary.stderr)
        self.assertIn("rot_bitmap_layer_set_corner_clip_color_2bit (stub)", summary.stderr)


if __name__ == "__main__":
    unittest.main()
