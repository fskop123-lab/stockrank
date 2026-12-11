import math

import numpy as np
import pandas as pd
import pytest

from stockrank import explain
from stockrank.factors import ALL_FACTORS, METRICS, TIERS
from stockrank.scoring import (assign_tiers, group_median, score_universe, sector_neutral_z, tier_movers,
                               weighted_mean, winsorize)


def _with_raw(scored, raw):
    return scored.join(raw[[c for c in raw.columns if c not in scored.columns]])


def test_winsorize_clips_extremes_only():
    s = pd.Series(list(range(1, 100)) + [10_000.0])
    w = winsorize(s)
    assert w.max() < 200
    assert w.iloc[50] == s.iloc[50]
    assert w.isna().sum() == 0


def test_winsorize_keeps_missing_values_missing():
    s = pd.Series([1.0, np.nan, 3.0, 4.0, 5.0])
    assert winsorize(s).isna().sum() == 1


def test_sector_neutral_z_removes_sector_level():
    # Tech trades at a higher level than Energy; within each sector the spread is identical.
    vals = pd.Series([10, 11, 12, 13, 14, 15, 16, 17, 1, 2, 3, 4, 5, 6, 7, 8], dtype=float)
    sectors = pd.Series(["Tech"] * 8 + ["Energy"] * 8)
    z = sector_neutral_z(vals, sectors, min_sector=8)
    assert z[:8].mean() == pytest.approx(0, abs=1e-9)
    assert z[8:].mean() == pytest.approx(0, abs=1e-9)
    # Same position in its sector, (almost) the same score. Winsorizing the pooled 1st/99th
    # percentile trims the very top of Tech and the very bottom of Energy a little.
    assert np.allclose(z[:8].to_numpy(), z[8:].to_numpy(), atol=0.1)


def test_small_sector_falls_back_to_whole_index():
    vals = pd.Series([1.0] * 10 + [5.0, 6.0])
    sectors = pd.Series(["Big"] * 10 + ["Tiny"] * 2)
    z = sector_neutral_z(vals, sectors, min_sector=8)
    # Against its own 2-stock sector, 5.0 would be below average. Against the index it is far above.
    assert z.iloc[10] > 1.0 and z.iloc[11] > 1.0


def test_z_scores_are_clipped():
    vals = pd.Series([0.0] * 200 + [1.0])
    z = sector_neutral_z(vals, pd.Series(["A"] * 201), min_sector=8)
    assert z.max() <= 3.0


def test_constant_metric_gives_neutral_score():
    z = sector_neutral_z(pd.Series([2.0] * 10), pd.Series(["A"] * 10))
    assert (z == 0).all()


def test_group_median_uses_index_median_for_small_sectors():
    vals = pd.Series([10.0] * 8 + [100.0, 200.0])
    sectors = pd.Series(["Big"] * 8 + ["Tiny"] * 2)
    med = group_median(vals, sectors, min_sector=8)
    assert med.iloc[0] == 10.0
    assert med.iloc[9] == vals.median()


def test_weighted_mean_renormalises_over_available_factors():
    f = pd.DataFrame({"a": [1.0, 1.0], "b": [3.0, np.nan]})
    out = weighted_mean(f, {"a": 1.0, "b": 1.0})
    assert out.iloc[0] == pytest.approx(2.0)
    assert out.iloc[1] == pytest.approx(1.0)  # b missing: a alone


def test_weighted_mean_zero_weight_drops_factor():
    f = pd.DataFrame({"a": [1.0], "b": [100.0]})
    assert weighted_mean(f, {"a": 1.0, "b": 0.0}).iloc[0] == pytest.approx(1.0)


def test_tier_distribution_for_100_stocks():
    tiers = assign_tiers(pd.Series(np.linspace(1, 0, 100)))
    counts = tiers.value_counts()
    assert [counts.get(t, 0) for t in TIERS] == [5, 15, 30, 30, 15, 5]
    assert tiers.iloc[0] == "S" and tiers.iloc[-1] == "F"


def test_missing_blend_is_not_rated():
    tiers = assign_tiers(pd.Series([0.9, np.nan, 0.1]))
    assert tiers.iloc[1] == "NR"


def test_direction_lower_volatility_scores_higher(universe_frame):
    df = universe_frame.copy()
    df["vol_1y"] = np.linspace(0.1, 0.6, len(df))
    out = score_universe(df)
    assert out.loc["T000", "z_vol_1y"] > out.loc["T099", "z_vol_1y"]


def test_all_weight_on_one_factor_ranks_by_that_factor(universe_frame):
    weights = {f: 0.0 for f in ALL_FACTORS}
    weights["momentum"] = 1.0
    weights["trend"] = 1.0
    df = universe_frame.copy()
    df["sector"] = "One"
    base = np.linspace(-0.3, 0.6, len(df))
    for k in ("mom_12_1", "ma200_gap", "trend_strength", "rs_6m"):
        df[k] = base
    out = score_universe(df, weights)
    assert out["composite"].rank().corr(pd.Series(base, index=df.index).rank()) > 0.999
    assert out.loc[df.index[-1], "tier"] == "S"
    assert out.loc[df.index[0], "tier"] == "F"


