from core.schemas import OHLCVBar
from plugins.backtest_engine.adapter import monte_carlo_drawdown_p95
from research.real_data_lab import load_cached_bars, save_cached_bars


def test_monte_carlo_drawdown_and_cache_roundtrip(tmp_path):
    p95_dd, ruin_pct = monte_carlo_drawdown_p95([1.5, -0.8, 2.0, -0.9, 1.2, -0.7], iterations=200)
    assert p95_dd <= 0.0
    assert 0.0 <= ruin_pct <= 100.0

    bars = [
        OHLCVBar(
            timestamp=1700000000000 + i * 3600000,
            open=100,
            high=101,
            low=99,
            close=100.5,
            volume=10,
        )
        for i in range(5)
    ]
    save_cached_bars("BTC/USDT", bars, interval="1h", cache_dir=tmp_path)
    loaded = load_cached_bars("BTC/USDT", interval="1h", cache_dir=tmp_path)
    assert len(loaded) == 5
    assert loaded[0].timestamp == bars[0].timestamp
