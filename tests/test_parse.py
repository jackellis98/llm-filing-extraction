from src.parse import find_financial_statements_section, html_to_lines


def _doc(toc_entry, real_heading, body_with_dollar, notes_heading="Notes to Consolidated Financial Statements"):
    toc_filler = [f"toc filler {i}" for i in range(25)]  # push real $ data outside the TOC's lookahead window
    lines = [
        "36",
        toc_entry,
        "37",
        *toc_filler,
        "Company Name",
        real_heading,
        *body_with_dollar,
        notes_heading,
        "Note 1 -",
        "Summary of accounting policies",
    ]
    return lines


def test_skips_table_of_contents_entry_and_finds_real_heading():
    lines = _doc(
        toc_entry="CONSOLIDATED BALANCE SHEETS",
        real_heading="CONSOLIDATED BALANCE SHEETS",
        body_with_dollar=["Assets", "Cash and cash equivalents", "$", "1,000"],
    )
    result = find_financial_statements_section(lines)
    assert result["found"]
    assert "Assets" in result["text"]
    assert lines[result["start_line"]] == "CONSOLIDATED BALANCE SHEETS"
    assert result["start_line"] > 3


def test_rejects_md_a_mention_too_far_from_notes_marker():
    # An MD&A commentary table using the same heading text, far from any
    # "Notes to..." marker, should not be picked as the start.
    far_mda_mention = ["CONSOLIDATED BALANCE SHEETS", "some discussion", "$", "42"]
    padding = [f"line {i}" for i in range(3000)]
    real_section = ["CONSOLIDATED BALANCE SHEETS", "Assets", "$", "1,000"]
    lines = far_mda_mention + padding + real_section + ["Notes to Consolidated Financial Statements"]
    result = find_financial_statements_section(lines)
    assert result["found"]
    assert result["start_line"] > len(far_mda_mention) + len(padding) - 1


def test_handles_heading_wrapped_across_two_lines():
    # Heading split "BALANCE" / "SHEETS" across two HTML lines, as in
    # Microsoft's filing.
    toc_filler = [f"toc filler {i}" for i in range(25)]
    lines = [
        "36",
        "BALANCE SHEETS",
        "37",
        *toc_filler,
        "Company Name",
        "BALANCE",
        "SHEETS",
        "Assets",
        "Cash",
        "$",
        "500",
        "Notes to Financial Statements",
    ]
    result = find_financial_statements_section(lines)
    assert result["found"]
    assert lines[result["start_line"]] == "BALANCE"


def test_falls_back_to_window_before_notes_when_no_heading_matches():
    # Caterpillar-style filers caption statements "Statement 1" etc. instead
    # of by name -- no START pattern will match, but we should still return
    # the content immediately preceding the notes marker.
    lines = ["Statement 1", "Net sales", "$", "1,000"] + ["Notes to Consolidated Financial Statements"]
    result = find_financial_statements_section(lines)
    assert result["found"]
    assert "Net sales" in result["text"]
    assert result["method"] == "fallback"


def test_concatenates_income_statement_and_balance_sheet_when_far_apart():
    income_section = ["CONSOLIDATED STATEMENTS OF OPERATIONS", "Revenue", "$", "1,000"]
    gap = [f"equity/comprehensive income filler {i}" for i in range(50)]
    balance_section = ["CONSOLIDATED BALANCE SHEETS", "Total assets", "$", "9,000"]
    lines = income_section + gap + balance_section + ["Notes to Consolidated Financial Statements"]
    result = find_financial_statements_section(lines)
    assert result["found"]
    assert "Revenue" in result["text"]
    assert "Total assets" in result["text"]
    assert result["method"] == "both_headings"


def test_method_is_partial_when_only_one_heading_matches():
    income_section = ["CONSOLIDATED STATEMENTS OF OPERATIONS", "Revenue", "$", "1,000"]
    lines = income_section + ["Notes to Consolidated Financial Statements"]
    result = find_financial_statements_section(lines)
    assert result["found"]
    assert result["method"] == "partial_headings"


def test_not_found_when_no_notes_marker_anywhere():
    lines = ["CONSOLIDATED BALANCE SHEETS", "Assets", "$", "1,000"]
    result = find_financial_statements_section(lines)
    assert not result["found"]


def test_html_to_lines_normalizes_non_breaking_space():
    html = "<p>NOTES&nbsp;TO CONSOLIDATED FINANCIAL STATEMENTS</p>"
    lines = html_to_lines(html)
    assert lines == ["NOTES TO CONSOLIDATED FINANCIAL STATEMENTS"]
