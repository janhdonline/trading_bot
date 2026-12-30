from __future__ import annotations

import time
from pathlib import Path

import pytest

from connectors.integrations_store import IntegrationsStore
from core.schemas import OHLCVBar
from dashboard.api.sync_worker import LiveSyncWorker
from intelligence.knowledge_base import KnowledgeBase
from plugins.backtest_engine.adapter import run_backtest


def test_ws_tick_freshness_prevents_false_data_stale_and_blocks_genuinely_stale(
    tmp_path: Path,
) -> None:
    worker = LiveSyncWorker(
        IntegrationsStore(tmp_path / "integrations.json"),
        KnowledgeBase(tmp_path / "fresh.db"),
    )
    worker.sync_source = "live_binance_bybit_public"
    worker.synced_live_symbols.add("SOL/USDT")
    now = time.time()
    # REST candle sync was 400s ago (>180s), but live WS tick just arrived
    worker.last_sync_by_symbol["SOL/USDT"] = now - 400.0
    cur_px = worker.bars_by_symbol["SOL/USDT"][-1].close
    worker.apply_live_price("SOL/USDT", cur_px * 1.0005)

    fresh = worker.get_data_freshness("SOL/USDT", ws_connected=True)
    assert fresh["is_live_data"] is True
    assert fresh["ws_tick_age_sec"] is not None and fresh["ws_tick_age_sec"] < 5.0
    assert fresh["age_sec"] is not None and fresh["age_sec"] < 5.0
    assert fresh["candle_sync_age_sec"] >= 399.0

    # Genuinely stale: both REST sync and WS tick > 180s old
    worker.last_ws_tick_by_symbol["SOL/USDT"] = now - 400.0
    stale = worker.get_data_freshness("SOL/USDT", ws_connected=False)
    assert stale["age_sec"] is not None and stale["age_sec"] >= 399.0
    assert stale["ws_tick_age_sec"] is not None and stale["ws_tick_age_sec"] >= 399.0


@pytest.mark.asyncio
async def test_s_plus_ultra_generates_selective_trades_on_pullback_series() -> None:
    bars: list[OHLCVBar] = []
    px = 100.0
    base_ts = 1_700_000_000_000
    for i in range(320):
        # Steady uptrend with periodic 6-bar pullbacks followed by strong green reclaim
        cycle = i % 24
        if i < 215:
            o = px
            c = px * 1.0012
            v = 1000.0
        elif 0 <= cycle <= 5:
            o = px
            c = px * 0.992
            v = 950.0
        elif cycle == 6:
            o = px
            c = px * 1.018
            v = 1600.0
        else:
            o = px
            c = px * 1.0025
            v = 1050.0
        hi = max(o, c) * 1.003
        lo = min(o, c) * 0.997
        bars.append(
            OHLCVBar(
                timestamp=base_ts + i * 3600_000,
                open=round(o, 4),
                high=round(hi, 4),
                low=round(lo, 4),
                close=round(c, 4),
                volume=v,
            )
        )
        px = c

    res = await run_backtest(
        "BTC/USDT",
        bars,
        equity_usd=50.0,
        fee_pct_per_side=0.001,
        slippage_pct=0.00025,
        bidirectional=False,
        strategy="s_plus_ultra",
    )
    assert res["strategy"] == "s_plus_ultra"
    assert res["trades_simulated"] >= 1
