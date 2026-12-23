import test from "node:test";
import assert from "node:assert/strict";
import {
  buildOpenMatchdaySnapshot,
  parseCsv,
  parseOpenMatchdayKickoff,
  normalizeSourceTeam,
  linkCachedQuotesToOpenMatchdayEvents,
  mergeForecastEvents,
  linkCachedQuotesToForecastEvents,
  LEAGUE_SOURCES,
} from "../lib/open-matchday.js";

const COMMIT = "229da6d8094acd2a1abe7e344f15db90b5186c59";
const COMMIT_AT = "2026-12-22T17:54:16Z";

function emptyFiles() {
  return Object.fromEntries(LEAGUE_SOURCES.map((league) => [
    league.folder,
    {
      fixtures: "gw,date,time,home,away\n",
      results: "gw,date,time,home,away,ft_home,ft_away,ft_result\n",
    },
  ]));
}

test("CSV parser supports quoted commas, CRLF and escaped quotes", () => {
  const rows = parseCsv('name,score,note\r\n"Team, A",2,"said ""hello"""\r\n');
  assert.equal(rows[0].name, "Team, A");
  assert.equal(rows[0].score, "2");
  assert.equal(rows[0].note, 'said "hello"');
});

test("open-matchday kickoff is normalized from its fixed UTC+1 convention", () => {
  assert.equal(parseOpenMatchdayKickoff("2026-12-26", "13:30"), "2026-12-26T12:30:00.000Z");
  assert.equal(parseOpenMatchdayKickoff("2026-12-26", ""), null);
  assert.equal(parseOpenMatchdayKickoff("not-a-date", "13:30"), null);
});



test("timestamped quotes link only to the exact independent fixture identity", () => {
  const event = {
    eventId: "omd-fixture-1",
    providerSourceCommit: COMMIT,
    sportKey: "soccer_epl",
    home: "Manchester City",
    away: "Tottenham",
    commenceTime: "2026-12-26T20:00:00.000Z",
  };
  const sourceRows = [
    {
      eventId: "odds-1", sportKey: "soccer_epl", home: "Man City", away: "Spurs",
      commenceTime: "2026-12-26T20:00:00.000Z", selection: "Man City",
      checkedAt: "2026-12-25T11:00:00Z",
      quoteSet: [{ book: "Book A", odds: 1.8, updatedAt: "2026-12-25T10:59:00Z" }],
    },
    {
      eventId: "odds-2", sportKey: "soccer_epl", home: "Man City", away: "Spurs",
      commenceTime: "2026-12-26T20:05:00.000Z", selection: "Man City",
      checkedAt: "2026-12-25T11:00:00Z",
      quoteSet: [{ book: "Book B", odds: 1.9, updatedAt: "2026-12-25T10:59:00Z" }],
    },
  ];
  const result = linkCachedQuotesToOpenMatchdayEvents(sourceRows, [event]);
  assert.equal(result.rows.length, 1);
  assert.equal(result.rows[0].provider, "open-matchday");
  assert.equal(result.rows[0].eventId, "omd-fixture-1");
  assert.equal(result.rows[0].selection, "Manchester City");
  assert.equal(result.diagnostics.linkedQuoteRows, 1);
  assert.equal(result.diagnostics.unmatchedQuoteRows, 1);
});

test("source team aliases generate stable IDs across provider spellings", () => {
  assert.equal(normalizeSourceTeam("Man City"), normalizeSourceTeam("Manchester City"));
  assert.equal(normalizeSourceTeam("Spurs"), normalizeSourceTeam("Tottenham"));
  assert.equal(normalizeSourceTeam("FC Porto"), normalizeSourceTeam("Porto"));
  assert.equal(normalizeSourceTeam("Slavia Prague"), normalizeSourceTeam("Slavia Praha"));
});

test("builds future fixtures and completed historical results with pinned provenance", () => {
  const files = emptyFiles();
  files["ENG_1_premier-league"].fixtures +=
    "17,2026-12-26,13:30,Aston Villa,Leeds\n" +
    "17,2026-12-26,16:00,FC Porto,Liverpool\n" +
    "17,2026-12-26,16:00,Porto,Liverpool\n" +
    "17,2026-12-20,14:00,Brighton,Ipswich\n";
  files["ENG_1_premier-league"].results +=
    "16,2026-12-21,20:00,Chelsea,Aston Villa,0,2,A\n" +
    "17,2026-12-26,13:30,Aston Villa,Leeds,1,0,H\n" +
    "16,2026-12-21,20:00,Invalid,Result,,0,D\n";

  const snapshot = buildOpenMatchdaySnapshot({
    commitSha: COMMIT,
    commitAt: COMMIT_AT,
    fetchedAt: "2026-12-22T19:00:00Z",
    now: "2026-12-22T20:00:00Z",
    files,
  });

  assert.equal(snapshot.provider, "oladeeayo/open-matchday");
  assert.equal(snapshot.sourceCommit, COMMIT);
  assert.equal(snapshot.sourceCommitAt, "2026-12-22T17:54:16.000Z");
  assert.equal(snapshot.events.length, 2);
  assert.equal(snapshot.diagnostics.duplicateFixtures, 1);
  assert.equal(snapshot.events[0].commenceTime, "2026-12-26T12:30:00.000Z");
  assert.equal(snapshot.events[0].provider, "open-matchday");
  assert.equal(snapshot.events[0].providerEventId, snapshot.events[0].eventId);
  assert.equal(Object.keys(snapshot.historicalResults).length, 1);
  const result = Object.values(snapshot.historicalResults)[0];
  assert.equal(result.commenceTime, "2026-12-21T19:00:00.000Z");
  assert.equal(result.checkedAt, "2026-12-22T17:54:16.000Z");
  assert.equal(result.completed, true);
  assert.deepEqual(result.scores, [
    { name: "Chelsea", score: "0" },
    { name: "Aston Villa", score: "2" },
  ]);
  assert.equal(snapshot.modelInputsDoNotIncludeBookmakerOdds, true);
});

