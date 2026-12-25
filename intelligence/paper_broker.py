from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from core.db import db_session, init_db
from core.risk_engine import RiskEngine
from intelligence.knowledge_base import KnowledgeBase


class PaperBroker:
    """Automated paper-execution engine: SL fills, TP1 50% + Breakeven, TP2, and -2% daily cap."""

    def __init__(
        self,
        kb: KnowledgeBase,
        risk_engine: RiskEngine,
        starting_equity_usd: float = 10000.0,
        max_daily_loss_pct: float = 0.02,
    ) -> None:
        self.kb = kb
        self.risk_engine = risk_engine
        self.starting_equity_usd = starting_equity_usd
        self.max_daily_loss_pct = max_daily_loss_pct
        init_db(self.kb.db_path)

    def process_price_ticks(
        self,
        current_prices: dict[str, float],
        atr_by_symbol: dict[str, float] | None = None,
    ) -> dict[str, Any]:
        """Check all OPEN demo positions (LONG & SHORT) and execute SL/TP1/Trail/TP2 rules."""
        events: list[dict[str, Any]] = []
        open_positions = self.kb.list_open_positions(current_prices)
        atr_map = atr_by_symbol or {}

        for pos in open_positions:
            sym = pos["symbol"]
            price = current_prices.get(sym)
            if price is None or price <= 0:
                continue

            pos_id = pos["id"]
            side = str(pos.get("side") or "LONG").upper()
            is_short = side == "SHORT"
            direction = -1.0 if is_short else 1.0
            entry = float(pos["entry_price"])
            sl = float(pos["stop_loss"])
            tp1 = float(pos["take_profit_1"])
            default_tp2 = (
                max(0.0001, entry - abs(tp1 - entry) * 1.5)
                if is_short
                else entry + abs(tp1 - entry) * 1.5
            )
            tp2 = float(pos.get("take_profit_2") or default_tp2)
            tp1_hit = int(pos.get("tp1_hit") or 0)
            qty = float(pos["qty"])

            # 1. Stop-Loss hit (checked first for conservative realism)
            sl_hit = (price >= sl) if is_short else (price <= sl)
            if sl_hit:
                closed = self.kb.close_demo_position(pos_id, exit_price=sl)
                if closed:
                    events.append({"event": "STOP_LOSS_HIT", **closed})
                continue

            # 2. TP1 hit (first time) -> Book 50% profit, move SL to Breakeven, free portfolio heat
            tp1_reached = (price <= tp1) if is_short else (price >= tp1)
            if not tp1_hit and tp1_reached:
                half_qty = qty / 2.0
                booked_pnl = round((tp1 - entry) * half_qty * direction, 2)
                with db_session(self.kb.db_path) as conn:
                    conn.execute(
                        """
                        UPDATE demo_positions
                        SET tp1_hit = 1,
                            stop_loss = ?,
                            take_profit_2 = ?,
                            qty = ?,
                            notional_usd = ?,
                            risk_usd = 0.0,
                            risk_pct = 0.0,
                            realized_pnl_usd = COALESCE(realized_pnl_usd, 0.0) + ?
                        WHERE id = ? AND status = 'OPEN'
                        """,
                        (
                            entry,
                            round(tp2, 4),
                            round(half_qty, 8),
                            round(half_qty * entry, 2),
                            booked_pnl,
                            pos_id,
                        ),
                    )
                self.kb.sync_position_to_cloud(pos_id)
                events.append(
                    {
                        "event": "TP1_PARTIAL_BREAKEVEN",
                        "id": pos_id,
                        "symbol": sym,
                        "side": side,
                        "booked_pnl_usd": booked_pnl,
                        "new_stop_loss": entry,
                    }
                )
                continue

            # 3. ATR Trailing Stop ratchet for active runner after TP1
            atr = float(atr_map.get(sym, 0.0))
            if tp1_hit and atr > 0:
                trail_sl = round(price + 1.5 * atr, 4) if is_short else round(price - 1.5 * atr, 4)
                improved = (trail_sl < sl) if is_short else (trail_sl > sl)
                if improved:
                    with db_session(self.kb.db_path) as conn:
                        conn.execute(
                            "UPDATE demo_positions SET stop_loss = ? "
                            "WHERE id = ? AND status = 'OPEN'",
                            (trail_sl, pos_id),
                        )
                    sl = trail_sl
                    self.kb.sync_position_to_cloud(pos_id)
                    events.append(
                        {
                            "event": "ATR_TRAIL_UPDATE",
                            "id": pos_id,
                            "symbol": sym,
                            "side": side,
                            "new_stop_loss": trail_sl,
                        }
                    )

            # 4. TP2 hit after TP1 -> Close remaining 50% runner
            tp2_reached = (price <= tp2) if is_short else (price >= tp2)
            if tp1_hit and tp2_reached:
                with db_session(self.kb.db_path) as conn:
                    row = conn.execute(
                        "SELECT COALESCE(realized_pnl_usd, 0.0) AS prev FROM demo_positions "
                        "WHERE id = ?",
                        (pos_id,),
                    ).fetchone()
                    prev_pnl = float(row["prev"]) if row else 0.0
                runner_pnl = round((tp2 - entry) * qty * direction, 2)
                total_pnl = round(prev_pnl + runner_pnl, 2)
                now_iso = datetime.now(timezone.utc).isoformat()
                with db_session(self.kb.db_path) as conn:
                    conn.execute(
                        """
                        UPDATE demo_positions
                        SET status = 'CLOSED',
                            exit_price = ?,
                            realized_pnl_usd = ?,
                            closed_at = ?
                        WHERE id = ?
                        """,
                        (tp2, total_pnl, now_iso, pos_id),
                    )
                self.kb.sync_position_to_cloud(pos_id)
                pnl_pct = (
                    round(((tp2 - entry) / entry) * 100.0 * direction, 2) if entry > 0 else 0.0
                )
                self.kb.update_outcomes(pos_id, outcome_24h_pct=pnl_pct)
                events.append(
                    {
                        "event": "TP2_FULL_EXIT",
                        "id": pos_id,
                        "symbol": sym,
                        "side": side,
                        "total_realized_pnl_usd": total_pnl,
                    }
                )

        summary = self.account_summary(current_prices)
        triggered_guard = self.risk_engine.enforce_daily_drawdown_guard(
            summary["daily_pnl_pct"] / 100.0,
            max_daily_loss_pct=self.max_daily_loss_pct,
        )
        if triggered_guard:
            events.append(
                {
                    "event": "DAILY_DRAWDOWN_KILL_SWITCH",
                    "daily_pnl_pct": summary["daily_pnl_pct"],
                }
            )
        return {
            "events": events,
            "account": summary,
            "kill_switch": self.risk_engine.kill_switch_state,
        }

    def account_summary(self, current_prices: dict[str, float]) -> dict[str, Any]:
        today_prefix = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        with db_session(self.kb.db_path) as conn:
            tot_row = conn.execute(
                "SELECT COALESCE(SUM(realized_pnl_usd), 0.0) AS s FROM demo_positions"
            ).fetchone()
            day_row = conn.execute(
                """
                SELECT COALESCE(SUM(realized_pnl_usd), 0.0) AS s
                FROM demo_positions
                WHERE (closed_at LIKE ? OR (status = 'OPEN' AND opened_at LIKE ?))
                """,
                (f"{today_prefix}%", f"{today_prefix}%"),
            ).fetchone()

        realized_total = round(float(tot_row["s"]) if tot_row else 0.0, 2)
        realized_today = round(float(day_row["s"]) if day_row else 0.0, 2)
        open_pos = self.kb.list_open_positions(current_prices)
        unrealized = round(sum(float(p["unrealized_pnl_usd"]) for p in open_pos), 2)

        cur_equity = round(self.starting_equity_usd + realized_total + unrealized, 2)
        daily_pnl_usd = round(realized_today + unrealized, 2)
        base_eq = max(1.0, self.starting_equity_usd + realized_total - realized_today)
        daily_pnl_pct = round((daily_pnl_usd / base_eq) * 100.0, 2)

        return {
            "starting_equity_usd": self.starting_equity_usd,
            "current_equity_usd": cur_equity,
            "realized_pnl_usd": realized_total,
            "unrealized_pnl_usd": unrealized,
            "daily_pnl_usd": daily_pnl_usd,
            "daily_pnl_pct": daily_pnl_pct,
            "max_daily_loss_pct": round(self.max_daily_loss_pct * 100.0, 2),
        }
