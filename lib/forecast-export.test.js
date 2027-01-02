import assert from "node:assert/strict";
import { test } from "node:test";
import { exportLedgerPage } from "./forecast-export.js";

test("flattens immutable odds batches and preserves legacy single-quote blobs", async () => {
  const batchRecords = [
    { recordType: "odds_snapshot", canonicalEventId: "event:home", selection: "home", decimalOdds: 2.1 },
    { recordType: "odds_snapshot", canonicalEventId: "event:away", selection: "away", decimalOdds: 1.8 },
  ];
  const stored = new Map([
    ["odds-snapshots/v1/batches/batch-1.json", {
      schemaVersion: 1,
      recordType: "odds_snapshot_batch",
      immutable: true,
      batchHash: "batch-1",
      recordCount: batchRecords.length,
      records: batchRecords,
    }],
    ["odds-snapshots/v1/legacy/quote-1.json", {
      recordType: "odds_snapshot",
      canonicalEventId: "legacy:event",
      selection: "draw",
      decimalOdds: 3.2,
    }],
  ]);
  const storage = {
    async list({ prefix, limit }) {
      return {
        blobs: [...stored.keys()]
          .filter((pathname) => pathname.startsWith(prefix))
          .slice(0, limit)
          .map((pathname) => ({ pathname })),
        hasMore: false,
        cursor: null,
      };
    },
    async get(pathname) {
      return stored.has(pathname) ? { json: stored.get(pathname) } : null;
    },
  };

  const page = await exportLedgerPage({ kind: "odds", limit: 50, storage });

  assert.equal(page.count, 3);
  assert.deepEqual(page.records, [...batchRecords, stored.get("odds-snapshots/v1/legacy/quote-1.json")]);
});

test("caps listing requests at Vercel Blob's supported 1000-record page size", async () => {
  let seenLimit = null;
  const storage = {
    async list({ limit }) {
      seenLimit = limit;
      return { blobs: [], hasMore: false, cursor: null };
    },
    async get() { return null; },
  };
  await exportLedgerPage({ kind: "odds", limit: 5000, storage });
  assert.equal(seenLimit, 1000);
});


test("limits concurrent immutable batch reads to two to protect the primary database", async () => {
  let active = 0;
  let maxActive = 0;
  const storage = {
    async list({ prefix, limit }) {
      return {
        blobs: Array.from({ length: 7 }, (_, index) => ({ pathname: `${prefix}batch-${index}.json` })).slice(0, limit),
        hasMore: false,
        cursor: null,
      };
    },
    async get() {
      active += 1;
      maxActive = Math.max(maxActive, active);
      await new Promise((resolve) => setTimeout(resolve, 2));
      active -= 1;
      return { json: { recordType: "odds_snapshot", canonicalEventId: "event", selection: "home" } };
    },
  };

  await exportLedgerPage({ kind: "odds", limit: 50, storage });
  assert.equal(maxActive, 2);
});
