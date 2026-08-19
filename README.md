# S&P 100 Equity Screener

## 1. Overview & Motivation

This is a quantitative equity screener that pulls live fundamental data for the S&P 100, scores every company across four dimensions — valuation, growth, profitability, and financial health — and produces a ranked table with full transparency into how each score was built. It's a CV/portfolio project built for a finance internship application, and it's designed to demonstrate something specific: not that I can compute a P/E ratio, but that I can build a defensible, explainable methodology on top of real financial data and handle the mess that comes with it honestly.

That mess turned out to be the actual substance of the project. Free financial data sources don't hand you clean numbers — they hand you nulls where a ratio breaks, pre-computed fields that quietly use the wrong share class, and growth percentages that are technically accurate but describe an acquisition, not a business. Roughly a quarter of the S&P 100 needed some kind of intervention before their numbers were trustworthy enough to score. This README is written to walk a technically literate reader through exactly what those problems were, how I found them, and why I resolved each one the way I did — because that reasoning, not the final ranking, is what I'd want to be questioned on in an interview.

## 2. Methodology — Scope, Metrics, Scoring

**Universe.** All 101 constituents of the S&P 100 (101, not 100, because Alphabet contributes two share classes — GOOG and GOOGL — and the index counts both). The ticker list is hardcoded from a Wikipedia snapshot rather than scraped live on every run, which trades a small risk of staleness (the index rebalances a handful of times a year) for not making the entire pipeline depend on a Wikipedia page's HTML structure staying constant.

**The 8 metrics, in 4 categories, weighted equally at 25% each:**

| Category | Metric | Direction |
|---|---|---|
| Valuation | Trailing P/E | Lower is better |
| Valuation | P/B | Lower is better |
| Growth | Revenue growth (YoY) | Higher is better |
| Growth | EPS growth (YoY) | Higher is better |
| Profitability | ROE | Higher is better |
| Profitability | Net margin | Higher is better |
| Financial Health | Debt/Equity | Lower is better |
| Financial Health | Current ratio | Higher is better |

**Why equal weighting.** Any other weighting scheme implicitly picks an investing philosophy for you. Overweighting Valuation biases the screen toward cheap-but-stagnant companies; overweighting Growth biases it toward expensive-but-fast-moving ones. Weighting all four categories equally means a company can't reach the top of the ranking by being exceptional on just one dimension — it has to be genuinely well-rounded, which is a more defensible, less opinionated screen for a project whose purpose is demonstrating methodology rather than expressing a market view.

