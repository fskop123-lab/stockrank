"""Streamlit app: tier board, table, sector heatmap, stock detail, backtest, methodology.

    streamlit run app.py

Reads only from the SQLite cache. The "Refresh data" button runs the same job as
`python -m stockrank.refresh`, with a progress bar.
"""
from __future__ import annotations

import gzip
import math
import os
import shutil
import sqlite3
import time
from contextlib import closing

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import requests
import streamlit as st

from stockrank import backtest, config, dataset, db, explain
from stockrank import refresh as refresh_job
from stockrank.factors import (ALL_FACTORS, COMPOSITE_FACTORS, FACTOR_LABELS, METRIC_BY_KEY, METRICS,
                               POTENTIAL_FACTORS, TIER_COLORS, TIERS)
from stockrank.scoring import tier_movers

st.set_page_config(page_title="Stock Tier List", page_icon="📊", layout="wide")

VIEWS = ["Tier board", "Table", "Sector heatmap", "Stock detail", "Backtest", "Methodology & data"]
CAP_BUCKETS = [("Mega (> $200B)", 200e9, math.inf), ("Large ($10-200B)", 10e9, 200e9),
               ("Mid ($2-10B)", 2e9, 10e9), ("Small (< $2B)", 0, 2e9)]


# ---------------------------------------------------------------- styling ----

def inject_css() -> None:
    rules = []
    for t, c in TIER_COLORS.items():
        rules.append(f"""
        .st-key-pills_{t} button {{ background:{c}22 !important; border:1px solid {c} !important;
            color:#f2f4f8 !important; font-weight:600; font-family:ui-monospace,Menlo,Consolas,monospace; }}
        .st-key-pills_{t} button:hover {{ background:{c}55 !important; }}
        .tier-label.t-{t} {{ background:{c}; }}""")
    st.markdown(f"""<style>
        .tier-label {{ color:#111; font-weight:800; font-size:1.9rem; text-align:center; border-radius:8px;
            min-height:3.1rem; display:flex; align-items:center; justify-content:center; }}
        .tier-count {{ color:#9aa3b2; font-size:.75rem; text-align:center; margin-top:2px; }}
        .badge {{ display:inline-block; padding:2px 12px; border-radius:6px; color:#111; font-weight:800; }}
        {''.join(rules)}
        </style>""", unsafe_allow_html=True)


# ------------------------------------------------------------ data access ----

@st.cache_resource(ttl=3600, show_spinner="Checking for the nightly data file…")
def sync_remote_db() -> str:
    """Deployed app: download the nightly database published by GitHub Actions (if DATA_URL is set)."""
    url = config.get_secret("DATA_URL")
    path = config.DB_PATH
    if not url:
        return "no DATA_URL set; using the local cache"
    if path.exists() and time.time() - path.stat().st_mtime < 12 * 3600:
        return "local cache is less than 12 hours old"
    path.parent.mkdir(parents=True, exist_ok=True)
    gz_tmp, db_tmp = path.with_suffix(".download.gz"), path.with_suffix(".download")
    try:
        with requests.get(url, stream=True, timeout=180) as r:
            r.raise_for_status()
            with open(gz_tmp, "wb") as f:
                shutil.copyfileobj(r.raw, f)
        with gzip.open(gz_tmp, "rb") as src, open(db_tmp, "wb") as dst:
            shutil.copyfileobj(src, dst)
        with closing(sqlite3.connect(db_tmp)) as check:
            check.execute("SELECT COUNT(*) FROM metrics").fetchone()
        for suffix in ("-wal", "-shm"):
            p = path.with_name(path.name + suffix)
            if p.exists():
                p.unlink()
        os.replace(db_tmp, path)
        return "downloaded the nightly data file"
    except Exception as exc:  # noqa: BLE001
        return f"could not download the nightly data file ({exc}); using the local cache"
    finally:
        gz_tmp.unlink(missing_ok=True)
        db_tmp.unlink(missing_ok=True)


def data_version() -> str:
    if not config.DB_PATH.exists():
        return "empty"
    with closing(db.connect()) as conn:
        return db.get_meta(conn, "last_refresh") or "empty"


