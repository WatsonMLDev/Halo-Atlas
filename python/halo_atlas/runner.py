"""Subprocess bridge to the compiled ARM Thumb-2 pebble-runner under qemu-arm-static."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import select
import shutil
import socket
import struct
import subprocess
import tempfile
import threading
from typing import Callable

from halo_atlas.pbw import unpack_pbw

FRAME_MAGIC = b"HALO"
FRAME_WIDTH = 256
FRAME_HEIGHT = 256
FRAME_RGB888_BYTES = FRAME_WIDTH * FRAME_HEIGHT * 3


def default_runner_path() -> Path:
    repo_root = Path(__file__).resolve().parent.parent.parent
    return repo_root / "build" / "pebble-runner"


def default_companion_script() -> Path:
    return Path(__file__).resolve().parent / "pebblekit_js.mjs"


def default_system_fonts_path() -> Path | None:
    candidate = Path(__file__).resolve().parent / "assets" / "pebble_system_fonts.psfp"
    return candidate if candidate.is_file() else None


def _read_exact(stream, n: int) -> bytes | None:
    chunks: list[bytes] = []
    remaining = n
    while remaining > 0:
        chunk = stream.read(remaining)
        if not chunk:
            return None
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


@dataclass(frozen=True)
class RunnerOptions:
    platform: str | None = None
    time_epoch: int | None = None
    tick_step: int | None = None
    max_frames: int | None = None
    trace: bool = False
    persist_path: Path | None = None
    persist_dir: Path | None = None
    no_js: bool = False
    pebble_port: int | None = None
    lat: float | None = None
    lon: float | None = None
    config: str | None = None
    configure: bool = False
    no_browser: bool = False
    clock_12h: bool = False
    system_fonts: Path | str | None = None
    no_system_fonts: bool = False


def _resolve_system_fonts_path(options: RunnerOptions) -> Path | None:
    if options.no_system_fonts:
        return None
    if options.system_fonts is not None:
        return Path(options.system_fonts)
    env_path = os.environ.get("HALO_ATLAS_SYSTEM_FONTS", "").strip()
    if env_path:
        return Path(env_path)
    return default_system_fonts_path()


def _resolve_config_payload(config: str | None) -> str | None:
    if config is None:
        return None
    p = Path(config)
    if p.is_file():
        return p.read_text(encoding="utf-8")
    return config


class _TcpProtocolBridge:
    """Exposes a 127.0.0.1:<port> TCP listener bridged to pebble-runner's socketpair end."""

    def __init__(self, port: int, runner_peer_sock: socket.socket) -> None:
        self._peer = runner_peer_sock
        self._stop = threading.Event()
        self._server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._server.bind(("127.0.0.1", port))
        self._server.listen(1)
        self._server.settimeout(0.1)
        self.bound_port: int = self._server.getsockname()[1]
        self._thread = threading.Thread(target=self._serve, daemon=True, name="halo-pebble-port")

    def start(self) -> None:
        self._thread.start()

    def _serve(self) -> None:
        try:
            while not self._stop.is_set():
                try:
                    client, _ = self._server.accept()
                except socket.timeout:
                    continue
                except OSError:
                    break
                with client:
                    client.setblocking(False)
                    self._peer.setblocking(False)
                    while not self._stop.is_set():
                        try:
                            readable, _, _ = select.select([client, self._peer], [], [], 0.05)
                        except (OSError, ValueError):
                            break
                        if not readable:
                            continue
                        if client in readable:
                            try:
                                data = client.recv(4096)
                            except OSError:
                                break
                            if not data:
                                break
                            try:
                                self._peer.sendall(data)
                            except OSError:
                                return
                        if self._peer in readable:
                            try:
                                data = self._peer.recv(4096)
                            except OSError:
                                return
                            if not data:
                                return
                            try:
                                client.sendall(data)
                            except OSError:
                                break
        finally:
            try:
                self._server.close()
            except OSError:
                pass
            try:
                self._peer.close()
            except OSError:
                pass

    def close(self) -> None:
        self._stop.set()
        try:
            self._server.close()
        except OSError:
            pass
        try:
            self._peer.close()
        except OSError:
            pass
        self._thread.join(timeout=2.0)


