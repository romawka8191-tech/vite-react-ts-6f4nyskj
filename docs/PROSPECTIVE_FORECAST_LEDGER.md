# Prospective immutable forecast ledger

## What is recorded

The coordinator writes three separate private Blob ledgers. Forecasts are keyed by the canonical provider event ID and pinned model version. The forecast object is created with `allowOverwrite: false` and includes its UTC publication time, exact UTC kickoff, 1X2 probabilities, frozen model artifact hashes, and the feature snapshot plus SHA-256. Reprocessing the same event/model pair is treated as a duplicate, not a revision.

Bookmaker quotes are stored separately under an event hash. They include the book, decimal price, source quote update time, capture time, kickoff time, and an explicit `independentModelInput: false` marker. Prices are never passed to the QuantBet inference function.

Settlements are written only when the provider reports a completed event, both team scores are present, the kickoff exactly matches the original forecast, and the result was checked after kickoff. A settlement is append-only and bound to the forecast's model version and weight hash. Settlement discovery scans the immutable forecast prefix with pagination and checks matching settlement paths; it does not rely on the legacy scanner's capped 3,000-row candidate array.

## Model and scope

The initial adapter is the frozen QuantBet native SuperSoccerNet package. Runtime, support mapping, training CSV, and checkpoint identity are SHA-256 pinned. The current adapter accepts five mapped football competitions only: UEFA Champions League, UEFA Europa League, EPL, Brazil Campeonato, and Turkey Super Lig. Unsupported competitions, unknown or ambiguous teams, and missing model support abstain. No market probability is substituted for an independent forecast.

A forecast is not published earlier than its native QuantBet feature cutoff (T−26 hours before kickoff). Both teams must have at least five earlier matches in the same competition. For live results, both the match kickoff and its checked timestamp must be at or before that feature cutoff; a result checked later is excluded even if it becomes available before publication. The last-five sequence, zero padding, points sum, mean goal difference, neutral importance, and clipping follow the pinned upstream feature contract. Model weights and thresholds are not tuned against this prospective cohort.

## Evaluation policy

The exporter fetches all pages from the three fixed prefixes. Pending forecasts are excluded from Brier, Log Loss, and ROI denominators. Brier and Log Loss are computed only for forecasts with verified settlements. ROI is a separate paper-only diagnostic: one unit stake on the highest-probability outcome, using the best eligible quote captured no later than forecast publication, with a 50 bps slippage haircut and 2% commission on positive winnings. A missing pre-publication quote means no ROI observation for that forecast; it does not remove the forecast from probability scoring.

The evaluator reports percentile bootstrap intervals clustered by competition and UTC kickoff date. If fewer than two independent clusters exist, the confidence interval is null rather than fabricated. These measures are descriptive and do not establish profitability or unlock execution.

## Legacy separation and release conditions

The legacy mutable market-scanner state and its 13 pending rows are not imported, rewritten, or mixed with this ledger. The new ledger starts empty and only records future forecasts after the feature is deployed.

Release is not complete until the branch CI passes, a preview from the exact commit is READY, the production deployment contains the export route and coordinator integration, and a production cron run records at least one valid pre-kickoff forecast. The first publication must be inspected for model hashes, timestamps, feature hash, competition, and probabilities. Paper-only mode is mandatory; real-money execution remains disabled.

## Access control

The ledger export on the existing `/api/agents?ledgerKind=forecasts|odds|settlements` route reads private Blob data and requires `Authorization: Bearer CRON_SECRET`. The scheduled GitHub Actions exporter reads the same value from the repository secret `QBA_FORECAST_EXPORT_TOKEN`. Before scheduled evaluation can run, configure that GitHub Actions secret to exactly match the protected Vercel production `CRON_SECRET`. The token is never written into artifacts or printed in logs.

## Quota-safe registration

The Odds API daily cap must not stop the independent model from processing fixtures already recorded by Scout. Both the quota-paused path and the normal coordinator path now rebuild a deduplicated queue from cached candidate rows for the five supported QuantBet competitions. Only future, timezone-qualified fixtures are passed to the registrar. The newest stored bookmaker quote snapshot for each selection is copied to the separate quote ledger; it is never passed into model inference. This fallback makes no new The Odds API requests and cannot create a forecast for an event that has already started.

The registrar still enforces the original T−26h feature cutoff, at least five earlier same-league matches for both teams, frozen model checksums, immutable event/model keys, and abstention for unsupported teams. A cached fixture is not itself a forecast: only a successfully validated immutable forecast write increments the published count.

## Independent fixture and result source

The fixture queue is supplemented by `oladeeayo/open-matchday`, pinned to an exact Git commit SHA. The importer records the commit publication time and SHA-256 for each CSV, converts the documented fixed UTC+01:00 kickoff convention to UTC, and stores the provider event identifier derived from competition, kickoff, and normalized team names. Completed results enter historical form only at or after the pinned source commit timestamp; the timestamp is checked against the model's T−26h feature cutoff, so a later source update cannot leak a result into an earlier forecast.

The data source is refreshed daily and is permitted for personal research and non-commercial use with attribution. Its odds CSVs are not consumed as quote snapshots because they do not provide a verified per-quote update timestamp. Only timestamped quotes from a separate bookmaker feed can enter the ROI evaluator. The fixture importer is a source of match metadata and result history, not a model input for betting prices.
