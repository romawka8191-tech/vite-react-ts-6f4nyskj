import assert from "node:assert/strict";
import { test } from "node:test";
import { registerIndependentForecasts } from "./forecast-journal.js";

function createMemoryStorage() {
  const blobs = new Map();
  const putCalls = [];
  return {
    blobs,
    putCalls,
    async put(pathname, content, options) {
      putCalls.push({ pathname, options });
      if (blobs.has(pathname)) throw new Error("Blob already exists");
      blobs.set(pathname, JSON.parse(content));
      return { pathname };
    },
    async get(pathname) {
      return blobs.has(pathname) ? { json: blobs.get(pathname) } : null;
    },
    async list({ prefix }) {
      return {
        blobs: [...blobs.keys()]
          .filter((pathname) => pathname.startsWith(prefix))
          .map((pathname) => ({ pathname })),
        hasMore: false,
        cursor: null,
      };
    },
  };
}

function quoteRows() {
  const kickoff = "2026-12-24T12:00:00.000Z";
  const capturedAt = "2026-12-24T10:00:00.000Z";
  const quoteSet = [
    { book: "Book A", odds: 2.1, updatedAt: "2026-12-24T09:59:00.000Z" },
    { book: "Book B", odds: 2.05, updatedAt: "2026-12-24T09:58:00.000Z" },
  ];
  const common = {
    provider: "the-odds-api",
    eventId: "event-123",
    sportKey: "soccer_epl",
    home: "Home FC",
    away: "Away FC",
    commenceTime: kickoff,
    checkedAt: capturedAt,
    market: "h2h",
    quoteSet,
  };
  return [
    { ...common, selection: "Home FC" },
    { ...common, selection: "Away FC", quoteSet: [
      { book: "Book A", odds: 1.8, updatedAt: "2026-12-24T09:59:00.000Z" },
      { book: "Book B", odds: 1.85, updatedAt: "2026-12-24T09:58:00.000Z" },
    ] },
  ];
}

test("stores a scan's validated bookmaker prices in one immutable shard", async () => {
  const storage = createMemoryStorage();
  const result = await registerIndependentForecasts({
    events: [],
    scannedQuotes: quoteRows(),
    now: "2026-12-24T10:01:00.000Z",
    storage,
  });

  assert.equal(result.quotes.registered, 4);
  assert.equal(result.quotes.duplicates, 0);
  assert.equal(result.quotes.failed, 0);
  assert.equal(result.quotes.storageWrites, 1);
  assert.equal(result.quotes.batchShards, 1);
  assert.equal(storage.putCalls.length, 1);
  assert.equal(storage.blobs.size, 1);

  const [pathname, batch] = [...storage.blobs.entries()][0];
  assert.match(pathname, /^odds-snapshots\/v1\/batches\/[0-9a-f]{64}\.json$/);
  assert.equal(batch.recordType, "odds_snapshot_batch");
  assert.equal(batch.immutable, true);
  assert.equal(batch.recordCount, 4);
  assert.equal(batch.records.length, 4);
  assert.ok(batch.records.every((row) => row.recordType === "odds_snapshot"));
});

test("repeating the exact same scan does not create a second shard", async () => {
  const storage = createMemoryStorage();
  const args = {
    events: [],
    scannedQuotes: quoteRows(),
    now: "2026-12-24T10:01:00.000Z",
    storage,
  };

  const first = await registerIndependentForecasts(args);
  const second = await registerIndependentForecasts(args);

  assert.equal(first.quotes.registered, 4);
  assert.equal(second.quotes.registered, 0);
  assert.equal(second.quotes.duplicates, 4);
  assert.equal(second.quotes.storageWrites, 1);
  assert.equal(second.quotes.batchShards, 1);
  assert.equal(storage.putCalls.length, 2);
  assert.equal(storage.blobs.size, 1);
});

test("invalid or stale quote rows do not create empty shards", async () => {
  const storage = createMemoryStorage();
  const result = await registerIndependentForecasts({
    events: [],
    scannedQuotes: [{
      provider: "the-odds-api",
      eventId: "event-bad",
      sportKey: "soccer_epl",
      home: "Home FC",
      away: "Away FC",
      selection: "Home FC",
      commenceTime: "2026-12-24T10:00:00.000Z",
      checkedAt: "2026-12-24T10:01:00.000Z",
      quoteSet: [{ book: "Book A", odds: 2.1, updatedAt: "2026-12-24T10:00:00.000Z" }],
    }],
    now: "2026-12-24T10:02:00.000Z",
    storage,
  });

  assert.equal(result.quotes.registered, 0);
  assert.equal(result.quotes.storageWrites, 0);
  assert.equal(result.quotes.batchShards, 0);
  assert.equal(storage.putCalls.length, 0);
  assert.equal(storage.blobs.size, 0);
});

test("events before T-26h enter the separate preliminary stage, never the official ledger", async () => {
  const storage = createMemoryStorage();
  const result = await registerIndependentForecasts({
    events: [{
      provider: "the-odds-api",
      eventId: "early-event-1",
      sportKey: "soccer_epl",
      sportTitle: "Premier League",
      home: "Unknown Home",
      away: "Unknown Away",
      commenceTime: "2026-12-27T12:00:00.000Z",
    }],
    now: "2026-12-24T12:00:00.000Z",
    storage,
    modelLoader: async () => ({
      runtime: { maps: { teams: {}, leagues: {}, scaler_mean: [], scaler_scale: [] }, weights: {} },
      support: { teams: {} },
      trainingHistory: [],
      metadata: {
        trainingDataSha256: "test-training",
        weightsSha256: "test-weights",
        sourceCommit: "test-source",
        vendoredSourceCommit: "test-vendor",
        mappingsSha256: "test-mappings",
        runtimeSha256: "test-runtime",
        supportSha256: "test-support",
      },
    }),
  });

  assert.equal(result.publishableWindowEvents, 0);
  assert.equal(result.waitingForFeatureCutoff, 1);
  assert.equal(result.earlyForecasts.eligible, 1);
  assert.equal(result.earlyForecasts.abstained, 1);
  assert.equal(result.earlyForecasts.published, 0);
  assert.equal(result.published, 0);
  assert.ok([...storage.blobs.values()].every((record) => record.recordType !== "independent_model_forecast"));
});
