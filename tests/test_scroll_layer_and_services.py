"""Tests for ScrollLayer composite UI and connection_service / clock / launch_reason shims (part of #5)."""

from __future__ import annotations

import json
import pathlib
import subprocess
import tempfile
import unittest
import zipfile

import numpy as np

from halo_atlas.emulator import AtlasHaloEmulator
from tests.pbw_builder import build_pebble_app_bin

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


def _pack_pbw(
    path: pathlib.Path,
    *,
    app_bin: bytes,
    appinfo: dict[str, object] | None = None,
    js_source: str | None = None,
    platform: str = "chalk",
) -> None:
    entry = "pebble-app.bin" if platform == "aplite" else f"{platform}/pebble-app.bin"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(entry, app_bin)
        if appinfo is not None:
            z.writestr("appinfo.json", json.dumps(appinfo).encode("utf-8"))
        if js_source is not None:
            z.writestr("pebble-js-app.js", js_source.encode("utf-8"))


class ScrollLayerAndServicesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        proc = subprocess.run(["make", "-C", str(REPO_ROOT), "runner"], capture_output=True, text=True)
        if proc.returncode != 0:
            raise RuntimeError(f"make runner failed:\n{proc.stdout}\n{proc.stderr}")

    def test_scroll_layer_clips_scrolls_clamps_and_fires_callbacks(self) -> None:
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
typedef struct GContext GContext;
typedef void *ClickRecognizerRef;
typedef void (*ClickHandler)(ClickRecognizerRef recognizer, void *context);
typedef void (*ClickConfigProvider)(void *context);
typedef void (*WindowHandler)(Window *);
typedef void (*LayerUpdateProc)(Layer *, GContext *);
typedef struct { WindowHandler load, appear, disappear, unload; } WindowHandlers;
typedef void (*ScrollLayerCallback)(ScrollLayer *scroll_layer, void *context);
typedef struct {
    ClickConfigProvider click_config_provider;
    ScrollLayerCallback content_offset_changed_handler;
} ScrollLayerCallbacks;

extern Window *window_create(void);
extern void window_destroy(Window *);
extern Layer *window_get_root_layer(const Window *);
extern void window_set_background_color(Window *, GColor8);
extern void window_set_window_handlers(Window *, WindowHandlers);
extern void window_stack_push(Window *, bool);
extern void window_single_click_subscribe(uint8_t button_id, ClickHandler handler);
extern Layer *layer_create(GRect);
extern void layer_destroy(Layer *);
extern void layer_add_child(Layer *, Layer *);
extern void layer_set_update_proc(Layer *, LayerUpdateProc);
extern void graphics_context_set_fill_color(GContext *, GColor8);
extern void graphics_fill_rect(GContext *, GRect, uint16_t, uint8_t);
extern void app_event_loop(void);

extern ScrollLayer *scroll_layer_create(GRect frame);
extern void scroll_layer_destroy(ScrollLayer *scroll_layer);
extern Layer *scroll_layer_get_layer(ScrollLayer *scroll_layer);
extern void scroll_layer_add_child(ScrollLayer *scroll_layer, Layer *child);
extern void scroll_layer_set_content_size(ScrollLayer *scroll_layer, GSize size);
extern GSize scroll_layer_get_content_size(const ScrollLayer *scroll_layer);
extern void scroll_layer_set_content_offset(ScrollLayer *scroll_layer, GPoint offset, bool animated);
extern GPoint scroll_layer_get_content_offset(ScrollLayer *scroll_layer);
extern void scroll_layer_set_callbacks(ScrollLayer *scroll_layer, ScrollLayerCallbacks callbacks);
extern void scroll_layer_set_context(ScrollLayer *scroll_layer, void *context);
extern void scroll_layer_set_click_config_onto_window(ScrollLayer *scroll_layer, Window *window);
extern void scroll_layer_set_shadow_hidden(ScrollLayer *scroll_layer, bool hidden);
extern bool scroll_layer_get_shadow_hidden(const ScrollLayer *scroll_layer);
extern void scroll_layer_set_paging(ScrollLayer *scroll_layer, bool paging);
extern bool scroll_layer_get_paging(const ScrollLayer *scroll_layer);

static ScrollLayer *s_scroll;
static Layer *s_content;
static int s_offset_changes = 0;

static void content_draw(Layer *layer, GContext *ctx) {
    (void)layer;
    /* Top half [0..100) is Red (0xF0), bottom half [100..200) is Green (0xCC). */
    graphics_context_set_fill_color(ctx, (GColor8){0xF0});
    graphics_fill_rect(ctx, (GRect){{0, 0}, {100, 100}}, 0, 0);
    graphics_context_set_fill_color(ctx, (GColor8){0xCC});
    graphics_fill_rect(ctx, (GRect){{0, 100}, {100, 100}}, 0, 0);
}

static void on_offset_changed(ScrollLayer *sl, void *ctx) {
    (void)sl;
    (void)ctx;
    s_offset_changes++;
}

static void on_load(Window *w) {
    Layer *root = window_get_root_layer(w);
    /* Viewport 100x100 centered inside 180x180 chalk screen: (40, 40)..(140, 140) */
    s_scroll = scroll_layer_create((GRect){{40, 40}, {100, 100}});
    scroll_layer_set_content_size(s_scroll, (GSize){100, 200});
    scroll_layer_set_shadow_hidden(s_scroll, true);
    scroll_layer_set_paging(s_scroll, true);
    scroll_layer_set_callbacks(s_scroll, (ScrollLayerCallbacks){
        .click_config_provider = NULL,
        .content_offset_changed_handler = on_offset_changed,
    });
    scroll_layer_set_click_config_onto_window(s_scroll, w);

    s_content = layer_create((GRect){{0, 0}, {100, 200}});
    layer_set_update_proc(s_content, content_draw);
    scroll_layer_add_child(s_scroll, s_content);
    layer_add_child(root, scroll_layer_get_layer(s_scroll));

    /* Scroll down past the bottom (-999) — must clamp to -100 and reveal Green in viewport! */
    scroll_layer_set_content_offset(s_scroll, (GPoint){0, -999}, false);
}

