from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any

import httpx
from cryptography.fernet import Fernet, InvalidToken
from pydantic import BaseModel, Field

from core.interfaces import BaseLLM

PROVIDER_PRESETS: dict[str, str] = {
    "google_gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
    "openrouter": "https://openrouter.ai/api/v1",
    "openai": "https://api.openai.com/v1",
    "deepseek": "https://api.deepseek.com/v1",
    "groq": "https://api.groq.com/openai/v1",
    "custom": "",
}


def derive_fernet_key(master_key: str | None = None) -> bytes:
    """Resolve a 32-byte urlsafe-base64 Fernet key from SETTINGS_MASTER_KEY/FERNET_KEY or PBKDF2."""
    raw_key = (
        master_key
        or os.environ.get("SETTINGS_MASTER_KEY", "")
        or os.environ.get("FERNET_KEY", "")
    ).strip()
    if raw_key:
        raw_bytes = raw_key.encode("utf-8")
        try:
            Fernet(raw_bytes)
            return raw_bytes
        except Exception:
            dk = hashlib.pbkdf2_hmac(
                "sha256", raw_bytes, b"apex-quant-fernet-v8", 100_000, dklen=32
            )
            return base64.urlsafe_b64encode(dk)
    seed = os.environ.get("DASHBOARD_PASSWORD", "") or "apex-quant-default-seed"
    dk = hashlib.pbkdf2_hmac(
        "sha256", seed.encode("utf-8"), b"apex-quant-fernet-v8", 100_000, dklen=32
    )
    return base64.urlsafe_b64encode(dk)


class LLMSettings(BaseModel):
    provider: str = "google_gemini"
    base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai"
    api_key: str = ""
    tier1_model: str = "gemini-4-hydrogen"
    bull_model: str = "gemini-4-hydrogen"
    bear_model: str = "gemini-helium"
    judge_model: str = "gemini-4-hydrogen"
    extra_headers: dict[str, str] = Field(default_factory=dict)


def mask_secret(secret: str) -> str:
    if not secret:
        return ""
    if len(secret) <= 6:
        return "••••"
    prefix = secret[:3] if "-" in secret[:5] else ""
    return f"{prefix}••••{secret[-4:]}"


class LLMHoldError(RuntimeError):
    """Raised when LLM is unconfigured or offline (SAFE_HOLD)."""

    def __init__(self, status: str, message: str) -> None:
        super().__init__(message)
        self.status = status


