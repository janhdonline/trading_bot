from datetime import datetime, timedelta, timezone

from core.db import db_session
from core.schemas import TradeDossier
from intelligence.knowledge_base import KnowledgeBase


def test_shadow_evaluator_scores_pending_outcomes_and_autopsy(tmp_path):
    db_path = tmp_path / "quant.db"
    kb = KnowledgeBase(db_path=db_path)
    dossier = TradeDossier(
        symbol="ETH/USDT",
        entry_price=3000.0,
        stop_loss=2900.0,
        take_profit_1=3250.0,
        rr_ratio=2.5,
    )
    rec_id = kb.record_decision(dossier, regime="RANGE", status="REJECTED_SHADOW")

    # Backdate created_at by 25 hours
    past = (datetime.now(timezone.utc) - timedelta(hours=25)).isoformat()
    with db_session(db_path) as conn:
        conn.execute("UPDATE trade_journal SET created_at = ? WHERE id = ?", (past, rec_id))

    updated = kb.evaluate_pending_outcomes({"ETH/USDT": 2940.0})  # -2.0%
    assert updated == 1

    rows = kb.list_journal(10)
    assert rows[0]["outcome_24h_pct"] == -2.0
    assert rows[0]["autopsy_lesson"] is not None
    assert "Loss in ETH/USDT" in rows[0]["autopsy_lesson"]
