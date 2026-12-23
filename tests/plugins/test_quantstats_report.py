from plugins.quantstats_report.adapter import compute_performance_report


def test_quantstats_report_metrics():
    report = compute_performance_report([2.5, -1.0, 3.2, -0.8, 1.9])
    assert report["total_trades"] == 5
    assert report["win_rate_pct"] == 60.0
    assert report["max_drawdown_pct"] <= 0.0
    assert report["cumulative_return_pct"] > 0.0