def test_missing_data_lowers_coverage_and_can_unrate(universe_frame):
    df = universe_frame.copy()
    keys = [m.key for m in METRICS]
    df.loc["T000", keys[3:8]] = np.nan                    # 5 quality/growth inputs, still above 50%
    df.loc["T001", keys] = np.nan                         # nothing at all
    df.loc["T001", ["mom_12_1", "ma200_gap"]] = 0.1
    out = score_universe(df)
    assert out.loc["T000", "coverage"] == pytest.approx(1 - 5 / len(keys))
    assert out.loc["T000", "tier"] in TIERS
    assert out.loc["T001", "tier"] == "NR"
    assert math.isnan(out.loc["T001", "rank"])


def test_analyst_upside_discounted_for_thin_coverage(universe_frame):
    df = universe_frame.copy()
    df.loc["T000", ["price", "target_mean", "n_analysts"]] = [100.0, 150.0, 2]
    df.loc["T001", ["price", "target_mean", "n_analysts"]] = [100.0, 150.0, 20]
    out = score_universe(df)
    assert out.loc["T000", "analyst_upside_adj"] == pytest.approx(0.5 * 2 / 5)
    assert out.loc["T001", "analyst_upside_adj"] == pytest.approx(0.5)


def test_value_gap_ignored_for_low_quality_cheap_stocks(universe_frame):
    df = universe_frame.copy()
    df["sector"] = "One"
    quality = ["roe", "gross_margin", "debt_to_equity", "eps_variability"]
    # T000: very cheap, terrible quality.  T001: very cheap, excellent quality.
    df.loc["T000", "earnings_yield"] = 0.30
    df.loc["T001", "earnings_yield"] = 0.30
    df.loc["T000", quality] = [-0.5, 0.01, 5.0, 2.0]
    df.loc["T001", quality] = [0.5, 0.9, 0.0, 0.0]
    out = score_universe(df)
    assert out.loc["T001", "z_value_gap"] > 1.0
    assert out.loc["T000", "z_value_gap"] <= 0.0


def test_value_gap_premium_still_penalised_for_low_quality(universe_frame):
    df = universe_frame.copy()
    df["sector"] = "One"
    df.loc["T000", "earnings_yield"] = 0.005          # very expensive
    df.loc["T000", ["roe", "gross_margin", "debt_to_equity", "eps_variability"]] = [-0.5, 0.01, 5.0, 2.0]
    out = score_universe(df)
    assert out.loc["T000", "z_value_gap"] < -1.0


def test_percentiles_and_blend_are_consistent(universe_frame):
    out = score_universe(universe_frame)
    assert out["composite_pct"].between(0, 1).all()
    blend = (out["composite_pct"] + out["potential_pct"]) / 2
    assert np.allclose(out["blend_pct"], blend)
    rated = out[out["tier"] != "NR"]
    assert rated["rank"].min() == 1 and rated["rank"].max() == len(rated)


def test_metric_subset_for_backtest(universe_frame):
    keys = [m.key for m in METRICS if m.price_based]
    out = score_universe(universe_frame[["sector"] + keys], metric_keys=keys)
    assert (out["coverage"] == 1.0).all()
    assert "value" not in out.columns
    assert out["tier"].isin(TIERS).all()


def test_tier_movers():
    prev = pd.DataFrame({"tier": ["S", "B", "C", "NR"]}, index=["A", "B", "C", "D"])
    cur = pd.DataFrame({"tier": ["A", "B", "S", "C"]}, index=["A", "B", "C", "D"])
    m = tier_movers(prev, cur)
    assert list(m.index) == ["C", "A"]                    # biggest move first, NR ignored
    assert m.loc["C", "steps"] == 3 and m.loc["A", "steps"] == -1


def test_reason_line_names_tier_and_strengths(universe_frame):
    df = universe_frame.copy()
    df.loc["T000", "mom_12_1"] = 0.9
    out = _with_raw(score_universe(df), df)
    row = out.loc["T000"]
    line = explain.reason_line(row)
    assert line.startswith(f"{row['tier']}: ")
    assert "Strong momentum (+90% over 12-1 months)" in line


def test_phrases_use_actual_values():
    row = pd.Series({"eps_rev_90d": 0.12, "fpe": 14.0, "sector_fpe_median": 20.0, "value_gap": 0.43,
                     "analyst_upside": 0.25, "n_analysts": 3, "z_eps_rev_90d": 2.0})
    assert explain.phrase("eps_rev_90d", row) == "EPS estimates up 12% in 90 days"
    assert explain.phrase("value_gap", row) == "30% below sector P/E"
    assert explain.phrase("analyst_upside_adj", row) == "+25% to the mean analyst target (3 analysts)"


def test_explanation_has_three_or_four_sentences(universe_frame):
    out = _with_raw(score_universe(universe_frame), universe_frame)
    text = explain.explanation("T010", out.loc["T010"], "Test Index")
    assert 3 <= text.count(". ") + 1 <= 4
    assert "T010 ranks" in text
