import json

from core.risk_engine import RiskEngine
from core.schemas import TradeDossier
from intelligence.knowledge_base import KnowledgeBase
from intelligence.paper_broker import PaperBroker


def test_paper_broker_short_tp1_breakeven_atr_trail_and_tp2(tmp_path):
    db = tmp_path / "quant.db"
    kb = KnowledgeBase(db_path=db)
    re = RiskEngine(db_path=db)
    broker = PaperBroker(kb=kb, risk_engine=re, starting_equity_usd=10000.0)

    kb.open_demo_position(
        position_id="short-1",
        symbol="BTC/USDT",
        side="SHORT",
        entry_price=100.0,
        stop_loss=105.0,
        take_profit_1=90.0,
        take_profit_2=82.0,
        qty=2.0,
        notional_usd=200.0,
        risk_usd=10.0,
        risk_pct=0.0075,
    )
    assert kb.get_open_portfolio_heat_pct() == 0.0075

    # Price drops to TP1 (90) -> books 50% (+$10), moves SL to Breakeven (100), frees heat
    r1 = broker.process_price_ticks({"BTC/USDT": 90.0})
    assert any(
        ev["event"] == "TP1_PARTIAL_BREAKEVEN" and ev["side"] == "SHORT" for ev in r1["events"]
    )
    assert kb.get_open_portfolio_heat_pct() == 0.0
    pos = kb.list_open_positions({"BTC/USDT": 86.0})[0]
    assert pos["stop_loss"] == 100.0
    assert pos["unrealized_pnl_usd"] == 14.0  # (100 - 86) * 1.0 qty

    # ATR trailing stop ratchets SL downward when price drops to 86 with ATR=2.0 (86 + 3 = 89 < 100)
    r2 = broker.process_price_ticks({"BTC/USDT": 86.0}, atr_by_symbol={"BTC/USDT": 2.0})
    assert any(
        ev["event"] == "ATR_TRAIL_UPDATE" and ev["new_stop_loss"] == 89.0 for ev in r2["events"]
    )

    # Price hits TP2 (82) -> closes remaining 1.0 qty (+$18) -> total $28 realized
    r3 = broker.process_price_ticks({"BTC/USDT": 82.0})
    tp2_ev = next(ev for ev in r3["events"] if ev["event"] == "TP2_FULL_EXIT")
    assert tp2_ev["side"] == "SHORT"
    assert tp2_ev["total_realized_pnl_usd"] == 28.0
    assert kb.list_open_positions({"BTC/USDT": 82.0}) == []


def test_paper_broker_short_stop_loss_hit(tmp_path):
    db = tmp_path / "quant.db"
    kb = KnowledgeBase(db_path=db)
    re = RiskEngine(db_path=db)
    broker = PaperBroker(kb=kb, risk_engine=re, starting_equity_usd=10000.0)

    kb.open_demo_position(
        position_id="short-sl",
        symbol="ETH/USDT",
        side="SHORT",
        entry_price=3000.0,
        stop_loss=3060.0,
        take_profit_1=2850.0,
        qty=1.0,
        notional_usd=3000.0,
        risk_usd=60.0,
        risk_pct=0.006,
    )
    res = broker.process_price_ticks({"ETH/USDT": 3075.0})
    sl_ev = next(ev for ev in res["events"] if ev["event"] == "STOP_LOSS_HIT")
    assert sl_ev["side"] == "SHORT"
    assert sl_ev["realized_pnl_usd"] == -60.0


def test_risk_engine_crowded_short_and_correlation_exposure_vetoes(tmp_path):
    re = RiskEngine(db_path=tmp_path / "quant.db")

    # Crowded short funding (< -0.05%) vetoes SHORT but allows LONG
    short_v = re.evaluate(
        equity_usd=10000.0,
        entry_price=100.0,
        stop_loss=102.0,
        take_profit=95.0,
        spread_pct=0.0002,
        funding_rate=-0.0008,
        side="SHORT",
        macro_event_override=False,
    )
    assert short_v.approved is False
    assert "VETO_CROWDED_SHORT_FUNDING" in short_v.vetoes

    # Duplicate symbol or same-direction risk > 1.5% triggers VETO_CORRELATED_EXPOSURE
    dup_v = re.evaluate(
        equity_usd=10000.0,
        entry_price=100.0,
        stop_loss=98.0,
        take_profit=105.0,
        spread_pct=0.0002,
        side="LONG",
        symbol="BTC/USDT",
        open_symbols={"BTC/USDT"},
        macro_event_override=False,
    )
    assert dup_v.approved is False
    assert "VETO_CORRELATED_EXPOSURE" in dup_v.vetoes

    dir_cap_v = re.evaluate(
        equity_usd=10000.0,
        entry_price=100.0,
        stop_loss=98.0,
        take_profit=105.0,
        spread_pct=0.0002,
        side="LONG",
        same_direction_risk_pct=0.015,
        requested_risk_pct=0.0075,
        macro_event_override=False,
    )
    assert dir_cap_v.approved is False
    assert "VETO_CORRELATED_EXPOSURE" in dir_cap_v.vetoes


def test_knowledge_base_writes_structured_jsonl_audit_log(tmp_path):
    audit_file = tmp_path / "decisions_audit.jsonl"
    kb = KnowledgeBase(db_path=tmp_path / "quant.db", audit_log_path=audit_file)
    d = TradeDossier(
        dossier_id="audit-1",
        symbol="SOL/USDT",
        verdict="A+ SHORT ZONE",
        side="SHORT",
        entry_price=180.0,
        stop_loss=185.0,
        take_profit_1=168.0,
        rr_ratio=2.4,
        confluence_score=89.5,
        confidence=85,
    )
    kb.record_decision(d, regime="TREND_DOWN", status="APPROVED_DEMO")
    lines = audit_file.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1
    row = json.loads(lines[0])
    assert row["symbol"] == "SOL/USDT"
    assert row["side"] == "SHORT"
    assert row["verdict"] == "A+ SHORT ZONE"
