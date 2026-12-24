from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from core.schemas import PluginSignal

DEFAULT_WEIGHTS: dict[str, float] = {
    "ta_indicators": 0.20,
    "market_structure": 0.22,
    "orderflow_radar": 0.20,
    "derivatives_radar": 0.15,
    "macro_regime": 0.13,
    "ml_regime_calibrator": 0.10,
}


@dataclass(frozen=True)
class ConfluenceResult:
    score: float
    aligned_plugins: int
    total_plugins: int
    mtf_alignment: str
    passed: bool
    reasons: list[str]
    side: Literal["LONG", "SHORT", "NONE"] = "NONE"


class ConfluenceGate:
    """Bidirectional high-selectivity gate: LONG in bull, SHORT in bear, WAIT in chop."""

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
    ) -> ConfluenceResult:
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
            )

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

        long_score = round(long_weighted / total_w, 2) if total_w > 0 else 0.0
        short_score = round(short_weighted / total_w, 2) if total_w > 0 else 0.0
        long_aligned = sum(1 for s in ok_signals if s.bias == "BULLISH" and s.score >= 60.0)
        short_aligned = sum(
            1 for s in ok_signals if s.bias == "BEARISH" and (s.score <= 40.0 or s.score >= 60.0)
        )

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
            return ConfluenceResult(
                score=long_score,
                aligned_plugins=long_aligned,
                total_plugins=len(ok_signals),
                mtf_alignment=mtf_alignment,
                passed=True,
                reasons=[
                    f"A+ LONG Confluence passed ({long_score:.1f}/100, "
                    f"{long_aligned}/{len(ok_signals)} aligned)"
                ],
                side="LONG",
            )

        if short_passed:
            return ConfluenceResult(
                score=short_score,
                aligned_plugins=short_aligned,
                total_plugins=len(ok_signals),
                mtf_alignment=mtf_alignment,
                passed=True,
                reasons=[
                    f"A+ SHORT Confluence passed ({short_score:.1f}/100, "
                    f"{short_aligned}/{len(ok_signals)} aligned)"
                ],
                side="SHORT",
            )

        # Neither passed: report the dominant candidate's diagnostics
        prefer_short = mtf_alignment == "ALIGNED_BEAR" or short_aligned > long_aligned
        if prefer_short:
            return ConfluenceResult(
                score=short_score,
                aligned_plugins=short_aligned,
                total_plugins=len(ok_signals),
                mtf_alignment=mtf_alignment,
                passed=False,
                reasons=short_reasons,
                side="NONE",
            )
        return ConfluenceResult(
            score=long_score,
            aligned_plugins=long_aligned,
            total_plugins=len(ok_signals),
            mtf_alignment=mtf_alignment,
            passed=False,
            reasons=long_reasons,
            side="NONE",
        )
