import type { AppCtx } from "../App";
import { PageHeader, Panel } from "../components/ui";
import { ageText, TIER_SHARE } from "../lib/format";

export function MethodView({ ctx }: { ctx: AppCtx }) {
  const { meta } = ctx;
  return (
    <div className="method">
      <PageHeader title="How it works" sub="Two scores, one blend, six tiers. Every number on this site can be traced to an input, its source and its timestamp." />

      <div className="steps">
        <Panel title="1. Inputs become scores">
          <p>
            Each of the 26 inputs is clipped at the 1st and 99th percentile, turned into a z-score against its own GICS sector
            (sectors with fewer than 8 stocks are compared with the whole index), clipped at ±3, and flipped where lower is better.
          </p>
        </Panel>
        <Panel title="2. Scores become factors">
          <p>
            A factor is the average of its available inputs. Composite averages five factors (fundamentals today); Potential averages
            six (signals that tend to lead the next 6 to 12 months). Your weights decide the mix, renormalised over the factors a stock has.
          </p>
        </Panel>
        <Panel title="3. Factors become a tier">
          <p>
            Tier = rank of the average of the Composite and Potential percentiles. Stocks with under {Math.round(meta.minCoverage * 100)}% of
            the inputs are not rated.
          </p>
          <div className="tier-scale">
            {meta.tiers.map((t) => (
              <span key={t} style={{ "--c": `var(--tier-${t})` } as React.CSSProperties}>
                <b>{t}</b>{TIER_SHARE[t]}
              </span>
            ))}
          </div>
        </Panel>
      </div>

      <Panel title="Every input">
        <div className="table-scroll">
          <table className="data compact">
            <thead>
              <tr><th>Score</th><th>Factor</th><th>Input</th><th>Better when</th><th>Formula</th></tr>
            </thead>
            <tbody>
              {meta.metrics.map((m) => (
                <tr key={m.key}>
                  <td>{m.score === "composite" ? "Composite" : "Potential"}</td>
                  <td>{meta.factorLabels[m.factor]}</td>
                  <td>{m.label}</td>
                  <td>{m.direction > 0 ? "higher" : "lower"}</td>
                  <td className="muted">{m.formula}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>

      <div className="grid-2">
        <Panel title="Sources">
          <ul className="bullets">
            <li><b>Yahoo Finance</b> via yfinance (primary): prices, quote, targets, ratings, EPS trend, statements.</li>
            <li><b>Finnhub</b> free tier: recommendation mix, EPS surprises, quarterly EPS and sales series.</li>
            <li><b>Financial Modeling Prep</b> free tier: fallback fundamentals, capped at 240 calls a day.</li>
            <li><b>Wikipedia</b>: index members and sectors.</li>
          </ul>
          <p className="muted small">Every value is stored with its source and a UTC timestamp; values older than 45 days count as missing.</p>
        </Panel>
        <Panel title="How the site is built">
          <ul className="bullets">
            <li>A Python engine (pandas, NumPy) refreshes the data every weekday after the close on free GitHub Actions and computes each stock's factor scores.</li>
            <li>It exports static JSON. This TypeScript app does the weighting and ranking in your browser, so the sliders re-rank instantly with no server.</li>
            <li>A parity test checks that the browser ranks every stock exactly as the Python engine does.</li>
          </ul>
          <dl className="deflist">
            {meta.universes.map((u) => (
              <div key={u.key}><dt>{u.label}</dt><dd>{u.available ? `${u.count} stocks · updated ${ageText(u.updated)}` : "not exported yet"}</dd></div>
            ))}
          </dl>
        </Panel>
      </div>
    </div>
  );
}
