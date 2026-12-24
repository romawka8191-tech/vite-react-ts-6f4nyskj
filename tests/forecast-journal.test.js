import test from "node:test";
import assert from "node:assert/strict";
import {
  MODEL_VERSION,
  MODEL_WEIGHTS_SHA256,
  buildQuantBetFeatures,
  parseTrainingCsv,
  inferQuantBetProbabilities,
  registerIndependentForecasts,
  registerMatchFixtures,
  _test,
} from "../lib/forecast-journal.js";

class MemoryBlob {
  constructor() { this.rows = new Map(); }
  async put(path, body, options) {
    assert.equal(options.access, "private");
    assert.equal(options.addRandomSuffix, false);
    assert.equal(options.allowOverwrite, false);
    if (this.rows.has(path)) throw new Error("blob_already_exists");
    this.rows.set(path, JSON.parse(body));
  }
  async get(path) {
    return this.rows.has(path) ? { data: this.rows.get(path) } : null;
  }
  async list({ prefix }) {
    return {
      blobs: [...this.rows.keys()].filter((path) => path.startsWith(prefix)).map((pathname) => ({ pathname })),
      hasMore: false,
      cursor: null,
    };
  }
}

function zeros(rows, columns) { return Array.from({ length: rows }, () => Array(columns).fill(0)); }
function fakeModel() {
  const maps = {
    teams: { Alpha: 0, Beta: 1 },
    leagues: { "39": 0 },
    scaler_mean: [0, 0, 0, 0],
    scaler_scale: [1, 1, 1, 1],
    temperature: 1,
  };
  const weights = {
    "team_embed.weight": zeros(2, 16),
    "league_embed.weight": zeros(1, 4),
    "lstm.weight_ih_l0": zeros(64, 4),
    "lstm.weight_hh_l0": zeros(64, 16),
    "lstm.bias_ih_l0": Array(64).fill(0),
    "lstm.bias_hh_l0": Array(64).fill(0),
    "fc_layers.0.weight": zeros(128, 58),
    "fc_layers.0.bias": Array(128).fill(0),
    "fc_layers.1.running_mean": Array(128).fill(0),
    "fc_layers.1.running_var": Array(128).fill(1),
    "fc_layers.1.weight": Array(128).fill(1),
    "fc_layers.1.bias": Array(128).fill(0),
    "fc_layers.4.weight": zeros(64, 128),
    "fc_layers.4.bias": Array(64).fill(0),
    "fc_layers.5.running_mean": Array(64).fill(0),
    "fc_layers.5.running_var": Array(64).fill(1),
    "fc_layers.5.weight": Array(64).fill(1),
    "fc_layers.5.bias": Array(64).fill(0),
    "fc_layers.8.weight": zeros(3, 64),
    "fc_layers.8.bias": Array(3).fill(0),
  };
  return {
    runtime: { maps, weights },
    trainingHistory: [],
    support: { teams: { Alpha: { count: 20 }, Beta: { count: 18 } } },
    metadata: {
      sourceCommit: "a0c232493f9946d1795cca8af1bf8eff89180172",
      vendoredSourceCommit: "e88528ccb39e273983158df9d2e8eeae228b6c61",
      weightsSha256: MODEL_WEIGHTS_SHA256,
      mappingsSha256: "3dae26990a2dd7f9d1e1949c4dc0a4af3f68a648ccb45453e6e5731d24fb7778",
      runtimeSha256: "ff5e87efc1bca9ef8ee2a38bccf1e097ea7012eae9cae0ed35cdc7bcefd319fd",
      supportSha256: "8441ea8b4ad74fbe5b376f52e76ab467b3e39d0c754a76212548d2faeaf7173b",
    },
  };
}

const event = {
  eventId: "fixture-123", sportKey: "soccer_epl", sportTitle: "Premier League",
  home: "Alpha", away: "Beta", commenceTime: "2026-12-25T10:00:00Z",
};
const historicalResults = Object.fromEntries(Array.from({ length: 5 }, (_, index) => {
  const day = 16 + index;
  const id = `old${index + 1}`;
  return [id, {
    eventId: id, sportKey: "soccer_epl", home: "Alpha", away: "Beta",
    commenceTime: `2026-12-${day}T15:00:00Z`, checkedAt: `2026-12-${day}T20:00:00Z`,
    completed: true, scores: [{ name: "Alpha", score: 2 }, { name: "Beta", score: 1 }], source: "The Odds API Scores",
  }];
}));


