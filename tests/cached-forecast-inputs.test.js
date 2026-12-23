import test from "node:test";
import assert from "node:assert/strict";
import { buildCachedForecastInputs } from "../lib/cached-forecast-inputs.js";

const base = {
  eventId: "epl-001",
  sportKey: "soccer_epl",
  sportTitle: "Premier League",
  home: "Arsenal",
  away: "Chelsea",
  commenceTime: "2026-12-25T15:00:00Z",
  market: "h2h",
  selection: "Arsenal",
  quoteHistory: [{
    checkedAt: "2026-12-22T20:00:00Z",
    quoteSet: [{ book: "Book A", odds: 2.1, updatedAt: "2026-12-22T19:59:00Z" }],
  }],
};

test("keeps every discovered fixture while restricting model quote inputs", () => {
  const result = buildCachedForecastInputs([
    base,
    { ...base, selection: "Chelsea" },
    { ...base, eventId: "finished", commenceTime: "2026-12-22T19:00:00Z" },
    { ...base, eventId: "other-sport", sportKey: "cricket_big_bash" },
    { ...base, eventId: "unknown-league", sportKey: "soccer_unknown" },
  ], "2026-12-22T20:10:00Z");

  assert.equal(result.events.length, 4);
  assert.deepEqual(new Set(result.events.map(event => event.eventId)), new Set(["epl-001", "finished", "other-sport", "unknown-league"]));
  assert.equal(result.quoteRows.length, 2);
  assert.equal(result.diagnostics.uniqueEvents, 4);
  assert.equal(result.diagnostics.uniqueSupportedFutureEvents, 1);
  assert.equal(result.diagnostics.expiredEvents, 1);
  assert.equal(result.diagnostics.unsupportedCompetitionCandidates, 2);
});

test("reuses the newest quote snapshot and preserves capture time", () => {
  const result = buildCachedForecastInputs([{
    ...base,
    quoteHistory: [
      { checkedAt: "2026-12-22T19:00:00Z", quoteSet: [{ book: "Old", odds: 1.5, updatedAt: "2026-12-22T18:59:00Z" }] },
      { checkedAt: "2026-12-22T20:00:00Z", quoteSet: [{ book: "New", odds: 2.1, updatedAt: "2026-12-22T19:59:00Z" }] },
    ],
  }], "2026-12-22T20:10:00Z");

  assert.equal(result.quoteRows.length, 1);
  assert.equal(result.quoteRows[0].checkedAt, "2026-12-22T20:00:00Z");
  assert.equal(result.quoteRows[0].quoteSet[0].book, "New");
});

test("rejects a cache timestamp without an explicit timezone", () => {
  assert.throws(() => buildCachedForecastInputs([base], "2026-12-22T20:10:00"), /explicit timezone/);
});

test("keeps unsupported and already-started fixtures for the all-matches registry", () => {
  const result = buildCachedForecastInputs([
    base,
    { ...base, eventId: "basketball-1", sportKey: "basketball_nba", sportTitle: "NBA" },
    { ...base, eventId: "started-1", commenceTime: "2026-12-22T19:00:00Z" },
  ], "2026-12-23T00:00:00Z");

  assert.equal(result.events.length, 3);
  assert.equal(result.quoteRows.length, 1);
  assert.ok(result.events.some(event => event.eventId === "basketball-1"));
  assert.ok(result.events.some(event => event.eventId === "started-1"));
  assert.equal(result.diagnostics.unsupportedCompetitionCandidates, 1);
  assert.equal(result.diagnostics.expiredEvents, 1);
});
