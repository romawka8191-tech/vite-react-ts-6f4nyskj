import { createHash } from "node:crypto";

export const ADAPTER_CONTRACT_VERSION = "1.0.0";
export const ADAPTER_METRICS = [
  "trainN","testN","wins","losses","hitRate","profitUnits","roi",
  "maxDrawdownUnits","brier","logLoss","clvMean","confidenceInterval95"
];

const iso = value => {
  const ms = Date.parse(value || "");
  return Number.isFinite(ms) ? new Date(ms).toISOString() : null;
};
const finite = value => Number.isFinite(Number(value)) ? Number(value) : null;
const sha256 = value => createHash("sha256").update(value).digest("hex");
const stable = value => {
  if (Array.isArray(value)) return "[" + value.map(stable).join(",") + "]";
  if (value && typeof value === "object") return "{" + Object.keys(value).sort().map(k => JSON.stringify(k)+":"+stable(value[k])).join(",") + "}";
  return JSON.stringify(value);
};

function canonicalEvent(c, result) {
  const first = c.quoteHistory?.[0] || {};
  const kickoff = iso(c.commenceTime);
  const quoteTime = iso(first.checkedAt || first.quoteUpdatedAt || c.quoteUpdatedAt || c.checkedAt);
  const odds = finite(c.firstOdds ?? first.odds ?? c.bestOdds);
  const probability = finite(first.consensusProbability ?? c.consensusProbability);
  const completeMarket = (first.completeMarket ?? c.completeMarket) === true;
  const scores = result?.completed && Array.isArray(result.scores)
    ? result.scores.map(s => ({ name: String(s.name || ""), score: finite(s.score) })).filter(s => s.name && s.score !== null)
    : [];
  return {
    eventId: String(c.eventId || ""),
    sport: String(c.sportKey || c.sport_key || "unknown"),
    league: String(c.league || c.sportTitle || c.sport_title || ""),
    home: String(c.home || ""),
    away: String(c.away || ""),
    kickoffUtc: kickoff,
    market: String(c.market || "h2h"),
    selection: String(c.selection || ""),
    oddsAtDecision: odds,
    probabilityAtDecision: probability,
    quoteTimestampUtc: quoteTime,
    quoteSource: String(c.bookmaker || c.source || ""),
    completeMarket,
    result: scores.length ? { completed: true, scores } : null,
    resultSource: String(result?.source || result?.sourceUrl || "")
  };
}

export function buildEngineAdapterRequest({
  runId,
  engineId,
  candidates = [],
  results = {},
  stake = 1,
  commissionPct = 2,
  slippageBps = 50,
  startingBank = 100,
  split = "chronological_70_30"
}) {
  const normalized = (candidates || []).map(c => canonicalEvent(c, results?.[c.eventId]))
    .filter(e => e.eventId && e.kickoffUtc && e.home && e.away && e.selection && e.oddsAtDecision > 1 && e.probabilityAtDecision > 0 && e.probabilityAtDecision < 1 && e.completeMarket)
    .sort((a,b) => a.kickoffUtc.localeCompare(b.kickoffUtc) || a.eventId.localeCompare(b.eventId) || a.selection.localeCompare(b.selection));
  const events = [];
  const byId = new Map();
  for (const row of normalized) {
    if (!byId.has(row.eventId)) {
      const event = {
        eventId: row.eventId, sport: row.sport, league: row.league, home: row.home, away: row.away,
        kickoffUtc: row.kickoffUtc, result: row.result, resultSource: row.resultSource, selections: []
      };
      byId.set(row.eventId, event);
      events.push(event);
    }
    const event = byId.get(row.eventId);
    event.selections.push({
      market: row.market, selection: row.selection, oddsAtDecision: row.oddsAtDecision,
      probabilityAtDecision: row.probabilityAtDecision, quoteTimestampUtc: row.quoteTimestampUtc,
      quoteSource: row.quoteSource, completeMarket: row.completeMarket
    });
  }
  const datasetPayload = { timezone: "UTC", events };
  const snapshotId = "sha256:" + sha256(stable(datasetPayload));
  const request = {
    contractVersion: ADAPTER_CONTRACT_VERSION,
    runId: String(runId || "qba-" + snapshotId.slice(7,23)),
    engineId: String(engineId || "native_qba"),
    dataset: { snapshotId, ...datasetPayload },
    evaluation: {
      split,
      stake: Math.max(.01, Math.min(1000, finite(stake) ?? 1)),
      commissionPct: Math.max(0, Math.min(20, finite(commissionPct) ?? 2)),
      slippageBps: Math.max(0, Math.min(500, finite(slippageBps) ?? 50)),
      startingBank: Math.max(1, Math.min(1000000, finite(startingBank) ?? 100)),
      paperOnly: true
    }
  };
  return { request, summary: { snapshotId, eventCount: events.length, selectionCount: events.reduce((n,e)=>n+e.selections.length,0), settledEventCount: events.filter(e=>e.result?.completed).length, contractVersion: ADAPTER_CONTRACT_VERSION } };
}

