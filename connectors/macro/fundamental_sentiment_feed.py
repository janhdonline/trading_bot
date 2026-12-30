from __future__ import annotations

import math
import os
import time
from datetime import datetime, timezone
from typing import Any

import httpx

DEFILLAMA_STABLES_URL = "https://stablecoins.llama.fi/stablecoincharts/all"
FNG_URL = "https://api.alternative.me/fng/?limit=1"

BLACK_SWAN_KEYWORDS: tuple[str, ...] = (
    "withdrawals halted",
    "exchange hack",
    "exploit drained",
    "insolvency",
    "usdt depeg",
    "usdc depeg",
    "binance halt",
    "sec emergency",
    "bridge hacked",
)


def _extract_usd_mcap(row: dict[str, Any]) -> float:
    circ = row.get("totalCirculatingUSD") or row.get("totalCirculating") or {}
    if isinstance(circ, dict):
        val = circ.get("peggedUSD", 0.0)
        try:
            f = float(val)
            return f if math.isfinite(f) and f > 0 else 0.0
        except (TypeError, ValueError):
            return 0.0
    return 0.0


def detect_black_swan(headlines: list[str] | None) -> tuple[bool, str | None]:
    for raw in headlines or []:
        text = str(raw or "").strip()
        lower = text.lower()
        for kw in BLACK_SWAN_KEYWORDS:
            if kw in lower:
                return True, f"Black Swan keyword '{kw}' in headline: {text[:120]}"
    return False, None


class FundamentalSentimentFeed:
    """Free DeFiLlama (strict 14-day RAM trim), Fear & Greed Index, and Black-Swan detector."""

    def __init__(
        self,
        ttl_sec: float = 900.0,
        timeout_sec: float = 6.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.ttl_sec = ttl_sec
        self.timeout_sec = timeout_sec
        self.transport = transport
        self._cached_http: dict[str, Any] | None = None
        self._cached_at_mono: float = 0.0

    async def _fetch_http_metrics(self) -> dict[str, Any]:
        mono_now = time.monotonic()
        if (
            self._cached_http is not None
            and (mono_now - self._cached_at_mono) < self.ttl_sec
        ):
            return dict(self._cached_http)

        stable_mcap = 0.0
        chg_7d = 0.0
        chg_14d = 0.0
        kept_days = 0
        fng_val = 50
        fng_lbl = "Neutral"
        live_ok = False

        if self.transport is None and os.environ.get("PYTEST_CURRENT_TEST"):
            return {
                "source": "offline_fallback",
                "trimmed_days_kept": 0,
                "stablecoin_mcap_usd": 0.0,
                "stablecoin_7d_change_pct": 0.0,
                "stablecoin_14d_change_pct": 0.0,
                "liquidity_regime": "FLAT",
                "fear_greed_value": 50,
                "fear_greed_label": "Neutral (Cached/Fallback)",
                "fng_is_fallback": True,
            }

        async with httpx.AsyncClient(
            timeout=self.timeout_sec, transport=self.transport
        ) as client:
            try:
                r_llama = await client.get(
                    DEFILLAMA_STABLES_URL,
                    headers={"User-Agent": "ApexQuantLab/9.0"},
                )
                if r_llama.status_code == 200:
                    raw_rows = r_llama.json()
                    if isinstance(raw_rows, list) and raw_rows:
                        # Mandatory RAM Guard: slice immediately to last 14 days
                        trimmed = [x for x in raw_rows[-14:] if isinstance(x, dict)]
                        del raw_rows
                        mcaps = [m for m in (_extract_usd_mcap(x) for x in trimmed) if m > 0]
                        kept_days = len(mcaps)
                        if mcaps:
                            live_ok = True
                            stable_mcap = round(mcaps[-1], 2)
                            idx_7d = max(0, len(mcaps) - 8)
                            base_7d = mcaps[idx_7d]
                            base_14d = mcaps[0]
                            if base_7d > 0 and math.isfinite(base_7d):
                                chg_7d = round(((stable_mcap - base_7d) / base_7d) * 100.0, 3)
                            if base_14d > 0 and math.isfinite(base_14d):
                                chg_14d = round(
                                    ((stable_mcap - base_14d) / base_14d) * 100.0, 3
                                )
            except Exception:
                pass

            fng_live = False
            try:
                r_fng = await client.get(
                    FNG_URL,
                    headers={"User-Agent": "ApexQuantLab/9.0"},
                )
                if r_fng.status_code == 200:
                    data_list = (r_fng.json() or {}).get("data") or []
                    if data_list and isinstance(data_list[0], dict):
                        live_ok = True
                        fng_live = True
                        v = int(float(data_list[0].get("value", 50)))
                        fng_val = max(0, min(100, v))
                        fng_lbl = str(data_list[0].get("value_classification") or "Neutral")
            except Exception:
                pass

        if not fng_live:
            fng_lbl = "Neutral (Cached/Fallback)"

        res = {
            "source": "defillama_fng" if live_ok else "offline_fallback",
            "trimmed_days_kept": kept_days,
            "stablecoin_mcap_usd": stable_mcap,
            "stablecoin_7d_change_pct": chg_7d if math.isfinite(chg_7d) else 0.0,
            "stablecoin_14d_change_pct": chg_14d if math.isfinite(chg_14d) else 0.0,
            "fear_greed_value": fng_val,
            "fear_greed_label": fng_lbl,
            "fng_is_fallback": not fng_live,
        }
        if live_ok:
            self._cached_http = res
            self._cached_at_mono = mono_now
        elif self._cached_http is not None:
            cached = dict(self._cached_http)
            cached["fng_is_fallback"] = True
            if "(Cached/Fallback)" not in str(cached.get("fear_greed_label", "")):
                lbl = str(cached.get("fear_greed_label", "Neutral"))
                cached["fear_greed_label"] = f"{lbl} (Cached/Fallback)"
            return cached
        return res

    async def fetch(
        self,
        headlines: list[str] | None = None,
        now_utc: datetime | None = None,
    ) -> dict[str, Any]:
        now = now_utc or datetime.now(timezone.utc)
        metrics = await self._fetch_http_metrics()
        swan_active, swan_reason = detect_black_swan(headlines)
        liquidity_regime = (
            "EXPANDING"
            if metrics["stablecoin_7d_change_pct"] >= 0.25
            else ("CONTRACTING" if metrics["stablecoin_7d_change_pct"] <= -0.25 else "FLAT")
        )
        return {
            **metrics,
            "liquidity_regime": liquidity_regime,
            "black_swan_active": swan_active,
            "black_swan_reason": swan_reason,
            "updated_at": now.isoformat(),
        }
