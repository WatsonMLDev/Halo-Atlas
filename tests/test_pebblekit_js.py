"""Integration tests for #2: PebbleKit JS Companion host."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import pathlib
import select
import socket
import struct
import subprocess
import tempfile
import threading
import unittest
from urllib.parse import parse_qs, quote, urlparse
from urllib.request import Request, urlopen
import zipfile

import numpy as np

from halo_atlas.cli import main as cli_main
from halo_atlas.emulator import AtlasHaloEmulator
from tests.pbw_builder import build_pebble_app_bin

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


def _pack_js_pbw(
    path: pathlib.Path,
    *,
    app_bin: bytes,
    appinfo: dict[str, object],
    js_source: str | None = None,
    platform: str = "chalk",
) -> None:
    entry = "pebble-app.bin" if platform == "aplite" else f"{platform}/pebble-app.bin"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(entry, app_bin)
        z.writestr("appinfo.json", json.dumps(appinfo).encode("utf-8"))
        if js_source is not None:
            z.writestr("pebble-js-app.js", js_source.encode("utf-8"))


class _LoopbackHttpServer:
    """Offline local HTTP test server on 127.0.0.1:0."""

    def __init__(self, routes: dict[str, tuple[int, str, bytes]]) -> None:
        self.routes = routes
        self.requests: list[str] = []
        parent = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                parent.requests.append(self.path)
                if self.path in parent.routes:
                    code, ctype, body = parent.routes[self.path]
                else:
                    code, ctype, body = 404, "text/plain", b"not found"
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format: str, *args: object) -> None:
                pass

        self._server = HTTPServer(("127.0.0.1", 0), Handler)
        self.port = self._server.server_address[1]
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def __enter__(self) -> "_LoopbackHttpServer":
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=2.0)


WATCHAPP_COLOR_RENDER_DECLS = r"""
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
typedef struct AppTimer AppTimer;
typedef void (*WindowHandler)(Window *);
typedef void (*LayerUpdateProc)(Layer *, GContext *);
typedef void (*AppTimerCallback)(void *data);
typedef struct { WindowHandler load, appear, disappear, unload; } WindowHandlers;

typedef enum {
    TUPLE_BYTE_ARRAY = 0,
    TUPLE_CSTRING = 1,
    TUPLE_UINT = 2,
    TUPLE_INT = 3,
} TupleType;

typedef struct __attribute__((__packed__)) {
    uint32_t key;
    TupleType type : 8;
    uint16_t length;
    union {
        uint8_t data[0];
        char cstring[0];
        uint8_t uint8;
        uint16_t uint16;
        uint32_t uint32;
        int8_t int8;
        int16_t int16;
        int32_t int32;
    } value[];
} Tuple;

typedef struct {
    void *dictionary;
    const void *end;
    Tuple *cursor;
} DictionaryIterator;

typedef uint32_t AppMessageResult;
typedef void (*AppMessageInboxReceived)(DictionaryIterator *iterator, void *context);
typedef void (*AppMessageOutboxSent)(DictionaryIterator *iterator, void *context);
typedef void (*AppMessageOutboxFailed)(DictionaryIterator *iterator, AppMessageResult reason, void *context);

extern Window *window_create(void);
extern void window_destroy(Window *);
extern Layer *window_get_root_layer(const Window *);
extern void window_set_window_handlers(Window *, WindowHandlers);
extern void window_stack_push(Window *, bool);
extern Window *window_stack_pop(bool);
extern GRect layer_get_bounds(const Layer *);
extern void layer_set_update_proc(Layer *, LayerUpdateProc);
extern void layer_mark_dirty(Layer *);
extern void graphics_context_set_fill_color(GContext *, GColor8);
extern void graphics_fill_rect(GContext *, GRect, uint16_t, uint8_t);
extern AppTimer *app_timer_register(uint32_t timeout_ms, AppTimerCallback cb, void *data);
extern void app_event_loop(void);

