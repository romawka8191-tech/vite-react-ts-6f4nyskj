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
- Fixed stake: 1 unit, except QuantBet profiles which use their native fractional-Kelly sizing and hard caps.
- Commission: 2% of positive net winnings / per-market commission as applied by each adapter.
- Slippage: 50 bps against the quoted price.
- At most one selection per event.
- No parlay correlation assumptions.
- No order placement.

## Eight pinned upstream sources

The source manifest pins exact commits. The runner clones sources in an isolated CI workspace. Seven repositories have a full MIT source license and are packaged as full source snapshots with their license files. The multi-sport odds repository is limited to licensed documentation/examples because its actor and underlying data have separate terms. Two unlicensed candidate repositories remain excluded.

- smart-odds / OddsQuant: native EV and probability-edge functions plus source policy thresholds are executed. The full signal classifier is not used because the joined fixture data lacks its per-team sample, calibration and live freshness inputs.
- sportsdata-agents: agent/provider orchestration, not a standalone betting strategy. Offline unit/contract tests pass; no provider credentials or LLM key.
- OddsHarvester: odds ingestion, not a standalone betting strategy. Its offline test suite passes; no unauthorized website scraping.
- BacktestBuddy: native Python backtest API and fixed-stake replay adapter; upstream tests are run.
- betting-backtester: native event-driven 1X2 backtester with a QBA adapter strategy; upstream tests are run. Minimal synthetic score tuples encode only verified 1X2 outcomes and are not real match scores.
- sports-forecasting-platform: source compile only. Full ML dependencies, model data and native forecast pipeline are not yet provisioned.
- nba-nfl-mlb-nhl-odds-api: licensed documentation/examples only; actor code and underlying data are not copied or executed.
- QuantBet: native SAFE/VALUE selection and fractional-Kelly functions are replayed. The pure strategy unit tests are run without installing torch; its neural model and feature pipeline are not run because the matched data lacks the required team/player feature matrix. Its published negative paper-trading finding remains visible.

Latest completed upstream test cycle (2026-12-21): smart-odds 354 passed; sportsdata-agents 796 passed, 2 skipped and 455 deselected; OddsHarvester 2,177 passed and 209 deselected; BacktestBuddy 535 passed; betting-backtester 764 passed. QuantBet pure strategy tests: 15 passed without torch. Total across these source suites: 4,641 passed, 2 skipped, 455 deselected. The full forecasting feature/ensemble training stack remains uninstalled; a smaller native calibration/walk-forward adapter is under validation.\n\nThese are eight upstream projects, not eight proven profitable strategies. Backtest libraries receive QBA's external pre-kickoff probabilities as input; they do not thereby become independent forecasting models. A source may be source_checkout_compiled, upstream_tests_passed, native_library_executed_on_qba_fixtures, source_only_no_dependencies, or docs_only_source_pinned; these are distinct states.

## Source snapshots

After a successful runner cycle, the workflow packages pinned source trees and publishes them on the separate Git branch upstream-sources under vendor/upstream/. The package excludes Git metadata, virtual environments, caches, third-party data files and model binaries. The multi-sport repository is copied only as documentation/examples. This branch is separate from main so the large source snapshots do not enter the Vercel production build.

## Output and UI

The workflow writes one JSON report to the isolated runner-results branch. Vercel reads that report for the Strategy Lab dashboard. The report includes source commits, source probe results, same-fixture sample sizes, chronological metrics, costs, and confidence intervals.

The runner-results and upstream-sources branches are not used as deployment sources and do not trigger a production deployment.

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
