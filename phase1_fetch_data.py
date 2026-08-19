# Phase 1: pull raw fundamental data for every S&P 100 company.
#
# What this script does:
#   1. Loops through the ticker list in tickers.py
#   2. Asks Yahoo Finance (via yfinance) for each company's raw data fields
#   3. Saves everything to raw_data.csv (so later phases don't need to
#      re-download every time we run them)
#   4. Prints the raw data for a few well-known companies so it can be
#      sanity-checked against numbers you already know
#
# Note on scope: yfinance's `.info` dictionary already contains several
# fields as *pre-calculated ratios* (e.g. trailingPE, returnOnEquity) rather
# than raw line items like "net income" or "total assets". We're pulling
# those pre-calculated fields directly instead of computing them ourselves
# from raw financial statements. This is simpler and less error-prone
# (no need to match up fiscal quarters, definitions of debt, etc.), but it
# does mean we're trusting Yahoo's calculation methodology rather than our
# own. Worth knowing if a number from this project ever needs to be
# defended against a slightly different definition elsewhere.

import time
import pandas as pd
import yfinance as yf
from tickers import SP100

# yfinance expects a dash instead of a dot in share-class tickers
# (Berkshire Hathaway Class B is "BRK.B" on the index but "BRK-B" to yfinance)
def to_yfinance_symbol(ticker: str) -> str:
    return ticker.replace(".", "-")


# The raw fields we need from each company's `.info` dict in order to
# calculate the 8 metrics later. Keeping this as one list makes it easy to
# see, at a glance, exactly what we depend on Yahoo providing.
RAW_FIELDS = [
    "trailingPE",
    "priceToBook",
    "revenueGrowth",
    "earningsGrowth",
    "returnOnEquity",
    "profitMargins",
    "debtToEquity",
    "currentRatio",
    "marketCap",
    "sector",
    "industry",
    "previousClose",
    "bookValue",
    "trailingEps",
    "returnOnAssets",
]


def fetch_raw_data(ticker: str) -> dict:
    """Fetch the raw fields we need for one company. Returns a dict; any
    field Yahoo doesn't have for this company comes back as None rather
    than raising an error, so one missing field doesn't stop the run."""
    yf_symbol = to_yfinance_symbol(ticker)
    info = yf.Ticker(yf_symbol).info

    row = {"ticker": ticker, "company_name": SP100[ticker]}
    for field in RAW_FIELDS:
        row[field] = info.get(field)
    return row


def main():
    records = []
    failed = []

    total = len(SP100)
    for i, ticker in enumerate(SP100, start=1):
        try:
            row = fetch_raw_data(ticker)
            records.append(row)
            print(f"[{i}/{total}] OK    {ticker}")
        except Exception as e:
            failed.append(ticker)
            print(f"[{i}/{total}] FAIL  {ticker}  ({e})")
        # Small pause between requests to avoid tripping Yahoo's rate limiting.
        time.sleep(0.3)

    df = pd.DataFrame(records)
    df.to_csv("raw_data.csv", index=False)

    print("\n" + "=" * 60)
    print(f"Done. {len(records)} companies fetched, {len(failed)} failed.")
    if failed:
        print(f"Failed tickers: {failed}")
    print("Saved to raw_data.csv")

    # Sanity-check print: a handful of well-known companies, full detail
    print("\n" + "=" * 60)
    print("SANITY CHECK - raw data for well-known companies")
    print("=" * 60)
    check_tickers = ["AAPL", "JPM", "MSFT", "KO"]
    for t in check_tickers:
        match = df[df["ticker"] == t]
        if match.empty:
            print(f"\n{t}: not found in results (fetch may have failed)")
            continue
        row = match.iloc[0]
        print(f"\n{t} - {row['company_name']}")
        for field in RAW_FIELDS:
            print(f"  {field:16s}: {row[field]}")


if __name__ == "__main__":
    main()
