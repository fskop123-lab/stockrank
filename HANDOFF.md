# Handoff: Stock Tier List app

Start here if you're a new chat picking this up. Read this file, then `DESIGN.md` and `README.md`.

## The owner's request for the next chat (exact words, typos kept)

> fix the model focus on frontnd apss it looks terrible to me my buddy likes it dont use any purple gradients and use impeccable skill and follow these rules and more

What that means in practice:
- **Main job: redesign the frontend (`app.py`). The owner thinks it looks terrible.** (A friend likes it, but the owner decides.)
- **No purple gradients anywhere.** Note that the F tier is currently purple (`#bf7fbf` in `stockrank/factors.py` → `TIER_COLORS`). Replace it too.
- **Use the `impeccable` skill** (it's in the skill list) for the design direction, critique and polish.
- "fix the model" is ambiguous. Most likely it means the app as a whole, with the focus on the frontend. If the redesign touches scoring, ask the owner first. The scoring engine is tested and works (see below).
- "follow these rules and more": the owner didn't paste any extra rules. Follow the original rules below. Ask if anything is unclear, but keep it to one question.

### Rules from the original brief (still apply)
- $0 total cost: free libraries, free API keys, free hosting only.
- Write complete, runnable files, never snippets.
- Pick one approach; don't offer a menu of options.
- Be direct: if part of an idea is weak, say so.
- Keep the footer disclaimer: "For educational and informational purposes only. Not investment advice."
- It ranks and explains stocks. It never gives personal investment advice.

## What the project is

A Streamlit app that scores every stock in the S&P 500, Nasdaq-100, Dow 30 or S&P 400 on two scores:
- **Composite** (fundamentals): Value, Quality, Growth, Momentum, Low risk.
- **Potential** (6-12 month signals): Analyst upside, Analyst sentiment, Earnings revisions, Growth acceleration, Valuation gap, Trend.

It blends them 50/50 into an S/A/B/C/D/F tier list (top 5% / 15 / 30 / 30 / 15 / bottom 5%) and gives each stock a one-line reason. Data comes from yfinance (primary), Finnhub (free key), FMP (free key, fallback only) and Wikipedia (index members). Everything is cached in SQLite (`data/stockrank.sqlite`). The app only reads that cache.

## Where things are

```
C:\Users\Kareem\Documents\stockrank\
  app.py                   THE FRONTEND (Streamlit, ~600 lines). This is what to redesign.
  .streamlit/config.toml   Theme (dark; primary #4f9dff)
  stockrank/factors.py     Metric list, factor labels, TIER_COLORS (F is purple: change it)
  stockrank/scoring.py     Scoring engine (pure pandas/NumPy, tested). Don't change without asking.
  stockrank/explain.py     One-line reasons and the 3-4 sentence explanation
  stockrank/backtest.py    Monthly tier backtest (price factors only)
  stockrank/refresh.py     Daily data job: python -m stockrank.refresh
  stockrank/sources/       yahoo.py, finnhub.py, fmp.py
  tests/                   59 pytest tests, all passing, no network needed
  DESIGN.md                Design summary and the model's 3 biggest weaknesses
  README.md                Free key signup, run locally, free deploy (Streamlit Cloud + GitHub Actions)
  .github/workflows/refresh.yml   Nightly refresh on free GitHub Actions
  .venv/                   Python 3.11 virtualenv, everything installed
  data/                    SQLite cache (gitignored). Currently has the full Dow 30.
```

## How to run and preview

```powershell
cd C:\Users\Kareem\Documents\stockrank; .\.venv\Scripts\streamlit.exe run app.py
```

Preview pane: `.claude/launch.json` in this folder defines a server called `stockrank` on port 8501, so `preview_start {name: "stockrank"}` works. The cache already has the Dow 30, and the app opens on it. Pick the Dow 30 from the Index dropdown if you see "No data cached".

Tests: `.\.venv\Scripts\python.exe -m pytest -q` (expect 59 passed).

## Current frontend (what the owner dislikes)

Six views, chosen from a sidebar radio (`VIEWS` in `app.py`): Tier board, Table, Sector heatmap, Stock detail, Backtest, Methodology & data.
- **Tier board:** coloured letter boxes S-F, each followed by a row of `st.pills` ticker chips. The chips are coloured with CSS keyed on `.st-key-pills_<TIER>` (see `inject_css()`). Clicking a chip opens Stock detail (`on_pill` callback). "Biggest movers" sits in a right-hand column and stays empty until there are two days of tier history.
- **Table:** `st.dataframe` with progress bars for the percentiles. Selecting a row opens Stock detail (`on_table_select`).
- **Sector heatmap:** plotly `imshow` (RdYlGn) plus a stacked tier-mix bar chart.
- **Stock detail:** header with a tier badge, reason, 5 metrics, explanation paragraph, price vs benchmark chart, factor radar chart, analyst target range chart, and a table of every input with its source and timestamp.
- **Backtest:** "Run backtest" button, verdict box, stats table, growth-of-$1 chart, signal diagnostics, untestable factors, limitations.
- **Sidebar:** index picker, view radio, sector and market-cap filters, 11 weight sliders in two expanders, a reset button, data status, and the Refresh button with a progress bar.

Tier colours today are pastel (S `#ff7f7f`, A `#ffbf7f`, B `#ffdf7f`, C `#bfff7f`, D `#7fbfff`, F `#bf7fbf`).

Things to keep working after the redesign (all verified in the browser before this handoff):
- Chip click and table-row click open the stock detail page.
- Weight sliders re-rank instantly (scoring is cached by the weights tuple).
- The Refresh button shows a progress bar and reruns the page when done.
- Filters hide stocks but never change tiers.
- The disclaimer footer is on every view.

Constraints for the redesign:
- Must stay deployable for free on Streamlit Community Cloud. Pure CSS/HTML inside Streamlit, plotly, and `streamlit.components` are all fine. A separate paid host is not.
- Streamlit ≥ 1.50 (installed: 1.68). pandas 3.1, plotly, yfinance 1.8.

## State of the model (for context; not the current task)

- The scoring engine, data layer and backtest are complete and tested.
- Dow 30 backtest (price factors only, 107 months): tiers do **not** step down from S to F (S +20.8%/yr … F +16.4%). The app reports this honestly and flags the price inputs as noise for that period. The S&P 500 backtest hasn't been run yet: it needs a full refresh (60-90 minutes).
- Not yet tested live: the Finnhub and FMP clients (no keys were set up). FMP field names may need adjusting once a key exists.
- Nothing has been committed yet (`git init` was done, no commits).

## Paste this into the new chat

```
Continue the Stock Tier List project in C:\Users\Kareem\Documents\stockrank. Read HANDOFF.md first, then DESIGN.md.
My request, exact words: "fix the model focus on frontnd apss it looks terrible to me my buddy likes it dont use any purple gradients and use impeccable skill and follow these rules and more"
Use the impeccable skill to redesign app.py, keep every behaviour listed in HANDOFF.md working, no purple anywhere, keep it $0 and deployable on Streamlit Community Cloud, then show me screenshots.
```
