import test from "node:test";
import assert from "node:assert/strict";
import { canScout, canCollectResults, MAX_SCOUT_SPORTS_PER_RUN } from "../lib/scout-quota.js";

test("Scout stops at eight requests while ResultCollector retains four", () => {
  assert.equal(canScout({ daily: { calls: 7 } }), true);
  assert.equal(canScout({ daily: { calls: 8 } }), false);
  assert.equal(canCollectResults({ daily: { calls: 8 } }), true);
  assert.equal(canCollectResults({ daily: { calls: 11 } }), true);
  assert.equal(canCollectResults({ daily: { calls: 12 } }), false);
});

test("low remaining quota pauses Scout but does not block result collection", () => {
  const state = { daily: { calls: 9 }, quotaStop: true };
  assert.equal(canScout(state), false);
  assert.equal(canCollectResults(state), true);
});

test("Scout scans one sport per scheduled run to spread its daily allowance", () => {
  assert.equal(MAX_SCOUT_SPORTS_PER_RUN, 1);
});
