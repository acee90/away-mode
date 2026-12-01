import unittest

from types import SimpleNamespace
from unittest.mock import MagicMock

from evdev import ecodes

from away_mode.config import FailsafeConfig
from away_mode.failsafe import (
    BUS_VIRTUAL,
    EscTapDetector,
    FailsafeMonitor,
    KeyboardShortcutDetector,
    RightClickDetector,
    is_physical_input_device,
)


class TestFailsafe(unittest.TestCase):
    def test_physical_device_filtering(self) -> None:
        # Real USB mouse
        self.assertTrue(is_physical_input_device("Logitech G Pro", "usb-0000:00:14.0-1/input0", 0x03))
        # Real Bluetooth mouse
        self.assertTrue(is_physical_input_device("MX Master 3", "aa:bb:cc:dd:ee:ff", 0x05))
        # Virtual bus
        self.assertFalse(is_physical_input_device("Some Mouse", "usb-1", BUS_VIRTUAL))
        # Virtual name markers
        self.assertFalse(is_physical_input_device("RustDesk Virtual Mouse", "usb-1", 0x03))
        self.assertFalse(is_physical_input_device("Sunshine passthrough", "usb-1", 0x03))
        self.assertFalse(is_physical_input_device("ydotoold virtual device", "usb-1", 0x03))
        # Empty phys (typical for uinput)
        self.assertFalse(is_physical_input_device("Generic Mouse", "", 0x03))

    def test_right_click_detector_triggers_within_window(self) -> None:
        det = RightClickDetector(required_count=5, window_sec=2.5)
        for i in range(4):
            self.assertFalse(det.feed(ecodes.BTN_RIGHT, 1, timestamp=10.0 + i * 0.4))
            # Release events should be ignored
            self.assertFalse(det.feed(ecodes.BTN_RIGHT, 0, timestamp=10.0 + i * 0.4 + 0.05))
        # 5th press at 11.6s (1.6s <= 2.5s)
        self.assertTrue(det.feed(ecodes.BTN_RIGHT, 1, timestamp=11.6))

    def test_right_click_detector_does_not_trigger_outside_window(self) -> None:
        det = RightClickDetector(required_count=5, window_sec=2.5)
        timestamps = [1.0, 2.0, 3.0, 4.0, 5.0]
        results = [det.feed(ecodes.BTN_RIGHT, 1, timestamp=t) for t in timestamps]
        self.assertFalse(any(results))

    def test_keyboard_shortcut_ctrl_alt_m(self) -> None:
        kb = KeyboardShortcutDetector()
        self.assertFalse(kb.feed(ecodes.KEY_LEFTCTRL, 1))
        self.assertFalse(kb.feed(ecodes.KEY_M, 1))  # Missing Alt
        self.assertFalse(kb.feed(ecodes.KEY_M, 0))
        self.assertFalse(kb.feed(ecodes.KEY_LEFTALT, 1))
        self.assertTrue(kb.feed(ecodes.KEY_M, 1))  # Ctrl + Alt + M

    def test_esc_tap_detector_triggers_on_3_presses(self) -> None:
        det = EscTapDetector(required_count=3, window_sec=2.5)
        self.assertFalse(det.feed(ecodes.KEY_ESC, 1, timestamp=1.0))
        self.assertFalse(det.feed(ecodes.KEY_ESC, 0, timestamp=1.1))
        self.assertFalse(det.feed(ecodes.KEY_ESC, 1, timestamp=1.5))
        self.assertTrue(det.feed(ecodes.KEY_ESC, 1, timestamp=2.0))

    def test_esc_tap_detector_ignores_slow_presses(self) -> None:
        det = EscTapDetector(required_count=3, window_sec=2.5)
        self.assertFalse(det.feed(ecodes.KEY_ESC, 1, timestamp=1.0))
        self.assertFalse(det.feed(ecodes.KEY_ESC, 1, timestamp=2.5))
        self.assertFalse(det.feed(ecodes.KEY_ESC, 1, timestamp=4.0))

    def test_dpms_wake_sync_ignores_small_jitter(self) -> None:
        triggers: list[str] = []
        monitor = FailsafeMonitor(
            cfg=FailsafeConfig(),
            on_trigger=triggers.append,
            should_sync_dpms_wake=lambda: True,
        )
        fake_dev = MagicMock()
        fake_dev.name = "Test Mouse"
        fake_dev.read.return_value = [
            SimpleNamespace(type=ecodes.EV_REL, code=ecodes.REL_X, value=1),
            SimpleNamespace(type=ecodes.EV_REL, code=ecodes.REL_Y, value=-1),
        ]
        monitor._handle_device_events("/dev/input/event0", fake_dev, "mouse")
        self.assertEqual(triggers, [])

    def test_dpms_wake_sync_on_mouse_move(self) -> None:
        triggers: list[str] = []
        monitor = FailsafeMonitor(
            cfg=FailsafeConfig(),
            on_trigger=triggers.append,
            should_sync_dpms_wake=lambda: True,
        )
        fake_dev = MagicMock()
        fake_dev.name = "Test Mouse"
        fake_dev.read.return_value = [
            SimpleNamespace(type=ecodes.EV_REL, code=ecodes.REL_X, value=60),
            SimpleNamespace(type=ecodes.EV_REL, code=ecodes.REL_Y, value=50),
        ]
        monitor._handle_device_events("/dev/input/event0", fake_dev, "mouse")
        self.assertEqual(triggers, ["display_woke_to_normal"])

    def test_dpms_wake_sync_ignored_when_inactive(self) -> None:
        triggers: list[str] = []
        monitor = FailsafeMonitor(
            cfg=FailsafeConfig(),
            on_trigger=triggers.append,
            should_sync_dpms_wake=lambda: False,
        )
        fake_dev = MagicMock()
        fake_dev.read.return_value = [SimpleNamespace(type=ecodes.EV_REL, code=ecodes.REL_X, value=5)]
        monitor._handle_device_events("/dev/input/event0", fake_dev, "mouse")
        self.assertEqual(triggers, [])


if __name__ == "__main__":
    unittest.main()
