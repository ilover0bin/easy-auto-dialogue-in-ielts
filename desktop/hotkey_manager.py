"""Native Windows global hotkey manager (RegisterHotKey) and companion popup launcher."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
import webbrowser
from typing import Callable

# Win32 modifier flags
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

WM_HOTKEY = 0x0312
WM_QUIT = 0x0012
WM_USER_RELOAD = 0x0401

SPECIAL_VK_MAP = {
    "SPACE": 0x20,
    "TAB": 0x09,
    "ENTER": 0x0D,
    "RETURN": 0x0D,
    "ESC": 0x1B,
    "ESCAPE": 0x1B,
    "BACKSPACE": 0x08,
    "DELETE": 0x2E,
    "INSERT": 0x2D,
    "HOME": 0x24,
    "END": 0x23,
    "PAGEUP": 0x21,
    "PAGEDOWN": 0x22,
    "UP": 0x26,
    "DOWN": 0x28,
    "LEFT": 0x25,
    "RIGHT": 0x27,
    "OEM_3": 0xC0,
    "`": 0xC0,
}
for _i in range(1, 13):
    SPECIAL_VK_MAP[f"F{_i}"] = 0x6F + _i


def parse_hotkey_string(combo: str) -> tuple[int, int]:
    """Parse a human-readable hotkey like 'Ctrl+Alt+Space' or 'F9' into (modifiers, vk_code)."""
    parts = [p.strip().upper() for p in combo.split("+") if p.strip()]
    if not parts:
        raise ValueError("快捷键格式无效，例如 Ctrl+Alt+Space 或 F9")

    mods = 0
    vk: int | None = None
    for part in parts:
        if part in ("CTRL", "CONTROL"):
            mods |= MOD_CONTROL
        elif part == "ALT":
            mods |= MOD_ALT
        elif part == "SHIFT":
            mods |= MOD_SHIFT
        elif part in ("WIN", "SUPER", "META"):
            mods |= MOD_WIN
        else:
            if vk is not None:
                raise ValueError(f"快捷键只能包含一个主键，无法解析: {combo}")
            if part in SPECIAL_VK_MAP:
                vk = SPECIAL_VK_MAP[part]
            elif len(part) == 1 and ("A" <= part <= "Z" or "0" <= part <= "9"):
                vk = ord(part)
            else:
                raise ValueError(f"不支持的按键名称: {part}（支持 Ctrl/Alt/Shift + A-Z / 0-9 / Space / F1-F12）")

    if vk is None:
        raise ValueError(f"快捷键缺少主键（不能只有修饰键）: {combo}")
    # Require a modifier unless it's a function key F1..F12
    if mods == 0 and not (0x70 <= vk <= 0x7B):
        raise ValueError("普通字母/数字/空格键必须搭配 Ctrl / Alt / Shift 使用，例如 Ctrl+Alt+Space")
    return mods | MOD_NOREPEAT, vk


def _find_chromium_browser() -> str | None:
    candidates = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ]
    local_app = os.environ.get("LOCALAPPDATA", "")
    if local_app:
        candidates.append(os.path.join(local_app, r"Google\Chrome\Application\chrome.exe"))
        candidates.append(os.path.join(local_app, r"Microsoft\Edge\Application\msedge.exe"))
    for path in candidates:
        if os.path.exists(path):
            return path
    return shutil.which("msedge") or shutil.which("chrome")


def open_companion_window(url: str, *, app_mode: bool = True) -> None:
    """Open the Casual Chat Companion in a clean chromeless Edge/Chrome popup, or fallback to browser."""
    if sys.platform == "win32" and app_mode:
        browser = _find_chromium_browser()
        if browser:
            try:
                subprocess.Popen(
                    [browser, f"--app={url}", "--window-size=620,780"],
                    creationflags=getattr(subprocess, "DETACHED_PROCESS", 0),
                )
                return
            except Exception:
                pass
    webbrowser.open(url)


class GlobalHotkeyManager:
    """Thread-safe Windows global hotkey listener with live hotkey updates."""

    HOTKEY_ID = 1001

    def __init__(self, initial_combo: str, on_trigger: Callable[[], None]):
        self.combo = initial_combo
        self.on_trigger = on_trigger
        self._thread: threading.Thread | None = None
        self._thread_id: int = 0
        self._pending_combo: str = initial_combo
        self._reload_result: tuple[bool, str] = (True, "OK")
        self._reload_event = threading.Event()
        self._ready_event = threading.Event()

    def start(self) -> None:
        if sys.platform != "win32":
            return
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._run_loop, name="hotkey-listener", daemon=True)
        self._thread.start()
        self._ready_event.wait(timeout=3.0)

    def stop(self) -> None:
        if sys.platform != "win32" or not self._thread_id:
            return
        import ctypes

        ctypes.windll.user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)

    def update_hotkey(self, new_combo: str) -> tuple[bool, str]:
        try:
            parse_hotkey_string(new_combo)
        except ValueError as exc:
            return False, str(exc)

        if sys.platform != "win32" or not self._thread_id:
            self.combo = new_combo
            return True, f"已保存快捷键 {new_combo}"

        import ctypes

        self._pending_combo = new_combo
        self._reload_event.clear()
        ctypes.windll.user32.PostThreadMessageW(self._thread_id, WM_USER_RELOAD, 0, 0)
        if not self._reload_event.wait(timeout=3.0):
            return False, "热键线程响应超时"
        return self._reload_result

    def _register_combo(self, combo: str) -> tuple[bool, str]:
        import ctypes

        user32 = ctypes.windll.user32
        user32.UnregisterHotKey(None, self.HOTKEY_ID)
        try:
            mods, vk = parse_hotkey_string(combo)
        except ValueError as exc:
            return False, str(exc)
        ok = bool(user32.RegisterHotKey(None, self.HOTKEY_ID, mods, vk))
        if not ok:
            return False, f"快捷键 {combo} 注册失败（可能已被其他软件占用），请换一个组合键"
        self.combo = combo
        return True, f"快捷键 {combo} 已生效"

    def _run_loop(self) -> None:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.windll.kernel32
        user32 = ctypes.windll.user32
        self._thread_id = int(kernel32.GetCurrentThreadId())

        # Ensure thread message queue exists before signaling ready
        msg = wintypes.MSG()
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)
        self._register_combo(self.combo)
        self._ready_event.set()

        while True:
            ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
            if ret <= 0:
                break
            if msg.message == WM_HOTKEY and msg.wParam == self.HOTKEY_ID:
                try:
                    self.on_trigger()
                except Exception:
                    pass
            elif msg.message == WM_USER_RELOAD:
                self._reload_result = self._register_combo(self._pending_combo)
                self._reload_event.set()

        user32.UnregisterHotKey(None, self.HOTKEY_ID)
