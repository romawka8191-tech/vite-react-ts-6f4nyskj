# QBA external engine contract

Status: interface specification only. No upstream Python repository is currently copied or executing inside QBA.

## Execution boundary
- QBA (Node.js/Vercel) remains the coordinator and user interface.
- Python engines must run in a separate isolated worker/service. Do not execute arbitrary upstream code in a public Vercel request handler.
- Worker is paper/research only. It has no bookmaker credentials, no order-placement endpoint, and no real-money permissions.
- Every run receives a frozen dataset snapshot ID and returns the same schema.
- Worker must enforce per-job timeout, memory/CPU limits, dependency lockfiles, no outbound network by default, and per-engine allowlists.

## Request schema
```json
{
  "contractVersion": "1.0",
  "runId": "uuid",
  "engineId": "quantbet",
  "dataset": {
    "snapshotId": "sha256-or-immutable-id",
    "sport": "soccer",
    "market": "h2h",
    "timezone": "UTC",
    "events": []
  },
  "evaluation": {
    "split": "chronological_70_30",
    "stake": 1,
    "commissionPct": 2,
    "slippageBps": 50,
    "startingBank": 100,
    "paperOnly": true
  }
}
```

## Required event fields
- stable event ID, sport/league, home/away identifiers
- kickoff timestamp in UTC
- quote timestamp, bookmaker/source, market and selection
- odds captured at decision time
- verified result and result-source provenance, only after settlement

## Response schema
```json
{
  "contractVersion": "1.0",
  "runId": "uuid",
  "engineId": "quantbet",
  "status": "completed|rejected|failed",
  "datasetSnapshotId": "same-id-as-request",
  "metrics": {
    "trainN": 0, "testN": 0, "wins": 0, "losses": 0,
    "hitRate": null, "profitUnits": 0, "roi": null,
    "maxDrawdownUnits": 0, "brier": null, "logLoss": null,
    "clvMean": null, "confidenceInterval95": null
  },
  "warnings": [],
  "provenance": {
    "sourceCommit": "immutable-git-sha",
    "license": "MIT",
    "dependencyLockHash": "sha256",
    "startedAt": "UTC timestamp",
    "finishedAt": "UTC timestamp"
  }
}
```

## Acceptance gates
1. Exact same frozen event/quote/result snapshot across engines.
2. Strict chronological split; no post-kickoff features in pre-match forecasts.
3. No duplicate event leakage between train and test.
4. Results independently reconciled against source records.
5. Fees and slippage applied consistently.
6. Unit tests for odds grading, void/refund handling, fixture matching and bankroll sequence.
7. At least 30 out-of-sample events is a minimum operational gate, not proof of statistical significance.
8. Preserve each upstream LICENSE/NOTICE and pin source commit + dependency lock.
9. Never merge external benchmark outcomes into QBA's own prediction history.
10. Shield remains blocked until independent validation and sufficient sample; real betting remains disabled.

## Import policy
MIT repositories may be vendored only with their complete license notices and source commit pinned. Repositories without an explicit license are excluded. OddsHarvester's software license does not grant permission to scrape third-party sites; prohibited or unapproved collectors stay disabled.
