from __future__ import annotations

import hashlib
import hmac
import os
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal
from typing import Any
from urllib.parse import urlencode


def to_binance_symbol(symbol: str) -> str:
    return symbol.replace("/", "").replace("-", "").upper()


def base_asset_of(symbol: str) -> str:
    if "/" in symbol:
        return symbol.split("/", 1)[0].upper()
    s = symbol.upper()
    return s[:-4] if s.endswith("USDT") else s


def make_client_order_id(dossier_id: str, ts_sec: float | None = None) -> str:
    clean = re.sub(r"[^a-zA-Z0-9]", "", str(dossier_id or "ord"))[:12] or "ord"
    sec = int(ts_sec if ts_sec is not None else time.time())
    return f"aql_{clean}_{sec}"


def sign_binance_params(params: dict[str, Any], api_secret: str) -> str:
    qs = urlencode(params)
    sig = hmac.new(
        api_secret.encode("utf-8"),
        qs.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return f"{qs}&signature={sig}"


@dataclass(frozen=True)
class SymbolFilterSpec:
    symbol: str
    base_asset: str = "BTC"
    quote_asset: str = "USDT"
    tick_size: Decimal = Decimal("0.01")
    step_size: Decimal = Decimal("0.0001")
    min_qty: Decimal = Decimal("0.0001")
    min_notional: float = 10.0
    ask_mult_up: float = 1.20
    ask_mult_down: float = 0.80
    bid_mult_up: float = 1.20
    bid_mult_down: float = 0.80

    def floor_qty(self, qty: float) -> Decimal:
        d = Decimal(str(max(0.0, float(qty))))
        if self.step_size <= 0:
            return d
        steps = (d / self.step_size).to_integral_value(rounding=ROUND_DOWN)
        return (steps * self.step_size).normalize() if steps > 0 else Decimal("0")

    def fmt_qty(self, qty: float | Decimal) -> str:
        val = qty if isinstance(qty, Decimal) else self.floor_qty(float(qty))
        q = val.quantize(self.step_size, rounding=ROUND_DOWN)
        return format(q, "f")

    def round_price(self, price: float) -> Decimal:
        d = Decimal(str(max(0.0, float(price))))
        if self.tick_size <= 0:
            return d
        return d.quantize(self.tick_size, rounding=ROUND_HALF_UP)

    def clamp_sell_price(self, price: float, ref_price: float) -> Decimal:
        lo = ref_price * self.bid_mult_down * 1.002 if ref_price > 0 else price
        hi = ref_price * self.ask_mult_up * 0.998 if ref_price > 0 else price
        clamped = max(lo, min(hi, price)) if hi > lo > 0 else price
        return self.round_price(clamped)

    def fmt_price(self, price: float | Decimal, ref_price: float = 0.0) -> str:
        val = (
            price
            if isinstance(price, Decimal)
            else (
                self.clamp_sell_price(float(price), ref_price)
                if ref_price > 0
                else self.round_price(float(price))
            )
        )
        q = val.quantize(self.tick_size, rounding=ROUND_HALF_UP)
        return format(q, "f")


def parse_symbol_filters(sym_doc: dict[str, Any]) -> SymbolFilterSpec:
    tick = Decimal("0.01")
    step = Decimal("0.0001")
    min_qty = Decimal("0.0001")
    min_notional = 10.0
    ask_up, ask_dn, bid_up, bid_dn = 1.2, 0.8, 1.2, 0.8

    for f in sym_doc.get("filters") or []:
        ft = f.get("filterType")
        if ft == "PRICE_FILTER" and f.get("tickSize"):
            tick = Decimal(str(f["tickSize"])).normalize()
        elif ft == "LOT_SIZE":
            if f.get("stepSize"):
                step = Decimal(str(f["stepSize"])).normalize()
            if f.get("minQty"):
                min_qty = Decimal(str(f["minQty"])).normalize()
        elif ft in ("NOTIONAL", "MIN_NOTIONAL"):
            raw_n = f.get("minNotional") or f.get("notional")
            if raw_n is not None:
                min_notional = float(raw_n)
        elif ft == "PERCENT_PRICE_BY_SIDE":
            ask_up = float(f.get("askMultiplierUp") or 1.2)
            ask_dn = float(f.get("askMultiplierDown") or 0.8)
            bid_up = float(f.get("bidMultiplierUp") or 1.2)
            bid_dn = float(f.get("bidMultiplierDown") or 0.8)

    return SymbolFilterSpec(
        symbol=str(sym_doc.get("symbol") or ""),
        base_asset=str(sym_doc.get("baseAsset") or "BTC"),
        quote_asset=str(sym_doc.get("quoteAsset") or "USDT"),
        tick_size=tick if tick > 0 else Decimal("0.01"),
        step_size=step if step > 0 else Decimal("0.0001"),
        min_qty=min_qty,
        min_notional=min_notional,
        ask_mult_up=ask_up,
        ask_mult_down=ask_dn,
        bid_mult_up=bid_up,
        bid_mult_down=bid_dn,
    )


def compute_fee_netted_qty(
    spec: SymbolFilterSpec,
    executed_qty: float,
    fills: list[dict[str, Any]] | None = None,
    free_balance: float | None = None,
) -> Decimal:
    """Compute exact OCO-sellable qty after subtracting base-asset commission dust from fills[]."""
    base_comm = 0.0
    for f in fills or []:
        if not isinstance(f, dict):
            continue
        c_asset = str(f.get("commissionAsset") or "").upper()
        if c_asset == spec.base_asset.upper():
            try:
                base_comm += float(f.get("commission") or 0.0)
            except (TypeError, ValueError):
                pass
    net = max(0.0, float(executed_qty) - base_comm)
    if free_balance is not None and free_balance > 0:
        net = min(net, float(free_balance))
    return spec.floor_qty(net)


def check_pre_entry_sl_survival(
    spec: SymbolFilterSpec,
    quote_usdt: float,
    entry_price: float,
    stop_loss: float,
) -> tuple[bool, str]:
    """Verify post-fee qty at Stop-Loss price still satisfies minNotional * 1.05 before entry."""
    if entry_price <= 0 or stop_loss <= 0 or quote_usdt <= 0:
        return False, "Order too small for safe Stop-Loss"
    est_qty = float(quote_usdt) / float(entry_price)
    safe_qty = spec.floor_qty(est_qty * 0.999)
    if safe_qty < spec.min_qty:
        return False, "Order too small for safe Stop-Loss"
    sl_notional = float(safe_qty) * float(stop_loss)
    min_req = float(spec.min_notional) * 1.05
    if sl_notional < min_req:
        return False, (
            f"Order too small for safe Stop-Loss "
            f"(SL value ${sl_notional:.2f} < min ${min_req:.2f})"
        )
    return True, "OK"


class LivePinGuard:
    """Constant-time LIVE_TRADE_PIN verifier with 5-attempt / 15-minute lockout."""

    def __init__(
        self,
        expected_pin: str | None = None,
        max_attempts: int = 5,
        lockout_sec: float = 900.0,
        time_fn: Callable[[], float] = time.time,
    ) -> None:
        self._explicit_pin = expected_pin
        self.max_attempts = max_attempts
        self.lockout_sec = lockout_sec
        self._time_fn = time_fn
        self._failed_count = 0
        self._locked_until = 0.0

    def _resolve_expected(self) -> str:
        if self._explicit_pin is not None:
            return self._explicit_pin.strip()
        return os.environ.get("LIVE_TRADE_PIN", "").strip()

    def is_locked(self) -> tuple[bool, int]:
        now = self._time_fn()
        if now < self._locked_until:
            return True, max(1, int(self._locked_until - now))
        return False, 0

    def verify(self, candidate_pin: str) -> tuple[bool, str]:
        expected = self._resolve_expected()
        if not expected:
            return False, "PIN_NOT_CONFIGURED"

        now = self._time_fn()
        if now < self._locked_until:
            return False, "PIN_LOCKED_15M"

        if self._failed_count >= self.max_attempts and now >= self._locked_until:
            self._failed_count = 0

        cand = str(candidate_pin or "").strip()
        matched = bool(
            cand and hmac.compare_digest(cand.encode("utf-8"), expected.encode("utf-8"))
        )
        if matched:
            self._failed_count = 0
            self._locked_until = 0.0
            return True, "OK"

        self._failed_count += 1
        if self._failed_count >= self.max_attempts:
            self._locked_until = now + self.lockout_sec
            return False, "PIN_LOCKED_15M"
        return False, "INVALID_PIN"
