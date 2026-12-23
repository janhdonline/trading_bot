import pytest
from pydantic import ValidationError

from core.schemas import CouncilSide, MarketSnapshot, TradeDossier


def test_market_snapshot_valid():
    snap = MarketSnapshot(
        symbol="BTC/USDT",
        price=95000.0,
        bid=94995.0,
        ask=95005.0,
        spread_pct=0.0001,
    )
    assert snap.symbol == "BTC/USDT"
    assert snap.price == 95000.0


def test_council_side_requires_change_of_mind_and_three_args():
    with pytest.raises(ValidationError):
        CouncilSide(
            stance="BULL",
            arguments=["arg1", "arg2"],  # only 2 args
            change_of_mind_condition="Close below 90k",
        )

    valid = CouncilSide(
        stance="BEAR",
        arguments=["Resistance at 96k", "Funding elevated", "RSI overbought"],
        change_of_mind_condition="4h candle closes above 97k with rising spot volume",
    )
    assert len(valid.arguments) == 3


def test_trade_dossier_default_wait():
    dossier = TradeDossier(symbol="BTC/USDT")
    assert dossier.verdict == "WAIT — NO CLEAR EDGE"
    assert dossier.ai_status == "UNCONFIGURED_SAFE_HOLD"
