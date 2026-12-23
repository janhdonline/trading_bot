from __future__ import annotations

from dataclasses import dataclass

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


class ConfluenceGate:
    """High-selectivity quantitative gate that abstains (WAIT) unless uncorrelated layers align."""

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
            )

        weighted_sum = 0.0
        total_w = 0.0
        vetoes: list[str] = []
        mtf_alignment = "NEUTRAL"
        regime_quality = "TRANSITION"

        for sig in ok_signals:
            w = self.weights.get(sig.module_id, 0.15)
            weighted_sum += sig.score * w
            total_w += w
            if sig.veto_reason:
                vetoes.append(f"{sig.module_id}:{sig.veto_reason}")
            if sig.module_id == "ta_indicators":
                mtf_alignment = str(sig.metrics.get("mtf_alignment", "NEUTRAL"))
            if sig.module_id == "ml_regime_calibrator":
                regime_quality = str(sig.metrics.get("regime_quality", "TRANSITION"))

        score = round(weighted_sum / total_w, 2) if total_w > 0 else 0.0
        aligned = sum(1 for s in ok_signals if s.bias == "BULLISH" and s.score >= 60.0)

        reasons: list[str] = []
        if vetoes:
            reasons.append(f"Plugin veto active: {', '.join(vetoes)}")
        if mtf_alignment in ("COUNTER_TREND", "ALIGNED_BEAR"):
            reasons.append(f"MTF misaligned ({mtf_alignment})")
        if regime_quality == "CHOP_NOISE":
            reasons.append("Regime calibrator flagged CHOP_NOISE")
        if aligned < self.min_aligned_plugins:
            reasons.append(
                f"Only {aligned}/{len(ok_signals)} plugins aligned "
                f"(need >= {self.min_aligned_plugins})"
            )
        if score < self.min_score:
            reasons.append(f"Confluence score {score:.1f} < threshold {self.min_score:.1f}")
        if similar_case_count >= 5 and similar_case_hit_rate is not None:
            if similar_case_hit_rate < 45.0:
                reasons.append(
                    f"Negative historical regime hit-rate ({similar_case_hit_rate:.1f}% "
                    f"across {similar_case_count} cases)"
                )

        passed = len(reasons) == 0
        if passed:
            reasons.append(
                f"A+ Confluence passed ({score:.1f}/100, {aligned}/{len(ok_signals)} aligned)"
            )

        return ConfluenceResult(
            score=score,
            aligned_plugins=aligned,
            total_plugins=len(ok_signals),
            mtf_alignment=mtf_alignment,
            passed=passed,
            reasons=reasons,
        )
