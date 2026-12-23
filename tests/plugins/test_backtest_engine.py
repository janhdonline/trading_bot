import pytest

from core.schemas import OHLCVBar
from plugins.backtest_engine.adapter import run_backtest


@pytest.mark.asyncio
async def test_backtest_engine_replays_bars_with_risk_engine():
    bars = [
        OHLCVBar(
            timestamp=1700000000000 + i * 3600000,
            open=100.0 + i * 0.4,
            high=101.0 + i * 0.4,
            low=99.0 + i * 0.4,
            close=100.5 + i * 0.4,
            volume=500.0 + i * 5,
        )
        for i in range(80)
    ]
    res = await run_backtest("BTC/USDT", bars, equity_usd=10000.0)
    assert res["symbol"] == "BTC/USDT"
    assert res["trades_simulated"] >= 1
    assert "fee_model" in res
    assert "oos_metrics" in res
    assert "profit_factor" in res
    assert "oos_expectancy_pct" in res
    assert res["metrics"]["win_rate_pct"] >= 0.0
