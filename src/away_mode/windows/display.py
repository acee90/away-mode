"""Windows display controller using Win32 EnumDisplayDevicesW & ChangeDisplaySettingsExW."""

from __future__ import annotations

import ctypes
import logging
import sys
import time
from ctypes import wintypes
from dataclasses import dataclass

from away_mode.config import DisplayConfig
from away_mode.display import DisplayError

logger = logging.getLogger(__name__)

VIRTUAL_DISPLAY_MARKERS = (
    "virtual",
    "vdd",
    "idd",
    "parsec",
    "sudomaker",
    "meta",
    "dummy",
)

# Win32 constants
ENUM_CURRENT_SETTINGS = -1
ENUM_REGISTRY_SETTINGS = -2
DISPLAY_DEVICE_ATTACHED_TO_DESKTOP = 0x00000001
DISPLAY_DEVICE_PRIMARY_DEVICE = 0x00000004
CDS_UPDATEREGISTRY = 0x00000001
CDS_SET_PRIMARY = 0x00000010
CDS_NORESET = 0x10000000
DISP_CHANGE_SUCCESSFUL = 0

DM_POSITION = 0x00000020
DM_PELSWIDTH = 0x00080000
DM_PELSHEIGHT = 0x00100000
DM_DISPLAYFREQUENCY = 0x00400000

HWND_BROADCAST = 0xFFFF
WM_SYSCOMMAND = 0x0112
SC_MONITORPOWER = 0xF170
MONITOR_ON = -1
MONITOR_OFF = 2
MOUSEEVENTF_MOVE = 0x0001


@dataclass
class WinDisplayDevice:
    device_name: str
    device_string: str
    attached: bool
    primary: bool
    is_virtual: bool
    width: int = 0
    height: int = 0
    freq: int = 0
    pos_x: int = 0
    pos_y: int = 0


def is_virtual_display_name(device_name: str, device_string: str, configured_virtual: str = "") -> bool:
    if configured_virtual and (
        device_name.lower() == configured_virtual.lower()
        or configured_virtual.lower() in device_string.lower()
    ):
        return True
    combined = f"{device_name} {device_string}".lower()
    return any(marker in combined for marker in VIRTUAL_DISPLAY_MARKERS)


def _make_display_device_struct():
    class DISPLAY_DEVICEW(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("DeviceName", wintypes.WCHAR * 32),
            ("DeviceString", wintypes.WCHAR * 128),
            ("StateFlags", wintypes.DWORD),
            ("DeviceID", wintypes.WCHAR * 128),
            ("DeviceKey", wintypes.WCHAR * 128),
        ]

    return DISPLAY_DEVICEW


def _make_devmode_struct():
    class POINTL(ctypes.Structure):
        _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]

    class DEVMODEW(ctypes.Structure):
        _fields_ = [
            ("dmDeviceName", wintypes.WCHAR * 32),
            ("dmSpecVersion", wintypes.WORD),
            ("dmDriverVersion", wintypes.WORD),
            ("dmSize", wintypes.WORD),
            ("dmDriverExtra", wintypes.WORD),
            ("dmFields", wintypes.DWORD),
            ("dmPosition", POINTL),
            ("dmDisplayOrientation", wintypes.DWORD),
            ("dmDisplayFixedOutput", wintypes.DWORD),
            ("dmColor", ctypes.c_short),
            ("dmDuplex", ctypes.c_short),
            ("dmYResolution", ctypes.c_short),
            ("dmTTOption", ctypes.c_short),
            ("dmCollate", ctypes.c_short),
            ("dmFormName", wintypes.WCHAR * 32),
            ("dmLogPixels", wintypes.WORD),
            ("dmBitsPerPel", wintypes.DWORD),
            ("dmPelsWidth", wintypes.DWORD),
            ("dmPelsHeight", wintypes.DWORD),
            ("dmDisplayFlags", wintypes.DWORD),
            ("dmDisplayFrequency", wintypes.DWORD),
            ("dmICMMethod", wintypes.DWORD),
            ("dmICMIntent", wintypes.DWORD),
            ("dmMediaType", wintypes.DWORD),
            ("dmDitherType", wintypes.DWORD),
            ("dmReserved1", wintypes.DWORD),
            ("dmReserved2", wintypes.DWORD),
            ("dmPanningWidth", wintypes.DWORD),
            ("dmPanningHeight", wintypes.DWORD),
        ]

    return DEVMODEW


