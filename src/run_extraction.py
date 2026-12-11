"""Drives parse -> extract -> validate across the filings manifest and
writes one row per (ticker, figure) to data/processed/extractions.csv."""

import csv

from src import config
from src.extract import FIGURES, extract_figures, is_cached
from src.parse import parse_filing
from src.validate import validate_extraction


def cache_status(manifest: list[dict]) -> tuple[int, int]:
    """Returns (cached, to_call) counts -- checks disk, makes no API calls."""
    cached = sum(1 for row in manifest if is_cached(row["cik"], row["accession_number"]))
    return cached, len(manifest) - cached


def run(tickers: list[str] | None = None) -> list[dict]:
    manifest = list(csv.DictReader(open(config.MANIFEST_CSV)))
    if tickers is not None:
        manifest = [row for row in manifest if row["ticker"] in tickers]

    cached, to_call = cache_status(manifest)
    print(f"{len(manifest)} filings: {cached} cached, {to_call} will call the API")

    rows = []
    for row in manifest:
        section = parse_filing(row["filing_path"])
        if not section["found"]:
            print(f"{row['ticker']}: financial statements section not found, skipping")
            continue

        figures = extract_figures(
            cik=row["cik"],
            accession=row["accession_number"],
            statements_text=section["text"],
            fiscal_year_end=row["fiscal_year_end"],
            company=row["company"],
        )
        validation = validate_extraction(figures, section["text"])

        meta = figures["_meta"]
        cost_note = "cache hit" if meta["cache_hit"] else f"${meta['cost_usd']:.4f}"
        print(f"{row['ticker']}: {cost_note}")

        for name in FIGURES:
            figure = figures[name]
            checks = validation["per_figure"][name]
            rows.append(
                {
                    "ticker": row["ticker"],
                    "size_bucket": row["size_bucket"],
                    "industry": row["industry"],
                    "figure": name,
                    "reported": figure["reported"],
                    "value_as_stated": figure["value_as_stated"],
                    "unit_as_stated": figure["unit_as_stated"],
                    "normalized_usd": figure["normalized_usd"],
                    "section_reference": figure["section_reference"],
                    "source_snippet": figure["source_snippet"],
                    "confidence": figure["confidence"],
                    "confidence_reason": figure["confidence_reason"],
                    "schema_ok": checks["schema_ok"],
                    "scale_ok": checks["scale_ok"],
                    "citation_ok": checks["citation_ok"],
                    "number_in_snippet_ok": checks["number_in_snippet_ok"],
                    "sanity_ok": checks["sanity_ok"],
                    "cache_hit": meta["cache_hit"],
                }
            )

    out_path = config.DATA_PROCESSED / "extractions.csv"
    with open(out_path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    return rows


if __name__ == "__main__":
    run()
