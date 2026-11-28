"""Tests for Ticket #11: Phase B core seam exports and skeleton module wiring."""

from __future__ import annotations

import pathlib
import subprocess
import tempfile
import unittest
import zipfile

import numpy as np

from halo_atlas.runner import PebbleRunnerSession, RunnerOptions
from tests.pbw_builder import build_pebble_app_bin

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
RUNNER_BIN = REPO_ROOT / "build" / "pebble-runner"
CORE_INCLUDE = REPO_ROOT / "runtime" / "core" / "include"
CORE_SRC = REPO_ROOT / "runtime" / "core" / "src"
ZEPHYR_CMAKE = REPO_ROOT / "runtime" / "hal" / "zephyr" / "CMakeLists.txt"
MAKEFILE = REPO_ROOT / "Makefile"
GEN_SCRIPT = REPO_ROOT / "tools" / "gen_syscall_table.py"
LIBPEBBLE = REPO_ROOT / "third_party" / "pebble_sdk" / "libpebble.a"

PHASE_B_MODULES = (
    "pebble_pdc.c",
    "pebble_anim.c",
    "pebble_ui_composite.c",
)


def _freestanding_include_dir() -> pathlib.Path:
    res_dir = subprocess.check_output(["clang", "-print-resource-dir"], text=True).strip()
    return pathlib.Path(res_dir) / "include"


def _compile_m55(src: pathlib.Path, out_obj: pathlib.Path, gen_dir: pathlib.Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            "clang",
            "--target=arm-none-eabi",
            "-mcpu=cortex-m55",
            "-mthumb",
            "-mfloat-abi=hard",
            "-ffreestanding",
            "-nostdinc",
            "-isystem",
            str(_freestanding_include_dir()),
            "-I",
            str(CORE_INCLUDE),
            "-I",
            str(gen_dir),
            "-Wall",
            "-Wextra",
            "-Werror",
            "-Os",
            "-c",
            str(src),
            "-o",
            str(out_obj),
        ],
        capture_output=True,
        text=True,
    )


