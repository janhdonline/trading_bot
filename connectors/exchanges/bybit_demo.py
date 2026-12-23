from __future__ import annotations

from typing import Any

import ccxt.async_support as ccxt

from core.interfaces import BaseExchange
from core.schemas import MarketSnapshot, OHLCVBar


class BybitDemoExchange(BaseExchange):
    exchange_id = "bybit_demo"

    def __init__(self, api_key: str = "", api_secret: str = "") -> None:
        self.api_key = api_key
        self.api_secret = api_secret

    def _build_client(self) -> ccxt.bybit:
        client = ccxt.bybit(
            {
                "apiKey": self.api_key or None,
                "secret": self.api_secret or None,
                "enableRateLimit": True,
                "options": {
                    "defaultType": "swap",
                    "accountType": "UNIFIED",
                },
            }
        )
        # Mandatory 2026 rule: use enable_demo_trading(True), NEVER set_sandbox_mode(True)
        client.enable_demo_trading(True)
        return client

    async def fetch_snapshot(self, symbol: str, timeframe: str = "1h") -> MarketSnapshot:
        client = self._build_client()
        try:
            ticker = await client.fetch_ticker(symbol)
            raw_ohlcv = await client.fetch_ohlcv(symbol, timeframe=timeframe, limit=120)
            raw_4h = await client.fetch_ohlcv(symbol, timeframe="4h", limit=80)
            raw_15m = await client.fetch_ohlcv(symbol, timeframe="15m", limit=80)
            funding = 0.0
            try:
                fr = await client.fetch_funding_rate(symbol)
                funding = float(fr.get("fundingRate") or 0.0)
            except Exception:
                funding = 0.0

            bid = float(ticker.get("bid") or ticker.get("last") or 1.0)
            ask = float(ticker.get("ask") or ticker.get("last") or bid)
            last = float(ticker.get("last") or (bid + ask) / 2.0)
            spread_pct = abs(ask - bid) / last if last > 0 else 0.0

            return MarketSnapshot(
                symbol=symbol,
                timeframe=timeframe,
                price=last,
                bid=bid,
                ask=ask,
                spread_pct=round(spread_pct, 6),
                funding_rate=funding,
                ohlcv=[self._to_bar(row) for row in raw_ohlcv],
                ohlcv_4h=[self._to_bar(row) for row in raw_4h],
                ohlcv_15m=[self._to_bar(row) for row in raw_15m],
            )
        finally:
            await client.close()

    @staticmethod
    def _to_bar(row: list[Any]) -> OHLCVBar:
        return OHLCVBar(
            timestamp=int(row[0]),
            open=float(row[1]),
            high=float(row[2]),
            low=float(row[3]),
            close=float(row[4]),
            volume=float(row[5]),
        )

    async def test_connection(self) -> dict[str, Any]:
        client = self._build_client()
        try:
            await client.fetch_time()
            return {"ok": True, "exchange": self.exchange_id, "mode": "demo_unified"}
        except Exception as exc:
            return {"ok": False, "exchange": self.exchange_id, "error": str(exc)}
        finally:
            await client.close()
