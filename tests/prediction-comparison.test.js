import test from "node:test";
import assert from "node:assert/strict";
import { compareTipsAuditPredictions } from "../lib/prediction-comparison.js";
const csvRows=[{home_team:"England",away_team:"Argentina",kickoff_utc:"2026-07-15T19:00:00Z",prediction_pick:"2",fair_prob_home:"0.2",fair_prob_draw:"0.2",fair_prob_away:"0.6",prediction_odds_taken:"1.8",result:"2"}];
test("compares external pick with QBA probabilities on the same fixture",()=>{
 const qba=[{eventId:"e1",event:"England — Argentina",home:"England",away:"Argentina",commenceTime:"2026-07-15T19:00:00Z",selection:"England",consensusProbability:.25},{eventId:"e1",home:"England",away:"Argentina",commenceTime:"2026-07-15T19:00:00Z",selection:"Draw",consensusProbability:.2},{eventId:"e1",home:"England",away:"Argentina",commenceTime:"2026-07-15T19:00:00Z",selection:"Argentina",consensusProbability:.55}];
 const out=compareTipsAuditPredictions(csvRows,qba,{e1:{completed:true,home:"England",away:"Argentina",scores:[{name:"England",score:1},{name:"Argentina",score:2}]}});
 assert.equal(out.matchedFixtures,1);assert.equal(out.comparisons[0].externalPick,"2");assert.equal(out.comparisons[0].qbaTopPick,"2");assert.equal(out.comparisons[0].sameTopPick,true);assert.equal(out.comparisons[0].externalCorrect,true);
});
test("handles reversed team order",()=>{
 const qba=[{eventId:"e2",home:"England",away:"Argentina",commenceTime:"2026-07-15T19:00:00Z",selection:"Argentina",consensusProbability:.6}];
 const rows=[{...csvRows[0],home_team:"Argentina",away_team:"England",prediction_pick:"1"}];
 const out=compareTipsAuditPredictions(rows,qba,{});
 assert.equal(out.matchedFixtures,1);assert.equal(out.comparisons[0].orientation,"swapped");assert.equal(out.comparisons[0].qbaTopPick,"2");
});
test("does not match different fixtures or dates",()=>{
 const qba=[{eventId:"e3",home:"France",away:"Spain",commenceTime:"2026-07-14T19:00:00Z",selection:"Spain",consensusProbability:.6}];
 assert.equal(compareTipsAuditPredictions(csvRows,qba,{}).matchedFixtures,0);
});
