"""LLM extraction step: given a filing's financial-statements text, asks
Claude to return the 5 target figures as structured tool-use output, with a
source snippet, stated unit/scale, normalized USD value, and a confidence
score + reason per figure. Caches responses by (cik, accession, prompt
version) and enforces a spending cap so re-running the pipeline is free."""

import json
import time
from pathlib import Path

import anthropic
from pydantic import BaseModel, ConfigDict

from src import config

FIGURES = ["revenue", "net_income", "total_assets", "long_term_debt", "cash"]


class FigureExtraction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reported: bool
    value_as_stated: float
    unit_as_stated: str
    normalized_usd: float
    source_snippet: str
    section_reference: str
    confidence: float
    confidence_reason: str

_FIGURE_SCHEMA = {
    "type": "object",
    "properties": {
        "reported": {
            "type": "boolean",
            "description": "false if this figure is genuinely not reported in the filing (e.g. a company with no debt) -- that is a valid answer, not an error",
        },
        "value_as_stated": {"type": "number", "description": "the raw number as printed in the filing; 0 if not reported"},
        "unit_as_stated": {"type": "string", "description": "e.g. 'USD thousands', 'USD millions', 'USD'; empty string if not reported"},
        "normalized_usd": {"type": "number", "description": "value_as_stated converted to full USD; 0 if not reported"},
        "source_snippet": {"type": "string", "description": "verbatim short quote from the given text containing this figure; empty string if not reported"},
        "section_reference": {"type": "string", "description": "which statement this came from, e.g. 'Consolidated Balance Sheets'"},
        "confidence": {"type": "number", "description": "0.0-1.0"},
        "confidence_reason": {"type": "string", "description": "one short sentence"},
    },
    "required": [
        "reported",
        "value_as_stated",
        "unit_as_stated",
        "normalized_usd",
        "source_snippet",
        "section_reference",
        "confidence",
        "confidence_reason",
    ],
    "additionalProperties": False,
}

EXTRACTION_TOOL = {
    "name": "report_financial_figures",
    "description": "Report the 5 target financial figures extracted from the filing text.",
    "input_schema": {
        "type": "object",
        "properties": {figure: _FIGURE_SCHEMA for figure in FIGURES},
        "required": FIGURES,
        "additionalProperties": False,
    },
    "strict": True,
}

SYSTEM_PROMPT = """You extract 5 specific financial figures from a company's 10-K \
financial statements for one fiscal year. You are given the text of the \
Consolidated Balance Sheets, Statements of Operations/Income, and related \
statements, plus the target fiscal year end date.

Figures to extract, with their standard definition:
- revenue: total revenue -- the single top-line/grand-total figure on the income statement for \
the fiscal year, including all revenue sources. If the company reports net product/merchandise \
sales separately from other revenue (e.g. membership fees, services), use the grand total that \
includes both, not just the net sales component.
- net_income: net income attributable to the parent company for the fiscal year (after tax). If \
the statement shows both a consolidated total and a separate "net income attributable to \
[Company]" line (because of noncontrolling/minority interests), use the attributable-to-parent \
line, not the consolidated total.
- total_assets: total assets from the balance sheet
- long_term_debt: long-term debt, EXCLUDING the current portion due within one year -- i.e. the \
noncurrent long-term debt balance only. This is not total debt: exclude short-term borrowings, \
commercial paper, and any current portion of long-term debt shown as a separate line. Many \
companies, especially banks and small companies with no debt, do not report this -- set \
reported=false rather than guessing.
- cash: cash and cash equivalents from the balance sheet

For each figure:
- Use the column that matches the target fiscal year end exactly -- these statements show \
multiple years side by side, so pick carefully.
- source_snippet must be an exact verbatim quote from the text you were given, short enough \
to pinpoint the number but containing it.
- Convert value_as_stated to normalized_usd using the unit the filing states (e.g. "in \
thousands" or "in millions" -- check the statement's header for this).
- confidence is your own calibrated estimate (0.0-1.0) that the value and citation are \
correct, with a one-sentence reason (e.g. "exact match in the stated year's column" vs \
"ambiguous between two nearby line items").

Always respond by calling report_financial_figures -- never answer in plain text."""