class UniversalLLMClient(BaseLLM):
    def __init__(
        self,
        config_path: str | Path = "shared_state/llm_config_enc.json",
        master_key: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        state_store: Any = None,
    ) -> None:
        self.config_path = Path(config_path)
        self._master_key = master_key
        self.transport = transport
        self.state_store = state_store
        self.status: str = "UNCONFIGURED_SAFE_HOLD"
        self.settings: LLMSettings = self._load_settings()

    def _fernet(self) -> Fernet:
        return Fernet(derive_fernet_key(self._master_key))

    def _load_settings(self) -> LLMSettings:
        raw_text: str | None = None
        if self.config_path.exists():
            raw_text = self.config_path.read_text(encoding="utf-8")
        elif self.state_store is not None and hasattr(self.state_store, "get_system_state"):
            raw_text = self.state_store.get_system_state("llm_config_enc")
            if raw_text:
                try:
                    self.config_path.parent.mkdir(parents=True, exist_ok=True)
                    self.config_path.write_text(raw_text, encoding="utf-8")
                except Exception:
                    pass
        if not raw_text:
            env_gemini = os.environ.get("GEMINI_API_KEY", "").strip()
            if env_gemini:
                self.status = "ACTIVE"
                return LLMSettings(api_key=env_gemini)
            self.status = "UNCONFIGURED_SAFE_HOLD"
            return LLMSettings()
        try:
            wrapper = json.loads(raw_text)
            token = wrapper.get("ciphertext", "")
            raw = self._fernet().decrypt(token.encode("utf-8")).decode("utf-8")
            settings = LLMSettings(**json.loads(raw))
            self.status = "ACTIVE" if settings.api_key else "UNCONFIGURED_SAFE_HOLD"
            return settings
        except (InvalidToken, ValueError, KeyError):
            self.status = "UNCONFIGURED_SAFE_HOLD"
            return LLMSettings()

    def save_and_reload(self, settings: LLMSettings) -> dict[str, Any]:
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        payload = settings.model_dump_json().encode("utf-8")
        ciphertext = self._fernet().encrypt(payload).decode("utf-8")
        wrapper_json = json.dumps({"v": 1, "ciphertext": ciphertext}, indent=2)
        self.config_path.write_text(wrapper_json, encoding="utf-8")
        if self.state_store is not None and hasattr(self.state_store, "set_system_state"):
            self.state_store.set_system_state("llm_config_enc", wrapper_json)
        self.settings = self._load_settings()
        return self.get_masked_settings()

    def get_masked_settings(self) -> dict[str, Any]:
        data = self.settings.model_dump()
        data["api_key"] = mask_secret(self.settings.api_key)
        data["has_api_key"] = bool(self.settings.api_key)
        data["status"] = self.status
        return data

    def _model_for(self, tier: str, role: str) -> str:
        if tier == "tier1":
            return self.settings.tier1_model
        if role == "bull":
            return self.settings.bull_model
        if role == "bear":
            return self.settings.bear_model
        return self.settings.judge_model

    async def test_connection(self) -> dict[str, Any]:
        if not self.settings.api_key or not self.settings.base_url:
            self.status = "UNCONFIGURED_SAFE_HOLD"
            return {"ok": False, "status": self.status, "error": "API key or Base URL missing"}
        start = time.perf_counter()
        headers = {
            "Authorization": f"Bearer {self.settings.api_key}",
            "User-Agent": "ApexQuantLab/2.5",
        }
        try:
            async with httpx.AsyncClient(
                base_url=self.settings.base_url.rstrip("/"),
                timeout=8.0,
                headers=headers,
                transport=self.transport,
            ) as client:
                resp = await client.get("/models")
                latency_ms = round((time.perf_counter() - start) * 1000.0, 2)
                if resp.status_code == 200:
                    self.status = "ACTIVE"
                    return {"ok": True, "status": "ACTIVE", "latency_ms": latency_ms}
                self.status = "OFFLINE_SAFE_HOLD"
                return {
                    "ok": False,
                    "status": self.status,
                    "latency_ms": latency_ms,
                    "error": f"Provider returned HTTP {resp.status_code}",
                }
        except Exception as exc:
            self.status = "OFFLINE_SAFE_HOLD"
            return {
                "ok": False,
                "status": self.status,
                "error": f"Connection failed: {type(exc).__name__}",
            }

    async def fetch_models(self) -> list[str]:
        if not self.settings.api_key or not self.settings.base_url:
            return []
        headers = {
            "Authorization": f"Bearer {self.settings.api_key}",
            "User-Agent": "ApexQuantLab/2.5",
        }
        try:
            async with httpx.AsyncClient(
                base_url=self.settings.base_url.rstrip("/"),
                timeout=8.0,
                headers=headers,
                transport=self.transport,
            ) as client:
                resp = await client.get("/models")
                if resp.status_code != 200:
                    return []
                items = resp.json().get("data", [])
                return [m["id"] for m in items if isinstance(m, dict) and "id" in m][:100]
        except Exception:
            return []

    async def complete_json(
        self,
        system_prompt: str,
        user_prompt: str,
        tier: str = "tier2",
        role: str = "judge",
    ) -> dict[str, Any]:
        if not self.settings.api_key or not self.settings.base_url:
            self.status = "UNCONFIGURED_SAFE_HOLD"
            raise LLMHoldError(self.status, "LLM API key not configured")

        model = self._model_for(tier, role)
        headers = {
            "Authorization": f"Bearer {self.settings.api_key}",
            "User-Agent": "ApexQuantLab/2.5",
            **self.settings.extra_headers,
        }
        body = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0.2,
            "response_format": {"type": "json_object"},
        }

        last_err = ""
        async with httpx.AsyncClient(
            base_url=self.settings.base_url.rstrip("/"),
            timeout=20.0,
            headers=headers,
            transport=self.transport,
        ) as client:
            for attempt in range(3):
                try:
                    resp = await client.post("/chat/completions", json=body)
                    if resp.status_code == 200:
                        self.status = "ACTIVE"
                        content = resp.json()["choices"][0]["message"]["content"]
                        return json.loads(content)
                    last_err = f"HTTP {resp.status_code}"
                    if resp.status_code in (429, 500, 502, 503, 504) and attempt < 2:
                        await asyncio.sleep(0.2 * (2**attempt))
                        continue
                    break
                except Exception as exc:
                    last_err = f"{type(exc).__name__}: {exc}"
                    if attempt < 2:
                        await asyncio.sleep(0.2 * (2**attempt))
                        continue
                    break

        self.status = "OFFLINE_SAFE_HOLD"
        raise LLMHoldError(self.status, f"LLM request failed after retries: {last_err}")
