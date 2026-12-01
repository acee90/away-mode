"""Physical input failsafe monitor using evdev."""

from __future__ import annotations

import logging
import selectors
import threading
import time
from collections import deque
from collections.abc import Callable
from typing import Any

try:
    import evdev
    from evdev import ecodes
except ImportError:  # Windows / environments without evdev
    evdev = None  # type: ignore[assignment]

    class _FallbackEcodes:
        EV_KEY = 1
        EV_REL = 2
        EV_ABS = 3
        BTN_RIGHT = 0x111
        KEY_ESC = 1
        KEY_M = 50
        KEY_LEFTCTRL = 29
        KEY_RIGHTCTRL = 97
        KEY_LEFTALT = 56
        KEY_RIGHTALT = 100

    ecodes = _FallbackEcodes()  # type: ignore[assignment]

from away_mode.config import FailsafeConfig

logger = logging.getLogger(__name__)

BUS_VIRTUAL = 0x06

VIRTUAL_NAME_MARKERS = (
    "virtual",
    "uinput",
    "rustdesk",
    "sunshine",
    "moonlight",
    "ydotool",
    "xtest",
    "libei",
    "wolf",
    "gnome-remote-desktop",
    "spice",
    "vnc",
)

CTRL_CODES = {ecodes.KEY_LEFTCTRL, ecodes.KEY_RIGHTCTRL}
ALT_CODES = {ecodes.KEY_LEFTALT, ecodes.KEY_RIGHTALT}


def is_physical_input_device(name: str, phys: str, bustype: int) -> bool:
    """Return True if the input device looks like real physical hardware."""
    if bustype == BUS_VIRTUAL:
        return False
    lower_name = (name or "").lower()
    if any(marker in lower_name for marker in VIRTUAL_NAME_MARKERS):
        return False
    if not (phys or "").strip():
        return False
    return True


def is_physical_mouse(dev: Any) -> bool:
    """Check if an evdev device is a physical mouse with BTN_RIGHT."""
    info = dev.info
    if not is_physical_input_device(dev.name, dev.phys, info.bustype):
        return False
    caps = dev.capabilities(verbose=False)
    keys = caps.get(ecodes.EV_KEY, [])
    has_right_btn = ecodes.BTN_RIGHT in keys
    has_pointer_axis = ecodes.EV_REL in caps or ecodes.EV_ABS in caps
    return has_right_btn and has_pointer_axis


def is_physical_keyboard(dev: Any) -> bool:
    """Check if an evdev device is a physical keyboard capable of ESC or Ctrl+Alt+M."""
    info = dev.info
    if not is_physical_input_device(dev.name, dev.phys, info.bustype):
        return False
    caps = dev.capabilities(verbose=False)
    keys = set(caps.get(ecodes.EV_KEY, []))
    has_esc = ecodes.KEY_ESC in keys
    has_combo = ecodes.KEY_M in keys and bool(keys & CTRL_CODES) and bool(keys & ALT_CODES)
    return has_esc or has_combo


class MultiTapDetector:
    """Detects N consecutive key/button presses within a sliding time window."""

    def __init__(self, target_code: int, required_count: int = 5, window_sec: float = 2.5) -> None:
        self._target_code = target_code
        self._required_count = max(1, required_count)
        self._window_sec = window_sec
        self._timestamps: deque[float] = deque(maxlen=self._required_count)

    def feed(self, code: int, value: int, timestamp: float | None = None) -> bool:
        """Feed a key event (value==1 press). Returns True when threshold is met."""
        if code != self._target_code or value != 1:
            return False
        now = time.monotonic() if timestamp is None else timestamp
        self._timestamps.append(now)
        if len(self._timestamps) == self._required_count:
            if (self._timestamps[-1] - self._timestamps[0]) <= self._window_sec:
                self._timestamps.clear()
                return True
        return False


