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

# Candidate XBRL us-gaap tags per figure, in priority order. The same concept
# is reported under different tags depending on filer/era; try each in turn
# and record which one actually matched (see src/xbrl.py).
TAG_MAP = {
    # Banks/financials often have no single "revenue" concept (interest income
    # and noninterest income are reported separately) and some filers only tag
    # revenue within a dimensional (segment) context that the flat companyfacts
    # API doesn't surface -- both are real misses here, not failures to fix.
    "revenue": [
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        "RevenueFromContractWithCustomerIncludingAssessedTax",
        "Revenues",
        "SalesRevenueNet",
    ],
    "net_income": [
        "NetIncomeLoss",
        "ProfitLoss",
    ],
    "total_assets": [
        "Assets",
    ],
    # "Total debt" has no single standard tag; some filers report a combined
    # figure, most split current/noncurrent, and some (e.g. banks) don't fit
    # this model at all. A missing value here can legitimately mean "no debt"
    # rather than a tag-mapping failure -- src/validate.py should distinguish
    # the two rather than treating every miss as an error.
    "total_debt": [
        "DebtLongtermAndShorttermCombinedAmount",
        "DebtAndCapitalLeaseObligations",
        "LongTermDebtAndCapitalLeaseObligations",
        "LongTermDebtNoncurrent",
        "LongTermDebt",
    ],
    "cash": [
        "CashAndCashEquivalentsAtCarryingValue",
        "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
        "Cash",
    ],
}
