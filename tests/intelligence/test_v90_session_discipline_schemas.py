from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from core.db import db_session
from core.risk_engine import RiskEngine
from core.schemas import AgentHeartbeat, MarketSnapshot, OHLCVBar, ProDecisionBrief
from intelligence.discipline_guard import DisciplineGuard
from intelligence.knowledge_base import KnowledgeBase
from intelligence.session_filter import SessionFilter
from plugins.macro_regime.adapter import MacroRegimePlugin


def test_dst_aware_session_filter_killzones_and_weekend_chop() -> None:
    sf = SessionFilter()

    # Winter: 2026-12-29 14:30 UTC -> London 14:30 (closed KZ), NY 09:30 EST (inside NY 08-12 KZ),
    # Dhaka 20:30 BST
    winter_ny = sf.evaluate(datetime(2026, 12, 29, 14, 30, tzinfo=UTC))
    assert winter_ny["is_killzone"] is True
    assert "NY" in winter_ny["killzone"]
    assert winter_ny["is_weekend_chop"] is False
    assert "20:30 BST" in winter_ny["timestamp_bst"]

    # Summer DST: 2026-07-15 12:30 UTC -> London 13:30 BST, NY 08:30 EDT (inside NY 08-12 KZ!)
    summer_ny = sf.evaluate(datetime(2026, 7, 15, 12, 30, tzinfo=UTC))
    assert summer_ny["is_killzone"] is True
    assert "NY" in summer_ny["killzone"]

    # Saturday -> WEEKEND_CHOP soft downgrade (not hard veto)
    sat = sf.evaluate(datetime(2027, 1, 2, 12, 0, tzinfo=UTC))
    assert sat["is_weekend_chop"] is True
    assert sat["soft_downgrade"] == "WEEKEND_CHOP"


