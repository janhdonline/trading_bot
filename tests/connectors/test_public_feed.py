import httpx
import pytest

from connectors.exchanges.public_feed import PublicMarketFeed


@pytest.mark.asyncio
async def test_public_feed_parses_klines_depth_aggtrades_cvd_and_funding():
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/v3/klines":
            rows = [
                [1700000000000 + i * 3600000, "100", "102", "99", "101", "50"]
                for i in range(5)
            ]
            return httpx.Response(200, json=rows, headers={"X-MBX-USED-WEIGHT-1M": "18"})
        if path == "/api/v3/depth":
            return httpx.Response(
                200,
                json={"bids": [["100.0", "10.0"]], "asks": [["101.0", "5.0"]]},
                headers={"X-MBX-USED-WEIGHT-1M": "20"},
            )
        if path == "/api/v3/aggTrades":
            # m=False -> taker buy (+10), m=True -> taker sell (-3) => CVD = +7.0
            return httpx.Response(
                200,
                json=[{"q": "10.0", "m": False}, {"q": "3.0", "m": True}],
                headers={"X-MBX-USED-WEIGHT-1M": "22"},
            )
        if path == "/v5/market/tickers":
            return httpx.Response(
                200,
                json={
                    "result": {
                        "list": [{"fundingRate": "0.00012", "openInterestValue": "5000"}]
                    }
                },
            )
        return httpx.Response(404)

    feed = PublicMarketFeed(transport=httpx.MockTransport(handler))
    bundle = await feed.fetch_live_bundle("BTC/USDT")
    snap = bundle["snapshot"]
    assert bundle["source"] == "live_binance_bybit_public"
    assert snap.cvd_delta == 7.0
    assert snap.orderbook_imbalance > 0
    assert snap.funding_rate == 0.00012
    assert feed.last_used_weight == 22
