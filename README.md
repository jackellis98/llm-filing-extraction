# LLM Financial Figure Extraction, Evaluated Like a Pilot

**The question:** can an LLM reliably pull 5 key financial figures out of messy, unstructured 10-K filings — with enough auditability and self-awareness about its own mistakes that a human only needs to check the parts it's unsure about?

**The business case:** a PE or lending analyst manually pulls these figures out of filings today. This tool drafts them with citations and a confidence score; the analyst reviews only what's flagged. Built and evaluated the way an applied-AI team would pitch it to a client: baseline first, stratified evaluation (not just the easy cases), auditable citations, staged gates, and a weighted ROI number.

## Results at a glance

36 real 10-Ks, 6 industries, 3 size tiers (large/mid/small), 5 figures each (revenue, net income, total assets, long-term debt, cash), checked against SEC XBRL ground truth.

| Metric | Result | Gate |
|---|---|---|
| Citation validity (cited snippet really contains the number) | **99.3%** | ✅ ≥95% |
| Weighted accuracy, easy + typical filings | **95.9%** | ✅ ≥85% |
| Confirmed fabrications (no citation backing) | **0** | ✅ = 0 |
| Weighted accuracy, all filings (incl. hard cases) | 82.1% | — informational |
| Net savings per filing (weighted, at chosen threshold)* | **-$6.46** | analyst time saved − API cost − priced risk of missed errors |
| Cost per filing | $0.028 | tokens, Claude Sonnet 5.5 |
| Latency per filing | ~5.2s avg | 6.5s p95 |
| Total spend, this project | $4.02 of a $10 cap | — |

\* See [What changed in v2](#what-changed-in-v2) and [ROI](#roi) — this number went negative in v2 not because extraction got worse (it improved), but because v2 is the first version to put a dollar price on the risk of an error slipping through undetected.

**Bottom line:** the tool is accurate and auditable on well-standardized filings, and honest about its limits on messy ones — it degrades to "not reported" rather than hallucinating. Confidence scores don't separate right-from-wrong as cleanly as hoped, so catching 96.7% of real errors still means routing about a third of all figures to a human (see [Limitations](#limitations)). And once the ROI model prices the cost of an error that slips through undetected, the headline savings number goes negative at this project's stated placeholder price — a deliberate choice to stop hiding that risk, not a regression in the tool itself.

![Routing trade-off across confidence thresholds](results/charts/threshold_sweep.png)

## What changed in v2

A review of every module surfaced five issues, each fixed in its own commit with tests, after copying the original results to [`results/v1/`](results/v1) for comparison. The parser and the difficulty-stratum definitions were left alone this round, so the before/after comparison stays fair.

**Three-way comparison**, to separate "the answer key was wrong" from "the model's answers got better": (a) the original v1 extractions scored against the original v1 ground truth; (b) those *same* v1 extractions, recovered from the on-disk LLM response cache with no new API calls, re-scored against the corrected v2 ground truth; (c) fresh v2 extractions, under the corrected prompt, against the v2 ground truth.

| Metric | (a) v1 extractions / v1 ground truth | (b) v1 extractions / v2 ground truth | (c) v2 extractions / v2 ground truth |
|---|---|---|---|
| Citation validity | 100% | 100% | 99.3% |
| Weighted accuracy, easy + typical | 87.1% | 90.8% | 95.9% |
| Weighted accuracy, all filings | 75.3% | 77.4% | 82.1% |
| Confirmed fabrications | 0 | 0 | 0 |

(a)→(b) is the answer-key change: holding the model's original answers fixed and only correcting the ground-truth tag mapping (fix 1) and the restated-value guard (fix 5) already closes part of the accuracy gap. (b)→(c) is the prompt change: holding the corrected ground truth fixed and re-asking the model under the clearer v2 wording (fix 1) closes the rest. Citation validity ticks down slightly in (c), not up — one figure (Hurco's net income) now returns a bare-number snippet pulled from a table whose formatting breaks the exact-substring match against the parsed statement text; the *value* itself is still correct, so this is a minor citation-matching miss, not a wrong answer.

