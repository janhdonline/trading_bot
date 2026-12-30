from __future__ import annotations

import asyncio
import math
import time
from collections.abc import Awaitable, Callable
from decimal import Decimal
from typing import Any, Literal

import httpx

from connectors.exchanges.binance_spot_filters import (
    LivePinGuard,
    SymbolFilterSpec,
    base_asset_of,
    check_pre_entry_sl_survival,
    compute_fee_netted_qty,
    make_client_order_id,
    parse_symbol_filters,
    sign_binance_params,
    to_binance_symbol,
)
from intelligence.knowledge_base import KnowledgeBase

LIVE_BASE_URL = "https://api.binance.com"
TESTNET_BASE_URL = "https://testnet.binance.vision"


class BinanceLiveSpotBroker:
    """Zero-loophole Binance Spot & Testnet Long-Only Co-Pilot execution engine."""

    def __init__(
        self,
        *,
        kb: KnowledgeBase,
        api_key: str = "",
        api_secret: str = "",
        mode: Literal["PAPER", "BINANCE_TESTNET", "LIVE_SPOT"] = "PAPER",
        transport: httpx.AsyncBaseTransport | None = None,
        alert_fn: Callable[[str], Any] | None = None,
        sleep_fn: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.kb = kb
        self.api_key = api_key
        self.api_secret = api_secret
        self.mode = mode
        self.transport = transport
        self.alert_fn = alert_fn
        self._sleep = sleep_fn
        self.time_offset_ms: int = 0
        self._last_time_sync_mono: float = 0.0
        self.region_ok: bool = True
        self.region_status: str = "OK"
        self._region_alerted: bool = False
        self._filters_cache: dict[str, SymbolFilterSpec] = {}
        self._filters_cached_mono: float = 0.0
        self._symbol_locks: dict[str, asyncio.Lock] = {}
        self._recent_dossiers: dict[str, tuple[float, dict[str, Any]]] = {}
        self._dust_alerted_ids: set[str] = set()

    @property
    def base_url(self) -> str:
        return LIVE_BASE_URL if self.mode == "LIVE_SPOT" else TESTNET_BASE_URL

    def configure_credentials(
        self,
        api_key: str,
        api_secret: str,
        mode: Literal["PAPER", "BINANCE_TESTNET", "LIVE_SPOT"] | None = None,
    ) -> None:
        self.api_key = api_key.strip()
        self.api_secret = api_secret.strip()
        if mode is not None:
            self.mode = mode

    def _notify(self, msg: str) -> None:
        if self.alert_fn is not None:
            try:
                self.alert_fn(msg)
            except Exception:
                pass

    def _lock_for(self, symbol: str) -> asyncio.Lock:
        bn = to_binance_symbol(symbol)
        if bn not in self._symbol_locks:
            self._symbol_locks[bn] = asyncio.Lock()
        return self._symbol_locks[bn]

    def _signed_ts_ms(self) -> int:
        return int(time.time() * 1000) + self.time_offset_ms

    async def _request(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        *,
        signed: bool = False,
        retries: int = 2,
        base_url_override: str | None = None,
    ) -> httpx.Response:
        q = dict(params or {})
        headers = {"User-Agent": "ApexQuantLab/9.0"}
        if self.api_key:
            headers["X-MBX-APIKEY"] = self.api_key
        base = base_url_override or self.base_url

        for attempt in range(retries + 1):
            req_params = dict(q)
            if signed:
                req_params["recvWindow"] = 5000
                req_params["timestamp"] = self._signed_ts_ms()
                query_str = sign_binance_params(req_params, self.api_secret)
                url = f"{base}{path}?{query_str}"
            else:
                url = f"{base}{path}"

            async with httpx.AsyncClient(timeout=8.0, transport=self.transport) as client:
                resp = await client.request(
                    method,
                    url,
                    params=None if signed else (req_params or None),
                    headers=headers,
                )

            if resp.status_code == 451:
                self.region_ok = False
                self.region_status = "REGION_BLOCKED_451"
                if not self._region_alerted:
                    self._region_alerted = True
                    self._notify("CRITICAL: Binance HTTP 451 Regional IP Block detected.")
                return resp

            if resp.status_code in (429, 418) and attempt < retries:
                retry_hdr = resp.headers.get("Retry-After", "1")
                try:
                    wait_s = min(15.0, max(0.5, float(retry_hdr))) * (2**attempt)
                except ValueError:
                    wait_s = 1.0 * (2**attempt)
                await self._sleep(wait_s)
                continue
            return resp
        return resp

    async def sync_time_and_region(self, *, probe_live_url: bool = False) -> dict[str, Any]:
        override = LIVE_BASE_URL if probe_live_url else None
        try:
            resp = await self._request(
                "GET",
                "/api/v3/time",
                signed=False,
                retries=1 if probe_live_url else 2,
                base_url_override=override,
            )
        except Exception:
            self.region_ok = False
            self.region_status = "UNREACHABLE"
            return {"region_ok": False, "region_status": "UNREACHABLE"}
        if resp.status_code == 451:
            return {"region_ok": False, "region_status": "REGION_BLOCKED_451"}
        if resp.status_code == 200:
            srv_ms = int((resp.json() or {}).get("serverTime", int(time.time() * 1000)))
            self.time_offset_ms = srv_ms - int(time.time() * 1000)
            self._last_time_sync_mono = time.monotonic()
            self.region_ok = True
            self.region_status = "OK"
            return {
                "region_ok": True,
                "region_status": "OK",
                "time_offset_ms": self.time_offset_ms,
            }
        self.region_ok = False
        self.region_status = f"HTTP_{resp.status_code}"
        return {"region_ok": False, "region_status": self.region_status}

    async def _ensure_ready_and_filters(self, symbol: str) -> SymbolFilterSpec:
        now_m = time.monotonic()
        if now_m - self._last_time_sync_mono > 1800.0 or self._last_time_sync_mono == 0.0:
            await self.sync_time_and_region()
        bn_sym = to_binance_symbol(symbol)
        if not self._filters_cache or (now_m - self._filters_cached_mono) > 86400.0:
            r = await self._request("GET", "/api/v3/exchangeInfo", signed=False, retries=1)
            if r.status_code == 200:
                for sdoc in (r.json() or {}).get("symbols") or []:
                    spec = parse_symbol_filters(sdoc)
                    if spec.symbol:
                        self._filters_cache[spec.symbol] = spec
                self._filters_cached_mono = now_m
        return self._filters_cache.get(
            bn_sym,
            SymbolFilterSpec(symbol=bn_sym, base_asset=base_asset_of(symbol)),
        )

    async def fetch_account_balances(self) -> dict[str, dict[str, float]]:
        r = await self._request("GET", "/api/v3/account", signed=True, retries=1)
        if r.status_code != 200:
            return {}
        out: dict[str, dict[str, float]] = {}
        for b in (r.json() or {}).get("balances") or []:
            asset = str(b.get("asset") or "").upper()
            free = float(b.get("free") or 0.0)
            locked = float(b.get("locked") or 0.0)
            if asset and (free > 0 or locked > 0 or asset == "USDT"):
                out[asset] = {"free": free, "locked": locked}
        return out

    async def _fetch_ticker_price(self, bn_sym: str, fallback: float = 0.0) -> float:
        r = await self._request("GET", "/api/v3/ticker/price", {"symbol": bn_sym}, retries=1)
        if r.status_code == 200:
            px = float((r.json() or {}).get("price") or 0.0)
            if px > 0 and math.isfinite(px):
                return px
        return fallback

    async def _emergency_market_sell(
        self,
        *,
        client_order_id: str,
        dossier_id: str,
        symbol: str,
        spec: SymbolFilterSpec,
        qty: Decimal,
        entry_price: float,
        stop_loss: float,
        take_profit_1: float,
        take_profit_2: float | None,
        reason: str,
    ) -> dict[str, Any]:
        bn_sym = to_binance_symbol(symbol)
        q_str = spec.fmt_qty(qty)
        r_sell = await self._request(
            "POST",
            "/api/v3/order",
            {"symbol": bn_sym, "side": "SELL", "type": "MARKET", "quantity": q_str},
            signed=True,
            retries=2,
        )
        note = f"EMERGENCY_SL_FAILSAFE ({reason}) sell_http={r_sell.status_code}"
        self.kb.upsert_live_intent(
            client_order_id=client_order_id,
            dossier_id=dossier_id,
            symbol=symbol,
            mode=self.mode,
            quote_order_qty=float(qty) * entry_price,
            executed_qty=float(qty),
            avg_fill_price=entry_price,
            stop_loss=stop_loss,
            take_profit_1=take_profit_1,
            take_profit_2=take_profit_2,
            status="EMERGENCY_SL_FAILSAFE",
            note=note,
        )
        self._notify(f"CRITICAL EMERGENCY MARKET CLOSE on {symbol} ({q_str}): {reason}")
        return {"ok": False, "status": "EMERGENCY_SL_FAILSAFE", "error": note}

    async def _place_single_oco(
        self,
        spec: SymbolFilterSpec,
        qty: Decimal,
        tp_price: float,
        sl_price: float,
        ref_price: float,
    ) -> tuple[bool, str | None, str]:
        q_str = spec.fmt_qty(qty)
        tp_str = spec.fmt_price(tp_price, ref_price=ref_price)
        sl_stop_str = spec.fmt_price(sl_price, ref_price=ref_price)
        sl_lim_str = spec.fmt_price(sl_price * 0.995, ref_price=ref_price)
        params = {
            "symbol": spec.symbol,
            "side": "SELL",
            "quantity": q_str,
            "aboveType": "LIMIT_MAKER",
            "abovePrice": tp_str,
            "belowType": "STOP_LOSS_LIMIT",
            "belowStopPrice": sl_stop_str,
            "belowPrice": sl_lim_str,
            "belowTimeInForce": "GTC",
        }
        for attempt in range(3):
            r = await self._request("POST", "/api/v3/orderList/oco", params, signed=True, retries=0)
            if r.status_code == 200:
                lid = str((r.json() or {}).get("orderListId") or "")
                return True, lid, ""
            if attempt < 2:
                await self._sleep(0.4 * (attempt + 1))
        return False, None, f"OCO HTTP {r.status_code}: {r.text[:120]}"

    async def fetch_testnet_book_ticker(self, symbol: str) -> dict[str, Any]:
        """Fetch Testnet's own live bookTicker (never mixing Mainnet prices into Testnet)."""
        bn_sym = to_binance_symbol(symbol)
        r = await self._request(
            "GET",
            "/api/v3/ticker/bookTicker",
            {"symbol": bn_sym},
            signed=False,
            retries=1,
            base_url_override=TESTNET_BASE_URL,
        )
        if r.status_code == 200:
            d = r.json() or {}
            return {
                "symbol": bn_sym,
                "bid": float(d.get("bidPrice") or 0.0),
                "ask": float(d.get("askPrice") or 0.0),
                "source": "binance_testnet_bookTicker",
            }
        return {"symbol": bn_sym, "bid": 0.0, "ask": 0.0, "source": "unavailable"}

    async def _attach_protective_oco_or_failsafe(
        self,
        *,
        client_order_id: str,
        symbol: str,
        entry_price: float,
        executed_qty: float,
        stop_loss: float,
        take_profit_1: float,
        take_profit_2: float | None = None,
        dossier_id: str = "",
        fills: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        spec = await self._ensure_ready_and_filters(symbol)
        self.kb.upsert_live_intent(
            client_order_id=client_order_id,
            dossier_id=dossier_id,
            symbol=symbol,
            mode=self.mode,
            quote_order_qty=round(float(executed_qty) * entry_price, 2),
            executed_qty=float(executed_qty),
            avg_fill_price=entry_price,
            stop_loss=stop_loss,
            take_profit_1=take_profit_1,
            take_profit_2=take_profit_2,
            status="PROTECTING",
            note="Write-ahead PROTECTING: attaching OCO stop-loss + take-profit",
        )
        balances = await self.fetch_account_balances()
        free_base = float(balances.get(spec.base_asset, {}).get("free", 0.0))
        if fills:
            net_qty = compute_fee_netted_qty(
                spec, executed_qty, fills=fills, free_balance=free_base if free_base > 0 else None
            )
        else:
            raw_avail = (
                min(free_base, executed_qty)
                if (free_base > 0 and executed_qty > 0)
                else (free_base if free_base > 0 else executed_qty * 0.999)
            )
            net_qty = spec.floor_qty(raw_avail)
        cur_px = await self._fetch_ticker_price(spec.symbol, fallback=entry_price)

        # Anti-Loop Dust Guard
        if net_qty < spec.min_qty or (float(net_qty) * cur_px) < spec.min_notional:
            self.kb.upsert_live_intent(
                client_order_id=client_order_id,
                dossier_id=dossier_id,
                symbol=symbol,
                mode=self.mode,
                quote_order_qty=float(net_qty) * entry_price,
                executed_qty=float(net_qty),
                avg_fill_price=entry_price,
                stop_loss=stop_loss,
                take_profit_1=take_profit_1,
                take_profit_2=take_profit_2,
                status="DUST_TOO_SMALL_FOR_OCO",
                note="Net base balance below minNotional",
            )
            if client_order_id not in self._dust_alerted_ids:
                self._dust_alerted_ids.add(client_order_id)
                self._notify(
                    f"WARN: {symbol} net qty {net_qty} is dust (< minNotional); no OCO loop."
                )
            return {"ok": False, "status": "DUST_TOO_SMALL_FOR_OCO"}

        # Pre-OCO Flash-Drop Sanity Check
        if cur_px <= stop_loss:
            return await self._emergency_market_sell(
                client_order_id=client_order_id,
                dossier_id=dossier_id,
                symbol=symbol,
                spec=spec,
                qty=net_qty,
                entry_price=entry_price,
                stop_loss=stop_loss,
                take_profit_1=take_profit_1,
                take_profit_2=take_profit_2,
                reason=f"Ticker ${cur_px} already <= SL ${stop_loss}",
            )

        half_qty = spec.floor_qty(float(net_qty) / 2.0)
        rem_qty = spec.floor_qty(float(net_qty - half_qty))
        can_split = (
            take_profit_2 is not None
            and take_profit_2 > take_profit_1
            and half_qty >= spec.min_qty
            and rem_qty >= spec.min_qty
            and (float(half_qty) * stop_loss) >= (spec.min_notional * 1.05)
        )

        if can_split and take_profit_2 is not None:
            ok1, lid1, err1 = await self._place_single_oco(
                spec, half_qty, take_profit_1, stop_loss, cur_px
            )
            if not ok1:
                return await self._emergency_market_sell(
                    client_order_id=client_order_id,
                    dossier_id=dossier_id,
                    symbol=symbol,
                    spec=spec,
                    qty=net_qty,
                    entry_price=entry_price,
                    stop_loss=stop_loss,
                    take_profit_1=take_profit_1,
                    take_profit_2=take_profit_2,
                    reason=err1,
                )
            ok2, lid2, err2 = await self._place_single_oco(
                spec, rem_qty, take_profit_2, stop_loss, cur_px
            )
            if not ok2:
                return await self._emergency_market_sell(
                    client_order_id=client_order_id,
                    dossier_id=dossier_id,
                    symbol=symbol,
                    spec=spec,
                    qty=rem_qty,
                    entry_price=entry_price,
                    stop_loss=stop_loss,
                    take_profit_1=take_profit_1,
                    take_profit_2=take_profit_2,
                    reason=err2,
                )
            oco_mode = "SPLIT_2X_OCO"
            order_mode = "SPLIT_2X_OCO"
        else:
            ok1, lid1, err1 = await self._place_single_oco(
                spec, net_qty, take_profit_1, stop_loss, cur_px
            )
            if not ok1:
                return await self._emergency_market_sell(
                    client_order_id=client_order_id,
                    dossier_id=dossier_id,
                    symbol=symbol,
                    spec=spec,
                    qty=net_qty,
                    entry_price=entry_price,
                    stop_loss=stop_loss,
                    take_profit_1=take_profit_1,
                    take_profit_2=take_profit_2,
                    reason=err1,
                )
            lid2 = None
            oco_mode = "SINGLE_OCO_SMALL_NOTIONAL"
            order_mode = "SINGLE_OCO_MICRO"

        self.kb.upsert_live_intent(
            client_order_id=client_order_id,
            dossier_id=dossier_id,
            symbol=symbol,
            mode=self.mode,
            quote_order_qty=round(float(net_qty) * entry_price, 2),
            executed_qty=float(net_qty),
            avg_fill_price=entry_price,
            stop_loss=stop_loss,
            take_profit_1=take_profit_1,
            take_profit_2=take_profit_2,
            oco1_list_id=lid1,
            oco2_list_id=lid2,
            status="OCO_ACTIVE",
            note=f"{oco_mode}|{order_mode}",
        )
        return {
            "ok": True,
            "status": "OCO_ACTIVE",
            "state_machine": "PROTECTED",
            "oco_mode": oco_mode,
            "order_mode": order_mode,
            "client_order_id": client_order_id,
            "net_qty": float(net_qty),
            "entry_price": entry_price,
            "oco1_list_id": lid1,
            "oco2_list_id": lid2,
        }

    async def execute_spot_long(
        self,
        *,
        dossier_id: str,
        symbol: str,
        quote_usdt: float,
        stop_loss: float,
        take_profit_1: float,
        take_profit_2: float | None = None,
    ) -> dict[str, Any]:
        if self.mode == "PAPER":
            return {"ok": False, "error": "Live broker disabled in PAPER mode"}
        if not self.api_key or not self.api_secret:
            return {"ok": False, "error": "BINANCE_API_KEYS_MISSING"}

        lock = self._lock_for(symbol)
        async with lock:
            now_m = time.monotonic()
            cached = self._recent_dossiers.get(dossier_id)
            if cached is not None and (now_m - cached[0]) < 15.0:
                return {**cached[1], "duplicate_prevented": True}

            spec = await self._ensure_ready_and_filters(symbol)
            if not self.region_ok:
                return {"ok": False, "error": self.region_status}

            balances = await self.fetch_account_balances()
            free_usdt = float(balances.get("USDT", {}).get("free", 0.0))
            capped_quote = round(min(float(quote_usdt), free_usdt * 0.99), 2)
            if capped_quote < spec.min_notional:
                return {
                    "ok": False,
                    "error": f"QUOTE_BELOW_MIN_NOTIONAL ({capped_quote:.2f} < {spec.min_notional})",
                }

            # Pre-Entry Survival Check (dynamic exchange filters + 0.10% fee dust + SL survival)
            ref_px = 0.0
            if self.mode == "BINANCE_TESTNET":
                bt = await self.fetch_testnet_book_ticker(symbol)
                ref_px = float(bt.get("ask") or bt.get("bid") or 0.0)
            if ref_px <= 0:
                ref_px = await self._fetch_ticker_price(spec.symbol, fallback=stop_loss * 1.02)
            surv_ok, surv_msg = check_pre_entry_sl_survival(
                spec, capped_quote, ref_px, stop_loss
            )
            if not surv_ok:
                return {"ok": False, "error": surv_msg}

            cid = make_client_order_id(dossier_id)
            # Write-ahead state 1: INTENT_CREATED -> ENTRY_SUBMITTED
            self.kb.upsert_live_intent(
                client_order_id=cid,
                dossier_id=dossier_id,
                symbol=symbol,
                mode=self.mode,
                quote_order_qty=capped_quote,
                stop_loss=stop_loss,
                take_profit_1=take_profit_1,
                take_profit_2=take_profit_2,
                status="ENTRY_SUBMITTED",
                note="Write-ahead INTENT_CREATED -> ENTRY_SUBMITTED",
            )

            try:
                r_buy = await self._request(
                    "POST",
                    "/api/v3/order",
                    {
                        "symbol": spec.symbol,
                        "side": "BUY",
                        "type": "MARKET",
                        "quoteOrderQty": f"{capped_quote:.2f}",
                        "newClientOrderId": cid,
                    },
                    signed=True,
                    retries=0,
                )
            except httpx.TimeoutException:
                await self.recover_pending_intents()
                return {"ok": False, "status": "TIMEOUT_RECOVERY_RAN", "client_order_id": cid}

            if r_buy.status_code != 200:
                err_txt = f"BUY HTTP {r_buy.status_code}: {r_buy.text[:140]}"
                self.kb.upsert_live_intent(
                    client_order_id=cid,
                    dossier_id=dossier_id,
                    symbol=symbol,
                    mode=self.mode,
                    quote_order_qty=capped_quote,
                    stop_loss=stop_loss,
                    take_profit_1=take_profit_1,
                    take_profit_2=take_profit_2,
                    status="REJECTED",
                    note=err_txt,
                )
                return {"ok": False, "error": err_txt}

            bdata = r_buy.json() or {}
            exec_qty = float(bdata.get("executedQty") or 0.0)
            cum_quote = float(bdata.get("cummulativeQuoteQty") or capped_quote)
            fills = bdata.get("fills") if isinstance(bdata.get("fills"), list) else None
            avg_px = round(cum_quote / exec_qty, 4) if exec_qty > 0 else 0.0
            if avg_px <= 0:
                avg_px = await self._fetch_ticker_price(spec.symbol, fallback=stop_loss * 1.02)

            # Write-ahead state 2: ENTRY_FILLED
            self.kb.upsert_live_intent(
                client_order_id=cid,
                dossier_id=dossier_id,
                symbol=symbol,
                mode=self.mode,
                quote_order_qty=capped_quote,
                executed_qty=exec_qty,
                avg_fill_price=avg_px,
                stop_loss=stop_loss,
                take_profit_1=take_profit_1,
                take_profit_2=take_profit_2,
                status="ENTRY_FILLED",
                note="Write-ahead ENTRY_FILLED; attaching protective OCO",
            )

            oco_res = await self._attach_protective_oco_or_failsafe(
                client_order_id=cid,
                dossier_id=dossier_id,
                symbol=symbol,
                entry_price=avg_px,
                executed_qty=exec_qty,
                stop_loss=stop_loss,
                take_profit_1=take_profit_1,
                take_profit_2=take_profit_2,
                fills=fills,
            )
            if oco_res.get("ok"):
                self.kb.open_demo_position(
                    position_id=cid,
                    symbol=symbol,
                    side="LONG",
                    entry_price=avg_px,
                    stop_loss=stop_loss,
                    take_profit_1=take_profit_1,
                    take_profit_2=take_profit_2,
                    qty=float(oco_res["net_qty"]),
                    notional_usd=round(float(oco_res["net_qty"]) * avg_px, 2),
                    risk_usd=round(abs(avg_px - stop_loss) * float(oco_res["net_qty"]), 2),
                    risk_pct=0.005,
                )
                self._recent_dossiers[dossier_id] = (now_m, oco_res)
            return oco_res

    async def recover_pending_intents(self) -> dict[str, int]:
        """Startup & 30s Orphan Position Protector across all crash-mid-order states."""
        orphan_states = (
            "INTENT_PENDING",
            "INTENT_CREATED",
            "ENTRY_SUBMITTED",
            "ENTRY_FILLED",
            "PROTECTING",
        )
        pending: list[dict[str, Any]] = []
        for st in orphan_states:
            pending.extend(self.kb.list_live_intents(status=st))
        recovered = 0
        for it in pending:
            cid = str(it["client_order_id"])
            sym = str(it["symbol"])
            st = str(it["status"])
            bn_sym = to_binance_symbol(sym)

            if st in ("ENTRY_FILLED", "PROTECTING"):
                exec_qty = float(it.get("executed_qty") or 0.0)
                avg_px = float(it.get("avg_fill_price") or float(it["stop_loss"]) * 1.02)
                res = await self._attach_protective_oco_or_failsafe(
                    client_order_id=cid,
                    dossier_id=str(it["dossier_id"]),
                    symbol=sym,
                    entry_price=avg_px,
                    executed_qty=exec_qty,
                    stop_loss=float(it["stop_loss"]),
                    take_profit_1=float(it["take_profit_1"]),
                    take_profit_2=it.get("take_profit_2"),
                )
                if res.get("ok"):
                    recovered += 1
                else:
                    self._notify(
                        f"CRITICAL: Orphan position {sym} ({cid}) failed OCO recovery: {res}"
                    )
                continue

            r = await self._request(
                "GET",
                "/api/v3/order",
                {"symbol": bn_sym, "origClientOrderId": cid},
                signed=True,
                retries=1,
            )
            if r.status_code == 200:
                od = r.json() or {}
                exec_qty = float(od.get("executedQty") or 0.0)
                if od.get("status") == "FILLED" or exec_qty > 0:
                    cum_q = float(od.get("cummulativeQuoteQty") or it["quote_order_qty"])
                    avg_px = (
                        round(cum_q / exec_qty, 4)
                        if exec_qty > 0
                        else float(it["stop_loss"]) * 1.02
                    )
                    res = await self._attach_protective_oco_or_failsafe(
                        client_order_id=cid,
                        dossier_id=str(it["dossier_id"]),
                        symbol=sym,
                        entry_price=avg_px,
                        executed_qty=exec_qty,
                        stop_loss=float(it["stop_loss"]),
                        take_profit_1=float(it["take_profit_1"]),
                        take_profit_2=it.get("take_profit_2"),
                    )
                    if res.get("ok"):
                        recovered += 1
                    else:
                        self._notify(
                            f"CRITICAL: Orphan position {sym} ({cid}) failed OCO recovery: {res}"
                        )
            elif r.status_code in (400, 404):
                self.kb.upsert_live_intent(
                    client_order_id=cid,
                    dossier_id=str(it["dossier_id"]),
                    symbol=sym,
                    mode=str(it["mode"]),
                    quote_order_qty=float(it["quote_order_qty"]),
                    stop_loss=float(it["stop_loss"]),
                    take_profit_1=float(it["take_profit_1"]),
                    take_profit_2=it.get("take_profit_2"),
                    status="REJECTED",
                    note="Order not found on exchange after startup recovery",
                )
        return {"recovered": recovered, "checked": len(pending)}

    async def reconcile_positions(self) -> dict[str, int]:
        # 30s Orphan Position Protector runs before reconciling OCO_ACTIVE positions
        orphan_res = await self.recover_pending_intents()
        active = self.kb.list_live_intents(status="OCO_ACTIVE")
        if not active:
            return {
                "checked": 0,
                "be_shifted": 0,
                "closed_external": 0,
                "orphans_recovered": orphan_res["recovered"],
            }

        balances = await self.fetch_account_balances()
        r_open = await self._request("GET", "/api/v3/openOrders", signed=True, retries=1)
        open_orders = (r_open.json() or []) if r_open.status_code == 200 else []
        open_list_ids = {
            str(o.get("orderListId")) for o in open_orders if o.get("orderListId") is not None
        }
        open_syms = {str(o.get("symbol")) for o in open_orders}

        be_shifted = 0
        closed_ext = 0
        for it in active:
            cid = str(it["client_order_id"])
            sym = str(it["symbol"])
            spec = await self._ensure_ready_and_filters(sym)
            bal = balances.get(spec.base_asset, {"free": 0.0, "locked": 0.0})
            tot_base = float(bal.get("free", 0.0)) + float(bal.get("locked", 0.0))
            cur_px = await self._fetch_ticker_price(
                spec.symbol, fallback=float(it["avg_fill_price"] or 0.0)
            )

            if (tot_base * cur_px) < spec.min_notional and spec.symbol not in open_syms:
                self.kb.upsert_live_intent(
                    client_order_id=cid,
                    dossier_id=str(it["dossier_id"]),
                    symbol=sym,
                    mode=str(it["mode"]),
                    quote_order_qty=float(it["quote_order_qty"]),
                    executed_qty=float(it["executed_qty"]),
                    avg_fill_price=float(it["avg_fill_price"]),
                    stop_loss=float(it["stop_loss"]),
                    take_profit_1=float(it["take_profit_1"]),
                    take_profit_2=it.get("take_profit_2"),
                    oco1_list_id=it.get("oco1_list_id"),
                    oco2_list_id=it.get("oco2_list_id"),
                    tp1_shifted_be=int(it.get("tp1_shifted_be") or 0),
                    status="CLOSED_EXTERNAL",
                    note="Closed on exchange / OCO completed",
                )
                self.kb.close_demo_position(cid, exit_price=cur_px)
                closed_ext += 1
                continue

            lid1 = str(it.get("oco1_list_id") or "")
            lid2 = str(it.get("oco2_list_id") or "")
            tp2 = it.get("take_profit_2")
            entry = float(it.get("avg_fill_price") or 0.0)
            if (
                lid1
                and lid2
                and tp2
                and not int(it.get("tp1_shifted_be") or 0)
                and lid1 not in open_list_ids
                and lid2 in open_list_ids
                and entry > 0
                and cur_px > entry * 1.003
            ):
                await self._request(
                    "DELETE",
                    "/api/v3/orderList",
                    {"symbol": spec.symbol, "orderListId": lid2},
                    signed=True,
                    retries=1,
                )
                fresh_bal = await self.fetch_account_balances()
                rem_free = float(fresh_bal.get(spec.base_asset, {}).get("free", tot_base))
                rem_qty = spec.floor_qty(rem_free)
                be_sl = entry * 1.002
                if (float(rem_qty) * be_sl) >= spec.min_notional:
                    ok_be, new_lid2, _ = await self._place_single_oco(
                        spec, rem_qty, float(tp2), be_sl, cur_px
                    )
                    if ok_be:
                        self.kb.upsert_live_intent(
                            client_order_id=cid,
                            dossier_id=str(it["dossier_id"]),
                            symbol=sym,
                            mode=str(it["mode"]),
                            quote_order_qty=float(it["quote_order_qty"]),
                            executed_qty=float(rem_qty),
                            avg_fill_price=entry,
                            stop_loss=round(be_sl, 4),
                            take_profit_1=float(it["take_profit_1"]),
                            take_profit_2=float(tp2),
                            oco1_list_id=lid1,
                            oco2_list_id=new_lid2,
                            tp1_shifted_be=1,
                            status="OCO_ACTIVE",
                            note="TP1 hit -> OCO-2 shifted to BE+ (entry * 1.002)",
                        )
                        self.kb.move_position_sl_to_breakeven(
                            cid, mark_price=cur_px, fee_buffer_pct=0.001
                        )
                        be_shifted += 1

        return {
            "checked": len(active),
            "be_shifted": be_shifted,
            "closed_external": closed_ext,
            "orphans_recovered": orphan_res["recovered"],
        }

    async def cancel_all_open_orders(self, symbols: list[str] | None = None) -> dict[str, Any]:
        targets = list(symbols or [])
        if not targets:
            active_rows = self.kb.list_live_intents(status="OCO_ACTIVE")
            targets = list({str(x["symbol"]) for x in active_rows})
        canceled: list[str] = []
        for sym in targets:
            bn_sym = to_binance_symbol(sym)
            r = await self._request(
                "DELETE", "/api/v3/openOrders", {"symbol": bn_sym}, signed=True, retries=1
            )
            if r.status_code == 200:
                canceled.append(sym)
        return {"ok": True, "canceled_symbols": canceled}


__all__ = ["BinanceLiveSpotBroker", "LivePinGuard"]
