from __future__ import annotations

import asyncio
import math
import os
import time
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote

import httpx

TICKER_MAP: dict[str, tuple[str, ...]] = {
    "DXY": ("DX-Y.NYB", "UUP"),
    "US10Y": ("^TNX",),
    "SPX": ("^GSPC",),
    "NDX": ("^IXIC",),
}

HOSTS: tuple[tuple[str, str], ...] = (
    ("yahoo_query1", "https://query1.finance.yahoo.com"),
    ("yahoo_query2", "https://query2.finance.yahoo.com"),
)


def is_tradfi_weekend(now_utc: datetime | None = None) -> bool:
    """Return True when TradFi cash/index markets are closed for the weekend."""
    dt = now_utc or datetime.now(timezone.utc)
    wd = dt.weekday()  # Mon=0 .. Sun=6
    if wd in (5, 6):
        return True
    if wd == 4 and dt.hour >= 22:
        return True
    if wd == 0 and dt.hour < 1:
        return True
    return False


class IntermarketFeed:
    """Free Yahoo Finance query1/query2 feed for DXY, US10Y, SPX, and NDX (15m TTL)."""

    def __init__(
        self,
        ttl_sec: float = 900.0,
        timeout_sec: float = 5.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.ttl_sec = ttl_sec
        self.timeout_sec = timeout_sec
        self.transport = transport
        self._cache: dict[str, Any] | None = None
        self._cached_at_mono: float = 0.0

    async def _fetch_single(
        self,
        client: httpx.AsyncClient,
        host_url: str,
        ticker: str,
    ) -> dict[str, float] | None:
        enc = quote(ticker, safe="")
        url = f"{host_url}/v8/finance/chart/{enc}?interval=1h&range=5d"
        try:
            resp = await client.get(url, headers={"User-Agent": "ApexQuantLab/9.0"})
            if resp.status_code != 200:
                return None
            data = resp.json()
            res_list = (data.get("chart") or {}).get("result") or []
            if not res_list:
                return None
            item = res_list[0] or {}
            meta = item.get("meta") or {}
            quotes = ((item.get("indicators") or {}).get("quote") or [{}])[0]
            closes = [
                float(x)
                for x in (quotes.get("close") or [])
                if x is not None and math.isfinite(float(x)) and float(x) > 0
            ]
            last = float(meta.get("regularMarketPrice") or (closes[-1] if closes else 0.0))
            prev = float(
                meta.get("chartPreviousClose")
                or meta.get("previousClose")
                or (closes[0] if closes else 0.0)
            )
            if last <= 0 or not math.isfinite(last):
                return None
            chg_pct = (
                round(((last - prev) / prev) * 100.0, 3)
                if prev > 0 and math.isfinite(prev)
                else 0.0
            )
            return {"price": round(last, 4), "change_24h_pct": chg_pct}
        except Exception:
            return None

    @staticmethod
    def _classify_stance(assets: dict[str, dict[str, float]]) -> str:
        dxy_chg = float(assets.get("DXY", {}).get("change_24h_pct", 0.0))
        us10y_chg = float(assets.get("US10Y", {}).get("change_24h_pct", 0.0))
        spx_chg = float(assets.get("SPX", {}).get("change_24h_pct", 0.0))
        ndx_chg = float(assets.get("NDX", {}).get("change_24h_pct", 0.0))

        if dxy_chg >= 0.30 or us10y_chg >= 1.50 or spx_chg <= -0.75 or ndx_chg <= -1.00:
            return "RISK_OFF"
        if dxy_chg <= -0.15 and (spx_chg >= 0.20 or ndx_chg >= 0.25):
            return "RISK_ON"
        return "NEUTRAL"

    async def fetch(self, now_utc: datetime | None = None) -> dict[str, Any]:
        now = now_utc or datetime.now(timezone.utc)
        weekend_closed = is_tradfi_weekend(now)
        mono_now = time.monotonic()

        if self._cache is not None and (mono_now - self._cached_at_mono) < self.ttl_sec:
            out = dict(self._cache)
            out["is_weekend_closed"] = weekend_closed
            out["stale"] = False
            return out

        assets: dict[str, dict[str, float]] = {}
        active_source = "offline_fallback"

        if self.transport is not None or not os.environ.get("PYTEST_CURRENT_TEST"):
            async with httpx.AsyncClient(
                timeout=self.timeout_sec, transport=self.transport
            ) as client:
                for src_name, host_url in HOSTS:
                    trial: dict[str, dict[str, float]] = {}

                    async def _resolve_key(k: str, candidates: tuple[str, ...]) -> None:
                        for cand in candidates:
                            got = await self._fetch_single(client, host_url, cand)
                            if got is not None:
                                trial[k] = got
                                return

                    await asyncio.gather(
                        *[_resolve_key(k, cands) for k, cands in TICKER_MAP.items()]
                    )
                    if len(trial) >= 2:
                        assets = trial
                        active_source = src_name
                        break

        if not assets and self._cache is not None:
            out = dict(self._cache)
            age_sec = mono_now - self._cached_at_mono
            out["is_weekend_closed"] = weekend_closed
            out["stale"] = False if weekend_closed else (age_sec > self.ttl_sec * 4)
            return out

        for k in TICKER_MAP:
            assets.setdefault(k, {"price": 0.0, "change_24h_pct": 0.0})

        stance = self._classify_stance(assets) if active_source != "offline_fallback" else "NEUTRAL"
        payload: dict[str, Any] = {
            "source": active_source,
            "assets": assets,
            "macro_stance": stance,
            "is_weekend_closed": weekend_closed,
            "stale": False,
            "updated_at": now.isoformat(),
        }
        if active_source != "offline_fallback":
            self._cache = payload
            self._cached_at_mono = mono_now
        return payload
