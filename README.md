# Astronomer Study Dashboard (Public Edition)

An interactive, open-source empirical dashboard and reconstruction pipeline auditing [@astronomer_zero](https://x.com/astronomer_zero)'s public X/Twitter trade posts from **May 2021 through December 16, 2026** (12,832 archived posts, 2,548 originals across 904 chains, 356 extracted records, 268 deduplicated unique campaigns, 212 candle-scored).

**Live Interactive Dashboard:** https://0xroshii.github.io/astronomer-dashboard/  
**Companion Written Study:** [0xroshii/astronomer-study](https://github.com/0xroshii/astronomer-study)

## What's Included

- **Interactive Static Dashboard (`docs/` + `serve.py`)** powered by **[TradingView Lightweight Charts™](https://www.tradingview.com/) (Apache 2.0)** — zero proprietary charting libraries, zero external font/tracker requests, zero backend database, and zero API keys required to view.
  - **Overview & Chart:** OKX BTC 4H (2024–2026), BTC 1D (2021–2026), and ETH 1D (2021–2026) candlesticks with clickable trade markers snapped to the containing candle. Selecting any scored call plots its **Stated Entry**, **Zero-Lookahead Prior-Close Post Price**, **Stop Loss**, and **Targets** directly on the candles.
  - **Follower vs. Stated Entry Toggle:** Live-switches headline matched-pair KPIs (`n=37` unique stop-bearing campaigns), Trade Explorer, chart levels, and Setup Scorecard between zero-lookahead prior-close follower execution and stated levels.
  - **Trade Explorer:** Filterable, searchable derived call ledger (with direct X links for every record) separating unique campaigns from campaign recaps.
  - **Out-of-Sample Tests:** Leak-free mechanical liquidity-sweep holdout backtest (`792` BTC configs, dynamic unconsumed & historical level alignment) and strict pre-arrival (`k ≥ 1h`) Hyperliquid liquidation/stop heatmap test (`25` unique executed BTC entries).
- **Reconstruction Pipeline (`pipeline/`):**
  - `x_backfill.py` — Archives public posts via TwitterAPI.io (`TWITTERAPI_KEY` env var).
  - `x_chains.py` — Groups originals into chronological self-quote chains.
  - `x_extract.py` (+ `extract_prompt.md`, `extract_schema.json`) — Structured trade extraction via headless Claude.
  - `x_charts.py` — Vision pass recovering visibly drawn levels from opening chart images.
  - `x_candles.py` / `x_candles_hl.py` — Public OKX 15m BTC/ETH and Hyperliquid 4h/1h alt candle fetchers.
  - `x_score.py` — Zero-lookahead candle scorer with enforced breakeven thirds-ladder, pre-resolution MFE/MAE, strict completed-candle exit verification, and lag-independent campaign deduplication.
  - `sweep_bt.py` — Mechanical liquidity-sweep detector, holdout test, and live unconsumed level alignment check.
  - `export_dashboard_data.py` — Exports sanitized public derived JSON and OHLC bars into `docs/data/` (no raw tweet archive, no credentials).

*Note: Raw archived tweet bodies, chart screenshots, and the third-party Hyperliquid heatmap fetcher are not published in this repository. Running `pipeline/` from a fresh checkout requires your own TwitterAPI.io key and Claude CLI.*

## Quick Start (Local Preview)

Python 3.9+ standard library only (no `pip install` or `npm install` needed):

```bash
python3 serve.py
```

Then open the printed URL (default `http://127.0.0.1:8799/`, auto-increments if busy).

## Licensing & Attribution

- Code in this repository is licensed under the [MIT License](./LICENSE).
- Embedded charting library (`docs/vendor/lightweight-charts.standalone.production.js`) is **[TradingView Lightweight Charts™ v4.2.3](https://www.tradingview.com/)** — Copyright © 2024 TradingView, Inc., licensed under the [Apache License 2.0](./docs/vendor/LIGHTWEIGHT-CHARTS-LICENSE) (see [NOTICE](./docs/vendor/LIGHTWEIGHT-CHARTS-NOTICE)).
- *Empirical research from public social-media statements. Not an exchange-verified track record, not financial advice, and no live trade execution.*
