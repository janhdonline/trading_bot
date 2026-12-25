from __future__ import annotations

from core.schemas import PluginSignal
from intelligence.confluence_gate import ConfluenceGate


def _s_plus_signals(s_plus_ready: bool = True) -> list[PluginSignal]:
    return [
        PluginSignal(
            module_id="ta_indicators",
            bias="BULLISH",
            score=92.0 if s_plus_ready else 84.0,
            confidence=0.88,
            summary="TA S+ ULTRA bull",
            metrics={
                "mtf_alignment": "ALIGNED_BULL",
                "macro_ema200_bias": "BULLISH",
                "htf_stack_bull": True,
                "htf_stack_bear": False,
                "ema200_slope_24h": 0.0042,
                "vol_ratio_20": 1.45,
                "adx": 24.0,
                "sniper_long_ready": True,
                "sniper_short_ready": False,
                "s_plus_long_ready": s_plus_ready,
                "s_plus_short_ready": False,
                "fomo_chasing": False,
                "trigger_price": 3250.0,
                "trigger_distance_pct": -0.45,
            },
        ),
        PluginSignal(
            module_id="market_structure",
            bias="BULLISH",
            score=88.0,
            confidence=0.85,
            summary="Structure bull",
            metrics={"rr_ratio": 2.6},
        ),
        PluginSignal(
            module_id="orderflow_radar",
            bias="BULLISH",
            score=86.0,
            confidence=0.84,
            summary="Orderflow bull",
        ),
        PluginSignal(
            module_id="derivatives_radar",
            bias="BULLISH",
            score=84.0,
            confidence=0.80,
            summary="Derivatives healthy",
            metrics={"crowded_retail_long": False, "crowded_retail_short": False},
        ),
        PluginSignal(
            module_id="macro_regime",
            bias="BULLISH",
            score=82.0,
            confidence=0.80,
            summary="Macro clear",
        ),
        PluginSignal(
            module_id="ml_regime_calibrator",
            bias="BULLISH",
            score=84.0,
            confidence=0.82,
            summary="Clean trend",
            metrics={"regime_quality": "CLEAN_TREND"},
        ),
    ]


def test_confluence_gate_awards_s_plus_ultra_with_8pt_shield() -> None:
    gate = ConfluenceGate(min_score=85.0, min_aligned_plugins=4)
    res = gate.evaluate(
        _s_plus_signals(s_plus_ready=True),
        symbol="ETH/USDT",
        btc_macro_bias="BULLISH",
        exchange_basis_pct=0.0004,
    )
    assert res.passed is True
    assert res.setup_grade == "S+ ULTRA"
    assert res.pair_edge_tier == "TIER_1"
    assert res.trigger_distance_pct == -0.45
    assert len(res.checklist_8pt) == 8
    assert all(item["ok"] for item in res.checklist_8pt)


def test_confluence_gate_vetoes_cross_exchange_basis_dislocation() -> None:
    gate = ConfluenceGate(min_score=85.0, min_aligned_plugins=4)
    res = gate.evaluate(
        _s_plus_signals(s_plus_ready=True),
        symbol="ETH/USDT",
        btc_macro_bias="BULLISH",
        exchange_basis_pct=0.0085,  # 0.85% > 0.35% threshold
    )
    assert res.passed is False
    assert any("basis dislocated" in r.lower() for r in res.reasons)
    sm_item = next(c for c in res.checklist_8pt if c["label"] == "Smart Money & Basis")
    assert sm_item["ok"] is False


def test_caution_pair_cannot_receive_s_plus_ultra_grade() -> None:
    gate = ConfluenceGate(min_score=85.0, min_aligned_plugins=4)
    res = gate.evaluate(
        _s_plus_signals(s_plus_ready=True),
        symbol="XRP/USDT",
        btc_macro_bias="BULLISH",
        exchange_basis_pct=0.0002,
    )
    assert res.passed is True
    assert res.pair_edge_tier == "CAUTION"
    assert res.setup_grade != "S+ ULTRA"
