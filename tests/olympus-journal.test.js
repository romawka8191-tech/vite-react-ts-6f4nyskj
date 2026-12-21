import test from "node:test";
import assert from "node:assert/strict";
import { runOlympusJournal } from "../lib/olympus-journal.js";

test("scores resolved binary predictions and excludes void rows",()=>{
 const csv=[
  "date,league,market,matchup,pick,odds_american,model_prob,result,units,units_won,model_version,resolved_at",
  "2026-01-01,NBA,moneyline,Team A vs Team B,Team A,-120,0.6,win,1,0.83,v1,2026-01-01T22:00:00Z",
  "2026-01-02,NHL,total,Team C vs Team D,Under 5.5,+110,0.4,loss,1,-1,v1,2026-01-02T22:00:00Z",
  "2026-01-03,NFL,spread,Team E vs Team F,Team E,-110,0.55,push,1,0,v2,2026-01-03T22:00:00Z"
 ].join("\n");
 const r=runOlympusJournal(csv);
 assert.equal(r.rawRows,3);
 assert.equal(r.eligibleRows,2);
 assert.equal(r.overall.wins,1);
 assert.equal(r.overall.losses,1);
 assert.equal(r.overall.brier,((.6-1)**2+(.4-0)**2)/2);
 assert.equal(r.recentPredictions.length,2);
 assert.equal(r.license,"CC BY 4.0");
 assert.equal(r.overall.roi,undefined);
 assert.equal(r.financial.all.n,2);
 assert.ok(Math.abs(r.financial.all.roi+0.085)<1e-12);
});
