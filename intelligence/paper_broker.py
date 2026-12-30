from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from core.db import db_session, init_db
from core.risk_engine import RiskEngine
from intelligence.knowledge_base import KnowledgeBase


def apply_entry_friction(
    last_price: float,
    *,
    best_ask: float | None = None,
    best_bid: float | None = None,
    side: Literal["LONG", "SHORT"] = "LONG",
) -> float:
    """Apply realistic Binance Spot entry friction: Best Ask + 0.05% (fallback last + 0.08%)."""
    if side == "SHORT":
        if best_bid is not None and best_bid > 0:
            return round(best_bid * 0.9995, 6)
        return round(last_price * 0.9992, 6)
    if best_ask is not None and best_ask > 0:
        return round(best_ask * 1.0005, 6)
    return round(last_price * 1.0008, 6)


def apply_exit_friction(
    last_price: float,
    *,
    best_bid: float | None = None,
    best_ask: float | None = None,
    side: Literal["LONG", "SHORT"] = "LONG",
) -> float:
    """Apply realistic exit fill friction: Best Bid - 0.05% (fallback last - 0.08%)."""
    if side == "SHORT":
        if best_ask is not None and best_ask > 0:
            return round(best_ask * 1.0005, 6)
        return round(last_price * 1.0008, 6)
    if best_bid is not None and best_bid > 0:
        return round(best_bid * 0.9995, 6)
    return round(last_price * 0.9992, 6)


def evaluate_spread_fee_drag(
    *,
    entry_price: float,
    stop_loss: float,
    take_profit: float,
    spread_pct: float = 0.0,
    fee_pct_per_side: float = 0.001,
) -> dict[str, Any]:
    """Spread & Fee-Drag Gate: flags spread > 0.15%, fee > 15% of TP, or SL < 0.60%."""
    warnings: list[str] = []
    if entry_price <= 0:
        return {"ok": False, "warnings": ["Invalid entry price"]}
    sl_dist_pct = abs(entry_price - stop_loss) / entry_price
    tp_dist_pct = abs(take_profit - entry_price) / entry_price
    rt_fee_pct = fee_pct_per_side * 2.0
    fee_to_tp_pct = (rt_fee_pct / tp_dist_pct) if tp_dist_pct > 0 else 1.0

    if spread_pct > 0.0015:
        warnings.append(f"High Spread / Fee Drag: live spread {spread_pct*100:.2f}% > 0.15%")
    if sl_dist_pct < 0.006:
        warnings.append(
            f"High Spread / Fee Drag: stop-loss distance {sl_dist_pct*100:.2f}% < 0.60%"
        )
    if fee_to_tp_pct > 0.15:
        warnings.append(
            f"High Spread / Fee Drag: round-trip fee is {fee_to_tp_pct*100:.1f}% of TP (> 15%)"
        )
    return {
        "ok": len(warnings) == 0,
        "warnings": warnings,
        "spread_pct": round(spread_pct * 100.0, 4),
        "sl_distance_pct": round(sl_dist_pct * 100.0, 4),
        "fee_to_tp_ratio_pct": round(fee_to_tp_pct * 100.0, 2),
    }


