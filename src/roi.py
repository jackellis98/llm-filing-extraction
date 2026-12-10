"""Milestone 5: estimates net savings per filing (analyst time saved, net
of review time and API cost) against a manual baseline, weighted by the
assumed stratum mix from src.evaluate -- not just the easy-case number.

All the dollar/minute constants here are stated assumptions (see
src.config), not measurements: this project only measures accuracy, cost
and latency. Run as `python -m src.roi` after `python -m src.route`.
"""

from collections import defaultdict

from src import config, route


def per_filing_routing_counts(rows: list[dict], threshold: float) -> dict[str, dict]:
    """Groups routing decisions by ticker. Returns {ticker: {"stratum":
    str, "flagged": int, "total": int}}."""
    by_ticker: dict[str, dict] = {}
    for r in rows:
        entry = by_ticker.setdefault(r["ticker"], {"stratum": r["stratum"], "flagged": 0, "total": 0})
        entry["total"] += 1
        decision = route.route(
            r["confidence"],
            r["schema_ok"],
            r["scale_ok"],
            r["citation_ok"],
            r["sanity_ok"],
            r["number_in_snippet_ok"],
            threshold,
        )
        if decision == "needs_review":
            entry["flagged"] += 1
    return by_ticker


def stratum_roi(by_ticker: dict[str, dict], avg_cost_per_filing_usd: float) -> dict[str, dict]:
    """Per-stratum average minutes/dollars, from the routing counts above."""
    totals: dict[str, list] = defaultdict(list)
    for entry in by_ticker.values():
        totals[entry["stratum"]].append(entry)

    result = {}
    for stratum, entries in totals.items():
        avg_flagged = sum(e["flagged"] for e in entries) / len(entries)
        avg_total = sum(e["total"] for e in entries) / len(entries)
        avg_auto = avg_total - avg_flagged

        new_time_minutes = (
            config.PER_FILING_OVERHEAD_MINUTES
            + avg_flagged * config.REVIEW_MINUTES_PER_FLAGGED_FIGURE
            + avg_auto * config.GLANCE_MINUTES_PER_AUTO_FIGURE
        )
        baseline_minutes = config.BASELINE_MINUTES_PER_FILING[stratum]
        time_saved_minutes = baseline_minutes - new_time_minutes
        net_savings_usd = (time_saved_minutes / 60) * config.ANALYST_HOURLY_RATE_USD - avg_cost_per_filing_usd

        result[stratum] = {
            "n_filings": len(entries),
            "avg_flagged_per_filing": avg_flagged,
            "avg_auto_per_filing": avg_auto,
            "baseline_minutes": baseline_minutes,
            "new_time_minutes": new_time_minutes,
            "time_saved_minutes": time_saved_minutes,
            "net_savings_usd": net_savings_usd,
        }
    return result


def weighted_roi(stratum_results: dict[str, dict]) -> dict:
    # Renormalized over whatever strata are actually present -- a stratum
    # missing from this run's data (not just a figure with no reviewable
    # rows) shouldn't silently deflate the result by still counting its
    # weight in the denominator.
    weights = {s: w for s, w in config.STRATUM_WEIGHTS.items() if s in stratum_results}
    total_weight = sum(weights.values())
    time_saved = sum(weights[s] * stratum_results[s]["time_saved_minutes"] for s in weights) / total_weight
    net_savings = sum(weights[s] * stratum_results[s]["net_savings_usd"] for s in weights) / total_weight
    return {"weighted_time_saved_minutes": time_saved, "weighted_net_savings_usd": net_savings}


def sensitivity_table(rows: list[dict], thresholds: list[float], avg_cost_per_filing_usd: float) -> list[dict]:
    out = []
    for t in thresholds:
        by_ticker = per_filing_routing_counts(rows, t)
        stratum_results = stratum_roi(by_ticker, avg_cost_per_filing_usd)
        weighted = weighted_roi(stratum_results)
        out.append({"threshold": t, **weighted})
    return out


def _write_csv(path, rows: list[dict]) -> None:
    import csv

    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def run(threshold: float = 0.95) -> dict:
    rows = route.load_joined_rows(exclude_unverifiable=False)
    stats = route.cost_and_runtime_stats()
    avg_cost = stats["avg_cost_usd_per_filing"]

    by_ticker = per_filing_routing_counts(rows, threshold)
    stratum_results = stratum_roi(by_ticker, avg_cost)
    weighted = weighted_roi(stratum_results)
    sensitivity = sensitivity_table(rows, [0.85, 0.90, 0.95], avg_cost)

    stratum_csv_rows = [{"stratum": s, **r} for s, r in sorted(stratum_results.items())]
    fieldnames = list(stratum_csv_rows[0].keys())
    weighted_row = {k: "" for k in fieldnames}
    weighted_row.update(
        stratum="weighted_overall",
        time_saved_minutes=weighted["weighted_time_saved_minutes"],
        net_savings_usd=weighted["weighted_net_savings_usd"],
    )
    stratum_csv_rows.append(weighted_row)
    _write_csv(config.ROOT / "results" / "roi.csv", stratum_csv_rows)
    _write_csv(config.ROOT / "results" / "roi_sensitivity.csv", sensitivity)

    return {
        "threshold": threshold,
        "avg_cost_per_filing_usd": avg_cost,
        "stratum_results": stratum_results,
        "weighted": weighted,
        "sensitivity": sensitivity,
    }


def print_report(result: dict) -> None:
    print(f"ROI at threshold t={result['threshold']:.2f} (assumptions: ${config.ANALYST_HOURLY_RATE_USD:.0f}/hr "
          f"analyst, baseline {config.BASELINE_MINUTES_PER_FILING} min/filing):\n")
    for stratum, r in sorted(result["stratum_results"].items()):
        print(
            f"  {stratum:8} n={r['n_filings']:2}  baseline={r['baseline_minutes']:.0f}min  "
            f"new={r['new_time_minutes']:.1f}min ({r['avg_flagged_per_filing']:.1f} flagged, "
            f"{r['avg_auto_per_filing']:.1f} auto)  saved={r['time_saved_minutes']:+.1f}min  "
            f"net=${r['net_savings_usd']:+.2f}/filing"
        )

    w = result["weighted"]
    print(f"\nWeighted overall (mix={config.STRATUM_WEIGHTS}):")
    print(f"  time saved: {w['weighted_time_saved_minutes']:+.1f} min/filing")
    print(f"  net savings: ${w['weighted_net_savings_usd']:+.2f}/filing "
          f"(after ${result['avg_cost_per_filing_usd']:.4f}/filing API cost)")

    print("\nSensitivity across routing thresholds:")
    for s in result["sensitivity"]:
        print(f"  t={s['threshold']:.2f}  net=${s['weighted_net_savings_usd']:+.2f}/filing  "
              f"time_saved={s['weighted_time_saved_minutes']:+.1f}min/filing")


if __name__ == "__main__":
    result = run()
    print_report(result)
