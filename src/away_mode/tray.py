"""Ubuntu top status bar (AppIndicator) tray integration."""

from __future__ import annotations

import logging
import os
import subprocess
import sys
import threading
from dataclasses import dataclass
from typing import Any

from away_mode.config import TrayConfig
from away_mode.state import Mode, StateManager, TransitionResult

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class TrayPresentation:
    icon_name: str
    panel_label: str
    status_text: str
    toggle_text: str


def presentation_for_mode(mode: Mode) -> TrayPresentation:
    """Return icon, panel label, and menu labels for the given mode."""
    if mode == Mode.REMOTE:
        return TrayPresentation(
            icon_name="preferences-desktop-remote-desktop-symbolic",
            panel_label="REMOTE",
            status_text="상태: REMOTE (물리 모니터 OFF)",
            toggle_text="원격 모드 끄기 (NORMAL로 복귀)",
        )
    return TrayPresentation(
        icon_name="video-display-symbolic",
        panel_label="NORMAL",
        status_text="상태: NORMAL (물리 모니터 ON)",
        toggle_text="원격 모드 켜기 (REMOTE 전환)",
    )


def _load_appindicator() -> tuple[Any, Any, Any] | None:
    """Try loading Gtk 3.0 and AyatanaAppIndicator3 / AppIndicator3."""
    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        logger.info("No GUI display environment; skipping top bar tray indicator")
        return None

    try:
        import gi

        gi.require_version("Gtk", "3.0")
        from gi.repository import GLib, Gtk
    except Exception as exc:
        logger.warning("GTK 3.0 unavailable; tray indicator disabled: %s", exc)
        return None

    for ns in ("AyatanaAppIndicator3", "AppIndicator3"):
        try:
            gi.require_version(ns, "0.1")
            mod = __import__(f"gi.repository.{ns}", fromlist=[ns])
            return Gtk, GLib, mod
        except Exception:
            continue

    logger.warning(
        "AppIndicator typelib not found; top bar icon disabled. "
        "Install with: sudo apt install -y gir1.2-ayatanaappindicator3-0.1"
    )
    return None


class TrayIndicator:
    """Manages the Ubuntu top status bar icon and toggle menu."""

    def __init__(self, cfg: TrayConfig, state_manager: StateManager) -> None:
        self._cfg = cfg
        self._state_manager = state_manager
        self._gtk: Any = None
        self._glib: Any = None
        self._indicator: Any = None
        self._status_item: Any = None
        self._toggle_item: Any = None
        self._thread: threading.Thread | None = None
        self._started = False

    def start(self) -> None:
        if not self._cfg.enabled:
            logger.info("Tray indicator disabled by configuration")
            return
        loaded = _load_appindicator()
        if loaded is None:
            return

        self._gtk, self._glib, appind = loaded
        pres = presentation_for_mode(self._state_manager.mode)

        self._indicator = appind.Indicator.new(
            "away-mode",
            pres.icon_name,
            appind.IndicatorCategory.SYSTEM_SERVICES,
        )
        self._indicator.set_status(appind.IndicatorStatus.ACTIVE)
        self._indicator.set_label(pres.panel_label, "REMOTE")

        menu = self._gtk.Menu()

        self._status_item = self._gtk.MenuItem(label=pres.status_text)
        self._status_item.set_sensitive(False)
        menu.append(self._status_item)

        menu.append(self._gtk.SeparatorMenuItem())

        self._toggle_item = self._gtk.MenuItem(label=pres.toggle_text)
        self._toggle_item.connect("activate", self._on_toggle_clicked)
        menu.append(self._toggle_item)

        settings_item = self._gtk.MenuItem(label="설정...")
        settings_item.connect("activate", self._on_settings_clicked)
        menu.append(settings_item)

        menu.show_all()
        self._indicator.set_menu(menu)

        self._state_manager.subscribe(self._on_state_changed)
        self._started = True
        self._thread = threading.Thread(target=self._gtk.main, name="away-mode-tray", daemon=True)
        self._thread.start()
        logger.info("Top bar tray indicator started")

    def _on_toggle_clicked(self, _widget: Any) -> None:
        def _worker() -> None:
            try:
                self._state_manager.toggle(reason="tray")
            except Exception:
                logger.exception("Failed to toggle mode from tray menu")

        threading.Thread(target=_worker, name="away-mode-tray-toggle", daemon=True).start()

    def _on_settings_clicked(self, _widget: Any) -> None:
        try:
            subprocess.Popen(
                [sys.executable, "-m", "away_mode.cli", "gui"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except Exception:
            logger.exception("Failed to launch settings GUI")

    def _on_state_changed(self, result: TransitionResult) -> None:
        if not self._started or self._glib is None:
            return
        self._glib.idle_add(self._apply_presentation, result.current)

    def _apply_presentation(self, mode: Mode) -> bool:
        pres = presentation_for_mode(mode)
        if self._indicator is not None:
            self._indicator.set_icon_full(pres.icon_name, pres.panel_label)
            self._indicator.set_label(pres.panel_label, "REMOTE")
        if self._status_item is not None:
            self._status_item.set_label(pres.status_text)
        if self._toggle_item is not None:
            self._toggle_item.set_label(pres.toggle_text)
        return False

    def stop(self) -> None:
        if self._started and self._glib is not None and self._gtk is not None:
            self._glib.idle_add(self._gtk.main_quit)
            if self._thread is not None:
                self._thread.join(timeout=3)
            self._started = False
            logger.info("Top bar tray indicator stopped")
