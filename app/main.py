"""FastAPI server for the 24/7 Local AI IELTS Speaking Practice Agent."""

from __future__ import annotations

import asyncio
import logging
import os
import sys
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any, Callable

from fastapi import Depends, FastAPI, File, Header, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.config import PROVIDER_PRESETS, Settings, load_settings
from app.corpus_loader import CorpusManager
from app.database import Database, local_today_str
from app.ielts_engine import (
    build_best_answers_prompt,
    build_evaluation_prompt,
    build_examiner_system_prompt,
    demo_best_answer_for_turn,
    demo_examiner_reply,
    demo_generate_evaluation,
    demo_opening_message,
    extract_json_object,
    parse_coaching_block,
    round_ielts_band,
)
from app.llm_client import EffectiveRuntimeConfig, LLMClientError, UniversalAIClient, resolve_runtime_config
from app.storage_paths import get_static_dir, migrate_data_directory
from app.topics import random_topic


def setup_logging(settings: Settings) -> logging.Logger:
    log_dir = settings.resolved_log_dir()
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / "agent.log"

    root_logger = logging.getLogger("ielts_agent")
    root_logger.setLevel(getattr(logging, settings.log_level.upper(), logging.INFO))
    if not root_logger.handlers:
        fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
        file_handler = RotatingFileHandler(
            log_file, maxBytes=5 * 1024 * 1024, backupCount=5, encoding="utf-8"
        )
        file_handler.setFormatter(fmt)
        root_logger.addHandler(file_handler)
        if not getattr(sys, "frozen", False):
            stream_handler = logging.StreamHandler()
            stream_handler.setFormatter(fmt)
            root_logger.addHandler(stream_handler)
    return root_logger


# ==============================================================================
# Pydantic Request Schemas
# ==============================================================================
class CreateSessionRequest(BaseModel):
    mode: str = Field(default="full_mock", pattern="^(full_mock|part1|part2|part3|free|casual)$")
    topic_id: str = Field(default="random")
    examiner_style: str = Field(default="friendly", pattern="^(friendly|strict|bilingual_coach)$")
    target_band: float = Field(default=7.0, ge=4.0, le=9.0)
    inline_coaching: bool = Field(default=True)


class SendMessageRequest(BaseModel):
    content: str = Field(..., min_length=1, max_length=6000)
    duration_sec: float = Field(default=0.0, ge=0.0, le=600.0)


class SwitchPartRequest(BaseModel):
    part: int = Field(..., ge=1, le=3)


class UpdateConfigRequest(BaseModel):
    llm_base_url: str | None = None
    llm_api_key: str | None = None
    llm_model: str | None = None
    llm_temperature: float | None = Field(default=None, ge=0.0, le=1.5)
    demo_mode: bool | None = None
    stt_base_url: str | None = None
    stt_api_key: str | None = None
    stt_model: str | None = None
    tts_base_url: str | None = None
    tts_api_key: str | None = None
    tts_model: str | None = None
    tts_voice: str | None = None
    daily_request_limit: int | None = Field(default=None, ge=10, le=10000)


class TTSRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=2000)
    voice: str | None = None


class AddVocabRequest(BaseModel):
    expression: str = Field(..., min_length=1, max_length=200)
    meaning_zh: str = Field(default="", max_length=300)
    example: str = Field(default="", max_length=500)
    category: str = Field(default="General", max_length=80)
    source_session_id: str | None = None


class ToggleVocabRequest(BaseModel):
    mastered: bool


class ChangeStorageRequest(BaseModel):
    new_dir: str = Field(..., min_length=1, max_length=500)
    copy_existing: bool = Field(default=True)


class SyncCorpusUrlRequest(BaseModel):
    url: str = Field(..., min_length=8, max_length=1000)


class DesktopSettingsRequest(BaseModel):
    autostart: bool | None = None
    hotkey: str | None = None


def mask_secret(secret: str) -> str:
    if not secret:
        return ""
    if len(secret) <= 8:
        return "****"
    return f"{secret[:4]}...{secret[-4:]}"


