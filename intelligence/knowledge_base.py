from __future__ import annotations

from pathlib import Path
from typing import Any

from core.db import db_session, init_db
from core.schemas import TradeDossier, utc_now


class KnowledgeBase:
    """SQLite WAL Empirical Knowledge Base, Shadow Tracker, and Loss Autopsy."""

    def __init__(self, db_path: str | Path = "shared_state/quant.db") -> None:
        self.db_path = Path(db_path)
        init_db(self.db_path)

    def record_decision(
        self,
        dossier: TradeDossier,
        regime: str,
        status: str,  # APPROVED_DEMO | REJECTED_SHADOW
    ) -> str:
        pos_usd = dossier.risk_verdict.position_size_usd if dossier.risk_verdict else 0.0
        risk_usd = dossier.risk_verdict.risk_amount_usd if dossier.risk_verdict else 0.0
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
                    utc_now().isoformat(),
                ),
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
        """Score +1h, +6h, and +24h outcomes for pending journal records."""
        from datetime import datetime, timezone

        now = now_utc or datetime.now(timezone.utc)
        updated = 0
        with db_session(self.db_path) as conn:
            rows = conn.execute(
                """
                SELECT id, symbol, entry_price, created_at,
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
            pct = round(((price - entry) / entry) * 100.0, 2)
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

    def list_journal(self, limit: int = 50) -> list[dict[str, Any]]:
        with db_session(self.db_path) as conn:
            rows = conn.execute(
                "SELECT * FROM trade_journal ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]
