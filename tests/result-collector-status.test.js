import test from "node:test";
import assert from "node:assert/strict";
import { buildResultCollectorWaitState } from "../lib/result-collector-status.js";

const HOUR = 60 * 60 * 1000;
const now = Date.parse("2026-12-24T20:00:00.000Z");

test("explains when there are only upcoming fixtures", () => {
  const state = buildResultCollectorWaitState({
    unresolved: [],
    future: [{ eventId: "future-1", commenceTime: "2026-12-24T21:30:00Z" }],
    nowMs: now,
  });
  assert.equal(state.status, "waiting_events");
  assert.equal(state.reasonCode, "no_started_unsettled_events");
  assert.equal(state.upcomingEvents, 1);
  assert.equal(state.nextCheckAt, "2026-12-24T21:30:00.000Z");
});

test("explains the three-hour completion grace period", () => {
  const state = buildResultCollectorWaitState({
    unresolved: [{ eventId: "recent-1", sportKey: "soccer_test", commenceTime: "2026-12-24T18:30:00Z" }],
    nowMs: now,
  });
  assert.equal(state.status, "waiting_completion_window");
  assert.equal(state.reasonCode, "completion_grace_period");
  assert.equal(state.recentlyStartedEvents, 1);
  assert.equal(state.nextCheckAt, "2026-12-24T21:30:00.000Z");
});

test("explains the two-hour sport cooldown", () => {
  const state = buildResultCollectorWaitState({
    unresolved: [{ eventId: "old-1", sportKey: "soccer_test", commenceTime: "2026-12-24T14:00:00Z" }],
    scoreChecks: { soccer_test: "2026-12-24T19:00:00Z" },
    nowMs: now,
  });
  assert.equal(state.status, "waiting_cooldown");
  assert.equal(state.reasonCode, "sport_cooldown");
  assert.equal(state.nextCheckAt, "2026-12-24T21:00:00.000Z");
});

test("selects the sport whose result check is due and counts eligible fixtures", () => {
  const state = buildResultCollectorWaitState({
    unresolved: [
      { eventId: "old-1", sportKey: "soccer_test", commenceTime: "2026-12-24T14:00:00Z" },
      { eventId: "old-2", sportKey: "soccer_test", commenceTime: "2026-12-24T15:00:00Z" },
    ],
    scoreChecks: { soccer_test: "2026-12-24T17:00:00Z" },
    nowMs: now,
  });
  assert.equal(state.status, "waiting_cooldown");
  assert.equal(state.eligibleEvents, 2);
  assert.equal(state.sport, null);
});
