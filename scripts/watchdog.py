"""24/7 Self-Healing Watchdog Supervisor for IELTS Speaking AI Agent.

Starts the FastAPI/Uvicorn server, monitors /api/health, and automatically
restarts the server if it crashes or stops responding.
"""

from __future__ import annotations

import logging
import os
import signal
import subprocess
import sys
import time
import urllib.request
from logging.handlers import RotatingFileHandler
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from app.config import load_settings  # noqa: E402


def build_logger(log_dir: Path) -> logging.Logger:
    log_dir.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("ielts_watchdog")
    logger.setLevel(logging.INFO)
    if not logger.handlers:
        fmt = logging.Formatter("%(asctime)s [%(levelname)s] watchdog: %(message)s")
        fh = RotatingFileHandler(log_dir / "watchdog.log", maxBytes=3 * 1024 * 1024, backupCount=3, encoding="utf-8")
        fh.setFormatter(fmt)
        sh = logging.StreamHandler()
        sh.setFormatter(fmt)
        logger.addHandler(fh)
        logger.addHandler(sh)
    return logger


def check_health(port: int, timeout: float = 5.0) -> bool:
    url = f"http://127.0.0.1:{port}/api/health"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return resp.status == 200
    except Exception:
        return False


def main() -> None:
    settings = load_settings()
    logger = build_logger(settings.resolved_log_dir())
    host = settings.host
    port = settings.port

    cmd = [
        sys.executable,
        "-m",
        "uvicorn",
        "app.main:app",
        "--host",
        host,
        "--port",
        str(port),
    ]

    stop_requested = False
    proc: subprocess.Popen[bytes] | None = None

    def handle_signal(signum: int, _frame: object) -> None:
        nonlocal stop_requested
        logger.info("Received signal %s, shutting down...", signum)
        stop_requested = True
        if proc and proc.poll() is None:
            proc.terminate()

    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)

    logger.info("Starting 24/7 IELTS Speaking Agent Watchdog on http://%s:%s", host, port)

    while not stop_requested:
        logger.info("Launching server process: %s", " ".join(cmd))
        proc = subprocess.Popen(cmd, cwd=str(BASE_DIR))
        # Give Uvicorn a few seconds to boot
        boot_deadline = time.time() + 20
        healthy = False
        while time.time() < boot_deadline and not stop_requested:
            if proc.poll() is not None:
                break
            if check_health(port):
                healthy = True
                logger.info("Server is healthy and online at http://127.0.0.1:%s", port)
                break
            time.sleep(1.0)

        consecutive_failures = 0
        while not stop_requested:
            if proc.poll() is not None:
                logger.warning("Server exited unexpectedly with code %s. Restarting in 3s...", proc.returncode)
                break
            time.sleep(20.0)
            if check_health(port):
                consecutive_failures = 0
            else:
                consecutive_failures += 1
                logger.warning("Health check failed (%d/3)", consecutive_failures)
                if consecutive_failures >= 3:
                    logger.error("Server unresponsive. Terminating and restarting...")
                    proc.terminate()
                    try:
                        proc.wait(timeout=8)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                    break

        if not stop_requested:
            time.sleep(3.0)

    if proc and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
    logger.info("Watchdog stopped cleanly.")


if __name__ == "__main__":
    main()
