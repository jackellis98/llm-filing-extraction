# LLM Financial Figure Extraction, Evaluated Like a Pilot

**The question:** can an LLM reliably pull 5 key financial figures out of messy, unstructured 10-K filings — with enough auditability and self-awareness about its own mistakes that a human only needs to check the parts it's unsure about?

**The business case:** a PE or lending analyst manually pulls these figures out of filings today. This tool drafts them with citations and a confidence score; the analyst reviews only what's flagged. Built and evaluated the way an applied-AI team would pitch it to a client: baseline first, stratified evaluation (not just the easy cases), auditable citations, staged gates, and a weighted ROI number.

## Results at a glance

36 real 10-Ks, 6 industries, 3 size tiers (large/mid/small), 5 figures each (revenue, net income, total assets, total debt, cash), checked against SEC XBRL ground truth.

| Metric | Result | Gate |
|---|---|---|
| Citation validity (cited snippet really contains the number) | **100%** | ✅ ≥95% |
| Weighted accuracy, easy + typical filings | **87.1%** | ✅ ≥85% |
| Confirmed fabrications (no citation backing) | **0** | ✅ = 0 |
| Weighted accuracy, all filings (incl. hard cases) | 75.3% | — informational |
| Net savings per filing (weighted, at chosen threshold) | **$14.51** | analyst time saved − API cost |
| Cost per filing | $0.028 | tokens, Claude Sonnet 5.5 |
| Latency per filing | ~5.0s avg | 6.4s p95 |
| Total spend, this project | $3.00 of a $10 cap | — |

**Bottom line:** the tool is accurate and auditable on well-standardized filings, and honest about its limits on messy ones — it degrades to "not reported" rather than hallucinating. But confidence scores don't separate right-from-wrong as cleanly as hoped, so catching most real errors still means routing about half of all figures to a human (see [Limitations](#limitations)).

![Routing trade-off across confidence thresholds](results/charts/threshold_sweep.png)

## How it works

```
Fetch → Parse → Extract (LLM) → Validate → Route → Evaluate
```

1. **Fetch** (deterministic) — SEC EDGAR filing lists, 10-K documents, and XBRL company facts, cached locally.
2. **Parse** (deterministic) — locates the financial-statements section in each filing's HTML. Filers caption these wildly inconsistently (case, wording, headings split across lines, idiosyncratic numbering like "Statement 1"); income statement and balance sheet are located independently and concatenated, with a fallback for filers that caption neither.
3. **Extract** (LLM, Claude Sonnet 5.5) — structured tool-use output: value, stated unit/scale, normalized USD, verbatim source snippet, section reference, and a calibrated confidence score per figure. Responses are cached by (filing, prompt version) so re-running costs nothing.
4. **Validate** (deterministic) — schema check, scale-normalization recomputation, cross-figure accounting sanity checks (cash ≤ assets, non-negativity), and a check that the cited snippet is a real substring of the source text.
5. **Route** (deterministic) — `needs_review` if confidence is below a threshold *or* any validation check failed; `auto_accepted` otherwise. A failed check always wins over high confidence.
6. **Evaluate** — compares every figure to SEC XBRL ground truth within a tolerance, stratified by filing difficulty.

## Evaluation design

**Strata**, decided before looking at results (not fit to outcomes):
- **easy** — both statement headings matched cleanly by caption, and a large-cap filer (more standardized, audited filings)
- **hard** — neither heading matched; the parser fell back to a blind window before the footnotes
- **typical** — everything else

**Assumed realistic mix** for the weighted metrics: 20% easy / 50% typical / 30% hard — a real analyst's filing pile skews toward messier mid/small-cap filings, not mostly clean large-caps.

**Outcome taxonomy** (this mattered more than expected — see below): `correct`, `wrong_value`, `missed` (ground truth exists, nothing extracted), `correct_absent` (ground truth and extraction agree nothing exists), `fabricated` (value invented, no citation backing), and `unverifiable` (the LLM cited a real number in the filing, but our XBRL tag mapping couldn't find ground truth to check it against — a data-coverage gap, not a model error, and excluded from accuracy denominators rather than penalizing the model for it).

**Routing quality:** treats "the extraction is actually wrong" as the positive class. Swept the confidence threshold 0→1 and picked the **lowest threshold that still catches ≥90% of real errors** (a recall floor) — minimizing unnecessary review while meeting a stated bar on catching mistakes.

![Extraction accuracy by stratum and figure](results/charts/accuracy_by_stratum.png)

## ROI

Assumptions (stated, not measured — see `src/config.py`): a $75/hr analyst; manual baseline of 15/20/30 minutes per filing (easy/typical/hard — harder filings take longer to even locate the numbers by hand); 3 minutes to review one flagged figure; 0.3 minutes to skim one auto-accepted figure; 2 minutes of overhead per filing.

![Analyst time per filing: manual baseline vs. with tool](results/charts/roi_breakdown.png)

| Threshold | Net savings/filing | Time saved/filing |
|---|---|---|
| 0.85 (lower recall floor) | $17.97 | 14.4 min |
| 0.90 | $16.52 | 13.2 min |
| **0.95 (chosen, 90% recall floor)** | **$14.51** | **11.6 min** |

The gap between thresholds is the real trade-off: a lower bar on catching errors buys meaningfully more savings, at the cost of catching fewer real mistakes.

## Limitations

- **Parsing gaps on long/unusually-captioned filings.** 4 of 36 companies (Caterpillar, Hurco, ExxonMobil, Range Resources) have idiosyncratic statement captions or very long documents that the section-locator doesn't handle well, driving the "hard" stratum's low accuracy (notably total_assets). The failure mode is safe — the LLM reports "not reported" rather than guessing — but it means those filings' review burden is high.
- **XBRL tag-mapping gaps**, mostly at banks (JPMorgan, East West Bancorp, Cullen/Frost, CNB Financial), which don't report revenue/debt under a single standard tag. 5 figures across the dataset are "unverifiable" for this reason — likely correct (citations check out), just not checkable against our ground truth source.
- **Confidence calibration is imperfect.** Hitting a 90% recall floor on real errors requires flagging roughly half of all figures — confidence alone doesn't separate right from wrong as cleanly as a production system would want. A real deployment would likely need a second, cheaper validation signal beyond the model's self-reported confidence.
- **Small, curated sample.** 36 companies, one filing each, one model, one prompt version. Not a claim about accuracy at scale — a feasibility check, stratified and evaluated honestly rather than sized for statistical power.
- **ROI assumptions are stated judgment calls**, not measured baselines (no real analyst time was clocked for this project).

## Running it

```bash
python -m src.fetch           # fetch + cache filings and XBRL facts (milestone 1)
python -m src.run_extraction  # parse + extract + validate (milestone 2)
python -m src.evaluate        # compare to XBRL ground truth (milestone 3)
python -m src.route           # confidence routing + threshold sweep (milestone 4)
python -m src.roi             # ROI estimate (milestone 5)
python -m src.charts          # regenerate the charts above
```

Requires `SEC_USER_AGENT` and `ANTHROPIC_API_KEY` in `.env` (see `.env.example`). All API responses are cached, so re-running after the first time costs nothing until the cache is deliberately invalidated (bump `PROMPT_VERSION` in `src/config.py`).
