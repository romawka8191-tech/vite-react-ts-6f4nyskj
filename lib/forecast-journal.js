import { createHash } from "node:crypto";
import { gunzipSync } from "node:zlib";
import { createQbaForecastStorage } from "./qba-primary-storage.js";

// QuantBet's frozen, native SuperSoccerNet inference package. The three source
// artifacts are pinned to one immutable vendored-source commit and SHA-256 checked.
export const MODEL_VERSION = "quantbet-supersoccernet-pit-frozen-v2.1.0";
export const MODEL_SOURCE_COMMIT = "308794c89ec12ce8893c11264321b219f722f5bd";
export const MODEL_TRAINING_DATA_SOURCE_COMMIT = "e88528ccb39e273983158df9d2e8eeae228b6c61";
export const MODEL_WEIGHTS_SHA256 = "7793f1ff115925238d5c97aaf5d8adb08491ba0af84582a5133649f280e17cf2";
const REQUIRED_FROZEN_WEIGHTS_SHA256 = "7793f1ff115925238d5c97aaf5d8adb08491ba0af84582a5133649f280e17cf2";
const REQUIRED_FROZEN_WEIGHTS_SHA256_PREFIX = REQUIRED_FROZEN_WEIGHTS_SHA256.slice(0, 8);
const matchesRequiredFrozenWeights = (value) => typeof value === "string" && value === REQUIRED_FROZEN_WEIGHTS_SHA256;
export const MODEL_MAPPINGS_SHA256 = "21586c513b1916b90718364fde86d8e88ba4f1c9f0dfb86c253302207c62650b";
export const MODEL_RUNTIME_SHA256 = "66670cc960762490171a2332cdd743bc941c739a5f286ed65e961144f76c3fcb";
export const MODEL_SUPPORT_SHA256 = "812733b49214b0a71ba43518db3a310e80c2f3d2aa7b4026a52829df2d1a2d0a";
export const MODEL_TRAINING_DATA_SHA256 = "946a85765810f8cb4ac0dbe312ff56ab793df9b0a9e3acaa5d161ed0bc3a5b11";

const BASE = `https://raw.githubusercontent.com/romawka8191-tech/vite-react-ts-6f4nyskj/${MODEL_SOURCE_COMMIT}/vendor/upstream/quantbet/models`;
const RUNTIME_URL = `${BASE}/frozen-v2-runtime.json.gz`;
const SUPPORT_URL = `${BASE}/frozen-support.json`;
const TRAINING_DATA_URL = `https://raw.githubusercontent.com/romawka8191-tech/vite-react-ts-6f4nyskj/${MODEL_TRAINING_DATA_SOURCE_COMMIT}/vendor/upstream/quantbet/data/soccer_data_full.csv`;
const FORECAST_PREFIX = `forecast-ledger/v1/${MODEL_VERSION}`;
const EARLY_FORECAST_PREFIX = `early-forecast-ledger/v1/${MODEL_VERSION}`;
const QUOTE_PREFIX = "odds-snapshots/v1";
const SETTLEMENT_PREFIX = `forecast-settlements/v1/${MODEL_VERSION}`;
const MATCH_REGISTRY_PREFIX = "match-registry/v1";
const MAX_QUOTE_AGE_MS = 20 * 60 * 1000;

const LEAGUE_IDS = Object.freeze({
  soccer_uefa_champs_league: "2",
  soccer_uefa_europa_league: "3",
  soccer_epl: "39",
  soccer_brazil_campeonato: "71",
  soccer_turkey_super_league: "203",
});

const ALIASES = Object.freeze({
  "Man City": "Manchester City",
  "Man United": "Manchester United",
  "Man Utd": "Manchester United",
  "Spurs": "Tottenham",
  "Atleti": "Atletico Madrid",
  "B. Dortmund": "Borussia Dortmund",
  "S. Bratislava": "Slovan Bratislava",
  "Porto": "FC Porto",
  "Slavia Prague": "Slavia Praha",
  "Ferencváros": "Ferencvarosi TC",
  "Gençlerbirligi": "Gençlerbirliği S.K.",
  "Çaykur Rizespor": "Rizespor",
  "Istanbul Basaksehir": "Başakşehir",
  "Nott'm Forest": "Nottingham Forest",
  "Nottingham Forest FC": "Nottingham Forest",
  "Brighton & Hove Albion": "Brighton",
  "Newcastle United": "Newcastle",
  "AFC Bournemouth": "Bournemouth",
  "Tottenham Hotspur": "Tottenham",
  "West Ham United": "West Ham",
  "Wolverhampton Wanderers": "Wolves",
  "Hull City": "Hull",
  "Coventry City": "Coventry",
  "Leeds United": "Leeds",
  "Ipswich Town": "Ipswich",
  "Leicester City": "Leicester",
  "Luton Town": "Luton",
});

const digest = (value) => createHash("sha256").update(value).digest("hex");
const sha256 = (value) => digest(Buffer.isBuffer(value) ? value : Buffer.from(value));

function stableJson(value) {
  if (Array.isArray(value)) return `[${value.map(stableJson).join(",")}]`;
  if (value && typeof value === "object") {
    return `{${Object.keys(value).sort().map((key) => `${JSON.stringify(key)}:${stableJson(value[key])}`).join(",")}}`;
  }
  return JSON.stringify(value);
}

function parseZonedTime(value) {
  if (typeof value !== "string" || !/(?:Z|[+-]\d{2}:?\d{2})$/i.test(value.trim())) return null;
  const time = Date.parse(value);
  return Number.isFinite(time) ? time : null;
}

function isoUtc(value) {
  const time = typeof value === "number" ? value : parseZonedTime(value);
  return time === null ? null : new Date(time).toISOString();
}

