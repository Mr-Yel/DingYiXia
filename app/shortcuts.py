"""全局热键（Ctrl+Alt+G）注册与窗口内快捷键分发。"""
from __future__ import annotations

import ctypes

from PySide6.QtCore import QAbstractNativeEventFilter, Qt

HOTKEY_ID = 1
HOTKEY_MODIFIERS = 0x4003  # MOD_CONTROL | MOD_ALT | MOD_NOREPEAT
HOTKEY_VK = 0x47           # 'G'


class _MSG(ctypes.Structure):
    _fields_ = [
        ("hwnd", ctypes.c_void_p), ("message", ctypes.c_uint),
        ("wParam", ctypes.c_size_t), ("lParam", ctypes.c_ssize_t),
        ("time", ctypes.c_uint), ("pt_x", ctypes.c_long), ("pt_y", ctypes.c_long),
    ]


class HotkeyFilter(QAbstractNativeEventFilter):
    def __init__(self, callback):
        super().__init__()
        self.callback = callback

    def nativeEventFilter(self, event_type, message):  # noqa: N802
        if event_type in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            try:
                msg = _MSG.from_address(int(message))
                if msg.message == 0x0312 and msg.wParam == HOTKEY_ID:
                    self.callback()
                    return True, 0
            except Exception:  # noqa: BLE001
                pass
        return False, 0


class ShortcutMixin:
    """快捷键相关方法（由 DingApp 混入）。"""

    def handle_shortcut(self, event, source) -> bool:
        if self.modal:
            return False
        mods = event.modifiers()
        if not (mods & Qt.ControlModifier) or (mods & ~(Qt.ControlModifier | Qt.ShiftModifier)):
            return False
        key = event.key()
        if key == Qt.Key_Q:
            self.quit()
        elif key == Qt.Key_W:
            if source is self.options:
                self.close_options()
            else:
                self.hide_all()
        elif key == Qt.Key_Comma:
            self.open_options(0)
        elif key in (Qt.Key_Plus, Qt.Key_Equal):
            self.zoom(5)
        elif key in (Qt.Key_Minus, Qt.Key_Underscore):
            self.zoom(-5)
        else:
            return False
        return True

    def enable_hotkey(self, on: bool) -> None:
        try:
            hwnd = int(self.card.winId())
            u = ctypes.windll.user32
            if on and not self.hotkey_registered:
                self.hotkey_registered = bool(
                    u.RegisterHotKey(hwnd, HOTKEY_ID, HOTKEY_MODIFIERS, HOTKEY_VK))
            elif not on and self.hotkey_registered:
                u.UnregisterHotKey(hwnd, HOTKEY_ID)
                self.hotkey_registered = False
        except (AttributeError, OSError):
            self.hotkey_registered = False

    def set_shortcut_enabled(self, enable: bool) -> None:
        old = self.prefs.get("shortcut", True)
        self.enable_hotkey(enable)
        self.prefs["shortcut"] = bool(enable)
        if not self.save():
            self.prefs["shortcut"] = old
            self.enable_hotkey(bool(old))
