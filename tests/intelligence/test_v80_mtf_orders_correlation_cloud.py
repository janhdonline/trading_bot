from __future__ import annotations

import base64
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from connectors.integrations_store import IntegrationSettings, IntegrationsStore
from connectors.llm.universal_llm import LLMSettings, UniversalLLMClient, derive_fernet_key
from connectors.social.telegram_sync import TelegramSync
from core.db import db_session
from core.firestore_sync import FirestoreSync
from core.indicators import (
    compute_return_correlation,
    compute_volume_profile,
    detect_fvg_zones,
)
from core.registry import ModuleRegistry
from core.risk_engine import RiskEngine
from core.schemas import FactSheet, MarketSnapshot, OHLCVBar, PluginSignal, TradeDossier
from dashboard.api.app import create_app
from intelligence.ai_council import AICouncil
from intelligence.confluence_gate import ConfluenceGate, get_pair_edge_tier
from intelligence.knowledge_base import KnowledgeBase
from intelligence.paper_broker import PaperBroker
from plugins.market_structure.adapter import MarketStructurePlugin
from plugins.ta_indicators.adapter import TAIndicatorsPlugin


def utc_now() -> datetime:
    return datetime.now(UTC)


def _make_bars(
    prices: list[float],
    start_ts: int = 1_700_000_000_000,
    step_ms: int = 3_600_000,
    spread: float = 10.0,
) -> list[OHLCVBar]:
    bars: list[OHLCVBar] = []
    for i, c in enumerate(prices):
        o = prices[i - 1] if i > 0 else c
        hi = max(o, c) + spread
        lo = max(0.01, min(o, c) - spread)
        bars.append(
            OHLCVBar(
                timestamp=start_ts + i * step_ms,
                open=o,
                high=hi,
                low=lo,
                close=c,
                volume=1000.0 + (i % 7) * 150.0,
            )
        )
    return bars