function normTeam(value) {
  return String(value || "")
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/ı/g, "i")
    .replace(/ß/g, "ss")
    .replace(/&/g, " and ")
    .replace(/\b(afc|fc|cf|sc|club|football club)\b/g, " ")
    .replace(/[^a-z0-9]+/g, " ")
    .trim()
    .replace(/\s+/g, " ");
}

function resolveTeam(value, mappings) {
  const direct = ALIASES[String(value || "").trim()] || String(value || "").trim();
  if (Object.hasOwn(mappings.teams, direct)) return direct;
  const target = normTeam(direct);
  const matches = Object.keys(mappings.teams).filter((name) => normTeam(name) === target);
  return matches.length === 1 ? matches[0] : null;
}

async function fetchVerified(url, expectedSha256) {
  const response = await fetch(url, { headers: { "User-Agent": "Quantum-Betting-Analytics/1.0" } });
  if (!response.ok) throw new Error(`Pinned model artifact HTTP ${response.status}`);
  const bytes = Buffer.from(await response.arrayBuffer());
  const actual = sha256(bytes);
  if (actual !== expectedSha256) throw new Error(`Pinned model artifact checksum mismatch: expected ${expectedSha256}, got ${actual}`);
  return bytes;
}

let cachedModelPromise = null;
export async function loadFrozenQuantBetModel() {
  if (!cachedModelPromise) {
    cachedModelPromise = (async () => {
      const [runtimeBytes, supportBytes, trainingBytes] = await Promise.all([
        fetchVerified(RUNTIME_URL, MODEL_RUNTIME_SHA256),
        fetchVerified(SUPPORT_URL, MODEL_SUPPORT_SHA256),
        fetchVerified(TRAINING_DATA_URL, MODEL_TRAINING_DATA_SHA256),
      ]);
      const runtime = JSON.parse(gunzipSync(runtimeBytes).toString("utf8"));
      const support = JSON.parse(supportBytes.toString("utf8"));
      if (runtime.schema !== 1 || runtime.weights_sha256 !== MODEL_WEIGHTS_SHA256 || runtime.mappings_sha256 !== MODEL_MAPPINGS_SHA256) {
        throw new Error("Frozen QuantBet runtime provenance does not match the pinned checkpoint");
      }
      if (support.runtime !== MODEL_RUNTIME_SHA256 || support.weights !== MODEL_WEIGHTS_SHA256 ||
          support.mappings !== MODEL_MAPPINGS_SHA256 || support.csv_sha256 !== MODEL_TRAINING_DATA_SHA256) {
        throw new Error("Frozen QuantBet support table provenance mismatch");
      }
      const trainingHistory = parseTrainingCsv(trainingBytes.toString("utf8"), runtime.maps);
      return { runtime, support, trainingHistory, metadata: modelMetadata() };
    })().catch((error) => {
      cachedModelPromise = null;
      throw error;
    });
  }
  return cachedModelPromise;
}

export function modelMetadata() {
  return {
    modelVersion: MODEL_VERSION,
    sourceRepository: "aykan2004/quantbet",
    sourceCommit: "a0c232493f9946d1795cca8af1bf8eff89180172",
    vendoredSourceCommit: MODEL_SOURCE_COMMIT,
    trainingDataSourceCommit: MODEL_TRAINING_DATA_SOURCE_COMMIT,
    weightsSha256: MODEL_WEIGHTS_SHA256,
    mappingsSha256: MODEL_MAPPINGS_SHA256,
    runtimeSha256: MODEL_RUNTIME_SHA256,
    supportSha256: MODEL_SUPPORT_SHA256,
    trainingDataSha256: MODEL_TRAINING_DATA_SHA256,
  };
}

function linear(input, weights, biases) {
  return weights.map((row, i) => row.reduce((sum, value, j) => sum + value * input[j], biases[i]));
}
const sigmoid = (value) => 1 / (1 + Math.exp(-Math.max(-500, Math.min(500, value))));

export function buildQuantBetFeatures(history, home, away, leagueId, asOfMs) {
  const teamRows = new Map([[home, []], [away, []]]);
  const sorted = [...history].filter((row) => String(row.leagueId) === String(leagueId))
    .sort((a, b) => a.kickoffMs - b.kickoffMs);
  for (const row of sorted) {
    if (row.kickoffMs > asOfMs) continue;
    if (row.checkedAt) {
      const checkedAtMs = parseZonedTime(row.checkedAt);
      if (checkedAtMs === null || checkedAtMs > asOfMs) continue;
    }
    if (row.home === home || row.home === away) teamRows.get(row.home).push({
      gf: row.homeGoals, ga: row.awayGoals, row,
    });
    if (row.away === home || row.away === away) teamRows.get(row.away).push({
      gf: row.awayGoals, ga: row.homeGoals, row,
    });
  }
  const homeRows = teamRows.get(home).slice(-5);
  const awayRows = teamRows.get(away).slice(-5);
  const summary = (rows) => ({
    points: rows.reduce((sum, item) => sum + (item.gf > item.ga ? 3 : item.gf === item.ga ? 1 : 0), 0),
    goalDifference: rows.reduce((sum, item) => sum + item.gf - item.ga, 0) / Math.max(1, rows.length),
  });
  const hs = summary(homeRows);
  const as = summary(awayRows);
  const paddedHome = [...Array(Math.max(0, 5 - homeRows.length)).fill([0, 0]), ...homeRows.map((item) => [item.gf, item.ga])];
  const paddedAway = [...Array(Math.max(0, 5 - awayRows.length)).fill([0, 0]), ...awayRows.map((item) => [item.gf, item.ga])];
  const sequence = paddedHome.map((row, index) => [...row, ...paddedAway[index]]);
  const usedRows = [...new Map([...homeRows, ...awayRows].map((item) => [
    `${item.row.leagueId}|${item.row.kickoffMs}|${item.row.home}|${item.row.away}`, item.row,
  ])).values()].sort((a, b) => a.kickoffMs - b.kickoffMs);
  return {
    raw: [hs.points, as.points, hs.goalDifference, as.goalDifference],
    sequence,
    homeHistoryCount: teamRows.get(home).length,
    awayHistoryCount: teamRows.get(away).length,
    homeHistory: homeRows.map((item) => [item.gf, item.ga]),
    awayHistory: awayRows.map((item) => [item.gf, item.ga]),
    usedHistory: usedRows.map((row) => ({
      eventId: row.eventId || null,
      leagueId: String(row.leagueId),
      kickoffUtc: isoUtc(row.kickoffMs),
      home: row.home,
      away: row.away,
      homeGoals: row.homeGoals,
      awayGoals: row.awayGoals,
      checkedAt: row.checkedAt || "pinned_training_dataset",
      source: row.source || "QuantBet pinned training dataset",
    })),
  };
}

