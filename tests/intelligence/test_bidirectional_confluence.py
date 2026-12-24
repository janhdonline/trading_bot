import pytest
from cryptography.fernet import Fernet

from connectors.llm.universal_llm import UniversalLLMClient
from core.risk_engine import RiskEngine
from core.schemas import FactSheet, PluginSignal
from intelligence.ai_council import AICouncil
from intelligence.confluence_gate import ConfluenceGate


def test_confluence_gate_passes_a_plus_short_in_bear_regime():
    gate = ConfluenceGate(min_score=85.0, min_aligned_plugins=4)
    bear_signals = [
        PluginSignal(
            module_id="ta_indicators",
            score=10.0,
            bias="BEARISH",
            metrics={"mtf_alignment": "ALIGNED_BEAR"},
        ),
        PluginSignal(module_id="market_structure", score=12.0, bias="BEARISH"),
        PluginSignal(module_id="orderflow_radar", score=10.0, bias="BEARISH"),
        PluginSignal(
            module_id="derivatives_radar",
            score=20.0,
            bias="BEARISH",
            veto_reason="VETO_CROWDED_FUNDING",  # crowded longs should NOT veto a SHORT
        ),
        PluginSignal(module_id="macro_regime", score=15.0, bias="BEARISH"),
        PluginSignal(
            module_id="ml_regime_calibrator",
            score=12.0,
            bias="BEARISH",
            metrics={"regime_quality": "CLEAN_TREND"},
        ),
    ]
    res = gate.evaluate(bear_signals)
    assert res.passed is True
    assert res.side == "SHORT"
    assert res.score >= 85.0
    assert res.aligned_plugins == 6


def test_confluence_gate_blocks_short_when_crowded_short_funding():
    gate = ConfluenceGate(min_score=85.0, min_aligned_plugins=4)
    bear_crowded = [
        PluginSignal(
            module_id="ta_indicators",
            score=10.0,
            bias="BEARISH",
            metrics={"mtf_alignment": "ALIGNED_BEAR"},
        ),
        PluginSignal(module_id="market_structure", score=12.0, bias="BEARISH"),
        PluginSignal(module_id="orderflow_radar", score=10.0, bias="BEARISH"),
        PluginSignal(
            module_id="derivatives_radar",
            score=80.0,
            bias="BULLISH",
            veto_reason="VETO_CROWDED_SHORT_FUNDING",
        ),
        PluginSignal(module_id="macro_regime", score=15.0, bias="BEARISH"),
        PluginSignal(
            module_id="ml_regime_calibrator",
            score=12.0,
            bias="BEARISH",
            metrics={"regime_quality": "CLEAN_TREND"},
        ),
    ]
    res = gate.evaluate(bear_crowded)
    assert res.passed is False
    assert res.side == "NONE"


@pytest.mark.asyncio
async def test_ai_council_quant_short_zone_levels_when_llm_unconfigured(tmp_path):
    llm = UniversalLLMClient(
        config_path=tmp_path / "llm.json",
        master_key=Fernet.generate_key().decode(),
    )
    council = AICouncil(llm, RiskEngine(), enforce_confluence_gate=True)
    fact = FactSheet(
        symbol="BTC/USDT",
        price=60000.0,
        spread_pct=0.0002,
        funding_rate=0.0001,
        atr_14=500.0,
        resistance_levels=[61000.0],
        support_levels=[57000.0],
        mtf_alignment="ALIGNED_BEAR",
        confluence_score=89.0,
        aligned_plugins=5,
        total_plugins=6,
        confluence_passed=True,
        recommended_side="SHORT",
        confluence_reasons=["A+ SHORT Confluence passed (89.0/100, 5/6 aligned)"],
    )
    dossier = await council.evaluate(fact)
    assert dossier.verdict == "A+ SHORT ZONE"
    assert dossier.side == "SHORT"
    assert dossier.stop_loss > dossier.entry_price
    assert dossier.take_profit_1 < dossier.entry_price
    assert dossier.risk_verdict is not None and dossier.risk_verdict.approved is True
