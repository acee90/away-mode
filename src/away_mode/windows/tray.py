"""Windows system tray icon using Win32 Shell_NotifyIconW (zero external dependencies)."""

from __future__ import annotations

import ctypes
import logging
import subprocess
import sys
import threading
from ctypes import wintypes
from typing import Any

from away_mode.config import TrayConfig
from away_mode.state import Mode, StateManager, TransitionResult
from away_mode.tray import format_relay_status, presentation_for_mode

logger = logging.getLogger(__name__)

WM_USER = 0x0400
WM_TRAYICON = WM_USER + 1
WM_COMMAND = 0x0111
WM_CLOSE = 0x0010
WM_DESTROY = 0x0002
WM_RBUTTONUP = 0x0205
WM_LBUTTONDBLCLK = 0x0203

NIM_ADD = 0x00000000
NIM_MODIFY = 0x00000001
NIM_DELETE = 0x00000002
NIF_MESSAGE = 0x00000001
NIF_ICON = 0x00000002
NIF_TIP = 0x00000004

MF_STRING = 0x00000000
MF_SEPARATOR = 0x00000800
MF_GRAYED = 0x00000001
TPM_RETURNCMD = 0x0100
TPM_NONOTIFY = 0x0080
IDI_APPLICATION = 32512

ID_PAIR = 1001
ID_TOGGLE = 1002
ID_EXIT = 1003


class WindowsTrayIndicator:
    """Native Win32 system tray icon for away-mode."""

    def __init__(self, cfg: TrayConfig, state_manager: StateManager) -> None:
        self._cfg = cfg
        self._sm = state_manager
        self._thread: threading.Thread | None = None
        self._hwnd: int | None = None
        self._relay_connected = False
        self._client_count = 0

    def update_relay_status(self, relay_connected: bool, client_count: int) -> None:
        self._relay_connected = relay_connected
        self._client_count = client_count
        self._refresh_tip()

    def _refresh_tip(self) -> None:
        if sys.platform != "win32" or not self._hwnd:
            return
        pres = presentation_for_mode(self._sm.mode)
        tip = f"Away Mode ({pres.panel_label}) - {format_relay_status(self._relay_connected, self._client_count)}"[:127]
        self._notify_icon(NIM_MODIFY, tip)

    def _notify_icon(self, action: int, tip: str) -> None:
        class NOTIFYICONDATAW(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.DWORD),
                ("hWnd", wintypes.HWND),
                ("uID", wintypes.UINT),
                ("uFlags", wintypes.UINT),
                ("uCallbackMessage", wintypes.UINT),
                ("hIcon", wintypes.HANDLE),
                ("szTip", wintypes.WCHAR * 128),
                ("dwState", wintypes.DWORD),
                ("dwStateMask", wintypes.DWORD),
                ("szInfo", wintypes.WCHAR * 256),
                ("uVersion", wintypes.UINT),
                ("szInfoTitle", wintypes.WCHAR * 64),
                ("dwInfoFlags", wintypes.DWORD),
            ]

        user32 = ctypes.windll.user32
        shell32 = ctypes.windll.shell32
        user32.LoadIconW.argtypes = [wintypes.HINSTANCE, ctypes.c_void_p]
        user32.LoadIconW.restype = wintypes.HICON
        shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.c_void_p]
        shell32.Shell_NotifyIconW.restype = wintypes.BOOL

        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(nid)
        nid.hWnd = self._hwnd
        nid.uID = 1
        nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        nid.uCallbackMessage = WM_TRAYICON
        nid.hIcon = user32.LoadIconW(None, ctypes.c_void_p(IDI_APPLICATION))
        nid.szTip = tip[:127]
        ok = shell32.Shell_NotifyIconW(action, ctypes.byref(nid))
        if not ok:
            logger.warning("Shell_NotifyIconW(action=%s) failed", action)

    def start(self) -> None:
        if not self._cfg.enabled or sys.platform != "win32":
            return
        self._sm.subscribe(self._on_state_changed)
        self._thread = threading.Thread(target=self._run, name="away-mode-win-tray", daemon=True)
        self._thread.start()
        logger.info("Windows system tray indicator started")

    def _on_state_changed(self, _res: TransitionResult) -> None:
        self._refresh_tip()

    def _show_menu(self) -> None:
        user32 = ctypes.windll.user32
        hmenu = user32.CreatePopupMenu()
        pres = presentation_for_mode(self._sm.mode)
        relay_txt = format_relay_status(self._relay_connected, self._client_count)

        user32.AppendMenuW(hmenu, MF_STRING | MF_GRAYED, 0, pres.status_text)
        user32.AppendMenuW(hmenu, MF_STRING | MF_GRAYED, 0, relay_txt)
        user32.AppendMenuW(hmenu, MF_SEPARATOR, 0, None)
        user32.AppendMenuW(hmenu, MF_STRING, ID_PAIR, "기기 연결 (QR / 페어링 코드)...")
        user32.AppendMenuW(hmenu, MF_STRING, ID_TOGGLE, pres.toggle_text)

        pt = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        user32.SetForegroundWindow(self._hwnd)
        cmd = user32.TrackPopupMenu(hmenu, TPM_RETURNCMD | TPM_NONOTIFY, pt.x, pt.y, 0, self._hwnd, None)
        user32.DestroyMenu(hmenu)

        if cmd == ID_PAIR:
            subprocess.Popen(["cmd", "/c", "start", "cmd", "/k", f'"{sys.executable}" -m away_mode.cli pair'])
        elif cmd == ID_TOGGLE:
            threading.Thread(target=lambda: self._sm.toggle(reason="tray"), daemon=True).start()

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

        WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

        def wndproc(hwnd, msg, wparam, lparam):
            if msg == WM_TRAYICON and lparam in (WM_RBUTTONUP, WM_LBUTTONDBLCLK):
                self._show_menu()
                return 0
            if msg == WM_CLOSE:
                self._notify_icon(NIM_DELETE, "")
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
        cls_name = "AwayModeWinTrayWnd"
        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(wc)
        wc.lpfnWndProc = proc_ref
        wc.hInstance = hinst
        wc.lpszClassName = cls_name
        user32.RegisterClassExW(ctypes.byref(wc))

        hwnd = user32.CreateWindowExW(0, cls_name, cls_name, 0, 0, 0, 0, 0, None, None, hinst, None)
        self._hwnd = hwnd
        self._notify_icon(NIM_ADD, "Away Mode (NORMAL)")

        msg_struct = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg_struct), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg_struct))
            user32.DispatchMessageW(ctypes.byref(msg_struct))

    def stop(self) -> None:
        if sys.platform == "win32" and self._hwnd:
            try:
                ctypes.windll.user32.PostMessageW(self._hwnd, WM_CLOSE, 0, 0)
            except Exception:
                pass
        if self._thread is not None:
            self._thread.join(timeout=3)
