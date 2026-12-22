import test from "node:test";
import assert from "node:assert/strict";
import handler, { exportLedgerPage } from "../api/forecast-export.js";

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


test("HTTP export route rejects requests without the protected CRON_SECRET", async () => {
  const previous = process.env.CRON_SECRET;
  delete process.env.CRON_SECRET;
  const req = { method: "GET", query: { kind: "forecasts" }, headers: {} };
  const response = {
    headers: {},
    statusCode: 200,
    body: null,
    setHeader(name, value) { this.headers[name] = value; },
    status(code) { this.statusCode = code; return this; },
    json(body) { this.body = body; return this; },
  };
  try {
    await handler(req, response);
    assert.equal(response.statusCode, 401);
    assert.equal(response.body.error, "Unauthorized");
  } finally {
    if (previous !== undefined) process.env.CRON_SECRET = previous;
  }
});
