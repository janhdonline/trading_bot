from __future__ import annotations

from typing import Any

from core.risk_engine import RiskEngine
from core.schemas import MarketSnapshot, OHLCVBar
from plugins.market_structure.adapter import MarketStructurePlugin
from plugins.quantstats_report.adapter import compute_performance_report
from plugins.ta_indicators.adapter import TAIndicatorsPlugin


async def run_backtest(
    symbol: str,
    bars: list[OHLCVBar],
    equity_usd: float = 10000.0,
    lookahead_bars: int = 6,
) -> dict[str, Any]:
    """Deterministic walk-forward replay through TA, MarketStructure, and RiskEngine."""
    if len(bars) < 40:
        return {
            "symbol": symbol,
            "trades_simulated": 0,
            "metrics": compute_performance_report([]),
            "trades": [],
        }

    ta_plugin = TAIndicatorsPlugin()
    ms_plugin = MarketStructurePlugin()
    risk_engine = RiskEngine()

    returns_pct: list[float] = []
    trades: list[dict[str, Any]] = []
    i = 30
    while i < len(bars) - lookahead_bars:
        window = bars[: i + 1]
        cur = window[-1]
        snap = MarketSnapshot(
            symbol=symbol,
            price=cur.close,
            bid=cur.close * 0.9999,
            ask=cur.close * 1.0001,
            spread_pct=0.0002,
            funding_rate=0.0001,
            ohlcv=window,
        )
        ta_sig = await ta_plugin.analyze(snap)
        ms_sig = await ms_plugin.analyze(snap)
        if ta_sig.bias == "BULLISH" and ms_sig.metrics.get("rr_ratio", 0.0) >= 2.0:
            sl = float(ms_sig.metrics.get("stop_loss", cur.close * 0.98))
            tp = float(ms_sig.metrics.get("resistance", cur.close * 1.04))
            verdict = risk_engine.evaluate(
                equity_usd=equity_usd,
                entry_price=cur.close,
                stop_loss=sl,
                take_profit=tp,
                spread_pct=snap.spread_pct,
                funding_rate=snap.funding_rate,
                macro_event_override=False,
            )
            if verdict.approved:
                exit_bar = bars[i + lookahead_bars]
                pnl_pct = round(((exit_bar.close - cur.close) / cur.close) * 100.0, 2)
                returns_pct.append(pnl_pct)
                trades.append(
                    {
                        "entry_ts": cur.timestamp,
                        "entry_price": round(cur.close, 2),
                        "exit_price": round(exit_bar.close, 2),
                        "pnl_pct": pnl_pct,
                    }
                )
                i += lookahead_bars
                continue
        i += 1

    return {
        "symbol": symbol,
        "trades_simulated": len(trades),
        "metrics": compute_performance_report(returns_pct),
        "trades": trades[-20:],
    }
