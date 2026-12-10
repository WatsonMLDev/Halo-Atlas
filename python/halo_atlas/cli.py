"""Interactive CLI for running Pebble .pbw apps inside Brilliant Labs' official HaloEmulator."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import threading
import time

from PIL import Image, ImageDraw

from halo_atlas.emulator import AtlasHaloEmulator
from halo_atlas.pbw import PLATFORM_PRIORITY
from halo_atlas.runner import RunnerOptions


class _CircularHudRecorderSource:
    """Applies Halo's circular lens bezel mask to frames captured by VideoRecorder."""

    def __init__(self, emulator: AtlasHaloEmulator) -> None:
        self._emu = emulator
        self._mask = Image.new("L", (256, 256), 0)
        ImageDraw.Draw(self._mask).ellipse((4, 4, 251, 251), fill=255)
        self._bezel = Image.new("RGBA", (256, 256), (24, 24, 24, 255))

    def get_framebuffer(self) -> Image.Image:
        raw = self._emu.get_framebuffer().convert("RGBA")
        return Image.composite(raw, self._bezel, self._mask)


def _lua_escape(s: str) -> str:
    return (
        s.replace("\\", "\\\\")
        .replace("'", "\\'")
        .replace("\n", "\\n")
        .replace("\r", "\\r")
    )


def _build_lua_launcher(pbw_path: Path, options: RunnerOptions) -> str:
    escaped = _lua_escape(str(pbw_path.resolve()))
    opts: list[str] = []
    if options.platform is not None:
        opts.append(f"platform = '{_lua_escape(options.platform)}'")
    if options.time_epoch is not None:
        opts.append(f"time_epoch = {int(options.time_epoch)}")
    if options.tick_step is not None:
        opts.append(f"tick_step = {int(options.tick_step)}")
    if options.max_frames is not None:
        opts.append(f"max_frames = {int(options.max_frames)}")
    if options.trace:
        opts.append("trace = true")
    if options.no_js:
        opts.append("no_js = true")
    if options.pebble_port is not None:
        opts.append(f"pebble_port = {int(options.pebble_port)}")
    if options.lat is not None:
        opts.append(f"lat = {float(options.lat)!r}")
    if options.lon is not None:
        opts.append(f"lon = {float(options.lon)!r}")
    if options.config is not None:
        opts.append(f"config = '{_lua_escape(options.config)}'")
    if options.configure:
        opts.append("configure = true")
    if options.no_browser:
        opts.append("no_browser = true")
    if options.system_fonts is not None:
        opts.append(f"system_fonts = '{_lua_escape(str(Path(options.system_fonts).resolve()))}'")
    if options.no_system_fonts:
        opts.append("no_system_fonts = true")
    opts_lua = "{ " + ", ".join(opts) + " }"
    return f"frame.display.power_save(false)\nframe.pebble.run('{escaped}', {opts_lua})\n"