export function validateEngineRequest(request) {
  const errors = [];
  if (request?.contractVersion !== ADAPTER_CONTRACT_VERSION) errors.push("unsupported_contract_version");
  if (!request?.dataset?.snapshotId?.startsWith("sha256:")) errors.push("missing_snapshot_hash");
  if (!Array.isArray(request?.dataset?.events)) errors.push("missing_events");
  if (request?.evaluation?.paperOnly !== true) errors.push("paper_only_required");
  const ids = (request?.dataset?.events || []).map(e => e.eventId);
  if (ids.some(x => !x) || new Set(ids).size !== ids.length) errors.push("event_ids_must_be_unique");
  for (const event of request?.dataset?.events || []) {
    if (!event.kickoffUtc || !event.home || !event.away || !Array.isArray(event.selections) || !event.selections.length) errors.push("invalid_event:" + event.eventId);
    for (const pick of event.selections || []) {
      if (!(pick.oddsAtDecision > 1) || !(pick.probabilityAtDecision > 0 && pick.probabilityAtDecision < 1)) errors.push("invalid_pick:" + event.eventId);
      if (pick.quoteTimestampUtc && Date.parse(pick.quoteTimestampUtc) > Date.parse(event.kickoffUtc)) errors.push("post_kickoff_quote:" + event.eventId);
    }
  }
  return { valid: errors.length === 0, errors };
}

export function validateEngineResponse(response, expected) {
  const errors = [];
  if (response?.contractVersion !== ADAPTER_CONTRACT_VERSION) errors.push("unsupported_contract_version");
  if (response?.runId !== expected?.runId) errors.push("run_id_mismatch");
  if (response?.engineId !== expected?.engineId) errors.push("engine_id_mismatch");
  if (response?.datasetSnapshotId !== expected?.dataset?.snapshotId) errors.push("dataset_snapshot_mismatch");
  if (!["completed","rejected","failed"].includes(response?.status)) errors.push("invalid_status");
  if (!response?.provenance?.sourceCommit) errors.push("missing_source_commit");
  if (!response?.provenance?.license) errors.push("missing_license");
  if (!response?.provenance?.startedAt || !response?.provenance?.finishedAt) errors.push("missing_run_timestamps");
  const metrics = response?.metrics || {};
  for (const key of ADAPTER_METRICS) {
    const value = metrics[key];
    if (value !== null && value !== undefined && typeof value !== "number") errors.push("invalid_metric:" + key);
    if (typeof value === "number" && !Number.isFinite(value)) errors.push("non_finite_metric:" + key);
  }
  if (typeof metrics.trainN !== "number" || typeof metrics.testN !== "number" || metrics.trainN < 0 || metrics.testN < 0) errors.push("missing_sample_sizes");
  if (response?.status === "completed" && (metrics.wins ?? 0) + (metrics.losses ?? 0) > metrics.testN) errors.push("test_result_count_exceeds_test_sample");
  return { valid: errors.length === 0, errors };
}

export function adapterManifest(registry = []) {
  return {
    contractVersion: ADAPTER_CONTRACT_VERSION,
    transport: "isolated_python_runner_http",
    executionEnabled: false,
    engines: registry.map(engine => ({
      id: engine.id,
      repository: engine.repository,
      runtime: engine.runtime,
      status: engine.status,
      adapterStatus: "contract_ready_runner_not_connected"
    })),
    safety: { paperOnly: true, networkDefault: "deny", realMoneyExecution: false, immutableDatasetSnapshots: true }
  };
}
