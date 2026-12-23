import test from "node:test";
import assert from "node:assert/strict";
import { exportLedgerPage, isAuthorizedLedgerExport } from "../lib/forecast-export.js";

function memoryStorage(records, hasMore = false, cursor = null) {
  return {
    async list(args) {
      assert.equal(args.mode, "expanded");
      return { blobs: records.map((_, i) => ({ pathname: `item-${i}.json` })), hasMore, cursor };
    },
    async get(pathname) {
      const index = Number(pathname.match(/item-(\d+)/)[1]);
      return { data: records[index] };
    },
  };
}

test("export supports only the three fixed ledger kinds", async () => {
  await assert.rejects(() => exportLedgerPage({ kind: "../agents-state" }), /kind must be/);
});

test("export reads records under fixed prefixes and returns pagination metadata", async () => {
  const records = [{ recordType: "independent_model_forecast" }, { recordType: "independent_model_forecast" }];
  const result = await exportLedgerPage({ kind: "forecasts", limit: 1000, storage: memoryStorage(records, true, "next-token") });
  assert.equal(result.count, 2);
  assert.deepEqual(result.records, records);
  assert.equal(result.hasMore, true);
  assert.equal(result.cursor, "next-token");
  assert.match(result.immutablePrefix, /^forecast-ledger\/v1\//);
});


test("private export authorization requires the exact Bearer CRON_SECRET", () => {
  assert.equal(isAuthorizedLedgerExport({ headers: {} }, "top-secret"), false);
  assert.equal(isAuthorizedLedgerExport({ headers: { authorization: "Bearer wrong" } }, "top-secret"), false);
  assert.equal(isAuthorizedLedgerExport({ headers: { authorization: "Bearer top-secret" } }, "top-secret"), true);
  assert.equal(isAuthorizedLedgerExport({ headers: { authorization: "Bearer top-secret" } }, ""), false);
});

test("matches export flattens immutable fixture batches", async () => {
  const fixtures = [
    { recordType: "match_fixture", canonicalEventId: "the-odds-api:soccer_epl:1", home: "A", away: "B" },
    { recordType: "match_fixture", canonicalEventId: "the-odds-api:basketball_nba:2", home: "C", away: "D" },
  ];
  const result = await exportLedgerPage({
    kind: "matches",
    storage: memoryStorage([{ recordType: "match_fixture_batch", records: fixtures }]),
  });
  assert.equal(result.count, 2);
  assert.deepEqual(
    result.records.map(record => record.canonicalEventId),
    fixtures.map(record => record.canonicalEventId).sort(),
  );
  assert.equal(result.immutablePrefix, "match-registry/v1/batches/");
});