extern AppMessageResult app_message_open(uint32_t size_inbound, uint32_t size_outbound);
extern AppMessageInboxReceived app_message_register_inbox_received(AppMessageInboxReceived cb);
extern AppMessageOutboxSent app_message_register_outbox_sent(AppMessageOutboxSent cb);
extern AppMessageOutboxFailed app_message_register_outbox_failed(AppMessageOutboxFailed cb);
extern AppMessageResult app_message_outbox_begin(DictionaryIterator **iterator);
extern AppMessageResult app_message_outbox_send(void);
extern uint32_t dict_write_cstring(DictionaryIterator *iter, uint32_t key, const char *cstring);
extern uint32_t dict_write_int32(DictionaryIterator *iter, uint32_t key, int32_t value);
extern Tuple *dict_find(const DictionaryIterator *iter, uint32_t key);
extern int strcmp(const char *a, const char *b);
"""


class PebbleKitJsCompanionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        proc = subprocess.run(["make", "-C", str(REPO_ROOT), "runner"], capture_output=True, text=True)
        if proc.returncode != 0:
            raise RuntimeError(f"make runner failed:\n{proc.stdout}\n{proc.stderr}")

    def test_js_first_ready_fetch_and_send_app_message_renders_in_emulator(self) -> None:
        app_uuid_str = "11223344-5566-7788-99aa-bbccddeeff00"
        app_uuid_bytes = bytes.fromhex(app_uuid_str.replace("-", ""))

        c_src = WATCHAPP_COLOR_RENDER_DECLS + r"""
static Window *s_win;
static uint8_t s_color = 0xF0; /* Red initially */

static void exit_cb(void *data) {
    (void)data;
    window_stack_pop(false);
}

static void draw_cb(Layer *layer, GContext *ctx) {
    graphics_context_set_fill_color(ctx, (GColor8){s_color});
    graphics_fill_rect(ctx, layer_get_bounds(layer), 0, 0);
}

static void on_load(Window *w) {
    layer_set_update_proc(window_get_root_layer(w), draw_cb);
}

static void on_inbox(DictionaryIterator *iter, void *ctx) {
    (void)ctx;
    Tuple *t_color = dict_find(iter, 0);
    Tuple *t_label = dict_find(iter, 1);
    if (t_color != NULL && t_label != NULL && strcmp(t_label->value->cstring, "72F") == 0) {
        s_color = (uint8_t)(t_color->value->int32 & 0xFF);
        layer_mark_dirty(window_get_root_layer(s_win));
        app_timer_register(60, exit_cb, NULL);
    }
}

int main(void) {
    app_message_register_inbox_received(on_inbox);
    app_message_open(256, 256);
    s_win = window_create();
    window_set_window_handlers(s_win, (WindowHandlers){.load = on_load});
    window_stack_push(s_win, false);
    app_timer_register(2500, exit_cb, NULL);
    app_event_loop();
    window_destroy(s_win);
    return 0;
}
"""
        app_bin = build_pebble_app_bin(c_src, app_name="JsFirstApp", uuid=app_uuid_bytes)
        routes = {
            "/weather": (200, "application/json", json.dumps({"color": 0xCC, "label": "72F"}).encode("utf-8")),
        }

        with _LoopbackHttpServer(routes) as srv, tempfile.TemporaryDirectory() as tmp:
            js_src = f"""
Pebble.addEventListener('ready', function() {{
  fetch('http://127.0.0.1:{srv.port}/weather')
    .then(function(r) {{ return r.json(); }})
    .then(function(data) {{
      Pebble.sendAppMessage({{ COLOR: data.color, LABEL: data.label }});
    }});
}});
"""
            pbw_path = pathlib.Path(tmp) / "js_first.pbw"
            _pack_js_pbw(
                pbw_path,
                app_bin=app_bin,
                appinfo={
                    "uuid": app_uuid_str,
                    "appKeys": {"COLOR": 0, "LABEL": 1},
                },
                js_source=js_src,
            )

            with AtlasHaloEmulator(print_handler=None) as emu:
                emu.connect()
                emu.execute_lua(f"return frame.pebble.run('{pbw_path.as_posix()}', {{}})")
                arr = np.array(emu.get_framebuffer().convert("RGB"))
                # Center pixel should be Green (0, 255, 0) from GColor8 0xCC
                self.assertEqual(tuple(int(c) for c in arr[128, 128]), (0, 255, 0))
                self.assertEqual(srv.requests, ["/weather"])

    def test_watch_first_init_outbox_xhr_reply_renders_in_emulator(self) -> None:
        app_uuid_str = "22334455-6677-8899-aabb-ccddeeff0011"
        app_uuid_bytes = bytes.fromhex(app_uuid_str.replace("-", ""))

        c_src = WATCHAPP_COLOR_RENDER_DECLS + r"""
static Window *s_win;
static uint8_t s_color = 0xF0; /* Red initially */
static int s_outbox_acked = 0;

static void exit_cb(void *data) {
    (void)data;
    window_stack_pop(false);
}

static void draw_cb(Layer *layer, GContext *ctx) {
    graphics_context_set_fill_color(ctx, (GColor8){s_color});
    graphics_fill_rect(ctx, layer_get_bounds(layer), 0, 0);
}

static void on_load(Window *w) {
    layer_set_update_proc(window_get_root_layer(w), draw_cb);
}