test("rejects a source commit published after evaluation time", () => {
  const files = emptyFiles();
  assert.throws(() => buildOpenMatchdaySnapshot({
    commitSha: COMMIT,
    commitAt: "2026-12-23T01:00:00Z",
    fetchedAt: "2026-12-22T20:00:00Z",
    now: "2026-12-22T20:00:00Z",
    files,
  }), /publication time/);
});

test("source metadata records hashes for every competition CSV", () => {
  const snapshot = buildOpenMatchdaySnapshot({
    commitSha: COMMIT,
    commitAt: COMMIT_AT,
    fetchedAt: "2026-12-22T19:00:00Z",
    now: "2026-12-22T20:00:00Z",
    files: emptyFiles(),
  });
  assert.equal(Object.keys(snapshot.fileSha256).length, 10);
  assert.ok(Object.values(snapshot.fileSha256).every((value) => /^[a-f0-9]{64}$/.test(value)));
});


test("merges exact OpenMatchday fixtures with unmatched live Scout events without duplicates", () => {
  const open = { eventId: "omd-001", providerEventId: "omd-001", provider: "open-matchday", providerSourceCommit: COMMIT, providerSourceCheckedAt: COMMIT_AT, sportKey: "soccer_epl", home: "Manchester City", away: "Tottenham", commenceTime: "2026-12-26T20:00:00.000Z" };
  const scoutMatched = { eventId: "odds-001", sportKey: "soccer_epl", home: "Man City", away: "Spurs", commenceTime: "2026-12-26T20:00:00.000Z" };
  const scoutEarlier = { eventId: "odds-002", sportKey: "soccer_epl", home: "Arsenal", away: "Chelsea", commenceTime: "2026-12-24T19:00:00.000Z", checkedAt: "2026-12-23T08:00:00.000Z" };
  const merged = mergeForecastEvents([open], [scoutMatched, scoutEarlier]);
  assert.equal(merged.events.length, 2);
  assert.equal(merged.diagnostics.exactScoutMatches, 1);
  assert.equal(merged.diagnostics.addedScoutEvents, 1);
  assert.equal(merged.events[0].eventId, "odds-002");
  assert.equal(merged.events[0].provider, "the-odds-api");
  assert.equal(merged.events[0].providerSourceCheckedAt, scoutEarlier.checkedAt);
  assert.equal(merged.events[1].eventId, "omd-001");
  assert.equal(merged.events[1].provider, "open-matchday");
});

test("cached quotes link to both independent OpenMatchday and live Scout fixtures", () => {
  const events = mergeForecastEvents([{ eventId: "omd-001", provider: "open-matchday", providerSourceCommit: COMMIT, sportKey: "soccer_epl", home: "Manchester City", away: "Tottenham", commenceTime: "2026-12-26T20:00:00.000Z" }], [{ eventId: "odds-002", sportKey: "soccer_epl", home: "Arsenal", away: "Chelsea", commenceTime: "2026-12-24T19:00:00.000Z" }]).events;
  const result = linkCachedQuotesToForecastEvents([
    { eventId: "odds-001", sportKey: "soccer_epl", home: "Man City", away: "Spurs", commenceTime: "2026-12-26T20:00:00.000Z", selection: "Man City", checkedAt: "2026-12-25T11:00:00Z", quoteSet: [{ book: "Book A", odds: 1.8, updatedAt: "2026-12-25T10:59:00Z" }] },
    { eventId: "odds-002", sportKey: "soccer_epl", home: "Arsenal", away: "Chelsea", commenceTime: "2026-12-24T19:00:00.000Z", selection: "Arsenal", checkedAt: "2026-12-23T08:00:00Z", quoteSet: [{ book: "Book B", odds: 2.0, updatedAt: "2026-12-23T07:59:00Z" }] },
  ], events);
  assert.equal(result.rows.length, 2);
  assert.deepEqual(result.rows.map(x => x.provider), ["the-odds-api", "open-matchday"]);
  assert.equal(result.rows[0].eventId, "odds-002");
  assert.equal(result.rows[1].eventId, "omd-001");
  assert.equal(result.diagnostics.linkedQuoteRows, 2);
  assert.equal(result.diagnostics.unmatchedQuoteRows, 0);
});
