from src.validate import (
    check_citation,
    check_number_in_snippet,
    check_sanity,
    check_schema,
    check_scale_normalization,
    validate_extraction,
)


def _figure(**overrides):
    base = {
        "reported": True,
        "value_as_stated": 1000.0,
        "unit_as_stated": "USD millions",
        "normalized_usd": 1_000_000_000.0,
        "source_snippet": "Total revenue $1,000",
        "section_reference": "Consolidated Statements of Operations",
        "confidence": 0.9,
        "confidence_reason": "exact match",
    }
    base.update(overrides)
    return base


def test_scale_normalization_catches_wrong_multiplier():
    figure = _figure(normalized_usd=1_000_000.0)  # should be 1_000_000_000 for "millions"
    result = check_scale_normalization(figure)
    assert not result["ok"]


def test_scale_normalization_accepts_correct_conversion():
    result = check_scale_normalization(_figure())
    assert result["ok"]


def test_scale_normalization_skips_not_reported():
    result = check_scale_normalization(_figure(reported=False, value_as_stated=0, normalized_usd=0))
    assert result["ok"]


def test_scale_normalization_flags_unknown_unit():
    result = check_scale_normalization(_figure(unit_as_stated="euros"))
    assert not result["ok"]


def test_citation_check_passes_for_verbatim_snippet():
    source_text = "Some preamble.\nTotal revenue $1,000\nmore text."
    result = check_citation(_figure(), source_text)
    assert result["ok"]


def test_citation_check_fails_when_snippet_not_in_source():
    source_text = "Totally unrelated text with no overlap."
    result = check_citation(_figure(), source_text)
    assert not result["ok"]


def test_citation_check_tolerates_whitespace_differences():
    source_text = "Total   revenue\n$1,000"
    result = check_citation(_figure(), source_text)
    assert result["ok"]


def test_number_in_snippet_passes_for_plain_match():
    figure = _figure(value_as_stated=1000.0, source_snippet="Total revenue $1,000")
    assert check_number_in_snippet(figure)["ok"]


def test_number_in_snippet_handles_dollar_sign_and_commas():
    figure = _figure(value_as_stated=1234567.0, source_snippet="Net sales were $1,234,567 for the year")
    assert check_number_in_snippet(figure)["ok"]


def test_number_in_snippet_handles_parens_as_negative():
    figure = _figure(value_as_stated=-1234.0, source_snippet="Net loss of $(1,234) for the quarter")
    assert check_number_in_snippet(figure)["ok"]


def test_number_in_snippet_handles_decimals():
    figure = _figure(value_as_stated=1234.5, source_snippet="Revenue of $1,234.5 million")
    assert check_number_in_snippet(figure)["ok"]


def test_number_in_snippet_fails_when_value_not_present():
    figure = _figure(value_as_stated=1000.0, source_snippet="Total revenue $2,000")
    result = check_number_in_snippet(figure)
    assert not result["ok"]


def test_number_in_snippet_skips_not_reported():
    figure = _figure(reported=False, value_as_stated=0, normalized_usd=0, source_snippet="")
    assert check_number_in_snippet(figure)["ok"]


def test_schema_check_rejects_missing_field():
    figure = _figure()
    del figure["confidence"]
    result = check_schema(figure)
    assert not result["ok"]


def test_sanity_check_flags_cash_exceeding_assets():
    figures = {
        "revenue": _figure(),
        "net_income": _figure(),
        "total_assets": _figure(normalized_usd=500.0),
        "long_term_debt": _figure(reported=False, value_as_stated=0, normalized_usd=0),
        "cash": _figure(normalized_usd=1000.0),
    }
    failures = check_sanity(figures)
    failure = next(f for f in failures if f["check"] == "cash_lte_assets")
    assert sorted(failure["figures"]) == ["cash", "total_assets"]


def test_sanity_check_nonnegative_failure_implicates_only_that_figure():
    figures = {
        "revenue": _figure(normalized_usd=-1.0),
        "net_income": _figure(),
        "total_assets": _figure(normalized_usd=500.0),
        "long_term_debt": _figure(reported=False, value_as_stated=0, normalized_usd=0),
        "cash": _figure(normalized_usd=100.0),
    }
    failures = check_sanity(figures)
    failure = next(f for f in failures if f["check"] == "revenue_nonnegative")
    assert failure["figures"] == ["revenue"]


def test_sanity_check_passes_for_consistent_figures():
    figures = {
        "revenue": _figure(),
        "net_income": _figure(),
        "total_assets": _figure(normalized_usd=5_000_000_000.0),
        "long_term_debt": _figure(reported=False, value_as_stated=0, normalized_usd=0),
        "cash": _figure(normalized_usd=1_000_000_000.0),
    }
    assert check_sanity(figures) == []


def test_validate_extraction_end_to_end():
    figures = {
        "revenue": _figure(),
        "net_income": _figure(source_snippet="Net income $500", value_as_stated=500.0, normalized_usd=500_000_000.0),
        "total_assets": _figure(source_snippet="Total assets $9,000", value_as_stated=9000.0, normalized_usd=9_000_000_000.0),
        "long_term_debt": _figure(reported=False, value_as_stated=0, normalized_usd=0, source_snippet=""),
        "cash": _figure(source_snippet="Cash and cash equivalents $200", value_as_stated=200.0, normalized_usd=200_000_000.0),
    }
    source_text = (
        "Total revenue $1,000\nNet income $500\nTotal assets $9,000\n"
        "Cash and cash equivalents $200"
    )
    result = validate_extraction(figures, source_text)
    assert all(
        r["schema_ok"] and r["scale_ok"] and r["citation_ok"] and r["sanity_ok"] and r["number_in_snippet_ok"]
        for r in result["per_figure"].values()
    )
    assert result["sanity_failures"] == []


def test_validate_extraction_marks_sanity_ok_false_only_for_implicated_figures():
    figures = {
        "revenue": _figure(),
        "net_income": _figure(),
        "total_assets": _figure(normalized_usd=500.0),
        "long_term_debt": _figure(reported=False, value_as_stated=0, normalized_usd=0),
        "cash": _figure(normalized_usd=1000.0),  # cash > total_assets -> fails cash_lte_assets
    }
    source_text = "Total revenue $1,000"
    result = validate_extraction(figures, source_text)
    assert result["per_figure"]["cash"]["sanity_ok"] is False
    assert result["per_figure"]["total_assets"]["sanity_ok"] is False
    assert result["per_figure"]["revenue"]["sanity_ok"] is True
    assert result["per_figure"]["net_income"]["sanity_ok"] is True
    assert result["per_figure"]["long_term_debt"]["sanity_ok"] is True
