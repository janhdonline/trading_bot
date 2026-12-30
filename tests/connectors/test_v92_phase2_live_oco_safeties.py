from __future__ import annotations

from pathlib import Path
from urllib.parse import parse_qs

import httpx
import pytest

from connectors.exchanges.binance_live_spot import BinanceLiveSpotBroker
from connectors.exchanges.binance_spot_filters import (
    check_pre_entry_sl_survival,
    compute_fee_netted_qty,
    parse_symbol_filters,
)
from intelligence.knowledge_base import KnowledgeBase

_ETH_DOC = {
    "symbol": "ETHUSDT",
    "baseAsset": "ETH",
    "quoteAsset": "USDT",
    "filters": [
        {"filterType": "PRICE_FILTER", "tickSize": "0.01"},
        {"filterType": "LOT_SIZE", "stepSize": "0.0001", "minQty": "0.0001"},
        {"filterType": "NOTIONAL", "minNotional": "10.0"},
        {
            "filterType": "PERCENT_PRICE_BY_SIDE",
            "askMultiplierUp": "5.0",
            "askMultiplierDown": "0.2",
        },
    ],
}


def test_v92_fee_netted_qty_from_fills_and_pre_entry_sl_survival() -> None:
    spec = parse_symbol_filters(_ETH_DOC)

    # (a) Base-asset commission dust subtracted before OCO
    fills = [{"commission": "0.00025", "commissionAsset": "ETH"}]
    net = compute_fee_netted_qty(spec, executed_qty=0.0200, fills=fills)
    assert float(net) == pytest.approx(0.0197)

    # Quote-asset commission does not reduce base qty
    fills_usdt = [{"commission": "0.05", "commissionAsset": "USDT"}]
    net_u = compute_fee_netted_qty(spec, executed_qty=0.0200, fills=fills_usdt)
    assert float(net_u) == pytest.approx(0.0200)

    # (b) Pre-entry SL survival rejects $10.50 order where SL value < $10.50 (minNotional * 1.05)
    ok_small, msg_small = check_pre_entry_sl_survival(
        spec, quote_usdt=10.50, entry_price=2500.0, stop_loss=2400.0
    )
    assert ok_small is False
    assert "Order too small for safe Stop-Loss" in msg_small

    # $25 micro order at $2500 with SL $2400 survives easily
    ok_micro, _ = check_pre_entry_sl_survival(
        spec, quote_usdt=25.0, entry_price=2500.0, stop_loss=2400.0
    )
    assert ok_micro is True


