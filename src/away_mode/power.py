"""Power & sleep inhibition controller."""

from __future__ import annotations

import logging
import subprocess
from dataclasses import dataclass

from away_mode.config import PowerConfig

logger = logging.getLogger(__name__)


@dataclass
class _SavedGnomePower:
    idle_delay: str | None = None
    sleep_ac_type: str | None = None
    sleep_battery_type: str | None = None
    lock_enabled: str | None = None
    idle_activation_enabled: str | None = None


class PowerManager:
    """Inhibits OS suspend/idle sleep during REMOTE mode and restores on NORMAL."""

    def __init__(self, cfg: PowerConfig) -> None:
        self._cfg = cfg
        self._inhibit_proc: subprocess.Popen | None = None
        self._saved_gnome: _SavedGnomePower | None = None

    @staticmethod
    def _gsettings_get(schema: str, key: str) -> str | None:
        proc = subprocess.run(["gsettings", "get", schema, key], capture_output=True, text=True, check=False)
        if proc.returncode == 0:
            return proc.stdout.strip()
        return None

    @staticmethod
    def _gsettings_set(schema: str, key: str, value: str) -> None:
        proc = subprocess.run(["gsettings", "set", schema, key, value], capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            logger.warning("gsettings set %s %s %s failed: %s", schema, key, value, proc.stderr.strip())

    def enter_remote(self) -> None:
        if self._cfg.inhibit_sleep and self._inhibit_proc is None:
            try:
                # Hold an inhibitor lock for idle, sleep, and lid switch while REMOTE is active
                self._inhibit_proc = subprocess.Popen(
                    [
                        "systemd-inhibit",
                        "--what=idle:sleep:handle-lid-switch",
                        "--who=away-mode",
                        "--why=Remote control mode active (Always On)",
                        "--mode=block",
                        "sleep",
                        "infinity",
                    ],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                logger.info("Started systemd-inhibit lock (pid=%s)", self._inhibit_proc.pid)
            except FileNotFoundError:
                logger.warning("systemd-inhibit not found; skipping inhibitor lock")

        if self._cfg.manage_gnome_power and self._saved_gnome is None:
            self._saved_gnome = _SavedGnomePower(
                idle_delay=self._gsettings_get("org.gnome.desktop.session", "idle-delay"),
                sleep_ac_type=self._gsettings_get("org.gnome.settings-daemon.plugins.power", "sleep-inactive-ac-type"),
                sleep_battery_type=self._gsettings_get(
                    "org.gnome.settings-daemon.plugins.power", "sleep-inactive-battery-type"
                ),
                lock_enabled=self._gsettings_get("org.gnome.desktop.screensaver", "lock-enabled"),
                idle_activation_enabled=self._gsettings_get(
                    "org.gnome.desktop.screensaver", "idle-activation-enabled"
                ),
            )
            if self._saved_gnome.idle_delay is not None:
                self._gsettings_set("org.gnome.desktop.session", "idle-delay", "uint32 0")
            if self._saved_gnome.sleep_ac_type is not None:
                self._gsettings_set("org.gnome.settings-daemon.plugins.power", "sleep-inactive-ac-type", "'nothing'")
            if self._saved_gnome.sleep_battery_type is not None:
                self._gsettings_set(
                    "org.gnome.settings-daemon.plugins.power", "sleep-inactive-battery-type", "'nothing'"
                )
            if self._saved_gnome.lock_enabled is not None:
                self._gsettings_set("org.gnome.desktop.screensaver", "lock-enabled", "false")
            if self._saved_gnome.idle_activation_enabled is not None:
                self._gsettings_set("org.gnome.desktop.screensaver", "idle-activation-enabled", "false")
            logger.info("Applied GNOME Always-On power settings")

    def enter_normal(self) -> None:
        if self._inhibit_proc is not None:
            try:
                self._inhibit_proc.terminate()
                self._inhibit_proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self._inhibit_proc.kill()
            finally:
                self._inhibit_proc = None
            logger.info("Released systemd-inhibit lock")

        if self._cfg.manage_gnome_power and self._saved_gnome is not None:
            if self._saved_gnome.idle_delay is not None:
                self._gsettings_set("org.gnome.desktop.session", "idle-delay", self._saved_gnome.idle_delay)
            if self._saved_gnome.sleep_ac_type is not None:
                self._gsettings_set(
                    "org.gnome.settings-daemon.plugins.power",
                    "sleep-inactive-ac-type",
                    self._saved_gnome.sleep_ac_type,
                )
            if self._saved_gnome.sleep_battery_type is not None:
                self._gsettings_set(
                    "org.gnome.settings-daemon.plugins.power",
                    "sleep-inactive-battery-type",
                    self._saved_gnome.sleep_battery_type,
                )
            if self._saved_gnome.lock_enabled is not None:
                self._gsettings_set("org.gnome.desktop.screensaver", "lock-enabled", self._saved_gnome.lock_enabled)
            if self._saved_gnome.idle_activation_enabled is not None:
                self._gsettings_set(
                    "org.gnome.desktop.screensaver",
                    "idle-activation-enabled",
                    self._saved_gnome.idle_activation_enabled,
                )
            self._saved_gnome = None
            logger.info("Restored original GNOME power settings")

    def cleanup(self) -> None:
        """Ensure inhibitor lock and power settings are restored on shutdown."""
        self.enter_normal()


class MockPowerManager:
    """In-memory power manager for testing."""

    def __init__(self) -> None:
        self.inhibited = False

    def enter_remote(self) -> None:
        self.inhibited = True

    def enter_normal(self) -> None:
        self.inhibited = False

    def cleanup(self) -> None:
        self.inhibited = False
