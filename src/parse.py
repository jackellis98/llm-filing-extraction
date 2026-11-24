"""Locates the financial-statements section of a 10-K so we send the LLM a
few thousand tokens of relevant text instead of the whole 150-400K token
filing. Keeps page/section markers for citation checking in validate.py.

Filers are inconsistent about how they caption these statements -- case
varies (all-caps vs sentence-case), the "Consolidated" prefix is sometimes
dropped, and a heading is occasionally wrapped across two HTML lines (e.g.
Microsoft: "BALANCE" / "SHEETS"). The same heading text also shows up in
three places that aren't the real statement: the table of contents, MD&A
commentary tables that discuss the same figures ahead of the real statements
(e.g. JPMorgan's "Consolidated Balance Sheets Analysis"), and note-level
sub-tables deep in the footnotes. A nearby '$' rules out the TOC (no numbers
there) but not the other two, since both have dollar figures nearby too.

What distinguishes the real statements: they always sit within a few
thousand lines *before* the "Notes to Consolidated Financial Statements"
header, whereas an MD&A mention is typically much further away and a
note-level sub-table comes *after* that header. So a candidate heading only
counts if some "Notes to..." marker follows within PROXIMITY_TO_NOTES_MARKER
lines.

The income statement and balance sheet are searched for *independently* and
their windows concatenated, rather than taking one contiguous slice from
whichever heading is found first: a single window sometimes captures one
statement but runs out of room (or skips past) the other, since filers vary
in how much separates them (comprehensive income, equity statements, etc.)."""

import re

from bs4 import BeautifulSoup

INCOME_STATEMENT_PATTERNS = [
    re.compile(r"^(CONSOLIDATED\s+)?STATEMENTS? OF (OPERATIONS|INCOME)\b", re.IGNORECASE),
]
BALANCE_SHEET_PATTERNS = [
    re.compile(r"^(CONSOLIDATED\s+)?(BALANCE SHEETS?|STATEMENTS? OF FINANCIAL POSITION)\b", re.IGNORECASE),
]
END_PATTERNS = [
    # Anchored to the section header itself, not the "See accompanying
    # Notes to Consolidated Financial Statements." footer that recurs after
    # every individual statement.
    re.compile(r"^notes to (the )?(consolidated )?financial statements\.?$", re.IGNORECASE),
]
# How many lines after a candidate heading to look for a '$' before trusting
# it's a real table rather than a bare table-of-contents reference.
LOOKAHEAD_FOR_DOLLAR_SIGN = 20
# A real statement heading must have a "Notes to..." marker within this many
# lines after it -- filters out MD&A mentions, which sit much further away.
PROXIMITY_TO_NOTES_MARKER = 2500
# Cost-control cap on each statement's own slice.
MAX_LINES_PER_STATEMENT = 900
# Fallback window size when no heading matches at all (e.g. Caterpillar
# captions its statements "Statement 1", "Statement 2", ... instead of by
# name) but a "Notes to Consolidated Financial Statements" marker does
# appear -- walk back from it instead of giving up.
FALLBACK_LINES_BEFORE_NOTES = 900


def html_to_lines(html: str) -> list[str]:
    soup = BeautifulSoup(html, "html.parser")
    # SEC filings render &nbsp; as U+00A0, which a literal space in a regex
    # won't match -- normalize before line-splitting.
    text = soup.get_text("\n").replace("\xa0", " ")
    return [line.strip() for line in text.split("\n") if line.strip()]


def _is_real_heading(lines: list[str], index: int) -> bool:
    lookahead = lines[index + 1 : index + 1 + LOOKAHEAD_FOR_DOLLAR_SIGN]
    return any("$" in line for line in lookahead)


def _matches(lines: list[str], index: int, patterns: list[re.Pattern]) -> bool:
    # Some filers (e.g. Microsoft) wrap a heading like "BALANCE SHEETS"
    # across two lines in the HTML ("BALANCE" / "SHEETS"); check the single
    # line and the line joined with its successor.
    if any(p.match(lines[index]) for p in patterns):
        return True
    if index + 1 < len(lines):
        joined = f"{lines[index]} {lines[index + 1]}"
        return any(p.match(joined) for p in patterns)
    return False


def _all_end_marker_indices(lines: list[str]) -> list[int]:
    return [i for i, line in enumerate(lines) if any(p.search(line) for p in END_PATTERNS)]


def _has_nearby_end_marker(index: int, end_markers: list[int]) -> bool:
    return any(0 < marker - index <= PROXIMITY_TO_NOTES_MARKER for marker in end_markers)


def _find_statement_start(lines: list[str], patterns: list[re.Pattern], end_markers: list[int]) -> int | None:
    return next(
        (
            i
            for i in range(len(lines))
            if _matches(lines, i, patterns) and _is_real_heading(lines, i) and _has_nearby_end_marker(i, end_markers)
        ),
        None,
    )


def find_financial_statements_section(lines: list[str]) -> dict:
    """Returns {"text": str, "start_line": int, "end_line": int, "found": bool,
    "method": str}. Line numbers mark the overall span covered (for
    citation-range checks); `text` may skip lines in the middle where the two
    statements' windows don't touch.

    `method` records how the section was located -- used downstream (see
    src/evaluate.py) as a difficulty signal, since a filing that needed the
    blind fallback is a messier/less-standardized filing than one where both
    captions matched cleanly:
      "both_headings": income statement and balance sheet both matched by
        caption -- the clean case.
      "partial_headings": only one of the two matched by caption.
      "fallback": neither matched (e.g. Caterpillar's "Statement 1/2/3"
        convention) -- walked back from the notes marker instead.
    """
    end_markers = _all_end_marker_indices(lines)
    if not end_markers:
        return {"text": "", "start_line": -1, "end_line": -1, "found": False, "method": "fallback"}

    income_start = _find_statement_start(lines, INCOME_STATEMENT_PATTERNS, end_markers)
    balance_start = _find_statement_start(lines, BALANCE_SHEET_PATTERNS, end_markers)

    starts = sorted(s for s in (income_start, balance_start) if s is not None)
    if not starts:
        # Neither heading matched (e.g. Caterpillar's "Statement 1/2/3"
        # convention) -- fall back to walking backward from the first
        # notes marker, which is far more consistently captioned.
        start = max(0, end_markers[0] - FALLBACK_LINES_BEFORE_NOTES)
        end = min(end_markers[0], start + MAX_LINES_PER_STATEMENT, len(lines))
        return {
            "text": "\n".join(lines[start:end]),
            "start_line": start,
            "end_line": end,
            "found": True,
            "method": "fallback",
        }

    windows = []
    for i, start in enumerate(starts):
        next_start = starts[i + 1] if i + 1 < len(starts) else None
        next_end_marker = next((m for m in end_markers if m > start), end_markers[-1])
        bound = min(b for b in (next_start, next_end_marker) if b is not None)
        end = min(bound, start + MAX_LINES_PER_STATEMENT, len(lines))
        windows.append((start, end))

    text = "\n\n".join("\n".join(lines[s:e]) for s, e in windows)
    method = "both_headings" if income_start is not None and balance_start is not None else "partial_headings"
    return {
        "text": text,
        "start_line": windows[0][0],
        "end_line": windows[-1][1],
        "found": True,
        "method": method,
    }


def parse_filing(filing_path: str) -> dict:
    html = open(filing_path, encoding="utf-8", errors="ignore").read()
    lines = html_to_lines(html)
    return find_financial_statements_section(lines)
