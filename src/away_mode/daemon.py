"""Main daemon orchestrating state machine, failsafe monitor, and HTTP server."""

from __future__ import annotations

import logging
import signal
import sys
import threading
import time
from pathlib import Path

from away_mode.config import Config, default_socket_path
from away_mode.display import create_display_backend
from away_mode.relay import RelayAgent
from away_mode.server import UnixControlServer, WebhookServer
from away_mode.state import Mode, StateManager

logger = logging.getLogger(__name__)


class AwayModeDaemon:
    """Coordinates display, power, failsafe input monitor, and webhook server."""

    def __init__(self, cfg: Config) -> None:
        self._cfg = cfg
        self._display = create_display_backend(cfg.display)

        if sys.platform == "win32":
            from away_mode.windows.failsafe import WindowsFailsafeMonitor
            from away_mode.windows.power import WindowsPowerManager
            from away_mode.windows.tray import WindowsTrayIndicator

            self._power = WindowsPowerManager(cfg.power)
            self._state = StateManager(
                display=self._display,
                power=self._power,
                initial_mode=Mode.NORMAL,
            )
            self._failsafe = WindowsFailsafeMonitor(
                cfg=cfg.failsafe,
                on_trigger=self._handle_failsafe_trigger,
                should_sync_dpms_wake=lambda: (
                    self._state.mode == Mode.REMOTE
                    and getattr(self._display, "using_dpms_fallback", False)
                    and (time.monotonic() - getattr(self._display, "dpms_entered_at", 0.0)) > 2.0
                ),
            )
            self._unix_server = None
            self._stop_event = threading.Event()
            self._tray = WindowsTrayIndicator(
                cfg=cfg.tray,
                state_manager=self._state,
                on_exit=self._stop_event.set,
            )
        else:
            from away_mode.failsafe import FailsafeMonitor
            from away_mode.power import PowerManager
            from away_mode.tray import TrayIndicator

            self._power = PowerManager(cfg.power)
            # Reboot/startup initialization policy: always start in NORMAL mode
            self._state = StateManager(
                display=self._display,
                power=self._power,
                initial_mode=Mode.NORMAL,
            )
            self._failsafe = FailsafeMonitor(
                cfg=cfg.failsafe,
                on_trigger=self._handle_failsafe_trigger,
                should_sync_dpms_wake=lambda: (
                    self._state.mode == Mode.REMOTE
                    and getattr(self._display, "using_dpms_fallback", False)
                    and (time.monotonic() - getattr(self._display, "dpms_entered_at", 0.0)) > 2.0
                ),
            )
            sock_path = Path(cfg.server.socket_path) if cfg.server.socket_path else default_socket_path()
            self._unix_server = UnixControlServer(socket_path=sock_path, state_manager=self._state)
            self._tray = TrayIndicator(cfg=cfg.tray, state_manager=self._state)

        self._server = WebhookServer(cfg=cfg.server, state_manager=self._state)
        self._relay = RelayAgent(relay_url=cfg.relay.url, state_manager=self._state)
        self._relay.subscribe_status(self._tray.update_relay_status)
        if not hasattr(self, "_stop_event"):
            self._stop_event = threading.Event()

    def _handle_failsafe_trigger(self, reason: str) -> None:
        try:
            self._state.set_mode(Mode.NORMAL, reason=reason)
        except Exception:
            logger.exception("Failed to transition to NORMAL on failsafe trigger (%s)", reason)

    def start(self) -> None:
        logger.info("Starting away-mode daemon (initial mode: %s)", self._state.mode.value)
        if self._unix_server is not None:
            self._unix_server.start()
        self._server.start()
        if hasattr(self._power, "start_monitoring"):
            self._power.start_monitoring(
                get_mode=lambda: self._state.mode.value,
                on_update=self._state.notify_telemetry,
            )
        self._failsafe.start()
        self._tray.start()
        self._relay.start()

    def stop(self) -> None:
        logger.info("Stopping away-mode daemon")
        self._relay.stop()
        self._tray.stop()
        self._failsafe.stop()
        if hasattr(self._power, "stop_monitoring"):
            self._power.stop_monitoring()
        self._server.stop()
        if self._unix_server is not None:
            self._unix_server.stop()
        try:
            if self._state.mode == Mode.REMOTE:
                self._state.set_mode(Mode.NORMAL, reason="daemon_shutdown")
            else:
                self._power.cleanup()
        except Exception:
            logger.exception("Error restoring NORMAL mode during shutdown")
        self._stop_event.set()

    def run_forever(self) -> None:
        def _on_signal(signum: int, _frame) -> None:
            logger.info("Received signal %s", signum)
            self._stop_event.set()

        signal.signal(signal.SIGTERM, _on_signal)
        signal.signal(signal.SIGINT, _on_signal)

        self.start()
        try:
            while not self._stop_event.is_set():
                self._stop_event.wait(timeout=1.0)
        finally:
            self.stop()
