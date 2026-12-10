"""Milestone 3: compares the LLM's extractions against SEC XBRL ground
truth, stratified by filing difficulty, with a weighted overall accuracy,
an error-type breakdown, and pass/fail against gates set before the run.

Run as `python -m src.evaluate` after `python -m src.run_extraction`.
"""

import csv
import json
from collections import Counter

from src import config
from src.extract import FIGURES
from src.parse import parse_filing
from src.xbrl import get_annual_fact

# Outcomes that count as "correct" for accuracy purposes.
CORRECT_OUTCOMES = {"correct", "correct_absent"}

# "unverifiable" can't be scored against ground truth at all (see
# classify_outcome) and is excluded from every accuracy denominator, not
# just kept out of CORRECT_OUTCOMES -- counting it as either right or wrong
# would blame the model for a gap in our XBRL tag mapping.
EXCLUDED_FROM_ACCURACY = {"unverifiable"}


def compute_stratum(parse_method: str, size_bucket: str) -> str:
    """Difficulty is derived from how the filing was parsed and how big the
    company is -- both known before the LLM ever sees the text, so a
    stratum can't be fit to how well the extraction happened to go.
    """
    if parse_method == "fallback":
        return "hard"
    if parse_method == "both_headings" and size_bucket == "large":
        return "easy"
    return "typical"


def classify_outcome(gt_value: float | None, extraction: dict | None, tolerance: float) -> str:
    """Compares one figure's extraction to its XBRL ground truth.

    "Not reported" is only wrong when the ground truth says otherwise --
    a company that genuinely has no debt tag in XBRL and is correctly
    reported as "not reported" by the LLM is a correct answer, not a miss.

    When the ground truth is missing but the LLM reported a value anyway,
    that's only evidence of a hallucination ("fabricated") if the cited
    snippet doesn't actually back it up. If citation_ok is true, the number
    really is in the filing -- gt_value is missing because our XBRL tag
    mapping didn't resolve it (a known gap, e.g. banks with no single
    "revenue" or "debt" concept -- see config.TAG_MAP's comments), not
    because the model invented something. That case is "unverifiable": we
    genuinely can't judge it against ground truth either way.
    """
    reported = bool(extraction and extraction.get("reported"))

    if gt_value is None:
        if not reported:
            return "correct_absent"
        return "unverifiable" if extraction.get("citation_ok") else "fabricated"

    if not reported:
        return "missed"

    extracted = extraction["normalized_usd"]
    if gt_value == 0:
        return "correct" if extracted == 0 else "wrong_value"
    return "correct" if abs(extracted - gt_value) / abs(gt_value) <= tolerance else "wrong_value"


def _load_extractions() -> dict[tuple[str, str], dict]:
    rows = csv.DictReader(open(config.DATA_PROCESSED / "extractions.csv"))
    out = {}
    for row in rows:
        row["reported"] = row["reported"] == "True"
        row["citation_ok"] = row["citation_ok"] == "True"
        row["normalized_usd"] = float(row["normalized_usd"]) if row["normalized_usd"] else None
        row["confidence"] = float(row["confidence"]) if row["confidence"] else None
        out[(row["ticker"], row["figure"])] = row
    return out


def run() -> tuple[list[dict], list[dict]]:
    manifest = list(csv.DictReader(open(config.MANIFEST_CSV)))
    extractions = _load_extractions()

    companyfacts_cache: dict[str, dict] = {}
    rows = []
    for entry in manifest:
        if entry["status"] != "ok":
            continue

        cik = entry["cik"]
        if cik not in companyfacts_cache:
            companyfacts_cache[cik] = json.loads((config.COMPANYFACTS_DIR / f"CIK{cik}.json").read_text())
        companyfacts = companyfacts_cache[cik]

        section = parse_filing(entry["filing_path"])
        stratum = compute_stratum(section["method"], entry["size_bucket"])

        for figure in FIGURES:
            _tag_used, gt_value = get_annual_fact(
                companyfacts, config.TAG_MAP[figure], entry["fiscal_year_end"], entry["accession_number"]
            )
            extraction = extractions.get((entry["ticker"], figure))
            outcome = classify_outcome(gt_value, extraction, config.EVALUATION_TOLERANCE)

            rows.append(
                {
                    "ticker": entry["ticker"],
                    "size_bucket": entry["size_bucket"],
                    "industry": entry["industry"],
                    "stratum": stratum,
                    "parse_method": section["method"],
                    "figure": figure,
                    "gt_value": gt_value,
                    "extracted_value": extraction["normalized_usd"] if extraction else None,
                    "reported": extraction["reported"] if extraction else False,
                    "outcome": outcome,
                    "citation_ok": extraction["citation_ok"] if extraction else None,
                    "confidence": extraction["confidence"] if extraction else None,
                }
            )

    summary = _summarize(rows)
    _write_csv(config.ROOT / "results" / "evaluation.csv", rows)
    _write_csv(config.ROOT / "results" / "evaluation_summary.csv", summary)
    return rows, summary


