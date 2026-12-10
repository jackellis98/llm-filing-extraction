"""Milestone 4: turns each figure's confidence score + validation checks
into a needs_review / auto_accepted decision, sweeps the confidence
threshold to show the precision/recall trade-off, and reports cost and
runtime per filing.

Run as `python -m src.route` after `python -m src.evaluate`.
"""

import csv
import json

from src import config

# "Wrong" is the positive class we want needs_review to catch -- these are
# the outcomes from src.evaluate that mean the extraction was actually
# incorrect. "unverifiable" is excluded (see evaluate.py): there's no
# ground truth to judge it against, so it can't count as either a catch or
# a miss.
WRONG_OUTCOMES = {"wrong_value", "missed", "fabricated"}
EXCLUDED_OUTCOMES = {"unverifiable"}

THRESHOLD_GRID = [round(i * 0.05, 2) for i in range(21)]  # 0.00, 0.05, ..., 1.00


def route(
    confidence: float,
    schema_ok: bool,
    scale_ok: bool,
    citation_ok: bool,
    sanity_ok: bool,
    number_in_snippet_ok: bool,
    threshold: float,
) -> str:
    """A failed validation check always goes to review, regardless of how
    confident the model was -- confidence is the model's own self-estimate,
    not a substitute for the deterministic checks it might be wrong about.
    sanity_ok covers the cross-figure accounting checks (e.g. cash <= total
    assets) from src.validate.check_sanity. number_in_snippet_ok confirms
    the cited snippet actually contains the claimed value_as_stated, not
    just that the snippet is real text from the filing.
    """
    failed_validation = not (schema_ok and scale_ok and citation_ok and sanity_ok and number_in_snippet_ok)
    if failed_validation or confidence < threshold:
        return "needs_review"
    return "auto_accepted"


def _to_bool(value) -> bool:
    return value in (True, "True")


def load_joined_rows(exclude_unverifiable: bool = True) -> list[dict]:
    """Joins evaluate.py's per-figure outcomes with extract.py's validation
    flags and confidence from extractions.csv, on (ticker, figure). A
    filing whose financial-statements section parse.py never found has no
    extractions.csv row at all -- treated as confidence 0 with every check
    failed, so it always routes to needs_review.

    `exclude_unverifiable` defaults to True for precision/recall analysis,
    which needs ground truth to know if a figure was actually wrong. Pass
    False for anything modeling what the live system actually does (e.g.
    src/roi.py's per-filing routing counts) -- in production there's no
    XBRL ground truth at inference time, so every figure gets routed
    regardless of whether this evaluation could later verify it.
    """
    extractions = {
        (row["ticker"], row["figure"]): row
        for row in csv.DictReader(open(config.DATA_PROCESSED / "extractions.csv"))
    }
    evaluation = list(csv.DictReader(open(config.ROOT / "results" / "evaluation.csv")))

    rows = []
    for e in evaluation:
        if exclude_unverifiable and e["outcome"] in EXCLUDED_OUTCOMES:
            continue
        ext = extractions.get((e["ticker"], e["figure"]))
        rows.append(
            {
                "ticker": e["ticker"],
                "figure": e["figure"],
                "stratum": e["stratum"],
                "outcome": e["outcome"],
                "confidence": float(ext["confidence"]) if ext else 0.0,
                "schema_ok": _to_bool(ext["schema_ok"]) if ext else False,
                "scale_ok": _to_bool(ext["scale_ok"]) if ext else False,
                "citation_ok": _to_bool(ext["citation_ok"]) if ext else False,
                "sanity_ok": _to_bool(ext["sanity_ok"]) if ext else False,
                "number_in_snippet_ok": _to_bool(ext["number_in_snippet_ok"]) if ext else False,
            }
        )
    return rows


def routing_metrics(rows: list[dict], threshold: float) -> dict:
    needs_review, auto_accepted = [], []
    for r in rows:
        decision = route(
            r["confidence"],
            r["schema_ok"],
            r["scale_ok"],
            r["citation_ok"],
            r["sanity_ok"],
            r["number_in_snippet_ok"],
            threshold,
        )
        (needs_review if decision == "needs_review" else auto_accepted).append(r)

    tp = sum(1 for r in needs_review if r["outcome"] in WRONG_OUTCOMES)
    fp = len(needs_review) - tp
    fn = sum(1 for r in auto_accepted if r["outcome"] in WRONG_OUTCOMES)
    n_wrong = tp + fn

    return {
        "threshold": threshold,
        "precision": tp / (tp + fp) if (tp + fp) else None,
        "recall": (tp / n_wrong) if n_wrong else 1.0,  # nothing wrong to catch -> vacuously caught it all
        "share_auto_accepted": len(auto_accepted) / len(rows) if rows else None,
        "n_needs_review": len(needs_review),
        "n_auto_accepted": len(auto_accepted),
        "n_wrong_total": n_wrong,
    }


