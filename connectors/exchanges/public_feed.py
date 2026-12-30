from __future__ import annotations

import asyncio
import time
from typing import Any

import httpx

from core.indicators import validate_ohlcv_bars
from core.schemas import MarketSnapshot, OHLCVBar

_BYBIT_INTERVAL_MAP: dict[str, str] = {
    "5m": "5",
    "15m": "15",
    "1h": "60",
    "4h": "240",
    "1d": "D",
}
_OKX_INTERVAL_MAP: dict[str, str] = {
    "5m": "5m",
    "15m": "15m",
    "1h": "1H",
    "4h": "4H",
    "1d": "1D",
}


class PublicMarketFeed:
    """Zero-key 3-tier public real market feed (Binance -> Bybit V5 -> OKX V5)."""

    def __init__(
        self,
        binance_base: str = "https://data-api.binance.vision",
        bybit_base: str = "https://api.bybit.com",
        okx_base: str = "https://www.okx.com",
        cache_ttl_sec: float = 10.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.binance_base = binance_base.rstrip("/")
        self.bybit_base = bybit_base.rstrip("/")
        self.okx_base = okx_base.rstrip("/")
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
        raw = [
            OHLCVBar(
                timestamp=int(r[0]),
                open=float(r[1]),
                high=float(r[2]),
                low=float(r[3]),
                close=float(r[4]),
                volume=float(r[5]),
            )
            for r in rows
            if len(r) >= 6
        ]
        return validate_ohlcv_bars(raw)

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
                if not bars:
                    break
                collected = bars + collected
                end_time = bars[0].timestamp - 1
                if len(rows) < batch:
                    break
        return validate_ohlcv_bars(collected)[-total_bars:]

    async def _fetch_bybit_klines(
        self, client: httpx.AsyncClient, pair: str, interval: str, limit: int = 250
    ) -> list[OHLCVBar]:
        by_iv = _BYBIT_INTERVAL_MAP.get(interval, "60")
        resp = await client.get(
            "/v5/market/kline",
            params={"category": "linear", "symbol": pair, "interval": by_iv, "limit": limit},
        )
        if resp.status_code != 200:
            return []
        rows = resp.json().get("result", {}).get("list", [])
        return self._parse_klines(rows)

    async def _fetch_okx_klines(
        self, symbol: str, interval: str, limit: int = 250
    ) -> list[OHLCVBar]:
        inst_id = symbol.replace("/", "-")
        okx_iv = _OKX_INTERVAL_MAP.get(interval, "1H")
        async with httpx.AsyncClient(
            base_url=self.okx_base, timeout=8.0, transport=self.transport
        ) as client:
            resp = await client.get(
                "/api/v5/market/candles",
                params={"instId": inst_id, "bar": okx_iv, "limit": min(limit, 300)},
            )
            if resp.status_code != 200:
                return []
            rows = resp.json().get("data", [])
            return self._parse_klines(rows)

    async def fetch_live_bundle(self, symbol: str) -> dict[str, Any]:
        """Fetch real 250-bar 5m/15m/1h/4h/1d candles, 24h ticker, L2 depth, CVD & Bybit V5."""
        now = time.time()
        cached = self._cache.get(symbol)
        if cached and (now - cached[0]) < self.cache_ttl_sec:
            return cached[1]

        pair = symbol.replace("/", "")
        bars_1h: list[OHLCVBar] = []
        bars_4h: list[OHLCVBar] = []
        bars_15m: list[OHLCVBar] = []
        bars_5m: list[OHLCVBar] = []
        bars_1d: list[OHLCVBar] = []
        bids_raw: list[dict[str, float]] = []
        asks_raw: list[dict[str, float]] = []
        bid_depth_usd = 0.0
        ask_depth_usd = 0.0
        imbalance = 0.0
        bid = 0.0
        ask = 0.0
        cvd_delta = 0.0
        taker_buy_pct = 50.0
        ticker_24h: dict[str, float] = {
            "high_24h": 0.0,
            "low_24h": 0.0,
            "quote_vol_24h": 0.0,
            "change_24h_pct": 0.0,
        }
        source = "live_binance_bybit_public"

        # Tier 1: Parallel Binance data-api burst (250 bars/TF for true EMA200 parity!)
        async with httpx.AsyncClient(
            base_url=self.binance_base, timeout=8.0, transport=self.transport
        ) as b_client:
            b_res = await asyncio.gather(
                b_client.get(
                    "/api/v3/klines", params={"symbol": pair, "interval": "1h", "limit": 250}
                ),
                b_client.get(
                    "/api/v3/klines", params={"symbol": pair, "interval": "4h", "limit": 250}
                ),
                b_client.get(
                    "/api/v3/klines", params={"symbol": pair, "interval": "15m", "limit": 250}
                ),
                b_client.get(
                    "/api/v3/klines", params={"symbol": pair, "interval": "5m", "limit": 250}
                ),
                b_client.get(
                    "/api/v3/klines", params={"symbol": pair, "interval": "1d", "limit": 250}
                ),
                b_client.get("/api/v3/depth", params={"symbol": pair, "limit": 20}),
                b_client.get("/api/v3/aggTrades", params={"symbol": pair, "limit": 200}),
                b_client.get("/api/v3/ticker/24hr", params={"symbol": pair}),
                return_exceptions=True,
            )

        r1h, r4h, r15m, r5m, r1d, rob, rtr, r24 = b_res
        if isinstance(r1h, httpx.Response) and r1h.status_code == 200:
            self._track_weight(r1h.headers)
            bars_1h = self._parse_klines(r1h.json())
        if isinstance(r4h, httpx.Response) and r4h.status_code == 200:
            self._track_weight(r4h.headers)
            bars_4h = self._parse_klines(r4h.json())
        if isinstance(r15m, httpx.Response) and r15m.status_code == 200:
            self._track_weight(r15m.headers)
            bars_15m = self._parse_klines(r15m.json())
        if isinstance(r5m, httpx.Response) and r5m.status_code == 200:
            self._track_weight(r5m.headers)
            bars_5m = self._parse_klines(r5m.json())
        if isinstance(r1d, httpx.Response) and r1d.status_code == 200:
            self._track_weight(r1d.headers)
            bars_1d = self._parse_klines(r1d.json())

        if isinstance(rob, httpx.Response) and rob.status_code == 200:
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

        if isinstance(rtr, httpx.Response) and rtr.status_code == 200:
            self._track_weight(rtr.headers)
            buy_vol = 0.0
            sell_vol = 0.0
            for t in rtr.json():
                qty = float(t.get("q", 0.0))
                is_seller_taker = bool(t.get("m", False))
                if is_seller_taker:
                    cvd_delta -= qty
                    sell_vol += qty
                else:
                    cvd_delta += qty
                    buy_vol += qty
            cvd_delta = round(cvd_delta, 4)
            if (buy_vol + sell_vol) > 0:
                taker_buy_pct = round((buy_vol / (buy_vol + sell_vol)) * 100.0, 1)

        if isinstance(r24, httpx.Response) and r24.status_code == 200:
            self._track_weight(r24.headers)
            t24 = r24.json()
            ticker_24h = {
                "high_24h": float(t24.get("highPrice") or 0.0),
                "low_24h": float(t24.get("lowPrice") or 0.0),
                "quote_vol_24h": float(t24.get("quoteVolume") or 0.0),
                "change_24h_pct": round(float(t24.get("priceChangePercent") or 0.0), 2),
            }

        # Parallel Bybit V5 derivatives + Tier-2 kline failover when Binance is unavailable
        funding_rate = 0.0
        next_funding_ms = 0
        oi_value = 0.0
        oi_delta_pct = 0.0
        retail_long_ratio = 0.5
        bybit_mark_price = 0.0
        try:
            async with httpx.AsyncClient(
                base_url=self.bybit_base, timeout=6.0, transport=self.transport
            ) as by_client:
                by_calls: list[Any] = [
                    by_client.get(
                        "/v5/market/tickers", params={"category": "linear", "symbol": pair}
                    ),
                    by_client.get(
                        "/v5/market/open-interest",
                        params={
                            "category": "linear",
                            "symbol": pair,
                            "intervalTime": "1h",
                            "limit": 2,
                        },
                    ),
                    by_client.get(
                        "/v5/market/account-ratio",
                        params={"category": "linear", "symbol": pair, "period": "1h", "limit": 2},
                    ),
                ]
                if not bars_1h:
                    by_calls.extend(
                        [
                            self._fetch_bybit_klines(by_client, pair, "1h", 250),
                            self._fetch_bybit_klines(by_client, pair, "4h", 250),
                            self._fetch_bybit_klines(by_client, pair, "15m", 250),
                            self._fetch_bybit_klines(by_client, pair, "5m", 250),
                            self._fetch_bybit_klines(by_client, pair, "1d", 250),
                        ]
                    )
                by_res = await asyncio.gather(*by_calls, return_exceptions=True)

                rby, roi, rls = by_res[0], by_res[1], by_res[2]
                if isinstance(rby, httpx.Response) and rby.status_code == 200:
                    items = rby.json().get("result", {}).get("list", [])
                    if items:
                        it0 = items[0]
                        funding_rate = float(it0.get("fundingRate") or 0.0)
                        next_funding_ms = int(it0.get("nextFundingTime") or 0)
                        oi_value = float(it0.get("openInterestValue") or 0.0)
                        bybit_mark_price = float(
                            it0.get("markPrice") or it0.get("lastPrice") or 0.0
                        )
                        if ticker_24h["high_24h"] <= 0:
                            ticker_24h = {
                                "high_24h": float(it0.get("highPrice24h") or 0.0),
                                "low_24h": float(it0.get("lowPrice24h") or 0.0),
                                "quote_vol_24h": float(it0.get("turnover24h") or 0.0),
                                "change_24h_pct": round(
                                    float(it0.get("price24hPcnt") or 0.0) * 100.0, 2
                                ),
                            }
                        if bid <= 0:
                            bid = float(it0.get("bid1Price") or 0.0)
                        if ask <= 0:
                            ask = float(it0.get("ask1Price") or 0.0)

                if isinstance(roi, httpx.Response) and roi.status_code == 200:
                    oi_rows = roi.json().get("result", {}).get("list", [])
                    if len(oi_rows) >= 2:
                        oi_now = float(oi_rows[0].get("openInterest") or 0.0)
                        oi_prev = float(oi_rows[1].get("openInterest") or 0.0)
                        if oi_prev > 0:
                            oi_delta_pct = round((oi_now - oi_prev) / oi_prev, 5)

                if isinstance(rls, httpx.Response) and rls.status_code == 200:
                    ls_rows = rls.json().get("result", {}).get("list", [])
                    if ls_rows:
                        retail_long_ratio = max(
                            0.0, min(1.0, round(float(ls_rows[0].get("buyRatio") or 0.5), 4))
                        )

                if not bars_1h and len(by_res) >= 8:
                    if isinstance(by_res[3], list) and by_res[3]:
                        bars_1h = by_res[3]
                        bars_4h = by_res[4] if isinstance(by_res[4], list) else []
                        bars_15m = by_res[5] if isinstance(by_res[5], list) else []
                        bars_5m = by_res[6] if isinstance(by_res[6], list) else []
                        bars_1d = by_res[7] if isinstance(by_res[7], list) else []
                        source = "live_bybit_public"
        except Exception:
            pass

        # Tier 3 Failover: OKX V5 public real klines if both Binance & Bybit failed
        if not bars_1h:
            try:
                okx_res = await asyncio.gather(
                    self._fetch_okx_klines(symbol, "1h", 250),
                    self._fetch_okx_klines(symbol, "4h", 250),
                    self._fetch_okx_klines(symbol, "15m", 250),
                    self._fetch_okx_klines(symbol, "5m", 250),
                    self._fetch_okx_klines(symbol, "1d", 250),
                    return_exceptions=True,
                )
                if isinstance(okx_res[0], list) and okx_res[0]:
                    bars_1h = okx_res[0]
                    bars_4h = okx_res[1] if isinstance(okx_res[1], list) else []
                    bars_15m = okx_res[2] if isinstance(okx_res[2], list) else []
                    bars_5m = okx_res[3] if isinstance(okx_res[3], list) else []
                    bars_1d = okx_res[4] if isinstance(okx_res[4], list) else []
                    source = "live_okx_public"
            except Exception:
                pass

        if not bars_1h:
            raise RuntimeError(f"All 3 real exchange feeds failed for {symbol}")

        # L2 Orderbook Depth Fallback: Binance api.binance.com/api/v3/depth -> OKX V5 books
        if not bids_raw or not asks_raw:
            try:
                async with httpx.AsyncClient(timeout=5.0, transport=self.transport) as depth_c:
                    r_bn_d = await depth_c.get(
                        "https://api.binance.com/api/v3/depth",
                        params={"symbol": pair, "limit": 20},
                    )
                    if r_bn_d.status_code == 200:
                        ob = r_bn_d.json()
                        raw_b = ob.get("bids", [])
                        raw_a = ob.get("asks", [])
                        if raw_b and raw_a:
                            bid = float(raw_b[0][0])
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
            except Exception:
                pass

        if not bids_raw or not asks_raw:
            try:
                inst = symbol.replace("/", "-")
                async with httpx.AsyncClient(
                    base_url=self.okx_base, timeout=5.0, transport=self.transport
                ) as okx_c:
                    r_okx_d = await okx_c.get(
                        "/api/v5/market/books", params={"instId": inst, "sz": "20"}
                    )
                    if r_okx_d.status_code == 200:
                        data = (r_okx_d.json() or {}).get("data") or []
                        if data:
                            raw_b = data[0].get("bids", [])
                            raw_a = data[0].get("asks", [])
                            if raw_b and raw_a:
                                bid = float(raw_b[0][0])
                                ask = float(raw_a[0][0])
                                bid_depth_usd = sum(float(r[0]) * float(r[1]) for r in raw_b)
                                ask_depth_usd = sum(float(r[0]) * float(r[1]) for r in raw_a)
                                tot = bid_depth_usd + ask_depth_usd
                                if tot > 0:
                                    imbalance = round((bid_depth_usd - ask_depth_usd) / tot, 4)
                                bids_raw = [
                                    {
                                        "price": float(r[0]),
                                        "size_usd": round(float(r[0]) * float(r[1]), 0),
                                    }
                                    for r in raw_b[:5]
                                ]
                                asks_raw = [
                                    {
                                        "price": float(r[0]),
                                        "size_usd": round(float(r[0]) * float(r[1]), 0),
                                    }
                                    for r in raw_a[:5]
                                ]
            except Exception:
                pass

        last_price = bars_1h[-1].close
        if bid <= 0:
            bid = last_price
        if ask <= 0:
            ask = last_price
        if ticker_24h["high_24h"] <= 0 and len(bars_1h) >= 24:
            tail24 = bars_1h[-24:]
            ticker_24h["high_24h"] = max(b.high for b in tail24)
            ticker_24h["low_24h"] = min(b.low for b in tail24)
            ref = bars_1h[-25].close if len(bars_1h) >= 25 else tail24[0].open
            if ref > 0:
                ticker_24h["change_24h_pct"] = round(((last_price - ref) / ref) * 100.0, 2)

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
            "ohlcv_5m": bars_5m,
            "ohlcv_1d": bars_1d,
            "ticker_24h": ticker_24h,
            "best_bid": bid,
            "best_ask": ask,
            "spread_pct": round(spread_pct, 6),
            "next_funding_ms": next_funding_ms,
            "taker_buy_pct": taker_buy_pct,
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
            "source": source,
            "fetched_at": now,
        }
        self._cache[symbol] = (now, bundle)
        return bundle