@st.cache_data(show_spinner=False)
def load_raw(universe: str, version: str):
    with closing(db.connect()) as conn:
        return dataset.load_universe(conn, universe)


@st.cache_data(show_spinner="Scoring…")
def load_view(universe: str, version: str, weights: tuple) -> pd.DataFrame:
    raw, _ = load_raw(universe, version)
    return dataset.build_view(raw, dict(weights))


@st.cache_data(show_spinner=False)
def load_movers(universe: str, version: str) -> tuple[pd.DataFrame, str, str]:
    with closing(db.connect()) as conn:
        dates = db.tier_dates(conn, universe)
        if len(dates) < 2:
            return pd.DataFrame(), dates[0] if dates else "", ""
        cur, prev = db.load_tiers(conn, universe, dates[0]), db.load_tiers(conn, universe, dates[1])
    return tier_movers(prev, cur), dates[0], dates[1]


@st.cache_data(show_spinner=False)
def load_price_pair(ticker: str, bench: str, version: str) -> pd.DataFrame:
    with closing(db.connect()) as conn:
        return db.load_prices(conn, [ticker, bench])


@st.cache_data(show_spinner=False)
def load_status(version: str) -> dict:
    with closing(db.connect()) as conn:
        today = config.utcnow().strftime("%Y-%m-%d")
        return {
            "fmp_today": db.api_calls_today(conn, "fmp", today),
            "errors": db.recent_errors(conn, 300),
            "universes": db.get_meta(conn, "last_refresh_universes") or "",
        }


@st.cache_data(show_spinner=False)
def run_backtest_cached(universe: str, version: str, weights: tuple):
    return backtest.run_for_universe(universe, dict(weights))


# ---------------------------------------------------------------- helpers ----

def weights_from_state() -> dict[str, float]:
    return {f: float(st.session_state.get(f"w_{f}", 1.0)) for f in ALL_FACTORS}


def reset_weights() -> None:
    for f in ALL_FACTORS:
        st.session_state[f"w_{f}"] = 1.0


def open_detail(ticker: str) -> None:
    st.session_state.selected = ticker
    st.session_state.view = "Stock detail"


def on_pill(key: str) -> None:
    value = st.session_state.get(key)
    if value:
        open_detail(value)
    st.session_state[key] = None


def on_table_select() -> None:
    event = st.session_state.get("table_select")
    rows = event.selection.rows if event else []
    order = st.session_state.get("table_order", [])
    if rows and rows[0] < len(order):
        open_detail(order[rows[0]])


def fmt_metric(key: str, v) -> str:
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return "—"
    m = METRIC_BY_KEY.get(key)
    if key == "earnings_yield":
        return f"{v:.2%}" + (f"  (P/E {1 / v:.1f})" if v > 0 else "")
    if key == "ebitda_ev":
        return f"{v:.2%}" + (f"  (EV/EBITDA {1 / v:.1f})" if v > 0 else "")
    if m is None or m.fmt == "pct":
        return f"{v:+.1%}" if key not in ("roe", "gross_margin", "fcf_yield", "vol_1y") else f"{v:.1%}"
    return f"{v:.2f}"


def fmt_cap(v) -> str:
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return "—"
    return f"${v / 1e12:.2f}T" if v >= 1e12 else f"${v / 1e9:.1f}B"


def cap_bucket(v) -> str:
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return "Unknown"
    return next(label for label, lo, hi in CAP_BUCKETS if lo <= v < hi)


def age_text(iso_ts: str) -> str:
    try:
        ts = config.parse_iso(iso_ts)
    except (ValueError, TypeError):
        return "never"
    hours = (config.utcnow() - ts).total_seconds() / 3600
    local = ts.astimezone(config.NY).strftime("%b %d, %I:%M %p ET")
    return f"{local} ({hours:.0f}h ago)" if hours < 48 else f"{local} ({hours / 24:.0f} days ago)"


