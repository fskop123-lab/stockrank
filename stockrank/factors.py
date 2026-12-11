"""Every metric the model uses, with its factor, direction and formula. Single source of truth."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Metric:
    key: str
    factor: str
    score: str          # "composite" or "potential"
    direction: int      # +1 higher is better, -1 lower is better
    label: str
    formula: str
    fmt: str = "pct"    # pct | ratio | num
    price_based: bool = False


METRICS: list[Metric] = [
    # ---------------- Composite ----------------
    Metric("earnings_yield", "value", "composite", +1, "Earnings yield (1 / forward P/E)",
           "Forward EPS (next fiscal year, consensus) ÷ price"),
    Metric("ebitda_ev", "value", "composite", +1, "EBITDA yield (1 / EV/EBITDA)",
           "EBITDA (TTM) ÷ enterprise value"),
    Metric("fcf_yield", "value", "composite", +1, "Free-cash-flow yield",
           "(Operating cash flow − capex, last 4 quarters) ÷ market cap"),
    Metric("roe", "quality", "composite", +1, "Return on equity",
           "Net income (TTM) ÷ shareholders' equity; blank when equity is negative"),
    Metric("gross_margin", "quality", "composite", +1, "Gross margin",
           "Gross profit (TTM) ÷ revenue (TTM)"),
    Metric("debt_to_equity", "quality", "composite", -1, "Debt-to-equity",
           "Total debt ÷ shareholders' equity", "ratio"),
    Metric("eps_variability", "quality", "composite", -1, "Earnings variability (lower = steadier)",
           "std(EPS[q] − EPS[q−4], last 8) ÷ mean(|EPS|, last 12 quarters)", "ratio"),
    Metric("rev_growth_yoy", "growth", "composite", +1, "Revenue growth YoY",
           "Latest quarter revenue ÷ same quarter a year earlier − 1"),
    Metric("eps_growth_yoy", "growth", "composite", +1, "Earnings growth YoY",
           "Latest quarter earnings ÷ same quarter a year earlier − 1"),
    Metric("rev_cagr_3y", "growth", "composite", +1, "Revenue growth, 3-year CAGR",
           "(Revenue FY0 ÷ Revenue FY−3)^(1/3) − 1 (2-year if only 3 years exist)"),
    Metric("eps_cagr_3y", "growth", "composite", +1, "EPS growth, 3-year CAGR",
           "(EPS FY0 ÷ EPS FY−3)^(1/3) − 1; blank unless both are positive"),
    Metric("mom_12_1", "momentum", "composite", +1, "12-1 month momentum",
           "Price 21 trading days ago ÷ price 252 trading days ago − 1", price_based=True),
    Metric("ma200_gap", "momentum", "composite", +1, "Price vs. 200-day average",
           "Price ÷ 200-day simple moving average − 1", price_based=True),
    Metric("vol_1y", "risk", "composite", -1, "Volatility, 1 year",
           "std(daily returns, 252 days) × √252", price_based=True),
    Metric("beta_1y", "risk", "composite", -1, "Beta vs. benchmark, 1 year",
           "cov(stock, benchmark daily returns) ÷ var(benchmark), 252 days", "ratio", price_based=True),
    Metric("rel_mdd_1y", "risk", "composite", +1, "Max drawdown vs. benchmark",
           "Stock's 1-year max drawdown − benchmark's (negative = fell harder)", price_based=True),
    # ---------------- Potential ----------------
    Metric("analyst_upside_adj", "upside", "potential", +1, "Analyst upside (coverage-adjusted)",
           "(Mean target ÷ price − 1) × min(1, analysts ÷ 5)"),
    Metric("rec_mean", "sentiment", "potential", -1, "Analyst rating (1 = strong buy, 5 = sell)",
           "Mean of analyst recommendations", "num"),
    Metric("reco_trend_3m", "sentiment", "potential", +1, "Rating trend, 3 months",
           "Net bullish share now − 3 months ago; net bullish = (strong buy + buy − sell − strong sell) ÷ all"),
    Metric("eps_rev_30d", "revisions", "potential", +1, "EPS estimate revision, 30 days",
           "Average over this and next fiscal year of (estimate now − 30 days ago) ÷ |30 days ago|"),
    Metric("eps_rev_90d", "revisions", "potential", +1, "EPS estimate revision, 90 days",
           "Average over this and next fiscal year of (estimate now − 90 days ago) ÷ |90 days ago|"),
    Metric("eps_surprise_4q", "revisions", "potential", +1, "EPS surprise, last 4 quarters",
           "mean((actual − estimate) ÷ |estimate|), each quarter clipped to ±100%"),
    Metric("rev_accel", "acceleration", "potential", +1, "Revenue growth acceleration",
           "YoY growth of latest quarter − mean YoY growth of the 4 quarters before it"),
    Metric("value_gap", "valuation_gap", "potential", +1, "Discount to sector P/E (quality-gated)",
           "Sector median forward P/E ÷ forward P/E − 1. A discount only counts when the "
           "Quality factor is above the index median; a premium always counts"),
    Metric("trend_strength", "trend", "potential", +1, "Trend confirmation",
           "min(price ÷ 50-day avg − 1, price ÷ 200-day avg − 1); positive only above both",
           price_based=True),
    Metric("rs_6m", "trend", "potential", +1, "Relative strength vs. benchmark, 6 months",
           "Stock 6-month return − benchmark 6-month return", price_based=True),
]

METRIC_BY_KEY = {m.key: m for m in METRICS}

COMPOSITE_FACTORS = ["value", "quality", "growth", "momentum", "risk"]
POTENTIAL_FACTORS = ["upside", "sentiment", "revisions", "acceleration", "valuation_gap", "trend"]
ALL_FACTORS = COMPOSITE_FACTORS + POTENTIAL_FACTORS

FACTOR_LABELS = {
    "value": "Value", "quality": "Quality", "growth": "Growth", "momentum": "Momentum",
    "risk": "Low risk", "upside": "Analyst upside", "sentiment": "Analyst sentiment",
    "revisions": "Earnings revisions", "acceleration": "Growth acceleration",
    "valuation_gap": "Valuation gap", "trend": "Trend",
}

# Raw inputs that aren't scored directly but are needed to compute something.
SUPPORT_FIELDS = ["price", "market_cap", "forward_eps", "target_mean", "target_median", "target_high",
                  "target_low", "n_analysts", "fcf_ttm", "eps_fy0", "eps_fy1"]

TIERS = ["S", "A", "B", "C", "D", "F"]
TIER_CUTS = [0.05, 0.20, 0.50, 0.80, 0.95, 1.00]   # cumulative share of the ranked list
TIER_COLORS = {"S": "#ff5d5d", "A": "#ff9a3d", "B": "#ffd43b", "C": "#5ee07a", "D": "#2fc6e0",
               "F": "#4f8cff", "NR": "#8a919c"}


def metrics_for(factor: str) -> list[Metric]:
    return [m for m in METRICS if m.factor == factor]


def default_weights() -> dict[str, float]:
    return {f: 1.0 for f in ALL_FACTORS}
