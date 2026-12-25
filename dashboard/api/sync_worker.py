from __future__ import annotations

import asyncio
import time
from typing import Any

from connectors.exchanges.binance_spot import BinanceSpotDemoExchange
from connectors.exchanges.bybit_demo import BybitDemoExchange
from connectors.exchanges.public_feed import PublicMarketFeed
from connectors.integrations_store import IntegrationsStore
from connectors.social.crypto_rss import CryptoRSSFeed
from core.schemas import MarketSnapshot, OHLCVBar
from intelligence.knowledge_base import KnowledgeBase

SUPPORTED_PAIRS = ["BTC/USDT", "ETH/USDT", "SOL/USDT", "BNB/USDT", "XRP/USDT"]
_PAIR_PROFILES: dict[str, dict[str, float]] = {
    "BTC/USDT": {"base": 94500.0, "drift": 0.48, "imb": 0.22, "cvd": 54.0, "fund": 0.0001},
    "ETH/USDT": {"base": 3320.0, "drift": 0.35, "imb": 0.14, "cvd": 26.5, "fund": 0.00015},
    "SOL/USDT": {"base": 188.0, "drift": 0.62, "imb": 0.31, "cvd": 88.2, "fund": 0.00008},
    "BNB/USDT": {"base": 685.0, "drift": 0.06, "imb": 0.03, "cvd": -4.2, "fund": 0.0002},
    "XRP/USDT": {"base": 2.38, "drift": -0.22, "imb": -0.19, "cvd": -39.0, "fund": 0.0006},
}


def generate_demo_bars(
    symbol: str = "BTC/USDT",
    n: int = 80,
    interval_ms: int = 3600_000,
) -> list[OHLCVBar]:
    now_ms = int(time.time() * 1000)
    prof = _PAIR_PROFILES.get(symbol, {"base": 100.0, "drift": 0.3})
    p = prof["base"]
    drift = prof["drift"]
    step = p * 0.0012
    bars: list[OHLCVBar] = []
    for i in range(n):
        ts = now_ms - (n - i) * interval_ms
        wave = ((i % 5) - 2) * step * 0.9
        delta = wave + step * drift
        o = p
        c = max(0.01, p + delta)
        h = max(o, c) + step * 1.15
        lo = min(o, c) - step * 1.05
        bars.append(
            OHLCVBar(
                timestamp=ts,
                open=round(o, 4),
                high=round(h, 4),
                low=round(lo, 4),
                close=round(c, 4),
                volume=round(180.0 + (i % 7) * 35.0 + i * 2.5, 2),
            )
        )
        p = c
    return bars