def tier_badge(tier: str) -> str:
    return f"<span class='badge' style='background:{TIER_COLORS.get(tier, '#555')}'>{tier}</span>"


# -------------------------------------------------------------- refresh UI ----

def run_refresh(universes: list[str], force: bool) -> None:
    bar = st.progress(0.0, text="Starting refresh…")
    started = time.time()

    def progress(frac: float, msg: str) -> None:
        frac = min(max(frac, 0.0), 1.0)
        elapsed = time.time() - started
        eta = f" · about {elapsed / frac * (1 - frac) / 60:.0f} min left" if 0.05 < frac < 1 else ""
        bar.progress(frac, text=f"{msg}{eta}")

    try:
        report = refresh_job.refresh(universes, progress=progress, force=force)
    except refresh_job.RefreshLocked as exc:
        st.warning(str(exc))
        return
    except Exception as exc:  # noqa: BLE001
        st.error(f"Refresh failed: {exc}")
        return
    st.cache_data.clear()
    st.success(f"Refresh finished in {report.get('seconds', 0) / 60:.1f} min: {report.get('tickers')} tickers, "
               f"{report.get('yahoo_errors', 0)} Yahoo errors, {report.get('finnhub_errors', 0)} Finnhub errors.")
    time.sleep(1.5)
    st.rerun()


# ------------------------------------------------------------------- views ----

def view_tier_board(view: pd.DataFrame, shown: pd.DataFrame, universe: str, version: str) -> None:
    left, right = st.columns([5, 1.4], gap="large")
    with left:
        st.caption("Click a ticker to open its detail page. Filters hide stocks but never change tiers.")
        for tier in TIERS:
            rows = shown[shown["tier"] == tier]
            c1, c2 = st.columns([1, 11], vertical_alignment="center")
            with c1:
                st.markdown(f"<div class='tier-label t-{tier}'>{tier}</div>"
                            f"<div class='tier-count'>{len(rows)} stock{'' if len(rows) == 1 else 's'}</div>", unsafe_allow_html=True)
            with c2:
                if rows.empty:
                    st.caption("—")
                else:
                    st.pills(f"Tier {tier}", options=list(rows.index), selection_mode="single",
                             key=f"pills_{tier}", on_change=on_pill, args=(f"pills_{tier}",),
                             label_visibility="collapsed")
        nr = shown[shown["tier"] == "NR"]
        if not nr.empty:
            with st.expander(f"Not rated: {len(nr)} stocks with less than {config.MIN_COVERAGE:.0%} data coverage"):
                st.pills("Not rated", options=list(nr.index), selection_mode="single", key="pills_NR",
                         on_change=on_pill, args=("pills_NR",), label_visibility="collapsed")
    with right:
        st.subheader("Biggest movers")
        movers, cur, prev = load_movers(universe, version)
        if not cur or movers is None or (movers.empty and not prev):
            st.caption("Appears after the second daily refresh: it compares today's tiers with the previous "
                       "refresh (default equal weights).")
        elif movers.empty:
            st.caption(f"No tier changes between {prev} and {cur}.")
        else:
            st.caption(f"Tier changes {prev} → {cur} (equal weights)")
            for t, r in movers.head(15).iterrows():
                arrow = "▲" if r["steps"] > 0 else "▼"
                color = "#4caf50" if r["steps"] > 0 else "#ef5350"
                st.markdown(f"<span style='color:{color}'>{arrow}</span> **{t}** "
                            f"{tier_badge(r['tier_from'])} → {tier_badge(r['tier_to'])}",
                            unsafe_allow_html=True)
            if len(movers) > 15:
                st.caption(f"+{len(movers) - 15} more")


