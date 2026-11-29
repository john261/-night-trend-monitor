# NIGHT – Daily Technical Trend Monitor

A local, minimal dashboard for Midnight (NIGHT). It reads completed Kraken Spot candles, computes a weighted technical score, and keeps one history point per successful daily run.

## Start

1. Install Python 3.9 or newer.
2. Run `start_dashboard.ps1`.
3. The page opens at `http://127.0.0.1:8765`.

Click **Analyse jetzt** to fetch current Kraken data and recalculate the indicators immediately in the browser. That on-demand result stays visible for the current browser session. The GitHub Actions workflow `.github/workflows/night-monitor.yml` updates the saved daily snapshot/history and deploys the page at 07:15 Europe/Berlin. You can also run `python scripts/update_analysis.py` from this folder.

## Data and model

- Primary candles and last trade: Kraken Spot public market-data API, `NIGHT/USD`.
- Relative strength: `BTC/USD` and an explicitly labeled equal-weight proxy of available Kraken benchmark pairs (`BTC/USD`, `ETH/USD`, `BNB/USD`, and `SOL/USD`).
- Timeframes: 4h, 1d, and 1w. Only closed candles enter the calculations.
- Kraken's OHLC endpoint returns up to 720 recent candles per interval and includes the still-open candle; the updater filters it out. This is enough for up to 720 daily candles and 720 weekly candles, and 120 days of 4h candles.
- The overall score combines trend (30%), momentum (25%), structure (20%), volume (10%), relative strength (10%), and volatility/breakout context (5%). Timeframes are weighted 20% / 50% / 30% (4h / daily / weekly); unavailable components and timeframes are omitted and remaining weights are renormalized.
- The score is a technical summary, not a probability or investment recommendation. `BULLISH` begins at 60, `NEUTRAL` is 41–59, and `BEARISH` is 40 or below.
- The optional detail panel shows the indicator readings, model coverage, score weights, available-history range, and data-source links. Unsupported indicator values are shown as unavailable.

Analysis snapshots are stored in `data/latest.json` and `data/history.json`. The history begins with the first successful run and grows by one daily point; no backfilled scores are fabricated. The local server binds only to `127.0.0.1` so the click-to-analyze endpoint is not exposed to the network.

## Source

Kraken documents [Spot OHLC](https://docs.kraken.com/api-reference/market-data/get-ohlc-data) and [Spot Ticker](https://docs.kraken.com/api-reference/market-data/get-ticker-information). The dashboard uses public endpoints and does not need an API key.

## GitHub Pages

Upload this folder with its subfolders intact. Include `data/latest.json` and `data/history.json` for the current snapshot and saved history. `.gitignore` excludes only logs, temporary files, and Python cache files. In repository Settings → Pages, choose **GitHub Actions** as the source. The workflow then refreshes the data, stores the daily history, and deploys the static page. The on-demand button fetches public Kraken data directly in the browser; it does not need `server.py` or an API key.

