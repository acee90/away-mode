import unittest
from unittest.mock import patch

from away_mode.config import DisplayConfig
from away_mode.display import GnomeWaylandBackend, X11Backend, parse_gdctl_show

SAMPLE_GDCTL_SHOW = """Monitors:
├──Monitor DP-1 (Dell Inc. 27")
│   ├──Current mode: 2560x1440@144.000
└──Monitor Virtual-1 (Virtual)
    ├──Current mode: 1920x1080@60.000
Logical monitors:
└──Logical monitor #0 (Primary: yes)
    └──DP-1
"""

SAMPLE_GDCTL_SHOW_MULTILINE = """Monitors:
├──Monitor DP-3 (LG Electronics 32")
│  ├──Current mode
│  │   └──3840x2160@59.997
└──Monitor Meta-0 (MetaVendor)
   ├──Current mode
   │   └──1x1@60.000
"""


class TestDisplayBackends(unittest.TestCase):
    def test_parse_gdctl_show(self) -> None:
        monitors = parse_gdctl_show(SAMPLE_GDCTL_SHOW)
        self.assertEqual(len(monitors), 2)
        self.assertEqual(monitors[0].connector, "DP-1")
        self.assertEqual(monitors[0].current_mode, "2560x1440@144.000")
        self.assertFalse(monitors[0].is_virtual)
        self.assertTrue(monitors[0].is_primary)
        self.assertEqual(monitors[1].connector, "Virtual-1")
        self.assertTrue(monitors[1].is_virtual)

    def test_parse_gdctl_show_multiline_current_mode(self) -> None:
        monitors = parse_gdctl_show(SAMPLE_GDCTL_SHOW_MULTILINE)
        self.assertEqual(len(monitors), 2)
        self.assertEqual(monitors[0].connector, "DP-3")
        self.assertEqual(monitors[0].current_mode, "3840x2160@59.997")
        self.assertEqual(monitors[1].connector, "Meta-0")
        self.assertEqual(monitors[1].current_mode, "1x1@60.000")

    @patch("away_mode.display._run_cmd")
    def test_wayland_two_step_transition(self, mock_run) -> None:
        mock_run.return_value = SAMPLE_GDCTL_SHOW
        cfg = DisplayConfig(backend="wayland", virtual_connector="Virtual-1", virtual_mode="1920x1080@60.000")
        backend = GnomeWaylandBackend(cfg)

        backend.enter_remote()
        # First call is gdctl show, second is dual-monitor virtual primary, third is virtual-only
        cmds = [c.args[0] for c in mock_run.call_args_list]
        self.assertEqual(cmds[0], ["gdctl", "show"])
        self.assertIn("Virtual-1", cmds[1])
        self.assertIn("DP-1", cmds[1])
        self.assertIn("Virtual-1", cmds[2])
        self.assertNotIn("DP-1", cmds[2])

    @patch("away_mode.display._run_cmd")
    def test_x11_two_step_transition(self, mock_run) -> None:
        mock_run.return_value = "DP-1 connected primary 2560x1440+0+0\nVirtual-1 disconnected\n"
        cfg = DisplayConfig(backend="x11", virtual_connector="Virtual-1", virtual_mode="1920x1080")
        backend = X11Backend(cfg)

        backend.enter_remote()
        cmds = [c.args[0] for c in mock_run.call_args_list]
        self.assertEqual(cmds[1], ["xrandr", "--output", "Virtual-1", "--primary", "--mode", "1920x1080"])
        self.assertEqual(cmds[2], ["xrandr", "--output", "DP-1", "--off"])

        backend.enter_normal()
        cmds2 = [c.args[0] for c in mock_run.call_args_list[3:]]
        self.assertEqual(cmds2[0], ["xrandr", "--output", "DP-1", "--primary", "--auto"])
        self.assertEqual(cmds2[1], ["xrandr", "--output", "Virtual-1", "--off"])

    @patch("away_mode.display._set_mutter_power_save")
    @patch("away_mode.display._run_cmd")
    def test_wayland_dpms_fallback_when_no_virtual(self, mock_run, mock_power_save) -> None:
        mock_run.return_value = "Monitors:\n├──Monitor DP-3 (LG)\n│  ├──Current mode: 3840x2160@59.997\n"
        cfg = DisplayConfig(backend="wayland", virtual_connector="Virtual-1")
        backend = GnomeWaylandBackend(cfg)

        backend.enter_remote()
        self.assertTrue(backend.using_dpms_fallback)
        mock_power_save.assert_called_once_with(3)

        backend.enter_normal()
        self.assertFalse(backend.using_dpms_fallback)
        self.assertEqual(mock_power_save.call_args_list[-1].args[0], 0)

    @patch("away_mode.display._run_cmd")
    def test_x11_dpms_fallback_when_no_virtual(self, mock_run) -> None:
        mock_run.return_value = "DP-1 connected primary 2560x1440+0+0\n"
        cfg = DisplayConfig(backend="x11", virtual_connector="Virtual-1")
        backend = X11Backend(cfg)

        backend.enter_remote()
        self.assertTrue(backend.using_dpms_fallback)
        self.assertEqual(mock_run.call_args_list[-1].args[0], ["xset", "dpms", "force", "off"])

        backend.enter_normal()
        self.assertFalse(backend.using_dpms_fallback)
        self.assertEqual(mock_run.call_args_list[-1].args[0], ["xset", "dpms", "force", "on"])


if __name__ == "__main__":
    unittest.main()
