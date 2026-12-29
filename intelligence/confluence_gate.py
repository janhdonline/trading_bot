from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from core.schemas import PluginSignal

DEFAULT_WEIGHTS: dict[str, float] = {
    "ta_indicators": 0.20,
    "market_structure": 0.22,
    "orderflow_radar": 0.20,
    "derivatives_radar": 0.15,
    "macro_regime": 0.13,
    "ml_regime_calibrator": 0.10,
}


TIER_1_EDGE_PAIRS = {"BTC/USDT", "ETH/USDT", "SOL/USDT", "BNB/USDT"}
_EMPIRICAL_EDGE_PATH = Path(__file__).resolve().parents[1] / "config" / "empirical_edge_v8.json"
_EMPIRICAL_CACHE: dict[str, Any] = {"mtime": -1.0, "pairs": {}}


def load_empirical_edge_map(path: str | Path | None = None) -> dict[str, dict[str, Any]]:
    """Load audited 10-pair Walk-Forward OOS empirical edge stats from JSON."""
    target = Path(path) if path is not None else _EMPIRICAL_EDGE_PATH
    if not target.exists():
        return {}
    try:
        mtime = target.stat().st_mtime
        if path is None and _EMPIRICAL_CACHE["mtime"] == mtime and _EMPIRICAL_CACHE["pairs"]:
            return dict(_EMPIRICAL_CACHE["pairs"])
        raw = json.loads(target.read_text(encoding="utf-8"))
        pairs = raw.get("pairs", raw) if isinstance(raw, dict) else {}
        clean = {str(k): dict(v) for k, v in pairs.items() if isinstance(v, dict)}
        if path is None:
            _EMPIRICAL_CACHE["mtime"] = mtime
            _EMPIRICAL_CACHE["pairs"] = clean
        return clean
    except Exception:
        return {}


def get_pair_edge_tier(symbol: str) -> Literal["TIER_1", "CAUTION"]:
    """Return unified TIER_1 vs CAUTION edge classification across all 10 supported pairs."""
    if not symbol:
        return "TIER_1"
    emp = load_empirical_edge_map()
    if symbol in emp:
        tier = str(emp[symbol].get("tier", "TIER_1")).upper()
        return "CAUTION" if tier == "CAUTION" else "TIER_1"
    return "TIER_1" if symbol in TIER_1_EDGE_PAIRS else "CAUTION"


@dataclass(frozen=True)
class ConfluenceResult:
    score: float
    aligned_plugins: int
    total_plugins: int
    mtf_alignment: str
    passed: bool
    reasons: list[str]
    side: Literal["LONG", "SHORT", "NONE"] = "NONE"
    setup_grade: Literal["S+ ULTRA", "S-TIER", "A+", "WATCHLIST", "NO_TRADE"] = "NO_TRADE"
    trigger_price: float | None = None
    trigger_distance_pct: float | None = None
    trigger_plan: str = ""
    pair_edge_tier: Literal["TIER_1", "CAUTION"] = "TIER_1"
    checklist_6pt: list[dict[str, Any]] = field(default_factory=list)
    checklist_8pt: list[dict[str, Any]] = field(default_factory=list)


