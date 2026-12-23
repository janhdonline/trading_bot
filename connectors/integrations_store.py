from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from cryptography.fernet import Fernet, InvalidToken
from pydantic import BaseModel

from connectors.llm.universal_llm import mask_secret


class IntegrationSettings(BaseModel):
    exchange_provider: str = "bybit_demo"
    bybit_api_key: str = ""
    bybit_api_secret: str = ""
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""


class IntegrationsStore:
    """Fernet-encrypted storage for Bybit Demo and Telegram credentials."""

    def __init__(
        self,
        config_path: str | Path = "shared_state/integrations_enc.json",
        master_key: str | None = None,
    ) -> None:
        self.config_path = Path(config_path)
        self._master_key = master_key or os.environ.get("SETTINGS_MASTER_KEY", "")
        self.settings: IntegrationSettings = self._load()

    def _fernet(self) -> Fernet:
        if not self._master_key:
            raise ValueError("SETTINGS_MASTER_KEY is not set")
        return Fernet(self._master_key.encode("utf-8"))

    def _load(self) -> IntegrationSettings:
        if not self.config_path.exists():
            return IntegrationSettings()
        try:
            wrapper = json.loads(self.config_path.read_text(encoding="utf-8"))
            raw = self._fernet().decrypt(wrapper["ciphertext"].encode("utf-8")).decode("utf-8")
            return IntegrationSettings(**json.loads(raw))
        except (InvalidToken, ValueError, KeyError):
            return IntegrationSettings()

    def save_and_reload(self, settings: IntegrationSettings) -> dict[str, Any]:
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        ciphertext = self._fernet().encrypt(settings.model_dump_json().encode("utf-8")).decode()
        self.config_path.write_text(
            json.dumps({"v": 1, "ciphertext": ciphertext}, indent=2),
            encoding="utf-8",
        )
        self.settings = self._load()
        return self.get_masked()

    def get_masked(self) -> dict[str, Any]:
        return {
            "exchange_provider": self.settings.exchange_provider,
            "bybit_api_key": mask_secret(self.settings.bybit_api_key),
            "bybit_api_secret": mask_secret(self.settings.bybit_api_secret),
            "has_bybit_keys": bool(self.settings.bybit_api_key),
            "telegram_bot_token": mask_secret(self.settings.telegram_bot_token),
            "telegram_chat_id": self.settings.telegram_chat_id,
            "has_telegram": bool(
                self.settings.telegram_bot_token and self.settings.telegram_chat_id
            ),
        }
