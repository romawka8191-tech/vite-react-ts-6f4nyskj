# QBA engine experiment protocol

Version: 1.0  
Mode: paper research only. Real-money execution remains disabled.

## Why this protocol exists

The previous replay mixed independent forecasts, probability calibration, market analysis, and bankroll/backtest libraries under one ROI table. Some adapters reused the same FootInsights probabilities, and one adapter fabricated an odds event at kickoff minus five minutes. Such results cannot establish which engine has a repeatable predictive edge.

This protocol preserves all eight upstream specializations and separates predictive skill from selection and staking.

## Eight specializations — do not merge or delete

| Engine | Permanent responsibility | What it is not |
|---|---|---|
| OddsQuant / smart-odds | De-vig, market normalization, probability edge and value-price research | Not an independent forecast unless it supplies its own trained probabilities |
| SportsData Agents | Provider orchestration, event identity, source contracts and data-quality checks | Not a standalone prediction model |
| OddsHarvester | Permitted odds ingestion and historical quote capture | Not a betting strategy; no unauthorized scraping |
| BacktestBuddy | Sequential bankroll, stake sizing and drawdown simulation | Not a forecast source |
| BettingBacktester | Event-driven chronological replay, order/quote/settlement lifecycle | Not a forecast source |
| Sports Forecasting Platform | Feature-based sports forecasting and calibration research | Calibration of FootInsights alone is not an independent forecast |
| Multi-Sport Data | Historical multi-sport coverage, schemas and data provenance | Not a forecast or odds-execution engine |
| QuantBet | Native SuperSoccerNet prediction and separately identified SAFE/VALUE strategy profiles | SAFE/VALUE replay using FootInsights input is not the native neural forecast |

FootInsights remains a separate external baseline, not a ninth upstream engine.

## Required experimental design

**Two independent tracks are mandatory:** (A) forecast evaluation uses every valid pre-kickoff prediction and settled outcome, even when executable odds are unavailable; (B) strategy ROI/CLV evaluation uses only the exact same fixtures with verified, timezone-aware pre-kickoff bookmaker snapshots. A missing odds archive blocks track B, not track A. Never let the absence of price history silently erase forecast-quality evidence, and never turn forecast accuracy into a profitability claim.

1. **Freeze the cohort.** Every strategy and forecast comparison receives the same immutable event IDs, event metadata, verified outcomes, and bookmaker/market quote snapshot IDs.
2. **Prove the price existed.** A quote must carry a parseable timezone-aware capture timestamp strictly earlier than kickoff. Missing or post-kickoff quote timestamps are rejected. Never synthesize a quote time from kickoff.
3. **Prevent look-ahead.** Every model feature and prediction publication time must be at or before the decision time. Outcomes are joined only after prediction and quote snapshots have been frozen.
4. **Chronological evaluation.** Use train, validation and untouched test windows ordered by kickoff. Parameter/threshold selection occurs on train/validation only. The final test window is opened once for the frozen strategy. A rolling walk-forward report is additional, not a replacement.
5. **Keep the forecast separate from the bet.** Forecast quality: multiclass Brier, log loss, calibration slope/intercept, reliability bins and accuracy. Strategy quality: number of bets, net P&L, ROI on turnover, yield, hit rate, maximum drawdown, longest losing streak and CLV when a later/closing quote exists.
6. **Same execution assumptions.** Apply identical quote selection, odds haircut, commission, void/push rules, stake unit and settlement rules. Report fixed-unit results first. Report native staking profiles separately; do not compare their raw ROI as if risk were equal.
7. **Measure uncertainty.** Use event-cluster bootstrap confidence intervals; where several events share a match/competition/day, resample at an appropriate cluster level. Report the full interval and sample count, not only a point ROI.
8. **Test stability.** Break out results by sport, league, market, odds band, season and time period. Check whether positive results depend on one league, a handful of longshots, one short period or a few extreme payouts.
9. **Test incremental value.** Compare each independent model with the market-implied baseline on exactly the same events. Compare strategies with a no-bet baseline and a simple favorite baseline. Calibration-only agents must be labelled transformations of their parent model.
10. **Preserve all failures.** Log rejected events and reasons, missing data, unsupported competitions, abstentions, parameter versions and every experiment run. Do not silently drop losing periods or alter the cohort after seeing test results.

## Engine attribution rules