class ConfluenceGate:
    """v8.0 Apex S+ Precision Gate: BTC Leader + 4-TF Stack + Basis Guard + 8-Pt Shield."""

    def __init__(
        self,
        min_score: float = 85.0,
        min_aligned_plugins: int = 4,
        weights: dict[str, float] | None = None,
    ) -> None:
        self.min_score = min_score
        self.min_aligned_plugins = min_aligned_plugins
        self.weights = weights or DEFAULT_WEIGHTS

    def evaluate(
        self,
        signals: list[PluginSignal],
        similar_case_hit_rate: float | None = None,
        similar_case_count: int = 0,
        symbol: str = "",
        btc_macro_bias: str = "NEUTRAL",
        exchange_basis_pct: float = 0.0,
    ) -> ConfluenceResult:
        pair_edge_tier: Literal["TIER_1", "CAUTION"] = get_pair_edge_tier(symbol)
        ok_signals = [s for s in signals if s.ok]
        if not ok_signals:
            return ConfluenceResult(
                score=0.0,
                aligned_plugins=0,
                total_plugins=len(signals),
                mtf_alignment="NEUTRAL",
                passed=False,
                reasons=["No healthy plugin signals available"],
                side="NONE",
                setup_grade="NO_TRADE",
                pair_edge_tier=pair_edge_tier,
                trigger_plan="Wait — live plugin telemetry unavailable.",
            )

        by_id = {s.module_id: s for s in ok_signals}
        long_weighted = 0.0
        short_weighted = 0.0
        total_w = 0.0
        long_vetoes: list[str] = []
        short_vetoes: list[str] = []
        mtf_alignment = "NEUTRAL"
        regime_quality = "TRANSITION"

        for sig in ok_signals:
            w = self.weights.get(sig.module_id, 0.15)
            long_weighted += sig.score * w
            if sig.bias == "BEARISH":
                short_contrib = max(sig.score, 100.0 - sig.score)
            elif sig.bias == "BULLISH":
                short_contrib = 100.0 - sig.score
            else:
                short_contrib = sig.score
            short_weighted += short_contrib * w
            total_w += w

            if sig.veto_reason:
                if sig.veto_reason != "VETO_CROWDED_SHORT_FUNDING":
                    long_vetoes.append(f"{sig.module_id}:{sig.veto_reason}")
                if sig.veto_reason != "VETO_CROWDED_FUNDING":
                    short_vetoes.append(f"{sig.module_id}:{sig.veto_reason}")
            if sig.module_id == "ta_indicators":
                mtf_alignment = str(sig.metrics.get("mtf_alignment", "NEUTRAL"))
            if sig.module_id == "ml_regime_calibrator":
                regime_quality = str(sig.metrics.get("regime_quality", "TRANSITION"))

        ta_m = by_id["ta_indicators"].metrics if "ta_indicators" in by_id else {}
        sniper_long = bool(ta_m.get("sniper_long_ready", False))
        sniper_short = bool(ta_m.get("sniper_short_ready", False))
        s_plus_long = bool(ta_m.get("s_plus_long_ready", False))
        s_plus_short = bool(ta_m.get("s_plus_short_ready", False))
        htf_stack_bull = bool(ta_m.get("htf_stack_bull", False))
        htf_stack_bear = bool(ta_m.get("htf_stack_bear", False))
        ema200_slope = float(ta_m.get("ema200_slope_24h", 0.0))
        vol_ratio = float(ta_m.get("vol_ratio_20", 1.0))
        adx_val = float(ta_m.get("adx", 20.0))
        fomo_chasing = bool(ta_m.get("fomo_chasing", False))
        macro_bias = str(ta_m.get("macro_ema200_bias", "NEUTRAL"))
        trigger_px = float(ta_m["trigger_price"]) if ta_m.get("trigger_price") else None
        trigger_dist_pct = (
            float(ta_m["trigger_distance_pct"])
            if ta_m.get("trigger_distance_pct") is not None
            else None
        )

        long_score = round(long_weighted / total_w, 2) if total_w > 0 else 0.0
        short_score = round(short_weighted / total_w, 2) if total_w > 0 else 0.0
        if s_plus_long:
            long_score = min(99.0, round(long_score + 8.0, 2))
        elif sniper_long:
            long_score = min(98.0, round(long_score + 6.0, 2))
        if s_plus_short:
            short_score = min(99.0, round(short_score + 8.0, 2))
        elif sniper_short:
            short_score = min(98.0, round(short_score + 6.0, 2))

        long_aligned = sum(1 for s in ok_signals if s.bias == "BULLISH" and s.score >= 60.0)
        short_aligned = sum(
            1 for s in ok_signals if s.bias == "BEARISH" and (s.score <= 48.0 or s.score >= 60.0)
        )

        is_alt = bool(symbol) and symbol != "BTC/USDT"
        basis_dislocated = abs(exchange_basis_pct) > 0.0035

        def _check_side(
            side_name: str,
            side_score: float,
            side_aligned: int,
            side_vetoes: list[str],
            disallowed_mtf: tuple[str, ...],
        ) -> list[str]:
            errs: list[str] = []
            if side_vetoes:
                errs.append(f"Plugin veto active: {', '.join(side_vetoes)}")
            if basis_dislocated:
                errs.append(
                    f"Cross-exchange Binance/Bybit basis dislocated ({exchange_basis_pct:+.2%})"
                )
            if is_alt and side_name == "LONG" and btc_macro_bias == "BEARISH":
                errs.append("BTC Macro Leader is BEARISH (avoid counter-BTC altcoin LONG)")
            if is_alt and side_name == "SHORT" and btc_macro_bias == "BULLISH":
                errs.append("BTC Macro Leader is BULLISH (avoid counter-BTC altcoin SHORT)")
            if mtf_alignment in disallowed_mtf:
                errs.append(f"MTF misaligned for {side_name} ({mtf_alignment})")
            if regime_quality == "CHOP_NOISE":
                errs.append("Regime calibrator flagged CHOP_NOISE")
            if side_aligned < self.min_aligned_plugins:
                errs.append(
                    f"Only {side_aligned}/{len(ok_signals)} plugins aligned for {side_name} "
                    f"(need >= {self.min_aligned_plugins})"
                )
            if side_score < self.min_score:
                errs.append(
                    f"Confluence score {side_score:.1f} < threshold {self.min_score:.1f}"
                )
            if similar_case_count >= 5 and similar_case_hit_rate is not None:
                if similar_case_hit_rate < 45.0:
                    errs.append(
                        f"Negative historical regime hit-rate ({similar_case_hit_rate:.1f}% "
                        f"across {similar_case_count} cases)"
                    )
            return errs

        long_reasons = _check_side(
            "LONG", long_score, long_aligned, long_vetoes, ("COUNTER_TREND", "ALIGNED_BEAR")
        )
        short_reasons = _check_side(
            "SHORT", short_score, short_aligned, short_vetoes, ("COUNTER_TREND", "ALIGNED_BULL")
        )

        long_passed = len(long_reasons) == 0
        short_passed = len(short_reasons) == 0

        if long_passed and (not short_passed or long_score >= short_score):
            cand_side: Literal["LONG", "SHORT"] = "LONG"
            chosen_score = long_score
            chosen_aligned = long_aligned
            chosen_passed = True
            chosen_reasons = [
                f"A+ LONG Confluence passed ({long_score:.1f}/100, "
                f"{long_aligned}/{len(ok_signals)} aligned)"
            ]
        elif short_passed:
            cand_side = "SHORT"
            chosen_score = short_score
            chosen_aligned = short_aligned
            chosen_passed = True
            chosen_reasons = [
                f"A+ SHORT Confluence passed ({short_score:.1f}/100, "
                f"{short_aligned}/{len(ok_signals)} aligned)"
            ]
        else:
            prefer_short = mtf_alignment == "ALIGNED_BEAR" or short_aligned > long_aligned
            cand_side = "SHORT" if prefer_short else "LONG"
            chosen_score = short_score if prefer_short else long_score
            chosen_aligned = short_aligned if prefer_short else long_aligned
            chosen_passed = False
            chosen_reasons = short_reasons if prefer_short else long_reasons

        # Build 6-Point (backward-compatible) and 8-Point Institutional Confirmation Matrix
        of_sig = by_id.get("orderflow_radar")
        dv_sig = by_id.get("derivatives_radar")
        ms_sig = by_id.get("market_structure")
        mc_sig = by_id.get("macro_regime")

        btc_ok = (not is_alt) or (
            (cand_side == "LONG" and btc_macro_bias != "BEARISH")
            or (cand_side == "SHORT" and btc_macro_bias != "BULLISH")
        )
        macro_ok = (cand_side == "LONG" and macro_bias == "BULLISH") or (
            cand_side == "SHORT" and macro_bias == "BEARISH"
        )
        htf_stack_ok = (cand_side == "LONG" and htf_stack_bull) or (
            cand_side == "SHORT" and htf_stack_bear
        )
        vol_adx_ok = vol_ratio >= 1.10 and adx_val >= 15.0
        value_ok = (not fomo_chasing) and (
            (cand_side == "LONG" and sniper_long)
            or (cand_side == "SHORT" and sniper_short)
            or not fomo_chasing
        )
        of_ok = of_sig is not None and (
            (cand_side == "LONG" and of_sig.bias == "BULLISH")
            or (cand_side == "SHORT" and of_sig.bias == "BEARISH")
        )
        dv_m = dv_sig.metrics if dv_sig else {}
        retail_ok = not (
            (cand_side == "LONG" and bool(dv_m.get("crowded_retail_long", False)))
            or (cand_side == "SHORT" and bool(dv_m.get("crowded_retail_short", False)))
        )
        smart_ok = (not basis_dislocated) and (
            (retail_ok and (dv_sig is None or dv_sig.veto_reason is None))
            or (
                cand_side == "SHORT"
                and dv_sig is not None
                and dv_sig.veto_reason == "VETO_CROWDED_FUNDING"
            )
        )
        rr_val = float(ms_sig.metrics.get("rr_ratio", 0.0)) if ms_sig else 0.0
        macro_clear = mc_sig is None or mc_sig.veto_reason != "VETO_MACRO_WINDOW"
        risk_ok = rr_val >= 2.0 and macro_clear

        checklist_6pt = [
            {
                "label": "BTC Macro Leader",
                "ok": btc_ok,
                "detail": "BTC itself" if not is_alt else f"BTC is {btc_macro_bias}",
            },
            {
                "label": "EMA200 Macro Trend",
                "ok": macro_ok,
                "detail": f"EMA200={macro_bias} ({mtf_alignment})",
            },
            {
                "label": "Sniper Value Zone",
                "ok": value_ok and (sniper_long or sniper_short or not fomo_chasing),
                "detail": (
                    "SNIPER SWEEP READY"
                    if (sniper_long or sniper_short)
                    else ("FOMO CHASE (>2 ATR)" if fomo_chasing else "In Value Zone")
                ),
            },
            {
                "label": "L2 Orderflow & CVD",
                "ok": of_ok,
                "detail": of_sig.summary if of_sig else "Unavailable",
            },
            {
                "label": "Smart Money OI/Ratio",
                "ok": smart_ok,
                "detail": dv_sig.summary if dv_sig else "Unavailable",
            },
            {
                "label": "R:R >= 2.0 & Macro",
                "ok": risk_ok,
                "detail": f"R:R 1:{rr_val:.2f} | {'Clean' if macro_clear else 'FOMC/CPI VETO'}",
            },
        ]

        basis_str = f"Basis {exchange_basis_pct:+.2%}"
        checklist_8pt = [
            checklist_6pt[0],
            checklist_6pt[1],
            {
                "label": "4H HTF Stack & Slope",
                "ok": htf_stack_ok,
                "detail": (
                    f"Slope {ema200_slope:+.2%} | "
                    f"{'Aligned' if htf_stack_ok else 'Flat/Opposing'}"
                ),
            },
            checklist_6pt[2],
            {
                "label": "Volume Surge & ADX",
                "ok": vol_adx_ok,
                "detail": f"Vol {vol_ratio:.2f}x MA20 | ADX {adx_val:.1f}",
            },
            checklist_6pt[3],
            {
                "label": "Smart Money & Basis",
                "ok": smart_ok,
                "detail": f"{dv_sig.summary if dv_sig else 'N/A'} | {basis_str}",
            },
            checklist_6pt[5],
        ]

        s_plus_side = (cand_side == "LONG" and s_plus_long) or (
            cand_side == "SHORT" and s_plus_short
        )
        sniper_side = (cand_side == "LONG" and sniper_long) or (
            cand_side == "SHORT" and sniper_short
        )
        all_8_ok = all(bool(item["ok"]) for item in checklist_8pt)

        if chosen_passed:
            if all_8_ok and s_plus_side and chosen_score >= 88.0 and pair_edge_tier == "TIER_1":
                setup_grade: Literal["S+ ULTRA", "S-TIER", "A+", "WATCHLIST", "NO_TRADE"] = (
                    "S+ ULTRA"
                )
            elif chosen_score >= 90.0 or sniper_side:
                setup_grade = "S-TIER"
            else:
                setup_grade = "A+"
            trigger_plan = (
                f"GO {cand_side} ({setup_grade}): All gates aligned. "
                "Risk 0.5%–0.75%, book 50% at TP1 (1.0R) -> move SL to Breakeven."
            )
        else:
            setup_grade = "WATCHLIST" if chosen_score >= 70.0 else "NO_TRADE"
            if trigger_px:
                action_word = (
                    "bullish reclaim above" if cand_side == "LONG" else "bearish break below"
                )
                dist_txt = (
                    f" ({trigger_dist_pct:+.2f}% away)" if trigger_dist_pct is not None else ""
                )
                trigger_plan = (
                    f"WAIT — Do NOT force entry. Set alert for {action_word} "
                    f"${trigger_px:,.4f}{dist_txt} with BTC {btc_macro_bias} alignment."
                )
            else:
                trigger_plan = f"WAIT — {chosen_reasons[0]}"

        return ConfluenceResult(
            score=chosen_score,
            aligned_plugins=chosen_aligned,
            total_plugins=len(ok_signals),
            mtf_alignment=mtf_alignment,
            passed=chosen_passed,
            reasons=chosen_reasons,
            side=cand_side if chosen_passed else "NONE",
            setup_grade=setup_grade,
            trigger_price=trigger_px,
            trigger_distance_pct=trigger_dist_pct,
            trigger_plan=trigger_plan,
            pair_edge_tier=pair_edge_tier,
            checklist_6pt=checklist_6pt,
            checklist_8pt=checklist_8pt,
        )
