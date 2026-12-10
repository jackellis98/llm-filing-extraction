"""Deterministic checks on the LLM's extraction output: that it parses as
expected, that stated scale was applied correctly, basic accounting sanity
(e.g. cash <= total assets), and -- the auditability checks -- that the
cited source snippet actually appears in the text the model was given, and
that the snippet actually contains the number being claimed."""

import math
import re

from pydantic import ValidationError

# Matches a printed number: optional parens (for a negative) and/or $,
# digits with optional thousands separators, optional decimal part. \s* is
# sprinkled around the parens/sign because text pulled from an HTML table
# often puts each cell's "$", "(", digits, and ")" on separate lines.
_NUMBER_PATTERN = re.compile(r"\(?\s*\$?\s*-?[\d,]+(?:\.\d+)?\s*\)?")

SCALE_MULTIPLIERS = {
    "usd": 1,
    "usd thousands": 1_000,
    "usd millions": 1_000_000,
    "usd billions": 1_000_000_000,
}


def normalize_unit(unit_as_stated: str) -> str:
    return " ".join(unit_as_stated.lower().split())


def check_scale_normalization(figure: dict, tolerance: float = 0.01) -> dict:
    """Recomputes normalized_usd from value_as_stated + unit_as_stated and
    compares to what the model reported, catching a wrong scale conversion.
    """
    if not figure.get("reported"):
        return {"ok": True, "reason": "not reported"}

    unit = normalize_unit(figure.get("unit_as_stated", ""))
    multiplier = SCALE_MULTIPLIERS.get(unit)
    if multiplier is None:
        return {"ok": False, "reason": f"unrecognized unit_as_stated: {figure.get('unit_as_stated')!r}"}

    expected = figure["value_as_stated"] * multiplier
    actual = figure["normalized_usd"]
    if expected == 0:
        ok = actual == 0
    else:
        ok = abs(actual - expected) / abs(expected) <= tolerance
    return {"ok": ok, "expected": expected, "actual": actual}


def check_citation(figure: dict, source_text: str) -> dict:
    """Verifies the cited snippet actually appears (near-verbatim) in the
    text the model was given -- the auditability check."""
    if not figure.get("reported"):
        return {"ok": True, "reason": "not reported"}

    snippet = figure.get("source_snippet", "").strip()
    if not snippet:
        return {"ok": False, "reason": "empty source_snippet"}

    def normalize(s: str) -> str:
        return " ".join(s.split())

    ok = normalize(snippet) in normalize(source_text)
    return {"ok": ok, "snippet": snippet}


def _parse_printed_number(token: str) -> float | None:
    """Normalizes one candidate number token from a snippet: strips $ and
    commas/whitespace, treats (123) as -123, parses the result as a float.
    Returns None if it doesn't parse."""
    token = token.strip()
    negative = token.startswith("(") and token.endswith(")")
    if negative:
        token = token[1:-1]
    token = token.replace("$", "").replace(",", "").strip()
    if not token:
        return None
    if negative:
        token = "-" + token.lstrip("-")
    try:
        return float(token)
    except ValueError:
        return None


def check_number_in_snippet(figure: dict) -> dict:
    """Confirms value_as_stated actually appears as a number in the cited
    source_snippet. check_citation only confirms the snippet is real text
    from the filing -- it doesn't confirm the snippet contains the number
    being claimed (the model could cite a real sentence next to the wrong
    figure, or transpose digits)."""
    if not figure.get("reported"):
        return {"ok": True, "reason": "not reported"}

    snippet = figure.get("source_snippet", "")
    value = figure.get("value_as_stated")
    if value is None or not snippet:
        return {"ok": False, "reason": "missing value_as_stated or source_snippet"}

    for token in _NUMBER_PATTERN.findall(snippet):
        parsed = _parse_printed_number(token)
        if parsed is not None and math.isclose(parsed, value, rel_tol=1e-9, abs_tol=1e-6):
            return {"ok": True}
    return {"ok": False, "reason": f"value_as_stated={value} not found in snippet {snippet!r}"}


def check_schema(figure: dict) -> dict:
    from src.extract import FigureExtraction

    try:
        FigureExtraction.model_validate(figure)
        return {"ok": True}
    except ValidationError as e:
        return {"ok": False, "reason": str(e)}


def check_sanity(figures: dict) -> list[dict]:
    """Cross-figure accounting sanity checks. Returns a list of failed
    checks, each naming which figure(s) it implicates -- e.g. a failed
    cash_lte_assets check casts doubt on both cash and total_assets, not
    just one of them -- so a failure can be routed back to the specific
    figure(s) it's about, not just recorded at the filing level."""
    failures = []

    cash = figures["cash"]
    assets = figures["total_assets"]
    if cash.get("reported") and assets.get("reported"):
        if cash["normalized_usd"] > assets["normalized_usd"]:
            failures.append({"check": "cash_lte_assets", "ok": False, "figures": ["cash", "total_assets"]})

    for name in ["revenue", "net_income", "total_assets", "cash"]:
        figure = figures[name]
        if figure.get("reported") and figure["normalized_usd"] < 0 and name != "net_income":
            failures.append({"check": f"{name}_nonnegative", "ok": False, "figures": [name]})

    debt = figures["long_term_debt"]
    if debt.get("reported") and debt["normalized_usd"] < 0:
        failures.append({"check": "long_term_debt_nonnegative", "ok": False, "figures": ["long_term_debt"]})

    return failures


def validate_extraction(figures: dict, source_text: str) -> dict:
    """Runs all checks on one filing's extraction. Returns per-figure
    results (including sanity_ok, derived from which figures the
    cross-figure sanity failures implicate) plus the raw sanity failures."""
    from src.extract import FIGURES

    per_figure = {}
    for name in FIGURES:
        figure = figures[name]
        schema = check_schema(figure)
        scale = check_scale_normalization(figure) if schema["ok"] else {"ok": False}
        citation = check_citation(figure, source_text) if schema["ok"] else {"ok": False}
        number_in_snippet = check_number_in_snippet(figure) if schema["ok"] else {"ok": False}
        per_figure[name] = {
            "schema_ok": schema["ok"],
            "scale_ok": scale["ok"],
            "citation_ok": citation["ok"],
            "number_in_snippet_ok": number_in_snippet["ok"],
        }

    sanity_failures = check_sanity(figures)
    flagged_by_sanity = {name for failure in sanity_failures for name in failure["figures"]}
    for name in FIGURES:
        per_figure[name]["sanity_ok"] = name not in flagged_by_sanity

    return {"per_figure": per_figure, "sanity_failures": sanity_failures}
