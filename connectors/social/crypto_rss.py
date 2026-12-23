from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import Any

import httpx

from core.interfaces import BaseSocialFeed

DEFAULT_RSS_FEEDS = {
    "coindesk": "https://www.coindesk.com/arc/outboundfeeds/rss/",
    "cointelegraph": "https://cointelegraph.com/rss",
    "decrypt": "https://decrypt.co/feed",
}


class CryptoRSSFeed(BaseSocialFeed):
    feed_id = "crypto_rss"

    def __init__(self, feeds: dict[str, str] | None = None) -> None:
        self.feeds = feeds or DEFAULT_RSS_FEEDS

    @staticmethod
    def parse_rss_xml(xml_text: str, source: str) -> list[dict[str, Any]]:
        root = ET.fromstring(xml_text)
        items: list[dict[str, Any]] = []
        for item in root.findall(".//item"):
            title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            pub_date = (item.findtext("pubDate") or "").strip()
            if title:
                items.append(
                    {
                        "source": source,
                        "title": title,
                        "link": link,
                        "published": pub_date,
                    }
                )
        return items

    async def fetch_headlines(self, limit: int = 20) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        headers = {"User-Agent": "ApexQuantLab/2.5"}
        async with httpx.AsyncClient(timeout=5.0, headers=headers, follow_redirects=True) as client:
            for source, url in self.feeds.items():
                try:
                    resp = await client.get(url)
                    if resp.status_code == 200:
                        results.extend(self.parse_rss_xml(resp.text, source))
                except Exception:
                    continue
        return results[:limit]
