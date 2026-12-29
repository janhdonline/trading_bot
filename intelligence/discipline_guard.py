from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from typing import Any

from core.db import db_session
from intelligence.knowledge_base import KnowledgeBase

PEAK_EQUITY_KEY = "peak_equity_usd_v9"


def _parse_dt(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


class DisciplineGuard:
    """Psychology & execution discipline shield: Tilt Lock, 3/Day Cap, FOMO, Spread/Vol, DD Cap."""

    def __init__(
        self,
        kb: KnowledgeBase,
        max_trades_per_day: int = 3,
        tilt_window_hours: float = 12.0,
        tilt_cooldown_hours: float = 4.0,
        dd_throttle_threshold_pct: float = 0.03,
    ) -> None:
        self.kb = kb
        self.max_trades_per_day = max_trades_per_day
        self.tilt_window_hours = tilt_window_hours
        self.tilt_cooldown_hours = tilt_cooldown_hours
        self.dd_throttle_threshold_pct = dd_throttle_threshold_pct

    def _update_and_get_peak_equity(self, current_equity_usd: float) -> float:
        cur = current_equity_usd if math.isfinite(current_equity_usd) else 10000.0
        raw = self.kb.get_system_state(PEAK_EQUITY_KEY)
        prev = 0.0
        if raw:
            try:
                prev = float(raw)
            except ValueError:
                prev = 0.0
        peak = max(cur, prev, 100.0)
        if peak > prev:
            self.kb.set_system_state(PEAK_EQUITY_KEY, f"{peak:.2f}")
        return peak

    def _inspect_recent_positions(self, now: datetime) -> tuple[bool, float, int]:
        """Return (in_tilt_cooldown, cooldown_remaining_min, trades_opened_today_utc)."""
        day_start = datetime(now.year, now.month, now.day, tzinfo=timezone.utc)
        cutoff_12h = now - timedelta(hours=self.tilt_window_hours)

        with db_session(self.kb.db_path) as conn:
            all_rows = conn.execute(
                "SELECT status, realized_pnl_usd, opened_at, closed_at "
                "FROM demo_positions ORDER BY COALESCE(closed_at, opened_at) DESC LIMIT 40"
            ).fetchall()

        trades_today = 0
        closed_recent: list[tuple[datetime, float]] = []
        for r in all_rows:
            op_dt = _parse_dt(r["opened_at"])
            if op_dt is not None and op_dt >= day_start:
                trades_today += 1
            if str(r["status"]).upper().startswith("CLOSED"):
                cl_dt = _parse_dt(r["closed_at"])
                if cl_dt is not None and cl_dt >= cutoff_12h:
                    closed_recent.append((cl_dt, float(r["realized_pnl_usd"] or 0.0)))

        closed_recent.sort(key=lambda x: x[0], reverse=True)
        in_tilt = False
        rem_min = 0.0
        if len(closed_recent) >= 2:
            c1_dt, pnl1 = closed_recent[0]
            _c2_dt, pnl2 = closed_recent[1]
            if pnl1 < 0 and pnl2 < 0:
                elapsed_hr = (now - c1_dt).total_seconds() / 3600.0
                if 0 <= elapsed_hr < self.tilt_cooldown_hours:
                    in_tilt = True
                    rem_min = round((self.tilt_cooldown_hours - elapsed_hr) * 60.0, 1)

        return in_tilt, rem_min, trades_today

    def evaluate(
        self,
        *,
        setup_grade: str = "NO_TRADE",
        current_equity_usd: float = 10000.0,
        spread_pct: float = 0.0,
        atr_14: float = 0.0,
        latest_bar_range: float = 0.0,
        price_vs_ema20_atr: float = 0.0,
        extra_soft_downgrades: list[str] | None = None,
        now_utc: datetime | None = None,
    ) -> dict[str, Any]:
        now = now_utc or datetime.now(timezone.utc)
        hard_vetoes: list[str] = []
        soft_downgrades: list[str] = list(extra_soft_downgrades or [])

        in_tilt, tilt_rem_min, trades_today = self._inspect_recent_positions(now)
        if in_tilt:
            hard_vetoes.append("VETO_TILT_COOLDOWN")
        if trades_today >= self.max_trades_per_day:
            hard_vetoes.append("VETO_OVERTRADING_CAP")

        if abs(price_vs_ema20_atr) > 2.2:
            soft_downgrades.append("VETO_FOMO_CHASE")
        if spread_pct > 0.0010:
            soft_downgrades.append("VETO_WIDE_SPREAD")
        if atr_14 > 0 and latest_bar_range > 2.5 * atr_14:
            soft_downgrades.append("VETO_VOLATILITY_SPIKE")

        peak_eq = self._update_and_get_peak_equity(current_equity_usd)
        dd_pct = max(0.0, (peak_eq - current_equity_usd) / peak_eq) if peak_eq > 0 else 0.0
        dd_throttle = dd_pct >= self.dd_throttle_threshold_pct

        is_s_plus = setup_grade in ("S+ ULTRA", "S-TIER")
        base_risk = 0.01 if is_s_plus else 0.005
        if dd_throttle or soft_downgrades:
            rec_risk = 0.005
        else:
            rec_risk = base_risk

        if dd_throttle and not is_s_plus and setup_grade not in ("NO_TRADE", "WATCHLIST"):
            soft_downgrades.append("DD_THROTTLE_S_PLUS_ONLY")

        # Deduplicate while preserving order
        soft_unique = list(dict.fromkeys(soft_downgrades))

        return {
            "hard_vetoes": hard_vetoes,
            "soft_downgrades": soft_unique,
            "in_tilt_cooldown": in_tilt,
            "tilt_cooldown_remaining_min": tilt_rem_min,
            "trades_today_utc": trades_today,
            "max_trades_per_day": self.max_trades_per_day,
            "peak_equity_usd": round(peak_eq, 2),
            "drawdown_from_peak_pct": round(dd_pct * 100.0, 2),
            "dd_throttle_active": dd_throttle,
            "s_plus_only": dd_throttle,
            "recommended_risk_pct": round(rec_risk, 4),
        }
