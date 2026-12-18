"""开机自启：读写 HKCU\\...\\Run 下的启动项。"""
from __future__ import annotations

import sys
from pathlib import Path

STARTUP_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
STARTUP_NAME = "Peek.YiYan.Python"


def startup_command() -> str:
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    exe = Path(sys.executable)
    runner = exe.with_name("pythonw.exe")
    if not runner.exists():
        runner = exe
    main_py = Path(__file__).resolve().parent.parent / "main.py"
    return f'"{runner}" "{main_py}"'


class StartupMixin:
    """开机自启方法（由 PeekApp 混入）。"""

    def login_enabled(self) -> bool:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, STARTUP_KEY) as key:
            try:
                value, _ = winreg.QueryValueEx(key, STARTUP_NAME)
            except FileNotFoundError:
                return False
        return str(value).lower() == startup_command().lower()

    def set_login(self, enabled: bool) -> None:
        import winreg
        with winreg.CreateSubKey(winreg.HKEY_CURRENT_USER, STARTUP_KEY) as key:
            if enabled:
                winreg.SetValueEx(key, STARTUP_NAME, 0, winreg.REG_SZ, startup_command())
            else:
                try:
                    winreg.DeleteValue(key, STARTUP_NAME)
                except FileNotFoundError:
                    pass
