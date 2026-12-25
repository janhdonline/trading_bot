from __future__ import annotations

import asyncio
import json
import time
from typing import Any, Callable

import websockets

SYMBOL_MAP: dict[str, str] = {
    "BTCUSDT": "BTC/USDT",
    "ETHUSDT": "ETH/USDT",
    "SOLUSDT": "SOL/USDT",
    "BNBUSDT": "BNB/USDT",
    "XRPUSDT": "XRP/USDT",
    "AVAXUSDT": "AVAX/USDT",
    "LINKUSDT": "LINK/USDT",
    "SUIUSDT": "SUI/USDT",
    "DOGEUSDT": "DOGE/USDT",
    "ADAUSDT": "ADA/USDT",
}


def parse_ws_event(raw_message: str) -> dict[str, Any] | None:
    """Parse Binance (@miniTicker / @bookTicker) or Bybit V5 tickers WS payloads."""
    try:
        payload = json.loads(raw_message)
    except (ValueError, TypeError):
        return None
    if not isinstance(payload, dict):
        return None

    # Bybit V5 linear public ticker format: {"topic": "tickers.BTCUSDT", "data": {...}}
    topic = str(payload.get("topic", ""))
    if topic.startswith("tickers.") and isinstance(payload.get("data"), dict):
        d = payload["data"]
        raw_sym = str(d.get("symbol", topic.split(".", 1)[-1])).upper()
        sym = SYMBOL_MAP.get(raw_sym)
        if not sym:
            return None
        try:
            price = float(d.get("lastPrice") or 0.0)
            bid = float(d.get("bid1Price") or 0.0)
            ask = float(d.get("ask1Price") or 0.0)
            prev24 = float(d.get("prevPrice24h") or 0.0)
            hi24 = float(d.get("highPrice24h") or 0.0)
            lo24 = float(d.get("lowPrice24h") or 0.0)
            qvol = float(d.get("turnover24h") or 0.0)
            next_fund = int(d.get("nextFundingTime") or 0)
        except (ValueError, TypeError):
            return None
        if price <= 0 and bid <= 0:
            return None
        chg = round(((price - prev24) / prev24) * 100.0, 2) if (price > 0 and prev24 > 0) else None
        return {
            "kind": "ticker",
            "source": "bybit_ws",
            "symbol": sym,
            "price": price,
            "bid": bid,
            "ask": ask,
            "high_24h": hi24,
            "low_24h": lo24,
            "quote_vol_24h": qvol,
            "change_24h_pct": chg,
            "next_funding_ms": next_fund,
        }

    # Binance combined stream wrapper or raw event
    stream_name = str(payload.get("stream", "")).lower()
    data = payload.get("data", payload)
    if not isinstance(data, dict):
        return None
    raw_sym = str(data.get("s", "")).upper()
    sym = SYMBOL_MAP.get(raw_sym)
    if not sym:
        return None

    # Binance @bookTicker (real-time best bid/ask)
    if "bookticker" in stream_name or ("b" in data and "a" in data and "c" not in data):
        try:
            bid = float(data.get("b", 0.0))
            ask = float(data.get("a", 0.0))
        except (ValueError, TypeError):
            return None
        if bid <= 0 or ask <= 0:
            return None
        mid = (bid + ask) / 2.0
        spread_pct = round(abs(ask - bid) / mid, 6) if mid > 0 else 0.0
        return {
            "kind": "book",
            "source": "binance_ws",
            "symbol": sym,
            "bid": bid,
            "ask": ask,
            "spread_pct": spread_pct,
        }

    # Binance @miniTicker (live price + rolling 24h OHLC & quote volume)
    try:
        price = float(data.get("c", 0.0))
    except (ValueError, TypeError):
        return None
    if price <= 0:
        return None

    def _f(key: str) -> float:
        try:
            return float(data.get(key, 0.0) or 0.0)
        except (ValueError, TypeError):
            return 0.0

    o24 = _f("o")
    h24 = _f("h")
    l24 = _f("l")
    q24 = _f("q")
    chg_pct = round(((price - o24) / o24) * 100.0, 2) if o24 > 0 else None
    return {
        "kind": "ticker",
        "source": "binance_ws",
        "symbol": sym,
        "price": price,
        "open_24h": o24,
        "high_24h": h24,
        "low_24h": l24,
        "quote_vol_24h": q24,
        "change_24h_pct": chg_pct,
    }


