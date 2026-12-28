"""Windows per-user Launch-at-Startup management via HKCU Registry (no admin required)."""

from __future__ import annotations

import sys
from pathlib import Path

RUN_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
APP_REG_NAME = "EasyAutoDialogueIELTS"


def get_launch_command() -> str:
    """Return the exact command Windows should run at user logon."""
    if getattr(sys, "frozen", False):
        return f'"{Path(sys.executable).resolve()}" --silent'
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    exe = pythonw if pythonw.exists() else Path(sys.executable)
    tray_script = Path(__file__).resolve().parent / "tray_app.py"
    return f'"{exe}" "{tray_script}" --silent'


def is_autostart_enabled(reg_name: str = APP_REG_NAME) -> bool:
    if sys.platform != "win32":
        return False
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, reg_name)
            return bool(str(val).strip())
    except FileNotFoundError:
        return False
    except OSError:
        return False


def enable_autostart(command: str | None = None, reg_name: str = APP_REG_NAME) -> str:
    if sys.platform != "win32":
        raise RuntimeError("Windows autostart is only supported on Windows.")
    import winreg

    cmd = command or get_launch_command()
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, reg_name, 0, winreg.REG_SZ, cmd)
    return cmd


def disable_autostart(reg_name: str = APP_REG_NAME) -> bool:
    if sys.platform != "win32":
        return False
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, reg_name)
        return True
    except FileNotFoundError:
        return False
