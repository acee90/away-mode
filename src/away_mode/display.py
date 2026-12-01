"""Display backends for GNOME Wayland (gdctl) and X11 (xrandr)."""

from __future__ import annotations

import logging
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass

from away_mode.config import DisplayConfig

logger = logging.getLogger(__name__)


class DisplayError(RuntimeError):
    """Raised when display configuration fails."""


@dataclass
class MonitorInfo:
    connector: str
    current_mode: str = ""
    is_primary: bool = False
    is_virtual: bool = False


def _run_cmd(cmd: list[str]) -> str:
    logger.debug("Running command: %s", " ".join(cmd))
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise DisplayError(f"Command failed ({proc.returncode}): {' '.join(cmd)}\n{proc.stderr.strip()}")
    return proc.stdout


def parse_gdctl_show(output: str) -> list[MonitorInfo]:
    """Parse `gdctl show` output to discover connected monitors and their modes."""
    monitors: list[MonitorInfo] = []
    current_conn: str | None = None
    expect_current_mode = False
    in_logical_primary = False
    logical_primary_conns: set[str] = set()

    for line in output.splitlines():
        m_mon = re.search(r"Monitor\s+([A-Za-z0-9_-]+)", line)
        if m_mon and "Logical monitor" not in line and "Monitors:" not in line:
            conn = m_mon.group(1)
            is_virt = conn.lower().startswith("virtual")
            monitors.append(MonitorInfo(connector=conn, is_virtual=is_virt))
            current_conn = conn
            expect_current_mode = False
            continue

        if current_conn is not None and "Current mode" in line:
            m_mode = re.search(r"(\d+x\d+@[0-9.]+)", line)
            if m_mode and monitors:
                monitors[-1].current_mode = m_mode.group(1)
                expect_current_mode = False
            else:
                expect_current_mode = True
            continue

        if expect_current_mode and monitors:
            m_mode = re.search(r"(\d+x\d+@[0-9.]+)", line)
            if m_mode:
                monitors[-1].current_mode = m_mode.group(1)
            expect_current_mode = False
            continue

        if "Logical monitor" in line:
            current_conn = None
            expect_current_mode = False
            in_logical_primary = "Primary: yes" in line or "primary" in line.lower()

        if in_logical_primary:
            m_lm_mon = re.search(r"([A-Za-z]+-[A-Za-z0-9-]+|Virtual-\d+|Meta-\d+)", line)
            if m_lm_mon:
                logical_primary_conns.add(m_lm_mon.group(1))

    for mon in monitors:
        if mon.connector in logical_primary_conns:
            mon.is_primary = True

    return monitors


