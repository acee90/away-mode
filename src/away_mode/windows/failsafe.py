"""Windows physical input failsafe monitor using Win32 Raw Input API (WM_INPUT)."""

from __future__ import annotations

import ctypes
import logging
import sys
import threading
from collections.abc import Callable
from ctypes import wintypes

from away_mode.config import FailsafeConfig
from away_mode.failsafe import (
    EscTapDetector,
    KeyboardShortcutDetector,
    RightClickDetector,
    ecodes,
)

logger = logging.getLogger(__name__)

WM_INPUT = 0x00FF
WM_POWERBROADCAST = 0x0218
PBT_POWERSETTINGCHANGE = 0x8013
WM_DESTROY = 0x0002
WM_CLOSE = 0x0010
HWND_MESSAGE = -3

RID_INPUT = 0x10000003
RIDEV_INPUTSINK = 0x00000100
RIM_TYPEMOUSE = 0
RIM_TYPEKEYBOARD = 1
RIDI_DEVICENAME = 0x20000007

RI_MOUSE_RIGHT_BUTTON_DOWN = 0x0004
RI_MOUSE_RIGHT_BUTTON_UP = 0x0008
RI_KEY_BREAK = 0x0001

VK_ESCAPE = 0x1B
VK_CONTROL = 0x11
VK_LCONTROL = 0xA2
VK_RCONTROL = 0xA3
VK_MENU = 0x12
VK_LMENU = 0xA4
VK_RMENU = 0xA5
VK_M = 0x4D

VIRTUAL_HID_MARKERS = ("virtual", "parsec", "rustdesk", "sunshine", "moonlight", "hidclass")

_VK_TO_ECODE = {
    VK_ESCAPE: ecodes.KEY_ESC,
    VK_CONTROL: ecodes.KEY_LEFTCTRL,
    VK_LCONTROL: ecodes.KEY_LEFTCTRL,
    VK_RCONTROL: ecodes.KEY_RIGHTCTRL,
    VK_MENU: ecodes.KEY_LEFTALT,
    VK_LMENU: ecodes.KEY_LEFTALT,
    VK_RMENU: ecodes.KEY_RIGHTALT,
    VK_M: ecodes.KEY_M,
}


def is_physical_win_device_name(dev_name: str) -> bool:
    """Return True if a Windows Raw Input device name looks like physical hardware."""
    lower = (dev_name or "").lower()
    if not lower:
        return False
    return not any(marker in lower for marker in VIRTUAL_HID_MARKERS)


