"""SQLite persistence layer with WAL mode, hot rebind, and date-grouped replay queries."""

from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def local_today_str() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def iso_to_local_date(iso_str: str) -> str:
    try:
        dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
        if dt.tzinfo is not None:
            dt = dt.astimezone()
        return dt.strftime("%Y-%m-%d")
    except Exception:
        return iso_str[:10] if len(iso_str) >= 10 else local_today_str()


def iso_to_local_time(iso_str: str) -> str:
    try:
        dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
        if dt.tzinfo is not None:
            dt = dt.astimezone()
        return dt.strftime("%H:%M")
    except Exception:
        return ""


class Database:
    def __init__(self, db_path: Path):
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def rebind(self, new_db_path: Path) -> None:
        """Hot-switch the active SQLite file after changing data storage directory."""
        self.db_path = new_db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def checkpoint(self) -> None:
        with self.connect() as conn:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=15.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self.connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    id TEXT PRIMARY KEY,
                    mode TEXT NOT NULL,
                    topic_id TEXT NOT NULL,
                    topic_title TEXT NOT NULL,
                    current_part INTEGER NOT NULL DEFAULT 1,
                    examiner_style TEXT NOT NULL DEFAULT 'friendly',
                    target_band REAL NOT NULL DEFAULT 7.0,
                    inline_coaching INTEGER NOT NULL DEFAULT 1,
                    status TEXT NOT NULL DEFAULT 'active',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    part INTEGER NOT NULL DEFAULT 1,
                    coaching_json TEXT,
                    word_count INTEGER NOT NULL DEFAULT 0,
                    duration_sec REAL NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session_id, id);

                CREATE TABLE IF NOT EXISTS evaluations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL UNIQUE,
                    overall_band REAL NOT NULL,
                    fc_band REAL NOT NULL,
                    lr_band REAL NOT NULL,
                    gra_band REAL NOT NULL,
                    p_band REAL NOT NULL,
                    report_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS vocabulary (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    expression TEXT NOT NULL UNIQUE,
                    meaning_zh TEXT NOT NULL DEFAULT '',
                    example TEXT NOT NULL DEFAULT '',
                    category TEXT NOT NULL DEFAULT 'General',
                    source_session_id TEXT,
                    mastered INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS runtime_config (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS daily_usage (
                    date_str TEXT PRIMARY KEY,
                    request_count INTEGER NOT NULL DEFAULT 0,
                    approx_tokens INTEGER NOT NULL DEFAULT 0
                );
                """
            )

    # --- Runtime Config Overrides ---
    def get_runtime_config(self) -> dict[str, str]:
        with self.connect() as conn:
            rows = conn.execute("SELECT key, value FROM runtime_config").fetchall()
            return {r["key"]: r["value"] for r in rows}

    def set_runtime_config(self, updates: dict[str, Any]) -> None:
        now = utc_now_iso()
        with self.connect() as conn:
            for k, v in updates.items():
                if v is None:
                    continue
                conn.execute(
                    """
                    INSERT INTO runtime_config (key, value, updated_at)
                    VALUES (?, ?, ?)
                    ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at
                    """,
                    (k, str(v), now),
                )

    # --- Daily Quota Guard ---
    def get_today_usage(self) -> dict[str, Any]:
        d = local_today_str()
        with self.connect() as conn:
            row = conn.execute(
                "SELECT request_count, approx_tokens FROM daily_usage WHERE date_str = ?",
                (d,),
            ).fetchone()
            if not row:
                return {"date": d, "request_count": 0, "approx_tokens": 0}
            return {
                "date": d,
                "request_count": int(row["request_count"]),
                "approx_tokens": int(row["approx_tokens"]),
            }

    def increment_usage(self, approx_tokens: int = 0) -> dict[str, Any]:
        d = local_today_str()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO daily_usage (date_str, request_count, approx_tokens)
                VALUES (?, 1, ?)
                ON CONFLICT(date_str) DO UPDATE SET
                    request_count = request_count + 1,
                    approx_tokens = approx_tokens + excluded.approx_tokens
                """,
                (d, max(0, int(approx_tokens))),
            )
            row = conn.execute(
                "SELECT request_count, approx_tokens FROM daily_usage WHERE date_str = ?",
                (d,),
            ).fetchone()
            return {
                "date": d,
                "request_count": int(row["request_count"]),
                "approx_tokens": int(row["approx_tokens"]),
            }

    # --- Sessions ---
    def create_session(
        self,
        *,
        mode: str,
        topic_id: str,
        topic_title: str,
        current_part: int,
        examiner_style: str,
        target_band: float,
        inline_coaching: bool,
    ) -> dict[str, Any]:
        session_id = uuid.uuid4().hex[:12]
        now = utc_now_iso()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO sessions (
                    id, mode, topic_id, topic_title, current_part,
                    examiner_style, target_band, inline_coaching, status,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?)
                """,
                (
                    session_id,
                    mode,
                    topic_id,
                    topic_title,
                    current_part,
                    examiner_style,
                    target_band,
                    1 if inline_coaching else 0,
                    now,
                    now,
                ),
            )
        return self.get_session(session_id)  # type: ignore[return-value]

    def get_session(self, session_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
            if not row:
                return None
            item = dict(row)
            item["inline_coaching"] = bool(item["inline_coaching"])
            ev = conn.execute(
                "SELECT overall_band, fc_band, lr_band, gra_band, p_band, report_json, created_at FROM evaluations WHERE session_id = ?",
                (session_id,),
            ).fetchone()
            if ev:
                item["evaluation"] = {
                    "overall_band": ev["overall_band"],
                    "fc_band": ev["fc_band"],
                    "lr_band": ev["lr_band"],
                    "gra_band": ev["gra_band"],
                    "p_band": ev["p_band"],
                    "report": json.loads(ev["report_json"]),
                    "created_at": ev["created_at"],
                }
            else:
                item["evaluation"] = None
            return item

    def list_sessions(self, limit: int = 30) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT s.*,
                       e.overall_band,
                       (SELECT COUNT(*) FROM messages m WHERE m.session_id = s.id) AS message_count
                FROM sessions s
                LEFT JOIN evaluations e ON e.session_id = s.id
                ORDER BY s.updated_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["inline_coaching"] = bool(d["inline_coaching"])
                d["local_date"] = iso_to_local_date(d["created_at"])
                d["local_time"] = iso_to_local_time(d["created_at"])
                out.append(d)
            return out

    def update_session_part(self, session_id: str, new_part: int) -> None:
        with self.connect() as conn:
            conn.execute(
                "UPDATE sessions SET current_part = ?, updated_at = ? WHERE id = ?",
                (new_part, utc_now_iso(), session_id),
            )

    def update_session_status(self, session_id: str, status: str) -> None:
        with self.connect() as conn:
            conn.execute(
                "UPDATE sessions SET status = ?, updated_at = ? WHERE id = ?",
                (status, utc_now_iso(), session_id),
            )

    def delete_session(self, session_id: str) -> bool:
        with self.connect() as conn:
            cur = conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
            return cur.rowcount > 0

    # --- Messages ---
    def add_message(
        self,
        session_id: str,
        role: str,
        content: str,
        part: int = 1,
        coaching: dict[str, Any] | None = None,
        duration_sec: float = 0.0,
    ) -> dict[str, Any]:
        now = utc_now_iso()
        words = len([w for w in content.strip().split() if w])
        coaching_str = json.dumps(coaching, ensure_ascii=False) if coaching else None
        with self.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO messages (session_id, role, content, part, coaching_json, word_count, duration_sec, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (session_id, role, content, part, coaching_str, words, duration_sec, now),
            )
            conn.execute("UPDATE sessions SET updated_at = ? WHERE id = ?", (now, session_id))
            msg_id = cur.lastrowid
        return {
            "id": msg_id,
            "session_id": session_id,
            "role": role,
            "content": content,
            "part": part,
            "coaching": coaching,
            "word_count": words,
            "duration_sec": duration_sec,
            "created_at": now,
        }

    def update_message_coaching(self, message_id: int, coaching: dict[str, Any]) -> bool:
        with self.connect() as conn:
            cur = conn.execute(
                "UPDATE messages SET coaching_json = ? WHERE id = ?",
                (json.dumps(coaching, ensure_ascii=False), message_id),
            )
            return cur.rowcount > 0

    def get_messages(self, session_id: str) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM messages WHERE session_id = ? ORDER BY id ASC",
                (session_id,),
            ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["coaching"] = json.loads(d["coaching_json"]) if d["coaching_json"] else None
                del d["coaching_json"]
                out.append(d)
            return out

    # --- Date-Grouped Replay Queries ---
    def list_replay_dates(self) -> list[dict[str, Any]]:
        """Group all sessions by local date (YYYY-MM-DD), newest first."""
        sessions = self.list_sessions(limit=500)
        grouped: dict[str, dict[str, Any]] = {}
        for s in sessions:
            d = s["local_date"]
            bucket = grouped.setdefault(
                d,
                {
                    "date": d,
                    "session_count": 0,
                    "message_count": 0,
                    "bands": [],
                    "modes": set(),
                },
            )
            bucket["session_count"] += 1
            bucket["message_count"] += int(s.get("message_count") or 0)
            bucket["modes"].add(s["mode"])
            if s.get("overall_band") is not None:
                bucket["bands"].append(float(s["overall_band"]))

        result = []
        for d in sorted(grouped.keys(), reverse=True):
            b = grouped[d]
            avg_band = round(sum(b["bands"]) / len(b["bands"]), 2) if b["bands"] else None
            result.append(
                {
                    "date": d,
                    "is_today": d == local_today_str(),
                    "session_count": b["session_count"],
                    "message_count": b["message_count"],
                    "avg_band": avg_band,
                    "modes": sorted(b["modes"]),
                }
            )
        return result

    def get_replay_by_date(self, date_str: str) -> list[dict[str, Any]]:
        """Return all sessions created on `date_str` with structured Q&A turns + Best Answers."""
        sessions = [s for s in self.list_sessions(limit=500) if s["local_date"] == date_str]
        replays: list[dict[str, Any]] = []
        for s in sessions:
            full_session = self.get_session(s["id"])
            if not full_session:
                continue
            msgs = self.get_messages(s["id"])
            turns: list[dict[str, Any]] = []
            i = 0
            turn_idx = 0
            while i < len(msgs):
                m = msgs[i]
                if m["role"] == "assistant":
                    question_msg = m
                    user_msg = None
                    reply_msg = None
                    if i + 1 < len(msgs) and msgs[i + 1]["role"] == "user":
                        user_msg = msgs[i + 1]
                        if i + 2 < len(msgs) and msgs[i + 2]["role"] == "assistant":
                            reply_msg = msgs[i + 2]
                        i += 2
                    else:
                        i += 1
                    if user_msg is not None:
                        turn_idx += 1
                        coaching = (reply_msg.get("coaching") if reply_msg else None) or {}
                        turns.append(
                            {
                                "turn": turn_idx,
                                "part": user_msg.get("part", question_msg.get("part", 1)),
                                "question_id": question_msg["id"],
                                "question": question_msg["content"],
                                "user_message_id": user_msg["id"],
                                "user_answer": user_msg["content"],
                                "word_count": user_msg.get("word_count", 0),
                                "duration_sec": user_msg.get("duration_sec", 0.0),
                                "reply_message_id": reply_msg["id"] if reply_msg else None,
                                "best_answer": coaching.get("best_answer") or coaching.get("upgraded_sentence") or "",
                                "upgraded_sentence": coaching.get("upgraded_sentence") or "",
                                "quick_tip_zh": coaching.get("quick_tip_zh") or "",
                                "key_phrase": coaching.get("key_phrase") or "",
                            }
                        )
                else:
                    i += 1

            replays.append(
                {
                    "session": full_session,
                    "local_date": s["local_date"],
                    "local_time": s["local_time"],
                    "turns": turns,
                    "raw_message_count": len(msgs),
                }
            )
        return replays

    # --- Evaluations ---
    def save_evaluation(self, session_id: str, report: dict[str, Any]) -> dict[str, Any]:
        now = utc_now_iso()
        scores = report.get("scores", {})
        overall = float(report.get("overall_band", 6.5))
        fc = float(scores.get("fluency_coherence", {}).get("band", overall))
        lr = float(scores.get("lexical_resource", {}).get("band", overall))
        gra = float(scores.get("grammatical_range_accuracy", {}).get("band", overall))
        pron = float(scores.get("pronunciation", {}).get("band", overall))
        report_json = json.dumps(report, ensure_ascii=False)

        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO evaluations (session_id, overall_band, fc_band, lr_band, gra_band, p_band, report_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(session_id) DO UPDATE SET
                    overall_band=excluded.overall_band,
                    fc_band=excluded.fc_band,
                    lr_band=excluded.lr_band,
                    gra_band=excluded.gra_band,
                    p_band=excluded.p_band,
                    report_json=excluded.report_json,
                    created_at=excluded.created_at
                """,
                (session_id, overall, fc, lr, gra, pron, report_json, now),
            )
            conn.execute(
                "UPDATE sessions SET status = 'completed', updated_at = ? WHERE id = ?",
                (now, session_id),
            )
        return {
            "session_id": session_id,
            "overall_band": overall,
            "fc_band": fc,
            "lr_band": lr,
            "gra_band": gra,
            "p_band": pron,
            "report": report,
            "created_at": now,
        }

    # --- Vocabulary Notebook ---
    def add_vocabulary(
        self,
        expression: str,
        meaning_zh: str = "",
        example: str = "",
        category: str = "General",
        source_session_id: str | None = None,
    ) -> dict[str, Any]:
        now = utc_now_iso()
        expr = expression.strip()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO vocabulary (expression, meaning_zh, example, category, source_session_id, mastered, created_at)
                VALUES (?, ?, ?, ?, ?, 0, ?)
                ON CONFLICT(expression) DO UPDATE SET
                    meaning_zh = CASE WHEN excluded.meaning_zh != '' THEN excluded.meaning_zh ELSE vocabulary.meaning_zh END,
                    example = CASE WHEN excluded.example != '' THEN excluded.example ELSE vocabulary.example END
                """,
                (expr, meaning_zh.strip(), example.strip(), category.strip() or "General", source_session_id, now),
            )
            row = conn.execute("SELECT * FROM vocabulary WHERE expression = ?", (expr,)).fetchone()
            d = dict(row)
            d["mastered"] = bool(d["mastered"])
            return d

    def list_vocabulary(self, only_unmastered: bool = False) -> list[dict[str, Any]]:
        query = "SELECT * FROM vocabulary"
        if only_unmastered:
            query += " WHERE mastered = 0"
        query += " ORDER BY mastered ASC, id DESC"
        with self.connect() as conn:
            rows = conn.execute(query).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["mastered"] = bool(d["mastered"])
                out.append(d)
            return out

    def toggle_vocabulary_mastered(self, vocab_id: int, mastered: bool) -> bool:
        with self.connect() as conn:
            cur = conn.execute(
                "UPDATE vocabulary SET mastered = ? WHERE id = ?",
                (1 if mastered else 0, vocab_id),
            )
            return cur.rowcount > 0

    def delete_vocabulary(self, vocab_id: int) -> bool:
        with self.connect() as conn:
            cur = conn.execute("DELETE FROM vocabulary WHERE id = ?", (vocab_id,))
            return cur.rowcount > 0

    # --- Analytics & Long-term Learning Memory ---
    def get_analytics(self) -> dict[str, Any]:
        with self.connect() as conn:
            total_sessions = conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]
            completed_sessions = conn.execute("SELECT COUNT(*) FROM evaluations").fetchone()[0]
            total_user_words = (
                conn.execute("SELECT COALESCE(SUM(word_count), 0) FROM messages WHERE role = 'user'").fetchone()[0]
            )
            vocab_total = conn.execute("SELECT COUNT(*) FROM vocabulary").fetchone()[0]
            vocab_mastered = conn.execute("SELECT COUNT(*) FROM vocabulary WHERE mastered = 1").fetchone()[0]

            eval_rows = conn.execute(
                """
                SELECT e.session_id, e.overall_band, e.fc_band, e.lr_band, e.gra_band, e.p_band,
                       e.created_at, s.topic_title, s.mode
                FROM evaluations e
                JOIN sessions s ON s.id = e.session_id
                ORDER BY e.created_at ASC
                LIMIT 30
                """
            ).fetchall()

            history = [dict(r) for r in eval_rows]
            averages = {
                "overall": round(sum(r["overall_band"] for r in history) / len(history), 2) if history else 0.0,
                "fc": round(sum(r["fc_band"] for r in history) / len(history), 2) if history else 0.0,
                "lr": round(sum(r["lr_band"] for r in history) / len(history), 2) if history else 0.0,
                "gra": round(sum(r["gra_band"] for r in history) / len(history), 2) if history else 0.0,
                "p": round(sum(r["p_band"] for r in history) / len(history), 2) if history else 0.0,
            }

            weakest_area = None
            if history:
                dims = {
                    "Fluency & Coherence": averages["fc"],
                    "Lexical Resource": averages["lr"],
                    "Grammatical Range & Accuracy": averages["gra"],
                    "Pronunciation & Delivery": averages["p"],
                }
                weakest_area = min(dims, key=dims.get)  # type: ignore[arg-type]

            return {
                "total_sessions": total_sessions,
                "completed_sessions": completed_sessions,
                "total_user_words": int(total_user_words),
                "vocab_total": vocab_total,
                "vocab_mastered": vocab_mastered,
                "averages": averages,
                "weakest_area": weakest_area,
                "history": history,
            }

    def get_recent_weakness_summary(self) -> str:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT report_json FROM evaluations ORDER BY created_at DESC LIMIT 3"
            ).fetchall()
        if not rows:
            return ""
        tips: list[str] = []
        for r in rows:
            try:
                rep = json.loads(r["report_json"])
                for item in rep.get("action_plan", [])[:2]:
                    if isinstance(item, str) and item not in tips:
                        tips.append(item)
            except Exception:
                continue
        if not tips:
            return ""
        return "Learner's recent focus areas from past sessions: " + "; ".join(tips[:4])