class RightClickDetector(MultiTapDetector):
    """Detects N physical mouse right-clicks within a sliding time window."""

    def __init__(self, required_count: int = 5, window_sec: float = 2.5) -> None:
        super().__init__(ecodes.BTN_RIGHT, required_count=required_count, window_sec=window_sec)


class EscTapDetector(MultiTapDetector):
    """Detects N physical keyboard ESC presses within a sliding time window."""

    def __init__(self, required_count: int = 3, window_sec: float = 2.5) -> None:
        super().__init__(ecodes.KEY_ESC, required_count=required_count, window_sec=window_sec)


class MouseMoveWakeDetector:
    """Detects intentional mouse movement (ignoring 1-2px sensor jitter) within a sliding window."""

    def __init__(self, threshold: int = 100, window_sec: float = 0.8) -> None:
        self._threshold = max(1, threshold)
        self._window_sec = window_sec
        self._samples: deque[tuple[float, int]] = deque()
        self._total = 0

    def feed(self, delta: int, timestamp: float | None = None) -> bool:
        """Feed a relative movement delta. Returns True when cumulative movement meets threshold."""
        if delta == 0:
            return False
        now = time.monotonic() if timestamp is None else timestamp
        cutoff = now - self._window_sec
        while self._samples and self._samples[0][0] < cutoff:
            _, old_mag = self._samples.popleft()
            self._total -= old_mag
        mag = abs(delta)
        self._samples.append((now, mag))
        self._total += mag
        if self._total >= self._threshold:
            self._samples.clear()
            self._total = 0
            return True
        return False

    def reset(self) -> None:
        self._samples.clear()
        self._total = 0


class KeyboardShortcutDetector:
    """Detects physical Ctrl + Alt + M press."""

    def __init__(self) -> None:
        self._pressed: set[int] = set()

    def feed(self, code: int, value: int) -> bool:
        """Feed a key event (value: 1=down, 0=up, 2=repeat). Returns True on Ctrl+Alt+M."""
        if value == 1:
            self._pressed.add(code)
            if code == ecodes.KEY_M:
                has_ctrl = bool(self._pressed & CTRL_CODES)
                has_alt = bool(self._pressed & ALT_CODES)
                if has_ctrl and has_alt:
                    return True
        elif value == 0:
            self._pressed.discard(code)
        return False

    def reset(self) -> None:
        self._pressed.clear()


