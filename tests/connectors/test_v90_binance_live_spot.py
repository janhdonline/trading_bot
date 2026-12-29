from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

import httpx
import pytest

from connectors.exchanges.binance_live_spot import BinanceLiveSpotBroker, LivePinGuard
from intelligence.knowledge_base import KnowledgeBase


def _sample_exchange_info() -> dict[str, Any]:
    return {
        "symbols": [
            {
                "symbol": "ETHUSDT",
                "status": "TRADING",
                "baseAsset": "ETH",
                "quoteAsset": "USDT",
                "filters": [
                    {"filterType": "PRICE_FILTER", "tickSize": "0.01"},
                    {"filterType": "LOT_SIZE", "minQty": "0.0001", "stepSize": "0.0001"},
                    {"filterType": "NOTIONAL", "minNotional": "10.0"},
                    {
                        "filterType": "PERCENT_PRICE_BY_SIDE",
                        "bidMultiplierUp": "1.2",
                        "bidMultiplierDown": "0.8",
                        "askMultiplierUp": "1.2",
                        "askMultiplierDown": "0.8",
                    },
                ],
            }
        ]
    }


def test_live_pin_guard_constant_time_and_5_attempt_15m_lockout() -> None:
    clock = [1000.0]
    guard = LivePinGuard(
        expected_pin="8426", max_attempts=5, lockout_sec=900.0, time_fn=lambda: clock[0]
    )

    # Fails closed if empty PIN
    empty_guard = LivePinGuard(expected_pin="")
    ok0, reason0 = empty_guard.verify("8426")
    assert ok0 is False and reason0 == "PIN_NOT_CONFIGURED"

    # 5 wrong attempts trigger 15-minute lockout
    for i in range(5):
        ok, reason = guard.verify("0000")
        assert ok is False
        if i < 4:
            assert reason == "INVALID_PIN"
        else:
            assert reason == "PIN_LOCKED_15M"

    # Even valid PIN is rejected while locked
    ok_locked, reason_locked = guard.verify("8426")
    assert ok_locked is False and reason_locked == "PIN_LOCKED_15M"

    # Advance clock past 15m (901s) -> valid PIN succeeds
    clock[0] += 901.0
    ok_after, reason_after = guard.verify("8426")
    assert ok_after is True and reason_after == "OK"


@pytest.mark.asyncio
async def test_binance_live_spot_split_oco_fee_dust_net_balance_and_idempotency(
    tmp_path: Path,
) -> None:
    kb = KnowledgeBase(db_path=tmp_path / "live1.db")
    oco_calls: list[dict[str, str]] = []
    buy_calls: list[dict[str, str]] = []
    free_eth = [0.0]

    def _handler(req: httpx.Request) -> httpx.Response:
        path = req.url.path
        params = parse_qs(req.url.query.decode("utf-8"))
        if path == "/api/v3/time":
            return httpx.Response(200, json={"serverTime": 1_700_000_000_500})
        if path == "/api/v3/exchangeInfo":
            return httpx.Response(200, json=_sample_exchange_info())
        if path == "/api/v3/ticker/price":
            return httpx.Response(200, json={"symbol": "ETHUSDT", "price": "2500.00"})
        if path == "/api/v3/account":
            return httpx.Response(
                200,
                json={
                    "balances": [
                        {"asset": "USDT", "free": "300.00", "locked": "0.00"},
                        {"asset": "ETH", "free": f"{free_eth[0]:.6f}", "locked": "0.00"},
                    ]
                },
            )
        if path == "/api/v3/order" and req.method == "POST":
            flat = {k: v[0] for k, v in params.items()}
            buy_calls.append(flat)
            # Simulate 0.1% spot fee deducted from base asset (0.1000 -> 0.0999 net ETH)
            free_eth[0] = 0.09994
            return httpx.Response(
                200,
                json={
                    "symbol": "ETHUSDT",
                    "orderId": 101,
                    "clientOrderId": flat.get("newClientOrderId", ""),
                    "status": "FILLED",
                    "executedQty": "0.1000",
                    "cummulativeQuoteQty": flat.get("quoteOrderQty", "250.00"),
                },
            )
        if path == "/api/v3/orderList/oco" and req.method == "POST":
            flat = {k: v[0] for k, v in params.items()}
            oco_calls.append(flat)
            return httpx.Response(200, json={"orderListId": 500 + len(oco_calls)})
        return httpx.Response(404)

    broker = BinanceLiveSpotBroker(
        kb=kb,
        api_key="test_key",
        api_secret="test_secret",
        mode="BINANCE_TESTNET",
        transport=httpx.MockTransport(_handler),
    )

    # Request $350 but free USDT is $300 -> capped at 300 * 0.99 = $297.00 quoteOrderQty
    res = await broker.execute_spot_long(
        dossier_id="dos-eth-001",
        symbol="ETH/USDT",
        quote_usdt=350.0,
        stop_loss=2450.0,
        take_profit_1=2550.0,
        take_profit_2=2625.0,
    )
    assert res["ok"] is True
    assert res["oco_mode"] == "SPLIT_2X_OCO"
    assert float(buy_calls[0]["quoteOrderQty"]) == pytest.approx(297.0)
    assert len(oco_calls) == 2
    assert oco_calls[0]["aboveType"] == "LIMIT_MAKER"
    assert oco_calls[0]["belowType"] == "STOP_LOSS_LIMIT"
    assert oco_calls[0]["belowTimeInForce"] == "GTC"
    # Net quantity across both OCO legs uses fee-deducted 0.0999 (0.0499 + 0.0500), never 0.1000!
    q_total = float(oco_calls[0]["quantity"]) + float(oco_calls[1]["quantity"])
    assert q_total == pytest.approx(0.0999)

    # Rapid 2nd tap with same dossier_id within 15s -> blocked by idempotency cache!
    dup = await broker.execute_spot_long(
        dossier_id="dos-eth-001",
        symbol="ETH/USDT",
        quote_usdt=250.0,
        stop_loss=2450.0,
        take_profit_1=2550.0,
        take_profit_2=2625.0,
    )
    assert dup["duplicate_prevented"] is True
    assert len(buy_calls) == 1


