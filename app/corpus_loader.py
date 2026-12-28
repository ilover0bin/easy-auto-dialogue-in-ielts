"""Open-source IELTS Speaking corpus loader, multi-format importer, and URL sync."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import httpx

from app.storage_paths import get_bundled_corpus_path


def _slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug[:48] or "custom-topic"


def normalize_imported_corpus(raw_obj: Any, source_label: str = "Imported Corpus") -> list[dict[str, Any]]:
    """Parse multiple open-source IELTS JSON formats into our unified topic schema.

    Supported formats:
    1. Native schema: {"topics": [{id, title, part1_questions, part2_cue_card, part3_questions, ...}]}
    2. Split-part schema: {"part_1": [...], "part_2": [...], "part_3": [...]}
    3. Flat list of Q&A items (e.g. Hugging Face qwertyuiopasdfg/IELTs-Speaking-answer):
       [{"topic": "...", "part": 1, "question": "...", "answer": "..."}, ...]
    """
    normalized: list[dict[str, Any]] = []

    if isinstance(raw_obj, dict) and isinstance(raw_obj.get("topics"), list):
        for idx, item in enumerate(raw_obj["topics"]):
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or item.get("topic") or f"Topic {idx + 1}").strip()
            cue = item.get("part2_cue_card") or {}
            if isinstance(cue, str):
                cue = {"prompt": cue, "bullets": ["What it is", "When/Where it happened", "Why it is meaningful"]}
            normalized.append(
                {
                    "id": str(item.get("id") or _slugify(title)),
                    "title": title,
                    "title_zh": str(item.get("title_zh") or title),
                    "category": str(item.get("category") or "Open Corpus"),
                    "difficulty": str(item.get("difficulty") or "Band 6.5–8.0"),
                    "part1_questions": [str(q).strip() for q in item.get("part1_questions", []) if str(q).strip()],
                    "part2_cue_card": {
                        "prompt": str(cue.get("prompt") or f"Describe an experience related to {title}."),
                        "bullets": [str(b).strip() for b in cue.get("bullets", []) if str(b).strip()]
                        or ["What it is", "How you experienced it", "And explain why it matters to you."],
                    },
                    "part3_questions": [str(q).strip() for q in item.get("part3_questions", []) if str(q).strip()],
                    "sample_expressions": [str(e).strip() for e in item.get("sample_expressions", []) if str(e).strip()],
                    "source": source_label,
                }
            )
        return normalized

    if isinstance(raw_obj, dict) and any(k in raw_obj for k in ("part_1", "part_2", "part_3", "part1", "part2", "part3")):
        by_topic: dict[str, dict[str, Any]] = {}

        def ensure(topic_name: str) -> dict[str, Any]:
            key = _slugify(topic_name)
            if key not in by_topic:
                by_topic[key] = {
                    "id": f"oss-{key}",
                    "title": topic_name,
                    "title_zh": topic_name,
                    "category": "Open Corpus",
                    "difficulty": "Band 6.5–8.0",
                    "part1_questions": [],
                    "part2_cue_card": {
                        "prompt": f"Describe a memorable experience related to {topic_name}.",
                        "bullets": ["What it is", "When it happened", "How you felt", "And explain why it matters."],
                    },
                    "part3_questions": [],
                    "sample_expressions": [],
                    "source": source_label,
                }
            return by_topic[key]

        for item in raw_obj.get("part_1") or raw_obj.get("part1") or []:
            if isinstance(item, dict):
                t = ensure(str(item.get("topic") or "General"))
                qs = item.get("questions") or ([item["question"]] if item.get("question") else [])
                t["part1_questions"].extend(str(q).strip() for q in qs if str(q).strip())

        for item in raw_obj.get("part_2") or raw_obj.get("part2") or []:
            if isinstance(item, dict):
                t = ensure(str(item.get("topic") or "Cue Card"))
                bullets = list(item.get("bullets") or [])
                if item.get("explain_prompt"):
                    bullets.append(str(item["explain_prompt"]))
                t["part2_cue_card"] = {
                    "prompt": str(item.get("cue_card") or item.get("prompt") or item.get("question") or t["part2_cue_card"]["prompt"]),
                    "bullets": [str(b).strip() for b in bullets if str(b).strip()] or t["part2_cue_card"]["bullets"],
                }

        for item in raw_obj.get("part_3") or raw_obj.get("part3") or []:
            if isinstance(item, dict):
                t = ensure(str(item.get("topic") or "Discussion"))
                qs = item.get("questions") or ([item["question"]] if item.get("question") else [])
                t["part3_questions"].extend(str(q).strip() for q in qs if str(q).strip())

        return list(by_topic.values())

    if isinstance(raw_obj, list):
        by_topic = {}
        for idx, row in enumerate(raw_obj):
            if not isinstance(row, dict):
                continue
            topic_name = str(row.get("topic") or row.get("category") or row.get("title") or f"Corpus Set {(idx // 5) + 1}").strip()
            key = _slugify(topic_name)
            if key not in by_topic:
                by_topic[key] = {
                    "id": f"oss-{key}",
                    "title": topic_name,
                    "title_zh": topic_name,
                    "category": str(row.get("category") or "Open Corpus"),
                    "difficulty": "Band 6.5–8.0",
                    "part1_questions": [],
                    "part2_cue_card": {
                        "prompt": f"Describe something notable about {topic_name}.",
                        "bullets": ["What it is", "When you encountered it", "And explain why it stands out."],
                    },
                    "part3_questions": [],
                    "sample_expressions": [],
                    "source": source_label,
                }
            entry = by_topic[key]
            q = str(row.get("question") or row.get("prompt") or row.get("instruction") or "").strip()
            part_raw = str(row.get("part") or "1").lower()
            if q:
                if "2" in part_raw:
                    entry["part2_cue_card"]["prompt"] = q
                elif "3" in part_raw:
                    entry["part3_questions"].append(q)
                else:
                    entry["part1_questions"].append(q)
        return [v for v in by_topic.values() if v["part1_questions"] or v["part3_questions"] or v["part2_cue_card"]["prompt"]]

    return []


class CorpusManager:
    """Manages the bundled open-source IELTS corpus and user-imported custom corpora."""

    def __init__(self, data_dir: Path):
        self.data_dir = data_dir
        self._bundled_cache: dict[str, Any] = {}
        self._topics: list[dict[str, Any]] = []
        self.reload()

    def rebind_data_dir(self, new_data_dir: Path) -> None:
        self.data_dir = new_data_dir
        self.reload()

    @property
    def custom_corpus_path(self) -> Path:
        return self.data_dir / "custom_corpus.json"

    def reload(self) -> None:
        bundled_path = get_bundled_corpus_path()
        bundled_topics: list[dict[str, Any]] = []
        if bundled_path.exists():
            raw = json.loads(bundled_path.read_text(encoding="utf-8"))
            self._bundled_cache = raw.get("metadata", {})
            for t in raw.get("topics", []):
                item = dict(t)
                item.setdefault("source", "Built-in Open IELTS Corpus")
                bundled_topics.append(item)

        custom_topics: list[dict[str, Any]] = []
        if self.custom_corpus_path.exists():
            try:
                custom_raw = json.loads(self.custom_corpus_path.read_text(encoding="utf-8"))
                if isinstance(custom_raw, dict) and isinstance(custom_raw.get("topics"), list):
                    custom_topics = custom_raw["topics"]
            except Exception:
                custom_topics = []

        merged: dict[str, dict[str, Any]] = {}
        for t in bundled_topics:
            merged[t["id"]] = t
        for t in custom_topics:
            if isinstance(t, dict) and t.get("id"):
                merged[t["id"]] = t
        self._topics = list(merged.values())

    def list_topics(self) -> list[dict[str, Any]]:
        return self._topics

    def get_topic(self, topic_id: str) -> dict[str, Any]:
        for t in self._topics:
            if t["id"] == topic_id:
                return t
        return self._topics[0] if self._topics else {
            "id": "default",
            "title": "Daily Life",
            "title_zh": "日常生活",
            "category": "General",
            "difficulty": "Band 6.5",
            "part1_questions": ["Tell me about your typical day."],
            "part2_cue_card": {"prompt": "Describe a memorable day.", "bullets": ["When it was", "What happened"]},
            "part3_questions": ["How have daily routines changed over the years?"],
            "sample_expressions": [],
        }

    def get_stats(self) -> dict[str, Any]:
        p1 = sum(len(t.get("part1_questions", [])) for t in self._topics)
        p2 = sum(1 for t in self._topics if t.get("part2_cue_card", {}).get("prompt"))
        p3 = sum(len(t.get("part3_questions", [])) for t in self._topics)
        categories = sorted({str(t.get("category", "General")) for t in self._topics})
        custom_count = sum(1 for t in self._topics if t.get("source") != "Built-in Open IELTS Corpus")
        return {
            "corpus_name": self._bundled_cache.get("name", "Open IELTS Speaking Corpus"),
            "corpus_version": self._bundled_cache.get("version", "2026.1"),
            "license": self._bundled_cache.get("license", "CC-BY-4.0"),
            "total_topics": len(self._topics),
            "custom_topics": custom_count,
            "part1_questions": p1,
            "part2_cue_cards": p2,
            "part3_questions": p3,
            "total_questions": p1 + p2 + p3,
            "categories": categories,
            "compatible_sources": self._bundled_cache.get("compatible_sources", []),
        }

    def import_json_text(self, raw_text: str, source_label: str = "User Imported Corpus") -> dict[str, Any]:
        text = raw_text.strip()
        if not text:
            raise ValueError("语料文件内容为空")
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            # Try JSONL (one JSON object per line)
            lines = [json.loads(line) for line in text.splitlines() if line.strip()]
            parsed = lines

        incoming = normalize_imported_corpus(parsed, source_label=source_label)
        if not incoming:
            raise ValueError("未能识别有效的雅思口语题库字段（支持标准 topics JSON、part_1/2/3 JSON 或 JSONL）")

        existing_custom: dict[str, dict[str, Any]] = {}
        if self.custom_corpus_path.exists():
            try:
                old = json.loads(self.custom_corpus_path.read_text(encoding="utf-8"))
                for t in old.get("topics", []):
                    if isinstance(t, dict) and t.get("id"):
                        existing_custom[t["id"]] = t
            except Exception:
                pass

        for t in incoming:
            # Ensure non-empty defaults
            if not t.get("part1_questions"):
                t["part1_questions"] = [f"What are your thoughts on {t['title']}?"]
            if not t.get("part3_questions"):
                t["part3_questions"] = [f"How might {t['title']} evolve in society over the next decade?"]
            existing_custom[t["id"]] = t

        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.custom_corpus_path.write_text(
            json.dumps({"topics": list(existing_custom.values())}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        self.reload()
        return {"imported_topics": len(incoming), "stats": self.get_stats()}

    async def sync_from_url(self, url: str) -> dict[str, Any]:
        clean_url = url.strip()
        if not (clean_url.startswith("http://") or clean_url.startswith("https://")):
            raise ValueError("请输入有效的 http:// 或 https:// 开源 JSON 语料链接")
        async with httpx.AsyncClient(timeout=25.0, follow_redirects=True) as client:
            resp = await client.get(clean_url)
        if resp.status_code >= 400:
            raise ValueError(f"下载开源语料失败: HTTP {resp.status_code}")
        return self.import_json_text(resp.text, source_label=f"URL: {clean_url[:60]}")
