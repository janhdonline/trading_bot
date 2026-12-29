from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from core.schemas import RiskVerdict


class RiskConfigTamperError(RuntimeError):
    """Raised when risk_limits.json fails SHA-256 integrity verification."""


@dataclass(frozen=True)
class RiskLimits:
    mode: str
    min_risk_per_trade_pct: float
    max_risk_per_trade_pct: float
    default_risk_per_trade_pct: float
    max_portfolio_heat_pct: float
    min_reward_risk_ratio: float
    max_orderbook_spread_pct: float
    max_long_funding_rate_pct: float
    macro_event_window_hours: float


class RiskEngine:
    def __init__(
        self,
        limits_path: str | Path = "config/risk_limits.json",
        sha_path: str | Path = "config/risk_limits.sha256",
        events_path: str | Path = "config/events_calendar.json",
        db_path: str | Path | None = None,
        firestore_sync: object | None = None,
    ) -> None:
        self.limits_path = Path(limits_path)
        self.sha_path = Path(sha_path)
        self.events_path = Path(events_path)
        self.db_path = Path(db_path) if db_path else None
        self.firestore_sync = firestore_sync
        self.limits = self._load_and_verify_limits()
        self._kill_switch: Literal["ACTIVE", "SOFT", "HARD"] = self._load_kill_switch()

    def _load_kill_switch(self) -> Literal["ACTIVE", "SOFT", "HARD"]:
        if not self.db_path:
            return "ACTIVE"
        from core.db import db_session, init_db

        init_db(self.db_path)
        with db_session(self.db_path) as conn:
            row = conn.execute(
                "SELECT value FROM system_state WHERE key = 'kill_switch'"
            ).fetchone()
        if row and row["value"] in ("ACTIVE", "SOFT", "HARD"):
            return row["value"]
        return "ACTIVE"

    def _save_kill_switch(self, state: Literal["ACTIVE", "SOFT", "HARD"]) -> None:
        if not self.db_path:
            return
        from core.db import db_session, init_db

        init_db(self.db_path)
        now = datetime.now(timezone.utc).isoformat()
        with db_session(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO system_state (key, value, updated_at)
                VALUES ('kill_switch', ?, ?)
                ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at
                """,
                (state, now),
            )
        if self.firestore_sync is not None and hasattr(self.firestore_sync, "upsert_doc"):
            self.firestore_sync.upsert_doc(
                "system_state",
                "kill_switch",
                {"key": "kill_switch", "value": state, "updated_at": now},
            )

    def _load_and_verify_limits(self) -> RiskLimits:
        if not self.limits_path.exists() or not self.sha_path.exists():
            raise RiskConfigTamperError("Missing risk_limits.json or risk_limits.sha256")
        actual_hash = hashlib.sha256(self.limits_path.read_bytes()).hexdigest()
        expected_line = self.sha_path.read_text(encoding="utf-8").strip()
        expected_hash = expected_line.split()[0] if expected_line else ""
        if actual_hash != expected_hash:
            raise RiskConfigTamperError(
                f"SHA-256 mismatch for {self.limits_path}: "
                f"expected {expected_hash}, got {actual_hash}"
            )
        raw = json.loads(self.limits_path.read_text(encoding="utf-8"))
        if raw.get("mode") not in ("demo_only", "live_spot_copilot"):
            raise RiskConfigTamperError(
                "Hard Invariant violated: mode must be demo_only or live_spot_copilot"
            )
        return RiskLimits(**raw)

    @property
    def kill_switch_state(self) -> Literal["ACTIVE", "SOFT", "HARD"]:
        return self._kill_switch

    def trigger_kill_switch(self, level: Literal["SOFT", "HARD"]) -> None:
        self._kill_switch = level
        self._save_kill_switch(level)

    def resume_kill_switch(self, confirmation: str) -> bool:
        if confirmation.strip() != "RESUME":
            return False
        self._kill_switch = "ACTIVE"
        self._save_kill_switch("ACTIVE")
        return True

    def enforce_daily_drawdown_guard(
        self,
        daily_pnl_pct: float,
        max_daily_loss_pct: float = 0.02,
    ) -> bool:
        """Auto-trigger persistent SOFT Kill-Switch when daily loss reaches -2.0%."""
        if daily_pnl_pct <= -abs(max_daily_loss_pct) and self._kill_switch == "ACTIVE":
            self.trigger_kill_switch("SOFT")
            return True
        return False

    def upcoming_macro_events(self, now_utc: datetime | None = None) -> list[dict[str, object]]:
        if not self.events_path.exists():
            return []
        now = now_utc or datetime.now(timezone.utc)
        data = json.loads(self.events_path.read_text(encoding="utf-8"))
        out: list[dict[str, object]] = []
        for ev in data.get("events", []):
            ev_time = datetime.fromisoformat(ev["timestamp_utc"].replace("Z", "+00:00"))
            delta_hrs = round((ev_time - now).total_seconds() / 3600.0, 1)
            out.append(
                {
                    "name": ev.get("name", "Macro Event"),
                    "impact": ev.get("impact", "HIGH"),
                    "timestamp_utc": ev["timestamp_utc"],
                    "hours_until": delta_hrs,
                    "in_veto_window": abs(delta_hrs) <= self.limits.macro_event_window_hours,
                }
            )
        out.sort(key=lambda x: float(x["hours_until"]))
        return out

    def is_macro_window_active(self, now_utc: datetime | None = None) -> tuple[bool, str | None]:
        if not self.events_path.exists():
            return False, None
        now = now_utc or datetime.now(timezone.utc)
        data = json.loads(self.events_path.read_text(encoding="utf-8"))
        window_sec = self.limits.macro_event_window_hours * 3600.0
        for ev in data.get("events", []):
            if ev.get("impact") != "HIGH":
                continue
            ev_time = datetime.fromisoformat(ev["timestamp_utc"].replace("Z", "+00:00"))
            if abs((now - ev_time).total_seconds()) <= window_sec:
                return True, ev.get("name", "HIGH_IMPACT_EVENT")
        return False, None

    def evaluate(
        self,
        *,
        equity_usd: float,
        entry_price: float,
        stop_loss: float,
        take_profit: float,
        spread_pct: float,
        funding_rate: float = 0.0,
        side: Literal["LONG", "SHORT"] = "LONG",
        current_open_risk_pct: float = 0.0,
        same_direction_risk_pct: float = 0.0,
        max_same_direction_risk_pct: float = 0.02,
        symbol: str | None = None,
        open_symbols: set[str] | list[str] | None = None,
        requested_risk_pct: float | None = None,
        now_utc: datetime | None = None,
        macro_event_override: bool | None = None,
        macro_event_blackout: bool = False,
        discipline_vetoes: list[str] | None = None,
        pair_correlations: dict[str, float] | None = None,
        open_same_side_risk_by_symbol: dict[str, float] | None = None,
        max_correlated_cluster_risk_pct: float = 0.015,
    ) -> RiskVerdict:
        vetoes: list[str] = []

        if self._kill_switch in ("SOFT", "HARD"):
            vetoes.append("VETO_KILL_SWITCH")

        risk_dist = abs(entry_price - stop_loss)
        reward_dist = abs(take_profit - entry_price)
        rr_ratio = (reward_dist / risk_dist) if risk_dist > 0 else 0.0
        if rr_ratio < self.limits.min_reward_risk_ratio:
            vetoes.append("VETO_LOW_RR")

        if spread_pct > self.limits.max_orderbook_spread_pct:
            vetoes.append("VETO_HIGH_SPREAD")

        if side == "LONG" and funding_rate > self.limits.max_long_funding_rate_pct:
            vetoes.append("VETO_CROWDED_FUNDING")
        if side == "SHORT" and funding_rate < -self.limits.max_long_funding_rate_pct:
            vetoes.append("VETO_CROWDED_SHORT_FUNDING")

        macro_active = (
            macro_event_override
            if macro_event_override is not None
            else self.is_macro_window_active(now_utc)[0]
        )
        if macro_active:
            vetoes.append("VETO_MACRO_WINDOW")
        if macro_event_blackout:
            vetoes.append("VETO_MACRO_EVENT_WINDOW")
        for dv in discipline_vetoes or []:
            if dv and dv not in vetoes:
                vetoes.append(str(dv))

        risk_pct = (
            requested_risk_pct
            if requested_risk_pct is not None
            else self.limits.default_risk_per_trade_pct
        )
        risk_pct = max(
            self.limits.min_risk_per_trade_pct,
            min(self.limits.max_risk_per_trade_pct, risk_pct),
        )

        projected_heat = current_open_risk_pct + risk_pct
        if projected_heat > self.limits.max_portfolio_heat_pct + 1e-9:
            vetoes.append("VETO_PORTFOLIO_HEAT")

        if (symbol and open_symbols and symbol in open_symbols) or (
            same_direction_risk_pct + risk_pct > max_same_direction_risk_pct + 1e-9
        ):
            vetoes.append("VETO_CORRELATED_EXPOSURE")

        if pair_correlations and open_same_side_risk_by_symbol:
            corr_peers_risk = sum(
                float(r)
                for sym_open, r in open_same_side_risk_by_symbol.items()
                if sym_open != symbol and float(pair_correlations.get(sym_open, 0.0)) >= 0.82
            )
            if (
                corr_peers_risk > 0
                and (risk_pct + corr_peers_risk) > max_correlated_cluster_risk_pct + 1e-9
            ):
                vetoes.append("VETO_HIGH_CORRELATION_CLUSTER")

        if vetoes or equity_usd <= 0 or risk_dist <= 0 or entry_price <= 0:
            return RiskVerdict(
                approved=False,
                vetoes=vetoes if vetoes else ["VETO_INVALID_PARAMS"],
                position_size_usd=0.0,
                position_qty=0.0,
                risk_amount_usd=0.0,
                risk_pct=risk_pct,
                portfolio_heat_pct=current_open_risk_pct,
                kill_switch_state=self._kill_switch,
            )

        risk_amount_usd = round(equity_usd * risk_pct, 2)
        position_qty = risk_amount_usd / risk_dist
        position_size_usd = round(position_qty * entry_price, 2)

        return RiskVerdict(
            approved=True,
            vetoes=[],
            position_size_usd=position_size_usd,
            position_qty=round(position_qty, 8),
            risk_amount_usd=risk_amount_usd,
            risk_pct=risk_pct,
            portfolio_heat_pct=round(projected_heat, 6),
            kill_switch_state=self._kill_switch,
        )
