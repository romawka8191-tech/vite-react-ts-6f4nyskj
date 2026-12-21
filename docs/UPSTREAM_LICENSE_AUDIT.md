# Upstream repository import and license audit

Checked against the upstream default branches on 2026-12-21.

## Repositories with an explicit MIT license file

The following repositories permit copying and modification of source code provided the copyright and MIT permission notice are retained:

| Repository | License | Integration constraint |
|---|---|---|
| sparegk/smart-odds | MIT | Python/FastAPI research application; isolate its dependencies and data schema. |
| DanielTomaro13/sportsdata-agents | MIT | Python agent workbench; BYO provider/model credentials; do not activate live execution. |
| jordantete/OddsHarvester | MIT | Python 3.12 + Playwright; software license does not grant permission to scrape a target website. |
| Pacman1984/backtestbuddy | MIT | Python package; can be wrapped as a sequential bankroll/risk engine. |
| R1ch1k/betting-backtester | MIT | Python package; 1X2-oriented and its own README identifies missing live execution/latency features. |
| Kevinbeltran123/sports-forecasting-platform | MIT | Python/ML stack with heavy dependencies; league-specific football models only. |
| minmaxerdev/nba-nfl-mlb-nhl-odds-api | MIT for documentation and example code | The Actor and third-party data have separate terms; do not assume MIT covers source data or Apify execution. |
| aykan2004/quantbet | MIT | Python ML pipeline; retain its negative historical result and limitations in reports. |

## Repositories not copied

| Repository | Finding | Action |
|---|---|---|
| kshreyan/nfl-predict | No LICENSE file found at the standard repository paths during this audit. | Do not copy source code unless the owner grants a license. Use only independently implemented general methods. |
| thewongdirection/soccer-betting-strategy | No LICENSE file found at the standard repository paths during this audit. | Do not copy source code unless the owner grants a license. Its README references data sources with their own terms. |

## Runtime compatibility

QBA production is a Node.js/Vercel serverless application. The upstream projects above are Python repositories with different Python versions, dependency sets, storage models and execution assumptions. Placing their files in the Node app would not make their engines callable. They require isolated Python packages/runners, a normalized input/output contract, pinned dependencies, and test fixtures before the Strategy Lab can execute them.

## Restricted scraping

OddsHarvester's MIT license covers the software, not the right to scrape OddsPortal. The OddsPortal target's terms must be respected. The scraper must remain disabled until written permission or an authorized feed is available. The same source-rights check applies to all third-party odds/results data.

## Strategy Lab acceptance gates

Every imported engine must:
1. Run in an isolated adapter; no live order execution.
2. Consume immutable, timestamped snapshots and verified settlements only.
3. Enforce chronological walk-forward splits and fixture-time leakage tests.
4. Report commission, slippage, bankroll curve, ROI/yield, drawdown, calibration and CLV only where verified closing odds exist.
5. Produce reproducible output with source commit, license, dependency lock and input-data hash.
6. Remain marked research-only until the QBA minimum out-of-sample sample gate is met.

This audit records the import decision and the source-vendoring policy. The Python Runner workflow packages the seven full MIT source trees plus the licensed documentation/examples snapshot on a separate upstream-sources branch, retaining license files and excluding third-party data, model binaries, caches and Git metadata. The unlicensed repositories remain excluded. Vendoring does not mean all eight sources are executable engines or that any strategy is profitable; only explicit native_library_executed_on_qba_fixtures results count as an executed adapter.
