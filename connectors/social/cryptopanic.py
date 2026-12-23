from __future__ import annotations

from typing import Any

import httpx

from core.interfaces import BaseSocialFeed


class CryptoPanicFeed(BaseSocialFeed):
    """Optional paid CryptoPanic adapter (disabled by default in 2026)."""

    feed_id = "cryptopanic"

    def __init__(self, api_token: str = "") -> None:
        self.api_token = api_token

    async def fetch_headlines(self, limit: int = 20) -> list[dict[str, Any]]:
        if not self.api_token:
            return []
        url = "https://cryptopanic.com/api/v1/posts/"
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(url, params={"auth_token": self.api_token, "kind": "news"})
            if resp.status_code != 200:
                return []
            data = resp.json()
        return [
            {
                "source": "cryptopanic",
                "title": p.get("title", ""),
                "link": p.get("url", ""),
                "published": p.get("published_at", ""),
            }
            for p in data.get("results", [])[:limit]
            if p.get("title")
        ]