def view_table(shown: pd.DataFrame) -> None:
    t = pd.DataFrame(index=shown.index)
    t["Tier"] = shown["tier"]
    t["Rank"] = shown["rank"]
    t["Name"] = shown.get("name")
    t["Sector"] = shown["sector"]
    t["Blend"] = shown["blend_pct"] * 100
    t["Composite"] = shown["composite_pct"] * 100
    t["Potential"] = shown["potential_pct"] * 100
    for f in ALL_FACTORS:
        if f in shown:
            t[FACTOR_LABELS[f]] = shown[f]
    t["Coverage"] = shown["coverage"] * 100
    t["Mkt cap $B"] = shown.get("market_cap", pd.Series(np.nan, index=shown.index)) / 1e9
    t["Reason"] = shown["reason"]
    st.session_state.table_order = list(t.index)
    pct = dict(min_value=0, max_value=100, format="%.0f")
    cfg = {
        "Blend": st.column_config.ProgressColumn("Blend pct", help="Average of the two percentiles", **pct),
        "Composite": st.column_config.ProgressColumn("Composite pct", **pct),
        "Potential": st.column_config.ProgressColumn("Potential pct", **pct),
        "Coverage": st.column_config.NumberColumn("Coverage", format="%.0f%%"),
        "Rank": st.column_config.NumberColumn(format="%d"),
        "Mkt cap $B": st.column_config.NumberColumn(format="%.1f"),
        "Reason": st.column_config.TextColumn(width="large"),
    }
    for f in ALL_FACTORS:
        cfg[FACTOR_LABELS[f]] = st.column_config.NumberColumn(format="%.2f", help="Factor score (average z-score)")
    st.caption("Factor columns are sector-neutral z-scores (0 = sector average, +1 = one standard deviation "
               "better). Click a column header to sort; select a row to open the stock.")
    st.dataframe(t, column_config=cfg, height=640, width="stretch", on_select=on_table_select,
                 selection_mode="single-row", key="table_select")
    st.download_button("Download CSV", t.to_csv().encode(), "tiers.csv", "text/csv")


def view_heatmap(view: pd.DataFrame) -> None:
    rated = view[view["tier"] != "NR"]
    cols = [f for f in ["composite", "potential"] + ALL_FACTORS if f in rated]
    g = rated.groupby("sector")
    heat = g[cols].mean()
    counts = g.size()
    heat.index = [f"{s} ({counts[s]})" for s in heat.index]
    heat = heat.sort_values("composite", ascending=False)
    labels = ["Composite", "Potential"] + [FACTOR_LABELS[f] for f in cols[2:]]
    fig = px.imshow(heat.to_numpy(), x=labels, y=list(heat.index), color_continuous_scale="RdYlGn",
                    zmin=-0.6, zmax=0.6, text_auto=".2f", aspect="auto")
    fig.update_layout(height=40 * len(heat) + 140, margin=dict(l=10, r=10, t=30, b=10),
                      coloraxis_colorbar=dict(title="avg score"))
    st.caption("Average score by sector. Factor scores are sector-neutral, so these mostly show how a sector's "
               "stocks do on the cross-sector parts: Composite, Potential, and sectors scored against the "
               "whole index because they are small.")
    st.plotly_chart(fig, width="stretch")
    mix = pd.crosstab(rated["sector"], rated["tier"]).reindex(columns=TIERS, fill_value=0)
    mix = mix.div(mix.sum(axis=1), axis=0).loc[[s.rsplit(" (", 1)[0] for s in heat.index]]
    fig2 = go.Figure([go.Bar(name=t, y=mix.index, x=mix[t], orientation="h", marker_color=TIER_COLORS[t])
                      for t in TIERS])
    fig2.update_layout(barmode="stack", height=40 * len(mix) + 120, xaxis_tickformat=".0%",
                       margin=dict(l=10, r=10, t=30, b=10), title="Tier mix by sector")
    st.plotly_chart(fig2, width="stretch")


