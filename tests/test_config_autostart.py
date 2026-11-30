import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from away_mode.autostart import is_autostart_enabled, set_autostart_enabled
from away_mode.config import Config, load_config, save_config


class TestConfigAndAutostart(unittest.TestCase):
    def test_save_and_load_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            cfg_path = Path(tmpdir) / "config.toml"
            cfg = Config()
            cfg.display.virtual_connector = "HDMI-A-2"
            cfg.display.physical_connector = "DP-1"
            cfg.failsafe.right_click_count = 7
            cfg.failsafe.time_window_sec = 3.5
            cfg.server.host = "100.64.0.10"
            cfg.server.port = 9999
            cfg.server.token = 'tok"en\\1'
            cfg.tray.enabled = False

            save_config(cfg, cfg_path)
            loaded = load_config(cfg_path)

            self.assertEqual(loaded.display.virtual_connector, "HDMI-A-2")
            self.assertEqual(loaded.display.physical_connector, "DP-1")
            self.assertEqual(loaded.failsafe.right_click_count, 7)
            self.assertEqual(loaded.failsafe.time_window_sec, 3.5)
            self.assertEqual(loaded.server.host, "100.64.0.10")
            self.assertEqual(loaded.server.port, 9999)
            self.assertEqual(loaded.server.token, 'tok"en\\1')
            self.assertFalse(loaded.tray.enabled)

    @patch("away_mode.autostart._run_systemctl")
    def test_autostart_helpers(self, mock_ctl) -> None:
        mock_ctl.return_value = subprocess.CompletedProcess(["systemctl"], 0, stdout="enabled\n", stderr="")
        self.assertTrue(is_autostart_enabled())

        mock_ctl.return_value = subprocess.CompletedProcess(["systemctl"], 1, stdout="disabled\n", stderr="")
        self.assertFalse(is_autostart_enabled())

        mock_ctl.return_value = subprocess.CompletedProcess(["systemctl"], 0, stdout="", stderr="")
        ok, _ = set_autostart_enabled(True)
        self.assertTrue(ok)
        mock_ctl.assert_called_with(["enable", "away-mode.service"])


if __name__ == "__main__":
    unittest.main()