@pytest.mark.asyncio
async def test_v92_single_oco_micro_vs_split_2x_oco_and_testnet_book_ticker(
    tmp_path: Path,
) -> None:
    seen_oco_qtys: list[str] = []
    seen_book_ticker = False

    def handler(req: httpx.Request) -> httpx.Response:
        nonlocal seen_book_ticker
        path = req.url.path
        params = parse_qs(req.url.query.decode("utf-8"))
        if path == "/api/v3/time":
            return httpx.Response(200, json={"serverTime": 1735560000000})
        if path == "/api/v3/exchangeInfo":
            return httpx.Response(200, json={"symbols": [_ETH_DOC]})
        if path == "/api/v3/ticker/bookTicker":
            seen_book_ticker = True
            return httpx.Response(
                200, json={"symbol": "ETHUSDT", "bidPrice": "2499.50", "askPrice": "2500.50"}
            )
        if path == "/api/v3/ticker/price":
            return httpx.Response(200, json={"symbol": "ETHUSDT", "price": "2500.00"})
        if path == "/api/v3/account":
            return httpx.Response(
                200,
                json={
                    "balances": [
                        {"asset": "USDT", "free": "500.00", "locked": "0.00"},
                        {"asset": "ETH", "free": "0.5000", "locked": "0.00"},
                    ]
                },
            )
        if path == "/api/v3/order" and req.method == "POST":
            q = float(params["quoteOrderQty"][0])
            qty = q / 2500.0
            comm = qty * 0.001
            return httpx.Response(
                200,
                json={
                    "symbol": "ETHUSDT",
                    "orderId": 1001,
                    "status": "FILLED",
                    "executedQty": f"{qty:.6f}",
                    "cummulativeQuoteQty": f"{q:.2f}",
                    "fills": [{"commission": f"{comm:.6f}", "commissionAsset": "ETH"}],
                },
            )
        if path == "/api/v3/orderList/oco" and req.method == "POST":
            seen_oco_qtys.append(params["quantity"][0])
            return httpx.Response(200, json={"orderListId": 700 + len(seen_oco_qtys)})
        return httpx.Response(404)

    kb = KnowledgeBase(db_path=tmp_path / "p2_oco.db")
    broker = BinanceLiveSpotBroker(
        kb=kb,
        api_key="k",
        api_secret="s",
        mode="BINANCE_TESTNET",
        transport=httpx.MockTransport(handler),
    )

    # (c1) $18 micro order -> half-leg < $10.50 -> automatic SINGLE_OCO_MICRO
    r_micro = await broker.execute_spot_long(
        dossier_id="micro-18",
        symbol="ETH/USDT",
        quote_usdt=18.0,
        stop_loss=2450.0,
        take_profit_1=2550.0,
        take_profit_2=2625.0,
    )
    assert r_micro["ok"] is True
    assert r_micro["order_mode"] == "SINGLE_OCO_MICRO"
    assert r_micro["state_machine"] == "PROTECTED"
    assert seen_book_ticker is True
    assert len(seen_oco_qtys) == 1

    # (c2) $120 order -> both half-legs survive minNotional*1.05 -> SPLIT_2X_OCO
    seen_oco_qtys.clear()
    r_split = await broker.execute_spot_long(
        dossier_id="split-120",
        symbol="ETH/USDT",
        quote_usdt=120.0,
        stop_loss=2450.0,
        take_profit_1=2550.0,
        take_profit_2=2625.0,
    )
    assert r_split["ok"] is True
    assert r_split["order_mode"] == "SPLIT_2X_OCO"
    assert len(seen_oco_qtys) == 2


@pytest.mark.asyncio
async def test_v92_orphan_position_protector_recovers_crash_mid_order(tmp_path: Path) -> None:
    oco_placed = False

    def handler(req: httpx.Request) -> httpx.Response:
        nonlocal oco_placed
        path = req.url.path
        if path == "/api/v3/time":
            return httpx.Response(200, json={"serverTime": 1735560000000})
        if path == "/api/v3/exchangeInfo":
            return httpx.Response(200, json={"symbols": [_ETH_DOC]})
        if path == "/api/v3/ticker/price":
            return httpx.Response(200, json={"symbol": "ETHUSDT", "price": "2500.00"})
        if path == "/api/v3/account":
            return httpx.Response(
                200,
                json={"balances": [{"asset": "ETH", "free": "0.0200", "locked": "0.00"}]},
            )
        if path == "/api/v3/openOrders":
            return httpx.Response(200, json=[])
        if path == "/api/v3/orderList/oco" and req.method == "POST":
            oco_placed = True
            return httpx.Response(200, json={"orderListId": 999})
        return httpx.Response(404)

    kb = KnowledgeBase(db_path=tmp_path / "p2_orphan.db")
    # Simulate container crash right after ENTRY_FILLED before OCO attached
    kb.upsert_live_intent(
        client_order_id="aql_crash_001",
        dossier_id="crash-d1",
        symbol="ETH/USDT",
        mode="BINANCE_TESTNET",
        quote_order_qty=50.0,
        executed_qty=0.0200,
        avg_fill_price=2500.0,
        stop_loss=2450.0,
        take_profit_1=2550.0,
        take_profit_2=2625.0,
        status="ENTRY_FILLED",
        note="Simulated crash before OCO",
    )

    broker = BinanceLiveSpotBroker(
        kb=kb,
        api_key="k",
        api_secret="s",
        mode="BINANCE_TESTNET",
        transport=httpx.MockTransport(handler),
    )
    res = await broker.reconcile_positions()
    assert oco_placed is True
    assert res["orphans_recovered"] == 1
    active = kb.list_live_intents(status="OCO_ACTIVE")
    assert len(active) == 1
    assert active[0]["client_order_id"] == "aql_crash_001"
