import test from "node:test";
import assert from "node:assert/strict";
import { runTipsAuditBenchmark } from "../api/external-benchmark.js";
const header="id,kickoff_utc,prediction_pick,fair_prob_home,fair_prob_draw,fair_prob_away,prediction_odds_taken,prediction_won,result,void_reason,teams_reversed_after_logging,home,away,best_soft_home,best_soft_draw,best_soft_away";
const rows=[
  "1,2026-01-01T10:00:00Z,1,0.6,0.2,0.2,2,1,1,,0,A,B,2,4,5",
  "2,2026-01-02T10:00:00Z,X,0.5,0.25,0.25,4,0,1,,0,C,D,2,4,5",
  "3,2026-01-03T10:00:00Z,1X,0.5,0.3,0.2,1.2,1,X,,0,E,F,2,4,5",
  "4,2026-01-04T10:00:00Z,2,0.3,0.2,0.5,3,0,1,,0,G,H,5,4,2",
  "5,2026-01-05T10:00:00Z,1,0.6,0.2,0.2,2,0,,postponed,0,I,J,2,4,5",
  "6,2026-01-06T10:00:00Z,1,0.6,0.2,0.2,2,0,1,,0,K,L,2,4,5"
].join("\n");
test("TipsAudit benchmark excludes voids and mismatched outcome flags",()=>{
  const report=runTipsAuditBenchmark(header+"\n"+rows);
  assert.equal(report.sourceRows,6);
  assert.equal(report.eligibleRows,4);
  assert.equal(report.voidRows,1);
  assert.equal(report.mismatchedOutcomeRows,1);
  assert.equal(report.overall.wins,2);
  assert.equal(report.overall.losses,2);
  assert.ok(Math.abs(report.overall.profitUnits-(-.8))<1e-9);
  assert.ok(Math.abs(report.overall.roi-(-.2))<1e-9);
  assert.equal(report.split.train,2);
  assert.equal(report.split.test,2);
  assert.equal(report.strategies.find(x=>x.id==="single_1x2").all.n,3);
  assert.equal(report.strategies.find(x=>x.id==="double_chance").all.n,1);
  assert.equal(report.strategies.find(x=>x.id==="market_p65").all.n,1);
  assert.equal(report.headToHead.externalJournal.all.n,4);
  assert.equal(report.headToHead.qbaMarketFavorite.all.n,4);
  assert.equal(report.recentPredictions.length,4);
  assert.equal(report.recentPredictions[0].qbaMarketFavorite.pick,"2");
});
