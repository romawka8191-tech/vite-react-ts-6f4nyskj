# QBA Python Runner

## Purpose

The Python Runner is a separate, isolated GitHub Actions workload. It does not execute Python inside the Node.js/Vercel API process. The scheduled job downloads pinned upstream repositories into a temporary runner workspace, checks source integrity and Python syntax, runs selected upstream package tests, and performs a paper-only replay against the same pre-kickoff football fixtures.

Schedule: every six hours (17 */6 * * *) plus manual dispatch and changes to runner/**.

## Data and replay

Inputs:
- FootInsights settled 1X2 predictions. Only rows with valid three-way probabilities, a settled result, and published_at earlier than kickoff are eligible.
- TipsAudit settled 1X2 records. Only rows with valid market probabilities, all three best-soft prices, and a settled result are eligible.
- Fixture matching requires normalized home and away names in the same orientation and kickoff within six hours. Conflicting settled outcomes are excluded.
- Train/test is chronological 70/30; the test set is never used to choose the edge threshold.

Cost model for the QBA replay:
- Fixed stake: 1 unit.
- Commission: 2% of positive net winnings.
- Slippage: 50 bps against the quoted price.
- At most one selection per event.
- No parlay correlation assumptions.
- No order placement.

## Upstream repositories

The source manifest pins exact commits. The runner clones sources in an isolated CI workspace; it does not silently copy unlicensed source into the QBA application.

- smart-odds: market normalization/value research.
- sportsdata-agents: agent and provider orchestration; provider/model credentials are not supplied.
- OddsHarvester: ingestion only; restricted scraping targets remain disabled.
- BacktestBuddy: native Python package; adapter uses a fixed-stake probability pick and applies QBA costs.
- betting-backtester: native event-driven 1X2 backtester; adapter applies a 50 bps haircut and 2% market commission.
- sports-forecasting-platform: forecasting/calibration source; full ML dependency stack and data seeding are not installed in the first runner pass.
- nba-nfl-mlb-nhl-odds-api: documentation/examples only; Apify Actor and underlying data are separately licensed.
- QuantBet: source probe only in the first runner pass; preserve its documented negative paper result.

The runner does not claim that syntax compilation means a strategy is profitable or that a repository is fully integrated. A source may be source_checkout_compiled, upstream_tests_passed, or native_library_executed_on_qba_fixtures; these are distinct states.

## Output and UI

The workflow writes one JSON report to the isolated runner-results branch. Vercel reads that report for the Strategy Lab dashboard. The report includes source commits, source probe results, same-fixture sample sizes, chronological metrics, costs, and confidence intervals.

The branch is not used as a deployment source and does not trigger a production deployment.

## Profitability promotion gate

The QBA internal research gate requires all of the following before an engine can be considered for extended paper validation:
- At least 500 out-of-sample test bets.
- Positive train ROI and positive test ROI after the configured costs.
- The lower bound of the 95% bootstrap interval for test ROI must be above zero.
- Test maximum drawdown must not exceed 25 units on the 100-unit reference bank.
- At least two independent historical datasets must support the result.

This is an internal QBA risk-control policy, not a rule from School Stavok. Passing it would still not automatically unlock Shield or permit real-money execution.
 
## Safety gates

- Paper/research mode only.
- executionEnabled=false.
- realMoneyExecution=false.
- No bookmaker credentials or exchange keys are passed into upstream code.
- No source repository is allowed to write the report; the publish job runs separately after the source-inspection job and validates the output contract.
- Shield remains blocked until QBA has sufficient independent out-of-sample evidence.
