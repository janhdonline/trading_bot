from __future__ import annotations

import asyncio
import time
from typing import Any

from connectors.exchanges.binance_spot import BinanceSpotDemoExchange
from connectors.exchanges.bybit_demo import BybitDemoExchange
from connectors.exchanges.public_feed import PublicMarketFeed
from connectors.integrations_store import IntegrationsStore
from connectors.social.crypto_rss import CryptoRSSFeed
from core.indicators import (
    compute_chart_indicators,
    compute_return_correlation,
    compute_sparkline,
    validate_ohlcv_bars,
)
from core.schemas import MarketSnapshot, OHLCVBar
from intelligence.knowledge_base import KnowledgeBase

SUPPORTED_PAIRS = ["BTC/USDT", "ETH/USDT", "SOL/USDT", "BNB/USDT", "XRP/USDT"]
EXTENDED_PAIRS = ["AVAX/USDT", "LINK/USDT", "SUI/USDT", "DOGE/USDT", "ADA/USDT"]
ALL_SUPPORTED_PAIRS = SUPPORTED_PAIRS + EXTENDED_PAIRS
TIMEFRAME_MS: dict[str, int] = {
    "5m": 300_000,
    "15m": 900_000,
    "1h": 3_600_000,
    "4h": 14_400_000,
    "1d": 86_400_000,
}
_PAIR_PROFILES: dict[str, dict[str, float]] = {
    "BTC/USDT": {"base": 94500.0, "drift": 0.48, "imb": 0.22, "cvd": 54.0, "fund": 0.0001},
    "ETH/USDT": {"base": 3320.0, "drift": 0.35, "imb": 0.14, "cvd": 26.5, "fund": 0.00015},
    "SOL/USDT": {"base": 188.0, "drift": 0.62, "imb": 0.31, "cvd": 88.2, "fund": 0.00008},
    "BNB/USDT": {"base": 685.0, "drift": 0.06, "imb": 0.03, "cvd": -4.2, "fund": 0.0002},
    "XRP/USDT": {"base": 2.38, "drift": -0.22, "imb": -0.19, "cvd": -39.0, "fund": 0.0006},
    "AVAX/USDT": {"base": 34.5, "drift": 0.25, "imb": 0.12, "cvd": 15.0, "fund": 0.0001},
    "LINK/USDT": {"base": 21.4, "drift": 0.30, "imb": 0.18, "cvd": 22.0, "fund": 0.0001},
    "SUI/USDT": {"base": 3.85, "drift": 0.40, "imb": 0.20, "cvd": 30.0, "fund": 0.0001},
    "DOGE/USDT": {"base": 0.32, "drift": 0.15, "imb": 0.08, "cvd": 11.0, "fund": 0.00015},
    "ADA/USDT": {"base": 0.88, "drift": 0.10, "imb": 0.05, "cvd": 8.0, "fund": 0.0001},
}


