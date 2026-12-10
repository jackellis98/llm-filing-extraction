"""Milestone 5: estimates net savings per filing (analyst time saved, net
of review time and API cost) against a manual baseline, weighted by the
assumed stratum mix from src.evaluate -- not just the easy-case number.

All the dollar/minute constants here are stated assumptions (see
src.config), not measurements: this project only measures accuracy, cost
and latency. Run as `python -m src.roi` after `python -m src.route`.
"""

import contextlib
from collections import defaultdict

from src import config, route


def per_filing_routing_counts(rows: list[dict], threshold: float) -> dict[str, dict]:
    """Groups routing decisions by ticker. Returns {ticker: {"stratum":
    str, "flagged": int, "total": int, "missed_errors": int}}.

    missed_errors counts auto-accepted figures that were actually wrong
    (outcome in route.WRONG_OUTCOMES) -- a routing false negative that
    reaches the analyst's output undetected, priced in stratum_roi via
    config.COST_PER_MISSED_ERROR_USD.
    """
    by_ticker: dict[str, dict] = {}
    for r in rows:
        entry = by_ticker.setdefault(
            r["ticker"], {"stratum": r["stratum"], "flagged": 0, "total": 0, "missed_errors": 0}
        )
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
        elif r["outcome"] in route.WRONG_OUTCOMES:
            entry["missed_errors"] += 1
    return by_ticker


