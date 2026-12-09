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
        """pebble_res and pebble_persist degrade safely on alloc_data OOM and free cleanly on deinit."""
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

const pebble_hal_t *pebble_rt_hal(void) { return g_test_hal; }
void pebble_rt_record_syscall(uint32_t slot, bool implemented) { (void)slot; (void)implemented; }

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

    pebble_hal_t hal;
    pebble_memset_bytes(&hal, 0u, sizeof(hal));
    hal.read_resource = fake_read_res;
    hal.log = fake_log;
    g_test_hal = &hal;

    void *table[PEBBLE_SYSCALL_TABLE_SLOTS];
    pebble_memset_bytes(table, 0u, sizeof(table));
    pebble_res_register_syscalls(table);
    pebble_persist_register_syscalls(table);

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
    if (g_error_logs != 2) return 1;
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
    pebble_persist_deinit();
    pebble_res_deinit();

    /* 2) Repeated normal run/deinit cycles: exact alloc/free balance, 0 leaked bytes */
    g_fail_alloc = false;
    for (int cycle = 0; cycle < 3; ++cycle) {
        g_pool_pos = 0u;
        pebble_res_reset(&hal);
        pebble_persist_reset(&hal);
        if (p_res_get(1u) == NULL) return 20 + cycle;
        if (p_write_int(7u, 99 + cycle) != 4) return 30 + cycle;
        if (p_read_int(7u) != 99 + cycle) return 40 + cycle;
        pebble_persist_deinit();
        pebble_res_deinit();
        if (g_live_bytes != 0u) return 50 + cycle;
    }
    if (g_alloc_calls != 8 || g_free_calls != 6) return 60;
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