def parse_mode_string(mode_str: str) -> tuple[int, int, int]:
    """Parse '1920x1080@60.000' or '1920x1080' into (width, height, freq)."""
    if not mode_str:
        return 1920, 1080, 60
    res_part, _, freq_part = mode_str.partition("@")
    w_str, _, h_str = res_part.lower().partition("x")
    try:
        w = int(w_str)
        h = int(h_str)
    except ValueError:
        w, h = 1920, 1080
    try:
        freq = int(round(float(freq_part))) if freq_part else 60
    except ValueError:
        freq = 60
    return w, h, freq


class WindowsDisplayBackend:
    """Display controller for Windows 10/11 via Win32 Display Settings API."""

    def __init__(self, cfg: DisplayConfig) -> None:
        self._cfg = cfg
        self._saved_physical: list[WinDisplayDevice] = []
        self._using_dpms_fallback = False
        self._dpms_entered_at = 0.0

    @property
    def using_dpms_fallback(self) -> bool:
        return self._using_dpms_fallback

    @property
    def dpms_entered_at(self) -> float:
        return self._dpms_entered_at

    def _set_monitor_power(self, state: int) -> None:
        if sys.platform != "win32":
            return
        user32 = ctypes.windll.user32
        user32.PostMessageW(HWND_BROADCAST, WM_SYSCOMMAND, SC_MONITORPOWER, state)
        if state == MONITOR_ON:
            # Tiny 0-delta mouse move ensures Windows wakes the display reliably
            user32.mouse_event(MOUSEEVENTF_MOVE, 0, 0, 0, 0)

    def _enumerate_displays(self) -> list[WinDisplayDevice]:
        if sys.platform != "win32":
            raise DisplayError("WindowsDisplayBackend can only run on Windows")
        user32 = ctypes.windll.user32
        DISPLAY_DEVICEW = _make_display_device_struct()
        DEVMODEW = _make_devmode_struct()

        devices: list[WinDisplayDevice] = []
        idx = 0
        while True:
            dd = DISPLAY_DEVICEW()
            dd.cb = ctypes.sizeof(dd)
            if not user32.EnumDisplayDevicesW(None, idx, ctypes.byref(dd), 0):
                break
            idx += 1

            attached = bool(dd.StateFlags & DISPLAY_DEVICE_ATTACHED_TO_DESKTOP)
            primary = bool(dd.StateFlags & DISPLAY_DEVICE_PRIMARY_DEVICE)
            is_virt = is_virtual_display_name(dd.DeviceName, dd.DeviceString, self._cfg.virtual_connector)

            w = h = freq = pos_x = pos_y = 0
            dm = DEVMODEW()
            dm.dmSize = ctypes.sizeof(dm)
            if user32.EnumDisplaySettingsW(dd.DeviceName, ENUM_CURRENT_SETTINGS, ctypes.byref(dm)):
                w, h, freq = dm.dmPelsWidth, dm.dmPelsHeight, dm.dmDisplayFrequency
                pos_x, pos_y = dm.dmPosition.x, dm.dmPosition.y
            elif user32.EnumDisplaySettingsW(dd.DeviceName, ENUM_REGISTRY_SETTINGS, ctypes.byref(dm)):
                w, h, freq = dm.dmPelsWidth, dm.dmPelsHeight, dm.dmDisplayFrequency
                pos_x, pos_y = dm.dmPosition.x, dm.dmPosition.y

            devices.append(
                WinDisplayDevice(
                    device_name=dd.DeviceName,
                    device_string=dd.DeviceString,
                    attached=attached,
                    primary=primary,
                    is_virtual=is_virt,
                    width=w,
                    height=h,
                    freq=freq,
                    pos_x=pos_x,
                    pos_y=pos_y,
                )
            )
        return devices

    def _apply_mode(
        self,
        device_name: str,
        width: int,
        height: int,
        freq: int,
        pos_x: int,
        pos_y: int,
        primary: bool,
        attach: bool,
        persist: bool = False,
    ) -> None:
        user32 = ctypes.windll.user32
        DEVMODEW = _make_devmode_struct()
        dm = DEVMODEW()
        dm.dmSize = ctypes.sizeof(dm)
        dm.dmFields = DM_PELSWIDTH | DM_PELSHEIGHT | DM_POSITION
        dm.dmPosition.x = pos_x
        dm.dmPosition.y = pos_y
        if attach:
            dm.dmPelsWidth = width
            dm.dmPelsHeight = height
            if freq > 0:
                dm.dmFields |= DM_DISPLAYFREQUENCY
                dm.dmDisplayFrequency = freq
        else:
            dm.dmPelsWidth = 0
            dm.dmPelsHeight = 0

        # Never persist REMOTE monitor-off state to Windows Registry so reboots always recover
        flags = CDS_NORESET | (CDS_UPDATEREGISTRY if persist else 0)
        if primary and attach:
            flags |= CDS_SET_PRIMARY

        rc = user32.ChangeDisplaySettingsExW(device_name, ctypes.byref(dm), None, flags, None)
        if rc != DISP_CHANGE_SUCCESSFUL:
            raise DisplayError(f"ChangeDisplaySettingsExW({device_name}) failed with code {rc}")

    def _commit_changes(self) -> None:
        user32 = ctypes.windll.user32
        rc = user32.ChangeDisplaySettingsExW(None, None, None, 0, None)
        if rc != DISP_CHANGE_SUCCESSFUL:
            raise DisplayError(f"ChangeDisplaySettingsExW(commit) failed with code {rc}")

    def enter_remote(self) -> None:
        devices = self._enumerate_displays()
        physical = [d for d in devices if not d.is_virtual and d.attached]
        virtual = next((d for d in devices if d.is_virtual), None)

        if virtual is None:
            logger.info("No virtual display driver found; turning off monitor via Windows SC_MONITORPOWER")
            self._using_dpms_fallback = True
            self._dpms_entered_at = time.monotonic()
            self._set_monitor_power(MONITOR_OFF)
            return

        self._using_dpms_fallback = False
        if not physical:
            logger.warning("No active physical display detected; ensuring virtual display is primary")

        self._saved_physical = physical
        vw, vh, vfreq = parse_mode_string(self._cfg.virtual_mode)
        if virtual.width > 0 and not self._cfg.virtual_mode:
            vw, vh, vfreq = virtual.width, virtual.height, virtual.freq

        # Step 1: Enable virtual display as primary at (0, 0) (non-persistent in Registry)
        self._apply_mode(virtual.device_name, vw, vh, vfreq, 0, 0, primary=True, attach=True, persist=False)
        self._commit_changes()

        # Step 2: Detach all physical monitors (non-persistent in Registry)
        for phys in physical:
            self._apply_mode(phys.device_name, 0, 0, 0, 0, 0, primary=False, attach=False, persist=False)
        if physical:
            self._commit_changes()
        logger.info("Windows switched to REMOTE display: primary=%s, detached=%s", virtual.device_name, [p.device_name for p in physical])

    def enter_normal(self) -> None:
        if self._using_dpms_fallback:
            self._set_monitor_power(MONITOR_ON)
            self._using_dpms_fallback = False
            logger.info("Windows woke monitor via SC_MONITORPOWER")
            return

        devices = self._enumerate_displays()
        virtual = next((d for d in devices if d.is_virtual and d.attached), None)
        restore_list = self._saved_physical or [d for d in devices if not d.is_virtual]

        if not restore_list:
            raise DisplayError("Could not find physical display to restore")

        # Step 1: Re-enable physical monitor(s), primary first
        for idx, phys in enumerate(restore_list):
            pw = phys.width or 1920
            ph = phys.height or 1080
            pfreq = phys.freq or 60
            is_prim = phys.primary or (idx == 0)
            px = 0 if is_prim else phys.pos_x
            py = 0 if is_prim else phys.pos_y
            self._apply_mode(phys.device_name, pw, ph, pfreq, px, py, primary=is_prim, attach=True)
        self._commit_changes()

        # Step 2: Detach virtual display
        if virtual is not None:
            self._apply_mode(virtual.device_name, 0, 0, 0, 0, 0, primary=False, attach=False)
            self._commit_changes()
        logger.info("Windows switched to NORMAL display: restored=%s", [p.device_name for p in restore_list])
