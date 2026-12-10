"""Shared Watchapp build/run and framebuffer pixel helpers for Phase B test suites."""

from __future__ import annotations

import pathlib
import shutil
import struct
import subprocess
import tempfile
import threading
import zipfile
from typing import Callable

import numpy as np

from halo_atlas.runner import PebbleRunnerSession, RunSummary, RunnerOptions
from tests.pbw_builder import build_pebble_app_bin

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
RUNNER_BIN = REPO_ROOT / "build" / "pebble-runner"
BUNDLED_PSFP = REPO_ROOT / "python" / "halo_atlas" / "assets" / "pebble_system_fonts.psfp"
FRAME_MAGIC = b"HALO"
FRAME_RGB888_BYTES = 256 * 256 * 3


def pack_pbw(
    path: pathlib.Path,
    *,
    app_bin: bytes,
    platform: str = "chalk",
    resources_pbpack: bytes | None = None,
) -> None:
    prefix = "" if platform == "aplite" else f"{platform}/"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(f"{prefix}pebble-app.bin", app_bin)
        if resources_pbpack is not None:
            zf.writestr(f"{prefix}app_resources.pbpack", resources_pbpack)


def run_watchapp(
    c_src: str,
    *,
    app_name: str,
    platform: str = "chalk",
    max_frames: int | None = 1,
    trace: bool = True,
    time_epoch: int | None = None,
    clock_12h: bool = False,
    resources_pbpack: bytes | None = None,
    inputs_per_frame: dict[int, list[bytes]] | None = None,
    on_frame_cb: Callable[[PebbleRunnerSession, int, np.ndarray], None] | None = None,
) -> tuple[RunSummary, list[np.ndarray]]:
    app_bin = build_pebble_app_bin(c_src, app_name=app_name)
    frames: list[np.ndarray] = []
    sent_frames: set[int] = set()
    sess_holder: list[PebbleRunnerSession] = []

    def on_frame(rgb888: bytes) -> None:
        idx = len(frames)
        arr = np.frombuffer(rgb888, dtype=np.uint8).reshape(256, 256, 3).copy()
        frames.append(arr)
        if inputs_per_frame and idx in inputs_per_frame and idx not in sent_frames:
            sent_frames.add(idx)
            sess = sess_holder[0]
            cmds = inputs_per_frame[idx]

            def _send() -> None:
                for cmd in cmds:
                    sess.send_input(cmd)

            threading.Thread(target=_send, daemon=True).start()
        if on_frame_cb is not None:
            on_frame_cb(sess_holder[0], len(frames), arr)

    opt_kwargs: dict[str, object] = {
        "platform": platform,
        "max_frames": max_frames,
        "trace": trace,
        "time_epoch": time_epoch,
    }
    if clock_12h:
        opt_kwargs["clock_12h"] = True

    with tempfile.TemporaryDirectory() as tmp:
        pbw_path = pathlib.Path(tmp) / f"{app_name}.pbw"
        pack_pbw(pbw_path, app_bin=app_bin, platform=platform, resources_pbpack=resources_pbpack)
        sess = PebbleRunnerSession(
            pbw_path,
            on_frame=on_frame,
            options=RunnerOptions(**opt_kwargs),  # type: ignore[arg-type]
            runner_bin=RUNNER_BIN,
        )
        sess_holder.append(sess)
        summary = sess.run()
    return summary, frames


def display_px(frame: np.ndarray, x: int, y: int, *, platform: str = "chalk") -> tuple[int, int, int]:
    ox, oy = (56, 44) if platform in ("basalt", "aplite") else (38, 38)
    r, g, b = frame[oy + y, ox + x]
    return int(r), int(g), int(b)


def find_qemu_arm() -> str:
    qemu = shutil.which("qemu-arm-static") or shutil.which("qemu-arm")
    if not qemu:
        raise RuntimeError("qemu-arm-static (or qemu-arm) not found on PATH")
    return qemu


def parse_streamed_frames(stdout: bytes) -> list[np.ndarray]:
    frames: list[np.ndarray] = []
    pos = 0
    while pos < len(stdout):
        if pos + 8 > len(stdout) or stdout[pos : pos + 4] != FRAME_MAGIC:
            raise AssertionError(
                f"desynchronized frame stream at offset {pos}: {stdout[pos : pos + 8]!r}"
            )
        (payload_len,) = struct.unpack_from("<I", stdout, pos + 4)
        if payload_len != FRAME_RGB888_BYTES or pos + 8 + payload_len > len(stdout):
            raise AssertionError(f"truncated or invalid frame payload size {payload_len} at {pos}")
        rgb = stdout[pos + 8 : pos + 8 + payload_len]
        frames.append(np.frombuffer(rgb, dtype=np.uint8).reshape(256, 256, 3).copy())
        pos += 8 + payload_len
    return frames


def run_posix_runner(
    app_bin: bytes,
    *,
    system_fonts: pathlib.Path | None = None,
    resources_pbpack: bytes | None = None,
    platform: str = "chalk",
    max_frames: int = 1,
    time_epoch: int | None = None,
) -> tuple[int, list[np.ndarray], str]:
    qemu = find_qemu_arm()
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
        if time_epoch is not None:
            cmd.extend(["--time-epoch", str(time_epoch)])
        if resources_pbpack is not None:
            res_path = d / "app_resources.pbpack"
            res_path.write_bytes(resources_pbpack)
            cmd.extend(["--resources", str(res_path)])
        if system_fonts is not None:
            cmd.extend(["--system-fonts", str(system_fonts)])
        cmd.append(str(bin_path))

        proc = subprocess.run(cmd, capture_output=True, timeout=30)
        stderr = proc.stderr.decode("utf-8", errors="replace")
        frames = parse_streamed_frames(proc.stdout) if proc.returncode == 0 else []
        return proc.returncode, frames, stderr


def display_region(
    frame: np.ndarray, x: int, y: int, w: int, h: int, *, platform: str = "chalk"
) -> np.ndarray:
    ox, oy = (56, 44) if platform in ("basalt", "aplite") else (38, 38)
    return frame[oy + y : oy + y + h, ox + x : ox + x + w]


def count_color(region: np.ndarray, rgb: tuple[int, int, int]) -> int:
    return int(np.count_nonzero(np.all(region == list(rgb), axis=2)))
