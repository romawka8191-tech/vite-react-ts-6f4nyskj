# QBA multi-sport historical data source audit

**Status:** approved for a separate research/market-baseline evaluation; not yet imported or executed by QBA.  
**Audit date:** 2026-12-21.

## Candidate dataset

- Publisher: Live2Sport LLC / TVEvents.org.
- Dataset: `live2sport/global_sports_matches_2026` on Hugging Face.
- License: Creative Commons Attribution 4.0 (CC BY 4.0).
- Required attribution: "TVEvents.org / Live2Sport.com" with a link to https://tvevents.org/sports-api.php.
- Dataset card: https://huggingface.co/datasets/live2sport/global_sports_matches_2026
- Pinned data revision: `ee2dd5c` (upload commit; avoids a mutable `main` reference)
- Publisher-hosted file SHA-256: `321e44ea3a987077faec981469f5aac6982330d237449a78272bb1b95c6b50db` (verified on the Hugging Face file page; runner rejects any different file)
- Data file: https://huggingface.co/datasets/live2sport/global_sports_matches_2026/resolve/ee2dd5c/tvevents_global_sports_matches_2026.csv.gz
- Publisher API documentation: https://live2sport.com/sports-api.php
- Published period: 2026-01-01 through 2026-12-08.
- Published size: 331,831 finished matches, 26 sports, 2,559 competitions.
- Compressed CSV: approximately 26.9 MB.
- Reported completeness: 95.0% for outcome; 95.5% for market odds / implied probabilities.

## What it can add

The schema includes match ID, UTC kickoff, sport, league, country, participants, final score, score breakdown, consensus decimal odds and vig-normalized implied probabilities. This is a potentially useful broad multi-sport source for:
- sport- and league-level coverage audits;
- closing-market favorite baselines;
- calibration and market-efficiency research;
- independent settlement cross-checks where event identity can be resolved.

It can materially extend the current football-heavy historical research coverage. It does **not** automatically supply an independent forecasting model.

## Restrictions and unresolved data questions

1. The dataset card describes odds as **closing market consensus** but does not expose a per-quote timestamp, bookmaker-level prices, or a complete odds history. Do not treat these odds as known at an earlier decision time, use them for pre-match value/CLV claims, or compare them directly with a price taken hours before kickoff.
2. Consensus prices are not bookmaker-specific executable prices. Commission, limits, availability, and line movement cannot be reconstructed reliably from this file.
3. Two-way sports have a null draw price. Do not force a three-way 1X2 interpretation onto tennis, basketball, hockey, or other two-way markets.
4. Settlement conventions vary by sport and market (regulation vs overtime, sets, retirement, shootouts, abandoned events). The simple H/D/A outcome is not sufficient for every market type.
5. The publisher reports missing outcomes and odds. Rows with missing, invalid, conflicting, or ambiguous fields must be rejected and journaled, not silently imputed.
6. The dataset covers one calendar year only. A chronological holdout is possible, but it is not a substitute for multiple seasons or independent data sources.
7. The publisher's free API has a rolling window of 30 days back / 14 days forward and asks users to limit polling to one request every five seconds with caching. The dataset itself is licensed CC BY 4.0; commercial feed and redistribution terms must be checked separately.

## Import and validation gate

Before the data is admitted into a QBA benchmark, a dedicated ingestion job must:
- download the exact published file and record its SHA-256, file size, retrieval time, dataset revision/commit, and license attribution;
- verify unique `match_id`, UTC timestamp parsing, sport/league labels, score/outcome consistency, positive decimal odds, and normalized probability sums;
- report missingness and rejection reasons per sport and competition;
- keep the original rows immutable and store normalized rows separately;
- split chronologically by kickoff, with no random row split;
- produce separate market-baseline reports by sport and market type, with sample counts, ROI after explicit costs, calibration, confidence intervals, and drawdown;
- keep all outputs outside the existing QBA user bet journal and never alter School Stavok rules;
- leave Shield blocked. This dataset alone cannot authorize any strategy or real-money execution.

## Current QBA integration status

**Not imported, not used in a backtest, and not counted as a running engine.** The current eight-source Runner report remains unchanged. This audit records a promising licensed data candidate; it is not a claim that QBA has already ingested or validated its 331,831 rows.