test("match registry records all discovered fixtures regardless of model support or kickoff window", async () => {
  const storage = new MemoryBlob();
  const fixtures = [
    { ...event, eventId: "supported-future", commenceTime: "2026-12-26T10:00:00Z", firstObservedAt: "2026-12-23T08:00:00Z" },
    { ...event, eventId: "unsupported-sport", sportKey: "basketball_nba", sportTitle: "NBA", commenceTime: "2026-12-24T10:00:00Z" },
    { ...event, eventId: "already-started", commenceTime: "2026-12-20T10:00:00Z" },
  ];
  const first = await registerMatchFixtures({ events: fixtures, now: "2026-12-23T10:00:00Z", storage });
  assert.equal(first.uniqueFixtures, 3);
  assert.equal(first.registered, 3);
  assert.equal(first.failed, 0);
  assert.equal(first.batchShards, 1);

  const path = [...storage.rows.keys()].find(key => key.startsWith("match-registry/v1/batches/"));
  const batch = storage.rows.get(path);
  assert.equal(batch.recordType, "match_fixture_batch");
  assert.equal(batch.records.length, 3);
  const unsupported = batch.records.find(row => row.canonicalEventId.endsWith("basketball_nba:unsupported-sport"));
  const past = batch.records.find(row => row.canonicalEventId.endsWith("already-started"));
  assert.equal(unsupported.modelEligibility.competitionSupported, false);
  assert.equal(unsupported.modelEligibility.stageAtFirstObservation, "outside_frozen_model_competition_scope");
  assert.equal(past.modelEligibility.stageAtFirstObservation, "kickoff_reached_or_past");

  const second = await registerMatchFixtures({
    events: [...fixtures, { ...event, eventId: "new-fixture", commenceTime: "2026-12-27T10:00:00Z" }],
    now: "2026-12-23T11:00:00Z",
    storage,
  });
  assert.equal(second.uniqueFixtures, 4);
  assert.equal(second.registered, 1);
  assert.equal(second.duplicates, 3);
  assert.equal(second.batchShards, 1);
});

test("production model fingerprint is pinned to the exact user-frozen PIT checkpoint", () => {
  assert.equal(MODEL_WEIGHTS_SHA256, "7793f1ff115925238d5c97aaf5d8adb08491ba0af84582a5133649f280e17cf2");
  assert.equal(_test.matchesRequiredFrozenWeights(MODEL_WEIGHTS_SHA256), true);
  assert.equal(_test.matchesRequiredFrozenWeights("7793f1ff" + "a".repeat(56)), false);
  assert.equal(_test.matchesRequiredFrozenWeights("0b10b74ad3c4abdc03cbcc62a669030e7fe18f8c748c03912dfffd4a3e731f29"), false);
});

