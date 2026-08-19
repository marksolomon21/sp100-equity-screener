# Phase 3: score and rank every company from metrics_table.csv.
#
# Scoring method: percentile rank (0-100) within the peer group, per metric.
#   - For "higher is better" metrics (growth, ROE/ROA, margin, current ratio),
#     the highest raw value gets the highest score.
#   - For "lower is better" metrics (P/E, P/B, Debt/Equity), the lowest raw
#     value gets the highest score.
# Percentile rank was chosen over z-scores because it's easier to explain
# ("this company beats X% of its peers on this metric") and isn't distorted
# by extreme outliers the way a z-score/standard-deviation approach can be
# (e.g. Apple's very high P/B wouldn't blow up the whole scale).
#
# Missing metrics are excluded rather than penalized: a percentile rank is
# only computed among companies that actually have a value for that metric,
# and a category score is the average of whichever of its 2 metrics are
# available (so a company with 1 available metric in a category is scored
# on that 1, not dragged down by a missing second one). If a whole category
# were ever empty for a company, the composite score would average only the
# remaining categories - this didn't end up happening for any company in
# this dataset, but the code handles it generically either way.

import pandas as pd
import matplotlib.pyplot as plt

METRICS_PATH = "metrics_table.csv"
NOTES_PATH = "missing_data_report.csv"


def percentile_score(series: pd.Series, higher_is_better: bool) -> pd.Series:
    """0-100 percentile rank, computed only over non-null values.
    NaNs stay NaN (they're excluded from category averages downstream,
    not treated as zero)."""
    return series.rank(pct=True, ascending=higher_is_better) * 100


def score_leverage_column(df: pd.DataFrame) -> pd.Series:
    """The 'leverage' column mixes two different metrics with opposite
    scoring directions: Debt/Equity (lower is better) for most companies,
    and Equity/Assets (higher is better) for the banks it was substituted
    for. Ranking them together would compare incompatible scales, so each
    group is percentile-ranked only against its own peers (the ~7 banks
    together, and the ~94 Debt/Equity companies together). The resulting
    0-100 scores are still directly comparable afterwards, since percentile
    rank is relative by construction."""
    scores = pd.Series(index=df.index, dtype=float)
    lower_better_mask = df["leverage_direction"] == "lower_better"
    higher_better_mask = df["leverage_direction"] == "higher_better"
    scores[lower_better_mask] = percentile_score(df.loc[lower_better_mask, "leverage_value"], higher_is_better=False)
    scores[higher_better_mask] = percentile_score(df.loc[higher_better_mask, "leverage_value"], higher_is_better=True)
    return scores


def build_flags(notes_df: pd.DataFrame) -> pd.Series:
    """One summary string per ticker listing every substitution, manual
    override, and fallback that applied to it."""
    label_by_type = {
        "substitution": "SUBSTITUTED",
        "manual_override": "MANUAL OVERRIDE",
        "manual_exclusion": "EXCLUDED (manual - one-time/non-recurring item)",
        "fallback_known_cause_no_rule": "EXCLUDED (known cause)",
        "fallback_unexplained": "EXCLUDED (unexplained)",
    }
    flags = {}
    for ticker, group in notes_df.groupby("ticker"):
        parts = [f"{label_by_type[row['type']]}: {row['metric']}" for _, row in group.iterrows()]
        flags[ticker] = "; ".join(parts)
    return pd.Series(flags, name="flags")


def main():
    df = pd.read_csv(METRICS_PATH)
    notes_df = pd.read_csv(NOTES_PATH)

    # ---- Per-metric percentile scores ----
    df["pe_score"] = percentile_score(df["pe"], higher_is_better=False)
    df["pb_score"] = percentile_score(df["pb"], higher_is_better=False)
    df["revenue_growth_score"] = percentile_score(df["revenue_growth"], higher_is_better=True)
    df["eps_growth_score"] = percentile_score(df["eps_growth"], higher_is_better=True)
    df["profitability_score"] = percentile_score(df["profitability_value"], higher_is_better=True)
    df["net_margin_score"] = percentile_score(df["net_margin"], higher_is_better=True)
    df["leverage_score"] = score_leverage_column(df)
    df["current_ratio_score"] = percentile_score(df["current_ratio"], higher_is_better=True)

    # ---- Category scores: mean of whichever metrics are available ----
    df["valuation_score"] = df[["pe_score", "pb_score"]].mean(axis=1, skipna=True)
    df["growth_score"] = df[["revenue_growth_score", "eps_growth_score"]].mean(axis=1, skipna=True)
    df["profitability_category_score"] = df[["profitability_score", "net_margin_score"]].mean(axis=1, skipna=True)
    df["financial_health_score"] = df[["leverage_score", "current_ratio_score"]].mean(axis=1, skipna=True)

    # ---- Composite: equal-weight average of the 4 category scores ----
    df["composite_score"] = df[[
        "valuation_score", "growth_score", "profitability_category_score", "financial_health_score"
    ]].mean(axis=1, skipna=True)

    df["rank"] = df["composite_score"].rank(ascending=False, method="min").astype(int)
    df = df.sort_values("rank")

    # ---- Flags column ----
    flags = build_flags(notes_df)
    df["flags"] = df["ticker"].map(flags).fillna("")

    # Add an explicit note whenever a whole category ended up empty for a
    # company (all its metrics excluded), since that triggers reweighting
    # the remaining categories to ~33.3% each instead of 25% each.
    category_score_cols = {
        "valuation_score": "Valuation", "growth_score": "Growth",
        "profitability_category_score": "Profitability", "financial_health_score": "Financial Health",
    }
    for col, label in category_score_cols.items():
        empty_mask = df[col].isna()
        df.loc[empty_mask, "flags"] = df.loc[empty_mask, "flags"] + \
            f"; CATEGORY EXCLUDED: {label} (remaining categories reweighted to ~33.3% each)"
    df["flags"] = df["flags"].str.lstrip("; ")

    output_cols = [
        "rank", "ticker", "company_name", "sector", "composite_score",
        "valuation_score", "growth_score", "profitability_category_score", "financial_health_score",
        "flags",
    ]
    final = df[output_cols].round(1)
    final.to_csv("final_rankings.csv", index=False)
    print(f"Saved final_rankings.csv ({len(final)} companies)")

    print("\nTop 15 companies by composite score:")
    print(final.head(15).to_string(index=False))

    # ---- Chart: top 15 companies, composite score with category breakdown ----
    top15 = df.sort_values("rank").head(15).sort_values("composite_score")
    fig, ax = plt.subplots(figsize=(10, 7))
    category_cols = ["valuation_score", "growth_score", "profitability_category_score", "financial_health_score"]
    category_labels = ["Valuation", "Growth", "Profitability", "Financial Health"]
    left = pd.Series(0, index=top15.index, dtype=float)
    colors = ["#4C72B0", "#55A868", "#C44E52", "#8172B2"]
    for col, label, color in zip(category_cols, category_labels, colors):
        values = top15[col].fillna(0) / 4  # each category contributes up to 25 of the 100 composite points
        ax.barh(top15["ticker"], values, left=left, label=label, color=color)
        left += values
    ax.set_xlabel("Composite score (0-100, equal-weighted across 4 categories)")
    ax.set_title("Top 15 S&P 100 Companies by Composite Score")
    ax.legend(loc="lower right")
    plt.tight_layout()
    plt.savefig("top15_chart.png", dpi=150)
    print("\nSaved top15_chart.png")


if __name__ == "__main__":
    main()