def _client() -> anthropic.Anthropic:
    return anthropic.Anthropic(api_key=config.ANTHROPIC_API_KEY)


def _cache_path(cik: str, accession: str) -> Path:
    config.LLM_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    return config.LLM_CACHE_DIR / f"{cik}_{accession}_{config.PROMPT_VERSION}.json"


def is_cached(cik: str, accession: str) -> bool:
    return _cache_path(cik, accession).exists()


def _load_ledger() -> dict:
    if config.LLM_COST_LEDGER.exists():
        return json.loads(config.LLM_COST_LEDGER.read_text())
    return {"total_usd": 0.0, "calls": []}


def _save_ledger(ledger: dict) -> None:
    config.LLM_COST_LEDGER.parent.mkdir(parents=True, exist_ok=True)
    config.LLM_COST_LEDGER.write_text(json.dumps(ledger, indent=2))


def _cost_usd(usage, model: str) -> float:
    pricing = config.MODEL_PRICING_PER_MTOK[model]
    return (
        usage.input_tokens * pricing["input"] / 1_000_000
        + usage.output_tokens * pricing["output"] / 1_000_000
    )


class SpendingCapExceeded(Exception):
    pass


def extract_figures(cik: str, accession: str, statements_text: str, fiscal_year_end: str, company: str) -> dict:
    """Returns the parsed tool-use input dict (one entry per FIGURES key),
    plus "_meta" with cache/cost info. Cached by (cik, accession, prompt
    version) -- a cache hit makes no API call and doesn't touch the ledger.
    """
    cache_path = _cache_path(cik, accession)
    if cache_path.exists():
        cached = json.loads(cache_path.read_text())
        cached["_meta"]["cache_hit"] = True
        return cached

    ledger = _load_ledger()
    if ledger["total_usd"] + config.PER_CALL_COST_CEILING_USD > config.MAX_SPEND_USD:
        raise SpendingCapExceeded(
            f"Spent ${ledger['total_usd']:.2f} of ${config.MAX_SPEND_USD:.2f} cap; "
            f"refusing a call that could add up to ${config.PER_CALL_COST_CEILING_USD:.2f}."
        )

    user_message = (
        f"Company: {company}\nTarget fiscal year end: {fiscal_year_end}\n\n"
        f"Financial statements text:\n{statements_text}"
    )
    start = time.monotonic()
    response = _client().messages.create(
        model=config.MODEL_NAME,
        max_tokens=4096,
        output_config={"effort": "low"},
        system=SYSTEM_PROMPT,
        tools=[EXTRACTION_TOOL],
        messages=[{"role": "user", "content": user_message}],
    )
    duration_seconds = time.monotonic() - start

    tool_use = next((b for b in response.content if b.type == "tool_use"), None)
    if tool_use is None:
        raise RuntimeError(f"Model did not call the tool (stop_reason={response.stop_reason})")

    cost = _cost_usd(response.usage, config.MODEL_NAME)
    ledger["total_usd"] += cost
    ledger["calls"].append(
        {
            "cik": cik,
            "accession": accession,
            "input_tokens": response.usage.input_tokens,
            "output_tokens": response.usage.output_tokens,
            "cost_usd": round(cost, 4),
            "duration_seconds": round(duration_seconds, 3),
        }
    )
    _save_ledger(ledger)

    result = dict(tool_use.input)
    result["_meta"] = {
        "cache_hit": False,
        "cost_usd": round(cost, 4),
        "model": config.MODEL_NAME,
        "input_tokens": response.usage.input_tokens,
        "output_tokens": response.usage.output_tokens,
        "duration_seconds": round(duration_seconds, 3),
    }
    cache_path.write_text(json.dumps(result, indent=2))
    return result
