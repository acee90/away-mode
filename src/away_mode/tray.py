"""Ubuntu top status bar tray integration (AppIndicator or built-in DBus StatusNotifierItem)."""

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

_SNI_XML = """
<node>
  <interface name="org.kde.StatusNotifierItem">
    <property name="Category" type="s" access="read"/>
    <property name="Id" type="s" access="read"/>
    <property name="Title" type="s" access="read"/>
    <property name="Status" type="s" access="read"/>
    <property name="IconName" type="s" access="read"/>
    <property name="XAyatanaLabel" type="s" access="read"/>
    <property name="Menu" type="o" access="read"/>
    <method name="Activate">
      <arg type="i" name="x" direction="in"/>
      <arg type="i" name="y" direction="in"/>
    </method>
    <signal name="NewIcon"/>
    <signal name="NewStatus">
      <arg type="s" name="status"/>
    </signal>
    <signal name="XAyatanaNewLabel">
      <arg type="s" name="label"/>
      <arg type="s" name="guide"/>
    </signal>
  </interface>
</node>
"""

_DBUSMENU_XML = """
<node>
  <interface name="com.canonical.dbusmenu">
    <property name="Version" type="u" access="read"/>
    <property name="Status" type="s" access="read"/>
    <method name="GetLayout">
      <arg type="i" name="parentId" direction="in"/>
      <arg type="i" name="recursionDepth" direction="in"/>
      <arg type="as" name="propertyNames" direction="in"/>
      <arg type="u" name="revision" direction="out"/>
      <arg type="(ia{sv}av)" name="layout" direction="out"/>
    </method>
    <method name="Event">
      <arg type="i" name="id" direction="in"/>
      <arg type="s" name="eventId" direction="in"/>
      <arg type="v" name="data" direction="in"/>
      <arg type="u" name="timestamp" direction="in"/>
    </method>
    <method name="AboutToShow">
      <arg type="i" name="id" direction="in"/>
      <arg type="b" name="needUpdate" direction="out"/>
    </method>
    <signal name="LayoutUpdated">
      <arg type="u" name="revision"/>
      <arg type="i" name="parent"/>
    </signal>
  </interface>
</node>
"""


@dataclass(frozen=True)
class TrayPresentation:
    icon_name: str
    panel_label: str
    status_text: str
    toggle_text: str


_PANEL_LABEL_GUIDE = "모니터 OFF"


def presentation_for_mode(mode: Mode) -> TrayPresentation:
    """Return icon, panel label, and menu labels for the given mode."""
    if mode == Mode.REMOTE:
        return TrayPresentation(
            icon_name="preferences-desktop-remote-desktop-symbolic",
            panel_label="모니터 OFF",
            status_text="모니터 OFF · 가상 화면 사용",
            toggle_text="모니터 켜기",
        )
    return TrayPresentation(
        icon_name="video-display-symbolic",
        panel_label="모니터 ON",
        status_text="모니터 ON",
        toggle_text="모니터 끄기",
    )


