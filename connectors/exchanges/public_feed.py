from __future__ import annotations

import time
from typing import Any

import httpx

from core.schemas import MarketSnapshot, OHLCVBar


class PublicMarketFeed:
    """Zero-key public real market data feed (data-api.binance.vision + api.bybit.com)."""

    def __init__(
        self,
        binance_base: str = "https://data-api.binance.vision",
        bybit_base: str = "https://api.bybit.com",
        cache_ttl_sec: float = 10.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.binance_base = binance_base.rstrip("/")
        self.bybit_base = bybit_base.rstrip("/")
        self.cache_ttl_sec = cache_ttl_sec
        self.transport = transport
        self.last_used_weight: int = 0
        self._cache: dict[str, tuple[float, Any]] = {}

    def _track_weight(self, headers: httpx.Headers) -> None:
        for k, v in headers.items():
            if k.lower().startswith("x-mbx-used-weight"):
                try:
                    self.last_used_weight = max(self.last_used_weight, int(v))
                except ValueError:
                    pass

    @staticmethod
    def _parse_klines(rows: list[Any]) -> list[OHLCVBar]:
        return [
            OHLCVBar(
                timestamp=int(r[0]),
                open=float(r[1]),
                high=float(r[2]),
                low=float(r[3]),
                close=float(r[4]),
                volume=float(r[5]),
            )
            for r in rows
        ]

    async def fetch_historical_klines(
        self,
        symbol: str,
        interval: str = "1h",
        total_bars: int = 1500,
    ) -> list[OHLCVBar]:
        """Paginate backwards on data-api.binance.vision up to total_bars real candles."""
        pair = symbol.replace("/", "")
        collected: list[OHLCVBar] = []
        end_time: int | None = None
        async with httpx.AsyncClient(
            base_url=self.binance_base, timeout=10.0, transport=self.transport
        ) as client:
            while len(collected) < total_bars:
                batch = min(1000, total_bars - len(collected))
                params: dict[str, Any] = {"symbol": pair, "interval": interval, "limit": batch}
                if end_time is not None:
                    params["endTime"] = end_time
                resp = await client.get("/api/v3/klines", params=params)
                resp.raise_for_status()
                self._track_weight(resp.headers)
                rows = resp.json()
                if not rows:
                    break
                bars = self._parse_klines(rows)
                collected = bars + collected
                end_time = bars[0].timestamp - 1
                if len(rows) < batch:
                    break
        # Deduplicate & sort ascending by timestamp
        by_ts = {b.timestamp: b for b in collected}
        return [by_ts[t] for t in sorted(by_ts.keys())][-total_bars:]

    async def fetch_live_bundle(self, symbol: str) -> dict[str, Any]:
        """Fetch real 4h/1h/15m candles, L2 depth, aggTrades CVD, and Bybit funding."""
        now = time.time()
        cached = self._cache.get(symbol)
        if cached and (now - cached[0]) < self.cache_ttl_sec:
            return cached[1]

        pair = symbol.replace("/", "")
        async with httpx.AsyncClient(
            base_url=self.binance_base, timeout=8.0, transport=self.transport
        ) as b_client:
            r1h = await b_client.get(
                "/api/v3/klines", params={"symbol": pair, "interval": "1h", "limit": 120}
            )
            r1h.raise_for_status()
            self._track_weight(r1h.headers)
            bars_1h = self._parse_klines(r1h.json())

            r4h = await b_client.get(
                "/api/v3/klines", params={"symbol": pair, "interval": "4h", "limit": 80}
            )
            bars_4h = self._parse_klines(r4h.json()) if r4h.status_code == 200 else []
            self._track_weight(r4h.headers)

            r15m = await b_client.get(
                "/api/v3/klines", params={"symbol": pair, "interval": "15m", "limit": 80}
            )
            bars_15m = self._parse_klines(r15m.json()) if r15m.status_code == 200 else []
            self._track_weight(r15m.headers)

            # Real L2 Orderbook Depth
            bids_raw: list[dict[str, float]] = []
            asks_raw: list[dict[str, float]] = []
            bid_depth_usd = 0.0
            ask_depth_usd = 0.0
            imbalance = 0.0
            bid = bars_1h[-1].close
            ask = bars_1h[-1].close
            rob = await b_client.get("/api/v3/depth", params={"symbol": pair, "limit": 20})
            if rob.status_code == 200:
                self._track_weight(rob.headers)
                ob = rob.json()
                raw_b = ob.get("bids", [])
                raw_a = ob.get("asks", [])
                if raw_b:
                    bid = float(raw_b[0][0])
                if raw_a:
                    ask = float(raw_a[0][0])
                bid_depth_usd = sum(float(p) * float(q) for p, q in raw_b)
                ask_depth_usd = sum(float(p) * float(q) for p, q in raw_a)
                tot = bid_depth_usd + ask_depth_usd
                if tot > 0:
                    imbalance = round((bid_depth_usd - ask_depth_usd) / tot, 4)
                bids_raw = [
                    {"price": float(p), "size_usd": round(float(p) * float(q), 0)}
                    for p, q in raw_b[:5]
                ]
                asks_raw = [
                    {"price": float(p), "size_usd": round(float(p) * float(q), 0)}
                    for p, q in raw_a[:5]
                ]

            # Real Tick CVD from aggTrades (m=True means buyer was maker -> taker sell)
            cvd_delta = 0.0
            rtr = await b_client.get("/api/v3/aggTrades", params={"symbol": pair, "limit": 200})
            if rtr.status_code == 200:
                self._track_weight(rtr.headers)
                for t in rtr.json():
                    qty = float(t.get("q", 0.0))
                    is_seller_taker = bool(t.get("m", False))
                    cvd_delta += -qty if is_seller_taker else qty
                cvd_delta = round(cvd_delta, 4)

        # Real Perpetual Funding Rate, Mark Price, 1h OI Delta & Retail Ratio (Bybit V5)
        funding_rate = 0.0
        oi_value = 0.0
        oi_delta_pct = 0.0
        retail_long_ratio = 0.5
        bybit_mark_price = 0.0
        try:
            async with httpx.AsyncClient(
                base_url=self.bybit_base, timeout=5.0, transport=self.transport
            ) as by_client:
                rby = await by_client.get(
                    "/v5/market/tickers", params={"category": "linear", "symbol": pair}
                )
                if rby.status_code == 200:
                    items = rby.json().get("result", {}).get("list", [])
                    if items:
                        funding_rate = float(items[0].get("fundingRate") or 0.0)
                        oi_value = float(items[0].get("openInterestValue") or 0.0)
                        bybit_mark_price = float(
                            items[0].get("markPrice") or items[0].get("lastPrice") or 0.0
                        )

                roi = await by_client.get(
                    "/v5/market/open-interest",
                    params={
                        "category": "linear",
                        "symbol": pair,
                        "intervalTime": "1h",
                        "limit": 2,
                    },
                )
                if roi.status_code == 200:
                    oi_rows = roi.json().get("result", {}).get("list", [])
                    if len(oi_rows) >= 2:
                        oi_now = float(oi_rows[0].get("openInterest") or 0.0)
                        oi_prev = float(oi_rows[1].get("openInterest") or 0.0)
                        if oi_prev > 0:
                            oi_delta_pct = round((oi_now - oi_prev) / oi_prev, 5)

                rls = await by_client.get(
                    "/v5/market/account-ratio",
                    params={"category": "linear", "symbol": pair, "period": "1h", "limit": 2},
                )
                if rls.status_code == 200:
                    ls_rows = rls.json().get("result", {}).get("list", [])
                    if ls_rows:
                        retail_long_ratio = max(
                            0.0, min(1.0, round(float(ls_rows[0].get("buyRatio") or 0.5), 4))
                        )
        except Exception:
            pass

        last_price = bars_1h[-1].close
        exchange_basis_pct = (
            round((bybit_mark_price - last_price) / last_price, 6)
            if bybit_mark_price > 0 and last_price > 0
            else 0.0
        )
        spread_pct = abs(ask - bid) / last_price if last_price > 0 else 0.0
        tot_depth = bid_depth_usd + ask_depth_usd
        snap = MarketSnapshot(
            symbol=symbol,
            timeframe="1h",
            price=last_price,
            bid=bid,
            ask=ask,
            spread_pct=round(spread_pct, 6),
            funding_rate=funding_rate,
            oi_delta_pct=oi_delta_pct,
            retail_long_ratio=retail_long_ratio,
            bybit_mark_price=bybit_mark_price,
            exchange_basis_pct=exchange_basis_pct,
            orderbook_imbalance=max(-1.0, min(1.0, imbalance)),
            cvd_delta=cvd_delta,
            bid_depth_usd=round(bid_depth_usd, 2),
            ask_depth_usd=round(ask_depth_usd, 2),
            ohlcv=bars_1h,
            ohlcv_4h=bars_4h,
            ohlcv_15m=bars_15m,
        )
        bundle = {
            "snapshot": snap,
            "orderbook_levels": {
                "bids": bids_raw,
                "asks": asks_raw,
                "bid_total_usd": round(bid_depth_usd, 0),
                "ask_total_usd": round(ask_depth_usd, 0),
                "bid_pct": round((bid_depth_usd / tot_depth) * 100.0, 1) if tot_depth > 0 else 50.0,
            },
            "open_interest_usd": oi_value,
            "oi_delta_pct": oi_delta_pct,
            "retail_long_ratio": retail_long_ratio,
            "bybit_mark_price": bybit_mark_price,
            "exchange_basis_pct": exchange_basis_pct,
            "source": "live_binance_bybit_public",
        }
        self._cache[symbol] = (now, bundle)
        return bundle
