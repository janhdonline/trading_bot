from __future__ import annotations

from typing import Any

import httpx

from core.interfaces import BaseExchange
from core.schemas import MarketSnapshot, OHLCVBar


class BinanceSpotDemoExchange(BaseExchange):
    exchange_id = "binance_spot"

    def __init__(
        self,
        base_url: str = "https://testnet.binance.vision",
        api_key: str = "",
        max_weight_warn: int = 1000,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.max_weight_warn = max_weight_warn
        self.transport = transport
        self.last_used_weight: int = 0

    def _track_weight(self, headers: httpx.Headers) -> None:
        for key, val in headers.items():
            if key.lower().startswith("x-mbx-used-weight"):
                try:
                    self.last_used_weight = max(self.last_used_weight, int(val))
                except ValueError:
                    pass

    async def fetch_snapshot(self, symbol: str, timeframe: str = "1h") -> MarketSnapshot:
        pair = symbol.replace("/", "")
        async with httpx.AsyncClient(
            base_url=self.base_url, timeout=5.0, transport=self.transport
        ) as client:
            book_resp = await client.get("/api/v3/ticker/bookTicker", params={"symbol": pair})
            book_resp.raise_for_status()
            self._track_weight(book_resp.headers)
            book = book_resp.json()

            klines_resp = await client.get(
                "/api/v3/klines", params={"symbol": pair, "interval": timeframe, "limit": 120}
            )
            klines_resp.raise_for_status()
            self._track_weight(klines_resp.headers)
            raw_klines = klines_resp.json()

        bid = float(book["bidPrice"])
        ask = float(book["askPrice"])
        mid = (bid + ask) / 2.0
        spread_pct = abs(ask - bid) / mid if mid > 0 else 0.0
        bars = [
            OHLCVBar(
                timestamp=int(k[0]),
                open=float(k[1]),
                high=float(k[2]),
                low=float(k[3]),
                close=float(k[4]),
                volume=float(k[5]),
            )
            for k in raw_klines
        ]
        return MarketSnapshot(
            symbol=symbol,
            timeframe=timeframe,
            price=mid,
            bid=bid,
            ask=ask,
            spread_pct=round(spread_pct, 6),
            ohlcv=bars,
        )

    async def test_connection(self) -> dict[str, Any]:
        try:
            async with httpx.AsyncClient(
                base_url=self.base_url, timeout=5.0, transport=self.transport
            ) as client:
                resp = await client.get("/api/v3/ping")
                resp.raise_for_status()
                self._track_weight(resp.headers)
            return {
                "ok": True,
                "exchange": self.exchange_id,
                "used_weight": self.last_used_weight,
            }
        except Exception as exc:
            return {"ok": False, "exchange": self.exchange_id, "error": str(exc)}
