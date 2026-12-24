from __future__ import annotations

import asyncio
import time
from typing import Any

from connectors.exchanges.binance_spot import BinanceSpotDemoExchange
from connectors.exchanges.bybit_demo import BybitDemoExchange
from connectors.integrations_store import IntegrationsStore
from connectors.social.crypto_rss import CryptoRSSFeed
from core.schemas import MarketSnapshot, OHLCVBar
from intelligence.knowledge_base import KnowledgeBase

SUPPORTED_PAIRS = ["BTC/USDT", "ETH/USDT", "SOL/USDT"]
_BASE_PRICES = {"BTC/USDT": 94500.0, "ETH/USDT": 3320.0, "SOL/USDT": 188.0}


def generate_demo_bars(
    symbol: str = "BTC/USDT",
    n: int = 80,
    interval_ms: int = 3600_000,
) -> list[OHLCVBar]:
    now_ms = int(time.time() * 1000)
    p = _BASE_PRICES.get(symbol, 100.0)
    step = p * 0.0012
    bars: list[OHLCVBar] = []
    for i in range(n):
        ts = now_ms - (n - i) * interval_ms
        delta = ((i % 5) - 2) * step + step * 0.45
        o = p
        c = max(0.01, p + delta)
        h = max(o, c) + step * 1.1
        lo = min(o, c) - step * 1.0
        bars.append(
            OHLCVBar(
                timestamp=ts,
                open=round(o, 2),
                high=round(h, 2),
                low=round(lo, 2),
                close=round(c, 2),
                volume=round(150.0 + i * 3.5, 2),
            )
        )
        p = c
    return bars


def classify_headline(title: str) -> str:
    low = title.lower()
    if any(k in low for k in ("rumor", "unconfirmed", "reportedly", "leak", "speculation")):
        return "RUMOR"
    if any(k in low for k in ("hack", "exploit", "crash", "sec sues", "outflow", "ban", "drop")):
        return "BEAR"
    if any(k in low for k in ("etf inflow", "approval", "rally", "surge", "record high", "bull")):
        return "BULL"
    return "NEUTRAL"


class LiveSyncWorker:
    """Polls demo exchanges (4h/1h/15m + L2 + CVD) + RSS and evaluates shadow outcomes."""

    def __init__(
        self,
        integrations: IntegrationsStore,
        kb: KnowledgeBase,
        poll_interval_sec: float = 60.0,
    ) -> None:
        self.integrations = integrations
        self.kb = kb
        self.poll_interval_sec = poll_interval_sec
        self.bars_by_symbol: dict[str, list[OHLCVBar]] = {
            sym: generate_demo_bars(sym, n=80, interval_ms=3600_000) for sym in SUPPORTED_PAIRS
        }
        self.bars_4h_by_symbol: dict[str, list[OHLCVBar]] = {
            sym: generate_demo_bars(sym, n=60, interval_ms=4 * 3600_000) for sym in SUPPORTED_PAIRS
        }
        self.bars_15m_by_symbol: dict[str, list[OHLCVBar]] = {
            sym: generate_demo_bars(sym, n=60, interval_ms=900_000) for sym in SUPPORTED_PAIRS
        }
        self.funding_by_symbol: dict[str, float] = {sym: 0.0001 for sym in SUPPORTED_PAIRS}
        self.imbalance_by_symbol: dict[str, float] = {sym: 0.18 for sym in SUPPORTED_PAIRS}
        self.cvd_by_symbol: dict[str, float] = {sym: 42.5 for sym in SUPPORTED_PAIRS}
        self.news: list[dict[str, str]] = [
            {
                "source": "coindesk",
                "title": "Bitcoin holds key support near range mid",
                "tag": "NEUTRAL",
                "link": "",
            },
            {
                "source": "decrypt",
                "title": "Spot ETF inflow rises steadily this week",
                "tag": "BULL",
                "link": "",
            },
        ]
        self.sync_source: str = "demo_offline_fallback"
        self.last_sync_ts: float = 0.0

    def build_snapshot(self, symbol: str) -> MarketSnapshot:
        bars_1h = self.bars_by_symbol[symbol]
        last = bars_1h[-1].close
        return MarketSnapshot(
            symbol=symbol,
            timeframe="1h",
            price=last,
            bid=round(last * 0.9999, 4),
            ask=round(last * 1.0001, 4),
            spread_pct=0.0002,
            funding_rate=self.funding_by_symbol.get(symbol, 0.0001),
            oi_delta_pct=0.035,
            orderbook_imbalance=self.imbalance_by_symbol.get(symbol, 0.0),
            cvd_delta=self.cvd_by_symbol.get(symbol, 0.0),
            bid_depth_usd=185000.0,
            ask_depth_usd=125000.0,
            ohlcv=bars_1h,
            ohlcv_4h=self.bars_4h_by_symbol.get(symbol, []),
            ohlcv_15m=self.bars_15m_by_symbol.get(symbol, []),
        )

    async def sync_once(self, symbol: str = "BTC/USDT") -> dict[str, Any]:
        s = self.integrations.settings
        bybit = BybitDemoExchange(api_key=s.bybit_api_key, api_secret=s.bybit_api_secret)
        fetched = False
        try:
            snap = await bybit.fetch_snapshot(symbol)
            if snap.ohlcv:
                self.bars_by_symbol[symbol] = snap.ohlcv
                if snap.ohlcv_4h:
                    self.bars_4h_by_symbol[symbol] = snap.ohlcv_4h
                if snap.ohlcv_15m:
                    self.bars_15m_by_symbol[symbol] = snap.ohlcv_15m
                self.funding_by_symbol[symbol] = snap.funding_rate
                self.imbalance_by_symbol[symbol] = snap.orderbook_imbalance
                self.cvd_by_symbol[symbol] = snap.cvd_delta
                self.sync_source = "bybit_demo"
                fetched = True
        except Exception:
            pass

        if not fetched:
            try:
                binance = BinanceSpotDemoExchange()
                snap = await binance.fetch_snapshot(symbol)
                if snap.ohlcv:
                    self.bars_by_symbol[symbol] = snap.ohlcv
                    if snap.ohlcv_4h:
                        self.bars_4h_by_symbol[symbol] = snap.ohlcv_4h
                    if snap.ohlcv_15m:
                        self.bars_15m_by_symbol[symbol] = snap.ohlcv_15m
                    self.imbalance_by_symbol[symbol] = snap.orderbook_imbalance
                    self.sync_source = "binance_demo"
                    fetched = True
            except Exception:
                pass

        if not fetched:
            self.sync_source = "demo_offline_fallback"

        try:
            rss = CryptoRSSFeed()
            items = await rss.fetch_headlines(limit=15)
            if items:
                self.news = [
                    {
                        "source": it["source"],
                        "title": it["title"],
                        "tag": classify_headline(it["title"]),
                        "link": it.get("link", ""),
                    }
                    for it in items
                ]
        except Exception:
            pass

        prices = {sym: bars[-1].close for sym, bars in self.bars_by_symbol.items() if bars}
        evaluated = self.kb.evaluate_pending_outcomes(prices)
        self.last_sync_ts = time.time()
        return {
            "source": self.sync_source,
            "symbol": symbol,
            "evaluated_outcomes": evaluated,
        }

    async def run_loop(self, active_symbol_fn: Any) -> None:
        while True:
            try:
                await self.sync_once(active_symbol_fn())
            except asyncio.CancelledError:
                raise
            except Exception:
                pass
            await asyncio.sleep(self.poll_interval_sec)
