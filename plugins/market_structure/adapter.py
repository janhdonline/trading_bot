from __future__ import annotations

from core.indicators import compute_volume_profile, detect_fvg_zones
from core.interfaces import BasePlugin
from core.schemas import MarketSnapshot, PluginSignal


class MarketStructurePlugin(BasePlugin):
    module_id = "market_structure"

    async def analyze(self, snapshot: MarketSnapshot) -> PluginSignal:
        bars = snapshot.ohlcv
        if len(bars) < 20:
            return PluginSignal(
                module_id=self.module_id,
                score=50.0,
                bias="NEUTRAL",
                confidence=0.1,
                summary="Insufficient bars for market structure",
            )

        recent = bars[-20:]
        prior = recent[:-2]
        last_bar = recent[-1]
        swing_high = max(b.high for b in prior)
        swing_low = min(b.low for b in prior)
        price = snapshot.price

        pdh = round(float(snapshot.ohlcv_1d[-2].high), 4) if len(snapshot.ohlcv_1d) >= 2 else None
        pdl = round(float(snapshot.ohlcv_1d[-2].low), 4) if len(snapshot.ohlcv_1d) >= 2 else None
        sw_4h_high = (
            round(max(b.high for b in snapshot.ohlcv_4h[-18:]), 4)
            if len(snapshot.ohlcv_4h) >= 4
            else None
        )
        sw_4h_low = (
            round(min(b.low for b in snapshot.ohlcv_4h[-18:]), 4)
            if len(snapshot.ohlcv_4h) >= 4
            else None
        )

        vp = compute_volume_profile(bars)
        fvgs = detect_fvg_zones(bars)
        poc = float(vp.get("poc", 0.0))
        vah = float(vp.get("vah", 0.0))
        val = float(vp.get("val", 0.0))
        nearest_fvg = fvgs[0] if fvgs else None

        # Liquidity sweeps & BOS in both directions (including 1D PDH/PDL sweeps)
        pdl_sweep = bool(pdl is not None and last_bar.low < pdl and last_bar.close > pdl)
        pdh_sweep = bool(pdh is not None and last_bar.high > pdh and last_bar.close < pdh)
        liquidity_sweep_bull = (
            last_bar.low < swing_low and last_bar.close > swing_low
        ) or pdl_sweep
        liquidity_sweep_bear = (
            last_bar.high > swing_high and last_bar.close < swing_high
        ) or pdh_sweep
        bos_bullish = price > swing_high
        bos_bearish = price < swing_low

        stop_loss = min(swing_low, last_bar.low) * 0.998 if price > swing_low else price * 0.98
        short_stop_loss = (
            max(swing_high, last_bar.high) * 1.002 if price < swing_high else price * 1.02
        )

        bull_fvg = next(
            (
                z
                for z in fvgs
                if z["type"] == "BULL"
                and float(z["bottom"]) * 0.997 <= price <= float(z["top"]) * 1.008
            ),
            None,
        )
        bear_fvg = next(
            (
                z
                for z in fvgs
                if z["type"] == "BEAR"
                and float(z["bottom"]) * 0.992 <= price <= float(z["top"]) * 1.003
            ),
            None,
        )
        vp_bull_reclaim = bool(
            val > 0
            and poc > 0
            and (
                (last_bar.low <= val * 1.002 and price >= val)
                or (last_bar.low <= poc <= price and last_bar.close > last_bar.open)
            )
        )
        vp_bear_reject = bool(
            vah > 0
            and poc > 0
            and (
                (last_bar.high >= vah * 0.998 and price <= vah)
                or (last_bar.high >= poc >= price and last_bar.close < last_bar.open)
            )
        )

        if bull_fvg is not None and float(bull_fvg["bottom"]) < price:
            stop_loss = max(stop_loss, min(price * 0.995, float(bull_fvg["bottom"]) * 0.998))
        if bear_fvg is not None and float(bear_fvg["top"]) > price:
            short_stop_loss = min(
                short_stop_loss, max(price * 1.005, float(bear_fvg["top"]) * 1.002)
            )

        risk = max(price - stop_loss, price * 0.005)
        resistance = max(swing_high, price + risk * 2.5)
        reward = max(resistance - price, 0.0)
        rr_ratio = round(reward / risk, 2) if risk > 0 else 0.0

        short_risk = max(short_stop_loss - price, price * 0.005)
        short_target = min(swing_low, price - short_risk * 2.5)
        short_reward = max(price - short_target, 0.0)
        short_rr_ratio = round(short_reward / short_risk, 2) if short_risk > 0 else 0.0

        score = 55.0
        if bos_bullish:
            score += 18.0
        if liquidity_sweep_bull:
            score += 12.0
        if bull_fvg is not None or vp_bull_reclaim:
            score += 10.0
        if bos_bearish:
            score -= 22.0
        if liquidity_sweep_bear:
            score -= 15.0
        if bear_fvg is not None or vp_bear_reject:
            score -= 10.0

        best_rr = short_rr_ratio if (bos_bearish or liquidity_sweep_bear) else rr_ratio
        if bos_bearish or liquidity_sweep_bear:
            score -= 12.0 if short_rr_ratio >= 2.0 else -15.0
        else:
            score += 15.0 if rr_ratio >= 2.0 else -20.0

        score = max(0.0, min(100.0, round(score, 2)))
        veto = "VETO_LOW_RR" if best_rr < 2.0 else None
        poc_txt = f", POC={poc:.2f}" if poc > 0 else ""

        return PluginSignal(
            module_id=self.module_id,
            score=score,
            bias="BULLISH" if score >= 60 else ("BEARISH" if score <= 40 else "NEUTRAL"),
            confidence=(
                0.85
                if (
                    best_rr >= 2.0
                    and (
                        bos_bullish
                        or liquidity_sweep_bull
                        or bos_bearish
                        or liquidity_sweep_bear
                        or bull_fvg is not None
                        or bear_fvg is not None
                    )
                )
                else 0.45
            ),
            summary=(
                f"S={swing_low:.2f}, R={resistance:.2f}{poc_txt}, R:R={best_rr:.2f}, "
                f"BOS_Bull={bos_bullish}, BOS_Bear={bos_bearish}"
            ),
            veto_reason=veto,
            metrics={
                "support": round(swing_low, 4),
                "resistance": round(resistance, 4),
                "stop_loss": round(stop_loss, 4),
                "short_stop_loss": round(short_stop_loss, 4),
                "short_target": round(short_target, 4),
                "rr_ratio": best_rr,
                "long_rr_ratio": rr_ratio,
                "short_rr_ratio": short_rr_ratio,
                "bos_bullish": bos_bullish,
                "bos_bearish": bos_bearish,
                "liquidity_sweep_bull": liquidity_sweep_bull,
                "liquidity_sweep_bear": liquidity_sweep_bear,
                "poc": round(poc, 4),
                "vah": round(vah, 4),
                "val": round(val, 4),
                "pdh": pdh,
                "pdl": pdl,
                "swing_4h_high": sw_4h_high,
                "swing_4h_low": sw_4h_low,
                "nearest_fvg": nearest_fvg,
                "fvg_zones": fvgs,
            },
        )
