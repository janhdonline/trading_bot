from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from connectors.macro.econ_calendar import EconomicCalendarFeed
from connectors.macro.fundamental_sentiment_feed import FundamentalSentimentFeed
from connectors.macro.intermarket_feed import IntermarketFeed, is_tradfi_weekend
from intelligence.knowledge_base import KnowledgeBase


@pytest.mark.asyncio
async def test_intermarket_feed_query1_fallback_to_query2_and_weekend_freshness() -> None:
    calls: list[str] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        calls.append(url)
        if "query1.finance.yahoo.com" in url:
            return httpx.Response(503, text="query1 unavailable")
        # query2 succeeds
        if "DX-Y.NYB" in url:
            prev, last = 104.5, 103.8  # -0.67% falling DXY
        elif "%5ETNX" in url or "^TNX" in url:
            prev, last = 4.20, 4.18
        elif "%5EGSPC" in url or "^GSPC" in url:
            prev, last = 5900.0, 5945.0  # +0.76% rising SPX
        else:
            prev, last = 21000.0, 21210.0  # +1.00% rising NDX
        payload = {
            "chart": {
                "result": [
                    {
                        "meta": {"regularMarketPrice": last, "chartPreviousClose": prev},
                        "indicators": {"quote": [{"close": [prev, last]}]},
                    }
                ]
            }
        }
        return httpx.Response(200, json=payload)

    transport = httpx.MockTransport(_handler)
    feed = IntermarketFeed(ttl_sec=900.0, transport=transport)

    weekday_dt = datetime(2026, 12, 29, 14, 0, tzinfo=UTC)  # Tuesday
    snap = await feed.fetch(now_utc=weekday_dt)
    assert snap["source"] == "yahoo_query2"
    assert snap["macro_stance"] == "RISK_ON"
    assert snap["assets"]["DXY"]["change_24h_pct"] < -0.5
    assert snap["assets"]["SPX"]["change_24h_pct"] > 0.5
    assert snap["stale"] is False
    assert snap["is_weekend_closed"] is False

    # Cached call within 15m TTL makes zero additional HTTP requests
    call_count = len(calls)
    snap_cached = await feed.fetch(now_utc=weekday_dt)
    assert len(calls) == call_count
    assert snap_cached["macro_stance"] == "RISK_ON"

    # Weekend TradFi check: Saturday never triggers stale=True even if cache is hours old
    sat_dt = datetime(2027, 1, 2, 15, 0, tzinfo=UTC)  # Saturday
    assert is_tradfi_weekend(sat_dt) is True
    snap_wknd = await feed.fetch(now_utc=sat_dt)
    assert snap_wknd["is_weekend_closed"] is True
    assert snap_wknd["stale"] is False


@pytest.mark.asyncio
async def test_econ_calendar_6h_firestore_cache_blackout_and_local_fallback(
    tmp_path: Path,
) -> None:
    kb = KnowledgeBase(db_path=tmp_path / "macro_cal.db")
    local_cal = tmp_path / "events_calendar.json"
    local_cal.write_text(
        json.dumps(
            {
                "events": [
                    {
                        "name": "FOMC Rate Decision",
                        "impact": "HIGH",
                        "timestamp_utc": "2027-01-27T19:00:00Z",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    ff_hits = 0

    def _ff_handler(_req: httpx.Request) -> httpx.Response:
        nonlocal ff_hits
        ff_hits += 1
        return httpx.Response(
            200,
            json=[
                {
                    "title": "US Core CPI m/m",
                    "country": "USD",
                    "date": "2026-12-29T13:30:00-00:00",
                    "impact": "High",
                },
                {
                    "title": "EUR German ZEW",
                    "country": "EUR",
                    "date": "2026-12-29T10:00:00-00:00",
                    "impact": "High",
                },
            ],
        )

    cal = EconomicCalendarFeed(
        events_path=local_cal,
        state_store=kb,
        ttl_sec=21600.0,
        transport=httpx.MockTransport(_ff_handler),
    )

    # -20m before US Core CPI (inside -30m/+15m blackout window!)
    t_blackout = datetime(2026, 12, 29, 13, 10, tzinfo=UTC)
    status = await cal.check_blackout_window(now_utc=t_blackout)
    assert status["in_blackout"] is True
    assert status["active_event"] == "US Core CPI m/m"
    assert ff_hits == 1
    assert kb.get_system_state("econ_calendar_cache_v9") is not None

    # Cold-start second instance reads 6h cache from state_store without hitting HTTP
    def _fail_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="offline")

    cal_restored = EconomicCalendarFeed(
        events_path=local_cal,
        state_store=kb,
        ttl_sec=21600.0,
        transport=httpx.MockTransport(_fail_handler),
    )
    status2 = await cal_restored.check_blackout_window(
        now_utc=datetime(2026, 12, 29, 13, 40, tzinfo=UTC)  # +10m after CPI -> still blackout
    )
    assert status2["in_blackout"] is True

    # Pure offline instance with empty cache falls back cleanly to local events_calendar.json
    kb_empty = KnowledgeBase(db_path=tmp_path / "empty.db")
    cal_offline = EconomicCalendarFeed(
        events_path=local_cal,
        state_store=kb_empty,
        transport=httpx.MockTransport(_fail_handler),
    )
    st_fomc = await cal_offline.check_blackout_window(
        now_utc=datetime(2027, 1, 27, 18, 45, tzinfo=UTC)
    )
    assert st_fomc["in_blackout"] is True
    assert st_fomc["active_event"] == "FOMC Rate Decision"


@pytest.mark.asyncio
async def test_fundamental_sentiment_14d_trim_fear_greed_and_black_swan() -> None:
    # Build 45 days of DeFiLlama history to verify strict 14-day RAM trimming
    llama_rows = [
        {
            "date": str(1_700_000_000 + i * 86400),
            "totalCirculatingUSD": {"peggedUSD": 160_000_000_000.0 + i * 250_000_000.0},
        }
        for i in range(45)
    ]

    def _handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "stablecoins.llama.fi" in url:
            return httpx.Response(200, json=llama_rows)
        if "api.alternative.me" in url:
            return httpx.Response(
                200,
                json={"data": [{"value": "73", "value_classification": "Greed"}]},
            )
        return httpx.Response(404)

    feed = FundamentalSentimentFeed(ttl_sec=900.0, transport=httpx.MockTransport(_handler))
    res = await feed.fetch(headlines=["Bitcoin ETF inflows reach weekly high"])
    assert res["trimmed_days_kept"] == 14
    assert res["stablecoin_mcap_usd"] > 170_000_000_000.0
    assert res["stablecoin_7d_change_pct"] > 0.0
    assert res["fear_greed_value"] == 73
    assert res["fear_greed_label"] == "Greed"
    assert res["black_swan_active"] is False

    # Inject a systemic black swan headline -> immediate flag without new HTTP errors
    res_swan = await feed.fetch(
        headlines=["URGENT: Major exchange withdrawals halted after exploit drained hot wallet"]
    )
    assert res_swan["black_swan_active"] is True
    assert res_swan["black_swan_reason"] is not None
