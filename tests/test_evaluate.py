import pytest

from src import config, evaluate


def _row(stratum="typical", outcome="correct", citation_ok=True, reported=True):
    return {
        "ticker": "ACME",
        "stratum": stratum,
        "figure": "revenue",
        "outcome": outcome,
        "citation_ok": citation_ok,
        "reported": reported,
        "gt_value": 100.0,
        "extracted_value": 100.0,
    }


def test_classify_outcome_correct_within_tolerance():
    extraction = {"reported": True, "normalized_usd": 1001.0, "citation_ok": True}
    assert evaluate.classify_outcome(1000.0, extraction, tolerance=0.01) == "correct"


def test_classify_outcome_wrong_value_outside_tolerance():
    extraction = {"reported": True, "normalized_usd": 1200.0, "citation_ok": True}
    assert evaluate.classify_outcome(1000.0, extraction, tolerance=0.01) == "wrong_value"


def test_classify_outcome_missed_when_ground_truth_exists_but_not_reported():
    extraction = {"reported": False, "normalized_usd": 0.0, "citation_ok": True}
    assert evaluate.classify_outcome(1000.0, extraction, tolerance=0.01) == "missed"


def test_classify_outcome_missed_when_no_extraction_at_all():
    assert evaluate.classify_outcome(1000.0, None, tolerance=0.01) == "missed"


def test_classify_outcome_correct_absent_when_ground_truth_missing_and_not_reported():
    extraction = {"reported": False, "normalized_usd": 0.0, "citation_ok": True}
    assert evaluate.classify_outcome(None, extraction, tolerance=0.01) == "correct_absent"


def test_classify_outcome_unverifiable_when_ground_truth_missing_but_citation_backs_it_up():
    # The number really is in the filing (citation_ok) -- gt_value is only
    # missing because our XBRL tag mapping didn't resolve it, not because
    # the model invented something.
    extraction = {"reported": True, "normalized_usd": 500.0, "citation_ok": True}
    assert evaluate.classify_outcome(None, extraction, tolerance=0.01) == "unverifiable"


def test_classify_outcome_fabricated_when_ground_truth_missing_and_no_citation_backing():
    extraction = {"reported": True, "normalized_usd": 500.0, "citation_ok": False}
    assert evaluate.classify_outcome(None, extraction, tolerance=0.01) == "fabricated"


def test_classify_outcome_handles_zero_ground_truth():
    extraction = {"reported": True, "normalized_usd": 0.0, "citation_ok": True}
    assert evaluate.classify_outcome(0.0, extraction, tolerance=0.01) == "correct"
    extraction = {"reported": True, "normalized_usd": 5.0, "citation_ok": True}
    assert evaluate.classify_outcome(0.0, extraction, tolerance=0.01) == "wrong_value"


def test_compute_stratum_hard_when_fallback():
    assert evaluate.compute_stratum("fallback", "large") == "hard"


def test_compute_stratum_easy_when_both_headings_and_large():
    assert evaluate.compute_stratum("both_headings", "large") == "easy"


def test_compute_stratum_typical_when_both_headings_but_not_large():
    assert evaluate.compute_stratum("both_headings", "mid") == "typical"


def test_compute_stratum_typical_when_partial_headings_even_if_large():
    assert evaluate.compute_stratum("partial_headings", "large") == "typical"


def test_weighted_accuracy_combines_strata_by_given_mix():
    rows = (
        [_row(stratum="easy", outcome="correct")] * 8
        + [_row(stratum="easy", outcome="wrong_value")] * 2
        + [_row(stratum="hard", outcome="correct")] * 2
        + [_row(stratum="hard", outcome="missed")] * 8
    )
    # easy is 80% accurate, hard is 20% accurate.
    result = evaluate.weighted_accuracy(rows, {"easy": 0.5, "hard": 0.5})
    assert result == pytest.approx(0.5)


def test_weighted_accuracy_excludes_unverifiable_rows_from_denominator():
    rows = [_row(stratum="easy", outcome="correct")] * 9 + [_row(stratum="easy", outcome="unverifiable")] * 1
    # The one unverifiable row should drop out entirely, leaving 9/9 = 100%,
    # not get counted as a miss (9/10 = 90%).
    assert evaluate.weighted_accuracy(rows, {"easy": 1.0}) == pytest.approx(1.0)


def test_weighted_accuracy_ignores_strata_not_in_weights():
    rows = [_row(stratum="easy", outcome="correct")] * 10 + [_row(stratum="typical", outcome="missed")] * 10
    result = evaluate.weighted_accuracy(rows, {"easy": 1.0})
    assert result == pytest.approx(1.0)


def test_citation_validity_rate_only_counts_reported_figures():
    rows = [
        _row(reported=True, citation_ok=True),
        _row(reported=True, citation_ok=False),
        _row(reported=False, citation_ok=False),  # not reported -> excluded
    ]
    assert evaluate.citation_validity_rate(rows) == pytest.approx(0.5)


def test_compute_gates_reports_pass_and_fail(monkeypatch):
    monkeypatch.setattr(config, "CITATION_VALIDITY_GATE", 0.95)
    monkeypatch.setattr(config, "WEIGHTED_ACCURACY_GATE", 0.85)
    monkeypatch.setattr(config, "STRATUM_WEIGHTS", {"easy": 0.5, "typical": 0.5, "hard": 0.0})

    rows = (
        [_row(stratum="easy", outcome="correct", citation_ok=True)] * 9
        + [_row(stratum="typical", outcome="correct", citation_ok=True)] * 9
        + [_row(stratum="typical", outcome="fabricated", citation_ok=True, reported=True)] * 1
    )
    gates = evaluate.compute_gates(rows)

    assert gates["citation_validity"]["pass"] is True
    assert gates["weighted_accuracy_easy_typical"]["pass"] is True
    assert gates["zero_fabrication"]["pass"] is False
    assert gates["zero_fabrication"]["value"] == 1


def test_error_examples_groups_by_outcome_and_caps_examples():
    rows = [_row(outcome="missed")] * 5 + [_row(outcome="wrong_value")] * 1
    errors = evaluate.error_examples(rows, top_n=5, examples_per_type=2)

    assert errors[0]["outcome"] == "missed"
    assert errors[0]["count"] == 5
    assert len(errors[0]["examples"]) == 2  # capped even though 5 failed
    assert errors[1]["outcome"] == "wrong_value"
    assert errors[1]["count"] == 1


def test_error_examples_excludes_correct_outcomes():
    rows = [_row(outcome="correct")] * 5 + [_row(outcome="correct_absent")] * 5
    assert evaluate.error_examples(rows) == []


def test_error_examples_excludes_unverifiable_as_not_a_model_error():
    rows = [_row(outcome="unverifiable")] * 5
    assert evaluate.error_examples(rows) == []
