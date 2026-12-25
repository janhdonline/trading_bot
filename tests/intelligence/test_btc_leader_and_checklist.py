from __future__ import annotations

import pytest

from core.schemas import MarketSnapshot, OHLCVBar, PluginSignal
from intelligence.confluence_gate import ConfluenceGate
from plugins.derivatives_radar.adapter import DerivativesRadarPlugin


def _bull_signals(sniper_ready: bool = True) -> list[PluginSignal]:
    return [
        PluginSignal(
            module_id="ta_indicators",
            bias="BULLISH",
            score=84.0,
            confidence=0.82,
            summary="TA bull",
            metrics={
                "mtf_alignment": "ALIGNED_BULL",
                "macro_ema200_bias": "BULLISH",
                "sniper_long_ready": sniper_ready,
                "sniper_short_ready": False,
                "fomo_chasing": False,
                "trigger_price": 150.0,
            },
        ),
        PluginSignal(
            module_id="market_structure",
            bias="BULLISH",
            score=86.0,
            confidence=0.85,
            summary="Structure bull",
            metrics={"rr_ratio": 2.6},
        ),
        PluginSignal(
            module_id="orderflow_radar",
            bias="BULLISH",
            score=85.0,
            confidence=0.84,
            summary="Orderflow bull",
        ),
        PluginSignal(
            module_id="derivatives_radar",
            bias="BULLISH",
            score=82.0,
            confidence=0.80,
            summary="Derivatives healthy",
            metrics={"crowded_retail_long": False, "crowded_retail_short": False},
        ),
        PluginSignal(
            module_id="macro_regime",
            bias="BULLISH",
            score=80.0,
            confidence=0.80,
            summary="Macro clear",
        ),
        PluginSignal(
            module_id="ml_regime_calibrator",
            bias="BULLISH",
            score=82.0,
            confidence=0.80,
            summary="Trending regime",
            metrics={"regime_quality": "TRENDING_CLEAN"},
        ),
    ]


def test_btc_macro_leader_blocks_counter_trend_altcoin_long() -> None:
    gate = ConfluenceGate(min_score=85.0, min_aligned_plugins=4)
    res = gate.evaluate(
        _bull_signals(sniper_ready=True),
        symbol="SOL/USDT",
        btc_macro_bias="BEARISH",
    )
    assert res.passed is False
    assert any("BTC Macro Leader is BEARISH" in r for r in res.reasons)
    btc_item = next(c for c in res.checklist_6pt if c["label"] == "BTC Macro Leader")
    assert btc_item["ok"] is False


def test_btc_macro_leader_allows_aligned_s_tier_altcoin_long() -> None:
    gate = ConfluenceGate(min_score=85.0, min_aligned_plugins=4)
    res = gate.evaluate(
        _bull_signals(sniper_ready=True),
        symbol="SOL/USDT",
        btc_macro_bias="BULLISH",
    )
    assert res.passed is True
    assert res.side == "LONG"
    assert res.setup_grade == "S-TIER"
    assert len(res.checklist_6pt) == 6
    assert all(c["ok"] for c in res.checklist_6pt)
    assert "GO LONG (S-TIER)" in res.trigger_plan


@pytest.mark.asyncio
async def test_derivatives_radar_penalizes_crowded_retail_long_ratio() -> None:
    candles = [
        OHLCVBar(
            timestamp=1_700_000_000_000 + i * 3_600_000,
            open=100,
            high=101,
            low=99,
            close=100,
            volume=10,
        )
        for i in range(10)
    ]
    snap = MarketSnapshot(
        symbol="BTC/USDT",
        timeframe="1h",
        ohlcv=candles,
        price=100.0,
        bid=99.99,
        ask=100.01,
        spread_pct=0.0002,
        funding_rate=0.0001,
        oi_delta_pct=0.012,
        retail_long_ratio=0.76,
    )
    sig = await DerivativesRadarPlugin().analyze(snap)
    assert sig.ok is True
    assert sig.metrics["crowded_retail_long"] is True
    assert "retail" in sig.summary.lower() or "crowded" in sig.summary.lower()
