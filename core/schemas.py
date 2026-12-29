from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class OHLCVBar(BaseModel):
    model_config = ConfigDict(extra="forbid")

    timestamp: int
    open: float
    high: float
    low: float
    close: float
    volume: float


class MarketSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    symbol: str
    timeframe: str = "1h"
    price: float = Field(gt=0)
    bid: float = Field(gt=0)
    ask: float = Field(gt=0)
    spread_pct: float = Field(ge=0)
    funding_rate: float = 0.0
    oi_delta_pct: float = 0.0
    retail_long_ratio: float = Field(ge=0.0, le=1.0, default=0.5)
    bybit_mark_price: float = 0.0
    exchange_basis_pct: float = 0.0
    btc_macro_bias: Literal["BULLISH", "BEARISH", "NEUTRAL"] = "NEUTRAL"
    orderbook_imbalance: float = Field(ge=-1.0, le=1.0, default=0.0)
    cvd_delta: float = 0.0
    bid_depth_usd: float = Field(ge=0.0, default=0.0)
    ask_depth_usd: float = Field(ge=0.0, default=0.0)
    ohlcv: list[OHLCVBar] = Field(default_factory=list)
    ohlcv_4h: list[OHLCVBar] = Field(default_factory=list)
    ohlcv_15m: list[OHLCVBar] = Field(default_factory=list)
    ohlcv_1d: list[OHLCVBar] = Field(default_factory=list)
    macro_context: dict[str, Any] = Field(default_factory=dict)
    timestamp_utc: datetime = Field(default_factory=utc_now)


class PluginSignal(BaseModel):
    model_config = ConfigDict(extra="forbid")

    module_id: str
    score: float = Field(ge=0.0, le=100.0, default=50.0)
    bias: Literal["BULLISH", "BEARISH", "NEUTRAL"] = "NEUTRAL"
    confidence: float = Field(ge=0.0, le=1.0, default=0.0)
    summary: str = ""
    metrics: dict[str, Any] = Field(default_factory=dict)
    veto_reason: str | None = None
    latency_ms: float = 0.0
    ok: bool = True
    error: str | None = None


class RiskVerdict(BaseModel):
    model_config = ConfigDict(extra="forbid")

    approved: bool
    vetoes: list[str] = Field(default_factory=list)
    position_size_usd: float = Field(ge=0.0, default=0.0)
    position_qty: float = Field(ge=0.0, default=0.0)
    risk_amount_usd: float = Field(ge=0.0, default=0.0)
    risk_pct: float = Field(ge=0.0, default=0.0)
    portfolio_heat_pct: float = Field(ge=0.0, default=0.0)
    kill_switch_state: Literal["ACTIVE", "SOFT", "HARD"] = "ACTIVE"


class FactSheet(BaseModel):
    model_config = ConfigDict(extra="forbid")

    symbol: str
    timestamp_utc: datetime = Field(default_factory=utc_now)
    regime: str = "RANGE"
    price: float = Field(gt=0)
    spread_pct: float = Field(ge=0)
    funding_rate: float = 0.0
    oi_delta_pct: float = 0.0
    retail_long_ratio: float = 0.5
    bybit_mark_price: float = 0.0
    exchange_basis_pct: float = 0.0
    btc_macro_bias: Literal["BULLISH", "BEARISH", "NEUTRAL"] = "NEUTRAL"
    orderbook_imbalance: float = 0.0
    cvd_delta: float = 0.0
    rr_ratio: float = 0.0
    support_levels: list[float] = Field(default_factory=list)
    resistance_levels: list[float] = Field(default_factory=list)
    plugin_signals: list[PluginSignal] = Field(default_factory=list)
    sanitized_news: list[str] = Field(default_factory=list)
    similar_case_hit_rate: float | None = None
    similar_case_count: int = 0
    macro_event_active: bool = False
    macro_event_name: str | None = None
    mtf_alignment: str = "NEUTRAL"
    confluence_score: float = 0.0
    aligned_plugins: int = 0
    total_plugins: int = 0
    confluence_passed: bool = False
    confluence_reasons: list[str] = Field(default_factory=list)
    recommended_side: Literal["LONG", "SHORT", "NONE"] = "NONE"
    setup_grade: Literal["S+ ULTRA", "S-TIER", "A+", "WATCHLIST", "NO_TRADE"] = "NO_TRADE"
    trigger_price: float | None = None
    trigger_distance_pct: float | None = None
    trigger_plan: str = ""
    pair_edge_tier: Literal["TIER_1", "CAUTION"] = "TIER_1"
    checklist_6pt: list[dict[str, Any]] = Field(default_factory=list)
    checklist_8pt: list[dict[str, Any]] = Field(default_factory=list)
    atr_14: float = 0.0
    brier_score: float | None = None
    volume_profile: dict[str, float] = Field(default_factory=dict)
    fvg_zones: list[dict[str, Any]] = Field(default_factory=list)
    btc_correlation: float | None = None
    macro_context: dict[str, Any] = Field(default_factory=dict)