static void on_outbox_sent(DictionaryIterator *iter, void *ctx) {
    (void)iter;
    (void)ctx;
    s_outbox_acked = 1;
}

static void on_inbox(DictionaryIterator *iter, void *ctx) {
    (void)ctx;
    Tuple *t_color = dict_find(iter, 1);
    if (s_outbox_acked && t_color != NULL) {
        s_color = (uint8_t)(t_color->value->int32 & 0xFF);
        layer_mark_dirty(window_get_root_layer(s_win));
        app_timer_register(60, exit_cb, NULL);
    }
}

int main(void) {
    app_message_register_outbox_sent(on_outbox_sent);
    app_message_register_inbox_received(on_inbox);
    app_message_open(256, 256);

    DictionaryIterator *iter = NULL;
    if (app_message_outbox_begin(&iter) == 0) {
        dict_write_cstring(iter, 0, "NYC");
        app_message_outbox_send();
    }

    s_win = window_create();
    window_set_window_handlers(s_win, (WindowHandlers){.load = on_load});
    window_stack_push(s_win, false);
    app_timer_register(2500, exit_cb, NULL);
    app_event_loop();
    window_destroy(s_win);
    return 0;
}
"""
        app_bin = build_pebble_app_bin(c_src, app_name="WatchFirstApp", uuid=app_uuid_bytes)
        routes = {
            "/city/NYC": (200, "application/json", json.dumps({"color": 0xC3}).encode("utf-8")),
        }

        with _LoopbackHttpServer(routes) as srv, tempfile.TemporaryDirectory() as tmp:
            js_src = f"""
Pebble.addEventListener('appmessage', function(e) {{
  var city = e.payload.CITY;
  var xhr = new XMLHttpRequest();
  xhr.open('GET', 'http://127.0.0.1:{srv.port}/city/' + city);
  xhr.onload = function() {{
    if (xhr.readyState === 4 && xhr.status === 200) {{
      var data = JSON.parse(xhr.responseText);
      Pebble.sendAppMessage({{ COLOR: data.color }});
    }}
  }};
  xhr.send();
}});
"""
            pbw_path = pathlib.Path(tmp) / "watch_first.pbw"
            _pack_js_pbw(
                pbw_path,
                app_bin=app_bin,
                appinfo={
                    "uuid": app_uuid_str,
                    "appKeys": {"CITY": 0, "COLOR": 1},
                },
                js_source=js_src,
            )

            with AtlasHaloEmulator(print_handler=None) as emu:
                emu.connect()
                emu.execute_lua(f"return frame.pebble.run('{pbw_path.as_posix()}', {{}})")
                arr = np.array(emu.get_framebuffer().convert("RGB"))
                # Center pixel should be Blue (0, 0, 255) from GColor8 0xC3
                self.assertEqual(tuple(int(c) for c in arr[128, 128]), (0, 0, 255))
                self.assertEqual(srv.requests, ["/city/NYC"])

    def test_local_storage_persists_per_uuid_and_geolocation_and_tokens_are_deterministic(self) -> None:
        app_uuid_str = "33445566-7788-99aa-bbcc-ddeeff001122"
        app_uuid_bytes = bytes.fromhex(app_uuid_str.replace("-", ""))

        c_src = WATCHAPP_COLOR_RENDER_DECLS + r"""
static Window *s_win;
static uint8_t s_color = 0xF0;

static void exit_cb(void *data) {
    (void)data;
    window_stack_pop(false);
}

static void draw_cb(Layer *layer, GContext *ctx) {
    graphics_context_set_fill_color(ctx, (GColor8){s_color});
    graphics_fill_rect(ctx, layer_get_bounds(layer), 0, 0);
}

static void on_load(Window *w) {
    layer_set_update_proc(window_get_root_layer(w), draw_cb);
}

static void on_inbox(DictionaryIterator *iter, void *ctx) {
    (void)ctx;
    Tuple *t_color = dict_find(iter, 0);
    if (t_color != NULL) {
        s_color = (uint8_t)(t_color->value->int32 & 0xFF);
        layer_mark_dirty(window_get_root_layer(s_win));
        app_timer_register(60, exit_cb, NULL);
    }
}

int main(void) {
    app_message_register_inbox_received(on_inbox);
    app_message_open(256, 256);
    s_win = window_create();
    window_set_window_handlers(s_win, (WindowHandlers){.load = on_load});
    window_stack_push(s_win, false);
    app_timer_register(2500, exit_cb, NULL);
    app_event_loop();
    window_destroy(s_win);
    return 0;
}
"""
        app_bin = build_pebble_app_bin(c_src, app_name="StorageGeoApp", uuid=app_uuid_bytes)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = pathlib.Path(tmp)
            sandbox_dir = tmp_dir / "sandbox"
            sandbox_dir.mkdir()

            # Run 1: stores count=1, tokens, checks custom lat/lon (51.5, -0.1) -> sends Green (0xCC)
            # Run 2: reads persisted count==1, verifies tokens match Run 1, checks fallback lat/lon -> sends Blue (0xC3)
            js_src = """