@pytest.mark.asyncio
async def test_small_order_single_oco_fallback_and_anti_loop_dust_guard(
    tmp_path: Path,
) -> None:
    kb = KnowledgeBase(db_path=tmp_path / "live2.db")
    alerts: list[str] = []
    oco_calls: list[dict[str, str]] = []
    free_eth = [0.0]

    def _handler(req: httpx.Request) -> httpx.Response:
        path = req.url.path
        params = parse_qs(req.url.query.decode("utf-8"))
        if path == "/api/v3/time":
            return httpx.Response(200, json={"serverTime": 1_700_000_000_000})
        if path == "/api/v3/exchangeInfo":
            return httpx.Response(200, json=_sample_exchange_info())
        if path == "/api/v3/ticker/price":
            return httpx.Response(200, json={"symbol": "ETHUSDT", "price": "2500.00"})
        if path == "/api/v3/account":
            return httpx.Response(
                200,
                json={
                    "balances": [
                        {"asset": "USDT", "free": "500.00", "locked": "0.00"},
                        {"asset": "ETH", "free": f"{free_eth[0]:.6f}", "locked": "0.00"},
                    ]
                },
            )
        if path == "/api/v3/order" and req.method == "POST":
            flat = {k: v[0] for k, v in params.items()}
            q_usd = float(flat.get("quoteOrderQty", "0"))
            # Small $18 buy -> 0.0071 ETH (~$17.75 total, so 50%=$8.87 < $10.50 -> 1 single OCO!)
            free_eth[0] = 0.0071 if q_usd >= 15.0 else 0.0020
            return httpx.Response(
                200,
                json={
                    "symbol": "ETHUSDT",
                    "orderId": 202,
                    "status": "FILLED",
                    "executedQty": f"{free_eth[0]:.4f}",
                    "cummulativeQuoteQty": f"{q_usd:.2f}",
                },
            )
        if path == "/api/v3/orderList/oco":
            oco_calls.append({k: v[0] for k, v in params.items()})
            return httpx.Response(200, json={"orderListId": 601})
        return httpx.Response(404)

    broker = BinanceLiveSpotBroker(
        kb=kb,
        api_key="k",
        api_secret="s",
        mode="BINANCE_TESTNET",
        transport=httpx.MockTransport(_handler),
        alert_fn=alerts.append,
    )

    # 1. Small $18 order -> falls back to 1 single OCO (100% at TP1 + SL)
    r_small = await broker.execute_spot_long(
        dossier_id="dos-small-1",
        symbol="ETH/USDT",
        quote_usdt=18.0,
        stop_loss=2450.0,
        take_profit_1=2550.0,
        take_profit_2=2625.0,
    )
    assert r_small["ok"] is True
    assert r_small["oco_mode"] == "SINGLE_OCO_SMALL_NOTIONAL"
    assert len(oco_calls) == 1

    # 2. Sub-minNotional request (< $10) rejected before sending BUY
    r_tiny = await broker.execute_spot_long(
        dossier_id="dos-tiny-1",
        symbol="ETH/USDT",
        quote_usdt=8.0,
        stop_loss=2450.0,
        take_profit_1=2550.0,
    )
    assert r_tiny["ok"] is False
    assert "MIN_NOTIONAL" in r_tiny["error"]

    # 3. Dust net balance after fill (0.0020 ETH * $2500 = $5.00 < $10 minNotional) -> DUST guard
    free_eth[0] = 0.0020
    kb.upsert_live_intent(
        client_order_id="aql_dust_test_1",
        dossier_id="dos-dust",
        symbol="ETH/USDT",
        mode="BINANCE_TESTNET",
        quote_order_qty=12.0,
        stop_loss=2450.0,
        take_profit_1=2550.0,
        take_profit_2=2625.0,
        status="INTENT_PENDING",
    )
    # Mock GET /api/v3/order for dust recovery once
    r_dust = await broker._attach_protective_oco_or_failsafe(
        client_order_id="aql_dust_test_1",
        symbol="ETH/USDT",
        entry_price=2500.0,
        executed_qty=0.0020,
        stop_loss=2450.0,
        take_profit_1=2550.0,
        take_profit_2=2625.0,
    )
    assert r_dust["status"] == "DUST_TOO_SMALL_FOR_OCO"
    assert len(alerts) == 1