class FailsafeMonitor:
    """Background monitor for physical mouse/keyboard failsafe triggers."""

    def __init__(
        self,
        cfg: FailsafeConfig,
        on_trigger: Callable[[str], None],
        should_sync_dpms_wake: Callable[[], bool] | None = None,
    ) -> None:
        self._cfg = cfg
        self._on_trigger = on_trigger
        self._should_sync_dpms_wake = should_sync_dpms_wake or (lambda: False)
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._selector = selectors.DefaultSelector()
        self._devices: dict[str, tuple[evdev.InputDevice, str]] = {}  # path -> (device, role)
        self._right_click = RightClickDetector(
            required_count=cfg.right_click_count,
            window_sec=cfg.time_window_sec,
        )
        self._esc_tap = EscTapDetector(
            required_count=cfg.esc_press_count,
            window_sec=cfg.time_window_sec,
        )
        self._mouse_wake = MouseMoveWakeDetector()
        self._kb_detectors: dict[str, KeyboardShortcutDetector] = {}

    def start(self) -> None:
        if not self._cfg.enabled:
            logger.info("Failsafe monitor disabled by configuration")
            return
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, name="away-mode-failsafe", daemon=True)
        self._thread.start()
        logger.info("Failsafe monitor started")

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
        self._close_all()
        logger.info("Failsafe monitor stopped")

    def _close_all(self) -> None:
        for path, (dev, _) in list(self._devices.items()):
            try:
                self._selector.unregister(dev)
            except Exception:
                pass
            try:
                dev.close()
            except Exception:
                pass
            self._devices.pop(path, None)
        self._kb_detectors.clear()

    def _rescan_devices(self) -> None:
        try:
            paths = set(evdev.list_devices())
        except Exception as exc:
            logger.warning("Failed to list input devices: %s", exc)
            return

        # Remove disappeared devices
        for path in list(self._devices):
            if path not in paths:
                self._remove_device(path)

        # Add newly connected physical devices
        for path in sorted(paths):
            if path in self._devices:
                continue
            try:
                dev = evdev.InputDevice(path)
            except (PermissionError, OSError) as exc:
                logger.debug("Cannot open %s: %s", path, exc)
                continue

            is_mouse = is_physical_mouse(dev)
            is_kb = self._cfg.keyboard_shortcut_enabled and is_physical_keyboard(dev)
            if not is_mouse and not is_kb:
                dev.close()
                continue

            role = "mouse+kb" if (is_mouse and is_kb) else ("mouse" if is_mouse else "keyboard")
            try:
                self._selector.register(dev, selectors.EVENT_READ, data=path)
            except Exception as exc:
                logger.warning("Failed to register %s: %s", path, exc)
                dev.close()
                continue

            self._devices[path] = (dev, role)
            if is_kb:
                self._kb_detectors[path] = KeyboardShortcutDetector()
            logger.info("Monitoring physical %s: %s (%s)", role, dev.name, path)

    def _remove_device(self, path: str) -> None:
        entry = self._devices.pop(path, None)
        self._kb_detectors.pop(path, None)
        if entry is None:
            return
        dev, role = entry
        try:
            self._selector.unregister(dev)
        except Exception:
            pass
        try:
            dev.close()
        except Exception:
            pass
        logger.info("Detached physical %s: %s", role, path)

    def _handle_device_events(self, path: str, dev: evdev.InputDevice, role: str) -> None:
        try:
            events = dev.read()
        except BlockingIOError:
            return
        except OSError as exc:
            logger.warning("Input device disconnected (%s): %s", path, exc)
            self._remove_device(path)
            return

        for event in events:
            if self._should_sync_dpms_wake():
                woke = False
                if event.type == ecodes.EV_KEY and event.value == 1:
                    woke = True
                elif event.type == ecodes.EV_REL and event.code in (0, 1, 6, 8):
                    woke = self._mouse_wake.feed(event.value)
                if woke:
                    logger.info(
                        "Physical input detected while in DPMS mode (%s, type=%s, code=%s, value=%s); syncing state to NORMAL",
                        dev.name,
                        event.type,
                        event.code,
                        event.value,
                    )
                    self._mouse_wake.reset()
                    self._on_trigger("display_woke_to_normal")
                    return
            if event.type != ecodes.EV_KEY:
                continue
            if "mouse" in role and self._right_click.feed(event.code, event.value):
                logger.warning("Failsafe triggered: physical mouse right-click sequence")
                self._on_trigger("failsafe_mouse_right_click")
            if "kb" in role or role == "keyboard":
                if self._esc_tap.feed(event.code, event.value):
                    logger.warning("Failsafe triggered: physical keyboard ESC sequence")
                    self._on_trigger("failsafe_keyboard_esc")
                kb = self._kb_detectors.get(path)
                if kb and kb.feed(event.code, event.value):
                    logger.warning("Failsafe triggered: physical keyboard Ctrl+Alt+M")
                    self._on_trigger("failsafe_keyboard_shortcut")

    def _run(self) -> None:
        last_scan = 0.0
        while not self._stop_event.is_set():
            now = time.monotonic()
            if (now - last_scan) >= self._cfg.device_rescan_sec:
                self._rescan_devices()
                last_scan = now

            try:
                ready = self._selector.select(timeout=0.5)
            except Exception as exc:
                logger.warning("Selector error in failsafe monitor: %s", exc)
                time.sleep(0.5)
                continue

            for key, _ in ready:
                path = key.data
                entry = self._devices.get(path)
                if entry is not None:
                    dev, role = entry
                    self._handle_device_events(path, dev, role)