Pebble.addEventListener('ready', function() {
  var prev = localStorage.getItem('runs');
  var acct = Pebble.getAccountToken();
  var watch = Pebble.getWatchToken();
  navigator.geolocation.getCurrentPosition(function(pos) {
    var lat = pos.coords.latitude;
    var lon = pos.coords.longitude;
    if (prev === null) {
      var okGeo = Math.abs(lat - 51.5074) < 0.001 && Math.abs(lon - (-0.1278)) < 0.001;
      var okTok = acct.length === 32 && watch.length === 32 && acct !== watch;
      localStorage.setItem('runs', '1');
      localStorage.setItem('acct', acct);
      localStorage.setItem('watch', watch);
      Pebble.sendAppMessage({ COLOR: (okGeo && okTok) ? 0xCC : 0xFC });
    } else {
      var okPrev = prev === '1';
      var okSameTok = localStorage.getItem('acct') === acct && localStorage.getItem('watch') === watch;
      var okFallbackGeo = Math.abs(lat - 37.7749) < 0.001 && Math.abs(lon - (-122.4194)) < 0.001;
      localStorage.setItem('runs', '2');
      Pebble.sendAppMessage({ COLOR: (okPrev && okSameTok && okFallbackGeo) ? 0xC3 : 0xFC });
    }
  });
});
"""
            pbw_path = tmp_dir / "storage_geo.pbw"
            _pack_js_pbw(
                pbw_path,
                app_bin=app_bin,
                appinfo={"uuid": app_uuid_str, "appKeys": {"COLOR": 0}},
                js_source=js_src,
            )

            # Run 1 with explicit lat/lon
            with AtlasHaloEmulator(sandbox_dir=sandbox_dir, print_handler=None) as emu:
                emu.connect()
                emu.execute_lua(
                    f"return frame.pebble.run('{pbw_path.as_posix()}', {{ lat = 51.5074, lon = -0.1278 }})"
                )
                arr1 = np.array(emu.get_framebuffer().convert("RGB"))
                self.assertEqual(tuple(int(c) for c in arr1[128, 128]), (0, 255, 0))

            # Verify localStorage JSON persisted alongside .kv files in pebble_persist/
            storage_file = sandbox_dir / "pebble_persist" / f"{app_uuid_str}.localStorage.json"
            self.assertTrue(storage_file.is_file(), f"expected {storage_file} to exist")

            # Run 2 with default fallback lat/lon in fresh AtlasHaloEmulator sharing sandbox_dir
            with AtlasHaloEmulator(sandbox_dir=sandbox_dir, print_handler=None) as emu:
                emu.connect()
                emu.execute_lua(f"return frame.pebble.run('{pbw_path.as_posix()}', {{}})")
                arr2 = np.array(emu.get_framebuffer().convert("RGB"))
                self.assertEqual(tuple(int(c) for c in arr2[128, 128]), (0, 0, 255))

            saved = json.loads(storage_file.read_text(encoding="utf-8"))
            self.assertEqual(saved["runs"], "2")

    def test_config_headless_injection_and_return_to_webviewclosed_roundtrip(self) -> None:
        app_uuid_str = "44556677-8899-aabb-ccdd-eeff00112233"
        app_uuid_bytes = bytes.fromhex(app_uuid_str.replace("-", ""))

        c_src = WATCHAPP_COLOR_RENDER_DECLS + r"""
static Window *s_win;
static uint8_t s_color = 0xF0;

static void exit_cb(void *data) {
    (void)data;
    window_stack_pop(false);
}

static void draw_cb(Layer *layer, GContext *ctx) {
    graphics_context_set_fill_color(ctx, (GColor8){s_color});
    graphics_fill_rect(ctx, layer_get_bounds(layer), 0, 0);
}

static void on_load(Window *w) {
    layer_set_update_proc(window_get_root_layer(w), draw_cb);
}

static void on_inbox(DictionaryIterator *iter, void *ctx) {
    (void)ctx;
    Tuple *t_color = dict_find(iter, 0);
    if (t_color != NULL) {
        s_color = (uint8_t)(t_color->value->int32 & 0xFF);
        layer_mark_dirty(window_get_root_layer(s_win));
        app_timer_register(60, exit_cb, NULL);
    }
}

