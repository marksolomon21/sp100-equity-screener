# Phase 2: turn raw_data.csv into a clean table of the 8 scoring metrics.
#
# Two corrections are applied to every company (agreed after spot-checking
# AAPL/KO/BRK.B against the Yahoo Finance website):
#   - P/E and P/B are recalculated from previousClose (yesterday's settled
#     closing price) instead of the live/current price, so the numbers
#     don't shift depending on what time of day the script happens to run.
#   - Berkshire Hathaway's book value is divided by 1500 before computing
#     P/B, correcting a real bug where Yahoo reports BRK-B's book value
#     using the Class A share count instead of Class B.
#
# On top of that, some companies are missing individual metrics entirely
# (Yahoo has no value at all, not just a noisy one). Two known, explainable
# patterns get a substitute metric instead of being left blank:
#   1. ROE missing + negative shareholders' equity (heavy buyback companies)
#      -> substitute ROA (Return on Assets), which doesn't break when
#         equity is negative.
#   2. Debt/Equity missing + the company is a bank/financial institution
#      -> substitute Equity/Assets (a bank-appropriate leverage measure),
#         with the scoring direction flipped since higher Equity/Assets
#         means safer, unlike Debt/Equity where lower means safer.
#
# Anything missing for a reason NOT covered by those two rules is left
# blank here and flagged - Phase 3 (scoring) will exclude just that
# metric from its category average rather than penalizing the company.
#
# STANDING RULE - one-time/non-recurring items (in effect from 2026-08-19):
# Any growth or profitability metric where a company's TTM figure is
# materially affected by a disclosed one-time, non-recurring item (M&A,
# divestiture, investment mark-to-market, impairment/reversal) - as
# confirmed against the company's own earnings disclosures - is excluded
# for that company, with the category reweighted via the existing
# exclude-and-reweight fallback mechanism. This applies whether the
# distortion comes from an inflated current period (e.g. a one-time gain)
# or a depressed comparison period (e.g. a one-time prior-year charge) -
# both break the same thing: whether the YoY comparison still measures a
# repeatable trend. This is now standing methodology, not a case-by-case
# judgment call - see COF, CVX, LMT, ABBV, NKE, GOOG, GOOGL, AMZN, HON
# below for the confirmed instances so far.

import pandas as pd
import yfinance as yf

RAW_PATH = "raw_data.csv"
OUTPUT_PATH = "metrics_table.csv"

# Manual override list per the plan: tickers that are fundamentally banks
# even when yfinance's industry label doesn't say "Bank" (e.g. Capital One
# is filed under "Credit Services", not "Banks - Diversified").
BANK_TICKER_OVERRIDES = {"JPM", "BAC", "C", "WFC", "USB", "COF", "BNY"}


def is_bank_or_financial(ticker: str, industry) -> bool:
    if ticker in BANK_TICKER_OVERRIDES:
        return True
    if isinstance(industry, str) and "bank" in industry.lower():
        return True
    return False


def fetch_equity_to_assets(ticker: str):
    """Pull Total Assets and Stockholders Equity from the balance sheet
    and return Equity / Assets. Only called for the handful of bank
    tickers that need the Debt/Equity substitute - not all 101 companies."""
    yf_symbol = ticker.replace(".", "-")
    bs = yf.Ticker(yf_symbol).balance_sheet
    if bs.empty:
        return None
    latest = bs.iloc[:, 0]  # most recent reporting period is the first column
    equity = latest.get("Stockholders Equity")
    assets = latest.get("Total Assets")
    if equity is None or assets is None or assets == 0:
        return None
    return equity / assets


