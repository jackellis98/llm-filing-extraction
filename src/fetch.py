import csv
import json
import time
from pathlib import Path

import requests

from src import config

_last_request_time = 0.0


def _rate_limited_get(url: str, headers: dict) -> requests.Response:
    global _last_request_time
    elapsed = time.monotonic() - _last_request_time
    if elapsed < config.SEC_MIN_REQUEST_INTERVAL_SECONDS:
        time.sleep(config.SEC_MIN_REQUEST_INTERVAL_SECONDS - elapsed)
    response = requests.get(url, headers=headers, timeout=30)
    _last_request_time = time.monotonic()
    response.raise_for_status()
    return response


def _user_agent_headers() -> dict:
    if not config.SEC_USER_AGENT:
        raise RuntimeError(
            "SEC_USER_AGENT is not set. Add it to .env (see .env.example)."
        )
    return {"User-Agent": config.SEC_USER_AGENT}


def _fetch_cached_json(url: str, cache_path: Path) -> dict:
    if cache_path.exists():
        return json.loads(cache_path.read_text())
    response = _rate_limited_get(url, _user_agent_headers())
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(response.text)
    return response.json()


def fetch_submissions(cik: str) -> dict:
    url = config.SEC_SUBMISSIONS_URL.format(cik=cik)
    cache_path = config.SUBMISSIONS_DIR / f"CIK{cik}.json"
    return _fetch_cached_json(url, cache_path)


def fetch_companyfacts(cik: str) -> dict:
    url = config.SEC_COMPANYFACTS_URL.format(cik=cik)
    cache_path = config.COMPANYFACTS_DIR / f"CIK{cik}.json"
    return _fetch_cached_json(url, cache_path)


def find_latest_10k(submissions: dict) -> dict | None:
    """Return the most recent original 10-K (excludes 10-K/A amendments)."""
    recent = submissions["filings"]["recent"]
    candidates = [
        {
            "accessionNumber": recent["accessionNumber"][i],
            "filingDate": recent["filingDate"][i],
            "reportDate": recent["reportDate"][i],
            "primaryDocument": recent["primaryDocument"][i],
            "form": recent["form"][i],
        }
        for i in range(len(recent["form"]))
        if recent["form"][i] == "10-K"
    ]
    if not candidates:
        return None
    return max(candidates, key=lambda c: c["filingDate"])


def fetch_filing_document(cik: str, filing: dict) -> Path:
    accession_no_dashes = filing["accessionNumber"].replace("-", "")
    cik_no_leading_zeros = str(int(cik))
    url = (
        f"{config.SEC_ARCHIVES_BASE}/{cik_no_leading_zeros}/"
        f"{accession_no_dashes}/{filing['primaryDocument']}"
    )
    cache_path = config.FILINGS_DIR / cik / filing["primaryDocument"]
    if cache_path.exists():
        return cache_path
    response = _rate_limited_get(url, _user_agent_headers())
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_bytes(response.content)
    return cache_path


def load_companies() -> list[dict]:
    with open(config.COMPANIES_CSV, newline="") as f:
        return list(csv.DictReader(f))


def build_manifest() -> list[dict]:
    rows = []
    for company in load_companies():
        cik = company["cik"]
        submissions = fetch_submissions(cik)
        companyfacts = fetch_companyfacts(cik)
        filing = find_latest_10k(submissions)
        row = {
            "ticker": company["ticker"],
            "cik": cik,
            "company": company["company"],
            "size_bucket": company["size_bucket"],
            "industry": company["industry"],
            "fiscal_year_end": filing["reportDate"] if filing else "",
            "accession_number": filing["accessionNumber"] if filing else "",
            "filing_date": filing["filingDate"] if filing else "",
            "filing_path": "",
            "status": "ok" if filing else "no_10k_found",
        }
        if filing:
            filing_path = fetch_filing_document(cik, filing)
            row["filing_path"] = str(filing_path.relative_to(config.ROOT))
        rows.append(row)

    config.MANIFEST_CSV.parent.mkdir(parents=True, exist_ok=True)
    with open(config.MANIFEST_CSV, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    return rows


if __name__ == "__main__":
    build_manifest()
