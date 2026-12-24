from core.risk_engine import RiskEngine
from intelligence.knowledge_base import KnowledgeBase
from intelligence.paper_broker import PaperBroker


def test_paper_broker_tp1_breakeven_tp2_and_daily_drawdown_guard(tmp_path):
    db_path = tmp_path / "quant.db"
    kb = KnowledgeBase(db_path=db_path)
    risk = RiskEngine(db_path=db_path)
    broker = PaperBroker(kb=kb, risk_engine=risk, starting_equity_usd=10000.0)

    # 1. Open position at $100, SL $95, TP1 $110 (TP2 auto = $115)
    kb.open_demo_position(
        position_id="pos-win",
        symbol="SOL/USDT",
        entry_price=100.0,
        stop_loss=95.0,
        take_profit_1=110.0,
        qty=20.0,
        notional_usd=2000.0,
        risk_usd=100.0,
        risk_pct=0.01,
    )
    assert kb.get_open_portfolio_heat_pct() == 0.01

    # Hit TP1 ($110) -> books 50% (+$100), moves SL to Breakeven ($100), frees heat to 0.0!
    r1 = broker.process_price_ticks({"SOL/USDT": 110.5})
    assert any(e["event"] == "TP1_PARTIAL_BREAKEVEN" for e in r1["events"])
    assert kb.get_open_portfolio_heat_pct() == 0.0
    open_list = kb.list_open_positions({"SOL/USDT": 110.5})
    assert len(open_list) == 1
    assert open_list[0]["stop_loss"] == 100.0
    assert open_list[0]["qty"] == 10.0

    # Hit TP2 ($115) -> closes remaining 50% runner
    r2 = broker.process_price_ticks({"SOL/USDT": 116.0})
    assert any(e["event"] == "TP2_FULL_EXIT" for e in r2["events"])
    assert len(kb.list_open_positions({"SOL/USDT": 116.0})) == 0

    # 2. Daily drawdown circuit breaker (-2.0% -> auto SOFT Kill-Switch)
    kb.open_demo_position(
        position_id="pos-loss",
        symbol="BTC/USDT",
        entry_price=100.0,
        stop_loss=80.0,
        take_profit_1=140.0,
        qty=25.0,
        notional_usd=2500.0,
        risk_usd=500.0,
        risk_pct=0.01,
    )
    r3 = broker.process_price_ticks({"BTC/USDT": 79.0})  # SL hit -> -$500 loss (> -2% daily)
    assert any(e["event"] == "STOP_LOSS_HIT" for e in r3["events"])
    assert any(e["event"] == "DAILY_DRAWDOWN_KILL_SWITCH" for e in r3["events"])
    assert risk.kill_switch_state == "SOFT"