def get_revenue_growth(row):
    """Returns (value, note). One-off manual exclusions, per user decision:
    Capital One's reported 1,111% YoY revenue growth is real (not a data
    gap) but reflects its 2025 acquisition of Discover Financial Services
    combining two companies' revenue into a naive YoY comparison - it's an
    M&A artifact, not organic growth.

    Chevron gets the same treatment: it closed its acquisition of Hess Corp
    on 2025-07-18. The most recent quarter (Q2 FY2026) includes a full
    quarter of Hess; the year-ago comparison quarter (Q2 FY2025) includes
    none, since the deal hadn't closed yet. Verified directly against
    yfinance's quarterly statements: revenue $67.2B vs $44.4B and net
    income $12.07B vs $2.49B for that same quarter pair - both figures are
    inflated by the acquisition, not organic. Same mechanism as COF/Discover."""
    if row["ticker"] in ("COF", "CVX"):
        return None, "manual_exclusion"
    return row["revenueGrowth"], None


# Tickers whose EPS growth is excluded under the one-time-item standing
# rule above, and why. Confirmed against each company's own Q2 2026 (or,
# for LMT/ABBV/NKE, the relevant prior-year comparison quarter's) earnings
# disclosures - not assumed from the size of the number alone.
EPS_GROWTH_EXCLUSIONS = {
    "CVX": "322% YoY figure is inflated by the Hess Corp acquisition (same distorted "
           "quarter pair as revenue growth) - confirmed via quarterly revenue/net income.",
    "GOOG": "298% net income growth driven by a confirmed ~$98-99B one-time unrealized "
            "gain on equity securities; comparable operating income grew 30%, not 298%.",
    "GOOGL": "Same cause as GOOG (dual share class) - ~$98-99B one-time equity-securities gain.",
    "AMZN": "242% EPS growth driven by a confirmed $53.4B non-operating mark-to-market gain "
            "on its Anthropic investment stake; ex-gain EPS was ~$1.97, not $5.75.",
    "HON": "264% EPS growth driven by a confirmed $6.6B one-time gain on the deconsolidation "
           "of Quantinuum (tied to Honeywell's 3-way breakup); adjusted EPS grew ~10% at most.",
    "LMT": "444% EPS growth is recovery from a confirmed $950M classified-program impairment "
           "plus $570M/$95M helicopter-program charges in the prior-year comparison quarter "
           "(~$5.83/share combined) - a depressed comparison base, not a repeatable trend.",
    "ABBV": "290% EPS growth reflects recurring IPR&D impairment charges hitting the prior-year "
            "comparison quarters (-$1.50/share, -$0.71/share); full-year adjusted EPS actually "
            "declined 1.2%, the opposite of what the growth figure implies.",
    "NKE": "428% EPS growth is doubly distorted: the prior-year quarter was depressed by tariffs "
           "and restructuring costs, and the current quarter included a one-time $0.52/share "
           "tariff-refund benefit - neither side of the comparison reflects a repeatable trend.",
}


def get_eps_growth(row):
    """Returns (value, note). See EPS_GROWTH_EXCLUSIONS above for the
    confirmed one-time-item reason behind each exclusion."""
    if row["ticker"] in EPS_GROWTH_EXCLUSIONS:
        return None, "manual_exclusion"
    return row["earningsGrowth"], None


def calculate_pe(row):
    eps = row["trailingEps"]
    price = row["previousClose"]
    if pd.isna(eps) or pd.isna(price) or eps <= 0:
        return None
    return price / eps


def calculate_pb(row):
    price = row["previousClose"]
    book = row["bookValue"]
    if pd.isna(price) or pd.isna(book):
        return None
    if row["ticker"] == "BRK.B":
        book = book / 1500  # correct the Class A/B unit mismatch
    if book <= 0:
        # Negative book equity makes P/B meaningless (would show as a large
        # negative number that wrongly looks "cheap" under lower-is-better
        # scoring). Treat as missing rather than use a nonsense value.
        return None
    return price / book