export function inferQuantBetProbabilities(model, homeName, awayName, leagueId, features) {
  const { runtime, support } = model;
  const maps = runtime.maps;
  const weights = runtime.weights;
  const teams = maps.teams;
  if (!Object.hasOwn(teams, homeName) || !Object.hasOwn(teams, awayName)) return { status: "abstain", reason: "unsupported_team" };
  if (!Object.hasOwn(maps.leagues, String(leagueId))) return { status: "abstain", reason: "unsupported_competition" };
  if (!support.teams?.[homeName]?.count || !support.teams?.[awayName]?.count) return { status: "abstain", reason: "team_not_in_frozen_training_support" };
  if (features.homeHistoryCount < 5 || features.awayHistoryCount < 5) return { status: "abstain", reason: "fewer_than_five_prior_matches" };
  if (features.sequence.length !== 5 || features.sequence.some((step) => step.length !== 4)) throw new Error("Invalid QuantBet feature sequence");

  let hidden = Array(16).fill(0);
  let cell = Array(16).fill(0);
  for (const step of features.sequence) {
    const inputGates = linear(step, weights["lstm.weight_ih_l0"], weights["lstm.bias_ih_l0"]);
    const hiddenGates = linear(hidden, weights["lstm.weight_hh_l0"], weights["lstm.bias_hh_l0"]);
    const gates = inputGates.map((value, i) => value + hiddenGates[i]);
    cell = cell.map((value, j) => sigmoid(gates[16 + j]) * value + sigmoid(gates[j]) * Math.tanh(gates[32 + j]));
    hidden = hidden.map((_, j) => sigmoid(gates[48 + j]) * Math.tanh(cell[j]));
  }

  const raw = [...features.raw];
  raw[2] = Math.max(-4, Math.min(4, raw[2]));
  raw[3] = Math.max(-4, Math.min(4, raw[3]));
  const continuous = raw.map((value, i) => (value - maps.scaler_mean[i]) / maps.scaler_scale[i]).concat([0.5, 0.5]);
  const homeEmbedding = weights["team_embed.weight"][teams[homeName]];
  const awayEmbedding = weights["team_embed.weight"][teams[awayName]];
  const leagueEmbedding = weights["league_embed.weight"][maps.leagues[String(leagueId)]];
  let vector = [...homeEmbedding, ...awayEmbedding, ...leagueEmbedding, ...hidden, ...continuous];

  for (const [layer, batchNorm] of [[0, 1], [4, 5]]) {
    const layerKey = `fc_layers.${layer}`;
    const bnKey = `fc_layers.${batchNorm}`;
    vector = linear(vector, weights[`${layerKey}.weight`], weights[`${layerKey}.bias`]);
    vector = vector.map((value, i) => Math.max(0, (value - weights[`${bnKey}.running_mean`][i]) /
      Math.sqrt(weights[`${bnKey}.running_var`][i] + 1e-5) * weights[`${bnKey}.weight`][i] + weights[`${bnKey}.bias`][i]));
  }
  const logits = linear(vector, weights["fc_layers.8.weight"], weights["fc_layers.8.bias"]);
  const maximum = Math.max(...logits);
  const exponentials = logits.map((value) => Math.exp((value - maximum) / maps.temperature));
  const total = exponentials.reduce((sum, value) => sum + value, 0);
  const probabilities = exponentials.map((value) => value / total);
  if (probabilities.length !== 3 || probabilities.some((value) => !Number.isFinite(value) || value < 0 || value > 1) || Math.abs(probabilities.reduce((a, b) => a + b, 0) - 1) > 1e-10) {
    throw new Error("QuantBet produced an invalid 1X2 probability vector");
  }
  return { status: "predicted", probabilities: { home: probabilities[0], draw: probabilities[1], away: probabilities[2] } };
}

function parseCsvLine(line) {
  const fields = [];
  let value = "", quoted = false;
  for (let i = 0; i < line.length; i++) {
    const char = line[i];
    if (char === '"') {
      if (quoted && line[i + 1] === '"') { value += '"'; i++; }
      else quoted = !quoted;
    } else if (char === "," && !quoted) {
      fields.push(value); value = "";
    } else value += char;
  }
  fields.push(value);
  return fields;
}