def compute_overlay_series(bars: list[OHLCVBar]) -> dict[str, list[dict[str, float]]]:
    """Compute EMA20, EMA50, and cumulative VWAP series for Lightweight Charts v5."""
    if not bars:
        return {"ema20": [], "ema50": [], "vwap": []}

    ema20: list[dict[str, float]] = []
    ema50: list[dict[str, float]] = []
    vwap: list[dict[str, float]] = []

    k20 = 2.0 / 21.0
    k50 = 2.0 / 51.0
    e20 = bars[0].close
    e50 = bars[0].close
    cum_pv = 0.0
    cum_vol = 0.0

    for b in bars:
        t = int(b.timestamp // 1000)
        e20 = b.close * k20 + e20 * (1.0 - k20)
        e50 = b.close * k50 + e50 * (1.0 - k50)
        tp = (b.high + b.low + b.close) / 3.0
        cum_pv += tp * b.volume
        cum_vol += b.volume
        vw = cum_pv / cum_vol if cum_vol > 0 else b.close

        ema20.append({"time": t, "value": round(e20, 4)})
        ema50.append({"time": t, "value": round(e50, 4)})
        vwap.append({"time": t, "value": round(vw, 4)})

    return {"ema20": ema20, "ema50": ema50, "vwap": vwap}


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
    """Polls real public Binance/Bybit feeds (4h/1h/15m + L2 + CVD + funding) + RSS."""

    def __init__(
        self,
        integrations: IntegrationsStore,
        kb: KnowledgeBase,
        poll_interval_sec: float = 30.0,
        public_feed: PublicMarketFeed | None = None,
    ) -> None:
        self.integrations = integrations
        self.kb = kb
        self.poll_interval_sec = poll_interval_sec
        self.public_feed = public_feed or PublicMarketFeed()
        self.bars_by_symbol: dict[str, list[OHLCVBar]] = {
            sym: generate_demo_bars(sym, n=80, interval_ms=3600_000) for sym in SUPPORTED_PAIRS
        }
        self.bars_4h_by_symbol: dict[str, list[OHLCVBar]] = {
            sym: generate_demo_bars(sym, n=60, interval_ms=4 * 3600_000) for sym in SUPPORTED_PAIRS
        }
        self.bars_15m_by_symbol: dict[str, list[OHLCVBar]] = {
            sym: generate_demo_bars(sym, n=60, interval_ms=900_000) for sym in SUPPORTED_PAIRS
        }
        self.funding_by_symbol: dict[str, float] = {
            sym: _PAIR_PROFILES[sym]["fund"] for sym in SUPPORTED_PAIRS
        }
        self.oi_delta_by_symbol: dict[str, float] = {sym: 0.0 for sym in SUPPORTED_PAIRS}
        self.retail_long_by_symbol: dict[str, float] = {sym: 0.5 for sym in SUPPORTED_PAIRS}
        self.bybit_mark_by_symbol: dict[str, float] = {sym: 0.0 for sym in SUPPORTED_PAIRS}
        self.basis_pct_by_symbol: dict[str, float] = {sym: 0.0 for sym in SUPPORTED_PAIRS}
        self.imbalance_by_symbol: dict[str, float] = {
            sym: _PAIR_PROFILES[sym]["imb"] for sym in SUPPORTED_PAIRS
        }
        self.cvd_by_symbol: dict[str, float] = {
            sym: _PAIR_PROFILES[sym]["cvd"] for sym in SUPPORTED_PAIRS
        }
        self.orderbook_by_symbol: dict[str, dict[str, Any]] = {}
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
            {
                "source": "cointelegraph",
                "title": "Solana DEX volume surges on institutional momentum",
                "tag": "BULL",
                "link": "",
            },
        ]
        self.sync_source: str = "demo_offline_fallback"
        self.last_sync_ts: float = 0.0

    def get_bars(self, symbol: str, timeframe: str = "1h") -> list[OHLCVBar]:
        if timeframe == "4h":
            return self.bars_4h_by_symbol.get(symbol, self.bars_by_symbol[symbol])
        if timeframe == "15m":
            return self.bars_15m_by_symbol.get(symbol, self.bars_by_symbol[symbol])
        return self.bars_by_symbol[symbol]

    def get_24h_change_pct(self, symbol: str) -> float:
        bars = self.bars_by_symbol.get(symbol, [])
        if len(bars) < 25:
            return 0.0
        ref = bars[-25].close
        cur = bars[-1].close
        return round(((cur - ref) / ref) * 100.0, 2) if ref > 0 else 0.0

    def get_orderbook_levels(self, symbol: str) -> dict[str, Any]:
        if symbol in self.orderbook_by_symbol:
            return self.orderbook_by_symbol[symbol]
        bars = self.bars_by_symbol[symbol]
        mid = bars[-1].close
        imb = self.imbalance_by_symbol.get(symbol, 0.0)
        bid_mult = 1.0 + max(-0.5, imb)
        ask_mult = 1.0 - min(0.5, imb)
        step = mid * 0.0004
        bids = [
            {
                "price": round(mid - step * (i + 1), 4),
                "size_usd": round((48000 + i * 16500) * bid_mult, 0),
            }
            for i in range(5)
        ]
        asks = [
            {
                "price": round(mid + step * (i + 1), 4),
                "size_usd": round((46000 + i * 15500) * ask_mult, 0),
            }
            for i in range(5)
        ]
        bid_total = sum(b["size_usd"] for b in bids)
        ask_total = sum(a["size_usd"] for a in asks)
        return {
            "bids": bids,
            "asks": asks,
            "bid_total_usd": bid_total,
            "ask_total_usd": ask_total,
            "bid_pct": round((bid_total / (bid_total + ask_total)) * 100.0, 1)
            if (bid_total + ask_total) > 0
            else 50.0,
        }

    def apply_live_price(self, symbol: str, price: float) -> None:
        """Apply a sub-second live WebSocket tick to the latest candle of each timeframe."""
        if price <= 0:
            return
        for store in (self.bars_by_symbol, self.bars_4h_by_symbol, self.bars_15m_by_symbol):
            bars = store.get(symbol)
            if not bars:
                continue
            last = bars[-1]
            bars[-1] = OHLCVBar(
                timestamp=last.timestamp,
                open=last.open,
                high=max(last.high, price),
                low=min(last.low, price),
                close=price,
                volume=last.volume,
            )

    def current_prices(self) -> dict[str, float]:
        return {sym: bars[-1].close for sym, bars in self.bars_by_symbol.items() if bars}

    def get_btc_macro_bias(self) -> str:
        """Compute cross-asset BTC macro leader bias from 4h/1h moving averages."""
        bars = self.bars_4h_by_symbol.get("BTC/USDT") or self.bars_by_symbol.get("BTC/USDT") or []
        if len(bars) < 25:
            return "NEUTRAL"
        closes = [b.close for b in bars]
        cur = closes[-1]
        ma20 = sum(closes[-20:]) / 20.0
        ma50 = sum(closes[-min(50, len(closes)) :]) / min(50, len(closes))
        if cur > ma20 >= ma50:
            return "BULLISH"
        if cur < ma20 <= ma50:
            return "BEARISH"
        return "NEUTRAL"

    def build_snapshot(self, symbol: str) -> MarketSnapshot:
        bars_1h = self.bars_by_symbol[symbol]
        last = bars_1h[-1].close
        ob = self.get_orderbook_levels(symbol)
        btc_bias = self.get_btc_macro_bias()
        return MarketSnapshot(
            symbol=symbol,
            timeframe="1h",
            price=last,
            bid=round(last * 0.9999, 4),
            ask=round(last * 1.0001, 4),
            spread_pct=0.0002,
            funding_rate=self.funding_by_symbol.get(symbol, 0.0001),
            oi_delta_pct=self.oi_delta_by_symbol.get(symbol, 0.0),
            retail_long_ratio=self.retail_long_by_symbol.get(symbol, 0.5),
            bybit_mark_price=self.bybit_mark_by_symbol.get(symbol, 0.0),
            exchange_basis_pct=self.basis_pct_by_symbol.get(symbol, 0.0),
            btc_macro_bias=btc_bias,  # type: ignore[arg-type]
            orderbook_imbalance=self.imbalance_by_symbol.get(symbol, 0.0),
            cvd_delta=self.cvd_by_symbol.get(symbol, 0.0),
            bid_depth_usd=float(ob["bid_total_usd"]),
            ask_depth_usd=float(ob["ask_total_usd"]),
            ohlcv=bars_1h,
            ohlcv_4h=self.bars_4h_by_symbol.get(symbol, []),
            ohlcv_15m=self.bars_15m_by_symbol.get(symbol, []),
        )

    async def sync_once(self, symbol: str = "BTC/USDT") -> dict[str, Any]:
        fetched = False
        # 1. Primary: Real zero-key public Binance + Bybit data feed
        try:
            bundle = await self.public_feed.fetch_live_bundle(symbol)
            snap: MarketSnapshot = bundle["snapshot"]
            if snap.ohlcv:
                self.bars_by_symbol[symbol] = snap.ohlcv
                if snap.ohlcv_4h:
                    self.bars_4h_by_symbol[symbol] = snap.ohlcv_4h
                if snap.ohlcv_15m:
                    self.bars_15m_by_symbol[symbol] = snap.ohlcv_15m
                self.funding_by_symbol[symbol] = snap.funding_rate
                self.oi_delta_by_symbol[symbol] = snap.oi_delta_pct
                self.retail_long_by_symbol[symbol] = snap.retail_long_ratio
                self.bybit_mark_by_symbol[symbol] = snap.bybit_mark_price
                self.basis_pct_by_symbol[symbol] = snap.exchange_basis_pct
                self.imbalance_by_symbol[symbol] = snap.orderbook_imbalance
                self.cvd_by_symbol[symbol] = snap.cvd_delta
                self.orderbook_by_symbol[symbol] = bundle["orderbook_levels"]
                self.sync_source = bundle["source"]
                fetched = True
        except Exception:
            pass

        # 2. Secondary: Authenticated Bybit V5 Demo
        if not fetched:
            s = self.integrations.settings
            bybit = BybitDemoExchange(api_key=s.bybit_api_key, api_secret=s.bybit_api_secret)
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

        # 3. Tertiary: Binance Testnet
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

        evaluated = self.kb.evaluate_pending_outcomes(self.current_prices())
        self.last_sync_ts = time.time()
        return {
            "source": self.sync_source,
            "symbol": symbol,
            "evaluated_outcomes": evaluated,
        }

    async def sync_all_pairs(self) -> list[dict[str, Any]]:
        return list(await asyncio.gather(*[self.sync_once(sym) for sym in SUPPORTED_PAIRS]))

    async def run_loop(self, active_symbol_fn: Any, on_tick_cb: Any = None) -> None:
        while True:
            try:
                await self.sync_once(active_symbol_fn())
                if on_tick_cb is not None:
                    on_tick_cb(self.current_prices())
            except asyncio.CancelledError:
                raise
            except Exception:
                pass
            await asyncio.sleep(self.poll_interval_sec)