class CouncilSide(BaseModel):
    model_config = ConfigDict(extra="forbid")

    stance: Literal["BULL", "BEAR"]
    arguments: list[str] = Field(min_length=3, max_length=3)
    change_of_mind_condition: str = Field(min_length=5)

    @field_validator("arguments")
    @classmethod
    def check_non_empty_args(cls, v: list[str]) -> list[str]:
        if any(not item.strip() for item in v):
            raise ValueError("All 3 arguments must be non-empty")
        return v


class TradeDossier(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dossier_id: str = Field(default_factory=lambda: str(uuid4()))
    symbol: str
    timestamp_utc: datetime = Field(default_factory=utc_now)
    verdict: Literal[
        "A+ BUY ZONE", "A+ SHORT ZONE", "WAIT — NO CLEAR EDGE", "TRAP — AVOID"
    ] = "WAIT — NO CLEAR EDGE"
    side: Literal["LONG", "SHORT", "NONE"] = "NONE"
    setup_grade: Literal["S+ ULTRA", "S-TIER", "A+", "WATCHLIST", "NO_TRADE"] = "NO_TRADE"
    trigger_price: float | None = None
    trigger_distance_pct: float | None = None
    trigger_plan: str = ""
    pair_edge_tier: Literal["TIER_1", "CAUTION"] = "TIER_1"
    checklist_6pt: list[dict[str, Any]] = Field(default_factory=list)
    checklist_8pt: list[dict[str, Any]] = Field(default_factory=list)
    empirical_edge: dict[str, Any] = Field(default_factory=dict)
    confidence: int = Field(ge=0, le=100, default=0)
    calibrated_confidence: float | None = None
    confluence_score: float = Field(ge=0.0, le=100.0, default=0.0)
    mtf_alignment: str = "NEUTRAL"
    entry_price: float = Field(ge=0.0, default=0.0)
    stop_loss: float = Field(ge=0.0, default=0.0)
    take_profit_1: float = Field(ge=0.0, default=0.0)
    take_profit_2: float | None = None
    rr_ratio: float = Field(ge=0.0, default=0.0)
    why_it_works: list[str] = Field(default_factory=list)
    key_risks: list[str] = Field(default_factory=list)
    summary: str = "WAIT — NO CLEAR EDGE"
    score_bars: dict[str, float] = Field(default_factory=dict)
    bull_case: CouncilSide | None = None
    bear_case: CouncilSide | None = None
    risk_verdict: RiskVerdict | None = None
    ai_status: str = "UNCONFIGURED_SAFE_HOLD"
    volume_profile: dict[str, float] = Field(default_factory=dict)
    fvg_zones: list[dict[str, Any]] = Field(default_factory=list)
    btc_correlation: float | None = None
    macro_context: dict[str, Any] = Field(default_factory=dict)


class AgentHeartbeat(BaseModel):
    model_config = ConfigDict(extra="forbid")

    agent_id: str
    name: str
    role: str = ""
    status: Literal["OK", "WARN", "VETO", "ERROR", "IDLE"] = "OK"
    headline: str = ""
    latency_ms: float = Field(ge=0.0, default=0.0)
    last_run_utc: datetime = Field(default_factory=utc_now)
    metrics: dict[str, Any] = Field(default_factory=dict)


class ProDecisionBrief(BaseModel):
    model_config = ConfigDict(extra="forbid")

    brief_id: str = Field(default_factory=lambda: str(uuid4()))
    timestamp_utc: datetime = Field(default_factory=utc_now)
    timestamp_bst: str = ""
    execution_mode: Literal["PAPER", "BINANCE_TESTNET", "LIVE_SPOT"] = "PAPER"
    action: Literal["EXECUTE NOW", "ARM TRIGGER", "STAND DOWN"] = "STAND DOWN"
    top_pick_symbol: str = "BTC/USDT"
    side: Literal["LONG", "SHORT", "NONE"] = "NONE"
    spot_live_actionable: bool = False
    short_spot_warning: str | None = None
    setup_grade: Literal["S+ ULTRA", "S-TIER", "A+", "WATCHLIST", "NO_TRADE"] = "NO_TRADE"
    confluence_score: float = Field(ge=0.0, le=100.0, default=0.0)
    recommended_risk_pct: float = Field(ge=0.0, le=0.02, default=0.005)
    entry_price: float = Field(ge=0.0, default=0.0)
    trigger_price: float | None = None
    stop_loss: float = Field(ge=0.0, default=0.0)
    take_profit_1: float = Field(ge=0.0, default=0.0)
    take_profit_2: float | None = None
    early_invalidation: str = ""
    four_line_brief: list[str] = Field(default_factory=list)
    hard_vetoes: list[str] = Field(default_factory=list)
    soft_downgrades: list[str] = Field(default_factory=list)
    macro_summary: dict[str, Any] = Field(default_factory=dict)
    session_summary: dict[str, Any] = Field(default_factory=dict)
    discipline_summary: dict[str, Any] = Field(default_factory=dict)
    active_trade_advisories: list[dict[str, Any]] = Field(default_factory=list)
    agent_heartbeats: list[AgentHeartbeat] = Field(default_factory=list)
    dossier_id: str | None = None