def threshold_sweep(rows: list[dict], thresholds: list[float] | None = None) -> list[dict]:
    return [routing_metrics(rows, t) for t in (thresholds or THRESHOLD_GRID)]


def pick_threshold(sweep: list[dict], recall_floor: float) -> dict:
    """Recall rises (monotonically, in practice) as the threshold rises --
    flagging more things for review catches more of the real errors, at
    the cost of a lower auto-accept share. So the best threshold is the
    *lowest* one that still clears the recall floor: any lower misses too
    many errors, any higher reviews more than necessary without catching
    more. Falls back to the most conservative threshold if nothing clears
    the floor at all.
    """
    candidates = [s for s in sweep if s["recall"] >= recall_floor]
    if candidates:
        return min(candidates, key=lambda s: s["threshold"])
    return max(sweep, key=lambda s: s["threshold"])


def cost_and_runtime_stats() -> dict:
    ledger = json.loads(config.LLM_COST_LEDGER.read_text())
    calls = ledger["calls"]
    timed = [c for c in calls if "duration_seconds" in c]

    durations = sorted(c["duration_seconds"] for c in timed)
    costs = [c["cost_usd"] for c in calls]

    return {
        "n_filings": len(calls),
        "total_cost_usd": round(ledger["total_usd"], 4),
        "avg_cost_usd_per_filing": sum(costs) / len(costs) if costs else None,
        "n_timed_calls": len(timed),
        "avg_runtime_seconds": sum(durations) / len(durations) if durations else None,
        "p95_runtime_seconds": durations[int(0.95 * (len(durations) - 1))] if durations else None,
    }


def _write_csv(path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def run(recall_floor: float = 0.90) -> tuple[list[dict], dict]:
    rows = load_joined_rows()
    sweep = threshold_sweep(rows)
    _write_csv(config.ROOT / "results" / "routing_sweep.csv", sweep)
    chosen = pick_threshold(sweep, recall_floor)
    return sweep, chosen


def print_report(sweep: list[dict], chosen: dict, recall_floor: float) -> None:
    print("Threshold sweep (precision/recall of needs_review, share auto-accepted):\n")
    for s in sweep:
        marker = "  <-- chosen" if s["threshold"] == chosen["threshold"] else ""
        precision = f"{s['precision']*100:5.1f}%" if s["precision"] is not None else " n/a "
        print(
            f"  t={s['threshold']:.2f}  precision={precision}  recall={s['recall']*100:5.1f}%  "
            f"auto_accepted={s['share_auto_accepted']*100:5.1f}%{marker}"
        )

    print(f"\nChosen threshold: {chosen['threshold']:.2f} (lowest threshold with recall >= {recall_floor*100:.0f}%)")
    print(
        f"  At this threshold: catches {chosen['recall']*100:.1f}% of real errors, "
        f"flags {chosen['n_needs_review']} of {chosen['n_needs_review']+chosen['n_auto_accepted']} figures for review, "
        f"auto-accepts {chosen['share_auto_accepted']*100:.1f}%."
    )

    stats = cost_and_runtime_stats()
    print(f"\nCost: ${stats['total_cost_usd']:.2f} total across {stats['n_filings']} API calls "
          f"(${stats['avg_cost_usd_per_filing']:.4f}/filing avg).")
    if stats["avg_runtime_seconds"] is not None:
        print(
            f"Runtime: {stats['avg_runtime_seconds']:.1f}s/filing avg, "
            f"{stats['p95_runtime_seconds']:.1f}s p95 (n={stats['n_timed_calls']} timed calls)."
        )


if __name__ == "__main__":
    RECALL_FLOOR = 0.90
    sweep, chosen = run(RECALL_FLOOR)
    print_report(sweep, chosen, RECALL_FLOOR)
