from __future__ import annotations

import base64
import json
from datetime import datetime, timezone

import httpx
import pytest
from fastapi.testclient import TestClient

from connectors.exchanges.public_feed import PublicMarketFeed
from connectors.exchanges.ws_stream import parse_mini_ticker, parse_ws_event
from connectors.integrations_store import IntegrationsStore
from core.indicators import (
    compute_chart_indicators,
    compute_daily_session_vwap,
    validate_ohlcv_bars,
)
from core.schemas import MarketSnapshot, OHLCVBar
from dashboard.api.app import create_app
from dashboard.api.sync_worker import LiveSyncWorker
from intelligence.knowledge_base import KnowledgeBase
from plugins.ta_indicators.adapter import TAIndicatorsPlugin


def _make_bars(
    n: int = 250, start_ms: int | None = None, step_ms: int = 3_600_000
) -> list[OHLCVBar]:
    base = start_ms or int(datetime(2026, 12, 10, 0, 0, tzinfo=timezone.utc).timestamp() * 1000)
    bars: list[OHLCVBar] = []
    px = 100.0
    for i in range(n):
        ts = base + i * step_ms
        # Trending upward with cyclical swings
        chg = 0.4 + ((i % 7) - 3) * 0.25
        o = px
        c = max(10.0, px + chg)
        h = max(o, c) + 0.6
        lo = min(o, c) - 0.5
        bars.append(
            OHLCVBar(
                timestamp=ts,
                open=round(o, 4),
                high=round(h, 4),
                low=round(lo, 4),
                close=round(c, 4),
                volume=100.0 + (i % 5) * 40.0,
            )
        )
        px = c
    return bars


def test_validate_ohlcv_bars_fixes_bounds_dedups_and_sorts():
    raw = [
        OHLCVBar(timestamp=2000, open=10.0, high=9.0, low=11.0, close=10.5, volume=5.0),
        OHLCVBar(timestamp=1000, open=10.0, high=11.0, low=9.0, close=10.2, volume=3.0),
        OHLCVBar(timestamp=1000, open=10.0, high=11.5, low=9.5, close=10.4, volume=4.0),
    ]
    clean = validate_ohlcv_bars(raw)
    assert len(clean) == 2
    assert clean[0].timestamp == 1000
    assert clean[0].close == 10.4
    assert clean[1].high == 10.5
    assert clean[1].low == 10.0


@pytest.mark.asyncio
async def test_chart_and_ta_engine_ema200_and_utc_session_vwap_parity():
    bars = _make_bars(250)
    ind = compute_chart_indicators(bars)
    assert len(ind["ema200"]) == 250
    # True EMA 200 on an uptrend must sit distinctly below EMA 50 (no silent EMA50 fallback!)
    assert ind["ema200"][-1]["value"] < ind["ema50"][-1]["value"]
    assert len(ind["bb_upper"]) > 200
    assert ind["bb_upper"][-1]["value"] > ind["bb_lower"][-1]["value"]
    assert all(0.0 <= r["value"] <= 100.0 for r in ind["rsi14"])
    assert len(ind["macd"]["line"]) > 100
    assert ind["sr_levels"]["resistance"] > ind["sr_levels"]["support"] > 0

    # Verify Daily Session VWAP resets at 00:00 UTC day boundary
    day1_23 = int(datetime(2026, 12, 20, 23, 0, tzinfo=timezone.utc).timestamp() * 1000)
    day2_00 = int(datetime(2026, 12, 21, 0, 0, tzinfo=timezone.utc).timestamp() * 1000)
    reset_bars = [
        OHLCVBar(timestamp=day1_23, open=100, high=102, low=98, close=100, volume=1000),
        OHLCVBar(timestamp=day2_00, open=200, high=203, low=197, close=200, volume=10),
    ]
    vw = compute_daily_session_vwap(reset_bars)
    assert vw[0]["value"] == 100.0
    assert vw[1]["value"] == 200.0  # Clean UTC midnight reset!

    # Chart VWAP === TAIndicatorsPlugin VWAP parity
    px = bars[-1].close
    snap = MarketSnapshot(
        symbol="BTC/USDT",
        price=px,
        bid=px - 0.1,
        ask=px + 0.1,
        spread_pct=0.001,
        ohlcv=bars,
    )
    ta_sig = await TAIndicatorsPlugin().analyze(snap)
    assert abs(ta_sig.metrics["vwap"] - ind["vwap"][-1]["value"]) < 0.01


