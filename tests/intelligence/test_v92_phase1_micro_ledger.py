from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from core.firestore_sync import FirestoreSync
from dashboard.api.app import create_app
from intelligence.paper_broker import (
    apply_entry_friction,
    apply_exit_friction,
    evaluate_spread_fee_drag,
)


def test_v92_entry_exit_friction_and_spread_fee_drag_gate() -> None:
    # Entry: Best Ask + 0.05%, fallback last + 0.08%
    assert apply_entry_friction(100.0, best_ask=100.20, side="LONG") == pytest.approx(100.2501)
    assert apply_entry_friction(100.0, best_ask=None, side="LONG") == pytest.approx(100.08)
    # Exit: Best Bid - 0.05%, fallback last - 0.08%
    assert apply_exit_friction(100.0, best_bid=99.80, side="LONG") == pytest.approx(99.7501)
    assert apply_exit_friction(100.0, best_bid=None, side="LONG") == pytest.approx(99.92)

    # Spread > 0.15% blocked
    r_sp = evaluate_spread_fee_drag(
        entry_price=100.0, stop_loss=98.0, take_profit=105.0, spread_pct=0.0020
    )
    assert r_sp["ok"] is False
    assert any("spread" in w.lower() for w in r_sp["warnings"])

    # SL < 0.60% blocked
    r_sl = evaluate_spread_fee_drag(
        entry_price=100.0, stop_loss=99.60, take_profit=105.0, spread_pct=0.0005
    )
    assert r_sl["ok"] is False
    assert any("stop-loss" in w.lower() for w in r_sl["warnings"])

    # Round-trip fee (0.20%) > 15% of TP (1.0%) -> 20% > 15% blocked
    r_tp = evaluate_spread_fee_drag(
        entry_price=100.0, stop_loss=99.0, take_profit=101.0, spread_pct=0.0004
    )
    assert r_tp["ok"] is False
    assert any("round-trip fee" in w.lower() for w in r_tp["warnings"])

    # Clean setup passes
    r_ok = evaluate_spread_fee_drag(
        entry_price=100.0, stop_loss=98.0, take_profit=105.0, spread_pct=0.0005
    )
    assert r_ok["ok"] is True


def test_v92_atomic_50_reset_cash_reservation_and_idempotency(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DASHBOARD_PASSWORD", "apex-v92-strong-pass")
    monkeypatch.setenv("EXECUTION_MODE", "PAPER")

    db = tmp_path / "v92_p1.db"
    app = create_app(
        db_path=db,
        llm_cfg_path=tmp_path / "llm.json",
        integrations_cfg_path=tmp_path / "int.json",
        enable_background_sync=False,
    )
    auth = ("admin", "apex-v92-strong-pass")
    csrf = {"X-Requested-With": "quant-ui"}

    with TestClient(app) as client:
        # 1. Atomic $50 capital reset
        rr = client.post(
            "/api/paper/reset",
            json={"starting_capital_usd": 50.0},
            auth=auth,
            headers=csrf,
        )
        assert rr.status_code == 200
        body = rr.json()
        assert body["starting_capital_usd"] == 50.0
        assert body["kill_switch"] == "ACTIVE"
        assert body["account"]["available_cash_usd"] == 50.0
        assert body["account"]["daily_pnl_usd"] == 0.0

        # 2. Duplicate reset within 5s blocked by Idempotency Guard (409)
        rr_dup = client.post(
            "/api/paper/reset",
            json={"starting_capital_usd": 50.0},
            auth=auth,
            headers=csrf,
        )
        assert rr_dup.status_code == 409

        # 3. Open first $50-sized paper trade (1% risk with 1.2% SL -> ~$41.67 notional)
        r_open = client.post(
            "/api/paper/open",
            json={
                "symbol": "BTC/USDT",
                "side": "LONG",
                "entry_price": 50000.0,
                "stop_loss": 49400.0,
                "take_profit_1": 50600.0,
                "take_profit_2": 51500.0,
                "equity_usd": 50.0,
                "risk_pct": 0.01,
            },
            auth=auth,
            headers=csrf,
        )
        assert r_open.status_code == 200
        acc_after = r_open.json()["account"]
        assert acc_after["open_cost_usd"] > 35.0
        assert acc_after["available_cash_usd"] < 15.0

        # 4. Double-click duplicate open -> 409 Idempotency Guard
        r_dup = client.post(
            "/api/paper/open",
            json={
                "symbol": "BTC/USDT",
                "side": "LONG",
                "entry_price": 50000.0,
                "stop_loss": 49400.0,
                "take_profit_1": 50600.0,
                "take_profit_2": 51500.0,
                "equity_usd": 50.0,
                "risk_pct": 0.01,
            },
            auth=auth,
            headers=csrf,
        )
        assert r_dup.status_code == 409

        # 5. Second trade on ETH needing ~$41.67 when <$15 cash left -> blocked by Cash Reservation
        r_over = client.post(
            "/api/paper/open",
            json={
                "symbol": "ETH/USDT",
                "side": "LONG",
                "entry_price": 2500.0,
                "stop_loss": 2470.0,
                "take_profit_1": 2530.0,
                "take_profit_2": 2575.0,
                "equity_usd": 50.0,
                "risk_pct": 0.01,
            },
            auth=auth,
            headers=csrf,
        )
        assert r_over.status_code == 400
        assert "Insufficient available cash" in r_over.json()["detail"]

        # 6. Close position -> real 0.20% round-trip fee deducted & Gross vs Net PnL exposed
        pos_id = r_open.json()["position"]["id"]
        r_close = client.post(
            f"/api/positions/{pos_id}/close",
            auth=auth,
            headers=csrf,
        )
        assert r_close.status_code == 200
        acc_closed = r_close.json()["account"]
        assert acc_closed["fees_paid_usd"] > 0.0
        assert "gross_pnl_usd" in acc_closed
        assert "net_pnl_usd" in acc_closed


def test_v92_cloud_first_firestore_restore_lock(tmp_path: Path) -> None:
    fs = FirestoreSync(project_id="test-proj", database_id="test-db", require_restore_first=True)
    assert fs.enabled is True
    assert fs.restore_completed is False
    # Before restore completes, local empty DB MUST NOT overwrite cloud Firestore
    assert (
        fs.upsert_doc("system_state", "kill_switch", {"key": "kill_switch", "value": "ACTIVE"})
        is False
    )
