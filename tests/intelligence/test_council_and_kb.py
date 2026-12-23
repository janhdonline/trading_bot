import json

import httpx
import pytest
from cryptography.fernet import Fernet

from connectors.llm.universal_llm import LLMSettings, UniversalLLMClient
from core.risk_engine import RiskEngine
from core.schemas import MarketSnapshot, OHLCVBar
from intelligence.ai_council import AICouncil
from intelligence.fact_builder import FactBuilder
from intelligence.knowledge_base import KnowledgeBase
from plugins.derivatives_radar.adapter import DerivativesRadarPlugin
from plugins.macro_regime.adapter import MacroRegimePlugin
from plugins.market_structure.adapter import MarketStructurePlugin
from plugins.ta_indicators.adapter import TAIndicatorsPlugin


def _make_snapshot(funding_rate: float = 0.0001) -> MarketSnapshot:
    bars = [
        OHLCVBar(
            timestamp=1700000000000 + i * 3600000,
            open=100.0 + i * 0.2,
            high=101.0 + i * 0.2,
            low=99.0 + i * 0.2,
            close=100.5 + i * 0.2,
            volume=500.0,
        )
        for i in range(40)
    ]
    last = bars[-1].close
    return MarketSnapshot(
        symbol="BTC/USDT",
        price=last,
        bid=last - 0.01,
        ask=last + 0.01,
        spread_pct=0.0002,
        funding_rate=funding_rate,
        ohlcv=bars,
    )


def _mock_llm_transport() -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        sys_msg = body["messages"][0]["content"]
        if "Market Analyst (Bull)" in sys_msg:
            content = {
                "stance": "BULL",
                "arguments": ["EMA20 above EMA50", "BOS confirmed", "Healthy spread"],
                "change_of_mind_condition": "Close below swing low 98.0",
            }
        elif "Bear Prosecutor" in sys_msg:
            content = {
                "stance": "BEAR",
                "arguments": ["Resistance nearby", "RSI elevated", "Volume tapering"],
                "change_of_mind_condition": "4h breakout above 115.0 with 2x volume",
            }
        else:
            content = {
                "verdict": "A+ BUY ZONE",
                "confidence": 82,
                "entry_price": 108.3,
                "stop_loss": 103.0,
                "take_profit_1": 120.0,
                "take_profit_2": 125.0,
                "why_it_works": ["Trend aligned", "R:R > 2.2"],
                "key_risks": ["Pullback risk"],
                "summary": "A+ long setup with clean invalidation.",
            }
        return httpx.Response(
            200, json={"choices": [{"message": {"content": json.dumps(content)}}]}
        )

    return httpx.MockTransport(handler)


@pytest.mark.asyncio
async def test_full_pipeline_and_risk_veto_cannot_be_overridden(tmp_path):
    kb = KnowledgeBase(db_path=tmp_path / "quant.db")
    fb = FactBuilder(knowledge_base=kb)
    plugins = [
        (TAIndicatorsPlugin(), 3.0),
        (MarketStructurePlugin(), 3.0),
        (DerivativesRadarPlugin(), 3.0),
        (MacroRegimePlugin(), 3.0),
    ]

    # 1. Clean snapshot -> AI Judge A+ BUY ZONE approved by RiskEngine
    snap_ok = _make_snapshot(funding_rate=0.0001)
    fact_ok = await fb.build(snap_ok, plugins, raw_headlines=["BTC ETF inflows steady"])

    master_key = Fernet.generate_key().decode()
    llm = UniversalLLMClient(
        config_path=tmp_path / "llm.json",
        master_key=master_key,
        transport=_mock_llm_transport(),
    )
    llm.save_and_reload(LLMSettings(api_key="sk-test-1234"))

    council = AICouncil(llm, RiskEngine())
    dossier = await council.evaluate(fact_ok)
    assert dossier.verdict == "A+ BUY ZONE"
    assert dossier.risk_verdict is not None
    assert dossier.risk_verdict.approved is True
    assert dossier.bull_case is not None
    assert dossier.bear_case is not None

    # 2. Crowded funding -> RiskEngine MUST veto even though AI Judge says A+ BUY ZONE
    snap_crowded = _make_snapshot(funding_rate=0.0010)
    fact_crowded = await fb.build(snap_crowded, plugins)
    vetoed = await council.evaluate(fact_crowded)
    assert vetoed.risk_verdict is not None
    assert vetoed.risk_verdict.approved is False
    assert "VETO_CROWDED_FUNDING" in vetoed.risk_verdict.vetoes
    assert vetoed.verdict == "TRAP — AVOID"

    # 3. Record to KB + Shadow Tracking + Loss Autopsy
    rec_id = kb.record_decision(vetoed, regime=fact_crowded.regime, status="REJECTED_SHADOW")
    lesson = kb.update_outcomes(
        rec_id, outcome_1h_pct=-0.5, outcome_6h_pct=-1.2, outcome_24h_pct=-2.4
    )
    assert lesson is not None and "Loss in BTC/USDT" in lesson
    hit_rate, count = kb.get_similar_case_stats("BTC/USDT", fact_crowded.regime)
    assert count == 1
    assert hit_rate == 0.0
