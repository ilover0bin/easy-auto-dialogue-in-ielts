"""Storage path resolution, PyInstaller asset bundling, and safe data directory migration."""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import sys
from pathlib import Path
from typing import Any


APP_NAME = "EasyAutoDialogueIELTS"


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def get_bundle_root() -> Path:
    """Return the root directory containing read-only bundled assets (app/static, app/data)."""
    if is_frozen() and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)  # type: ignore[attr-defined]
    return Path(__file__).resolve().parent.parent


def get_static_dir() -> Path:
    return get_bundle_root() / "app" / "static"


def get_bundled_corpus_path() -> Path:
    return get_bundle_root() / "app" / "data" / "ielts_corpus.json"


def get_default_app_data_root() -> Path:
    """Default per-user writable data directory on Windows (%LOCALAPPDATA%/EasyAutoDialogueIELTS)."""
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        return Path(local_app_data) / APP_NAME
    return Path.home() / f".{APP_NAME.lower()}"


def get_bootstrap_file() -> Path:
    return get_default_app_data_root() / "bootstrap.json"


def read_bootstrap(bootstrap_file: Path | None = None) -> dict[str, Any]:
    bf = bootstrap_file or get_bootstrap_file()
    if not bf.exists():
        return {}
    try:
        data = json.loads(bf.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def write_bootstrap(data: dict[str, Any], bootstrap_file: Path | None = None) -> Path:
    bf = bootstrap_file or get_bootstrap_file()
    bf.parent.mkdir(parents=True, exist_ok=True)
    tmp = bf.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(bf)
    return bf


def resolve_active_data_dir(
    *,
    env_data_dir: str = "",
    bootstrap_file: Path | None = None,
) -> Path:
    """Resolve the active writable data directory in priority order:
    1. bootstrap.json 'data_dir' (user customized in UI)
    2. DATA_DIR env var
    3. Frozen EXE -> %LOCALAPPDATA%/EasyAutoDialogueIELTS; Dev mode -> <project>/data
    """
    boot = read_bootstrap(bootstrap_file)
    boot_dir = str(boot.get("data_dir", "")).strip()
    if boot_dir:
        p = Path(boot_dir).expanduser()
        p.mkdir(parents=True, exist_ok=True)
        return p

    if env_data_dir.strip():
        p = Path(env_data_dir.strip()).expanduser()
        if not p.is_absolute():
            p = get_bundle_root() / p
        p.mkdir(parents=True, exist_ok=True)
        return p

    if is_frozen():
        p = get_default_app_data_root()
    else:
        p = Path(__file__).resolve().parent.parent / "data"
    p.mkdir(parents=True, exist_ok=True)
    return p


def checkpoint_sqlite(db_file: Path) -> None:
    """Flush WAL frames into the main SQLite file so copying is 100% consistent."""
    if not db_file.exists():
        return
    try:
        conn = sqlite3.connect(str(db_file), timeout=10.0)
        try:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
            conn.commit()
        finally:
            conn.close()
    except Exception:
        pass


def migrate_data_directory(
    current_dir: Path,
    new_dir: Path,
    *,
    copy_existing: bool = True,
    bootstrap_file: Path | None = None,
) -> dict[str, Any]:
    """Validate target directory, optionally copy existing data files safely, and update bootstrap.json."""
    target = new_dir.expanduser().resolve()
    source = current_dir.expanduser().resolve()

    target.mkdir(parents=True, exist_ok=True)
    # Writability probe
    probe = target / ".write_test.tmp"
    try:
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
    except Exception as exc:
        raise PermissionError(f"目标目录不可写: {target} ({exc})") from exc

    copied_files: list[str] = []
    if copy_existing and target != source and source.exists():
        db_src = source / "ielts_agent.db"
        checkpoint_sqlite(db_src)

        for filename in ("ielts_agent.db", "custom_corpus.json"):
            src_file = source / filename
            if src_file.exists():
                dst_file = target / filename
                shutil.copy2(src_file, dst_file)
                copied_files.append(filename)

        # Also copy recordings subdir if present
        rec_src = source / "recordings"
        if rec_src.exists() and rec_src.is_dir():
            rec_dst = target / "recordings"
            shutil.copytree(rec_src, rec_dst, dirs_exist_ok=True)
            copied_files.append("recordings/")

    boot = read_bootstrap(bootstrap_file)
    boot["data_dir"] = str(target)
    write_bootstrap(boot, bootstrap_file)

    return {
        "previous_dir": str(source),
        "new_dir": str(target),
        "copied_files": copied_files,
        "db_path": str(target / "ielts_agent.db"),
    }
