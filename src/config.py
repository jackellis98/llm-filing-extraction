import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")
DATA_RAW = ROOT / "data" / "raw"
DATA_PROCESSED = ROOT / "data" / "processed"

COMPANIES_CSV = DATA_PROCESSED / "companies.csv"
SUBMISSIONS_DIR = DATA_RAW / "submissions"
COMPANYFACTS_DIR = DATA_RAW / "companyfacts"
FILINGS_DIR = DATA_RAW / "filings"
MANIFEST_CSV = DATA_PROCESSED / "filings_manifest.csv"

SEC_USER_AGENT = os.environ.get("SEC_USER_AGENT", "")

# Stay well under SEC's 10 req/s limit.
SEC_MIN_REQUEST_INTERVAL_SECONDS = 0.3

SEC_SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik}.json"
SEC_COMPANYFACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
SEC_ARCHIVES_BASE = "https://www.sec.gov/Archives/edgar/data"

MODEL_NAME = os.environ.get("MODEL_NAME", "claude-sonnet-5-5")
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")

# $/1M tokens, by model. Update if MODEL_NAME changes to a different model.
MODEL_PRICING_PER_MTOK = {
    "claude-sonnet-5-5": {"input": 2.00, "output": 10.00},
    "claude-opus-5-5": {"input": 4.00, "output": 20.00},
    "claude-haiku-5-5": {"input": 0.10, "output": 0.50},
}

LLM_CACHE_DIR = DATA_RAW / "llm_cache"
LLM_COST_LEDGER = DATA_PROCESSED / "llm_cost_ledger.json"
PROMPT_VERSION = "v4"  # bump whenever parse.py or the extraction prompt changes, to invalidate the cache
MAX_SPEND_USD = 10.00
# Safety margin checked before each call, not the actual expected cost
# (~$0.05-0.06/filing) -- gives an ~8x cushion against an unusually large
# filing while still refusing once the budget is nearly exhausted.
PER_CALL_COST_CEILING_USD = 0.50

# Candidate XBRL us-gaap tags per figure, in priority order. The same concept
# is reported under different tags depending on filer/era; try each in turn
# and record which one actually matched (see src/xbrl.py).
TAG_MAP = {
    # "Revenues" is tried first because it's the broadest concept -- the
    # income statement's actual grand total, including revenue outside the
    # ASC 606 contract-revenue tags (e.g. Walmart tags net product/service
    # sales under RevenueFromContractWithCustomer...ExcludingAssessedTax at
    # $706B, separately from the $713B "Total revenues" line that also
    # includes membership and other income -- we want the latter). Banks/
    # financials often have no single "revenue" concept at all (interest
    # income and noninterest income are reported separately) -- a real miss,
    # not a failure to fix.
    "revenue": [
        "Revenues",
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        "RevenueFromContractWithCustomerIncludingAssessedTax",
        "SalesRevenueNet",
    ],
    # NetIncomeLoss (net income attributable to the parent, excluding
    # noncontrolling interests) is tried before ProfitLoss (which includes
    # them) -- see src/extract.py's prompt, which asks for the same
    # attributable-to-parent definition. The two can diverge a lot: for one
    # filer in this dataset they're on opposite sides of zero.
    "net_income": [
        "NetIncomeLoss",
        "ProfitLoss",
    ],
    "total_assets": [
        "Assets",
    ],
    # long_term_debt is strictly noncurrent: excludes the current portion of
    # long-term debt and any short-term borrowings/commercial paper. Only
    # tags whose own XBRL documentation confirms a noncurrent-only scope are
    # listed here. Deliberately excluded: combined short+long tags
    # (DebtLongtermAndShorttermCombinedAmount and DebtAndCapitalLeaseObligations
    # are both documented as "short-term and long-term debt... combined"),
    # and the generic LongTermDebt tag, whose documentation doesn't state a
    # current/noncurrent scope at all and which doesn't even reconcile with
    # the other tags for at least one filer in this dataset. A missing value
    # here can legitimately mean "no debt" or a tag-mapping gap (e.g. banks)
    # rather than a failure to fix.
    "long_term_debt": [
        "LongTermDebtNoncurrent",
        "LongTermDebtAndCapitalLeaseObligations",
    ],
    "cash": [
        "CashAndCashEquivalentsAtCarryingValue",
        "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
        "Cash",
    ],
}

# How far a normalized extracted value may differ from the XBRL ground truth
# and still count as "correct". Looser than the project's stated ±0.5%
# example to absorb rounding from filings stated "in millions"/"in
# thousands".
EVALUATION_TOLERANCE = 0.01

# Strata are defined by parse method (see src/parse.py's "method" field) and
# company size, not by extraction outcome -- so difficulty is measured before
# the LLM sees the filing, not fit to its results after the fact. See
# src/evaluate.py:compute_stratum.
#
# Assumed realistic mix of a PE/lending analyst's actual filing pile, used
# to weight per-stratum accuracy into one headline number. Stated as an
# assumption, not measured: skews toward messier mid/small-cap filings
# rather than mostly clean large-caps.
STRATUM_WEIGHTS = {"easy": 0.2, "typical": 0.5, "hard": 0.3}

# Gates, set before running the evaluation (CLAUDE.md's "staged gates"
# principle) so pass/fail isn't tuned to whatever the run happens to produce.
CITATION_VALIDITY_GATE = 0.95
WEIGHTED_ACCURACY_GATE = 0.85  # on easy+typical only, reweighted to sum to 1

# ROI assumptions (src/roi.py), stated explicitly since they drive the
# headline savings number rather than being measured from this project:
# a junior PE/lending analyst at ~$150k/yr loaded cost over ~2000 hrs/yr.
ANALYST_HOURLY_RATE_USD = 75.0
# Minutes for an analyst to manually locate and cite all 5 figures with no
# tool at all -- harder filings take longer to even find the statements.
BASELINE_MINUTES_PER_FILING = {"easy": 15, "typical": 20, "hard": 30}
# Minutes to open the filing and verify/correct one figure flagged for
# review. Varies by stratum: on hard filings the parser often never found
# the financial-statements section at all, so reviewing one of those is
# closer to doing the whole figure by hand than a quick spot-check.
REVIEW_MINUTES_PER_FLAGGED_FIGURE = {"easy": 2.0, "typical": 3.0, "hard": 8.0}
# Minutes to skim one auto-accepted figure -- not zero, since a responsible
# analyst still glances at accepted output rather than trusting it blindly.
GLANCE_MINUTES_PER_AUTO_FIGURE = 0.3
# Minutes to open the tool's report and read the per-filing summary.
PER_FILING_OVERHEAD_MINUTES = 2.0
# Stated assumption, not measured: the downstream cost of one figure that
# got auto-accepted but was actually wrong (route.WRONG_OUTCOMES) and so
# reached the analyst's output undetected -- a rough proxy for the cost of
# a bad number silently flowing into a lending/PE memo. A placeholder;
# src/roi.py also reports the break-even value of this constant (where net
# savings hits zero) so the number can be judged against that threshold
# rather than taken on faith.
COST_PER_MISSED_ERROR_USD = 500.0
