from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from cryptography.fernet import Fernet

from agents.chief_desk_agent import ChiefDeskAgent
from agents.execution_copilot_bot import ExecutionCopilotBot
from agents.macro_scout_bot import MacroScoutBot
from agents.risk_psych_guardian_bot import RiskPsychGuardianBot
from agents.scanner_bot import ScannerBot
from connectors.integrations_store import IntegrationsStore
from connectors.llm.universal_llm import UniversalLLMClient
from connectors.macro.econ_calendar import EconomicCalendarFeed
from connectors.macro.fundamental_sentiment_feed import FundamentalSentimentFeed
from connectors.macro.intermarket_feed import IntermarketFeed
from core.db import db_session
from core.risk_engine import RiskEngine
from core.schemas import FactSheet, PluginSignal, TradeDossier
from dashboard.api.sync_worker import LiveSyncWorker
from intelligence.ai_council import AICouncil
from intelligence.confluence_gate import ConfluenceGate
from intelligence.discipline_guard import DisciplineGuard
from intelligence.fact_builder import FactBuilder
from intelligence.knowledge_base import KnowledgeBase
from intelligence.session_filter import SessionFilter
from plugins.derivatives_radar.adapter import DerivativesRadarPlugin
from plugins.macro_regime.adapter import MacroRegimePlugin
from plugins.market_structure.adapter import MarketStructurePlugin
from plugins.ml_regime_calibrator.adapter import MLRegimeCalibratorPlugin
from plugins.orderflow_radar.adapter import OrderflowRadarPlugin
from plugins.ta_indicators.adapter import TAIndicatorsPlugin


