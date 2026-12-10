"""Milestone 5: renders the three charts for the README from the CSVs
already written by evaluate.py / route.py / roi.py -- run those first.

Run as `python -m src.charts`.
"""

import csv

import matplotlib

matplotlib.use("Agg")  # no display available; just write PNGs
import matplotlib.pyplot as plt

from src import config

OUT_DIR = config.ROOT / "results" / "charts"
FIGURES = ["revenue", "net_income", "total_assets", "long_term_debt", "cash"]
STRATA_ORDER = ["easy", "typical", "hard"]


def _read_csv(path):
    return list(csv.DictReader(open(path)))


def plot_threshold_sweep() -> None:
    rows = _read_csv(config.ROOT / "results" / "routing_sweep.csv")
    thresholds = [float(r["threshold"]) for r in rows]
    recall = [float(r["recall"]) * 100 for r in rows]
    auto_accepted = [float(r["share_auto_accepted"]) * 100 for r in rows]
    precision = [float(r["precision"]) * 100 if r["precision"] else None for r in rows]

    fig, ax = plt.subplots(figsize=(7, 4.5))
    ax.plot(thresholds, recall, marker="o", label="Recall of needs_review (% of real errors caught)")
    ax.plot(thresholds, auto_accepted, marker="o", label="Share auto-accepted")
    ax.plot(
        [t for t, p in zip(thresholds, precision) if p is not None],
        [p for p in precision if p is not None],
        marker="o",
        label="Precision of needs_review",
    )
    ax.axvline(0.95, color="gray", linestyle="--", linewidth=1, label="Chosen threshold (0.95)")
    ax.set_xlabel("Confidence threshold")
    ax.set_ylabel("%")
    ax.set_title("Routing trade-off across confidence thresholds")
    ax.legend(fontsize=8, loc="center left")
    ax.set_ylim(-5, 105)
    fig.tight_layout()
    fig.savefig(OUT_DIR / "threshold_sweep.png", dpi=150)
    plt.close(fig)


def plot_accuracy_by_stratum() -> None:
    rows = _read_csv(config.ROOT / "results" / "evaluation_summary.csv")
    by_stratum_figure = {(r["stratum"], r["figure"]): float(r["accuracy"]) * 100 for r in rows if r["accuracy"]}

    x = range(len(FIGURES))
    width = 0.25
    fig, ax = plt.subplots(figsize=(8, 4.5))
    for i, stratum in enumerate(STRATA_ORDER):
        values = [by_stratum_figure.get((stratum, figure), 0) for figure in FIGURES]
        offsets = [xi + (i - 1) * width for xi in x]
        ax.bar(offsets, values, width=width, label=stratum)

    ax.set_xticks(list(x))
    ax.set_xticklabels(FIGURES, rotation=20)
    ax.set_ylabel("Accuracy vs. XBRL ground truth (%)")
    ax.set_title("Extraction accuracy by stratum and figure")
    ax.legend()
    ax.set_ylim(0, 105)
    fig.tight_layout()
    fig.savefig(OUT_DIR / "accuracy_by_stratum.png", dpi=150)
    plt.close(fig)


def plot_roi_breakdown() -> None:
    rows = [r for r in _read_csv(config.ROOT / "results" / "roi.csv") if r["stratum"] != "weighted_overall"]
    rows.sort(key=lambda r: STRATA_ORDER.index(r["stratum"]))

    strata = [r["stratum"] for r in rows]
    baseline = [float(r["baseline_minutes"]) for r in rows]
    new_time = [float(r["new_time_minutes"]) for r in rows]

    x = range(len(strata))
    width = 0.35
    fig, ax = plt.subplots(figsize=(6.5, 4.5))
    ax.bar([xi - width / 2 for xi in x], baseline, width=width, label="Manual baseline")
    ax.bar([xi + width / 2 for xi in x], new_time, width=width, label="With tool (incl. review time)")

    for xi, (b, n) in zip(x, zip(baseline, new_time)):
        # new_time - baseline: negative = time saved (shown as e.g.
        # "-10.3min"), positive = the tool takes longer than doing it by
        # hand (can happen on hard filings, where nearly every figure ends
        # up flagged for review anyway).
        delta = n - b
        ax.annotate(f"{delta:+.1f}min", (xi, max(b, n) + 1), ha="center", fontsize=9)

    ax.set_xticks(list(x))
    ax.set_xticklabels(strata)
    ax.set_ylabel("Minutes per filing")
    ax.set_title("Analyst time per filing: manual baseline vs. with tool")
    ax.set_ylim(0, max(baseline + new_time) * 1.2)
    ax.legend()
    fig.tight_layout()
    fig.savefig(OUT_DIR / "roi_breakdown.png", dpi=150)
    plt.close(fig)


def run() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    plot_threshold_sweep()
    plot_accuracy_by_stratum()
    plot_roi_breakdown()


if __name__ == "__main__":
    run()
    print(f"Wrote charts to {OUT_DIR}")
