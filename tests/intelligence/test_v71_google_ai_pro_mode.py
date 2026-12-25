from __future__ import annotations

import base64

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from connectors.llm.universal_llm import PROVIDER_PRESETS, UniversalLLMClient
from core.risk_engine import RiskEngine
from core.schemas import FactSheet
from dashboard.api.app import create_app
from intelligence.ai_council import AICouncil


def _sample_fact(confluence_passed: bool = False) -> FactSheet:
    return FactSheet(
        symbol="ETH/USDT",
        price=3200.0,
        atr_14=38.0,
        spread_pct=0.0004,
        rr_ratio=2.4,
        orderbook_imbalance=0.22,
        cvd_delta=14.5,
        funding_rate=0.0001,
        oi_delta_pct=0.015,
        retail_long_ratio=0.52,
        exchange_basis_pct=0.0008,
        mtf_alignment="ALIGNED_BULL",
        btc_macro_bias="BULLISH",
        confluence_score=89.0 if confluence_passed else 62.0,
        confluence_passed=confluence_passed,
        recommended_side="LONG",
        setup_grade="S+ ULTRA" if confluence_passed else "WATCHLIST",
        pair_edge_tier="TIER_1",
        trigger_price=3215.0,
        trigger_distance_pct=0.47,
        trigger_plan="Wait for 1h close above $3,215 with Vol >= 1.1x MA20.",
        checklist_8pt=[
            {"id": "trend", "label": "1. 4H/1H Trend", "ok": True, "detail": "ALIGNED_BULL"},
            {"id": "btc", "label": "2. BTC Leader", "ok": True, "detail": "BULLISH"},
            {"id": "vol", "label": "3. Volume Surge", "ok": confluence_passed, "detail": "1.25x"},
            {"id": "sweep", "label": "4. Liquidity Sweep", "ok": True, "detail": "Swept low"},
            {"id": "l2", "label": "5. L2 Orderflow", "ok": True, "detail": "+22.0%"},
            {"id": "retail", "label": "6. Smart Money", "ok": True, "detail": "Retail 52%"},
            {"id": "basis", "label": "7. Cross-Exchange Basis", "ok": True, "detail": "+0.08%"},
            {"id": "macro", "label": "8. Macro Veto Clear", "ok": True, "detail": "No FOMC/CPI"},
        ],
    )


@pytest.mark.asyncio
async def test_zero_api_council_populates_quant_debate_for_abstained_and_passed(tmp_path):
    master_key = Fernet.generate_key().decode()
    llm = UniversalLLMClient(config_path=tmp_path / "llm.json", master_key=master_key)
    council = AICouncil(llm_client=llm, risk_engine=RiskEngine(), enforce_confluence_gate=True)

    # Path 1: Confluence abstained still gets deterministic 3-pt Bull & Bear debate
    dossier_abstain = await council.evaluate(_sample_fact(confluence_passed=False))
    assert dossier_abstain.ai_status == "CONFLUENCE_ABSTAINED"
    assert dossier_abstain.bull_case is not None
    assert dossier_abstain.bear_case is not None
    assert len(dossier_abstain.bull_case.arguments) == 3
    assert len(dossier_abstain.bear_case.arguments) == 3
    assert "SL $" in dossier_abstain.bull_case.change_of_mind_condition

    # Path 2: Confluence passed with 0 API keys still gets deterministic 3-pt Bull & Bear debate
    dossier_zero = await council.evaluate(_sample_fact(confluence_passed=True))
    assert dossier_zero.ai_status == "UNCONFIGURED_SAFE_HOLD"
    assert dossier_zero.bull_case is not None
    assert dossier_zero.bear_case is not None
    assert len(dossier_zero.bull_case.arguments) == 3
    assert len(dossier_zero.bear_case.arguments) == 3


