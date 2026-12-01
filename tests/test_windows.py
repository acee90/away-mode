import unittest
from unittest.mock import patch

from away_mode.config import DisplayConfig, FailsafeConfig, PowerConfig, TrayConfig
from away_mode.windows.display import WinDisplayDevice, WindowsDisplayBackend, is_virtual_display_name, parse_mode_string
from away_mode.windows.failsafe import WindowsFailsafeMonitor, is_physical_win_device_name
from away_mode.windows.power import WindowsPowerManager
from away_mode.windows.tray import WindowsTrayIndicator, build_monitor_ico_bytes


class TestWindowsBackend(unittest.TestCase):
    def test_virtual_display_detection(self) -> None:
        self.assertTrue(is_virtual_display_name(r"\\.\DISPLAY2", "Parsec Virtual Display Adapter"))
        self.assertTrue(is_virtual_display_name(r"\\.\DISPLAY3", "Virtual Display Driver (HDR)"))
        self.assertTrue(is_virtual_display_name(r"\\.\DISPLAY4", "IddSampleDriver"))
        self.assertFalse(is_virtual_display_name(r"\\.\DISPLAY1", "NVIDIA GeForce RTX 4080"))
        self.assertTrue(is_virtual_display_name(r"\\.\DISPLAY2", "Generic Monitor", configured_virtual=r"\\.\DISPLAY2"))

    def test_parse_mode_string(self) -> None:
        self.assertEqual(parse_mode_string("1920x1080@60.000"), (1920, 1080, 60))
        self.assertEqual(parse_mode_string("2560x1440@144"), (2560, 1440, 144))
        self.assertEqual(parse_mode_string(""), (1920, 1080, 60))

    def test_windows_physical_input_filtering(self) -> None:
        self.assertTrue(is_physical_win_device_name(r"\\?\HID#VID_046D&PID_C08B#7&1234&0&0000#{378de44c}"))
        self.assertFalse(is_physical_win_device_name(r"\\?\HID#ParsecVirtualMouse#1&0000"))
        self.assertFalse(is_physical_win_device_name(r"\\?\HID#RustDeskVirtual#1&0000"))
        self.assertFalse(is_physical_win_device_name(""))

    def test_windows_display_two_step_transition(self) -> None:
        cfg = DisplayConfig(backend="windows", virtual_mode="1920x1080@60")
        backend = WindowsDisplayBackend(cfg)
        fake_devices = [
            WinDisplayDevice(r"\\.\DISPLAY1", "LG HDR 4K", attached=True, primary=True, is_virtual=False, width=3840, height=2160, freq=60),
            WinDisplayDevice(r"\\.\DISPLAY2", "Parsec Virtual Display", attached=False, primary=False, is_virtual=True, width=1920, height=1080, freq=60),
        ]
        applied = []

        with (
            patch.object(backend, "_enumerate_displays", return_value=fake_devices),
            patch.object(backend, "_apply_mode", side_effect=lambda *a, **kw: applied.append((a, kw))),
            patch.object(backend, "_commit_changes"),
        ):
            backend.enter_remote()
            # First attach virtual as primary, then detach physical
            self.assertEqual(applied[0][0][0], r"\\.\DISPLAY2")
            self.assertTrue(applied[0][1]["primary"])
            self.assertTrue(applied[0][1]["attach"])
            self.assertEqual(applied[1][0][0], r"\\.\DISPLAY1")
            self.assertFalse(applied[1][1]["attach"])

            applied.clear()
            fake_devices[0].attached = False
            fake_devices[1].attached = True
            backend.enter_normal()
            # First restore physical, then detach virtual
            self.assertEqual(applied[0][0][0], r"\\.\DISPLAY1")
            self.assertTrue(applied[0][1]["attach"])
            self.assertEqual(applied[1][0][0], r"\\.\DISPLAY2")
            self.assertFalse(applied[1][1]["attach"])

    def test_windows_sc_monitorpower_fallback_without_virtual(self) -> None:
        backend = WindowsDisplayBackend(DisplayConfig(backend="windows"))
        phys_only = [
            WinDisplayDevice(r"\\.\DISPLAY1", "LG HDR 4K", attached=True, primary=True, is_virtual=False, width=1920, height=1080, freq=60),
        ]
        power_calls = []
        with (
            patch.object(backend, "_enumerate_displays", return_value=phys_only),
            patch.object(backend, "_set_monitor_power", side_effect=power_calls.append),
        ):
            backend.enter_remote()
            self.assertTrue(backend.using_dpms_fallback)
            backend.enter_normal()
            self.assertFalse(backend.using_dpms_fallback)
        self.assertEqual(power_calls, [2, -1])

    def test_windows_power_and_failsafe_instantiation(self) -> None:
        pm = WindowsPowerManager(PowerConfig())
        pm.cleanup()
        fm = WindowsFailsafeMonitor(FailsafeConfig(), on_trigger=lambda _r: None)
        self.assertIsNotNone(fm)
        from away_mode.display import MockDisplayBackend
        from away_mode.power import MockPowerManager
        from away_mode.state import StateManager

        sm = StateManager(MockDisplayBackend(), MockPowerManager())
        tray = WindowsTrayIndicator(TrayConfig(), sm)
        tray.update_relay_status(True, 1)

    def test_build_monitor_ico_bytes(self) -> None:
        ico = build_monitor_ico_bytes((34, 197, 94, 255))
        # Valid ICO header: reserved=0, type=1 (icon), count=1
        self.assertEqual(ico[:6], b"\x00\x00\x01\x00\x01\x00")
        self.assertGreater(len(ico), 4096)


if __name__ == "__main__":
    unittest.main()