def _derive_persist_file(persist_dir: Path, app_uuid: str | None, input_path: Path) -> Path:
    if app_uuid:
        safe = re.sub(r"[^A-Za-z0-9_-]", "_", app_uuid)
    else:
        digest = hashlib.sha256(str(input_path.resolve()).encode("utf-8")).hexdigest()[:16]
        stem = re.sub(r"[^A-Za-z0-9_-]", "_", input_path.stem)[:32] or "app"
        safe = f"{stem}_{digest}"
    persist_dir.mkdir(parents=True, exist_ok=True)
    return persist_dir / f"{safe}.kv"


@dataclass(frozen=True)
class RunSummary:
    returncode: int
    frames: int
    platform: str
    stderr: str


class PebbleRunnerSession:
    """Manages a single qemu-arm-static pebble-runner process streaming 256x256 RGB888 frames."""

    def __init__(
        self,
        pbw_or_bin: str | Path,
        *,
        on_frame: Callable[[bytes], None],
        options: RunnerOptions | None = None,
        runner_bin: str | Path | None = None,
        stop_event: threading.Event | None = None,
        on_open_url: Callable[[str], None] | None = None,
        on_log: Callable[[str], None] | None = None,
    ) -> None:
        self._input_path = Path(pbw_or_bin)
        self._on_frame = on_frame
        self._options = options or RunnerOptions()
        self._runner_bin = Path(runner_bin) if runner_bin is not None else default_runner_path()
        self._stop_event = stop_event or threading.Event()
        self._on_open_url = on_open_url
        self._on_log = on_log
        self._proc: subprocess.Popen[bytes] | None = None
        self._companion_proc: subprocess.Popen[bytes] | None = None
        self._pending_input: list[bytes] = []
        self._lock = threading.Lock()

    def trigger_configure(self) -> None:
        """Fire PebbleKit JS 'showConfiguration' on the running companion (if active)."""
        with self._lock:
            comp = self._companion_proc
            if comp is None or comp.poll() is not None or comp.stdin is None or comp.stdin.closed:
                return
            try:
                comp.stdin.write(b'{"type":"showConfiguration"}\n')
                comp.stdin.flush()
            except OSError:
                pass

    def send_input(self, data: bytes) -> None:
        """Forward a single-byte or line-delimited input command to the running ARM process."""
        if not data:
            return
        with self._lock:
            if self._stop_event.is_set():
                return
            proc = self._proc
            if proc is None:
                self._pending_input.append(data)
                return
            if proc.poll() is not None or proc.stdin is None or proc.stdin.closed:
                return
            try:
                proc.stdin.write(data)
                proc.stdin.flush()
            except OSError:
                pass

    @staticmethod
    def _send_quit_locked(proc: subprocess.Popen[bytes] | None) -> None:
        if proc is None or proc.poll() is not None:
            return
        if proc.stdin is not None and not proc.stdin.closed:
            try:
                proc.stdin.write(b"Q\n")
                proc.stdin.flush()
                proc.stdin.close()
            except OSError:
                pass

    def stop(self) -> None:
        self._stop_event.set()
        with self._lock:
            self._pending_input.clear()
            self._send_quit_locked(self._proc)

    def run(self) -> RunSummary:
        if not self._runner_bin.is_file():
            raise FileNotFoundError(
                f"pebble-runner binary not found at {self._runner_bin}; build it with `make runner`"
            )
        qemu = shutil.which("qemu-arm-static")
        if qemu is None:
            raise FileNotFoundError("qemu-arm-static not found on PATH")

        opts = self._options
        with tempfile.TemporaryDirectory(prefix="halo_atlas_pbw_") as tmp_dir:
            res_path: Path | None = None
            app_uuid: str | None = None
            js_source: str | None = None
            app_keys: dict[str, int] = {}
            if self._input_path.suffix.lower() == ".pbw":
                unpacked = unpack_pbw(self._input_path, preferred_platform=opts.platform)
                platform = unpacked.platform
                app_uuid = unpacked.uuid
                js_source = unpacked.js_source
                app_keys = unpacked.app_keys
                bin_path = Path(tmp_dir) / "pebble-app.bin"
                bin_path.write_bytes(unpacked.app_bin)
                if unpacked.resources_pbpack is not None:
                    res_path = Path(tmp_dir) / "app_resources.pbpack"
                    res_path.write_bytes(unpacked.resources_pbpack)
            else:
                platform = opts.platform or "chalk"
                bin_path = self._input_path

            persist_file: Path | None = None
            if opts.persist_path is not None:
                persist_file = Path(opts.persist_path)
                persist_file.parent.mkdir(parents=True, exist_ok=True)
            elif opts.persist_dir is not None:
                persist_file = _derive_persist_file(Path(opts.persist_dir), app_uuid, self._input_path)

            storage_file: Path | None = (
                persist_file.with_suffix(".localStorage.json") if persist_file is not None else None
            )

            stderr_chunks: list[bytes] = []
            runner_sock: socket.socket | None = None
            tcp_bridge: _TcpProtocolBridge | None = None
            companion_proc: subprocess.Popen[bytes] | None = None
            companion_threads: list[threading.Thread] = []

            if opts.pebble_port is not None:
                bridge_sock, runner_sock = socket.socketpair()
                tcp_bridge = _TcpProtocolBridge(opts.pebble_port, bridge_sock)
                tcp_bridge.start()
            elif js_source is not None and not opts.no_js:
                node_bin = shutil.which("node")
                if node_bin is None:
                    raise FileNotFoundError(
                        "node not found on PATH; Node.js is required to run pebble-js-app.js "
                        "(pass --no-js to disable the built-in PebbleKit JS Companion)"
                    )
                companion_script = default_companion_script()
                js_path = Path(tmp_dir) / "pebble-js-app.js"
                js_path.write_text(js_source, encoding="utf-8")
                meta_path = Path(tmp_dir) / "companion_meta.json"
                meta_payload = {
                    "uuid": app_uuid,
                    "platform": platform,
                    "appKeys": app_keys,
                    "storagePath": str(storage_file) if storage_file is not None else None,
                    "lat": opts.lat,
                    "lon": opts.lon,
                    "config": _resolve_config_payload(opts.config),
                    "configure": bool(opts.configure),
                    "noBrowser": bool(opts.no_browser),
                }
                meta_path.write_text(json.dumps(meta_payload), encoding="utf-8")

                companion_sock, runner_sock = socket.socketpair()
                try:
                    companion_proc = subprocess.Popen(
                        [
                            node_bin,
                            str(companion_script),
                            "--proto-fd",
                            str(companion_sock.fileno()),
                            "--js",
                            str(js_path),
                            "--meta",
                            str(meta_path),
                        ],
                        pass_fds=(companion_sock.fileno(),),
                        stdin=subprocess.PIPE,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                    )
                finally:
                    companion_sock.close()

                with self._lock:
                    self._companion_proc = companion_proc

                def _drain_companion_stdout() -> None:
                    assert companion_proc is not None and companion_proc.stdout is not None
                    for raw_line in companion_proc.stdout:
                        line = raw_line.decode("utf-8", errors="replace").rstrip("\r\n")
                        if line.startswith("HALO_ATLAS_OPEN_URL:"):
                            url = line[len("HALO_ATLAS_OPEN_URL:") :]
                            if self._on_log is not None:
                                self._on_log(f"[pebble-js] openURL: {url}")
                            if self._on_open_url is not None:
                                self._on_open_url(url)
                        elif self._on_log is not None:
                            self._on_log(f"[pebble-js] {line}")

                def _drain_companion_stderr() -> None:
                    assert companion_proc is not None and companion_proc.stderr is not None
                    for raw_line in companion_proc.stderr:
                        stderr_chunks.append(raw_line)
                        if self._on_log is not None:
                            line = raw_line.decode("utf-8", errors="replace").rstrip("\r\n")
                            self._on_log(f"[pebble-js:err] {line}")

                t_out = threading.Thread(target=_drain_companion_stdout, daemon=True)
                t_err = threading.Thread(target=_drain_companion_stderr, daemon=True)
                t_out.start()
                t_err.start()
                companion_threads.extend([t_out, t_err])

            cmd = [
                qemu,
                str(self._runner_bin),
                "--stream-frames",
                "--platform",
                platform,
            ]
            if res_path is not None:
                cmd.extend(["--resources", str(res_path)])
            sysfonts_path = _resolve_system_fonts_path(opts)
            if sysfonts_path is not None:
                cmd.extend(["--system-fonts", str(sysfonts_path)])
            if persist_file is not None:
                cmd.extend(["--persist", str(persist_file)])
            if runner_sock is not None:
                cmd.extend(["--proto-fd", str(runner_sock.fileno())])
            if opts.trace:
                cmd.append("--trace")
            if opts.clock_12h:
                cmd.append("--clock-12h")
            if opts.time_epoch is not None:
                cmd.extend(["--time-epoch", str(int(opts.time_epoch))])
            if opts.tick_step is not None:
                cmd.extend(["--tick-step", str(int(opts.tick_step))])
            if opts.max_frames is not None:
                cmd.extend(["--max-frames", str(int(opts.max_frames))])
            cmd.append(str(bin_path))

            pass_fds = (runner_sock.fileno(),) if runner_sock is not None else ()
            try:
                proc = subprocess.Popen(
                    cmd,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    pass_fds=pass_fds,
                )
            finally:
                if runner_sock is not None:
                    runner_sock.close()
            with self._lock:
                self._proc = proc
                if self._pending_input and proc.stdin is not None and not proc.stdin.closed:
                    try:
                        for payload in self._pending_input:
                            proc.stdin.write(payload)
                        proc.stdin.flush()
                    except OSError:
                        pass
                    self._pending_input.clear()
                if self._stop_event.is_set():
                    self._send_quit_locked(proc)

            def _drain_stderr() -> None:
                assert proc.stderr is not None
                for raw_line in proc.stderr:
                    stderr_chunks.append(raw_line)
                    if self._on_log is not None:
                        line = raw_line.decode("utf-8", errors="replace").rstrip("\r\n")
                        self._on_log(f"[pebble-runner] {line}")

            stderr_thread = threading.Thread(target=_drain_stderr, daemon=True)
            stderr_thread.start()

            frames = 0
            assert proc.stdout is not None
            try:
                while not self._stop_event.is_set():
                    hdr = _read_exact(proc.stdout, 8)
                    if hdr is None:
                        break
                    if hdr[:4] != FRAME_MAGIC:
                        raise RuntimeError(f"desynchronized frame stream header: {hdr!r}")
                    (payload_len,) = struct.unpack_from("<I", hdr, 4)
                    if payload_len != FRAME_RGB888_BYTES:
                        raise RuntimeError(f"unexpected frame payload size: {payload_len}")
                    rgb888 = _read_exact(proc.stdout, payload_len)
                    if rgb888 is None:
                        break
                    self._on_frame(rgb888)
                    frames += 1
                    if self._stop_event.is_set():
                        self.stop()
                        break
            finally:
                if proc.poll() is None:
                    self.stop()
                    try:
                        proc.wait(timeout=2.0)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=2.0)
                stderr_thread.join(timeout=2.0)
                for pipe in (proc.stdin, proc.stdout, proc.stderr):
                    if pipe is not None and not pipe.closed:
                        try:
                            pipe.close()
                        except OSError:
                            pass
                with self._lock:
                    self._proc = None
                    self._companion_proc = None
                if companion_proc is not None:
                    if companion_proc.poll() is None:
                        try:
                            companion_proc.wait(timeout=1.5)
                        except subprocess.TimeoutExpired:
                            companion_proc.terminate()
                            try:
                                companion_proc.wait(timeout=1.5)
                            except subprocess.TimeoutExpired:
                                companion_proc.kill()
                                companion_proc.wait(timeout=1.0)
                    for t in companion_threads:
                        t.join(timeout=1.0)
                    for pipe in (companion_proc.stdin, companion_proc.stdout, companion_proc.stderr):
                        if pipe is not None and not pipe.closed:
                            try:
                                pipe.close()
                            except OSError:
                                pass
                if tcp_bridge is not None:
                    tcp_bridge.close()

            stderr_text = b"".join(stderr_chunks).decode("utf-8", errors="replace")
            return RunSummary(
                returncode=proc.returncode or 0,
                frames=frames,
                platform=platform,
                stderr=stderr_text,
            )
