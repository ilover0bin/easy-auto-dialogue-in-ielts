"""One-click PyInstaller build script for Windows standalone EasyAutoDialogueIELTS.exe."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def main() -> None:
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--windowed",
        "--name",
        "EasyAutoDialogueIELTS",
        "--add-data",
        f"{ROOT / 'app' / 'static'};app/static",
        "--add-data",
        f"{ROOT / 'app' / 'data' / 'ielts_corpus.json'};app/data",
        "--hidden-import",
        "uvicorn.logging",
        "--hidden-import",
        "uvicorn.loops",
        "--hidden-import",
        "uvicorn.loops.auto",
        "--hidden-import",
        "uvicorn.protocols",
        "--hidden-import",
        "uvicorn.protocols.http",
        "--hidden-import",
        "uvicorn.protocols.http.auto",
        "--hidden-import",
        "uvicorn.protocols.websockets",
        "--hidden-import",
        "uvicorn.protocols.websockets.auto",
        "--hidden-import",
        "uvicorn.lifespan",
        "--hidden-import",
        "uvicorn.lifespan.on",
        "--hidden-import",
        "pystray._win32",
        "--hidden-import",
        "desktop.autostart",
        "--hidden-import",
        "desktop.hotkey_manager",
        "--hidden-import",
        "multipart",
        str(ROOT / "desktop" / "tray_app.py"),
    ]
    print("Building Windows standalone executable:")
    print(" ", " ".join(cmd))
    subprocess.run(cmd, cwd=str(ROOT), check=True)
    exe_path = ROOT / "dist" / "EasyAutoDialogueIELTS.exe"
    print(f"\nBuild complete! Executable ready at: {exe_path}")


if __name__ == "__main__":
    main()