export function parseTrainingCsv(csv, mappings) {
  const lines = csv.replace(/^\uFEFF/, "").split(/\r?\n/).filter(Boolean);
  if (lines.length < 2) throw new Error("Pinned QuantBet training dataset is empty");
  const headers = parseCsvLine(lines[0]);
  const index = Object.fromEntries(headers.map((name, i) => [name, i]));
  const required = ["date", "league_id", "home_team", "away_team", "home_goals", "away_goals"];
  if (required.some((name) => !Object.hasOwn(index, name))) throw new Error("Pinned QuantBet training dataset schema mismatch");
  const history = [];
  for (const line of lines.slice(1)) {
    const columns = parseCsvLine(line);
    const leagueId = String(columns[index.league_id] || "");
    if (!Object.values(LEAGUE_IDS).includes(leagueId)) continue;
    const kickoffMs = parseZonedTime(columns[index.date] || "");
    const homeGoals = Number(columns[index.home_goals]);
    const awayGoals = Number(columns[index.away_goals]);
    const home = resolveTeam(columns[index.home_team], mappings);
    const away = resolveTeam(columns[index.away_team], mappings);
    if (kickoffMs === null || !Number.isInteger(homeGoals) || !Number.isInteger(awayGoals) || homeGoals < 0 || awayGoals < 0 || !home || !away || home === away) continue;
    history.push({ leagueId, kickoffMs, home, away, homeGoals, awayGoals, source: "QuantBet pinned training dataset" });
  }
  return history.sort((a, b) => a.kickoffMs - b.kickoffMs);
}

function historyFromResults(results, publishedAtMs, mappings) {
  const rows = [];
  for (const result of Object.values(results || {})) {
    if (!result?.completed || !Array.isArray(result.scores) || !result.home || !result.away) continue;
    const checkedAtMs = parseZonedTime(result.checkedAt || "");
    const kickoffMs = parseZonedTime(result.commenceTime || "");
    const leagueId = LEAGUE_IDS[result.sportKey];
    if (checkedAtMs === null || kickoffMs === null || checkedAtMs > publishedAtMs || kickoffMs > publishedAtMs || !leagueId) continue;
    const homeGoalsRaw = result.scores.find((item) => normTeam(item.name) === normTeam(result.home));
    const awayGoalsRaw = result.scores.find((item) => normTeam(item.name) === normTeam(result.away));
    const homeGoals = Number(homeGoalsRaw?.score), awayGoals = Number(awayGoalsRaw?.score);
    const home = resolveTeam(result.home, mappings), away = resolveTeam(result.away, mappings);
    if (!homeGoalsRaw || !awayGoalsRaw || !Number.isInteger(homeGoals) || !Number.isInteger(awayGoals) || homeGoals < 0 || awayGoals < 0 || !home || !away || home === away) continue;
    rows.push({
      eventId: String(result.eventId || ""), leagueId, kickoffMs, checkedAt: isoUtc(checkedAtMs),
      home, away, homeGoals, awayGoals, source: result.source || "The Odds API Scores",
    });
  }
  return rows.sort((a, b) => a.kickoffMs - b.kickoffMs || String(a.eventId).localeCompare(String(b.eventId)));
}

function combineHistory(trainingHistory, liveHistory) {
  const unique = new Map();
  for (const row of [...trainingHistory, ...liveHistory]) {
    const key = `${row.leagueId}|${row.kickoffMs}|${row.home}|${row.away}`;
    if (!unique.has(key) || (row.checkedAt && !unique.get(key).checkedAt)) unique.set(key, row);
  }
  return [...unique.values()].sort((a, b) => a.kickoffMs - b.kickoffMs);
}

function canonicalEventId(event) {
  const provider = String(event.provider || "the-odds-api").trim().toLowerCase();
  return `${provider}:${event.sportKey}:${event.eventId}`;
}
const eventHash = (eventId) => sha256(eventId).slice(0, 48);
const forecastPath = (eventId) => `${FORECAST_PREFIX}/${eventHash(eventId)}.json`;
const settlementPath = (eventId) => `${SETTLEMENT_PREFIX}/${eventHash(eventId)}.json`;
const matchRegistryBatchPath = (batchHash) => `${MATCH_REGISTRY_PREFIX}/batches/${batchHash}.json`;

async function readStoredJson(storage, path) {
  const stored = await storage.get(path, { access: "private" });
  if (!stored) return null;
  if (stored.json && typeof stored.json === "object") return stored.json;
  if (stored.data && typeof stored.data === "object") return stored.data;
  if (stored.stream) return JSON.parse(await new Response(stored.stream).text());
  if (typeof stored.text === "string") return JSON.parse(stored.text);
  if (typeof stored.content === "string") return JSON.parse(stored.content);
  return null;
}

async function persistImmutable(storage, path, record) {
  const body = JSON.stringify(record);
  try {
    await storage.put(path, body, { access: "private", addRandomSuffix: false, allowOverwrite: false, contentType: "application/json" });
    return "registered";
  } catch (error) {
    try {
      const existing = await readStoredJson(storage, path);
      if (existing) return "duplicate";
    } catch (_) {
      // A failed read does not convert a storage write failure into a duplicate.
    }
    throw error;
  }
}

function buildEventIndex(rows) {
  const events = new Map();
  for (const row of rows || []) {
    if (!row?.eventId || !row?.sportKey || !row.home || !row.away || !row.commenceTime) continue;
    const key = `${row.provider || "the-odds-api"}|${row.sportKey}|${row.eventId}`;
    if (!events.has(key)) events.set(key, {
      eventId: String(row.eventId),
      sportKey: row.sportKey,
      sportTitle: row.sportTitle || row.sportKey,
      home: row.home,
      away: row.away,
      commenceTime: row.commenceTime,
      provider: row.provider || "the-odds-api",
      providerEventId: row.providerEventId || String(row.eventId),
      providerSourceCommit: row.providerSourceCommit || null,
      providerSourceCheckedAt: row.providerSourceCheckedAt || row.checkedAt || null,
      firstObservedAt: row.firstObservedAt || row.firstCheckedAt || row.providerSourceCheckedAt || row.checkedAt || null,
    });
  }
  return [...events.values()];
}