int main(void) {
    app_message_register_inbox_received(on_inbox);
    app_message_open(256, 256);
    s_win = window_create();
    window_set_window_handlers(s_win, (WindowHandlers){.load = on_load});
    window_stack_push(s_win, false);
    app_timer_register(3000, exit_cb, NULL);
    app_event_loop();
    window_destroy(s_win);
    return 0;
}
"""
        app_bin = build_pebble_app_bin(c_src, app_name="ConfigApp", uuid=app_uuid_bytes)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = pathlib.Path(tmp)
            js_src = """
Pebble.addEventListener('showConfiguration', function() {
  Pebble.openURL('http://config.local/settings?v=1');
});
Pebble.addEventListener('webviewclosed', function(e) {
  if (!e || !e.response) return;
  var cfg = JSON.parse(decodeURIComponent(e.response));
  var preseeded = localStorage.getItem('theme');
  var color = cfg.color;
  if (cfg.requirePreseed && preseeded !== 'dark') {
    color = 0xFC;
  }
  Pebble.sendAppMessage({ COLOR: color });
});
"""
            pbw_path = tmp_dir / "config_app.pbw"
            _pack_js_pbw(
                pbw_path,
                app_bin=app_bin,
                appinfo={
                    "uuid": app_uuid_str,
                    "appKeys": {"COLOR": 0},
                    "capabilities": ["configurable"],
                },
                js_source=js_src,
            )

            # 1. Headless --config (file path) pre-seeds localStorage AND fires webviewclosed
            cfg_file = tmp_dir / "settings.json"
            cfg_file.write_text(
                json.dumps({"theme": "dark", "color": 0xCC, "requirePreseed": True}),
                encoding="utf-8",
            )
            opened_urls: list[str] = []
            with AtlasHaloEmulator(print_handler=None, on_open_url=opened_urls.append) as emu:
                emu.connect()
                emu.execute_lua(
                    f"return frame.pebble.run('{pbw_path.as_posix()}', "
                    f"{{ config = '{cfg_file.as_posix()}', no_browser = true }})"
                )
                arr = np.array(emu.get_framebuffer().convert("RGB"))
                self.assertEqual(tuple(int(c) for c in arr[128, 128]), (0, 255, 0))
                self.assertEqual(opened_urls, [])

            # 2. Interactive showConfiguration -> Pebble.openURL(?return_to=...) -> localhost /close -> webviewclosed
            url_ready = threading.Event()
            captured_url: list[str] = []

            def _on_url(url: str) -> None:
                captured_url.append(url)
                url_ready.set()

            with AtlasHaloEmulator(print_handler=None, on_open_url=_on_url) as emu:
                emu.connect()

                def _drive_browser_callback() -> None:
                    self.assertTrue(url_ready.wait(timeout=3.0), "timed out waiting for Pebble.openURL")
                    rewritten = captured_url[0]
                    parsed = urlparse(rewritten)
                    qs = parse_qs(parsed.query)
                    self.assertIn("return_to", qs)
                    return_to = qs["return_to"][0]
                    self.assertTrue(return_to.startswith("http://127.0.0.1:"))
                    self.assertTrue(return_to.endswith("/close#"))
                    close_url = return_to[:-1]

                    # GET /close serves the HTML hash-bridge page
                    with urlopen(close_url, timeout=3.0) as resp:
                        self.assertEqual(resp.status, 200)
                        html = resp.read().decode("utf-8")
                        self.assertIn("window.location.hash", html)

                    # POST /submit delivers the encoded payload to webviewclosed
                    submit_url = close_url.replace("/close", "/submit")
                    encoded = quote(json.dumps({"color": 0xC3}))
                    req = Request(submit_url, data=encoded.encode("utf-8"), method="POST")
                    with urlopen(req, timeout=3.0) as resp:
                        self.assertEqual(resp.status, 200)

                cb_thread = threading.Thread(target=_drive_browser_callback, daemon=True)
                cb_thread.start()
                emu.execute_lua(
                    f"return frame.pebble.run('{pbw_path.as_posix()}', "
                    "{ configure = true, no_browser = true })"
                )
                cb_thread.join(timeout=3.0)
                arr2 = np.array(emu.get_framebuffer().convert("RGB"))
                self.assertEqual(tuple(int(c) for c in arr2[128, 128]), (0, 0, 255))

            # 3. Mid-run interactive configure_pebble() (used by 'C' keybinding in HaloEmulator)
            live_url_ready = threading.Event()
            live_urls: list[str] = []
            triggered = [False]

            def _on_live_url(url: str) -> None:
                live_urls.append(url)
                live_url_ready.set()

            emu_holder: list[AtlasHaloEmulator] = []

            def _on_frame(_img: object) -> None:
                if not triggered[0] and emu_holder:
                    triggered[0] = True
                    emu_holder[0].configure_pebble()

            with AtlasHaloEmulator(
                print_handler=None, on_frame_shown=_on_frame, on_open_url=_on_live_url
            ) as emu:
                emu_holder.append(emu)
                emu.connect()

                def _drive_live_cb() -> None:
                    self.assertTrue(live_url_ready.wait(timeout=3.0), "timed out waiting for live configure URL")
                    return_to = parse_qs(urlparse(live_urls[0]).query)["return_to"][0]
                    submit_url = return_to[:-1].replace("/close", "/submit")
                    req = Request(
                        submit_url,
                        data=quote(json.dumps({"color": 0xCC})).encode("utf-8"),
                        method="POST",
                    )
                    with urlopen(req, timeout=3.0) as resp:
                        self.assertEqual(resp.status, 200)

                live_t = threading.Thread(target=_drive_live_cb, daemon=True)
                live_t.start()
                emu.execute_lua(
                    f"return frame.pebble.run('{pbw_path.as_posix()}', {{ no_browser = true }})"
                )
                live_t.join(timeout=3.0)
                arr3 = np.array(emu.get_framebuffer().convert("RGB"))
                self.assertEqual(tuple(int(c) for c in arr3[128, 128]), (0, 255, 0))

            # 4. CLI --headless --config / --lat / --lon / --no-js smoke test
            rc = cli_main(
                [
                    str(pbw_path),
                    "--headless",
                    "--lat",
                    "51.5074",
                    "--lon",
                    "-0.1278",
                    "--config",
                    json.dumps({"theme": "dark", "color": 0xCC}),
                ]
            )
            self.assertEqual(rc, 0)
            rc_no_js = cli_main([str(pbw_path), "--headless", "--no-js", "--max-frames", "1"])
            self.assertEqual(rc_no_js, 0)

    def test_external_client_via_pebble_port_and_no_js_flag(self) -> None:
        app_uuid_str = "55667788-99aa-bbcc-ddee-ff0011223344"
        app_uuid_bytes = bytes.fromhex(app_uuid_str.replace("-", ""))

        c_src = WATCHAPP_COLOR_RENDER_DECLS + r"""