# Tickers whose ROE is excluded under the one-time-item standing rule:
# their TTM net income (ROE's numerator) includes the same disclosed
# one-time gain identified in EPS_GROWTH_EXCLUSIONS above. Deliberately
# does NOT include LMT/ABBV/NKE - their growth distortion came from a
# depressed prior-year comparison quarter, not a currently-contaminated
# net income figure, and that prior-year quarter has already rolled out
# of the current TTM window, so there's no equivalent evidence for ROE.
ROE_EXCLUSIONS = {
    "GOOG": "TTM net income includes the ~$98-99B one-time equity-securities gain - see Growth flag.",
    "GOOGL": "TTM net income includes the ~$98-99B one-time equity-securities gain - see Growth flag.",
    "AMZN": "TTM net income includes the $53.4B one-time Anthropic mark-to-market gain - see Growth flag.",
    "HON": "TTM net income includes the $6.6B one-time Quantinuum deconsolidation gain - see Growth flag.",
}


def calculate_profitability(row):
    """Returns (value, label, note). Applies the ROE->ROA substitution
    when ROE is missing due to negative equity, and excludes ROE outright
    for the tickers in ROE_EXCLUSIONS (contaminated by a one-time gain)."""
    if row["ticker"] in ROE_EXCLUSIONS:
        return None, "ROE", "manual_exclusion"

    roe = row["returnOnEquity"]
    if not pd.isna(roe):
        return roe, "ROE", None

    if row["bookValue"] < 0 and not pd.isna(row["returnOnAssets"]):
        return (
            row["returnOnAssets"],
            "ROA (substituted for ROE - negative equity)",
            "substitution",
        )

    return None, "ROE", "fallback_unexplained"


def calculate_financial_health_leverage(row):
    """Returns (value, label, direction, note) for the leverage metric
    (Debt/Equity, or its substitute). direction is 'lower_better' or
    'higher_better' since the substitute inverts the scoring direction."""
    de = row["debtToEquity"]
    if not pd.isna(de):
        return de, "Debt/Equity", "lower_better", None

    # One-off manual correction, not a general rule: Yahoo returns a null
    # debtToEquity for ISRG even though the company carries $0 total debt
    # (confirmed via yfinance's own totalDebt field, the balance sheet, and
    # an independent public source - ISRG has been debt-free for 5+ years).
    # Yahoo appears to return null instead of 0 when total debt is zero,
    # rather than there being anything genuinely unknown about ISRG's
    # leverage, so we set it explicitly rather than losing the metric.
    if row["ticker"] == "ISRG":
        return 0.0, "Debt/Equity (manually set to 0 - zero debt, data source returned null)", \
            "lower_better", "manual_override"

    if is_bank_or_financial(row["ticker"], row["industry"]):
        eq_assets = fetch_equity_to_assets(row["ticker"])
        if eq_assets is not None:
            return (
                eq_assets,
                "Equity/Assets (substituted for D/E - bank/financial)",
                "higher_better",
                "substitution",
            )
        # Bank identified but balance sheet lookup failed - genuine gap
        return None, "Debt/Equity", "lower_better", "fallback_unexplained"

    if row["bookValue"] < 0:
        # Same root cause as the ROE gap (negative equity breaks the ratio),
        # but no substitution rule was defined for non-bank D/E - flag it.
        return None, "Debt/Equity", "lower_better", "fallback_known_cause_no_rule"

    return None, "Debt/Equity", "lower_better", "fallback_unexplained"


