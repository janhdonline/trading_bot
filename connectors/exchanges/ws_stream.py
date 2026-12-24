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
}


def parse_mini_ticker(raw_message: str) -> tuple[str, float] | None:
    """Parse a Binance combined-stream @miniTicker JSON payload into (symbol, price)."""
    try:
        payload = json.loads(raw_message)
    except (ValueError, TypeError):
        return None
    data = payload.get("data", payload) if isinstance(payload, dict) else None
    if not isinstance(data, dict):
        return None
    raw_sym = str(data.get("s", "")).upper()
    sym = SYMBOL_MAP.get(raw_sym)
    if not sym:
        return None
    try:
        price = float(data.get("c", 0.0))
    except (ValueError, TypeError):
        return None
    if price <= 0:
        return None
    return sym, price


class BinancePublicWSStream:
    """Zero-key real-time Binance public WebSocket ticker stream with exponential backoff."""

    def __init__(
        self,
        symbols: list[str] | None = None,
        base_ws_url: str = "wss://data-stream.binance.vision/stream",
    ) -> None:
        self.symbols = symbols or list(SYMBOL_MAP.values())
        self.base_ws_url = base_ws_url.rstrip("/")
        self.connected: bool = False
        self.last_tick_ts: float = 0.0
        self.tick_count: int = 0

    @property
    def stream_url(self) -> str:
        streams = "/".join(f"{s.replace('/', '').lower()}@miniTicker" for s in self.symbols)
        return f"{self.base_ws_url}?streams={streams}"

    async def run_forever(
        self,
        on_price: Callable[[str, float], Any],
        max_backoff_sec: float = 30.0,
    ) -> None:
        backoff = 1.0
        while True:
            try:
                async with websockets.connect(
                    self.stream_url,
                    ping_interval=20,
                    ping_timeout=20,
                    open_timeout=10,
                ) as ws:
                    self.connected = True
                    backoff = 1.0
                    async for raw in ws:
                        parsed = parse_mini_ticker(str(raw))
                        if parsed is None:
                            continue
                        sym, price = parsed
                        self.last_tick_ts = time.time()
                        self.tick_count += 1
                        res = on_price(sym, price)
                        if asyncio.iscoroutine(res):
                            await res
            except asyncio.CancelledError:
                self.connected = False
                raise
            except Exception:
                self.connected = False
                await asyncio.sleep(backoff)
                backoff = min(max_backoff_sec, backoff * 2.0)