static Window *s_win;
static uint8_t s_color = 0xF0; /* Red initially */

static void exit_cb(void *data) {
    (void)data;
    window_stack_pop(false);
}

static void draw_cb(Layer *layer, GContext *ctx) {
    graphics_context_set_fill_color(ctx, (GColor8){s_color});
    graphics_fill_rect(ctx, layer_get_bounds(layer), 0, 0);
}

static void on_load(Window *w) {
    layer_set_update_proc(window_get_root_layer(w), draw_cb);
}

static void on_inbox(DictionaryIterator *iter, void *ctx) {
    (void)ctx;
    Tuple *t_color = dict_find(iter, 0);
    if (t_color != NULL) {
        s_color = (uint8_t)(t_color->value->int32 & 0xFF);
        layer_mark_dirty(window_get_root_layer(s_win));
        app_timer_register(60, exit_cb, NULL);
    }
}

int main(void) {
    app_message_register_inbox_received(on_inbox);
    app_message_open(256, 256);
    s_win = window_create();
    window_set_window_handlers(s_win, (WindowHandlers){.load = on_load});
    window_stack_push(s_win, false);
    app_timer_register(2500, exit_cb, NULL);
    app_event_loop();
    window_destroy(s_win);
    return 0;
}
"""
        app_bin = build_pebble_app_bin(c_src, app_name="ExternalPortApp", uuid=app_uuid_bytes)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = pathlib.Path(tmp)
            # Bundle JS that would paint Yellow (0xFC) if spawned — must NOT run under --pebble-port or --no-js!
            pbw_path = tmp_dir / "ext_port.pbw"
            _pack_js_pbw(
                pbw_path,
                app_bin=app_bin,
                appinfo={"uuid": app_uuid_str, "appKeys": {"COLOR": 0}},
                js_source="Pebble.addEventListener('ready', function() { Pebble.sendAppMessage({ COLOR: 0xFC }); });",
            )

            # Pick an ephemeral free port
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
                probe.bind(("127.0.0.1", 0))
                port = probe.getsockname()[1]

            client_err: list[BaseException] = []

            def _external_client() -> None:
                try:
                    # Wait briefly for listener to come up
                    sock = None
                    for _ in range(50):
                        try:
                            sock = socket.create_connection(("127.0.0.1", port), timeout=1.0)
                            break
                        except OSError:
                            threading.Event().wait(0.05)
                    assert sock is not None, "failed to connect to --pebble-port"
                    with sock:
                        # Expect AppRunState START (0x0034)
                        hdr = sock.recv(4)
                        length, ep = struct.unpack(">HH", hdr)
                        payload = sock.recv(length)
                        self.assertEqual(ep, 0x0034)
                        self.assertEqual(payload, bytes([0x01]) + app_uuid_bytes)

                        # Push AppMessage (0x0030) setting COLOR=0xCC (Green)
                        dict_bytes = bytes([1]) + struct.pack("<IBH", 0, 3, 4) + struct.pack("<i", 0xCC)
                        push_payload = bytes([0x01, 7]) + app_uuid_bytes + dict_bytes
                        sock.sendall(struct.pack(">HH", len(push_payload), 0x0030) + push_payload)

                        # Expect ACK (0xFF, tx=7)
                        r, _, _ = select.select([sock], [], [], 3.0)
                        self.assertTrue(r, "timed out waiting for ACK")
                        ack_hdr = sock.recv(4)
                        ack_len, ack_ep = struct.unpack(">HH", ack_hdr)
                        ack_payload = sock.recv(ack_len)
                        self.assertEqual((ack_ep, ack_payload), (0x0030, bytes([0xFF, 7])))
                except BaseException as exc:  # noqa: BLE001
                    client_err.append(exc)

            t = threading.Thread(target=_external_client, daemon=True)
            t.start()
            with AtlasHaloEmulator(print_handler=None) as emu:
                emu.connect()
                emu.execute_lua(
                    f"return frame.pebble.run('{pbw_path.as_posix()}', {{ pebble_port = {port} }})"
                )
                t.join(timeout=4.0)
                if client_err:
                    raise client_err[0]
                arr = np.array(emu.get_framebuffer().convert("RGB"))
                self.assertEqual(tuple(int(c) for c in arr[128, 128]), (0, 255, 0))

            # Verify --no-js skips spawning companion (stays Red 0xF0, never Yellow 0xFC)
            with AtlasHaloEmulator(print_handler=None) as emu:
                emu.connect()
                emu.execute_lua(
                    f"return frame.pebble.run('{pbw_path.as_posix()}', {{ no_js = true, max_frames = 1 }})"
                )
                arr_no_js = np.array(emu.get_framebuffer().convert("RGB"))
                self.assertEqual(tuple(int(c) for c in arr_no_js[128, 128]), (255, 0, 0))


            # Verify NACK (0x7F) triggers Pebble.sendAppMessage nack callback and recovers for next send
            nack_c_src = WATCHAPP_COLOR_RENDER_DECLS + r"""