**Percentile-rank scoring.** Every raw metric is converted into a 0–100 score representing the percentage of the peer group it outperforms, computed independently per metric, then direction-adjusted (metrics where lower is better are ranked in reverse, so the cheapest/least-levered company still scores highest). Two metric scores are averaged into a category score; four category scores are averaged into the composite. This was a deliberate choice over the more common z-score approach (standardizing by the group's mean and standard deviation), made *after* verifying the failure mode directly rather than assuming it: with the Capital One case below, I confirmed that a single extreme-but-invalid value (a 1,111% YoY revenue growth figure caused by an acquisition) would, under a z-score, have inflated the mean and standard deviation used to score every *other* company's growth — quietly distorting scores it had no business touching. Percentile rank doesn't have this failure mode: an extreme value only ever affects its own company's position in the ranking, never anyone else's. Section 3 covers the full investigation and a live numerical demonstration.

## 3. Data Quality & Edge Cases

This is where most of the actual engineering effort in this project went. I want to walk through each problem cluster the way I found it: what looked wrong, what I confirmed the cause to be, how I fixed it, and what general principle the fix generalizes to — because several of these turned out not to be isolated bugs, but instances of the same underlying mechanism.

### 3.1 The negative-equity pattern

**Problem.** Seven companies — ABBV, BKNG, LOW, MCD, MO, PM, SBUX — came back from Yahoo Finance with `returnOnEquity` as `null`, and several of them also had `debtToEquity` as `null` and a raw `priceToBook` that was a large *negative* number (AbbVie: -77; McDonald's: -185).

**Diagnosis.** All seven have negative book shareholders' equity, a direct consequence of years of aggressive share buybacks reducing retained equity faster than it's replenished. Once equity goes negative, every ratio that divides by it breaks in a specific way:
- **ROE** (net income ÷ equity) turns into a large, meaningless number — Yahoo correctly returns null rather than a misleading figure.
- **Debt/Equity** breaks the same way, for the same reason.
- **P/B** (price ÷ book value per share) doesn't get nulled by Yahoo — it just silently returns a large *negative* number, which under "lower P/B is better" scoring would rank these companies as the *cheapest* in the index. That's backwards: a negative P/B isn't a bargain signal, it's a broken calculation. This is the kind of error a "clean" pipeline would have let straight through and never caught.

**Fix.** Two different treatments, deliberately:
- **ROE → ROA substitution.** Return on Assets (net income ÷ total assets) doesn't break when equity goes negative, and yfinance exposes it directly as `returnOnAssets`. Applied only when `returnOnEquity` is null *and* book value is confirmed negative — not as a blanket swap.
- **Everything else → exclude and reweight.** No defensible substitute exists for a negative P/B or a negative-equity D/E, so both are excluded from their category, and the category score is computed from whichever metric remains (P/E alone for Valuation; Current Ratio alone for Financial Health, for these companies).

### 3.2 The bank-specific pattern

**Problem.** Seven companies — JPM, BAC, C, WFC, USB, COF, BNY — were missing both `debtToEquity` and `currentRatio`.

**Diagnosis.** This isn't a data gap so much as a structural mismatch. Banks' balance sheets don't decompose into "debt vs. equity" or "current vs. non-current assets" the way an industrial company's does — deposits, loans, and trading securities don't map onto those categories, so Yahoo doesn't compute the ratios for financial institutions at all.

**Fix.** Substituted **Equity/Assets** (a standard bank capital-adequacy measure) for Debt/Equity, with the scoring direction explicitly flipped — higher Equity/Assets means a better-capitalized, safer bank, the opposite of Debt/Equity's "lower is better." No substitute exists for Current Ratio in a bank context, so it's excluded and Financial Health for these seven companies is scored on the Equity/Assets substitute alone.

Bank classification itself needed care: sector/industry tags alone weren't reliable (Capital One is tagged "Credit Services," not "Banks," despite being a bank holding company subject to bank capital regulation), so classification uses an industry-string check (`"bank"` in the industry field) backed by a short manual override list for the cases that slip through.

```python
def is_bank_or_financial(ticker: str, industry) -> bool:
    if ticker in BANK_TICKER_OVERRIDES:      # e.g. Capital One
        return True
    if isinstance(industry, str) and "bank" in industry.lower():
        return True
    return False
```

### 3.3 The ISRG manual override — a genuine one-off

**Problem.** Intuitive Surgical (ISRG) was missing `debtToEquity` despite not fitting either pattern above — its book equity is solidly positive.

**Diagnosis.** I checked yfinance's own `totalDebt` field (returned `0`), the balance sheet (no debt line item reported in 4 of the last 5 fiscal years), and cross-referenced an independent public source, which confirmed Intuitive Surgical has been debt-free for over five years. The conclusion: Yahoo's data pipeline appears to return `null` rather than `0` when total debt is exactly zero, which is a data-provider quirk, not a real gap.

**Fix.** This is the one case in the whole project handled with a hardcoded, ticker-specific override rather than a general rule — because it isn't one. It's a single company with a single, independently verified fact (zero debt) that a general substitution rule would be the wrong tool for.

```python
if row["ticker"] == "ISRG":
    return 0.0, "Debt/Equity (manually set to 0 - zero debt, data source returned null)", \
        "lower_better", "manual_override"
```

### 3.4 The one-time-item distortion cluster

**The discovery.** While sanity-checking the Growth category, Capital One's YoY revenue growth came back as **1,111%**. That's a real number — Yahoo isn't wrong — but Capital One closed its acquisition of Discover Financial Services in 2025, and a naive year-over-year comparison that combines two companies' revenue in one period and not the other will always produce a number like this. It measures a merger, not organic growth. This mattered immediately: with EPS growth also unavailable for Capital One (for an unrelated reason), that single inflated figure was single-handedly making Capital One's Growth score a perfect 100 and driving it to the #1 overall rank.

**Widening the search.** Rather than treating this as a one-off, I ran a scan across all 101 companies for growth figures above 200% YoY and investigated each. Chevron's EPS growth (322%) turned out to be the same mechanism — Chevron closed its acquisition of Hess Corp on 2025-07-18, and I confirmed it directly: the year-ago comparison quarter had zero Hess contribution, while the most recent quarter had a full quarter of it (quarterly revenue $67.2B vs. $44.4B; net income $12.07B vs. $2.49B, same quarter pair).

Six more names turned up on closer inspection, splitting into two flavors of the same underlying problem:

- **Inflated current period** — Alphabet (GOOG/GOOGL, 298% net income growth) and Amazon (AMZN, 242% EPS growth) both trace to disclosed one-time, non-operating gains from mark-to-market moves on investment stakes (~$98–99B for Alphabet, $53.4B for Amazon, tied to AI-related equity positions); Honeywell (HON, 264%) to a $6.6B one-time gain on deconsolidating Quantinuum as part of its three-way corporate breakup. In all three cases the comparable *operating* metric (excluding the gain) grew far more modestly — Alphabet's operating income, for instance, grew 30%, not 298%.
- **Depressed comparison base** — Lockheed Martin (LMT, 444%) was recovering from a confirmed $950M classified-program impairment plus two smaller charges in the prior-year quarter; AbbVie (ABBV, 290%) from recurring IPR&D impairment charges (full-year *adjusted* EPS actually *declined* 1.2%, the opposite of what the headline growth figure implies); Nike (NKE, 428%) from a prior year depressed by tariffs and restructuring costs, compounded by a one-time tariff-refund benefit landing in the *current* quarter.

I also checked whether these same one-time gains touched other metrics feeding the ranking, since ROE shares the same numerator (net income) as EPS growth. They did: Alphabet, Amazon, and Honeywell's ROE was excluded too, for the identical reason. Lockheed, AbbVie, and Nike's ROE was deliberately left untouched — their distortion came from a *prior-year* comparison quarter that has already rolled out of the current trailing-twelve-month window, so there's no equivalent evidence their current ROE is contaminated.

**The standing rule.** This pattern appeared often enough (9 companies, discovered across two separate investigation rounds) that it's now documented as permanent methodology rather than a per-case judgment call:

> Any growth or profitability metric where a company's TTM figure is materially affected by a disclosed one-time, non-recurring item (M&A, divestiture, investment mark-to-market, impairment/reversal) — as confirmed against the company's own earnings disclosures — is excluded for that company, with the category reweighted via the existing fallback mechanism.

Every application of this rule required positive confirmation against the company's actual earnings release or SEC filing before exclusion — a number being merely *large* was never sufficient justification on its own. Genuinely large, valid growth (Micron's 345% revenue growth from an industry-wide memory-chip cycle recovery, or Nvidia's and Palantir's growth from real AI-driven demand) was investigated and deliberately left in the ranking, because it reflects real business performance, however extreme.

**Exclude-and-reweight, applied consistently:**

```python
df["growth_score"] = df[["revenue_growth_score", "eps_growth_score"]].mean(axis=1, skipna=True)
...
df["composite_score"] = df[[
    "valuation_score", "growth_score", "profitability_category_score", "financial_health_score"
]].mean(axis=1, skipna=True)
```

Because `pandas`' `.mean(skipna=True)` simply ignores missing values rather than treating them as zero, a company missing one metric in a category is scored on the metric that remains; a company missing an entire category (Capital One and Chevron's Growth, once both of their growth metrics were excluded) has its composite score computed from the three categories that remain, automatically reweighted to ~33.3% each. No special-case code was needed for the reweighting — it falls directly out of averaging whatever data is actually present.

