"""Universal OpenAI-compatible async client for LLM Chat, Whisper STT, and TTS."""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from typing import Any

import httpx

from app.config import Settings

logger = logging.getLogger("ielts_agent.llm")


@dataclass
class EffectiveRuntimeConfig:
    llm_base_url: str
    llm_api_key: str
    llm_model: str
    llm_temperature: float
    llm_timeout_seconds: float
    demo_mode: bool
    stt_base_url: str
    stt_api_key: str
    stt_model: str
    tts_base_url: str
    tts_api_key: str
    tts_model: str
    tts_voice: str
    daily_request_limit: int

    @property
    def is_demo(self) -> bool:
        if self.demo_mode:
            return True
        if "localhost" in self.llm_base_url or "127.0.0.1" in self.llm_base_url:
            return False
        return not bool(self.llm_api_key.strip())


def resolve_runtime_config(base: Settings, overrides: dict[str, str]) -> EffectiveRuntimeConfig:
    def get_str(key: str, default: str) -> str:
        val = overrides.get(key)
        return val if val is not None else default

    def get_bool(key: str, default: bool) -> bool:
        val = overrides.get(key)
        if val is None:
            return default
        return val.strip().lower() in ("1", "true", "yes", "on")

    def get_float(key: str, default: float) -> float:
        val = overrides.get(key)
        try:
            return float(val) if val is not None else default
        except ValueError:
            return default

    def get_int(key: str, default: int) -> int:
        val = overrides.get(key)
        try:
            return int(val) if val is not None else default
        except ValueError:
            return default

    llm_base_url = get_str("llm_base_url", base.llm_base_url).rstrip("/")
    llm_api_key = get_str("llm_api_key", base.llm_api_key)
    stt_base_url = (get_str("stt_base_url", base.stt_base_url) or llm_base_url).rstrip("/")
    stt_api_key = get_str("stt_api_key", base.stt_api_key) or llm_api_key
    tts_base_url = (get_str("tts_base_url", base.tts_base_url) or llm_base_url).rstrip("/")
    tts_api_key = get_str("tts_api_key", base.tts_api_key) or llm_api_key

    return EffectiveRuntimeConfig(
        llm_base_url=llm_base_url,
        llm_api_key=llm_api_key,
        llm_model=get_str("llm_model", base.llm_model),
        llm_temperature=get_float("llm_temperature", base.llm_temperature),
        llm_timeout_seconds=get_float("llm_timeout_seconds", base.llm_timeout_seconds),
        demo_mode=get_bool("demo_mode", base.demo_mode),
        stt_base_url=stt_base_url,
        stt_api_key=stt_api_key,
        stt_model=get_str("stt_model", base.stt_model),
        tts_base_url=tts_base_url,
        tts_api_key=tts_api_key,
        tts_model=get_str("tts_model", base.tts_model),
        tts_voice=get_str("tts_voice", base.tts_voice),
        daily_request_limit=get_int("daily_request_limit", base.daily_request_limit),
    )


class LLMClientError(RuntimeError):
    pass