static Window *s_win;
static uint8_t s_color = 0xF0;

static void exit_cb(void *data) { (void)data; window_stack_pop(false); }
static void draw_cb(Layer *layer, GContext *ctx) {
    graphics_context_set_fill_color(ctx, (GColor8){s_color});
    graphics_fill_rect(ctx, layer_get_bounds(layer), 0, 0);
}
static void on_load(Window *w) { layer_set_update_proc(window_get_root_layer(w), draw_cb); }
static void on_inbox(DictionaryIterator *iter, void *ctx) {
    (void)ctx;
    Tuple *t = dict_find(iter, 0);
    if (t != NULL) {
        s_color = (uint8_t)(t->value->int32 & 0xFF);
        layer_mark_dirty(window_get_root_layer(s_win));
        app_timer_register(60, exit_cb, NULL);
    }
}
int main(void) {
    app_message_register_inbox_received(on_inbox);
    app_message_open(24, 24); /* Small inbox: oversized first message triggers NACK */
    s_win = window_create();
    window_set_window_handlers(s_win, (WindowHandlers){.load = on_load});
    window_stack_push(s_win, false);
    app_timer_register(2500, exit_cb, NULL);
    app_event_loop();
    window_destroy(s_win);
    return 0;
}
"""
            nack_bin = build_pebble_app_bin(nack_c_src, app_name="NackApp", uuid=app_uuid_bytes)
            nack_pbw = tmp_dir / "nack_app.pbw"
            _pack_js_pbw(
                nack_pbw,
                app_bin=nack_bin,
                appinfo={"uuid": app_uuid_str, "appKeys": {"COLOR": 0, "BIG": 1}},
                js_source=(
                    "Pebble.addEventListener('ready', function() {\n"
                    "  Pebble.sendAppMessage({ BIG: '012345678901234567890123456789' },\n"
                    "    function() { Pebble.sendAppMessage({ COLOR: 0xFC }); },\n"
                    "    function() { Pebble.sendAppMessage({ COLOR: 0xCC }); });\n"
                    "});\n"
                ),
            )
            with AtlasHaloEmulator(print_handler=None) as emu:
                emu.connect()
                emu.execute_lua(f"return frame.pebble.run('{nack_pbw.as_posix()}', {{}})")
                arr_nack = np.array(emu.get_framebuffer().convert("RGB"))
                self.assertEqual(tuple(int(c) for c in arr_nack[128, 128]), (0, 255, 0))

    def test_clay_data_uri_served_over_localhost_http_with_hash_preserved(self) -> None:
        app_uuid_str = "8899aabb-ccdd-eeff-0011-223344556677"
        app_uuid_bytes = bytes.fromhex(app_uuid_str.replace("-", ""))

        c_src = WATCHAPP_COLOR_RENDER_DECLS + r"""