@pytest.mark.asyncio
async def test_oco_failure_triggers_emergency_market_sell_failsafe(tmp_path: Path) -> None:
    kb = KnowledgeBase(db_path=tmp_path / "live3.db")
    alerts: list[str] = []
    sell_orders: list[dict[str, str]] = []

    def _handler(req: httpx.Request) -> httpx.Response:
        path = req.url.path
        params = parse_qs(req.url.query.decode("utf-8"))
        if path == "/api/v3/time":
            return httpx.Response(200, json={"serverTime": 1_700_000_000_000})
        if path == "/api/v3/exchangeInfo":
            return httpx.Response(200, json=_sample_exchange_info())
        if path == "/api/v3/ticker/price":
            return httpx.Response(200, json={"symbol": "ETHUSDT", "price": "2500.00"})
        if path == "/api/v3/account":
            return httpx.Response(
                200,
                json={
                    "balances": [
                        {"asset": "USDT", "free": "500.00", "locked": "0.00"},
                        {"asset": "ETH", "free": "0.0500", "locked": "0.00"},
                    ]
                },
            )
        if path == "/api/v3/order" and req.method == "POST":
            flat = {k: v[0] for k, v in params.items()}
            if flat.get("side") == "SELL":
                sell_orders.append(flat)
                return httpx.Response(200, json={"orderId": 999, "status": "FILLED"})
            return httpx.Response(
                200,
                json={
                    "orderId": 301,
                    "status": "FILLED",
                    "executedQty": "0.0500",
                    "cummulativeQuoteQty": "125.00",
                },
            )
        if path == "/api/v3/orderList/oco":
            return httpx.Response(500, json={"code": -1000, "msg": "Internal error"})
        return httpx.Response(404)

    async def _no_sleep(_sec: float) -> None:
        return None

    broker = BinanceLiveSpotBroker(
        kb=kb,
        api_key="k",
        api_secret="s",
        mode="BINANCE_TESTNET",
        transport=httpx.MockTransport(_handler),
        alert_fn=alerts.append,
        sleep_fn=_no_sleep,
    )
    res = await broker.execute_spot_long(
        dossier_id="dos-failsafe-1",
        symbol="ETH/USDT",
        quote_usdt=125.0,
        stop_loss=2450.0,
        take_profit_1=2550.0,
        take_profit_2=2625.0,
    )
    assert res["ok"] is False
    assert res["status"] == "EMERGENCY_SL_FAILSAFE"
    assert len(sell_orders) == 1
    assert sell_orders[0]["type"] == "MARKET"
    assert any("EMERGENCY" in a for a in alerts)