@pytest.mark.asyncio
async def test_compile_google_ai_pro_prompt_contains_8pt_shield_and_levels(tmp_path):
    master_key = Fernet.generate_key().decode()
    llm = UniversalLLMClient(config_path=tmp_path / "llm.json", master_key=master_key)
    council = AICouncil(llm_client=llm, risk_engine=RiskEngine(), enforce_confluence_gate=True)
    fact = _sample_fact(confluence_passed=True)
    dossier = await council.evaluate(fact)

    prompt = AICouncil.compile_google_ai_pro_prompt(fact, dossier)
    assert "ETH/USDT" in prompt
    assert "8-POINT SHIELD (8/8 PASSED)" in prompt
    assert "TP1 (1.0R BE)" in prompt
    assert "Bin/Byb Basis=" in prompt
    assert "Final Decision: GO LONG / GO SHORT / WAIT / TRAP" in prompt


def test_google_gemini_default_preset_and_env_key_fallback(tmp_path, monkeypatch):
    master_key = Fernet.generate_key().decode()
    assert PROVIDER_PRESETS["google_gemini"] == (
        "https://generativelanguage.googleapis.com/v1beta/openai"
    )

    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    c_no_key = UniversalLLMClient(config_path=tmp_path / "llm1.json", master_key=master_key)
    assert c_no_key.settings.provider == "google_gemini"
    assert c_no_key.settings.tier1_model == "gemini-4-hydrogen"
    assert c_no_key.status == "UNCONFIGURED_SAFE_HOLD"

    monkeypatch.setenv("GEMINI_API_KEY", "AIzaSyTestFallbackKey987654")
    c_env_key = UniversalLLMClient(config_path=tmp_path / "llm2.json", master_key=master_key)
    assert c_env_key.status == "ACTIVE"
    assert c_env_key.get_masked_settings()["api_key"].endswith("7654")


def test_v71_api_dossier_prompt_and_gemini_note_endpoints(tmp_path, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setenv("DASHBOARD_USERNAME", "admin")
    monkeypatch.setenv("DASHBOARD_PASSWORD", "test-pass")
    monkeypatch.setenv("QUANT_DB_PATH", str(tmp_path / "v71.db"))
    monkeypatch.setenv("QUANT_ENABLE_BG_SYNC", "0")

    app = create_app()
    client = TestClient(app)
    token = base64.b64encode(b"admin:test-pass").decode()
    auth = {"Authorization": f"Basic {token}", "X-Requested-With": "quant-ui"}

    st = client.get("/api/state", headers=auth)
    assert st.status_code == 200
    body = st.json()
    assert body["version"].startswith("7.")
    assert body["ai_mode"] == "ZERO_API_QUANT_PRO"

    # Analyze then fetch Gemini Pro prompt
    an = client.post("/api/analyze", headers=auth, json={"symbol": "BTC/USDT"})
    assert an.status_code == 200
    assert an.json()["dossier"]["bull_case"] is not None
    assert an.json()["dossier"]["bear_case"] is not None

    pr = client.get("/api/dossier-prompt?symbol=BTC/USDT", headers=auth)
    assert pr.status_code == 200
    pdata = pr.json()
    assert pdata["symbol"] == "BTC/USDT"
    assert "8-POINT SHIELD" in pdata["prompt_text"]
    assert pdata["gemini_app_url"] == "https://gemini.google.com/app"
    assert pdata["ai_studio_url"] == "https://aistudio.google.com/prompts/new_chat"

    # Save Gemini Pro second opinion note
    sv = client.post(
        "/api/dossier/gemini-note",
        headers=auth,
        json={"verdict_note": "WAIT: Wait for 1h close above trigger with volume."},
    )
    assert sv.status_code == 200
    sv_data = sv.json()
    assert sv_data["ok"] is True
    assert isinstance(sv_data["record_id"], str) and len(sv_data["record_id"]) > 0
    assert "WAIT:" in sv_data["note"]

    # Verify it appears in journal
    st2 = client.get("/api/state", headers=auth).json()
    assert any(j["status"] == "GEMINI_REVIEWED" for j in st2["journal"])
