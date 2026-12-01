"""Windows system tray icon using Win32 Shell_NotifyIconW (zero external dependencies)."""

from __future__ import annotations

import ctypes
import logging
import os
import struct
import subprocess
import sys
import threading
from collections.abc import Callable
from ctypes import wintypes
from pathlib import Path

from away_mode.config import DEFAULT_CONFIG_PATH, TrayConfig
from away_mode.state import Mode, StateManager, TransitionResult
from away_mode.tray import format_relay_status, presentation_for_mode

logger = logging.getLogger(__name__)

WM_USER = 0x0400
WM_TRAYICON = WM_USER + 1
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
IMAGE_ICON = 1
LR_LOADFROMFILE = 0x0010
CREATE_NEW_CONSOLE = 0x00000010

ID_PAIR = 1001
ID_SETTINGS = 1002
ID_EXIT = 1003


def build_monitor_ico_bytes(accent_rgba: tuple[int, int, int, int]) -> bytes:
    """Build a 32x32 32-bit RGBA .ico file bytes representing a monitor with status dot."""
    w, h = 32, 32
    pixels = bytearray(w * h * 4)

    def set_px(x: int, y: int, rgba: tuple[int, int, int, int]) -> None:
        if 0 <= x < w and 0 <= y < h:
            # DIB in ICO is bottom-up, BGRA order
            row = h - 1 - y
            idx = (row * w + x) * 4
            r, g, b, a = rgba
            pixels[idx : idx + 4] = bytes((b, g, r, a))

    border = (226, 232, 240, 255)
    screen = (15, 23, 42, 255)
    stand = (148, 163, 184, 255)

    # Monitor frame (x: 3..28, y: 4..22)
    for y in range(4, 23):
        for x in range(3, 29):
            is_edge = x in (3, 4, 27, 28) or y in (4, 5, 21, 22)
            set_px(x, y, border if is_edge else screen)

    # Stand neck & base
    for y in range(23, 26):
        for x in range(14, 18):
            set_px(x, y, stand)
    for y in range(26, 28):
        for x in range(10, 22):
            set_px(x, y, stand)

    # Status dot in center of screen (cx=16, cy=13, r=4)
    for y in range(9, 18):
        for x in range(12, 21):
            if (x - 16) ** 2 + (y - 13) ** 2 <= 16:
                set_px(x, y, accent_rgba)

    and_mask = bytes(w * h // 8)
    bmp_header = struct.pack(
        "<IIIHHIIIIII",
        40,  # biSize
        w,
        h * 2,  # biHeight (XOR + AND)
        1,  # biPlanes
        32,  # biBitCount
        0,  # BI_RGB
        len(pixels) + len(and_mask),
        0,
        0,
        0,
        0,
    )
    image_data = bmp_header + bytes(pixels) + and_mask
    ico_header = struct.pack("<HHH", 0, 1, 1)
    dir_entry = struct.pack(
        "<BBBBHHII",
        w,
        h,
        0,
        0,
        1,
        32,
        len(image_data),
        6 + 16,
    )
    return ico_header + dir_entry + image_data


def _console_python_exe() -> str:
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe":
        candidate = exe.with_name("python.exe")
        if candidate.exists():
            return str(candidate)
    return str(exe)


class WindowsTrayIndicator:
    """Native Win32 system tray icon for away-mode."""

    def __init__(
        self,
        cfg: TrayConfig,
        state_manager: StateManager,
        on_exit: Callable[[], None] | None = None,
    ) -> None:
        self._cfg = cfg
        self._sm = state_manager
        self._on_exit = on_exit
        self._thread: threading.Thread | None = None
        self._hwnd: int | None = None
        self._relay_connected = False
        self._client_count = 0
        self._ico_normal: Path | None = None
        self._ico_remote: Path | None = None

    def _ensure_icons(self) -> None:
        if self._ico_normal is not None and self._ico_remote is not None:
            return
        icon_dir = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "away-mode"
        icon_dir.mkdir(parents=True, exist_ok=True)
        self._ico_normal = icon_dir / "tray-normal.ico"
        self._ico_remote = icon_dir / "tray-remote.ico"
        self._ico_normal.write_bytes(build_monitor_ico_bytes((34, 197, 94, 255)))  # Green
        self._ico_remote.write_bytes(build_monitor_ico_bytes((56, 189, 248, 255)))  # Cyan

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

        self._ensure_icons()
        ico_path = self._ico_remote if self._sm.mode == Mode.REMOTE else self._ico_normal

        user32 = ctypes.windll.user32
        shell32 = ctypes.windll.shell32
        user32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int, wintypes.UINT]
        user32.LoadImageW.restype = wintypes.HANDLE
        shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.c_void_p]
        shell32.Shell_NotifyIconW.restype = wintypes.BOOL

        hicon = user32.LoadImageW(None, str(ico_path), IMAGE_ICON, 0, 0, LR_LOADFROMFILE)
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(nid)
        nid.hWnd = self._hwnd
        nid.uID = 1
        nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        nid.uCallbackMessage = WM_TRAYICON
        nid.hIcon = hicon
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
        user32.AppendMenuW(hmenu, MF_STRING, ID_PAIR, "기기 연결 (Pair)...")
        user32.AppendMenuW(hmenu, MF_STRING, ID_SETTINGS, "설정...")
        user32.AppendMenuW(hmenu, MF_SEPARATOR, 0, None)
        user32.AppendMenuW(hmenu, MF_STRING, ID_EXIT, "종료")

        pt = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        user32.SetForegroundWindow(self._hwnd)
        cmd = user32.TrackPopupMenu(hmenu, TPM_RETURNCMD | TPM_NONOTIFY, pt.x, pt.y, 0, self._hwnd, None)
        user32.DestroyMenu(hmenu)

        if cmd == ID_PAIR:
            py_exe = _console_python_exe()
            subprocess.Popen(
                ["cmd.exe", "/k", py_exe, "-m", "away_mode.cli", "pair"],
                creationflags=CREATE_NEW_CONSOLE,
            )
        elif cmd == ID_SETTINGS:
            if DEFAULT_CONFIG_PATH.exists():
                subprocess.Popen(["notepad.exe", str(DEFAULT_CONFIG_PATH)])
        elif cmd == ID_EXIT:
            if self._on_exit is not None:
                self._on_exit()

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
