"""Configuration management for the 24/7 IELTS Speaking Agent."""

from __future__ import annotations

from pathlib import Path
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.storage_paths import get_bundle_root, resolve_active_data_dir


BASE_DIR = get_bundle_root()


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Server
    host: str = Field(default="0.0.0.0", alias="HOST")
    port: int = Field(default=8765, alias="PORT")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")
    access_token: str = Field(default="", alias="ACCESS_TOKEN")

    # LLM
    llm_base_url: str = Field(default="https://api.openai.com/v1", alias="LLM_BASE_URL")
    llm_api_key: str = Field(default="", alias="LLM_API_KEY")
    llm_model: str = Field(default="gpt-4o-mini", alias="LLM_MODEL")
    llm_temperature: float = Field(default=0.7, alias="LLM_TEMPERATURE")
    llm_timeout_seconds: float = Field(default=45.0, alias="LLM_TIMEOUT_SECONDS")
    demo_mode: bool = Field(default=False, alias="DEMO_MODE")

    # STT
    stt_base_url: str = Field(default="", alias="STT_BASE_URL")
    stt_api_key: str = Field(default="", alias="STT_API_KEY")
    stt_model: str = Field(default="whisper-1", alias="STT_MODEL")

    # TTS
    tts_base_url: str = Field(default="", alias="TTS_BASE_URL")
    tts_api_key: str = Field(default="", alias="TTS_API_KEY")
    tts_model: str = Field(default="tts-1", alias="TTS_MODEL")
    tts_voice: str = Field(default="fable", alias="TTS_VOICE")

    # Desktop Companion
    desktop_hotkey: str = Field(default="Ctrl+Alt+Space", alias="DESKTOP_HOTKEY")

    # Quota guard
    daily_request_limit: int = Field(default=300, alias="DAILY_REQUEST_LIMIT")

    # Storage
    data_dir: str = Field(default="", alias="DATA_DIR")
    db_path: str = Field(default="", alias="DB_PATH")
    log_dir: str = Field(default="", alias="LOG_DIR")
    bootstrap_file: str = Field(default="", alias="BOOTSTRAP_FILE")

    def resolved_bootstrap_file(self) -> Path | None:
        if self.bootstrap_file.strip():
            return Path(self.bootstrap_file.strip())
        return None

    def resolved_data_dir(self) -> Path:
        if self.db_path.strip() and self.db_path.strip() != "data/ielts_agent.db":
            p = Path(self.db_path.strip())
            if not p.is_absolute():
                p = BASE_DIR / p
            p.parent.mkdir(parents=True, exist_ok=True)
            return p.parent
        return resolve_active_data_dir(
            env_data_dir=self.data_dir,
            bootstrap_file=self.resolved_bootstrap_file(),
        )

    def resolved_db_path(self) -> Path:
        if self.db_path.strip() and self.db_path.strip() != "data/ielts_agent.db":
            p = Path(self.db_path.strip())
            return p if p.is_absolute() else BASE_DIR / p
        return self.resolved_data_dir() / "ielts_agent.db"

    def resolved_log_dir(self) -> Path:
        if self.log_dir.strip():
            p = Path(self.log_dir.strip())
            return p if p.is_absolute() else BASE_DIR / p
        return self.resolved_data_dir() / "logs"

    @property
    def is_demo_mode(self) -> bool:
        if self.demo_mode:
            return True
        if "localhost" in self.llm_base_url or "127.0.0.1" in self.llm_base_url:
            return False
        return not bool(self.llm_api_key.strip())


def load_settings() -> Settings:
    return Settings()


# Popular provider presets for quick selection in the Web UI
PROVIDER_PRESETS = [
    {
        "id": "openai",
        "name": "OpenAI (Official)",
        "base_url": "https://api.openai.com/v1",
        "models": ["gpt-4o-mini", "gpt-4o", "gpt-4.1-mini"],
        "supports_audio": True,
    },
    {
        "id": "deepseek",
        "name": "DeepSeek (深度求索)",
        "base_url": "https://api.deepseek.com/v1",
        "models": ["deepseek-chat", "deepseek-reasoner"],
        "supports_audio": False,
    },
    {
        "id": "dashscope",
        "name": "阿里云百炼 / 通义千问",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "models": ["qwen-plus", "qwen-turbo", "qwen-max"],
        "supports_audio": False,
    },
    {
        "id": "siliconflow",
        "name": "SiliconFlow (硅基流动)",
        "base_url": "https://api.siliconflow.cn/v1",
        "models": ["Qwen/Qwen2.5-72B-Instruct", "deepseek-ai/DeepSeek-V3"],
        "supports_audio": False,
    },
    {
        "id": "openrouter",
        "name": "OpenRouter",
        "base_url": "https://openrouter.ai/api/v1",
        "models": ["openai/gpt-4o-mini", "anthropic/claude-3.5-sonnet", "google/gemini-2.0-flash-001"],
        "supports_audio": False,
    },
    {
        "id": "ollama",
        "name": "Local Ollama (本地模型)",
        "base_url": "http://localhost:11434/v1",
        "models": ["llama3.1:8b", "qwen2.5:14b", "gemma2:9b"],
        "supports_audio": False,
    },
]
