"""Windows global hotkey registration integrated with Qt's native event filter."""
from __future__ import annotations

import ctypes
from ctypes import wintypes
from typing import Callable, Dict, Tuple

from PyQt6.QtCore import QAbstractNativeEventFilter, QObject, pyqtSignal

WM_HOTKEY = 0x0312
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

VK_MAP: Dict[str, int] = {
    "F1": 0x70, "F2": 0x71, "F3": 0x72, "F4": 0x73,
    "F5": 0x74, "F6": 0x75, "F7": 0x76, "F8": 0x77,
    "F9": 0x78, "F10": 0x79, "F11": 0x7A, "F12": 0x7B,
    "PRINTSCREEN": 0x2C, "PRTSC": 0x2C,
    "SPACE": 0x20, "ESC": 0x1B,
}
for _c in range(ord("A"), ord("Z") + 1):
    VK_MAP[chr(_c)] = _c
for _d in range(ord("0"), ord("9") + 1):
    VK_MAP[chr(_d)] = _d


def parse_hotkey(combo: str) -> Tuple[int, int]:
    """Parse 'Ctrl+Shift+S' or 'F9' into (modifiers, vk_code)."""
    parts = [p.strip().upper() for p in combo.split("+") if p.strip()]
    mods = MOD_NOREPEAT
    vk = 0
    for p in parts:
        if p in ("CTRL", "CONTROL"):
            mods |= MOD_CONTROL
        elif p == "SHIFT":
            mods |= MOD_SHIFT
        elif p == "ALT":
            mods |= MOD_ALT
        elif p in ("WIN", "META"):
            mods |= MOD_WIN
        elif p in VK_MAP:
            vk = VK_MAP[p]
    return mods, vk


class MSG(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("message", wintypes.UINT),
        ("wParam", wintypes.WPARAM),
        ("lParam", wintypes.LPARAM),
        ("time", wintypes.DWORD),
        ("pt", wintypes.POINT),
    ]


class GlobalHotkeyManager(QAbstractNativeEventFilter):
    """Registers Windows global hotkeys and dispatches callbacks on Qt main thread."""

    def __init__(self) -> None:
        super().__init__()
        self._callbacks: Dict[int, Callable[[], None]] = {}
        self._next_id = 100
        self._user32 = ctypes.windll.user32

    def register(self, combo: str, callback: Callable[[], None]) -> int | None:
        mods, vk = parse_hotkey(combo)
        if not vk:
            return None
        hk_id = self._next_id
        self._next_id += 1
        ok = self._user32.RegisterHotKey(None, hk_id, mods, vk)
        if ok:
            self._callbacks[hk_id] = callback
            return hk_id
        return None

    def unregister_all(self) -> None:
        for hk_id in list(self._callbacks.keys()):
            try:
                self._user32.UnregisterHotKey(None, hk_id)
            except Exception:
                pass
        self._callbacks.clear()

    def nativeEventFilter(self, eventType, message):  # type: ignore[override]
        try:
            if eventType == b"windows_generic_MSG" or eventType == b"windows_dispatcher_MSG":
                msg = MSG.from_address(int(message))
                if msg.message == WM_HOTKEY:
                    hk_id = int(msg.wParam)
                    cb = self._callbacks.get(hk_id)
                    if cb:
                        cb()
                        return True, 0
        except Exception:
            pass
        return False, 0