class PaperBroker:
    """Automated paper-execution engine: Armed Trigger Orders, SL/TP1/TP2, fees, & -2% daily cap."""

    def __init__(
        self,
        kb: KnowledgeBase,
        risk_engine: RiskEngine,
        starting_equity_usd: float = 10000.0,
        max_daily_loss_pct: float = 0.02,
        fee_pct_per_side: float = 0.0,
    ) -> None:
        self.kb = kb
        self.risk_engine = risk_engine
        self.max_daily_loss_pct = max_daily_loss_pct
        self.fee_pct_per_side = float(fee_pct_per_side)
        init_db(self.kb.db_path)
        stored_eq = self.kb.get_system_state("paper_starting_equity_usd")
        if stored_eq is not None:
            try:
                val = float(stored_eq)
                self.starting_equity_usd = val if val > 0 else starting_equity_usd
            except ValueError:
                self.starting_equity_usd = starting_equity_usd
        else:
            self.starting_equity_usd = starting_equity_usd

    def process_pending_orders(
        self,
        current_prices: dict[str, float],
        now_utc: datetime | None = None,
        spreads_by_symbol: dict[str, float] | None = None,
        funding_by_symbol: dict[str, float] | None = None,
        correlations_by_symbol: dict[str, dict[str, float]] | None = None,
    ) -> list[dict[str, Any]]:
        """Evaluate all ARMED conditional trigger orders against live prices & RiskEngine."""
        now = now_utc or datetime.now(timezone.utc)
        armed = self.kb.list_pending_orders(status="ARMED")
        if not armed:
            return []

        events: list[dict[str, Any]] = []
        for order in armed:
            oid = str(order["id"])
            sym = str(order["symbol"])
            side: Literal["LONG", "SHORT"] = (
                "SHORT" if str(order["side"]).upper() == "SHORT" else "LONG"
            )
            is_short = side == "SHORT"

            try:
                created = datetime.fromisoformat(str(order["created_at"]).replace("Z", "+00:00"))
                age_sec = (now - created).total_seconds()
            except Exception:
                age_sec = 0.0

            if age_sec >= 86400.0:
                self.kb.update_pending_order_status(
                    oid, "EXPIRED", note="Expired after 24h without trigger fill"
                )
                events.append(
                    {
                        "event": "PENDING_ORDER_EXPIRED",
                        "order_id": oid,
                        "symbol": sym,
                        "side": side,
                    }
                )
                continue

            price = current_prices.get(sym)
            if price is None or price <= 0:
                continue

            inval = float(order["invalidation_price"] or 0.0)
            trig = float(order["trigger_price"])
            cond = str(order["trigger_condition"]).upper()

            invalidated = (
                (inval > 0 and price >= inval) if is_short else (0 < inval and price <= inval)
            )
            if invalidated:
                self.kb.update_pending_order_status(
                    oid, "INVALIDATED", note=f"Invalidated at ${price:,.4f}"
                )
                events.append(
                    {
                        "event": "PENDING_ORDER_INVALIDATED",
                        "order_id": oid,
                        "symbol": sym,
                        "side": side,
                        "price": price,
                        "invalidation_price": inval,
                    }
                )
                continue

            hit = (price >= trig) if cond == "ABOVE" else (price <= trig)
            if not hit:
                continue

            sl = float(order["stop_loss"])
            tp1 = float(order["take_profit_1"])
            tp2 = float(order["take_profit_2"]) if order.get("take_profit_2") is not None else None
            risk_tp = tp2 if (tp2 is not None and tp2 > 0) else tp1
            fill_px = trig

            open_heat = self.kb.get_open_portfolio_heat_pct()
            same_dir_risk, open_syms = self.kb.get_directional_exposure(side)
            same_side_by_sym = self.kb.get_same_side_risk_by_symbol(side)
            live_eq = self.account_summary(current_prices)["current_equity_usd"]
            spread_pct = float((spreads_by_symbol or {}).get(sym, 0.0002))
            funding_rate = float((funding_by_symbol or {}).get(sym, 0.0))
            pair_corrs = (correlations_by_symbol or {}).get(sym)

            verdict = self.risk_engine.evaluate(
                equity_usd=live_eq,
                entry_price=fill_px,
                stop_loss=sl,
                take_profit=risk_tp,
                spread_pct=spread_pct,
                funding_rate=funding_rate,
                side=side,
                current_open_risk_pct=open_heat,
                same_direction_risk_pct=same_dir_risk,
                symbol=sym,
                open_symbols=open_syms,
                requested_risk_pct=float(order.get("risk_pct") or 0.005),
                now_utc=now,
                pair_correlations=pair_corrs,
                open_same_side_risk_by_symbol=same_side_by_sym,
            )
            if not verdict.approved:
                veto_txt = ", ".join(verdict.vetoes)
                self.kb.update_pending_order_status(
                    oid, "CANCELED", note=f"Vetoed at fill: {veto_txt}"
                )
                events.append(
                    {
                        "event": "PENDING_ORDER_CANCELED_VETO",
                        "order_id": oid,
                        "symbol": sym,
                        "side": side,
                        "vetoes": verdict.vetoes,
                    }
                )
                continue

            pos = self.kb.open_demo_position(
                position_id=f"ord-{oid[:12]}",
                symbol=sym,
                side=side,
                entry_price=fill_px,
                stop_loss=sl,
                take_profit_1=tp1,
                take_profit_2=tp2,
                qty=verdict.position_qty,
                notional_usd=verdict.position_size_usd,
                risk_usd=verdict.risk_amount_usd,
                risk_pct=verdict.risk_pct,
            )
            self.kb.update_pending_order_status(
                oid, "FILLED", note=f"Filled @ ${fill_px:,.4f}"
            )
            events.append(
                {
                    "event": "PENDING_ORDER_FILLED",
                    "order_id": oid,
                    "position_id": pos["id"],
                    "symbol": sym,
                    "side": side,
                    "entry_price": fill_px,
                    "qty": verdict.position_qty,
                }
            )
        return events

    def process_price_ticks(
        self,
        current_prices: dict[str, float],
        atr_by_symbol: dict[str, float] | None = None,
        spreads_by_symbol: dict[str, float] | None = None,
        funding_by_symbol: dict[str, float] | None = None,
        correlations_by_symbol: dict[str, dict[str, float]] | None = None,
        now_utc: datetime | None = None,
    ) -> dict[str, Any]:
        """Check OPEN demo positions and ARMED trigger orders; execute SL/TP1/Trail/TP2/Fills."""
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
                closed = self.kb.close_demo_position(
                    pos_id, exit_price=sl, fee_pct_per_side=self.fee_pct_per_side
                )
                if closed:
                    events.append({"event": "STOP_LOSS_HIT", **closed})
                continue

            # 2. TP1 hit (first time) -> Book 50% profit, move SL to BE/BE+, free portfolio heat
            tp1_reached = (price <= tp1) if is_short else (price >= tp1)
            if not tp1_hit and tp1_reached:
                half_qty = qty / 2.0
                partial_fee = (
                    round((entry + tp1) * half_qty * self.fee_pct_per_side, 2)
                    if self.fee_pct_per_side > 0
                    else 0.0
                )
                booked_pnl = round((tp1 - entry) * half_qty * direction - partial_fee, 2)
                be_sl = entry
                if self.fee_pct_per_side > 0:
                    candidate_be = (
                        round(entry * (1.0 - 2.0 * self.fee_pct_per_side), 4)
                        if is_short
                        else round(entry * (1.0 + 2.0 * self.fee_pct_per_side), 4)
                    )
                    if (is_short and candidate_be > price) or (
                        not is_short and candidate_be < price
                    ):
                        be_sl = candidate_be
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
                            realized_pnl_usd = COALESCE(realized_pnl_usd, 0.0) + ?,
                            fees_paid_usd = COALESCE(fees_paid_usd, 0.0) + ?
                        WHERE id = ? AND status = 'OPEN'
                        """,
                        (
                            be_sl,
                            round(tp2, 4),
                            round(half_qty, 8),
                            round(half_qty * entry, 2),
                            booked_pnl,
                            partial_fee,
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
                        "fees_paid_usd": partial_fee,
                        "new_stop_loss": be_sl,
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
                        "SELECT COALESCE(realized_pnl_usd, 0.0) AS prev, "
                        "COALESCE(fees_paid_usd, 0.0) AS pfees "
                        "FROM demo_positions WHERE id = ?",
                        (pos_id,),
                    ).fetchone()
                    prev_pnl = float(row["prev"]) if row else 0.0
                    prev_fees = float(row["pfees"]) if row else 0.0
                runner_fee = (
                    round((entry + tp2) * qty * self.fee_pct_per_side, 2)
                    if self.fee_pct_per_side > 0
                    else 0.0
                )
                runner_pnl = round((tp2 - entry) * qty * direction - runner_fee, 2)
                total_pnl = round(prev_pnl + runner_pnl, 2)
                total_fees = round(prev_fees + runner_fee, 2)
                now_iso = (now_utc or datetime.now(timezone.utc)).isoformat()
                with db_session(self.kb.db_path) as conn:
                    conn.execute(
                        """
                        UPDATE demo_positions
                        SET status = 'CLOSED',
                            exit_price = ?,
                            realized_pnl_usd = ?,
                            fees_paid_usd = ?,
                            closed_at = ?
                        WHERE id = ?
                        """,
                        (tp2, total_pnl, total_fees, now_iso, pos_id),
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
                        "fees_paid_usd": total_fees,
                    }
                )

        order_events = self.process_pending_orders(
            current_prices,
            now_utc=now_utc,
            spreads_by_symbol=spreads_by_symbol,
            funding_by_symbol=funding_by_symbol,
            correlations_by_symbol=correlations_by_symbol,
        )
        events.extend(order_events)

        summary = self.account_summary(current_prices, now_utc=now_utc)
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

    def reset_account(
        self,
        starting_capital_usd: float = 50.0,
        now_utc: datetime | None = None,
    ) -> dict[str, Any]:
        """Atomic $50 (or preset) capital reset: archive prior history & start fresh ledger."""
        cap = round(max(10.0, float(starting_capital_usd)), 2)
        now = now_utc or datetime.now(timezone.utc)
        now_iso = now.isoformat()
        today_prefix = now.strftime("%Y-%m-%d")

        archived_positions: list[dict[str, Any]] = []
        archived_orders: list[dict[str, Any]] = []
        with db_session(self.kb.db_path) as conn:
            pos_rows = conn.execute(
                "SELECT id, symbol, side FROM demo_positions WHERE status != 'ARCHIVED'"
            ).fetchall()
            archived_positions = [dict(r) for r in pos_rows]
            conn.execute(
                "UPDATE demo_positions SET status = 'ARCHIVED', closed_at = COALESCE(closed_at, ?) "
                "WHERE status != 'ARCHIVED'",
                (now_iso,),
            )

            ord_rows = conn.execute(
                "SELECT id, symbol FROM pending_orders WHERE status != 'ARCHIVED'"
            ).fetchall()
            archived_orders = [dict(r) for r in ord_rows]
            conn.execute(
                "UPDATE pending_orders SET status = 'ARCHIVED', updated_at = ? "
                "WHERE status != 'ARCHIVED'",
                (now_iso,),
            )

            conn.execute(
                "UPDATE trade_journal SET status = 'ARCHIVED' WHERE status != 'ARCHIVED'"
            )
            conn.execute("DELETE FROM system_state WHERE key LIKE 'daily_eq_baseline_%'")

        self.starting_equity_usd = cap
        self.kb.set_system_state("paper_starting_equity_usd", f"{cap:.2f}")
        self.kb.set_system_state("peak_equity_usd", f"{cap:.2f}")
        self.kb.set_system_state(f"daily_eq_baseline_{today_prefix}", f"{cap:.2f}")
        self.kb.set_system_state("paper_study_started_at", now_iso)
        self.risk_engine.resume_kill_switch("RESUME")

        fs = getattr(self.kb, "firestore_sync", None)
        if fs is not None and getattr(fs, "enabled", False):
            for p in archived_positions:
                fs.upsert_doc(
                    "demo_positions",
                    str(p["id"]),
                    {"id": str(p["id"]), "symbol": str(p["symbol"]), "status": "ARCHIVED"},
                )
            for o in archived_orders:
                fs.upsert_doc(
                    "pending_orders",
                    str(o["id"]),
                    {"id": str(o["id"]), "symbol": str(o["symbol"]), "status": "ARCHIVED"},
                )

        summary = self.account_summary({}, now_utc=now)
        return {
            "ok": True,
            "starting_capital_usd": cap,
            "archived_positions": len(archived_positions),
            "archived_orders": len(archived_orders),
            "kill_switch": self.risk_engine.kill_switch_state,
            "account": summary,
        }

    def check_cash_available(
        self,
        required_notional_usd: float,
        current_prices: dict[str, float],
    ) -> tuple[bool, float]:
        """Enforce Cash Reservation: available_cash = total_cash - open_cost - armed_reserved."""
        summary = self.account_summary(current_prices)
        avail = float(summary["available_cash_usd"])
        return (required_notional_usd <= avail + 1e-6), avail

    def account_summary(
        self, current_prices: dict[str, float], now_utc: datetime | None = None
    ) -> dict[str, Any]:
        today_prefix = (now_utc or datetime.now(timezone.utc)).strftime("%Y-%m-%d")
        baseline_key = f"daily_eq_baseline_{today_prefix}"
        with db_session(self.kb.db_path) as conn:
            tot_row = conn.execute(
                "SELECT COALESCE(SUM(realized_pnl_usd), 0.0) AS s, "
                "COALESCE(SUM(fees_paid_usd), 0.0) AS f FROM demo_positions "
                "WHERE status != 'ARCHIVED'"
            ).fetchone()
            day_row = conn.execute(
                """
                SELECT COALESCE(SUM(realized_pnl_usd), 0.0) AS s
                FROM demo_positions
                WHERE status != 'ARCHIVED'
                  AND (closed_at LIKE ? OR (status = 'OPEN' AND opened_at LIKE ?))
                """,
                (f"{today_prefix}%", f"{today_prefix}%"),
            ).fetchone()

        realized_total = round(float(tot_row["s"]) if tot_row else 0.0, 2)
        fees_total = round(float(tot_row["f"]) if tot_row else 0.0, 2)
        realized_today = round(float(day_row["s"]) if day_row else 0.0, 2)
        open_pos = self.kb.list_open_positions(current_prices)
        unrealized = round(sum(float(p["unrealized_pnl_usd"]) for p in open_pos), 2)

        cur_equity = round(self.starting_equity_usd + realized_total + unrealized, 2)
        stored_baseline = self.kb.get_system_state(baseline_key)
        if stored_baseline is not None:
            try:
                base_eq = max(1.0, float(stored_baseline))
            except ValueError:
                base_eq = max(1.0, self.starting_equity_usd + realized_total - realized_today)
        else:
            open_prior_upnl = sum(
                float(p["unrealized_pnl_usd"])
                for p in open_pos
                if not str(p.get("opened_at") or "").startswith(today_prefix)
            )
            base_eq = round(
                max(
                    1.0,
                    self.starting_equity_usd + realized_total - realized_today + open_prior_upnl,
                ),
                2,
            )
            self.kb.set_system_state(baseline_key, str(base_eq))

        daily_pnl_usd = round(cur_equity - base_eq, 2)
        daily_pnl_pct = round((daily_pnl_usd / base_eq) * 100.0, 2)

        open_cost = round(sum(float(p.get("notional_usd") or 0.0) for p in open_pos), 2)
        armed_orders = self.kb.list_pending_orders(status="ARMED")
        armed_reserved = 0.0
        for o in armed_orders:
            trig = float(o.get("trigger_price") or 0.0)
            sl_o = float(o.get("stop_loss") or 0.0)
            risk_pct_o = float(o.get("risk_pct") or 0.005)
            eq_o = float(o.get("equity_usd") or self.starting_equity_usd)
            dist_o = abs(trig - sl_o)
            if trig > 0 and dist_o > 0:
                est_notional = min(eq_o, (eq_o * risk_pct_o / dist_o) * trig)
                armed_reserved += est_notional
        armed_reserved = round(armed_reserved, 2)
        total_cash = round(self.starting_equity_usd + realized_total, 2)
        available_cash = round(max(0.0, total_cash - open_cost - armed_reserved), 2)
        gross_pnl_usd = round(realized_total + fees_total + unrealized, 2)
        net_pnl_usd = round(realized_total + unrealized, 2)

        return {
            "starting_equity_usd": self.starting_equity_usd,
            "current_equity_usd": cur_equity,
            "daily_baseline_equity_usd": base_eq,
            "realized_pnl_usd": realized_total,
            "unrealized_pnl_usd": unrealized,
            "gross_pnl_usd": gross_pnl_usd,
            "net_pnl_usd": net_pnl_usd,
            "fees_paid_usd": fees_total,
            "daily_pnl_usd": daily_pnl_usd,
            "daily_pnl_pct": daily_pnl_pct,
            "total_cash_usd": total_cash,
            "open_cost_usd": open_cost,
            "armed_reserved_usd": armed_reserved,
            "available_cash_usd": available_cash,
            "max_daily_loss_pct": round(self.max_daily_loss_pct * 100.0, 2),
        }
