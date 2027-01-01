from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from cryptography.fernet import Fernet, InvalidToken
from pydantic import BaseModel

from connectors.llm.universal_llm import derive_fernet_key, mask_secret


def mask_chat_id(chat_id: str) -> str:
    val = (chat_id or "").strip()
    if not val:
        return ""
    if len(val) <= 4:
        return "****"
    return f"****{val[-4:]}"


class IntegrationSettings(BaseModel):
    exchange_provider: str = "binance_spot_testnet"
    bybit_api_key: str = ""
    bybit_api_secret: str = ""
    binance_api_key: str = ""
    binance_api_secret: str = ""
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""


class IntegrationsStore:
    """Fernet-encrypted storage for Bybit Demo, Binance Spot, and Telegram credentials."""

    def __init__(
        self,
        config_path: str | Path = "shared_state/integrations_enc.json",
        master_key: str | None = None,
        state_store: Any = None,
    ) -> None:
        self.config_path = Path(config_path)
        self._master_key = master_key
        self.state_store = state_store
        self.settings: IntegrationSettings = self._load()

    def _fernet(self) -> Fernet:
        return Fernet(derive_fernet_key(self._master_key))

    def _load(self) -> IntegrationSettings:
        raw_text: str | None = None
        if self.config_path.exists():
            raw_text = self.config_path.read_text(encoding="utf-8")
        elif self.state_store is not None and hasattr(self.state_store, "get_system_state"):
            raw_text = self.state_store.get_system_state("integrations_enc")
            if raw_text:
                try:
                    self.config_path.parent.mkdir(parents=True, exist_ok=True)
                    self.config_path.write_text(raw_text, encoding="utf-8")
                except Exception:
                    pass
        if not raw_text:
            return IntegrationSettings()
        try:
            wrapper = json.loads(raw_text)
            raw = self._fernet().decrypt(wrapper["ciphertext"].encode("utf-8")).decode("utf-8")
            return IntegrationSettings(**json.loads(raw))
        except (InvalidToken, ValueError, KeyError):
            return IntegrationSettings()

    def save_and_reload(self, settings: IntegrationSettings) -> dict[str, Any]:
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        ciphertext = self._fernet().encrypt(settings.model_dump_json().encode("utf-8")).decode()
        wrapper_json = json.dumps({"v": 1, "ciphertext": ciphertext}, indent=2)
        self.config_path.write_text(wrapper_json, encoding="utf-8")
        if self.state_store is not None and hasattr(self.state_store, "set_system_state"):
            self.state_store.set_system_state("integrations_enc", wrapper_json)
        self.settings = self._load()
        return self.get_masked()

    def clear_section(self, target: str) -> dict[str, Any]:
        cur = self.settings.model_copy()
        if target in ("telegram", "all"):
            cur.telegram_bot_token = ""
            cur.telegram_chat_id = ""
        if target in ("demo_exchange", "all"):
            cur.bybit_api_key = ""
            cur.bybit_api_secret = ""
        if target in ("binance_live", "all"):
            cur.binance_api_key = ""
            cur.binance_api_secret = ""
        return self.save_and_reload(cur)

    def resolve_binance_credentials(self) -> tuple[str, str]:
        import os

        k = self.settings.binance_api_key or os.environ.get("BINANCE_API_KEY", "")
        s = self.settings.binance_api_secret or os.environ.get("BINANCE_API_SECRET", "")
        return k.strip(), s.strip()

    def get_masked(self) -> dict[str, Any]:
        bk, bs = self.resolve_binance_credentials()
        return {
            "exchange_provider": self.settings.exchange_provider,
            "bybit_api_key": mask_secret(self.settings.bybit_api_key),
            "bybit_api_secret": mask_secret(self.settings.bybit_api_secret),
            "has_bybit_keys": bool(self.settings.bybit_api_key),
            "binance_api_key": mask_secret(bk),
            "binance_api_secret": mask_secret(bs),
            "has_binance_keys": bool(bk and bs),
            "telegram_bot_token": mask_secret(self.settings.telegram_bot_token),
            "telegram_chat_id": mask_chat_id(self.settings.telegram_chat_id),
            "has_telegram": bool(
                self.settings.telegram_bot_token and self.settings.telegram_chat_id
            ),
        }
