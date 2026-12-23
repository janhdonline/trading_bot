from __future__ import annotations

import asyncio
import xml.etree.ElementTree as ET
from typing import Any

import httpx

from core.interfaces import BaseSocialFeed


class RedditRSSFeed(BaseSocialFeed):
    """Optional best-effort Reddit RSS adapter with exponential backoff on 403/429."""

    feed_id = "reddit_rss"

    def __init__(self, subreddit: str = "CryptoCurrency", max_retries: int = 2) -> None:
        self.subreddit = subreddit
        self.max_retries = max_retries

    async def fetch_headlines(self, limit: int = 15) -> list[dict[str, Any]]:
        url = f"https://www.reddit.com/r/{self.subreddit}/.rss"
        headers = {"User-Agent": "ApexQuantLab/2.5"}
        async with httpx.AsyncClient(timeout=5.0, headers=headers) as client:
            for attempt in range(self.max_retries + 1):
                try:
                    resp = await client.get(url)
                    if resp.status_code in (403, 429):
                        if attempt < self.max_retries:
                            await asyncio.sleep(2 ** (attempt + 1))
                            continue
                        return []
                    if resp.status_code != 200:
                        return []
                    root = ET.fromstring(resp.text)
                    ns = {"atom": "http://www.w3.org/2005/Atom"}
                    items: list[dict[str, Any]] = []
                    for entry in root.findall("atom:entry", ns)[:limit]:
                        raw_title = entry.findtext("atom:title", default="", namespaces=ns) or ""
                        title = raw_title.strip()
                        if title:
                            items.append({"source": f"r/{self.subreddit}", "title": title})
                    return items
                except Exception:
                    return []
        return []
