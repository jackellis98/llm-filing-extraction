"""Checks how well config.TAG_MAP resolves each figure across the fetched
companies, as a sanity check on the draft tag mapping (milestone 1)."""

import csv
import json

from src import config


def run() -> list[dict]:
    manifest = list(csv.DictReader(open(config.MANIFEST_CSV)))
    rows = []
    for entry in manifest:
        companyfacts = json.loads(
            (config.COMPANYFACTS_DIR / f"CIK{entry['cik']}.json").read_text()
        )
        for figure, tags in config.TAG_MAP.items():
            tag_used, value = _get_annual_fact(
                companyfacts, tags, entry["fiscal_year_end"]
            )
            rows.append(
                {
                    "ticker": entry["ticker"],
                    "size_bucket": entry["size_bucket"],
                    "industry": entry["industry"],
                    "figure": figure,
                    "tag_used": tag_used or "",
                    "value": value if value is not None else "",
                    "found": bool(tag_used),
                }
            )

    out_path = config.ROOT / "results" / "tag_coverage.csv"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    return rows


def _get_annual_fact(companyfacts, tags, fiscal_year_end):
    from src.xbrl import get_annual_fact

    return get_annual_fact(companyfacts, tags, fiscal_year_end)


def print_summary(rows: list[dict]) -> None:
    figures = sorted(set(r["figure"] for r in rows))
    total = len(set(r["ticker"] for r in rows))
    print(f"{total} companies\n")
    for figure in figures:
        figure_rows = [r for r in rows if r["figure"] == figure]
        found = sum(1 for r in figure_rows if r["found"])
        pct = 100 * found / len(figure_rows)
        print(f"{figure:14} {found:2}/{len(figure_rows)}  ({pct:.0f}%)")
        misses = [r["ticker"] for r in figure_rows if not r["found"]]
        if misses:
            print(f"{'':14} missing: {', '.join(misses)}")


if __name__ == "__main__":
    rows = run()
    print_summary(rows)