- A result belongs to a model only if its probability vector was generated by that model using information available at decision time.
- A result belongs to a strategy only if the probability source, selection rule, threshold and stake policy are recorded independently.
- If multiple engines consume the same FootInsights probabilities, they are different strategy overlays, not independent predictive engines.
- Ensemble weights must be trained on validation data only and compared against each constituent on the same held-out fixtures. Fixed 50/50 blending is not privileged; if it degrades Brier/log loss or strategy outcomes, it stays disabled.
- A library integration test or source compilation is not a profitability test.

## Promotion policy

Use three research stages instead of one all-or-nothing gate. A stage is a label for the strength of evidence, not a declaration that a strategy is profitable.

| Stage | Minimum untouched test bets | Interpretation | What happens next |
|---|---:|---|---|
| Exploratory | 30 | Early signal, including negative or near-zero ROI; show full metrics and uncertainty | Keep testing; do not discard solely for a wide confidence interval |
| Promising paper candidate | 100 | Positive net test ROI and maximum drawdown no greater than 50% of the 100-unit reference bank | Extend forward paper testing and inspect sport/league/odds-band stability |
| Candidate for manual paper review | 500 | Positive train and untouched-test ROI, 95% bootstrap lower bound above zero, and drawdown no greater than 25% of reference bank | Manual review only; require replication before any separate live-risk discussion |

Rules:
- Fewer than 30 bets means insufficient evidence, not a failed strategy.
- A confidence interval crossing zero is reported as uncertainty at the first two stages; it does not block exploratory research.
- Replication on a second independent dataset or a later forward paper period is recommended evidence, not a prerequisite for entering the research stages. It remains necessary before any real-money consideration.
- Drawdown is normalized to the 100-unit reference bankroll (one fixed stake unit = 1%); do not apply a universal absolute 25-unit limit to every bankroll.
- Strategies may be retained and ranked even when ROI is negative; negative results are evidence to diagnose, not grounds to delete the strategy or its history.
- Thresholds and model parameters are chosen on train/validation only. Untouched test data must not be used for threshold search.

This is an internal QBA research rubric, not a rule from School Stavok and not permission to place real bets. Shield, automatic approval, and all real-money execution paths remain disabled.

## Current known blockers

- The published TipsAudit CSV schema has no quote timestamp column, but its immutable daily JSON snapshots include `logged_at_utc` and, since 2026-09-30, `pin_filled_at_utc`. The Runner now walks the Git history of each snapshot oldest-first and identifies the earliest commit containing each exact `(id, hash)`. It evaluates the row as it existed in that first-public commit, never the latest edit to the file; later snapshots cannot make a late record look early. It separately counts missing timestamp provenance, late first public appearance, invalid hash format, CSV hash mismatch, missing `logged_before_kickoff`, quote-after-kickoff, and commits preceding the quote timestamp. Repeated snapshot rows, unique hashes and unique fixture IDs are reported separately. Every recovered record is reconciled against every row in the current TipsAudit CSV, with exact `(id, record_hash)` matching. The previous report is preserved at `docs/reports/runner-0.2.9-pre-first-hash-fix.json` for a reproducible before/after ROI comparison. Git history records the commit's committer timestamp, not the hosting service's actual push/visibility time. The evidence ledger therefore labels this explicitly as the earliest Git-native timestamp; it is not an independent server-side publication receipt. The Runner accepts only rows with that metadata, a timezone-aware quote time (`pin_filled_at_utc`, or `logged_at_utc` when the fill field is null), and an exact record hash found in a public Git commit after that quote time but before kickoff. It uses only the hash-covered Pinnacle `pin_open_*` prices; unverified `best_soft_*` prices are not used. Legacy `logged_at_utc` values before 2026-07-28 are corrected from Bucharest server time (UTC+3) to UTC. A null `pin_filled_at_utc` is accepted only for rows logged on/after 2026-09-30, when that field's provenance is defined; older rows with unknown fill provenance are excluded. Rows without a matching pre-kickoff snapshot are rejected.
- Multi-Sport Live2Sport data contains market consensus probabilities but not bookmaker-level timestamped executable quotes; it may support forecast calibration/coverage research, not strategy ROI or CLV.
- The eight upstream projects have different native purposes. Some are data/backtest tools rather than predictors; their specialization is preserved and metrics are reported according to their function.