def view_detail(view: pd.DataFrame, prov: pd.DataFrame, universe: str, version: str) -> None:
    order = list(view.index)
    sel = st.session_state.get("selected")
    idx = order.index(sel) if sel in order else 0
    ticker = st.selectbox("Stock", order, index=idx,
                          format_func=lambda t: f"{t} · {view.at[t, 'name']} ({view.at[t, 'tier']})")
    st.session_state.selected = ticker
    row = view.loc[ticker]
    u = config.UNIVERSES[universe]

    st.markdown(f"## {ticker} · {row.get('name', '')} &nbsp;{tier_badge(row['tier'])}", unsafe_allow_html=True)
    st.caption(f"{row['sector']} · market cap {fmt_cap(row.get('market_cap'))} · price "
               f"{'$%.2f' % row['price'] if pd.notna(row.get('price')) else '—'}")
    st.markdown(f"**{row['reason']}**")
    c = st.columns(5)
    c[0].metric("Tier", row["tier"])
    c[1].metric("Rank", f"{int(row['rank'])} of {int(row['n_rated'])}" if pd.notna(row["rank"]) else "—")
    c[2].metric("Composite pct", f"{row['composite_pct'] * 100:.0f}" if pd.notna(row["composite_pct"]) else "—")
    c[3].metric("Potential pct", f"{row['potential_pct'] * 100:.0f}" if pd.notna(row["potential_pct"]) else "—")
    c[4].metric("Data coverage", f"{row['coverage']:.0%}")
    st.write(explain.explanation(ticker, row, u.label))

    left, right = st.columns(2, gap="large")
    with left:
        span = st.segmented_control("Period", ["1Y", "3Y", "5Y", "10Y"], default="1Y", key="span")
        prices = load_price_pair(ticker, u.benchmark, version)
        if ticker in prices and u.benchmark in prices:
            years = int((span or "1Y")[:-1])
            p = prices[prices.index >= prices.index.max() - pd.DateOffset(years=years)].dropna()
            if not p.empty:
                norm = p / p.iloc[0] * 100
                fig = go.Figure([go.Scatter(x=norm.index, y=norm[ticker], name=ticker, line=dict(width=2.5)),
                                 go.Scatter(x=norm.index, y=norm[u.benchmark], name=u.benchmark,
                                            line=dict(width=1.5, dash="dot"))])
                fig.update_layout(title=f"{ticker} vs {u.benchmark}, growth of 100", height=380,
                                  margin=dict(l=10, r=10, t=50, b=10), legend=dict(orientation="h", y=1.08))
                st.plotly_chart(fig, width="stretch")
        else:
            st.info("No price history cached for this stock.")
    with right:
        factors = [f for f in ALL_FACTORS if f in view]
        pct = view.loc[view["tier"] != "NR", factors].rank(pct=True)
        vals = (pct.loc[ticker] * 100 if ticker in pct.index else view.loc[ticker, factors] * 0).tolist()
        names = [FACTOR_LABELS[f] for f in factors]
        fig = go.Figure(go.Scatterpolar(r=vals + vals[:1], theta=names + names[:1], fill="toself",
                                        line_color=TIER_COLORS.get(row["tier"], "#4f9dff")))
        fig.update_layout(title="Factor percentiles within the index (50 = middle)", height=380,
                          polar=dict(radialaxis=dict(range=[0, 100], tickvals=[25, 50, 75])),
                          margin=dict(l=40, r=40, t=50, b=20), showlegend=False)
        st.plotly_chart(fig, width="stretch")

    st.markdown("#### Analyst price targets")
    lo, hi = row.get("target_low"), row.get("target_high")
    mean, med, price = row.get("target_mean"), row.get("target_median"), row.get("price")
    if pd.notna(lo) and pd.notna(hi) and pd.notna(price):
        fig = go.Figure()
        fig.add_trace(go.Scatter(x=[lo, hi], y=[0, 0], mode="lines", line=dict(width=10, color="#3a4256"),
                                 hoverinfo="skip", showlegend=False))
        # Labels alternate above and below the bar so close values (mean vs. median) stay readable.
        for x, name, sym, col, where in ((lo, "Low", "line-ns", "#9aa3b2", "top center"),
                                         (hi, "High", "line-ns", "#9aa3b2", "top center"),
                                         (med, "Median", "circle", "#ffdf7f", "bottom center"),
                                         (mean, "Mean", "diamond", "#ffbf7f", "top center"),
                                         (price, "Price now", "triangle-down", "#4f9dff", "bottom center")):
            if pd.notna(x):
                fig.add_trace(go.Scatter(x=[x], y=[0], mode="markers+text", name=name, text=[f"{name}<br>${x:,.0f}"],
                                         textposition=where, marker=dict(size=16, symbol=sym, color=col,
                                                                         line=dict(width=2, color=col))))
        fig.update_layout(height=200, showlegend=False, yaxis=dict(visible=False, range=[-1, 1]),
                          margin=dict(l=10, r=10, t=10, b=10), xaxis_tickprefix="$")
        st.plotly_chart(fig, width="stretch")
        n = row.get("n_analysts")
        st.caption(f"{int(n) if pd.notna(n) else '?'} analysts · mean target {(mean / price - 1):+.0%} vs price · "
                   f"average rating {row.get('rec_mean', float('nan')):.2f} (1 = strong buy, 5 = sell). "
                   "Targets are 12-month and historically optimistic; treat them as sentiment, not a forecast.")
    else:
        st.caption("No analyst targets available.")

    st.markdown("#### Every input, with its source")
    p = prov[prov["ticker"] == ticker].set_index("metric") if not prov.empty else pd.DataFrame()
    rows = []
    for m in METRICS:
        v = row.get(m.key)
        rows.append({
            "Factor": FACTOR_LABELS[m.factor], "Input": m.label, "Value": fmt_metric(m.key, v),
            "Score (z)": row.get(f"z_{m.key}"),
            "Source": p.at[m.key, "source"] if m.key in p.index else (
                "computed in app" if m.key in ("analyst_upside_adj", "value_gap") and pd.notna(v) else "missing"),
            "As of (UTC)": p.at[m.key, "asof"] if m.key in p.index else "",
            "Formula": m.formula,
        })
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", height=36 * len(rows) + 40,
                 column_config={"Score (z)": st.column_config.NumberColumn(format="%.2f"),
                                "Formula": st.column_config.TextColumn(width="large")})