class PhaseBSeamsTests(unittest.TestCase):
    def test_phase_b_skeleton_modules_wired_in_builds_with_zero_static_ram(self) -> None:
        """All three Phase B modules exist, are listed in Makefile + Zephyr CMake, and add 0 B static data+bss."""
        makefile_txt = MAKEFILE.read_text(encoding="utf-8")
        cmake_txt = ZEPHYR_CMAKE.read_text(encoding="utf-8")

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = pathlib.Path(tmp)
            gen_dir = tmp_path / "gen"
            subprocess.run(
                ["python3", str(GEN_SCRIPT), "--lib", str(LIBPEBBLE), "--out-dir", str(gen_dir)],
                check=True,
                capture_output=True,
                text=True,
            )

            for mod in PHASE_B_MODULES:
                src = CORE_SRC / mod
                self.assertTrue(src.is_file(), f"missing Phase B module {src}")
                self.assertIn(mod, makefile_txt, f"{mod} missing from Makefile CORE_SRCS")
                self.assertIn(mod, cmake_txt, f"{mod} missing from Zephyr CMakeLists.txt PEBBLE_CORE_SRCS")

                obj = tmp_path / f"{src.stem}.o"
                proc = _compile_m55(src, obj, gen_dir)
                self.assertEqual(proc.returncode, 0, f"{mod} failed Cortex-M55 compile:\n{proc.stderr}")

                size_out = subprocess.check_output(["llvm-size", str(obj)], text=True)
                lines = [ln.split() for ln in size_out.splitlines()[1:] if ln.strip()]
                self.assertEqual(len(lines), 1, size_out)
                data_plus_bss = int(lines[0][1]) + int(lines[0][2])
                self.assertLessEqual(
                    data_plus_bss,
                    32,
                    f"Phase B module {mod} must keep near-zero static data+bss (<= 32 B), got {data_plus_bss} B",
                )

    def test_graphics_bitmap_and_clock_seams_compile_and_resolve(self) -> None:
        """Freestanding Phase B consumers can call gfx state/raw primitives, bitmap sampling, and clock/trig seams."""
        probe_c = """
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "pebble_internal.h"

void probe_gfx_bitmap_stdlib(pebble_gcontext_t *ctx, const pebble_gbitmap_t *bmp) {
    pebble_gcontext_state_t saved;
    pebble_gfx_save_state(ctx, &saved);

    pebble_gpoint_t orig = pebble_gfx_get_origin(ctx);
    orig.x = (int16_t)(orig.x + 4);
    pebble_gfx_set_origin_internal(ctx, orig);

    pebble_gcolor8_t fc = pebble_gfx_get_fill_color(ctx);
    pebble_gcolor8_t sc = pebble_gfx_get_stroke_color(ctx);
    uint8_t sw = pebble_gfx_get_stroke_width(ctx);
    pebble_gfx_set_fill_color_internal(ctx, fc);
    pebble_gfx_set_stroke_color_internal(ctx, sc);
    pebble_gfx_set_stroke_width_internal(ctx, 0u);
    pebble_gfx_set_stroke_width_internal(ctx, sw);

    pebble_gfx_draw_line_raw(ctx, 0, 0, 10, 10, 2u, PEBBLE_GCOLOR_WHITE);
    pebble_gfx_fill_circle_raw(ctx, 5, 5, 3, PEBBLE_GCOLOR_BLACK);
    pebble_gfx_draw_circle_outline_raw(ctx, 5, 5, 4, 1u, PEBBLE_GCOLOR_WHITE);

    pebble_gfx_restore_state(ctx, &saved);

    uint8_t fmt = pebble_gbitmap_get_format_internal(bmp);
    uint8_t argb = 0u;
    if (pebble_bitmap_sample_pixel(bmp, 0, 0, PEBBLE_GCOMP_OP_SET, &argb) && fmt <= 5u) {
        pebble_gfx_plot_local(ctx, 0, 0, argb);
    }

    int32_t s = pebble_sin_lookup_internal(0x4000);
    int32_t c = pebble_cos_lookup_internal(0x4000);
    bool is24 = pebble_clock_is_24h_style_internal();
    pebble_tm_t tm_now;
    pebble_rt_epoch_to_tm(pebble_rt_current_epoch(), &tm_now);
    char buf[16];
    (void)pebble_strftime_internal(buf, sizeof(buf), is24 ? "%H:%M" : "%I:%M", &tm_now);
    (void)s;
    (void)c;
}
"""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = pathlib.Path(tmp)
            gen_dir = tmp_path / "gen"
            subprocess.run(
                ["python3", str(GEN_SCRIPT), "--lib", str(LIBPEBBLE), "--out-dir", str(gen_dir)],
                check=True,
                capture_output=True,
                text=True,
            )
            probe_src = tmp_path / "probe_gfx.c"
            probe_src.write_text(probe_c, encoding="utf-8")
            probe_obj = tmp_path / "probe_gfx.o"
            proc = _compile_m55(probe_src, probe_obj, gen_dir)
            self.assertEqual(proc.returncode, 0, f"probe failed to compile:\n{proc.stderr}")

            # Compile provider objects and verify every undefined pebble_* symbol in probe resolves.
            defined: set[str] = set()
            for provider in ("pebble_gfx.c", "pebble_bitmap.c", "pebble_stdlib.c", "pebble_runtime.c"):
                p_obj = tmp_path / f"{pathlib.Path(provider).stem}.o"
                p_res = _compile_m55(CORE_SRC / provider, p_obj, gen_dir)
                self.assertEqual(p_res.returncode, 0, f"{provider} compile failed:\n{p_res.stderr}")
                nm_out = subprocess.check_output(["llvm-nm", "--defined-only", "-g", str(p_obj)], text=True)
                for line in nm_out.splitlines():
                    parts = line.split()
                    if parts:
                        defined.add(parts[-1])

            undef_out = subprocess.check_output(["llvm-nm", "--undefined-only", str(probe_obj)], text=True)
            missing = []
            for line in undef_out.splitlines():
                parts = line.split()
                if parts and parts[-1].startswith("pebble_") and parts[-1] not in defined:
                    missing.append(parts[-1])
            self.assertEqual(missing, [], f"unresolved Phase B seam symbols: {missing}")

    def test_ui_layer_window_scroll_and_anim_loop_seams_compile_and_resolve(self) -> None:
        """Freestanding Phase B consumers can call UI/Layer/Window/ScrollLayer seams and event loop calls anim hooks."""
        probe_c = """
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "pebble_internal.h"

static void dummy_update(pebble_layer_t *layer, pebble_gcontext_t *ctx) {
    (void)layer;
    (void)ctx;
}

static void dummy_click(pebble_click_recognizer_ref_t rec, void *ctx) {
    (void)rec;
    (void)ctx;
}

static void dummy_cfg(void *ctx) {
    pebble_ui_set_single_click_internal(PEBBLE_BUTTON_ID_SELECT, dummy_click, ctx);
    pebble_ui_set_long_click_internal(PEBBLE_BUTTON_ID_SELECT, 500u, dummy_click, NULL, ctx);
    pebble_ui_set_button_context_internal(PEBBLE_BUTTON_ID_UP, ctx);
}

static void dummy_scroll_cb(pebble_scroll_layer_t *sl, void *ctx) {
    (void)sl;
    (void)ctx;
}

void probe_ui_seams(pebble_window_t *win, const pebble_gbitmap_t *icon) {
    pebble_grect_t frame = {{0, 0}, {100, 100}};
    pebble_layer_t *layer = pebble_layer_create_with_data_internal(frame, 16u);
    void *data = pebble_layer_get_data_internal(layer);
    pebble_layer_set_update_proc_internal(layer, dummy_update);
    pebble_layer_set_clips_internal(layer, !pebble_layer_get_clips_internal(layer));
    pebble_layer_set_hidden_internal(layer, !pebble_layer_get_hidden_internal(layer));
    pebble_grect_t f = pebble_layer_get_frame_internal(layer);
    pebble_layer_set_frame_internal(layer, f);
    pebble_grect_t b = pebble_layer_get_bounds_internal(layer);
    pebble_layer_set_bounds_internal(layer, b);

    pebble_layer_t *root = pebble_window_get_root_layer_internal(win);
    pebble_layer_add_child_internal(root, layer);
    (void)pebble_layer_get_window_internal(layer);
    pebble_layer_remove_from_parent_internal(layer);
    pebble_layer_destroy_internal(layer);

    (void)pebble_window_get_fullscreen_internal(win);
    pebble_window_set_status_bar_icon_internal(win, icon);
    (void)pebble_window_get_status_bar_icon_internal(win);
    pebble_window_set_click_config_provider_internal(win, dummy_cfg, data, true);
    (void)pebble_window_get_click_config_provider_internal(win);
    pebble_ui_reconfigure_clicks_for_window(win);
    pebble_ui_mark_dirty();

    pebble_scroll_layer_t *sl = pebble_scroll_layer_create_internal(frame);
    pebble_layer_t *sl_layer = pebble_scroll_layer_get_layer_internal(sl);
    pebble_layer_add_child_internal(root, sl_layer);
    pebble_scroll_layer_set_frame_internal(sl, frame);
    pebble_gsize_t sz = {100, 240};
    pebble_scroll_layer_set_content_size_internal(sl, sz);
    sz = pebble_scroll_layer_get_content_size_internal(sl);
    pebble_gpoint_t off = {0, -20};
    pebble_scroll_layer_set_content_offset_internal(sl, off);
    off = pebble_scroll_layer_get_content_offset_internal(sl);
    pebble_scroll_layer_callbacks_t cbs = {
        .click_config_provider = dummy_cfg,
        .content_offset_changed_handler = dummy_scroll_cb,
    };
    pebble_scroll_layer_set_callbacks_internal(sl, cbs);
    pebble_scroll_layer_set_context_internal(sl, data);
    pebble_scroll_layer_set_click_config_onto_window_internal(sl, win);
    pebble_layer_t *child = pebble_layer_create_with_data_internal(frame, 0u);
    pebble_scroll_layer_add_child_internal(sl, child);
    pebble_layer_destroy_internal(child);
    pebble_scroll_layer_destroy_internal(sl);
    (void)sz;
    (void)off;
}
"""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = pathlib.Path(tmp)
            gen_dir = tmp_path / "gen"
            subprocess.run(
                ["python3", str(GEN_SCRIPT), "--lib", str(LIBPEBBLE), "--out-dir", str(gen_dir)],
                check=True,
                capture_output=True,
                text=True,
            )
            probe_src = tmp_path / "probe_ui.c"
            probe_src.write_text(probe_c, encoding="utf-8")
            probe_obj = tmp_path / "probe_ui.o"
            proc = _compile_m55(probe_src, probe_obj, gen_dir)
            self.assertEqual(proc.returncode, 0, f"probe_ui failed to compile:\n{proc.stderr}")

            ui_obj = tmp_path / "pebble_ui.o"
            anim_obj = tmp_path / "pebble_anim.o"
            for src_name, obj_path in (("pebble_ui.c", ui_obj), ("pebble_anim.c", anim_obj)):
                res = _compile_m55(CORE_SRC / src_name, obj_path, gen_dir)
                self.assertEqual(res.returncode, 0, f"{src_name} compile failed:\n{res.stderr}")

            ui_defined = {
                line.split()[-1]
                for line in subprocess.check_output(["llvm-nm", "--defined-only", "-g", str(ui_obj)], text=True).splitlines()
                if line.split()
            }
            anim_defined = {
                line.split()[-1]
                for line in subprocess.check_output(["llvm-nm", "--defined-only", "-g", str(anim_obj)], text=True).splitlines()
                if line.split()
            }
            probe_undef = [
                line.split()[-1]
                for line in subprocess.check_output(["llvm-nm", "--undefined-only", str(probe_obj)], text=True).splitlines()
                if line.split() and line.split()[-1].startswith("pebble_")
            ]
            missing = [sym for sym in probe_undef if sym not in ui_defined]
            self.assertEqual(missing, [], f"unresolved UI seam symbols: {missing}")

            # Verify pebble_ui.c event loop invokes the three cooperative animation lifecycle hooks.
            ui_undef = {
                line.split()[-1]
                for line in subprocess.check_output(["llvm-nm", "--undefined-only", str(ui_obj)], text=True).splitlines()
                if line.split()
            }
            for hook in ("pebble_anim_on_loop_enter", "pebble_anim_process", "pebble_anim_reset"):
                self.assertIn(hook, ui_undef, f"pebble_ui.c must invoke {hook} in app_event_loop")
                self.assertIn(hook, anim_defined, f"pebble_anim.c must define {hook}")

            # Verify pebble_runtime.c invokes reset, register_syscalls, and deinit for all three Phase B modules.
            rt_obj = tmp_path / "pebble_runtime.o"
            rt_res = _compile_m55(CORE_SRC / "pebble_runtime.c", rt_obj, gen_dir)
            self.assertEqual(rt_res.returncode, 0, f"pebble_runtime.c compile failed:\n{rt_res.stderr}")
            rt_undef = {
                line.split()[-1]
                for line in subprocess.check_output(["llvm-nm", "--undefined-only", str(rt_obj)], text=True).splitlines()
                if line.split()
            }
            for prefix in ("pebble_pdc", "pebble_anim", "pebble_ui_composite"):
                for suffix in ("reset", "deinit", "register_syscalls"):
                    sym = f"{prefix}_{suffix}"
                    self.assertIn(sym, rt_undef, f"pebble_runtime.c must invoke {sym}")

    def test_public_graphics_stroke_width_zero_clamp_preserved_end_to_end(self) -> None:
        """Public graphics_context_set_stroke_width(ctx, 0) continues to clamp to 1 px for Watchapps."""
        app_c = """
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
extern void graphics_draw_circle(GContext *ctx, GPoint p, uint16_t radius);
extern void graphics_fill_circle(GContext *ctx, GPoint p, uint16_t radius);
extern void app_event_loop(void);

static void on_draw(Layer *layer, GContext *ctx) {
    (void)layer;
    GColor8 red = { .argb = 0xF0u };
    GColor8 green = { .argb = 0xCCu };
    GColor8 blue = { .argb = 0xC3u };

    graphics_context_set_stroke_width(ctx, 0u);
    graphics_context_set_stroke_color(ctx, red);
    graphics_draw_line(ctx, (GPoint){10, 20}, (GPoint){50, 20});

    graphics_context_set_stroke_color(ctx, green);
    graphics_draw_circle(ctx, (GPoint){90, 90}, 20u);

    graphics_context_set_fill_color(ctx, blue);
    graphics_fill_circle(ctx, (GPoint){140, 90}, 10u);
}

static void on_load(Window *w) {
    layer_set_update_proc(window_get_root_layer(w), on_draw);
}

int main(void) {
    Window *w = window_create();
    GColor8 black = { .argb = 0xC0u };
    window_set_background_color(w, black);
    WindowHandlers h = { .load = on_load };
    window_set_window_handlers(w, h);
    window_stack_push(w, false);
    app_event_loop();
    window_destroy(w);
    return 0;
}
"""
        app_bin = build_pebble_app_bin(app_c, app_name="SeamGfxCheck")
        frames: list[np.ndarray] = []

        def on_frame(rgb888: bytes) -> None:
            frames.append(np.frombuffer(rgb888, dtype=np.uint8).reshape(256, 256, 3).copy())

        with tempfile.TemporaryDirectory() as tmp:
            pbw_path = pathlib.Path(tmp) / "seam_gfx.pbw"
            with zipfile.ZipFile(pbw_path, "w") as zf:
                zf.writestr("chalk/pebble-app.bin", app_bin)

            sess = PebbleRunnerSession(
                pbw_path,
                on_frame=on_frame,
                options=RunnerOptions(platform="chalk", max_frames=1, trace=True),
                runner_bin=RUNNER_BIN,
            )
            summary = sess.run()
            self.assertEqual(summary.returncode, 0, summary.stderr)
            self.assertIn("App exited cleanly (rc=0,", summary.stderr)
            self.assertNotIn("(stub)", summary.stderr)
            self.assertEqual(len(frames), 1)
            fb = frames[0]
            # Chalk offset is (+38, +38); line at (30, 20) must be red despite stroke_width=0.
            self.assertEqual(tuple(int(v) for v in fb[38 + 20, 38 + 30]), (255, 0, 0))
            # Circle outline at (90 + 20, 90) must be green despite stroke_width=0.
            self.assertEqual(tuple(int(v) for v in fb[38 + 90, 38 + 110]), (0, 255, 0))
            # Filled circle center at (140, 90) must be blue.
            self.assertEqual(tuple(int(v) for v in fb[38 + 90, 38 + 140]), (0, 0, 255))


if __name__ == "__main__":
    unittest.main()