class WindowsFailsafeMonitor:
    """Monitors physical mouse/keyboard via Win32 Raw Input, ignoring injected SendInput."""

    def __init__(
        self,
        cfg: FailsafeConfig,
        on_trigger: Callable[[str], None],
        should_sync_dpms_wake: Callable[[], bool] | None = None,
    ) -> None:
        self._cfg = cfg
        self._on_trigger = on_trigger
        self._should_sync_dpms_wake = should_sync_dpms_wake or (lambda: False)
        self._thread: threading.Thread | None = None
        self._hwnd: int | None = None
        self._stop_event = threading.Event()
        self._right_click = RightClickDetector(
            required_count=cfg.right_click_count,
            window_sec=cfg.time_window_sec,
        )
        self._esc_tap = EscTapDetector(
            required_count=cfg.esc_press_count,
            window_sec=cfg.time_window_sec,
        )
        self._kb = KeyboardShortcutDetector()
        self._device_cache: dict[int, bool] = {}

    def start(self) -> None:
        if not self._cfg.enabled or sys.platform != "win32":
            return
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, name="away-mode-win-failsafe", daemon=True)
        self._thread.start()
        logger.info("Windows Raw Input failsafe monitor started")

    def stop(self) -> None:
        self._stop_event.set()
        if sys.platform == "win32" and self._hwnd:
            try:
                ctypes.windll.user32.PostMessageW(self._hwnd, WM_CLOSE, 0, 0)
            except Exception:
                pass
        if self._thread is not None:
            self._thread.join(timeout=3)
        logger.info("Windows Raw Input failsafe monitor stopped")

    def _is_physical_handle(self, hdevice: int) -> bool:
        if not hdevice:
            # Injected SendInput events from remote tools have hDevice == 0
            return False
        if hdevice in self._device_cache:
            return self._device_cache[hdevice]
        user32 = ctypes.windll.user32
        size = wintypes.UINT(0)
        user32.GetRawInputDeviceInfoW(hdevice, RIDI_DEVICENAME, None, ctypes.byref(size))
        if size.value == 0:
            self._device_cache[hdevice] = False
            return False
        buf = ctypes.create_unicode_buffer(size.value)
        user32.GetRawInputDeviceInfoW(hdevice, RIDI_DEVICENAME, buf, ctypes.byref(size))
        ok = is_physical_win_device_name(buf.value)
        self._device_cache[hdevice] = ok
        return ok

    def _run(self) -> None:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        LRESULT = ctypes.c_ssize_t

        user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.DefWindowProcW.restype = LRESULT
        user32.CreateWindowExW.argtypes = [
            wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
            ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
        ]
        user32.CreateWindowExW.restype = wintypes.HWND
        kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
        kernel32.GetModuleHandleW.restype = wintypes.HMODULE

        class RAWINPUTDEVICE(ctypes.Structure):
            _fields_ = [
                ("usUsagePage", wintypes.USHORT),
                ("usUsage", wintypes.USHORT),
                ("dwFlags", wintypes.DWORD),
                ("hwndTarget", wintypes.HWND),
            ]

        class RAWINPUTHEADER(ctypes.Structure):
            _fields_ = [
                ("dwType", wintypes.DWORD),
                ("dwSize", wintypes.DWORD),
                ("hDevice", wintypes.HANDLE),
                ("wParam", wintypes.WPARAM),
            ]

        class RAWMOUSE_BUTTONS(ctypes.Structure):
            _fields_ = [
                ("usButtonFlags", wintypes.USHORT),
                ("usButtonData", wintypes.USHORT),
            ]

        class RAWMOUSE(ctypes.Structure):
            _fields_ = [
                ("usFlags", wintypes.USHORT),
                ("ulButtons", RAWMOUSE_BUTTONS),
                ("ulRawButtons", wintypes.ULONG),
                ("lLastX", wintypes.LONG),
                ("lLastY", wintypes.LONG),
                ("ulExtraInformation", wintypes.ULONG),
            ]

        class RAWKEYBOARD(ctypes.Structure):
            _fields_ = [
                ("MakeCode", wintypes.USHORT),
                ("Flags", wintypes.USHORT),
                ("Reserved", wintypes.USHORT),
                ("VKey", wintypes.USHORT),
                ("Message", wintypes.UINT),
                ("ExtraInformation", wintypes.ULONG),
            ]

        class RAWINPUT_DATA(ctypes.Union):
            _fields_ = [("mouse", RAWMOUSE), ("keyboard", RAWKEYBOARD)]

        class RAWINPUT(ctypes.Structure):
            _fields_ = [("header", RAWINPUTHEADER), ("data", RAWINPUT_DATA)]

        WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

        def wndproc(hwnd, msg, wparam, lparam):
            if msg == WM_POWERBROADCAST and wparam == PBT_POWERSETTINGCHANGE and lparam:
                # POWERBROADCAST_SETTING: GUID (16B), DWORD DataLength (4B), UCHAR Data[1]
                data_val = ctypes.c_uint32.from_address(lparam + 20).value
                if data_val == 1 and self._should_sync_dpms_wake():
                    logger.info("Windows display woke up (GUID_CONSOLE_DISPLAY_STATE=1); syncing state to NORMAL")
                    self._on_trigger("display_woke_to_normal")
                return 1
            if msg == WM_INPUT:
                if self._should_sync_dpms_wake():
                    logger.info("Input detected while in SC_MONITORPOWER mode; syncing state to NORMAL")
                    self._on_trigger("display_woke_to_normal")
                    return 0
                size = wintypes.UINT(0)
                user32.GetRawInputData(lparam, RID_INPUT, None, ctypes.byref(size), ctypes.sizeof(RAWINPUTHEADER))
                if size.value > 0:
                    buf = (ctypes.c_byte * size.value)()
                    if user32.GetRawInputData(lparam, RID_INPUT, buf, ctypes.byref(size), ctypes.sizeof(RAWINPUTHEADER)) == size.value:
                        ri = ctypes.cast(buf, ctypes.POINTER(RAWINPUT)).contents
                        if self._is_physical_handle(ri.header.hDevice or 0):
                            if ri.header.dwType == RIM_TYPEMOUSE:
                                bflags = ri.data.mouse.ulButtons.usButtonFlags
                                if bflags & RI_MOUSE_RIGHT_BUTTON_DOWN:
                                    if self._right_click.feed(ecodes.BTN_RIGHT, 1):
                                        self._on_trigger("failsafe_mouse_right_click")
                            elif ri.header.dwType == RIM_TYPEKEYBOARD:
                                vkey = ri.data.keyboard.VKey
                                is_up = bool(ri.data.keyboard.Flags & RI_KEY_BREAK)
                                ecode = _VK_TO_ECODE.get(vkey)
                                if ecode is not None:
                                    val = 0 if is_up else 1
                                    if self._esc_tap.feed(ecode, val):
                                        self._on_trigger("failsafe_keyboard_esc")
                                    if self._cfg.keyboard_shortcut_enabled and self._kb.feed(ecode, val):
                                        self._on_trigger("failsafe_keyboard_shortcut")
                return 0
            if msg == WM_CLOSE:
                user32.DestroyWindow(hwnd)
                return 0
            if msg == WM_DESTROY:
                user32.PostQuitMessage(0)
                return 0
            return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

        class WNDCLASSEXW(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.UINT),
                ("style", wintypes.UINT),
                ("lpfnWndProc", WNDPROC),
                ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int),
                ("hInstance", wintypes.HINSTANCE),
                ("hIcon", wintypes.HANDLE),
                ("hCursor", wintypes.HANDLE),
                ("hbrBackground", wintypes.HANDLE),
                ("lpszMenuName", wintypes.LPCWSTR),
                ("lpszClassName", wintypes.LPCWSTR),
                ("hIconSm", wintypes.HANDLE),
            ]

        proc_ref = WNDPROC(wndproc)
        hinst = kernel32.GetModuleHandleW(None)
        cls_name = "AwayModeRawInputWnd"
        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(wc)
        wc.lpfnWndProc = proc_ref
        wc.hInstance = hinst
        wc.lpszClassName = cls_name
        user32.RegisterClassExW(ctypes.byref(wc))

        hwnd = user32.CreateWindowExW(0, cls_name, cls_name, 0, 0, 0, 0, 0, HWND_MESSAGE, None, hinst, None)
        self._hwnd = hwnd

        devices = (RAWINPUTDEVICE * 2)(
            RAWINPUTDEVICE(1, 2, RIDEV_INPUTSINK, hwnd),  # Mouse
            RAWINPUTDEVICE(1, 6, RIDEV_INPUTSINK, hwnd),  # Keyboard
        )
        user32.RegisterRawInputDevices(devices, 2, ctypes.sizeof(RAWINPUTDEVICE))

        # Subscribe to GUID_CONSOLE_DISPLAY_STATE {6FE69556-704A-47A0-8F24-C28D936FDA47}
        class GUID(ctypes.Structure):
            _fields_ = [
                ("Data1", wintypes.DWORD),
                ("Data2", wintypes.WORD),
                ("Data3", wintypes.WORD),
                ("Data4", ctypes.c_ubyte * 8),
            ]

        disp_guid = GUID(0x6FE69556, 0x704A, 0x47A0, (ctypes.c_ubyte * 8)(0x8F, 0x24, 0xC2, 0x8D, 0x93, 0x6F, 0xDA, 0x47))
        h_power_notify = user32.RegisterPowerSettingNotification(hwnd, ctypes.byref(disp_guid), 0)

        msg_struct = wintypes.MSG()
        while not self._stop_event.is_set() and user32.GetMessageW(ctypes.byref(msg_struct), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg_struct))
            user32.DispatchMessageW(ctypes.byref(msg_struct))

        if h_power_notify:
            user32.UnregisterPowerSettingNotification(h_power_notify)