def _launch_settings_gui() -> None:
    try:
        subprocess.Popen(
            [sys.executable, "-m", "away_mode.cli", "gui"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except Exception:
        logger.exception("Failed to launch settings GUI")


def _launch_pair_gui() -> None:
    try:
        subprocess.Popen(
            [sys.executable, "-m", "away_mode.cli", "pair", "--gui"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except Exception:
        logger.exception("Failed to launch pairing GUI")


def format_relay_status(relay_connected: bool, client_count: int) -> str:
    if not relay_connected:
        return "연결된 기기: 릴레이 미연결"
    if client_count <= 0:
        return "연결된 기기: 0대 (대기 중)"
    return f"연결된 기기: {client_count}대 연결됨"


def _load_appindicator() -> tuple[Any, Any, Any] | None:
    """Try loading Gtk 3.0 and AyatanaAppIndicator3 / AppIndicator3."""
    try:
        import gi

        gi.require_version("Gtk", "3.0")
        from gi.repository import GLib, Gtk
    except Exception:
        return None

    for ns in ("AyatanaAppIndicator3", "AppIndicator3"):
        try:
            gi.require_version(ns, "0.1")
            mod = __import__(f"gi.repository.{ns}", fromlist=[ns])
            return Gtk, GLib, mod
        except Exception:
            continue
    return None


class _DBusStatusNotifierTray:
    """Built-in StatusNotifierItem + dbusmenu implementation using Gio (zero extra apt deps)."""

    def __init__(self, state_manager: StateManager) -> None:
        from gi.repository import Gio, GLib

        self._Gio = Gio
        self._GLib = GLib
        self._sm = state_manager
        self._bus: Any = None
        self._loop: Any = None
        self._thread: threading.Thread | None = None
        self._revision = 1
        self._reg_ids: list[int] = []
        self._relay_connected = False
        self._client_count = 0

    def update_relay_status(self, relay_connected: bool, client_count: int) -> None:
        self._relay_connected = relay_connected
        self._client_count = client_count
        if self._loop is not None and self._bus is not None:
            self._GLib.idle_add(self._emit_updates)

    def start(self) -> bool:
        try:
            self._bus = self._Gio.bus_get_sync(self._Gio.BusType.SESSION, None)
            sni_info = self._Gio.DBusNodeInfo.new_for_xml(_SNI_XML)
            menu_info = self._Gio.DBusNodeInfo.new_for_xml(_DBUSMENU_XML)
        except Exception as exc:
            logger.warning("DBus session unavailable for tray icon: %s", exc)
            return False

        self._reg_ids.append(
            self._bus.register_object(
                "/StatusNotifierItem",
                sni_info.interfaces[0],
                self._on_sni_call,
                self._on_sni_prop,
                None,
            )
        )
        self._reg_ids.append(
            self._bus.register_object(
                "/MenuBar",
                menu_info.interfaces[0],
                self._on_menu_call,
                self._on_menu_prop,
                None,
            )
        )

        unique_name = self._bus.get_unique_name()
        try:
            self._bus.call_sync(
                "org.kde.StatusNotifierWatcher",
                "/StatusNotifierWatcher",
                "org.kde.StatusNotifierWatcher",
                "RegisterStatusNotifierItem",
                self._GLib.Variant("(s)", (unique_name,)),
                None,
                self._Gio.DBusCallFlags.NONE,
                2000,
                None,
            )
        except Exception as exc:
            logger.info("StatusNotifierWatcher not registered (%s); tray icon skipped", exc)
            self._unregister()
            return False

        self._sm.subscribe(self._on_state_changed)
        self._loop = self._GLib.MainLoop()
        self._thread = threading.Thread(target=self._loop.run, name="away-mode-dbus-tray", daemon=True)
        self._thread.start()
        logger.info("Top bar tray indicator started (built-in DBus StatusNotifierItem)")
        return True

    def _unregister(self) -> None:
        if self._bus is not None:
            for reg_id in self._reg_ids:
                try:
                    self._bus.unregister_object(reg_id)
                except Exception:
                    pass
            self._reg_ids.clear()

    def _on_state_changed(self, _res: TransitionResult) -> None:
        if self._loop is None or self._bus is None:
            return
        self._GLib.idle_add(self._emit_updates)

    def _emit_updates(self) -> bool:
        if self._bus is None:
            return False
        pres = presentation_for_mode(self._sm.mode)
        self._revision += 1
        try:
            self._bus.emit_signal(
                None, "/StatusNotifierItem", "org.kde.StatusNotifierItem", "NewIcon", None
            )
            self._bus.emit_signal(
                None,
                "/StatusNotifierItem",
                "org.kde.StatusNotifierItem",
                "XAyatanaNewLabel",
                self._GLib.Variant("(ss)", (pres.panel_label, _PANEL_LABEL_GUIDE)),
            )
            self._bus.emit_signal(
                None,
                "/MenuBar",
                "com.canonical.dbusmenu",
                "LayoutUpdated",
                self._GLib.Variant("(ui)", (self._revision, 0)),
            )
        except Exception:
            pass
        return False

    def _on_sni_prop(self, _conn, _sender, _path, _iface, prop_name: str):
        GLib = self._GLib
        pres = presentation_for_mode(self._sm.mode)
        props = {
            "Category": GLib.Variant("s", "SystemServices"),
            "Id": GLib.Variant("s", "away-mode"),
            "Title": GLib.Variant("s", "Away Mode"),
            "Status": GLib.Variant("s", "Active"),
            "IconName": GLib.Variant("s", pres.icon_name),
            "XAyatanaLabel": GLib.Variant("s", pres.panel_label),
            "Menu": GLib.Variant("o", "/MenuBar"),
        }
        return props.get(prop_name)

    def _on_sni_call(self, _conn, _sender, _path, _iface, method_name: str, _params, invocation):
        if method_name == "Activate":
            self._toggle_async()
        invocation.return_value(None)

    def _on_menu_prop(self, _conn, _sender, _path, _iface, prop_name: str):
        GLib = self._GLib
        if prop_name == "Version":
            return GLib.Variant("u", 3)
        if prop_name == "Status":
            return GLib.Variant("s", "normal")
        return None

    def _menu_item(self, item_id: int, label: str, enabled: bool = True, item_type: str = "standard"):
        GLib = self._GLib
        if item_type == "separator":
            props = {"type": GLib.Variant("s", "separator")}
        else:
            props = {
                "label": GLib.Variant("s", label),
                "enabled": GLib.Variant("b", enabled),
                "visible": GLib.Variant("b", True),
            }
        return GLib.Variant("(ia{sv}av)", (item_id, props, []))

    def _on_menu_call(self, _conn, _sender, _path, _iface, method_name: str, params, invocation):
        GLib = self._GLib
        if method_name == "GetLayout":
            pres = presentation_for_mode(self._sm.mode)
            relay_text = format_relay_status(self._relay_connected, self._client_count)
            children = [
                self._menu_item(1, pres.status_text, enabled=False),
                self._menu_item(2, relay_text, enabled=False),
                self._menu_item(3, "", item_type="separator"),
                self._menu_item(4, "기기 연결 (QR / 페어링 코드)...", enabled=True),
                self._menu_item(5, pres.toggle_text, enabled=True),
                self._menu_item(6, "설정...", enabled=True),
            ]
            root = (0, {"children-display": GLib.Variant("s", "submenu")}, children)
            invocation.return_value(GLib.Variant("(u(ia{sv}av))", (self._revision, root)))
            return

        if method_name == "AboutToShow":
            invocation.return_value(GLib.Variant("(b)", (False,)))
            return

        if method_name == "Event":
            item_id, event_id, _data, _ts = params.unpack()
            if event_id == "clicked":
                if item_id == 4:
                    _launch_pair_gui()
                elif item_id == 5:
                    self._toggle_async()
                elif item_id == 6:
                    _launch_settings_gui()
            invocation.return_value(None)
            return

        invocation.return_value(None)

    def _toggle_async(self) -> None:
        threading.Thread(
            target=lambda: self._sm.toggle(reason="tray"),
            name="away-mode-tray-toggle",
            daemon=True,
        ).start()

    def stop(self) -> None:
        if self._loop is not None:
            self._GLib.idle_add(self._loop.quit)
            if self._thread is not None:
                self._thread.join(timeout=3)
            self._loop = None
        self._unregister()


class TrayIndicator:
    """Manages the Ubuntu top status bar icon and toggle menu."""

    def __init__(self, cfg: TrayConfig, state_manager: StateManager) -> None:
        self._cfg = cfg
        self._state_manager = state_manager
        self._gtk: Any = None
        self._glib: Any = None
        self._indicator: Any = None
        self._status_item: Any = None
        self._relay_item: Any = None
        self._toggle_item: Any = None
        self._thread: threading.Thread | None = None
        self._started = False
        self._dbus_tray: _DBusStatusNotifierTray | None = None
        self._relay_connected = False
        self._client_count = 0

    def update_relay_status(self, relay_connected: bool, client_count: int) -> None:
        self._relay_connected = relay_connected
        self._client_count = client_count
        if self._dbus_tray is not None:
            self._dbus_tray.update_relay_status(relay_connected, client_count)
        elif self._started and self._glib is not None:
            self._glib.idle_add(self._apply_relay_label)

    def _apply_relay_label(self) -> bool:
        if self._relay_item is not None:
            self._relay_item.set_label(format_relay_status(self._relay_connected, self._client_count))
        return False

    def start(self) -> None:
        if not self._cfg.enabled:
            logger.info("Tray indicator disabled by configuration")
            return
        if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
            logger.info("No GUI display environment; skipping top bar tray indicator")
            return

        # Prefer pure-DBus StatusNotifierItem so monitor hot-swap / Wayland reconfiguration
        # never triggers a fatal GDK "Error reading events from display" exit in the daemon.
        dbus_tray = _DBusStatusNotifierTray(self._state_manager)
        dbus_tray.update_relay_status(self._relay_connected, self._client_count)
        if dbus_tray.start():
            self._dbus_tray = dbus_tray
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
        self._indicator.set_label(pres.panel_label, _PANEL_LABEL_GUIDE)

        menu = self._gtk.Menu()

        self._status_item = self._gtk.MenuItem(label=pres.status_text)
        self._status_item.set_sensitive(False)
        menu.append(self._status_item)

        self._relay_item = self._gtk.MenuItem(label=format_relay_status(self._relay_connected, self._client_count))
        self._relay_item.set_sensitive(False)
        menu.append(self._relay_item)

        menu.append(self._gtk.SeparatorMenuItem())

        pair_item = self._gtk.MenuItem(label="기기 연결 (QR / 페어링 코드)...")
        pair_item.connect("activate", lambda _w: _launch_pair_gui())
        menu.append(pair_item)

        self._toggle_item = self._gtk.MenuItem(label=pres.toggle_text)
        self._toggle_item.connect("activate", self._on_toggle_clicked)
        menu.append(self._toggle_item)

        settings_item = self._gtk.MenuItem(label="설정...")
        settings_item.connect("activate", lambda _w: _launch_settings_gui())
        menu.append(settings_item)

        menu.show_all()
        self._indicator.set_menu(menu)

        self._state_manager.subscribe(self._on_state_changed)
        self._started = True
        self._thread = threading.Thread(target=self._gtk.main, name="away-mode-tray", daemon=True)
        self._thread.start()
        logger.info("Top bar tray indicator started (AppIndicator)")

    def _on_toggle_clicked(self, _widget: Any) -> None:
        threading.Thread(
            target=lambda: self._state_manager.toggle(reason="tray"),
            name="away-mode-tray-toggle",
            daemon=True,
        ).start()

    def _on_state_changed(self, result: TransitionResult) -> None:
        if not self._started or self._glib is None:
            return
        self._glib.idle_add(self._apply_presentation, result.current)

    def _apply_presentation(self, mode: Mode) -> bool:
        pres = presentation_for_mode(mode)
        if self._indicator is not None:
            self._indicator.set_icon_full(pres.icon_name, pres.panel_label)
            self._indicator.set_label(pres.panel_label, _PANEL_LABEL_GUIDE)
        if self._status_item is not None:
            self._status_item.set_label(pres.status_text)
        if self._toggle_item is not None:
            self._toggle_item.set_label(pres.toggle_text)
        return False

    def stop(self) -> None:
        if self._dbus_tray is not None:
            self._dbus_tray.stop()
            self._dbus_tray = None
        if self._started and self._glib is not None and self._gtk is not None:
            self._glib.idle_add(self._gtk.main_quit)
            if self._thread is not None:
                self._thread.join(timeout=3)
            self._started = False
            logger.info("Top bar tray indicator stopped")