def stratum_roi(by_ticker: dict[str, dict], avg_cost_per_filing_usd: float) -> dict[str, dict]:
    """Per-stratum average minutes/dollars, from the routing counts above.

    net_savings_usd now also subtracts the stated cost of missed errors
    (config.COST_PER_MISSED_ERROR_USD) that reached auto-accepted output
    undetected. break_even_cost_per_missed_error_usd is the value that
    constant would need to hit for net savings to reach exactly zero,
    holding everything else fixed -- None when there were no missed
    errors to price (nothing to break even against).
    """
    totals: dict[str, list] = defaultdict(list)
    for entry in by_ticker.values():
        totals[entry["stratum"]].append(entry)

    result = {}
    for stratum, entries in totals.items():
        avg_flagged = sum(e["flagged"] for e in entries) / len(entries)
        avg_total = sum(e["total"] for e in entries) / len(entries)
        avg_auto = avg_total - avg_flagged
        avg_missed_errors = sum(e["missed_errors"] for e in entries) / len(entries)

        review_minutes = config.REVIEW_MINUTES_PER_FLAGGED_FIGURE[stratum]
        new_time_minutes = (
            config.PER_FILING_OVERHEAD_MINUTES
            + avg_flagged * review_minutes
            + avg_auto * config.GLANCE_MINUTES_PER_AUTO_FIGURE
        )
        baseline_minutes = config.BASELINE_MINUTES_PER_FILING[stratum]
        time_saved_minutes = baseline_minutes - new_time_minutes
        gross_savings_usd = (time_saved_minutes / 60) * config.ANALYST_HOURLY_RATE_USD - avg_cost_per_filing_usd
        missed_error_cost_usd = avg_missed_errors * config.COST_PER_MISSED_ERROR_USD
        net_savings_usd = gross_savings_usd - missed_error_cost_usd
        break_even_cost_per_missed_error_usd = (
            gross_savings_usd / avg_missed_errors if avg_missed_errors > 0 else None
        )

        result[stratum] = {
            "n_filings": len(entries),
            "avg_flagged_per_filing": avg_flagged,
            "avg_auto_per_filing": avg_auto,
            "avg_missed_errors_per_filing": avg_missed_errors,
            "baseline_minutes": baseline_minutes,
            "new_time_minutes": new_time_minutes,
            "time_saved_minutes": time_saved_minutes,
            "missed_error_cost_usd": missed_error_cost_usd,
            "net_savings_usd": net_savings_usd,
            "break_even_cost_per_missed_error_usd": break_even_cost_per_missed_error_usd,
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
    missed_errors = (
        sum(weights[s] * stratum_results[s]["avg_missed_errors_per_filing"] for s in weights) / total_weight
    )
    missed_error_cost = (
        sum(weights[s] * stratum_results[s]["missed_error_cost_usd"] for s in weights) / total_weight
    )
    gross_savings = net_savings + missed_error_cost
    break_even = gross_savings / missed_errors if missed_errors > 0 else None
    return {
        "weighted_time_saved_minutes": time_saved,
        "weighted_net_savings_usd": net_savings,
        "weighted_missed_errors_per_filing": missed_errors,
        "weighted_missed_error_cost_usd": missed_error_cost,
        "weighted_break_even_cost_per_missed_error_usd": break_even,
    }


@contextlib.contextmanager
def _patched_config(**overrides):
    """Temporarily overrides config module attributes for one computation
    -- used by sensitivity_table to vary one assumption at a time without
    threading it through every function's parameters."""
    originals = {name: getattr(config, name) for name in overrides}
    for name, value in overrides.items():
        setattr(config, name, value)
    try:
        yield
    finally:
        for name, value in originals.items():
            setattr(config, name, value)


def _weighted_roi_at(rows: list[dict], threshold: float, avg_cost_per_filing_usd: float) -> dict:
    by_ticker = per_filing_routing_counts(rows, threshold)
    stratum_results = stratum_roi(by_ticker, avg_cost_per_filing_usd)
    return weighted_roi(stratum_results)


def sensitivity_table(
    rows: list[dict],
    thresholds: list[float],
    avg_cost_per_filing_usd: float,
    chosen_threshold: float = 0.95,
) -> list[dict]:
    """One-at-a-time sensitivity: each row varies a single assumption,
    holding the others at their configured (or chosen, for threshold)
    value, and reports the resulting weighted ROI. Kept one-at-a-time
    rather than a full cross-product so the table stays readable -- a
    full grid across 4 axes would be dozens of rows.
    """
    out = []

    for t in thresholds:
        out.append({"axis": "threshold", "value": t, **_weighted_roi_at(rows, t, avg_cost_per_filing_usd)})

    base_review = dict(config.REVIEW_MINUTES_PER_FLAGGED_FIGURE)
    for scale in [0.5, 1.0, 1.5]:
        scaled = {s: m * scale for s, m in base_review.items()}
        with _patched_config(REVIEW_MINUTES_PER_FLAGGED_FIGURE=scaled):
            weighted = _weighted_roi_at(rows, chosen_threshold, avg_cost_per_filing_usd)
        out.append({"axis": "review_minutes_scale", "value": scale, **weighted})

    base_baseline = dict(config.BASELINE_MINUTES_PER_FILING)
    for scale in [0.8, 1.0, 1.2]:
        scaled = {s: m * scale for s, m in base_baseline.items()}
        with _patched_config(BASELINE_MINUTES_PER_FILING=scaled):
            weighted = _weighted_roi_at(rows, chosen_threshold, avg_cost_per_filing_usd)
        out.append({"axis": "baseline_minutes_scale", "value": scale, **weighted})

    for cost in [0.0, 250.0, 500.0, 1000.0, 2000.0]:
        with _patched_config(COST_PER_MISSED_ERROR_USD=cost):
            weighted = _weighted_roi_at(rows, chosen_threshold, avg_cost_per_filing_usd)
        out.append({"axis": "cost_per_missed_error_usd", "value": cost, **weighted})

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
    sensitivity = sensitivity_table(rows, [0.85, 0.90, 0.95], avg_cost, chosen_threshold=threshold)

    stratum_csv_rows = [{"stratum": s, **r} for s, r in sorted(stratum_results.items())]
    fieldnames = list(stratum_csv_rows[0].keys())
    weighted_row = {k: "" for k in fieldnames}
    weighted_row.update(
        stratum="weighted_overall",
        avg_missed_errors_per_filing=weighted["weighted_missed_errors_per_filing"],
        time_saved_minutes=weighted["weighted_time_saved_minutes"],
        missed_error_cost_usd=weighted["weighted_missed_error_cost_usd"],
        net_savings_usd=weighted["weighted_net_savings_usd"],
        break_even_cost_per_missed_error_usd=weighted["weighted_break_even_cost_per_missed_error_usd"],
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
          f"analyst, baseline {config.BASELINE_MINUTES_PER_FILING} min/filing, review "
          f"{config.REVIEW_MINUTES_PER_FLAGGED_FIGURE} min/figure, "
          f"${config.COST_PER_MISSED_ERROR_USD:.0f}/missed error):\n")
    for stratum, r in sorted(result["stratum_results"].items()):
        break_even = (
            f"${r['break_even_cost_per_missed_error_usd']:.0f}"
            if r["break_even_cost_per_missed_error_usd"] is not None
            else "n/a (no missed errors)"
        )
        print(
            f"  {stratum:8} n={r['n_filings']:2}  baseline={r['baseline_minutes']:.0f}min  "
            f"new={r['new_time_minutes']:.1f}min ({r['avg_flagged_per_filing']:.1f} flagged, "
            f"{r['avg_auto_per_filing']:.1f} auto, {r['avg_missed_errors_per_filing']:.2f} missed errors)  "
            f"saved={r['time_saved_minutes']:+.1f}min  net=${r['net_savings_usd']:+.2f}/filing  "
            f"break-even cost/missed error={break_even}"
        )

    w = result["weighted"]
    weighted_break_even = (
        f"${w['weighted_break_even_cost_per_missed_error_usd']:.0f}"
        if w["weighted_break_even_cost_per_missed_error_usd"] is not None
        else "n/a (no missed errors)"
    )
    print(f"\nWeighted overall (mix={config.STRATUM_WEIGHTS}):")
    print(f"  time saved: {w['weighted_time_saved_minutes']:+.1f} min/filing")
    print(f"  missed-error cost: ${w['weighted_missed_error_cost_usd']:.2f}/filing "
          f"({w['weighted_missed_errors_per_filing']:.3f} missed errors/filing)")
    print(f"  net savings: ${w['weighted_net_savings_usd']:+.2f}/filing "
          f"(after ${result['avg_cost_per_filing_usd']:.4f}/filing API cost)")
    print(f"  break-even cost per missed error: {weighted_break_even} "
          f"(COST_PER_MISSED_ERROR_USD would need to reach this for net savings to hit zero)")

    print("\nSensitivity (one assumption varied at a time, others held at their configured/chosen value):")
    for s in result["sensitivity"]:
        print(f"  {s['axis']:28} = {s['value']:<8}  net=${s['weighted_net_savings_usd']:+.2f}/filing  "
              f"time_saved={s['weighted_time_saved_minutes']:+.1f}min/filing")


if __name__ == "__main__":
    result = run()
    print_report(result)