test("canonical event identifiers and deterministic storage paths are stable", () => {
  const id = _test.canonicalEventId(event);
  assert.equal(id, "the-odds-api:soccer_epl:fixture-123");
  assert.match(_test.forecastPath(id), new RegExp(`^forecast-ledger/v1/${MODEL_VERSION}/[a-f0-9]{48}\\.json$`));
  assert.match(_test.settlementPath(id), /^forecast-settlements\/v1\//);
});

test("open-matchday event IDs use an independent provider namespace", () => {
  const sourceEvent = { ...event, provider: "open-matchday", providerEventId: "omd-abc" };
  assert.equal(_test.canonicalEventId(sourceEvent), "open-matchday:soccer_epl:fixture-123");
});

test("forecast event indexing preserves OpenMatchday provider provenance", () => {
  const sourceEvent = {
    ...event,
    provider: "open-matchday",
    providerEventId: "omd-abc",
    providerSourceCommit: "a".repeat(40),
    providerSourceCheckedAt: "2026-12-23T05:38:15Z",
  };
  const indexed = _test.buildEventIndex([sourceEvent])[0];
  assert.equal(_test.canonicalEventId(indexed), "open-matchday:soccer_epl:fixture-123");
  assert.equal(indexed.providerEventId, "omd-abc");
  assert.equal(indexed.providerSourceCommit, "a".repeat(40));
  assert.equal(indexed.providerSourceCheckedAt, "2026-12-23T05:38:15Z");
});

test("feature snapshots match native T-26h cutoff and exclude late-checked results", () => {
  const history = Array.from({ length: 5 }, (_, index) => ({
    leagueId: "39", kickoffMs: Date.parse(`2026-12-${19 + index}T15:00:00Z`),
    home: "Alpha", away: "Beta", homeGoals: 2, awayGoals: 1,
  }));
  history.push({
    leagueId: "39", kickoffMs: Date.parse("2026-12-22T12:00:00Z"),
    checkedAt: "2026-12-24T01:00:00Z", home: "Alpha", away: "Beta", homeGoals: 9, awayGoals: 0,
  });
  const features = buildQuantBetFeatures(history, "Alpha", "Beta", "39", Date.parse("2026-12-24T00:00:00Z"));
  assert.equal(features.homeHistoryCount, 5);
  assert.equal(features.awayHistoryCount, 5);
  assert.equal(features.sequence.length, 5);
  assert.deepEqual(features.sequence[4], [2, 1, 1, 2]);
  assert.equal(features.raw[0], 15);
  assert.equal(features.raw[2], 1);
});


test("training CSV loader keeps only checksum-verified model competitions and mapped teams", () => {
  const csv = "date,league_id,home_team,away_team,home_goals,away_goals\n2026-01-01 12:00:00+00:00,39,Alpha,Beta,2,1\n2026-01-02 12:00:00+00:00,999,Alpha,Beta,0,0\n";
  const history = parseTrainingCsv(csv, fakeModel().runtime.maps);
  assert.equal(history.length, 1);
  assert.equal(history[0].leagueId, "39");
  assert.equal(history[0].home, "Alpha");
});

test("pinned open-matchday results enter history only after their published commit time", () => {
  const published = "2026-12-22T17:54:16Z";
  const result = {
    eventId: "omd-result-1", sportKey: "soccer_epl", home: "Alpha", away: "Beta",
    commenceTime: "2026-12-21T19:00:00Z", checkedAt: published,
    completed: true, scores: [{ name: "Alpha", score: "2" }, { name: "Beta", score: "1" }],
    source: "oladeeayo/open-matchday@commit-sha",
  };
  const mappings = { teams: { Alpha: 0, Beta: 1 }, leagues: { "39": 0 } };
  const beforePublication = _test.historyFromResults({ one: result }, Date.parse("2026-12-22T17:00:00Z"), mappings);
  const afterPublication = _test.historyFromResults({ one: result }, Date.parse("2026-12-23T00:00:00Z"), mappings);
  assert.equal(beforePublication.length, 0);
  assert.equal(afterPublication.length, 1);
  assert.equal(afterPublication[0].checkedAt, "2026-12-22T17:54:16.000Z");
  assert.equal(afterPublication[0].source, "oladeeayo/open-matchday@commit-sha");
});

test("frozen inference returns a valid 1X2 vector and abstains on unsupported teams", () => {
  const model = fakeModel();
  const features = buildQuantBetFeatures(Array.from({ length: 5 }, (_, index) => ({
    leagueId: "39", kickoffMs: Date.parse(`2026-12-${19 + index}T15:00:00Z`),
    home: "Alpha", away: "Beta", homeGoals: 2, awayGoals: 1,
  })), "Alpha", "Beta", "39", Date.parse("2026-12-24T00:00:00Z"));
  const output = inferQuantBetProbabilities(model, "Alpha", "Beta", "39", features);
  assert.equal(output.status, "predicted");
  assert.ok(Math.abs(output.probabilities.home - 1 / 3) < 1e-12);
  assert.equal(inferQuantBetProbabilities(model, "Unknown", "Beta", "39", features).reason, "unsupported_team");
  assert.equal(inferQuantBetProbabilities(model, "Alpha", "Beta", "999", features).reason, "unsupported_competition");
  const shortHistory = buildQuantBetFeatures([
    { leagueId: "39", kickoffMs: Date.parse("2026-12-20T15:00:00Z"), home: "Alpha", away: "Beta", homeGoals: 2, awayGoals: 1 },
  ], "Alpha", "Beta", "39", Date.parse("2026-12-24T00:00:00Z"));
  assert.equal(inferQuantBetProbabilities(model, "Alpha", "Beta", "39", shortHistory).reason, "fewer_than_five_prior_matches");
});


test("production registrar accepts the verified frozen checkpoint identity before the T-26h window", async () => {
  const storage = new MemoryBlob();
  const futureEvent = { ...event, commenceTime: "2026-12-26T00:00:00Z" };
  const result = await registerIndependentForecasts({
    events: [futureEvent],
    now: "2026-12-24T10:00:00Z",
    storage,
  });
  assert.notEqual(result.status, "blocked_model_identity");
  assert.equal(result.published, 0);
  assert.equal(result.waitingForFeatureCutoff, 1);
});

test("pre-T-26h events may get a separate preliminary snapshot but never an official forecast", async () => {
  const storage = new MemoryBlob();
  let modelLoaded = false;
  const laterEvent = { ...event, commenceTime: "2026-12-26T00:00:00Z" };
  const result = await registerIndependentForecasts({
    events: [laterEvent],
    historicalResults,
    now: "2026-12-24T10:00:00Z",
    storage,
    modelLoader: async () => { modelLoaded = true; return fakeModel(); },
  });
  assert.equal(modelLoaded, true);
  assert.equal(result.waitingForFeatureCutoff, 1);
  assert.equal(result.earlyForecasts.eligible, 1);
  assert.equal(result.earlyForecasts.published, 1);
  assert.equal(result.published, 0);
  assert.ok([...storage.rows.values()].some((record) => record.recordType === "independent_model_early_forecast"));
  assert.ok([...storage.rows.values()].every((record) => record.recordType !== "independent_model_forecast"));
});

test("two concurrent immutable writes produce one registration and one duplicate", async () => {
  const storage = new MemoryBlob();
  const id = _test.canonicalEventId(event);
  const path = _test.forecastPath(id);
  const record = { recordType: "independent_model_forecast", canonicalEventId: id, modelVersion: MODEL_VERSION };
  const results = await Promise.all([
    _test.persistImmutable(storage, path, record),
    _test.persistImmutable(storage, path, record),
  ]);
  assert.deepEqual(results.sort(), ["duplicate", "registered"]);
  assert.equal(storage.rows.size, 1);
});

test("forecast, odds and settlement records are separate and forecast is never overwritten", async () => {
  const storage = new MemoryBlob();
  const model = fakeModel();
  const args = {
    events: [event],
    candidates: [event],
    historicalResults,
    scannedQuotes: [{
      ...event, market: "h2h", selection: "Alpha", checkedAt: "2026-12-24T10:00:00Z",
      quoteSet: [{ book: "Book A", odds: 2.2, updatedAt: "2026-12-24T09:59:00Z" }],
    }],
    now: "2026-12-24T10:00:00Z",
    storage,
    modelLoader: async () => model,
  };
  const first = await registerIndependentForecasts(args);
  assert.equal(first.published, 1);
  assert.equal(first.quotes.registered, 1);
  assert.equal(first.settlements.pending, 1);
  const forecastPaths = [...storage.rows.keys()].filter((path) => path.startsWith("forecast-ledger/"));
  const quotePaths = [...storage.rows.keys()].filter((path) => path.startsWith("odds-snapshots/"));
  assert.equal(forecastPaths.length, 1);
  assert.equal(quotePaths.length, 1);
  const storedForecast = storage.rows.get(forecastPaths[0]);
  assert.equal(storedForecast.weightsSha256, MODEL_WEIGHTS_SHA256);
  assert.equal(storedForecast.featureSnapshotSha256, _test.hashStableJson(storedForecast.featureSnapshot));
  assert.equal(storedForecast.featureSnapshot.featureAsOf, "2026-12-24T08:00:00.000Z");
  assert.equal(storedForecast.probabilitySource.includes("bookmaker"), true);
  assert.equal(Object.hasOwn(storedForecast, "bestOdds"), false);

  const second = await registerIndependentForecasts({ ...args, scannedQuotes: [], now: "2026-12-24T10:15:00Z" });
  assert.equal(second.published, 0);
  assert.equal(second.duplicates, 1);
  assert.equal(storage.rows.get(forecastPaths[0]).publishedAt, "2026-12-24T10:00:00.000Z");
});

test("settlement is append-only and repeat processing is idempotent", async () => {
  const storage = new MemoryBlob();
  const model = fakeModel();
  await registerIndependentForecasts({ events: [event], candidates: [event], historicalResults,
    now: "2026-12-24T10:00:00Z", storage, modelLoader: async () => model });
  const completed = {
    "fixture-123": {
      eventId: "fixture-123", completed: true, source: "The Odds API Scores",
      home: "Alpha", away: "Beta", commenceTime: "2026-12-25T10:00:00Z", checkedAt: "2026-12-25T19:00:00Z",
      scores: [{ name: "Alpha", score: 3 }, { name: "Beta", score: 0 }],
    },
  };
  const first = await registerIndependentForecasts({ candidates: [], historicalResults: completed,
    now: "2026-12-25T20:00:00Z", storage, modelLoader: async () => model });
  assert.equal(first.settlements.settled, 1);
  const second = await registerIndependentForecasts({ candidates: [], historicalResults: completed,
    now: "2026-12-25T21:00:00Z", storage, modelLoader: async () => model });
  assert.equal(second.settlements.duplicates, 1);
  assert.equal([...storage.rows.keys()].filter((path) => path.startsWith("forecast-settlements/")).length, 1);
});