def test_discipline_guard_tilt_overtrading_fomo_spread_vol_and_dd_throttle(
    tmp_path: Path,
) -> None:
    db = tmp_path / "disc.db"
    kb = KnowledgeBase(db_path=db)
    guard = DisciplineGuard(kb=kb, max_trades_per_day=3)

    now = datetime(2026, 12, 29, 15, 0, tzinfo=UTC)

    # 1. Clean state: S+ ULTRA -> 1.0% risk, A+ -> 0.5% risk
    res_s = guard.evaluate(
        setup_grade="S+ ULTRA",
        current_equity_usd=10000.0,
        spread_pct=0.0003,
        atr_14=500.0,
        latest_bar_range=600.0,
        price_vs_ema20_atr=0.8,
        now_utc=now,
    )
    assert res_s["hard_vetoes"] == []
    assert res_s["soft_downgrades"] == []
    assert res_s["recommended_risk_pct"] == pytest.approx(0.01)

    res_a = guard.evaluate(
        setup_grade="A+",
        current_equity_usd=10000.0,
        spread_pct=0.0003,
        atr_14=500.0,
        latest_bar_range=600.0,
        price_vs_ema20_atr=0.8,
        now_utc=now,
    )
    assert res_a["recommended_risk_pct"] == pytest.approx(0.005)

    # 2. Soft downgrades: FOMO + Wide Spread (>10 bps) + Vol Spike (>2.5x ATR) -> caps S+ at 0.5%
    res_soft = guard.evaluate(
        setup_grade="S+ ULTRA",
        current_equity_usd=10000.0,
        spread_pct=0.0014,
        atr_14=400.0,
        latest_bar_range=1200.0,
        price_vs_ema20_atr=2.8,
        now_utc=now,
    )
    assert "VETO_FOMO_CHASE" in res_soft["soft_downgrades"]
    assert "VETO_WIDE_SPREAD" in res_soft["soft_downgrades"]
    assert "VETO_VOLATILITY_SPIKE" in res_soft["soft_downgrades"]
    assert res_soft["recommended_risk_pct"] == pytest.approx(0.005)

    # 3. Peak Equity Drawdown Throttle (>= 3.0% DD from 10,000 -> 9,650 = 3.5% DD)
    res_dd = guard.evaluate(
        setup_grade="S+ ULTRA",
        current_equity_usd=9650.0,
        spread_pct=0.0003,
        atr_14=500.0,
        latest_bar_range=500.0,
        price_vs_ema20_atr=0.5,
        now_utc=now,
    )
    assert res_dd["dd_throttle_active"] is True
    assert res_dd["s_plus_only"] is True
    assert res_dd["recommended_risk_pct"] == pytest.approx(0.005)

    # 4. 2 consecutive losses within 12h -> 4h VETO_TILT_COOLDOWN
    for idx in (1, 2):
        pid = f"loss-{idx}"
        kb.open_demo_position(
            position_id=pid,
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
        kb.close_demo_position(pid, exit_price=49000.0)
        ts_close = (now - timedelta(hours=2 - idx * 0.5)).isoformat()
        ts_open = (now - timedelta(hours=3)).isoformat()
        with db_session(db) as conn:
            conn.execute(
                "UPDATE demo_positions SET opened_at = ?, closed_at = ? WHERE id = ?",
                (ts_open, ts_close, pid),
            )

    res_tilt = guard.evaluate(
        setup_grade="S+ ULTRA",
        current_equity_usd=9900.0,
        now_utc=now,
    )
    assert "VETO_TILT_COOLDOWN" in res_tilt["hard_vetoes"]

    # 5. 3rd trade today -> VETO_OVERTRADING_CAP
    kb.open_demo_position(
        position_id="open-3",
        symbol="ETH/USDT",
        side="LONG",
        entry_price=2500.0,
        stop_loss=2450.0,
        take_profit_1=2550.0,
        qty=1.0,
        notional_usd=2500.0,
        risk_usd=50.0,
        risk_pct=0.005,
    )
    with db_session(db) as conn:
        conn.execute(
            "UPDATE demo_positions SET opened_at = ? WHERE id = 'open-3'",
            ((now - timedelta(minutes=20)).isoformat(),),
        )
    res_cap = guard.evaluate(
        setup_grade="S+ ULTRA",
        current_equity_usd=9900.0,
        now_utc=now + timedelta(hours=5),  # After 4h tilt expires, daily cap still blocks!
    )
    assert "VETO_OVERTRADING_CAP" in res_cap["hard_vetoes"]


@pytest.mark.asyncio
async def test_schemas_risk_engine_and_macro_plugin_v9_extensions(tmp_path: Path) -> None:
    hb = AgentHeartbeat(
        agent_id="macro_scout",
        name="Macro & Catalyst Scout",
        status="OK",
        headline="RISK_ON | DXY -0.4%",
    )
    brief = ProDecisionBrief(
        top_pick_symbol="BTC/USDT",
        action="ARM TRIGGER",
        side="LONG",
        spot_live_actionable=True,
        four_line_brief=["L1", "L2", "L3", "L4"],
        agent_heartbeats=[hb],
    )
    assert brief.execution_mode == "PAPER"
    assert len(brief.agent_heartbeats) == 1

    # RiskEngine optional macro_event_blackout & discipline_vetoes
    re = RiskEngine(db_path=tmp_path / "re_v9.db")
    v = re.evaluate(
        equity_usd=10000.0,
        entry_price=100.0,
        stop_loss=98.0,
        take_profit=105.0,
        spread_pct=0.0002,
        macro_event_override=False,
        macro_event_blackout=True,
        discipline_vetoes=["VETO_TILT_COOLDOWN"],
    )
    assert not v.approved
    assert "VETO_MACRO_EVENT_WINDOW" in v.vetoes
    assert "VETO_TILT_COOLDOWN" in v.vetoes

    # MacroRegimePlugin consumes pure deterministic macro_context without network calls
    bars = [
        OHLCVBar(
            timestamp=1_700_000_000_000 + i * 3600_000,
            open=100 + i * 0.4,
            high=101 + i * 0.4,
            low=99 + i * 0.4,
            close=100.3 + i * 0.4,
            volume=1000.0,
        )
        for i in range(15)
    ]
    snap_swan = MarketSnapshot(
        symbol="BTC/USDT",
        price=106.0,
        bid=105.99,
        ask=106.01,
        spread_pct=0.0002,
        ohlcv=bars,
        macro_context={"black_swan_active": True, "black_swan_reason": "Exchange exploit"},
    )
    plugin = MacroRegimePlugin()
    sig_swan = await plugin.analyze(snap_swan)
    assert sig_swan.veto_reason == "BLACK_SWAN_CATALYST"

    snap_risk_on = MarketSnapshot(
        symbol="BTC/USDT",
        price=106.0,
        bid=105.99,
        ask=106.01,
        spread_pct=0.0002,
        ohlcv=bars,
        macro_context={
            "macro_stance": "RISK_ON",
            "liquidity_regime": "EXPANDING",
            "fear_greed_value": 65,
        },
    )
    sig_on = await plugin.analyze(snap_risk_on)
    assert sig_on.bias == "BULLISH"
    assert sig_on.score >= 80.0