class UniversalAIClient:
    """Async HTTP client supporting any OpenAI-compatible Chat, STT, and TTS API."""

    async def chat_completion(
        self,
        cfg: EffectiveRuntimeConfig,
        messages: list[dict[str, str]],
        *,
        temperature: float | None = None,
        max_tokens: int = 900,
        json_mode: bool = False,
        retries: int = 2,
    ) -> dict[str, Any]:
        url = f"{cfg.llm_base_url}/chat/completions"
        headers = {"Content-Type": "application/json"}
        if cfg.llm_api_key:
            headers["Authorization"] = f"Bearer {cfg.llm_api_key}"

        payload: dict[str, Any] = {
            "model": cfg.llm_model,
            "messages": messages,
            "temperature": cfg.llm_temperature if temperature is None else temperature,
            "max_tokens": max_tokens,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}

        last_err: Exception | None = None
        for attempt in range(retries + 1):
            t0 = time.perf_counter()
            try:
                async with httpx.AsyncClient(timeout=cfg.llm_timeout_seconds) as client:
                    resp = await client.post(url, headers=headers, json=payload)
                elapsed_ms = round((time.perf_counter() - t0) * 1000)

                if resp.status_code == 400 and json_mode:
                    # Some OpenAI-compatible providers don't support response_format
                    payload.pop("response_format", None)
                    json_mode = False
                    continue

                if resp.status_code in (429, 500, 502, 503, 504) and attempt < retries:
                    await asyncio.sleep(1.0 * (attempt + 1))
                    continue

                if resp.status_code >= 400:
                    detail = resp.text[:400]
                    raise LLMClientError(f"API HTTP {resp.status_code}: {detail}")

                data = resp.json()
                choices = data.get("choices") or []
                if not choices:
                    raise LLMClientError("API returned empty choices.")
                content = choices[0].get("message", {}).get("content", "")
                usage = data.get("usage") or {}
                total_tokens = int(usage.get("total_tokens", 0))
                return {
                    "content": content.strip(),
                    "total_tokens": total_tokens,
                    "latency_ms": elapsed_ms,
                }
            except (httpx.TimeoutException, httpx.NetworkError) as exc:
                last_err = exc
                logger.warning("LLM request attempt %d failed: %s", attempt + 1, exc)
                if attempt < retries:
                    await asyncio.sleep(1.0 * (attempt + 1))
            except LLMClientError:
                raise
            except Exception as exc:
                last_err = exc
                break

        raise LLMClientError(f"LLM API request failed after retries: {last_err}")

    async def test_connection(self, cfg: EffectiveRuntimeConfig) -> dict[str, Any]:
        if cfg.is_demo:
            return {
                "ok": True,
                "mode": "demo",
                "message": "当前处于离线 Demo 模式（未填写 API Key）。填入任意 OpenAI 兼容 API Key 后可测试真实连接。",
                "latency_ms": 0,
            }
        res = await self.chat_completion(
            cfg,
            [{"role": "user", "content": "Reply with exactly: OK"}],
            temperature=0.0,
            max_tokens=16,
            retries=1,
        )
        return {
            "ok": True,
            "mode": "live",
            "model": cfg.llm_model,
            "reply": res["content"][:80],
            "latency_ms": res["latency_ms"],
            "message": f"连接成功！模型 {cfg.llm_model} 响应正常（{res['latency_ms']} ms）。",
        }

    async def transcribe_audio(
        self,
        cfg: EffectiveRuntimeConfig,
        audio_bytes: bytes,
        filename: str = "speech.webm",
        content_type: str = "audio/webm",
    ) -> str:
        if not cfg.stt_api_key and "localhost" not in cfg.stt_base_url and "127.0.0.1" not in cfg.stt_base_url:
            raise LLMClientError("STT API Key 未配置，请使用浏览器免费语音识别或在设置中配置 Whisper API Key。")
        url = f"{cfg.stt_base_url}/audio/transcriptions"
        headers = {}
        if cfg.stt_api_key:
            headers["Authorization"] = f"Bearer {cfg.stt_api_key}"
        files = {"file": (filename, audio_bytes, content_type)}
        data = {"model": cfg.stt_model, "language": "en"}
        async with httpx.AsyncClient(timeout=cfg.llm_timeout_seconds) as client:
            resp = await client.post(url, headers=headers, files=files, data=data)
        if resp.status_code >= 400:
            raise LLMClientError(f"STT HTTP {resp.status_code}: {resp.text[:300]}")
        body = resp.json()
        return str(body.get("text", "")).strip()

    async def synthesize_speech(
        self,
        cfg: EffectiveRuntimeConfig,
        text: str,
        voice: str | None = None,
    ) -> bytes:
        if not cfg.tts_api_key and "localhost" not in cfg.tts_base_url and "127.0.0.1" not in cfg.tts_base_url:
            raise LLMClientError("TTS API Key 未配置，已自动降级为浏览器内置英式发音。")
        url = f"{cfg.tts_base_url}/audio/speech"
        headers = {"Content-Type": "application/json"}
        if cfg.tts_api_key:
            headers["Authorization"] = f"Bearer {cfg.tts_api_key}"
        payload = {
            "model": cfg.tts_model,
            "voice": voice or cfg.tts_voice,
            "input": text[:2000],
            "response_format": "mp3",
        }
        async with httpx.AsyncClient(timeout=cfg.llm_timeout_seconds) as client:
            resp = await client.post(url, headers=headers, json=payload)
        if resp.status_code >= 400:
            raise LLMClientError(f"TTS HTTP {resp.status_code}: {resp.text[:300]}")
        return resp.content