def generate_demo_bars(
    symbol: str = "BTC/USDT",
    n: int = 80,
    interval_ms: int = 3600_000,
) -> list[OHLCVBar]:
    now_ms = int(time.time() * 1000)
    aligned_now = (now_ms // interval_ms) * interval_ms
    prof = _PAIR_PROFILES.get(symbol, {"base": 100.0, "drift": 0.3})
    p = prof["base"]
    drift = prof["drift"]
    step = p * 0.0012
    phase = ALL_SUPPORTED_PAIRS.index(symbol) if symbol in ALL_SUPPORTED_PAIRS else 0
    bars: list[OHLCVBar] = []
    for i in range(n):
        ts = aligned_now - (n - 1 - i) * interval_ms
        wave = (((i + phase) % 5) - 2) * step * 0.9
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


def compute_overlay_series(bars: list[OHLCVBar]) -> dict[str, Any]:
    """Compute TradingView-parity EMA20/50/200, BB, UTC Daily VWAP, RSI14, MACD, S/R & Markers."""
    return compute_chart_indicators(bars)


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
    """Polls 3-tier public exchange feeds (5m/15m/1h/4h/1d + L2 + CVD + Bybit V5) + RSS."""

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
            sym: generate_demo_bars(sym, n=80, interval_ms=3600_000) for sym in ALL_SUPPORTED_PAIRS
        }
        self.bars_4h_by_symbol: dict[str, list[OHLCVBar]] = {
            sym: generate_demo_bars(sym, n=60, interval_ms=4 * 3600_000)
            for sym in ALL_SUPPORTED_PAIRS
        }
        self.bars_15m_by_symbol: dict[str, list[OHLCVBar]] = {
            sym: generate_demo_bars(sym, n=60, interval_ms=900_000) for sym in ALL_SUPPORTED_PAIRS
        }
        self.bars_5m_by_symbol: dict[str, list[OHLCVBar]] = {
            sym: generate_demo_bars(sym, n=60, interval_ms=300_000) for sym in ALL_SUPPORTED_PAIRS
        }
        self.bars_1d_by_symbol: dict[str, list[OHLCVBar]] = {
            sym: generate_demo_bars(sym, n=60, interval_ms=86_400_000)
            for sym in ALL_SUPPORTED_PAIRS
        }
        self.funding_by_symbol: dict[str, float] = {
            sym: _PAIR_PROFILES[sym]["fund"] for sym in ALL_SUPPORTED_PAIRS
        }
        self.next_funding_ms_by_symbol: dict[str, int] = {sym: 0 for sym in ALL_SUPPORTED_PAIRS}
        self.oi_delta_by_symbol: dict[str, float] = {sym: 0.0 for sym in ALL_SUPPORTED_PAIRS}
        self.retail_long_by_symbol: dict[str, float] = {sym: 0.5 for sym in ALL_SUPPORTED_PAIRS}
        self.bybit_mark_by_symbol: dict[str, float] = {sym: 0.0 for sym in ALL_SUPPORTED_PAIRS}
        self.basis_pct_by_symbol: dict[str, float] = {sym: 0.0 for sym in ALL_SUPPORTED_PAIRS}
        self.taker_buy_pct_by_symbol: dict[str, float] = {sym: 50.0 for sym in ALL_SUPPORTED_PAIRS}
        self.imbalance_by_symbol: dict[str, float] = {
            sym: _PAIR_PROFILES[sym]["imb"] for sym in ALL_SUPPORTED_PAIRS
        }
        self.cvd_by_symbol: dict[str, float] = {
            sym: _PAIR_PROFILES[sym]["cvd"] for sym in ALL_SUPPORTED_PAIRS
        }
        self.orderbook_by_symbol: dict[str, dict[str, Any]] = {}
        self.ticker_24h_by_symbol: dict[str, dict[str, float]] = {}
        self.bid_ask_by_symbol: dict[str, tuple[float, float, float]] = {}
        self.last_sync_by_symbol: dict[str, float] = {}
        self.last_ws_tick_by_symbol: dict[str, float] = {}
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
        self._rotate_idx: int = 0
        self.synced_live_symbols: set[str] = set()
        self.live_sync_started: bool = False

    def is_symbol_synced(self, symbol: str) -> bool:
        return symbol in self.synced_live_symbols

    def _tf_stores(self) -> list[tuple[str, dict[str, list[OHLCVBar]]]]:
        return [
            ("5m", self.bars_5m_by_symbol),
            ("15m", self.bars_15m_by_symbol),
            ("1h", self.bars_by_symbol),
            ("4h", self.bars_4h_by_symbol),
            ("1d", self.bars_1d_by_symbol),
        ]

    def get_bars(self, symbol: str, timeframe: str = "1h") -> list[OHLCVBar]:
        mapping = {
            "5m": self.bars_5m_by_symbol,
            "15m": self.bars_15m_by_symbol,
            "1h": self.bars_by_symbol,
            "4h": self.bars_4h_by_symbol,
            "1d": self.bars_1d_by_symbol,
        }
        store = mapping.get(timeframe, self.bars_by_symbol)
        return store.get(symbol, self.bars_by_symbol[symbol])

    @staticmethod
    def candle_close_sec(timeframe: str = "1h", now_ts: float | None = None) -> int:
        iv_sec = TIMEFRAME_MS.get(timeframe, 3_600_000) // 1000
        now_i = int(now_ts if now_ts is not None else time.time())
        rem = iv_sec - (now_i % iv_sec)
        return rem if rem > 0 else iv_sec

    def get_24h_change_pct(self, symbol: str) -> float:
        t24 = self.ticker_24h_by_symbol.get(symbol)
        if t24 and "change_24h_pct" in t24:
            return round(float(t24["change_24h_pct"]), 2)
        bars = self.bars_by_symbol.get(symbol, [])
        if len(bars) < 25:
            return 0.0
        ref = bars[-25].close
        cur = bars[-1].close
        return round(((cur - ref) / ref) * 100.0, 2) if ref > 0 else 0.0

    def get_ticker_24h(self, symbol: str) -> dict[str, Any]:
        bars = self.bars_by_symbol.get(symbol, [])
        cur = bars[-1].close if bars else 0.0
        t24 = self.ticker_24h_by_symbol.get(symbol, {})
        hi = float(t24.get("high_24h") or 0.0)
        lo = float(t24.get("low_24h") or 0.0)
        if (hi <= 0 or lo <= 0) and bars:
            tail = bars[-min(24, len(bars)) :]
            hi = max(b.high for b in tail)
            lo = min(b.low for b in tail)
        bid, ask, sp = self.bid_ask_by_symbol.get(
            symbol, (round(cur * 0.99995, 4), round(cur * 1.00005, 4), 0.0001)
        )
        return {
            "high_24h": round(hi, 4),
            "low_24h": round(lo, 4),
            "quote_vol_24h": round(float(t24.get("quote_vol_24h") or 0.0), 0),
            "change_24h_pct": self.get_24h_change_pct(symbol),
            "bid": round(bid, 4),
            "ask": round(ask, 4),
            "spread_bps": round(sp * 10_000.0, 2),
            "funding_rate": self.funding_by_symbol.get(symbol, 0.0),
            "next_funding_ms": self.next_funding_ms_by_symbol.get(symbol, 0),
            "taker_buy_pct": self.taker_buy_pct_by_symbol.get(symbol, 50.0),
        }

    def get_sparkline(self, symbol: str, points: int = 24) -> list[float]:
        return compute_sparkline(self.bars_by_symbol.get(symbol, []), points=points)

    def get_data_freshness(
        self, symbol: str, timeframe: str = "1h", ws_connected: bool = False, ws_source: str = ""
    ) -> dict[str, Any]:
        is_live = self.sync_source.startswith("live_") or self.sync_source in (
            "bybit_demo",
            "binance_demo",
        )
        now_ts = time.time()
        candle_ts = self.last_sync_by_symbol.get(symbol) or self.last_sync_ts
        ws_ts = self.last_ws_tick_by_symbol.get(symbol) or 0.0
        candle_sync_age_sec = round(max(0.0, now_ts - candle_ts), 1) if candle_ts > 0 else None
        ws_tick_age_sec = round(max(0.0, now_ts - ws_ts), 1) if ws_ts > 0 else None
        latest_ts = max(candle_ts, ws_ts)
        age_sec = round(max(0.0, now_ts - latest_ts), 1) if latest_ts > 0 else None
        return {
            "is_live_data": is_live,
            "sync_source": self.sync_source,
            "ws_source": ws_source or ("binance_ws" if ws_connected else "rest_polling"),
            "age_sec": age_sec,
            "candle_sync_age_sec": candle_sync_age_sec,
            "ws_tick_age_sec": ws_tick_age_sec,
            "ws_connected": ws_connected,
            "candle_close_sec": self.candle_close_sec(timeframe),
        }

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

    def apply_ws_event(self, evt: dict[str, Any]) -> None:
        """Apply structured @miniTicker, @bookTicker, or Bybit WS events."""
        sym = str(evt.get("symbol", ""))
        if sym not in self.bars_by_symbol:
            return
        self.last_ws_tick_by_symbol[sym] = time.time()
        bid = float(evt.get("bid") or 0.0)
        ask = float(evt.get("ask") or 0.0)
        if bid > 0 and ask > 0:
            mid = (bid + ask) / 2.0
            sp = round(abs(ask - bid) / mid, 6) if mid > 0 else 0.0
            self.bid_ask_by_symbol[sym] = (bid, ask, sp)
        if evt.get("next_funding_ms"):
            self.next_funding_ms_by_symbol[sym] = int(evt["next_funding_ms"])
        if evt.get("kind") == "ticker":
            t24 = dict(self.ticker_24h_by_symbol.get(sym, {}))
            if float(evt.get("high_24h") or 0.0) > 0:
                t24["high_24h"] = float(evt["high_24h"])
            if float(evt.get("low_24h") or 0.0) > 0:
                t24["low_24h"] = float(evt["low_24h"])
            if float(evt.get("quote_vol_24h") or 0.0) > 0:
                t24["quote_vol_24h"] = float(evt["quote_vol_24h"])
            if evt.get("change_24h_pct") is not None:
                t24["change_24h_pct"] = float(evt["change_24h_pct"])
            self.ticker_24h_by_symbol[sym] = t24

    def apply_live_price(
        self, symbol: str, price: float, now_ms: int | None = None
    ) -> None:
        """Apply sub-second live tick to all timeframes with automatic UTC candle rollover."""
        if price <= 0:
            return
        base_bars = self.bars_by_symbol.get(symbol)
        if not base_bars:
            return
        if symbol not in self.synced_live_symbols:
            seed_px = base_bars[-1].close
            divergence = abs(price - seed_px) / max(seed_px, 1e-9)
            if self.live_sync_started or divergence > 0.20:
                return
        self.last_ws_tick_by_symbol[symbol] = time.time()
        ts_now_ms = int(now_ms if now_ms is not None else time.time() * 1000)
        for tf, store in self._tf_stores():
            bars = store.get(symbol)
            if not bars:
                continue
            iv_ms = TIMEFRAME_MS[tf]
            bucket_ms = (ts_now_ms // iv_ms) * iv_ms
            last = bars[-1]
            if bucket_ms >= last.timestamp + iv_ms:
                bars.append(
                    OHLCVBar(
                        timestamp=bucket_ms,
                        open=price,
                        high=price,
                        low=price,
                        close=price,
                        volume=0.0,
                    )
                )
                if len(bars) > 260:
                    del bars[0]
            else:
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
        if symbol in self.bid_ask_by_symbol:
            bid, ask, spread_pct = self.bid_ask_by_symbol[symbol]
        elif ob.get("bids") and ob.get("asks"):
            bid = float(ob["bids"][0]["price"])
            ask = float(ob["asks"][0]["price"])
            spread_pct = round(abs(ask - bid) / last, 6) if last > 0 else 0.0002
        else:
            bid = round(last * 0.9999, 4)
            ask = round(last * 1.0001, 4)
            spread_pct = 0.0002
        return MarketSnapshot(
            symbol=symbol,
            timeframe="1h",
            price=last,
            bid=bid,
            ask=ask,
            spread_pct=spread_pct,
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
            ohlcv_1d=self.bars_1d_by_symbol.get(symbol, []),
        )

    def get_btc_correlation(self, symbol: str, window: int = 72) -> float:
        if symbol == "BTC/USDT":
            return 1.0
        bars_sym = self.bars_by_symbol.get(symbol, [])
        bars_btc = self.bars_by_symbol.get("BTC/USDT", [])
        return compute_return_correlation(bars_sym, bars_btc, window=window)

    def get_symbol_correlations(
        self,
        symbol: str,
        peers: list[str] | set[str] | None = None,
        window: int = 72,
    ) -> dict[str, float]:
        target_peers = list(peers) if peers is not None else list(ALL_SUPPORTED_PAIRS)
        bars_sym = self.bars_by_symbol.get(symbol, [])
        out: dict[str, float] = {}
        for p in target_peers:
            if p == symbol:
                out[p] = 1.0
            else:
                out[p] = compute_return_correlation(
                    bars_sym, self.bars_by_symbol.get(p, []), window=window
                )
        return out

    async def sync_once(self, symbol: str = "BTC/USDT") -> dict[str, Any]:
        fetched = False
        # 1. Primary: 3-Tier zero-key real public feed (Binance -> Bybit V5 -> OKX V5)
        try:
            bundle = await self.public_feed.fetch_live_bundle(symbol)
            snap: MarketSnapshot = bundle["snapshot"]
            if snap.ohlcv:
                self.bars_by_symbol[symbol] = validate_ohlcv_bars(snap.ohlcv)
                if snap.ohlcv_4h:
                    self.bars_4h_by_symbol[symbol] = validate_ohlcv_bars(snap.ohlcv_4h)
                if snap.ohlcv_15m:
                    self.bars_15m_by_symbol[symbol] = validate_ohlcv_bars(snap.ohlcv_15m)
                if bundle.get("ohlcv_5m"):
                    self.bars_5m_by_symbol[symbol] = validate_ohlcv_bars(bundle["ohlcv_5m"])
                if bundle.get("ohlcv_1d"):
                    self.bars_1d_by_symbol[symbol] = validate_ohlcv_bars(bundle["ohlcv_1d"])
                self.funding_by_symbol[symbol] = snap.funding_rate
                self.next_funding_ms_by_symbol[symbol] = int(bundle.get("next_funding_ms") or 0)
                self.taker_buy_pct_by_symbol[symbol] = float(bundle.get("taker_buy_pct") or 50.0)
                self.oi_delta_by_symbol[symbol] = snap.oi_delta_pct
                self.retail_long_by_symbol[symbol] = snap.retail_long_ratio
                self.bybit_mark_by_symbol[symbol] = snap.bybit_mark_price
                self.basis_pct_by_symbol[symbol] = snap.exchange_basis_pct
                self.imbalance_by_symbol[symbol] = snap.orderbook_imbalance
                self.cvd_by_symbol[symbol] = snap.cvd_delta
                if bundle.get("ticker_24h"):
                    self.ticker_24h_by_symbol[symbol] = dict(bundle["ticker_24h"])
                best_bid = float(bundle.get("best_bid") or snap.bid)
                best_ask = float(bundle.get("best_ask") or snap.ask)
                sp_pct = float(bundle.get("spread_pct") or snap.spread_pct)
                if best_bid > 0 and best_ask > 0:
                    self.bid_ask_by_symbol[symbol] = (best_bid, best_ask, sp_pct)
                self.orderbook_by_symbol[symbol] = bundle["orderbook_levels"]
                self.sync_source = bundle["source"]
                self.last_sync_by_symbol[symbol] = time.time()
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
                    self.bars_by_symbol[symbol] = validate_ohlcv_bars(snap.ohlcv)
                    if snap.ohlcv_4h:
                        self.bars_4h_by_symbol[symbol] = validate_ohlcv_bars(snap.ohlcv_4h)
                    if snap.ohlcv_15m:
                        self.bars_15m_by_symbol[symbol] = validate_ohlcv_bars(snap.ohlcv_15m)
                    self.funding_by_symbol[symbol] = snap.funding_rate
                    self.imbalance_by_symbol[symbol] = snap.orderbook_imbalance
                    self.cvd_by_symbol[symbol] = snap.cvd_delta
                    self.sync_source = "bybit_demo"
                    self.last_sync_by_symbol[symbol] = time.time()
                    fetched = True
            except Exception:
                pass

        # 3. Tertiary: Binance Testnet
        if not fetched:
            try:
                binance = BinanceSpotDemoExchange()
                snap = await binance.fetch_snapshot(symbol)
                if snap.ohlcv:
                    self.bars_by_symbol[symbol] = validate_ohlcv_bars(snap.ohlcv)
                    if snap.ohlcv_4h:
                        self.bars_4h_by_symbol[symbol] = validate_ohlcv_bars(snap.ohlcv_4h)
                    if snap.ohlcv_15m:
                        self.bars_15m_by_symbol[symbol] = validate_ohlcv_bars(snap.ohlcv_15m)
                    self.imbalance_by_symbol[symbol] = snap.orderbook_imbalance
                    self.sync_source = "binance_demo"
                    self.last_sync_by_symbol[symbol] = time.time()
                    fetched = True
            except Exception:
                pass

        if fetched:
            self.synced_live_symbols.add(symbol)
        else:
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
        self.live_sync_started = True
        return list(await asyncio.gather(*[self.sync_once(sym) for sym in ALL_SUPPORTED_PAIRS]))

    async def run_loop(self, active_symbol_fn: Any, on_tick_cb: Any = None) -> None:
        self.live_sync_started = True
        booted = False
        while True:
            try:
                if not booted:
                    await self.sync_all_pairs()
                    booted = True
                else:
                    active = active_symbol_fn()
                    rot = ALL_SUPPORTED_PAIRS[self._rotate_idx % len(ALL_SUPPORTED_PAIRS)]
                    self._rotate_idx += 1
                    targets = {active, rot}
                    await asyncio.gather(*[self.sync_once(sym) for sym in targets])
                if on_tick_cb is not None:
                    on_tick_cb(self.current_prices())
            except asyncio.CancelledError:
                raise
            except Exception:
                pass
            await asyncio.sleep(self.poll_interval_sec)
