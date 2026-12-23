import json
from datetime import datetime, timezone

import pytest

from core.risk_engine import RiskConfigTamperError, RiskEngine


def test_risk_sizing_and_approval():
    engine = RiskEngine()
    verdict = engine.evaluate(
        equity_usd=10000.0,
        entry_price=100.0,
        stop_loss=95.0,
        take_profit=112.0,  # R:R = 12/5 = 2.4 >= 2.0
        spread_pct=0.0005,
        funding_rate=0.0001,
        requested_risk_pct=0.01,
        macro_event_override=False,
    )
    assert verdict.approved is True
    assert verdict.vetoes == []
    assert verdict.risk_amount_usd == 100.0
    assert verdict.position_qty == 20.0
    assert verdict.position_size_usd == 2000.0


def test_risk_hard_vetoes():
    engine = RiskEngine()
    # Low R:R, high spread, crowded funding, macro window
    verdict = engine.evaluate(
        equity_usd=10000.0,
        entry_price=100.0,
        stop_loss=95.0,
        take_profit=105.0,  # R:R = 1.0 < 2.0
        spread_pct=0.002,  # > 0.0012
        funding_rate=0.0008,  # > 0.0005
        macro_event_override=True,
    )
    assert verdict.approved is False
    assert "VETO_LOW_RR" in verdict.vetoes
    assert "VETO_HIGH_SPREAD" in verdict.vetoes
    assert "VETO_CROWDED_FUNDING" in verdict.vetoes
    assert "VETO_MACRO_WINDOW" in verdict.vetoes


def test_portfolio_heat_cap():
    engine = RiskEngine()
    verdict = engine.evaluate(
        equity_usd=10000.0,
        entry_price=100.0,
        stop_loss=95.0,
        take_profit=112.0,
        spread_pct=0.0005,
        current_open_risk_pct=0.02,
        requested_risk_pct=0.01,  # 0.02 + 0.01 = 0.03 > 0.025
        macro_event_override=False,
    )
    assert verdict.approved is False
    assert "VETO_PORTFOLIO_HEAT" in verdict.vetoes


def test_kill_switch_requires_typed_resume():
    engine = RiskEngine()
    engine.trigger_kill_switch("HARD")
    v1 = engine.evaluate(
        equity_usd=10000.0,
        entry_price=100.0,
        stop_loss=95.0,
        take_profit=112.0,
        spread_pct=0.0005,
        macro_event_override=False,
    )
    assert v1.approved is False
    assert "VETO_KILL_SWITCH" in v1.vetoes

    assert engine.resume_kill_switch("resume") is False
    assert engine.kill_switch_state == "HARD"
    assert engine.resume_kill_switch("RESUME") is True
    assert engine.kill_switch_state == "ACTIVE"


def test_sha256_tamper_fails_closed(tmp_path):
    limits_file = tmp_path / "risk_limits.json"
    sha_file = tmp_path / "risk_limits.sha256"
    limits_file.write_text(json.dumps({"mode": "demo_only"}), encoding="utf-8")
    sha_file.write_text("0" * 64 + "  risk_limits.json\n", encoding="utf-8")
    with pytest.raises(RiskConfigTamperError):
        RiskEngine(limits_path=limits_file, sha_path=sha_file)


def test_macro_calendar_window(tmp_path):
    cal = tmp_path / "events.json"
    cal.write_text(
        json.dumps(
            {
                "events": [
                    {
                        "name": "FOMC",
                        "impact": "HIGH",
                        "timestamp_utc": "2026-12-23T15:00:00Z",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    engine = RiskEngine(events_path=cal)
    active, name = engine.is_macro_window_active(
        datetime(2026, 12, 23, 14, 0, 0, tzinfo=timezone.utc)
    )
    assert active is True
    assert name == "FOMC"
