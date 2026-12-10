"""Tests for Ticket #5: Zephyr RTOS HAL module, Cortex-M55 hard-float compilation, BSS budget, and QEMU/Halo gates."""

from __future__ import annotations

import os
import pathlib
import subprocess
import tempfile
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
CORE_INCLUDE = REPO_ROOT / "runtime" / "core" / "include"
CORE_SRC = REPO_ROOT / "runtime" / "core" / "src"
ZEPHYR_HAL_DIR = REPO_ROOT / "runtime" / "hal" / "zephyr"
GEN_SYSCALL_SCRIPT = REPO_ROOT / "tools" / "gen_syscall_table.py"
GEN_EMBEDDED_SCRIPT = REPO_ROOT / "tools" / "gen_embedded_pbw.py"
LIBPEBBLE = REPO_ROOT / "third_party" / "pebble_sdk" / "libpebble.a"
TEST_PBW = REPO_ROOT / "tests" / "fixtures" / "test-app.pbw"


class ZephyrCortexM55GateTests(unittest.TestCase):
    def test_zephyr_module_descriptor_points_to_existing_build_files(self) -> None:
        """zephyr/module.yml resolves to real CMakeLists.txt, Kconfig, HAL sources, and QEMU app."""
        module_yml = (REPO_ROOT / "zephyr" / "module.yml").read_text(encoding="utf-8")
        kv: dict[str, str] = {}
        for line in module_yml.splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or ":" not in stripped:
                continue
            key, val = stripped.split(":", 1)
            if val.strip():
                kv[key.strip()] = val.strip()

        self.assertEqual(kv.get("name"), "pebble_compat")
        cmake_dir = REPO_ROOT / kv["cmake"]
        kconfig_path = REPO_ROOT / kv["kconfig"]
        self.assertTrue((cmake_dir / "CMakeLists.txt").is_file())
        self.assertTrue(kconfig_path.is_file())
        self.assertTrue((cmake_dir / "include" / "pebble_hal_zephyr.h").is_file())
        self.assertTrue((cmake_dir / "pebble_hal_zephyr.c").is_file())
        self.assertTrue((cmake_dir / "qemu_app" / "CMakeLists.txt").is_file())

        cmake_txt = (cmake_dir / "CMakeLists.txt").read_text(encoding="utf-8")
        for core_c in sorted(CORE_SRC.glob("*.c")):
            self.assertIn(
                core_c.name,
                cmake_txt,
                f"core source {core_c.name} missing from {cmake_dir / 'CMakeLists.txt'}",
            )

    def test_embedded_pbw_generator_produces_valid_c_header_for_test_app(self) -> None:
        """tools/gen_embedded_pbw.py embeds unmodified test-app.pbw binary + .pbpack for Zephyr QEMU."""
        with tempfile.TemporaryDirectory() as tmp:
            out_hdr = pathlib.Path(tmp) / "pebble_embedded_pbw.h"
            proc = subprocess.run(
                [
                    "python3",
                    str(GEN_EMBEDDED_SCRIPT),
                    "--pbw",
                    str(TEST_PBW),
                    "--out",
                    str(out_hdr),
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, f"gen_embedded_pbw.py failed:\n{proc.stderr}")
            text = out_hdr.read_text(encoding="utf-8")
            self.assertIn("#define PEBBLE_EMBEDDED_PLATFORM PEBBLE_PLATFORM_CHALK", text)
            self.assertIn("g_embedded_pbw_bin[4300]", text)
            self.assertIn("g_embedded_pbw_res[26588]", text)

    def test_core_compiles_for_cortex_m55_hard_float_within_halo_static_ram_budget(self) -> None:
        """All pebble_compat core C sources compile for Cortex-M55 hard-float and keep static BSS < 8 KB."""
        res_dir = subprocess.check_output(["clang", "-print-resource-dir"], text=True).strip()
        freestanding_inc = pathlib.Path(res_dir) / "include"

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = pathlib.Path(tmp)
            gen_dir = tmp_path / "gen"
            subprocess.run(
                ["python3", str(GEN_SYSCALL_SCRIPT), "--lib", str(LIBPEBBLE), "--out-dir", str(gen_dir)],
                check=True,
                capture_output=True,
                text=True,
            )

            all_sources = sorted(CORE_SRC.glob("*.c")) + [gen_dir / "pebble_syscall_table_gen.c"]
            objs: list[pathlib.Path] = []
            for src in all_sources:
                obj = tmp_path / f"{src.stem}.o"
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
                        str(obj),
                    ],
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(
                    proc.returncode,
                    0,
                    f"{src.name} failed Cortex-M55 hard-float build:\n{proc.stderr}",
                )
                objs.append(obj)

            # Halo firmware v0.8.34 (--sysbuild) has ~17.8 KB remaining in static 856 KB DTCM RAM;
            # enforce < 8 KB total BSS+data so >= ~10 KB stays free for BLE ring buffers & upstream headroom.
            size_out = subprocess.check_output(["llvm-size", *[str(o) for o in objs]], text=True)
            total_ram = 0
            for line in size_out.splitlines()[1:]:
                parts = line.split()
                if len(parts) >= 4:
                    total_ram += int(parts[1]) + int(parts[2])  # data + bss
            self.assertLess(
                total_ram,
                8 * 1024,
                f"core static data+bss ({total_ram} B) exceeds Halo firmware 8 KB static RAM budget",
            )

    def test_transient_res_and_persist_oom_and_deinit_balance(self) -> None:
        """pebble_res, pebble_persist, and pebble_font degrade safely on alloc_data OOM and free cleanly on deinit."""
        res_dir = subprocess.check_output(["clang", "-print-resource-dir"], text=True).strip()
        freestanding_inc = pathlib.Path(res_dir) / "include"
        posix_hal_dir = REPO_ROOT / "runtime" / "hal" / "posix_arm"

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = pathlib.Path(tmp)
            gen_dir = tmp_path / "gen"
            subprocess.run(
                ["python3", str(GEN_SYSCALL_SCRIPT), "--lib", str(LIBPEBBLE), "--out-dir", str(gen_dir)],
                check=True,
                capture_output=True,
                text=True,
            )
            harness_c = tmp_path / "test_transient_oom.c"
            harness_c.write_text(
                r"""
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "pebble_internal.h"
#include "pebble_syscall_table_gen.h"

static const pebble_hal_t *g_test_hal;
static uint8_t g_pool[65536];
static size_t g_pool_pos;
static int g_alloc_calls;
static int g_free_calls;
static size_t g_live_bytes;
static bool g_fail_alloc;
static int g_error_logs;
static int g_syscall_calls;

const pebble_hal_t *pebble_rt_hal(void) { return g_test_hal; }
void pebble_rt_record_syscall(uint32_t slot, bool implemented) {
    (void)slot;
    (void)implemented;
    g_syscall_calls++;
}

pebble_gcolor8_t pebble_gfx_get_text_color(const pebble_gcontext_t *ctx) {
    (void)ctx;
    pebble_gcolor8_t c = {0xFFu};
    return c;
}
pebble_grect_t pebble_gfx_push_box_clip(pebble_gcontext_t *ctx, pebble_grect_t local_box) {
    (void)ctx;
    return local_box;
}
void pebble_gfx_restore_clip(pebble_gcontext_t *ctx, pebble_grect_t saved_clip) {
    (void)ctx;
    (void)saved_clip;
}
void pebble_gfx_plot_local(const pebble_gcontext_t *ctx, int32_t x, int32_t y, uint8_t argb) {
    (void)ctx;
    (void)x;
    (void)y;
    (void)argb;
}

void *pebble_rt_alloc_data(size_t size) {
    g_alloc_calls++;
    if (g_fail_alloc || size == 0u) return NULL;
    size_t aligned = (size + 7u) & ~(size_t)7u;
    if (g_pool_pos + aligned > sizeof(g_pool)) return NULL;
    void *p = &g_pool[g_pool_pos];
    g_pool_pos += aligned;
    pebble_memset_bytes(p, 0u, size);
    g_live_bytes += size;
    return p;
}

void pebble_rt_free_data(void *ptr, size_t size) {
    if (!ptr) return;
    g_free_calls++;
    g_live_bytes -= size;
}

static uint8_t g_fake_pbpack[12 + 16];
static size_t fake_read_res(void *ctx, uint32_t offset, void *dst, size_t len) {
    (void)ctx;
    if (offset >= sizeof(g_fake_pbpack)) return 0u;
    size_t avail = sizeof(g_fake_pbpack) - offset;
    size_t n = len < avail ? len : avail;
    pebble_memcpy_bytes(dst, g_fake_pbpack + offset, n);
    return n;
}

/* Minimal valid PSFP v1 pack containing 1 entry ("GOTHIC_14") with a 1-glyph PFO v3 blob ('A'). */
static uint8_t g_fake_psfp[12 + 40 + 25];
static size_t fake_read_sysfont(void *ctx, uint32_t offset, void *dst, size_t len) {
    (void)ctx;
    if (offset >= sizeof(g_fake_psfp)) return 0u;
    size_t avail = sizeof(g_fake_psfp) - offset;
    size_t n = len < avail ? len : avail;
    pebble_memcpy_bytes(dst, g_fake_psfp + offset, n);
    return n;
}

static void fake_log(void *ctx, pebble_hal_log_level_t level, const char *msg) {
    (void)ctx;
    (void)msg;
    if (level == PEBBLE_HAL_LOG_ERROR) g_error_logs++;
}

int runner_main(int argc, char **argv) {
    (void)argc;
    (void)argv;
    pebble_memset_bytes(g_fake_pbpack, 0u, sizeof(g_fake_pbpack));
    g_fake_pbpack[0] = 1u;   /* num_files = 1 */
    g_fake_pbpack[12] = 1u;  /* entry[0].resource_id = 1 */

    pebble_memset_bytes(g_fake_psfp, 0u, sizeof(g_fake_psfp));
    g_fake_psfp[0] = 'P'; g_fake_psfp[1] = 'S'; g_fake_psfp[2] = 'F'; g_fake_psfp[3] = 'P';
    g_fake_psfp[4] = 1u;     /* version = 1 */
    g_fake_psfp[6] = 1u;     /* entry_count = 1 */
    pebble_memcpy_bytes(g_fake_psfp + 12, "GOTHIC_14", 10u);
    g_fake_psfp[12 + 32] = 52u; /* offset = 52 */
    g_fake_psfp[12 + 36] = 25u; /* length = 25 */
    /* PFO v3 blob at offset 52: max_h=14, 1 glyph ('A'), ht_size=1, cp_bytes=2, hdr_size=10, feat=OFFSET_16 */
    uint8_t *pfo = g_fake_psfp + 52;
    pfo[0] = 3u; pfo[1] = 14u; pfo[2] = 1u; pfo[3] = 0u;
    pfo[4] = 0xAFu; pfo[5] = 0x25u;
    pfo[6] = 1u; pfo[7] = 2u; pfo[8] = 10u; pfo[9] = 0x01u;
    /* hash table (4B at +10): hash_val=0, count=1, bucket_off=0 */
    pfo[10] = 0u; pfo[11] = 1u; pfo[12] = 0u; pfo[13] = 0u;
    /* offset table (4B at +14): cp='A'(0x0041), glyph_off=0 */
    pfo[14] = 'A'; pfo[15] = 0u; pfo[16] = 0u; pfo[17] = 0u;
    /* glyph header (5B at +18): w=4, h=4, off_l=0, off_t=1, adv=7 + 2B bitmap */
    pfo[18] = 4u; pfo[19] = 4u; pfo[20] = 0u; pfo[21] = 1u; pfo[22] = 7u;
    pfo[23] = 0xFFu; pfo[24] = 0xFFu;

    pebble_hal_t hal;
    pebble_memset_bytes(&hal, 0u, sizeof(hal));
    hal.read_resource = fake_read_res;
    hal.read_system_font = fake_read_sysfont;
    hal.log = fake_log;
    g_test_hal = &hal;

    void *table[PEBBLE_SYSCALL_TABLE_SLOTS];
    pebble_memset_bytes(table, 0u, sizeof(table));
    pebble_res_register_syscalls(table);
    pebble_persist_register_syscalls(table);
    pebble_font_register_syscalls(table);

    typedef void *(*res_get_fn)(uint32_t);
    typedef size_t (*res_size_fn)(void *);
    typedef bool (*persist_exists_fn)(uint32_t);
    typedef int32_t (*persist_get_size_fn)(uint32_t);
    typedef int32_t (*persist_read_int_fn)(uint32_t);
    typedef bool (*persist_read_bool_fn)(uint32_t);
    typedef int32_t (*persist_read_data_fn)(uint32_t, void *, size_t);
    typedef int32_t (*persist_read_str_fn)(uint32_t, char *, size_t);
    typedef int32_t (*persist_write_int_fn)(uint32_t, int32_t);
    typedef int32_t (*persist_delete_fn)(uint32_t);

    res_get_fn p_res_get = (res_get_fn)table[PEBBLE_SYS_RESOURCE_GET_HANDLE];
    res_size_fn p_res_size = (res_size_fn)table[PEBBLE_SYS_RESOURCE_SIZE];
    persist_exists_fn p_exists = (persist_exists_fn)table[PEBBLE_SYS_PERSIST_EXISTS];
    persist_get_size_fn p_get_size = (persist_get_size_fn)table[PEBBLE_SYS_PERSIST_GET_SIZE];
    persist_read_int_fn p_read_int = (persist_read_int_fn)table[PEBBLE_SYS_PERSIST_READ_INT];
    persist_read_bool_fn p_read_bool = (persist_read_bool_fn)table[PEBBLE_SYS_PERSIST_READ_BOOL];
    persist_read_data_fn p_read_data = (persist_read_data_fn)table[PEBBLE_SYS_PERSIST_READ_DATA];
    persist_read_str_fn p_read_str = (persist_read_str_fn)table[PEBBLE_SYS_PERSIST_READ_STRING];
    persist_write_int_fn p_write_int = (persist_write_int_fn)table[PEBBLE_SYS_PERSIST_WRITE_INT];
    persist_delete_fn p_delete = (persist_delete_fn)table[PEBBLE_SYS_PERSIST_DELETE];

    /* 1) OOM path: graceful degradation + logged errors, zero crashes */
    g_fail_alloc = true;
    pebble_res_reset(&hal);
    pebble_persist_reset(&hal);
    pebble_font_reset(&hal);
    if (g_error_logs != 3) return 1;
    if (p_res_get(1u) != NULL) return 2;
    if (p_res_size(NULL) != 0u) return 3;
    if (p_exists(42u)) return 4;
    if (p_read_bool(42u)) return 5;
    if (p_read_int(42u) != 0) return 6;
    if (p_get_size(42u) != PEBBLE_E_OUT_OF_MEMORY) return 7;
    uint8_t buf[8];
    char sbuf[8];
    if (p_read_data(42u, buf, sizeof(buf)) != PEBBLE_E_OUT_OF_MEMORY) return 8;
    if (p_read_str(42u, sbuf, sizeof(sbuf)) != PEBBLE_E_OUT_OF_MEMORY) return 9;
    if (p_write_int(42u, 123) != PEBBLE_E_OUT_OF_MEMORY) return 10;
    if (p_delete(42u) != PEBBLE_E_OUT_OF_MEMORY) return 11;
    int syscalls_before = g_syscall_calls;
    pebble_gfont_t oom_font = pebble_font_get_system("RESOURCE_ID_GOTHIC_14");
    if (g_syscall_calls != syscalls_before) return 12;
    if ((uintptr_t)oom_font != (uintptr_t)PEBBLE_FONT_SCALE_1X) return 13;
    pebble_gsize_t oom_sz = pebble_font_measure_text("AA", oom_font, (pebble_grect_t){{0, 0}, {100, 100}});
    if (oom_sz.h != 10 || oom_sz.w <= 0) return 14;
    pebble_font_deinit();
    pebble_persist_deinit();
    pebble_res_deinit();
    if (g_live_bytes != 0u) return 15;

    /* 2) Repeated normal run/deinit cycles: exact alloc/free balance, 0 leaked bytes */
    g_fail_alloc = false;
    for (int cycle = 0; cycle < 3; ++cycle) {
        g_pool_pos = 0u;
        pebble_res_reset(&hal);
        pebble_persist_reset(&hal);
        pebble_font_reset(&hal);
        if (p_res_get(1u) == NULL) return 20 + cycle;
        if (p_write_int(7u, 99 + cycle) != 4) return 30 + cycle;
        if (p_read_int(7u) != 99 + cycle) return 40 + cycle;
        syscalls_before = g_syscall_calls;
        pebble_gfont_t f1 = pebble_font_get_system("RESOURCE_ID_GOTHIC_14");
        pebble_gfont_t f2 = pebble_font_get_system("RESOURCE_ID_FONT_FALLBACK");
        if (g_syscall_calls != syscalls_before) return 45 + cycle;
        if (f1 != f2 || (uintptr_t)f1 <= 3u) return 48 + cycle;
        pebble_gsize_t sz = pebble_font_measure_text("AA", f1, (pebble_grect_t){{0, 0}, {100, 100}});
        if (sz.w != 14 || sz.h != 14) return 55 + cycle;
        pebble_font_deinit();
        pebble_persist_deinit();
        pebble_res_deinit();
        if (g_live_bytes != 0u) return 60 + cycle;
    }
    if (g_alloc_calls != 12 || g_free_calls != 9) return 70;
    return 0;
}
""",
                encoding="utf-8",
            )
            bin_path = tmp_path / "test_transient_oom"
            arm_cflags = [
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
                "-O2",
                "-Wall",
                "-Wextra",
                "-Werror",
                "-I",
                str(CORE_INCLUDE),
                "-I",
                str(gen_dir),
            ]
            objs: list[pathlib.Path] = []
            for src in [
                posix_hal_dir / "linux_arm_start.S",
                posix_hal_dir / "freestanding_rt.c",
                CORE_SRC / "pebble_res.c",
                CORE_SRC / "pebble_persist.c",
                CORE_SRC / "pebble_font.c",
                CORE_SRC / "pebble_font_dogica.c",
                harness_c,
            ]:
                obj = tmp_path / f"{src.stem}.o"
                cmd = (
                    ["clang", "--target=arm-linux-gnueabihf", "-march=armv7ve", "-mthumb", "-c", str(src), "-o", str(obj)]
                    if src.suffix == ".S"
                    else [*arm_cflags, "-c", str(src), "-o", str(obj)]
                )
                comp = subprocess.run(cmd, capture_output=True, text=True)
                self.assertEqual(comp.returncode, 0, f"{src.name} compile failed:\n{comp.stderr}")
                objs.append(obj)

            link = subprocess.run(
                [
                    "clang",
                    "--target=arm-linux-gnueabihf",
                    "-fuse-ld=lld",
                    "-nostdlib",
                    "-static",
                    *[str(o) for o in objs],
                    "-o",
                    str(bin_path),
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(link.returncode, 0, f"OOM harness link failed:\n{link.stderr}")
            run = subprocess.run(["qemu-arm-static", str(bin_path)], capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, f"OOM harness failed with rc={run.returncode}:\n{run.stderr}")

    def test_zephyr_kconfig_exposes_system_fonts_path(self) -> None:
        """runtime/hal/zephyr/Kconfig defines CONFIG_PEBBLE_COMPAT_SYSTEM_FONTS_PATH with default /lfs path."""
        kconfig = (ZEPHYR_HAL_DIR / "Kconfig").read_text(encoding="utf-8")
        lines = kconfig.splitlines()
        block: list[str] = []
        in_block = False
        for line in lines:
            stripped = line.strip()
            if stripped == "config PEBBLE_COMPAT_SYSTEM_FONTS_PATH":
                in_block = True
                continue
            if in_block:
                if stripped and not line.startswith(("\t", " ")):
                    break
                block.append(stripped)

        self.assertTrue(block, "config PEBBLE_COMPAT_SYSTEM_FONTS_PATH missing from runtime/hal/zephyr/Kconfig")
        self.assertTrue(
            any(line.startswith("string") for line in block),
            f"PEBBLE_COMPAT_SYSTEM_FONTS_PATH must be a Kconfig string option; got: {block}",
        )
        self.assertIn(
            'default "/lfs/pebble_system_fonts.psfp"',
            block,
            f"PEBBLE_COMPAT_SYSTEM_FONTS_PATH must default to /lfs/pebble_system_fonts.psfp; got: {block}",
        )

    def test_zephyr_hal_system_font_precedence_and_silent_fallback(self) -> None:
        """pebble_hal_zephyr wires read_system_font with buf > path > Kconfig precedence and silent 0-byte fallback."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = pathlib.Path(tmp)
            stub_inc = tmp_path / "stubs"
            (stub_inc / "zephyr" / "logging").mkdir(parents=True)
            (stub_inc / "zephyr" / "fs").mkdir(parents=True)
            (stub_inc / "halo").mkdir(parents=True)

            (stub_inc / "zephyr" / "kernel.h").write_text(
                r"""
#ifndef STUB_ZEPHYR_KERNEL_H
#define STUB_ZEPHYR_KERNEL_H
#include <stddef.h>
#include <stdint.h>
#include <sys/types.h>
#define ARG_UNUSED(x) (void)(x)
#define K_NO_WAIT 0
#define K_MSEC(ms) (ms)
struct k_msgq { int dummy; };
struct k_timer { void *user_data; };
struct k_sem { int count; };
static inline int64_t k_uptime_get(void) { return 0; }
static inline void k_msgq_init(struct k_msgq *q, char *b, size_t s, uint32_t m) {
    (void)q; (void)b; (void)s; (void)m;
}
static inline int k_msgq_get(struct k_msgq *q, void *d, int t) { (void)q; (void)d; (void)t; return -1; }
static inline int k_msgq_put(struct k_msgq *q, const void *d, int t) { (void)q; (void)d; (void)t; return 0; }
static inline void k_msgq_purge(struct k_msgq *q) { (void)q; }
static inline void k_sem_init(struct k_sem *s, unsigned int i, unsigned int l) { (void)s; (void)i; (void)l; }
static inline int k_sem_take(struct k_sem *s, int t) { (void)s; (void)t; return -1; }
static inline void k_sem_give(struct k_sem *s) { (void)s; }
static inline void k_timer_init(struct k_timer *t, void (*e)(struct k_timer *), void (*s)(struct k_timer *)) {
    (void)t; (void)e; (void)s;
}
static inline void k_timer_user_data_set(struct k_timer *t, void *d) { t->user_data = d; }
static inline void *k_timer_user_data_get(const struct k_timer *t) { return t->user_data; }
static inline void k_timer_start(struct k_timer *t, int d, int p) { (void)t; (void)d; (void)p; }
static inline void k_timer_stop(struct k_timer *t) { (void)t; }
#endif
""",
                encoding="utf-8",
            )
            (stub_inc / "zephyr" / "logging" / "log.h").write_text(
                r"""
#ifndef STUB_ZEPHYR_LOG_H
#define STUB_ZEPHYR_LOG_H
extern int g_stub_warn_or_err_logs;
#define LOG_MODULE_REGISTER(name, level) static const int g_stub_log_##name = (level)
#define LOG_DBG(...) do { (void)g_stub_log_pebble_compat; } while (0)
#define LOG_INF(...) do { (void)g_stub_log_pebble_compat; } while (0)
#define LOG_WRN(...) do { g_stub_warn_or_err_logs++; } while (0)
#define LOG_ERR(...) do { g_stub_warn_or_err_logs++; } while (0)
#endif
""",
                encoding="utf-8",
            )
            (stub_inc / "zephyr" / "cache.h").write_text("#ifndef STUB_CACHE_H\n#define STUB_CACHE_H\n#endif\n", encoding="utf-8")
            (stub_inc / "halo" / "mem_manager.h").write_text(
                r"""
#ifndef STUB_HALO_MEM_H
#define STUB_HALO_MEM_H
#include <stddef.h>
#define HALO_MEM_REGION_AUTO 0
static inline void *halo_malloc(size_t size, int region) { (void)size; (void)region; return NULL; }
static inline void halo_free(void *ptr) { (void)ptr; }
#endif
""",
                encoding="utf-8",
            )
            (stub_inc / "zephyr" / "fs" / "fs.h").write_text(
                r"""
#ifndef STUB_ZEPHYR_FS_H
#define STUB_ZEPHYR_FS_H
#include <stddef.h>
#include <stdint.h>
#include <sys/types.h>
#define FS_O_READ 1
#define FS_O_WRITE 2
#define FS_O_CREATE 4
#define FS_SEEK_SET 0
struct fs_file_t {
    const uint8_t *data;
    size_t len;
    size_t pos;
};
void fs_file_t_init(struct fs_file_t *zfp);
int fs_open(struct fs_file_t *zfp, const char *file_name, int flags);
int fs_seek(struct fs_file_t *zfp, off_t offset, int whence);
ssize_t fs_read(struct fs_file_t *zfp, void *ptr, size_t size);
ssize_t fs_write(struct fs_file_t *zfp, const void *ptr, size_t size);
int fs_truncate(struct fs_file_t *zfp, off_t length);
int fs_close(struct fs_file_t *zfp);
int fs_rename(const char *from, const char *to);
int fs_unlink(const char *path);
#endif
""",
                encoding="utf-8",
            )

            harness_c = tmp_path / "test_zephyr_sysfont.c"
            harness_c.write_text(
                r"""
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>

#include <zephyr/fs/fs.h>
#include "pebble_hal_zephyr.h"

int g_stub_warn_or_err_logs = 0;
static int g_fs_open_calls = 0;
static char g_last_open_path[128];
static bool g_default_lfs_present = false;

static const uint8_t k_default_lfs_pack[] = "PSFP_DEFAULT_LFS_BYTES";
static const uint8_t k_custom_lfs_pack[] = "PSFP_CUSTOM_PATH_BYTES";
static const uint8_t k_res_lfs_pack[] = "PBPACK_RESOURCE_BYTES";
static const uint8_t k_mem_pack[] = "PSFP_MEM_BUF_BYTES";

void pebble_epoch_to_wall_time(int64_t unix_sec, pebble_hal_wall_time_t *out) {
    (void)unix_sec;
    memset(out, 0, sizeof(*out));
}

void fs_file_t_init(struct fs_file_t *zfp) {
    memset(zfp, 0, sizeof(*zfp));
}

int fs_open(struct fs_file_t *zfp, const char *file_name, int flags) {
    (void)flags;
    g_fs_open_calls++;
    strncpy(g_last_open_path, file_name, sizeof(g_last_open_path) - 1u);
    g_last_open_path[sizeof(g_last_open_path) - 1u] = '\0';
    if (strcmp(file_name, "/lfs/pebble_system_fonts.psfp") == 0) {
        if (!g_default_lfs_present) return -2;
        zfp->data = k_default_lfs_pack;
        zfp->len = sizeof(k_default_lfs_pack) - 1u;
        zfp->pos = 0u;
        return 0;
    }
    if (strcmp(file_name, "/lfs/custom_fonts.psfp") == 0) {
        zfp->data = k_custom_lfs_pack;
        zfp->len = sizeof(k_custom_lfs_pack) - 1u;
        zfp->pos = 0u;
        return 0;
    }
    if (strcmp(file_name, "/lfs/app.pbpack") == 0) {
        zfp->data = k_res_lfs_pack;
        zfp->len = sizeof(k_res_lfs_pack) - 1u;
        zfp->pos = 0u;
        return 0;
    }
    return -2;
}

int fs_seek(struct fs_file_t *zfp, off_t offset, int whence) {
    (void)whence;
    if (offset < 0 || (size_t)offset > zfp->len) return -22;
    zfp->pos = (size_t)offset;
    return 0;
}

ssize_t fs_read(struct fs_file_t *zfp, void *ptr, size_t size) {
    if (zfp->pos >= zfp->len) return 0;
    size_t avail = zfp->len - zfp->pos;
    size_t n = size < avail ? size : avail;
    memcpy(ptr, zfp->data + zfp->pos, n);
    zfp->pos += n;
    return (ssize_t)n;
}

ssize_t fs_write(struct fs_file_t *zfp, const void *ptr, size_t size) {
    (void)zfp; (void)ptr; (void)size; return -1;
}
int fs_truncate(struct fs_file_t *zfp, off_t length) { (void)zfp; (void)length; return -1; }
int fs_close(struct fs_file_t *zfp) { (void)zfp; return 0; }
int fs_rename(const char *from, const char *to) { (void)from; (void)to; return -1; }
int fs_unlink(const char *path) { (void)path; return -1; }

int main(void) {
    pebble_hal_t hal;
    pebble_zephyr_ctx_t ctx;
    uint8_t out[64];

    /* 1) Missing default LittleFS file -> silent 0-byte read, zero warn/error logs. */
    pebble_zephyr_config_t cfg = {0};
    pebble_zephyr_hal_init(&hal, &ctx, &cfg);
    if (hal.read_system_font == NULL) return 1;
    g_fs_open_calls = 0;
    g_stub_warn_or_err_logs = 0;
    size_t n = hal.read_system_font(hal.ctx, 0u, out, 12u);
#if defined(TEST_EMPTY_KCONFIG_PATH)
    if (n != 0u || g_fs_open_calls != 0 || g_stub_warn_or_err_logs != 0) return 2;
    /* In-memory override still works even when Kconfig default path is empty. */
    cfg.system_font_buf = k_mem_pack;
    cfg.system_font_len = sizeof(k_mem_pack) - 1u;
    pebble_zephyr_hal_init(&hal, &ctx, &cfg);
    n = hal.read_system_font(hal.ctx, 0u, out, 4u);
    if (n != 4u || memcmp(out, "PSFP", 4u) != 0 || g_fs_open_calls != 0) return 3;
    pebble_zephyr_hal_deinit(&ctx);
    return 0;
#else
    if (n != 0u || g_fs_open_calls != 1 || g_stub_warn_or_err_logs != 0) return 2;
    if (strcmp(g_last_open_path, "/lfs/pebble_system_fonts.psfp") != 0) return 3;

    /* 2) Present default LittleFS file -> reads from Kconfig default path at offset. */
    g_default_lfs_present = true;
    memset(out, 0, sizeof(out));
    n = hal.read_system_font(hal.ctx, 5u, out, 7u);
    if (n != 7u || memcmp(out, "DEFAULT", 7u) != 0) return 4;

    /* 3) Empty cfg.system_font_path falls through to Kconfig default path. */
    cfg.system_font_path = "";
    pebble_zephyr_hal_init(&hal, &ctx, &cfg);
    memset(out, 0, sizeof(out));
    n = hal.read_system_font(hal.ctx, 0u, out, 4u);
    if (n != 4u || memcmp(out, "PSFP", 4u) != 0) return 5;

    /* 4) Explicit cfg.system_font_path overrides Kconfig default. */
    cfg.system_font_path = "/lfs/custom_fonts.psfp";
    pebble_zephyr_hal_init(&hal, &ctx, &cfg);
    memset(out, 0, sizeof(out));
    n = hal.read_system_font(hal.ctx, 5u, out, 6u);
    if (n != 6u || memcmp(out, "CUSTOM", 6u) != 0) return 6;

    /* 5) cfg.system_font_buf with len == 0 falls through to system_font_path. */
    cfg.system_font_buf = k_mem_pack;
    cfg.system_font_len = 0u;
    pebble_zephyr_hal_init(&hal, &ctx, &cfg);
    memset(out, 0, sizeof(out));
    n = hal.read_system_font(hal.ctx, 5u, out, 6u);
    if (n != 6u || memcmp(out, "CUSTOM", 6u) != 0) return 7;

    /* 6) cfg.system_font_buf with len > 0 takes precedence over path & Kconfig; clamps and handles EOF. */
    cfg.system_font_buf = k_mem_pack;
    cfg.system_font_len = sizeof(k_mem_pack) - 1u;
    pebble_zephyr_hal_init(&hal, &ctx, &cfg);
    g_fs_open_calls = 0;
    memset(out, 0, sizeof(out));
    n = hal.read_system_font(hal.ctx, 5u, out, 32u);
    if (g_fs_open_calls != 0) return 8;
    if (n != 13u || memcmp(out, "MEM_BUF_BYTES", 13u) != 0) return 9;
    if (hal.read_system_font(hal.ctx, 100u, out, 4u) != 0u) return 10;

    /* 7) Shared helper regression check: read_resource works for both buf and LittleFS path. */
    cfg.resource_path = "/lfs/app.pbpack";
    cfg.resource_buf = NULL;
    cfg.resource_len = 0u;
    pebble_zephyr_hal_init(&hal, &ctx, &cfg);
    memset(out, 0, sizeof(out));
    n = hal.read_resource(hal.ctx, 7u, out, 8u);
    if (n != 8u || memcmp(out, "RESOURCE", 8u) != 0) return 11;

    cfg.resource_buf = k_mem_pack;
    cfg.resource_len = 4u;
    pebble_zephyr_hal_init(&hal, &ctx, &cfg);
    memset(out, 0, sizeof(out));
    n = hal.read_resource(hal.ctx, 0u, out, 8u);
    if (n != 4u || memcmp(out, "PSFP", 4u) != 0) return 12;

    if (g_stub_warn_or_err_logs != 0) return 13;
    pebble_zephyr_hal_deinit(&ctx);
    return 0;
#endif
}
""",
                encoding="utf-8",
            )

            for case_name, extra_defs in [
                (
                    "default_path",
                    ['-DCONFIG_PEBBLE_COMPAT_SYSTEM_FONTS_PATH="/lfs/pebble_system_fonts.psfp"'],
                ),
                (
                    "empty_kconfig_path",
                    ['-DCONFIG_PEBBLE_COMPAT_SYSTEM_FONTS_PATH=""', "-DTEST_EMPTY_KCONFIG_PATH=1"],
                ),
            ]:
                bin_path = tmp_path / f"test_zephyr_sysfont_{case_name}"
                comp = subprocess.run(
                    [
                        "clang",
                        "-Wall",
                        "-Wextra",
                        "-Werror",
                        "-O2",
                        "-DCONFIG_FILE_SYSTEM=1",
                        "-DCONFIG_HALO_MEM_MANAGER=1",
                        "-DCONFIG_PEBBLE_COMPAT_EVENT_QUEUE_LEN=16",
                        "-DCONFIG_PEBBLE_COMPAT_LOG_LEVEL=3",
                        *extra_defs,
                        "-I",
                        str(stub_inc),
                        "-I",
                        str(ZEPHYR_HAL_DIR / "include"),
                        "-I",
                        str(CORE_INCLUDE),
                        str(ZEPHYR_HAL_DIR / "pebble_hal_zephyr.c"),
                        str(harness_c),
                        "-o",
                        str(bin_path),
                    ],
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(comp.returncode, 0, f"Zephyr HAL {case_name} compile failed:\n{comp.stderr}")
                run = subprocess.run([str(bin_path)], capture_output=True, text=True)
                self.assertEqual(run.returncode, 0, f"Zephyr HAL {case_name} failed with rc={run.returncode}")

    @unittest.skipUnless(
        os.environ.get("RUN_ZEPHYR_DOCKER_GATE") == "1",
        "Set RUN_ZEPHYR_DOCKER_GATE=1 to run the full Docker Zephyr -b halo & Cortex-M55 QEMU gates",
    )
    def test_zephyr_qemu_and_halo_firmware_docker_gates(self) -> None:
        """Full Docker verification: Cortex-M55 QEMU (mps3_an547) execution + real halo-firmware (-b halo) link."""
        proc = subprocess.run(
            ["bash", str(REPO_ROOT / "tools" / "run_zephyr_gate.sh"), "all"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, f"run_zephyr_gate.sh failed:\n{proc.stdout}\n{proc.stderr}")
        self.assertIn("PEBBLE_QEMU_GATE: PASS", proc.stdout)
        self.assertIn("pebble_runtime_run", proc.stdout)
        self.assertIn("pebble_zephyr_hal_init", proc.stdout)


if __name__ == "__main__":
    unittest.main()
