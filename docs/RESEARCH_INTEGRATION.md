# QBA Research Integration — 2026-12-21

This document records research patterns reviewed from public GitHub repositories and how QBA adopts them. It is not a claim that those projects were fully ported or that their reported results apply to QBA.

## Adopted patterns

- **OddsQuant / smart-odds (MIT):** separate raw implied probability, vig-free market probability, best available price, source freshness, explicit VALUE/WATCH/PASS semantics, and reject stale/incomplete markets. QBA adopts proportional and power-method de-vigging and keeps market consensus distinct from independent model probabilities.
- **Sports Forecasting Platform:** point-in-time feature discipline, chronological walk-forward validation, probability calibration (Brier/log loss), uncertainty and negative-result reporting. QBA adds chronological split metadata; it does not yet have a validated independent forecasting model.
- **OddsHarvester:** broad multi-sport discovery and normalized provider ingestion. QBA keeps the existing licensed The Odds API feed rather than adding browser scraping, which could be brittle or violate provider terms.
- **sportsdata-agents:** deterministic event resolution, source provenance, specialist separation, paper-first policy, append-only snapshots, CLV monitoring and explicit quality gates. QBA adds a conservative fixture resolver helper; ambiguous matches are rejected, never guessed.
- **BacktestBuddy / betting-backtester (MIT):** walk-forward evaluation, bankroll invariants, rejection logs, drawdown and bootstrap confidence intervals. QBA has not enabled a profitability backtest because its current dataset lacks settled labelled history and frozen independent predictions.
- **soccer-betting-strategy:** normalized market/selection/line/phase data, source-aware fixture identity, opening/closing odds distinction. Its football-only strategy formulas are not generalized to other sports.

## Explicitly not adopted as proven strategies

1. Favourite-only betting and raw implied-probability strategies are baselines, not evidence of edge.
2. Poisson/Dixon-Coles and ML ensembles remain research candidates; they require sport/league-specific training and out-of-sample calibration.
3. Kelly staking is disabled. Public backtest examples show how miscalibration can amplify drawdown.
4. Arbitrage is not treated as executable until every mutually exclusive outcome, currency, settlement rule, limit, commission, tax and quote freshness is verified. QBA currently has no execution function.
5. Bet-builder legs are not multiplied as if independent. Joint probabilities require a validated joint model or score-state distribution.
6. No strategy from these repositories is a rule of “ШКОЛА СТАВОК”. User-supplied school rules remain a separate immutable source.

## Current QBA limitations at integration time

- Current production state had 208 candidate outcome rows across 99 unique events, 208 quote snapshots, 47 active sport/market catalogue entries, 8/12 provider API calls used for the UTC day.
- No completed tracked matches and no calibrated events were present in the production Lab report at the time checked.
- The scheduler was running, but the daily quota allocation limited scans to a small subset of sports per day; “24/7” means scheduled polling, not continuous full-catalog coverage.
- No true ROI backtest, CLV history, calibrated independent forecast, or profitable strategy had been demonstrated.

## Gate to any future paper-coupon automation

Require all of: canonical event identity; complete market; fresh timestamped odds; known settlement rules; six distinct events; frozen odds and source provenance; independent pre-event probability; chronological out-of-sample evidence; uncertainty interval; and Shield approval. Until then, automated coupon registration remains blocked.

## Follow-up implementation — six requested workstreams

1. **Forecasting:** added an experimental football team-strength Poisson model with shrinkage and an fixed-parameter Dixon–Coles-style low-score correction. It requires at least 30 prior verified matches and only uses matches earlier than the target fixture. It is not enabled as a pick generator. Other sports intentionally remain unmodelled until sport-specific history and score semantics are available.
2. **Strategy comparison:** research endpoint compares market-favourite, market-underdog and 2%, 5%, 10% market-consensus edge baselines. These are exploratory market heuristics, not independent value models.
3. **Backtest:** fixed 1-unit stake, chronological 70/30 split, hit rate, unit ROI, drawdown and deterministic match-level bootstrap interval. Results are descriptive because the sample is selected, incomplete and based on market probabilities. Do not interpret as a validated strategy.
4. **CLV:** first-vs-latest quote movement is recorded; strict close-line proxy only counts snapshots captured within 30 minutes before kickoff. A full multi-book closing-line feed is still required.
5. **Six-leg coupons:** added a validation endpoint requiring exactly six distinct event IDs, future fixtures, complete market, source/time and independent probabilities. The gate currently blocks because joint probability/correlation validation is absent. This is intentional.
6. **Journal:** existing immutable coupon records and candidate/rejection histories are retained; quote snapshots now include point-in-time probabilities and book-level quote sets. No old record is rewritten.

### Remaining blockers
- Current result sample does not provide enough verified pre-match league history to fit the football model; other sports need their own models and target-specific score data.
- Backtest outcomes from existing candidate records are not a representative sample of all offered bets; strategy results are therefore research diagnostics only.
- Full closing odds are not reliably available for every candidate.
- Cross-event and within-event dependencies are not modelled. Six-leg joint probabilities remain disabled.
- No real-money execution route exists or may be enabled in this project.