class MutterVirtualMonitor:
    """Creates an on-demand virtual monitor in GNOME Wayland via Mutter ScreenCast."""

    def __init__(self) -> None:
        self._bus = None
        self._session_path: str | None = None
        self._gst_proc: subprocess.Popen | None = None
        self.connector: str = ""
        self.mode: str = ""

    def start(self, timeout: float = 4.0) -> tuple[str, str]:
        from gi.repository import Gio, GLib

        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        res = bus.call_sync(
            "org.gnome.Mutter.ScreenCast",
            "/org/gnome/Mutter/ScreenCast",
            "org.gnome.Mutter.ScreenCast",
            "CreateSession",
            GLib.Variant("(a{sv})", ({},)),
            None,
            Gio.DBusCallFlags.NONE,
            5000,
            None,
        )
        sess_path = res.unpack()[0]
        sres = bus.call_sync(
            "org.gnome.Mutter.ScreenCast",
            sess_path,
            "org.gnome.Mutter.ScreenCast.Session",
            "RecordVirtual",
            GLib.Variant("(a{sv})", ({"cursor-mode": GLib.Variant("u", 1), "is-platform": GLib.Variant("b", True)},)),
            None,
            Gio.DBusCallFlags.NONE,
            5000,
            None,
        )
        stream_path = sres.unpack()[0]

        node_holder: list[int] = []
        loop = GLib.MainLoop()

        def on_sig(_conn, _sender, _path, _iface, _sig, params) -> None:
            node_holder.append(params.unpack()[0])
            loop.quit()

        sub_id = bus.signal_subscribe(
            "org.gnome.Mutter.ScreenCast",
            "org.gnome.Mutter.ScreenCast.Stream",
            "PipeWireStreamAdded",
            stream_path,
            None,
            Gio.DBusSignalFlags.NONE,
            on_sig,
        )
        try:
            bus.call_sync(
                "org.gnome.Mutter.ScreenCast",
                sess_path,
                "org.gnome.Mutter.ScreenCast.Session",
                "Start",
                None,
                None,
                Gio.DBusCallFlags.NONE,
                5000,
                None,
            )
            GLib.timeout_add(int(timeout * 1000), loop.quit)
            loop.run()
        finally:
            bus.signal_unsubscribe(sub_id)

        if not node_holder:
            raise DisplayError("Mutter ScreenCast did not emit PipeWireStreamAdded")

        self._bus = bus
        self._session_path = sess_path
        self._gst_proc = subprocess.Popen(
            [
                "gst-launch-1.0",
                "pipewiresrc",
                f"path={node_holder[0]}",
                "!",
                "videoconvert",
                "!",
                "fakesink",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            out = _run_cmd(["gdctl", "show"])
            for mon in parse_gdctl_show(out):
                if mon.connector.startswith("Meta-"):
                    self.connector = mon.connector
                    self.mode = mon.current_mode
                    logger.info("Created dynamic Mutter virtual monitor: %s (%s)", self.connector, self.mode)
                    return self.connector, self.mode
            time.sleep(0.25)

        self.stop()
        raise DisplayError("Timed out waiting for Mutter Meta-* virtual monitor to appear")

    def stop(self) -> None:
        if self._gst_proc is not None:
            try:
                self._gst_proc.terminate()
                self._gst_proc.wait(timeout=2)
            except Exception:
                self._gst_proc.kill()
            finally:
                self._gst_proc = None
        if self._bus is not None and self._session_path is not None:
            try:
                self._bus.call_sync(
                    "org.gnome.Mutter.ScreenCast",
                    self._session_path,
                    "org.gnome.Mutter.ScreenCast.Session",
                    "Stop",
                    None,
                    None,
                    0,
                    2000,
                    None,
                )
            except Exception:
                pass
            self._session_path = None
            self._bus = None


class GnomeWaylandBackend:
    """Display controller using GNOME `gdctl` (with automatic Mutter virtual monitor fallback)."""

    def __init__(self, cfg: DisplayConfig) -> None:
        self._cfg = cfg
        self._saved_physical_connector = cfg.physical_connector
        self._saved_physical_mode = cfg.physical_mode
        self._mutter_virtual: MutterVirtualMonitor | None = None

    def _detect_monitors(self, create_virtual_if_missing: bool = False) -> tuple[str, str, str, str]:
        """Return (physical_connector, physical_mode, virtual_connector, virtual_mode)."""
        phys = self._saved_physical_connector
        phys_mode = self._saved_physical_mode
        virt = self._cfg.virtual_connector
        virt_mode = self._cfg.virtual_mode

        out = _run_cmd(["gdctl", "show"])
        parsed = parse_gdctl_show(out)

        if not phys or not phys_mode:
            for m in parsed:
                if not m.is_virtual and not m.connector.startswith("Meta-") and m.connector != virt:
                    if not phys:
                        phys = m.connector
                    if not phys_mode and m.current_mode:
                        phys_mode = m.current_mode
                    break
            if phys:
                self._saved_physical_connector = phys
            if phys_mode:
                self._saved_physical_mode = phys_mode

        if not phys:
            raise DisplayError("Could not detect physical monitor connector; set display.physical_connector in config.")

        # Check if configured virtual connector exists; if not, create Mutter virtual monitor on demand
        existing_conns = {m.connector for m in parsed}
        if virt not in existing_conns:
            meta = next((m for m in parsed if m.connector.startswith("Meta-")), None)
            if meta is not None:
                virt = meta.connector
                virt_mode = meta.current_mode
            elif create_virtual_if_missing:
                if self._mutter_virtual is None:
                    self._mutter_virtual = MutterVirtualMonitor()
                virt, detected_mode = self._mutter_virtual.start()
                virt_mode = detected_mode

        return phys, phys_mode, virt, virt_mode

    def _build_monitor_args(self, connector: str, mode: str, primary: bool, right_of: str | None = None) -> list[str]:
        args = ["--logical-monitor"]
        if primary:
            args.append("--primary")
        if right_of:
            args.extend(["--right-of", right_of])
        args.extend(["--monitor", connector])
        if mode:
            args.extend(["--mode", mode])
        return args

    def enter_remote(self) -> None:
        phys, phys_mode, virt, virt_mode = self._detect_monitors(create_virtual_if_missing=True)
        # Step 1: Activate virtual display as primary alongside physical monitor (prevents session drop)
        cmd_step1 = ["gdctl", "set"]
        cmd_step1.extend(self._build_monitor_args(virt, virt_mode, primary=True))
        cmd_step1.extend(self._build_monitor_args(phys, phys_mode, primary=False, right_of=virt))
        try:
            _run_cmd(cmd_step1)
        except DisplayError as exc:
            logger.warning("Step 1 dual-monitor transition warning (continuing to virtual-only): %s", exc)

        # Step 2: Disable physical monitor by applying only the virtual display
        cmd_step2 = ["gdctl", "set"]
        cmd_step2.extend(self._build_monitor_args(virt, virt_mode, primary=True))
        try:
            _run_cmd(cmd_step2)
        except DisplayError as exc:
            if "not found" in str(exc):
                raise DisplayError(
                    f"Virtual monitor '{virt}' not found. "
                    "Enable kernel virtual display (sudo modprobe vkms) or connect a dummy plug."
                ) from exc
            raise
        logger.info("Switched to REMOTE display: primary=%s, physical=%s OFF", virt, phys)

    def enter_normal(self) -> None:
        phys, phys_mode, virt, virt_mode = self._detect_monitors()
        # Step 1: Activate physical monitor as primary alongside virtual display
        cmd_step1 = ["gdctl", "set"]
        cmd_step1.extend(self._build_monitor_args(phys, phys_mode, primary=True))
        cmd_step1.extend(self._build_monitor_args(virt, virt_mode, primary=False, right_of=phys))
        try:
            _run_cmd(cmd_step1)
        except DisplayError as exc:
            logger.warning("Step 1 dual-monitor restore warning (continuing to physical-only): %s", exc)

        # Step 2: Disable virtual display by applying only the physical monitor
        cmd_step2 = ["gdctl", "set"]
        cmd_step2.extend(self._build_monitor_args(phys, phys_mode, primary=True))
        _run_cmd(cmd_step2)
        if self._mutter_virtual is not None:
            self._mutter_virtual.stop()
            self._mutter_virtual = None
        logger.info("Switched to NORMAL display: primary=%s, virtual=%s OFF", phys, virt)


class X11Backend:
    """Display controller using `xrandr`."""

    def __init__(self, cfg: DisplayConfig) -> None:
        self._cfg = cfg
        self._saved_physical_connector = cfg.physical_connector

    def _detect_physical(self) -> str:
        if self._saved_physical_connector:
            return self._saved_physical_connector
        out = _run_cmd(["xrandr", "--query"])
        for line in out.splitlines():
            if " connected" in line:
                conn = line.split()[0]
                if conn != self._cfg.virtual_connector and not conn.lower().startswith("virtual"):
                    self._saved_physical_connector = conn
                    return conn
        raise DisplayError("Could not detect physical X11 output; set display.physical_connector in config.")

    def enter_remote(self) -> None:
        phys = self._detect_physical()
        virt = self._cfg.virtual_connector
        mode_args = ["--mode", self._cfg.virtual_mode.split("@")[0]] if self._cfg.virtual_mode else ["--auto"]
        # Step 1: Virtual display primary ON
        _run_cmd(["xrandr", "--output", virt, "--primary", *mode_args])
        # Step 2: Physical monitor OFF
        _run_cmd(["xrandr", "--output", phys, "--off"])
        logger.info("X11 switched to REMOTE display: primary=%s, physical=%s OFF", virt, phys)

    def enter_normal(self) -> None:
        phys = self._detect_physical()
        virt = self._cfg.virtual_connector
        mode_args = ["--mode", self._cfg.physical_mode.split("@")[0]] if self._cfg.physical_mode else ["--auto"]
        # Step 1: Physical monitor primary ON
        _run_cmd(["xrandr", "--output", phys, "--primary", *mode_args])
        # Step 2: Virtual display OFF
        _run_cmd(["xrandr", "--output", virt, "--off"])
        logger.info("X11 switched to NORMAL display: primary=%s, virtual=%s OFF", phys, virt)


class MockDisplayBackend:
    """In-memory display backend for testing and dry runs."""

    def __init__(self) -> None:
        self.events: list[str] = []
        self.current = "NORMAL"

    def enter_remote(self) -> None:
        self.events.append("enter_remote")
        self.current = "REMOTE"

    def enter_normal(self) -> None:
        self.events.append("enter_normal")
        self.current = "NORMAL"


def create_display_backend(cfg: DisplayConfig):
    backend = cfg.backend.lower()
    if backend == "auto":
        if sys.platform == "win32":
            backend = "windows"
        else:
            session_type = os.environ.get("XDG_SESSION_TYPE", "").lower()
            backend = "x11" if session_type == "x11" else "wayland"

    if backend == "windows":
        from away_mode.windows.display import WindowsDisplayBackend

        return WindowsDisplayBackend(cfg)
    if backend == "wayland":
        return GnomeWaylandBackend(cfg)
    if backend == "x11":
        return X11Backend(cfg)
    if backend == "mock":
        return MockDisplayBackend()
    raise ValueError(f"Unknown display backend: {cfg.backend}")
