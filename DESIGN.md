# Design summary

**What it is.** A $0 Streamlit app that ranks every stock in the S&P 500, Nasdaq-100, Dow 30
or S&P 400 on two scores, Composite (fundamentals and price behaviour today) and Potential
(signals that tend to lead the next 6 to 12 months). It blends the two into an S to F tier list,
explains each placement in one line, and backtests the parts that can be backtested honestly.
It ranks and explains. It does not give personal investment advice.

**Data flow.**

```
Wikipedia ──► constituents ┐
yfinance  ──► prices, info, EPS trend, annual statements ┐
Finnhub   ──► recommendation mix, EPS surprises, quarterly series ├──► SQLite cache ──► scoring (in app) ──► tiers, reasons, charts
FMP       ──► fallback fundamentals (≤240 calls/day)       ┘            │
                                                                       └──► daily snapshots (estimates, tiers)
```

* One refresh job (`python -m stockrank.refresh`) writes everything to `data/stockrank.sqlite`.
  The app only reads that file. Every stored value carries its source and a UTC timestamp.
* Each data group has its own refresh age: prices, quote/targets and EPS trend daily after the
  close; annual statements, Finnhub series, recommendations and surprises weekly.
  That keeps a daily run to roughly 2 Yahoo requests per stock.
* Prices update incrementally. If the last month of a re-download disagrees with the stored
  adjusted prices (a dividend or split re-based history), that ticker is re-downloaded in full.
* Scoring happens in the app, on the fly, so weight sliders respond instantly. Raw metrics are
  winsorized at the 1st/99th percentile, turned into sector-neutral z-scores (a sector with fewer
  than 8 scored stocks falls back to the whole index), clipped at ±3, averaged into factors,
  then weighted into Composite and Potential.
* Tier = rank of (Composite percentile + Potential percentile) / 2. S top 5%, A next 15%,
  B 30%, C 30%, D 15%, F bottom 5%. A stock needs data for at least half of the 26 inputs to
  get a tier; the rest show as NR (not rated).
* Free hosting: Streamlit Community Cloud serves the app. Its disk is wiped on restart and the app
  sleeps when idle, so it cannot run a nightly job. A free GitHub Actions cron does the nightly
  refresh and publishes the database as a GitHub Release asset; the app downloads it on start.

## Where the spec changed, and why

| Spec item | Problem with free data | What the app does instead |
|---|---|---|
| 90-day upgrades/downgrades from Finnhub | Finnhub's upgrade/downgrade feed is a paid endpoint. The free `/stock/recommendation` gives monthly counts of strong buy … strong sell. | Trend = change in net bullish share (buys minus sells, over all ratings) between the latest month and 3 months earlier. |
| Growth acceleration (latest quarter vs. prior 4) | Needs 9 quarters of revenue. yfinance returns about 5. | Finnhub's free quarterly `salesPerShare` series (per share, so buybacks nudge it slightly). Fallback: quarterly YoY minus TTM YoY. |
| Earnings stability | yfinance has 4 annual points, too few to measure stability. | 12 quarters of EPS from Finnhub: std of year-over-year EPS changes ÷ average absolute EPS. |
| Revisions need you to build history first | Yahoo's EPS trend already carries the estimate from 7, 30, 60 and 90 days ago. | Revisions work on day one. Daily estimate snapshots are still saved and used when Yahoo's trend is missing. |
| Forward P/E, EV/EBITDA as value metrics | Ratios flip meaning when earnings are negative (a P/E of −5 is not "cheap"). | Scored as yields: E/P, EBITDA/EV, FCF/market cap. Displayed as the familiar ratios. |
| Beta from Yahoo | Yahoo's beta is 5-year monthly and can't be reproduced in a backtest. | Beta, volatility and drawdown are computed from the cached daily prices against the index's benchmark ETF. |
| Refresh daily on Streamlit Cloud | No scheduler, ephemeral disk, Yahoo often throttles shared cloud IPs. | GitHub Actions nightly job + release asset. The in-app button still works locally. |

## The 3 biggest weaknesses

1. **Most of the model can't be backtested with free data, so you can't prove it works.**
   Free fundamentals and analyst data are not point-in-time: yfinance gives today's statements
   (with restatements) and today's targets, with no record of what was known on a past date.
   The backtest can only test the price-based factors (momentum, risk, trend). Value, quality,
   growth, analyst upside, sentiment, revisions and acceleration ship untested. On top of that,
   the backtest uses today's index members in the past (survivorship bias), which flatters
   every tier and especially the losers that were later removed. Treat the tiers as an organised
   screen, not a forecast.
2. **The two scores overlap more than the 50/50 blend suggests.** Momentum appears in Composite
   (12-1 return, distance from the 200-day) and again in Potential (trend, relative strength).
   Cheapness appears in Composite Value and again in Potential's valuation gap; the quality
   gate is the only new information there. The real weight on momentum and valuation is closer
   to 25-30% each than to the 1/11 the sliders imply. The backtest prints the correlation so
   you can see it, and the sliders let you turn the duplicates down.
3. **Analyst inputs are biased and partly contrarian.** Mean targets sit about 10-15% above price
   on average, are stale for thinly covered names, and upside rises mechanically when a stock
   falls, which works against the momentum factors. The model discounts thin coverage (fewer
   than 5 analysts) but can't remove the optimism. Separately, everything rests on Yahoo's
   unofficial endpoints: fields can vanish or change meaning without notice, and Yahoo rate-limits
   aggressively. The fallbacks and the data coverage % soften this but don't fix it.

Smaller issues worth knowing: sector-neutral z-scores mean little in the Dow 30 (most sectors
have 1 to 4 members, so it mostly falls back to whole-index z-scores); banks have no gross margin
or meaningful EV/EBITDA, so their coverage is lower; Yahoo's free-cash-flow is "levered FCF" and
can differ from a cash-flow-statement calculation; and the backtest ignores trading costs.