def _pick_folder_dialog(initial_dir: str) -> str:
    """Open native Windows folder picker via tkinter (runs in a worker thread)."""
    import tkinter as tk
    from tkinter import filedialog

    root = tk.Tk()
    root.withdraw()
    try:
        root.attributes("-topmost", True)
    except Exception:
        pass
    selected = filedialog.askdirectory(initialdir=initial_dir, title="选择雅思智能体数据存放目录")
    root.destroy()
    return selected or ""


def create_app(
    settings: Settings | None = None,
    *,
    on_hotkey_change: Callable[[str], tuple[bool, str]] | None = None,
) -> FastAPI:
    cfg_settings = settings or load_settings()
    logger = setup_logging(cfg_settings)

    active_data_dir = cfg_settings.resolved_data_dir()
    db = Database(cfg_settings.resolved_db_path())
    corpus_mgr = CorpusManager(active_data_dir)
    ai_client = UniversalAIClient()
    started_at = time.time()

    app = FastAPI(
        title="Easy Auto-Dialogue in IELTS",
        version="2.0.0",
        description="Always-online local AI IELTS Speaking & Casual Daily Dialogue Companion.",
    )
    # Expose internals for desktop tray integration
    app.state.db = db
    app.state.corpus_mgr = corpus_mgr
    app.state.active_data_dir = active_data_dir
    app.state.on_hotkey_change = on_hotkey_change

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    def get_effective_cfg() -> EffectiveRuntimeConfig:
        return resolve_runtime_config(cfg_settings, db.get_runtime_config())

    def require_auth(
        x_access_token: str | None = Header(default=None, alias="X-Access-Token"),
        token: str | None = Query(default=None),
    ) -> None:
        expected = cfg_settings.access_token.strip()
        if not expected:
            return
        provided = (x_access_token or token or "").strip()
        if provided != expected:
            raise HTTPException(status_code=401, detail="访问令牌无效，请在设置中输入正确的 ACCESS_TOKEN。")

    def enforce_quota(eff: EffectiveRuntimeConfig) -> None:
        if eff.is_demo:
            return
        usage = db.get_today_usage()
        if usage["request_count"] >= eff.daily_request_limit:
            raise HTTPException(
                status_code=429,
                detail=f"已达到今日 API 请求上限（{eff.daily_request_limit} 次），防止额度超支。可在设置中调高上限。",
            )

    # --- Health & System Status ---
    @app.get("/api/health")
    async def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "uptime_seconds": round(time.time() - started_at, 1),
            "version": "2.0.0",
        }

    @app.get("/api/status", dependencies=[Depends(require_auth)])
    async def status() -> dict[str, Any]:
        eff = get_effective_cfg()
        usage = db.get_today_usage()
        analytics = db.get_analytics()
        return {
            "status": "online",
            "uptime_seconds": round(time.time() - started_at, 1),
            "mode": "demo" if eff.is_demo else "live",
            "llm_base_url": eff.llm_base_url,
            "llm_model": eff.llm_model,
            "auth_enabled": bool(cfg_settings.access_token.strip()),
            "daily_usage": usage,
            "daily_request_limit": eff.daily_request_limit,
            "total_sessions": analytics["total_sessions"],
            "completed_sessions": analytics["completed_sessions"],
            "data_dir": str(app.state.active_data_dir),
            "corpus_questions": corpus_mgr.get_stats()["total_questions"],
        }

    # --- Runtime Config Management ---
    @app.get("/api/config", dependencies=[Depends(require_auth)])
    async def get_config() -> dict[str, Any]:
        eff = get_effective_cfg()
        return {
            "llm_base_url": eff.llm_base_url,
            "llm_api_key_masked": mask_secret(eff.llm_api_key),
            "has_llm_api_key": bool(eff.llm_api_key.strip()),
            "llm_model": eff.llm_model,
            "llm_temperature": eff.llm_temperature,
            "demo_mode": eff.demo_mode,
            "is_demo_effective": eff.is_demo,
            "stt_base_url": eff.stt_base_url,
            "has_stt_api_key": bool(eff.stt_api_key.strip()),
            "stt_model": eff.stt_model,
            "tts_base_url": eff.tts_base_url,
            "has_tts_api_key": bool(eff.tts_api_key.strip()),
            "tts_model": eff.tts_model,
            "tts_voice": eff.tts_voice,
            "daily_request_limit": eff.daily_request_limit,
            "presets": PROVIDER_PRESETS,
        }

    @app.post("/api/config", dependencies=[Depends(require_auth)])
    async def update_config(req: UpdateConfigRequest) -> dict[str, Any]:
        updates: dict[str, Any] = {}
        data = req.model_dump(exclude_none=True)
        for k, v in data.items():
            if k.endswith("_api_key") and isinstance(v, str) and ("..." in v or v == "****"):
                continue
            updates[k] = v
        db.set_runtime_config(updates)
        logger.info("Updated runtime config keys: %s", list(updates.keys()))
        return await get_config()

    @app.post("/api/config/test", dependencies=[Depends(require_auth)])
    async def test_config() -> dict[str, Any]:
        eff = get_effective_cfg()
        try:
            return await ai_client.test_connection(eff)
        except LLMClientError as exc:
            return {"ok": False, "mode": "live", "message": str(exc)}

    # --- Data Storage Directory Management ---
    @app.get("/api/storage", dependencies=[Depends(require_auth)])
    async def get_storage_info() -> dict[str, Any]:
        db_file = db.db_path
        size_kb = round(db_file.stat().st_size / 1024, 1) if db_file.exists() else 0.0
        return {
            "data_dir": str(app.state.active_data_dir),
            "db_path": str(db_file),
            "db_size_kb": size_kb,
            "custom_corpus_exists": corpus_mgr.custom_corpus_path.exists(),
        }

    @app.post("/api/storage/change", dependencies=[Depends(require_auth)])
    async def change_storage_dir(req: ChangeStorageRequest) -> dict[str, Any]:
        try:
            db.checkpoint()
            result = migrate_data_directory(
                app.state.active_data_dir,
                Path(req.new_dir),
                copy_existing=req.copy_existing,
                bootstrap_file=cfg_settings.resolved_bootstrap_file(),
            )
            new_path = Path(result["new_dir"])
            app.state.active_data_dir = new_path
            db.rebind(new_path / "ielts_agent.db")
            corpus_mgr.rebind_data_dir(new_path)
            logger.info("Switched active data directory to %s", new_path)
            return {"ok": True, **result}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @app.post("/api/storage/pick-folder", dependencies=[Depends(require_auth)])
    async def pick_storage_folder() -> dict[str, Any]:
        try:
            chosen = await asyncio.to_thread(_pick_folder_dialog, str(app.state.active_data_dir))
            return {"selected": chosen}
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"无法打开系统文件夹选择器: {exc}")

    @app.post("/api/storage/open-folder", dependencies=[Depends(require_auth)])
    async def open_storage_folder() -> dict[str, Any]:
        folder = str(app.state.active_data_dir)
        try:
            if sys.platform == "win32":
                os.startfile(folder)  # type: ignore[attr-defined]
            return {"opened": True, "path": folder}
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"无法打开目录: {exc}")

    # --- Desktop Settings (Autostart & Global Hotkey) ---
    @app.get("/api/desktop/settings", dependencies=[Depends(require_auth)])
    async def get_desktop_settings() -> dict[str, Any]:
        overrides = db.get_runtime_config()
        hotkey = overrides.get("desktop_hotkey", cfg_settings.desktop_hotkey)
        autostart_enabled = False
        autostart_supported = sys.platform == "win32"
        if autostart_supported:
            try:
                from desktop.autostart import is_autostart_enabled

                autostart_enabled = is_autostart_enabled()
            except Exception:
                autostart_enabled = False
        return {
            "autostart": autostart_enabled,
            "autostart_supported": autostart_supported,
            "hotkey": hotkey,
            "hotkey_live_active": app.state.on_hotkey_change is not None,
        }

    @app.post("/api/desktop/settings", dependencies=[Depends(require_auth)])
    async def update_desktop_settings(req: DesktopSettingsRequest) -> dict[str, Any]:
        messages: list[str] = []
        if req.autostart is not None and sys.platform == "win32":
            try:
                from desktop.autostart import disable_autostart, enable_autostart

                if req.autostart:
                    enable_autostart()
                    messages.append("已开启 Windows 开机自启动")
                else:
                    disable_autostart()
                    messages.append("已关闭 Windows 开机自启动")
            except Exception as exc:
                raise HTTPException(status_code=500, detail=f"修改开机自启失败: {exc}")

        if req.hotkey is not None:
            combo = req.hotkey.strip()
            if not combo:
                raise HTTPException(status_code=400, detail="快捷键不能为空，例如 Ctrl+Alt+Space")
            # Validate hotkey syntax
            try:
                from desktop.hotkey_manager import parse_hotkey_string

                parse_hotkey_string(combo)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc))

            db.set_runtime_config({"desktop_hotkey": combo})
            cb = app.state.on_hotkey_change
            if cb is not None:
                ok, detail = cb(combo)
                if not ok:
                    raise HTTPException(status_code=400, detail=detail)
                messages.append(f"全局快捷键已实时切换为 {combo}")
            else:
                messages.append(f"全局快捷键已保存为 {combo}（在 Windows 托盘程序运行后生效）")

        current = await get_desktop_settings()
        current["message"] = "；".join(messages) or "设置已保存"
        return current

    # --- Open-Source Corpus Management ---
    @app.get("/api/topics", dependencies=[Depends(require_auth)])
    async def topics() -> dict[str, Any]:
        return {"topics": corpus_mgr.list_topics()}

    @app.get("/api/corpus/stats", dependencies=[Depends(require_auth)])
    async def corpus_stats() -> dict[str, Any]:
        return corpus_mgr.get_stats()

    @app.post("/api/corpus/import", dependencies=[Depends(require_auth)])
    async def import_corpus_file(file: UploadFile = File(...)) -> dict[str, Any]:
        raw = await file.read()
        try:
            text = raw.decode("utf-8-sig")
            return corpus_mgr.import_json_text(text, source_label=f"File: {file.filename or 'upload.json'}")
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @app.post("/api/corpus/sync-url", dependencies=[Depends(require_auth)])
    async def sync_corpus_url(req: SyncCorpusUrlRequest) -> dict[str, Any]:
        try:
            return await corpus_mgr.sync_from_url(req.url)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    # --- Sessions ---
    @app.get("/api/sessions", dependencies=[Depends(require_auth)])
    async def list_all_sessions(limit: int = Query(default=30, ge=1, le=100)) -> dict[str, Any]:
        return {"sessions": db.list_sessions(limit=limit)}

    @app.post("/api/sessions", dependencies=[Depends(require_auth)])
    async def create_session(req: CreateSessionRequest) -> dict[str, Any]:
        if req.mode == "casual":
            topic = {
                "id": "casual-daily-chat",
                "title": "Daily Casual Chat",
                "title_zh": "日常闲聊陪伴",
                "category": "Daily Chat",
                "difficulty": "Casual",
                "part1_questions": [],
                "part2_cue_card": {"prompt": "Casual daily chat", "bullets": []},
                "part3_questions": [],
                "sample_expressions": ["take a quick breather", "unwind a bit"],
            }
            initial_part = 1
        else:
            topic = random_topic(corpus_mgr) if req.topic_id == "random" else corpus_mgr.get_topic(req.topic_id)
            initial_part = {"full_mock": 1, "part1": 1, "part2": 2, "part3": 3, "free": 1}[req.mode]

        session = db.create_session(
            mode=req.mode,
            topic_id=topic["id"],
            topic_title=topic["title_zh"] if req.mode == "casual" else topic["title"],
            current_part=initial_part,
            examiner_style=req.examiner_style,
            target_band=req.target_band,
            inline_coaching=req.inline_coaching,
        )

        eff = get_effective_cfg()
        opening_text = demo_opening_message(req.mode, topic)

        if not eff.is_demo:
            try:
                enforce_quota(eff)
                weakness = "" if req.mode == "casual" else db.get_recent_weakness_summary()
                sys_prompt = build_examiner_system_prompt(
                    mode=req.mode,
                    topic=topic,
                    current_part=initial_part,
                    examiner_style=req.examiner_style,
                    target_band=req.target_band,
                    inline_coaching=False,
                    weakness_memory=weakness,
                )
                starter = (
                    "Start a spontaneous, friendly casual English check-in right now! Ask what I'm doing right now, what I just finished, or how my mood is."
                    if req.mode == "casual"
                    else "Start the IELTS Speaking session now with a natural greeting and your first question."
                )
                res = await ai_client.chat_completion(
                    eff,
                    [
                        {"role": "system", "content": sys_prompt},
                        {"role": "user", "content": starter},
                    ],
                    max_tokens=220,
                )
                db.increment_usage(res.get("total_tokens", 0))
                if res["content"]:
                    opening_text = res["content"]
            except Exception as exc:
                logger.warning("Fallback to built-in opening due to API error: %s", exc)

        first_msg = db.add_message(session["id"], "assistant", opening_text, part=initial_part)
        return {
            "session": session,
            "topic": topic,
            "messages": [first_msg],
            "mode_effective": "demo" if eff.is_demo else "live",
        }

    @app.get("/api/sessions/{session_id}", dependencies=[Depends(require_auth)])
    async def get_session_detail(session_id: str) -> dict[str, Any]:
        session = db.get_session(session_id)
        if not session:
            raise HTTPException(status_code=404, detail="Session not found")
        topic = (
            {
                "id": "casual-daily-chat",
                "title": "Daily Casual Chat",
                "title_zh": "日常闲聊陪伴",
                "category": "Daily Chat",
                "part1_questions": [],
                "part2_cue_card": {"prompt": "Casual daily chat", "bullets": []},
                "part3_questions": [],
            }
            if session["mode"] == "casual"
            else corpus_mgr.get_topic(session["topic_id"])
        )
        return {
            "session": session,
            "topic": topic,
            "messages": db.get_messages(session_id),
        }

    @app.delete("/api/sessions/{session_id}", dependencies=[Depends(require_auth)])
    async def delete_session(session_id: str) -> dict[str, Any]:
        deleted = db.delete_session(session_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Session not found")
        return {"deleted": True, "session_id": session_id}

    @app.post("/api/sessions/{session_id}/part", dependencies=[Depends(require_auth)])
    async def switch_part(session_id: str, req: SwitchPartRequest) -> dict[str, Any]:
        session = db.get_session(session_id)
        if not session:
            raise HTTPException(status_code=404, detail="Session not found")
        topic = corpus_mgr.get_topic(session["topic_id"])
        db.update_session_part(session_id, req.part)

        if req.part == 2:
            cue = topic["part2_cue_card"]
            prompt_msg = (
                f"Now let's move on to Part 2. Here is your Cue Card: {cue['prompt']} "
                f"You have one minute to prepare your notes, and then speak for one to two minutes."
            )
        elif req.part == 3:
            prompt_msg = (
                f"Let's move on to Part 3 and explore some deeper questions about {topic['title'].lower()}. "
                f"{topic['part3_questions'][0]}"
            )
        else:
            prompt_msg = f"Let's practice Part 1 on {topic['title'].lower()}. {topic['part1_questions'][0]}"

        msg = db.add_message(session_id, "assistant", prompt_msg, part=req.part)
        return {"session": db.get_session(session_id), "message": msg}

    @app.post("/api/sessions/{session_id}/message", dependencies=[Depends(require_auth)])
    async def send_message(session_id: str, req: SendMessageRequest) -> dict[str, Any]:
        session = db.get_session(session_id)
        if not session:
            raise HTTPException(status_code=404, detail="Session not found")

        topic = (
            {
                "id": "casual-daily-chat",
                "title": "Daily Casual Chat",
                "title_zh": "日常闲聊陪伴",
                "category": "Daily Chat",
                "part1_questions": [],
                "part2_cue_card": {"prompt": "Casual daily chat", "bullets": []},
                "part3_questions": [],
                "sample_expressions": ["take a quick breather"],
            }
            if session["mode"] == "casual"
            else corpus_mgr.get_topic(session["topic_id"])
        )
        current_part = int(session["current_part"])
        user_msg = db.add_message(
            session_id,
            "user",
            req.content.strip(),
            part=current_part,
            duration_sec=req.duration_sec,
        )

        history = db.get_messages(session_id)
        user_turns = sum(1 for m in history if m["role"] == "user")
        eff = get_effective_cfg()

        spoken_reply = ""
        coaching: dict[str, Any] | None = None
        latency_ms = 0

        if eff.is_demo:
            spoken_reply, coaching = demo_examiner_reply(
                mode=session["mode"],
                topic=topic,
                current_part=current_part,
                user_turn_index=user_turns,
                user_text=req.content,
                inline_coaching=session["inline_coaching"],
            )
        else:
            enforce_quota(eff)
            weakness = "" if session["mode"] == "casual" else db.get_recent_weakness_summary()
            sys_prompt = build_examiner_system_prompt(
                mode=session["mode"],
                topic=topic,
                current_part=current_part,
                examiner_style=session["examiner_style"],
                target_band=float(session["target_band"]),
                inline_coaching=session["inline_coaching"],
                weakness_memory=weakness,
            )
            llm_messages = [{"role": "system", "content": sys_prompt}]
            for m in history[-16:]:
                llm_messages.append({"role": m["role"], "content": m["content"]})

            try:
                res = await ai_client.chat_completion(eff, llm_messages, max_tokens=650)
                db.increment_usage(res.get("total_tokens", 0))
                latency_ms = res.get("latency_ms", 0)
                spoken_reply, coaching = parse_coaching_block(res["content"])
                if not spoken_reply:
                    spoken_reply = res["content"]
            except LLMClientError as exc:
                raise HTTPException(status_code=502, detail=str(exc))

        new_part = current_part
        if session["mode"] == "full_mock" and coaching and coaching.get("suggested_next_part") in (2, 3):
            suggested = int(coaching["suggested_next_part"])
            if suggested > current_part:
                new_part = suggested
                db.update_session_part(session_id, new_part)

        assistant_msg = db.add_message(
            session_id,
            "assistant",
            spoken_reply,
            part=new_part,
            coaching=coaching,
        )
        return {
            "user_message": user_msg,
            "assistant_message": assistant_msg,
            "current_part": new_part,
            "latency_ms": latency_ms,
            "mode_effective": "demo" if eff.is_demo else "live",
        }

    # --- Date-Grouped Replay & Best Answer Backfill ---
    @app.get("/api/replay/dates", dependencies=[Depends(require_auth)])
    async def replay_dates() -> dict[str, Any]:
        return {
            "today": local_today_str(),
            "dates": db.list_replay_dates(),
        }

    @app.get("/api/replay/by-date", dependencies=[Depends(require_auth)])
    async def replay_by_date(date: str | None = Query(default=None)) -> dict[str, Any]:
        target_date = (date or "").strip() or local_today_str()
        sessions = db.get_replay_by_date(target_date)
        return {
            "date": target_date,
            "is_today": target_date == local_today_str(),
            "sessions": sessions,
        }

    @app.post("/api/sessions/{session_id}/best-answers", dependencies=[Depends(require_auth)])
    async def generate_session_best_answers(session_id: str) -> dict[str, Any]:
        session = db.get_session(session_id)
        if not session:
            raise HTTPException(status_code=404, detail="Session not found")

        date_str = db.list_sessions(limit=500)
        local_date = next((s["local_date"] for s in date_str if s["id"] == session_id), local_today_str())
        replays = db.get_replay_by_date(local_date)
        target_replay = next((r for r in replays if r["session"]["id"] == session_id), None)
        if not target_replay or not target_replay["turns"]:
            return {"updated_count": 0, "turns": []}

        turns_needing = [t for t in target_replay["turns"] if t["reply_message_id"] and not t["best_answer"]]
        if not turns_needing:
            return {"updated_count": 0, "turns": target_replay["turns"]}

        topic = corpus_mgr.get_topic(session["topic_id"])
        eff = get_effective_cfg()
        updated = 0

        if eff.is_demo:
            for t in turns_needing:
                best = demo_best_answer_for_turn(session["mode"], t["user_answer"], topic)
                db.update_message_coaching(
                    int(t["reply_message_id"]),
                    {
                        "quick_tip_zh": t["quick_tip_zh"] or "[Demo] 对比最佳答案的句式结构与衔接词。",
                        "best_answer": best,
                        "upgraded_sentence": best,
                        "key_phrase": t["key_phrase"] or "strike a practical balance — 达到务实的平衡",
                    },
                )
                updated += 1
        else:
            enforce_quota(eff)
            prompt = build_best_answers_prompt(
                mode=session["mode"],
                topic_title=session["topic_title"],
                target_band=float(session["target_band"]),
                turns=turns_needing,
            )
            res = await ai_client.chat_completion(eff, prompt, temperature=0.3, max_tokens=1400, json_mode=True)
            db.increment_usage(res.get("total_tokens", 0))
            parsed = extract_json_object(res["content"]) or {}
            by_id = {int(item["reply_message_id"]): item for item in parsed.get("items", []) if item.get("reply_message_id")}
            for t in turns_needing:
                rid = int(t["reply_message_id"])
                info = by_id.get(rid)
                if info and info.get("best_answer"):
                    db.update_message_coaching(
                        rid,
                        {
                            "quick_tip_zh": info.get("quick_tip_zh") or t["quick_tip_zh"],
                            "best_answer": info["best_answer"],
                            "upgraded_sentence": info["best_answer"],
                            "key_phrase": info.get("key_phrase") or t["key_phrase"],
                        },
                    )
                    updated += 1

        refreshed = next((r for r in db.get_replay_by_date(local_date) if r["session"]["id"] == session_id), None)
        return {"updated_count": updated, "turns": refreshed["turns"] if refreshed else []}

    @app.post("/api/sessions/{session_id}/evaluate", dependencies=[Depends(require_auth)])
    async def evaluate_session(session_id: str, auto_save_vocab: bool = Query(default=True)) -> dict[str, Any]:
        session = db.get_session(session_id)
        if not session:
            raise HTTPException(status_code=404, detail="Session not found")

        history = db.get_messages(session_id)
        user_msgs = [m for m in history if m["role"] == "user"]
        if not user_msgs:
            raise HTTPException(status_code=400, detail="请至少回答 1 轮问题后再生成雅思评分报告。")

        topic = corpus_mgr.get_topic(session["topic_id"])
        eff = get_effective_cfg()

        if eff.is_demo:
            report = demo_generate_evaluation(
                topic=topic,
                target_band=float(session["target_band"]),
                transcript=history,
            )
        else:
            enforce_quota(eff)
            eval_msgs = build_evaluation_prompt(
                mode=session["mode"],
                topic=topic,
                target_band=float(session["target_band"]),
                transcript=history,
            )
            try:
                res = await ai_client.chat_completion(
                    eff,
                    eval_msgs,
                    temperature=0.2,
                    max_tokens=1500,
                    json_mode=True,
                )
                db.increment_usage(res.get("total_tokens", 0))
                parsed = extract_json_object(res["content"])
                if not parsed or "scores" not in parsed:
                    logger.warning("Evaluation JSON parse fallback triggered.")
                    report = demo_generate_evaluation(
                        topic=topic,
                        target_band=float(session["target_band"]),
                        transcript=history,
                    )
                    report["raw_examiner_notes"] = res["content"]
                else:
                    report = parsed
                    sc = report.get("scores", {})
                    bands = []
                    for key in (
                        "fluency_coherence",
                        "lexical_resource",
                        "grammatical_range_accuracy",
                        "pronunciation",
                    ):
                        if key in sc and "band" in sc[key]:
                            b = round_ielts_band(float(sc[key]["band"]))
                            sc[key]["band"] = b
                            bands.append(b)
                    if bands:
                        report["overall_band"] = round_ielts_band(sum(bands) / len(bands))
                    else:
                        report["overall_band"] = round_ielts_band(float(report.get("overall_band", 6.5)))
            except LLMClientError as exc:
                raise HTTPException(status_code=502, detail=str(exc))

        saved_eval = db.save_evaluation(session_id, report)

        saved_vocab = []
        if auto_save_vocab:
            for item in report.get("recommended_vocabulary", [])[:5]:
                expr = str(item.get("expression", "")).strip()
                if expr:
                    saved_vocab.append(
                        db.add_vocabulary(
                            expression=expr,
                            meaning_zh=str(item.get("meaning_zh", "")),
                            example=str(item.get("example", "")),
                            category=str(item.get("category", topic["category"])),
                            source_session_id=session_id,
                        )
                    )

        return {
            "evaluation": saved_eval,
            "saved_vocabulary_count": len(saved_vocab),
        }

    # --- Audio STT & TTS ---
    @app.post("/api/audio/stt", dependencies=[Depends(require_auth)])
    async def audio_stt(file: UploadFile = File(...)) -> dict[str, Any]:
        eff = get_effective_cfg()
        enforce_quota(eff)
        content = await file.read()
        if not content:
            raise HTTPException(status_code=400, detail="音频文件为空")
        try:
            text = await ai_client.transcribe_audio(
                eff,
                content,
                filename=file.filename or "speech.webm",
                content_type=file.content_type or "audio/webm",
            )
            db.increment_usage(0)
            return {"text": text}
        except LLMClientError as exc:
            raise HTTPException(status_code=502, detail=str(exc))

    @app.post("/api/audio/tts", dependencies=[Depends(require_auth)])
    async def audio_tts(req: TTSRequest) -> Response:
        eff = get_effective_cfg()
        enforce_quota(eff)
        try:
            mp3_bytes = await ai_client.synthesize_speech(eff, req.text, voice=req.voice)
            db.increment_usage(0)
            return Response(content=mp3_bytes, media_type="audio/mpeg")
        except LLMClientError as exc:
            raise HTTPException(status_code=502, detail=str(exc))

    # --- Vocabulary Notebook ---
    @app.get("/api/vocabulary", dependencies=[Depends(require_auth)])
    async def list_vocab(only_unmastered: bool = Query(default=False)) -> dict[str, Any]:
        return {"items": db.list_vocabulary(only_unmastered=only_unmastered)}

    @app.post("/api/vocabulary", dependencies=[Depends(require_auth)])
    async def add_vocab(req: AddVocabRequest) -> dict[str, Any]:
        item = db.add_vocabulary(
            expression=req.expression,
            meaning_zh=req.meaning_zh,
            example=req.example,
            category=req.category,
            source_session_id=req.source_session_id,
        )
        return {"item": item}

    @app.patch("/api/vocabulary/{vocab_id}", dependencies=[Depends(require_auth)])
    async def toggle_vocab(vocab_id: int, req: ToggleVocabRequest) -> dict[str, Any]:
        ok = db.toggle_vocabulary_mastered(vocab_id, req.mastered)
        if not ok:
            raise HTTPException(status_code=404, detail="Vocabulary item not found")
        return {"updated": True, "id": vocab_id, "mastered": req.mastered}

    @app.delete("/api/vocabulary/{vocab_id}", dependencies=[Depends(require_auth)])
    async def delete_vocab(vocab_id: int) -> dict[str, Any]:
        ok = db.delete_vocabulary(vocab_id)
        if not ok:
            raise HTTPException(status_code=404, detail="Vocabulary item not found")
        return {"deleted": True, "id": vocab_id}

    # --- Analytics ---
    @app.get("/api/analytics", dependencies=[Depends(require_auth)])
    async def analytics() -> dict[str, Any]:
        return db.get_analytics()

    # --- Static Frontend ---
    static_dir = get_static_dir()
    static_dir.mkdir(parents=True, exist_ok=True)
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

    @app.get("/")
    async def index() -> FileResponse:
        return FileResponse(str(static_dir / "index.html"))

    return app


app = create_app()
