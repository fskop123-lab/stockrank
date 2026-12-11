# Stock Tier List

Scores every stock in the S&P 500, Nasdaq-100, Dow 30 or S&P 400 on fundamentals (**Composite**)
and 6-12 month signals (**Potential**), sorts them into an S to F tier list with a one-line reason
each, and backtests the parts that can be backtested honestly. Total cost: $0.

> For educational and informational purposes only. Not investment advice.

Read [DESIGN.md](DESIGN.md) first: it explains the model, where it departs from the original
spec because of free-data limits, and its three biggest weaknesses.

## How it's built

```
Python engine (pandas, NumPy)          TypeScript site (React, Vite)
  refresh  ── nightly on GitHub Actions    weights → Composite / Potential → percentiles → tiers,
  scoring  ── z-scores, factor scores  ──►  re-ranked live in the browser as you drag a slider
  export   ── static JSON                   served free on GitHub Pages
```

The Python side does the heavy, tested work: data collection, winsorized sector-neutral z-scores,
factor scores, the backtest. `python -m stockrank.export` writes them as JSON. The site
(`web/`) does only the last, weight-dependent step, so the weight sliders re-rank instantly with
no server. A cross-language parity test (`web/src/lib/parity.test.ts`) checks that the browser
ranks every stock exactly as `stockrank/scoring.py` does, under three different weight sets.

Run the site locally:

```powershell
.\.venv\Scripts\python.exe -m stockrank.export     # writes web/public/data from data/stockrank.sqlite
cd web; npm install; npm run dev                  # http://localhost:5173
npm test                                          # parity tests
```

Deploy: push to GitHub, then Settings > Pages > Source: **GitHub Actions**. The workflow in
`.github/workflows/refresh.yml` refreshes the data every weekday, runs both test suites, builds
the site and publishes it. The Streamlit app (`app.py`) still works as a local research console
with an in-app refresh button.

## What's in here

```
web/                       TypeScript site: board, table, sectors, stock pages, backtest, method
  src/lib/scoring.ts       the weight-dependent ranking step, ported from scoring.py
  src/lib/parity.test.ts   proves the port matches Python exactly
app.py                     Streamlit research console (local)
stockrank/
  export.py                writes the JSON the site reads (factor scores, details, prices, backtest)
  config.py                indexes, refresh schedule, rate limits, secret loading
  db.py                    SQLite cache (every value stored with source + timestamp)
  ratelimit.py             throttle, exponential backoff on 429s, persistent FMP daily budget
  universe.py              index members from Wikipedia
  sources/yahoo.py         yfinance: prices (batched), quote, EPS trend, statements
  sources/finnhub.py       Finnhub: recommendation mix, EPS surprises, quarterly series
  sources/fmp.py           Financial Modeling Prep: fallback fundamentals
  prices.py                incremental price cache with dividend/split re-basing
  metrics.py               pure metric math, shared by live scoring and the backtest
  factors.py               every input: factor, direction, formula
  scoring.py               winsorize → sector-neutral z → factors → scores → tiers
  explain.py               one-line reasons and the detail-page paragraph
  dataset.py               loads the cache into frames for one index
  refresh.py               the daily job (CLI)
  backtest.py              monthly tier backtest (CLI)
tests/                     pytest suite (no network needed)
.github/workflows/refresh.yml   free nightly refresh, tests, build and GitHub Pages deploy
```

## 1. Get the two free API keys (5 minutes)

Both are optional. Without them the app still runs on Yahoo data alone, with lower data coverage
(earnings variability and growth acceleration need Finnhub).

**Finnhub** (60 calls/minute, free forever)
1. Go to <https://finnhub.io/register> and sign up with an email address.
2. Confirm the email. Your key is shown on the dashboard at <https://finnhub.io/dashboard>.

**Financial Modeling Prep** (250 calls/day, free "Basic" plan)
1. Go to <https://site.financialmodelingprep.com/register> and create an account. No card needed.
2. Confirm the email, then open <https://site.financialmodelingprep.com/developer/docs/dashboard>
   to copy your API key.