### The unifying insight

Nearly every issue in this section — negative-equity ROE/D/E/P/B, undefined P/E from negative trailing earnings, undefined EPS growth off a near-zero prior-year base, and the one-time-item cluster above — traces back to a single structural cause: **a ratio becomes undefined or actively misleading whenever its denominator, or its year-over-year comparison base, crosses zero or gets distorted by something outside normal operations.** This wasn't a series of unrelated data-quality accidents to patch one at a time; it was one mechanism showing up repeatedly across four different metrics, which is exactly why it made sense to resolve it with a small number of general, documented rules (ROA substitution, Equity/Assets substitution, exclude-and-reweight, the one-time-item rule) rather than an ever-growing list of special cases.

## 4. Findings

The top of the ranking, by composite score:

| Rank | Ticker | Company | Composite | Valuation | Growth | Profitability | Fin. Health |
|---|---|---|---|---|---|---|---|
| 1 | GOOG | Alphabet (Class C) | 83.2 | 62.2 | 82.3 | 96.5 | 91.7 |
| 2 | GOOGL | Alphabet (Class A) | 82.9 | 61.2 | 82.3 | 96.5 | 91.7 |
| 3 | MU | Micron Technology | 82.4 | 40.1 | 100.0 | 92.8 | 96.7 |
| 4 | COF | Capital One | 77.6 | 96.9 | — | 35.9 | 100.0 |
| 5 | NVDA | Nvidia | 77.3 | 18.9 | 97.8 | 96.4 | 96.1 |
| 6 | BRK.B | Berkshire Hathaway | 74.2 | 95.3 | 65.4 | 42.0 | 93.9 |
| 7 | PLTR | Palantir Technologies | 71.3 | 2.6 | 98.9 | 84.1 | 99.4 |
| 8 | COP | ConocoPhillips | 71.2 | 82.4 | 89.1 | 37.4 | 75.8 |
| 9 | USB | U.S. Bancorp | 69.7 | 91.1 | 47.8 | 54.0 | 85.7 |
| 10 | GS | Goldman Sachs | 67.6 | 79.7 | 89.0 | 61.7 | 40.0 |

