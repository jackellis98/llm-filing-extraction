# Project: LLM Financial Figure Extraction with a Pilot-Style Evaluation

## Who I am and why this project exists

I'm Jack, a Senior Data Scientist with ~5 years at Geotab building production ML for collision detection (rare-event classification on high-volume sensor data, XGBoost, Airflow, BigQuery). I'm strong on evaluation design, labeling, imbalanced data and precision/recall trade-offs. I have **not** built an LLM application in production before, so this project is how I learn that, and it's a portfolio piece for my job search.

The target audience is applied AI teams that build LLM pilots for business clients, especially teams that care about measurable ROI (for example Teragonia's Astra Labs). Their published approach, which this project should reflect:

1. **Outcome first.** Define the business number being improved and price the value before building. "Hours saved" only counts if it turns into dollars.
2. **Baseline first.** Measure the current state with the same definitions used to judge success.
3. **Right tool per step.** Deterministic code for rule-based steps (fetching, parsing, validation). The LLM only for messy inputs, and it reports a confidence score. Low-confidence results go to a human. A human approves final decisions.
4. **Realistic, stratified evaluation.** Don't test on easy samples only. Split cases into easy / typical / hard, report each, then weight by each stratum's share of the real workload.
5. **Auditability.** Every extracted figure links back to its source (page/section and the exact text snippet) so a reviewer can verify it quickly.
6. **Staged gates.** Clear pass/fail criteria at each stage (historical cases → live-like cases → expansion).

## What we're building

A pipeline that extracts key financial figures from public company annual reports (10-K filings), with source citations and confidence scores, and an evaluation harness that checks results against the SEC's structured XBRL data as ground truth.

**Business framing for the README:** an analyst at a PE firm or lender spends time pulling figures out of filings. The tool drafts the figures with citations; the analyst reviews only what's flagged. We estimate time saved, minus API cost, on a realistic mix of filings.

## Scope (keep it small; finish before expanding)

- **Filings:** 30–50 recent 10-Ks from a mix of large, mid and small companies across a few industries.
- **Figures (fiscal year totals):** Revenue, Net income, Total assets, Total debt (or long-term debt), Cash and cash equivalents.
- **Ground truth:** XBRL company facts from SEC EDGAR for the same fiscal year.

## Data sources and gotchas

- SEC EDGAR APIs (public, free):
  - Company filings list: `https://data.sec.gov/submissions/CIK##########.json`
  - XBRL company facts: `https://data.sec.gov/api/xbrl/companyfacts/CIK##########.json`
  - CIK is zero-padded to 10 digits.
- EDGAR requires a descriptive `User-Agent` with contact info and limits request rate (stay well under 10 requests/second). Read the contact string from an environment variable `SEC_USER_AGENT`; never hard-code personal info.
- Cache every download locally (`data/raw/`) so we never re-fetch.
- Known traps to handle and document:
  - The same concept uses different XBRL tags across companies (e.g. `Revenues` vs `RevenueFromContractWithCustomerExcludingAssessedTax`). Keep an explicit tag-mapping table per figure.
  - Match the correct fiscal period and filing (10-K, full year, not quarterly; watch amended filings).
  - Units and scale: filings often state "in thousands" or "in millions". Normalize to USD before comparing.
  - Some figures legitimately don't exist for a company (e.g. no debt). Handle "not reported" as a valid answer, not an error.

## Architecture

1. **Fetch** (deterministic): list filings, download 10-K documents and XBRL facts, cache.
2. **Parse** (deterministic): convert filing HTML to text, locate likely financial statement sections, keep page/section markers for citations.
3. **Extract** (LLM): Anthropic API (Claude), structured output (JSON via tool use or a strict schema). For each figure return: value, unit/scale as stated, normalized USD value, source snippet, section/page reference, and a confidence score with a short reason. Model name configurable via env/config.
4. **Validate** (deterministic): schema checks, scale normalization, simple accounting sanity checks (e.g. cash ≤ total assets), and a check that the cited snippet actually contains the number.
5. **Route:** low confidence or failed validation → `needs_review`. Everything else → `auto_accepted`.
6. **Evaluate:** compare to XBRL within a tolerance (e.g. ±0.5% or rounding of stated scale).

## Evaluation design (this is the part to make excellent)

- **Strata:** define easy / typical / hard up front with a documented rule (e.g. by company size, filing complexity, or whether figures need scale conversion or tag mapping). Report metrics per stratum, then a weighted overall using an assumed realistic mix (state the assumption).
- **Metrics:**
  - Extraction accuracy per figure and per stratum (within tolerance).
  - Citation validity rate (snippet really contains the value).
  - Routing quality: treat "extraction is wrong" as the positive class; report precision and recall of `needs_review`, and the share of figures auto-accepted. Show the trade-off curve across confidence thresholds and pick a threshold with a stated rationale (e.g. a recall floor on catching errors).
  - Cost per filing (tokens and USD) and runtime.
- **Baseline and ROI:** assume a manual baseline (e.g. minutes per filing for an analyst, documented as an assumption) and estimate net savings = analyst time saved (including review time for flagged items) − API cost. Show the weighted result, not just the easy-case result.
- **Error analysis:** a short table of the most common failure types with examples.
- **Gates:** write pass/fail criteria before running the full evaluation, and report whether each gate passed.

## Repo layout (suggested)

```
README.md            # business framing, method, results, ROI, limitations
CLAUDE.md            # this file
pyproject.toml
.env.example         # SEC_USER_AGENT, ANTHROPIC_API_KEY, MODEL_NAME
src/
  fetch.py  parse.py  extract.py  validate.py  route.py  evaluate.py
  config.py           # figures, tag mappings, tolerances, thresholds
data/raw/  data/processed/   # git-ignored
results/             # metrics tables, charts, error examples
tests/
notebooks/           # optional exploration only
```

## Working style

- I want to learn, not just receive code. Explain LLM-specific choices briefly (prompt design, structured outputs, confidence, cost) when you make them.
- Keep me in the loop: propose a plan before big changes, keep commits small with clear messages, and add tests for parsing, normalization and evaluation logic.
- Prefer simple, readable Python. Pin dependencies. No secrets in code or git.
- Set and respect an API spending cap; cache LLM responses so re-running evaluation doesn't re-call the API.
- Use only public data. Nothing from my previous employer.

## Milestones

1. Repo set up; 30–50 filings and their XBRL facts fetched and cached; tag mapping drafted.
2. Extraction of the 5 figures with citations and confidence; validation checks.
3. Evaluation harness with strata, weighted metrics and error analysis.
4. Confidence routing with threshold trade-off; cost per filing.
5. ROI estimate, charts, and a README a hiring manager can skim in 2 minutes (results table near the top).