The app uses FMP only as a fallback and never goes past 240 calls in a UTC day (tracked in the
database, so restarts don't reset it). Finnhub is throttled to 55 calls a minute.

## 2. Run it locally (Windows PowerShell; macOS/Linux commands are the same apart from activation)

Requires Python 3.11 or newer.

```powershell
cd C:\path\to\stockrank
```
```powershell
python -m venv .venv
```
```powershell
.\.venv\Scripts\Activate.ps1
```
```powershell
pip install -r requirements-dev.txt
```
```powershell
Copy-Item .env.example .env
```

Open `.env` and paste your keys after `FINNHUB_API_KEY=` and `FMP_API_KEY=`. `.env` is in
`.gitignore`, so it never gets committed.

Fill the cache. Start with the Dow 30 (about 3-5 minutes), then the rest:

```powershell
python -m stockrank.refresh -u dow30
```
```powershell
python -m stockrank.refresh
```

The full first run (all four indexes, ~900 stocks, 10 years of prices) takes roughly 60-90 minutes
because of free-tier rate limits. After that, a daily run only fetches what changed and takes
15-30 minutes. Start the app:

```powershell
streamlit run app.py
```

You can also click **Refresh data** in the sidebar, which runs the same job with a progress bar.

Other commands:

```powershell
python -m pytest
```
```powershell
python -m stockrank.backtest -u sp500
```

### Refreshing every day on your own machine

Run `python -m stockrank.refresh` once a day after 4:30 pm New York time, for example from
Windows Task Scheduler. Each data group knows how old it is, so running it twice is harmless:
the second run skips what's already fresh.

## 3. Deploy for free on Streamlit Community Cloud

Streamlit Cloud can't run a nightly job (the app sleeps when idle and its disk is wiped on restart),
and Yahoo often throttles shared cloud servers. So the work is split:

* **GitHub Actions** (free) refreshes the database every weekday evening and publishes it as a
  release file, `stockrank.sqlite.gz`.
* **Streamlit Cloud** (free) runs the app, which downloads that file on start-up.

Steps:

1. **Create a GitHub repository and push this folder.** Make it **public**: the app downloads the
   nightly file without credentials, and nothing secret is in the code (keys live in secrets).
   ```powershell
   git add .
   ```
   ```powershell
   git commit -m "Stock tier list"
   ```
   ```powershell
   git remote add origin https://github.com/YOUR_USER/stockrank.git
   ```
   ```powershell
   git push -u origin main
   ```
2. **Add the keys to GitHub.** Repository → Settings → Secrets and variables → Actions →
   New repository secret. Add `FINNHUB_API_KEY` and `FMP_API_KEY`.
3. **Run the first refresh.** Repository → Actions → *nightly-refresh* → Run workflow. The first
   run builds everything (60-90 minutes). When it finishes, Releases shows **data-latest** with
   `stockrank.sqlite.gz`. Its URL is
   `https://github.com/YOUR_USER/stockrank/releases/download/data-latest/stockrank.sqlite.gz`.
4. **Create the app.** Sign in at <https://share.streamlit.io> with GitHub → Create app → pick the
   repository, branch `main`, main file `app.py`. Under Advanced settings choose Python 3.11 and
   paste these secrets (TOML format, see `.streamlit/secrets.toml.example`):
   ```toml
   FMP_API_KEY = "your_fmp_key"
   FINNHUB_API_KEY = "your_finnhub_key"
   DATA_URL = "https://github.com/YOUR_USER/stockrank/releases/download/data-latest/stockrank.sqlite.gz"
   ```
5. **Deploy.** The app downloads the nightly file at most once every 12 hours per server start.

Things to know:
* GitHub turns off scheduled workflows in a repository with no commits for 60 days. It emails you
  first; click the link (or push any commit) to keep the nightly job running.
* GitHub Actions is free and unlimited for public repositories. A private repository gets 2,000
  free minutes a month, which a daily 20-30 minute job fits, but then the app needs a token to
  download the release file. The public-repo route avoids that.
* If Yahoo blocks GitHub's servers on a given night, the job logs the errors, keeps yesterday's
  values (each shows its own timestamp in the app), and tries again the next evening. You can also
  run the refresh on your PC and upload the file yourself:
  ```powershell
  python -m stockrank.refresh --vacuum
  ```
  then gzip `data/stockrank.sqlite` and attach it to the `data-latest` release as `stockrank.sqlite.gz`.

## How the scores work (short version)

* **Composite** = Value, Quality, Growth, Momentum, Low risk. **Potential** = Analyst upside,
  Analyst sentiment, Earnings revisions, Growth acceleration, Valuation gap, Trend.
* Each input is winsorized (1st/99th percentile), z-scored against its own sector, and clipped at ±3.
  Factors average their inputs; scores are weighted averages of factors (equal by default,
  adjustable in the sidebar).
* Tier = rank of the average of the Composite and Potential percentiles: S 5%, A 15%, B 30%,
  C 30%, D 15%, F 5%. Stocks with under 50% of the 26 inputs are not rated.
* Every formula is listed on the app's *Methodology & data* page and in `stockrank/factors.py`.
* The detail page shows every input with its source (yfinance, Finnhub, FMP, computed) and timestamp.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `Too Many Requests` / long pauses | Yahoo is throttling. The job backs off and, after repeated 429s, pauses 5 minutes, then stops Yahoo calls for that run. Try again later; finished work is kept. |
| A stock shows NR | Under 50% of inputs available (recent IPO, foreign listing, or a bank with no gross margin and no EBITDA). |
| Dow or Nasdaq-100 list fails | Wikipedia moved the table. Add the new page to `wiki_urls` in `stockrank/config.py`; the last good list stays cached meanwhile. |
| "another refresh is running" | A crashed run left `data/.refresh.lock`. Delete it if no refresh is running. |
| Finnhub 403 | Wrong key, or an endpoint that isn't on the free plan. The app uses only free endpoints. |