def test_parse_ws_event_supports_miniticker_bookticker_and_bybit():
    mini = json.dumps(
        {
            "stream": "btcusdt@miniTicker",
            "data": {
                "s": "BTCUSDT",
                "c": "98000.5",
                "o": "95000.0",
                "h": "99000.0",
                "l": "94500.0",
                "q": "2500000000",
            },
        }
    )
    evt = parse_ws_event(mini)
    assert evt is not None
    assert evt["kind"] == "ticker"
    assert evt["symbol"] == "BTC/USDT"
    assert evt["price"] == 98000.5
    assert evt["change_24h_pct"] == round(((98000.5 - 95000.0) / 95000.0) * 100.0, 2)
    assert parse_mini_ticker(mini) == ("BTC/USDT", 98000.5)

    book = json.dumps(
        {"stream": "ethusdt@bookTicker", "data": {"s": "ETHUSDT", "b": "3400.1", "a": "3400.5"}}
    )
    bevt = parse_ws_event(book)
    assert bevt is not None
    assert bevt["kind"] == "book"
    assert bevt["bid"] == 3400.1
    assert bevt["ask"] == 3400.5
    assert bevt["spread_pct"] > 0

    bybit = json.dumps(
        {
            "topic": "tickers.SOLUSDT",
            "data": {
                "symbol": "SOLUSDT",
                "lastPrice": "195.2",
                "prevPrice24h": "190.0",
                "bid1Price": "195.1",
                "ask1Price": "195.3",
                "nextFundingTime": "1766678400000",
            },
        }
    )
    yevt = parse_ws_event(bybit)
    assert yevt is not None
    assert yevt["source"] == "bybit_ws"
    assert yevt["symbol"] == "SOL/USDT"
    assert yevt["next_funding_ms"] == 1766678400000


@pytest.mark.asyncio
async def test_public_feed_3tier_failover_binance_to_bybit_to_okx():
    bars = _make_bars(40)
    bybit_rows = [
        [str(b.timestamp), str(b.open), str(b.high), str(b.low), str(b.close), str(b.volume)]
        for b in reversed(bars)
    ]

    def bybit_handler(request: httpx.Request) -> httpx.Response:
        if "binance.vision" in str(request.url):
            return httpx.Response(503, json={"error": "down"})
        if "/v5/market/kline" in request.url.path:
            return httpx.Response(200, json={"result": {"list": bybit_rows}})
        if "/v5/market/tickers" in request.url.path:
            return httpx.Response(
                200,
                json={
                    "result": {
                        "list": [
                            {
                                "fundingRate": "0.0001",
                                "nextFundingTime": "1766678400000",
                                "openInterestValue": "500000000",
                                "markPrice": str(bars[-1].close),
                                "bid1Price": str(bars[-1].close - 0.1),
                                "ask1Price": str(bars[-1].close + 0.1),
                            }
                        ]
                    }
                },
            )
        return httpx.Response(200, json={"result": {"list": []}})

    feed_bybit = PublicMarketFeed(transport=httpx.MockTransport(bybit_handler))
    bundle = await feed_bybit.fetch_live_bundle("BTC/USDT")
    assert bundle["source"] == "live_bybit_public"
    assert len(bundle["snapshot"].ohlcv) == 40
    assert bundle["next_funding_ms"] == 1766678400000

    # Now fail BOTH Binance and Bybit -> OKX Tier-3 failover
    okx_rows = [
        [str(b.timestamp), str(b.open), str(b.high), str(b.low), str(b.close), str(b.volume)]
        for b in reversed(bars)
    ]

    def okx_handler(request: httpx.Request) -> httpx.Response:
        if "okx.com" in str(request.url):
            return httpx.Response(200, json={"data": okx_rows})
        return httpx.Response(503, json={"error": "down"})

    feed_okx = PublicMarketFeed(transport=httpx.MockTransport(okx_handler))
    bundle_okx = await feed_okx.fetch_live_bundle("ETH/USDT")
    assert bundle_okx["source"] == "live_okx_public"
    assert len(bundle_okx["snapshot"].ohlcv) == 40


