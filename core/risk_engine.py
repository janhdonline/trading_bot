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
    ) -> None:
        self.limits_path = Path(limits_path)
        self.sha_path = Path(sha_path)
        self.events_path = Path(events_path)
        self.limits = self._load_and_verify_limits()
        self._kill_switch: Literal["ACTIVE", "SOFT", "HARD"] = "ACTIVE"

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
        if raw.get("mode") != "demo_only":
            raise RiskConfigTamperError("Hard Invariant violated: mode must be demo_only")
        return RiskLimits(**raw)

    @property
    def kill_switch_state(self) -> Literal["ACTIVE", "SOFT", "HARD"]:
        return self._kill_switch

    def trigger_kill_switch(self, level: Literal["SOFT", "HARD"]) -> None:
        self._kill_switch = level

    def resume_kill_switch(self, confirmation: str) -> bool:
        if confirmation.strip() != "RESUME":
            return False
        self._kill_switch = "ACTIVE"
        return True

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
        requested_risk_pct: float | None = None,
        now_utc: datetime | None = None,
        macro_event_override: bool | None = None,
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

        macro_active = (
            macro_event_override
            if macro_event_override is not None
            else self.is_macro_window_active(now_utc)[0]
        )
        if macro_active:
            vetoes.append("VETO_MACRO_WINDOW")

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
