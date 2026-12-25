from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from core.db import db_session, init_db
from core.schemas import TradeDossier, utc_now


class KnowledgeBase:
    """SQLite WAL Empirical Knowledge Base, Shadow Tracker, and Loss Autopsy."""

    def __init__(
        self,
        db_path: str | Path = "shared_state/quant.db",
        audit_log_path: str | Path | None = None,
        firestore_sync: Any = None,
    ) -> None:
        self.db_path = Path(db_path)
        self.audit_log_path = (
            Path(audit_log_path)
            if audit_log_path
            else self.db_path.parent / "decisions_audit.jsonl"
        )
        self.firestore_sync = firestore_sync
        init_db(self.db_path)

    def _sync_doc(self, collection: str, doc_id: str, payload: dict[str, Any]) -> None:
        if self.firestore_sync is not None and hasattr(self.firestore_sync, "upsert_doc"):
            self.firestore_sync.upsert_doc(collection, doc_id, payload)

    def _append_audit_log(self, payload: dict[str, Any]) -> None:
        try:
            self.audit_log_path.parent.mkdir(parents=True, exist_ok=True)
            with self.audit_log_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(payload, default=str) + "\n")
        except Exception:
            pass

    def record_decision(
        self,
        dossier: TradeDossier,
        regime: str,
        status: str,  # APPROVED_DEMO | REJECTED_SHADOW
    ) -> str:
        pos_usd = dossier.risk_verdict.position_size_usd if dossier.risk_verdict else 0.0
        risk_usd = dossier.risk_verdict.risk_amount_usd if dossier.risk_verdict else 0.0
        created_at = utc_now().isoformat()
        with db_session(self.db_path) as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO trade_journal (
                    id, symbol, verdict, status, regime,
                    entry_price, stop_loss, take_profit_1, rr_ratio,
                    position_size_usd, risk_amount_usd, confidence,
                    summary, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    dossier.dossier_id,
                    dossier.symbol,
                    dossier.verdict,
                    status,
                    regime,
                    dossier.entry_price,
                    dossier.stop_loss,
                    dossier.take_profit_1,
                    dossier.rr_ratio,
                    pos_usd,
                    risk_usd,
                    dossier.confidence,
                    dossier.summary,
                    created_at,
                ),
            )
        self._sync_doc(
            "trade_journal",
            dossier.dossier_id,
            {
                "id": dossier.dossier_id,
                "symbol": dossier.symbol,
                "verdict": dossier.verdict,
                "status": status,
                "regime": regime,
                "entry_price": dossier.entry_price,
                "stop_loss": dossier.stop_loss,
                "take_profit_1": dossier.take_profit_1,
                "rr_ratio": dossier.rr_ratio,
                "position_size_usd": pos_usd,
                "risk_amount_usd": risk_usd,
                "confidence": dossier.confidence,
                "summary": dossier.summary,
                "created_at": created_at,
            },
        )
        self._append_audit_log(
            {
                "timestamp_utc": created_at,
                "dossier_id": dossier.dossier_id,
                "symbol": dossier.symbol,
                "verdict": dossier.verdict,
                "side": dossier.side,
                "status": status,
                "regime": regime,
                "entry_price": dossier.entry_price,
                "stop_loss": dossier.stop_loss,
                "take_profit_1": dossier.take_profit_1,
                "rr_ratio": dossier.rr_ratio,
                "confluence_score": dossier.confluence_score,
                "confidence": dossier.confidence,
                "vetoes": dossier.risk_verdict.vetoes if dossier.risk_verdict else [],
            }
        )
        return dossier.dossier_id

    def update_outcomes(
        self,
        record_id: str,
        outcome_1h_pct: float | None = None,
        outcome_6h_pct: float | None = None,
        outcome_24h_pct: float | None = None,
    ) -> str | None:
        autopsy: str | None = None
        if outcome_24h_pct is not None and outcome_24h_pct < 0:
            autopsy = self._generate_loss_autopsy(record_id, outcome_24h_pct)
        row_dict: dict[str, Any] | None = None
        with db_session(self.db_path) as conn:
            conn.execute(
                """
                UPDATE trade_journal
                SET outcome_1h_pct = COALESCE(?, outcome_1h_pct),
                    outcome_6h_pct = COALESCE(?, outcome_6h_pct),
                    outcome_24h_pct = COALESCE(?, outcome_24h_pct),
                    autopsy_lesson = COALESCE(?, autopsy_lesson)
                WHERE id = ?
                """,
                (outcome_1h_pct, outcome_6h_pct, outcome_24h_pct, autopsy, record_id),
            )
            row = conn.execute(
                "SELECT * FROM trade_journal WHERE id = ?", (record_id,)
            ).fetchone()
            if row:
                row_dict = dict(row)
        if row_dict:
            self._sync_doc("trade_journal", record_id, row_dict)
        return autopsy

    def _generate_loss_autopsy(self, record_id: str, outcome_24h_pct: float) -> str:
        with db_session(self.db_path) as conn:
            row = conn.execute(
                "SELECT symbol, regime, rr_ratio FROM trade_journal WHERE id = ?",
                (record_id,),
            ).fetchone()
        if not row:
            return f"Loss autopsy ({outcome_24h_pct:.2f}%): review invalidation stop."
        return (
            f"Loss in {row['symbol']} ({row['regime']}, R:R {row['rr_ratio']:.2f}) "
            f"of {outcome_24h_pct:.2f}% at 24h: tighten regime filter or require stronger BOS."
        )

    def get_similar_case_stats(self, symbol: str, regime: str) -> tuple[float | None, int]:
        with db_session(self.db_path) as conn:
            rows = conn.execute(
                """
                SELECT outcome_24h_pct FROM trade_journal
                WHERE symbol = ? AND regime = ? AND outcome_24h_pct IS NOT NULL
                """,
                (symbol, regime),
            ).fetchall()
        if not rows:
            return None, 0
        wins = sum(1 for r in rows if float(r["outcome_24h_pct"]) > 0)
        return round((wins / len(rows)) * 100.0, 2), len(rows)

    def evaluate_pending_outcomes(
        self,
        current_prices: dict[str, float],
        now_utc: Any = None,
    ) -> int:
        """Score +1h, +6h, and +24h directional outcomes for pending journal records."""
        from datetime import datetime, timezone

        now = now_utc or datetime.now(timezone.utc)
        updated = 0
        with db_session(self.db_path) as conn:
            rows = conn.execute(
                """
                SELECT id, symbol, verdict, entry_price, created_at,
                       outcome_1h_pct, outcome_6h_pct, outcome_24h_pct
                FROM trade_journal
                WHERE outcome_24h_pct IS NULL
                """
            ).fetchall()

        for r in rows:
            price = current_prices.get(r["symbol"])
            entry = float(r["entry_price"])
            if not price or entry <= 0:
                continue
            created = datetime.fromisoformat(str(r["created_at"]).replace("Z", "+00:00"))
            age_hours = (now - created).total_seconds() / 3600.0
            direction = -1.0 if "SHORT" in str(r["verdict"] or "").upper() else 1.0
            pct = round(((price - entry) / entry) * 100.0 * direction, 2)
            o1 = pct if age_hours >= 1.0 and r["outcome_1h_pct"] is None else None
            o6 = pct if age_hours >= 6.0 and r["outcome_6h_pct"] is None else None
            o24 = pct if age_hours >= 24.0 and r["outcome_24h_pct"] is None else None
            if o1 is not None or o6 is not None or o24 is not None:
                self.update_outcomes(r["id"], o1, o6, o24)
                updated += 1
        return updated

    def get_calibration_stats(self) -> dict[str, Any]:
        """Compute empirical Brier score across all resolved 24h journal outcomes."""
        with db_session(self.db_path) as conn:
            rows = conn.execute(
                """
                SELECT confidence, outcome_24h_pct FROM trade_journal
                WHERE outcome_24h_pct IS NOT NULL
                """
            ).fetchall()
        if not rows:
            return {"resolved_count": 0, "brier_score": None, "empirical_win_rate_pct": None}
        sq_errors: list[float] = []
        wins = 0
        for r in rows:
            prob = max(0.0, min(1.0, float(r["confidence"]) / 100.0))
            actual = 1.0 if float(r["outcome_24h_pct"]) > 0 else 0.0
            wins += int(actual)
            sq_errors.append((prob - actual) ** 2)
        brier = round(sum(sq_errors) / len(sq_errors), 4)
        win_rate = round((wins / len(rows)) * 100.0, 2)
        return {
            "resolved_count": len(rows),
            "brier_score": brier,
            "empirical_win_rate_pct": win_rate,
        }

    def calibrate_confidence(self, raw_confidence: int) -> float:
        """Shrink raw AI confidence toward empirical hit-rate when history exists."""
        stats = self.get_calibration_stats()
        n = int(stats["resolved_count"])
        emp = stats["empirical_win_rate_pct"]
        if n < 3 or emp is None:
            return round(float(raw_confidence) * 0.85, 1)
        weight_emp = min(0.6, n / 20.0)
        calibrated = (1.0 - weight_emp) * float(raw_confidence) + weight_emp * float(emp)
        return round(max(0.0, min(100.0, calibrated)), 1)

    def open_demo_position(
        self,
        *,
        position_id: str,
        symbol: str,
        entry_price: float,
        stop_loss: float,
        take_profit_1: float,
        qty: float,
        notional_usd: float,
        risk_usd: float,
        risk_pct: float,
        side: str = "LONG",
        take_profit_2: float | None = None,
    ) -> dict[str, Any]:
        opened_at = utc_now().isoformat()
        clean_side = "SHORT" if str(side).upper() == "SHORT" else "LONG"
        with db_session(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO demo_positions (
                    id, symbol, side, entry_price, stop_loss, take_profit_1, take_profit_2,
                    qty, notional_usd, risk_usd, risk_pct, status, opened_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'OPEN', ?)
                """,
                (
                    position_id,
                    symbol,
                    clean_side,
                    entry_price,
                    stop_loss,
                    take_profit_1,
                    take_profit_2,
                    qty,
                    notional_usd,
                    risk_usd,
                    risk_pct,
                    opened_at,
                ),
            )
        pos_doc = {
            "id": position_id,
            "symbol": symbol,
            "side": clean_side,
            "entry_price": entry_price,
            "stop_loss": stop_loss,
            "take_profit_1": take_profit_1,
            "take_profit_2": take_profit_2,
            "tp1_hit": 0,
            "qty": qty,
            "notional_usd": notional_usd,
            "risk_usd": risk_usd,
            "risk_pct": risk_pct,
            "status": "OPEN",
            "opened_at": opened_at,
        }
        self._sync_doc("demo_positions", position_id, pos_doc)
        return pos_doc

    def get_open_portfolio_heat_pct(self) -> float:
        with db_session(self.db_path) as conn:
            row = conn.execute(
                "SELECT COALESCE(SUM(risk_pct), 0.0) AS heat "
                "FROM demo_positions WHERE status = 'OPEN'"
            ).fetchone()
        return round(float(row["heat"]) if row else 0.0, 6)

    def get_directional_exposure(self, side: str) -> tuple[float, set[str]]:
        """Return (same-direction open risk_pct, set of open symbols) for correlation guard."""
        clean_side = "SHORT" if str(side).upper() == "SHORT" else "LONG"
        with db_session(self.db_path) as conn:
            rows = conn.execute(
                "SELECT symbol, side, risk_pct FROM demo_positions WHERE status = 'OPEN'"
            ).fetchall()
        same_dir_risk = sum(
            float(r["risk_pct"]) for r in rows if str(r["side"] or "LONG").upper() == clean_side
        )
        symbols = {str(r["symbol"]) for r in rows}
        return round(same_dir_risk, 6), symbols

    def list_open_positions(self, current_prices: dict[str, float]) -> list[dict[str, Any]]:
        with db_session(self.db_path) as conn:
            rows = conn.execute(
                "SELECT * FROM demo_positions WHERE status = 'OPEN' ORDER BY opened_at DESC"
            ).fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            item = dict(r)
            mark = float(current_prices.get(item["symbol"], item["entry_price"]))
            entry = float(item["entry_price"])
            qty = float(item["qty"])
            direction = -1.0 if str(item.get("side") or "LONG").upper() == "SHORT" else 1.0
            upnl_usd = round((mark - entry) * qty * direction, 2)
            upnl_pct = round(((mark - entry) / entry) * 100.0 * direction, 2) if entry > 0 else 0.0
            item["mark_price"] = round(mark, 4)
            item["unrealized_pnl_usd"] = upnl_usd
            item["unrealized_pnl_pct"] = upnl_pct
            out.append(item)
        return out

    def close_demo_position(self, position_id: str, exit_price: float) -> dict[str, Any] | None:
        closed_row: dict[str, Any] | None = None
        with db_session(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM demo_positions WHERE id = ? AND status = 'OPEN'",
                (position_id,),
            ).fetchone()
            if not row:
                return None
            entry = float(row["entry_price"])
            qty = float(row["qty"])
            prev_pnl = float(row["realized_pnl_usd"] or 0.0)
            direction = -1.0 if str(row["side"] or "LONG").upper() == "SHORT" else 1.0
            runner_pnl = round((exit_price - entry) * qty * direction, 2)
            total_pnl = round(prev_pnl + runner_pnl, 2)
            pnl_pct = (
                round(((exit_price - entry) / entry) * 100.0 * direction, 2)
                if entry > 0
                else 0.0
            )
            closed_at = utc_now().isoformat()
            conn.execute(
                """
                UPDATE demo_positions
                SET status = 'CLOSED', exit_price = ?, realized_pnl_usd = ?, closed_at = ?
                WHERE id = ?
                """,
                (exit_price, total_pnl, closed_at, position_id),
            )
            updated_row = conn.execute(
                "SELECT * FROM demo_positions WHERE id = ?", (position_id,)
            ).fetchone()
            if updated_row:
                closed_row = dict(updated_row)
        if closed_row:
            self._sync_doc("demo_positions", position_id, closed_row)
        self.update_outcomes(position_id, outcome_24h_pct=pnl_pct)
        return {
            "id": position_id,
            "symbol": row["symbol"],
            "side": str(row["side"] or "LONG"),
            "exit_price": exit_price,
            "realized_pnl_usd": total_pnl,
            "realized_pnl_pct": pnl_pct,
            "status": "CLOSED",
        }

    def list_journal(self, limit: int = 50) -> list[dict[str, Any]]:
        with db_session(self.db_path) as conn:
            rows = conn.execute(
                "SELECT * FROM trade_journal ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def sync_position_to_cloud(self, position_id: str) -> bool:
        """Mirror an updated demo_positions row to Firestore (fixes PaperBroker auto-fill gap)."""
        with db_session(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM demo_positions WHERE id = ?", (position_id,)
            ).fetchone()
        if not row:
            return False
        self._sync_doc("demo_positions", position_id, dict(row))
        return True

    def move_position_sl_to_breakeven(self, position_id: str) -> dict[str, Any] | None:
        """Lock an OPEN demo position's stop_loss to entry_price and release risk heat."""
        updated_doc: dict[str, Any] | None = None
        with db_session(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM demo_positions WHERE id = ? AND status = 'OPEN'",
                (position_id,),
            ).fetchone()
            if not row:
                return None
            entry = float(row["entry_price"])
            conn.execute(
                """
                UPDATE demo_positions
                SET stop_loss = ?, risk_usd = 0.0, risk_pct = 0.0
                WHERE id = ? AND status = 'OPEN'
                """,
                (entry, position_id),
            )
            fresh = conn.execute(
                "SELECT * FROM demo_positions WHERE id = ?", (position_id,)
            ).fetchone()
            if fresh:
                updated_doc = dict(fresh)
        if updated_doc:
            self._sync_doc("demo_positions", position_id, updated_doc)
        return updated_doc

    def create_price_alert(
        self,
        *,
        symbol: str,
        condition: str,
        target_price: float,
        note: str = "",
    ) -> dict[str, Any]:
        from uuid import uuid4

        alert_id = str(uuid4())
        clean_cond = "BELOW" if str(condition).upper() == "BELOW" else "ABOVE"
        now_iso = utc_now().isoformat()
        clean_note = note.strip()[:200]
        doc = {
            "id": alert_id,
            "symbol": symbol,
            "condition": clean_cond,
            "target_price": round(float(target_price), 4),
            "note": clean_note,
            "status": "ACTIVE",
            "created_at": now_iso,
            "triggered_at": None,
        }
        with db_session(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO price_alerts (
                    id, symbol, condition, target_price, note, status, created_at, triggered_at
                ) VALUES (?, ?, ?, ?, ?, 'ACTIVE', ?, NULL)
                """,
                (alert_id, symbol, clean_cond, doc["target_price"], clean_note, now_iso),
            )
        self._sync_doc("price_alerts", alert_id, doc)
        return doc

    def list_price_alerts(self, limit: int = 40) -> list[dict[str, Any]]:
        with db_session(self.db_path) as conn:
            rows = conn.execute(
                """
                SELECT * FROM price_alerts
                WHERE status != 'CANCELED'
                ORDER BY CASE WHEN status = 'ACTIVE' THEN 0 ELSE 1 END, created_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def cancel_price_alert(self, alert_id: str) -> bool:
        canceled_doc: dict[str, Any] | None = None
        with db_session(self.db_path) as conn:
            row = conn.execute("SELECT * FROM price_alerts WHERE id = ?", (alert_id,)).fetchone()
            if not row:
                return False
            conn.execute("UPDATE price_alerts SET status = 'CANCELED' WHERE id = ?", (alert_id,))
            fresh = conn.execute("SELECT * FROM price_alerts WHERE id = ?", (alert_id,)).fetchone()
            if fresh:
                canceled_doc = dict(fresh)
        if canceled_doc:
            self._sync_doc("price_alerts", alert_id, canceled_doc)
        return True

    def evaluate_price_alerts(self, current_prices: dict[str, float]) -> list[dict[str, Any]]:
        """Evaluate all ACTIVE alerts against live prices and trigger any crossed targets."""
        triggered: list[dict[str, Any]] = []
        now_iso = utc_now().isoformat()
        with db_session(self.db_path) as conn:
            rows = conn.execute("SELECT * FROM price_alerts WHERE status = 'ACTIVE'").fetchall()
            for r in rows:
                sym = str(r["symbol"])
                px = current_prices.get(sym)
                if px is None or px <= 0:
                    continue
                target = float(r["target_price"])
                cond = str(r["condition"]).upper()
                hit = (px >= target) if cond == "ABOVE" else (px <= target)
                if not hit:
                    continue
                conn.execute(
                    """
                    UPDATE price_alerts
                    SET status = 'TRIGGERED', triggered_at = ?
                    WHERE id = ? AND status = 'ACTIVE'
                    """,
                    (now_iso, r["id"]),
                )
                doc = dict(r)
                doc["status"] = "TRIGGERED"
                doc["triggered_at"] = now_iso
                doc["trigger_price_seen"] = round(float(px), 4)
                triggered.append(doc)
        for doc in triggered:
            self._sync_doc("price_alerts", str(doc["id"]), doc)
        return triggered

    def get_paper_analytics(self) -> dict[str, Any]:
        """Compute per-pair and overall closed paper-trade performance metrics."""
        with db_session(self.db_path) as conn:
            rows = conn.execute(
                "SELECT * FROM demo_positions WHERE status = 'CLOSED' ORDER BY closed_at DESC"
            ).fetchall()
        if not rows:
            return {
                "closed_trades": 0,
                "win_rate_pct": 0.0,
                "net_pnl_usd": 0.0,
                "profit_factor": 0.0,
                "by_symbol": [],
                "recent_closed": [],
            }
        by_sym: dict[str, dict[str, float]] = {}
        gross_win = 0.0
        gross_loss = 0.0
        total_wins = 0
        net_pnl = 0.0
        for r in rows:
            sym = str(r["symbol"])
            pnl = float(r["realized_pnl_usd"] or 0.0)
            net_pnl += pnl
            if pnl > 0:
                gross_win += pnl
                total_wins += 1
            elif pnl < 0:
                gross_loss += abs(pnl)
            st = by_sym.setdefault(
                sym,
                {
                    "trades": 0.0,
                    "wins": 0.0,
                    "net_pnl": 0.0,
                    "gross_win": 0.0,
                    "gross_loss": 0.0,
                },
            )
            st["trades"] += 1
            st["net_pnl"] += pnl
            if pnl > 0:
                st["wins"] += 1
                st["gross_win"] += pnl
            elif pnl < 0:
                st["gross_loss"] += abs(pnl)

        pair_rows = []
        for sym, st in sorted(by_sym.items(), key=lambda kv: kv[1]["net_pnl"], reverse=True):
            t_cnt = int(st["trades"])
            pf = (
                round(st["gross_win"] / st["gross_loss"], 2)
                if st["gross_loss"] > 0
                else (round(st["gross_win"], 2) if st["gross_win"] > 0 else 0.0)
            )
            pair_rows.append(
                {
                    "symbol": sym,
                    "trades": t_cnt,
                    "win_rate_pct": round((st["wins"] / t_cnt) * 100.0, 1) if t_cnt else 0.0,
                    "net_pnl_usd": round(st["net_pnl"], 2),
                    "profit_factor": pf,
                }
            )
        overall_pf = (
            round(gross_win / gross_loss, 2)
            if gross_loss > 0
            else (round(gross_win, 2) if gross_win > 0 else 0.0)
        )
        return {
            "closed_trades": len(rows),
            "win_rate_pct": round((total_wins / len(rows)) * 100.0, 1),
            "net_pnl_usd": round(net_pnl, 2),
            "profit_factor": overall_pf,
            "by_symbol": pair_rows,
            "recent_closed": [dict(r) for r in rows[:15]],
        }
