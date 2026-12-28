@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo ========================================================
echo   Easy Auto-Dialogue in IELTS - One-Click Start
echo ========================================================

if not exist ".venv\Scripts\python.exe" (
    echo [1/3] Creating Python virtual environment...
    python -m venv .venv
)

echo [2/3] Ensuring dependencies are installed...
".venv\Scripts\python.exe" -m pip install --quiet -r requirements.txt

if not exist ".env" (
    copy .env.example .env >nul
    echo [INFO] Created .env from .env.example. You can configure your API key in the Web UI.
)

echo [3/3] Starting 24/7 Watchdog Server on http://127.0.0.1:8765 ...
echo Press Ctrl+C to stop.
".venv\Scripts\python.exe" scripts\watchdog.py
pause