1. **Metric definitions were misaligned with ground truth.** The prompt asked for "consolidated net income" — ambiguous between net income before and after noncontrolling interests — while the ground-truth tag (`NetIncomeLoss`) is always *after* (attributable to the parent). Walmart's v1 extraction took the pre-NCI line ($22,270M) when the correct, attributable-to-parent figure was $21,893M, a confirmed 1.7% miss purely from prompt ambiguity (see the [walkthrough](#one-figure-start-to-finish-walmarts-net-income) below). Revenue had the opposite problem: the old tag order preferred narrow "contract revenue" tags over the broader grand-total tag, so for a company like Cato (whose real "Total revenues" line is $653.8M) the *ground truth* picked a smaller tag ($646.8M) and marked a correct extraction wrong. Total debt was redefined as **long-term debt, strictly excluding the current portion** — the prompt said "long-term debt" but `TAG_MAP` mixed in tags XBRL itself documents as *combined* short+long debt; those were removed, keeping only tags documented as noncurrent-only (and dropping the generic `LongTermDebt` tag, which didn't reconcile with any other debt tag for Honeywell). `PROMPT_VERSION` bumped to v4 to force a fresh, uncached run.
2. **Sanity-check failures didn't affect routing.** `validate.py` computed cross-figure sanity checks (e.g. cash ≤ total assets) but nothing downstream read the result. Each check now names which figure(s) it implicates, and routing treats a sanity failure like any other failed validation check. No sanity check actually fails anywhere in this dataset, so this is a guard against a failure mode this sample doesn't happen to hit, not a fix to an observed bug.
3. **Citations weren't checked for containing the reported number.** `check_citation()` only confirmed the snippet appears in the source text — not that the *value the model reported* appears in that snippet. Added a tolerant number-matching check (`$`, commas, parenthesized negatives split across lines, decimals) as a `number_in_snippet_ok` column, wired into routing the same way. It catches 5 genuine cases, e.g. Caterpillar's long-term debt (a figure summed from two segment numbers that are never actually added together in the cited text) and Range Resources' long-term debt (the cited snippet contains no number at all).
4. **The ROI model didn't price the risk of an error slipping through.** Net savings only ever counted analyst time; it never charged anything for a wrong figure getting auto-accepted and nobody catching it. Added a stated, adjustable `COST_PER_MISSED_ERROR_USD` ($500, a placeholder) and a weighted break-even figure, and made review-time-per-flagged-figure stratum-aware (2/3/8 minutes for easy/typical/hard — a hard-stratum review is close to doing the figure by hand, since the parser often never found the real statement). See [ROI](#roi) for what this does to the headline number.
5. **Ground truth could pick up a restated value from a later filing.** `get_annual_fact()` didn't distinguish between two XBRL datapoints for the same fiscal-year end filed in different years. It now prefers the datapoint whose accession number matches the filing actually being extracted from. No row in this dataset's final output changed because of this — it's a safeguard against a case this sample doesn't happen to hit, not a fix to a bug that changed any current number.

Not everything that changed traces back to one of the five fixes above — a little is plain call-to-call variance from re-running the LLM. Caterpillar's cash figure, for instance, went from "not reported" in v1 to correctly extracted in v2, even though the prompt wording for that figure is identical in both versions.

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

## One figure, start to finish: Walmart's net income

1. **Fetch** — Walmart's FY2026 10-K and XBRL company facts are already cached locally.
2. **Parse** — both statement headings matched cleanly (`method=both_headings`) → stratum `easy`.
3. **Extract** — asked for `net_income`, Claude returns `value_as_stated: 21893` (USD millions) → `normalized_usd: $21,893,000,000`, `source_snippet: "Consolidated net income attributable to Walmart\n$\n21,893"`, `section_reference: "Consolidated Statements of Income"`, `confidence: 0.98` ("Attributable-to-parent line, FY2026.").
4. **Validate** — all five checks pass: schema, scale (21,893 × 1,000,000 matches the normalized value), citation (the snippet is a real substring of the parsed statement text), number-in-snippet (21,893 actually appears in the snippet), and sanity (no cross-figure failures for this filing).
5. **Route** — confidence (0.98) clears the chosen threshold (0.95) and every check passed → `auto_accepted`.
6. **Evaluate** — ground truth is XBRL's `NetIncomeLoss` tag, $21,893,000,000. Exact match → `correct`.