static Window *s_win;
static uint8_t s_color = 0xF0;
static void exit_cb(void *data) { (void)data; window_stack_pop(false); }
static void draw_cb(Layer *layer, GContext *ctx) {
    graphics_context_set_fill_color(ctx, (GColor8){s_color});
    graphics_fill_rect(ctx, layer_get_bounds(layer), 0, 0);
}
static void on_load(Window *w) { layer_set_update_proc(window_get_root_layer(w), draw_cb); }
static void on_inbox(DictionaryIterator *iter, void *ctx) {
    (void)ctx;
    Tuple *t = dict_find(iter, 0);
    if (t != NULL) {
        s_color = (uint8_t)(t->value->int32 & 0xFF);
        layer_mark_dirty(window_get_root_layer(s_win));
        app_timer_register(60, exit_cb, NULL);
    }
}
int main(void) {
    app_message_register_inbox_received(on_inbox);
    app_message_open(256, 256);
    s_win = window_create();
    window_set_window_handlers(s_win, (WindowHandlers){.load = on_load});
    window_stack_push(s_win, false);
    app_timer_register(3000, exit_cb, NULL);
    app_event_loop();
    window_destroy(s_win);
    return 0;
}
"""
        app_bin = build_pebble_app_bin(c_src, app_name="ClayDataUriApp", uuid=app_uuid_bytes)
        with tempfile.TemporaryDirectory() as tmp:
            pbw = pathlib.Path(tmp) / "clay.pbw"
            _pack_js_pbw(
                pbw,
                app_bin=app_bin,
                appinfo={"uuid": app_uuid_str, "appKeys": {"COLOR": 0}, "capabilities": ["configurable"]},
                js_source=(
                    "Pebble.addEventListener('showConfiguration', function() {\n"
                    "  var html = encodeURIComponent('<!doctype html><h1>TouchySettings</h1>');\n"
                    "  Pebble.openURL('data:text/html;charset=utf-8,' + html + '#clay-payload');\n"
                    "});\n"
                    "Pebble.addEventListener('webviewclosed', function(e) {\n"
                    "  var cfg = JSON.parse(decodeURIComponent(e.response));\n"
                    "  Pebble.sendAppMessage({ COLOR: cfg.color });\n"
                    "});\n"
                ),
            )
            url_ready = threading.Event()
            urls: list[str] = []

            def _on_url(u: str) -> None:
                urls.append(u)
                url_ready.set()

            with AtlasHaloEmulator(print_handler=None, on_open_url=_on_url) as emu:
                emu.connect()

                def _drive() -> None:
                    self.assertTrue(url_ready.wait(timeout=3.0))
                    opened = urls[0]
                    parsed = urlparse(opened)
                    self.assertEqual(parsed.scheme, "http")
                    self.assertEqual(parsed.path, "/config")
                    self.assertEqual(parsed.fragment, "clay-payload")
                    return_to = parse_qs(parsed.query)["return_to"][0]
                    self.assertTrue(return_to.endswith("/close#"))

                    with urlopen(opened.split("#", 1)[0], timeout=3.0) as resp:
                        self.assertEqual(resp.status, 200)
                        self.assertIn("<h1>TouchySettings</h1>", resp.read().decode("utf-8"))

                    submit_url = return_to[:-1].replace("/close", "/submit")
                    req = Request(
                        submit_url,
                        data=quote(json.dumps({"color": 0xCC})).encode("utf-8"),
                        method="POST",
                    )
                    with urlopen(req, timeout=3.0) as resp:
                        self.assertEqual(resp.status, 200)

                t = threading.Thread(target=_drive, daemon=True)
                t.start()
                emu.execute_lua(
                    f"return frame.pebble.run('{pbw.as_posix()}', {{ configure = true, no_browser = true }})"
                )
                t.join(timeout=3.0)
                arr = np.array(emu.get_framebuffer().convert("RGB"))
                self.assertEqual(tuple(int(c) for c in arr[128, 128]), (0, 255, 0))


if __name__ == "__main__":
    unittest.main()