def view_backtest(universe: str, version: str, weights: dict) -> None:
    st.markdown("Each month-end, stocks are scored using **only price-based factors** (momentum, risk, trend) "
                "with prices up to that day, cut into tiers, and each tier is held equal-weight for a month.")
    tested_w = {f: weights[f] for f in ("momentum", "risk", "trend")}
    st.caption("Weights used: " + ", ".join(f"{FACTOR_LABELS[f]} {w:g}" for f, w in tested_w.items()))
    key = (universe, version, tuple(sorted(tested_w.items())))
    if st.session_state.get("bt_key") != key and not st.button("Run backtest", type="primary"):
        st.info("Takes 10-60 seconds depending on the index.")
        return
    st.session_state.bt_key = key
    try:
        with st.spinner("Backtesting…"):
            res = run_backtest_cached(universe, version, tuple(sorted(tested_w.items())))
    except Exception as exc:  # noqa: BLE001
        st.error(f"Backtest failed: {exc}")
        return
    (st.success if res.steps_down else st.warning)(res.verdict)
    stats = res.stats.copy()
    st.markdown(f"**{len(res.monthly)} months**, {res.monthly.index[0]:%b %Y} → {res.monthly.index[-1]:%b %Y}, "
                f"{res.n_stocks} stocks, benchmark {res.benchmark}")
    st.dataframe(stats, width="stretch", column_config={
        "CAGR": st.column_config.NumberColumn(format="percent"),
        "Sharpe": st.column_config.NumberColumn(format="%.2f"),
        "MaxDD": st.column_config.NumberColumn("Max drawdown", format="percent"),
        "HitRate": st.column_config.NumberColumn("Hit rate (months beating benchmark)", format="percent"),
        "Months": st.column_config.NumberColumn(format="%d"),
        "AvgStocks": st.column_config.NumberColumn("Avg stocks", format="%.0f"),
    })
    curves = (1 + res.monthly.fillna(0)).cumprod()
    fig = go.Figure()
    for col in curves.columns:
        fig.add_trace(go.Scatter(x=curves.index, y=curves[col], name=col,
                                 line=dict(color=TIER_COLORS.get(col, "#ffffff"),
                                           width=3 if col in ("S", "F") else 1.5,
                                           dash="dot" if col == "Benchmark" else None)))
    fig.update_layout(title="Growth of $1 by tier (log scale)", yaxis_type="log", height=460,
                      margin=dict(l=10, r=10, t=50, b=10))
    st.plotly_chart(fig, width="stretch")
    st.markdown("#### Which inputs carry signal")
    st.caption("Rank IC = correlation between a score and the next month's return, across stocks. "
               "t ≥ 2 is a reliable signal; between -1 and 1 is noise.")
    d = res.diagnostics.copy()
    d.index = [METRIC_BY_KEY[k].label if k in METRIC_BY_KEY else FACTOR_LABELS.get(k, k) for k in d.index]
    st.dataframe(d, width="stretch", column_config={
        "mean_IC": st.column_config.NumberColumn("Mean IC", format="%.3f"),
        "IC_t": st.column_config.NumberColumn("IC t-stat", format="%.2f"),
        "Q5_minus_Q1_annual": st.column_config.NumberColumn("Top-minus-bottom quintile, per year",
                                                            format="percent"),
    })
    c1, c2 = st.columns(2)
    with c1:
        st.markdown("#### Not backtested (can't be done honestly with free data)")
        for k, v in backtest.UNTESTABLE.items():
            st.markdown(f"- **{k}**: {v}")
    with c2:
        st.markdown("#### Limitations")
        for line in backtest.LIMITATIONS:
            st.markdown(f"- {line}")


