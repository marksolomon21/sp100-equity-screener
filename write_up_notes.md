# Data quality notes (for project write-up)

## Issues encountered and how each was resolved

1. **Live-price vs. settled-price ratios.** yfinance's raw P/E and P/B use the
   current intraday price, making results non-reproducible run-to-run.
   Resolved: recalculated both from `previousClose` instead.

2. **Berkshire Hathaway P/B bug.** Yahoo's book-value figure for BRK.B is
   actually the Class A book value, not adjusted for the 1,500:1 Class A/B
   share ratio, making the reported P/B ~0.001 instead of ~1.4.
   Resolved: manually divided BRK.B's book value by 1,500 before computing P/B.

3. **ROE undefined for 7 buyback-heavy companies** (ABBV, BKNG, LOW, MCD, MO,
   PM, SBUX) — negative shareholders' equity makes ROE mathematically
   meaningless. Resolved: substituted ROA (Return on Assets) as a known rule.

4. **Debt/Equity undefined for 7 major banks** (JPM, BAC, C, WFC, USB, COF,
   BNY) — bank balance sheets don't decompose into "debt vs. equity" the way
   an industrial company's does. Resolved: substituted Equity/Assets, with
   scoring direction flipped (higher = safer, vs. lower = safer for D/E).

5. **D/E also undefined for the same 7 negative-equity companies** (non-bank)
   — same root cause as issue 3, but no substitute was defined for this
   case. Resolved: excluded; Financial Health scored on Current Ratio alone
   for these companies.

6. **P/B also undefined (as a large negative number) for the same 7
   negative-equity companies** — found while implementing; would have
   wrongly scored as "cheap" under lower-is-better logic. Resolved:
   excluded; Valuation scored on P/E alone for these companies.

7. **Current Ratio undefined for the 7 banks** — not reported for financial
   institutions, no substitute defined. Resolved: excluded; Financial
   Health scored on the substituted Equity/Assets alone for these companies.

8. **P/E undefined for GILD and INTC** — both had negative trailing EPS
   (a net loss), making P/E mathematically undefined. Standard, expected
   treatment: excluded, not a data error.

9. **EPS growth undefined for BA, COF, GILD, INTC, MRK, PFE** — likely a
   near-zero or negative prior-year earnings base making YoY % meaningless.
   Resolved: excluded; Growth scored on Revenue Growth alone for these
   companies.

10. **ISRG's D/E returned null despite $0 debt and positive equity.**
    Cross-checked via yfinance's own `totalDebt` field, the balance sheet,
    and an independent public source — all confirm zero debt. Resolved:
    one-off manual override, D/E hardcoded to 0 for ISRG only (not a
    general rule).

11. **Capital One's revenue growth reported as 1,111% YoY** — confirmed as
    an artifact of its 2025 acquisition of Discover Financial Services
    (inorganic, not organic growth). Resolved: excluded; since EPS growth
    was already excluded separately, COF's entire Growth category is now
    empty and its composite reweights across the remaining 3 categories.

12. **Chevron's revenue and EPS growth (54%, 322% YoY)** — confirmed as
    the same mechanism as Capital One: Chevron closed its acquisition of
    Hess Corp on 2025-07-18, so the year-ago comparison quarter has zero
    Hess contribution while the current quarter has a full quarter of it.
    Verified directly against quarterly revenue/net income. Resolved:
    both metrics excluded; Growth category empty, composite reweighted.

13. **Six more growth figures traced to disclosed one-time items** during
    a full outlier scan (>200% YoY): GOOG/GOOGL (298% - a ~$98-99B
    one-time unrealized gain on equity securities; operating income grew
    30%, not 298%), AMZN (242% - a $53.4B non-operating mark-to-market
    gain on its Anthropic stake; ex-gain EPS was ~$1.97 not $5.75), HON
    (264% - a $6.6B one-time gain on deconsolidating Quantinuum, tied to
    its 3-way corporate breakup; adjusted EPS grew ~10% at most), LMT
    (444% - recovery from a $950M classified-program impairment plus two
    smaller charges in the prior-year quarter, ~$5.83/share combined), ABBV
    (290% - recurring IPR&D impairment charges depressing prior-year
    quarters; full-year adjusted EPS actually *declined* 1.2%), NKE (428% -
    doubly distorted: a depressed prior-year quarter from tariffs/
    restructuring, plus a one-time tariff-refund benefit in the current
    quarter). All six excluded under the standing rule below.

14. **The GOOG/GOOGL, AMZN, and HON one-time gains also contaminated ROE**,
    since ROE's numerator (TTM net income) includes the same gains as the
    EPS growth figures. Resolved: ROE excluded for these 3 (Profitability
    scored on net margin alone). Deliberately NOT applied to LMT/ABBV/NKE -
    their distortion was a depressed *prior-year* comparison quarter, which
    has already rolled out of the current TTM window, so there's no
    equivalent evidence their current ROE is contaminated.

## Standing methodology rule (in effect from 2026-08-19)

> Any growth or profitability metric where a company's TTM figure is
> materially affected by a disclosed one-time, non-recurring item (M&A,
> divestiture, investment mark-to-market, impairment/reversal) - as
> confirmed against the company's own earnings disclosures - is excluded
> for that company, with the category reweighted via the existing
> exclude-and-reweight fallback mechanism.

This is documented directly in the code (`phase2_calculate_metrics.py`,
module-level comment) and applies going forward without requiring
case-by-case sign-off. Issues 9-14 above cover every instance confirmed so
far under this rule. This concludes the individual-company manual research
phase of the project - from here, only something obviously wrong in the
final table would trigger another one-off investigation.

## The underlying pattern

Nearly all of these issues (1, 3, 4, 5, 6, 7, 8, 9, 10) trace back to one
structural cause: **a ratio's denominator or reference base crossing zero or
going negative** — negative shareholders' equity (ROE, D/E, P/B), zero or
negative trailing earnings (P/E), or a near-zero/negative prior-year
earnings base (EPS growth). This is not a series of unrelated random data
gaps; it's one mechanism showing up across four different metrics.

Two other categories of issue are genuinely different in kind:
- The Berkshire bug (#2) is a **data-provider error** — mismatched share
  classes, unrelated to any ratio's math.
- Issues #11-14 (COF, CVX, GOOG/GOOGL, AMZN, HON, LMT, ABBV, NKE) are a
  **validity problem, not a missing or undefined value** — each number is
  well-defined and real, but doesn't represent what the metric is meant to
  measure (a repeatable trend) because a disclosed one-time item (M&A,
  divestiture, investment mark-to-market, impairment, or a one-time
  charge/refund) sits in either the current or comparison period. This
  turned out to be common enough - 9 companies across two data-pull rounds
  - that it's now a standing, documented methodology rule rather than a
  one-off judgment call each time it appears.

## Scoring method

Percentile rank (0-100) per metric, computed within the peer group of
companies that have a value for that metric. Chosen over z-scores because
it's easier to explain ("beats X% of peers") and isn't distorted by extreme
raw magnitudes — though note this does NOT protect against issue #11, since
percentile rank only cares about relative order, not whether the underlying
number is a valid signal.
