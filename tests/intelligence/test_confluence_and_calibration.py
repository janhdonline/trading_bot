import pytest
from cryptography.fernet import Fernet

from connectors.llm.universal_llm import UniversalLLMClient
from core.risk_engine import RiskEngine
from core.schemas import FactSheet, PluginSignal, TradeDossier
from intelligence.ai_council import AICouncil
from intelligence.confluence_gate import ConfluenceGate
from intelligence.knowledge_base import KnowledgeBase


def test_confluence_gate_abstains_on_low_score_or_chop():
    gate = ConfluenceGate(min_score=85.0, min_aligned_plugins=4)
    choppy = [
        PluginSignal(
            module_id="ta_indicators",
            score=52.0,
            bias="NEUTRAL",
            metrics={"mtf_alignment": "MIXED"},
        ),
        PluginSignal(module_id="market_structure", score=55.0, bias="NEUTRAL"),
        PluginSignal(module_id="orderflow_radar", score=48.0, bias="NEUTRAL"),
        PluginSignal(module_id="derivatives_radar", score=60.0, bias="NEUTRAL"),
        PluginSignal(module_id="macro_regime", score=50.0, bias="NEUTRAL"),
        PluginSignal(
            module_id="ml_regime_calibrator",
            score=35.0,
            bias="BEARISH",
            metrics={"regime_quality": "CHOP_NOISE"},
        ),
    ]
    res = gate.evaluate(choppy)
    assert res.passed is False
    assert any("CHOP_NOISE" in r for r in res.reasons)


def test_confluence_gate_passes_only_on_high_conviction_alignment():
    gate = ConfluenceGate(min_score=85.0, min_aligned_plugins=4)
    a_plus = [
        PluginSignal(
            module_id="ta_indicators",
            score=90.0,
            bias="BULLISH",
            metrics={"mtf_alignment": "ALIGNED_BULL"},
        ),
        PluginSignal(module_id="market_structure", score=92.0, bias="BULLISH"),
        PluginSignal(module_id="orderflow_radar", score=88.0, bias="BULLISH"),
        PluginSignal(module_id="derivatives_radar", score=82.0, bias="BULLISH"),
        PluginSignal(module_id="macro_regime", score=85.0, bias="BULLISH"),
        PluginSignal(
            module_id="ml_regime_calibrator",
            score=88.0,
            bias="BULLISH",
            metrics={"regime_quality": "CLEAN_TREND"},
        ),
    ]
    res = gate.evaluate(a_plus)
    assert res.passed is True
    assert res.score >= 85.0
    assert res.aligned_plugins == 6


@pytest.mark.asyncio
async def test_ai_council_strict_abstention_skips_llm_when_gate_fails(tmp_path):
    llm = UniversalLLMClient(
        config_path=tmp_path / "llm.json",
        master_key=Fernet.generate_key().decode(),
    )
    council = AICouncil(llm, RiskEngine(), enforce_confluence_gate=True)
    fact = FactSheet(
        symbol="BTC/USDT",
        price=95000.0,
        spread_pct=0.0002,
        confluence_score=54.0,
        confluence_passed=False,
        confluence_reasons=["Confluence score 54.0 < threshold 85.0"],
    )
    dossier = await council.evaluate(fact)
    assert dossier.verdict == "WAIT — NO CLEAR EDGE"
    assert dossier.ai_status == "CONFLUENCE_ABSTAINED"


def test_knowledge_base_brier_score_and_confidence_calibration(tmp_path):
    kb = KnowledgeBase(db_path=tmp_path / "quant.db")
    for i, (conf, out) in enumerate([(80, 2.5), (90, 3.1), (85, -1.2), (75, 1.8)]):
        d = TradeDossier(
            dossier_id=f"rec-{i}",
            symbol="BTC/USDT",
            confidence=conf,
            entry_price=90000.0,
            stop_loss=88000.0,
            take_profit_1=95000.0,
            rr_ratio=2.5,
        )
        kb.record_decision(d, regime="TREND_UP", status="APPROVED_DEMO")
        kb.update_outcomes(d.dossier_id, outcome_24h_pct=out)

    stats = kb.get_calibration_stats()
    assert stats["resolved_count"] == 4
    assert stats["brier_score"] is not None
    assert 0.0 <= stats["brier_score"] <= 1.0
    assert stats["empirical_win_rate_pct"] == 75.0
    cal = kb.calibrate_confidence(95)
    assert cal < 95.0  # shrunk toward empirical 75% hit-rate