def view_methodology(version: str) -> None:
    st.markdown("""
**How a tier is made.** Each input is winsorized at the 1st/99th percentile, turned into a z-score
against its own GICS sector (sectors with fewer than 8 stocks are compared with the whole index), clipped
at ±3 and flipped where lower is better. A factor is the average of its available inputs. Composite and
Potential are weighted averages of their factors (weights from the sidebar, renormalised over the factors a
stock has). Tier = rank of (Composite percentile + Potential percentile) / 2: **S** top 5%, **A** next 15%,
**B** 30%, **C** 30%, **D** 15%, **F** bottom 5%. Stocks with under 50% of the 26 inputs are **NR**.
""")
    rows = [{"Score": m.score.title(), "Factor": FACTOR_LABELS[m.factor], "Input": m.label,
             "Better when": "higher" if m.direction > 0 else "lower", "Formula": m.formula}
            for m in METRICS]
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", height=36 * len(rows) + 40,
                 column_config={"Formula": st.column_config.TextColumn(width="large")})
    st.markdown("""
**Sources.** yfinance (primary: prices, quote, targets, ratings, EPS trend, statements) · Finnhub free
(recommendation mix, EPS surprises, quarterly EPS and sales series) · Financial Modeling Prep free
(fallback fundamentals, capped at 240 calls/day) · Wikipedia (index members). Every value is stored with
its source and timestamp; values older than 45 days count as missing.

**Refresh schedule.** Prices, quotes, targets and EPS trend refresh once per trading day after 4:30 pm ET.
Annual statements, cash flow and Finnhub data refresh weekly.
""")
    status = load_status(version)
    c1, c2 = st.columns(2)
    c1.metric("FMP calls used today (UTC)", f"{status['fmp_today']} / {config.FMP_DAILY_LIMIT}")
    c2.metric("Indexes in last refresh", status["universes"] or "—")
    with st.expander(f"Recent data errors ({len(status['errors'])})"):
        st.dataframe(status["errors"], hide_index=True, width="stretch")


# --------------------------------------------------------------------- main ----

