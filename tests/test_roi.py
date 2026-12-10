import pytest

from src import config, roi


def _row(
    ticker,
    stratum,
    confidence,
    schema_ok=True,
    scale_ok=True,
    citation_ok=True,
    sanity_ok=True,
    number_in_snippet_ok=True,
):
    return {
        "ticker": ticker,
        "figure": "revenue",
        "stratum": stratum,
        "confidence": confidence,
        "schema_ok": schema_ok,
        "scale_ok": scale_ok,
        "citation_ok": citation_ok,
        "sanity_ok": sanity_ok,
        "number_in_snippet_ok": number_in_snippet_ok,
    }


def test_per_filing_routing_counts_groups_by_ticker():
    rows = [
        _row("AAA", "easy", confidence=0.9),
        _row("AAA", "easy", confidence=0.2),  # flagged: low confidence
        _row("BBB", "hard", confidence=0.9),
    ]
    by_ticker = roi.per_filing_routing_counts(rows, threshold=0.5)

    assert by_ticker["AAA"] == {"stratum": "easy", "flagged": 1, "total": 2}
    assert by_ticker["BBB"] == {"stratum": "hard", "flagged": 0, "total": 1}


def test_per_filing_routing_counts_flags_failed_validation_regardless_of_confidence():
    rows = [_row("AAA", "easy", confidence=0.99, citation_ok=False)]
    by_ticker = roi.per_filing_routing_counts(rows, threshold=0.0)
    assert by_ticker["AAA"]["flagged"] == 1


def test_per_filing_routing_counts_flags_failed_sanity_check_regardless_of_confidence():
    rows = [_row("AAA", "easy", confidence=0.99, sanity_ok=False)]
    by_ticker = roi.per_filing_routing_counts(rows, threshold=0.0)
    assert by_ticker["AAA"]["flagged"] == 1


def test_per_filing_routing_counts_flags_number_not_in_snippet_regardless_of_confidence():
    rows = [_row("AAA", "easy", confidence=0.99, number_in_snippet_ok=False)]
    by_ticker = roi.per_filing_routing_counts(rows, threshold=0.0)
    assert by_ticker["AAA"]["flagged"] == 1


def test_stratum_roi_computes_time_and_dollars(monkeypatch):
    monkeypatch.setattr(config, "BASELINE_MINUTES_PER_FILING", {"easy": 20})
    monkeypatch.setattr(config, "REVIEW_MINUTES_PER_FLAGGED_FIGURE", 3.0)
    monkeypatch.setattr(config, "GLANCE_MINUTES_PER_AUTO_FIGURE", 0.5)
    monkeypatch.setattr(config, "PER_FILING_OVERHEAD_MINUTES", 2.0)
    monkeypatch.setattr(config, "ANALYST_HOURLY_RATE_USD", 60.0)

    by_ticker = {"AAA": {"stratum": "easy", "flagged": 2, "total": 5}}  # 2 flagged, 3 auto
    result = roi.stratum_roi(by_ticker, avg_cost_per_filing_usd=0.03)

    # new_time = 2 (overhead) + 2*3 (flagged) + 3*0.5 (auto) = 9.5 min
    assert result["easy"]["new_time_minutes"] == pytest.approx(9.5)
    # time_saved = 20 - 9.5 = 10.5 min
    assert result["easy"]["time_saved_minutes"] == pytest.approx(10.5)
    # dollars = 10.5/60 * 60 - 0.03 = 10.5 - 0.03
    assert result["easy"]["net_savings_usd"] == pytest.approx(10.5 - 0.03)


def test_weighted_roi_combines_strata_by_assumed_mix(monkeypatch):
    monkeypatch.setattr(config, "STRATUM_WEIGHTS", {"easy": 0.5, "hard": 0.5})
    stratum_results = {
        "easy": {"time_saved_minutes": 10.0, "net_savings_usd": 5.0},
        "hard": {"time_saved_minutes": 2.0, "net_savings_usd": 1.0},
    }
    weighted = roi.weighted_roi(stratum_results)
    assert weighted["weighted_time_saved_minutes"] == pytest.approx(6.0)
    assert weighted["weighted_net_savings_usd"] == pytest.approx(3.0)


def test_weighted_roi_ignores_strata_not_in_results(monkeypatch):
    monkeypatch.setattr(config, "STRATUM_WEIGHTS", {"easy": 0.5, "typical": 0.3, "hard": 0.2})
    stratum_results = {"easy": {"time_saved_minutes": 10.0, "net_savings_usd": 5.0}}
    weighted = roi.weighted_roi(stratum_results)
    # only "easy" present -> its own weight dominates once normalized
    assert weighted["weighted_time_saved_minutes"] == pytest.approx(10.0)


def test_sensitivity_table_varies_by_threshold(monkeypatch):
    monkeypatch.setattr(config, "BASELINE_MINUTES_PER_FILING", {"easy": 20})
    monkeypatch.setattr(config, "STRATUM_WEIGHTS", {"easy": 1.0})
    rows = [
        _row("AAA", "easy", confidence=0.3),
        _row("AAA", "easy", confidence=0.6),
        _row("AAA", "easy", confidence=0.9),
    ]
    table = roi.sensitivity_table(rows, thresholds=[0.0, 0.5, 1.0], avg_cost_per_filing_usd=0.03)
    # Higher threshold -> more flagged -> more review time -> less net savings.
    savings = [row["weighted_net_savings_usd"] for row in table]
    assert savings == sorted(savings, reverse=True)
