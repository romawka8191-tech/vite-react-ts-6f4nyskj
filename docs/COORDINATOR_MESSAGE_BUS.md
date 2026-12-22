# QBA Coordinator Message Bus Contract

## Scope

The coordinator inventory covers the full Python Runner runtime, not only the eight top-level agent labels:

- top-level agent contracts;
- pinned source adapters;
- native engine adapters and sub-engines;
- strategy profiles and legacy strategy backtests;
- specialist validation modules;
- Quantum Master diagnostic model;
- research datasets and calibration modules;
- concrete data, evaluation, promotion, and Shield pipeline stages.

The separate Vercel scouting/result-collection API remains a separate application runtime. It consumes Runner telemetry through the read-only status API; it is not counted as a Python Runner engine or as an independent forecast.

## Message envelope

Each registered Runner component publishes one envelope to `quantum_master_coordinator` with:

- `contextId`: SHA-256 identity of the shared immutable run context;
- `from`: stable component node ID;
- `to`: coordinator ID;
- `type`: `component_result`;
- `payload`: node ID, type, role, status, result availability, source commit, dependency IDs, independent forecast count, and paper-only execution flags;
- `messageId`: SHA-256 digest of the complete envelope before the digest field is added.

## Coordinator receipt

The coordinator validates recipient, context, sender registration, sender/payload identity, message digest, duplicate senders, and both execution flags. Each accepted message gets an explicit acknowledgement receipt. Rejected messages, missing senders, unresolved dependency edges, and components without results remain separately visible.

`messagesPublished` is the number of envelopes emitted. `messagesReceived` is the number that passed coordinator validation. `messagesAcknowledged` is the number of receipts. These counts must not be copied from one another.

A bus is `connected` only when all emitted envelopes are acknowledged and every declared dependency exists in the registry. This is transport integrity and structural graph resolution only.

Operational readiness is reported separately in `runtimeReadiness`, with the governing rules embedded in `readinessPolicy`. Each node records its `readinessMode` (`ready`, `partial`, or `blocked`), `readinessNotes` and `readinessBlockers`; each dependency edge records `dependencyReadinessMode`. Readiness is transitive. A partial node may feed downstream work only when its output explicitly sets `partialResultUsable=true`; the partial state then propagates through dependent nodes and is never presented as fully ready. A partial result without that explicit safe-subset declaration blocks downstream work. Documentation-only source pins remain visible but do not activate dependent engines.

## Dependency topology

All modules consume the same run snapshot. Dependencies describe provenance and pipeline ordering. Prediction outputs are not forwarded peer-to-peer. The Quantum Master diagnostic output and strategy profiles are derived results, never independent forecast sources.

The data/evaluation paths are separated:

**Verified-price strategy path**

1. pinned source and license probe;
2. point-in-time snapshot verification;
3. quote timestamp validation;
4. exact fixture matching;
5. strategy backtests and native engine execution on the confirmed subset;
6. promotion gates;
7. Shield safety gate.

**Forecast-quality path**

1. the shared immutable run snapshot;
2. explicit validation of pre-kickoff forecast inputs;
3. forecast evaluation.

Forecast-quality evaluation does not depend on bookmaker quote availability. Strategy ROI and price-dependent engine tests do depend on the point-in-time verified quote subset. Partial counts and their limits remain attached to downstream nodes.

Native engine nodes also depend on their pinned source adapter. QuantBet SAFE/VALUE/NEURAL are separate sub-engine nodes; strategy profiles remain policy modules.

## Safety invariants

- `mode=paper_research_only`;
- `executionEnabled=false`;
- `realMoneyExecution=false`;
- Shield remains blocked until the independent prospective validation gate passes;
- frozen baseline model weights and existing thresholds are not changed by bus work.
