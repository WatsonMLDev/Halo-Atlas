# Upstream Research: Brilliant Labs `brilliant_sdk` & `halo-firmware` (Dec 2026)

> Primary-source audit comparing Halo-Atlas's current pins and assumptions against upstream `brilliantlabsAR/brilliant_sdk@8d21b81376` (`halo-emulator` v3.0.0) and `brilliantlabsAR/halo-firmware@f4c9bfeaae` (`v0.8.34`, 2026-12-08).
>
> Terminology follows [GLOSSARY.md](../GLOSSARY.md) (`Watchapp`, `Pebble Protocol`, `PebbleKit JS Companion`, `Jump Table`, `PDC`, `AppMessage`, `AppSync`, `AppRunState`, `Dictionary`).

---

## 1. Executive Summary & Pin Comparison

| Component | Halo-Atlas Current Baseline | Upstream Latest (Verified 2026-12-08) | Drift / Impact |
|---|---|---|---|
| `brilliantlabsAR/brilliant_sdk` | `9d17e96` (PR #69, 2026-11-04) | `8d21b81376` (PR #83, 2026-12-03) — **+35 commits** | Major `halo-emulator` bump (`2.3.0` → `3.0.0`); `brilliant_ble`/`brilliant_msg` unchanged |
| `halo-emulator` | `2.3.0` (targets firmware `0.8.12`) | **`3.0.0`** (targets firmware `0.8.34`) | **Low break risk** to our hooks (`_display`, `_lua`, `_event_queue`, `_stop_event`, `_sandbox_dir`, `_build_runtime` intact), but **5 subtle runtime behavioral changes** + major new test capabilities |
| `brilliant-ble` | `3.5.1` (`a05e0cc438`, 2026-10-24) | `3.5.1` (unchanged) | None |
| `brilliant-msg` | `7.3.0` (`373e5f7341`, 2026-10-25) | `7.3.0` (unchanged) | None |
| `brilliant-sdk` (meta) | `1.0.0` | `1.0.0` (unchanged) | None |
| `brilliantlabsAR/halo-firmware` | Pre-`0.8.34` (`FINDINGS.md` standalone baseline: `RAM 852,772 B`, `FLASH 614,204 B`) | **`v0.8.34`** (`f4c9bfeaae`, PR #151, 2026-12-08) | **CRITICAL RAM FINDING**: `v0.8.34` `--sysbuild` uses `858,316–858,324 B / 856 KB` (`18,220–18,228 B` free), so `pebble_compat`'s current `+18,664 B` static `.bss` **overflows RAM by ~440 B** on OTA sysbuild images until `pebble_persist.c`/`pebble_res.c` move to `alloc_data()` |
| `third_party/halo_canvas/` | Vendored snapshot (mtime Nov 23 / Sep 27) | `modules/canvas/` at `f4c9bfeaae` (last touched `6f15c8d1ce`, 2026-10-03) | **Zero drift** — byte-for-byte SHA-256 match on `canvas.c`, `canvas.h`, `Kconfig`, `CMakeLists.txt` |
| `ghcr.io/brilliantlabsar/halo-firmware-ci:latest` | Pre-Dec image (`west.yml` pre-PR #146) | Rebuilt **2026-12-07T14:52Z** (`run 47847009862`, `09e702c4a4`, PR #146) | `Dockerfile.ci` unchanged (`zephyrproject-rtos/ci:v0.26.13`, Zephyr `3.6.0`), but `west.yml` bumped `halo-zephyr-alif` to `8cec81a646` (DSI storm + camera stop fixes) |

---

## 2. Upstream `brilliantlabsAR/brilliant_sdk` Changes Since `9d17e96`

Comparing `9d17e96...8d21b81376` via GitHub API (`35` commits, `36` files touched):

### 2.1 Package-by-Package Breakdown

* **`brilliant-ble` (`3.5.1`)**: **0 commits** since `9d17e96`. Last change was `a05e0cc438` (PR #64, 2026-10-24: macOS write-with-response fallback + Halo windowed ACK-paced `send_message()`).
* **`brilliant-msg` (`7.3.0`)**: **0 commits** since `9d17e96`. Last change was `373e5f7341` (PR #67, 2026-10-25: single-packet photo/audio, non-blocking capture).
* **`halo-emulator` (`2.3.0` → `3.0.0`)**: **All 13 PRs (#71–#83)** landed between 2026-12-02 and 2026-12-03, performing a full function-by-function firmware parity sweep against Halo firmware `0.8.34`:

| PR | Merge SHA | Date | Summary |
|---|---|---|---|
| #71 | `5c9d695a31` | 2026-12-02 | `halo-emulator 2.4.0`: add `frame.memory()` modeling Halo's 344 KB internal + 448 KB ITCM heaps (`stubs/system.py`) |
| #72 | `aac358635b` | 2026-12-02 | Match firmware runtime behavior for errors (`luaL_error` file/line prefix via `_GUARD_LUA`), `pcall`-proof stops/restarts, `halo` global alias, hiding `os`/`io`/`python` globals, resetting stubs & draining `_event_queue` on VM start |
| #74 | `c66e3ac09f` | 2026-12-02 | CI workflow `.github/workflows/python-tests.yml` |
| #73 | `2323211c18` | 2026-12-02 | Audio & LE Audio parity (`frame.bluetooth.le_audio`, `frame.speaker.{stats,invert,le_audio}`, `frame.microphone.{le_audio,aec_tune}`, `frame.sound` `budget`/`gain`, `HaloEmulator.set_bluetooth_connected()`, `set_le_audio_active()`) |
| #75 | `30969835dd` | 2026-12-02 | Add `frame.camera` (`capture`, `image_ready`, `read`, `read_raw`, `power_save`, `is_awake`, `mpix`) + `set_camera_image()` / `inject_camera_capture_error()` |
| #76 | `7239fe3664` | 2026-12-02 | Make `frame.file` (binary mode, `read(n)`, `listdir` Lua array `{name,size,type}`, Zephyr errnos) and `require()` (`<name>.lua` root-only, no stdlib fallback) follow firmware |
| #77 | `8bfadaa129` | 2026-12-02 | Port firmware `canvas.c` shape routines (Liang-Barsky line clip, Bresenham walk, filled circle spans, triangle-only filled polygon, strict integer arg checks, `power_save` initial `True`, RGB888 1:1 scale ignore) into `display.py` |
| #78 | `2e3c8e7d8a` | 2026-12-02 | Add `frame.ancs` (iOS notifications) + `Event(type="ancs")` + phone hooks (`set_ancs_available`, `inject_ancs_notification`, `set_ancs_app_name`, `inject_ancs_error`, `get_ancs_actions`) |
| #79 | `a046abf122` | 2026-12-02 | Bump to **`3.0.0`**; full validation sweep (`stubs/_lua.py`, missing-arg vs `nil` tracking via `_lua.nargs()`, `HARDWARE_VERSION="halo"`, drop `SE_REVISION`, `time.utc()` starts at 0) |
| #80 | `51ab49028d` | 2026-12-02 | **Callback dispatch rewrite**: deliver callbacks on return from any `frame.*` call and via a 1000-instruction Lua count hook (`_HOOK_LUA`), keep VM alive in `_idle()` while callbacks are registered, deliver `frame.sleep()` events on return rather than during sleep |
| #81 | `06410523cb` | 2026-12-03 | Follow firmware `0.8.34` Lua API fixes (named table field/element errors, `set_pan` clamping, `play_async` busy check, LZ4 stored/linked/checksum blocks, ANCS `not_subscribed`/`not_permitted`) |
| #82 | `6dbb9d43bd` | 2026-12-03 | Set `frame.FIRMWARE_VERSION = "0.8.34-emulator"` |
| #83 | `8d21b81376` | 2026-12-03 | Publish `README.md` and project links in `pyproject.toml` |

---

## 3. Impact of `halo-emulator 3.0.0` on Halo-Atlas (`emulator.py` & `cli.py`)

Audited directly against our touchpoints in [python/halo_atlas/emulator.py](../python/halo_atlas/emulator.py) and [python/halo_atlas/cli.py](../python/halo_atlas/cli.py) vs upstream `halo_emulator/src/halo_emulator/{emulator.py,display.py,lua_runtime.py,event_queue.py,stubs/_lua.py,stubs/system.py}`:

### 3.1 Verified Compatible (No Immediate Breakage)

1. **Hooked `HaloEmulator` internals remain intact:** `_display`, `_lua`, `_event_queue`, `_stop_event`, `_sandbox_dir`, `_build_runtime()`, `stop()`, `get_framebuffer()`, and `Event` (`halo_emulator.event_queue`) all retain their exact names and signatures (`halo_emulator/emulator.py:72-145`).
2. **Direct RGB888 push still works:** `emulator._display.bitmap(1, 1, FRAME_WIDTH, 0, 0, rgb888)` (`python/halo_atlas/emulator.py:86`) passes Python `int` coordinates and `bytes` payload. In `display.py:601-682`, `_c_int()` accepts Python `int` without touching `_lua.nargs()`, and `isinstance(data, (bytes, bytearray))` accepts `bytes` directly. `emulator._display.show()` remains a no-op.
3. **Pygame & `VideoRecorder` untouched:** Neither `halo_emulator/cli.py` nor `halo_emulator/recorder.py` was modified in `9d17e96...8d21b81376`. `_CircularHudRecorderSource` and `_atlas_pygame_window` in [python/halo_atlas/cli.py](../python/halo_atlas/cli.py) require zero changes for compatibility.
4. **Automatic `halo.pebble` alias:** Upstream `lua_runtime.py:293` sets `g.halo = frame`, so `rt.globals().frame.pebble = pebble_tbl` (`python/halo_atlas/emulator.py:174`) exposes both `frame.pebble.*` and `halo.pebble.*` for free.
5. **Hidden stdlib globals (`os`, `io`, `package`, `python` = `nil`):** Grepping `python/` and `tests/` confirmed no Halo-Atlas Lua launcher or test snippet calls `os.*`, `io.*`, `frame.SE_REVISION`, or checks `frame.HARDWARE_VERSION == "EMULATOR"`.

### 3.2 Subtle Behavioral Changes & Risks to Address

1. **Event-queue flushing on `_build_runtime()` (`halo_emulator/emulator.py:118-130`):**
   * Starting a VM (`start()`, `connect()`, or `light_sleep()` wake) now resets all stubs and drains `_event_queue`, discarding any pre-queued `ble`, `button_*`, `imu_tap`, or `stop` events (only `ancs` survives).
   * *Impact:* Any future Halo-Atlas test must inject button/tap/BLE events **after** `emu.start()` (our current tests wait for frame 1 via `on_frame_shown`, so they are already safe).
2. **`Event(type="ancs")` + `_pump_inputs()` contention with `_GUARD_LUA` (`python/halo_atlas/emulator.py:130-158`, `halo_emulator/lua_runtime.py:31-59`):**
   * `event_queue.py:9` added `'ancs'` to `Event.type`. In Halo-Atlas's `_pump_inputs()` background thread, unknown event types (`ble`, `ancs`) are pulled off `_event_queue` and held in `deferred_events` until `session.run()` exits.
   * Simultaneously, in `3.0.0`, **every** `frame.*` call checks `system.pending()` (`not self._event_queue.empty()`) and calls `dispatch_pending()` on return. If a `lua_on_frame` callback calls any `frame.*` function while `_pump_inputs()` is also polling `_event_queue`, both threads race on `_event_queue`.
3. **Unwrapped `frame.pebble.*` errors & stop unwinding (`python/halo_atlas/emulator.py:168-175`):**
   * `AtlasHaloEmulator._build_runtime()` attaches `frame.pebble` **after** `build_lua_runtime()` runs `_guard_table(rt, frame, system, _wrap)`.
   * Consequently, errors raised by `frame.pebble.run()` still reach Lua `pcall()` as raw Python exception objects (unlike every built-in `frame.*` function in 3.0.0, which raises a firmware-formatted Lua string with file/line prefix), and returning from `frame.pebble.run()` does not automatically run `system.check_stop()` if a Lua script caught an earlier stop with `pcall`.
4. **`_idle()` changes `emu.wait()` lifetime when callbacks are registered (`halo_emulator/emulator.py:210-241`):**
   * If a Lua script registers any `frame.button.*` / `frame.imu.tap_callback` / `frame.bluetooth.receive_callback` / `frame.ancs.*` callback and then calls `frame.pebble.run(...)` and returns, `emu.wait()` will now block forever until `emu.stop()`. Our generated `_build_lua_launcher()` in `cli.py:41-69` registers no callbacks, so CLI exits remain clean — worth documenting for custom Lua callers.
5. **`frame.display.power_save()` defaults to `True` (`halo_emulator/display.py:205-207`, `767-778`):**
   * The emulator tracks `_suspended = True` after boot but intentionally keeps rendering. On **physical Halo hardware**, however, the panel remains blank until `frame.display.power_save(false)` is called. Our `cli.py` launcher and firmware bridge should be aware of this difference (see §4.4).

### 3.3 New `halo-emulator 3.0.0` Capabilities We Can Adopt

* **`frame.memory()`**: Enables Lua-level tests asserting realistic Halo heap accounting (`total`, `free`, `largest`, `peak`, `lua`, `regions.internal`, `regions.itcm`) alongside `frame.pebble.run()`.
* **`frame.ancs.*` + Phone Simulation Hooks** (`set_ancs_available`, `inject_ancs_notification`, `set_ancs_app_name`, `inject_ancs_error`, `get_ancs_actions`): Directly unlocks future testing of forwarding iOS ANCS notifications into Pebble notifications/timeline without hardware.
* **`set_bluetooth_connected(bool)` & `set_le_audio_active(speaker=, mic=)`**: Useful for simulating companion disconnect/reconnect and LE Audio contention in upcoming BLE/companion integration tests.
* **Pure-Lua `stop()` interruption & post-stop `execute_lua()`**: `emu.execute_lua()` now works even after `emu.stop()` (`emulator.py:183-191`), making post-mortem state inspection in tests cleaner.

---

## 4. Upstream `brilliantlabsAR/halo-firmware` Changes (Baseline → `v0.8.34`)

Audited against `brilliantlabsAR/halo-firmware@f4c9bfeaae` (`v0.8.34`, 2026-12-08) and its CI run `47995917162` (job `147239099003`). Between `v0.8.33` (`e59b4dfcfa`, 2026-11-22) and `v0.8.34` (`f4c9bfeaae`, 2026-12-08) alone, **40 commits** landed across 43 files; since the initial public snapshot (`f17f7e1b0c`, 2026-08-19), releases `0.8.9` through `0.8.34` landed.

### 4.1 `modules/canvas/` vs `third_party/halo_canvas/` — **Zero Drift**

Upstream `modules/canvas/` commit history:
* `6f15c8d1ce` (2026-10-03): `fix(canvas): clip lines to the pixel edges, not the pixel centres` (Liang-Barsky clipping)
* `136695facc` (2026-09-22): `fix(display): bound draw work by the screen, not by the arguments`
* `f17f7e1b0c` (2026-08-19): Initial snapshot

SHA-256 comparison between local `third_party/halo_canvas/` and upstream `brilliantlabsAR/halo-firmware@main`:

| File | Local SHA-256 | Upstream `f4c9bfeaae` SHA-256 | Match? |
|---|---|---|---|
| `canvas.c` | `2ab80c66eb4cada5b6d06ad0514ef763601fd93771caf265890509804bac8a2f` | `2ab80c66eb4cada5b6d06ad0514ef763601fd93771caf265890509804bac8a2f` | **Exact** |
| `canvas.h` | `ae700347633220c3637d9087f718e46ff2565846ba155d1456fb38939ba0496a` | `ae700347633220c3637d9087f718e46ff2565846ba155d1456fb38939ba0496a` | **Exact** |
| `Kconfig` | `37edc7ede10e3d64ae595b9b69cd7cf7572dcfe0ff3b371568c6651dc6fa7c33` | `37edc7ede10e3d64ae595b9b69cd7cf7572dcfe0ff3b371568c6651dc6fa7c33` | **Exact** |
| `CMakeLists.txt` | `6072a7c00c42409c76a67fab56ba7138923b50f7212ed90094df63f6476ae909` | `6072a7c00c42409c76a67fab56ba7138923b50f7212ed90094df63f6476ae909` | **Exact** |

No update is needed for `third_party/halo_canvas/`.

### 4.2 Static RAM, Flash (`slot0`), ITCM, `/lfs`, and `mem_manager` (**CRITICAL**)

#### A. Verified `v0.8.34` Memory Footprint (`CI run 47995917162`, `f4c9bfeaae`, 2026-12-08)

Halo's real shipping CI builds use `west build -b halo applications/halo/ -p --sysbuild` (`.github/workflows/ci.yml:87,97`), which enables MCUboot + MCUmgr OTA (`applications/halo/prj_sysbuild.conf`) and links into `slot0_partition` (`780 KB` raw / `740 KB` usable Flash per `boards/arm/halo/halo.dts:290-293`):

| Build Target | FLASH Used / Region | Free FLASH | RAM Used / 856 KB (`876,544 B`) | Free Static RAM | ITCM Used / 512 KB |
|---|---|---|---|---|---|
| Old `FINDINGS.md` baseline (standalone `-b halo`, no `--sysbuild`) | `614,204 B / 2 MB (29.29%)` | *(unpartitioned)* | `852,772 B (97.29%)` | **`23,772 B`** (~23.2 KB) | `60,480 B (11.54%)` |
| Old `FINDINGS.md` + `pebble_compat` (`+73,308 B` Flash, `+18,664 B` RAM) | `687,512 B / 2 MB (32.78%)` | *(unpartitioned)* | `871,436 B (99.42%)` | **`5,108 B`** (~5.0 KB) | `60,480 B (11.54%)` |
| **`v0.8.34` Debug `--sysbuild`** (`ci.yml`, `f4c9bfeaae`) | **`636,624 B / 740 KB (84.01%)`** | `121,136 B` (~118.3 KB) | **`858,324 B (97.92%)`** | **`18,220 B`** (~17.8 KB) | `60,480 B (11.54%)` |
| **`v0.8.34` Release `--sysbuild`** (`ci.yml`, `f4c9bfeaae`) | **`621,024 B / 740 KB (81.96%)`** | `136,736 B` (~133.5 KB) | **`858,316 B (97.92%)`** | **`18,228 B`** (~17.8 KB) | `60,480 B (11.54%)` |

**Critical Consequence:**
* Between `e8f07fb0e7` (PR #130, bumping `CONFIG_HALO_WATCHDOG_AUTO_FEED_STACK_SIZE` from `512` → `2048 B`, `+1.5 KB` RAM) and `--sysbuild` (`prj_sysbuild.conf` adding `CONFIG_NET_BUF`, `CONFIG_MCUMGR`, `CONFIG_MCUMGR_TRANSPORT_NETBUF_SIZE=517`, etc.), **`v0.8.34` `--sysbuild` leaves only `18,220–18,228 B` of free static RAM**!
* `pebble_compat` currently adds **`+18,664 B` (`18.2 KB`)** of static `.bss`, which **overflows `856 KB` DTCM RAM by ~436–444 bytes** when linked into a real `v0.8.34` `--sysbuild` OTA firmware image!
* **Why `pebble_compat` still uses `18.2 KB` static `.bss` (and the easy fix):**
  * `runtime/core/src/pebble_persist.c:23-27`: `g_persist_arena` (`4,096 B`) + `g_persist_io_buf` (`4,616 B`) + `g_persist_meta` (`~768 B`) ≈ **`9.5 KB`**
  * `runtime/core/src/pebble_res.c:21`: `g_res_entries[256]` ≈ **`4.0 KB`**
  * `runtime/core/src/pebble_runtime.c:22`: `g_syscall_table[663]` = **`2,652 B`** (`Jump Table`)
  * `runtime/core/src/pebble_timer.c:20`: `g_timers[64]` ≈ **`~2.0 KB`**
  * Moving `pebble_persist.c` and `pebble_res.c` buffers to transient `alloc_data()` / `free_data()` shrinks `pebble_compat`'s static `.bss` by **~13.5 KB** (from `18.2 KB` → **`~4.7 KB`**), leaving **`~13.5 KB`** of free static RAM even in `v0.8.34` `--sysbuild` (and room for Ticket #6 BLE RX ring buffers!).
* **Flash (`slot0_partition` = `740 KB` usable):** `pebble_compat`'s `+73.3 KB` fits comfortably inside both Release (`~694 KB / 740 KB`, ~`46 KB` free) and Debug (`~710 KB / 740 KB`, ~`30 KB` free) `slot0` budgets, though `slot0` is much tighter than the unpartitioned `2 MB` reported by standalone `west build`.
* **LittleFS `/lfs` storage (`128 KB` partition → `~121 KB` usable):** Confirmed in `boards/arm/halo/halo.dts:305-308` and `applications/halo/PROTOCOL.md:178` (`123,968 B` free after `remove_all()`, `1 KB` block granularity; any file `> 64 B` consumes `>= 1 KB`). Note that `CONFIG_LOG_BACKEND_FS=n` in `prj.conf:20` currently returns `32 KB` to `/lfs`, so if Brilliant Labs re-enables FS logging later, usable `/lfs` drops to `~89 KB`. This directly bounds how many unpacked `Watchapp` binaries + `.pbpack` resource files + `.kv` persist files can live on-device simultaneously.

#### B. `mem_manager` Breaking API Change & Hardware Heap Measurements

* **Header change (`modules/halo/include/halo/mem_manager.h:26-32`, commit `45dd6e0485`, PR #137, 2026-12-01):**
  * `halo_mem_stats_t.max_block_size` was **removed** and replaced with `size_t largest_free` and `size_t peak_size`.
  * `halo_malloc()`, `halo_calloc()`, `halo_realloc()`, `halo_free()`, and `HALO_MEM_REGION_{INTERNAL,EXTERNAL,AUTO}` are **unchanged**, so [runtime/hal/zephyr/pebble_hal_zephyr.c](../runtime/hal/zephyr/pebble_hal_zephyr.c) still compiles cleanly.
  * `mem_manager.c` gained cross-thread spinlock serialization (`aee6ba84d1`, 2026-09-15), in-place realloc in internal heap (`cc687d215d`, `f12bc392f5`), and binary-search `heap_largest_free()` (`~0.5 ms` per call via trial alloc/free).
* **Real Halo Dev Kit heap measurements (`applications/halo/LUA_RUNTIME.md:154-162`):**
  * Internal heap (DTCM, `CONFIG_HALO_MEM_INTERNAL_SIZE=352256` = `344 KB`): **`273,600 B`** largest free at idle (`248,192 B` with mic active).
  * External/ITCM heap (`0x00010000–0x0007FFFF`, `458,752 B` = `448 KB`): **`458,640 B`** largest free at idle (**`393,096 B`** when `frame.microphone` is running, because `CONFIG_HALO_LUA_MICROPHONE_RING_BUFFER_SIZE=64 KB` is pinned to `HALO_MEM_REGION_EXTERNAL`).
  * Combined idle free: **`764,800 B`** (`673,368 B` with mic running).
  * *Implication for Halo-Atlas:* `pebble_hal_zephyr.c` allocating `pebble-app.bin` in `HALO_MEM_REGION_EXTERNAL` (ITCM) and transient working buffers (`g_app_heap` 128 KB, `g_halo_rgb` 192 KB, `g_shadow_fb` 32–67 KB) via `HALO_MEM_REGION_AUTO` fits comfortably inside both heaps (`~387 KB` total transient vs `764 KB` free) — and we can now call `halo_mem_get_stats(HALO_MEM_REGION_EXTERNAL, &s)` (`s.largest_free`) to pre-flight check ITCM availability before loading a `Watchapp`.
* **MPU (`modules/halo/src/mram_guard.c`):** Runs at `SYS_INIT(..., PRE_KERNEL_1, 0)` and claims the **2 highest free MPU slots** to split `FLASH_0` (read-only boot partition + read-only/XN SE-reserved partition). Because `pebble_hal_zephyr.c:59-75` dynamically scans `MPU->RLAR & MPU_RLAR_EN_Msk` at runtime, it coexists cleanly with `mram_guard.c` without slot collisions; ITCM execution continues to consume **0 extra MPU slots**.

### 4.3 `prj.conf`, `west.yml`, and `halo-firmware-ci:latest`

* **`applications/halo/prj.conf` changes since initial snapshot (`f17f7e1b0c...f4c9bfeaae`):**
  * `970c78bddc` (2026-09-17): Removed `CONFIG_HALO_LUA_DATA_TASK_STACK_SIZE=8192` / `PRIORITY=7` (BLE data callbacks moved to shared Lua hook on REPL thread).
  * `b6660ddb6f` (2026-10-25): Added `CONFIG_TIMESLICE_SIZE=5` and `CONFIG_TIMESLICE_PRIORITY=7` so priority-7 threads (Lua REPL, camera capture) round-robin in 5 ms slices.
  * `7cfb0608c1` & `4719dd163f` (2026-11-18): Set `CONFIG_VIDEO_INIT_PRIORITY=59` and `CONFIG_VIDEO_ALIF_CAM_INIT_PRIORITY=59` for camera reset/clock ordering.
  * `e8f07fb0e7` (2026-11-19): Increased `CONFIG_HALO_WATCHDOG_AUTO_FEED_STACK_SIZE` from `512` → `2048` (`+1.5 KB` static RAM) and kept watchdog armed through deep-sleep entry.
  * `applications/halo/CMakeLists.txt` still forces `EXTRA_CONF_FILE` (`debug.conf` / `release.conf`, plus `prj_sysbuild.conf` when `SYSBUILD` is set), so our CLI `-DCONFIG_PEBBLE_COMPAT=y` pattern in [tools/run_zephyr_gate.sh](../tools/run_zephyr_gate.sh) remains required.
* **`west.yml` & `Dockerfile.ci`:**
  * `Dockerfile.ci` is unchanged since `f17f7e1b0c` (`FROM ghcr.io/zephyrproject-rtos/ci:v0.26.13`, Zephyr `3.6.0` base, `ZEPHYR_BASE=/opt/workspace/zephyr`).
  * `west.yml` pinned `libmpix` to `b5c2f102` (v1.2.0) and updated `brilliantlabsAR/halo-zephyr-alif` 5 times, most recently to **`8cec81a646d5ebf8019407958ee5e3eb0d8e57ee`** (PR #146, 2026-12-07: camera stop overrun fix + DSI video-link error storm fix).
  * `.github/workflows/docker-build.yml` rebuilt and pushed `ghcr.io/brilliantlabsar/halo-firmware-ci:latest` on **2026-12-07T14:52:04Z** (`run 47847009862`, `09e702c4a4`, PR #146) — already containing the latest `west.yml` Zephyr fork!
* **Gate 2 blind spot in [tools/run_zephyr_gate.sh](../tools/run_zephyr_gate.sh):** Currently runs `west build -b halo applications/halo` (without `--sysbuild`), which omits `prj_sysbuild.conf` (MCUmgr/MCUboot) and reports Flash against `2 MB` instead of `740 KB` `slot0`.

### 4.4 Display (`cdc200` / `lua_display.c`), IMU, & Warm-Reset Changes

* **`cdc200_get_framebuffer()` API unchanged** (`modules/halo/src/lua_display.c:367-371`).
* **Display wake & power-rail sequencing (`lua_display.c:250-340`, PR #144, #145, #146):**
  * The panel boots in `power_save` (suspended/blanked). `display_resume_handler()` must:
    1. Duck speaker audio budget (`audio_speaker_notify_display_active(true)`) **before** panel resume to avoid tripping the battery protection IC during display inrush (~+24 mA spike).
    2. Resume panel via `pm_device_action_run(panel, PM_DEVICE_ACTION_RESUME)`, switch DSI to `DSI_DW_VIDEO_MODE` (recovering from D-PHY lock loss by powering the panel back down on `-EIO`), call `cdc200_set_enable(display, true)`, restore brightness/pan, and call `display_blanking_off(panel)`.
  * *Implication for Halo-Atlas:* `pebble_hal_zephyr.c:436-451` draws directly to `cdc200_get_framebuffer()`, which is correct once the panel is active — **but** the firmware `frame.pebble.run()` binding (or Lua caller) must wake the display through Halo's `display_service` / `frame.display.power_save(false)` first rather than assuming the panel is already scanning.
* **Watchdog & warm-reset changes (`applications/halo/src/main.c:80-120`, PR #150, `5a0a31a8e8`):**
  * Any reset that retained RAM (watchdog, local core reset, or BLE left running) now triggers a full Secure Enclave cold reboot at boot to reset peripheral state (DSI host, BLE controller).
  * `drivers/sensor/bma580/bma580_driver.c` (PR #149, `3f4c878043`): BMA580 interrupt thread is now started once instead of spawning duplicates on every resume.

### 4.5 Lua Runtime & Shared Async Event Hook (`lua_runtime.c` / `lua_runtime.h`)

* `modules/halo/include/halo/lua_runtime.h:81-118` defines a single shared `lua_sethook()` dispatcher owning 5 async event sources (`HALO_LUA_EVENT_SRC_BLE_DATA`, `BUTTON`, `IMU`, `MIC_AAD`, `ANCS`).
* **Key architectural constraint for on-device `frame.pebble.run()`:**
  * Halo's Lua VM runs single-threaded on the `64 KB`-stack priority-7 REPL thread. While a blocking C function (`pebble_runtime_run()`) is executing on that thread, no Lua VM instructions execute, so `lua_hook_dispatch()` will **not** fire until `pebble_runtime_run()` returns.
  * Therefore, when integrating `pebble_hal_zephyr.c` into `halo-firmware`, button (`lua_button.c`), IMU tap (`lua_imu.c`), Ctrl+C interrupt (`HALO_LUA_EVENT_INTERRUPT`), and BLE RX callbacks must route directly into `pebble_zephyr_post_event()` and `pebble_zephyr_post_protocol_rx()` (both ISR/cross-thread safe via `k_msgq` + `k_sem` / `irq_lock`), bypassing Lua callback dispatch while a `Watchapp` owns the foreground.

### 4.6 BLE / GATT Architecture in `halo-firmware` (Directly Impacting Ticket #6)

Inspected directly in `modules/halo/src/{ble_manager.c,ble_service.c,ble_connection.c,ble_lua.c,ble_ota.c,ble_ancs.c,lua_bluetooth.c}` and `modules/halo/include/halo/{ble_manager.h,ble_service.h,ble_lua.h}`:

1. **Alif Proprietary BLE Host Stack (NOT Zephyr `bt_gatt_*`):**
   * Halo uses Alif's BLE ROM host (`CONFIG_ALIF_BLE_HOST`, `CONFIG_ALIF_BLE_ROM_IMAGE_V1_2=y`) with headers `alif_ble.h`, `gatt_db.h`, `gatt_srv.h`, `gap_le.h` — **not** Zephyr's `zephyr/bluetooth/gatt.h`.
   * Services register via `halo_ble_service_register()` (`ble_service.c`) and create attributes with `gatt_user_srv_register()` + `gatt_db_svc_add()`.
   * `CONFIG_HALO_BLE_MAX_SERVICES=8` (`prj.conf:114`). Currently `ble_manager.c:184-231` initializes 4 GATT server services (**Battery `0x180F`**, **Lua `7A230001-...`**, **LE Audio**, **OTA SMP `8D53DC1D-...`**) plus 1 GATT client (**ANCS**). **4 service slots remain free.**
2. **Encryption & Security Ceiling (Just Works Pairing):**
   * `prj.conf:115-117` enforces `CONFIG_HALO_BLE_REQUIRE_PAIRING=y`, `CONFIG_HALO_BLE_BOND_STORAGE=y`, `CONFIG_HALO_BLE_ALLOW_BOND_OVERWRITE=n`.
   * Because Halo has `GAP_IO_CAP_NO_INPUT_NO_OUTPUT` (Just Works), Security Mode 1 Level 2 (**`SEC_LVL(WP, UNAUTH)` / `SEC_LVL(NIP, UNAUTH)`**) is the maximum reachable level (`ble_lua.c:130-156`, `ble_ota.c:75-89`). Marking a characteristic `AUTH` or `SECURE_CON` makes it permanently inaccessible.
   * `halo_ble_is_encrypted()` (`ble_manager.h:169-180`) distinguishes an encrypted link from a reconnecting bonded peer whose encryption handshake has not yet completed.
3. **Warm-Reset GATT User Persistence Discipline (`v0.8.32` PR #128, `v0.8.33` PR #131):**
   * Because the Alif BLE host & GATT user table can survive an app-core reset, `ble_lua.c:103-112` pairs `lua_ctx __attribute__((noinit))` with a `.bss` `static bool lua_ctx_valid_this_boot;` flag so ring buffers are never left pointing into a previous boot's heap (`b731c92c65`), and `ble_ancs.c:166-167,1243-1256` persists `user_lid` in `noinit` to reuse it instead of exhausting the BLE host's GATT user table (`a0fdd2072b`). Any new Halo-Atlas GATT service must follow this exact pattern.
4. **BLE Advertising & Scan Response Budget (`ble_connection.c:496-618`):**
   * Primary advertising data carries Device Name + 128-bit Halo Lua Service UUID (`7A230001-5475-A6A4-654C-8431F6AD49C4`), leaving very little of the 31-byte legacy adv payload.
   * Scan response already carries Appearance + Battery UUID (`0x180F`) + 128-bit ANCS Solicitation UUID + LE Audio service data (`ASCS 0x184E`, `CAS 0x1853`, `TMAS 0x1855`).
   * **Consequence for Ticket #6:** Advertising an additional 128-bit Pebble/PPoGATT UUID in legacy adv packets will not fit without displacing existing service data or switching to extended advertising; discovery via GATT table after connecting (or tunneling over `ble_lua`) avoids advertising-budget conflicts.
5. **Existing `ble_lua` Data Channel (`ble_lua.h` / `ble_lua.c` / `lua_bluetooth.c`):**
   * Characteristics: `RX` (`7A230002`, Write / Write Without Response, `CFG_ATT_VAL_MAX = 512 B`) and `TX` (`7A230003`, Notify).
   * Binary frames prefixed with `0x01` (`HALO_LUA_CTRL_DATA_MARKER`) preserve ATT write boundaries (`[len16][payload]` in `data_rx_ring`, default `4096 B`, resizable via `frame.bluetooth.receive_buffer_size()`, max `511 B` payload per write).
   * Flow control warning (`LUA_RUNTIME.md:101-107`): Write-with-response returns `ATT_ERR_INSUFF_RESOURCE` when full, whereas Write-without-response drops silently; holding ATT confirms does NOT back-pressure write commands on Alif's host and can exhaust `ALIF_BLE_HOST_ADDL_PRF_HEAPSIZE`. Any companion protocol over `ble_lua` must window on application-level ACKs (which `Pebble Protocol` `AppMessage` `ACK`/`NACK` and PPoGATT sliding-window ACKs already provide!).

---

## 5. Concrete Impact Summary & Action Plan

### 5.1 What Will Break (or Is Already at Risk)

| Priority | Item | Root Cause | Fix |
|---|---|---|---|
| **P0 (Breaking on real OTA builds)** | `pebble_compat` static `.bss` (`+18,664 B`) overflows `856 KB` DTCM RAM on `halo-firmware v0.8.34` `--sysbuild` (`18,220–18,228 B` free) by **~440 B** | `v0.8.34` watchdog stack (`+1.5 KB`) + `prj_sysbuild.conf` MCUmgr/OTA netbufs (`+~4 KB`) tightened static RAM headroom | Move `g_persist_arena`, `g_persist_io_buf`, `g_persist_meta` (`pebble_persist.c`, ~9.5 KB) and `g_res_entries` (`pebble_res.c`, 4 KB) to transient `alloc_data()` / `free_data()`, cutting static `.bss` to **~4.7 KB** |
| **P1 (CI Blind Spot)** | `tools/run_zephyr_gate.sh` Gate 2 builds standalone `-b halo` (no `--sysbuild`) | Misses `740 KB` `slot0` Flash limit and `+~5.5 KB` MCUmgr static RAM overhead | Update Gate 2 to build `--sysbuild` (and pull `halo-firmware-ci:latest` rebuilt 2026-12-07) |
| **P1 (Hardware Bring-Up)** | Physical Halo display stays dark if `frame.pebble.run()` writes `cdc200` without waking the panel | `lua_display.c` boots panel in `power_save=true` (now mirrored by `halo-emulator 3.0.0`); panel resume must also duck audio budget | Ensure firmware `frame.pebble.run()` (and Lua launchers) invoke Halo's display wake (`power_save(false)`) before rendering |
| **P2 (Emulator Parity)** | `frame.pebble.*` attached outside `_guard_table()` + `_pump_inputs()` thread shares `_event_queue` with `3.0.0`'s eager `dispatch_pending()` | `halo-emulator 3.0.0` PR #72/#80 changed error wrapping and callback dispatch timing | Bump `brilliant_sdk` to `8d21b81376` (`halo-emulator 3.0.0`), run full pytest suite, and optionally wrap `frame.pebble.*` / handle `Event(type="ancs")` cleanly |
| **P3 (Future C Stats)** | `halo_mem_stats_t.max_block_size` removed in `v0.8.34` (`45dd6e0485`) | Replaced by `largest_free` and `peak_size` | Use `largest_free` if/when adding pre-flight ITCM checks in `pebble_hal_zephyr.c` |

### 5.2 What Needs No Update

* **`third_party/halo_canvas/`**: Byte-for-byte identical to `halo-firmware@f4c9bfeaae`.
* **`brilliant_ble` (`3.5.1`) & `brilliant_msg` (`7.3.0`)**: Zero upstream changes since `9d17e96`.
* **`halo_emulator` `VideoRecorder` & Pygame window APIs**: Unchanged since `9d17e96`.
* **`pebble_hal_zephyr.c` `halo_malloc` / `cdc200_get_framebuffer` / ARMv8.1-M MPU logic**: All remain API-compatible with `v0.8.34` and `mram_guard.c`.

### 5.3 Open Questions & Decisions for `/grill-with-docs`

1. **Ticket #6 BLE Transport Architecture — Tunnel over `ble_lua` vs Native PPoGATT GATT Service:**
   * *Option A (Tunnel `Pebble Protocol` over Halo's existing `ble_lua` `0x01` data channel)*: Works today with `brilliant_ble` (`3.5.1`), `HaloEmulator`, and zero GATT DB / advertising changes; requires a Halo-Atlas companion (or proxy) instead of unmodified Rebble/Gadgetbridge phone apps.
   * *Option B (Register a native PPoGATT service on Alif's `gatt_db` / `gatt_srv` stack)*: Fits inside `CONFIG_HALO_BLE_MAX_SERVICES=8` (4 slots free) and follows `ble_ota.c`'s `SEC_LVL(..., UNAUTH)` + `noinit` warm-reset pattern, enabling stock Pebble/Rebble companions — but must solve how companions discover the device without blowing `ble_connection.c`'s 31-byte legacy adv / scan-response budget, and must implement PPoGATT sequencing/ACKs on Alif's proprietary BLE API (not Zephyr `bt_gatt`).
   * *Hybrid option:* Start Ticket #6 with a clean `pebble_zephyr_post_protocol_rx` / `on_protocol_tx` firmware bridge over `ble_lua` (fast path to real glasses + `brilliant_ble` + `PebbleKit JS Companion`), while keeping the transport interface pluggable for a later Alif PPoGATT service.
2. **Static `.bss` Budget Reduction Timing:**
   * Should we move `pebble_persist.c` (`~9.5 KB`) and `pebble_res.c` (`4 KB`) to transient `alloc_data()` immediately (before Ticket #6 adds a BLE protocol RX ring buffer), and switch `tools/run_zephyr_gate.sh` Gate 2 to `--sysbuild` against `v0.8.34` so we track real `slot0` (`740 KB`) and `sysbuild` DTCM (`856 KB`) budgets on every PR?
3. **On-Device `/lfs` Storage Budget (`~121 KB` total):**
   * With `~121 KB` usable LittleFS (potentially `~89 KB` if `CONFIG_LOG_BACKEND_FS` is re-enabled), large multi-platform `.pbw` archives with big `.pbpack` files could fill `/lfs` quickly. Should the companion unpack & strip to only the selected platform (`pebble-app.bin` + `app_resources.pbpack`) before upload, and optionally stream `.pbpack` or cap on-device installed `Watchapp` slots?
4. **Upgrading `brilliant_sdk` Pin (`9d17e96` → `8d21b81376`, `halo-emulator 3.0.0`):**
   * Do we want to bump the `brilliant_sdk` checkout to `8d21b81376` now so Halo-Atlas tests validate against firmware `0.8.34` parity (including `frame.memory()`, `frame.ancs.*`, and `3.0.0` callback dispatch) and decide whether `frame.ancs` notifications should eventually bridge to Pebble notifications?
5. **On-Device Firmware Integration Seam (`frame.pebble.run()` vs Standalone C Hook):**
   * Because Halo's Lua VM is single-threaded and `lua_hook_dispatch()` cannot fire while blocked in C (`pebble_runtime_run()`), how should Halo button, IMU tap, Ctrl+C interrupt, and BLE RX events be routed into `pebble_zephyr_post_event()` / `pebble_zephyr_post_protocol_rx()` when running on real `halo-firmware`?