function validProbabilities(probabilities) {
  return probabilities && [probabilities.home, probabilities.draw, probabilities.away].every((value) =>
    typeof value === "number" && Number.isFinite(value) && value >= 0 && value <= 1) &&
    Math.abs(probabilities.home + probabilities.draw + probabilities.away - 1) <= 1e-8;
}

export async function registerMatchFixtures({ events = [], now = new Date().toISOString(), storage: suppliedStorage } = {}) {
  const storage = suppliedStorage || defaultStorage();
  const nowMs = parseZonedTime(now);
  if (nowMs === null) throw new TypeError("Match registry observation time must include an explicit timezone");

  const uniqueEvents = buildEventIndex(events);
  const records = [];
  let rejected = 0;
  for (const event of uniqueEvents) {
    const kickoffMs = parseZonedTime(event.commenceTime);
    if (kickoffMs === null) { rejected++; continue; }
    const canonicalId = canonicalEventId(event);
    const firstObservedAt = isoUtc(event.firstObservedAt) || isoUtc(event.providerSourceCheckedAt) || isoUtc(nowMs);
    const modelCompetitionSupported = Object.hasOwn(LEAGUE_IDS, event.sportKey);
    const forecastStage = kickoffMs <= nowMs
      ? "kickoff_reached_or_past"
      : !modelCompetitionSupported
        ? "outside_frozen_model_competition_scope"
        : kickoffMs - 26 * 60 * 60 * 1000 > nowMs
          ? "waiting_for_t_minus_26h"
          : "ready_for_model_feature_checks";
    records.push({
      schemaVersion: 1,
      recordType: "match_fixture",
      canonicalEventId: canonicalId,
      provider: String(event.provider || "the-odds-api"),
      providerEventId: String(event.providerEventId || event.eventId),
      providerSourceCommit: event.providerSourceCommit || null,
      providerSourceCheckedAt: event.providerSourceCheckedAt || null,
      firstObservedAt,
      sportKey: event.sportKey,
      competition: event.sportTitle || event.sportKey,
      home: event.home,
      away: event.away,
      kickoffUtc: isoUtc(kickoffMs),
      modelEligibility: {
        competitionSupported: modelCompetitionSupported,
        modelVersion: MODEL_VERSION,
        stageAtFirstObservation: forecastStage,
      },
      paperOnly: true,
      realMoneyExecution: false,
    });
  }

  records.sort((a, b) => a.canonicalEventId.localeCompare(b.canonicalEventId));
  if (!records.length) {
    return {
      status: rejected ? "partial" : "completed",
      inputEvents: Array.isArray(events) ? events.length : 0,
      uniqueFixtures: 0,
      registered: 0,
      duplicates: 0,
      rejected,
      failed: 0,
      storageWrites: 0,
      batchShards: 0,
    };
  }

  // Read prior immutable shards and write only newly discovered fixture IDs.
  // One batch write per cycle avoids one database operation per match.
  let existingIds;
  try {
    const paths = await listAllStoragePaths(storage, `${MATCH_REGISTRY_PREFIX}/batches/`);
    existingIds = new Set();
    for (let offset = 0; offset < paths.length; offset += 10) {
      const chunk = paths.slice(offset, offset + 10);
      const batches = await Promise.all(chunk.map(path => readStoredJson(storage, path)));
      for (const batch of batches) {
        if (batch?.recordType !== "match_fixture_batch" || !Array.isArray(batch.records)) continue;
        for (const record of batch.records) {
          if (record?.recordType === "match_fixture" && record.canonicalEventId) existingIds.add(record.canonicalEventId);
        }
      }
    }
  } catch (_) {
    return {
      status: "error",
      inputEvents: Array.isArray(events) ? events.length : 0,
      uniqueFixtures: records.length,
      registered: 0,
      duplicates: 0,
      rejected,
      failed: records.length,
      storageWrites: 0,
      batchShards: 0,
    };
  }

  const newRecords = records.filter(record => !existingIds.has(record.canonicalEventId));
  const duplicates = records.length - newRecords.length;
  if (!newRecords.length) {
    return {
      status: rejected ? "partial" : "completed",
      inputEvents: Array.isArray(events) ? events.length : 0,
      uniqueFixtures: records.length,
      registered: 0,
      duplicates,
      rejected,
      failed: 0,
      storageWrites: 0,
      batchShards: 0,
    };
  }

  const batchHash = sha256(stableJson(newRecords));
  const batch = {
    schemaVersion: 1,
    recordType: "match_fixture_batch",
    immutable: true,
    batchHash,
    createdAt: isoUtc(nowMs),
    recordCount: newRecords.length,
    records: newRecords,
  };
  let registered = 0, failed = 0;
  try {
    const status = await persistImmutable(storage, matchRegistryBatchPath(batchHash), batch);
    if (status === "registered") registered = newRecords.length;
  } catch (_) {
    failed = newRecords.length;
  }
  return {
    status: failed || rejected ? "partial" : "completed",
    inputEvents: Array.isArray(events) ? events.length : 0,
    uniqueFixtures: records.length,
    newlyDiscoveredFixtures: newRecords.length,
    registered,
    duplicates,
    rejected,
    failed,
    storageWrites: registered ? 1 : 0,
    batchShards: registered ? 1 : 0,
    batchHash: registered ? batchHash : null,
  };
}

