"""IELTS Speaking Topic Bank backed by the Open-Source Corpus Manager."""

from __future__ import annotations

import random
from pathlib import Path
from typing import Any

from app.corpus_loader import CorpusManager
from app.storage_paths import resolve_active_data_dir

_default_manager: CorpusManager | None = None


def get_corpus_manager(data_dir: Path | None = None) -> CorpusManager:
    global _default_manager
    if _default_manager is None:
        _default_manager = CorpusManager(data_dir or resolve_active_data_dir())
    elif data_dir is not None and _default_manager.data_dir != data_dir:
        _default_manager.rebind_data_dir(data_dir)
    return _default_manager


def list_topics(manager: CorpusManager | None = None) -> list[dict[str, Any]]:
    return (manager or get_corpus_manager()).list_topics()


def get_topic(topic_id: str, manager: CorpusManager | None = None) -> dict[str, Any]:
    return (manager or get_corpus_manager()).get_topic(topic_id)


def random_topic(manager: CorpusManager | None = None) -> dict[str, Any]:
    topics = list_topics(manager)
    candidates = [t for t in topics if t["id"] != "free-conversation"]
    return random.choice(candidates or topics)