def _mock_macro_scout(
    tmp_path: Path, kb: KnowledgeBase, in_blackout: bool = False
) -> MacroScoutBot:
    def _im_handler(req: httpx.Request) -> httpx.Response:
        prev, last = (104.5, 103.9) if "DX-Y.NYB" in str(req.url) else (5900.0, 5950.0)
        return httpx.Response(
            200,
            json={
                "chart": {
                    "result": [
                        {
                            "meta": {"regularMarketPrice": last, "chartPreviousClose": prev},
                            "indicators": {"quote": [{"close": [prev, last]}]},
                        }
                    ]
                }
            },
        )

    cal_file = tmp_path / "cal.json"
    ev_ts = "2026-12-29T14:40:00Z" if in_blackout else "2027-03-17T18:00:00Z"
    cal_file.write_text(
        json.dumps({"events": [{"name": "US CPI", "impact": "HIGH", "timestamp_utc": ev_ts}]}),
        encoding="utf-8",
    )

    def _fail(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(503)

    def _fund_handler(req: httpx.Request) -> httpx.Response:
        if "stablecoins.llama.fi" in str(req.url):
            rows = [
                {
                    "date": str(1_700_000_000 + i * 86400),
                    "totalCirculatingUSD": {"peggedUSD": 170e9 + i * 3e8},
                }
                for i in range(20)
            ]
            return httpx.Response(200, json=rows)
        return httpx.Response(
            200, json={"data": [{"value": "68", "value_classification": "Greed"}]}
        )

    return MacroScoutBot(
        intermarket=IntermarketFeed(transport=httpx.MockTransport(_im_handler)),
        calendar=EconomicCalendarFeed(
            events_path=cal_file, state_store=kb, transport=httpx.MockTransport(_fail)
        ),
        fundamentals=FundamentalSentimentFeed(transport=httpx.MockTransport(_fund_handler)),
    )


@pytest.mark.asyncio
async def test_5_agent_desk_cycle_2tier_filtering_and_short_spot_caution(
    tmp_path: Path,
) -> None:
    db = tmp_path / "desk.db"
    kb = KnowledgeBase(db_path=db)
    re = RiskEngine(db_path=db)
    integrations = IntegrationsStore(
        config_path=tmp_path / "int.json", master_key=Fernet.generate_key().decode()
    )
    sync_worker = LiveSyncWorker(integrations=integrations, kb=kb)
    gate = ConfluenceGate(min_score=85.0, min_aligned_plugins=4)
    fb = FactBuilder(knowledge_base=kb, confluence_gate=gate)
    llm = UniversalLLMClient(
        config_path=tmp_path / "llm.json", master_key=Fernet.generate_key().decode()
    )
    council = AICouncil(llm_client=llm, risk_engine=re, knowledge_base=kb)
    plugins = [
        (TAIndicatorsPlugin(), 3.0),
        (MarketStructurePlugin(), 3.0),
        (OrderflowRadarPlugin(), 3.0),
        (DerivativesRadarPlugin(), 3.0),
        (MacroRegimePlugin(), 3.0),
        (MLRegimeCalibratorPlugin(), 3.0),
    ]

    scout = _mock_macro_scout(tmp_path, kb, in_blackout=False)
    scanner = ScannerBot(
        sync_worker=sync_worker,
        fact_builder=fb,
        council=council,
        session_filter=SessionFilter(),
        plugins_provider=lambda: plugins,
    )
    guardian = RiskPsychGuardianBot(
        risk_engine=re,
        discipline_guard=DisciplineGuard(kb=kb),
        kb=kb,
    )
    chief = ChiefDeskAgent()
    copilot = ExecutionCopilotBot(
        macro_scout=scout,
        scanner=scanner,
        guardian=guardian,
        chief=chief,
        kb=kb,
        sync_worker=sync_worker,
    )

    now = datetime(2026, 12, 29, 14, 30, tzinfo=UTC)  # NY Killzone Tuesday
    brief = await copilot.run_desk_cycle(execution_mode="LIVE_SPOT", now_utc=now)
    assert len(brief.agent_heartbeats) == 5
    assert len(brief.four_line_brief) == 4
    assert "BST" in brief.timestamp_bst
    assert brief.execution_mode == "LIVE_SPOT"

    # Test ChiefDeskAgent 2-Tier rules directly:
    # 1) S+ ULTRA LONG with soft downgrade (WEEKEND_CHOP) -> ARM TRIGGER at 0.5% risk
    fact_long = FactSheet(
        symbol="ETH/USDT",
        price=2500.0,
        spread_pct=0.0002,
        confluence_score=91.0,
        aligned_plugins=5,
        total_plugins=6,
        mtf_alignment="ALIGNED_BULL",
        recommended_side="LONG",
        setup_grade="S+ ULTRA",
        confluence_passed=True,
        trigger_price=2492.0,
        plugin_signals=[PluginSignal(module_id="ta_indicators", score=92.0, bias="BULLISH")],
    )
    dos_long = TradeDossier(
        symbol="ETH/USDT",
        verdict="A+ BUY ZONE",
        side="LONG",
        setup_grade="S+ ULTRA",
        confluence_score=91.0,
        entry_price=2500.0,
        trigger_price=2492.0,
        stop_loss=2450.0,
        take_profit_1=2550.0,
        take_profit_2=2625.0,
        rr_ratio=2.5,
    )
    b_soft, _ = chief.synthesize(
        execution_mode="LIVE_SPOT",
        macro_ctx={"macro_stance": "RISK_ON", "liquidity_regime": "EXPANDING"},
        scan_bundle={
            "top_symbol": "ETH/USDT",
            "fact": fact_long,
            "dossier": dos_long,
            "session": {"session_name": "WEEKEND_CHOP", "timestamp_bst": "2027-01-02 18:00 BST"},
        },
        guardian_report={
            "hard_vetoes": [],
            "soft_downgrades": ["WEEKEND_CHOP"],
            "recommended_risk_pct": 0.005,
            "discipline": {"dd_throttle_active": False},
        },
        heartbeats=[],
        advisories=[],
        now_utc=now,
    )
    assert b_soft.action == "ARM TRIGGER"
    assert b_soft.spot_live_actionable is True
    assert b_soft.recommended_risk_pct == pytest.approx(0.005)

    # 2) SHORT signal in LIVE_SPOT -> stands down from live buy & surfaces Spot Exit warning
    dos_short = dos_long.model_copy(
        update={
            "verdict": "A+ SHORT ZONE",
            "side": "SHORT",
            "stop_loss": 2550.0,
            "take_profit_1": 2450.0,
            "take_profit_2": 2375.0,
        }
    )
    b_short, _ = chief.synthesize(
        execution_mode="LIVE_SPOT",
        macro_ctx={"macro_stance": "RISK_OFF", "liquidity_regime": "CONTRACTING"},
        scan_bundle={
            "top_symbol": "ETH/USDT",
            "fact": fact_long.model_copy(update={"recommended_side": "SHORT"}),
            "dossier": dos_short,
            "session": {"session_name": "NY_AM_KILLZONE", "timestamp_bst": "2026-12-29 20:30 BST"},
        },
        guardian_report={
            "hard_vetoes": [],
            "soft_downgrades": [],
            "recommended_risk_pct": 0.01,
            "discipline": {"dd_throttle_active": False},
        },
        heartbeats=[],
        advisories=[],
        now_utc=now,
    )
    assert b_short.action == "STAND DOWN"
    assert b_short.spot_live_actionable is False
    assert b_short.short_spot_warning is not None


def test_copilot_4h_time_stop_weekly_audit_and_readiness_collecting_data(
    tmp_path: Path,
) -> None:
    db = tmp_path / "copilot_audit.db"
    kb = KnowledgeBase(db_path=db)
    re = RiskEngine(db_path=db)
    integrations = IntegrationsStore(
        config_path=tmp_path / "int.json", master_key=Fernet.generate_key().decode()
    )
    sync_worker = LiveSyncWorker(integrations=integrations, kb=kb)
    gate = ConfluenceGate()
    fb = FactBuilder(knowledge_base=kb, confluence_gate=gate)
    llm = UniversalLLMClient(
        config_path=tmp_path / "llm.json", master_key=Fernet.generate_key().decode()
    )
    council = AICouncil(llm_client=llm, risk_engine=re, knowledge_base=kb)
    copilot = ExecutionCopilotBot(
        macro_scout=_mock_macro_scout(tmp_path, kb),
        scanner=ScannerBot(
            sync_worker=sync_worker,
            fact_builder=fb,
            council=council,
            session_filter=SessionFilter(),
            plugins_provider=lambda: [],
        ),
        guardian=RiskPsychGuardianBot(
            risk_engine=re, discipline_guard=DisciplineGuard(kb=kb), kb=kb
        ),
        chief=ChiefDeskAgent(),
        kb=kb,
        sync_worker=sync_worker,
    )

    now = datetime(2026, 12, 29, 16, 0, tzinfo=UTC)

    # Readiness & Weekly Audit when closed_trades < 5 -> "COLLECTING_DATA" (zero ZeroDivisionError!)
    r0 = copilot.compute_readiness_meter(now_utc=now)
    assert r0["status"] == "COLLECTING_DATA"
    assert r0["ready_for_live"] is False

    w0 = copilot.generate_weekly_audit(now_utc=now)
    assert w0["status"] == "COLLECTING_DATA"

    # Open position older than 4h with flat PnL -> 4h advisory Time-Stop emitted
    kb.open_demo_position(
        position_id="stale-pos-1",
        symbol="BTC/USDT",
        side="LONG",
        entry_price=50000.0,
        stop_loss=49000.0,
        take_profit_1=51000.0,
        qty=0.05,
        notional_usd=2500.0,
        risk_usd=50.0,
        risk_pct=0.005,
    )
    old_open = (now - timedelta(hours=5)).isoformat()
    with db_session(db) as conn:
        conn.execute(
            "UPDATE demo_positions SET opened_at = ? WHERE id = 'stale-pos-1'", (old_open,)
        )

    open_pos = kb.list_open_positions({"BTC/USDT": 50040.0})  # +0.08% flat after 5h
    adv = copilot.build_active_trade_advisories(
        open_pos, top_side="SHORT", top_symbol="BTC/USDT", now_utc=now
    )
    codes = {a["code"] for a in adv}
    assert "TIME_STOP_4H_ADVISORY" in codes
    assert "SPOT_EXIT_WARNING" in codes

    # Background loop refuses to auto-start under pytest (PYTEST_CURRENT_TEST set)
    assert copilot.start_background_loop() is False
