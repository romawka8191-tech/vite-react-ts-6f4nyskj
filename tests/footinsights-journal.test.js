import test from "node:test";
import assert from "node:assert/strict";
import { runFootInsightsJournal } from "../lib/footinsights-journal.js";

test("scores 1X2 probability triples and compares exact fixtures with TipsAudit",()=>{
 const rows=[
  {market:"1x2",kickoff_utc:"2026-09-01T18:00:00Z",league:"Premier League",home_team:"Arsenal FC",away_team:"Chelsea FC",predicted:"home",actual:"home",p_home:"0.6",p_draw:"0.2",p_away:"0.2",confidence:"0.6",model_version:"v3.1",published_at:"2026-08-31T12:00:00Z",correct:"true"},
  {market:"1x2",kickoff_utc:"2026-09-02T18:00:00Z",league:"Premier League",home_team:"Liverpool FC",away_team:"Everton FC",predicted:"draw",actual:"away",p_home:"0.3",p_draw:"0.4",p_away:"0.3",confidence:"0.4",model_version:"v3.1",published_at:"2026-09-01T12:00:00Z",correct:"false"},
  {market:"btts",kickoff_utc:"2026-09-02T18:00:00Z",league:"Premier League",home_team:"Liverpool FC",away_team:"Everton FC",predicted:"yes",actual:"no"}
 ];
 const tips=[
  {kickoff_utc:"2026-09-01T18:05:00Z",home:"Arsenal",away:"Chelsea",prediction_pick:"1",result:"1",fair_prob_home:"0.58",fair_prob_draw:"0.22",fair_prob_away:"0.20",teams_reversed_after_logging:"false"}
 ];
 const r=runFootInsightsJournal(rows,tips);
 assert.equal(r.rawRows,3);
 assert.equal(r.oneXTwoRows,2);
 assert.equal(r.eligibleRows,2);
 assert.equal(r.overall.n,2);
 assert.equal(r.comparison.n,1);
 assert.equal(r.comparison.agreementRate,1);
 assert.equal(r.comparison.footHitRate,1);
 assert.equal(r.comparison.tipsHitRate,1);
});
