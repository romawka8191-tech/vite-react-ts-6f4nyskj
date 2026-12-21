# QBA open-source research integrations

This is an implementation map, not a bundle of third-party repositories. QBA does not copy entire projects or run their code as dependencies; it adapts documented methods in its own tested modules and preserves each upstream license.

| Upstream project | Reusable idea | QBA treatment |
|---|---|---|
| [OddsQuant / smart-odds](https://github.com/sparegk/smart-odds) | De-vig market consensus, point-in-time snapshots, leakage-safe chronology, independent model vs market separation, explainable gates | Existing de-vig and chronological model pipeline retained; market probabilities are never called independent forecasts. |
| [sportsdata-agents](https://github.com/DanielTomaro13/sportsdata-agents) | Specialist-agent separation, provider abstraction, paper-first policy and explicit risk controls | QBA keeps Scout, Analyst, Lab, Shield, Journal, ResultCollector and Coordinator as separate rule-based agents. No claim of 32 LLM agents; BYO model keys/provider access are not silently assumed. |
| [OddsHarvester](https://github.com/jordantete/OddsHarvester) | Multi-sport ingestion, normalized historical quote records, exportable source data | Provider adapter pattern only. No unattended OddsPortal scraping; source terms and rate limits must be checked before adding a scraper. |
| [BacktestBuddy](https://github.com/Pacman1984/backtestbuddy) | Sequential bankroll, drawdown, calibration, stake sizing, odds stress tests and closing-price comparison | Added sequential risk diagnostics, ECE/MCE reliability bins, 1–3% adverse-odds stress tests and explicit CLV availability checks. |
| [betting-backtester](https://github.com/R1ch1k/betting-backtester) | Chronological walk-forward, commission, bootstrap uncertainty, market-level settlement | Existing 70/30 chronological holdout and commission model retained; QBA continues to require at least 30 OOS matches per strategy. |
| [sports-forecasting-platform](https://github.com/Kevinbeltran123/sports-forecasting-platform) | Time-ordered ML evaluation and probability calibration | Calibration diagnostics are separated from ROI and from market-relative value. |
| [nfl-predict](https://github.com/kshreyan/nfl-predict) | Leakage guards, closing-line tracking and calibration diagnostics | General evaluation principles adopted; NFL-only model/data are not imported into other sports. |
| [nba-nfl-mlb-nhl-odds-api](https://github.com/minmaxerdev/nba-nfl-mlb-nhl-odds-api) | Historical odds/closing-price coverage for US sports | Recorded as a future data-source candidate; no dataset is treated as integrated until provenance, license, timestamps and settlement can be validated. |
| [soccer-betting-strategy](https://github.com/thewongdirection/soccer-betting-strategy) | Historical football odds/results normalization | Candidate adapter only; data licensing and compatible pre-match snapshots must be checked before ingestion. |
| [quantbet](https://github.com/aykan2004/quantbet) | Negative-result reporting, leakage controls and calibration failure transparency | QBA reports negative and inconclusive results without tuning away losses or claiming profitability. |


## ScraperHub data ingestion

The scheduled agent loop now runs a separate ScraperHub ingestion step (no additional The Odds API quota is consumed):

- SharpAPI World Cup 2026 CSV, CC BY 4.0: imported into the isolated historical pilot store; source row counts, eligible rows, event count, check time and SHA-256 digest are recorded.
- TipsAudit public track-record CSV, CC BY 4.0: imported and checked as an external benchmark only; it is never merged into QBA's own prediction history or used to approve a strategy.
- Both public datasets are cached in private Vercel Blob storage and refreshed at most once per 24 hours. Errors are reported per source so one source failure does not hide the other.
- Source provenance, license, attribution, import status and data hashes are exposed in the agent telemetry.

### Deliberately disabled scraper

OddsHarvester is not run against OddsPortal. OddsPortal's published terms prohibit automated requests and scraping/aggregation of its content without express consent. The repository's MIT license does not override the target website's terms. The adapter idea is retained, but a live OddsPortal connector requires written permission or an authorized feed. The Odds API remains the live odds provider currently connected.

## Newly implemented research toolkit

- Sequential bankroll simulation with commission, slippage, per-bet stake cap and daily-loss pause.
- Sharpe-like and Sortino-like descriptive ratios (not annualized).
- Maximum drawdown and longest losing streak.
- Fixed-bin calibration ECE/MCE.
- Adverse-odds stress tests at 0%, 1%, 2%, and 3%.
- CLV summary returns unavailable unless verified closing odds are actually present.

## Deliberately not imported

- No third-party betting execution or bookmaker login.
- No scraping that conflicts with provider terms.
- No unlicensed data or opaque historical results.
- No external benchmark rows counted as QBA model forecasts.
- No automatic approval: Shield stays closed until each QBA strategy has >=30 genuinely out-of-sample settled matches and passes independent risk/model review.

## Attribution and licensing

The repositories above retain their own licenses and attribution requirements. QBA uses high-level documented methods and original implementations; it does not redistribute their source code. Verify upstream license and version before future code-level reuse.
