# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users
Public visitors the owner shares a link with (posted or sent around). They land cold, often on a phone, and need to understand within seconds what the tier list is, which stocks sit at the top and bottom, and why. A smaller group (the owner and friends) returns to check tier changes, tune weights, and dig into a single stock.

## Product Purpose
Rank every stock in a major US index (S&P 500, Nasdaq-100, Dow 30, S&P 400) into an S-to-F tier list from two transparent scores, Composite (fundamentals and price behaviour today) and Potential (signals that tend to lead the next 6-12 months), and explain each placement in one line. Success: a visitor can read the board, open any stock, and see exactly which inputs put it there and where every number came from.

## Positioning
A tier list, not a screener or a stock-picking service: every placement is explainable down to the input, its source and its timestamp, the weights are the visitor's to change, and the backtest reports honestly when the tiers do not separate.

## Operating Context
Streamlit app on Streamlit Community Cloud (free). Data refreshes nightly through a free GitHub Actions job that publishes a SQLite file; the app only reads that cache. Views: tier board, table, sector heatmap, stock detail, backtest, methodology and data.

## Capabilities and Constraints
- $0 total cost: free libraries, free API keys, free hosting only. Must stay deployable on Streamlit Community Cloud (Streamlit >= 1.50; CSS/HTML inside Streamlit, plotly and `streamlit.components` allowed).
- Scoring engine (`stockrank/scoring.py`) is tested; changes to how stocks are scored need the owner's approval.
- Behaviours that must keep working: ticker chip click and table-row click open the stock detail; weight sliders re-rank instantly; Refresh shows a progress bar and reruns; filters hide stocks but never change tiers; the disclaimer footer is on every view.
- Write complete, runnable files.

## Brand Commitments
- Name: Stock Tier List.
- No purple anywhere, including the F tier and any gradients (owner's explicit instruction).
- Disclaimer kept verbatim on every view: "For educational and informational purposes only. Not investment advice."
- Voice: direct and honest; says plainly when a signal is weak or untested. Ranks and explains; never gives personal investment advice.
- Owner's complaint about the first version: "looks like default Streamlit". It must not read as a stock Streamlit app.

## Evidence on Hand
- Live cached data for the Dow 30 in `data/stockrank.sqlite` (other indexes need a refresh).
- Dow 30 backtest result (price factors only, 107 months): tiers do not step down S to F. Reported as is.
- No testimonials, users, or performance claims exist; none may be invented.

## Product Principles
1. Every placement is explainable: reason first, inputs and sources one click away.
2. Honesty over flattery: weak or untested signals are labelled as such.
3. The visitor is in control of the weights; the default is equal.
4. Cold visitors get the board at a glance; depth is there for those who dig.
5. Motion and interaction explain change (tiers moving, ranks re-sorting), never decorate.