def main() -> None:
    inject_css()
    remote_msg = sync_remote_db()
    st.session_state.setdefault("view", VIEWS[0])
    if "universe" not in st.session_state:  # open on an index that has data
        refreshed = load_status(data_version())["universes"].split(",") if config.DB_PATH.exists() else []
        st.session_state.universe = next((u for u in config.UNIVERSES if u in refreshed), "sp500")
    for f in ALL_FACTORS:
        st.session_state.setdefault(f"w_{f}", 1.0)

    with st.sidebar:
        st.title("📊 Stock Tier List")
        universe = st.selectbox("Index", list(config.UNIVERSES), format_func=lambda k: config.UNIVERSES[k].label,
                                key="universe")
        st.radio("View", VIEWS, key="view")

    version = data_version()
    raw, prov = load_raw(universe, version) if version != "empty" else (pd.DataFrame(), pd.DataFrame())
    have_data = not raw.empty and raw.drop(columns=["name", "sector", "sub_industry"], errors="ignore").notna().any().any()

    with st.sidebar:
        st.subheader("Filters")
        sectors = sorted(raw["sector"].dropna().unique()) if have_data else []
        pick_sectors = st.multiselect("Sectors", sectors, placeholder="All sectors")
        pick_caps = st.multiselect("Market cap", [b[0] for b in CAP_BUCKETS] + ["Unknown"], placeholder="All sizes")

        st.subheader("Factor weights")
        st.caption("Relative weights within each score; 0 switches a factor off.")
        with st.expander("Composite (fundamentals)"):
            for f in COMPOSITE_FACTORS:
                st.slider(FACTOR_LABELS[f], 0.0, 3.0, step=0.25, key=f"w_{f}")
        with st.expander("Potential (6-12 months)"):
            for f in POTENTIAL_FACTORS:
                st.slider(FACTOR_LABELS[f], 0.0, 3.0, step=0.25, key=f"w_{f}")
        st.button("Reset to equal weights", on_click=reset_weights)

        st.subheader("Data")
        st.caption(f"Last updated: {age_text(version)}")
        keys = {n: bool(config.get_secret(k)) for n, k in (("Finnhub", "FINNHUB_API_KEY"), ("FMP", "FMP_API_KEY"))}
        st.caption(" · ".join(f"{n} key {'✓' if ok else '✗ (optional)'}" for n, ok in keys.items()))
        if remote_msg and "no DATA_URL" not in remote_msg:
            st.caption(f"Nightly file: {remote_msg}")
        all_idx = st.checkbox("Refresh all four indexes", value=False)
        force = st.checkbox("Ignore cache age (slow)", value=False)
        do_refresh = st.button("Refresh data", type="primary", width="stretch")

    u = config.UNIVERSES[universe]
    st.title(f"{u.label} tier list")

    if do_refresh:
        run_refresh(list(config.UNIVERSES) if all_idx else [universe], force)

    if not have_data:
        st.info(f"No data cached for the {u.label} yet. Click **Refresh data** in the sidebar. The first run "
                "downloads 10 years of prices and fundamentals for every member: about 3-5 minutes for the Dow 30 "
                "and 30-60 minutes for the S&P 500, because of free-tier rate limits. Later runs only fetch what changed.")
        footer()
        return

    weights = weights_from_state()
    view = load_view(universe, version, tuple(sorted(weights.items())))
    shown = view
    if pick_sectors:
        shown = shown[shown["sector"].isin(pick_sectors)]
    if pick_caps:
        shown = shown[shown.get("market_cap", pd.Series(np.nan, index=shown.index)).map(cap_bucket).isin(pick_caps)]

    n_rated = int((view["tier"] != "NR").sum())
    st.caption(f"{n_rated} rated of {len(view)} stocks · benchmark {u.benchmark} · tier = 50/50 blend of Composite "
               f"and Potential percentiles · showing {len(shown)} after filters")

    current = st.session_state.view
    if current == "Tier board":
        view_tier_board(view, shown, universe, version)
    elif current == "Table":
        view_table(shown)
    elif current == "Sector heatmap":
        view_heatmap(view)
    elif current == "Stock detail":
        view_detail(shown if not shown.empty else view, prov, universe, version)
    elif current == "Backtest":
        view_backtest(universe, version, weights)
    else:
        view_methodology(version)
    footer()


def footer() -> None:
    st.divider()
    st.caption(f"⚠️ {config.DISCLAIMER} Data from Yahoo Finance (unofficial), Finnhub, Financial Modeling Prep and "
               "Wikipedia; it can be delayed, incomplete or wrong.")


main()