async function registerQuotes(storage, rows, nowMs) {
  let duplicates = 0, rejected = 0, failed = 0, validated = 0;
  const recordsByHash = new Map();

  for (const row of rows || []) {
    const captureMs = parseZonedTime(row.checkedAt || "");
    const kickoffMs = parseZonedTime(row.commenceTime || "");
    if (captureMs === null || kickoffMs === null || captureMs > nowMs || captureMs >= kickoffMs) { rejected++; continue; }
    if (!LEAGUE_IDS[row.sportKey]) { rejected++; continue; }
    const selectionLabel = normTeam(row.selection);
    const selectionCode = selectionLabel === normTeam(row.home) ? "home" :
      selectionLabel === normTeam(row.away) ? "away" :
      ["draw", "tie", "the draw"].includes(selectionLabel) ? "draw" : null;
    if (!selectionCode) { rejected++; continue; }
    const quotes = Array.isArray(row.quoteSet) && row.quoteSet.length ? row.quoteSet : [];
    for (const quote of quotes) {
      const quoteMs = parseZonedTime(quote.updatedAt || "");
      const odds = Number(quote.odds);
      if (quoteMs === null || quoteMs > captureMs || quoteMs >= kickoffMs || captureMs - quoteMs > MAX_QUOTE_AGE_MS || !(odds > 1) || !quote.book) {
        rejected++; continue;
      }
      const id = canonicalEventId(row);
      const record = {
        schemaVersion: 1,
        recordType: "odds_snapshot",
        canonicalEventId: id,
        providerEventId: String(row.eventId),
        sportKey: row.sportKey,
        market: row.market || "h2h",
        selection: selectionCode,
        selectionLabel: row.selection,
        bookmaker: String(quote.book),
        decimalOdds: odds,
        quoteUpdatedAt: isoUtc(quoteMs),
        capturedAt: isoUtc(captureMs),
        kickoffUtc: isoUtc(kickoffMs),
        source: "The Odds API",
        independentModelInput: false,
      };
      validated++;
      recordsByHash.set(sha256(stableJson(record)), record);
    }
  }

  const records = [...recordsByHash.entries()]
    .sort(([left], [right]) => left.localeCompare(right))
    .map(([, record]) => record);
  duplicates += validated - records.length;
  if (records.length === 0) {
    return { registered: 0, duplicates, rejected, failed, storageWrites: 0, batchShards: 0 };
  }

  // Store the whole scan as one immutable, content-addressed shard instead
  // of spending one Hobby advanced operation for every bookmaker quote.
  const batchHash = sha256(stableJson(records));
  const batch = {
    schemaVersion: 1,
    recordType: "odds_snapshot_batch",
    immutable: true,
    batchHash,
    recordCount: records.length,
    records,
  };
  const path = `${QUOTE_PREFIX}/batches/${batchHash}.json`;
  let registered = 0;
  try {
    const status = await persistImmutable(storage, path, batch);
    if (status === "registered") registered = records.length;
    else duplicates += records.length;
  } catch (_) {
    failed = records.length;
  }
  return {
    registered,
    duplicates,
    rejected,
    failed,
    storageWrites: 1,
    batchShards: 1,
  };
}

async function listAllStoragePaths(storage, prefix) {
  const paths = [];
  const seen = new Set();
  let cursor = 0;
  for (let pageNumber = 0; pageNumber < 10000; pageNumber++) {
    const page = await storage.list({ prefix, limit: 1000, cursor, mode: "expanded" });
    for (const item of page.blobs || []) if (item.pathname) paths.push(item.pathname);
    if (!page.hasMore) return paths;
    const next = Number(page.cursor);
    if (!Number.isInteger(next) || next <= cursor || seen.has(next)) throw new Error("Invalid or repeating PostgreSQL journal pagination cursor");
    seen.add(next);
    cursor = next;
  }
  throw new Error("PostgreSQL journal pagination exceeded the safety page limit");
}

async function settleExistingForecasts(storage, results, nowMs) {
  const [forecastPaths, settlementPaths] = await Promise.all([
    listAllStoragePaths(storage, `${FORECAST_PREFIX}/`),
    listAllStoragePaths(storage, `${SETTLEMENT_PREFIX}/`),
  ]);
  const settledPathSet = new Set(settlementPaths);
  const unsettledPaths = forecastPaths.filter((path) => {
    const filename = path.split("/").pop();
    const expectedSettlementPath = `${SETTLEMENT_PREFIX}/${filename}`;
    return !settledPathSet.has(expectedSettlementPath);
  });
  let settled = 0, duplicates = forecastPaths.length - unsettledPaths.length, pending = 0, failed = 0;
  for (let offset = 0; offset < unsettledPaths.length; offset += 10) {
    const chunk = unsettledPaths.slice(offset, offset + 10);
    const forecasts = await Promise.all(chunk.map(async (path) => {
      try { return { path, record: await readStoredJson(storage, path) }; }
      catch (_) { return { path, record: null, failed: true }; }
    }));
    for (const item of forecasts) {
      const forecast = item.record;
      if (item.failed) { failed++; continue; }
      if (!forecast || forecast.recordType !== "independent_model_forecast" || forecast.modelVersion !== MODEL_VERSION) continue;
      const settlePath = settlementPath(forecast.canonicalEventId);
      if (settlePath !== `${SETTLEMENT_PREFIX}/${item.path.split("/").pop()}`) { failed++; continue; }
      const result = results?.[String(forecast.providerEventId || "")];
      if (!result?.completed || !Array.isArray(result.scores)) { pending++; continue; }
      const kickoffMs = parseZonedTime(forecast.kickoffUtc);
      const resultKickoffMs = parseZonedTime(result.commenceTime || "");
      const checkedMs = parseZonedTime(result.checkedAt || "");
      if (kickoffMs === null || resultKickoffMs !== kickoffMs || checkedMs === null || checkedMs < kickoffMs || checkedMs > nowMs) { pending++; continue; }
      const home = result.scores.find((score) => normTeam(score.name) === normTeam(forecast.home));
      const away = result.scores.find((score) => normTeam(score.name) === normTeam(forecast.away));
      if (!home || !away) { pending++; continue; }
      const homeGoals = Number(home.score), awayGoals = Number(away.score);
      if (!Number.isInteger(homeGoals) || !Number.isInteger(awayGoals) || homeGoals < 0 || awayGoals < 0) { pending++; continue; }
      const outcome = homeGoals > awayGoals ? "home" : homeGoals < awayGoals ? "away" : "draw";
      const settlement = {
        schemaVersion: 1,
        recordType: "forecast_settlement",
        canonicalEventId: forecast.canonicalEventId,
        modelVersion: forecast.modelVersion,
        weightsSha256: forecast.weightsSha256,
        forecastPath: item.path,
        kickoffUtc: forecast.kickoffUtc,
        settledAt: isoUtc(checkedMs),
        finalScore: { home: homeGoals, away: awayGoals },
        outcome,
        source: result.source || "The Odds API Scores",
        verified: true,
      };
      try {
        const status = await persistImmutable(storage, settlePath, settlement);
        if (status === "registered") settled++; else duplicates++;
      } catch (_) { failed++; }
    }
  }
  return { settled, duplicates, pending, failed, forecastsScanned: forecastPaths.length, unsettledForecasts: unsettledPaths.length };
}