def _atlas_pygame_window(emulator: AtlasHaloEmulator, stop_event: threading.Event) -> None:
    """Interactive HaloEmulator window with PebbleKit JS 'C' configuration keybinding."""
    os.environ.setdefault("SDL_VIDEO_WINDOW_POS", "100,100")
    import pygame

    pygame.display.init()
    scale = 2
    win_size = 256 * scale
    screen = pygame.display.set_mode((win_size, win_size))
    pygame.display.set_caption("Halo Atlas")
    clock = pygame.time.Clock()

    key_map = {
        pygame.K_SPACE: lambda: emulator.inject_button_single(),
        pygame.K_d: lambda: emulator.inject_button_double(),
        pygame.K_l: lambda: emulator.inject_button_long(),
        pygame.K_t: lambda: emulator.inject_imu_tap("single"),
        pygame.K_2: lambda: emulator.inject_imu_tap("double"),
        pygame.K_3: lambda: emulator.inject_imu_tap("triple"),
        pygame.K_c: lambda: emulator.configure_pebble(),
    }

    overlay = pygame.Surface((win_size, win_size), pygame.SRCALPHA)
    overlay.fill((40, 40, 40, 210))
    mask = pygame.Surface((win_size, win_size), pygame.SRCALPHA)
    mask.fill((255, 255, 255, 255))
    pygame.draw.circle(mask, (0, 0, 0, 0), (win_size // 2, win_size // 2), win_size // 2 - 8)
    overlay.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MIN)

    while not stop_event.is_set():
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                stop_event.set()
                break
            elif event.type == pygame.KEYDOWN:
                action = key_map.get(event.key)
                if action is not None:
                    action()

        img = emulator.get_framebuffer()
        surface = pygame.image.fromstring(img.tobytes(), (256, 256), img.mode)
        scaled = pygame.transform.scale(surface, (win_size, win_size))
        screen.blit(scaled, (0, 0))
        screen.blit(overlay, (0, 0))
        pygame.display.flip()
        clock.tick(30)

    pygame.display.quit()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="halo-atlas",
        description="Run unmodified Pebble .pbw watchfaces/apps inside official HaloEmulator",
    )
    parser.add_argument("pbw", type=Path, help="Path to a .pbw archive or raw pebble-app.bin")
    parser.add_argument(
        "--platform",
        choices=PLATFORM_PRIORITY,
        default=None,
        help="Override Pebble platform selection (default: gabbro -> chalk -> basalt -> aplite)",
    )
    parser.add_argument("--headless", action="store_true", help="Run without opening the Pygame window")
    parser.add_argument(
        "--record",
        type=Path,
        default=None,
        help="Record display output to .gif or .mp4/.webm/.avi",
    )
    parser.add_argument("--fps", type=float, default=30.0, help="Recording frame rate (default: 30)")
    parser.add_argument("--time-epoch", type=int, default=None, help="Simulated starting UTC epoch seconds")
    parser.add_argument("--tick-step", type=int, default=None, help="Advance simulated clock by N seconds/frame")
    parser.add_argument("--clock-12h", action="store_true", help="Report 12-hour clock preference (clock_is_24h_style() == false)")
    parser.add_argument("--max-frames", type=int, default=None, help="Stop after flushing N frames")
    parser.add_argument("--trace", action="store_true", help="Log every invoked PebbleOS syscall")
    parser.add_argument(
        "--pebble-port",
        type=int,
        default=None,
        help="Listen on 127.0.0.1:<port> for an external Pebble Protocol client (disables built-in companion)",
    )
    parser.add_argument(
        "--no-js",
        action="store_true",
        help="Disable auto-spawning the built-in PebbleKit JS Companion",
    )
    parser.add_argument("--lat", type=float, default=None, help="Simulated geolocation latitude")
    parser.add_argument("--lon", type=float, default=None, help="Simulated geolocation longitude")
    parser.add_argument(
        "--config",
        type=str,
        default=None,
        help="JSON string or file path to pre-seed localStorage and inject webviewclosed headlessly",
    )
    parser.add_argument(
        "--configure",
        action="store_true",
        help="Open Watchapp configuration (showConfiguration) in browser after ready",
    )
    parser.add_argument(
        "--system-fonts",
        type=Path,
        default=None,
        help="Path to a custom System Font Pack (.psfp) override (default: HALO_ATLAS_SYSTEM_FONTS or bundled pack)",
    )
    parser.add_argument(
        "--no-system-fonts",
        action="store_true",
        help="Disable System Font Pack loading and fall back to bundled Dogica font",
    )
    args = parser.parse_args(argv)

    options = RunnerOptions(
        platform=args.platform,
        time_epoch=args.time_epoch,
        tick_step=args.tick_step,
        max_frames=args.max_frames,
        trace=args.trace,
        no_js=args.no_js,
        pebble_port=args.pebble_port,
        lat=args.lat,
        lon=args.lon,
        config=args.config,
        configure=args.configure,
        clock_12h=args.clock_12h,
        system_fonts=args.system_fonts,
        no_system_fonts=args.no_system_fonts,
    )
    lua_code = _build_lua_launcher(args.pbw, options)

    with AtlasHaloEmulator(on_log=lambda line: print(line, flush=True)) as emu:
        emu.load_lua_source("main.lua", lua_code)
        recorder = None
        if args.record is not None:
            from halo_emulator.recorder import VideoRecorder

            recorder = VideoRecorder(_CircularHudRecorderSource(emu), fps=args.fps)  # type: ignore[arg-type]
            recorder.start()
            print(f"[halo-atlas] Recording circular HUD at {args.fps:.0f} fps -> {args.record}")

        emu.start("main.lua")

        if args.headless:
            try:
                emu.wait()
            except KeyboardInterrupt:
                emu.stop()
            if recorder is not None:
                # Ensure VideoRecorder samples at least one rendered frame on fast headless runs.
                time.sleep(max(0.05, 1.5 / max(args.fps, 1.0)))
        else:
            stop_event = threading.Event()

            def _watch_lua() -> None:
                try:
                    emu.wait()
                finally:
                    stop_event.set()

            watcher = threading.Thread(target=_watch_lua, daemon=True)
            watcher.start()
            try:
                _atlas_pygame_window(emu, stop_event)
            except KeyboardInterrupt:
                pass
            finally:
                stop_event.set()
                emu.stop()

        if recorder is not None and args.record is not None:
            recorder.stop(args.record)
            print(f"[halo-atlas] Saved recording to {args.record}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
