"""End-to-end automated tests for Easy Auto-Dialogue in IELTS (v2.0)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.ielts_engine import extract_json_object, parse_coaching_block, round_ielts_band
from app.main import create_app
from desktop.hotkey_manager import parse_hotkey_string


def make_client(tmp_path: Path, access_token: str = "", on_hotkey_change=None) -> TestClient:
    data_dir = tmp_path / "initial_data"
    settings = Settings(
        DATA_DIR=str(data_dir),
        DB_PATH="",
        BOOTSTRAP_FILE=str(tmp_path / "bootstrap.json"),
        LOG_DIR=str(tmp_path / "logs"),
        DEMO_MODE=True,
        ACCESS_TOKEN=access_token,
    )
    app = create_app(settings, on_hotkey_change=on_hotkey_change)
    return TestClient(app)


def test_ielts_band_rounding_and_parsers() -> None:
    assert round_ielts_band(6.24) == 6.0
    assert round_ielts_band(6.25) == 6.5
    assert round_ielts_band(6.75) == 7.0
    assert round_ielts_band(9.5) == 9.0
    assert round_ielts_band(-1.0) == 0.0

    spoken, coaching = parse_coaching_block(
        'Great answer! <COACHING>{"quick_tip_zh":"不错","best_answer":"Full Band 8 model answer."}</COACHING>'
    )
    assert spoken == "Great answer!"
    assert coaching is not None
    assert coaching["best_answer"] == "Full Band 8 model answer."

    parsed = extract_json_object('```json\n{"overall_band": 7.0}\n```')
    assert parsed == {"overall_band": 7.0}


def test_hotkey_parser() -> None:
    mods, vk = parse_hotkey_string("Ctrl+Alt+Space")
    assert mods != 0 and vk == 0x20

    mods_f9, vk_f9 = parse_hotkey_string("F9")
    assert vk_f9 == 0x78

    with pytest.raises(ValueError):
        parse_hotkey_string("A")  # plain letter without modifier rejected

    with pytest.raises(ValueError):
        parse_hotkey_string("Ctrl+Alt")  # missing main key


def test_open_source_corpus_stats_and_import(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    st = client.get("/api/corpus/stats").json()
    assert st["total_topics"] >= 18
    assert st["total_questions"] >= 150

    # Import community Hugging Face flat Q&A JSON format
    hf_sample = [
        {"topic": "Space Exploration", "part": "1", "question": "Are you interested in space travel?"},
        {"topic": "Space Exploration", "part": "3", "question": "Should countries fund space missions?"},
    ]
    r_imp = client.post(
        "/api/corpus/import",
        files={"file": ("hf_ielts.json", json.dumps(hf_sample).encode("utf-8"), "application/json")},
    )
    assert r_imp.status_code == 200
    body = r_imp.json()
    assert body["imported_topics"] == 1
    assert body["stats"]["custom_topics"] >= 1


def test_access_token_protection(tmp_path: Path) -> None:
    client = make_client(tmp_path, access_token="secret-pin-123")
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/status").status_code == 401
    assert client.get("/api/status", headers={"X-Access-Token": "wrong"}).status_code == 401
    assert client.get("/api/status", headers={"X-Access-Token": "secret-pin-123"}).status_code == 200


def test_casual_mode_and_date_grouped_replay_with_best_answer(tmp_path: Path) -> None:
    client = make_client(tmp_path)

    # 1. Start a Casual Daily Companion session
    r_cas = client.post(
        "/api/sessions",
        json={"mode": "casual", "topic_id": "casual-daily-chat", "inline_coaching": True},
    )
    assert r_cas.status_code == 200
    cas_id = r_cas.json()["session"]["id"]

    r_turn = client.post(
        f"/api/sessions/{cas_id}/message",
        json={"content": "I just finished coding a project and I'm feeling pretty relaxed now.", "duration_sec": 8.0},
    )
    assert r_turn.status_code == 200
    assert r_turn.json()["assistant_message"]["coaching"]["best_answer"]

    # 2. Also create a strict exam session (inline_coaching=False) to verify best-answer backfill
    r_strict = client.post(
        "/api/sessions",
        json={"mode": "part1", "topic_id": "tech-daily-life", "inline_coaching": False},
    )
    strict_id = r_strict.json()["session"]["id"]
    client.post(f"/api/sessions/{strict_id}/message", json={"content": "I use my laptop for work every day."})

    # 3. Query date-grouped replay for today
    r_dates = client.get("/api/replay/dates")
    assert r_dates.status_code == 200
    today = r_dates.json()["today"]
    assert len(r_dates.json()["dates"]) == 1
    assert r_dates.json()["dates"][0]["session_count"] == 2

    r_today = client.get(f"/api/replay/by-date?date={today}")
    assert r_today.status_code == 200
    sessions = r_today.json()["sessions"]
    assert len(sessions) == 2

    cas_replay = next(s for s in sessions if s["session"]["id"] == cas_id)
    assert len(cas_replay["turns"]) == 1
    assert cas_replay["turns"][0]["best_answer"]

    # 4. Backfill best answers for the strict session
    r_bf = client.post(f"/api/sessions/{strict_id}/best-answers")
    assert r_bf.status_code == 200
    assert r_bf.json()["updated_count"] == 1
    assert r_bf.json()["turns"][0]["best_answer"]


def test_storage_directory_migration_and_hot_rebind(tmp_path: Path) -> None:
    client = make_client(tmp_path)

    # Create a session & vocabulary in the initial directory
    s_id = client.post("/api/sessions", json={"mode": "part1", "topic_id": "hometown-city"}).json()["session"]["id"]
    client.post(f"/api/sessions/{s_id}/message", json={"content": "My hometown is very peaceful and green."})
    client.post("/api/vocabulary", json={"expression": "bustling metropolis", "meaning_zh": "繁华大都市"})

    # Migrate data directory to a brand new location
    new_dir = tmp_path / "custom_d_drive_ielts"
    r_mig = client.post(
        "/api/storage/change",
        json={"new_dir": str(new_dir), "copy_existing": True},
    )
    assert r_mig.status_code == 200
    assert (new_dir / "ielts_agent.db").exists()
    assert "ielts_agent.db" in r_mig.json()["copied_files"]

    # Verify all existing data is immediately accessible from the new directory
    assert client.get(f"/api/sessions/{s_id}").status_code == 200
    vocab_items = client.get("/api/vocabulary").json()["items"]
    assert any(v["expression"] == "bustling metropolis" for v in vocab_items)

    # Verify /api/storage reflects the new path
    assert Path(client.get("/api/storage").json()["data_dir"]).resolve() == new_dir.resolve()


def test_desktop_hotkey_live_callback(tmp_path: Path) -> None:
    captured: list[str] = []

    def fake_cb(combo: str) -> tuple[bool, str]:
        captured.append(combo)
        return True, "ok"

    client = make_client(tmp_path, on_hotkey_change=fake_cb)
    r = client.post("/api/desktop/settings", json={"hotkey": "Alt+Q"})
    assert r.status_code == 200
    assert r.json()["hotkey"] == "Alt+Q"
    assert captured == ["Alt+Q"]


def test_runtime_config_persistence_and_masking(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    r_upd = client.post(
        "/api/config",
        json={
            "llm_base_url": "https://api.deepseek.com/v1",
            "llm_model": "deepseek-chat",
            "llm_api_key": "sk-1234567890abcdef",
            "daily_request_limit": 200,
        },
    )
    assert r_upd.status_code == 200
    cfg = r_upd.json()
    assert cfg["llm_model"] == "deepseek-chat"
    assert cfg["has_llm_api_key"] is True
    assert cfg["llm_api_key_masked"] == "sk-1...cdef"