def parse_mini_ticker(raw_message: str) -> tuple[str, float] | None:
    """Backward-compatible parser returning (symbol, price) for @miniTicker payloads."""
    evt = parse_ws_event(raw_message)
    if not evt or evt.get("kind") != "ticker":
        return None
    price = float(evt.get("price") or 0.0)
    if price <= 0:
        return None
    return str(evt["symbol"]), price


class BinancePublicWSStream:
    """Zero-key dual-stream (@miniTicker + @bookTicker) WS with Bybit V5 failover."""

    def __init__(
        self,
        symbols: list[str] | None = None,
        base_ws_url: str = "wss://data-stream.binance.vision/stream",
        bybit_ws_url: str = "wss://stream.bybit.com/v5/public/linear",
    ) -> None:
        self.symbols = symbols or list(SYMBOL_MAP.values())
        self.base_ws_url = base_ws_url.rstrip("/")
        self.bybit_ws_url = bybit_ws_url
        self.connected: bool = False
        self.active_ws_source: str = "rest_polling"
        self.last_tick_ts: float = 0.0
        self.tick_count: int = 0

    @property
    def stream_url(self) -> str:
        streams: list[str] = []
        for s in self.symbols:
            p = s.replace("/", "").lower()
            streams.append(f"{p}@miniTicker")
            streams.append(f"{p}@bookTicker")
        return f"{self.base_ws_url}?streams={'/'.join(streams)}"

    async def _dispatch(
        self,
        evt: dict[str, Any],
        on_price: Callable[[str, float], Any],
        on_event: Callable[[dict[str, Any]], Any] | None,
    ) -> None:
        self.last_tick_ts = time.time()
        self.tick_count += 1
        if on_event is not None:
            res_ev = on_event(evt)
            if asyncio.iscoroutine(res_ev):
                await res_ev
        price = float(evt.get("price") or 0.0)
        if price > 0:
            res = on_price(str(evt["symbol"]), price)
            if asyncio.iscoroutine(res):
                await res

    async def _run_bybit_failover(
        self,
        on_price: Callable[[str, float], Any],
        on_event: Callable[[dict[str, Any]], Any] | None,
    ) -> None:
        args = [f"tickers.{s.replace('/', '')}" for s in self.symbols]
        async with websockets.connect(
            self.bybit_ws_url,
            ping_interval=20,
            ping_timeout=20,
            open_timeout=10,
        ) as ws:
            await ws.send(json.dumps({"op": "subscribe", "args": args}))
            self.connected = True
            self.active_ws_source = "bybit_ws"
            async for raw in ws:
                evt = parse_ws_event(str(raw))
                if evt is None:
                    continue
                await self._dispatch(evt, on_price, on_event)

    async def run_forever(
        self,
        on_price: Callable[[str, float], Any],
        on_event: Callable[[dict[str, Any]], Any] | None = None,
        max_backoff_sec: float = 30.0,
    ) -> None:
        backoff = 1.0
        binance_failures = 0
        while True:
            try:
                if binance_failures >= 2:
                    await self._run_bybit_failover(on_price, on_event)
                    binance_failures = 0
                    backoff = 1.0
                    continue
                async with websockets.connect(
                    self.stream_url,
                    ping_interval=20,
                    ping_timeout=20,
                    open_timeout=10,
                ) as ws:
                    self.connected = True
                    self.active_ws_source = "binance_ws"
                    binance_failures = 0
                    backoff = 1.0
                    async for raw in ws:
                        evt = parse_ws_event(str(raw))
                        if evt is None:
                            continue
                        await self._dispatch(evt, on_price, on_event)
            except asyncio.CancelledError:
                self.connected = False
                self.active_ws_source = "rest_polling"
                raise
            except Exception:
                self.connected = False
                self.active_ws_source = "rest_polling"
                binance_failures = (binance_failures + 1) % 4
                await asyncio.sleep(backoff)
                backoff = min(max_backoff_sec, backoff * 2.0)
