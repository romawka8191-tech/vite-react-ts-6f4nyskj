# Data provenance

## soccer_data_full.csv (training set)

~4.5k finished matches (Apr 2023 – Feb 2026) across the five leagues in
`config.LEAGUE_MAP`, collected from [api-football](https://www.api-football.com/)
v3 `/fixtures`. One row per match:

| Column | Meaning |
|---|---|
| `date` | Kickoff, UTC |
| `league_id` | api-football league id (39 EPL, 2 UCL, 3 UEL, 203 Süper Lig, 71 Série A BR) |
| `home_team`, `away_team` | api-football team names (also the embedding vocabulary keys) |
| `home_goals`, `away_goals` | Full-time score |
| `result` | 0 = home win, 1 = draw, 2 = away win |
| `games_played_*`, `points_*` | Season-to-date standings context |
| `home_form`, `away_form` | Unweighted points across the previous five included matches |
| `home_gd`, `away_gd` | Average goal difference over the previous 5 matches |
| `home_importance`, `away_importance` | Stakes heuristic in [0,1] (title/relegation/European race proximity); 0.5 = unknown/neutral |

The original rolling columns combine competitions. Current training recomputes
unweighted points, mean goal difference and sequences within each competition.
It uses neutral importance and a 24-hour result lag. The original columns remain
available for checkpoint reconstruction.

## historical_dataset_2024.json (backtest set)

142 matches from September and October 2024 carry historical H/D/A odds.
The original collection targeted T−2h. This file lacks the raw response clocks
needed to certify that cutoff. The separate builder uses historical API credits,
keeps full fixture and quote identifiers and preserves partial coverage for review.
It leaves the original file unchanged.

## bet_history.json

The legacy paper ledger records stake, price, probability and settlement.
The original rows lack reliable fixture dates and IDs. New interactive records
also capture fixture and quote identities, kickoff and input features.
Use `python -m quantbet report` for ledger totals. Season decisions are in a
separate SQLite database.