int main(void) {
    Window *w = window_create();
    window_set_background_color(w, (GColor8){0xC0});
    window_set_window_handlers(w, (WindowHandlers){.load = on_load});
    window_stack_push(w, false);
    app_event_loop();

    GPoint off = scroll_layer_get_content_offset(s_scroll);
    GSize sz = scroll_layer_get_content_size(s_scroll);
    bool sh = scroll_layer_get_shadow_hidden(s_scroll);
    bool pg = scroll_layer_get_paging(s_scroll);
    scroll_layer_destroy(s_scroll);
    layer_destroy(s_content);
    window_destroy(w);

    if (off.y != -100 || sz.h != 200 || !sh || !pg || s_offset_changes < 1) {
        return 10;
    }
    return 0;
}
"""
        app_bin = build_pebble_app_bin(c_src, app_name="ScrollTest")
        with tempfile.TemporaryDirectory() as tmp:
            pbw = pathlib.Path(tmp) / "scroll.pbw"
            _pack_pbw(pbw, app_bin=app_bin, platform="chalk")
            with AtlasHaloEmulator(print_handler=None) as emu:
                emu.connect()
                frames = emu.execute_lua(f"return frame.pebble.run('{pbw.as_posix()}', {{ max_frames = 1 }})")
                self.assertEqual(frames, 1)
                arr = np.array(emu.get_framebuffer().convert("RGB"))
                # Center (128, 128) is inside scrolled viewport -> Green (0, 255, 0)
                self.assertEqual(tuple(int(c) for c in arr[128, 128]), (0, 255, 0))
                # Outside viewport (e.g. chalk (10, 10) -> halo (48, 48)) must stay clipped black
                self.assertEqual(tuple(int(c) for c in arr[48, 48]), (0, 0, 0))

    def test_connection_service_peek_reflects_companion_attachment(self) -> None:
        app_uuid_str = "66778899-aabb-ccdd-eeff-001122334455"
        app_uuid_bytes = bytes.fromhex(app_uuid_str.replace("-", ""))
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
typedef void (*WindowHandler)(Window *);
typedef void (*LayerUpdateProc)(Layer *, GContext *);
typedef struct { WindowHandler load, appear, disappear, unload; } WindowHandlers;

extern Window *window_create(void);
extern void window_destroy(Window *);
extern Layer *window_get_root_layer(const Window *);
extern void window_set_window_handlers(Window *, WindowHandlers);
extern void window_stack_push(Window *, bool);
extern GRect layer_get_bounds(const Layer *);
extern void layer_set_update_proc(Layer *, LayerUpdateProc);
extern void graphics_context_set_fill_color(GContext *, GColor8);
extern void graphics_fill_rect(GContext *, GRect, uint16_t, uint8_t);
extern void app_event_loop(void);

extern bool connection_service_peek_pebble_app_connection(void);
extern bool bluetooth_connection_service_peek(void);
extern uint32_t launch_reason(void);

static void draw_cb(Layer *layer, GContext *ctx) {
    bool connected = connection_service_peek_pebble_app_connection() && bluetooth_connection_service_peek();
    bool user_launch = (launch_reason() == 1u);
    uint8_t color = connected ? (user_launch ? 0xCC : 0xFC) : 0xF0;
    graphics_context_set_fill_color(ctx, (GColor8){color});
    graphics_fill_rect(ctx, layer_get_bounds(layer), 0, 0);
}

static void on_load(Window *w) {
    layer_set_update_proc(window_get_root_layer(w), draw_cb);
}

int main(void) {
    Window *w = window_create();
    window_set_window_handlers(w, (WindowHandlers){.load = on_load});
    window_stack_push(w, false);
    app_event_loop();
    window_destroy(w);
    return 0;
}
"""
        app_bin = build_pebble_app_bin(c_src, app_name="ConnPeekApp", uuid=app_uuid_bytes)
        with tempfile.TemporaryDirectory() as tmp:
            pbw = pathlib.Path(tmp) / "conn.pbw"
            _pack_pbw(
                pbw,
                app_bin=app_bin,
                appinfo={"uuid": app_uuid_str},
                js_source="Pebble.addEventListener('ready', function() {});",
            )
            with AtlasHaloEmulator(print_handler=None) as emu:
                emu.connect()
                # With companion attached -> Green (0, 255, 0)
                emu.execute_lua(f"return frame.pebble.run('{pbw.as_posix()}', {{ max_frames = 1 }})")
                arr_conn = np.array(emu.get_framebuffer().convert("RGB"))
                self.assertEqual(tuple(int(c) for c in arr_conn[128, 128]), (0, 255, 0))

                # With --no-js (no protocol transport) -> Red (255, 0, 0)
                emu.execute_lua(
                    f"return frame.pebble.run('{pbw.as_posix()}', {{ no_js = true, max_frames = 1 }})"
                )
                arr_disc = np.array(emu.get_framebuffer().convert("RGB"))
                self.assertEqual(tuple(int(c) for c in arr_disc[128, 128]), (255, 0, 0))


if __name__ == "__main__":
    unittest.main()