def test_sync_worker_live_candle_rollover_and_real_bid_ask_snapshot(tmp_path):
    store = IntegrationsStore(config_path=tmp_path / "int.json")
    kb = KnowledgeBase(db_path=tmp_path / "kb.db")
    worker = LiveSyncWorker(integrations=store, kb=kb)

    last_ts = worker.bars_5m_by_symbol["BTC/USDT"][-1].timestamp
    before_len = len(worker.bars_5m_by_symbol["BTC/USDT"])
    # Tick inside same 5m candle -> updates close/high without appending
    worker.apply_live_price("BTC/USDT", 99999.0, now_ms=last_ts + 60_000)
    assert len(worker.bars_5m_by_symbol["BTC/USDT"]) == before_len
    assert worker.bars_5m_by_symbol["BTC/USDT"][-1].close == 99999.0

    # Tick past 5m boundary -> rolls over cleanly into a new candle!
    worker.apply_live_price("BTC/USDT", 100123.0, now_ms=last_ts + 305_000)
    assert len(worker.bars_5m_by_symbol["BTC/USDT"]) == before_len + 1
    assert worker.bars_5m_by_symbol["BTC/USDT"][-1].open == 100123.0

    # Real bid/ask from WS bookTicker propagates straight into build_snapshot()
    worker.apply_ws_event(
        {"kind": "book", "symbol": "BTC/USDT", "bid": 100120.0, "ask": 100126.0}
    )
    snap = worker.build_snapshot("BTC/USDT")
    assert snap.bid == 100120.0
    assert snap.ask == 100126.0
    assert snap.spread_pct == round(6.0 / 100123.0, 6)


def test_v72_state_all_timeframes_indicators_and_freshness(tmp_path, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setenv("DASHBOARD_USERNAME", "admin")
    monkeypatch.setenv("DASHBOARD_PASSWORD", "test-pass")
    monkeypatch.setenv("QUANT_DB_PATH", str(tmp_path / "v72.db"))
    monkeypatch.setenv("QUANT_ENABLE_BG_SYNC", "0")

    app = create_app()
    client = TestClient(app)
    token = base64.b64encode(b"admin:test-pass").decode()
    auth = {"Authorization": f"Basic {token}", "X-Requested-With": "quant-ui"}

    for tf in ("5m", "15m", "1h", "4h", "1d"):
        r = client.get(f"/api/state?symbol=ETH/USDT&timeframe={tf}", headers=auth)
        assert r.status_code == 200
        d = r.json()
        assert d["version"].startswith(("7.", "8.", "9."))
        assert d["timeframe"] == tf
        assert "ticker_24h" in d and "spread_bps" in d["ticker_24h"]
        assert "data_freshness" in d and d["data_freshness"]["candle_close_sec"] > 0
        assert "rsi14" in d["indicators"] and "macd" in d["indicators"]
        assert "bb_upper" in d["indicators"] and "ema200" in d["indicators"]
        assert len(d["scanner"]) == 5
        assert all("sparkline" in row and len(row["sparkline"]) >= 10 for row in d["scanner"])
