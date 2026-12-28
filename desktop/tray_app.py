"""Windows System Tray 24/7 Background Launcher for Easy Auto-Dialogue in IELTS (.exe entry point)."""

from __future__ import annotations

import os
import sys
import threading
import time
import traceback
import urllib.request
import webbrowser
from pathlib import Path

# PyInstaller --windowed sets sys.stdout / sys.stderr to None; redirect safely
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

# Ensure project root is importable when run directly as a script
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import pystray  # noqa: E402
import uvicorn  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

from app.config import load_settings  # noqa: E402
from app.main import create_app  # noqa: E402
from desktop.autostart import disable_autostart, enable_autostart, is_autostart_enabled  # noqa: E402
from desktop.hotkey_manager import GlobalHotkeyManager, open_companion_window  # noqa: E402


MUTEX_NAME = "Global\\EasyAutoDialogueIELTSSingleInstance"


def acquire_single_instance_mutex() -> object | None:
    if sys.platform != "win32":
        return True
    import ctypes

    kernel32 = ctypes.windll.kernel32
    handle = kernel32.CreateMutexW(None, False, MUTEX_NAME)
    ERROR_ALREADY_EXISTS = 183
    if kernel32.GetLastError() == ERROR_ALREADY_EXISTS:
        return None
    return handle


def create_tray_icon_image() -> Image.Image:
    """Generate a crisp 64x64 indigo-emerald tray icon."""
    size = 64
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle((4, 4, 60, 60), radius=16, fill=(79, 70, 229, 255))
    draw.ellipse((42, 42, 58, 58), fill=(16, 185, 129, 255))
    # Minimalist mic/IE glyph
    draw.rounded_rectangle((24, 15, 40, 37), radius=8, fill=(255, 255, 255, 255))
    draw.arc((18, 24, 46, 46), start=0, end=180, fill=(255, 255, 255, 255), width=3)
    draw.line((32, 46, 32, 53), fill=(255, 255, 255, 255), width=3)
    draw.line((24, 53, 40, 53), fill=(255, 255, 255, 255), width=3)
    return img


def wait_for_server(port: int, timeout: float = 15.0) -> bool:
    deadline = time.time() + timeout
    url = f"http://127.0.0.1:{port}/api/health"
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=1.5) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            time.sleep(0.25)
    return False


def main() -> None:
    silent_start = "--silent" in sys.argv
    settings = load_settings()
    port = settings.port
    base_url = f"http://127.0.0.1:{port}"

    mutex = acquire_single_instance_mutex()
    if mutex is None:
        # Already running in background — just bring up the browser UI!
        webbrowser.open(base_url)
        return

    hotkey_mgr: GlobalHotkeyManager | None = None

    def trigger_casual_chat() -> None:
        open_companion_window(f"{base_url}/?casual=1", app_mode=True)

    def handle_hotkey_change(new_combo: str) -> tuple[bool, str]:
        if hotkey_mgr is None:
            return False, "热键管理器尚未初始化"
        return hotkey_mgr.update_hotkey(new_combo)

    app = create_app(settings, on_hotkey_change=handle_hotkey_change)

    # Read saved hotkey from SQLite
    saved_cfg = app.state.db.get_runtime_config()
    initial_hotkey = saved_cfg.get("desktop_hotkey", settings.desktop_hotkey)
    hotkey_mgr = GlobalHotkeyManager(initial_hotkey, on_trigger=trigger_casual_chat)
    hotkey_mgr.start()

    # Run Uvicorn in a daemon thread (no console needed; log_config=None avoids isatty() crash in --windowed EXE)
    uvicorn_config = uvicorn.Config(
        app,
        host=settings.host,
        port=port,
        log_level="warning",
        log_config=None,
        access_log=False,
    )
    server = uvicorn.Server(uvicorn_config)
    server_thread = threading.Thread(target=server.run, name="uvicorn-bg", daemon=True)
    server_thread.start()

    wait_for_server(port)
    if not silent_start:
        webbrowser.open(base_url)

    def on_open_home(_icon: pystray.Icon, _item: pystray.MenuItem) -> None:
        webbrowser.open(base_url)

    def on_casual_chat(_icon: pystray.Icon, _item: pystray.MenuItem) -> None:
        trigger_casual_chat()

    def on_open_replay(_icon: pystray.Icon, _item: pystray.MenuItem) -> None:
        webbrowser.open(f"{base_url}/?view=replay")

    def on_open_settings(_icon: pystray.Icon, _item: pystray.MenuItem) -> None:
        webbrowser.open(f"{base_url}/?view=settings")

    def on_open_data_dir(_icon: pystray.Icon, _item: pystray.MenuItem) -> None:
        folder = str(app.state.active_data_dir)
        if sys.platform == "win32" and os.path.exists(folder):
            os.startfile(folder)  # type: ignore[attr-defined]

    def on_toggle_autostart(icon: pystray.Icon, _item: pystray.MenuItem) -> None:
        if is_autostart_enabled():
            disable_autostart()
        else:
            enable_autostart()
        icon.update_menu()

    def on_quit(icon: pystray.Icon, _item: pystray.MenuItem) -> None:
        if hotkey_mgr:
            hotkey_mgr.stop()
        server.should_exit = True
        icon.stop()

    menu = pystray.Menu(
        pystray.MenuItem("🎙️ 打开雅思口语主页", on_open_home, default=True),
        pystray.MenuItem("💬 立即日常闲聊 (快捷键)", on_casual_chat),
        pystray.MenuItem("🔁 今日对话回放与最佳答案", on_open_replay),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("📂 打开数据存放目录", on_open_data_dir),
        pystray.MenuItem(
            "🚀 开机自启动",
            on_toggle_autostart,
            checked=lambda _item: is_autostart_enabled(),
        ),
        pystray.MenuItem("⚙️ 设置与快捷键", on_open_settings),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("❌ 退出后台程序", on_quit),
    )

    tray_icon = pystray.Icon(
        "EasyAutoDialogueIELTS",
        create_tray_icon_image(),
        f"Easy Auto-Dialogue in IELTS (热键: {hotkey_mgr.combo})",
        menu,
    )
    tray_icon.run()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        err_dir = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "EasyAutoDialogueIELTS"
        err_dir.mkdir(parents=True, exist_ok=True)
        (err_dir / "startup_error.log").write_text(traceback.format_exc(), encoding="utf-8")
        raise