def main():
    raw = pd.read_csv(RAW_PATH)
    records = []
    notes_log = []  # for the summary report

    for _, row in raw.iterrows():
        pe = calculate_pe(row)
        pb = calculate_pb(row)
        if pb is None and row["bookValue"] < 0:
            notes_log.append({
                "ticker": row["ticker"], "company_name": row["company_name"],
                "metric": "P/B (Valuation)", "type": "fallback_known_cause_no_rule",
                "detail": "Negative book equity makes P/B undefined; same root cause as "
                          "the ROE gap, but no substitution rule was requested for P/B.",
            })
        if pe is None:
            notes_log.append({
                "ticker": row["ticker"], "company_name": row["company_name"],
                "metric": "P/E (Valuation)", "type": "fallback_unexplained",
                "detail": f"trailingEps={row['trailingEps']}",
            })

        revenue_growth_exclusion_details = {
            "COF": "1,111% YoY figure is an M&A artifact (2025 Discover Financial Services "
                   "acquisition), not organic growth - excluded by decision, not a data gap.",
            "CVX": "53.5% YoY figure is inflated by the Hess Corp acquisition (closed 2025-07-18); "
                   "the year-ago comparison quarter had no Hess contribution at all - excluded by "
                   "decision, not a data gap.",
        }
        revenue_growth, revenue_growth_note = get_revenue_growth(row)
        if revenue_growth_note == "manual_exclusion":
            notes_log.append({
                "ticker": row["ticker"], "company_name": row["company_name"],
                "metric": "Revenue Growth (Growth)", "type": "manual_exclusion",
                "detail": revenue_growth_exclusion_details[row["ticker"]],
            })
        elif pd.isna(revenue_growth):
            notes_log.append({
                "ticker": row["ticker"], "company_name": row["company_name"],
                "metric": "Revenue Growth (Growth)", "type": "fallback_unexplained",
                "detail": "No value returned by Yahoo.",
            })

        eps_growth, eps_growth_note = get_eps_growth(row)
        if eps_growth_note == "manual_exclusion":
            notes_log.append({
                "ticker": row["ticker"], "company_name": row["company_name"],
                "metric": "EPS Growth (Growth)", "type": "manual_exclusion",
                "detail": EPS_GROWTH_EXCLUSIONS[row["ticker"]],
            })
        elif pd.isna(eps_growth):
            notes_log.append({
                "ticker": row["ticker"], "company_name": row["company_name"],
                "metric": "EPS Growth (Growth)", "type": "fallback_unexplained",
                "detail": "No value returned by Yahoo.",
            })

        profitability_value, profitability_label, profit_note = calculate_profitability(row)
        if profit_note == "substitution":
            notes_log.append({
                "ticker": row["ticker"], "company_name": row["company_name"],
                "metric": "ROE -> ROA (Profitability)", "type": "substitution",
                "detail": f"bookValue={row['bookValue']:.2f} (negative) -> used ROA={profitability_value:.4f}",
            })
        elif profit_note == "manual_exclusion":
            notes_log.append({
                "ticker": row["ticker"], "company_name": row["company_name"],
                "metric": "ROE (Profitability)", "type": "manual_exclusion",
                "detail": ROE_EXCLUSIONS[row["ticker"]],
            })
        elif profit_note == "fallback_unexplained":
            notes_log.append({
                "ticker": row["ticker"], "company_name": row["company_name"],
                "metric": "ROE (Profitability)", "type": "fallback_unexplained",
                "detail": f"bookValue={row['bookValue']}, returnOnAssets={row['returnOnAssets']}",
            })

        leverage_value, leverage_label, leverage_direction, leverage_note = \
            calculate_financial_health_leverage(row)
        if leverage_note == "substitution":
            notes_log.append({
                "ticker": row["ticker"], "company_name": row["company_name"],
                "metric": "D/E -> Equity/Assets (Financial Health)", "type": "substitution",
                "detail": f"industry={row['industry']} -> used Equity/Assets={leverage_value:.4f}",
            })
        elif leverage_note == "manual_override":
            notes_log.append({
                "ticker": row["ticker"], "company_name": row["company_name"],
                "metric": "D/E manually set to 0 (Financial Health)", "type": "manual_override",
                "detail": "Zero total debt confirmed via yfinance totalDebt field, balance sheet, "
                          "and an independent public source; data source returned null instead of 0.",
            })
        elif leverage_note == "fallback_known_cause_no_rule":
            notes_log.append({
                "ticker": row["ticker"], "company_name": row["company_name"],
                "metric": "D/E (Financial Health)", "type": "fallback_known_cause_no_rule",
                "detail": f"bookValue={row['bookValue']:.2f} (negative), not a bank -> no substitution rule applies",
            })
        elif leverage_note == "fallback_unexplained":
            notes_log.append({
                "ticker": row["ticker"], "company_name": row["company_name"],
                "metric": "D/E (Financial Health)", "type": "fallback_unexplained",
                "detail": f"bookValue={row['bookValue']}, industry={row['industry']}",
            })

        if pd.isna(row["currentRatio"]):
            reason = "bank/financial - current ratio not reported; no substitution rule defined for this metric" \
                if is_bank_or_financial(row["ticker"], row["industry"]) else "unexplained"
            notes_log.append({
                "ticker": row["ticker"], "company_name": row["company_name"],
                "metric": "Current Ratio (Financial Health)",
                "type": "fallback_known_cause_no_rule" if "bank" in reason else "fallback_unexplained",
                "detail": reason,
            })

        records.append({
            "ticker": row["ticker"],
            "company_name": row["company_name"],
            "sector": row["sector"],
            "industry": row["industry"],
            # Valuation
            "pe": pe,
            "pb": pb,
            # Growth
            "revenue_growth": revenue_growth,
            "eps_growth": eps_growth,
            # Profitability
            "profitability_value": profitability_value,
            "profitability_label": profitability_label,
            "net_margin": row["profitMargins"],
            # Financial health
            "leverage_value": leverage_value,
            "leverage_label": leverage_label,
            "leverage_direction": leverage_direction,
            "current_ratio": row["currentRatio"],
        })

    metrics_df = pd.DataFrame(records)
    metrics_df.to_csv(OUTPUT_PATH, index=False)

    notes_df = pd.DataFrame(notes_log)
    notes_df.to_csv("missing_data_report.csv", index=False)

    print(f"Saved {OUTPUT_PATH} ({len(metrics_df)} companies)")
    print(f"Saved missing_data_report.csv ({len(notes_df)} flagged items)")

    # ---- Summary report requested: substitutions, unanticipated fallbacks, true gaps ----
    print("\n" + "=" * 70)
    print("1. KNOWN SUBSTITUTIONS APPLIED")
    print("=" * 70)
    subs = notes_df[notes_df["type"] == "substitution"]
    print(subs[["ticker", "company_name", "metric", "detail"]].to_string(index=False))

    print("\n" + "=" * 70)
    print("1b. MANUAL OVERRIDES (one-off corrections, not general rules)")
    print("=" * 70)
    overrides = notes_df[notes_df["type"].isin(["manual_override", "manual_exclusion"])]
    print(overrides[["ticker", "company_name", "metric", "detail"]].to_string(index=False))

    print("\n" + "=" * 70)
    print("2. FALLBACK TRIGGERED - reason matches a known pattern, but no")
    print("   substitution rule was defined for this specific metric")
    print("=" * 70)
    known_fallback = notes_df[notes_df["type"] == "fallback_known_cause_no_rule"]
    print(known_fallback[["ticker", "company_name", "metric", "detail"]].to_string(index=False))

    print("\n" + "=" * 70)
    print("3. FALLBACK TRIGGERED - reason NOT anticipated (worth a manual look)")
    print("=" * 70)
    unexplained = notes_df[notes_df["type"] == "fallback_unexplained"]
    print(unexplained[["ticker", "company_name", "metric", "detail"]].to_string(index=False))

    # Check whether any company lost an entire category (would need reweighting)
    print("\n" + "=" * 70)
    print("4. FULL-CATEGORY DROPS (would need composite reweighting in Phase 3)")
    print("=" * 70)
    full_drops = []
    for _, r in metrics_df.iterrows():
        if pd.isna(r["pe"]) and pd.isna(r["pb"]):
            full_drops.append((r["ticker"], "Valuation"))
        if pd.isna(r["revenue_growth"]) and pd.isna(r["eps_growth"]):
            full_drops.append((r["ticker"], "Growth"))
        if pd.isna(r["profitability_value"]) and pd.isna(r["net_margin"]):
            full_drops.append((r["ticker"], "Profitability"))
        if pd.isna(r["leverage_value"]) and pd.isna(r["current_ratio"]):
            full_drops.append((r["ticker"], "Financial Health"))
    if full_drops:
        for ticker, cat in full_drops:
            print(f"  {ticker}: entire {cat} category has no data")
    else:
        print("  None - every company has at least one metric in every category.")


if __name__ == "__main__":
    main()