function defaultStorage() { return createQbaForecastStorage(); }

export async function registerIndependentForecasts({ events = [], candidates = [], historicalResults = {}, scannedQuotes = [], now = new Date().toISOString(), storage: suppliedStorage, modelLoader = loadFrozenQuantBetModel } = {}) {
  const storage = suppliedStorage || defaultStorage();
  const nowMs = parseZonedTime(now);
  if (nowMs === null) throw new TypeError("Forecast publication time must include an explicit timezone");
  const matchRegistry = await registerMatchFixtures({ events, now, storage });
  const quotes = await registerQuotes(storage, scannedQuotes, nowMs);
  const uniqueEvents = buildEventIndex(events);
  const futureFootball = uniqueEvents.filter((event) => LEAGUE_IDS[event.sportKey] && parseZonedTime(event.commenceTime) !== null && parseZonedTime(event.commenceTime) > nowMs);
  const publishableWindow = futureFootball.filter((event) => parseZonedTime(event.commenceTime) - 26 * 60 * 60 * 1000 <= nowMs);
  let model = null;
  const earlyWindow = futureFootball.filter((event) => parseZonedTime(event.commenceTime) - 26 * 60 * 60 * 1000 > nowMs);
  const summary = { modelVersion: MODEL_VERSION, matchRegistry, scannedEvents: uniqueEvents.length, eligibleFootballEvents: futureFootball.length,
    publishableWindowEvents: publishableWindow.length, waitingForFeatureCutoff: earlyWindow.length,
    earlyForecasts: { eligible: earlyWindow.length, published: 0, duplicates: 0, abstained: 0, failed: 0 },
    published: 0, duplicates: 0, abstained: 0, rejected: 0, failed: 0, quotes, settlements: null };
  // The user's frozen model fingerprint is the release gate. This applies only
  // to the production loader; tests may inject an explicitly isolated fixture model.
  if (modelLoader === loadFrozenQuantBetModel && !matchesRequiredFrozenWeights(MODEL_WEIGHTS_SHA256)) {
    summary.status = "blocked_model_identity";
    summary.modelIdentity = {
      verified: false,
      requiredWeightsSha256: REQUIRED_FROZEN_WEIGHTS_SHA256,
      requiredWeightsSha256Prefix: REQUIRED_FROZEN_WEIGHTS_SHA256_PREFIX,
      configuredWeightsSha256: MODEL_WEIGHTS_SHA256,
    };
    summary.abstained = publishableWindow.length;
    summary.settlements = await settleExistingForecasts(storage, historicalResults, nowMs);
    return summary;
  }
  if (futureFootball.length) model = await modelLoader();
  const liveHistory = model ? historyFromResults(historicalResults, nowMs, model.runtime.maps) : [];
  const history = model ? combineHistory(model.trainingHistory, liveHistory) : [];
  // Preliminary forecasts use only information observable at this run's timestamp.
  // They are stored separately and never replace the official T-26h forecast.
  for (const event of earlyWindow) {
    if (!model) { summary.earlyForecasts.abstained++; continue; }
    const kickoffMs = parseZonedTime(event.commenceTime);
    const leagueId = LEAGUE_IDS[event.sportKey];
    const home = resolveTeam(event.home, model.runtime.maps);
    const away = resolveTeam(event.away, model.runtime.maps);
    if (!home || !away || home === away) { summary.earlyForecasts.abstained++; continue; }
    const features = buildQuantBetFeatures(history, home, away, leagueId, nowMs);
    const prediction = inferQuantBetProbabilities(model, home, away, leagueId, features);
    if (prediction.status !== "predicted" || !validProbabilities(prediction.probabilities)) { summary.earlyForecasts.abstained++; continue; }
    const id = canonicalEventId(event);
    const featureSnapshot = {
      schemaVersion: 1,
      featureVersion: "quantbet-native-last5-asof-now-preliminary-v1",
      canonicalEventId: id,
      kickoffUtc: isoUtc(kickoffMs),
      homeModelTeam: home,
      awayModelTeam: away,
      leagueId,
      history: features.usedHistory,
      trainingDataSha256: model.metadata.trainingDataSha256,
      featureAsOf: isoUtc(nowMs),
      features,
    };
    const persistedFeatureSnapshot = JSON.parse(JSON.stringify(featureSnapshot));
    const featureSnapshotSha256 = sha256(stableJson(persistedFeatureSnapshot));
    const preliminary = {
      schemaVersion: 1,
      recordType: "independent_model_early_forecast",
      status: "preliminary",
      preliminary: true,
      notOfficialForecast: true,
      immutable: true,
      canonicalEventId: id,
      provider: String(event.provider || "the-odds-api"),
      providerEventId: String(event.providerEventId || event.eventId),
      providerSourceCommit: event.providerSourceCommit || null,
      providerSourceCheckedAt: event.providerSourceCheckedAt || null,
      sportKey: event.sportKey,
      competition: event.sportTitle || event.sportKey,
      home: event.home,
      away: event.away,
      kickoffUtc: isoUtc(kickoffMs),
      forecastedAt: isoUtc(nowMs),
      modelVersion: MODEL_VERSION,
      modelSourceCommit: model.metadata.sourceCommit,
      modelVendoredCommit: model.metadata.vendoredSourceCommit,
      weightsSha256: model.metadata.weightsSha256,
      mappingsSha256: model.metadata.mappingsSha256,
      runtimeSha256: model.metadata.runtimeSha256,
      supportSha256: model.metadata.supportSha256,
      trainingDataSha256: model.metadata.trainingDataSha256,
      probabilities: prediction.probabilities,
      featureSnapshotSha256,
      featureSnapshot: persistedFeatureSnapshot,
      featureVersion: persistedFeatureSnapshot.featureVersion,
      homeHistoryMatches: features.homeHistoryCount,
      awayHistoryMatches: features.awayHistoryCount,
      probabilitySource: "QuantBet native frozen SuperSoccerNet; preliminary snapshot using information available at forecastedAt; bookmaker prices are not model inputs",
      paperOnly: true,
      realMoneyExecution: false,
    };
    try {
      const status = await persistImmutable(storage, `${EARLY_FORECAST_PREFIX}/${eventHash(id)}.json`, preliminary);
      if (status === "registered") summary.earlyForecasts.published++; else summary.earlyForecasts.duplicates++;
    } catch (_) { summary.earlyForecasts.failed++; }
  }
  for (const event of futureFootball) {
    const kickoffMs = parseZonedTime(event.commenceTime);
    if (kickoffMs === null || nowMs >= kickoffMs) { summary.rejected++; continue; }
    const featureAsOfMs = kickoffMs - 26 * 60 * 60 * 1000;
    if (featureAsOfMs > nowMs) continue;
    if (!model) { summary.abstained++; continue; }
    const leagueId = LEAGUE_IDS[event.sportKey];
    const home = resolveTeam(event.home, model.runtime.maps);
    const away = resolveTeam(event.away, model.runtime.maps);
    if (!home || !away || home === away) { summary.abstained++; continue; }
    const features = buildQuantBetFeatures(history, home, away, leagueId, featureAsOfMs);
    const prediction = inferQuantBetProbabilities(model, home, away, leagueId, features);
    if (prediction.status !== "predicted" || !validProbabilities(prediction.probabilities)) { summary.abstained++; continue; }
    const id = canonicalEventId(event);
    const featureSnapshot = {
      schemaVersion: 1,
      featureVersion: "quantbet-native-last5-cutoff-26h-v1",
      canonicalEventId: id,
      kickoffUtc: isoUtc(kickoffMs),
      homeModelTeam: home,
      awayModelTeam: away,
      leagueId,
      history: features.usedHistory,
      trainingDataSha256: model.metadata.trainingDataSha256,
      featureAsOf: isoUtc(featureAsOfMs),
      features,
    };
    const persistedFeatureSnapshot = JSON.parse(JSON.stringify(featureSnapshot));
    const featureSnapshotSha256 = sha256(stableJson(persistedFeatureSnapshot));
    const forecast = {
      schemaVersion: 1,
      recordType: "independent_model_forecast",
      status: "published",
      immutable: true,
      canonicalEventId: id,
      provider: String(event.provider || "the-odds-api"),
      providerEventId: String(event.providerEventId || event.eventId),
      providerSourceCommit: event.providerSourceCommit || null,
      providerSourceCheckedAt: event.providerSourceCheckedAt || null,
      sportKey: event.sportKey,
      competition: event.sportTitle || event.sportKey,
      home: event.home,
      away: event.away,
      kickoffUtc: isoUtc(kickoffMs),
      publishedAt: isoUtc(nowMs),
      modelVersion: MODEL_VERSION,
      modelSourceCommit: model.metadata.sourceCommit,
      modelVendoredCommit: model.metadata.vendoredSourceCommit,
      weightsSha256: model.metadata.weightsSha256,
      mappingsSha256: model.metadata.mappingsSha256,
      runtimeSha256: model.metadata.runtimeSha256,
      supportSha256: model.metadata.supportSha256,
      trainingDataSha256: model.metadata.trainingDataSha256,
      probabilities: prediction.probabilities,
      featureSnapshotSha256,
      featureSnapshot: persistedFeatureSnapshot,
      featureVersion: persistedFeatureSnapshot.featureVersion,
      homeHistoryMatches: features.homeHistoryCount,
      awayHistoryMatches: features.awayHistoryCount,
      probabilitySource: "QuantBet native frozen SuperSoccerNet; bookmaker prices are not model inputs",
      paperOnly: true,
      realMoneyExecution: false,
    };
    try {
      const status = await persistImmutable(storage, forecastPath(id), forecast);
      if (status === "registered") summary.published++; else summary.duplicates++;
    } catch (_) { summary.failed++; }
  }
  summary.settlements = await settleExistingForecasts(storage, historicalResults, nowMs);
  return summary;
}

export const _test = Object.freeze({
  canonicalEventId,
  buildEventIndex,
  forecastPath,
  settlementPath,
  eventHash,
  historyFromResults,
  parseTrainingCsv,
  combineHistory,
  parseZonedTime,
  normTeam,
  resolveTeam,
  matchesRequiredFrozenWeights,
  stableJson,
  hashStableJson: (value) => sha256(stableJson(value)),
  persistImmutable,
  matchRegistryBatchPath,
  registerMatchFixtures,
  registerQuotes,
});