Why this figure: the same filing also has a `ProfitLoss` tag, $22,270,000,000 — Walmart's net income *before* removing the portion attributable to noncontrolling interests. The v1 prompt said only "consolidated net income," which doesn't disambiguate the two, and the v1 extraction for this exact filing took the $22,270,000,000 line — a confirmed 1.7% miss, outside the evaluation tolerance, with nothing to do with parsing or ground truth, purely a prompt-wording gap (fix 1 in [What changed in v2](#what-changed-in-v2)). The v2 prompt now says explicitly: if the statement shows both a consolidated total and a separate "net income attributable to [Company]" line, use the attributable-to-parent line — which is what produced the correct $21,893,000,000 result above.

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

Assumptions (stated, not measured — see `src/config.py`): a $75/hr analyst; manual baseline of 15/20/30 minutes per filing (easy/typical/hard); review time per flagged figure is stratum-aware (2/3/8 minutes — a hard-stratum review is close to doing the whole figure by hand, since the parser often never found the real statement); 0.3 minutes to skim one auto-accepted figure; 2 minutes of overhead per filing; and, new in v2, a stated **$500 cost per missed error** — the downstream cost of a wrong figure that slips through auto-accepted, undetected.

![Analyst time per filing: manual baseline vs. with tool](results/charts/roi_breakdown.png)

**Pricing that risk flips the sign of the headline number**, and that's the point of adding it. At the chosen threshold, weighted net savings is **-$6.46/filing** — not because accuracy got worse (see [What changed in v2](#what-changed-in-v2)), but because exactly one error in this 36-filing dataset slips through auto-accepted (CVX's cash figure, about 14% off its true value, at 0.97 confidence), and pricing that single miss at $500 outweighs the time saved across the other 35 filings. The weighted **break-even cost per missed error is $274**: below that price the tool is net-positive, above it the time saved isn't worth the undetected-error risk. Whether a wrong figure reaching a lending or PE memo really costs $500, $274, or something else isn't something this project measures — that's exactly why it's a named, adjustable constant in `config.py` rather than buried in the math.

| Threshold | Net savings/filing | Time saved/filing |
|---|---|---|
| 0.85 (lower recall floor) | -$103.46 | +11.2 min |
| 0.90 | -$105.55 | +9.5 min |
| **0.95 (chosen, 90% recall floor)** | **-$6.46** | **+6.3 min** |

The swing at 0.85/0.90 isn't a smooth trade-off — it's almost entirely one filing. At those lower thresholds, ExxonMobil's model confidently (0.9) declares all 5 figures "not reported," when all 5 are real, XBRL-reported values — so instead of one visible parsing gap (already called out in [Limitations](#limitations)), it becomes 5 silent missed errors at $500 each.

Holding the threshold at 0.95 and varying the new assumptions one at a time (full sweep in `results/roi_sensitivity.csv`):

| Assumption | Net savings/filing |
|---|---|
| Cost per missed error → $0 | +$7.82 |
| Cost per missed error → $250 | +$0.68 |
| **Cost per missed error → $500 (chosen)** | **-$6.46** |
| Cost per missed error → $1,000 | -$20.75 |
| Cost per missed error → $2,000 | -$49.32 |
| Review time ×0.5 / ×1.5 | +$1.55 / -$14.48 |
| Baseline time ×0.8 / ×1.2 | -$11.96 / -$0.96 |

## Limitations

- **Parsing gaps on long/unusually-captioned filings.** 4 of 36 companies (Caterpillar, Hurco, ExxonMobil, Range Resources) have idiosyncratic statement captions or very long documents that the section-locator doesn't handle well, driving the "hard" stratum's low accuracy (notably total_assets). The failure mode is usually safe — the LLM reports "not reported" rather than guessing — but as the ROI sensitivity table above shows, a cluster of confidently-wrong "not reported" calls on one of these filings can be expensive once a missed-error cost is priced in.
- **XBRL tag-mapping gaps.** 8 figures across the dataset are "unverifiable" (the LLM cited a real, plausible number, but no XBRL tag cleanly matches it): 5 long-term-debt figures (Dick's Sporting Goods, JPMorgan, Bank of America, Cullen/Frost, Matador Resources) at filers that don't report a clean noncurrent-only debt tag, and 3 revenue figures (Asure Software, East West Bancorp, CNB Financial) at smaller filers whose XBRL facts don't carry any of the mapped revenue tags for this fiscal year. The stricter long-term-debt definition in v2 widened this list from 5 to 8 — a stated trade-off for a cleaner, less ambiguous definition.
- **A stricter prompt can trade a confident wrong answer for an honest "can't tell."** Johnson & Johnson's long-term debt went from a confident-but-wrong combined figure in v1 to "not reported" at 0.4 confidence in v2 — the model declined rather than guess at the noncurrent-only split in a messy, fallback-parsed filing. Both outcomes already count as failures for accuracy, and 0.4 confidence would be flagged for review either way — but it's a reminder that tightening a definition doesn't just fix cases, it can also surface honest uncertainty where there used to be false confidence.
- **Confidence calibration is imperfect.** Hitting a 90% recall floor on real errors requires flagging about a third of all figures (63.4% auto-accepted at the chosen threshold) — confidence alone doesn't separate right from wrong as cleanly as a production system would want, and it can be overconfident in the wrong direction: ExxonMobil's model declares all 5 figures "not reported" at 0.9 confidence, when all 5 exist in XBRL. A real deployment would likely need a second, cheaper validation signal beyond the model's self-reported confidence.
- **Small, curated sample.** 36 companies, one filing each, one model, one prompt version (now v4). Not a claim about accuracy at scale — a feasibility check, stratified and evaluated honestly rather than sized for statistical power.
- **ROI assumptions are stated judgment calls, not measured baselines** — including, new in v2, the $500-per-missed-error price and the per-stratum review-time estimates. No real analyst time was clocked, and no real cost of an undetected error was measured, for this project.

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