@pytest.mark.asyncio
async def test_intent_timeout_recovery_http_451_429_reconcile_and_kill_switch(
    tmp_path: Path,
) -> None:
    kb = KnowledgeBase(db_path=tmp_path / "live4.db")
    sleeps: list[float] = []
    mode_state = {
        "step": "429_once",
        "price": "2560.00",
        "eth_free": "0.0500",
        "eth_locked": "0.00",
    }
    open_orders_state: list[dict[str, Any]] = [
        {"symbol": "ETHUSDT", "orderId": 71, "orderListId": 802}
    ]
    deleted_symbols: list[str] = []
    oco_created: list[dict[str, str]] = []

    def _handler(req: httpx.Request) -> httpx.Response:
        path = req.url.path
        params = parse_qs(req.url.query.decode("utf-8"))
        if mode_state["step"] == "451":
            return httpx.Response(451, text="Service unavailable from restricted location")
        if mode_state["step"] == "429_once" and path == "/api/v3/time":
            mode_state["step"] = "normal"
            return httpx.Response(429, headers={"Retry-After": "1"}, text="rate limit")
        if path == "/api/v3/time":
            return httpx.Response(200, json={"serverTime": 1_700_000_000_000})
        if path == "/api/v3/exchangeInfo":
            return httpx.Response(200, json=_sample_exchange_info())
        if path == "/api/v3/ticker/price":
            return httpx.Response(200, json={"symbol": "ETHUSDT", "price": mode_state["price"]})
        if path == "/api/v3/account":
            return httpx.Response(
                200,
                json={
                    "balances": [
                        {"asset": "USDT", "free": "500.00", "locked": "0.00"},
                        {
                            "asset": "ETH",
                            "free": mode_state["eth_free"],
                            "locked": mode_state["eth_locked"],
                        },
                    ]
                },
            )
        if path == "/api/v3/order" and req.method == "GET":
            return httpx.Response(
                200,
                json={
                    "symbol": "ETHUSDT",
                    "status": "FILLED",
                    "executedQty": "0.0500",
                    "cummulativeQuoteQty": "125.00",
                },
            )
        if path == "/api/v3/openOrders" and req.method == "GET":
            return httpx.Response(200, json=open_orders_state)
        if path == "/api/v3/openOrders" and req.method == "DELETE":
            deleted_symbols.append(params.get("symbol", [""])[0])
            open_orders_state.clear()
            return httpx.Response(200, json=[])
        if path == "/api/v3/orderList" and req.method == "DELETE":
            return httpx.Response(200, json={"orderListId": 802})
        if path == "/api/v3/orderList/oco" and req.method == "POST":
            flat = {k: v[0] for k, v in params.items()}
            oco_created.append(flat)
            return httpx.Response(200, json={"orderListId": 900 + len(oco_created)})
        return httpx.Response(404)

    async def _rec_sleep(sec: float) -> None:
        sleeps.append(sec)

    broker = BinanceLiveSpotBroker(
        kb=kb,
        api_key="k",
        api_secret="s",
        mode="BINANCE_TESTNET",
        transport=httpx.MockTransport(_handler),
        sleep_fn=_rec_sleep,
    )

    # 1. HTTP 429 retry-after respected during time sync
    sync_res = await broker.sync_time_and_region()
    assert sync_res["region_ok"] is True
    assert len(sleeps) >= 1

    # 2. Startup recovery of INTENT_PENDING order that filled before crash
    kb.upsert_live_intent(
        client_order_id="aql_crash_rec_1",
        dossier_id="dos-crash",
        symbol="ETH/USDT",
        mode="BINANCE_TESTNET",
        quote_order_qty=125.0,
        stop_loss=2450.0,
        take_profit_1=2550.0,
        take_profit_2=2625.0,
        status="INTENT_PENDING",
    )
    rec = await broker.recover_pending_intents()
    assert rec["recovered"] == 1
    assert len(oco_created) >= 1

    # 3. TP1 -> BE+ auto-shift during 30s reconciliation (OCO-1=801 filled, OCO-2=802 open)
    kb.upsert_live_intent(
        client_order_id="aql_active_be_1",
        dossier_id="dos-be",
        symbol="ETH/USDT",
        mode="BINANCE_TESTNET",
        quote_order_qty=250.0,
        executed_qty=0.1000,
        avg_fill_price=2500.0,
        stop_loss=2450.0,
        take_profit_1=2550.0,
        take_profit_2=2625.0,
        oco1_list_id="801",
        oco2_list_id="802",
        status="OCO_ACTIVE",
    )
    before_oco_cnt = len(oco_created)
    rec_tp1 = await broker.reconcile_positions()
    assert rec_tp1["be_shifted"] == 1
    assert len(oco_created) > before_oco_cnt
    # New OCO-2 belowStopPrice == 2500 * 1.002 == 2505.00
    assert float(oco_created[-1]["belowStopPrice"]) == pytest.approx(2505.0)

    # 4. External close on Binance app (0 ETH left + 0 open orders) -> CLOSED_EXTERNAL
    mode_state["eth_free"] = "0.0000"
    open_orders_state.clear()
    rec_ext = await broker.reconcile_positions()
    assert rec_ext["closed_external"] >= 1

    # 5. Kill-Switch cancels open orders across active symbols
    open_orders_state.append({"symbol": "ETHUSDT", "orderId": 88, "orderListId": 905})
    ks_res = await broker.cancel_all_open_orders(["ETH/USDT"])
    assert "ETHUSDT" in deleted_symbols
    assert ks_res["canceled_symbols"] == ["ETH/USDT"]

    # 6. HTTP 451 Regional IP Block detection
    mode_state["step"] = "451"
    reg = await broker.sync_time_and_region()
    assert reg["region_ok"] is False
    assert broker.region_status == "REGION_BLOCKED_451"