def test_derive_fernet_key_and_cloud_state_restore(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("SETTINGS_MASTER_KEY", raising=False)
    monkeypatch.setenv("DASHBOARD_PASSWORD", "apex-cloud-secret-2026")

    k1 = derive_fernet_key()
    k2 = derive_fernet_key()
    assert k1 == k2
    Fernet(k1)  # Validates 32-byte urlsafe base64 Fernet key

    db1 = tmp_path / "inst1.db"
    kb1 = KnowledgeBase(db_path=db1)

    llm1 = UniversalLLMClient(config_path=tmp_path / "dir1" / "llm.json", state_store=kb1)
    llm1.save_and_reload(
        LLMSettings(provider="google_gemini", api_key="AIzaSyCloudPersist9988")
    )

    int1 = IntegrationsStore(config_path=tmp_path / "dir1" / "int.json", state_store=kb1)
    int1.save_and_reload(
        IntegrationSettings(
            exchange_provider="bybit_demo",
            bybit_api_key="BYBITKEY1234",
            telegram_bot_token="123456:ABCDEF",
            telegram_chat_id="777888",
        )
    )

    yaml1 = tmp_path / "dir1" / "modules.yaml"
    yaml1.parent.mkdir(parents=True, exist_ok=True)
    yaml1.write_text(
        "plugins:\n  ta_indicators:\n    enabled: true\n    weight: 0.25\n",
        encoding="utf-8",
    )
    reg1 = ModuleRegistry(modules_yaml=yaml1, state_store=kb1)
    reg1.set_plugin_weight("ta_indicators", 0.34)

    # Simulate Cloud Run cold-start with wiped local config files but restored SQLite system_state
    llm2 = UniversalLLMClient(config_path=tmp_path / "wiped" / "llm.json", state_store=kb1)
    assert llm2.settings.api_key == "AIzaSyCloudPersist9988"

    int2 = IntegrationsStore(config_path=tmp_path / "wiped" / "int.json", state_store=kb1)
    assert int2.settings.bybit_api_key == "BYBITKEY1234"
    assert int2.settings.telegram_chat_id == "777888"

    yaml2 = tmp_path / "wiped" / "modules.yaml"
    yaml2.parent.mkdir(parents=True, exist_ok=True)
    yaml2.write_text(
        "plugins:\n  ta_indicators:\n    enabled: true\n    weight: 0.20\n",
        encoding="utf-8",
    )
    reg2 = ModuleRegistry(modules_yaml=yaml2, state_store=kb1)
    assert reg2.load_config()["plugins"]["ta_indicators"]["weight"] == pytest.approx(0.34)

    # Verify FirestoreSync.restore_into_sqlite restores pending_orders & new v8 columns
    fs = FirestoreSync(project_id="test-proj")
    monkeypatch.setattr(FirestoreSync, "enabled", property(lambda _self: True))

    def _fake_list_docs(col: str, page_size: int = 300) -> list[dict[str, Any]]:
        if col == "system_state":
            return [
                {"key": "llm_config_enc", "value": kb1.get_system_state("llm_config_enc")},
            ]
        if col == "pending_orders":
            return [
                {
                    "id": "ord-cloud-1",
                    "symbol": "ETH/USDT",
                    "side": "LONG",
                    "trigger_condition": "BELOW",
                    "trigger_price": 2450.0,
                    "stop_loss": 2400.0,
                    "take_profit_1": 2500.0,
                    "take_profit_2": 2575.0,
                    "invalidation_price": 2400.0,
                    "equity_usd": 10000.0,
                    "risk_pct": 0.0075,
                    "status": "ARMED",
                    "note": "restored",
                    "created_at": utc_now().isoformat(),
                    "updated_at": utc_now().isoformat(),
                }
            ]
        return []

    monkeypatch.setattr(fs, "list_docs", _fake_list_docs)
    db2 = tmp_path / "cold_start.db"
    counts = fs.restore_into_sqlite(db2)
    assert counts["pending_orders"] == 1
    kb2 = KnowledgeBase(db_path=db2)
    assert len(kb2.list_pending_orders(status="ARMED")) == 1
    assert kb2.get_system_state("llm_config_enc") is not None


def test_volume_profile_fvg_and_72h_return_correlation() -> None:
    bars = _make_bars([100.0 + (i % 8) * 1.5 for i in range(60)], spread=1.0)
    vp = compute_volume_profile(bars, bins=24, value_area_pct=0.70)
    assert vp["val"] <= vp["poc"] <= vp["vah"]

    # Construct explicit 3-candle unmitigated BULL FVG: bar0.high=102 < bar2.low=106
    t0 = 1_700_000_000_000
    fvg_bars = [
        OHLCVBar(timestamp=t0, open=100, high=102, low=99, close=101, volume=1000),
        OHLCVBar(timestamp=t0 + 3600_000, open=101, high=108, low=101, close=107, volume=2500),
        OHLCVBar(timestamp=t0 + 7200_000, open=107, high=110, low=106, close=109, volume=1500),
        OHLCVBar(timestamp=t0 + 10800_000, open=109, high=111, low=107, close=110, volume=1200),
    ]
    zones = detect_fvg_zones(fvg_bars)
    assert len(zones) == 1
    assert zones[0]["type"] == "BULL"
    assert zones[0]["mid"] == pytest.approx(104.0)

    # Mitigate the gap by trading through midpoint (low=103 < 104)
    mitigated_bars = [
        *fvg_bars,
        OHLCVBar(timestamp=t0 + 14400_000, open=110, high=110, low=103, close=108, volume=1100),
    ]
    assert detect_fvg_zones(mitigated_bars) == []

    # 72h return correlation: exact +1.0 vs exact inverse -1.0
    p_a = [100.0]
    p_inv = [100.0]
    for i in range(1, 30):
        r = 0.02 if i % 2 == 1 else -0.01
        p_a.append(p_a[-1] * (1.0 + r))
        p_inv.append(p_inv[-1] * (1.0 - r))
    bars_a = _make_bars(p_a)
    bars_same = _make_bars([x * 2.0 for x in p_a])
    bars_inv = _make_bars(p_inv)
    assert compute_return_correlation(bars_a, bars_same) == pytest.approx(1.0, abs=1e-3)
    assert compute_return_correlation(bars_a, bars_inv) == pytest.approx(-1.0, abs=1e-3)


@pytest.mark.asyncio
async def test_4tf_structure_ta_and_symmetric_short_confluence_gate() -> None:
    p1h = [100.0 + i * 0.4 for i in range(90)]
    p1d = [80.0 + i * 0.5 for i in range(65)]
    px = p1h[-1]
    snap = MarketSnapshot(
        symbol="ETH/USDT",
        price=px,
        bid=px * 0.9999,
        ask=px * 1.0001,
        spread_pct=0.0002,
        ohlcv_15m=_make_bars(p1h[-60:], step_ms=900_000, spread=0.5),
        ohlcv=_make_bars(p1h, step_ms=3_600_000, spread=0.8),
        ohlcv_4h=_make_bars(p1h[-60:], step_ms=14_400_000, spread=1.5),
        ohlcv_1d=_make_bars(p1d, step_ms=86_400_000, spread=2.5),
    )

    ms_sig = await MarketStructurePlugin().analyze(snap)
    assert ms_sig.metrics["pdh"] is not None
    assert ms_sig.metrics["pdl"] is not None
    assert ms_sig.metrics["poc"] > 0

    ta_sig = await TAIndicatorsPlugin().analyze(snap)
    assert ta_sig.metrics["bias_1d"] in ("BULLISH", "BEARISH")
    assert "1d:" in ta_sig.summary

    # Symmetric BEARISH alignment at score=47.0 (was previously unreachable <=35.0)
    gate = ConfluenceGate(min_score=70.0, min_aligned_plugins=4)
    bear_sigs = [
        PluginSignal(
            module_id="ta_indicators",
            score=88.0,
            bias="BEARISH",
            metrics={"mtf_alignment": "ALIGNED_BEAR"},
        ),
        PluginSignal(module_id="orderflow_radar", score=86.0, bias="BEARISH"),
        PluginSignal(module_id="market_structure", score=47.0, bias="BEARISH"),
        PluginSignal(module_id="derivatives_radar", score=46.0, bias="BEARISH"),
        PluginSignal(module_id="macro_regime", score=82.0, bias="BEARISH"),
        PluginSignal(module_id="ml_regime_calibrator", score=80.0, bias="BEARISH"),
    ]
    res = gate.evaluate(bear_sigs, symbol="ETH/USDT")
    assert res.aligned_plugins == 6
    assert res.side == "SHORT"

    assert get_pair_edge_tier("ETH/USDT") == "TIER_1"
    assert get_pair_edge_tier("SUI/USDT") == "TIER_1"
    assert get_pair_edge_tier("DOGE/USDT") == "CAUTION"


@pytest.mark.asyncio
async def test_ai_council_live_rr_geometry_and_v8_prompt(tmp_path: Path) -> None:
    llm = UniversalLLMClient(
        config_path=tmp_path / "llm.json",
        master_key=Fernet.generate_key().decode(),
    )
    council = AICouncil(llm_client=llm, risk_engine=RiskEngine(), enforce_confluence_gate=True)
    fact = FactSheet(
        symbol="AVAX/USDT",
        price=35.0,
        atr_14=0.7,
        spread_pct=0.0002,
        funding_rate=0.0001,
        regime="UPTREND",
        confluence_score=89.0,
        aligned_plugins=5,
        total_plugins=6,
        mtf_alignment="ALIGNED_BULL",
        recommended_side="LONG",
        setup_grade="S+ ULTRA",
        pair_edge_tier="TIER_1",
        confluence_passed=True,
        volume_profile={"poc": 34.8, "vah": 35.4, "val": 34.2},
        btc_correlation=0.74,
        checklist_8pt=[{"label": f"S{i}", "ok": True, "detail": "ok"} for i in range(8)],
        plugin_signals=[
            PluginSignal(module_id="ta_indicators", score=90.0, bias="BULLISH", summary="Strong"),
            PluginSignal(module_id="orderflow_radar", score=88.0, bias="BULLISH", summary="Bid"),
        ],
    )
    dossier = await council.evaluate(fact, equity_usd=10000.0)
    assert dossier.verdict == "A+ BUY ZONE"
    assert dossier.risk_verdict.approved is True
    assert dossier.take_profit_2 is not None and dossier.take_profit_2 > dossier.take_profit_1
    assert dossier.rr_ratio == pytest.approx(2.5)
    assert dossier.empirical_edge.get("win_rate_pct") == pytest.approx(75.0)

    prompt = AICouncil.compile_google_ai_pro_prompt(fact, dossier)
    assert "ApexQuantLab v8.0" in prompt
    assert "POC $" in prompt
    assert "72H BTC CORR" in prompt
    assert "ARM @ TRIGGER" in prompt


def test_risk_engine_correlated_cluster_veto(tmp_path: Path) -> None:
    re = RiskEngine(db_path=tmp_path / "risk.db")
    # 0.85% existing BTC LONG + 0.85% requested ETH LONG = 1.70% (> 1.50% cluster cap at corr=0.90)
    vetoed = re.evaluate(
        equity_usd=10000.0,
        entry_price=2500.0,
        stop_loss=2450.0,
        take_profit=2625.0,
        spread_pct=0.0002,
        funding_rate=0.0001,
        side="LONG",
        symbol="ETH/USDT",
        current_open_risk_pct=0.0085,
        same_direction_risk_pct=0.0085,
        open_symbols=["BTC/USDT"],
        requested_risk_pct=0.0085,
        pair_correlations={"BTC/USDT": 0.90},
        open_same_side_risk_by_symbol={"BTC/USDT": 0.0085},
    )
    assert not vetoed.approved
    assert "VETO_HIGH_CORRELATION_CLUSTER" in vetoed.vetoes

    # Uncorrelated peer (corr=0.45) with same 0.85% + 0.85% risk passes
    ok = re.evaluate(
        equity_usd=10000.0,
        entry_price=2500.0,
        stop_loss=2450.0,
        take_profit=2625.0,
        spread_pct=0.0002,
        funding_rate=0.0001,
        side="LONG",
        symbol="ETH/USDT",
        current_open_risk_pct=0.0085,
        same_direction_risk_pct=0.0085,
        open_symbols=["BTC/USDT"],
        requested_risk_pct=0.0085,
        pair_correlations={"BTC/USDT": 0.45},
        open_same_side_risk_by_symbol={"BTC/USDT": 0.0085},
    )
    assert ok.approved


def test_paper_broker_fees_be_plus_utc_baseline_and_armed_orders(tmp_path: Path) -> None:
    db = tmp_path / "broker_v8.db"
    kb = KnowledgeBase(db_path=db)
    re = RiskEngine(db_path=db)
    broker = PaperBroker(
        kb=kb, risk_engine=re, starting_equity_usd=10000.0, fee_pct_per_side=0.0006
    )

    # 1. Armed order -> INVALIDATED when invalidation crossed first
    o_inv = kb.create_pending_order(
        symbol="BTC/USDT",
        side="LONG",
        trigger_price=49500.0,
        stop_loss=49000.0,
        take_profit_1=50000.0,
        take_profit_2=50750.0,
        current_price=50000.0,
        invalidation_price=49000.0,
        equity_usd=10000.0,
        risk_pct=0.005,
    )
    ev1 = broker.process_price_ticks({"BTC/USDT": 48950.0})["events"]
    assert any(
        e["event"] == "PENDING_ORDER_INVALIDATED" and e["order_id"] == o_inv["id"] for e in ev1
    )

    # 2. Armed order -> FILLED -> TP1 (50% + BE+ lock with fee deduction) -> TP2
    o_fill = kb.create_pending_order(
        symbol="ETH/USDT",
        side="LONG",
        trigger_price=2500.0,
        stop_loss=2450.0,
        take_profit_1=2550.0,
        take_profit_2=2625.0,
        current_price=2520.0,
        invalidation_price=2450.0,
        equity_usd=10000.0,
        risk_pct=0.005,
    )
    ev_fill = broker.process_price_ticks({"ETH/USDT": 2498.0})["events"]
    assert any(
        e["event"] == "PENDING_ORDER_FILLED" and e["order_id"] == o_fill["id"] for e in ev_fill
    )
    open_pos = kb.list_open_positions({"ETH/USDT": 2500.0})
    assert len(open_pos) == 1

    # Hit TP1 at 2550 -> 50% partial close with 6 bps fee + BE+ stop (> 2500)
    ev_tp1 = broker.process_price_ticks({"ETH/USDT": 2555.0})["events"]
    assert any(e["event"] == "TP1_PARTIAL_BREAKEVEN" for e in ev_tp1)
    pos_after_tp1 = kb.list_open_positions({"ETH/USDT": 2555.0})[0]
    assert pos_after_tp1["stop_loss"] > pos_after_tp1["entry_price"]
    assert pos_after_tp1["fees_paid_usd"] > 0

    # Hit TP2 at 2625 -> full close with fees paid
    ev_tp2 = broker.process_price_ticks({"ETH/USDT": 2630.0})["events"]
    assert any(e["event"] == "TP2_FULL_EXIT" for e in ev_tp2)
    assert kb.list_open_positions({}) == []
    acc = broker.account_summary({"ETH/USDT": 2630.0})
    assert acc["realized_pnl_usd"] > 0
    assert kb.get_system_state(f"daily_eq_baseline_{utc_now().date().isoformat()}") is not None

    # 3. Armed order -> EXPIRED after >24h TTL
    o_exp = kb.create_pending_order(
        symbol="SOL/USDT",
        side="LONG",
        trigger_price=140.0,
        stop_loss=136.0,
        take_profit_1=144.0,
        take_profit_2=150.0,
        current_price=145.0,
    )
    old_iso = (utc_now() - timedelta(hours=26)).isoformat()
    with db_session(db) as conn:
        conn.execute(
            "UPDATE pending_orders SET created_at = ? WHERE id = ?",
            (old_iso, o_exp["id"]),
        )
    ev_exp = broker.process_price_ticks({"SOL/USDT": 145.0})["events"]
    assert any(e["event"] == "PENDING_ORDER_EXPIRED" for e in ev_exp)

    # 4. Armed order -> CANCELED_VETO when kill-switch active at fill
    kb.create_pending_order(
        symbol="BNB/USDT",
        side="LONG",
        trigger_price=600.0,
        stop_loss=588.0,
        take_profit_1=612.0,
        take_profit_2=630.0,
        current_price=605.0,
    )
    re.trigger_kill_switch("SOFT")
    ev_veto = broker.process_price_ticks({"BNB/USDT": 599.0})["events"]
    assert any(e["event"] == "PENDING_ORDER_CANCELED_VETO" for e in ev_veto)


def test_unbiased_journal_outcomes_brier_calibration_and_plugin_attribution(
    tmp_path: Path,
) -> None:
    db = tmp_path / "journal_v8.db"
    kb = KnowledgeBase(db_path=db)

    # 1. Vetoed SHORT with confidence=0 -> price drops from 100 to 90 -> +10% directional outcome,
    #    but excluded from Brier calibration because confidence == 0
    vetoed_short = TradeDossier(
        dossier_id="d-veto-short",
        symbol="XRP/USDT",
        verdict="WAIT — NO CLEAR EDGE",
        side="SHORT",
        entry_price=100.0,
        stop_loss=103.0,
        take_profit_1=97.0,
        confidence=0,
    )
    kb.record_decision(
        vetoed_short,
        "DOWNTREND",
        status="REJECTED_SHADOW",
        plugin_signals=[
            PluginSignal(module_id="ta_indicators", score=88.0, bias="BEARISH"),
            PluginSignal(module_id="orderflow_radar", score=80.0, bias="BULLISH"),
        ],
    )

    # 2. Actionable LONG with confidence=80 -> price rises 100 -> 108 (+8%)
    good_long = TradeDossier(
        dossier_id="d-good-long",
        symbol="BTC/USDT",
        verdict="A+ BUY ZONE",
        side="LONG",
        entry_price=100.0,
        stop_loss=98.0,
        take_profit_1=102.0,
        confidence=80,
    )
    kb.record_decision(
        good_long,
        "UPTREND",
        status="APPROVED_DEMO",
        plugin_signals=[
            PluginSignal(module_id="ta_indicators", score=90.0, bias="BULLISH"),
            PluginSignal(module_id="orderflow_radar", score=70.0, bias="BEARISH"),
        ],
    )

    # 3. GEMINI_REVIEWED note row -> must NOT pollute calibration or attribution
    gem_note = TradeDossier(
        dossier_id="d-gem-note",
        symbol="BTC/USDT",
        verdict="A+ BUY ZONE",
        side="LONG",
        entry_price=100.0,
        stop_loss=98.0,
        take_profit_1=102.0,
        confidence=90,
    )
    kb.record_decision(gem_note, "UPTREND", status="GEMINI_REVIEWED")

    past_25h = (utc_now() - timedelta(hours=25)).isoformat()
    with db_session(db) as conn:
        conn.execute("UPDATE trade_journal SET created_at = ?", (past_25h,))

    updated = kb.evaluate_pending_outcomes({"XRP/USDT": 90.0, "BTC/USDT": 108.0})
    assert updated >= 2

    rows = {r["id"]: r for r in kb.list_journal(10)}
    assert rows["d-veto-short"]["outcome_24h_pct"] == pytest.approx(10.0)
    assert rows["d-good-long"]["outcome_24h_pct"] == pytest.approx(8.0)

    cal = kb.get_calibration_stats()
    assert cal["resolved_count"] == 1  # Excludes confidence=0 veto & GEMINI_REVIEWED
    assert cal["brier_score"] == pytest.approx(0.04, abs=1e-3)

    attr = {a["module_id"]: a for a in kb.get_plugin_attribution()}
    assert attr["ta_indicators"]["samples"] == 2
    assert attr["ta_indicators"]["hit_rate_pct"] == pytest.approx(100.0)
    assert attr["orderflow_radar"]["hit_rate_pct"] == pytest.approx(0.0)


def test_v80_api_10pair_scan_arm_orders_and_telegram_2way(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("SETTINGS_MASTER_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setenv("DASHBOARD_USERNAME", "admin")
    monkeypatch.setenv("DASHBOARD_PASSWORD", "v80-pass")
    monkeypatch.setenv("QUANT_DB_PATH", str(tmp_path / "api_v80.db"))
    monkeypatch.setenv("QUANT_ENABLE_BG_SYNC", "0")

    app = create_app(
        llm_cfg_path=tmp_path / "llm_enc.json",
        integrations_cfg_path=tmp_path / "int_enc.json",
    )
    client = TestClient(app)
    tok = base64.b64encode(b"admin:v80-pass").decode()
    hdrs = {"Authorization": f"Basic {tok}", "X-Requested-With": "quant-ui"}

    # 1. Health check v8.0.0+ + 10 WS pairs
    h = client.get("/api/health").json()
    assert h["version"] == "9.0.0"
    assert h["ws_pairs_count"] == 10

    # 2. Save LLM settings without SETTINGS_MASTER_KEY (PBKDF2 fallback)
    r_llm = client.post(
        "/api/settings/llm",
        headers=hdrs,
        json={"provider": "google_gemini", "api_key": "AIzaSyNoMasterKey1234"},
    )
    assert r_llm.status_code == 200
    assert r_llm.json()["api_key"].endswith("1234")

    # 3. 10-pair live scan
    r_scan = client.post("/api/scan-all", headers=hdrs, json={"scope": "all"})
    assert r_scan.status_code == 200
    assert r_scan.json()["scanned_count"] == 10

    # 4. State contains VP, FVG, correlations, pending_orders, plugin_attribution
    st = client.get("/api/state?symbol=ETH/USDT&timeframe=1h", headers=hdrs).json()
    assert "volume_profile" in st and st["volume_profile"]["poc"] > 0
    assert "peer_correlations" in st and "BTC/USDT" in st["peer_correlations"]
    assert "pending_orders" in st
    assert "plugin_attribution" in st

    cur_px = st["candles"][-1]["close"]
    trig = round(cur_px * 0.995, 2)
    sl = round(trig * 0.98, 2)
    dist = trig - sl
    tp1 = round(trig + dist * 1.0, 2)
    tp2 = round(trig + dist * 2.5, 2)

    # 5. Arm conditional trigger order -> list -> cancel
    r_arm = client.post(
        "/api/orders/arm",
        headers=hdrs,
        json={
            "symbol": "ETH/USDT",
            "side": "LONG",
            "trigger_price": trig,
            "stop_loss": sl,
            "take_profit_1": tp1,
            "take_profit_2": tp2,
            "equity_usd": 10000.0,
            "risk_pct": 0.0075,
        },
    )
    assert r_arm.status_code == 200
    oid = r_arm.json()["order"]["id"]
    assert r_arm.json()["order"]["trigger_condition"] == "BELOW"

    pending = client.get("/api/orders/pending", headers=hdrs).json()["orders"]
    assert any(o["id"] == oid and o["status"] == "ARMED" for o in pending)

    r_del = client.delete(f"/api/orders/{oid}", headers=hdrs)
    assert r_del.status_code == 200


@pytest.mark.asyncio
async def test_telegram_v80_commands_and_callback_execution(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tg = TelegramSync(bot_token="123:ABC", chat_id="999")
    sent_messages: list[str] = []

    async def _fake_send(text: str, reply_markup: dict[str, Any] | None = None) -> dict[str, Any]:
        sent_messages.append(text)
        return {"ok": True}

    monkeypatch.setattr(tg, "send_alert", _fake_send)

    async def _scan10() -> str:
        return "Scanned 10 pairs OK"

    decisions: list[tuple[str, str]] = []

    def _on_dec(act: str, did: str) -> str:
        decisions.append((act, did))
        return f"Opened Demo LONG BTC/USDT ({did})"

    for cmd in ("/scan10", "/orders", "/be"):
        res = await tg.handle_update(
            {"message": {"chat": {"id": "999"}, "text": cmd}},
            get_status_fn=lambda: "status",
            get_scan_fn=lambda: "scan",
            get_positions_fn=lambda: "pos",
            trigger_kill_fn=lambda: "kill",
            on_decision_fn=_on_dec,
            get_scan10_fn=_scan10,
            get_orders_fn=lambda: "1 armed order",
            lock_be_fn=lambda: "Locked 1 pos to BE+",
        )
        assert res["ok"] is True

    cb_res = await tg.handle_update(
        {
            "callback_query": {
                "id": "cb1",
                "data": "approve:dos-1234",
                "message": {"chat": {"id": "999"}},
            }
        },
        get_status_fn=lambda: "status",
        get_scan_fn=lambda: "scan",
        get_positions_fn=lambda: "pos",
        trigger_kill_fn=lambda: "kill",
        on_decision_fn=_on_dec,
    )
    assert cb_res["ok"] is True
    assert decisions == [("approve", "dos-1234")]
    assert any("Scanned 10 pairs OK" in m for m in sent_messages)
    assert any("1 armed order" in m for m in sent_messages)
    assert any("Locked 1 pos to BE+" in m for m in sent_messages)
