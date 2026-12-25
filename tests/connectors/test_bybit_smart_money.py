from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import pytest

from connectors.exchanges.public_feed import PublicMarketFeed
from core.firestore_sync import FirestoreSync, decode_fields, encode_fields
from core.risk_engine import RiskEngine
from intelligence.knowledge_base import KnowledgeBase


class _FakeResp:
    def __init__(self, status_code: int, payload: dict[str, Any]) -> None:
        self.status_code = status_code
        self._payload = payload

    def json(self) -> dict[str, Any]:
        return self._payload


@pytest.mark.asyncio
async def test_bybit_smart_money_fetches_oi_delta_and_retail_ratio() -> None:
    sample_klines = [
        [1_700_000_000_000 + i * 3_600_000, "100", "101", "99", "100.5", "50"]
        for i in range(5)
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/api/v3/klines"):
            return httpx.Response(200, json=sample_klines)
        if path.endswith("/api/v3/depth"):
            return httpx.Response(
                200, json={"bids": [["100.4", "10"]], "asks": [["100.6", "8"]]}
            )
        if path.endswith("/api/v3/aggTrades"):
            return httpx.Response(200, json=[{"q": "5.0", "m": False}])
        if path.endswith("/v5/market/tickers"):
            return httpx.Response(
                200,
                json={"result": {"list": [{"fundingRate": "0.0001", "openInterest": "105000"}]}},
            )
        if path.endswith("/v5/market/open-interest"):
            return httpx.Response(
                200,
                json={
                    "retCode": 0,
                    "result": {
                        "list": [
                            {"openInterest": "105000.0"},
                            {"openInterest": "100000.0"},
                        ]
                    },
                },
            )
        if path.endswith("/v5/market/account-ratio"):
            return httpx.Response(
                200,
                json={
                    "retCode": 0,
                    "result": {"list": [{"buyRatio": "0.684", "sellRatio": "0.316"}]},
                },
            )
        return httpx.Response(404, json={})

    feed = PublicMarketFeed(transport=httpx.MockTransport(handler))
    bundle = await feed.fetch_live_bundle("BTC/USDT")
    assert bundle["oi_delta_pct"] == pytest.approx(0.05, rel=1e-4)
    assert bundle["retail_long_ratio"] == pytest.approx(0.684, rel=1e-4)


def test_firestore_sync_encode_decode_and_cold_start_restore(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store: dict[str, dict[str, dict[str, Any]]] = {
        "system_state": {},
        "demo_positions": {},
        "trade_journal": {},
    }

    def fake_patch(
        self: Any,
        url: str,
        headers: dict[str, str] | None = None,
        json: dict[str, Any] | None = None,
    ) -> _FakeResp:
        parts = url.split("/documents/")[-1].split("/")
        col, doc_id = parts[0], parts[1]
        store.setdefault(col, {})[doc_id] = (json or {}).get("fields", {})
        return _FakeResp(200, {"name": url})

    def fake_get(
        self: Any,
        url: str,
        headers: dict[str, str] | None = None,
        params: dict[str, Any] | None = None,
    ) -> _FakeResp:
        col = url.split("/documents/")[-1]
        docs = [{"fields": f} for f in store.get(col, {}).values()]
        return _FakeResp(200, {"documents": docs})

    monkeypatch.setenv("FIRESTORE_ACCESS_TOKEN", "test-token")
    monkeypatch.setattr(httpx.Client, "patch", fake_patch)
    monkeypatch.setattr(httpx.Client, "get", fake_get)

    sample = {"id": "p1", "price": 95000.5, "qty": 2, "ok": True, "note": None}
    assert decode_fields(encode_fields(sample)) == sample

    sync = FirestoreSync(project_id="demo-proj", database_id="apex-quant-db")
    assert sync.enabled is True

    db1 = tmp_path / "cold1.db"
    re1 = RiskEngine(db_path=db1, firestore_sync=sync)
    re1.trigger_kill_switch("SOFT")
    kb1 = KnowledgeBase(db_path=db1, firestore_sync=sync)
    kb1.open_demo_position(
        position_id="pos-cloud-1",
        symbol="BTC/USDT",
        entry_price=90000.0,
        stop_loss=88000.0,
        take_profit_1=93000.0,
        qty=0.05,
        notional_usd=4500.0,
        risk_usd=100.0,
        risk_pct=0.01,
        side="LONG",
    )

    # Simulate fresh Cloud Run container with empty local SQLite
    db2 = tmp_path / "cold2.db"
    restored = sync.restore_into_sqlite(db2)
    assert restored["system_state"] == 1
    assert restored["demo_positions"] == 1

    re2 = RiskEngine(db_path=db2, firestore_sync=sync)
    assert re2.kill_switch_state == "SOFT"
    kb2 = KnowledgeBase(db_path=db2, firestore_sync=sync)
    open_pos = kb2.list_open_positions({"BTC/USDT": 91000.0})
    assert len(open_pos) == 1
    assert open_pos[0]["id"] == "pos-cloud-1"
