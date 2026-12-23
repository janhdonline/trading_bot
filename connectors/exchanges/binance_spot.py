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

            raw_4h: list[Any] = []
            raw_15m: list[Any] = []
            bid_depth_usd = 0.0
            ask_depth_usd = 0.0
            imbalance = 0.0
            try:
                r4 = await client.get(
                    "/api/v3/klines", params={"symbol": pair, "interval": "4h", "limit": 80}
                )
                if r4.status_code == 200:
                    self._track_weight(r4.headers)
                    raw_4h = r4.json()
                r15 = await client.get(
                    "/api/v3/klines", params={"symbol": pair, "interval": "15m", "limit": 80}
                )
                if r15.status_code == 200:
                    self._track_weight(r15.headers)
                    raw_15m = r15.json()
                ob_r = await client.get("/api/v3/depth", params={"symbol": pair, "limit": 20})
                if ob_r.status_code == 200:
                    self._track_weight(ob_r.headers)
                    ob = ob_r.json()
                    bid_depth_usd = sum(float(p) * float(q) for p, q in ob.get("bids", []))
                    ask_depth_usd = sum(float(p) * float(q) for p, q in ob.get("asks", []))
                    tot = bid_depth_usd + ask_depth_usd
                    if tot > 0:
                        imbalance = round((bid_depth_usd - ask_depth_usd) / tot, 4)
            except Exception:
                pass

        bid = float(book["bidPrice"])
        ask = float(book["askPrice"])
        mid = (bid + ask) / 2.0
        spread_pct = abs(ask - bid) / mid if mid > 0 else 0.0

        def _parse_bars(rows: list[Any]) -> list[OHLCVBar]:
            return [
                OHLCVBar(
                    timestamp=int(k[0]),
                    open=float(k[1]),
                    high=float(k[2]),
                    low=float(k[3]),
                    close=float(k[4]),
                    volume=float(k[5]),
                )
                for k in rows
            ]

        return MarketSnapshot(
            symbol=symbol,
            timeframe=timeframe,
            price=mid,
            bid=bid,
            ask=ask,
            spread_pct=round(spread_pct, 6),
            orderbook_imbalance=max(-1.0, min(1.0, imbalance)),
            bid_depth_usd=round(bid_depth_usd, 2),
            ask_depth_usd=round(ask_depth_usd, 2),
            ohlcv=_parse_bars(raw_klines),
            ohlcv_4h=_parse_bars(raw_4h),
            ohlcv_15m=_parse_bars(raw_15m),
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