A few things stand out. Alphabet ranks #1 even *after* its inflated ROE and EPS growth were stripped out — it's strong across all four categories on its own merits, not an artifact of the exclusion. Micron and Nvidia both place in the top 5 on the strength of genuinely (if extremely) high growth, which is the intended outcome of investigating rather than reflexively excluding every large number. Capital One holds a top-5 spot despite an empty Growth category, entirely on strong Valuation and a perfect Financial Health score from its Equity/Assets substitute — a useful illustration of the comparability caveat below.

**Caveat:** companies scored on fewer than 4 categories, or on fewer than 2 metrics within a category (Capital One, Chevron, the 7 negative-equity companies, the 7 banks, and others — 27 of the 101 companies were touched by some exclusion or substitution) are not perfectly comparable to companies scored on the full set. A composite score built from 3 reweighted categories answers a slightly different question than one built from all 4, even though both land on the same 0–100 scale.

## 5. Limitations & What I'd Do Next

**The comparability trade-off.** Exclude-and-reweight is the most defensible way to avoid penalizing a company for a data gap that isn't its fault, but it's not free: a company scored on 3 categories and one on 4 are being compared on a scale that means something subtly different for each of them. A stricter alternative (only rank companies with complete data) would fix this but at the cost of dropping ~20% of the S&P 100, including several major banks — I judged that trade-off worse for a screener meant to cover the index, but it's a real, debatable choice, not a free lunch.

**Ideas for a more rigorous version:**
1. **Automated one-time-item detection.** Every exclusion in Section 3.4 required manually reading an earnings release or SEC filing to confirm the cause. An NLP pass over 10-Q/10-K "non-recurring items" disclosures (or GAAP-vs-adjusted EPS deltas, where reported) could flag candidates automatically instead of relying on a human noticing an outlier and going to investigate it by hand.
2. **Sector-relative scoring.** Right now every company is percentile-ranked against the entire S&P 100, which means an energy company's margins are compared against a software company's. A sector-relative version (rank within GICS sector, then optionally blend with the universe-wide rank) would separate "best in a structurally low-margin industry" from "best overall," which the current single-scale ranking can't distinguish.
3. **Additional metrics.** Free cash flow yield and interest coverage would round out Valuation and Financial Health respectively, and would give companies like the negative-equity group a health signal that doesn't depend on a possibly-broken balance-sheet ratio.

**Data source risk.** yfinance is an unofficial, scraped interface to Yahoo Finance, not a paid, audited data feed — it can and does change behavior without notice. That's precisely why almost all of Section 3 was necessary, and I'd flag it as a real constraint for anyone considering this methodology for something beyond a portfolio project.

## 6. How to Run It

**Requirements:** Python 3.12+, and the packages in `requirements.txt` (`yfinance`, `pandas`, `numpy`, `matplotlib`, `openpyxl`, `tabulate`).

```bash
python -m venv venv
venv\Scripts\activate          # Windows
pip install -r requirements.txt
```

**Run the pipeline in order** — each phase writes a file the next phase reads, so they're not independent:

```bash
python phase1_fetch_data.py        # pulls raw data for all 101 companies -> raw_data.csv
python phase2_calculate_metrics.py # cleans, substitutes, excludes -> metrics_table.csv, missing_data_report.csv
python phase3_scoring.py           # scores and ranks -> final_rankings.csv, top15_chart.png
```

**Output files:**
- `raw_data.csv` — every raw field pulled from Yahoo Finance, unmodified
- `metrics_table.csv` — the cleaned 8-metric table, with substitutions/exclusions applied
- `missing_data_report.csv` — a full log of every substitution, override, and exclusion, with the confirmed reason for each
- `final_rankings.csv` — all 101 companies, ranked, with category sub-scores and a flags column explaining any exclusions
- `top15_chart.png` — a stacked bar chart of the top 15 companies' composite scores, broken down by category
