from __future__ import annotations

from typing import Any

import httpx


class TelegramSync:
    """Outbound Co-Pilot alert & Approve/Reject notification sender."""

    def __init__(self, bot_token: str = "", chat_id: str = "") -> None:
        self.bot_token = bot_token
        self.chat_id = chat_id

    async def send_alert(self, text: str) -> dict[str, Any]:
        if not self.bot_token or not self.chat_id:
            return {"ok": False, "error": "Telegram bot_token or chat_id not configured"}
        url = f"https://api.telegram.org/bot{self.bot_token}/sendMessage"
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.post(
                url,
                json={"chat_id": self.chat_id, "text": text[:4000], "parse_mode": "HTML"},
            )
            if resp.status_code != 200:
                return {"ok": False, "error": f"HTTP {resp.status_code}"}
            return {"ok": True}