def _summarize(rows: list[dict]) -> list[dict]:
    summary = []
    strata = sorted(set(r["stratum"] for r in rows))
    for stratum in strata:
        for figure in FIGURES:
            all_rows = [r for r in rows if r["stratum"] == stratum and r["figure"] == figure]
            if not all_rows:
                continue
            scorable = [r for r in all_rows if r["outcome"] not in EXCLUDED_FROM_ACCURACY]
            correct = sum(1 for r in scorable if r["outcome"] in CORRECT_OUTCOMES)
            summary.append(
                {
                    "stratum": stratum,
                    "figure": figure,
                    "n": len(scorable),
                    "accuracy": correct / len(scorable) if scorable else None,
                    "unverifiable_n": len(all_rows) - len(scorable),
                }
            )
    return summary


def weighted_accuracy(rows: list[dict], weights: dict[str, float]) -> float:
    """Overall accuracy across the given strata, weighted by `weights`
    (renormalized to sum to 1 over just those strata)."""
    total_weight = sum(weights.values())
    result = 0.0
    for stratum, weight in weights.items():
        subset = [r for r in rows if r["stratum"] == stratum and r["outcome"] not in EXCLUDED_FROM_ACCURACY]
        if not subset:
            continue
        correct = sum(1 for r in subset if r["outcome"] in CORRECT_OUTCOMES)
        result += (weight / total_weight) * (correct / len(subset))
    return result


def citation_validity_rate(rows: list[dict]) -> float:
    reported = [r for r in rows if r["reported"]]
    if not reported:
        return 1.0
    return sum(1 for r in reported if r["citation_ok"]) / len(reported)


def compute_gates(rows: list[dict]) -> dict[str, dict]:
    citation_rate = citation_validity_rate(rows)
    easy_typical_accuracy = weighted_accuracy(
        rows, {k: v for k, v in config.STRATUM_WEIGHTS.items() if k in ("easy", "typical")}
    )
    fabricated = sum(1 for r in rows if r["outcome"] == "fabricated")

    return {
        "citation_validity": {
            "pass": citation_rate >= config.CITATION_VALIDITY_GATE,
            "value": citation_rate,
            "threshold": config.CITATION_VALIDITY_GATE,
        },
        "weighted_accuracy_easy_typical": {
            "pass": easy_typical_accuracy >= config.WEIGHTED_ACCURACY_GATE,
            "value": easy_typical_accuracy,
            "threshold": config.WEIGHTED_ACCURACY_GATE,
        },
        "zero_fabrication": {
            "pass": fabricated == 0,
            "value": fabricated,
            "threshold": 0,
        },
    }


def error_examples(rows: list[dict], top_n: int = 5, examples_per_type: int = 3) -> list[dict]:
    """Most common genuine failure types (excludes both correct outcomes
    and "unverifiable", which is a ground-truth gap, not a model error --
    see classify_outcome), each with a few concrete examples."""
    failures = [r for r in rows if r["outcome"] not in CORRECT_OUTCOMES and r["outcome"] not in EXCLUDED_FROM_ACCURACY]
    counts = Counter(r["outcome"] for r in failures)

    out = []
    for outcome, count in counts.most_common(top_n):
        examples = [r for r in failures if r["outcome"] == outcome][:examples_per_type]
        out.append(
            {
                "outcome": outcome,
                "count": count,
                "examples": [
                    {
                        "ticker": r["ticker"],
                        "figure": r["figure"],
                        "stratum": r["stratum"],
                        "gt_value": r["gt_value"],
                        "extracted_value": r["extracted_value"],
                    }
                    for r in examples
                ],
            }
        )
    return out


def _write_csv(path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def print_report(rows: list[dict], summary: list[dict]) -> None:
    print("Accuracy by stratum and figure (excludes unverifiable rows; see note below):\n")
    for row in summary:
        acc = f"{row['accuracy']*100:5.1f}%" if row["accuracy"] is not None else " n/a "
        note = f"  [+{row['unverifiable_n']} unverifiable]" if row["unverifiable_n"] else ""
        print(f"  {row['stratum']:8} {row['figure']:14} {acc}  (n={row['n']}){note}")

    print(f"\nCitation validity rate: {citation_validity_rate(rows)*100:.1f}%")
    print(f"Weighted overall accuracy (mix={config.STRATUM_WEIGHTS}): {weighted_accuracy(rows, config.STRATUM_WEIGHTS)*100:.1f}%")

    print("\nGates:")
    for name, result in compute_gates(rows).items():
        status = "PASS" if result["pass"] else "FAIL"
        print(f"  [{status}] {name}: {result['value']} (threshold {result['threshold']})")

    print("\nTop error types (model's fault):")
    for error in error_examples(rows):
        print(f"  {error['outcome']} ({error['count']})")
        for ex in error["examples"]:
            print(f"    {ex['ticker']:6} {ex['figure']:14} gt={ex['gt_value']}  extracted={ex['extracted_value']}")

    unverifiable = [r for r in rows if r["outcome"] == "unverifiable"]
    if unverifiable:
        print(
            f"\nUnverifiable (cited, but no XBRL ground truth to check against -- "
            f"a tag-mapping gap, not a model error): {len(unverifiable)}"
        )
        for r in unverifiable[:5]:
            print(f"    {r['ticker']:6} {r['figure']:14} extracted={r['extracted_value']}")


if __name__ == "__main__":
    rows, summary = run()
    print_report(rows, summary)
